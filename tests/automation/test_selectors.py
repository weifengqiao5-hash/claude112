from __future__ import annotations

import json
from pathlib import Path

from xiaotudou.automation.playwright_service import load_selectors


def test_user_selectors_override_base(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("XIAOTUDOU_DATA_DIR", str(data))
    (data / "selectors.json").write_text(
        json.dumps(
            {
                "timeout_ms": 1234,
                "add_product": {"open_button": {"name_regex": "自定义按钮"}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    selectors = load_selectors()

    assert selectors["timeout_ms"] == 1234
    assert selectors["add_product"]["open_button"]["name_regex"] == "自定义按钮"
    # 没有覆盖的字段要保留程序自带的值。
    assert selectors["add_product"]["open_button"]["role"] == "button"
    assert selectors["urls"]["live_console"].startswith("https://buyin.jinritemai.com")


def test_broken_user_selectors_falls_back(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("XIAOTUDOU_DATA_DIR", str(data))
    (data / "selectors.json").write_text("{这不是合法 JSON", encoding="utf-8")
    messages: list[str] = []

    selectors = load_selectors(messages.append)

    assert selectors["timeout_ms"] == 15000
    assert any("selectors.json" in message for message in messages)
