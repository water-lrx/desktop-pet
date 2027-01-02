"""Application version and update helpers."""
from __future__ import annotations

import os
import re
from typing import Any, Dict

import httpx

VERSION = "0.1.10"
USER_AGENT = "desktop-pet/%s" % VERSION


def _version(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", (value or "").lstrip("vV"))
    return tuple(int(n) for n in numbers) or (0,)


def metadata(url):
    with httpx.Client(timeout=6, trust_env=False) as client:
        response = client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
        response.raise_for_status()
        return response.json()


def check_update() -> Dict[str, Any]:
    repo = os.getenv("UPDATE_GITHUB_REPO", "water-lrx/desktop-pet").strip()
    result = {"current": VERSION, "configured": bool(repo)}
    if not repo:
        result.update({"status": "unconfigured", "message": "尚未配置 UPDATE_GITHUB_REPO"})
        return result
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        result.update({"status": "error", "message": "UPDATE_GITHUB_REPO 格式应为 owner/repo"})
        return result
    url = "https://api.github.com/repos/%s/releases/latest" % repo
    try:
        payload = metadata(url)
    except httpx.HTTPStatusError as err:
        return {**result, "status": "error", "message": f"GitHub 请求失败（HTTP {err.response.status_code}）"}
    except (httpx.HTTPError, ValueError):
        return {**result, "status": "error", "message": "无法连接 GitHub，请检查网络后重试"}
    if not isinstance(payload, dict):
        return {**result, "status": "error", "message": "发布信息无效"}
    tag = str(payload.get("tag_name") or "").strip()
    if payload.get("draft") or payload.get("prerelease") or not re.fullmatch(r"v?[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
        return {**result, "status": "error", "message": "没有可用的稳定版本"}
    latest = tag if tag[:1].lower() == "v" else "v" + tag
    status = "latest" if _version(tag) <= _version(VERSION) else "available"
    # Keep the browser URL for release notes and expose direct asset URLs so a
    # desktop client can offer a one-click download without scraping GitHub.
    assets = []
    rows = payload.get("assets")
    for asset in rows if isinstance(rows, list) else []:
        if not isinstance(asset, dict) or not asset.get("browser_download_url"):
            continue
        assets.append({
            "name": asset.get("name"),
            "url": asset.get("browser_download_url"),
            "digest": asset.get("digest"),
            "size": asset.get("size"),
            "content_type": asset.get("content_type"),
        })
    return {**result, "status": status, "latest": latest, "name": payload.get("name") or latest,
            "body": payload.get("body") or "暂无更新说明", "url": payload.get("html_url") or f"https://github.com/{repo}/releases/latest",
            "repo": repo, "tag": tag, "assets": assets}
