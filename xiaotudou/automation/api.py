"""界面（A）与浏览器自动化（B）之间的接口约定。

规则：
- 界面只依赖这里的 AutomationService 协议，不直接 import Playwright。
- 所有操作方法立即返回 concurrent.futures.Future，真正的工作在 B 的后台线程里做，界面不能卡。
- log 回调会在后台线程里被调用，界面要用 Qt 信号转回主线程再显示。
- 商品序号一律从 1 开始，区间两端都包含（start=1, end=3 表示第 1、2、3 个）。
- 失败时 Future 里放下面定义的异常，message 写给用户看的中文。
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
from typing import Protocol

from ..features.popup import PopupPlan
from ..features.reply import ReplyGroup
from ..features.sorting import SortPlan
from ..features.speech import SpeechGroup
from ..models import Account, ProductSource

LogFn = Callable[[str], None]


class AutomationError(Exception):
    """自动化操作失败的基类，str(e) 是给用户看的中文说明。"""


class NotLoggedInError(AutomationError):
    """账号还没登录巨量百应（需要用户在打开的浏览器里扫码登录）。"""


class PageChangedError(AutomationError):
    """页面上找不到需要的按钮或元素，通常是抖音改版了，需要更新 selectors.json。"""


class BrowserNotFoundError(AutomationError):
    """本机没有安装所选的浏览器（Chrome 或 Edge）。"""


class AutomationService(Protocol):
    def start(self) -> None:
        """启动后台线程。程序启动时调用一次。"""

    def shutdown(self) -> None:
        """关闭所有浏览器并停止后台线程。程序退出时调用，必须在 10 秒内返回。"""

    # ---- 账号 / 浏览器 ----
    def open_account(self, account: Account) -> Future[None]:
        """用该账号自己的配置目录启动浏览器并打开巨量百应直播中控台。已打开则把窗口切到前台。"""

    def close_account(self, account_id: str) -> Future[None]:
        """关闭该账号的浏览器。"""

    def is_logged_in(self, account_id: str) -> Future[bool]:
        """该账号的浏览器是否已登录巨量百应。浏览器没打开时返回 False。"""

    def set_browser_hidden(self, account_id: str, hidden: bool) -> Future[None]:
        """隐藏网页 / 显示网页（把窗口移出屏幕或移回来）。"""

    def clear_cache(self, account_id: str) -> Future[None]:
        """关闭浏览器并清空缓存，但保留登录状态（cookies）。"""

    # ---- 直播商品 ----
    def add_live_products(self, account_id: str, source: ProductSource, start: int, end: int) -> Future[int]:
        """从指定来源把第 start~end 个商品添加到直播间，返回实际添加的数量。"""

    def remove_live_products(self, account_id: str, start: int, end: int) -> Future[int]:
        """删除直播间商品列表中第 start~end 个商品，返回实际删除的数量。"""

    def set_selling_point(self, account_id: str, start: int, end: int, text: str) -> Future[int]:
        """给直播间第 start~end 个商品设置卖点文案，返回设置成功的数量。"""

    def explain_product(self, account_id: str, index: int) -> Future[None]:
        """对直播间第 index 个商品点“讲解”（弹窗）。"""

    def start_auto_popup(self, account_id: str, indices: list[int], interval_sec: int) -> Future[None]:
        """按顺序循环对 indices 里的商品点讲解，每隔 interval_sec 秒一个，直到 stop_auto_popup。
        Future 在循环成功开始后就完成，不等循环结束。重复调用会替换旧的循环。"""

    def stop_auto_popup(self, account_id: str) -> Future[None]:
        """停止自动弹讲解。没有在跑也算成功。"""

    def is_auto_popup_running(self, account_id: str) -> bool:
        """同步方法，界面刷新按钮状态用，必须立刻返回。"""

    def start_popup_plan(self, account_id: str, plan: PopupPlan) -> Future[None]:
        """按弹窗计划（单品弹窗 / 循环弹窗 / 自动过品）循环弹商品，直到 stop_auto_popup。
        和 start_auto_popup 共用同一个开关：一个账号同时只跑一个弹窗计划，重复调用会替换旧的。
        商品已经在讲解中时，会先取消讲解再重新讲解，让观众端重新弹出商品卡。"""

    def popup_description(self, account_id: str) -> str:
        """同步方法：正在运行的弹窗计划的一句话说明，没在跑返回空字符串。"""

    # ---- 商品自动排序 ----
    def start_auto_sort(self, account_id: str, plan: SortPlan) -> Future[None]:
        """立刻排一次序，然后按 plan 的刷新间隔反复排序，直到 stop_auto_sort。
        Future 在第一次排序完成后完成（第一次失败就放异常，不会进入循环）。"""

    def stop_auto_sort(self, account_id: str) -> Future[None]:
        """停止自动排序。没有在跑也算成功。"""

    def is_auto_sort_running(self, account_id: str) -> bool:
        """同步方法，必须立刻返回。"""

    # ---- 关键词自动回复（文字客服）----
    def start_auto_reply(self, account_id: str, group: ReplyGroup) -> Future[None]:
        """开始盯评论区，按话术组自动回复。开始前已有的评论不回复。重复调用会替换旧的。"""

    def stop_auto_reply(self, account_id: str) -> Future[None]:
        """停止自动回复。没有在跑也算成功。"""

    def is_auto_reply_running(self, account_id: str) -> bool:
        """同步方法，必须立刻返回。"""

    # ---- 自动文字场控 ----
    def start_auto_speech(self, account_id: str, group: SpeechGroup) -> Future[None]:
        """按话术组的节奏在直播间发评论。Future 在循环开始后就完成。重复调用会替换旧的。"""

    def stop_auto_speech(self, account_id: str) -> Future[None]:
        """停止自动场控。没有在跑也算成功。"""

    def is_auto_speech_running(self, account_id: str) -> bool:
        """同步方法，必须立刻返回。"""
