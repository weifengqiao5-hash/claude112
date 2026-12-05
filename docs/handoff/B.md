# B 交接说明：浏览器自动化（巨量百应）

分支：`feat/automation`　负责人：DeepSeek（B）
开工基线：`dev` 分支 `470f698`（搭建小土豆公共骨架与三份任务书）

## 1. 做了什么

新增/修改的文件（都在 B 的文件归属内）：

| 文件 | 说明 |
|---|---|
| `xiaotudou/automation/playwright_service.py` | `PlaywrightAutomationService(log)`，完整实现 `api.py` 的 `AutomationService` 协议 |
| `xiaotudou/automation/selectors.json` | 网址、按钮文字、页面选择器，版本 1，`verified: false` |
| `tests/automation/fixtures/buyin_mock.html` | 仿巨量百应直播中控台的模拟页面 |
| `tests/automation/fixtures/selectors_test.json` | 测试专用覆盖配置，把网址指向模拟页面 |
| `tests/automation/conftest.py` | 测试环境（临时数据目录、无头 chromium、跳过逻辑） |
| `tests/automation/test_playwright_service.py` | 浏览器测试（10 个） |
| `tests/automation/test_selectors.py` | 选择器覆盖/容错的单元测试（2 个） |
| `docs/handoff/B.md` | 本文件 |

实现要点：

- **线程模型**：`start()` 只启动一个 daemon 后台线程，`sync_playwright().start()` 和所有页面对象都只在这个线程里创建和使用。每个公开方法把任务塞进 `queue.Queue` 后立刻返回 `Future`，后台线程逐个执行。`shutdown()` 用 8 秒 join 超时，卡住也能返回。
- **自动弹讲解**：不另开线程。后台线程主循环用 `queue.get(timeout=0.5)` 取任务，每轮顺带检查到点的讲解任务并在**同一个线程**里执行。`is_auto_popup_running()` 只读带锁的字典，立刻返回。
- **浏览器**：每个账号 `launch_persistent_context(user_data_dir=profiles/<id>, channel=浏览器类型, headless=False, no_viewport=True, args=["--start-maximized"])`。支持 `XIAOTUDOU_BROWSER_CHANNEL` 覆盖 channel（空字符串=用 Playwright 自带 chromium）。用户手动关掉窗口后，下次调用会发现并重新打开。没有做任何反检测。
- **登录**：`open_account` 没登录时只记日志“请在浏览器里扫码登录巨量百应，登录后再操作”，不报错。`is_logged_in` 根据网址关键字 + 页面元素判断。商品类操作前先检查登录，没登录抛 `NotLoggedInError`。
- **选择器**：程序自带 `selectors.json` 先加载，再用 `data_dir()/selectors.json` 深度合并覆盖（对象逐键合并，列表整体替换）。代码里没有写死按钮文字或 CSS，定位优先用 `role` / 文字 / placeholder。
- **出错处理**：每一步默认 15 秒超时（JSON 可改）。找不到元素抛 `PageChangedError`，消息里写明步骤和选择器名，同时整页截图到 `logs/screenshots/<时间>-<步骤>.png` 并写日志。
- **批量操作**：每个商品记一条“添加第 3/10 个”这类进度；单个失败记下来继续，最后返回成功数量。
- **卖点**：超过上限（`selectors.json` 里 `selling_point_limit`，公开资料显示为 15 字）直接抛 `AutomationError`，说明最多多少字、当前多少字。
- **清缓存**：先关浏览器，再删 `Default/Cache`、`Default/Code Cache`、`GPUCache`、`Default/Service Worker/CacheStorage`，保留 Cookies 和 Local Storage。
- **隐藏网页**：通过 CDP `Browser.getWindowForTarget` + `Browser.setWindowBounds` 把窗口移到 `left=-32000`，恢复时最大化。

## 2. 怎么测的

测试环境：Windows，Python 3.12，playwright 1.65.3，pytest 9.2.0，ruff 0.17.6；已执行 `python -m playwright install chromium`。

命令与结果：

```
ruff check .                 -> All checks passed!
ruff format --check .        -> 22 files already formatted
pytest -q                    -> 19 passed in 18.73s
```

其中自动化新增 13 个测试（11 个需要浏览器），覆盖：

