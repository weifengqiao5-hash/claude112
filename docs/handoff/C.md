# 交接文档 C：打包与发布

## 1. 做了什么

所有改动均在 `feat/build` 分支完成，且严格限定在 C 负责的文件范围内，未改动任何公共约定文件。

### 1.1 原创卡通图标
- 新增 [`tools/make_icon.py`](../../tools/make_icon.py)：使用 Pillow 在 1024×1024 画布上绘制原创卡通小土豆图标（圆润土豆外形、暖深棕描边、土豆金 `#E0A84A` 主色与明暗层次、头顶小嫩芽、笑脸与腮红），超采样缩放输出。
- 生成并提交：
  - [`xiaotudou/assets/icon.png`](../../xiaotudou/assets/icon.png)（256×256 RGBA）
  - [`packaging/icon.ico`](../../packaging/icon.ico)（包含 16、32、48、64、128、256 共 6 个尺寸）
- Pillow 未写入 `requirements.txt` / `requirements-dev.txt`，仅在开发或 `release.yml` 构建期单独安装。

### 1.2 PyInstaller 打包与产物校验
- 新增 [`packaging/entry.py`](../../packaging/entry.py)：调用 `xiaotudou.main.main` 并返回退出码。
- 新增 [`packaging/xiaotudou.spec`](../../packaging/xiaotudou.spec)：
  - 采用 `onedir` 模式、窗口程序（`console=False`，不弹黑框），输出 `dist/小土豆/小土豆.exe`，嵌入 `packaging/icon.ico`。
  - 打包数据文件：`xiaotudou/automation/selectors.json`、`xiaotudou/assets/**`，并显式收集 `playwright/driver/**`（不打包任何浏览器内核，运行期通过 channel 调用本机 Chrome 或 Edge）。
  - `hiddenimports` 显式列出 `xiaotudou.ui.app` 与 `xiaotudou.automation.playwright_service`。
  - 排除未使用的 PySide6 大模块（WebEngine、3D、Multimedia、Quick/QML、Charts、PDF 等）与开发工具，并在 `Analysis` 后对动态库做兜底过滤。
- 新增 [`packaging/使用说明.txt`](../../packaging/使用说明.txt)：面向非技术用户的精简纯文本说明，打包时以 UTF-8 BOM 写入发布目录，避免 Windows 记事本乱码。
- 新增 [`tools/package_release.py`](../../tools/package_release.py)：
  - 校验 `_internal/xiaotudou/automation/selectors.json`、`_internal/xiaotudou/assets/icon.png`、`_internal/playwright/driver` 是否齐全；
  - 在隔离数据目录下运行 `dist/小土豆/小土豆.exe --self-check` 并验证退出码为 0（失败时打印日志）；
  - 复制 `使用说明.txt` 并以 UTF-8 编码打成 `小土豆-<版本>-windows.zip`。

### 1.3 GitHub Actions 工作流
- 新增 [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)：
  - 任意分支 `push` 及 `pull_request` 触发，Python 3.12 + pip 缓存。
  - `ubuntu-latest`：安装系统图形库（`libegl1`、`libgl1`、`libxkbcommon0`）与 `requirements-dev.txt`，执行 `ruff check .`、`ruff format --check .`、`python -m playwright install --with-deps chromium`，并在 `QT_QPA_PLATFORM=offscreen` 下运行 `python -m pytest -q`。
  - `windows-latest`：安装 `requirements-dev.txt`，在 `QT_QPA_PLATFORM=offscreen` 下运行 `python -m pytest -q -m "not browser"`。
- 新增 [`.github/workflows/release.yml`](../../.github/workflows/release.yml)：
  - 推送 `v*` 标签或手动 `workflow_dispatch` 触发，运行于 `windows-latest`（Python 3.12 + pip 缓存）。
  - 安装 `requirements-dev.txt` 与 `pillow`，执行 `pyinstaller --clean --noconfirm packaging/xiaotudou.spec`，调用 `tools/package_release.py` 完成 `--self-check` 冒烟测试、产物校验和压缩包生成。
  - 上传 `小土豆-<版本>-windows.zip` 为 Artifact；若为 `v*` 标签触发，自动创建或更新对应的 GitHub Release 并附上压缩包。

### 1.4 中文使用说明
- 重写 [`README.md`](../../README.md)：涵盖软件简介、功能列表、明确不做的功能、免安装下载与解压路径注意、Windows SmartScreen“已保护你的电脑”处理、首次使用流程、账号风险提示、`%APPDATA%\XiaoTuDou` 数据存放/备份/彻底卸载、抖音改版后修改 `selectors.json` 方法、常见问题及开发者本地运行/测试/打包命令。

---

## 2. 怎么测的与验证结果

### 2.1 本地代码检查与单元测试（Windows 10 / Python 3.12.10）
- `ruff check .`：全部通过（0 错误）。
- `ruff format --check .`：全部 20 个文件格式通过。
- `QT_QPA_PLATFORM=offscreen python -m pytest -q`：6 passed。

### 2.2 图标校验
- 运行 `python tools/make_icon.py` 生成 `xiaotudou/assets/icon.png` 与 `packaging/icon.ico`。
- 使用 Pillow 检查并目视确认：`icon.png` 为 256×256 RGBA 原创卡通小土豆；`icon.ico` 包含 `[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]`。

