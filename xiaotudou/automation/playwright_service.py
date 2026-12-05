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


class _AutoPopup:
    """一个账号正在运行的自动讲解循环。只在后台线程里读写，锁只保护字典本身。"""

    def __init__(self, account_id: str, indices: list[int], interval_sec: float) -> None:
        self.account_id = account_id
        self.indices = indices
        self.interval_sec = interval_sec
        self.stop = threading.Event()
        self.cursor = 0
        self.next_due = time.monotonic()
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
        self._auto: dict[str, _AutoPopup] = {}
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
                self._run_due_popups()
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
        with self._auto_lock:
            popup = self._auto.get(account_id)
            return popup is not None and not popup.stop.is_set()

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
            popup = self._auto.pop(account_id, None)
            if popup is not None:
                popup.stop.set()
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

    def _explain_on_page(self, page: Page, index: int, *, auto: bool) -> None:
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
                if auto:
                    self._log(f"自动讲解：第 {index} 个商品已经在讲解中，跳过")
                else:
                    self._log(f"第 {index} 个商品已经在讲解中，不用重复点")
                return
        try:
            button.click(timeout=self._timeout_ms)
        except PlaywrightTimeoutError:
            raise self._fail(page, step, key) from None
        except PlaywrightError as exc:
            raise AutomationError(f"讲解第 {index} 个商品失败：{exc}") from exc
        self._pause()
        self._log(f"自动讲解：已点击第 {index} 个商品的讲解" if auto else f"讲解第 {index} 个商品")

    # ------------------------------------------------------------------ 自动弹讲解

    def _start_auto_popup(self, account_id: str, indices: list[int], interval_sec: int) -> None:
        if not indices:
            raise AutomationError("请先选择要自动讲解的商品序号")
        if interval_sec < 1:
            raise AutomationError("自动讲解的间隔至少 1 秒")
        self._require_console_page(account_id)
        with self._auto_lock:
            old = self._auto.get(account_id)
            if old is not None:
                old.stop.set()
            popup = _AutoPopup(account_id, list(indices), float(interval_sec))
            self._auto[account_id] = popup
        self._log(f"开始自动讲解：共 {len(indices)} 个商品，每 {interval_sec} 秒一个")

    def _stop_auto_popup(self, account_id: str) -> None:
        with self._auto_lock:
            popup = self._auto.pop(account_id, None)
        if popup is not None:
            popup.stop.set()
            self._log("已停止自动讲解")

    def _run_due_popups(self) -> None:
        if not self._ready.is_set() or self._fatal:
            return
        now = time.monotonic()
        with self._auto_lock:
            due = [
                popup for popup in self._auto.values() if not popup.stop.is_set() and now >= popup.next_due
            ]
        for popup in due:
            if popup.stop.is_set():
                continue
            page = self._existing_page(popup.account_id)
            if page is None:
                self._log("浏览器已被关闭，自动讲解已停止")
                with self._auto_lock:
                    self._auto.pop(popup.account_id, None)
                continue
            index = popup.indices[popup.cursor % len(popup.indices)]
            try:
                self._explain_on_page(page, index, auto=True)
                popup.failures = 0
            except NotLoggedInError as exc:
                self._log(f"自动讲解已停止：{exc}")
                with self._auto_lock:
                    self._auto.pop(popup.account_id, None)
                continue
            except AutomationError as exc:
                popup.failures += 1
                self._log(f"自动讲解第 {index} 个商品失败（连续第 {popup.failures} 次）：{exc}")
                if popup.failures >= 3:
                    self._log("自动讲解连续失败 3 次，已停止，请检查页面或重新登录")
                    with self._auto_lock:
                        self._auto.pop(popup.account_id, None)
                    continue
            popup.cursor += 1
            popup.next_due = time.monotonic() + popup.interval_sec
