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
IMMEDIATE_WORDS = ["紧急", "马上", "立刻", "立即", "尽快", "火速", "现在就", "抓紧", "尽快处理"]
ANYTIME_WORDS = ["随时", "有空再说", "有空再弄", "闲了再说"]
DEADLINE_WORDS = ["截止", "ddl", "deadline", "期限", "最晚", "最迟", "到期"]

# ---- 重要度线索 ----
IMPORTANT_KEYWORDS = [
    "重要", "论文", "审稿", "投稿", "汇报", "导师", "组会", "答辩", "基金", "报销", "缴费",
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
    "跑步", "吃药", "喝水", "散步", "运动", "睡觉", "起床", "吃饭", "出发", "找", "问", "通知", "提醒", "送", "取", "拿", "借", "陪", "帮", "教", "抄",
]
MODAL_WORDS = ["需要", "必须", "务必", "记得", "别忘了", "待办", "todo"]

MATERIAL_WORDS = [
    "链接", "网址", "文章", "论文", "书", "笔记", "资料", "参考", "收藏", "pdf",
    "文档", "教程", "博客", "课程", "视频", "图片", "附件", "说明书", "文献",
    "综述", "数据集", "代码库", "仓库",
]

WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

_URL_RE = re.compile(r"https?://[^\s，。；！？、]+", re.I)
_FULL_DATE_RE = re.compile(r"(?<!\d)(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})(?!\d)\s*[日号]?")
_MONTH_DAY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")
_DAY_ONLY_RE = re.compile(r"(?<![年月\d])(\d{1,2})\s*(?:日|号(?!线|楼|房|车|码))")
_DAYS_LATER_RE = re.compile(r"(\d{1,3})\s*天后")
_HOURS_RE = re.compile(r"(\d{1,3})\s*个?小时\s*(内|后|之内|以内)")
_MINUTES_RE = re.compile(r"(\d{1,3})\s*分钟\s*(内|后|之内|以内)")
_WEEKDAY_RE = re.compile(r"(下周|下星期|下礼拜|本周|这周|周|星期|礼拜)([一二三四五六日天])")
_CN_DIGITS = {word: i for i, word in enumerate("零一二三四五六七八九")}
_CN_DIGITS["两"] = 2
# 无时段的中文钟点只接受句首、日期后等位置，避免把“买一点水果”当成钟点。
_CN_HOUR = r"(?:十二|十一|[零一二两三四五六七八九十])"
_CN_MINUTE = r"(?:[一二三四五六七八九]?十[一二三四五六七八九]?|零?[一二两三四五六七八九])"
_BARE_CN_HOUR = (
    r"(?:^|(?<=[\s，。天日号])|(?<=周[一二三四五六]))"
    + _CN_HOUR + r"(?=点(?:$|[\s，。！？、,!?]|半|前|后|整|左右|[零一二两三四五六七八九十\d]+分|"
    + "|".join(map(re.escape, ACTION_WORDS + EVENT_WORDS)) + r"))"
)
_CLOCK_RE = re.compile(
    r"(?<!\d)(?:(凌晨|早上|上午|中午|下午|傍晚|晚上|夜里|今晚|明晚|昨晚)\s*"
    rf"(\d{{1,2}}|{_CN_HOUR})|(\d{{1,2}}|{_BARE_CN_HOUR}))"
    r"\s*(?:[:：](\d{1,2})(?!\d)|[点时](?!间|长|\s*(?:建议|要求|意见|说明|重点|注意事项))"
    rf"(?:\s*(半|(?:\d{{1,2}}|{_CN_MINUTE})分(?!钟)|\d{{2}}(?![\d个份本件张人元页分])))?)"
)
_HALF_HOUR_RE = re.compile(r"半小时(?:后|内|之内|以内)")


VOICE_QUESTION = "我听不了这段语音，能用一句话说下内容吗？"


