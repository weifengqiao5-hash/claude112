"""账号、直播商品、自动讲解与日志界面。"""

import logging
from dataclasses import replace
from datetime import datetime
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..automation.api import AutomationError, AutomationService, NotLoggedInError
from ..config import Store
from ..models import Account, BrowserKind, ProductSource
from .indices import parse_indices
from .tasks import LogBus, TaskRunner


def button(layout, label, action):
    control = QPushButton(label)
    control.clicked.connect(action)
    layout.addWidget(control)
    return control


def choices(layout, labels):
    group = QButtonGroup(layout.parentWidget())
    for index, label in enumerate(labels):
        control = QRadioButton(label)
        group.addButton(control, index)
        layout.addWidget(control)
        control.setChecked(index == 0)
    return group


def browser_choices(layout):
    return choices(layout, ("谷歌浏览器（推荐）", "Edge"))


def number(minimum=1, maximum=500):
    control = QSpinBox()
    control.setRange(minimum, maximum)
    return control


def interval(layout):
    row = QHBoxLayout()
    start, end = number(), number()
    for control in (QLabel("从第"), start, QLabel("到第"), end, QLabel("个")):
        row.addWidget(control)
    row.addStretch()
    layout.addLayout(row)
    return start, end


class MainWindow(QMainWindow):
    def __init__(self, store: Store, service: AutomationService, bus: LogBus) -> None:
        super().__init__()
        self.store, self.service = store, service
        self.settings = store.load_settings()
        self.accounts = store.load_accounts()
        self.tasks = TaskRunner(self)
        self.pending: set[QPushButton] = set()
        self.hidden: set[str] = set()
        self.prompted_login = False
        self.started = monotonic()

        self.setWindowTitle(f"小土豆 - 抖音橱窗版 v{__version__}")
        self.resize(1200, 800)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 16, 18, 16)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        nav = QListWidget()
        nav.addItems(["直播账号与商品", "自动弹讲解", "关于"])
        nav.setFixedWidth(165)
        body.addWidget(nav)
        pages = QStackedWidget()
        body.addWidget(pages, 1)
        for page in (self.live_page(), self.popup_page(), self.about_page()):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(page)
            pages.addWidget(scroll)
        nav.currentRowChanged.connect(pages.setCurrentIndex)
        nav.setCurrentRow(0)

        header = QHBoxLayout()
        layout.addLayout(header)
        header.addWidget(QLabel("运行日志"))
        header.addStretch()
        self.elapsed = QLabel()
        header.addWidget(self.elapsed)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(150)
        self.log.document().setMaximumBlockCount(2000)
        button(header, "清空日志", self.log.clear)
        layout.addWidget(self.log)
        bus.message.connect(self.append_log, Qt.ConnectionType.QueuedConnection)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.reload_accounts(self.settings.last_account_id)

    def live_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        columns = QHBoxLayout()
        layout.addLayout(columns, 1)
        accounts = QGroupBox("直播账号")
        columns.addWidget(accounts, 2)
        left = QVBoxLayout(accounts)
        self.account_box = QComboBox()
        self.account_box.setAccessibleName("当前直播账号")
        self.account_box.currentIndexChanged.connect(self.select_account)
        left.addWidget(self.account_box)
        edit = QHBoxLayout()
        left.addLayout(edit)
        self.add_account_button = button(edit, "新增账号", self.add_account)
        self.rename_button = button(edit, "改名", self.rename_account)
        self.delete_account_button = button(edit, "删除", self.delete_account)
        left.addWidget(QLabel("账号使用的浏览器"))
        self.browsers = browser_choices(left)
        self.browsers.idClicked.connect(self.change_browser)
        self.open_button = button(left, "打开巨量百应", self.open_account)
        self.login_button = button(left, "检查登录状态", self.check_login)
        self.hide_button = button(left, "隐藏网页", self.toggle_browser)
        self.cache_button = button(left, "清理缓存", self.clear_cache)
        left.addStretch()

        products = QGroupBox("直播商品管理")
        columns.addWidget(products, 3)
        right = QVBoxLayout(products)
        source_row = QHBoxLayout()
        right.addLayout(source_row)
        self.sources = choices(source_row, (source.label for source in ProductSource))
        add_range = interval(right)
        self.add_button = button(
            right,
            "添加直播商品",
            lambda: self.product_range(
                self.add_button,
                self.service.add_live_products,
                add_range,
                source=list(ProductSource)[self.sources.checkedId()],
            ),
        )
        point_row = QHBoxLayout()
        right.addLayout(point_row)
        self.point = QLineEdit()
        self.point.setMaxLength(15)
        self.point.setPlaceholderText("输入商品卖点")
        count = QLabel("0 / 15")
        self.point.textChanged.connect(lambda value: count.setText(f"{len(value)} / 15"))
        point_row.addWidget(self.point, 1)
        point_row.addWidget(count)
        point_range = interval(right)
        self.point_button = button(
            right,
            "设置商品卖点",
            lambda: self.product_range(
                self.point_button,
                self.service.set_selling_point,
                point_range,
                self.point.text().strip(),
            ),
        )
        delete_range = interval(right)
        self.remove_button = button(
            right,
            "删除直播商品",
            lambda: self.product_range(self.remove_button, self.service.remove_live_products, delete_range),
        )
        explain = QHBoxLayout()
        right.addLayout(explain)
        explain.addWidget(QLabel("讲解商品序号"))
        index = number()
        explain.addWidget(index)
        self.explain_button = button(
            explain,
            "讲解",
            lambda: self.submit(
                self.explain_button, self.service.explain_product, self.account_id, index.value()
            ),
        )
        right.addStretch()
        layout.addWidget(QLabel("本软件仅供自用，请遵守平台规则，话术请根据直播内容自行设置。"))
        for primary in (self.open_button, self.add_button):
            primary.setProperty("primary", True)
        self.account_actions = (
            self.open_button,
            self.login_button,
            self.hide_button,
            self.cache_button,
            self.add_button,
            self.point_button,
            self.remove_button,
            self.explain_button,
        )
        return page

    def popup_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        layout.addLayout(form)
        self.indices = QLineEdit(",".join(map(str, self.settings.auto_popup_indices)))
        self.indices.setPlaceholderText("例如 1,3,5-8")
        self.seconds = number(10, 3600)
        self.seconds.setSuffix(" 秒")
        self.seconds.setValue(self.settings.auto_popup_interval_sec)
        self.indices.editingFinished.connect(self.save_popup_input)
        self.seconds.valueChanged.connect(self.save_popup_input)
        form.addRow("循环讲解商品序号", self.indices)
        form.addRow("讲解间隔", self.seconds)
        self.popup_status = QLabel()
        layout.addWidget(self.popup_status)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.start_button = button(row, "开始", self.start_popup)
        self.start_button.setProperty("primary", True)
        self.stop_button = button(
            row,
            "停止",
            lambda: self.submit(self.stop_button, self.service.stop_auto_popup, self.account_id),
        )
        row.addStretch()
        layout.addStretch()
        return page

    def about_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(f"小土豆 v{__version__}"))
        path = QLabel(f"数据目录：{self.store.root}")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        layout.addWidget(path)
        button(layout, "打开文件夹", self.open_data_folder)
        for message in (
            "数据目录中的 selectors.json 可覆盖程序自带的网页定位规则。抖音改版时，可修改这个文件。",
            "本软件仅供自用。使用时请遵守平台规则，并自行核对商品与讲解内容。",
        ):
            label = QLabel(message)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addStretch()
        return page

    def open_data_folder(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.root.resolve()))):
            self.report_error(AutomationError("无法打开数据目录，请复制路径后在资源管理器里打开。"))

    @property
    def account_id(self):
        return self.account_box.currentData()

    def reload_accounts(self, selected):
        self.account_box.blockSignals(True)
        self.account_box.clear()
        for account in self.accounts:
            self.account_box.addItem(account.name, account.id)
        index = self.account_box.findData(selected)
        self.account_box.setCurrentIndex(max(0, index))
        self.account_box.blockSignals(False)
        self.select_account()

    def select_account(self):
        if self.account_id != self.settings.last_account_id:
            self.save_settings(replace(self.settings, last_account_id=self.account_id))
        if self.account_id:
            account = self.accounts[self.account_box.currentIndex()]
            self.browsers.button(list(BrowserKind).index(account.browser)).setChecked(True)
        self.refresh()

    def save_settings(self, settings):
        try:
            self.store.save_settings(settings)
        except OSError as error:
            self.report_error(error)
            return False
        self.settings = settings
        return True

    def save_accounts(self, accounts, selected):
        try:
            self.store.save_accounts(accounts)
        except OSError as error:
            self.report_error(error)
            self.select_account()
            return
        self.accounts = accounts
        self.reload_accounts(selected)

    def add_account(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("新增账号")
        layout = QVBoxLayout(dialog)
        name = QLineEdit()
        name.setPlaceholderText("输入账号名称")
        layout.addWidget(name)
        browsers = browser_choices(layout)
        actions = QDialogButtonBox()
        accept = actions.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole)
        actions.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        accept.setEnabled(False)
        name.textChanged.connect(lambda text: accept.setEnabled(bool(text.strip())))
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            account = Account.new(name.text().strip(), list(BrowserKind)[browsers.checkedId()])
            self.save_accounts([*self.accounts, account], account.id)
        dialog.deleteLater()

    def update_account(self, **changes):
        index = self.account_box.currentIndex()
        accounts = self.accounts.copy()
        accounts[index] = replace(accounts[index], **changes)
        self.save_accounts(accounts, self.account_id)

    def rename_account(self):
        name, accepted = QInputDialog.getText(
            self, "账号改名", "账号名称", text=self.account_box.currentText()
        )
        if accepted and name.strip():
            self.update_account(name=name.strip())
        elif accepted:
            self.report_error(AutomationError("账号名称不能为空，请重新输入。"))

    def change_browser(self, index):
        self.update_account(browser=list(BrowserKind)[index])

    def confirm(self, title, text):
        dialog = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        yes = dialog.addButton("确认", QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        return dialog.clickedButton() == yes

    def delete_account(self):
        account_id = self.account_id
        name = self.account_box.currentText()
        if not self.confirm("删除账号", f"确认删除账号“{name}”？"):
            return

        def remove(_):
            self.hidden.discard(account_id)
            self.save_accounts([account for account in self.accounts if account.id != account_id], None)

        def close(_=None):
            self.submit(self.delete_account_button, self.service.close_account, account_id, on_ok=remove)

        if self.service.is_auto_popup_running(account_id):
            self.submit(self.delete_account_button, self.service.stop_auto_popup, account_id, on_ok=close)
        else:
            close()

    def open_account(self):
        if not self.prompted_login:
            self.append_log("首次使用请在弹出的浏览器里扫码登录巨量百应")
            self.prompted_login = True
        account = self.accounts[self.account_box.currentIndex()]
        self.submit(
            self.open_button,
            self.service.open_account,
            account,
            on_ok=lambda _: self.set_hidden(account.id, False),
        )

    def check_login(self):
        def show_status(logged_in):
            message = "当前账号已登录。" if logged_in else "请先点“打开巨量百应”，然后在浏览器里扫码登录。"
            self.append_log(message)
            QMessageBox.information(self, "登录状态", message)

        self.submit(self.login_button, self.service.is_logged_in, self.account_id, on_ok=show_status)

    def set_hidden(self, account_id, hidden):
        if hidden:
            self.hidden.add(account_id)
        else:
            self.hidden.discard(account_id)
        self.refresh()

    def toggle_browser(self):
        account_id = self.account_id
        hidden = account_id not in self.hidden
        self.submit(
            self.hide_button,
            self.service.set_browser_hidden,
            account_id,
            hidden,
            on_ok=lambda _: self.set_hidden(account_id, hidden),
        )

    def clear_cache(self):
        account_id = self.account_id
        if self.confirm("清理缓存", "将关闭浏览器并清理缓存，登录状态会保留。确认继续？"):
            self.submit(
                self.cache_button,
                self.service.clear_cache,
                account_id,
                on_ok=lambda _: self.set_hidden(account_id, False),
            )

    def product_range(self, control, operation, fields, *extra, source=None):
        start, end = (field.value() for field in fields)
        if start > end:
            self.report_error(AutomationError("起始序号不能大于结束序号，请重新选择商品范围。"))
            return
        if control is self.point_button and not extra[0]:
            self.report_error(AutomationError("请先填写商品卖点。"))
            return
        if control is self.remove_button:
            if not self.confirm("删除直播商品", f"将删除直播间第 {start} 到第 {end} 个商品，确认继续？"):
                return
            if not self.confirm("再次确认删除", f"请再次确认删除第 {start} 到第 {end} 个直播商品。"):
                return
        args = (source, start, end) if source is not None else (start, end, *extra)
        self.submit(
            control,
            operation,
            self.account_id,
            *args,
            on_ok=lambda count: self.append_log(f"{control.text()}完成，共 {count} 个。"),
        )

    def save_popup_input(self):
        text = self.indices.text()
        try:
            indices = parse_indices(text) if text.strip() else []
        except ValueError:
            indices = self.settings.auto_popup_indices
        settings = replace(
            self.settings, auto_popup_indices=indices, auto_popup_interval_sec=self.seconds.value()
        )
        return settings == self.settings or self.save_settings(settings)

    def start_popup(self):
        try:
            indices = parse_indices(self.indices.text())
        except ValueError as error:
            self.report_error(AutomationError(str(error)))
            return
        if self.save_popup_input():
            self.submit(
                self.start_button,
                self.service.start_auto_popup,
                self.account_id,
                indices,
                self.seconds.value(),
            )

    def refresh(self):
        account_id = self.account_id
        busy = bool(self.pending)
        self.account_box.setEnabled(not busy)
        self.add_account_button.setEnabled(not busy)
        self.rename_button.setEnabled(bool(account_id) and not busy)
        self.delete_account_button.setEnabled(bool(account_id) and not busy)
        for control in self.browsers.buttons():
            control.setEnabled(bool(account_id) and not busy)
        for control in self.account_actions:
            control.setEnabled(bool(account_id) and not busy)
        self.hide_button.setText("显示网页" if account_id in self.hidden else "隐藏网页")

        running = bool(account_id and self.service.is_auto_popup_running(account_id))
        self.popup_status.setText("● 运行中" if running else "● 已停止")
        self.popup_status.setStyleSheet("color: #9BD0A6" if running else "color: #BDB1A3")
        self.start_button.setEnabled(bool(account_id) and not running and not busy)
        self.stop_button.setEnabled(running and not busy)
        minutes, seconds = divmod(int(monotonic() - self.started), 60)
        self.elapsed.setText(f"已运行 {minutes} 分 {seconds} 秒")

    def submit(self, control, operation, *args, on_ok=None):
        self.pending.add(control)
        self.refresh()

        def finished(value):
            self.pending.discard(control)
            self.refresh()
            if on_ok is not None:
                on_ok(value)

        def failed(error):
            self.pending.discard(control)
            self.refresh()
            self.report_error(error)

        try:
            future = operation(*args)
        except Exception as error:
            failed(error)
        else:
            self.tasks.run_task(future, finished, failed)

    def report_error(self, error):
        if isinstance(error, AutomationError):
            message = str(error)
            if isinstance(error, NotLoggedInError) and "打开巨量百应" not in message:
                message += "\n请先点击“打开巨量百应”，然后扫码登录。"
            self.append_log(message, error=True)
        else:
            message = "操作失败，详情见日志"
            self.append_log(f"{message}。", error=True)
            logging.exception(message, exc_info=error)
        QMessageBox.warning(self, "操作提示", message)

    @Slot(str)
    def append_log(self, message, error=False):
        now = datetime.now()
        stamp = f"{now.month}月{now.day}日 {now:%H:%M:%S}"
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        color = QTextCharFormat()
        color.setForeground(QColor("#FF9790" if error else "#F5EDE2"))
        for line in message.splitlines() or [""]:
            if not self.log.document().isEmpty():
                cursor.insertBlock()
            cursor.insertText(f"{stamp} {line}", color)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()
