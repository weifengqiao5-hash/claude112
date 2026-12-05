# 任务书 C：打包与发布（交给 Antigravity）

> 把本文件全文贴给 Antigravity。仓库：`weifengqiao5-hash/claude112`，从 `dev` 分支开始。

## 你的角色

你是“小土豆”项目的**打包发布工程师（C）**。小土豆是一款自用的抖音直播带货辅助 Windows 桌面工具，
用 Python + PySide6 + Playwright 开发。界面（A）和自动化（B）由别人同时开发，你的工作和他们并行进行，
目标是：**代码一合并，GitHub 就能自动打出一个解压即用的 Windows 版本。**

**开工前先读：`AGENTS.md`、`docs/ARCHITECTURE.md`、`xiaotudou/main.py`（注意 `--self-check` 参数）。**
公共文件不能改。

## 交付内容

在分支 `feat/build` 上，只改 `packaging/**`、`.github/**`、`tools/**`、`xiaotudou/assets/**`、`README.md`、`docs/handoff/C.md`。

### 1. 图标
- 写 `tools/make_icon.py`，用 Pillow 画一个**原创**的卡通小土豆图标：圆润的土豆形状、金黄或棕色、简单的笑脸，配色和主色 `#E0A84A` 协调。
- 输出 `xiaotudou/assets/icon.png`（256×256）和 `packaging/icon.ico`（包含 16/32/48/64/128/256 多个尺寸）。生成的文件一起提交。
- Pillow 只是开发依赖，在 workflow 里单独安装，**不要**加进 requirements。

### 2. PyInstaller 配置：`packaging/xiaotudou.spec`
- 打成 onedir（文件夹形式，启动快、误报少），窗口程序（不弹黑框），exe 名称为 `小土豆.exe`，使用上面的图标。
- 入口用 `packaging/entry.py`（内容就是 `from xiaotudou.main import main; raise SystemExit(main())`）。
- 必须带上这些数据文件：`xiaotudou/automation/selectors.json`、`xiaotudou/assets/**`。
- 必须带上 Playwright 的 driver（`playwright/driver/**`，pyinstaller-hooks-contrib 一般会自动处理，**请验证**）。
  浏览器**不打包**：本程序通过 channel 调用本机的 Chrome 或 Edge。
- 排除不需要的大模块，例如 PySide6 的 WebEngine、3D、Multimedia，以减小体积。
- 注意：A 和 B 的代码这时可能还没写完。spec 里先用 `hiddenimports` 列出 `xiaotudou.ui.app` 和 `xiaotudou.automation.playwright_service`，
  在你的分支上可以先放两个临时占位文件自测，但**提交前要删掉占位文件**，并在 handoff 里说明。

### 3. GitHub Actions
**`.github/workflows/ci.yml`**（push 到任意分支、PR 时触发）
- `ubuntu-latest`：安装 requirements-dev，`ruff check`、`ruff format --check`，安装 chromium（`python -m playwright install --with-deps chromium`），用 `QT_QPA_PLATFORM=offscreen` 跑 `pytest -q`。
- `windows-latest`：用 `QT_QPA_PLATFORM=offscreen` 跑 `pytest -q -m "not browser"`。
- Python 3.12，开启 pip 缓存。

**`.github/workflows/release.yml`**（推送 `v*` 标签或手动触发 workflow_dispatch 时运行）
- `windows-latest`：安装依赖和 PyInstaller，执行 `pyinstaller packaging/xiaotudou.spec`。
- 冒烟测试：运行 `dist/小土豆/小土豆.exe --self-check` 并检查退出码为 0（这个参数不开窗口，main.py 已实现）。
- 打包成 `小土豆-<版本>-windows.zip`，里面附一份 `使用说明.txt`（从 README 精简）。
- 上传为 artifact；如果是标签触发，就创建 GitHub Release 并附上 zip。

### 4. `README.md`（面向不懂技术的用户，中文）
- 小土豆是什么、能做什么（按功能列出）、不能做什么（见 AGENTS.md 里不做的功能）。
- 下载和安装：从 Releases 下载 zip → 解压到**不含中文和空格**的路径（以免出问题）→ 双击 `小土豆.exe`。
- Windows 弹出“已保护你的电脑”时怎么办：点“更多信息”→“仍要运行”。说明原因：程序没有代码签名。
- 第一次使用：新增账号 → 打开巨量百应 → 在浏览器里扫码登录 → 添加商品。
- 账号风险提示：自动化操作可能违反平台规则，建议先用小号测试。
- 数据存放位置（`%APPDATA%\XiaoTuDou`）、怎样备份、怎样彻底删除。
- 抖音改版后功能失效：怎样修改 `selectors.json`。
- 常见问题：找不到 Chrome、杀毒软件误报、日志在哪里。
- 开发者部分：本地运行、测试、打包的命令。

### 5. 自测
- 在你的环境里能打包就本地打包；不能的话，就把分支推上去，用 GitHub Actions 的手动触发跑 release.yml，确认能产出 zip，并且 `--self-check` 通过（用临时占位文件）。
- 把 workflow 运行链接写进 handoff。

### 6. 交接
写 `docs/handoff/C.md`（做了什么、workflow 运行结果链接、zip 体积、没能验证的地方、需要协调的事项），
然后 `git push -u origin feat/build`。**不要推送到 dev 或 main，也不要开 PR。**

## 验收标准（总协调会逐条检查）
- [ ] 图标是原创的，ico 包含多个尺寸
- [ ] release.yml 能在 windows-latest 上产出 zip，`--self-check` 通过
- [ ] 包里有 playwright driver、selectors.json 和图标
- [ ] ci.yml 在两个系统上都能跑
- [ ] README 让不懂技术的人能照着用起来
- [ ] 没有改动不属于自己的文件，没有残留占位文件
