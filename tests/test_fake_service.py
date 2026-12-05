import pytest

from xiaotudou.automation import NotLoggedInError, create_service
from xiaotudou.models import Account, ProductSource


@pytest.fixture
def svc():
    logs: list[str] = []
    s = create_service(logs.append, fake=True)
    s._delay = 0  # type: ignore[attr-defined]
    s.start()
    s.logs = logs  # type: ignore[attr-defined]
    yield s
    s.shutdown()


def test_requires_open_account(svc):
    with pytest.raises(NotLoggedInError):
        svc.add_live_products("nope", ProductSource.SHOWCASE, 1, 3).result(timeout=5)


def test_add_remove_flow(svc):
    acc = Account.new("店铺")
    svc.open_account(acc).result(timeout=5)
    assert svc.is_logged_in(acc.id).result(timeout=5) is True
    assert svc.add_live_products(acc.id, ProductSource.SHOWCASE, 1, 5).result(timeout=5) == 5
    assert svc.remove_live_products(acc.id, 2, 3).result(timeout=5) == 2
    svc.start_auto_popup(acc.id, [1, 2], 1).result(timeout=5)
    assert svc.is_auto_popup_running(acc.id)
    svc.stop_auto_popup(acc.id).result(timeout=5)
    assert not svc.is_auto_popup_running(acc.id)
