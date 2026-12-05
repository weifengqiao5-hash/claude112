"""假的自动化服务：不开浏览器，只打日志、模拟耗时。

用途：
- A 开发界面时用它，不用等 B 完成；
- 测试；
- 启动参数 --fake 时使用，方便演示界面。
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

from ..models import Account, ProductSource
from .api import AutomationError, LogFn, NotLoggedInError


class FakeAutomationService:
    def __init__(self, log: LogFn, delay: float = 0.3) -> None:
        self._log = log
        self._delay = delay
        self._pool: ThreadPoolExecutor | None = None
        self._open: set[str] = set()
        self._products: dict[str, list[str]] = {}
        self._popup: dict[str, threading.Event] = {}

    def start(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fake-automation")

    def shutdown(self) -> None:
        for ev in self._popup.values():
            ev.set()
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)

    def _submit(self, fn, *args):  # type: ignore[no-untyped-def]
        if self._pool is None:
            raise RuntimeError("先调用 start()")
        return self._pool.submit(fn, *args)

    def _need_open(self, account_id: str) -> None:
        if account_id not in self._open:
            raise NotLoggedInError("请先点击“打开巨量百应”并扫码登录")

    def _range(self, start: int, end: int) -> range:
        if start < 1 or end < start:
            raise AutomationError(f"序号范围不对：{start} 到 {end}")
        return range(start, end + 1)

    # ---- 账号 ----
    def open_account(self, account: Account) -> Future[None]:
        def run() -> None:
            time.sleep(self._delay)
            self._open.add(account.id)
            self._products.setdefault(account.id, [])
            self._log(f"[模拟] 已用{account.browser.label}打开巨量百应：{account.name}")

        return self._submit(run)

    def close_account(self, account_id: str) -> Future[None]:
        def run() -> None:
            self._open.discard(account_id)
            self._log("[模拟] 已关闭浏览器")

        return self._submit(run)

    def is_logged_in(self, account_id: str) -> Future[bool]:
        return self._submit(lambda: account_id in self._open)

    def set_browser_hidden(self, account_id: str, hidden: bool) -> Future[None]:
        return self._submit(lambda: self._log(f"[模拟] {'隐藏' if hidden else '显示'}网页"))

    def clear_cache(self, account_id: str) -> Future[None]:
        def run() -> None:
            self._open.discard(account_id)
            self._log("[模拟] 已清理缓存（保留登录）")

        return self._submit(run)

    # ---- 商品 ----
    def add_live_products(self, account_id: str, source: ProductSource, start: int, end: int) -> Future[int]:
        def run() -> int:
            self._need_open(account_id)
            r = self._range(start, end)
            time.sleep(self._delay)
            items = self._products[account_id]
            items.extend(f"{source.label}-商品{i}" for i in r)
            self._log(f"[模拟] 从{source.label}添加第 {start}~{end} 个商品，共 {len(r)} 个")
            return len(r)

        return self._submit(run)

    def remove_live_products(self, account_id: str, start: int, end: int) -> Future[int]:
        def run() -> int:
            self._need_open(account_id)
            self._range(start, end)
            items = self._products[account_id]
            before = len(items)
            del items[start - 1 : end]
            n = before - len(items)
            self._log(f"[模拟] 删除直播商品 {n} 个")
            return n

        return self._submit(run)

    def set_selling_point(self, account_id: str, start: int, end: int, text: str) -> Future[int]:
        def run() -> int:
            self._need_open(account_id)
            r = self._range(start, end)
            self._log(f"[模拟] 给第 {start}~{end} 个商品设置卖点：{text}")
            return len(r)

        return self._submit(run)

    def explain_product(self, account_id: str, index: int) -> Future[None]:
        def run() -> None:
            self._need_open(account_id)
            self._log(f"[模拟] 讲解第 {index} 个商品")

        return self._submit(run)

    def start_auto_popup(self, account_id: str, indices: list[int], interval_sec: int) -> Future[None]:
        def run() -> None:
            self._need_open(account_id)
            if not indices or interval_sec < 1:
                raise AutomationError("请设置要弹讲解的商品序号和间隔")
            old = self._popup.pop(account_id, None)
            if old:
                old.set()
            stop = threading.Event()
            self._popup[account_id] = stop

            def loop() -> None:
                i = 0
                while not stop.is_set():
                    self._log(f"[模拟] 自动弹讲解：第 {indices[i % len(indices)]} 个商品")
                    i += 1
                    stop.wait(interval_sec)

            threading.Thread(target=loop, daemon=True, name="fake-popup").start()
            self._log(f"[模拟] 开始自动弹讲解，每 {interval_sec} 秒一个")

        return self._submit(run)

    def stop_auto_popup(self, account_id: str) -> Future[None]:
        def run() -> None:
            ev = self._popup.pop(account_id, None)
            if ev:
                ev.set()
                self._log("[模拟] 已停止自动弹讲解")

        return self._submit(run)

    def is_auto_popup_running(self, account_id: str) -> bool:
        ev = self._popup.get(account_id)
        return ev is not None and not ev.is_set()
