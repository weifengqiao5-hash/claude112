"""商品序号输入。"""

import re

_TOKEN = re.compile(r"([0-9]+)\s*(?:[-~－到]\s*([0-9]+))?")
_SEPARATORS = re.compile(r"[\s,，、;；]+")


def parse_indices(text: str) -> list[int]:
    """把“1,3,5-8”“1 5 18 28 30”“1，3、5到8”之类的写法转成序号列表（去重，保持先后顺序）。"""
    indices: dict[int, None] = {}
    rest = _TOKEN.sub(" ", text)
    if _SEPARATORS.sub("", rest) or not _TOKEN.search(text):
        raise ValueError("请输入商品序号，多个序号用逗号或空格分隔，例如 1,3,5-8 或 1 5 18。")
    for match in _TOKEN.finditer(text):
        try:
            start = int(match[1])
            end = int(match[2]) if match[2] else start
        except ValueError as error:
            raise ValueError("商品序号过长，请检查输入。") from error
        if not 1 <= start <= end <= 500:
            raise ValueError("商品序号须在 1 到 500 之间，区间起点不能大于终点。")
        indices.update(dict.fromkeys(range(start, end + 1)))
    return list(indices)


def format_indices(indices: list[int]) -> str:
    return " ".join(map(str, indices))
