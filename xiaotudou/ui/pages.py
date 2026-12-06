"""商品弹窗、智能文字客服、自动文字场控三个页面。

页面只负责收集输入、保存设置、调用 AutomationService；所有操作都经过主窗口的 submit()，
这样“忙碌时按钮变灰、出错弹提示”的行为和其他页面一致。
"""

from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..automation.api import AutomationError
from ..features.popup import MAX_POPUP_SEC, MIN_POPUP_SEC, PopupPlan
from ..features.reply import (
    MIN_REPLY_PAUSE_SEC,
    REPLY_MAX_LEN,
    ReplyGroup,
    ReplyRule,
    default_reply_groups,
)
from ..features.scriptio import export_lines, export_reply_rules, import_lines, import_reply_rules
from ..features.sorting import MIN_SORT_SEC, SortKey, SortPlan
from ..features.speech import (
    MIN_SPEECH_SEC,
    SPEECH_MAX_LEN,
    SpeechGroup,
    SpeechOrder,
    default_speech_groups,
)
from .indices import format_indices, parse_indices


def spin(minimum, maximum, value, suffix=""):
    control = QSpinBox()
    control.setRange(minimum, maximum)
    control.setValue(max(minimum, min(maximum, value)))
    if suffix:
        control.setSuffix(suffix)
    return control


def span_row(low, high, unit):
    """“低 - 高 单位”一行，返回布局。"""
    row = QHBoxLayout()
    for control in (low, QLabel("-"), high, QLabel(unit)):
        row.addWidget(control)
    row.addStretch()
    return row


