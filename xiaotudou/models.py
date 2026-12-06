"""数据模型：所有模块共用。修改这里的字段需要同步修改 docs/ARCHITECTURE.md。"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class BrowserKind(StrEnum):
    """账号使用哪个本机浏览器。两者都用 Playwright 的 channel 启动，无需额外下载浏览器。"""

    CHROME = "chrome"  # 谷歌浏览器（推荐，多开时每个账号独立配置目录）
    EDGE = "msedge"  # Windows 自带的 Edge，没装 Chrome 时用

    @property
    def label(self) -> str:
        return {"chrome": "谷歌浏览器", "msedge": "Edge 浏览器"}[self.value]


class ProductSource(StrEnum):
    """添加直播商品时的商品来源，对应巨量百应“添加商品”弹窗里的分类。"""

    SELECTION_CART = "selection_cart"  # 选品车
    RECENT = "recent"  # 最近添加的全部商品
    SHOWCASE = "showcase"  # 橱窗商品

    @property
    def label(self) -> str:
        return {
            "selection_cart": "选品车",
            "recent": "最近添加的全部商品",
            "showcase": "橱窗商品",
        }[self.value]


@dataclass
class Account:
    """一个直播账号。浏览器登录状态保存在 profiles/<id>/ 目录里，不保存密码。"""

    id: str
    name: str
    browser: BrowserKind = BrowserKind.CHROME
    note: str = ""

    @staticmethod
    def new(name: str, browser: BrowserKind = BrowserKind.CHROME) -> Account:
        return Account(id=uuid.uuid4().hex[:12], name=name, browser=browser)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["browser"] = self.browser.value
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Account:
        return Account(
            id=str(d["id"]),
            name=str(d.get("name", "")),
            browser=BrowserKind(d.get("browser", BrowserKind.CHROME.value)),
            note=str(d.get("note", "")),
        )


@dataclass
class Settings:
    """全局设置，保存在 settings.json。新增字段必须给默认值，保证旧文件能读。"""

    last_account_id: str | None = None
    auto_popup_interval_sec: int = 60  # 自动弹讲解的间隔（秒）
    auto_popup_indices: list[int] = field(default_factory=list)  # 自动弹讲解的商品序号（从 1 开始）
    hide_browser: bool = False  # 隐藏网页（浏览器窗口移到屏幕外）
    # 下面几项保存各功能页面上填的内容，结构见 xiaotudou/features 里对应的 to_dict()
    popup_form: dict[str, Any] = field(default_factory=dict)  # 商品弹窗页（单品 / 循环 / 自动过品）
    sort_plan: dict[str, Any] = field(default_factory=dict)  # 商品自动排序（SortPlan）
    reply_groups: list[dict[str, Any]] = field(default_factory=list)  # 文字客服话术组（ReplyGroup）
    reply_group_index: int = 0
    speech_groups: list[dict[str, Any]] = field(default_factory=list)  # 场控话术组（SpeechGroup）
    speech_group_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Settings:
        s = Settings()
        for k, v in d.items():
            if hasattr(s, k):
                setattr(s, k, v)
        return s
