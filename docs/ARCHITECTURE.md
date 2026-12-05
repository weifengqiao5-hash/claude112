# 小土豆架构说明

## 目录结构

```
xiaotudou/
  __init__.py          版本号
  __main__.py          python -m xiaotudou
  main.py              入口：解析参数，--fake 使用模拟服务，--self-check 用于打包后的冒烟测试   [公共]
  models.py            Account / Settings / BrowserKind / ProductSource                        [公共]
  config.py            数据目录、Store（accounts.json / settings.json 读写）                    [公共]
  automation/
    __init__.py        create_service(log, fake) 工厂                                          [公共]
    api.py             AutomationService 协议 + 异常类型（界面和自动化之间的接口约定）            [公共]
    fake.py            模拟服务，不开浏览器                                                     [公共]
    playwright_service.py  真实实现 PlaywrightAutomationService(log)                           [B]
    selectors.json     巨量百应页面的网址、按钮文字和选择器                                       [B]
  ui/
    app.py             run(store, fake) -> int：创建 QApplication、服务和启动器窗口                [A]
    ...                其余文件由 A 自行组织                                                    [A]
  assets/
    icon.png           程序图标                                                               [C]
packaging/             PyInstaller 配置、icon.ico                                             [C]
.github/workflows/     CI 与 Windows 打包发布                                                  [C]
tests/                 测试：tests/ui/ 归 A，tests/automation/ 归 B
```

## 运行流程

```
main.py
  └─ ui.app.run(store, fake)
       ├─ service = automation.create_service(log=界面日志信号.emit, fake=fake)
       ├─ service.start()
       ├─ 启动器窗口 → 选“抖音橱窗版” → 主窗口
       └─ 退出时 service.shutdown()
```

## 界面与自动化之间的约定（细节见 `xiaotudou/automation/api.py`）

- 界面只通过 `AutomationService` 协议调用自动化，所有方法立即返回 `Future`。
- 界面用 `future.add_done_callback` 加 Qt 信号回到主线程更新界面；**界面线程里绝不调用 `future.result()`**。
- `log(msg)` 会在后台线程里被调用，界面必须用信号转发后再显示。
- 失败时 Future 里放 `AutomationError` 的子类，`str(e)` 是可以直接弹给用户看的中文。
- 商品序号从 1 开始，区间两端都包含。

## 数据存储

- 数据根目录：Windows 下是 `%APPDATA%\XiaoTuDou`，可用环境变量 `XIAOTUDOU_DATA_DIR` 覆盖。
- `accounts.json`：账号列表（不含密码）。
- `settings.json`：全局设置。
- `profiles/<账号id>/`：每个账号独立的浏览器配置目录，里面保存登录状态。
- `selectors.json`（可选）：用户自己的覆盖文件，优先级高于程序自带的那份，抖音改版时不用重新打包就能修。
- `logs/`：运行日志和出错时的截图。
