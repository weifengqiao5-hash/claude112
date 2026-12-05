# 任务书 B：浏览器自动化（交给 DeepSeek）

> 把本文件全文贴给 DeepSeek。仓库：`weifengqiao5-hash/claude112`，从 `dev` 分支开始。
> DeepSeek 需要在能读写文件、执行 git 命令的编程工具里运行（例如 Cline、Trae、Cursor 里选 DeepSeek 模型），网页版聊天做不了这个任务。

## 你的角色

你是“小土豆”项目的**浏览器自动化开发者（B）**。小土豆是一款自用的抖音直播带货辅助工具，
你要用 Playwright（Python 同步 API）操作**巨量百应**（buyin.jinritemai.com）的直播中控台，
完成添加/删除直播商品、设置卖点、讲解商品等操作。界面由 A 负责，打包由 C 负责。

**开工前先读：`AGENTS.md`、`docs/ARCHITECTURE.md`、`xiaotudou/automation/api.py`（你要实现的接口）、`xiaotudou/automation/fake.py`（参考实现）、`xiaotudou/models.py`、`xiaotudou/config.py`。**
上述公共文件不能改。

## 交付内容

在分支 `feat/automation` 上，只改 `xiaotudou/automation/playwright_service.py`、`xiaotudou/automation/selectors.json`、
`xiaotudou/automation/` 下你新建的其他文件、`tests/automation/**`、`docs/handoff/B.md`。

### 1. `PlaywrightAutomationService(log: LogFn)`，完整实现 `api.py` 里的 `AutomationService` 协议

**线程模型（重要）**：Playwright 同步 API 的对象只能在创建它的线程里使用。
- `start()` 启动**一个**专用后台线程，在里面执行 `sync_playwright().start()`。
- 每个公开方法把任务和一个新的 `Future` 放进 `queue.Queue` 后立即返回；后台线程逐个执行，结果或异常写进 Future。
- 自动弹讲解**不能另开线程操作页面**。后台线程的主循环用 `queue.get(timeout=0.5)` 取任务，每轮检查有没有到点的讲解任务，有就在本线程里执行。
- `is_auto_popup_running()` 读一个线程安全的标志，立即返回。
- `shutdown()`：停止所有自动讲解，关闭所有浏览器，停止 Playwright，10 秒内返回；即使有任务卡住也要能退出（daemon 线程加超时）。

**浏览器**
- 每个账号用 `launch_persistent_context(user_data_dir=profiles_dir()/account.id, channel=account.browser.value, headless=False, no_viewport=True, args=["--start-maximized"])`。
- 本机没装对应浏览器时抛 `BrowserNotFoundError`，提示：“没有找到谷歌浏览器，请安装 Chrome，或在账号设置里改用 Edge”。
- 测试时允许用环境变量 `XIAOTUDOU_BROWSER_CHANNEL` 覆盖 channel（空字符串表示用 Playwright 自带的 chromium）。
- **不要做任何反检测**：不伪装指纹，不用 stealth，不改 webdriver 标志，不绕过验证码。
- 用户手动关掉浏览器窗口后，下次调用要能发现并重新打开，或者给出清楚的报错，不能卡死。

**登录**
- `open_account` 打开直播中控台。没登录时页面会跳转到登录页，这时不报错，只记一条日志：“请在浏览器里扫码登录巨量百应，登录后再操作”。
- `is_logged_in` 根据当前网址或页面元素判断。
- 商品类操作前先检查登录状态，没登录就抛 `NotLoggedInError`。

**页面操作**
- 所有网址、按钮文字、选择器都写在 `selectors.json` 里，代码里不能写死。加载顺序：先读程序自带的那份，再用 `data_dir()/selectors.json`（用户覆盖文件）里的同名键覆盖。
- 定位元素时**优先用文字和角色**（`get_by_role`、`get_by_text`、`get_by_placeholder`），尽量别用带随机 hash 的 CSS class。
- 每一步都要设置合理的超时（默认 15 秒）。找不到元素时抛 `PageChangedError`，消息里要写清楚是哪一步、哪个选择器的名字。同时把整页截图保存到 `logs_dir()/screenshots/<时间>-<步骤>.png`，并在日志里给出截图路径。
- 点击之间加 0.3–0.8 秒的固定小延迟（可配置），目的是让页面加载完成、避免点错，不是为了躲检测。
- 批量操作时每处理一个商品记一条进度日志（例如“添加第 3/10 个”）；单个商品失败时记录下来并继续处理下一个，最后返回成功的数量。
- `set_selling_point`：卖点超过平台字数上限时，直接抛 `AutomationError` 说明原因。
- `clear_cache`：关闭该账号的浏览器，删除配置目录下的 `Default/Cache`、`Default/Code Cache`、`GPUCache`、`Default/Service Worker/CacheStorage`，**保留** Cookies 和 Local Storage。
- `set_browser_hidden`：通过 CDP `Browser.getWindowForTarget` 和 `Browser.setWindowBounds` 把窗口移到屏幕外（left=-32000），或者移回来并最大化。

### 2. `selectors.json`
- 写明 `"version"` 和 `"verified": false/true`。每个选择器在 `docs/handoff/B.md` 里注明来源：是在真实页面上验证过的，还是根据公开资料或推测写的。
- 网址起点参考：巨量百应直播中控台，请自行查证当前的真实地址并写进 JSON。

### 3. 测试（`tests/automation/`）
你**登录不了真实的抖音账号**，所以要这样测：
- 写一个模拟页面 `tests/automation/fixtures/buyin_mock.html`，仿照中控台的结构：商品列表、添加商品弹窗（含三个来源标签）、讲解按钮、卖点输入框、删除确认框。用 JS 模拟各种状态的变化。
- 再写一个测试专用的 selectors 文件指向模拟页面，用 Playwright 自带的 chromium 跑（`XIAOTUDOU_BROWSER_CHANNEL=""`，headless）。
- 测试覆盖：添加/删除/卖点/讲解的成功路径、元素缺失时抛 `PageChangedError` 并生成截图、未登录时抛 `NotLoggedInError`、自动讲解的开始和停止、`shutdown` 能在 10 秒内返回。
- 用 `pytest.mark.browser` 标记需要浏览器的测试。

### 4. 自测命令
```
pip install -r requirements-dev.txt
python -m playwright install chromium
ruff check . && ruff format --check .
pytest -q
```

### 5. 交接
写 `docs/handoff/B.md`，必须包含：
- 每个选择器的验证状态表（已在真实页面验证 / 未验证）；
- **用户第一次真机测试的步骤清单**：先在小号上测，然后按什么顺序点、每一步预期看到什么；
- 抖音改版后，用户怎样修改 `selectors.json`；
- 没能验证的地方、已知问题、需要协调的事项。

然后 `git push -u origin feat/automation`。**不要推送到 dev 或 main，也不要开 PR。**

## 验收标准（总协调会逐条检查）
- [ ] 完整实现协议，方法签名和 `api.py` 完全一致
- [ ] 所有 Playwright 调用都在同一个后台线程里
- [ ] 选择器全部放在 JSON 里，支持用户覆盖文件
- [ ] 用模拟页面跑的测试全部通过，`shutdown` 不卡
- [ ] 没有任何反检测代码
- [ ] ruff 和 pytest 全部通过，没有改动不属于自己的文件
