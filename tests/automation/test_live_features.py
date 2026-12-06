"""新功能在模拟中控台上的浏览器测试：商品弹窗计划、自动排序、智能客服、自动场控。"""

from __future__ import annotations

import time
from typing import Any

import pytest

from xiaotudou.automation import AutomationError, create_service
from xiaotudou.features.popup import PopupPlan
from xiaotudou.features.reply import ReplyGroup, ReplyRule
from xiaotudou.features.sorting import SortKey, SortPlan
from xiaotudou.features.speech import SpeechGroup, SpeechOrder
from xiaotudou.models import Account, ProductSource

pytestmark = pytest.mark.browser


@pytest.fixture
def ready(configure_env, chromium_ready):
    configure_env()
    logs: list[str] = []
    svc = create_service(logs.append)
    svc.start()
    account = Account.new("测试店铺")
    svc.open_account(account).result(timeout=30)
    yield svc, account, logs
    svc.shutdown()


def _eval(svc: Any, account: Account, script: str, *args: Any) -> Any:
    """在后台线程里执行页面脚本（Playwright 对象只能在那个线程用）。"""
    page = svc._pages[account.id]  # noqa: SLF001 - 测试专用
    return svc._submit(lambda: page.evaluate(script, *args)).result(timeout=10)  # noqa: SLF001


def _wait(predicate, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.2)
    raise AssertionError("等待超时")


def test_single_popup_repops_same_product(ready):
    svc, account, logs = ready
    svc.add_live_products(account.id, ProductSource.SHOWCASE, 1, 3).result(timeout=30)
    plan = PopupPlan.single(2, 3, 3)
    plan.min_sec = plan.max_sec = 3
    svc.start_popup_plan(account.id, plan).result(timeout=20)
    assert svc.is_auto_popup_running(account.id)
    assert "单品弹窗" in svc.popup_description(account.id)

    _wait(lambda: _eval(svc, account, "() => window.__explainCount") >= 2, timeout=12)
    svc.stop_auto_popup(account.id).result(timeout=20)

    assert not svc.is_auto_popup_running(account.id)
    assert _eval(svc, account, "() => window.__explaining()") == ["橱窗商品 B"]


def test_popup_plan_rejects_bad_interval(ready):
    svc, account, _ = ready
    with pytest.raises(AutomationError, match="不能少于"):
        svc.start_popup_plan(account.id, PopupPlan.single(1, 1, 1)).result(timeout=20)


def test_auto_sort_by_price_with_locked_position(ready):
    svc, account, logs = ready
    svc.add_live_products(account.id, ProductSource.SELECTION_CART, 1, 5).result(timeout=30)
    # 价格：A 59.9  B 19.9  C 99  D 39  E 9.9；锁定第 1 个（A）不动
    plan = SortPlan(SortKey.PRICE_ASC, locked=[1], min_sec=60, max_sec=60)
    svc.start_auto_sort(account.id, plan).result(timeout=60)

    order = _eval(svc, account, "() => window.__liveOrder()")
    assert [name[-1] for name in order] == ["A", "E", "B", "D", "C"]
    assert svc.is_auto_sort_running(account.id)
    svc.stop_auto_sort(account.id).result(timeout=20)
    assert not svc.is_auto_sort_running(account.id)


def test_auto_sort_by_sales_understands_wan(ready):
    svc, account, _ = ready
    svc.add_live_products(account.id, ProductSource.SELECTION_CART, 1, 4).result(timeout=30)
    # 成交金额：A 1.2万  B 3500  C 2.5万  D 800
    svc.start_auto_sort(account.id, SortPlan(SortKey.SALES_DESC, [], 60, 60)).result(timeout=60)
    order = _eval(svc, account, "() => window.__liveOrder()")
    assert [name[-1] for name in order] == ["C", "A", "B", "D"]


def test_auto_reply_answers_new_comments_and_pops_product(ready):
    svc, account, logs = ready
    svc.add_live_products(account.id, ProductSource.SHOWCASE, 1, 3).result(timeout=30)
    _eval(svc, account, "() => window.__addComment('老观众', '拍了')")  # 开始前的旧评论不回复

    group = ReplyGroup(
        any_rules=[ReplyRule("裙子", "裙子在3号链接，这边给你弹窗了", 3)],
        all_rules=[ReplyRule("拍了 裙子", "看到你拍了裙子，已经备注了")],
        pause_min=30,
        pause_max=30,
        mention_user=True,
    )
    svc.start_auto_reply(account.id, group).result(timeout=20)
    assert svc.is_auto_reply_running(account.id)

    _eval(svc, account, "() => window.__addComment('张三丰', '裙子还有吗')")
    _wait(lambda: len(_eval(svc, account, "() => window.__sent")) >= 1)
    sent = _eval(svc, account, "() => window.__sent")
    assert sent == ["@张*** 裙子在3号链接，这边给你弹窗了"]
    _wait(lambda: _eval(svc, account, "() => window.__explaining()") == ["橱窗商品 C"])

    # 停歇期间（30 秒）不再回复
    _eval(svc, account, "() => window.__addComment('李四', '我拍了裙子')")
    time.sleep(4)
    assert len(_eval(svc, account, "() => window.__sent")) == 1

    svc.stop_auto_reply(account.id).result(timeout=20)
    assert not svc.is_auto_reply_running(account.id)


def test_auto_speech_sends_rendered_lines(ready):
    svc, account, logs = ready
    group = SpeechGroup(
        lines=["欢迎【宝宝们 家人们】，现在有{人数}人在看"],
        freq_min=30,
        freq_max=30,
        order=SpeechOrder.SEQUENTIAL,
    )
    svc.start_auto_speech(account.id, group).result(timeout=20)
    _wait(lambda: len(_eval(svc, account, "() => window.__sent")) >= 1)
    sent = _eval(svc, account, "() => window.__sent")[0]
    assert sent in ("欢迎宝宝们，现在有128人在看", "欢迎家人们，现在有128人在看")
    assert svc.is_auto_speech_running(account.id)
    svc.stop_auto_speech(account.id).result(timeout=20)
    assert not svc.is_auto_speech_running(account.id)


def test_close_account_stops_all_jobs(ready):
    svc, account, _ = ready
    svc.add_live_products(account.id, ProductSource.SHOWCASE, 1, 2).result(timeout=30)
    svc.start_popup_plan(account.id, PopupPlan.sequence([1, 2], 1, 30, 30)).result(timeout=20)
    svc.start_auto_speech(account.id, SpeechGroup(lines=["大家好"])).result(timeout=20)
    svc.close_account(account.id).result(timeout=20)
    assert not svc.is_auto_popup_running(account.id)
    assert not svc.is_auto_speech_running(account.id)
