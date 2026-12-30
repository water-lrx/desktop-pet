"""Built-in skin catalog. Only trusted, pinned archives may be installed."""
import hashlib
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from app import db

STATIC = Path(__file__).resolve().parent.parent / "static"
CATALOG = json.loads((STATIC / "skins/catalog.json").read_text("utf8"))
DEFAULT = "orange"
POSES = ("idle", "question", "remind")
router = APIRouter(prefix="/api/skins")


def package(key):
    return db.db_path().parent / "skins" / (key + ".zip")


def verified(key):
    if key == DEFAULT:
        return True
    if key not in CATALOG:
        return False
    try:
        return hashlib.sha256(package(key).read_bytes()).hexdigest() == CATALOG[key]["sha256"]
    except OSError:
        return False


def current():
    with db.connect() as conn:
        row = conn.execute("SELECT skin FROM pet_settings WHERE id=1").fetchone()
    return row[0] if row and verified(row[0]) else DEFAULT


def frames(key):
    if key == DEFAULT:
        return {pose: (STATIC / "pet" / (pose + ".png")).read_bytes() for pose in POSES}
    with zipfile.ZipFile(package(key)) as archive:
        return {pose: archive.read(pose + ".png") for pose in POSES}


@router.get("")
def catalog():
    selected = current()
    return {"current": selected, "items": [
        {"id": key, "name": item["name"], "installed": verified(key),
         "preview": "/pet/idle.png" if key == DEFAULT else f"/skins/{key}.png"}
        for key, item in {DEFAULT: {"name": "小橘"}, **CATALOG}.items()
    ]}


@router.get("/{key}/{pose}.png")
def frame(key: str, pose: str):
    if pose not in POSES or not verified(key):
        raise HTTPException(404, "形象不可用")
    return Response(frames(key)[pose], media_type="image/png")


async def fetch_package(request, key):
    # Never use the incoming Host header or an arbitrary client-provided URL.
    host, port = request.scope["server"]
    address = f"[{host}]" if ":" in host else host
    if host in ("0.0.0.0", "::"):
        address = "[::1]" if host == "::" else "127.0.0.1"
    async with httpx.AsyncClient(trust_env=False, timeout=8) as client:
        response = await client.get(f"http://{address}:{port}/skins/{key}.zip")
        response.raise_for_status()
        return response.content


def install(key, data):
    if hashlib.sha256(data).hexdigest() != CATALOG[key]["sha256"]:
        raise HTTPException(502, "形象包校验失败")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if set(archive.namelist()) != {pose + ".png" for pose in POSES} or archive.testzip():
            raise HTTPException(502, "形象包不完整")
    target = package(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staging = Path(temp) / target.name
        staging.write_bytes(data)
        os.replace(staging, target)


def select(key):
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO pet_settings(id, skin) VALUES (1, ?)", (key,))
    return catalog()


@router.post("/{key}/download")
async def download(key: str, request: Request):
    if key not in CATALOG:
        raise HTTPException(404, "没有这个形象包")
    try:
        if not verified(key):
            install(key, await fetch_package(request, key))
    except httpx.HTTPError as exc:
        raise HTTPException(502, "形象包下载失败") from exc
    except OSError as exc:
        raise HTTPException(500, "无法保存形象包，请检查磁盘空间和目录权限") from exc
    return select(key)


@router.post("/{key}/use")
def use(key: str):
    if not verified(key):
        raise HTTPException(409, "形象未下载或已损坏，请重新下载")
    return select(key)
