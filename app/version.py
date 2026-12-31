"""Application version and update helpers."""
from __future__ import annotations

import os
import re
import urllib.error
import urllib.request
import json
from typing import Any, Dict

VERSION = "0.1.1"
USER_AGENT = "desktop-pet/%s" % VERSION


def _version(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", (value or "").lstrip("vV"))
    return tuple(int(n) for n in numbers) or (0,)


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
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            message = "仓库没有可用 Release，或仓库地址不存在"
        elif exc.code == 403:
            message = "GitHub 请求受限，请稍后重试"
        else:
            message = "GitHub 请求失败（HTTP %s）" % exc.code
        return {**result, "status": "error", "message": message}
    except (urllib.error.URLError, TimeoutError, ValueError):
        return {**result, "status": "error", "message": "无法连接 GitHub，请检查网络后重试"}
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        return {**result, "status": "error", "message": "Release 缺少版本号"}
    latest = tag if tag[:1].lower() == "v" else "v" + tag
    status = "latest" if _version(tag) <= _version(VERSION) else "available"
    # Keep the browser URL for release notes and expose direct asset URLs so a
    # desktop client can offer a one-click download without scraping GitHub.
    assets = []
    for asset in payload.get("assets") or []:
        if not isinstance(asset, dict) or not asset.get("browser_download_url"):
            continue
        assets.append({
            "name": asset.get("name"),
            "url": asset.get("browser_download_url"),
            "size": asset.get("size"),
            "content_type": asset.get("content_type"),
        })
    return {**result, "status": status, "latest": latest, "name": payload.get("name") or latest,
            "body": payload.get("body") or "暂无更新说明", "url": payload.get("html_url") or f"https://github.com/{repo}/releases/latest",
            "assets": assets}
