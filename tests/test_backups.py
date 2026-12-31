import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import backups, db, skins, transfer


def call(client, action, payload=b"", **params):
    return client.post("/api/data/" + action, params=params, content=payload, headers={"x-pet-data": "1"})


def entry(text="测试"):
    return db.create(dict(raw_text=text, status="done", source_type="file",
                          source_ref="note.txt", attachment="1 KB", due_at="2027-01-01T12:00:00"))


def test_roundtrip(client, tmp_path, monkeypatch):
    entry()
    skins.install("mist", (skins.STATIC / "skins/mist.zip").read_bytes())
    skins.select("mist")
    clock = b'{"phase":"rest","status":"paused","remaining":123}'
    assert call(client, "clock", clock).is_success
    folder = Path(call(client, "status").json()["directory"])
    raw = (folder / call(client, "export").json()["name"]).read_bytes()
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "second" / "pet.db"))
    preview = call(client, "preview", raw).json()
    assert preview["history"] == preview["calendar"] == preview["attachments"] == preview["added"] == 1
    assert call(client, "apply", raw, token=preview["token"]).is_success
    assert skins.current() == "mist" and call(client, "clock").json()["clock"] == json.loads(clock)
    again = call(client, "preview", raw).json()
    assert again["duplicates"] == 1 and again["added"] == 0
    assert call(client, "apply", raw, token=again["token"]).is_success
    assert len(db.list_entries()) == 1
    db.update(1, {"title": "本地"})
    assert call(client, "apply", raw, token=again["token"]).status_code == 409
    conflict = call(client, "preview", raw).json()
    assert conflict["conflicts"] == 1
    assert call(client, "apply", raw, token=conflict["token"]).is_success
    assert db.get(1)["title"] == "本地"


def test_restore_rollback_and_legacy(client, monkeypatch):
    entry("一")
    old = db.db_path().read_bytes()
    assert call(client, "preview", old).json()["total"] == 1
    name = call(client, "manual").json()["name"]
    entry("二")

    def restore(filename):
        token = call(client, "preview", name=filename).json()["token"]
        return call(client, "apply", name=filename, token=token)

    protection = restore(name).json()["protection"]
    assert len(db.list_entries()) == 1
    assert restore(protection).is_success and len(db.list_entries()) == 2

    def fail(conn, *_):
        conn.execute("DELETE FROM entry")
        raise OSError("disk full")

    monkeypatch.setattr(transfer, "apply", fail)
    assert restore(name).status_code == 500
    assert len(db.list_entries()) == 2
    monkeypatch.setattr(backups, "save", lambda *args: (_ for _ in ()).throw(OSError()))
    assert restore(name).status_code == 500
    assert len(db.list_entries()) == 2


def test_invalid(client):
    entry()
    assert client.post("/api/data/manual").status_code == 403
    assert call(client, "preview", name="../pet.db").status_code == 422
    assert call(client, "settings", b'{"enabled":true,"time":"25:00","keep":2}').status_code == 422
    raw = db.db_path().read_bytes()
    body = transfer.pack(transfer.unpack(raw))
    for bad in (raw[:123], b"[]", body[:-1], body.replace(b"done", b"inbox"), b"{}", b"PK"):
        assert call(client, "preview", bad).status_code == 422
    assert len(db.list_entries()) == 1


def test_schedule(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "isolated.db"))
    base = datetime(2026, 5, 1, 20)
    backups.tick(base)
    dest = tmp_path / "Backups"
    manual = backups.process("manual", b"", "", "")["name"]
    other = dest / "auto-20000101-010203-bbbbbbbbbbbbbbbb.petdata"
    other.write_text("mine")
    with backups.transaction() as (_, cfg):
        cfg["keep"] = 1
    backups.tick(base + timedelta(hours=1))
    first, = [p for p in dest.glob("auto-2026*")]
    first.write_text("modified")
    backups.tick(base + timedelta(days=4))
    backups.tick(base + timedelta(days=4, minutes=1))
    assert len(list(dest.glob("auto-2026*"))) == 2
    backups.tick(base + timedelta(days=6))
    assert len(list(dest.glob("auto-2026*"))) == 2
    assert (dest / manual).exists() and first.read_text() == "modified" and other.read_text() == "mine"
    with backups.transaction() as (_, cfg):
        assert cfg["keep"] == 1 and cfg["last"].startswith("2026-05-07")
        cfg["enabled"] = False
    backups.tick(base + timedelta(days=8))
    assert not list(dest.glob("auto-20260509*"))
    with pytest.raises(ValueError):
        backups.directory("relative")

def test_schedule_failure_retry_and_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "isolated.db"))
    target = tmp_path / "custom"
    assert backups.directory(target) == str(target)
    now = datetime(2026, 5, 1, 22)
    with monkeypatch.context() as m:
        m.setattr(backups, "save", lambda *args: (_ for _ in ()).throw(OSError("full")))
        backups.tick(now)
    assert "full" in backups.process("status", b"", "", "")["error"]
    backups.tick(now + timedelta(minutes=1))
    result = backups.process("status", b"", "", "")
    assert not result["error"] and len(result["files"]) == 1
    assert result["last"] == "2026-05-01T22:01:00"
    assert (target / result["files"][0]).exists()


def test_no_environment_or_policy_in_export(client, monkeypatch):
    monkeypatch.setenv("PET_LLM_API_KEY", "sensitive-test-value")
    folder = Path(call(client, "status").json()["directory"])
    raw = (folder / call(client, "export").json()["name"]).read_bytes()
    assert b"sensitive-test-value" not in raw and b"directory" not in raw
    assert set(transfer.unpack(raw)) == {"entries", "skin", "installed", "clock"}
