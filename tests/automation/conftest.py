from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
MOCK_PAGE = FIXTURES / "buyin_mock.html"
CHROMIUM_HINT = "没有安装 Playwright 自带的 chromium，请先运行：python -m playwright install chromium"


@pytest.fixture(scope="session")
def chromium_ready() -> Path:
    """需要浏览器的测试先请求这个 fixture；没装 chromium 就跳过并给出安装命令。"""
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as playwright:
            executable = Path(playwright.chromium.executable_path)
    except Exception:  # noqa: BLE001 - 没装浏览器时也提示安装
        pytest.skip(CHROMIUM_HINT)
    if not executable.exists():
        pytest.skip(CHROMIUM_HINT)
    return executable


@pytest.fixture
def configure_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """把测试配置写进临时数据目录，并设置好环境变量。每次调用返回数据目录。"""

    def configure(
        *,
        logged_out: bool = False,
        open_button_regex: str | None = None,
        name: str = "data",
    ) -> Path:
        data = tmp_path / name
        data.mkdir(parents=True, exist_ok=True)
        config: dict[str, Any] = json.loads((FIXTURES / "selectors_test.json").read_text(encoding="utf-8"))
        url = MOCK_PAGE.resolve().as_uri()
        if logged_out:
            url += "?state=logged_out"
        config["urls"]["live_console"] = url
        if open_button_regex is not None:
            config.setdefault("add_product", {})["open_button"] = {
                "role": "button",
                "name_regex": open_button_regex,
            }
        (data / "selectors.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        monkeypatch.setenv("XIAOTUDOU_DATA_DIR", str(data))
        monkeypatch.setenv("XIAOTUDOU_BROWSER_CHANNEL", "")
        monkeypatch.setenv("XIAOTUDOU_HEADLESS", "1")
        return data

    return configure
