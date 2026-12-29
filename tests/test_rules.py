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
