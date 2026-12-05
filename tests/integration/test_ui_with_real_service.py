"""联调测试：A 的真实主窗口 + B 的真实 Playwright 服务，跑在模拟中控台页面上。"""

import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from xiaotudou.config import Store
from xiaotudou.models import Account

FIXTURES = Path(__file__).parents[1] / "automation" / "fixtures"

pytestmark = pytest.mark.browser


def test_main_window_drives_real_browser(qtbot, tmp_path, monkeypatch, chromium_ready):
    data = tmp_path / "data"
    data.mkdir()
    selectors = json.loads((FIXTURES / "selectors_test.json").read_text(encoding="utf-8"))
    selectors["urls"]["live_console"] = (FIXTURES / "buyin_mock.html").resolve().as_uri()
    (data / "selectors.json").write_text(json.dumps(selectors, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("XIAOTUDOU_DATA_DIR", str(data))
    monkeypatch.setenv("XIAOTUDOU_BROWSER_CHANNEL", "")
    monkeypatch.setenv("XIAOTUDOU_HEADLESS", "1")

    from xiaotudou.automation import create_service
    from xiaotudou.ui.tasks import LogBus
    from xiaotudou.ui.window import MainWindow

    errors: list[str] = []
    for name in ("warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda _p, _t, text, *a, **k: errors.append(text))

    store = Store(data)
    store.save_accounts([Account.new("联调小号")])
    bus = LogBus()
    service = create_service(bus.message.emit)
    service.start()
    try:
        window = MainWindow(store, service, bus)
        qtbot.addWidget(window)
        window.show()

        qtbot.mouseClick(window.open_button, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(window.open_button.isEnabled, timeout=60_000)
        assert not errors, errors

        qtbot.mouseClick(window.add_button, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(window.add_button.isEnabled, timeout=60_000)
        assert not errors, errors
        assert "添加" in window.log.toPlainText()
    finally:
        service.shutdown()
