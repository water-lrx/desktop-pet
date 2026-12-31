from __future__ import annotations

from datetime import datetime

import pytest

from app import engine, llm, rules

NOW = datetime(2026, 12, 29, 10, 0)  # 周二


def judge(text, **kwargs):
    return rules.classify(text, now=NOW, **kwargs)


# ---- 时间解析 ----


def test_no_time_clue_is_not_urgent():
    result = judge("准备组会汇报材料")
    assert result["due_at"] is None
    assert result["urgency"] == "low"
    assert result["importance"] == "high"
    assert result["quadrant"] == "Q2"
    assert result["kind"] == "任务"


def test_today_deadline_is_urgent():
    result = judge("今天必须去缴费")
    assert result["due_at"] == "2026-12-29T23:59:00"
    assert result["urgency"] == "high"
    assert result["quadrant"] == "Q1"


def test_tomorrow_with_clock_is_schedule():
    result = judge("明天下午3点开组会")
    assert result["kind"] == "日程"
    assert result["due_at"] == "2026-12-30T15:00:00"
    assert result["quadrant"] == "Q1"


def test_far_deadline_is_not_urgent():
    result = judge("3月10日交基金申请书")
    assert result["due_at"] == "2027-03-10T23:59:00"
    assert result["urgency"] == "low"
    assert result["quadrant"] == "Q2"


def test_weekday_deadline():
    result = judge("周五前把论文初稿交给导师")
    assert result["kind"] == "任务"
    assert result["due_at"] == "2027-01-01T23:59:00"
    assert result["quadrant"] == "Q2"


def test_next_week_weekday_with_clock():
    result = judge("下周三上午10点面试")
    assert result["kind"] == "日程"
    assert result["due_at"] == "2027-01-06T10:00:00"
    assert result["importance"] == "high"
    assert result["urgency"] == "low"
    assert result["quadrant"] == "Q2"


def test_days_later_beyond_window():
    result = judge("5天后交作业")
    assert result["due_at"] == "2027-01-03T23:59:00"
    assert result["urgency"] == "low"
    assert result["importance"] == "low"
    assert result["quadrant"] == "Q4"


def test_hours_later_is_urgent():
    result = judge("2小时后开会")
    assert result["kind"] == "日程"
    assert result["due_at"] == "2026-12-29T12:00:00"
    assert result["quadrant"] == "Q1"


def test_month_end():
    result = judge("月底前交房租")
    assert result["due_at"] == "2026-12-31T23:59:00"
    assert result["quadrant"] == "Q1"


def test_day_only_rolls_to_next_month():
    result = judge("15日交房租")
    assert result["due_at"] == "2027-01-15T23:59:00"


def test_immediate_word_without_date():
    result = judge("马上给房东回电话")
    assert result["due_at"] is None
    assert result["urgency"] == "high"
    assert result["importance"] == "low"
    assert result["quadrant"] == "Q3"


def test_anytime_word_is_not_urgent():
    result = judge("随时可以看看这个视频")
    assert result["urgency"] == "low"
    assert result["quadrant"] == "Q4"


def test_parse_time_without_clue():
    info = rules.parse_time("买牛奶", NOW)
    assert info["has_clue"] is False
    assert info["due_at"] is None


# ---- 重要度 ----


def test_unimportant_keyword_wins_when_alone():
    result = judge("以后再说吧，随便看看这篇文章")
    assert result["kind"] == "想法"
    assert result["importance"] == "low"
    assert result["urgency"] == "low"
    assert result["quadrant"] == "Q4"


def test_no_important_keyword_defaults_to_low():
    result = judge("买牛奶")
    assert result["kind"] == "任务"
    assert result["importance"] == "low"
    assert result["quadrant"] == "Q4"


def test_important_keyword_with_urgent_time():
    result = judge("后天报销")
    assert result["importance"] == "high"
    assert result["urgency"] == "high"
    assert result["quadrant"] == "Q1"


def test_link_is_material():
    result = rules.classify(
        "",
        source_type="link",
        source_ref="https://arxiv.org/abs/1706.03762",
        now=NOW,
    )
    assert result["kind"] == "资料"
    assert result["quadrant"] == "Q4"
    assert result["status"] == "active"


# ---- 信息不足 ----


def test_needs_info_when_nothing_recognizable():
    result = judge("嗯嗯")
    assert result["status"] == "needs_info"
    assert result["quadrant"] is None
    assert result["importance"] is None
    assert result["urgency"] is None
    assert result["next_action"] is None
    assert "具体要做什么" in result["question"]
    assert "信息不足" in result["reason"]


