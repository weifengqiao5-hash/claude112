"""浏览器自动化。界面只用 create_service() 和 api.py 里的类型。"""

from __future__ import annotations

from .api import (
    AutomationError,
    AutomationService,
    BrowserNotFoundError,
    LogFn,
    NotLoggedInError,
    PageChangedError,
)

__all__ = [
    "AutomationError",
    "AutomationService",
    "BrowserNotFoundError",
    "LogFn",
    "NotLoggedInError",
    "PageChangedError",
    "create_service",
]


def create_service(log: LogFn, fake: bool = False) -> AutomationService:
    """fake=True 返回模拟服务；否则返回 B 实现的真实服务（xiaotudou/automation/playwright_service.py）。"""
    if fake:
        from .fake import FakeAutomationService

        return FakeAutomationService(log)
    from .playwright_service import PlaywrightAutomationService

    return PlaywrightAutomationService(log)
