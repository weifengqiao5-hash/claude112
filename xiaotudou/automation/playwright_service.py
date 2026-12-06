"""真实的浏览器自动化服务：用 Playwright 操作巨量百应直播中控台。

线程模型（很重要）：
- ``start()`` 启动一个专用后台线程，Playwright 和它创建的所有对象都只在这个线程里使用。
- 每个公开方法把任务和一个新的 Future 放进队列后立刻返回，界面线程不会被阻塞。
- 自动弹讲解不另开线程，由后台线程的主循环按时间检查并执行。

本文件只写逻辑，所有网址、按钮文字和选择器都在 ``selectors.json`` 里；
抖音改版时用户只要覆盖 JSON 里的同名项，不用重新打包。
"""

from __future__ import annotations

import json
import os
import queue
import random
import re
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from playwright.sync_api import (
    BrowserContext,
    Page,
    Playwright,
    sync_playwright,
)
from playwright.sync_api import (
    Error as PlaywrightError,
)
from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from ..config import data_dir, logs_dir, profiles_dir
from ..features.popup import PopupCursor, PopupPlan
from ..features.reply import Comment, ReplyGroup, ReplyState, compose_reply
from ..features.sorting import ProductInfo, SortPlan, extract_metric, pins_needed, target_order
from ..features.speech import SpeechGroup, SpeechState, render, uses_online
from ..models import Account, ProductSource
from .api import (
    AutomationError,
    BrowserNotFoundError,
    LogFn,
    NotLoggedInError,
    PageChangedError,
)

_SELECTORS_FILE = Path(__file__).with_name("selectors.json")
_SCREENSHOT_DIR = "screenshots"
_CLICK_DELAY_DEFAULT = (0.3, 0.8)
_TASK = Callable[[], Any]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    """把用户覆盖文件里的项合并到程序自带的配置上（对象逐键合并，其他类型直接覆盖）。"""
    for key, value in override.items():
        current = base.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            _deep_merge(current, value)
        else:
            base[key] = value


