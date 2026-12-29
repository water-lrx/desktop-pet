from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app import calendar_view, db


def make(title, due_at, status="active", kind="任务", quadrant="Q2"):
    return db.create({
        "raw_text": title,
        "source_type": "text",
        "kind": kind,
        "title": title,
        "importance": "high",
        "urgency": "low",
        "quadrant": quadrant,
        "reason": "测试用",
        "next_action": "测试用",
        "due_at": due_at,
        "status": status,
        "engine": "rules",
    })


def month_of(day: date) -> str:
    return "%04d-%02d" % (day.year, day.month)


def at(day: date, hour=23, minute=59) -> str:
    return datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute).isoformat()


def neighbour_day(today: date) -> date:
    """同一月里离今天最近的另一天，避免月底跨月。"""
    other = today + timedelta(days=1)
    return other if other.month == today.month else today - timedelta(days=1)


def test_entries_group_by_local_date(client):
    today = date.today()
    other = neighbour_day(today)
    make("今天的会", at(today, 10, 0), kind="日程")
    make("另一天的稿子", at(other, 15, 0))

    data = client.get("/api/calendar", params={"month": month_of(today)}).json()

    assert data["month"] == month_of(today)
    assert data["today"] == today.isoformat()
    assert [item["title"] for item in data["days"][today.isoformat()]] == ["今天的会"]
    assert [item["title"] for item in data["days"][other.isoformat()]] == ["另一天的稿子"]


def test_entries_without_due_at_stay_out_of_calendar(client):
    make("没有时间的任务", None)

    data = client.get("/api/calendar", params={"month": month_of(date.today())}).json()

    assert data["days"] == {}
    assert client.get("/api/entries").json()["count"] == 1


def test_offset_due_at_is_grouped_by_local_day(client):
    """模型给的带时区时间要按本地时区归组，不能按 UTC 截断错到前一天。"""
    utc_moment = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)
    make("跨时区条目", utc_moment.isoformat())
    expected = utc_moment.astimezone().date()

    data = client.get("/api/calendar", params={"month": month_of(expected)}).json()

    assert [item["title"] for item in data["days"][expected.isoformat()]] == ["跨时区条目"]


def test_other_month_has_no_days(client):
    make("今天的会", at(date.today(), 10, 0), kind="日程")

    data = client.get("/api/calendar", params={"month": "2001-01"}).json()

    assert data["month"] == "2001-01"
    assert data["days"] == {}


def test_month_defaults_to_current_month(client):
    data = client.get("/api/calendar").json()
    assert data["month"] == month_of(date.today())


def test_bad_month_is_rejected(client):
    assert client.get("/api/calendar", params={"month": "2026-13"}).status_code == 422
    assert client.get("/api/calendar", params={"month": "2026/12"}).status_code == 422
    assert client.get("/api/calendar", params={"month": "12"}).status_code == 422


def test_overview_covers_today_tomorrow_and_week(client):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    week_other = monday if monday != today else sunday
    make("今天的事", at(today, 9, 0))
    make("明天的事", at(today + timedelta(days=1), 9, 0))
    make("本周另一天的事", at(week_other, 9, 0))
    make("两周后的事", at(monday + timedelta(days=14), 9, 0))
    make("已完成的事", at(today, 8, 0), status="done")

    overview = client.get("/api/calendar").json()["overview"]

    assert [item["title"] for item in overview["today"]["items"]] == ["今天的事"]
    assert overview["today"]["text"] == "今天的事"
    assert [item["title"] for item in overview["tomorrow"]["items"]] == ["明天的事"]
    week_titles = [item["title"] for item in overview["week"]["items"]]
    assert "今天的事" in week_titles
    assert "本周另一天的事" in week_titles
    assert "两周后的事" not in week_titles
    assert "已完成的事" not in week_titles


def test_overview_text_when_nothing_planned(client):
    overview = client.get("/api/calendar").json()["overview"]
    assert overview["today"]["text"] == "没有安排"
    assert overview["tomorrow"]["text"] == "没有安排"
    assert overview["week"]["count"] == 0


def test_overview_text_truncates_long_lists(client):
    today = date.today()
    for index in range(5):
        make("事项%d" % index, at(today, 9 + index, 0))

    overview = client.get("/api/calendar").json()["overview"]

    assert overview["today"]["count"] == 5
    assert overview["today"]["text"].endswith("等 5 件")


def test_unparsable_due_at_is_skipped(client):
    make("坏时间", "下周三")

    assert client.get("/api/calendar").json()["days"] == {}


def test_local_moment_converts_offsets():
    value = "2026-12-31T23:59:00+08:00"
    expected = datetime.fromisoformat(value).astimezone().replace(tzinfo=None)
    assert calendar_view.local_moment(value) == expected
    assert calendar_view.local_moment("2026-12-31T23:59:00") == datetime(2026, 12, 31, 23, 59)
    assert calendar_view.local_moment("Z 结尾") is None
    assert calendar_view.local_moment(None) is None
