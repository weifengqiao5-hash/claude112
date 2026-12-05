from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from typing import Any

import pytest

from xiaotudou.automation import (
    AutomationError,
    NotLoggedInError,
    PageChangedError,
    create_service,
)
from xiaotudou.config import profiles_dir
from xiaotudou.models import Account, ProductSource

pytestmark = pytest.mark.browser


def _open_account(service: Any, name: str = "测试店铺") -> Account:
    account = Account.new(name)
    service.open_account(account).result(timeout=30)
    return account


def _add_products(service: Any, account: Account, count: int = 3) -> int:
    return service.add_live_products(account.id, ProductSource.SHOWCASE, 1, count).result(timeout=30)


@pytest.fixture
def service(configure_env, chromium_ready):
    configure_env()
    logs: list[str] = []
    svc = create_service(logs.append)
    svc.start()
    yield svc, logs
    svc.shutdown()


def test_open_account_and_login(service):
    svc, logs = service
    account = _open_account(svc)

    assert svc.is_logged_in(account.id).result(timeout=10) is True
    assert any("已打开" in message for message in logs)


def test_add_live_products(service):
    svc, logs = service
    account = _open_account(svc)

    added = _add_products(svc, account, 3)

    assert added == 3
    assert any("添加第 3/3 个" in message for message in logs)


def test_remove_live_products(service):
    svc, _ = service
    account = _open_account(svc)
    assert _add_products(svc, account, 4) == 4

    removed = svc.remove_live_products(account.id, 2, 3).result(timeout=30)

    assert removed == 2


def test_set_selling_point(service):
    svc, logs = service
    account = _open_account(svc)
    _add_products(svc, account, 2)

    done = svc.set_selling_point(account.id, 1, 2, "限时特价").result(timeout=30)

    assert done == 2
    assert any("卖点设置完成：成功 2 个" in message for message in logs)


def test_selling_point_too_long_raises(service):
    svc, _ = service
    account = _open_account(svc)
    _add_products(svc, account, 1)

    with pytest.raises(AutomationError, match="最多 15 个字"):
        svc.set_selling_point(account.id, 1, 1, "特" * 16).result(timeout=15)


def test_explain_product(service):
    svc, logs = service
    account = _open_account(svc)
    _add_products(svc, account, 3)

    svc.explain_product(account.id, 2).result(timeout=20)

    assert any("讲解第 2 个商品" in message for message in logs)


def test_auto_popup_start_and_stop(service):
    svc, logs = service
    account = _open_account(svc)
    _add_products(svc, account, 3)

    svc.start_auto_popup(account.id, [1, 2], 1).result(timeout=20)
    assert svc.is_auto_popup_running(account.id) is True

    time.sleep(2.4)

    svc.stop_auto_popup(account.id).result(timeout=20)
    assert svc.is_auto_popup_running(account.id) is False
    assert sum("自动讲解" in message for message in logs) >= 2


def test_clear_cache_keeps_login_state(service):
    svc, _ = service
    account = _open_account(svc)
    profile = profiles_dir() / account.id
    cache = profile / "Default" / "Cache"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "keep-out.txt").write_text("cache", encoding="utf-8")
    marker = profile / "Default" / "Preferences"
    marker.write_text("登录状态", encoding="utf-8")

    svc.clear_cache(account.id).result(timeout=30)

    assert not cache.exists()
    assert marker.exists()


def test_not_logged_in_raises_not_logged_in(configure_env, chromium_ready):
    configure_env(logged_out=True)
    logs: list[str] = []
    svc = create_service(logs.append)
    svc.start()
    try:
        account = _open_account(svc)
        assert svc.is_logged_in(account.id).result(timeout=10) is False
        with pytest.raises(NotLoggedInError):
            svc.add_live_products(account.id, ProductSource.SHOWCASE, 1, 1).result(timeout=20)
        assert any("扫码登录" in message for message in logs)
    finally:
        svc.shutdown()


def test_missing_element_saves_screenshot(configure_env, chromium_ready):
    data = configure_env(open_button_regex="不存在的按钮XYZ")
    logs: list[str] = []
    svc = create_service(logs.append)
    svc.start()
    try:
        account = _open_account(svc)
        with pytest.raises(PageChangedError) as info:
            svc.add_live_products(account.id, ProductSource.SHOWCASE, 1, 1).result(timeout=30)
        assert "截图" in str(info.value)
        screenshots = list((data / "logs" / "screenshots").glob("*.png"))
        assert screenshots
    finally:
        svc.shutdown()


def test_shutdown_returns_within_ten_seconds(configure_env, chromium_ready):
    configure_env()
    logs: list[str] = []
    svc = create_service(logs.append)
    svc.start()
    _open_account(svc)

    gate = threading.Event()
    pending: Future[Any] = Future()
    # 故意塞一个会卡住的任务，验证 shutdown 不会一直等它。
    svc._tasks.put((lambda: gate.wait(30), pending))  # type: ignore[attr-defined]

    started = time.monotonic()
    svc.shutdown()
    elapsed = time.monotonic() - started

    gate.set()
    thread = getattr(svc, "_thread", None)
    if thread is not None:
        thread.join(timeout=2)

    assert elapsed < 10.0