def load_selectors(log: LogFn | None = None) -> dict[str, Any]:
    """读取程序自带的 selectors.json，再用数据目录里的用户覆盖文件覆盖同名项。"""
    base: dict[str, Any] = json.loads(_SELECTORS_FILE.read_text(encoding="utf-8"))
    user_file = data_dir() / "selectors.json"
    if not user_file.exists():
        return base
    try:
        override = json.loads(user_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        if log is not None:
            log(f"你自己的 selectors.json 读不了，已改用程序自带的版本：{exc}")
        return base
    if not isinstance(override, dict):
        if log is not None:
            log("你自己的 selectors.json 格式不对（最外层应该是对象），已改用程序自带的版本。")
        return base
    _deep_merge(base, override)
    if log is not None:
        log(f"已加载你自己的页面配置：{user_file}")
    return base


def _safe_filename(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "-", text).strip("-")
    return cleaned or "screenshot"


_KIND_LABELS = {"popup": "商品弹窗", "sort": "自动排序", "reply": "智能客服", "speech": "自动场控"}


class _Job:
    """一个账号正在运行的循环任务（弹窗 / 排序 / 自动回复 / 场控）。

    只在后台线程里读写，锁只保护字典本身。state 放各功能自己的运行状态。
    """

    def __init__(self, kind: str, account_id: str, label: str, state: Any, first_delay: float = 0.0) -> None:
        self.kind = kind
        self.account_id = account_id
        self.label = label
        self.state = state
        self.stop = threading.Event()
        self.next_due = time.monotonic() + first_delay
        self.failures = 0


class PlaywrightAutomationService:
    """用 Playwright 操作巨量百应直播中控台，完整实现 api.py 里的 AutomationService。"""

    def __init__(
        self,
        log: LogFn,
        *,
        headless: bool | None = None,
        click_delay: tuple[float, float] | None = None,
    ) -> None:
        self._log = log
        try:
            self._selectors = load_selectors(log)
        except (OSError, ValueError) as exc:
            raise AutomationError(
                f"读取 selectors.json 失败：{exc}。请重新安装程序，或检查这个文件是否损坏。"
            ) from exc

        self._timeout_ms = max(1000, int(self._selectors.get("timeout_ms", 15000)))
        self._timeout_sec = self._timeout_ms / 1000

        if click_delay is None:
            raw_delay = self._selectors.get("click_delay_sec", list(_CLICK_DELAY_DEFAULT))
            try:
                low, high = float(raw_delay[0]), float(raw_delay[1])
            except (TypeError, ValueError, IndexError):
                low, high = _CLICK_DELAY_DEFAULT
            click_delay = (max(0.0, low), max(0.0, high))
        self._click_delay = click_delay

        if headless is None:
            headless = os.environ.get("XIAOTUDOU_HEADLESS", "").strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
        self._headless = headless

        self._tasks: queue.Queue[tuple[_TASK | None, Future[Any] | None]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stopping = False
        self._fatal: str | None = None
        self._pw: Playwright | None = None
        self._contexts: dict[str, BrowserContext] = {}
        self._pages: dict[str, Page] = {}
        self._accounts: dict[str, Account] = {}
        self._closed: set[str] = set()
        self._auto: dict[tuple[str, str], _Job] = {}
        self._announced_online_miss = False
        self._auto_lock = threading.Lock()

    # ------------------------------------------------------------------ 生命周期

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._worker,
            name="xiaotudou-playwright",
            daemon=True,
        )
        self._thread.start()

    def shutdown(self) -> None:
        """停止自动讲解、关闭浏览器、停止 Playwright，最多等 8 秒。"""
        if self._stopping:
            thread = self._thread
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=1.0)
            return
        self._stopping = True
        with self._auto_lock:
            for popup in self._auto.values():
                popup.stop.set()
            self._auto.clear()

        thread = self._thread
        if thread is None:
            return
        self._tasks.put((None, None))
        if thread is not threading.current_thread():
            thread.join(timeout=8.0)
        if thread.is_alive():
            self._log("自动化服务没能及时关掉，浏览器可能还开着；程序退出时会一起结束。")
        else:
            self._thread = None

    def _worker(self) -> None:
        try:
            try:
                self._pw = sync_playwright().start()
            except Exception as exc:  # noqa: BLE001 - 启动失败也要让后续任务给出中文错误
                self._fatal = f"Playwright 启动失败：{exc}"
                self._log("浏览器自动化启动失败，请重新安装程序。如果还不行，请把这条信息发给开发者。")
            finally:
                self._ready.set()

            while not self._stopping:
                self._run_due_jobs()
                try:
                    task, future = self._tasks.get(timeout=0.5)
                except queue.Empty:
                    continue
                if task is None:
                    break
                if future is None or not future.set_running_or_notify_cancel():
                    continue
                try:
                    future.set_result(task())
                except Exception as exc:  # noqa: BLE001 - 异常交给 Future，线程不能死
                    future.set_exception(exc)
        finally:
            self._release_all()
            self._fail_pending()
            self._ready.set()
            playwright = self._pw
            self._pw = None
            if playwright is not None:
                try:
                    playwright.stop()
                except Exception:  # noqa: BLE001 - 退出阶段尽量不抛
                    pass

    def _release_all(self) -> None:
        with self._auto_lock:
            for popup in self._auto.values():
                popup.stop.set()
            self._auto.clear()
        for account_id in list(self._contexts):
            self._forget(account_id, close=True)
        self._accounts.clear()
        self._closed.clear()

    def _fail_pending(self) -> None:
        while True:
            try:
                task, future = self._tasks.get_nowait()
            except queue.Empty:
                break
            if task is None or future is None or future.done():
                continue
            future.set_exception(AutomationError("自动化服务已关闭，这次操作没有执行，请重新打开程序。"))

    def _submit(self, task: _TASK) -> Future[Any]:
        if self._thread is None:
            raise RuntimeError("自动化服务还没启动，请先调用 start()")
        if self._stopping:
            raise AutomationError("自动化服务正在关闭，请稍后重试。")
        future: Future[Any] = Future()
        self._tasks.put((task, future))
        return future

    # ------------------------------------------------------------------ 公开接口

    def open_account(self, account: Account) -> Future[None]:
        return self._submit(lambda: self._open_account(account))

    def close_account(self, account_id: str) -> Future[None]:
        return self._submit(lambda: self._close_account(account_id))

    def is_logged_in(self, account_id: str) -> Future[bool]:
        return self._submit(lambda: self._check_logged_in(account_id))

    def set_browser_hidden(self, account_id: str, hidden: bool) -> Future[None]:
        return self._submit(lambda: self._set_browser_hidden(account_id, hidden))

    def clear_cache(self, account_id: str) -> Future[None]:
        return self._submit(lambda: self._clear_cache(account_id))

    def add_live_products(self, account_id: str, source: ProductSource, start: int, end: int) -> Future[int]:
        return self._submit(lambda: self._add_live_products(account_id, source, start, end))

    def remove_live_products(self, account_id: str, start: int, end: int) -> Future[int]:
        return self._submit(lambda: self._remove_live_products(account_id, start, end))

    def set_selling_point(self, account_id: str, start: int, end: int, text: str) -> Future[int]:
        return self._submit(lambda: self._set_selling_point(account_id, start, end, text))

    def explain_product(self, account_id: str, index: int) -> Future[None]:
        return self._submit(lambda: self._explain_product(account_id, index))

    def start_auto_popup(self, account_id: str, indices: list[int], interval_sec: int) -> Future[None]:
        return self._submit(lambda: self._start_auto_popup(account_id, indices, interval_sec))

    def stop_auto_popup(self, account_id: str) -> Future[None]:
        return self._submit(lambda: self._stop_auto_popup(account_id))

    def is_auto_popup_running(self, account_id: str) -> bool:
        return self._job_running("popup", account_id)

    def start_popup_plan(self, account_id: str, plan: PopupPlan) -> Future[None]:
        return self._submit(lambda: self._start_popup_plan(account_id, plan))

    def popup_description(self, account_id: str) -> str:
        with self._auto_lock:
            job = self._auto.get(("popup", account_id))
            return job.label if job is not None and not job.stop.is_set() else ""

    def start_auto_sort(self, account_id: str, plan: SortPlan) -> Future[None]:
        return self._submit(lambda: self._start_auto_sort(account_id, plan))

    def stop_auto_sort(self, account_id: str) -> Future[None]:
        return self._submit(lambda: self._stop_job("sort", account_id))

    def is_auto_sort_running(self, account_id: str) -> bool:
        return self._job_running("sort", account_id)

    def start_auto_reply(self, account_id: str, group: ReplyGroup) -> Future[None]:
        return self._submit(lambda: self._start_auto_reply(account_id, group))

    def stop_auto_reply(self, account_id: str) -> Future[None]:
        return self._submit(lambda: self._stop_job("reply", account_id))

    def is_auto_reply_running(self, account_id: str) -> bool:
        return self._job_running("reply", account_id)

    def start_auto_speech(self, account_id: str, group: SpeechGroup) -> Future[None]:
        return self._submit(lambda: self._start_auto_speech(account_id, group))

    def stop_auto_speech(self, account_id: str) -> Future[None]:
        return self._submit(lambda: self._stop_job("speech", account_id))

    def is_auto_speech_running(self, account_id: str) -> bool:
        return self._job_running("speech", account_id)

    def _job_running(self, kind: str, account_id: str) -> bool:
        with self._auto_lock:
            job = self._auto.get((kind, account_id))
            return job is not None and not job.stop.is_set()

    # ------------------------------------------------------------------ 账号 / 浏览器

    def _open_account(self, account: Account) -> None:
        self._accounts[account.id] = account
        page = self._ensure_context(account)
        state = self._wait_page_state(page)
        try:
            page.bring_to_front()
        except PlaywrightError:
            pass
        if state == "logged_in":
            self._log(f"已打开【{account.name}】的直播中控台")
        else:
            self._log("请在浏览器里扫码登录巨量百应，登录后再操作")

    def _close_account(self, account_id: str) -> None:
        with self._auto_lock:
            for key in [key for key in self._auto if key[1] == account_id]:
                self._auto.pop(key).stop.set()
        self._forget(account_id, close=True)
        self._accounts.pop(account_id, None)
        self._log("已关闭浏览器")

    def _check_logged_in(self, account_id: str) -> bool:
        page = self._existing_page(account_id)
        if page is None:
            return False
        return self._page_state(page) == "logged_in"

    def _set_browser_hidden(self, account_id: str, hidden: bool) -> None:
        page = self._existing_page(account_id)
        if page is None:
            raise AutomationError("浏览器还没打开，请先点“打开巨量百应”，登录后再试。")
        try:
            cdp = page.context.new_cdp_session(page)
            try:
                info = cdp.send("Browser.getWindowForTarget")
                window_id = info.get("windowId")
                bounds = info.get("bounds") or {}
                if hidden:
                    payload = {
                        "left": -32000,
                        "top": 0,
                        "width": int(bounds.get("width") or 1280),
                        "height": int(bounds.get("height") or 800),
                        "windowState": "normal",
                    }
                else:
                    payload = {"windowState": "maximized"}
                cdp.send("Browser.setWindowBounds", {"windowId": window_id, "bounds": payload})
            finally:
                try:
                    cdp.detach()
                except PlaywrightError:
                    pass
        except PlaywrightError as exc:
            raise AutomationError(f"调整浏览器窗口失败：{exc}。你也可以手动把浏览器窗口拖到屏幕外。") from exc
        self._log("已隐藏网页窗口" if hidden else "已显示网页窗口")

    def _clear_cache(self, account_id: str) -> None:
        self._close_account(account_id)
        profile = profiles_dir() / account_id
        for relative in (
            "Default/Cache",
            "Default/Code Cache",
            "GPUCache",
            "Default/Service Worker/CacheStorage",
        ):
            target = profile / relative
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
        self._log("已清空网页缓存，登录状态（Cookies）保留")

    def _ensure_context(self, account: Account) -> Page:
        existing = self._existing_page(account.id)
        if existing is not None:
            return existing
        self._forget(account.id, close=True)

        playwright = self._pw
        if playwright is None:
            raise AutomationError(self._fatal or "浏览器自动化还没准备好，请稍后重试。")

        if "XIAOTUDOU_BROWSER_CHANNEL" in os.environ:
            channel = os.environ["XIAOTUDOU_BROWSER_CHANNEL"].strip()
        else:
            channel = account.browser.value

        options: dict[str, Any] = {
            "user_data_dir": str(profiles_dir() / account.id),
            "headless": self._headless,
            "no_viewport": True,
            "args": ["--start-maximized"],
        }
        if channel:
            options["channel"] = channel
        try:
            context = playwright.chromium.launch_persistent_context(**options)
        except (PlaywrightError, OSError) as exc:
            raise self._launch_error(account, channel, exc) from exc

        self._contexts[account.id] = context

        def _on_close(*_args: Any) -> None:
            self._closed.add(account.id)

        context.on("close", _on_close)
        pages = context.pages
        page = pages[0] if pages else context.new_page()
        self._pages[account.id] = page

        console_url = str(self._sel("urls.live_console"))
        try:
            page.goto(console_url, wait_until="domcontentloaded", timeout=self._timeout_ms)
        except PlaywrightTimeoutError as exc:
            raise AutomationError(
                f"打开直播中控台超时（{self._timeout_ms // 1000} 秒），请检查网络后重试。"
            ) from exc
        except PlaywrightError as exc:
            raise AutomationError(f"打开直播中控台失败：{exc}。请检查网络后重试。") from exc
        return page

    def _launch_error(self, account: Account, channel: str, exc: BaseException) -> AutomationError:
        message = str(exc).lower()
        if (
            "singleton" in message
            or "already in use" in message
            or ("user data directory" in message and "lock" in message)
        ):
            return AutomationError("这个账号的浏览器已经打开着了。请先在任务栏把它关掉，再点“打开巨量百应”。")
        if (
            "not found" in message
            or "doesn't exist" in message
            or "executable" in message
            or "distribution" in message
        ):
            if channel:
                return BrowserNotFoundError(self._browser_missing_message(account))
            return BrowserNotFoundError(
                "没有找到浏览器，请运行“python -m playwright install chromium”安装，"
                "或安装 Chrome/Edge 后在账号设置里选择。"
            )
        return AutomationError(f"打开浏览器失败：{exc}。请关闭这个账号的其他浏览器窗口后重试。")

    @staticmethod
    def _browser_missing_message(account: Account) -> str:
        if account.browser.value == "msedge":
            return "没有找到 Edge 浏览器，请安装 Edge，或在账号设置里改用谷歌浏览器。"
        return "没有找到谷歌浏览器，请安装 Chrome，或在账号设置里改用 Edge。"

    def _existing_page(self, account_id: str) -> Page | None:
        context = self._contexts.get(account_id)
        page = self._pages.get(account_id)
        if context is None or page is None:
            return None
        try:
            closed = page.is_closed()
        except PlaywrightError:
            closed = True
        if account_id in self._closed or closed:
            self._forget(account_id, close=True)
            return None
        return page

    def _forget(self, account_id: str, *, close: bool) -> None:
        context = self._contexts.pop(account_id, None)
        self._pages.pop(account_id, None)
        self._closed.discard(account_id)
        if close and context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001 - 浏览器可能已经被用户关掉了
                pass

    # ------------------------------------------------------------------ 登录状态

    def _wait_page_state(self, page: Page) -> str:
        deadline = time.monotonic() + min(5.0, self._timeout_sec)
        while True:
            state = self._page_state(page)
            if state != "unknown" or time.monotonic() >= deadline:
                return state
            try:
                page.wait_for_timeout(200)
            except PlaywrightError:
                return state

    def _page_state(self, page: Page) -> str:
        try:
            url = page.url.lower()
        except PlaywrightError:
            return "unknown"
        for keyword in self._sel("urls.login_keywords") or []:
            if keyword and str(keyword).lower() in url:
                return "login"
        if self._visible(page, "login.indicator"):
            return "login"
        if self._visible(page, "login.logged_in_marker"):
            return "logged_in"
        return "unknown"

    def _visible(self, root: Any, key: str) -> bool:
        try:
            locator = self._locator(root, self._sel(key), key)
            return locator.first.is_visible()
        except (PlaywrightError, PageChangedError):
            return False

    def _require_console_page(self, account_id: str) -> Page:
        page = self._existing_page(account_id)
        if page is None:
            account = self._accounts.get(account_id)
            if account is None:
                raise NotLoggedInError("请先点击“打开巨量百应”，然后在浏览器里扫码登录")
            page = self._ensure_context(account)
        state = self._page_state(page)
        if state == "unknown":
            state = self._wait_page_state(page)
        if state != "logged_in":
            raise NotLoggedInError("还没有登录巨量百应，请在打开的浏览器里扫码登录后再操作")
        return page

    # ------------------------------------------------------------------ 通用页面操作

    def _sel(self, dotted: str) -> Any:
        node: Any = self._selectors
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                raise PageChangedError(
                    f"selectors.json 里缺少“{dotted}”。可能是文件被改坏了，请恢复程序自带的 selectors.json。"
                )
            node = node[part]
        return node

    def _locator(self, root: Any, spec: Any, key: str) -> Any:
        if not isinstance(spec, dict):
            raise PageChangedError(
                f"selectors.json 里的“{key}”写法不对，应该是一个对象。请参考程序自带的 selectors.json。"
            )
        locator: Any = None
        used_text = False
        if "css" in spec:
            locator = root.locator(str(spec["css"]))
        elif "role" in spec:
            name: Any = None
            if "name" in spec:
                name = str(spec["name"])
            elif "name_regex" in spec:
                name = re.compile(str(spec["name_regex"]))
            locator = root.get_by_role(str(spec["role"]), name=name)
        elif "text_regex" in spec:
            locator = root.get_by_text(re.compile(str(spec["text_regex"])))
            used_text = True
        elif "text" in spec:
            locator = root.get_by_text(str(spec["text"]))
            used_text = True
        elif "placeholder_regex" in spec:
            locator = root.get_by_placeholder(re.compile(str(spec["placeholder_regex"])))
        elif "placeholder" in spec:
            locator = root.get_by_placeholder(str(spec["placeholder"]))
        elif "label" in spec:
            locator = root.get_by_label(str(spec["label"]))
        elif "testid" in spec:
            locator = root.get_by_test_id(str(spec["testid"]))
        else:
            raise PageChangedError(
                f"selectors.json 里的“{key}”没有可用的定位方式"
                "（css / role / text / placeholder / label / testid）。"
            )
        if not used_text:
            if "text_regex" in spec:
                locator = locator.filter(has_text=re.compile(str(spec["text_regex"])))
            elif "text" in spec:
                locator = locator.filter(has_text=str(spec["text"]))
        return locator

    def _wait_key(self, root: Any, key: str, step: str, page: Page) -> Any:
        locator = self._locator(root, self._sel(key), key)
        try:
            locator.first.wait_for(state="visible", timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        return locator

    def _click(self, root: Any, key: str, step: str, page: Page) -> None:
        locator = self._wait_key(root, key, step, page).first
        try:
            locator.click(timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        except PlaywrightError as exc:
            raise AutomationError(f"“{step}”时点击“{key}”失败：{exc}") from exc
        self._pause()

    def _optional_visible(self, root: Any, key: str) -> Any | None:
        try:
            locator = self._locator(root, self._sel(key), key).first
            if locator.is_visible():
                return locator
        except (PlaywrightError, PageChangedError):
            return None
        return None

    def _find_item(self, scope: Any, key: str, index: int, step: str, page: Page) -> Any | None:
        """在列表里找第 index 个（从 1 开始）元素，找不到返回 None。

        直播商品列表可能是虚拟滚动，所以会尝试把列表底部滚进视野，等新元素加载出来。
        """
        items = self._locator(scope, self._sel(key), key)
        try:
            items.first.wait_for(state="visible", timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        count = items.count()
        deadline = time.monotonic() + self._timeout_sec
        while count < index and time.monotonic() < deadline:
            if count > 0:
                try:
                    items.nth(count - 1).scroll_into_view_if_needed(timeout=1000)
                except PlaywrightError:
                    pass
            try:
                page.wait_for_timeout(200)
            except PlaywrightError:
                break
            count = items.count()
        if count < index:
            return None
        return items.nth(index - 1)

    def _action_scope(self, item: Any) -> Any:
        try:
            spec = self._selectors.get("live_products", {}).get("item_action_area")
            if isinstance(spec, dict):
                area = self._locator(item, spec, "live_products.item_action_area").first
                if area.is_visible():
                    return area
        except (PlaywrightError, PageChangedError):
            pass
        return item

    def _fail(self, page: Page, step: str, key: str) -> PageChangedError:
        folder = logs_dir() / _SCREENSHOT_DIR
        folder.mkdir(parents=True, exist_ok=True)
        filename = f"{time.strftime('%Y%m%d-%H%M%S')}-{_safe_filename(step)}.png"
        target = folder / filename
        try:
            page.screenshot(path=str(target), full_page=True, timeout=5000)
            where = f"截图已保存：{target}"
        except Exception:  # noqa: BLE001 - 截图失败不应该盖住原始错误
            where = "截图也没能保存下来"
        self._log(f"“{step}”找不到页面元素（{key}），可能是巨量百应改版了。{where}")
        return PageChangedError(
            f"“{step}”失败：找不到“{key}”对应的页面元素，可能是巨量百应改版了。"
            f"请按说明修改 selectors.json 后重试。{where}"
        )

    def _pause(self) -> None:
        low, high = self._click_delay
        if high <= 0:
            return
        time.sleep(random.uniform(low, max(low, high)))

    # ------------------------------------------------------------------ 添加商品

    def _add_live_products(self, account_id: str, source: ProductSource, start: int, end: int) -> int:
        total = end - start + 1
        if start < 1 or end < start:
            raise AutomationError(
                f"商品序号范围不对：{start} 到 {end}。序号从 1 开始，结束序号不能小于开始序号。"
            )
        page = self._require_console_page(account_id)
        try:
            page.bring_to_front()
        except PlaywrightError:
            pass

        self._click(page, "add_product.open_button", "打开添加商品弹窗", page)
        dialog = self._wait_key(page, "add_product.dialog", "等待添加商品弹窗", page)
        tab_key = f"add_product.source_tabs.{source.value}"
        self._click(dialog, tab_key, f"选择商品来源“{source.label}”", page)

        added = 0
        for offset, index in enumerate(range(start, end + 1), start=1):
            step = f"勾选第 {index} 个商品"
            try:
                item = self._find_item(dialog, "add_product.items", index, step, page)
                if item is None:
                    self._log(f"添加第 {offset}/{total} 个：列表里没有第 {index} 个商品，跳过")
                    continue
                self._click(item, "add_product.item_checkbox", step, page)
                added += 1
                self._log(f"添加第 {offset}/{total} 个：已勾选第 {index} 个商品")
            except AutomationError as exc:
                self._log(f"添加第 {offset}/{total} 个失败：{exc}")

        if added == 0:
            self._log("一个商品也没勾选上，已取消添加")
            try:
                page.keyboard.press("Escape")
            except PlaywrightError:
                pass
            return 0

        next_button = self._optional_visible(dialog, "add_product.next_button")
        if next_button is not None:
            try:
                next_button.click(timeout=self._timeout_ms)
            except PlaywrightError:
                raise self._fail(page, "进入添加商品下一步", "add_product.next_button") from None
            self._pause()

        self._click(dialog, "add_product.confirm_button", "确认添加商品", page)
        try:
            dialog.wait_for(state="hidden", timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, "等待添加结果", "add_product.dialog") from None
        self._log(f"已从{source.label}添加 {added} 个商品到直播间")
        return added

    # ------------------------------------------------------------------ 删除商品

    def _remove_live_products(self, account_id: str, start: int, end: int) -> int:
        total = end - start + 1
        if start < 1 or end < start:
            raise AutomationError(
                f"商品序号范围不对：{start} 到 {end}。序号从 1 开始，结束序号不能小于开始序号。"
            )
        page = self._require_console_page(account_id)
        removed = 0
        # 从后往前删，前面的序号才不会跟着变。
        for offset, index in enumerate(range(end, start - 1, -1), start=1):
            step = f"删除第 {index} 个商品"
            try:
                item = self._find_item(page, "live_products.items", index, step, page)
                if item is None:
                    self._log(f"删除第 {offset}/{total} 个：列表里没有第 {index} 个商品，跳过")
                    continue
                scope = self._action_scope(item)
                self._click(scope, "live_products.delete_button", step, page)
                dialog = self._wait_key(page, "live_products.delete_dialog", "等待删除确认框", page)
                self._click(dialog, "live_products.delete_confirm_button", "确认删除", page)
                removed += 1
                self._log(f"删除第 {offset}/{total} 个：已删除第 {index} 个商品")
            except AutomationError as exc:
                self._log(f"删除第 {offset}/{total} 个失败：{exc}")
        self._log(f"删除完成：成功 {removed} 个，失败 {total - removed} 个")
        return removed

    # ------------------------------------------------------------------ 卖点

    def _set_selling_point(self, account_id: str, start: int, end: int, text: str) -> int:
        total = end - start + 1
        if start < 1 or end < start:
            raise AutomationError(
                f"商品序号范围不对：{start} 到 {end}。序号从 1 开始，结束序号不能小于开始序号。"
            )
        limit = int(self._selectors.get("live_products", {}).get("selling_point_limit", 15))
        if len(text) > limit:
            raise AutomationError(f"卖点最多 {limit} 个字，您输入了 {len(text)} 个字，请删减后再保存。")
        page = self._require_console_page(account_id)
        done = 0
        for offset, index in enumerate(range(start, end + 1), start=1):
            step = f"设置第 {index} 个商品的卖点"
            try:
                item = self._find_item(page, "live_products.items", index, step, page)
                if item is None:
                    self._log(f"设置卖点第 {offset}/{total} 个：找不到第 {index} 个商品，跳过")
                    continue
                scope = self._action_scope(item)
                self._click(scope, "live_products.selling_point_button", step, page)
                box = self._wait_key(page, "live_products.selling_point_input", "等待卖点输入框", page).first
                try:
                    box.fill(text, timeout=self._timeout_ms)
                except PlaywrightTimeoutError:
                    raise self._fail(page, "填写卖点", "live_products.selling_point_input") from None
                self._pause()
                self._click(
                    page,
                    "live_products.selling_point_save",
                    f"保存第 {index} 个商品的卖点",
                    page,
                )
                done += 1
                self._log(f"设置卖点第 {offset}/{total} 个：第 {index} 个商品设置成功")
            except AutomationError as exc:
                self._log(f"设置卖点第 {offset}/{total} 个失败：{exc}")
        self._log(f"卖点设置完成：成功 {done} 个")
        return done

    # ------------------------------------------------------------------ 讲解

    def _explain_product(self, account_id: str, index: int) -> None:
        page = self._require_console_page(account_id)
        self._explain_on_page(page, index, auto=False)

    def _explain_on_page(self, page: Page, index: int, *, auto: bool, repop: bool = False) -> None:
        step = f"讲解第 {index} 个商品"
        item = self._find_item(page, "live_products.items", index, step, page)
        if item is None:
            raise PageChangedError(
                f"直播商品列表里没有第 {index} 个商品，可能是列表还没加载好或者商品被删掉了。"
            )
        scope = self._action_scope(item)
        key = "live_products.explain_button"
        button = self._locator(scope, self._sel(key), key).first
        try:
            button.wait_for(state="visible", timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None

        cancel_text = self._selectors.get("live_products", {}).get("explain_cancel_text")
        if isinstance(cancel_text, str) and cancel_text:
            try:
                current = button.inner_text(timeout=self._timeout_ms)
            except PlaywrightError:
                current = ""
            if cancel_text in current:
                if not repop:
                    if auto:
                        self._log(f"自动讲解：第 {index} 个商品已经在讲解中，跳过")
                    else:
                        self._log(f"第 {index} 个商品已经在讲解中，不用重复点")
                    return
                # 再弹一次：先取消讲解，等按钮变回“讲解”再点，观众端会重新弹出商品卡。
                self._toggle_explain_off(page, button, cancel_text, step, key)
        try:
            button.click(timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        except PlaywrightError as exc:
            raise AutomationError(f"讲解第 {index} 个商品失败：{exc}") from exc
        self._pause()
        self._log(f"自动讲解：已点击第 {index} 个商品的讲解" if auto else f"讲解第 {index} 个商品")

    def _toggle_explain_off(self, page: Page, button: Any, cancel_text: str, step: str, key: str) -> None:
        try:
            button.click(timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        except PlaywrightError as exc:
            raise AutomationError(f"{step}时取消讲解失败：{exc}") from exc
        self._pause()
        deadline = time.monotonic() + self._timeout_sec
        while time.monotonic() < deadline:
            try:
                if cancel_text not in button.inner_text(timeout=1000):
                    return
            except PlaywrightError:
                pass
            try:
                page.wait_for_timeout(200)
            except PlaywrightError:
                return
        raise self._fail(page, f"{step}（等待取消讲解）", key)

    # ------------------------------------------------------------------ 循环任务（公共）

    def _add_job(self, job: _Job) -> None:
        with self._auto_lock:
            old = self._auto.get((job.kind, job.account_id))
            if old is not None:
                old.stop.set()
            self._auto[(job.kind, job.account_id)] = job

    def _stop_job(self, kind: str, account_id: str) -> None:
        with self._auto_lock:
            job = self._auto.pop((kind, account_id), None)
        if job is not None:
            job.stop.set()
            self._log(f"已停止{_KIND_LABELS[kind]}")

    def _drop_job(self, job: _Job, reason: str) -> None:
        job.stop.set()
        with self._auto_lock:
            if self._auto.get((job.kind, job.account_id)) is job:
                self._auto.pop((job.kind, job.account_id), None)
        self._log(f"{_KIND_LABELS[job.kind]}已停止：{reason}")

    def _run_due_jobs(self) -> None:
        if not self._ready.is_set() or self._fatal:
            return
        now = time.monotonic()
        with self._auto_lock:
            due = [job for job in self._auto.values() if not job.stop.is_set() and now >= job.next_due]
        due.sort(key=lambda job: job.next_due)
        for job in due:
            if job.stop.is_set():
                continue
            page = self._existing_page(job.account_id)
            if page is None:
                self._drop_job(job, "浏览器已被关闭")
                continue
            try:
                delay = self._run_job(job, page)
                job.failures = 0
            except NotLoggedInError as exc:
                self._drop_job(job, str(exc))
                continue
            except (AutomationError, PlaywrightError) as exc:
                job.failures += 1
                self._log(f"{_KIND_LABELS[job.kind]}出错（连续第 {job.failures} 次）：{exc}")
                if job.failures >= 3:
                    self._drop_job(job, "连续失败 3 次，请检查页面或重新登录")
                    continue
                delay = 5.0
            job.next_due = time.monotonic() + delay

    def _run_job(self, job: _Job, page: Page) -> float:
        """执行一次循环任务，返回距离下次执行的秒数。"""
        if job.kind == "popup":
            return self._popup_tick(job.state, page)
        if job.kind == "sort":
            plan: SortPlan = job.state
            self._sort_once(page, plan)
            return float(random.randint(plan.min_sec, plan.max_sec))
        if job.kind == "reply":
            return self._reply_tick(job.state, page)
        return self._speech_tick(job.state, page)

    # ------------------------------------------------------------------ 商品弹窗

    def _start_auto_popup(self, account_id: str, indices: list[int], interval_sec: int) -> None:
        if not indices:
            raise AutomationError("请先选择要自动讲解的商品序号")
        if interval_sec < 1:
            raise AutomationError("自动讲解的间隔至少 1 秒")
        self._require_console_page(account_id)
        plan = PopupPlan.sequence(list(indices), 1, interval_sec, interval_sec)
        self._add_job(_Job("popup", account_id, plan.describe(), PopupCursor(plan)))
        self._log(f"开始自动讲解：共 {len(indices)} 个商品，每 {interval_sec} 秒一个")

    def _start_popup_plan(self, account_id: str, plan: PopupPlan) -> None:
        try:
            plan.validate()
        except ValueError as exc:
            raise AutomationError(str(exc)) from exc
        self._require_console_page(account_id)
        self._add_job(_Job("popup", account_id, plan.describe(), PopupCursor(plan)))
        self._log(f"开始{plan.describe()}")

    def _stop_auto_popup(self, account_id: str) -> None:
        self._stop_job("popup", account_id)

    def _popup_tick(self, cursor: PopupCursor, page: Page) -> float:
        index = cursor.current()
        try:
            self._explain_on_page(page, index, auto=True, repop=True)
        finally:
            # 失败也往下走，免得一直卡在同一个商品上
            cursor.advance()
        return cursor.plan.next_delay()

    # ------------------------------------------------------------------ 商品自动排序

    def _start_auto_sort(self, account_id: str, plan: SortPlan) -> None:
        try:
            plan.validate()
        except ValueError as exc:
            raise AutomationError(str(exc)) from exc
        page = self._require_console_page(account_id)
        self._sort_once(page, plan)
        delay = float(random.randint(plan.min_sec, plan.max_sec))
        self._add_job(_Job("sort", account_id, plan.key.label, plan, first_delay=delay))
        self._log(f"已开启自动排序（{plan.key.label}），约 {int(delay)} 秒后再排一次")

    def _all_items(self, page: Page, key: str, step: str) -> Any:
        """把列表滚到底，让虚拟滚动的商品都加载出来，返回整个列表的 locator。"""
        items = self._locator(page, self._sel(key), key)
        try:
            items.first.wait_for(state="visible", timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        count = items.count()
        for _ in range(30):
            try:
                items.nth(count - 1).scroll_into_view_if_needed(timeout=1000)
                page.wait_for_timeout(300)
            except PlaywrightError:
                break
            new_count = items.count()
            if new_count == count:
                break
            count = new_count
        return items

    def _product_titles(self, items: Any) -> list[str]:
        texts = [t.strip() for t in items.all_inner_texts()]
        spec = self._selectors.get("live_products", {}).get("item_title")
        titles: list[str] = []
        if isinstance(spec, dict):
            try:
                found = [
                    t.strip()
                    for t in self._locator(items, spec, "live_products.item_title").all_inner_texts()
                ]
            except (PlaywrightError, PageChangedError):
                found = []
            if len(found) == len(texts) and all(found):
                titles = found
        if not titles:
            titles = [(t.splitlines() or [""])[0].strip() for t in texts]
        # 同名商品加上编号，保证每个商品都能被唯一找到
        seen: dict[str, int] = {}
        unique = []
        for title in titles:
            seen[title] = seen.get(title, 0) + 1
            unique.append(title if seen[title] == 1 else f"{title}#{seen[title]}")
        return unique

    def _read_products(self, page: Page) -> tuple[Any, list[ProductInfo]]:
        items = self._all_items(page, "live_products.items", "读取直播商品数据")
        texts = items.all_inner_texts()
        titles = self._product_titles(items)
        patterns = self._selectors.get("live_products", {}).get("metrics", {})
        products = []
        for title, text in zip(titles, texts, strict=False):
            metrics = {name: extract_metric(text, str(pattern)) for name, pattern in patterns.items()}
            products.append(ProductInfo(title, metrics))
        return items, products

    def _sort_once(self, page: Page, plan: SortPlan) -> int:
        items, products = self._read_products(page)
        if len(products) < 2:
            self._log("直播间商品少于 2 个，不用排序")
            return 0
        if all(p.metrics.get(plan.key.metric) is None for p in products):
            raise AutomationError(
                f"没能从商品卡片上读到“{plan.key.label}”需要的数据。可能是中控台没有显示这一项，"
                "或者巨量百应改版了，需要更新 selectors.json 里 live_products.metrics 的写法。"
            )
        current = [p.key for p in products]
        target = target_order(products, plan.key, plan.locked)
        pins = pins_needed(current, target)
        if not pins:
            self._log(f"自动排序（{plan.key.label}）：顺序已经是对的，不用调整")
            return 0
        self._log(f"自动排序（{plan.key.label}）：需要调整 {len(pins)} 个商品")
        for key in pins:
            self._pin_product(page, items, key)
        final = self._product_titles(items)
        if final != target:
            self._log("排序完成，但页面上的顺序和预期不完全一样，可能有商品刚被增删，下次刷新会再调整")
        else:
            self._log(f"自动排序完成：共调整 {len(pins)} 个商品")
        return len(pins)

    def _pin_product(self, page: Page, items: Any, key: str) -> None:
        titles = self._product_titles(items)
        if key not in titles:
            raise AutomationError(f"排序时找不到商品“{key}”，可能刚被删除了")
        position = titles.index(key)
        step = f"置顶商品“{key[:12]}”"
        scope = self._action_scope(items.nth(position))
        button = self._optional_visible(scope, "live_products.pin_button")
        if button is None:
            more = self._optional_visible(scope, "live_products.more_button")
            if more is None:
                raise self._fail(page, step, "live_products.pin_button")
            more.click(timeout=self._timeout_ms)
            self._pause()
            button = self._wait_key(page, "live_products.pin_button", step, page).first
        try:
            button.click(timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, "live_products.pin_button") from None
        self._pause()
        deadline = time.monotonic() + self._timeout_sec
        while time.monotonic() < deadline:
            if self._product_titles(items)[:1] == [key]:
                return
            page.wait_for_timeout(200)
        raise self._fail(page, f"{step}（等待商品移到第一位）", "live_products.pin_button")

    # ------------------------------------------------------------------ 评论区：读评论、发评论

    def _read_comments(self, page: Page) -> list[Comment]:
        cfg = self._selectors.get("comments", {})
        key = "comments.items"
        items = self._locator(page, self._sel(key), key)
        count = items.count()
        if count == 0:
            return []
        last = int(cfg.get("read_last", 30))
        start = max(0, count - last)
        nick_spec, content_spec = cfg.get("nickname"), cfg.get("content")
        comments = []
        for i in range(start, count):
            item = items.nth(i)
            try:
                nickname = self._first_text(item, nick_spec, "comments.nickname")
                content = self._first_text(item, content_spec, "comments.content")
                if not content:
                    text = item.inner_text(timeout=2000).strip()
                    nickname, _, content = text.partition("：") if "：" in text else ("", "", text)
            except PlaywrightError:
                continue
            nickname = nickname.strip().rstrip("：:").strip()
            if content.strip():
                comments.append(Comment(nickname, content.strip()))
        return comments

    def _first_text(self, root: Any, spec: Any, key: str) -> str:
        if not isinstance(spec, dict):
            return ""
        locator = self._locator(root, spec, key)
        if locator.count() == 0:
            return ""
        return locator.first.inner_text(timeout=2000).strip()

    def _send_comment(self, page: Page, text: str) -> None:
        limit = int(self._selectors.get("comments", {}).get("max_length", 50))
        if len(text) > limit:
            raise AutomationError(f"这句话有 {len(text)} 个字，超过了 {limit} 个字，请删减：{text[:12]}…")
        box = self._wait_key(page, "comments.input", "找到评论输入框", page).first
        try:
            box.fill(text, timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, "填写评论", "comments.input") from None
        self._pause()
        send = self._optional_visible(page, "comments.send_button")
        try:
            if send is not None:
                send.click(timeout=self._timeout_ms)
            else:
                box.press("Enter", timeout=self._timeout_ms)
        except PlaywrightError as exc:
            raise self._fail(page, "发送评论", "comments.send_button") from exc
        self._pause()

    def _read_online(self, page: Page) -> str | None:
        cfg = self._selectors.get("live_stats", {})
        spec, pattern = cfg.get("online"), str(cfg.get("online_regex", r"([0-9.]+\s*万?)"))
        if not isinstance(spec, dict):
            return None
        try:
            locator = self._locator(page, spec, "live_stats.online").first
            if not locator.is_visible():
                return None
            for target in (locator, locator.locator("xpath=..")):
                match = re.search(pattern, target.inner_text(timeout=2000))
                if match:
                    return (match[1] if match.groups() else match[0]).strip()
        except (PlaywrightError, PageChangedError):
            return None
        return None

    # ------------------------------------------------------------------ 关键词自动回复

    def _start_auto_reply(self, account_id: str, group: ReplyGroup) -> None:
        try:
            group.validate()
        except ValueError as exc:
            raise AutomationError(str(exc)) from exc
        page = self._require_console_page(account_id)
        self._wait_key(page, "comments.input", "找到评论输入框", page)
        state = ReplyState(group)
        state.new_comments(self._read_comments(page))  # 记住已有评论，不回复旧评论
        self._add_job(_Job("reply", account_id, group.name, state, first_delay=self._poll_sec()))
        self._log(f"已开启智能客服（{group.name}，共 {len(group.rules())} 条话术），开始盯评论区")

    def _poll_sec(self) -> float:
        return max(1.0, float(self._selectors.get("comments", {}).get("poll_sec", 3)))

    def _reply_tick(self, state: ReplyState, page: Page) -> float:
        fresh = state.new_comments(self._read_comments(page))
        picked = state.pick(fresh)
        if picked is None:
            return self._poll_sec()
        comment, rule = picked
        text = compose_reply(rule, comment.nickname, state.group.mention_user)
        self._send_comment(page, text)
        state.mark_replied(comment, rule, text)
        who = comment.nickname or "观众"
        self._log(f"智能客服：回复【{who}】“{comment.content[:20]}” → {text}")
        if rule.popup_index is not None:
            try:
                self._explain_on_page(page, rule.popup_index, auto=True, repop=True)
            except AutomationError as exc:
                self._log(f"智能客服：弹出第 {rule.popup_index} 个商品失败：{exc}")
        return self._poll_sec()

    # ------------------------------------------------------------------ 自动文字场控

    def _start_auto_speech(self, account_id: str, group: SpeechGroup) -> None:
        try:
            group.validate()
        except ValueError as exc:
            raise AutomationError(str(exc)) from exc
        page = self._require_console_page(account_id)
        self._wait_key(page, "comments.input", "找到评论输入框", page)
        state = SpeechState(group)
        self._add_job(_Job("speech", account_id, group.name, state))
        self._log(f"已开启自动场控（{group.name}，共 {len(state.lines)} 句话术）")

    def _speech_tick(self, state: SpeechState, page: Page) -> float:
        if state.due():
            line = state.next_line()
            online = self._read_online(page) if uses_online(line) else None
            if uses_online(line) and online is None and not self._announced_online_miss:
                self._announced_online_miss = True
                self._log("没读到在线人数，{人数} 先用“很多”代替。可以在 selectors.json 的 live_stats 里调整")
            text = render(line, online=online, rng=state.rng)
            self._send_comment(page, text)
            state.schedule_next()
            self._log(f"自动场控：{text}")
        elif state.resting:
            self._log(f"自动场控：休息中，约 {int(state.next_due - time.monotonic()) // 60 + 1} 分钟后继续")
        return max(0.5, state.next_due - time.monotonic())
