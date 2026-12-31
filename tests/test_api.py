from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4


def test_file_retry_is_idempotent_but_same_file_can_be_fed_again(client):
    from app import db

    body = {"source_type": "file", "source_ref": "same.txt", "text": "alpha",
            "request_id": uuid4().hex}

    def submit():
        response = client.post("/api/entries", json=body)
        assert response.status_code == 200
        return response.json()["id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(submit) for _ in range(2)]
        first, retry = [attempt.result() for attempt in attempts]
    assert first == retry == submit()
    body["request_id"] = uuid4().hex
    second = submit()
    assert second != first
    with db.connect() as conn:
        rows = conn.execute("SELECT id, raw_text FROM entry ORDER BY id").fetchall()
        assert [tuple(row) for row in rows] == [(first, "alpha"), (second, "alpha")]


def test_health_reports_engine(client):
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert data["engine"] == "rules"
    assert data["llm_model"] is None


def test_feed_answer_rejudge_complete(client):
    created = client.post("/api/entries", json={"text": "嗯嗯", "source_type": "text"})
    assert created.status_code == 200
    item = created.json()
    assert item["status"] == "needs_info"
    assert item["quadrant"] is None
    assert item["question"]
    entry_id = item["id"]

    listed = client.get("/api/entries", params={"status": "needs_info"}).json()
    assert listed["count"] == 1

    board = client.get("/api/board").json()
    assert len(board["questions"]) == 1
    assert board["counts"] == {"Q1": 0, "Q2": 0, "Q3": 0, "Q4": 0}

    answered = client.patch("/api/entries/%d" % entry_id, json={"answer": "明天要交论文"})
    assert answered.status_code == 200
    data = answered.json()
    assert data["status"] == "active"
    assert data["quadrant"] == "Q1"
    assert data["kind"] == "任务"
    assert data["question"] is None
    assert data["answer"] == "明天要交论文"

    q1 = client.get("/api/entries", params={"quadrant": "Q1"}).json()
    assert q1["count"] == 1

    board = client.get("/api/board").json()
    assert board["counts"]["Q1"] == 1
    assert board["questions"] == []
    assert board["quadrants"]["Q1"][0]["id"] == entry_id

    done = client.patch("/api/entries/%d" % entry_id, json={"status": "done"}).json()
    assert done["status"] == "done"

    board = client.get("/api/board").json()
    assert board["counts"]["Q1"] == 0

    listed = client.get("/api/entries", params={"status": "done"}).json()
    assert listed["count"] == 1


def test_classified_entry_goes_straight_to_board(client):
    item = client.post("/api/entries", json={"text": "今天必须去缴费", "source_type": "text"}).json()
    assert item["status"] == "active"
    assert item["quadrant"] == "Q1"
    assert item["engine"] == "rules"
    assert item["manual_override"] is False
    assert item["due_at"]

    board = client.get("/api/board").json()
    assert board["counts"]["Q1"] == 1
    assert board["labels"]["Q1"] == "重要且紧急"


def test_answer_with_partial_override_uses_new_classification(client):
    item = client.post("/api/entries", json={"text": "明天"}).json()
    path = "/api/entries/%d" % item["id"]
    result = client.patch(path, json={"answer": "交论文", "urgency": "low"}).json()
    assert result["quadrant"] == "Q2" and result["manual_override"]
    assert result["due_at"]
    edited = client.patch(path, json={"quadrant": "Q4"}).json()
    assert edited["quadrant"] == "Q4" and edited["due_at"] == result["due_at"]


def test_manual_quadrant_override(client):
    item = client.post("/api/entries", json={"text": "买牛奶", "source_type": "text"}).json()
    assert item["quadrant"] == "Q4"

    patched = client.patch("/api/entries/%d" % item["id"], json={"quadrant": "Q1"}).json()
    assert patched["quadrant"] == "Q1"
    assert patched["importance"] == "high"
    assert patched["urgency"] == "high"
    assert patched["manual_override"] is True
    assert "人工调整" in patched["reason"]
    assert patched["next_action"].startswith("立即做")


def test_manual_override_by_levels(client):
    item = client.post("/api/entries", json={"text": "买牛奶", "source_type": "text"}).json()
    patched = client.patch("/api/entries/%d" % item["id"], json={"importance": "high"}).json()
    assert patched["importance"] == "high"
    assert patched["urgency"] == "low"
    assert patched["quadrant"] == "Q2"


def test_override_on_needs_info_entry_activates_it(client):
    item = client.post("/api/entries", json={"text": "嗯嗯", "source_type": "text"}).json()
    patched = client.patch("/api/entries/%d" % item["id"], json={"quadrant": "Q3"}).json()
    assert patched["status"] == "active"
    assert patched["quadrant"] == "Q3"


def test_answer_on_normal_entry_is_only_stored(client):
    item = client.post("/api/entries", json={"text": "买牛奶", "source_type": "text"}).json()
    patched = client.patch("/api/entries/%d" % item["id"], json={"answer": "要两盒"}).json()
    assert patched["answer"] == "要两盒"
    assert patched["quadrant"] == "Q4"


def test_voice_entry_asks_for_content(client):
    item = client.post(
        "/api/entries",
        json={"text": "", "source_type": "voice", "source_ref": "voice.m4a", "attachment": "voice.m4a（1.2 MB）"},
    ).json()
    assert item["status"] == "needs_info"
    assert item["question"] == "我听不了这段语音，能用一句话说下内容吗？"
    assert item["source_ref"] == "voice.m4a"


def test_link_entry(client):
    item = client.post(
        "/api/entries",
        json={"text": "https://arxiv.org/abs/1706.03762", "source_type": "link", "source_ref": "https://arxiv.org/abs/1706.03762"},
    ).json()
    assert item["kind"] == "资料"
    assert item["source_type"] == "link"


def test_binary_file_entry(client):
    item = client.post(
        "/api/entries",
        json={"text": "", "source_type": "file", "source_ref": "cat.png", "attachment": "cat.png（2.0 MB）"},
    ).json()
    assert item["kind"] == "资料"
    assert item["attachment"] == "cat.png（2.0 MB）"


def test_delete_entry(client):
    item = client.post("/api/entries", json={"text": "买牛奶", "source_type": "text"}).json()
    assert client.delete("/api/entries/%d" % item["id"]).status_code == 200
    assert client.get("/api/entries").json()["count"] == 0
    assert client.delete("/api/entries/%d" % item["id"]).status_code == 404


def test_validation_errors(client):
    assert client.post("/api/entries", json={"text": "  ", "source_type": "text"}).status_code == 422
    assert client.post("/api/entries", json={"text": "x", "source_type": "video"}).status_code == 422
    assert client.get("/api/entries", params={"status": "nope"}).status_code == 422
    assert client.get("/api/entries", params={"quadrant": "Q9"}).status_code == 422

    item = client.post("/api/entries", json={"text": "买牛奶", "source_type": "text"}).json()
    assert client.patch("/api/entries/%d" % item["id"], json={"status": "nope"}).status_code == 422
    assert client.patch("/api/entries/%d" % item["id"], json={"quadrant": "Q9"}).status_code == 422
    assert client.patch("/api/entries/%d" % item["id"], json={"importance": "mid"}).status_code == 422
    assert client.patch("/api/entries/9999", json={"status": "done"}).status_code == 404


def test_static_page_is_served(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "四象限看板" in resp.text
    assert "/pet/idle.png" in resp.text
    assert "/pet/question.png" in resp.text
    assert "/pet/remind.png" in resp.text


def test_llm_failure_still_answers(client, llm_broken):
    data = client.get("/api/health").json()
    assert data["engine"] == "llm"

    item = client.post("/api/entries", json={"text": "今天必须去缴费", "source_type": "text"}).json()
    assert item["engine"] == "rules"
    assert item["quadrant"] == "Q1"
    assert "已回退规则引擎" in item["reason"]

def test_guarded_edit_and_undo_roundtrip(client, monkeypatch):
    from app import db, transfer

    monkeypatch.setattr(db, "_now", lambda: "2026-12-31T23:59:59.000000")
    original = db.create(dict(title="合成报告", raw_text="原始记录", source_type="file",
                              source_ref="test.txt", attachment="100 B", quadrant="Q2",
                              status="archived", reason="旧判定", manual_override=True))
    url = "/api/entries/%s" % original["id"]

    def patch(row, **changes):
        return client.patch(url, json=dict(expected_status=row["status"],
                                           expected_updated_at=row["updated_at"], **changes))

    for bad in [{"title": " "}, {"due_at": "2027-02-29T12:00"}, {"due_at": ""},
                {"due_at": "2027-01-01T12:00Z"}, {"title": "合成", "status": "active"}]:
        assert patch(original, **bad).status_code == 422
    assert db.get(original["id"]) == original
    saved = patch(original, title="合成新标题", due_at="2027-01-01T09:15").json()
    for field in ("raw_text", "source_ref", "attachment", "quadrant", "status", "id", "created_at"):
        assert saved[field] == original[field]
    assert "2027-01-01 09:15" in saved["next_action"]
    assert "旧判定" in saved["reason"] and "合成报告" in saved["reason"]
    assert patch(original, status="active").status_code == 409
    renamed = patch(saved, title="合成改名").json()
    assert renamed["due_at"] == saved["due_at"]
    cleared = patch(renamed, due_at=None).json()
    assert cleared["due_at"] is None and "09:15" not in cleared["next_action"]
    assert patch(renamed, title="过期编辑").status_code == 409
    with db.connect() as conn:
        snapshot = transfer.unpack(transfer.pack(transfer.read(conn)))
        transfer.apply(conn, snapshot["entries"], {}, True)
    assert db.get(original["id"]) == cleared


def test_manual_fields_survive_answer_and_import(client, tmp_path, monkeypatch):
    from app import db, transfer

    def edit(item, **changes):
        response = client.patch("/api/entries/%d" % item["id"], json={
            "expected_status": item["status"], "expected_updated_at": item["updated_at"], **changes})
        assert response.is_success, response.text
        return response.json()

    def pending():
        return client.post("/api/entries", json={"text": "嗯嗯"}).json()

    when = "2027-06-20T12:30"
    first = edit(pending(), title="合成标题")
    second = edit(pending(), due_at=when)
    third = edit(edit(pending(), title="手动标题", due_at=when), due_at=None)
    fourth = edit(edit(pending(), quadrant="Q2"), status="needs_info")
    assert first["status"] == second["status"] == third["status"] == "needs_info"
    with db.connect() as conn:
        source = transfer.unpack(transfer.pack(transfer.read(conn)))
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "reimport" / "pet.db"))
    with db.connect() as conn:
        transfer.apply(conn, source["entries"], {}, False)
        assert transfer.plan(transfer.read(conn), source, False)[0]["duplicates"] == 4
    answer = "今天必须提交重要报告"
    a, b, c, d = [edit(item, answer=answer) for item in (first, second, third, fourth)]
    assert a["title"] == "合成标题" and a["due_at"]
    assert b["title"] != second["title"] and b["due_at"] == when + ":00"
    assert "2027-06-20 12:30" in b["next_action"]
    assert c["title"] == "手动标题" and c["due_at"] is None
    assert when in c["reason"] and "时间点" not in c["next_action"]
    assert d["quadrant"] == "Q2" and d["urgency"] == "low"
    assert all(r["manual_override"] and "修改前" in r["reason"] for r in (a, b, c, d))


