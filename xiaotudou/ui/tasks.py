"""将自动化结果交回界面线程。"""

from collections.abc import Callable
from concurrent.futures import Future

from PySide6.QtCore import QObject, Qt, QThread, QThreadPool, Signal, Slot


class TaskRunner(QObject):
    completed = Signal(object, object, object, object)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self.completed.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def run_task(self, future: Future, on_ok: Callable, on_err: Callable) -> None:
        def collect() -> None:
            try:
                value, error = future.result(), None
            except Exception as exc:
                value, error = None, exc
            try:
                self.completed.emit(value, error, on_ok, on_err)
            except RuntimeError:
                # 退出后若后台任务才结束，接收信号的窗口可能已销毁。
                pass

        def done(_completed: Future) -> None:
            # 已完成的 Future 会在注册回调时就地调用回调。
            if QThread.currentThread() == gui_thread:
                QThreadPool.globalInstance().start(collect)
            else:
                collect()

        gui_thread = self.thread()
        future.add_done_callback(done)

    @Slot(object, object, object, object)
    def _deliver(self, value: object, error: Exception | None, on_ok: Callable, on_err: Callable) -> None:
        if error is not None:
            on_err(error)
        else:
            on_ok(value)


class LogBus(QObject):
    message = Signal(str)
