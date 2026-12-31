"""SQLite 存储。每次请求开一个连接，连接时保证表存在。"""
from __future__ import annotations

import os
import sys
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

BASE_DIR = (Path(sys.executable).parent.parent / "_internal" if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent)

# Legacy 1 means the quadrant was set manually. Keep the API boolean,
# but store independent overrides, including an explicitly cleared time.
MANUAL_QUADRANT = 1
MANUAL_TITLE = 2
MANUAL_DUE = 4
MANUAL_ALL = MANUAL_QUADRANT | MANUAL_TITLE | MANUAL_DUE

FIELDS = [
    "raw_text", "source_type", "source_ref", "attachment", "kind", "title",
    "importance", "urgency", "quadrant", "reason", "next_action", "due_at",
    "status", "question", "answer", "engine", "manual_override",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS backup_policy (
    id INTEGER PRIMARY KEY CHECK(id=1),
    config TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pet_clock (
    id INTEGER PRIMARY KEY CHECK(id=1),
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pet_settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    skin TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_text TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'text',
    source_ref TEXT,
    attachment TEXT,
    kind TEXT,
    title TEXT,
    importance TEXT,
    urgency TEXT,
    quadrant TEXT,
    reason TEXT,
    next_action TEXT,
    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'inbox',
    question TEXT,
    answer TEXT,
    engine TEXT,
    manual_override INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entry_status ON entry(status);
CREATE INDEX IF NOT EXISTS idx_entry_quadrant ON entry(quadrant);
CREATE TABLE IF NOT EXISTS feed_request (
    request_id TEXT PRIMARY KEY,
    entry_id INTEGER NOT NULL UNIQUE
);
"""


def db_path() -> Path:
    override = os.getenv("PET_DB_PATH")
    path = Path(override) if override else BASE_DIR / "data" / "pet.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path()))
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(row: sqlite3.Row) -> Dict[str, Any]:
    item = dict(row)
    item["manual_title"] = bool(item["manual_override"] & MANUAL_TITLE)
    item["manual_override"] = bool(item["manual_override"])
    return item


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


def _lookup_request(conn: sqlite3.Connection, request_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT entry.* FROM entry JOIN feed_request ON entry.id = feed_request.entry_id "
        "WHERE request_id = ?", (request_id,),
    ).fetchone()
    return _row(row) if row else None


def find_request(request_id: str) -> Optional[Dict[str, Any]]:
    with connect() as conn:
        return _lookup_request(conn, request_id)


def create(data: Dict[str, Any], request_id: Optional[str] = None) -> Dict[str, Any]:
    values = {key: data.get(key) for key in FIELDS}
    values["manual_override"] = 1 if data.get("manual_override") else 0
    stamp = _now()
    columns = FIELDS + ["created_at", "updated_at"]
    values["created_at"] = stamp
    values["updated_at"] = stamp
    placeholders = ", ".join("?" for _ in columns)
    with connect() as conn:
        if request_id:
            # Another submission may have finished while classification was running.
            conn.execute("BEGIN IMMEDIATE")
            previous = _lookup_request(conn, request_id)
            if previous:
                return previous
        cur = conn.execute(
            "INSERT INTO entry (%s) VALUES (%s)" % (", ".join(columns), placeholders),
            [values[c] for c in columns],
        )
        if request_id:
            conn.execute("INSERT INTO feed_request VALUES (?, ?)", (request_id, cur.lastrowid))
        row = conn.execute("SELECT * FROM entry WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row(row)


def get(entry_id: int, *, include_flags=False) -> Optional[Dict[str, Any]]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM entry WHERE id = ?", (entry_id,)).fetchone()
    if row and include_flags:
        return dict(row)
    return _row(row) if row else None


def list_entries(status: Optional[str] = None, quadrant: Optional[str] = None) -> List[Dict[str, Any]]:
    clauses, params = [], []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if quadrant:
        clauses.append("quadrant = ?")
        params.append(quadrant)
    sql = "SELECT * FROM entry"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row(r) for r in rows]


def list_with_due() -> List[Dict[str, Any]]:
    """有 due_at 的条目，日历用。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM entry WHERE due_at IS NOT NULL AND due_at != '' ORDER BY id DESC"
        ).fetchall()
    return [_row(r) for r in rows]


def update(entry_id: int, changes: Dict[str, Any], *, expected_status=None, expected_updated_at=None) -> Optional[Dict[str, Any]]:
    if not changes:
        return get(entry_id)
    fields = {k: v for k, v in changes.items() if k in FIELDS}
    with connect() as conn:
        # Check and write under one lock. Windows clocks can repeat a tick.
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT status, updated_at FROM entry WHERE id = ?", (entry_id,)).fetchone()
        if not current or (expected_status is not None and tuple(current) != (expected_status, expected_updated_at)):
            return None
        stamp = _now()
        if stamp <= current["updated_at"]:
            previous = datetime.fromisoformat(current["updated_at"])
            if previous < datetime.max.replace(tzinfo=previous.tzinfo):
                stamp = (previous + timedelta(microseconds=1)).isoformat(timespec="microseconds")
        fields["updated_at"] = stamp
        assignments = ", ".join("%s = ?" % key for key in fields)
        conn.execute(
            "UPDATE entry SET %s WHERE id = ?" % assignments,
            list(fields.values()) + [entry_id],
        )
        row = conn.execute("SELECT * FROM entry WHERE id = ?", (entry_id,)).fetchone()
    return _row(row) if row else None


def delete(entry_id: int, *, expected_status=None, expected_updated_at=None) -> Optional[bool]:
    """Return None for a stale confirmation, False for a missing entry."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT status, updated_at FROM entry WHERE id = ?", (entry_id,)).fetchone()
        if not current:
            return False
        if expected_status is not None and tuple(current) != (expected_status, expected_updated_at):
            return None
        conn.execute("DELETE FROM feed_request WHERE entry_id = ?", (entry_id,))
        cur = conn.execute("DELETE FROM entry WHERE id = ?", (entry_id,))
    return cur.rowcount > 0


def board() -> Dict[str, Any]:
    entries = list_entries()
    quadrants: Dict[str, List[Dict[str, Any]]] = {"Q1": [], "Q2": [], "Q3": [], "Q4": []}
    questions: List[Dict[str, Any]] = []
    for item in entries:
        if item["status"] == "needs_info":
            questions.append(item)
        elif item["status"] in ("active", "inbox") and item["quadrant"] in quadrants:
            quadrants[item["quadrant"]].append(item)
    return {
        "quadrants": quadrants,
        "counts": {key: len(value) for key, value in quadrants.items()},
        "questions": questions,
        "total": len(entries),
    }
