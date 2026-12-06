from concurrent.futures import Future

from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox, QPushButton, QRadioButton

from xiaotudou.automation.api import NotLoggedInError
from xiaotudou.automation.fake import FakeAutomationService
from xiaotudou.config import Store
from xiaotudou.features.reply import ReplyRule
from xiaotudou.models import BrowserKind
from xiaotudou.ui.tasks import LogBus, TaskRunner
from xiaotudou.ui.window import MainWindow


def test_live_workflow(qtbot, tmp_path, monkeypatch):
    store = Store(tmp_path)
    bus = LogBus()
    service = FakeAutomationService(bus.message.emit, delay=0.05)
    service.start()
    try:
        window = MainWindow(store, service, bus)
        qtbot.addWidget(window)
        window.show()
        assert not window.add_button.isEnabled()

        def fill_account():
            dialog = QApplication.activeModalWidget()
            assert isinstance(dialog, QDialog)
            qtbot.keyClicks(dialog.findChild(QLineEdit), "UI")
            next(radio for radio in dialog.findChildren(QRadioButton) if radio.text() == "Edge").click()
            next(button for button in dialog.findChildren(QPushButton) if button.text() == "保存").click()

        QTimer.singleShot(0, fill_account)
        qtbot.mouseClick(window.add_account_button, Qt.MouseButton.LeftButton)
        account = store.load_accounts()[0]
        assert account.name == "UI"
        assert account.browser is BrowserKind.EDGE
        assert store.load_settings().last_account_id == account.id

        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text))
        qtbot.mouseClick(window.add_button, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(lambda: bool(warnings))
        assert "打开巨量百应" in warnings[0]

        qtbot.mouseClick(window.open_button, Qt.MouseButton.LeftButton)
        assert not window.open_button.isEnabled()
        qtbot.waitUntil(window.open_button.isEnabled)
        qtbot.mouseClick(window.add_button, Qt.MouseButton.LeftButton)
        assert not window.add_button.isEnabled()
        qtbot.waitUntil(lambda: "[模拟] 从选品车添加" in window.log.toPlainText())
        qtbot.waitUntil(window.add_button.isEnabled)

        answers = iter([True, False, True, True])
        confirmations = []
        monkeypatch.setattr(
            window, "confirm", lambda title, _text: confirmations.append(title) or next(answers)
        )
        window.remove_button.click()
        assert "[模拟] 删除直播商品" not in window.log.toPlainText()
        window.remove_button.click()
        qtbot.waitUntil(lambda: "[模拟] 删除直播商品 1 个" in window.log.toPlainText())
        qtbot.waitUntil(window.remove_button.isEnabled)
        assert confirmations == ["删除直播商品", "再次确认删除"] * 2

        popup = window.popup_page
        popup.seq_indices.setText("1 3-4")
        popup.seq_min.setValue(10)
        popup.seq_max.setValue(12)
        popup.seq_button.click()
        qtbot.waitUntil(popup.stop_button.isEnabled)
        assert "自动过品" in popup.popup_status.text()
        popup.single_index.setValue(2)
        popup.single_button.click()
        qtbot.waitUntil(lambda: "单品弹窗" in popup.popup_status.text())
        popup.stop_button.click()
        qtbot.waitUntil(lambda: not popup.stop_button.isEnabled() and popup.seq_button.isEnabled())
        assert popup.popup_status.text() == "● 已停止"

        popup.sort_lock.setChecked(True)
        popup.sort_locked.setText("1 2")
        popup.sort_button.click()
        qtbot.waitUntil(lambda: popup.sort_button.text() == "停止自动排序")
        popup.sort_button.click()
        qtbot.waitUntil(lambda: popup.sort_button.text() == "开启自动排序")

        reply = window.reply_page
        reply.any_table.set_rules([])
        reply.toggle_button.click()
        qtbot.waitUntil(lambda: len(warnings) == 2)
        assert "话术表是空的" in warnings[-1]
        reply.any_table.add_row(ReplyRule("裙子", "裙子在3号链接", 3))
        reply.toggle_button.click()
        qtbot.waitUntil(lambda: reply.toggle_button.text() == "停止智能客服")
        assert not reply.group_box.isEnabled()
        reply.toggle_button.click()
        qtbot.waitUntil(lambda: reply.toggle_button.text() == "开启智能客服")

        speech = window.speech_page
        speech.group_box.setCurrentIndex(1)
        speech.lines.setPlainText("欢迎【宝宝们 家人们】\n现在是{时间}")
        speech.toggle_button.click()
        qtbot.waitUntil(lambda: "[模拟] 场控发言" in window.log.toPlainText())
        speech.toggle_button.click()
        qtbot.waitUntil(lambda: speech.toggle_button.text() == "开启自动场控")

        reopened = MainWindow(Store(tmp_path), service, bus)
        qtbot.addWidget(reopened)
        assert reopened.account_id == account.id
        assert reopened.browsers.checkedButton().text() == "Edge"
        assert reopened.popup_page.seq_indices.text() == "1 3 4"
        assert reopened.popup_page.seq_max.value() == 12
        assert reopened.popup_page.single_index.value() == 2
        assert reopened.popup_page.sort_locked.text() == "1 2"
        assert reopened.reply_page.collect().any_rules[-1] == ReplyRule("裙子", "裙子在3号链接", 3)
        assert reopened.speech_page.current == 1
        assert reopened.speech_page.lines.toPlainText() == "欢迎【宝宝们 家人们】\n现在是{时间}"
    finally:
        service.shutdown()


def test_completed_future_leaves_gui_thread(qtbot, qapp):
    class CheckedFuture(Future):
        def result(self, timeout=None):
            assert QThread.currentThread() != qapp.thread()
            return super().result(timeout)

    parent = QDialog()
    qtbot.addWidget(parent)
    runner = TaskRunner(parent)
    future = CheckedFuture()
    future.set_result("完成")
    delivered = []

    def receive(value):
        delivered.append((value, QThread.currentThread() == qapp.thread()))

    runner.run_task(future, receive, delivered.append)
    assert not delivered
    qtbot.waitUntil(lambda: bool(delivered))
    assert delivered == [("完成", True)]


def test_login_error_has_recovery_step(qtbot, tmp_path, monkeypatch):
    bus = LogBus()
    window = MainWindow(Store(tmp_path), FakeAutomationService(bus.message.emit), bus)
    qtbot.addWidget(window)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: shown.append(text))
    window.report_error(NotLoggedInError("当前账号尚未登录。"))
    assert "请先点击“打开巨量百应”" in shown[0]
    assert "#ff9790" in window.log.toHtml()
