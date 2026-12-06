"""关键词自动回复（文字客服）：根据评论区的问题找到对应话术。

两张话术表：
- 单个关键词匹配：关键词用空格隔开，评论里出现任意一个就回复；
- 全部关键词匹配：评论里要同时出现所有关键词才回复（优先级更高，因为更精确）。
回复后可以顺带弹出指定序号的商品。
"""

from __future__ import annotations

import random
import re
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any

MIN_REPLY_PAUSE_SEC = 30  # 回复后至少停歇这么久，发言太频繁容易被屏蔽
REPLY_MAX_LEN = 43  # 每句话术的字数上限（回复时可能还要加上 @昵称）
GROUP_COUNT = 5


def split_keywords(text: str) -> list[str]:
    return [w for w in re.split(r"[\s,，、|]+", text.strip()) if w]


@dataclass
class ReplyRule:
    keywords: str = ""  # 用空格隔开的多个关键词
    reply: str = ""
    popup_index: int | None = None  # 回复后弹哪个商品，None 表示不弹

    def words(self) -> list[str]:
        return split_keywords(self.keywords)

    def is_empty(self) -> bool:
        return not self.words() or not self.reply.strip()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> ReplyRule:
        raw = d.get("popup_index")
        try:
            popup = int(raw) if raw not in (None, "") else None
        except (TypeError, ValueError):
            popup = None
        return ReplyRule(str(d.get("keywords", "")), str(d.get("reply", "")), popup)


@dataclass
class ReplyGroup:
    name: str = "客服组1"
    any_rules: list[ReplyRule] = field(default_factory=list)  # 单个关键词匹配
    all_rules: list[ReplyRule] = field(default_factory=list)  # 全部关键词匹配
    pause_min: int = 30
    pause_max: int = 60
    block_repeat: bool = True  # 同一个人重复问同样的问题只回一次
    mention_user: bool = False  # 回复前加“@昵称”，昵称只露第一个字，其余打码

    def rules(self) -> list[ReplyRule]:
        return [r for r in (*self.all_rules, *self.any_rules) if not r.is_empty()]

    def validate(self) -> None:
        if not self.rules():
            raise ValueError("话术表是空的，请至少填一行关键词和回复。")
        if self.pause_min < MIN_REPLY_PAUSE_SEC:
            raise ValueError(f"回复后停歇时间不能少于 {MIN_REPLY_PAUSE_SEC} 秒，发言太频繁容易被屏蔽。")
        if self.pause_max < self.pause_min:
            raise ValueError("停歇时间的最大值不能小于最小值。")
        for rule in self.rules():
            if len(rule.reply) > REPLY_MAX_LEN:
                raise ValueError(
                    f"话术“{rule.reply[:10]}…”有 {len(rule.reply)} 个字，"
                    f"超过了 {REPLY_MAX_LEN} 个字，请删减。"
                )
            if rule.popup_index is not None and rule.popup_index < 1:
                raise ValueError("弹窗序号从 1 开始，不弹窗请留空。")

    def match(self, comment: str) -> ReplyRule | None:
        """先查“全部关键词匹配”，再查“单个关键词匹配”，按表格顺序取第一条。"""
        text = comment.lower()
        for rule in self.all_rules:
            words = rule.words()
            if not rule.is_empty() and all(w.lower() in text for w in words):
                return rule
        for rule in self.any_rules:
            words = rule.words()
            if not rule.is_empty() and any(w.lower() in text for w in words):
                return rule
        return None

    def next_pause(self, rng: random.Random | None = None) -> float:
        return float((rng or random).randint(self.pause_min, self.pause_max))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "any_rules": [r.to_dict() for r in self.any_rules],
            "all_rules": [r.to_dict() for r in self.all_rules],
            "pause_min": self.pause_min,
            "pause_max": self.pause_max,
            "block_repeat": self.block_repeat,
            "mention_user": self.mention_user,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> ReplyGroup:
        return ReplyGroup(
            name=str(d.get("name", "客服组1")),
            any_rules=[ReplyRule.from_dict(r) for r in d.get("any_rules", []) if isinstance(r, dict)],
            all_rules=[ReplyRule.from_dict(r) for r in d.get("all_rules", []) if isinstance(r, dict)],
            pause_min=int(d.get("pause_min", 30)),
            pause_max=int(d.get("pause_max", 60)),
            block_repeat=bool(d.get("block_repeat", True)),
            mention_user=bool(d.get("mention_user", False)),
        )


def default_reply_groups() -> list[ReplyGroup]:
    """第一组带几条示例话术，其余为空。示例只做参考，请按自己的直播内容修改。"""
    groups = [ReplyGroup(name=f"客服组{i}") for i in range(1, GROUP_COUNT + 1)]
    groups[0].any_rules = [
        ReplyRule("拍了 已拍", "好的，已经给你备注了，尽快安排发货"),
        ReplyRule("怎么买 怎么拍", "点下方小黄车，喜欢的直接拍就可以"),
        ReplyRule("什么码 尺码", "链接里有尺码表，可以对照一下"),
    ]
    return groups


def mask_name(name: str) -> str:
    """昵称只露第一个字，其余打码：张三丰 -> 张***。"""
    name = name.strip()
    return f"{name[0]}***" if name else ""


def compose_reply(rule: ReplyRule, nickname: str, mention: bool) -> str:
    if mention and nickname.strip():
        return f"@{mask_name(nickname)} {rule.reply}"
    return rule.reply


@dataclass
class Comment:
    nickname: str
    content: str

    def signature(self) -> str:
        return f"{self.nickname}\u0000{self.content}"


class ReplyState:
    """一个账号的自动回复运行状态：哪些评论看过、什么时候可以再回复、回过谁。"""

    def __init__(self, group: ReplyGroup, clock: Any = time.monotonic) -> None:
        self.group = group
        self._clock = clock
        self.seen: deque[str] = deque(maxlen=400)
        self._seen_set: set[str] = set()
        self.answered: dict[str, float] = {}  # “昵称+规则” -> 回复时间
        self.sent: deque[str] = deque(maxlen=50)  # 自己发出的话术，避免回复自己
        self.pause_until = 0.0
        self.primed = False

    def _remember(self, sig: str) -> None:
        if len(self.seen) == self.seen.maxlen:
            self._seen_set.discard(self.seen[0])
        self.seen.append(sig)
        self._seen_set.add(sig)

    def new_comments(self, comments: list[Comment]) -> list[Comment]:
        """返回还没处理过的评论。第一次调用只记住已有评论，不回复开播前的旧评论。"""
        fresh = []
        for c in comments:
            sig = c.signature()
            if sig in self._seen_set:
                continue
            self._remember(sig)
            fresh.append(c)
        if not self.primed:
            self.primed = True
            return []
        return fresh

    def pick(self, comments: list[Comment]) -> tuple[Comment, ReplyRule] | None:
        """在新评论里找第一条需要回复的。停歇期间返回 None（评论照样记为已看过）。"""
        if self._clock() < self.pause_until:
            return None
        for c in comments:
            if c.content.strip() in self.sent:
                continue
            rule = self.group.match(c.content)
            if rule is None:
                continue
            key = f"{c.nickname}\u0000{rule.reply}"
            if self.group.block_repeat and key in self.answered:
                continue
            return c, rule
        return None

    def mark_replied(self, comment: Comment, rule: ReplyRule, text: str) -> None:
        self.answered[f"{comment.nickname}\u0000{rule.reply}"] = self._clock()
        self.sent.append(text.strip())
        self.sent.append(rule.reply.strip())
        self.pause_until = self._clock() + self.group.next_pause()
