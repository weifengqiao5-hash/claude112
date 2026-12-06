"""商品弹窗计划：单品弹窗、循环弹窗、自动过品，最后都变成“按顺序弹哪些商品、每个弹几次、间隔多久”。"""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

MIN_POPUP_SEC = 3  # 弹窗间隔下限，太快没有意义，也容易被平台提醒
MAX_POPUP_SEC = 3600


class PopupMode(StrEnum):
    SINGLE = "single"  # 单品弹窗：反复弹同一个商品
    LOOP = "loop"  # 循环弹窗：从第 X 个到第 Y 个依次弹
    SEQUENCE = "sequence"  # 自动过品：按填写的序号依次弹

    @property
    def label(self) -> str:
        return {"single": "单品弹窗", "loop": "循环弹窗", "sequence": "自动过品"}[self.value]


@dataclass
class PopupPlan:
    mode: PopupMode
    indices: list[int]
    repeat: int = 1  # 每个商品连续弹几次再换下一个
    min_sec: int = 8
    max_sec: int = 8

    def validate(self) -> None:
        """不合理时抛 ValueError，信息直接给用户看。"""
        if not self.indices:
            raise ValueError("请填写要弹窗的商品序号。")
        if any(i < 1 for i in self.indices):
            raise ValueError("商品序号从 1 开始。")
        if self.repeat < 1:
            raise ValueError("每个商品至少弹 1 次。")
        if self.min_sec < MIN_POPUP_SEC:
            raise ValueError(f"弹窗间隔不能少于 {MIN_POPUP_SEC} 秒。")
        if self.max_sec < self.min_sec:
            raise ValueError("弹窗间隔的最大值不能小于最小值。")
        if self.max_sec > MAX_POPUP_SEC:
            raise ValueError(f"弹窗间隔不能超过 {MAX_POPUP_SEC} 秒。")

    def describe(self) -> str:
        gap = f"{self.min_sec}" if self.min_sec == self.max_sec else f"{self.min_sec}-{self.max_sec}"
        shown = " ".join(map(str, self.indices[:8])) + (" …" if len(self.indices) > 8 else "")
        times = f"，每个弹 {self.repeat} 次" if self.repeat > 1 else ""
        return f"{self.mode.label}：商品 {shown}，每 {gap} 秒一次{times}"

    def next_delay(self, rng: random.Random | None = None) -> float:
        return float((rng or random).randint(self.min_sec, self.max_sec))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["mode"] = self.mode.value
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> PopupPlan:
        return PopupPlan(
            mode=PopupMode(d.get("mode", PopupMode.SEQUENCE.value)),
            indices=[int(i) for i in d.get("indices", [])],
            repeat=int(d.get("repeat", 1)),
            min_sec=int(d.get("min_sec", 8)),
            max_sec=int(d.get("max_sec", 8)),
        )

    @staticmethod
    def single(index: int, min_sec: int, max_sec: int) -> PopupPlan:
        return PopupPlan(PopupMode.SINGLE, [index], 1, min_sec, max_sec)

    @staticmethod
    def loop(start: int, end: int, repeat: int, min_sec: int, max_sec: int) -> PopupPlan:
        if start < 1 or end < start:
            raise ValueError("循环弹窗的序号范围不对：起点要从 1 开始，且不能大于终点。")
        return PopupPlan(PopupMode.LOOP, list(range(start, end + 1)), repeat, min_sec, max_sec)

    @staticmethod
    def sequence(indices: list[int], repeat: int, min_sec: int, max_sec: int) -> PopupPlan:
        return PopupPlan(PopupMode.SEQUENCE, list(indices), repeat, min_sec, max_sec)


@dataclass
class PopupCursor:
    """记录弹到哪里了：第几个商品、这个商品已经弹了几次。"""

    plan: PopupPlan
    position: int = 0
    shots: int = 0
    history: list[int] = field(default_factory=list)

    def current(self) -> int:
        return self.plan.indices[self.position % len(self.plan.indices)]

    def advance(self) -> None:
        self.shots += 1
        if self.shots >= self.plan.repeat:
            self.shots = 0
            self.position = (self.position + 1) % len(self.plan.indices)
