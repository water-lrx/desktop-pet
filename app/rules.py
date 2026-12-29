"""规则引擎：类型识别 + 重要/紧急判断 + 艾森豪威尔象限。

词表都是普通列表，想改判断标准直接改这里。
所有判定只依据文本里真实出现过的线索；看不出来就说不重要/不紧急，
看不出来"要做什么"就直接提问，不替用户猜。
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional

# 距截止多少天以内算"紧急"
URGENT_WINDOW_DAYS = 3

QUADRANT_LABEL = {
    "Q1": "重要且紧急",
    "Q2": "重要不紧急",
    "Q3": "紧急不重要",
    "Q4": "不重要不紧急",
}

QUADRANT_ACTION = {
    "Q1": "立即做",
    "Q2": "排进日程、定时间",
    "Q3": "尽量委托或压缩",
    "Q4": "归档或放弃",
}

# ---- 时间线索 ----
IMMEDIATE_WORDS = ["马上", "立刻", "立即", "尽快", "火速", "现在就", "抓紧", "尽快处理"]
ANYTIME_WORDS = ["随时", "不急", "不着急", "有空再说", "有空再弄", "闲了再说"]
DEADLINE_WORDS = ["截止", "ddl", "deadline", "期限", "最晚", "最迟", "到期"]

# ---- 重要度线索 ----
IMPORTANT_KEYWORDS = [
    "论文", "审稿", "投稿", "汇报", "导师", "组会", "答辩", "基金", "报销", "缴费",
    "合同", "面试", "会议", "开会", "家人", "健康", "体检", "毕业", "学位", "考试",
    "成绩", "实习", "offer", "签证", "护照", "房租", "贷款", "保险", "手术", "医生",
    "医院", "必须", "务必", "一定要", "关键", "核心", "不能错过",
]

UNIMPORTANT_KEYWORDS = [
    "闲聊", "随手记", "可能", "以后再说", "随便看看", "八卦", "顺便", "无所谓",
    "都行", "看着办", "消遣", "娱乐", "游戏", "追剧", "随便",
]

# ---- 类型线索 ----
# 强烈的"还不确定/只是想想"标记：命中就归为想法
HEDGE_WORDS = [
    "可能", "也许", "或许", "随手记", "随便记", "记一下", "以后再说", "随便看看", "灵感",
    "点子", "突然想到", "瞎想", "要不要", "琢磨", "打算", "想试试",
]
IDEA_WORDS = ["想法", "想", "考虑", "可以试试", "有空"]

EVENT_WORDS = [
    "会议", "组会", "开会", "例会", "周会", "评审会", "面试", "答辩", "讲座", "上课",
    "航班", "高铁", "火车", "体检", "预约", "约会", "聚餐", "出差", "典礼",
]

ACTION_WORDS = [
    "提交", "上交", "交给", "交稿", "交付", "缴费", "缴纳", "交", "完成", "写", "改", "做",
    "准备", "整理", "回复", "回电话", "打电话", "发", "买", "订", "报销", "读", "看",
    "学", "复习", "联系", "确认", "安排", "处理", "搞定", "上传", "填", "签", "寄",
    "还", "洗", "修", "装", "催", "跟进", "落实", "检查", "核对", "更新", "补充",
    "起草", "翻译", "打印", "报名", "申请", "办理", "汇总", "排", "练", "背", "答",
    "找", "问", "通知", "提醒", "送", "取", "拿", "借", "陪", "帮", "教", "抄",
]
MODAL_WORDS = ["需要", "必须", "务必", "记得", "别忘了", "待办", "todo", "尽快"]

MATERIAL_WORDS = [
    "链接", "网址", "文章", "论文", "书", "笔记", "资料", "参考", "收藏", "pdf",
    "文档", "教程", "博客", "课程", "视频", "图片", "附件", "说明书", "文献",
    "综述", "数据集", "代码库", "仓库",
]

WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

_FULL_DATE_RE = re.compile(r"(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*[日号]?")
_MONTH_DAY_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")
_DAY_ONLY_RE = re.compile(r"(?<![年月\d])(\d{1,2})\s*[日号](?!\d)")
_DAYS_LATER_RE = re.compile(r"(\d{1,3})\s*天后")
_HOURS_RE = re.compile(r"(\d{1,3})\s*个?小时\s*(内|后|之内|以内)")
_MINUTES_RE = re.compile(r"(\d{1,3})\s*分钟\s*(内|后|之内|以内)")
_WEEKDAY_RE = re.compile(r"(下周|下星期|下礼拜|本周|这周|周|星期|礼拜)([一二三四五六日天])")
_COLON_CLOCK_RE = re.compile(r"(\d{1,2}):(\d{2})")
_CN_CLOCK_RE = re.compile(
    r"(凌晨|早上|上午|中午|下午|傍晚|晚上|夜里)?\s*(\d{1,2})\s*[点时]\s*(半|(\d{1,2})\s*分)?"
)

VOICE_QUESTION = "我听不了这段语音，能用一句话说下内容吗？"


def _hits(low_text: str, words: List[str]) -> List[str]:
    return [w for w in words if w in low_text]


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_clock(text: str) -> Optional[time]:
    m = _COLON_CLOCK_RE.search(text)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return time(hour, minute)

    m = _CN_CLOCK_RE.search(text)
    if not m:
        return None
    period = m.group(1) or ""
    hour = int(m.group(2))
    if m.group(3) == "半":
        minute = 30
    elif m.group(4):
        minute = int(m.group(4))
    else:
        minute = 0
    if period in ("下午", "傍晚", "晚上", "夜里") and hour < 12:
        hour += 12
    elif period == "中午" and hour < 12:
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


def parse_time(text: str, now: datetime) -> Dict[str, Any]:
    """从文本里抽时间线索。

    返回 due_at / phrase / immediate / anytime / deadline_word / has_clue / clock。
    """
    info: Dict[str, Any] = {
        "due_at": None,
        "phrase": None,
        "immediate": False,
        "anytime": False,
        "deadline_word": False,
        "has_clue": False,
        "clock": False,
    }
    low = text.lower()

    immediate = _hits(low, IMMEDIATE_WORDS)
    if immediate:
        info["immediate"] = True
        info["phrase"] = immediate[0]
    anytime = _hits(low, ANYTIME_WORDS)
    if anytime:
        info["anytime"] = True
        info["phrase"] = info["phrase"] or anytime[0]
    if _hits(low, DEADLINE_WORDS):
        info["deadline_word"] = True

    clock = _parse_clock(text)
    if clock is not None:
        info["clock"] = True

    due: Optional[datetime] = None
    use_clock = False
    phrase: Optional[str] = None

    m = _FULL_DATE_RE.search(text)
    if m:
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)
    if due is None:
        m = _MONTH_DAY_RE.search(text)
        if m:
            month, day = int(m.group(1)), int(m.group(2))
            year = now.year
            d = _safe_date(year, month, day)
            if d and d < now.date():
                d = _safe_date(year + 1, month, day)
            if d:
                due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)

    if due is None:
        m = _MINUTES_RE.search(text)
        if m:
            due, phrase = now + timedelta(minutes=int(m.group(1))), m.group(0)
    if due is None and "半小时" in text:
        due, phrase = now + timedelta(minutes=30), "半小时"
    if due is None:
        m = _HOURS_RE.search(text)
        if m:
            due, phrase = now + timedelta(hours=int(m.group(1))), m.group(0)
    if due is None:
        m = _DAYS_LATER_RE.search(text)
        if m:
            d = now.date() + timedelta(days=int(m.group(1)))
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)

    if due is None:
        for word, offset in (("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1), ("今天", 0), ("今晚", 0), ("今早", 0)):
            if word in text:
                d = now.date() + timedelta(days=offset)
                due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, word
                break

    if due is None and "月底" in text:
        last = calendar.monthrange(now.year, now.month)[1]
        d = date(now.year, now.month, last)
        due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, "月底"

    if due is None:
        m = _WEEKDAY_RE.search(text)
        if m:
            prefix, target = m.group(1), WEEKDAY_MAP[m.group(2)]
            monday = now.date() - timedelta(days=now.weekday())
            if prefix.startswith("下"):
                d = monday + timedelta(days=7 + target)
            elif prefix in ("本周", "这周"):
                d = monday + timedelta(days=target)
            else:
                d = now.date() + timedelta(days=(target - now.weekday()) % 7)
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)
        elif "下周" in text:
            d = now.date() - timedelta(days=now.weekday()) + timedelta(days=7)
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, "下周"
        elif "周末" in text:
            d = now.date() + timedelta(days=(5 - now.weekday()) % 7)
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, "周末"

    if due is None:
        m = _DAY_ONLY_RE.search(text)
        if m:
            day = int(m.group(1))
            d = _safe_date(now.year, now.month, day)
            if d and d < now.date():
                year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
                d = _safe_date(year, month, day)
            if d:
                due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)

    if due is None and clock is not None:
        due = datetime.combine(now.date(), clock)
        if due < now:
            due += timedelta(days=1)
        cn = _CN_CLOCK_RE.search(text)
        phrase = cn.group(0).strip() if cn else "今天"
    elif due is not None and use_clock and clock is not None:
        due = datetime.combine(due.date(), clock)

    info["due_at"] = due
    if phrase:
        info["phrase"] = info["phrase"] or phrase
    info["has_clue"] = bool(
        info["due_at"] or info["immediate"] or info["anytime"] or info["deadline_word"]
    )
    return info


def quadrant_of(importance: str, urgency: str) -> str:
    if importance == "high" and urgency == "high":
        return "Q1"
    if importance == "high":
        return "Q2"
    if urgency == "high":
        return "Q3"
    return "Q4"


def make_title(text: str, source_ref: Optional[str] = None) -> str:
    base = (text or "").strip()
    if not base and source_ref:
        base = source_ref.strip()
    if not base:
        return "（未命名）"
    base = base.splitlines()[0].strip()
    base = re.sub(r"^[\s\-*#>•·\d.、)）]+", "", base)
    base = base.strip().rstrip("。；;，,！!？?")
    if len(base) > 40:
        base = base[:40] + "…"
    return base or "（未命名）"


def _pick_title(text: str, source_ref: Optional[str]) -> str:
    """多行文本（原文 + 回答）里挑信息量最大的一行当标题。"""
    lines = [line for line in (text or "").splitlines() if line.strip()]
    if len(lines) > 1:
        signal_words = ACTION_WORDS + MODAL_WORDS + EVENT_WORDS + HEDGE_WORDS + MATERIAL_WORDS
        for line in lines:
            if _hits(line.lower(), signal_words):
                return make_title(line)
    return make_title(text, source_ref)


def _needs_info(title: str, question: str, reason: str) -> Dict[str, Any]:
    return {
        "kind": None,
        "title": title,
        "importance": None,
        "urgency": None,
        "quadrant": None,
        "reason": reason,
        "next_action": None,
        "due_at": None,
        "status": "needs_info",
        "question": question,
        "engine": "rules",
    }


def classify(
    raw_text: str,
    source_type: str = "text",
    source_ref: Optional[str] = None,
    answer: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """规则判定。answer 存在时，把原文 + 回答一起重新判定。"""
    now = now or datetime.now()
    text = (raw_text or "").strip()
    if answer:
        text = (text + "\n" + answer.strip()).strip() if text else answer.strip()
    if not text and source_ref:
        text = source_ref.strip()

    if not text:
        return _needs_info(
            make_title("", source_ref),
            "你喂的内容是空的，想让我记什么？",
            "没有可判定的内容。",
        )

    if source_type == "voice" and not answer:
        return _needs_info(
            _pick_title(text, source_ref),
            VOICE_QUESTION,
            "本期不做语音转写，听不出这段音频的内容。",
        )

    low = text.lower()
    time_info = parse_time(text, now)

    action_hits = _hits(low, ACTION_WORDS) + _hits(low, MODAL_WORDS)
    hedge_hits = _hits(low, HEDGE_WORDS)
    idea_hits = _hits(low, IDEA_WORDS)
    event_hits = _hits(low, EVENT_WORDS)
    material_hits = _hits(low, MATERIAL_WORDS)
    is_reference = source_type in ("link", "file")

    # ---- 类型 ----
    if hedge_hits:
        kind, kind_why = "想法", "含「%s」，还不是确定要做的事" % hedge_hits[0]
    elif time_info["has_clue"] and (time_info["clock"] or event_hits):
        why = "有具体时间点" if time_info["clock"] else "含「%s」这类日程事件" % event_hits[0]
        kind, kind_why = "日程", why
    elif action_hits:
        kind, kind_why = "任务", "含动作「%s」" % action_hits[0]
    elif idea_hits:
        kind, kind_why = "想法", "含「%s」" % idea_hits[0]
    elif material_hits or is_reference:
        why = "含「%s」" % material_hits[0] if material_hits else "是%s" % ("链接" if source_type == "link" else "文件")
        kind, kind_why = "资料", why
    else:
        phrase = time_info["phrase"]
        if phrase:
            question = "「%s」要做什么？（一句话说清动作和对象）" % phrase
        else:
            question = "「%s」具体要做什么？（一句话说清动作和对象）" % _pick_title(text, source_ref)
        return _needs_info(
            _pick_title(text, source_ref),
            question,
            "信息不足：看不出要做什么，先问清楚再判断，不替你猜。",
        )

    # ---- 重要度 ----
    important_hits = _hits(low, IMPORTANT_KEYWORDS)
    unimportant_hits = _hits(low, UNIMPORTANT_KEYWORDS)
    if important_hits:
        importance = "high"
        importance_why = "含重要线索「%s」" % "、".join(important_hits[:3])
        if unimportant_hits:
            importance_why += "（同时出现「%s」，若只是随口一提可手动改成不重要）" % unimportant_hits[0]
    elif unimportant_hits:
        importance = "low"
        importance_why = "含「%s」，按不重要处理" % unimportant_hits[0]
    else:
        importance = "low"
        importance_why = "没有发现重要线索，按不重要处理"

    # ---- 紧急度 ----
    due: Optional[datetime] = time_info["due_at"]
    if time_info["immediate"]:
        urgency = "high"
        urgency_why = "含「%s」，当下就要做" % time_info["phrase"]
    elif due is not None and due <= now + timedelta(days=URGENT_WINDOW_DAYS):
        urgency = "high"
        if due < now:
            urgency_why = "时间点 %s 已经过了" % due.strftime("%Y-%m-%d %H:%M")
        else:
            urgency_why = "时间点 %s 在 %d 天内" % (due.strftime("%Y-%m-%d %H:%M"), URGENT_WINDOW_DAYS)
    elif due is not None:
        urgency = "low"
        urgency_why = "时间点 %s 还远，不急" % due.strftime("%Y-%m-%d %H:%M")
    elif time_info["anytime"]:
        urgency = "low"
        urgency_why = "含「%s」，不急" % time_info["phrase"]
    elif time_info["deadline_word"]:
        urgency = "low"
        urgency_why = "提到截止但没给日期，无法判断是否临近"
    else:
        urgency = "low"
        urgency_why = "没有时间线索"

    quadrant = quadrant_of(importance, urgency)
    next_action = QUADRANT_ACTION[quadrant]
    if due is not None:
        next_action += "，时间点 %s" % due.strftime("%Y-%m-%d %H:%M")

    reason = "类型：%s（%s）；重要性：%s（%s）；紧急性：%s（%s）。" % (
        kind,
        kind_why,
        "重要" if importance == "high" else "不重要",
        importance_why,
        "紧急" if urgency == "high" else "不紧急",
        urgency_why,
    )

    return {
        "kind": kind,
        "title": _pick_title(text, source_ref),
        "importance": importance,
        "urgency": urgency,
        "quadrant": quadrant,
        "reason": reason,
        "next_action": next_action,
        "due_at": due.isoformat() if due else None,
        "status": "active",
        "question": None,
        "engine": "rules",
    }