def _hits(low_text: str, words: List[str]) -> List[str]:
    return [w for w in words if w in low_text]


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _clock_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    tens, sep, units = value.partition("十")
    if sep:
        return _CN_DIGITS.get(tens, 1) * 10 + _CN_DIGITS.get(units, 0)
    return _CN_DIGITS[value[-1]]


def _parse_clock(match: re.Match) -> Optional[time]:
    period, hour, digits, colon_minutes, minutes = match.groups()
    hour = _clock_number(hour or digits)
    minute = 30 if minutes == "半" else _clock_number((colon_minutes or minutes or "0").rstrip("分"))
    if period in ("下午", "傍晚", "晚上", "夜里", "今晚", "明晚", "昨晚") and 1 <= hour < 12:
        hour += 12
    elif period == "中午" and hour in (1, 2):
        hour += 12
    elif period in ("凌晨", "晚上", "夜里", "今晚", "明晚", "昨晚") and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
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

    negated = re.search(r"不(?:太|是很|是|那么)?紧急|不着急|不急|不太急", low)
    info["explicitly_not_urgent"] = bool(negated)
    immediate = _hits(low, IMMEDIATE_WORDS) if not negated else []
    if immediate:
        info["immediate"] = True
        info["phrase"] = immediate[0]
    anytime = [negated.group()] if negated else _hits(low, ANYTIME_WORDS)
    if anytime:
        info["anytime"] = True
        info["phrase"] = info["phrase"] or anytime[0]
    if _hits(low, DEADLINE_WORDS):
        info["deadline_word"] = True

    clock_match = _CLOCK_RE.search(text)
    clock = _parse_clock(clock_match) if clock_match else None
    info["has_clue"] = bool(immediate or anytime or info["deadline_word"])
    if clock_match and clock is None:
        info["invalid"] = clock_match.group().strip()
        return info

    due: Optional[datetime] = None
    use_clock = False
    phrase: Optional[str] = None

    m = _FULL_DATE_RE.search(text)
    if m:
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if not d:
            info["invalid"] = m.group().strip()
            return info
        due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)
    else:
        m = _MONTH_DAY_RE.search(text)
        if m:
            month, day = int(m.group(1)), int(m.group(2))
            year = now.year + int((month, day) < (now.month, now.day))
            if (month, day) == (2, 29):
                while not calendar.isleap(year):
                    year += 1
            d = _safe_date(year, month, day)
            if not d:
                info["invalid"] = m.group().strip()
                return info
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)

    if due is None:
        m = _MINUTES_RE.search(text)
        if m:
            due, phrase = now + timedelta(minutes=int(m.group(1))), m.group(0)
    if due is None and _HALF_HOUR_RE.search(text):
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
        for word, offset in (("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1), ("明晚", 1), ("昨天", -1), ("昨晚", -1), ("今天", 0), ("今晚", 0), ("今早", 0)):
            if word in text:
                d = now.date() + timedelta(days=offset)
                due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, word
                break

    if due is None and "下月底" in text:
        year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
        d = date(year, month, calendar.monthrange(year, month)[1])
        due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, "下月底"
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
        elif "下周末" in text:
            d = now.date() + timedelta(days=12 - now.weekday())
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, "下周末"
        elif "下周" in text:
            # 只给出周次，没有指定哪一天。
            info.update(has_clue=True, phrase=info["phrase"] or "下周")
            return info
        elif "周末" in text:
            d = now.date() + timedelta(days=(5 - now.weekday()) % 7)
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, "周末"

    if due is None:
        m = _DAY_ONLY_RE.search(text)
        if m:
            day = int(m.group(1))
            d = _safe_date(now.year, now.month, day)
            if not d or d < now.date():
                year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
                d = _safe_date(year, month, day)
            if not d:
                info["invalid"] = m.group().strip()
                return info
            due, use_clock, phrase = datetime.combine(d, time(23, 59)), True, m.group(0)

    if due is None and clock is not None:
        due = datetime.combine(now.date(), clock)
        if due < now:
            due += timedelta(days=1)
        phrase = clock_match.group().strip()
    elif due is not None and use_clock and clock is not None:
        due = datetime.combine(due.date(), clock)
        if clock.hour == 0 and clock_match[1] in ("晚上", "夜里", "今晚", "明晚", "昨晚"):
            if due.date() == date.max:
                info["invalid"] = clock_match.group().strip()
                return info
            due += timedelta(days=1)

    info["clock"] = clock is not None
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
    base = re.sub(r"^[\s\-*#>•·]*(?:\d+(?:[、)）]|\.(?!\d))\s*)?", "", base)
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


def _only_time(text: str) -> bool:
    """模型也不能把只有时间的输入补成一件事情。"""
    for pattern in (_FULL_DATE_RE, _MONTH_DAY_RE, _DAY_ONLY_RE, _WEEKDAY_RE, _CLOCK_RE,
                    _DAYS_LATER_RE, _HOURS_RE, _MINUTES_RE, _HALF_HOUR_RE):
        text = pattern.sub("", text)
    return not re.sub(r"大后天|后天|明天|明日|明晚|昨天|昨晚|今天|今晚|今早|月底|下周|周末|"
                      r"下午|上午|晚上|中午|早上|凌晨|傍晚|夜里|[\s，。！？、,!?]", "", text)


def classify(
    raw_text: str,
    source_type: str = "text",
    source_ref: Optional[str] = None,
    answer: Optional[str] = None,
    now: Optional[datetime] = None,
    model: Optional[Dict[str, Any]] = None,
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

    # URL 和纯附件名是来源，不把路径里的日期、offer、todo 等当作指令。
    content = _URL_RE.sub(" ", text)
    if source_type == "file" and text == source_ref:
        content = ""
    low = content.lower()
    time_info = parse_time(content, now)

    material_hits = _hits(low, MATERIAL_WORDS)
    actions = re.sub(r"机器学习|教程|教学|学习资料|开发文档", "", low) if material_hits else low
    action_hits = _hits(actions, ACTION_WORDS) + _hits(actions, MODAL_WORDS)
    hedge_hits = _hits(low, HEDGE_WORDS)
    idea_hits = _hits(low, IDEA_WORDS)
    event_hits = _hits(low, EVENT_WORDS)
    is_reference = source_type in ("link", "file") or bool(_URL_RE.search(text))

    # ---- 类型 ----
    if hedge_hits:
        kind, kind_why = "想法", "含「%s」，还不是确定要做的事" % hedge_hits[0]
    elif (time_info["clock"] and not _only_time(content)) or (event_hits and (time_info["has_clue"] or not action_hits)):
        why = "有具体时间点" if time_info["clock"] else "含「%s」这类日程事件" % event_hits[0]
        kind, kind_why = "日程", why
    elif action_hits:
        kind, kind_why = "任务", "含动作「%s」" % action_hits[0]
    elif idea_hits:
        kind, kind_why = "想法", "含「%s」" % idea_hits[0]
    elif material_hits or is_reference:
        why = "含「%s」" % material_hits[0] if material_hits else "是%s" % ("链接" if source_type != "file" else "文件")
        kind, kind_why = "资料", why
    elif model and model["status"] == "active" and not _only_time(content):
        kind, kind_why = model["kind"], "模型识别出内容类型"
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
    negated = re.search(r"不(?:太|是很|是|那么)?重要|无关紧要", low)
    if negated:
        importance = "low"
        importance_why = "明确说明「%s」" % negated.group()
    elif important_hits:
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
    if time_info["explicitly_not_urgent"]:
        urgency = "low"
        urgency_why = "含「%s」，不急" % time_info["phrase"]
    elif time_info["immediate"]:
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
    elif time_info.get("invalid"):
        urgency = "low"
        urgency_why = "「%s」不是有效日期或时间，未设置时间点" % time_info["invalid"]
    elif time_info["phrase"] == "下周":
        urgency = "low"
        urgency_why = "只提到下周，未指定日期"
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
