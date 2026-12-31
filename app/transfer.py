"""Portable logical snapshots. Never execute SQL or follow paths from an archive."""
import hashlib
import json
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app import db, skins, version

LIMIT = 32 * 1024**2
COLUMNS = ["id", *db.FIELDS, "created_at", "updated_at"]
FORMAT = "desktop-pet/1"


def require(ok):
    if not ok:
        raise ValueError("数据格式、版本或校验不正确")


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def timer(value):
    if value is None:
        return None
    require(isinstance(value, dict) and value.get("phase") in ("focus", "rest"))
    status = value.get("status")
    duration = 1500000 if value["phase"] == "focus" else 300000
    field = "end" if status == "running" else "remaining"
    require(set(value) == {"phase", "status", field} and type(value[field]) is int)
    n = value[field]
    require((status == "running" and 0 < n < 2**53)
            or (status == "ready" and n == duration)
            or (status == "paused" and 0 < n <= duration)
            or (status == "finished" and n == 0))
    return value


def read(conn, legacy=False):
    # Callers hold a single transaction throughout the snapshot.
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    require("entry" in tables)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(entry)")}
    require(set(COLUMNS) - columns <= {"attachment", "manual_override"})
    fields = [c if c in columns else "0 AS manual_override" if c == "manual_override"
              else "NULL AS attachment" for c in COLUMNS]
    rows = [dict(r) for r in conn.execute("SELECT " + ",".join(fields) + " FROM entry ORDER BY id LIMIT 50001")]
    if "feed_request" in tables:
        by_id = {r["id"]: r for r in rows}
        for key, ident in conn.execute("SELECT request_id,entry_id FROM feed_request"):
            require(ident in by_id and "request" not in by_id[ident])
            by_id[ident]["request"] = key
    skin = clock = None
    if "pet_settings" in tables:
        row = conn.execute("SELECT skin FROM pet_settings WHERE id=1").fetchone()
        skin = row[0] if row else None
    if "pet_clock" in tables:
        row = conn.execute("SELECT state FROM pet_clock WHERE id=1").fetchone()
        clock = json.loads(row[0]) if row else None
    installed = [] if legacy else [k for k in skins.CATALOG if skins.verified(k)]
    if skin in skins.CATALOG and skin not in installed:
        installed.append(skin)
    return validate(dict(entries=rows, skin=skin, installed=installed, clock=clock))


def validate(data):
    require(isinstance(data, dict) and set(data) == {"entries", "skin", "installed", "clock"})
    require(isinstance(data["entries"], list) and len(data["entries"]) <= 50000)
    require(data["skin"] in (None, skins.DEFAULT, *skins.CATALOG))
    packages = data["installed"]
    require(isinstance(packages, list) and len(packages) == len(set(packages))
            and set(packages) <= set(skins.CATALOG))
    require(data["skin"] in (None, skins.DEFAULT, *packages))
    timer(data["clock"])
    ids, requests = set(), set()
    for row in data["entries"]:
        require(isinstance(row, dict) and set(row) - {"request"} == set(COLUMNS))
        ident = row["id"]
        require(type(ident) is int and 0 < ident < 2**53 and ident not in ids)
        ids.add(ident)
        require(type(row["manual_override"]) is int and 0 <= row["manual_override"] <= db.MANUAL_ALL)
        for k, v in row.items():
            if k not in ("id", "manual_override"):
                require(v is None or isinstance(v, str))
        require(isinstance(row["raw_text"], str) and row["source_type"] in ("text", "file", "voice", "link"))
        require(row["status"] in ("active", "done", "archived", "inbox", "needs_info"))
        require(row["quadrant"] in (None, "Q1", "Q2", "Q3", "Q4"))
        if row["due_at"]:
            from app.calendar_view import local_moment
            try:
                local_moment(row["due_at"])
            except (OSError, OverflowError) as exc:
                raise ValueError("日期越界") from exc
        for k in ("created_at", "updated_at"):
            datetime.fromisoformat(row[k])
        if "request" in row:
            key = row["request"]
            require(key and len(key) <= 128 and key not in requests)
            requests.add(key)
    return data