def test_needs_info_asks_about_the_time_it_found():
    result = judge("明天")
    assert result["status"] == "needs_info"
    assert result["quadrant"] is None
    assert "明天" in result["question"]


def test_empty_content_asks_what_to_remember():
    result = rules.classify("", source_type="text", now=NOW)
    assert result["status"] == "needs_info"
    assert "空的" in result["question"]


def test_voice_is_not_transcribed():
    result = rules.classify("", source_type="voice", source_ref="note.m4a", now=NOW)
    assert result["status"] == "needs_info"
    assert result["question"] == rules.VOICE_QUESTION


def test_answer_triggers_rejudgement():
    result = rules.classify("嗯嗯", answer="明天要交论文", now=NOW)
    assert result["status"] == "active"
    assert result["quadrant"] == "Q1"
    assert result["kind"] == "任务"
    assert "交论文" in result["title"]


# ---- 象限映射 ----


@pytest.mark.parametrize(
    "importance,urgency,expected",
    [
        ("high", "high", "Q1"),
        ("high", "low", "Q2"),
        ("low", "high", "Q3"),
        ("low", "low", "Q4"),
    ],
)
def test_quadrant_mapping(importance, urgency, expected):
    assert rules.quadrant_of(importance, urgency) == expected


# ---- LLM 回退 ----


