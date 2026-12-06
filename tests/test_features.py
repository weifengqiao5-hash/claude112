"""features 包的纯逻辑测试（不需要浏览器和界面）。"""

from __future__ import annotations

import random
from datetime import datetime

import pytest

from xiaotudou.features.popup import PopupCursor, PopupMode, PopupPlan
from xiaotudou.features.reply import (
    Comment,
    ReplyGroup,
    ReplyRule,
    ReplyState,
    compose_reply,
    default_reply_groups,
    mask_name,
)
from xiaotudou.features.scriptio import export_lines, export_reply_rules, import_lines, import_reply_rules
from xiaotudou.features.sorting import (
    ProductInfo,
    SortKey,
    SortPlan,
    extract_metric,
    parse_number,
    pins_needed,
    target_order,
)
from xiaotudou.features.speech import SpeechGroup, SpeechOrder, SpeechState, check_line, render

# ---------------------------------------------------------------- 弹窗


def test_loop_plan_repeats_each_product():
    plan = PopupPlan.loop(2, 4, repeat=2, min_sec=8, max_sec=8)
    cursor = PopupCursor(plan)
    shots = []
    for _ in range(7):
        shots.append(cursor.current())
        cursor.advance()
    assert shots == [2, 2, 3, 3, 4, 4, 2]
    assert plan.mode is PopupMode.LOOP


def test_popup_plan_validation_and_roundtrip():
    with pytest.raises(ValueError):
        PopupPlan.single(1, 1, 1).validate()
    with pytest.raises(ValueError):
        PopupPlan.single(1, 10, 5).validate()
    with pytest.raises(ValueError):
        PopupPlan.loop(5, 2, 1, 8, 8)
    plan = PopupPlan.sequence([1, 5, 18], 1, 8, 12)
    plan.validate()
    assert PopupPlan.from_dict(plan.to_dict()) == plan
    assert 8 <= plan.next_delay(random.Random(1)) <= 12


# ---------------------------------------------------------------- 排序


@pytest.mark.parametrize(
    ("text", "value"),
    [("¥19.9", 19.9), ("12.5%", 12.5), ("1.2万", 12000), ("3,456", 3456), ("-", None), (None, None)],
)
def test_parse_number(text, value):
    assert parse_number(text) == value


def test_extract_metric_from_card_text():
    card = "连衣裙 ¥59.9 曝光点击率 3.1% 成交金额 1.2万 曝光成交率 0.8%"
    assert extract_metric(card, r"[¥￥]\s*([0-9.]+)") == 59.9
    assert extract_metric(card, r"(?:曝光)?点击率[^0-9]{0,6}([0-9.]+)") == 3.1
    assert extract_metric(card, r"成交金额[^0-9]{0,6}([0-9.]+\s*万?)") == 12000
    assert extract_metric(card, r"(?:曝光成交率|成交率)[^0-9]{0,6}([0-9.]+)") == 0.8
    assert extract_metric(card, r"([") is None


def _products(**prices):
    return [ProductInfo(k, {"price": v}) for k, v in prices.items()]


def test_target_order_keeps_locked_positions_and_missing_last():
    products = _products(a=50, b=10, c=None, d=30, e=20)
    assert target_order(products, SortKey.PRICE_ASC, []) == ["b", "e", "d", "a", "c"]
    assert target_order(products, SortKey.PRICE_ASC, [1, 3]) == ["a", "b", "c", "e", "d"]


def test_pins_needed_reaches_target():
    rng = random.Random(7)
    for _ in range(200):
        current = [f"p{i}" for i in range(rng.randint(1, 9))]
        target = current[:]
        rng.shuffle(target)
        pins = pins_needed(current, target)
        order = current[:]
        for key in pins:
            order.remove(key)
            order.insert(0, key)
        assert order == target
    assert pins_needed(["a", "b", "c"], ["a", "b", "c"]) == []
    assert pins_needed(["a", "b", "c"], ["c", "a", "b"]) == ["c"]


def test_sort_plan_validation():
    with pytest.raises(ValueError):
        SortPlan(min_sec=10, max_sec=10).validate()
    plan = SortPlan(SortKey.SALES_DESC, [1, 2], 300, 400)
    assert SortPlan.from_dict(plan.to_dict()) == plan


# ---------------------------------------------------------------- 智能客服


def _group(**kw):
    return ReplyGroup(
        any_rules=[ReplyRule("裙子", "裙子在3号", 3), ReplyRule("怎么买 怎么拍", "点小黄车")],
        all_rules=[ReplyRule("拍了 裙子", "已备注裙子")],
        **kw,
    )


def test_reply_match_prefers_all_keywords():
    group = _group()
    assert group.match("我拍了裙子").reply == "已备注裙子"
    assert group.match("裙子还有吗").reply == "裙子在3号"
    assert group.match("这个怎么拍呀").reply == "点小黄车"
    assert group.match("你好") is None


