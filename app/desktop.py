"""Desktop (pywebview) launcher for the pet application."""
from __future__ import annotations

import argparse
import ctypes
import os
import socket
import threading
import time
import urllib.request
from typing import Optional

import uvicorn


class DesktopInstanceLock:
    """Windows mutex used only by desktop mode, leaving the normal web server alone."""

    _name = "Local\\DesktopPet.desktop"

    def __init__(self) -> None:
        self._handle = None

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            return False
        self._handle = handle
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            self.release()
            return False
        return True

    def release(self) -> None:
        if self._handle:
            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(self._handle)
            self._handle = None


def find_free_port(host: str = "127.0.0.1") -> int:
    """Return an ephemeral local port, without touching the user's web port."""
    # Port 8000 belongs to the user's foreground web server.
    for _ in range(5):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, 0))
            port = int(sock.getsockname()[1])
        if port != 8000:
            return port
    raise RuntimeError("无法选择桌面模式端口")


class DesktopServer:
    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self.port = port or find_free_port(host)
        self.config = uvicorn.Config("app.main:app", host=host, port=self.port, log_level="warning")
        self.server = uvicorn.Server(self.config)
        self.thread: Optional[threading.Thread] = None

    def start(self) -> "DesktopServer":
        self.thread = threading.Thread(target=self.server.run, name="pet-web", daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(self.url + "/api/health", timeout=.3) as response:
                    if response.status == 200:
                        return self
            except Exception:
                time.sleep(.05)
        raise RuntimeError("桌面模式后端启动超时")

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self) -> None:
        self.server.should_exit = True
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=5)


def _beep() -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


def _reminder_loop(base_url: str, stop: threading.Event) -> None:
    """Sound a Windows alert when today's due list first becomes non-empty."""
    seen = False
    while not stop.wait(30):
        try:
            with urllib.request.urlopen(base_url + "/api/calendar", timeout=2) as response:
                import json
                data = json.loads(response.read().decode("utf-8"))
            count = int(data.get("overview", {}).get("today", {}).get("count", 0))
            if count and not seen:
                _beep()
            seen = bool(count)
        except Exception:
            continue


class DesktopApi:
    """Small bridge used by desktop.js, kept independent for easy mocking."""
    def __init__(self, window):
        # pywebview recursively inspects public attributes, including native WinForms objects.
        self._window = window

    def hide(self):
        self._window.hide()

    def exit(self):
        self._window.destroy()

    def resize(self, width: int, height: int):
        """Resize in place. Some WebView2 builds recenter on resize, so restore x/y."""
        try:
            x, y = self._window.x, self._window.y
            self._window.resize(int(width), int(height))
            self._window.move(x, y)
        except Exception:
            # Browser layout still changes if a backend does not expose native sizing.
            try:
                self._window.resize(int(width), int(height))
            except Exception:
                pass

    def open_full(self):
        self.resize(1180, 820)
        self._window.load_url(self.full_url)

    def notify(self, message: str):
        _beep()


def run_desktop(port: int = 0, host: str = "127.0.0.1", debug: bool = False) -> None:
    """Start the API in-process and block in the native window event loop."""
    # Keep the handle alive for the process lifetime. Windows closes it on exit.
    instance_lock = DesktopInstanceLock()
    if not instance_lock.acquire():
        return
    try:
        import webview
    except ImportError as exc:
        raise RuntimeError("桌面模式需要 pywebview，请先 pip install -r requirements.txt") from exc

    from app import envfile
    envfile.load()
    server = DesktopServer(host, port).start()
    reminder_stop = threading.Event()
    threading.Thread(target=_reminder_loop, args=(server.url, reminder_stop),
                     name="pet-reminders", daemon=True).start()
    api = DesktopApi(None)
    api.full_url = server.url + "/"
    window = webview.create_window(
        "桌面宠物", server.url + "/index.html?desktop=1", width=300, height=360,
        frameless=True, easy_drag=False, transparent=True, on_top=True, resizable=True, js_api=api,
    )
    api._window = window
    tray = None
    try:
        import pystray
        from PIL import Image
        image = Image.open(__import__("pathlib").Path(__file__).parent.parent / "static/pet/idle.png")
        tray = pystray.Icon("desktop-pet", image, "桌面宠物", pystray.Menu(
            pystray.MenuItem("显示窗口", lambda icon, item: window.show()),
            pystray.MenuItem("退出", lambda icon, item: window.destroy()),
        ))
        threading.Thread(target=tray.run, name="pet-tray", daemon=True).start()
    except Exception:
        tray = None
    try:
        webview.start(debug=debug)
    finally:
        reminder_stop.set()
        if tray:
            tray.stop()
        server.stop()
        _beep()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="桌面宠物")
    parser.add_argument("--desktop", action="store_true", help="打开桌面悬浮窗")
    parser.add_argument("--port", type=int, default=None, help="桌面模式本地端口，默认自动选择")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--debug", action="store_true")
    return parser