### 2.3 本地 Windows PyInstaller 打包与冒烟测试
由于 A（界面）与 B（自动化）分支尚未合入 `dev`，自测时临时放置了 3 个最小占位文件（`xiaotudou/ui/app.py`、`xiaotudou/automation/playwright_service.py`、`xiaotudou/automation/selectors.json`），执行完整打包流程后已全部删除：

1. `pyinstaller --clean --noconfirm packaging/xiaotudou.spec`：构建成功（退出码 0），`icon.ico` 成功写入 `小土豆.exe`，未打入 WebEngine / 3D / Multimedia / QML 等大模块。
2. `python tools/package_release.py`：
   - 产物校验通过：`_internal/xiaotudou/automation/selectors.json`、`_internal/xiaotudou/assets/icon.png`、`_internal/playwright/driver`（共 145 项，验证 `_internal/playwright/driver/node.exe --version` 输出 `v26.14.0`）全部齐全。
   - `--self-check` 通过（退出码 0，日志输出 `self-check 通过`）。
   - 生成发布压缩包：`小土豆-v0.1.0-windows.zip`，**压缩包体积：78.56 MB**（其中主要体积为 Playwright 必需的 `node.exe` 与 PySide6 核心库，未包含浏览器内核）。
3. 将 `小土豆-v0.1.0-windows.zip` 解压到独立临时目录，确认顶层包含 `小土豆.exe`、`_internal/`、`使用说明.txt`，执行解压后的 `小土豆.exe --self-check` 返回退出码 0。
4. 清理所有临时占位文件及 `build/`、`dist/`，再次运行 `ruff check .`、`ruff format --check .`、`python -m pytest -q` 全部通过，`git status` 确认无占位文件残留。

### 2.4 GitHub Actions 运行链接
- 当前本机 Git 凭证管理器尚未登录 GitHub，暂未完成远端推送；推送 `feat/build` 后将自动触发 `CI` 工作流（链接位于 `https://github.com/weifengqiao5-hash/claude112/actions`）。
- 打包与 `--self-check` 已在本机 Windows 10（Python 3.12.10）完成端到端实测验证，结果见 2.3 节。

---

## 3. 哪些地方没能验证

1. **A 与 B 真实代码合入后的打包与图形界面启动**：当前 `dev` 上尚无 A 的界面模块和 B 的 Playwright 自动化模块，本次本地打包和 `--self-check` 使用临时占位文件验证。A、B、C 合并后需重新跑一次 `release.yml` 并在 Windows 桌面环境双击 `小土豆.exe` 验证真实窗口、图标显示与完整业务流程。
2. **`release.yml` 在 `windows-latest` 上的实际运行及 `v*` 标签自动发布 GitHub Release**：按协作规则不能在 `feat/build` 保留占位文件、也不能向 `dev`/`main` 推送或打发布标签，因此 `release.yml` 的云端执行和 Release 创建需在三方合并到 `dev`（或打首个测试标签）后验证。
3. **无 Chrome 环境下切换 Edge 以及杀毒软件实机拦截表现**：未在全新无 Chrome 的 Windows 机器上实测。

---

## 4. 已知问题

- 打包体积约为 **78.56 MB**（解压后 `playwright/driver/node.exe` 约 95 MB，PySide6 核心库与 `opengl32sw.dll` 约 50 MB），属于 Playwright + PySide6 的常规体积基线；已排除 WebEngine/3D/Multimedia 等非必要模块，避免体积膨胀到 200 MB 以上。

---

## 5. 需要协调的事项

1. **建议在 `pyproject.toml` 补充 `pythonpath = ["."]`**：
   - 目前 `pyproject.toml` 的 `[tool.pytest.ini_options]` 没有 `pythonpath = ["."]`，也没有打包安装配置，直接执行 `pytest -q` 会报 `ModuleNotFoundError: No module named 'xiaotudou'`。
   - 本分支未修改公共文件 `pyproject.toml`，已在 `.github/workflows/ci.yml` 与 `README.md` 中统一使用 `python -m pytest -q`（并在 CI 设置 `PYTHONPATH: .`）。建议总协调后续在 `pyproject.toml` 中补充 `pythonpath = ["."]`，使 `AGENTS.md` 中的 `pytest -q` 可直接通过。
2. **确认 A 与 B 读取打包内资源的方式**：
   - 打包后 `xiaotudou/assets/icon.png` 与 `xiaotudou/automation/selectors.json` 位于 `_internal/xiaotudou/...`（即 `sys._MEIPASS/xiaotudou/...`，与冻结模块的 `__file__` 对应）。
   - 请总协调合并时确认 A（读取 `icon.png`）和 B（读取默认 `selectors.json`）均基于 `Path(__file__)` 或 `importlib.resources` 定位内置文件，避免依赖当前工作目录 `Path("xiaotudou/...")`。
3. **合并后的发布验证步骤**：
   - 合并 A、B、C 到 `dev` 后，建议先在 GitHub Actions 页面手动触发 `Release Windows`（`workflow_dispatch`），确认产物 zip 生成且 `--self-check` 通过，再打 `v0.1.0` 标签触发正式 Release。
