"""小土豆启动器与应用生命周期。"""

from importlib.resources import files

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QPushButton, QRadioButton, QVBoxLayout, QWidget

from ..automation import create_service
from ..config import Store
from .tasks import LogBus
from .window import MainWindow

STYLE = """
QWidget { background: #241F1B; color: #F5EDE2; font-size: 14px; }
QGroupBox { border: 1px solid #53473C; border-radius: 8px; margin-top: 16px; padding-top: 12px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #E0A84A; }
QPushButton, QLineEdit, QComboBox, QSpinBox, QTextEdit, QListWidget {
    background: #312921; border: 1px solid #645546; border-radius: 5px; padding: 5px 8px;
}
QPushButton:hover, QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #E0A84A; }
QPushButton[primary="true"], QListWidget::item:selected { background: #E0A84A; color: #241F1B; }
QListWidget::item { padding: 10px; }
QWidget:disabled { color: #A39A90; }
QPushButton[primary="true"]:disabled { background: #312921; }
"""


def run(store: Store, fake: bool) -> int:
    app = QApplication([])
    app.setApplicationName("小土豆")
    translator = QTranslator(app)
    if translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setStyle("Fusion")
    palette = app.palette()
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(role, QColor("#F5EDE2"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    icon = files("xiaotudou").joinpath("assets", "icon.png")
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))

    bus = LogBus()
    service = create_service(log=bus.message.emit, fake=fake)
    service.start()
    app.aboutToQuit.connect(service.shutdown)

    launcher = QWidget()
    launcher.setWindowTitle("欢迎使用小土豆 · 请选择版本启动")
    launcher.resize(430, 210)
    layout = QVBoxLayout(launcher)
    platform = QRadioButton("抖音橱窗版")
    platform.setChecked(True)
    future_platform = QRadioButton("更多平台（敬请期待）")
    future_platform.setEnabled(False)
    launch = QPushButton("启动抖音橱窗版")
    launch.setProperty("primary", True)
    layout.addWidget(platform)
    layout.addWidget(future_platform)
    layout.addWidget(launch)

    window = None

    def show_main() -> None:
        nonlocal window
        window = MainWindow(store, service, bus)
        window.show()
        launcher.close()

    launch.clicked.connect(show_main)
    launcher.show()
    return app.exec()