def test_reply_group_validation():
    _group().validate()
    with pytest.raises(ValueError, match="30"):
        _group(pause_min=5, pause_max=10).validate()
    with pytest.raises(ValueError, match="43"):
        ReplyGroup(any_rules=[ReplyRule("a", "长" * 44)]).validate()
    with pytest.raises(ValueError, match="空"):
        ReplyGroup().validate()
    group = _group(mention_user=True)
    assert ReplyGroup.from_dict(group.to_dict()) == group
    assert len(default_reply_groups()) == 5


def test_mask_and_compose():
    assert mask_name("张三丰") == "张***"
    rule = ReplyRule("a", "好的")
    assert compose_reply(rule, "张三丰", True) == "@张*** 好的"
    assert compose_reply(rule, "张三丰", False) == "好的"


def test_reply_state_skips_old_repeats_self_and_pause():
    now = [0.0]
    state = ReplyState(_group(pause_min=30, pause_max=30, block_repeat=True), clock=lambda: now[0])
    assert state.new_comments([Comment("老", "裙子")]) == []  # 开始前的评论
    fresh = state.new_comments([Comment("老", "裙子"), Comment("甲", "裙子有吗")])
    assert fresh == [Comment("甲", "裙子有吗")]
    comment, rule = state.pick(fresh)
    state.mark_replied(comment, rule, "裙子在3号")
    # 停歇中
    assert state.pick(state.new_comments([Comment("乙", "裙子呢")])) is None
    now[0] = 31
    # 自己发的话术不回复；同一个人同样的问题不重复回复
    assert state.pick([Comment("主播", "裙子在3号")]) is None
    assert state.pick([Comment("甲", "裙子到底有吗")]) is None
    assert state.pick([Comment("丙", "裙子")])[0].nickname == "丙"


# ---------------------------------------------------------------- 自动场控


def test_render_variables_and_choices():
    now = datetime(2026, 12, 6, 20, 5)
    rng = random.Random(3)
    line = "{年}年{月}月{日}日 星期{星期} {时间} 【宝宝 家人#朋友】 {人数}人"
    text = render(line, now=now, online="88", rng=rng)
    assert text.startswith("2026年12月6日 星期日 20:05 ")
    assert text.endswith(" 88人")
    assert any(word in text for word in ("宝宝", "家人", "朋友"))
    assert render("有{人数}人", now=now, online=None) == "有很多人"


def test_check_line_length_and_brackets():
    assert check_line("欢迎【宝宝 家人】") is None
    assert "配对" in check_line("欢迎【宝宝")
    assert "50" in check_line("长" * 48 + "【一 很长很长很长】")


def test_speech_group_validation():
    SpeechGroup(lines=["你好"]).validate()
    with pytest.raises(ValueError, match="30"):
        SpeechGroup(lines=["你好"], freq_min=10, freq_max=10).validate()
    with pytest.raises(ValueError, match="空"):
        SpeechGroup(lines=["  "]).validate()
    group = SpeechGroup(name="场控组2", lines=["a", "b"], order=SpeechOrder.SEQUENTIAL)
    assert SpeechGroup.from_dict(group.to_dict()) == group


def test_speech_state_work_and_rest_cycle():
    now = [0.0]
    group = SpeechGroup(
        lines=["一", "二"],
        freq_min=30,
        freq_max=30,
        work_min=1,
        work_max=1,
        rest_min=2,
        rest_max=2,
        order=SpeechOrder.SEQUENTIAL,
    )
    state = SpeechState(group, clock=lambda: now[0], rng=random.Random(0))
    said = []
    for _ in range(12):
        if state.due():
            said.append((now[0], state.next_line()))
            state.schedule_next()
        now[0] = state.next_due
    times = [t for t, _ in said]
    assert [line for _, line in said[:3]] == ["一", "二", "一"]
    # 发言 1 分钟（0、30 秒各一句），到 60 秒进入休息 2 分钟，180 秒继续
    assert times[:5] == [0, 30, 180, 210, 360]


# ---------------------------------------------------------------- 导入导出


def test_reply_rules_csv_roundtrip(tmp_path):
    path = tmp_path / "话术.csv"
    rules = [ReplyRule("裙子 拍了", "好的，已备注", 3), ReplyRule("怎么买", "点小黄车")]
    export_reply_rules(path, rules)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert import_reply_rules(path) == rules


def test_reply_rules_import_gbk_and_errors(tmp_path):
    path = tmp_path / "gbk.csv"
    path.write_bytes("关键词,回复,弹窗序号\n上衣,上衣在10号,10\n".encode("gbk"))
    assert import_reply_rules(path) == [ReplyRule("上衣", "上衣在10号", 10)]
    path.write_text("上衣,,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="第 1 行"):
        import_reply_rules(path)
    path.write_text("上衣,好的,abc\n", encoding="utf-8")
    with pytest.raises(ValueError, match="弹窗序号"):
        import_reply_rules(path)


def test_lines_roundtrip(tmp_path):
    path = tmp_path / "场控.txt"
    export_lines(path, ["第一句", "", "第二句"])
    assert import_lines(path) == ["第一句", "第二句"]
