"""自动文字场控：按设定的节奏在直播间发评论。

话术里可以用：
- 变量词，用 {} 包起来：{时间} {人数} {年} {月} {日} {星期}
- 多选词，用【】包起来，选项之间用空格或 # 隔开，每次随机取一个：【宝宝们 家人们 朋友们】
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

MIN_SPEECH_SEC = 30  # 发言频率下限
SPEECH_MAX_LEN = 50
GROUP_COUNT = 5
VARIABLES = ("时间", "人数", "年", "月", "日", "星期")
_WEEKDAYS = "一二三四五六日"
_VAR = re.compile(r"\{(时间|人数|年|月|日|星期)\}")
_CHOICE = re.compile(r"【([^】]*)】")


class SpeechOrder(StrEnum):
    SEQUENTIAL = "sequential"
    SHUFFLE = "shuffle"

    @property
    def label(self) -> str:
        return {"sequential": "按顺序", "shuffle": "随机打乱"}[self.value]


@dataclass
class SpeechGroup:
    name: str = "场控组1"
    lines: list[str] = field(default_factory=list)
    freq_min: int = 60  # 两次发言间隔（秒）
    freq_max: int = 90
    work_min: int = 10  # 连续发言多少分钟后休息
    work_max: int = 10
    rest_min: int = 0  # 休息多少分钟，0 表示不休息
    rest_max: int = 0
    order: SpeechOrder = SpeechOrder.SHUFFLE

    def clean_lines(self) -> list[str]:
        return [line.strip() for line in self.lines if line.strip()]

    def validate(self) -> None:
        lines = self.clean_lines()
        if not lines:
            raise ValueError("场控话术是空的，请一行写一句话。")
        if self.freq_min < MIN_SPEECH_SEC:
            raise ValueError(f"发言频率不能少于 {MIN_SPEECH_SEC} 秒一次，发言太快容易被屏蔽。")
        if self.freq_max < self.freq_min:
            raise ValueError("发言频率的最大值不能小于最小值。")
        if self.work_min < 1 or self.work_max < self.work_min:
            raise ValueError("每次发言时长至少 1 分钟，且最大值不能小于最小值。")
        if self.rest_min < 0 or self.rest_max < self.rest_min:
            raise ValueError("休息时间不能是负数，且最大值不能小于最小值。")
        for line in lines:
            problem = check_line(line)
            if problem:
                raise ValueError(problem)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["order"] = self.order.value
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> SpeechGroup:
        g = SpeechGroup()
        for k in ("name",):
            if k in d:
                setattr(g, k, str(d[k]))
        g.lines = [str(x) for x in d.get("lines", [])]
        for k in ("freq_min", "freq_max", "work_min", "work_max", "rest_min", "rest_max"):
            if k in d:
                setattr(g, k, int(d[k]))
        try:
            g.order = SpeechOrder(d.get("order", SpeechOrder.SHUFFLE.value))
        except ValueError:
            g.order = SpeechOrder.SHUFFLE
        return g


def default_speech_groups() -> list[SpeechGroup]:
    groups = [SpeechGroup(name=f"场控组{i}") for i in range(1, GROUP_COUNT + 1)]
    groups[0].lines = [
        "欢迎【宝宝们 家人们】来到直播间，喜欢的点点关注",
        "现在是{时间}，下单的记得备注尺码",
        "有问题直接打在公屏上，主播会一一回复",
    ]
    return groups


def check_line(line: str) -> str | None:
    """检查一句话术，有问题返回给用户看的说明。按最长的可能结果计算字数。"""
    if line.count("【") != line.count("】"):
        return f"话术“{line[:12]}…”里的【】没有配对。"
    longest = render(line, now=datetime(2026, 12, 31, 23, 59), online="99999", rng=_LongestChoice())
    if len(longest) > SPEECH_MAX_LEN:
        return f"话术“{line[:12]}…”最长会有 {len(longest)} 个字，超过了 {SPEECH_MAX_LEN} 个字，请删减。"
    return None


class _LongestChoice:
    """check_line 用：多选词总是选最长的那个。"""

    def choice(self, options: list[str]) -> str:
        return max(options, key=len)


def _choices(body: str) -> list[str]:
    return [w for w in re.split(r"[\s#]+", body.strip()) if w]


def uses_online(line: str) -> bool:
    return "{人数}" in line


def render(line: str, *, now: datetime | None = None, online: str | None = None, rng: Any = None) -> str:
    """把一句话术里的变量词、多选词换成实际内容。读不到在线人数时，{人数} 换成“很多”。"""
    now = now or datetime.now()
    rng = rng or random

    def var(m: re.Match[str]) -> str:
        name = m[1]
        if name == "时间":
            return f"{now:%H:%M}"
        if name == "人数":
            return online if online else "很多"
        if name == "年":
            return str(now.year)
        if name == "月":
            return str(now.month)
        if name == "日":
            return str(now.day)
        return _WEEKDAYS[now.weekday()]

    def choice(m: re.Match[str]) -> str:
        options = _choices(m[1])
        return rng.choice(options) if options else ""

    return _VAR.sub(var, _CHOICE.sub(choice, line)).strip()


class SpeechState:
    """一个账号的场控运行状态：下一句说什么、什么时候说、什么时候休息。"""

    def __init__(
        self,
        group: SpeechGroup,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self.group = group
        self.lines = group.clean_lines()
        self._clock = clock
        self._rng = rng or random.Random()
        self._queue: list[str] = []
        now = clock()
        self.next_due = now
        self.work_until = now + self._minutes(group.work_min, group.work_max)
        self.resting = False

    def _minutes(self, low: int, high: int) -> float:
        return self._rng.randint(low, high) * 60.0

    def next_line(self) -> str:
        if not self._queue:
            self._queue = list(self.lines)
            if self.group.order is SpeechOrder.SHUFFLE:
                self._rng.shuffle(self._queue)
        return self._queue.pop(0)

    def due(self) -> bool:
        """到点该发言了就返回 True；同时处理“发言一阵、休息一阵”的切换。"""
        now = self._clock()
        if now < self.next_due:
            return False
        if self.resting:
            self.resting = False
            self.work_until = now + self._minutes(self.group.work_min, self.group.work_max)
            return True
        if now >= self.work_until and self.group.rest_max > 0:
            rest = self._minutes(self.group.rest_min, self.group.rest_max)
            if rest > 0:
                self.resting = True
                self.next_due = now + rest
                return False
            self.work_until = now + self._minutes(self.group.work_min, self.group.work_max)
        return True

    def schedule_next(self) -> None:
        self.next_due = self._clock() + self._rng.randint(self.group.freq_min, self.group.freq_max)

    @property
    def rng(self) -> random.Random:
        return self._rng
