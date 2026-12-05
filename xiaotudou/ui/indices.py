"""商品序号输入。"""

import re


def parse_indices(text: str) -> list[int]:
    indices: dict[int, None] = {}
    for part in text.split(","):
        match = re.fullmatch(r"\s*([0-9]+)\s*(?:-\s*([0-9]+)\s*)?", part)
        if match is None:
            raise ValueError("请输入商品序号，多个序号用逗号分隔，例如 1,3,5-8。")
        try:
            start = int(match[1])
            end = int(match[2]) if match[2] else start
        except ValueError as error:
            raise ValueError("商品序号过长，请检查输入。") from error
        if not 1 <= start <= end <= 500:
            raise ValueError("商品序号须在 1 到 500 之间，区间起点不能大于终点。")
        indices.update(dict.fromkeys(range(start, end + 1)))
    return list(indices)
