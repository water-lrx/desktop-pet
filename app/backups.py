"""Local backup policy, retention ledger and loopback-only data controls."""
import json
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import threading
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app import db, skins, transfer as t

NAME = re.compile(r"(auto|manual|protect|export)-[0-9]{8}-[0-9]{6}-[a-f0-9]{16}\.petdata")
LOCK = threading.RLock()
DEFAULTS = dict(enabled=True, time="21:00", keep=30, last="", error="", directory="", owned={})


def local(request: Request):
    if (request.url.hostname not in ("127.0.0.1", "localhost", "::1", "testserver")
            or request.client.host not in ("127.0.0.1", "::1", "testclient")
            or request.headers.get("x-pet-data") != "1"):
        raise HTTPException(403, "仅允许本机应用操作")


router = APIRouter(prefix="/api/data", dependencies=[Depends(local)])


@contextmanager
def transaction():
    with LOCK, db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT config FROM backup_policy WHERE id=1").fetchone()
        cfg = {**DEFAULTS, "owned": {}, **(json.loads(row[0]) if row else {})}
        yield conn, cfg
        if not row or json.loads(row[0]) != cfg:
            conn.execute("INSERT OR REPLACE INTO backup_policy VALUES (1,?)", (json.dumps(cfg),))


def folder(cfg):
    base = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local/share") / "DesktopPet"
    if os.getenv("PET_DB_PATH"):
        base = db.db_path().resolve().parent
    path = Path(cfg["directory"] or base / "Backups")
    root = db.BASE_DIR.parent if getattr(sys, "frozen", False) else db.BASE_DIR
    if os.name == "nt" and len(path.drive) == 2:
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise ValueError("请选择本地磁盘")
    if (not path.is_absolute() or str(path).startswith("\\\\") or path.is_relative_to(root)
            or any(p.is_symlink() or (p.exists() and getattr(p.lstat(), "st_file_attributes", 0) & 1024)
                   for p in (path, *path.parents))):
        raise ValueError("请选择安装目录外的本地文件夹，不能使用链接")
    path.mkdir(parents=True, exist_ok=True)
    return path


def directory(selected=None):
    with transaction() as (_, cfg):
        if selected:
            cfg["directory"] = str(selected)
        path = folder(cfg)
        with tempfile.TemporaryFile(dir=path):
            pass
        return str(path)


def load_file(path):
    if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 1024 or not path.is_file() or path.stat().st_size > t.LIMIT:
        raise ValueError("备份不存在或过大")
    with path.open("rb") as stream:
        return stream.read(t.LIMIT + 1)


def save(cfg, data, kind, now):
    raw = t.pack(data)
    dest = folder(cfg)
    name = f"{kind}-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(8)}.petdata"
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        stage = Path(temp) / "snapshot"
        with stage.open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        if load_file(stage) != raw:
            raise OSError("备份写入校验失败")
        os.replace(stage, dest / name)
    return name, t.digest(raw)


def prune(cfg):
    dest = folder(cfg)
    ledger = cfg["owned"].setdefault(str(dest), {})
    for name in sorted(ledger, reverse=True)[cfg["keep"]:]:
        path = dest / name
        if NAME.fullmatch(name) and name.startswith("auto-") and path.exists():
            if not path.is_symlink() and not getattr(path.lstat(), "st_file_attributes", 0) & 1024 and path.is_file() and path.stat().st_size <= t.LIMIT:
                if t.digest(load_file(path)) == ledger[name]:
                    path.unlink()
        del ledger[name]


def schedule(cfg, now):
    hour, minute = map(int, cfg["time"].split(":"))
    today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return today if today <= now else today - timedelta(days=1)


def tick(now):
    with transaction() as (conn, cfg):
        if not cfg["enabled"]:
            return
        due = schedule(cfg, now)
        if "since" not in cfg:
            cfg["since"] = now.date().isoformat()
        if due.isoformat() <= max(cfg["since"], cfg["last"]):
            return
        try:
            name, checksum = save(cfg, t.read(conn), "auto", now)
            cfg["last"] = now.isoformat(timespec="seconds")
            cfg["owned"].setdefault(str(folder(cfg)), {})[name] = checksum
            prune(cfg)
            cfg["error"] = ""
        except Exception as exc:
            cfg["error"] = "自动备份或清理失败，请检查目录和空间。 " + str(exc)