| 测试 | 覆盖内容 |
|---|---|
| `test_open_account_and_login` | 打开模拟中控台、登录状态为真 |
| `test_add_live_products` | 从“橱窗商品”添加 3 个，返回 3，进度日志正确 |
| `test_remove_live_products` | 添加 4 个后删除第 2、3 个，返回 2 |
| `test_set_selling_point` | 给 1、2 号设置卖点，返回 2 |
| `test_selling_point_too_long_raises` | 16 字（上限 15）直接抛 `AutomationError` |
| `test_explain_product` | 对第 2 个点讲解 |
| `test_auto_popup_start_and_stop` | 自动讲解启动后 `is_auto_popup_running()` 为真，2.4 秒内至少弹 2 次，停止后为假 |
| `test_not_logged_in_raises_not_logged_in` | 未登录时商品操作抛 `NotLoggedInError`，日志提示扫码 |
| `test_missing_element_saves_screenshot` | 按钮选择器失效时抛 `PageChangedError`，生成 PNG 截图，消息含截图路径 |
| `test_shutdown_returns_within_ten_seconds` | 故意塞一个卡住 30 秒的任务，`shutdown()` 仍在 10 秒内返回 |
| `test_clear_cache_keeps_login_state` | 清缓存删掉 `Default/Cache`，保留其他配置（登录状态） |
| `test_user_selectors_override_base` / `test_broken_user_selectors_falls_back` | 用户覆盖文件合并、坏 JSON 回退 |

浏览器测试使用 `XIAOTUDOU_BROWSER_CHANNEL=""`（Playwright 自带 chromium）+ `XIAOTUDOU_HEADLESS=1` 无头运行。没装 chromium 的机器上，这些测试会自动跳过并提示安装命令，纯逻辑测试仍然会跑。

## 3. 选择器验证状态

**整体：`verified: false`，我没有登录过真实抖音账号，下面的“已验证”只到登录跳转这一层。**

2026-12-05 用本机 Chrome 无痕配置访问 `https://buyin.jinritemai.com/dashboard/live/control`，未登录时被重定向到 `www.douyinec.com`（本机网络随后连接被重置，没能进入登录页）。这验证了“未登录会跳到 `douyinec.com`”这一条判断，中控台内部页面没有验证。

| 选择器 / 配置 | 用途 | 状态 | 来源与把握 |
|---|---|---|---|
| `urls.live_console` | 中控台地址 | 公开资料核对，未登录验证 | 多个公开教程和开源项目都写 `https://buyin.jinritemai.com/dashboard/live/control` |
| `urls.login_keywords` | 判断登录页 | 已验证跳转域名 | 本机访问确实跳到 `www.douyinec.com`；`/mpa/account/login` 来自公开资料 |
| `login.logged_in_marker`（`[class^="goodsPanel"]`） | 判断已进中控台 | 未验证 | 开源项目 oba-live-tool 的百应选择器；类名前缀可能随改版变化 |
| `login.indicator`（“扫码登录”） | 判断登录页 | 未验证 | 公开教程常见文案，登录页实际文案可能是“登录”或“抖音扫码登录” |
| `add_product.open_button`（添加商品/添加直播商品） | 打开添加弹窗 | 未验证 | 公开教程两种叫法都有，用正则兼容 |
| `add_product.dialog`（role=dialog + 包含“添加”） | 添加弹窗 | 未验证 | 推测 |
| `add_product.source_tabs.*`（role=tab） | 选品车/最近添加/橱窗 | 未验证，把握较低 | 公开教程确认有这些来源；是否 `role=tab` 未知，可能只是普通 div/按钮 |
| `add_product.items`（`div[class^="goodsItem"]`） | 弹窗里的商品行 | 未验证，把握较低 | 借用直播商品列表的类名前缀，弹窗里可能叫 `productItem` 或用表格 |
| `add_product.item_checkbox` | 勾选商品 | 未验证 | 推测是 checkbox |
| `add_product.next_button` / `confirm_button` | 下一步 / 确认添加 | 未验证 | 公开教程确认有“确认添加”；是否有“下一步”未知，没有就自动跳过 |
| `live_products.items`（`div[class^="goodsItem"]`） | 直播商品列表 | 未验证 | 开源项目 oba-live-tool 的百应/抖店选择器，2025 年仍在用 |
| `live_products.item_action_area`（`div[class^="goodsAction"]`） | 商品操作按钮区 | 未验证 | 同上 |
| `live_products.explain_button`（按钮文字含“讲解”） | 点讲解 | 未验证 | 开源项目与公开教程都写“讲解/取消讲解” |
| `live_products.delete_button`（删除/移除/下架） | 删除商品 | 未验证，把握较低 | 公开教程更多说“下架”，真实按钮可能在“…”菜单里 |
| `live_products.delete_dialog` / `delete_confirm_button` | 删除确认 | 未验证，把握较低 | 推测 |
| `live_products.selling_point_button`（卖点/编辑） | 打开卖点编辑 | 未验证 | 公开教程说点铅笔图标，按钮可能只有图标没有文字 |
| `live_products.selling_point_input`（placeholder 含“卖点”） | 卖点输入框 | 未验证 | 推测 |
| `live_products.selling_point_save`（保存/确定） | 保存卖点 | 未验证 | 推测 |
| `selling_point_limit`（15） | 卖点字数上限 | 公开资料，未实测 | 公开教程说“可以输入 15 个字的卖点文案” |

