# 小土豆：所有 AI 协作者必读

小土豆是一款**自用**的抖音直播带货辅助工具，Windows 桌面程序（Python + PySide6 + Playwright）。
三个 AI 分工开发，由总协调（Claude）检查并合并。开工前请先读完本文和 `docs/ARCHITECTURE.md`。

## 分工与文件归属

| 角色 | 负责 | 只能改这些文件 | 分支 |
|---|---|---|---|
| A 界面 | 启动器、主窗口、各页面 | `xiaotudou/ui/**`、`tests/ui/**`、`docs/handoff/A.md` | `feat/ui` |
| B 自动化 | 用 Playwright 操作巨量百应 | `xiaotudou/automation/**`（除 `api.py`、`fake.py`、`__init__.py`）、`tests/automation/**`、`docs/handoff/B.md` | `feat/automation` |
| C 打包发布 | 图标、PyInstaller、GitHub Actions、使用说明 | `packaging/**`、`.github/**`、`tools/**`、`xiaotudou/assets/**`、`README.md`、`docs/handoff/C.md` | `feat/build` |

**公共约定文件不许改**：`xiaotudou/models.py`、`xiaotudou/config.py`、`xiaotudou/main.py`、
`xiaotudou/automation/api.py`、`xiaotudou/automation/fake.py`、`xiaotudou/automation/__init__.py`、
`pyproject.toml`、`requirements*.txt`、`AGENTS.md`、`docs/ARCHITECTURE.md`。
如果确实需要改，**不要动手**，把需求写进自己的 `docs/handoff/X.md` 的“需要协调的事项”，由总协调处理。
需要新的依赖包时也是这样处理。

## 工作流程

1. 从 `dev` 分支切出自己的分支（见上表）。
2. 开发时随时自测，提交前必须全部通过：
   ```
   pip install -r requirements-dev.txt
   ruff check . && ruff format --check .
   pytest -q            # 界面测试需要设置 QT_QPA_PLATFORM=offscreen
   ```
3. 写 `docs/handoff/X.md`，内容包括：做了什么、怎么测的、**哪些地方没能验证**、已知问题、需要协调的事项。
4. 把自己的分支推送到 GitHub。**不要推送到 `main` 或 `dev`，不要合并别人的分支，不要开 PR。** 合并由总协调完成。

## 代码规范

- Python 3.11+，目标系统是 Windows 10/11；代码也要能在 Linux 上跑测试。
- 界面文字、注释、报错信息一律用**中文**，报错要让不懂技术的人看得懂，并告诉他下一步该怎么做。
- 不要新增全局可变状态；路径一律用 `xiaotudou.config` 里的函数获取。
- 不要提交密码、账号、手机号等个人信息。

## 不做的功能（硬性规定）

- 不保存抖音账号密码：登录一律在浏览器里扫码或由用户手动完成，登录状态保存在浏览器配置目录里。
- 不做“音频伪原创”、去重或规避原创检测。
- 不显示虚假的成交额、在线人数等数据。
- 不做反检测：不伪装浏览器指纹，不用 stealth 插件，不绕过验证码或风控。
- 不做注册、充值、授权码这类收费功能，因为本软件仅供自用。
- 不照搬其他商业软件的名称、Logo 和界面外观。
