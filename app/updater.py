"""Portable update policy and staging. Never accept a URL or path from the UI."""
import hashlib
import os
import re
import shutil
import stat
import struct
import sys
import threading
import time
import zipfile
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

import httpx

from app import version

OFFICIAL = "water-lrx/desktop-pet"
LIMIT = 512 * 1024**2


def candidate(info):
    if info.get("repo") != OFFICIAL or info.get("status") != "available":
        return
    tag = info["tag"]
    if not re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag) or version._version(tag) <= version._version(version.VERSION):
        return
    name = f"DesktopPet-{tag[1:]}-windows-x64.zip"
    url = f"https://github.com/{OFFICIAL}/releases/download/{tag}/{name}"
    matches = [a for a in info["assets"] if a["name"] == name]
    if len(matches) != 1:
        return
    asset = matches[0]
    if (asset["url"] == url and type(asset["size"]) is int and 0 < asset["size"] <= LIMIT
            and re.fullmatch("sha256:[a-f0-9]{64}", str(asset.get("digest")))):
        return asset


def download(asset, output, progress):
    url = asset["url"]
    deadline = time.monotonic() + 300
    with httpx.Client(trust_env=False, timeout=15) as client:
        for _ in range(4):
            with client.stream("GET", url, headers={"User-Agent": version.USER_AGENT}) as response:
                if response.is_redirect:
                    url = response.headers.get("location", "")
                    parsed = urlsplit(url)
                    if parsed.scheme != "https" or parsed.netloc not in {
                        "release-assets.githubusercontent.com", "objects.githubusercontent.com"
                    }:
                        raise ValueError("下载来源不可信")
                    continue
                response.raise_for_status()
                digest = hashlib.sha256()
                with output.open("xb") as target:
                    for block in response.iter_raw(128 * 1024):
                        if time.monotonic() > deadline or target.tell() + len(block) > asset["size"]:
                            raise ValueError("下载超时或大小异常")
                        target.write(block)
                        digest.update(block)
                        progress(target.tell() * 100 // asset["size"])
                    if target.tell() != asset["size"] or "sha256:" + digest.hexdigest() != asset["digest"]:
                        raise ValueError("下载包 SHA-256 校验失败")
                return
    raise ValueError("下载重定向异常")


def unpack(archive, stage, release):
    prefix = f"DesktopPet-{release}-windows-x64/"
    stage.mkdir()
    with zipfile.ZipFile(archive) as z:
        if len(z.filelist) > 20000 or sum(i.file_size for i in z.filelist) > LIMIT * 2:
            raise ValueError("更新包过大")
        if shutil.disk_usage(stage).free < sum(i.file_size for i in z.filelist) + 32 * 1024**2:
            raise ValueError("解压空间不足")
        for item in z.filelist:
            name = item.orig_filename
            parts = name.rstrip("/").split("/")
            if (not name.startswith(prefix) or "\\" in name or "\0" in name
                    or any(p in ("", ".", "..") or p.endswith((" ", ".")) or ":" in p
                           or PureWindowsPath(p).is_reserved() for p in parts)
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("压缩包路径异常")
            if item.is_dir() or parts[1] != "runtime":
                continue
            target = stage.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as src, target.open("xb") as dest:
                shutil.copyfileobj(src, dest)
    runtime = stage / "runtime"
    if not (runtime / "_internal/static/index.html").is_file():
        raise ValueError("缺少程序文件")
    if (runtime / "version.txt").read_text("ascii") != release:
        raise ValueError("版本不符")
    with (runtime / "DesktopPetApp.exe").open("rb") as exe:
        exe.seek(60)
        exe.seek(struct.unpack("<I", exe.read(4))[0])
        if exe.read(6) != b"PE\0\0\x64\x86":
            raise ValueError("不是 Windows x64 程序")


class Updates:
    def __init__(self, url):
        self.url = url
        self.state = Path(sys.executable).parent.parent / ".pet-update"
        self.token = os.environ.pop("PET_SESSION", "")
        self.lock = threading.Lock()
        self.asset = None
        self.status = {}
        self.restart = False

    def supported(self):
        return (sys.platform == "win32" and getattr(sys, "frozen", False)
                and re.fullmatch("[a-f0-9]{48}", self.token) and not os.getenv("PET_DB_PATH")
                and self.state.is_dir())

    def ready(self):
        if (self.state / "runtime").exists():
            temp = self.state / (self.token + ".tmp")
            temp.write_text(version.VERSION, "ascii")
            temp.replace(self.state / (self.token + ".ready"))

    def check(self, auto):
        if not self.lock.acquire(False):
            return {"status": "busy"}
        try:
            failed = self.state / "failed"
            if auto and failed.exists():
                failed.unlink()
                return {"status": "rollback", "message": "更新未完成，已恢复原版本和数据。请检查文件占用、权限和磁盘空间后重试。"}
            info = version.check_update()
            self.asset = candidate(info)
            if self.asset:
                self.release = info["tag"][1:]
                marker = self.state / ("shown-" + self.release)
                if auto and marker.exists():
                    return {"status": "seen"}
                marker.touch()
                info["bytes"] = self.asset["size"]
            return info
        finally:
            self.lock.release()

    def begin(self, window):
        if not self.lock.acquire(False):
            return False
        if not self.asset or self.restart:
            self.lock.release()
            return False
        self.status = {"percent": 0}
        threading.Thread(target=self.run, args=(window,), daemon=True).start()
        return True

    def run(self, window):
        archive = self.state / "package.zip"
        stage = self.state / "stage"
        try:
            if stage.exists():
                shutil.rmtree(stage)
            archive.unlink(missing_ok=True)
            data = self.state.parent / "_internal"
            size = sum(p.stat().st_size for p in data.rglob("*") if p.is_file())
            if shutil.disk_usage(self.state).free < size + self.asset["size"] + 128 * 1024**2:
                raise ValueError("磁盘空间不足")
            download(self.asset, archive, lambda percent: self.status.update(percent=percent))
            unpack(archive, stage, self.release)
            archive.unlink()
            (self.state / self.token).write_text(self.release, "ascii")
            self.restart = True
            window.destroy()
        except Exception as exc:
            self.restart = False
            self.status = {"error": str(exc) if type(exc) is ValueError else "更新失败，请检查网络、磁盘空间和目录权限"}
        finally:
            self.lock.release()
