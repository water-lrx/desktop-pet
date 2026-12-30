"""Desktop (pywebview) launcher for the pet application."""
from __future__ import annotations

import argparse
import ctypes
import os
import socket
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

import uvicorn


class DesktopInstanceLock:
    """Windows mutex used only by desktop mode, leaving the normal web server alone."""

    _name = "Local\\DesktopPet.desktop"

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        from ctypes import wintypes as wt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = (wt.LPVOID, wt.BOOL, wt.LPCWSTR)
        kernel.CreateEventW.argtypes = (wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR)
        kernel.CreateMutexW.restype = kernel.CreateEventW.restype = wt.HANDLE
        kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = (wt.HANDLE,)
        kernel.WaitForSingleObject.argtypes = (wt.HANDLE, wt.DWORD)
        self.kernel = kernel
        name = os.getenv("PET_DESKTOP_INSTANCE") or self._name
        # Create the auto-reset event first so even a launch during startup is queued.
        self.event = kernel.CreateEventW(None, False, False, name + ".show")
        if not self.event:
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = kernel.CreateMutexW(None, False, name)
        if not self.handle:
            error = ctypes.get_last_error()
            kernel.CloseHandle(self.event)
            raise ctypes.WinError(error)
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel.SetEvent(self.event)
            self.release()
            return False
        return True

    def listen(self, restore, stop):
        if os.name == "nt":
            while not stop.is_set():
                if self.kernel.WaitForSingleObject(self.event, 250) == 0:
                    restore()

    def release(self):
        if os.name == "nt":
            self.kernel.CloseHandle(self.handle)
            self.kernel.CloseHandle(self.event)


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


PET_SIZE = (106, 128)
PET_DIR = Path(__file__).resolve().parent.parent / "static/pet"


def _pet_region(width, height):
    """Clip the native hit area to the combined silhouettes of all three poses."""
    from PIL import Image, ImageChops
    from System.Drawing import Rectangle, Region

    mask = Image.new("L", (width, height))
    for pose in ("idle", "question", "remind"):
        with Image.open(PET_DIR / (pose + ".png")) as image:
            w = round(image.width * height / image.height)
            layer = Image.new("L", mask.size)
            layer.paste(image.getchannel("A").resize((w, height)), ((width - w) // 2, 0))
            mask = ImageChops.lighter(mask, layer)
    region = Region()
    region.MakeEmpty()
    for y in range(height):
        span = mask.crop((0, y, width, y + 1)).getbbox()
        if span:
            region.Union(Rectangle(span[0], y, span[2] - span[0], 1))
    return region


class DesktopApi:
    """Small bridge used by desktop.js, kept independent for easy mocking."""
    def __init__(self, window, *, winforms=False):
        self._winforms = winforms
        # pywebview recursively inspects public attributes, including native WinForms objects.
        self._window = window
        self._anchor = None
        self._size = PET_SIZE

    def _restore(self):
        if self._winforms:
            self._layout(self._size, show=True)
        else:
            self._window.show()

    def _layout(self, size, show=False):
        from System import Action
        from System.Windows.Forms import Screen, FormWindowState
        form = self._window.native

        def apply():
            if show:
                form.WindowState = FormWindowState.Normal
            if self._size == PET_SIZE or self._anchor is None:
                self._anchor = form.Location
            area = Screen.FromPoint(self._anchor).WorkingArea
            scale = ctypes.windll.user32.GetDpiForWindow(form.Handle.ToInt32()) / 96 or 1
            width = min(round(size[0] * scale), area.Width)
            height = min(round(size[1] * scale), area.Height)
            x = max(area.Left, min(self._anchor.X, area.Right - width))
            y = max(area.Top, min(self._anchor.Y, area.Bottom - height))
            form.SetBounds(x, y, width, height)
            try:
                form.Region = _pet_region(width, height) if size == PET_SIZE else None
            except (ImportError, OSError):
                # A missing optional tray/image backend must not disable recovery.
                form.Region = None
            self._size = size
            if show:
                form.Show()
                form.TopMost = True
                form.BringToFront()
                form.Activate()
                ctypes.windll.user32.SetForegroundWindow(form.Handle.ToInt32())

        form.Invoke(Action(apply))

    def hide(self):
        self._window.hide()

    def exit(self):
        self._window.destroy()

    def resize(self, width: int, height: int):
        if self._winforms:
            self._layout((int(width), int(height)))
            return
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

    def notify(self, message: str):
        _beep()


def run_desktop(port: int = 0, host: str = "127.0.0.1", debug: bool = False) -> None:
    """Start the API in-process and block in the native window event loop."""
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
    api = DesktopApi(None, winforms=os.name == "nt")
    window = webview.create_window(
        "桌面宠物", server.url + "/index.html?desktop=1", width=PET_SIZE[0], height=PET_SIZE[1], min_size=(1, 1),
        frameless=True, easy_drag=False, transparent=True, on_top=True, resizable=False, js_api=api,
    )
    api._window = window

    listener = threading.Thread(
        target=instance_lock.listen, args=(api._restore, reminder_stop), name="pet-restore", daemon=True,
    )

    def ready():
        api.resize(*PET_SIZE)
        if not listener.is_alive():
            listener.start()

    window.events.loaded += ready

    tray = None
    try:
        import pystray
        from PIL import Image
        image = Image.open(PET_DIR / "idle.png")
        tray = pystray.Icon("desktop-pet", image, "桌面宠物", pystray.Menu(
            pystray.MenuItem("显示窗口", lambda icon, item: api._restore(), default=True),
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
        if listener.is_alive():
            listener.join(timeout=1)
        instance_lock.release()
        _beep()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="桌面宠物")
    parser.add_argument("--desktop", action="store_true", help="打开桌面悬浮窗")
    parser.add_argument("--port", type=int, default=None, help="桌面模式本地端口，默认自动选择")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--debug", action="store_true")
    return parser
