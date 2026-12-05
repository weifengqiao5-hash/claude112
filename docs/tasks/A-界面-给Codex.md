# 任务书 A：界面（交给 Codex）

> 把本文件全文贴给 Codex。仓库：`weifengqiao5-hash/claude112`，从 `dev` 分支开始。

## 你的角色

你是“小土豆”项目的**界面开发者（A）**。小土豆是一款自用的抖音直播带货辅助 Windows 桌面工具，
用 Python + PySide6 开发。另外有人负责浏览器自动化（B）和打包发布（C），由总协调合并。

**开工前先读：`AGENTS.md`、`docs/ARCHITECTURE.md`、`xiaotudou/automation/api.py`、`xiaotudou/models.py`、`xiaotudou/config.py`。**
上述公共文件不能改。

## 交付内容

在分支 `feat/ui` 上，只改 `xiaotudou/ui/**`、`tests/ui/**`、`docs/handoff/A.md`。

### 1. `xiaotudou/ui/app.py`：`run(store: Store, fake: bool) -> int`
- 创建 `QApplication`，应用名“小土豆”，支持高分屏。
- 加载全局样式：深色主题，主色用**土豆金 `#E0A84A`**，配深棕或深灰背景。风格要原创，不要模仿其他软件。
- 如果存在 `xiaotudou/assets/icon.png`（由 C 提供）就设为窗口图标，没有也不能报错。
- 创建一个 `LogBus(QObject)`，带信号 `message(str)`；调用 `service = create_service(log=bus.message.emit, fake=fake)`，然后 `service.start()`。
- 显示启动器窗口；`app.aboutToQuit` 时调用 `service.shutdown()`。
- 返回 `app.exec()`。

### 2. 启动器窗口
- 标题：“欢迎使用小土豆 · 请选择版本启动”。
- 平台单选：只有“抖音橱窗版”可选；再放一个灰色、不可点的“更多平台（敬请期待）”。
- 按钮“启动抖音橱窗版”：关闭启动器，打开主窗口。
- 不需要登录、注册、充值（本软件自用）。

### 3. 主窗口（约 1200×800，可缩放）
标题：`小土豆 - 抖音橱窗版 v{__version__}`。左侧导航栏，右侧页面区，底部是日志区。

**日志区**（所有页面共用）
- 显示 `LogBus` 的消息，每行加时间前缀 `12月5日 14:08:55`；错误用红色显示。
- 右上角显示“已运行 X 分 Y 秒”；提供“清空日志”按钮。

**页面 1：直播账号与商品**
- 左侧“直播账号”区：
  - 账号下拉框，按钮：新增账号（输入名称并选浏览器）、改名、删除（要确认）。
  - 浏览器单选：谷歌浏览器（推荐）或 Edge，按账号保存。
  - 按钮：打开巨量百应、检查登录状态、隐藏网页/显示网页（切换）、清理缓存（要确认）。
  - 账号增删改都要通过 `store.save_accounts()` 保存，当前账号记到 `settings.last_account_id`。
  - 首次打开时提示：“首次使用请在弹出的浏览器里扫码登录巨量百应”。
- 右侧“直播商品管理”区：
  - 商品来源单选：选品车 / 最近添加的全部商品 / 橱窗商品，加上“从第 [1] 到第 [N] 个”两个数字框（1–500），然后是“添加直播商品”按钮。
  - 卖点：文本框（最多 15 字，实时显示字数），区间数字框，“设置商品卖点”按钮。
  - 删除：区间数字框，“删除直播商品”按钮，**必须二次确认**。
  - 讲解单个商品：序号数字框 + “讲解”按钮。
- 页脚小字：“本软件仅供自用，请遵守平台规则，话术请根据直播内容自行设置。”

**页面 2：自动弹讲解**
- 输入要循环讲解的商品序号，支持 `1,3,5-8` 这种写法。写一个纯函数 `parse_indices(text) -> list[int]`，格式错误时抛 `ValueError` 并带中文说明。
- 间隔秒数（10–3600），开始/停止按钮，状态灯（运行中 / 已停止），每秒用 `service.is_auto_popup_running()` 刷新。
- 序号和间隔保存到 `Settings.auto_popup_indices` 和 `Settings.auto_popup_interval_sec`。

**页面 3：关于**
- 版本号、数据目录路径（带“打开文件夹”按钮）、`selectors.json` 用途说明（抖音改版时可以修改这个文件）、免责声明。

### 4. 异步与报错（重要）
- 写一个通用工具，例如 `run_task(future, on_ok, on_err)`：用 `future.add_done_callback` 加 Qt 信号回到主线程。
  **主线程里绝不调用 `future.result()` 阻塞等待。**
- 操作进行中禁用对应按钮，完成后恢复。
- 捕获 `AutomationError`：日志里标红，并弹出 `QMessageBox` 显示 `str(e)`。
  `NotLoggedInError` 的提示要引导用户先点“打开巨量百应”。
- 其他未知异常：日志标红，弹窗提示“操作失败，详情见日志”，并用 `logging.exception` 记到文件。
- 没有选中账号时，商品相关按钮全部禁用。

### 5. 测试（`tests/ui/`，使用 pytest-qt 和模拟服务）
- `parse_indices` 的单元测试，覆盖正常写法、空格、重复、倒序区间、非法字符。
- 主窗口冒烟测试：新增账号 → 打开巨量百应 → 添加商品 → 日志里出现“[模拟]”。
- 测试运行时设置 `QT_QPA_PLATFORM=offscreen`，数据目录用 `tmp_path`。

### 6. 自测命令
```
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
QT_QPA_PLATFORM=offscreen pytest -q
python -m xiaotudou --fake     # 有图形界面的话，手动点一遍
```

### 7. 交接
写 `docs/handoff/A.md`（做了什么、怎么测的、没能验证的地方、已知问题、需要协调的事项），
然后 `git push -u origin feat/ui`。**不要推送到 dev 或 main，也不要开 PR。**

## 验收标准（总协调会逐条检查）
- [ ] `python -m xiaotudou --fake` 能跑完整个流程，没有报错，界面不卡顿
- [ ] 主线程里没有 `.result()` 调用
- [ ] 所有按钮都有中文提示，出错有可读的提示
- [ ] 账号、设置重启后还在
- [ ] ruff 和 pytest 全部通过
- [ ] 没有改动不属于自己的文件