def pack(data):
    body = dict(format=FORMAT, version=version.VERSION, data=data)
    raw = encode(dict(body, sha256=digest(encode(body))))
    require(len(raw) <= LIMIT)
    return raw


def unpack(raw):
    require(0 < len(raw) <= LIMIT)
    if raw.startswith(b"SQLite format 3\0"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            path.write_bytes(raw)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.execute("PRAGMA query_only=ON")
                budget = iter(range(20000))
                conn.set_progress_handler(lambda: next(budget, None) is None, 1000)
                require(not conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('view','trigger') "
                                         "OR upper(sql) LIKE '%VIRTUAL TABLE%'").fetchone())
                require(conn.execute("PRAGMA integrity_check(1)").fetchone()[0] == "ok")
                data = read(conn, legacy=True)
                pack(data)
                return data
    body = json.loads(raw.decode("utf8"))
    require(isinstance(body, dict) and body.get("format") == FORMAT)
    checksum = body.pop("sha256", None)
    require(set(body) == {"format", "version", "data"} and checksum == digest(encode(body)))
    return validate(body["data"])


def plan(local, source, replace):
    existing = local["entries"]
    def identity(row):
        return tuple(row[k] for k in ("created_at", "raw_text", "source_type", "source_ref"))

    def content(row):
        return tuple(row[k] for k in COLUMNS if k != "id")

    # Two submissions may have identical content and timestamps (second precision).
    # Match stable request IDs first. Legacy rows without IDs match one for one.
    known = Counter(content(r) for r in existing if "request" not in r)
    origins = Counter(identity(r) for r in existing if "request" not in r)
    keys = {r["request"]: r for r in existing if "request" in r}
    add_ids = set()
    unmatched = []
    duplicates = conflicts = 0
    for row in source["entries"]:
        if "request" in row:
            previous = keys.get(row["request"])
            if previous is None:
                add_ids.add(row["id"])
            elif content(previous) == content(row):
                duplicates += 1
            else:
                conflicts += 1
        elif known[content(row)]:
            duplicates += 1
            known[content(row)] -= 1
            origins[identity(row)] -= 1
        else:
            unmatched.append(row)
    for row in unmatched:
        if origins[identity(row)]:
            origins[identity(row)] -= 1
            conflicts += 1
        else:
            add_ids.add(row["id"])
    changes = {}
    for key in ("skin", "clock"):
        if local[key] != source[key] and local[key] and source[key]:
            conflicts += 1
        if replace or (local[key] is None and source[key] is not None):
            changes[key] = source[key]
    rows = source["entries"]
    pending = [r for r in rows if r["id"] in add_ids]
    summary = dict(total=len(rows), current=len(existing), added=len(pending),
                   duplicates=duplicates, conflicts=conflicts,
                   history=sum(r["status"] in ("done", "archived") for r in rows),
                   calendar=sum(bool(r["due_at"]) for r in rows),
                   attachments=sum(bool(r["attachment"]) for r in rows),
                   skin=source["skin"], packages=len(source["installed"]), clock=bool(source["clock"]))
    return summary, rows if replace else pending, changes


def apply(conn, rows, changes, replace):
    if replace:
        for table in ("feed_request", "entry", "pet_settings", "pet_clock"):
            conn.execute("DELETE FROM " + table)
    fields = COLUMNS if replace else COLUMNS[1:]
    sql = "INSERT INTO entry (" + ",".join(fields) + ") VALUES (" + ",".join(["?"] * len(fields)) + ")"
    for row in rows:
        ident = conn.execute(sql, [row[k] for k in fields]).lastrowid
        if "request" in row:
            conn.execute("INSERT INTO feed_request VALUES (?,?)", (row["request"], ident))
    if changes.get("skin"):
        conn.execute("INSERT INTO pet_settings VALUES (1,?)", (changes["skin"],))
    if changes.get("clock"):
        conn.execute("INSERT INTO pet_clock VALUES (1,?)", (json.dumps(changes["clock"]),))
