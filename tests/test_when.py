from datetime import datetime

import pytest


PREVIEW = "/api/entries/preview-time"


def test_preview_private(client, monkeypatch, caplog):
    from app import engine, model_settings, rules

    monkeypatch.setattr(engine, "classify", lambda *a, **kw: pytest.fail("model dispatch"))
    monkeypatch.setattr(model_settings, "desktop_token", "isolated")
    payload = {"text": "明天上午十点提交合成草稿"}
    headers = {"X-Pet-Session": "isolated"}
    assert client.post(PREVIEW, json=payload).status_code == 403
    for extra in [{"Origin": "https://example.org"}, {"Sec-Fetch-Site": "cross-site"}]:
        assert client.post(PREVIEW, json=payload, headers={**headers, **extra}).status_code == 403
    response = client.post(PREVIEW, json=payload, headers=headers)
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"due_at": rules.classify(payload["text"])["due_at"]}
    assert client.get("/api/entries").json()["count"] == 0
    assert "合成草稿" not in caplog.text


@pytest.mark.parametrize("text", [
    "", "提交报告 123456", "明天", "下周开会", "https://example.org/2028-02-29",
    "明天开会" + "文" * 300, "2027-02-29开会",
])
def test_quiet_preview(client, text):
    assert client.post(PREVIEW, json={"text": text}).json() == {"due_at": None}


@pytest.mark.parametrize("now,expected", [
    (datetime(2027, 12, 31), "2028-01-01T15:30:00"),
    (datetime(2028, 2, 29), "2028-03-01T15:30:00"),
])
def test_preview_matches_save(client, monkeypatch, now, expected):
    from app import rules

    classify = rules.classify
    monkeypatch.setattr(rules, "classify", lambda *a, **kw: classify(*a, **{**kw, "now": now}))
    payload = {"text": "明天下午三点半开会"}
    assert client.post(PREVIEW, json=payload).json() == {"due_at": expected}
    assert client.post("/api/entries", json=payload).json()["due_at"] == expected