def run(stop):
    while not stop.is_set():
        try:
            tick(datetime.now())
        except Exception:
            import logging
            logging.exception("无法运行定时备份")
        stop.wait(60)


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    worker = threading.Thread(target=run, args=(stop,), name="pet-backup", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        await run_in_threadpool(worker.join)


def status(cfg):
    now = datetime.now()
    due = schedule(cfg, now)
    if due.isoformat() <= max(cfg.get("since", now.date().isoformat()), cfg["last"]):
        due += timedelta(days=1)
    result = {k: cfg[k] for k in DEFAULTS if k != "owned"}
    result["next"] = max(now, due).isoformat(timespec="minutes") if cfg["enabled"] else ""
    result["files"] = []
    try:
        dest = folder(cfg)
        result["directory"] = str(dest)
        result["files"] = sorted((p.name for p in dest.iterdir() if NAME.fullmatch(p.name)
                                  and not p.is_symlink() and p.is_file()), key=lambda n: n.split("-", 1)[1], reverse=True)
    except (OSError, ValueError) as exc:
        result["error"] = "备份目录不可用 " + str(exc)
    return result


def process(action, raw, name, token):
    with transaction() as (conn, cfg):
        if action == "status":
            return status(cfg)
        if action == "clock":
            row = conn.execute("SELECT state FROM pet_clock WHERE id=1").fetchone()
            if raw:
                value = t.timer(json.loads(raw))
                t.require(value is not None)
                conn.execute("INSERT OR REPLACE INTO pet_clock VALUES (1,?)", (json.dumps(value),))
                return {}
            return {"clock": json.loads(row[0]) if row else None}
        if action == "settings":
            obj = json.loads(raw)
            t.require(isinstance(obj, dict) and set(obj) == {"enabled", "time", "keep"}
                      and type(obj["enabled"]) is bool and type(obj["keep"]) is int and 1 <= obj["keep"] <= 365
                      and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", obj["time"]))
            if obj["enabled"] != cfg["enabled"] or obj["time"] != cfg["time"]:
                cfg.update(since=datetime.now().isoformat(), error="")
            cfg.update(obj)
            return status(cfg)
        local_data = t.read(conn)
        if action in ("manual", "export"):
            filename, _ = save(cfg, local_data, action, datetime.now())
            return {"name": filename}
        t.require(action in ("preview", "apply"))
        if name:
            t.require(NAME.fullmatch(name) and not raw)
            raw = load_file(folder(cfg) / name)
        source = t.unpack(raw)
        replace = bool(name)
        summary, rows, changes = t.plan(local_data, source, replace)
        fingerprint = t.digest(t.encode([name, t.digest(raw), local_data]))
        if action == "preview":
            return dict(summary, token=fingerprint)
        if token != fingerprint:
            raise HTTPException(409, "数据已变化，请重新预览")
        protection, _ = save(cfg, local_data, "protect", datetime.now())
        t.apply(conn, rows, changes, replace)
        combined = t.read(conn)
        combined["installed"] = sorted(set(combined["installed"]) | set(source["installed"]))
        t.pack(combined)
        # Only rehydrate trusted bundled assets. Never replace an existing damaged file.
        missing = [k for k in source["installed"] if not skins.verified(k)]
        if any(skins.package(k).exists() or skins.package(k).is_symlink() for k in missing):
            raise ValueError("本地形象包损坏，请先重新下载")
        created = []
        try:
            for key in missing:
                skins.install(key, (skins.STATIC / "skins" / (key + ".zip")).read_bytes())
                created.append(key)
            conn.commit()
        except Exception:
            conn.rollback()
            for key in created:
                skins.package(key).unlink(missing_ok=True)
            raise
        return dict(summary, protection=protection)


@router.post("/{action}")
async def control(action: str, request: Request, name: str = "", token: str = ""):
    raw = bytearray()
    limit = t.LIMIT if action in ("preview", "apply") else 4096
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise HTTPException(413, "文件过大，最大 32 MiB")
        raw.extend(chunk)
    try:
        return await run_in_threadpool(process, action, bytes(raw), name, token)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, sqlite3.Error) as exc:
        raise HTTPException(422, "数据不兼容、超限或校验失败，未修改记录") from exc
    except OSError as exc:
        raise HTTPException(500, "文件操作失败，请检查备份目录权限和磁盘空间") from exc
