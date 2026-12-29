"""日历视图数据：把有 due_at 的条目按本地日期分组，并给今天/明天/本周的概览。

due_at 可能是带时区偏移的 ISO（模型给的 2026-12-31T23:59:00+08:00），
也可能是不带时区的本地时间（规则引擎给的）。统一先转成本地时间再取日期，
否则按 UTC 截断会把条目错到前一天。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from app import db

MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
PENDING_STATUS = ("inbox", "needs_info", "active")


def parse_month(value: Optional[str], today: date) -> date:
    """返回该月 1 号；没传就用今天所在的月。格式不对抛 ValueError。"""
    if not value:
        return today.replace(day=1)
    match = MONTH_RE.match(value.strip())
    if not match:
        raise ValueError("month 格式是 YYYY-MM")
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        raise ValueError("month 格式是 YYYY-MM")
    return date(year, month, 1)


def local_moment(value: Optional[str]) -> Optional[datetime]:
    """把 due_at 解析成本地时间的 naive datetime；解析不了返回 None。"""
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment


def local_date(value: Optional[str]) -> Optional[date]:
    moment = local_moment(value)
    return moment.date() if moment else None


def _describe(items: List[Dict[str, Any]]) -> str:
    if not items:
        return "没有安排"
    titles = [item["title"] or "（未命名）" for item in items[:3]]
    text = "、".join(titles)
    if len(items) > 3:
        text += " 等 %d 件" % len(items)
    return text


def _section(day: date, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"date": day.isoformat(), "count": len(items), "items": items, "text": _describe(items)}


def build(first: date, today: date) -> Dict[str, Any]:
    """first 是当月 1 号，today 是本地今天。"""
    entries = []
    for item in db.list_with_due():
        moment = local_moment(item["due_at"])
        if moment is None:
            continue
        entries.append((moment, item))
    entries.sort(key=lambda pair: (pair[0], pair[1]["id"]))

    days: Dict[str, List[Dict[str, Any]]] = {}
    for moment, item in entries:
        if moment.year == first.year and moment.month == first.month:
            days.setdefault(moment.date().isoformat(), []).append(item)

    pending = [(moment, item) for moment, item in entries if item["status"] in PENDING_STATUS]
    tomorrow = today + timedelta(days=1)
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)

    def on(day: date) -> List[Dict[str, Any]]:
        return [item for moment, item in pending if moment.date() == day]

    week_items = [item for moment, item in pending if monday <= moment.date() <= sunday]

    return {
        "month": "%04d-%02d" % (first.year, first.month),
        "today": today.isoformat(),
        "days": days,
        "overview": {
            "today": _section(today, on(today)),
            "tomorrow": _section(tomorrow, on(tomorrow)),
            "week": {
                "start": monday.isoformat(),
                "end": sunday.isoformat(),
                "count": len(week_items),
                "items": week_items,
                "text": _describe(week_items),
            },
        },
    }
