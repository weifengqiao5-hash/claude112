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

from ..features.popup import PopupCursor, PopupPlan
from ..features.reply import ReplyGroup
from ..features.sorting import SortPlan
from ..features.speech import SpeechGroup, SpeechState, render
from ..models import Account, ProductSource
from .api import AutomationError, LogFn, NotLoggedInError


class FakeAutomationService:
    def __init__(self, log: LogFn, delay: float = 0.3) -> None:
        self._log = log
        self._delay = delay
        self._pool: ThreadPoolExecutor | None = None
        self._open: set[str] = set()
        self._products: dict[str, list[str]] = {}
        self._loops: dict[tuple[str, str], threading.Event] = {}
        self._labels: dict[tuple[str, str], str] = {}

    def start(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fake-automation")

    def shutdown(self) -> None:
        for ev in self._loops.values():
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
            for key in [key for key in self._loops if key[1] == account_id]:
                self._loops.pop(key).set()
                self._labels.pop(key, None)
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

    # ---- 循环任务（弹窗 / 排序 / 自动回复 / 场控）----
    def _start_loop(self, kind: str, account_id: str, label: str, tick, first_delay: float = 0.0) -> None:
        """在后台线程里每隔 tick() 返回的秒数打一条日志，直到停止。"""
        key = (kind, account_id)
        old = self._loops.pop(key, None)
        if old:
            old.set()
        stop = threading.Event()
        self._loops[key] = stop

        def loop() -> None:
            stop.wait(first_delay)
            while not stop.is_set():
                stop.wait(tick())

        threading.Thread(target=loop, daemon=True, name=f"fake-{kind}").start()
        self._labels[key] = label

    def _stop_loop(self, kind: str, account_id: str, message: str) -> Future[None]:
        def run() -> None:
            ev = self._loops.pop((kind, account_id), None)
            self._labels.pop((kind, account_id), None)
            if ev:
                ev.set()
                self._log(message)

        return self._submit(run)

    def _running(self, kind: str, account_id: str) -> bool:
        ev = self._loops.get((kind, account_id))
        return ev is not None and not ev.is_set()

    def start_auto_popup(self, account_id: str, indices: list[int], interval_sec: int) -> Future[None]:
        if not indices or interval_sec < 1:
            return self._submit(self._raise, AutomationError("请设置要弹讲解的商品序号和间隔"))
        # 旧接口允许 1 秒间隔，不套用新弹窗计划的下限
        plan = PopupPlan.sequence(indices, 1, interval_sec, interval_sec)
        return self._popup(account_id, plan, check=False)

    @staticmethod
    def _raise(error: Exception) -> None:
        raise error

    def start_popup_plan(self, account_id: str, plan: PopupPlan) -> Future[None]:
        return self._popup(account_id, plan, check=True)

    def _popup(self, account_id: str, plan: PopupPlan, check: bool) -> Future[None]:
        def run() -> None:
            self._need_open(account_id)
            try:
                if check:
                    plan.validate()
            except ValueError as exc:
                raise AutomationError(str(exc)) from exc
            cursor = PopupCursor(plan)

            def tick() -> float:
                self._log(f"[模拟] {plan.mode.label}：第 {cursor.current()} 个商品")
                cursor.advance()
                return plan.next_delay()

            self._start_loop("popup", account_id, plan.describe(), tick)
            self._log(f"[模拟] 开始{plan.describe()}")

        return self._submit(run)

    def stop_auto_popup(self, account_id: str) -> Future[None]:
        return self._stop_loop("popup", account_id, "[模拟] 已停止商品弹窗")

    def is_auto_popup_running(self, account_id: str) -> bool:
        return self._running("popup", account_id)

    def popup_description(self, account_id: str) -> str:
        return self._labels.get(("popup", account_id), "") if self._running("popup", account_id) else ""

    def start_auto_sort(self, account_id: str, plan: SortPlan) -> Future[None]:
        def run() -> None:
            self._need_open(account_id)
            try:
                plan.validate()
            except ValueError as exc:
                raise AutomationError(str(exc)) from exc

            def tick() -> float:
                self._log(f"[模拟] 自动排序：{plan.key.label}")
                return float(plan.min_sec)

            self._log(f"[模拟] 自动排序：{plan.key.label}，共 {len(self._products[account_id])} 个商品")
            self._start_loop("sort", account_id, plan.key.label, tick, first_delay=plan.min_sec)

        return self._submit(run)

    def stop_auto_sort(self, account_id: str) -> Future[None]:
        return self._stop_loop("sort", account_id, "[模拟] 已停止自动排序")

    def is_auto_sort_running(self, account_id: str) -> bool:
        return self._running("sort", account_id)

    def start_auto_reply(self, account_id: str, group: ReplyGroup) -> Future[None]:
        def run() -> None:
            self._need_open(account_id)
            try:
                group.validate()
            except ValueError as exc:
                raise AutomationError(str(exc)) from exc
            self._start_loop("reply", account_id, group.name, lambda: 3.0)
            self._log(f"[模拟] 开始智能客服（{group.name}，共 {len(group.rules())} 条话术）")

        return self._submit(run)

    def stop_auto_reply(self, account_id: str) -> Future[None]:
        return self._stop_loop("reply", account_id, "[模拟] 已停止智能客服")

    def is_auto_reply_running(self, account_id: str) -> bool:
        return self._running("reply", account_id)

    def start_auto_speech(self, account_id: str, group: SpeechGroup) -> Future[None]:
        def run() -> None:
            self._need_open(account_id)
            try:
                group.validate()
            except ValueError as exc:
                raise AutomationError(str(exc)) from exc
            state = SpeechState(group)

            def tick() -> float:
                if state.due():
                    self._log(f"[模拟] 场控发言：{render(state.next_line(), online='128', rng=state.rng)}")
                    state.schedule_next()
                return max(0.5, state.next_due - time.monotonic())

            self._start_loop("speech", account_id, group.name, tick)
            self._log(f"[模拟] 开始自动场控（{group.name}）")

        return self._submit(run)

    def stop_auto_speech(self, account_id: str) -> Future[None]:
        return self._stop_loop("speech", account_id, "[模拟] 已停止自动场控")

    def is_auto_speech_running(self, account_id: str) -> bool:
        return self._running("speech", account_id)