def hint(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: #BDB1A3; font-size: 13px;")
    return label


def set_status(label, running, text=""):
    label.setText(f"● {text or '运行中'}" if running else "● 已停止")
    label.setStyleSheet("color: #9BD0A6" if running else "color: #BDB1A3")


class PopupPage(QWidget):
    """单品弹窗、循环弹窗、自动过品、商品自动排序。"""

    def __init__(self, window):
        super().__init__()
        self.window = window
        form = dict(window.settings.popup_form)
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        layout.addLayout(grid)

        single = form.get("single", {})
        box = QGroupBox("单品弹窗")
        grid.addWidget(box, 0, 0)
        col = QVBoxLayout(box)
        self.single_min = spin(MIN_POPUP_SEC, MAX_POPUP_SEC, single.get("min_sec", 8))
        self.single_max = spin(MIN_POPUP_SEC, MAX_POPUP_SEC, single.get("max_sec", 8))
        col.addWidget(QLabel("弹窗频率"))
        col.addLayout(span_row(self.single_min, self.single_max, "秒"))
        row = QHBoxLayout()
        row.addWidget(QLabel("商品序号"))
        self.single_index = spin(1, 500, single.get("index", 1))
        row.addWidget(self.single_index)
        row.addStretch()
        col.addLayout(row)
        col.addStretch()
        self.single_button = self._button(col, "单品弹窗", self.start_single)

        loop = form.get("loop", {})
        box = QGroupBox("循环弹窗")
        grid.addWidget(box, 0, 1)
        col = QVBoxLayout(box)
        self.loop_min = spin(MIN_POPUP_SEC, MAX_POPUP_SEC, loop.get("min_sec", 8))
        self.loop_max = spin(MIN_POPUP_SEC, MAX_POPUP_SEC, loop.get("max_sec", 8))
        self.loop_repeat = spin(1, 99, loop.get("repeat", 1), " 次")
        col.addWidget(QLabel("弹窗频率"))
        col.addLayout(span_row(self.loop_min, self.loop_max, "秒"))
        row = QHBoxLayout()
        self.loop_start = spin(1, 500, loop.get("start", 1))
        self.loop_end = spin(1, 500, loop.get("end", 10))
        for control in (QLabel("从第"), self.loop_start, QLabel("到第"), self.loop_end, QLabel("个")):
            row.addWidget(control)
        row.addStretch()
        col.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("每个商品弹"))
        row.addWidget(self.loop_repeat)
        row.addStretch()
        col.addLayout(row)
        self.loop_button = self._button(col, "循环弹窗", self.start_loop)

        seq = form.get("sequence", {})
        box = QGroupBox("自动过品")
        grid.addWidget(box, 0, 2)
        col = QVBoxLayout(box)
        self.seq_min = spin(
            MIN_POPUP_SEC, MAX_POPUP_SEC, seq.get("min_sec", window.settings.auto_popup_interval_sec)
        )
        self.seq_max = spin(
            MIN_POPUP_SEC, MAX_POPUP_SEC, seq.get("max_sec", window.settings.auto_popup_interval_sec)
        )
        self.seq_repeat = spin(1, 99, seq.get("repeat", 1), " 次")
        col.addWidget(QLabel("弹窗频率"))
        col.addLayout(span_row(self.seq_min, self.seq_max, "秒"))
        row = QHBoxLayout()
        row.addWidget(QLabel("每个商品弹"))
        row.addWidget(self.seq_repeat)
        row.addStretch()
        col.addLayout(row)
        self.seq_indices = QLineEdit(format_indices(seq.get("indices", window.settings.auto_popup_indices)))
        self.seq_indices.setPlaceholderText("按顺序填商品序号，例如 1 5 18 28 30")
        col.addWidget(self.seq_indices)
        self.seq_button = self._button(col, "自动过品", self.start_sequence)

        status_row = QHBoxLayout()
        layout.addLayout(status_row)
        status_row.addWidget(QLabel("商品弹窗："))
        self.popup_status = QLabel()
        status_row.addWidget(self.popup_status, 1)
        self.stop_button = QPushButton("停止弹窗")
        self.stop_button.clicked.connect(self.stop_popup)
        status_row.addWidget(self.stop_button)
        layout.addWidget(
            hint("三种弹窗同时只能开一种，开启新的会替换正在运行的。商品正在讲解时会先取消再重新讲解。")
        )

        plan = SortPlan.from_dict(window.settings.sort_plan) if window.settings.sort_plan else SortPlan()
        box = QGroupBox("商品自动排序")
        layout.addWidget(box)
        col = QVBoxLayout(box)
        self.sort_keys = QButtonGroup(box)
        keys = QGridLayout()
        col.addLayout(keys)
        for number, key in enumerate(SortKey):
            radio = QRadioButton(key.label)
            radio.setChecked(key is plan.key)
            self.sort_keys.addButton(radio, number)
            keys.addWidget(radio, number // 2, number % 2)
        row = QHBoxLayout()
        self.sort_lock = QCheckBox("锁定商品位置（以下序号的商品位置不变）")
        self.sort_lock.setChecked(bool(plan.locked))
        self.sort_locked = QLineEdit(format_indices(plan.locked))
        self.sort_locked.setPlaceholderText("例如 1 2 3")
        row.addWidget(self.sort_lock)
        row.addWidget(self.sort_locked, 1)
        col.addLayout(row)
        self.sort_min = spin(MIN_SORT_SEC, 7200, plan.min_sec)
        self.sort_max = spin(MIN_SORT_SEC, 7200, plan.max_sec)
        row = span_row(self.sort_min, self.sort_max, "秒")
        row.insertWidget(0, QLabel("排序刷新频率"))
        col.addLayout(row)
        row = QHBoxLayout()
        self.sort_status = QLabel()
        row.addWidget(self.sort_status, 1)
        self.sort_button = QPushButton("开启自动排序")
        self.sort_button.setProperty("primary", True)
        self.sort_button.clicked.connect(self.toggle_sort)
        row.addWidget(self.sort_button)
        col.addLayout(row)
        col.addWidget(
            hint(
                "排序用的是中控台商品卡片上显示的数据，排序方式是把商品依次“置顶”。"
                "智能关键词弹窗：在“智能文字客服”页的话术表里填写弹窗序号，可以和上面的弹窗一起开。"
            )
        )
        layout.addStretch()

    def _button(self, layout, text, action):
        control = QPushButton(text)
        control.setProperty("primary", True)
        control.clicked.connect(action)
        layout.addWidget(control)
        return control

    @property
    def controls(self):
        return (self.single_button, self.loop_button, self.seq_button, self.stop_button, self.sort_button)

    def save(self):
        form = {
            "single": {
                "index": self.single_index.value(),
                "min_sec": self.single_min.value(),
                "max_sec": self.single_max.value(),
            },
            "loop": {
                "start": self.loop_start.value(),
                "end": self.loop_end.value(),
                "repeat": self.loop_repeat.value(),
                "min_sec": self.loop_min.value(),
                "max_sec": self.loop_max.value(),
            },
            "sequence": {
                "indices": self._seq_indices_or_saved(),
                "repeat": self.seq_repeat.value(),
                "min_sec": self.seq_min.value(),
                "max_sec": self.seq_max.value(),
            },
        }
        settings = self.window.settings
        changes = {"popup_form": form}
        if form["sequence"]["indices"]:
            changes["auto_popup_indices"] = form["sequence"]["indices"]
            changes["auto_popup_interval_sec"] = self.seq_min.value()
        updated = replace(settings, **changes)
        return updated == settings or self.window.save_settings(updated)

    def _seq_indices_or_saved(self):
        try:
            return parse_indices(self.seq_indices.text()) if self.seq_indices.text().strip() else []
        except ValueError:
            return self.window.settings.popup_form.get("sequence", {}).get("indices", [])

    def _start(self, control, build):
        try:
            plan = build()
            plan.validate()
        except ValueError as error:
            self.window.report_error(AutomationError(str(error)))
            return
        self.save()
        self.window.submit(control, self.window.service.start_popup_plan, self.window.account_id, plan)

    def start_single(self):
        self._start(
            self.single_button,
            lambda: PopupPlan.single(
                self.single_index.value(), self.single_min.value(), self.single_max.value()
            ),
        )

    def start_loop(self):
        self._start(
            self.loop_button,
            lambda: PopupPlan.loop(
                self.loop_start.value(),
                self.loop_end.value(),
                self.loop_repeat.value(),
                self.loop_min.value(),
                self.loop_max.value(),
            ),
        )

    def start_sequence(self):
        self._start(
            self.seq_button,
            lambda: PopupPlan.sequence(
                parse_indices(self.seq_indices.text()),
                self.seq_repeat.value(),
                self.seq_min.value(),
                self.seq_max.value(),
            ),
        )

    def stop_popup(self):
        self.window.submit(self.stop_button, self.window.service.stop_auto_popup, self.window.account_id)

    def sort_plan(self):
        locked = parse_indices(self.sort_locked.text()) if self.sort_lock.isChecked() else []
        plan = SortPlan(
            list(SortKey)[max(0, self.sort_keys.checkedId())],
            locked,
            self.sort_min.value(),
            self.sort_max.value(),
        )
        plan.validate()
        return plan

    def toggle_sort(self):
        service, account_id = self.window.service, self.window.account_id
        if service.is_auto_sort_running(account_id):
            self.window.submit(self.sort_button, service.stop_auto_sort, account_id)
            return
        try:
            plan = self.sort_plan()
        except ValueError as error:
            self.window.report_error(AutomationError(str(error)))
            return
        self.window.save_settings(replace(self.window.settings, sort_plan=plan.to_dict()))
        self.window.submit(self.sort_button, service.start_auto_sort, account_id, plan)

    def refresh(self, account_id, busy):
        service = self.window.service
        running = bool(account_id and service.is_auto_popup_running(account_id))
        set_status(self.popup_status, running, service.popup_description(account_id) if running else "")
        for control in (self.single_button, self.loop_button, self.seq_button):
            control.setEnabled(bool(account_id) and not busy)
        self.stop_button.setEnabled(running and not busy)
        sorting = bool(account_id and service.is_auto_sort_running(account_id))
        set_status(self.sort_status, sorting, "自动排序运行中")
        self.sort_button.setText("停止自动排序" if sorting else "开启自动排序")
        self.sort_button.setEnabled(bool(account_id) and not busy)


class RuleTable(QWidget):
    """一张关键词话术表，带导入、导出、添加一行、删除一行。"""

    def __init__(self, title, page):
        super().__init__()
        self.page = page
        self.title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(title))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            ["关键词（空格隔开）", f"回复话术（每句不超过 {REPLY_MAX_LEN} 字）", "弹窗序号"]
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(0, 170)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(200)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        layout.addLayout(row)
        for text, action in (
            ("导入话术", self.import_rules),
            ("导出话术", self.export_rules),
            ("添加一行", self.add_row),
            ("删除一行", self.delete_row),
        ):
            control = QPushButton(text)
            control.clicked.connect(action)
            row.addWidget(control)
        row.addStretch()

    def set_rules(self, rules):
        self.table.setRowCount(0)
        for rule in rules:
            self.add_row(rule)

    def add_row(self, rule=None):
        rule = rule if isinstance(rule, ReplyRule) else ReplyRule()
        row = self.table.rowCount()
        self.table.insertRow(row)
        popup = "" if rule.popup_index is None else str(rule.popup_index)
        for column, text in enumerate((rule.keywords, rule.reply, popup)):
            self.table.setItem(row, column, QTableWidgetItem(text))

    def delete_row(self):
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        if not rows and self.table.rowCount():
            rows = [self.table.rowCount() - 1]
        for row in rows:
            self.table.removeRow(row)

    def rules(self, strict=False):
        """读出表格内容。strict=True 时弹窗序号填错会抛 ValueError。"""
        rules = []
        for row in range(self.table.rowCount()):
            cells = [
                (self.table.item(row, c).text() if self.table.item(row, c) else "").strip() for c in range(3)
            ]
            keywords, reply, popup = cells
            if not keywords and not reply and not popup:
                continue
            index = None
            if popup:
                if popup.isdigit() and int(popup) >= 1:
                    index = int(popup)
                elif strict:
                    raise ValueError(
                        f"{self.title}第 {row + 1} 行的弹窗序号“{popup}”不对，"
                        "请填从 1 开始的数字，不弹请留空。"
                    )
            rules.append(ReplyRule(keywords, reply, index))
        return rules

    def import_rules(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入话术", "", "话术表格 (*.csv);;所有文件 (*)")
        if not path:
            return
        try:
            self.set_rules(import_reply_rules(Path(path)))
        except (OSError, ValueError) as error:
            self.page.window.report_error(AutomationError(f"导入失败：{error}"))
            return
        self.page.save()
        self.page.window.append_log(f"已导入话术：{path}")

    def export_rules(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出话术", f"{self.title}.csv", "话术表格 (*.csv)")
        if not path:
            return
        try:
            export_reply_rules(Path(path), self.rules())
        except OSError as error:
            self.page.window.report_error(AutomationError(f"导出失败：{error}"))
            return
        self.page.window.append_log(f"已导出话术：{path}（可以用 Excel 打开编辑）")


class ReplyPage(QWidget):
    """智能文字客服：根据评论区的问题自动回复，可顺带弹商品。"""

    def __init__(self, window):
        super().__init__()
        self.window = window
        stored = [ReplyGroup.from_dict(d) for d in window.settings.reply_groups if isinstance(d, dict)]
        self.groups = stored + default_reply_groups()[len(stored) :]
        self.current = max(0, min(window.settings.reply_group_index, len(self.groups) - 1))

        layout = QHBoxLayout(self)
        left_box = QGroupBox("智能文字客服")
        layout.addWidget(left_box, 2)
        left = QVBoxLayout(left_box)
        self.group_box = QComboBox()
        self.group_box.addItems([group.name for group in self.groups])
        self.group_box.setCurrentIndex(self.current)
        self.group_box.currentIndexChanged.connect(self.switch_group)
        left.addWidget(self.group_box)
        self.pause_min = spin(MIN_REPLY_PAUSE_SEC, 3600, 30)
        self.pause_max = spin(MIN_REPLY_PAUSE_SEC, 3600, 60)
        left.addWidget(QLabel("回复后停歇"))
        left.addLayout(span_row(self.pause_min, self.pause_max, "秒"))
        self.block_repeat = QCheckBox("屏蔽重复刷屏提问（同一个人问同样的问题只回一次）")
        self.mention = QCheckBox("回复时 @对方（昵称打码，例如 @张***）")
        for control in (self.block_repeat, self.mention):
            left.addWidget(control)
        left.addWidget(
            hint(
                "填写弹窗序号可以在回复后弹出该商品，不填不弹。\n"
                f"回复后停歇建议 30-60 秒，最少 {MIN_REPLY_PAUSE_SEC} 秒。"
                "发言太频繁容易被屏蔽，话术注意不要违规。\n"
                "开启前已有的评论不会回复，自己发出的话术也不会被当成提问。"
            )
        )
        left.addStretch()
        self.status = QLabel()
        left.addWidget(self.status)
        self.toggle_button = QPushButton("开启智能客服")
        self.toggle_button.setProperty("primary", True)
        self.toggle_button.clicked.connect(self.toggle)
        left.addWidget(self.toggle_button)

        right = QVBoxLayout()
        layout.addLayout(right, 5)
        self.any_table = RuleTable("单个关键词匹配回复", self)
        self.all_table = RuleTable("全部关键词匹配回复", self)
        right.addWidget(self.any_table)
        right.addWidget(self.all_table)
        right.addWidget(
            hint(
                "单个关键词匹配：评论里出现任意一个关键词就回复。全部关键词匹配：所有关键词都出现才回复，优先使用。"
            )
        )
        self.load_group()

    def load_group(self):
        group = self.groups[self.current]
        self.pause_min.setValue(group.pause_min)
        self.pause_max.setValue(group.pause_max)
        self.block_repeat.setChecked(group.block_repeat)
        self.mention.setChecked(group.mention_user)
        self.any_table.set_rules(group.any_rules)
        self.all_table.set_rules(group.all_rules)
        for table in (self.any_table, self.all_table):
            while table.table.rowCount() < 3:
                table.add_row()

    def collect(self, strict=False):
        group = self.groups[self.current]
        group.pause_min = self.pause_min.value()
        group.pause_max = self.pause_max.value()
        group.block_repeat = self.block_repeat.isChecked()
        group.mention_user = self.mention.isChecked()
        group.any_rules = self.any_table.rules(strict)
        group.all_rules = self.all_table.rules(strict)
        return group

    def save(self):
        self.collect()
        settings = replace(
            self.window.settings,
            reply_groups=[group.to_dict() for group in self.groups],
            reply_group_index=self.current,
        )
        return settings == self.window.settings or self.window.save_settings(settings)

    def switch_group(self, index):
        self.save()
        self.current = index
        self.load_group()
        self.save()

    def toggle(self):
        service, account_id = self.window.service, self.window.account_id
        if service.is_auto_reply_running(account_id):
            self.window.submit(self.toggle_button, service.stop_auto_reply, account_id)
            return
        try:
            group = self.collect(strict=True)
            group.validate()
        except ValueError as error:
            self.window.report_error(AutomationError(str(error)))
            return
        self.save()
        self.window.submit(self.toggle_button, service.start_auto_reply, account_id, group)

    @property
    def controls(self):
        return (self.toggle_button,)

    def refresh(self, account_id, busy):
        running = bool(account_id and self.window.service.is_auto_reply_running(account_id))
        set_status(self.status, running, f"智能客服运行中（{self.groups[self.current].name}）")
        self.toggle_button.setText("停止智能客服" if running else "开启智能客服")
        self.toggle_button.setEnabled(bool(account_id) and not busy)
        self.group_box.setEnabled(not running)


class SpeechPage(QWidget):
    """自动文字场控：按节奏在直播间发评论。"""

    def __init__(self, window):
        super().__init__()
        self.window = window
        stored = [SpeechGroup.from_dict(d) for d in window.settings.speech_groups if isinstance(d, dict)]
        self.groups = stored + default_speech_groups()[len(stored) :]
        self.current = max(0, min(window.settings.speech_group_index, len(self.groups) - 1))
        self.current = max(0, min(window.settings.speech_group_index, len(self.groups) - 1))

        layout = QHBoxLayout(self)
        left_box = QGroupBox("自动文字场控")
        layout.addWidget(left_box, 2)
        left = QVBoxLayout(left_box)
        self.group_box = QComboBox()
        self.group_box.addItems([group.name for group in self.groups])
        self.group_box.setCurrentIndex(self.current)
        self.group_box.currentIndexChanged.connect(self.switch_group)
        left.addWidget(self.group_box)
        grid = QGridLayout()
        left.addLayout(grid)
        self.freq_min = spin(MIN_SPEECH_SEC, 3600, 60)
        self.freq_max = spin(MIN_SPEECH_SEC, 3600, 90)
        self.work_min = spin(1, 600, 10)
        self.work_max = spin(1, 600, 10)
        self.rest_min = spin(0, 600, 0)
        self.rest_max = spin(0, 600, 0)
        for row, (label, low, high, unit) in enumerate(
            (
                ("发言频率", self.freq_min, self.freq_max, "秒"),
                ("每次发言", self.work_min, self.work_max, "分钟"),
                ("休息时间", self.rest_min, self.rest_max, "分钟"),
            )
        ):
            grid.addWidget(QLabel(label), row, 0)
            grid.addLayout(span_row(low, high, unit), row, 1)
        grid.addWidget(QLabel("发言顺序"), 3, 0)
        self.order = QComboBox()
        for order in SpeechOrder:
            self.order.addItem(order.label, order.value)
        grid.addWidget(self.order, 3, 1)
        left.addWidget(
            hint(
                "话术中可添加变量词，用 {} 包起来：{时间} {人数} {年} {月} {日} {星期}\n"
                "可添加多选词，用【】包起来，选项用空格或 # 隔开，每次随机取一个：【宝宝们 家人们 朋友们】\n"
                f"发言频率建议 30-60 秒，最少 {MIN_SPEECH_SEC} 秒。发言太快容易被屏蔽，话术注意不要违规。"
            )
        )
        left.addStretch()
        self.status = QLabel()
        left.addWidget(self.status)
        self.toggle_button = QPushButton("开启自动场控")
        self.toggle_button.setProperty("primary", True)
        self.toggle_button.clicked.connect(self.toggle)
        left.addWidget(self.toggle_button)

        right = QVBoxLayout()
        layout.addLayout(right, 5)
        right.addWidget(QLabel(f"一行一句话，每句不要超过 {SPEECH_MAX_LEN} 个字"))
        self.lines = QPlainTextEdit()
        self.lines.setPlaceholderText("例如：欢迎【宝宝们 家人们】来到直播间，现在是{时间}")
        right.addWidget(self.lines, 1)
        row = QHBoxLayout()
        right.addLayout(row)
        for text, action in (("导入话术", self.import_lines), ("导出话术", self.export_lines)):
            control = QPushButton(text)
            control.clicked.connect(action)
            row.addWidget(control)
        row.addStretch()
        self.load_group()

    def load_group(self):
        group = self.groups[self.current]
        for control, value in (
            (self.freq_min, group.freq_min),
            (self.freq_max, group.freq_max),
            (self.work_min, group.work_min),
            (self.work_max, group.work_max),
            (self.rest_min, group.rest_min),
            (self.rest_max, group.rest_max),
        ):
            control.setValue(value)
        self.order.setCurrentIndex(max(0, self.order.findData(group.order.value)))
        self.lines.setPlainText("\n".join(group.lines))

    def collect(self):
        group = self.groups[self.current]
        group.freq_min, group.freq_max = self.freq_min.value(), self.freq_max.value()
        group.work_min, group.work_max = self.work_min.value(), self.work_max.value()
        group.rest_min, group.rest_max = self.rest_min.value(), self.rest_max.value()
        group.order = SpeechOrder(self.order.currentData())
        group.lines = [line for line in self.lines.toPlainText().splitlines() if line.strip()]
        return group

    def save(self):
        self.collect()
        settings = replace(
            self.window.settings,
            speech_groups=[group.to_dict() for group in self.groups],
            speech_group_index=self.current,
        )
        return settings == self.window.settings or self.window.save_settings(settings)

    def switch_group(self, index):
        self.save()
        self.current = index
        self.load_group()
        self.save()

    def toggle(self):
        service, account_id = self.window.service, self.window.account_id
        if service.is_auto_speech_running(account_id):
            self.window.submit(self.toggle_button, service.stop_auto_speech, account_id)
            return
        group = self.collect()
        try:
            group.validate()
        except ValueError as error:
            self.window.report_error(AutomationError(str(error)))
            return
        self.save()
        self.window.submit(self.toggle_button, service.start_auto_speech, account_id, group)

    def import_lines(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入话术", "", "文本文件 (*.txt);;所有文件 (*)")
        if not path:
            return
        try:
            self.lines.setPlainText("\n".join(import_lines(Path(path))))
        except (OSError, ValueError) as error:
            self.window.report_error(AutomationError(f"导入失败：{error}"))
            return
        self.save()
        self.window.append_log(f"已导入场控话术：{path}")

    def export_lines(self):
        name = f"{self.groups[self.current].name}.txt"
        path, _ = QFileDialog.getSaveFileName(self, "导出话术", name, "文本文件 (*.txt)")
        if not path:
            return
        try:
            export_lines(Path(path), self.collect().lines)
        except OSError as error:
            self.window.report_error(AutomationError(f"导出失败：{error}"))
            return
        self.window.append_log(f"已导出场控话术：{path}")

    @property
    def controls(self):
        return (self.toggle_button,)

    def refresh(self, account_id, busy):
        running = bool(account_id and self.window.service.is_auto_speech_running(account_id))
        set_status(self.status, running, f"自动场控运行中（{self.groups[self.current].name}）")
        self.toggle_button.setText("停止自动场控" if running else "开启自动场控")
        self.toggle_button.setEnabled(bool(account_id) and not busy)
        self.group_box.setEnabled(not running)
