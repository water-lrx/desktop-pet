import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import backups, db, skins, transfer


def call(client, action, payload=b"", **params):
    return client.post("/api/data/" + action, params=params, content=payload, headers={"x-pet-data": "1"})


def entry(text="测试"):
    return db.create(dict(raw_text=text, status="done", source_type="file",
                          source_ref="note.txt", attachment="1 KB", due_at="2027-01-01T12:00:00"))


@pytest.mark.parametrize("skin", ["mist", "penguin"])
def test_roundtrip(client, tmp_path, monkeypatch, skin):
    entry()
    skins.install(skin, (skins.STATIC / f"skins/{skin}.zip").read_bytes())
    skins.select(skin)
    clock = b'{"phase":"rest","status":"paused","remaining":123}'
    assert call(client, "clock", clock).is_success
    folder = Path(call(client, "status").json()["directory"])
    raw = (folder / call(client, "export").json()["name"]).read_bytes()
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "second" / "pet.db"))
    preview = call(client, "preview", raw).json()
    assert preview["history"] == preview["calendar"] == preview["attachments"] == preview["added"] == 1
    assert call(client, "apply", raw, token=preview["token"]).is_success
    assert skins.current() == skin and call(client, "clock").json()["clock"] == json.loads(clock)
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


def test_same_second_distinct_tasks(client, monkeypatch, tmp_path):
    monkeypatch.setattr(db, "_now", lambda: "2026-05-01T10:00:00")
    data = dict(raw_text="交材料", status="active", source_type="text")
    for key in ["one", "two", None, None]:
        db.create(data, key)
    raw = transfer.pack(transfer.unpack(db.db_path().read_bytes()))
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "new" / "pet.db"))
    db.create(dict(data, title="本地"), "other")
    preview = call(client, "preview", raw).json()
    assert preview["added"] == 4
    assert call(client, "apply", raw, token=preview["token"]).is_success
    assert db.find_request("one") and db.find_request("two")
    again = call(client, "preview", raw).json()
    assert again["duplicates"] == 4 and again["added"] == 0
    assert call(client, "apply", raw, token=again["token"]).is_success
    assert len(db.list_entries()) == 5
    db.update(db.find_request("one")["id"], {"title": "改动"})
    assert call(client, "preview", raw).json()["conflicts"] == 1


def test_empty_snapshot_needs_extra_confirmation(client):
    name = call(client, "manual").json()["name"]
    entry()
    preview = call(client, "preview", name=name).json()
    args = dict(name=name, token=preview["token"])
    assert call(client, "apply", **args).status_code == 409
    assert len(db.list_entries()) == 1
    result = call(client, "apply", **args, confirm_empty=True).json()
    assert not db.list_entries()
    assert call(client, "preview", name=result["protection"]).json()["total"] == 1


def test_verified_status_and_retention(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "isolated.db"))
    entry()
    now = datetime(2026, 5, 1, 22)
    with backups.transaction() as (_, cfg):
        cfg["keep"] = 2
    dest = tmp_path / "Backups"
    backups.tick(now)
    first, = dest.glob("auto-*")
    backups.tick(now + timedelta(days=1))
    second, = dest.glob("auto-20260502*")
    second.write_bytes(b"truncated")
    info = backups.process("status", b"", "", "")
    assert info["error"] and info["populated"]["name"] == first.name
    backups.tick(now + timedelta(days=2))
    assert first.exists() and second.read_bytes() == b"truncated"
    with backups.transaction() as (conn, cfg):
        cfg["keep"] = 1
        conn.execute("DELETE FROM entry")
    backups.tick(now + timedelta(days=3))
    assert list(dest.glob("auto-20260503*"))
    assert backups.process("status", b"", "", "")["populated"]["count"] == 1


def test_folder_escape_and_changed_target(client, tmp_path, monkeypatch):
    root = tmp_path / "app"
    root.mkdir()
    monkeypatch.setattr(db, "BASE_DIR", root)
    with pytest.raises(ValueError):
        backups.directory(tmp_path / "safe" / ".." / "app" / "data")
    entry()
    raw = transfer.pack(transfer.unpack(db.db_path().read_bytes()))
    preview = call(client, "preview", raw).json()
    backups.directory(tmp_path / "different")
    assert call(client, "apply", raw, token=preview["token"]).status_code == 409


def test_retention_after_long_empty_run(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "isolated.db"))
    now = datetime(2026, 1, 1, 21)
    entry()
    backups.tick(now)
    dest = tmp_path / "Backups"
    populated, = dest.glob("auto-*")
    manual = backups.process("manual", b"", "", "")["name"]
    token = backups.process("preview", b"", manual, "")["token"]
    protect = backups.process("apply", b"", manual, token)["protection"]
    db.delete(1)
    for day in range(1, 34):
        backups.tick(now + timedelta(days=day))
    assert populated.exists() and len(list(dest.glob("auto-*"))) == 31
    assert (dest / manual).exists() and (dest / protect).exists()
    entry("重新开始")
    backups.tick(now + timedelta(days=34))
    assert not populated.exists() and len(list(dest.glob("auto-*"))) == 30


def test_busy_database_and_failed_protection_retry(client, monkeypatch):
    entry()
    name = call(client, "manual").json()["name"]
    entry("保留")
    args = dict(name=name, token=call(client, "preview", name=name).json()["token"])
    saved = db.list_entries()
    connect = sqlite3.connect
    with db.connect() as writer, monkeypatch.context() as m:
        writer.execute("BEGIN IMMEDIATE")
        m.setattr(sqlite3, "connect", lambda path: connect(path, timeout=0.05))
        locked = call(client, "apply", **args)
        assert locked.status_code == 409 and "正在使用" in locked.json()["detail"]
    dest = Path(call(client, "status").json()["directory"])
    with monkeypatch.context() as m:
        def full(_):
            raise OSError(28, "No space left on device")
        m.setattr(backups.os, "fsync", full)
        assert call(client, "apply", **args).status_code == 500
    assert not list(dest.glob("protect-*")) and db.list_entries() == saved
    assert call(client, "apply", **args).is_success
    assert len(db.list_entries()) == 1


def test_old_db_and_live_wal_import(client, tmp_path):
    path = tmp_path / "legacy.db"
    columns = [c for c in transfer.COLUMNS if c not in ("manual_override", "attachment")]
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE entry (" + ",".join(columns) + ")")
        insert = """INSERT INTO entry (id,raw_text,source_type,status,created_at,updated_at)
                    VALUES (?, '旧任务', 'text', 'active', '2025-01-01', '2025-01-01')"""
        conn.execute(insert, (1,))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute(insert, (2,))
        conn.commit()
        # A browser upload cannot see the sidecar. Flag every raw SQLite preview.
        partial = call(client, "preview", path.read_bytes()).json()
        assert partial["legacy"] and partial["total"] == 1
    finally:
        conn.close()
    raw = path.read_bytes()
    preview = call(client, "preview", raw).json()
    assert preview["legacy"] and preview["added"] == 2
    assert call(client, "apply", raw, token=preview["token"]).is_success
    assert call(client, "preview", raw).json()["duplicates"] == 2
    assert len(db.list_entries()) == 2
    dest = Path(call(client, "status").json()["directory"])
    spoof = dest / "manual-20990101-010101-1111111111111111.petdata"
    spoof.write_bytes(raw)
    assert call(client, "preview", name=spoof.name).status_code == 422