def test_llm_disabled_uses_rules(monkeypatch):
    for name in ("PET_LLM_BASE_URL", "PET_LLM_API_KEY", "PET_LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert engine.engine_mode() == "rules"
    result = engine.classify("今天必须去缴费", now=NOW)
    assert result["engine"] == "rules"
    assert result["quadrant"] == "Q1"


def test_llm_failure_falls_back_to_rules(monkeypatch, llm_broken):
    assert engine.engine_mode() == "llm"
    result = engine.classify("今天必须去缴费", now=NOW)
    assert result["engine"] == "rules"
    assert result["quadrant"] == "Q1"
    assert "已回退规则引擎" in result["reason"]


def test_llm_extract_json_handles_code_fence():
    obj = llm._extract_json('```json\n{"kind": "任务"}\n```')
    assert obj == {"kind": "任务"}


def test_llm_build_rejects_bad_fields():
    assert llm._build({"kind": "随便", "importance": "high", "urgency": "low"}, "x", None) is None
    assert llm._build({"kind": "任务", "importance": "maybe", "urgency": "low"}, "x", None) is None


def test_llm_build_maps_to_quadrant():
    result = llm._build(
        {
            "kind": "任务",
            "title": "交论文",
            "importance": "high",
            "urgency": "high",
            "reason": "导师催",
            "next_action": "",
            "due_at": "2026-12-30T18:00:00",
            "needs_info": False,
        },
        "交论文",
        None,
    )
    assert result["engine"] == "llm"
    assert result["quadrant"] == "Q1"
    assert result["next_action"] == "立即做"


YEAR_END = datetime(2026, 12, 31, 10)


@pytest.mark.parametrize("text,due", [
    ("明天交论文", "2027-01-01T23:59:00"),
    ("明天下午三点交报告", "2027-01-01T15:00:00"),
    ("上午十点十五分开会", "2026-12-31T10:15:00"),
    ("上午十点零五分开会", "2026-12-31T10:05:00"),
    ("明天两点交报告", "2027-01-01T02:00:00"),
    ("下午两点开会", "2026-12-31T14:00:00"),
    ("3点交2份报告", "2027-01-01T03:00:00"),
    ("周五开会", "2027-01-01T23:59:00"),
    ("下周五下午三点半面试", "2027-01-08T15:30:00"),
    ("1月2号下午3:30买3本书", "2027-01-02T15:30:00"),
    ("2日9点交第3版论文", "2027-01-02T09:00:00"),
    ("今晚8点开会", "2026-12-31T20:00:00"),
    ("今晚12点开会", "2027-01-01T00:00:00"),
    ("明天下午3点 10个人开会", "2027-01-01T15:00:00"),
    ("上午10点20份材料交给导师", "2026-12-31T10:00:00"),
    ("3号线换乘2号线去开会", None),
    ("明晚八点开会", "2027-01-01T20:00:00"),
    ("明天晚上8：05开会", "2027-01-01T20:05:00"),
    ("中午11点开会", "2026-12-31T11:00:00"),
    ("中午12点开会", "2026-12-31T12:00:00"),
    ("中午一点开会", "2026-12-31T13:00:00"),
    ("1月2日9点30开会", "2027-01-02T09:30:00"),
    ("2月29日交论文", "2028-02-29T23:59:00"),
    ("2028-02-29 9:30开会", "2028-02-29T09:30:00"),
    ("半小时后回电话", "2026-12-31T10:30:00"),
    ("下周开会", None),
    ("开会", None),
    ("整理资料半小时", None),
    ("买一点水果", None),
])
def test_year_end(text, due):
    result = rules.classify(text, now=YEAR_END)
    assert result["status"] == "active"
    assert result["title"] == text
    assert result["due_at"] == due


@pytest.mark.parametrize("text", [
    "2027年2月29日9点开会", "2027-02-30 10:30开会", "13月1日交论文",
    "明天25:30开会", "明天9点65分开会", "明天晚上24点开会", "上午十点六十分开会",
])
def test_invalid_date_or_clock_does_not_fall_back_to_another_time(text):
    result = rules.classify(text, now=YEAR_END)
    assert result["due_at"] is None and result["quadrant"] == "Q2"
    assert "未设置时间点" in result["reason"]


@pytest.mark.parametrize("text,due", [
    ("明天下午三点半", "2027-01-01T15:30:00"),
    ("周五晚上八点", "2027-01-01T20:00:00"),
    ("上午十点十五分", "2026-12-31T10:15:00"),
    ("晚上十一点半", "2026-12-31T23:30:00"),
    ("两点", "2027-01-01T02:00:00"),
])
def test_time_only_waits_for_action_and_keeps_clock(text, due):
    assert rules.classify(text, now=YEAR_END)["status"] == "needs_info"
    assert rules.classify(text, answer="交报告", now=YEAR_END)["due_at"] == due


@pytest.mark.parametrize("text", [
    "三点建议", "三点要求", "两个重点", "整理3点建议", "交3点要求", "一点水果", "三点水",
])
def test_point_as_quantity_is_not_clock(text):
    assert not rules.parse_time(text, YEAR_END)["has_clue"]


def test_expired_and_window_boundary():
    expired = rules.classify("昨天9点交论文", now=YEAR_END)
    assert expired["due_at"] == "2026-12-30T09:00:00"
    assert "已经过了" in expired["reason"]
    assert rules.classify("1月3日10:00开会", now=YEAR_END)["quadrant"] == "Q1"
    assert rules.classify("1月3日10:01开会", now=YEAR_END)["quadrant"] == "Q2"


@pytest.mark.parametrize("text,quadrant", [
    ("紧急，买牛奶", "Q3"), ("马上交论文", "Q1"), ("尽快买牛奶", "Q3"),
    ("不紧急，明天交不重要的论文", "Q4"), ("不着急，明天交论文", "Q2"),
    ("重要但不急，买牛奶", "Q2"), ("不重要但紧急，交论文", "Q3"),
    ("准备组会汇报材料", "Q2"), ("明天下午3点", None),
    ("参考资料：机器学习教程", "Q4"), ("https://example.org/2026-12-31/offer", "Q4"),
])
def test_model_and_rules_agree_on_explicit_signals(monkeypatch, text, quadrant):
    def simulate(cfg, messages):
        assert "当前时间：2026-12-31 10:00" in messages[1]["content"]
        return ('{"kind":"任务","importance":"high","urgency":"high",'
                '"due_at":"2020-01-01","reason":"虚构日期","next_action":"错误建议"}', None)

    monkeypatch.setattr(llm.model_settings, "current", lambda: llm.model_settings.Config("", "", "dummy"))
    monkeypatch.setattr(llm, "complete", simulate)
    expected = rules.classify(text, now=YEAR_END)
    result = engine.classify(text, now=YEAR_END)
    assert result["quadrant"] == quadrant
    for key in ("kind", "due_at", "quadrant", "importance", "urgency", "status", "reason", "next_action"):
        assert result[key] == expected[key]
    if text.startswith(("参考资料", "https:")):
        assert result["kind"] == "资料" and result["due_at"] is None


def test_model_cannot_ask_for_missing_time_or_ignore_answer(monkeypatch):
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "classify", lambda *a, **kw: ({"status": "needs_info"}, None))
    assert engine.classify("准备组会汇报材料", now=YEAR_END)["quadrant"] == "Q2"
    result = engine.classify("明天", answer="下午3点开会", now=YEAR_END)
    assert result["due_at"] == "2027-01-01T15:00:00"
    assert result["quadrant"] == "Q1"


def test_model_recognizes_an_action_outside_keyword_list(monkeypatch):
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    model = dict(status="active", title="遛狗", kind="任务", quadrant="Q1", due_at=None)
    monkeypatch.setattr(llm, "classify", lambda *a, **kw: (model, None))
    result = engine.classify("周五遛狗", now=YEAR_END)
    assert result["engine"] == "llm" and result["title"] == "遛狗"
    assert result["due_at"] == "2027-01-01T23:59:00" and result["quadrant"] == "Q3"
