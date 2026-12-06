"""话术导入、导出。

- 关键词回复：CSV 表格（用 Excel 打开即可编辑），三列：关键词、回复、弹窗序号。
- 场控话术：纯文本，一行一句。
都用带 BOM 的 UTF-8 保存，Excel 双击打开不会乱码；读取时也兼容 GBK（Excel 另存为 CSV 的默认编码）。
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .reply import ReplyRule

REPLY_HEADER = ["关键词（空格隔开）", "回复话术", "弹窗序号（不弹留空）"]


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("文件编码无法识别，请用 Excel 或记事本另存为 UTF-8 后再导入。")


def export_reply_rules(path: Path, rules: list[ReplyRule]) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(REPLY_HEADER)
    for r in rules:
        if r.is_empty():
            continue
        writer.writerow([r.keywords, r.reply, "" if r.popup_index is None else r.popup_index])
    path.write_text(buf.getvalue(), encoding="utf-8-sig", newline="")


def import_reply_rules(path: Path) -> list[ReplyRule]:
    rows = list(csv.reader(io.StringIO(read_text(path))))
    rules: list[ReplyRule] = []
    for number, row in enumerate(rows, start=1):
        if not row or all(not cell.strip() for cell in row):
            continue
        if number == 1 and row[0].strip().startswith("关键词"):
            continue
        keywords = row[0].strip()
        reply = row[1].strip() if len(row) > 1 else ""
        raw = row[2].strip() if len(row) > 2 else ""
        if not keywords or not reply:
            raise ValueError(f"第 {number} 行缺少关键词或回复话术，请补全后再导入。")
        if raw:
            if not raw.isdigit() or int(raw) < 1:
                raise ValueError(
                    f"第 {number} 行的弹窗序号“{raw}”不对，应该是从 1 开始的数字，不弹窗请留空。"
                )
            popup: int | None = int(raw)
        else:
            popup = None
        rules.append(ReplyRule(keywords, reply, popup))
    if not rules:
        raise ValueError("文件里没有可导入的话术。")
    return rules


def export_lines(path: Path, lines: list[str]) -> None:
    path.write_text("\r\n".join(line for line in lines if line.strip()) + "\r\n", encoding="utf-8-sig")


def import_lines(path: Path) -> list[str]:
    lines = [line.strip() for line in read_text(path).splitlines() if line.strip()]
    if not lines:
        raise ValueError("文件里没有可导入的话术。")
    return lines