## 4. 用户第一次真机测试步骤清单

> 前提：A 的界面已经合并，程序能用 `python -m xiaotudou` 启动；本机装了 Chrome 或 Edge。
> **一定先用小号测，不要拿正在带货的主号试。** 自动化第一次跑很可能因为页面改版停在某一步，这是预期内的，按第 5 节的说明改配置即可。

1. **确认环境**：关闭所有已经用同一个账号配置目录打开着的 Chrome 窗口（否则会提示“这个账号的浏览器已经打开着了”）。
2. **新建测试账号**：在小土豆里新建账号，名字写“测试小号”，浏览器选“谷歌浏览器”（没装 Chrome 就选 Edge）。
3. **打开巨量百应**：点“打开巨量百应”。预期：弹出一个独立浏览器窗口，进入直播中控台；如果跳转到登录页，程序日志显示“请在浏览器里扫码登录巨量百应，登录后再操作”。
4. **扫码登录**：用手机抖音扫浏览器里的二维码，选**测试小号**。登录成功后中控台应该出现商品列表；再点一次“打开巨量百应”，日志应显示“已打开【测试小号】的直播中控台”。
5. **未开播时测添加商品**：来源选“橱窗商品”，序号填 `1` 到 `3`，点“添加商品”。预期：日志依次出现“添加第 1/3 个”“添加第 2/3 个”“添加第 3/3 个”，中控台商品列表多出 3 个商品。
   - 如果弹窗没打开或按钮找不到：日志会出现“打开添加商品弹窗”失败和截图路径，把截图发给开发者，或按第 5 节自己改。
6. **测卖点**：序号填 `1` 到 `1`，卖点写“测试卖点”，点“设置卖点”。预期：日志“设置卖点完成：成功 1 个”，中控台第 1 个商品出现卖点。
7. **测删除**：序号填 `1` 到 `1`，点“删除商品”。预期：日志“删除完成：成功 1 个”，中控台商品少 1 个。
8. **开播后测讲解**（讲解按钮通常开播后才出现）：用测试小号开一场只有自己看的直播，序号填 `1`，点“讲解”。预期：直播间弹出第 1 个商品的讲解卡。
9. **测自动讲解**：序号填 `1,2`，间隔填 `60`，点“开始自动讲解”。预期：日志“开始自动讲解”，之后每 60 秒弹一次（先 1 号再 2 号循环）；点“停止自动讲解”后不再弹。
10. **测隐藏/清缓存**（界面有按钮时）：点“隐藏网页”，浏览器窗口应从屏幕上消失；点“显示网页”回来并最大化。点“清缓存”，浏览器关闭、缓存删掉，再次打开**不需要重新扫码**（Cookies 保留）。
11. **测退出**：关闭小土豆。预期：10 秒内退出，浏览器窗口一起关闭。