def test_slow_answer_cannot_overwrite_newer_edit(client, monkeypatch):
    from app import db, engine

    item = client.post("/api/entries", json={"text": "嗯嗯"}).json()
    original = engine.classify

    def delayed(*args, **kwargs):
        db.update(item["id"], {"title": "合成新标题"})
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "classify", delayed)
    assert client.patch("/api/entries/%d" % item["id"], json={"answer": "交报告"}).status_code == 409
    assert db.get(item["id"])["title"] == "合成新标题"


def test_delete_snapshot_preserves_retry_and_latest_entry(client):
    body = {"text": "今天上午九点必须提交重要报告", "request_id": uuid4().hex}
    item = client.post("/api/entries", json=body).json()
    url = "/api/entries/%d" % item["id"]
    guard = {"expected_status": item["status"], "expected_updated_at": item["updated_at"]}
    changed = client.patch(url, json={**guard, "due_at": "2030-04-08T15:45"}).json()
    assert changed["manual_title"] is False
    assert client.request("DELETE", url, json=guard).status_code == 409
    assert client.post("/api/entries", json=body).json() == changed
    guard["expected_updated_at"] = changed["updated_at"]
    assert client.request("DELETE", url, json={**guard, "expected_status": "done"}).status_code == 409
    assert client.request("DELETE", url, json={"expected_status": "active"}).status_code == 422
    renamed = client.patch(url, json={**guard, "title": body["text"]}).json()
    assert renamed["manual_title"] is True
    guard["expected_updated_at"] = renamed["updated_at"]
    assert client.request("DELETE", url, json=guard).status_code == 200
    assert client.post("/api/entries", json=body).json()["id"] != item["id"]
