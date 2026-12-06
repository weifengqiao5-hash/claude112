"""商品自动排序：从商品卡片文字里解析价格、点击率等数据，算出目标顺序，再换算成“依次置顶哪些商品”。

做法说明：巨量百应中控台的商品可以“置顶”。把目标顺序从最后一个往前依次置顶，最终顺序就是目标顺序；
为了少点几次，只置顶真正需要挪动的那一段。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

MIN_SORT_SEC = 60


class SortKey(StrEnum):
    PRICE_ASC = "price_asc"
    CLICK_RATE_DESC = "click_rate_desc"
    SALES_DESC = "sales_desc"
    CONVERSION_DESC = "conversion_desc"

    @property
    def label(self) -> str:
        return {
            "price_asc": "按商品价格从低到高",
            "click_rate_desc": "按曝光点击率从高到低",
            "sales_desc": "按商品销售额从高到低",
            "conversion_desc": "按曝光成交率从高到低",
        }[self.value]

    @property
    def metric(self) -> str:
        """selectors.json 里 live_products.metrics 下对应的名字。"""
        return {
            "price_asc": "price",
            "click_rate_desc": "click_rate",
            "sales_desc": "sales",
            "conversion_desc": "conversion",
        }[self.value]

    @property
    def descending(self) -> bool:
        return self is not SortKey.PRICE_ASC


@dataclass
class SortPlan:
    key: SortKey = SortKey.CLICK_RATE_DESC
    locked: list[int] = field(default_factory=list)  # 位置不变的商品序号（从 1 开始）
    min_sec: int = 300
    max_sec: int = 300

    def validate(self) -> None:
        if self.min_sec < MIN_SORT_SEC:
            raise ValueError(f"排序刷新间隔不能少于 {MIN_SORT_SEC} 秒。")
        if self.max_sec < self.min_sec:
            raise ValueError("排序刷新间隔的最大值不能小于最小值。")
        if any(i < 1 for i in self.locked):
            raise ValueError("锁定的商品序号从 1 开始。")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key.value
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> SortPlan:
        return SortPlan(
            key=SortKey(d.get("key", SortKey.CLICK_RATE_DESC.value)),
            locked=[int(i) for i in d.get("locked", [])],
            min_sec=int(d.get("min_sec", 300)),
            max_sec=int(d.get("max_sec", 300)),
        )


@dataclass
class ProductInfo:
    """直播间里的一个商品。key 用来在重新排列后再次找到它（通常是商品标题）。"""

    key: str
    metrics: dict[str, float | None] = field(default_factory=dict)


_NUMBER = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万|w|W|亿)?")


def parse_number(text: str | None) -> float | None:
    """把“¥19.9”“12.5%”“1.2万”“3,456”之类的文字转成数字；“-”“暂无”等返回 None。"""
    if text is None:
        return None
    cleaned = str(text).replace(",", "").replace("，", "")
    match = _NUMBER.search(cleaned)
    if match is None:
        return None
    value = float(match[1])
    unit = match[2]
    if unit in ("万", "w", "W"):
        value *= 10_000
    elif unit == "亿":
        value *= 100_000_000
    return value


def extract_metric(text: str, pattern: str) -> float | None:
    """用正则的第 1 个分组从商品卡片文字里取出数据。"""
    try:
        match = re.search(pattern, text)
    except re.error:
        return None
    if match is None:
        return None
    return parse_number(match[1] if match.groups() else match[0])


def target_order(products: list[ProductInfo], key: SortKey, locked: list[int]) -> list[str]:
    """算出排序后的商品 key 顺序。锁定的位置保持当前商品不动，没有数据的商品排在最后。"""
    locked_set = {i for i in locked if 1 <= i <= len(products)}
    movable = [p for pos, p in enumerate(products, start=1) if pos not in locked_set]

    def sort_value(p: ProductInfo) -> tuple[int, float]:
        value = p.metrics.get(key.metric)
        if value is None:
            return (1, 0.0)
        return (0, -value if key.descending else value)

    movable.sort(key=sort_value)  # sort 是稳定的：数据相同的保持原来的先后
    result: list[str] = []
    it = iter(movable)
    for pos, p in enumerate(products, start=1):
        result.append(p.key if pos in locked_set else next(it).key)
    return result


def pins_needed(current: list[str], target: list[str]) -> list[str]:
    """返回要依次置顶的商品 key（按点击顺序）。

    置顶 target[k], target[k-1], …, target[0] 之后，前 k+1 个就是目标顺序，其余商品保持原先的相对顺序。
    找最小的 k，使剩下的商品本来就是目标顺序，这样点的次数最少。
    """
    if current == target:
        return []
    n = len(target)
    for k in range(-1, n):
        head = set(target[: k + 1])
        rest = [c for c in current if c not in head]
        if rest == target[k + 1 :]:
            return list(reversed(target[: k + 1]))
    return list(reversed(target))