如果某一步失败：日志里会有“第 X 步找不到页面元素（选择器名）”和截图路径（`%APPDATA%\XiaoTuDou\logs\screenshots\`）。截图就是当时的页面，照着它改 `selectors.json` 即可。

## 5. 抖音改版后怎么改 `selectors.json`

**文件位置**：`%APPDATA%\XiaoTuDou\selectors.json`。如果设置了环境变量 `XIAOTUDOU_DATA_DIR`，就是该目录下的 `selectors.json`。不用重新打包。

**规则**：

- 只需要写“要改的那几项”，程序会把你写的项合并到自带配置上；对象逐键合并，列表整体替换。
- 所有 `css` / `role` / `name` / `name_regex` / `text` / `text_regex` / `placeholder` / `placeholder_regex` / `label` / `testid` 写法都和程序自带文件一致。
- 改完保存为 UTF-8，重启小土豆。日志会显示“已加载你自己的页面配置：……”。
- 如果 JSON 写坏了，程序会记一条警告并改用自带配置，不会崩溃。
- 改成功后把 `"verified"` 改成 `true`，`"version"` 加 1，方便以后追踪。

**例子 1：添加按钮文字变了**（只改 `name_regex`，`role` 会保留自带值）：

```json
{
  "version": 2,
  "verified": false,
  "add_product": {
    "open_button": {"role": "button", "name_regex": "新的按钮文字"}
  }
}
```

**例子 2：商品行换成了表格**：

```json
{
  "version": 2,
  "verified": false,
  "live_products": {
    "items": {"css": "table.product-list tr.product-row"},
    "item_action_area": {"css": "td.actions"},
    "explain_button": {"css": "button", "text_regex": "讲解"}
  }
}
```

**例子 3：选择器整体不想被合并、想完全替换**：把整段写全即可，对象会逐键覆盖；列表会整体替换。

**怎么找新选择器**：在浏览器里右键要点的按钮 →“检查”，看按钮文字；优先写文字（`text` / `name`），确实没有文字再写 `css`。类名带随机 hash 时只写稳定的前缀，例如 `div[class^="goodsItem"]`。

## 6. 没能验证的地方 / 已知问题

1. **没有真实账号**：所有中控台内部页面都没登录验证，第一次真机运行最可能卡在“添加商品弹窗”或“删除/卖点”按钮上，这是本任务最大的不确定项。
2. **添加弹窗结构是推测的**：商品行类名、三个来源标签是否 `role=tab`、是否有“下一步”，都可能和真实页面不同。失败时改 `add_product.*`。
3. **删除按钮不确定**：公开教程多写“下架”，真实的“删除”可能在“…”菜单里。现在正则兼容“删除/移除/下架”，但如果需要先点“…”再点菜单项，现有流程不支持，需要扩展选择器或逻辑。
4. **卖点编辑入口不确定**：可能只有铅笔图标没有文字；`selling_point_button` 现在匹配“卖点/编辑”，不行就改 `css` 或加 `label`。
5. **讲解按钮通常开播后才出现**：未开播时点讲解会报找不到元素，这是页面本身的状态，不是程序错。
6. **虚拟滚动只是尽力而为**：直播商品列表如果只渲染可视区域，程序会把列表底部滚进视野等新元素，但复杂分页/懒加载可能仍然找不到第 N 个。
7. **`set_browser_hidden` 依赖桌面浏览器**：无头模式不支持；窗口被移出屏幕后，任务栏图标可能还在，恢复时用“显示网页”。
8. **清缓存要求该账号浏览器已关闭**：如果同一配置目录被另一个浏览器进程占用，删除缓存可能失败（不会删 Cookies，但会记日志）。
9. **单队列串行**：所有账号共用一个后台线程，批量操作或慢页面会排队，界面不会卡但其他账号的操作会等。
10. **登录状态判断是“元素/网址”推断**：刚登录的一瞬间可能返回 False，界面上过一两秒再刷新即可；中控台如果被抖音换成 iframe/Shadow DOM，需要重写定位逻辑。
11. **`shutdown()` 卡住时**：最多等 8 秒；如果 Playwright 调用本身卡死，线程是 daemon，程序退出时会一起结束，但浏览器窗口可能残留。
12. **测试是模拟页面**：只能证明代码流程和模拟 DOM 一致，不能替代真机验证。

## 7. 需要协调的事项

1. **给 C（打包）**：PyInstaller 必须把 `xiaotudou/automation/selectors.json` 作为数据文件打进去，例如在 spec 的 `datas` 里加 `("xiaotudou/automation/selectors.json", "xiaotudou/automation")`。否则打包后启动会报“读取 selectors.json 失败”。
2. **给 C（CI）**：`pytest -q` 里的浏览器测试需要先 `python -m playwright install chromium`；没装时这些测试会自动跳过（不会报错），但想真正跑通就要在 Windows CI 里装。建议单独一步安装，别每次跑测试都下载。
3. **给 A（界面）**：
   - 程序启动时调用一次 `service.start()`，退出时调用 `service.shutdown()`；
   - 界面线程**不要**调用 `future.result()`，用 `add_done_callback` + Qt 信号更新界面；
   - 商品类操作失败时把 `str(e)` 原样展示给用户，里面的中文和截图路径是给用户看的；
   - `close_account` 和 `clear_cache` 会关闭浏览器，界面上“打开巨量百应”要能重新打开；
   - 自动讲解只在开播后可用，按钮状态用 `is_auto_popup_running()` 刷新；
   - “隐藏网页/显示网页”“清缓存”按钮分别接 `set_browser_hidden` / `clear_cache`。
4. **给总协调**：`requirements.txt`、`api.py`、`models.py` 等公共文件我没有改，也没有新增依赖。如果真机验证发现需要“先点…菜单”这类多步操作，需要在 `selectors.json` 里加“更多按钮”配置并改 `playwright_service.py` 的删除流程，属于 B 的分支内改动。
5. **给用户**：先用小号测；第一次失败是正常的，把 `logs/screenshots` 里的截图发回来，按第 5 节改配置通常就能继续。
