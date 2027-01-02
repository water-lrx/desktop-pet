"""Stable portable entry point. No install commands or paths from the CLI."""
import ctypes
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(sys.executable).parent
STATE = ROOT / ".pet-update"


def retry(operation):
    for attempt in range(21):
        try:
            return operation()
        except OSError:
            if attempt == 20:
                raise
            time.sleep(.25)


def discard(path):
    if path.exists():
        retry(lambda: shutil.rmtree(path))


def move(source, dest):
    retry(lambda: source.rename(dest))


def recover():
    # Backups are renamed, never overwritten. Recovery can itself be interrupted.
    if (STATE / "committed").exists():
        for key in ("runtime", "_internal"):
            discard(STATE / key)
        (STATE / "committed").unlink()
    for key in ("_internal", "runtime"):
        backup = STATE / key
        if backup.exists():
            discard(ROOT / key)
            move(backup, ROOT / key)
            (STATE / "failed").touch()
    discard(STATE / "stage")
    discard(STATE / "snapshot")


def reject_link(path):
    if path.lstat().st_file_attributes & 1024:
        raise OSError("数据目录包含重解析点")


def install():
    data = ROOT / "_internal"
    snapshot = STATE / "snapshot"
    reject_link(data)
    for folder, dirs, files in os.walk(data):
        for name in dirs + files:
            reject_link(Path(folder) / name)
    # Copy only after the old process has flushed and closed SQLite.
    size = sum(p.stat().st_size for p in data.rglob("*") if p.is_file())
    if shutil.disk_usage(STATE).free < size + 32 * 1024**2:
        raise OSError("数据备份空间不足")
    shutil.copytree(data, snapshot)
    move(ROOT / "runtime", STATE / "runtime")
    move(data, STATE / "_internal")
    move(snapshot, data)
    move(STATE / "stage" / "runtime", ROOT / "runtime")


def start(token):
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1", PET_SESSION=token)
    return subprocess.Popen([str(ROOT / "runtime/DesktopPetApp.exe"), *sys.argv[1:]],
                            cwd=ROOT, env=env)


def supervise():
    recover()
    token = secrets.token_hex(24)
    child = start(token)
    code = child.wait()
    if code not in (0, 42):
        raise RuntimeError(
            "桌面窗口启动失败（退出码 %s）。请确认 ZIP 已完整解压到本地目录，"
            "并检查运行库文件是否被安全软件隔离后重试。未自动修改系统安全设置。" % code
        )
    while code == 42:
        request = STATE / token
        try:
            version = request.read_text("ascii")
            request.unlink()
            install()
            token = secrets.token_hex(24)
            ready = STATE / (token + ".ready")
            child = start(token)
            try:
                deadline = time.monotonic() + 50
                while child.poll() is None and time.monotonic() < deadline:
                    if ready.exists() and ready.read_text("ascii") == version:
                        ready.unlink()
                        (STATE / "committed").touch()
                        break
                    time.sleep(.2)
                else:
                    raise OSError("新版启动超时")
            except Exception:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=10)
                raise OSError("新版本未就绪")
        except OSError:
            recover()
            (STATE / "failed").touch()
            token = secrets.token_hex(24)
            child = start(token)
        else:
            recover()
        code = child.wait()
        if code not in (0, 42):
            raise RuntimeError(
                "新版桌面窗口启动失败（退出码 %s）。已保留原数据并回滚更新，请重新解压后重试。" % code
            )


def main():
    import msvcrt
    STATE.mkdir(exist_ok=True)
    reject_link(STATE)
    with (STATE / "lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            kernel = ctypes.windll.kernel32
            name = os.getenv("PET_DESKTOP_INSTANCE") or "Local\\DesktopPet.desktop"
            kernel.OpenEventW.restype = ctypes.c_void_p
            handle = kernel.OpenEventW(2, False, name + ".show")
            if handle:
                kernel.SetEvent(ctypes.c_void_p(handle))
            return
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        supervise()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, f"请检查目录权限、文件占用和磁盘空间后重新启动。\n{exc}", "桌面宠物", 16)
