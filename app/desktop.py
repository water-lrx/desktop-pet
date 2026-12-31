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

from app import skins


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
        self.config = uvicorn.Config("app.main:app", host=host, port=self.port, log_level="warning", proxy_headers=False)
        self.server = uvicorn.Server(self.config)
        self.thread: Optional[threading.Thread] = None

    def start(self) -> "DesktopServer":
        self.thread = threading.Thread(target=self.server.run, name="pet-web", daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if not self.server.started:
                time.sleep(.05)
                continue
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


def _fit_window(bounds, area, size, dpi):
    scale = (dpi or 96) / 96
    width = min(round(size[0] * scale), area.Width)
    height = min(round(size[1] * scale), area.Height)
    x = max(area.Left, min(bounds.X, area.Right - width))
    y = max(area.Top, min(bounds.Y, area.Bottom - height))
    return x, y, width, height


class DesktopApi:
    """Small bridge used by desktop.js, kept independent for easy mocking."""
    def __init__(self, window, *, winforms=False):
        self._winforms = winforms
        # pywebview recursively inspects public attributes, including native WinForms objects.
        self._updates = None
        self._window = window
        self._anchor = None
        self._work_area = None
        self._size = PET_SIZE
        self._pose = "idle"
        self._clock = None
        self._frames = skins.frames(skins.current()) if winforms else {}

    def _paint_pet(self, form):
        from app.layered import paint
        if self._size == PET_SIZE and form.Visible:
            paint(form.Handle.ToInt32(), form.Width, form.Height, self._frames[self._pose], self._clock)

    def pet_clock(self, phase, status, seconds, fraction):
        if not self._winforms:
            return
        clock = None
        if status in ("running", "paused"):
            if (phase not in ("focus", "rest") or type(seconds) is not int
                    or not 1 <= seconds <= 5999 or type(fraction) not in (int, float)
                    or not 0 <= fraction <= 1):
                return
            clock = (phase, status, seconds, fraction)
        elif status not in ("ready", "finished"):
            return
        from System import Action
        form = self._window.native

        def update():
            if self._clock != clock:
                self._clock = clock
                self._paint_pet(form)

        form.Invoke(Action(update))

    def refresh_skin(self):
        if not self._winforms:
            return
        from System import Action
        form = self._window.native
        frames = skins.frames(skins.current())

        def update():
            self._frames = frames
            self._paint_pet(form)

        form.Invoke(Action(update))

    def pose(self, state):
        if not self._winforms or state not in ("idle", "question", "remind"):
            return
        from System import Action
        form = self._window.native

        def update():
            if state != self._pose:
                self._pose = state
                self._paint_pet(form)

        form.Invoke(Action(update))

    def _bind_pet_mouse(self):
        # The WebView is clipped while collapsed. Windows delivers hits on
        # nonzero-alpha pixels directly to the form, including the whiskers.
        from System import Action
        from System.Windows.Forms import Control, FormWindowState, MouseButtons, Screen, Timer
        form = self._window.native
        origin = None
        dragged = False

        def down(sender, event):
            nonlocal origin, dragged
            # The first click already queued pet-open while WebView2 resizes.
            if event.Clicks > 1:
                return
            if self._size == PET_SIZE and event.Button in (MouseButtons.Left, MouseButtons.Right):
                origin = event.Location
                dragged = False
                form.Capture = True

        def move(sender, event):
            nonlocal dragged
            if origin is None or not form.Capture:
                return
            dx, dy = event.X - origin.X, event.Y - origin.Y
            if dragged or dx * dx + dy * dy > 16:
                dragged = True
                form.SetBounds(form.Left + dx, form.Top + dy, form.Width, form.Height)

        def up(sender, event):
            nonlocal origin
            if origin is None:
                return
            origin = None
            form.Capture = False
            if dragged:
                self._layout(PET_SIZE)
            else:
                form.Controls[0].ExecuteScriptAsync("window.dispatchEvent(new Event('pet-open'))")

        form.MouseDown += down
        form.MouseMove += move
        form.MouseUp += up

        # A monitor can disappear while asleep without a mouse or resize event.
        # Check on the UI thread and leave active drags and hidden pets alone.
        def check_area(sender, event):
            if (not form.Visible or form.WindowState != FormWindowState.Normal
                    or Control.MouseButtons != getattr(MouseButtons, "None")):
                return
            area = Screen.FromRectangle(form.Bounds).WorkingArea
            dpi = ctypes.windll.user32.GetDpiForWindow(form.Handle.ToInt32())
            # Only the full view has a draggable title bar.
            reachable = (area.Contains(form.Left + form.Width // 2, form.Top)
                         if self._size == (1120, 820) else area.Contains(form.Bounds))
            if (area, dpi) != self._work_area or not reachable:
                self._layout(self._size)

        def watch():
            timer = Timer()
            timer.Interval = 1000
            timer.Tick += check_area
            form.Disposed += lambda sender, event: timer.Dispose()
            timer.Start()

        form.Invoke(Action(watch))

    def _restore(self):
        if self._winforms:
            self._layout(None, show=True)
        else:
            self._window.show()

    def _layout(self, size, show=False):
        from System import Action
        from System.Drawing import Region
        from System.Windows.Forms import Screen, FormWindowState
        from app.layered import paint
        form = self._window.native

        def apply():
            nonlocal size
            if size is None:
                size = self._size
            if show:
                form.WindowState = FormWindowState.Normal
            if self._size == PET_SIZE or self._anchor is None:
                self._anchor = form.Bounds
            # Keep title-bar moves on restore, but return to the pet on collapse.
            # A few pixels across a monitor seam should not pull the pet across.
            bounds = self._anchor if size == PET_SIZE else form.Bounds
            area = Screen.FromRectangle(bounds).WorkingArea
            hwnd = form.Handle.ToInt32()
            dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
            x, y, width, height = _fit_window(bounds, area, size, dpi)
            # Keep WebView2 running for timers and drafts, but prevent its
            # opaque child HWND from painting over the layered surface.
            clip = None
            if size == PET_SIZE:
                clip = Region()
                clip.MakeEmpty()
            form.Controls[0].Region = clip
            if size != PET_SIZE:
                paint(hwnd, width, height, None)
            form.SetBounds(x, y, width, height)
            self._work_area = area, dpi
            if size == PET_SIZE:
                paint(hwnd, width, height, self._frames[self._pose], self._clock)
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

    def model_control(self, action, draft):
        from app import model_settings
        if not model_settings.desktop_token or self._window.get_current_url() != self._data_url:
            return None
        if action == "session":
            return model_settings.desktop_token
        if action in ("save", "clear", "test", "discover"):
            if not self._window.evaluate_js(f"window.consumeModelClick?.('{action}') === true"):
                return None
        return model_settings.control(action, draft)

    def backup_folder(self, choose):
        import webview
        from app import backups
        if self._window.get_current_url() != getattr(self, "_data_url", None):
            return False
        if choose:
            picked = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            if not picked:
                return False
            backups.directory(picked[0])
        else:
            os.startfile(backups.directory())
        return True

    def _local(self):
        return self._updates and self._window.get_current_url() == self._updates.url

    def check_release(self, auto):
        if self._local():
            return self._updates.check(auto)

    def install_release(self):
        if self._local() and self._window.evaluate_js("window.consumeUpdateClick?.() === true"):
            return self._updates.begin(self._window)
        return False

    def update_progress(self):
        if self._local():
            return self._updates.status.copy()

    def open_url(self, url: str):
        import webbrowser
        if isinstance(url, str) and url.startswith("https://"):
            webbrowser.open(url)

    def notify(self, message: str):
        _beep()


def run_desktop(port: int = 0, host: str = "127.0.0.1", debug: bool = False) -> None:
    """Start the API in-process and block in the native window event loop."""
    instance_lock = DesktopInstanceLock()
    if not instance_lock.acquire():
        return
    icon = None
    if os.name == "nt":
        # Set the process identity before WinForms creates any HWND. Otherwise
        # Explorer groups the pet under the Python interpreter's taskbar icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DesktopPet.OrangeCat")
        icon = str(Path(__file__).resolve().parent.parent / "桌宠.ico")
    try:
        import webview
    except ImportError as exc:
        raise RuntimeError("桌面模式需要 pywebview，请先 pip install -r requirements.txt") from exc

    from app import envfile
    envfile.load()
    from app import model_settings
    import secrets
    if host == "127.0.0.1" and os.name == "nt":
        model_settings.desktop_token = secrets.token_hex(32)
    server = DesktopServer(host, port).start()
    reminder_stop = threading.Event()
    threading.Thread(target=_reminder_loop, args=(server.url, reminder_stop),
                     name="pet-reminders", daemon=True).start()
    api = DesktopApi(None, winforms=os.name == "nt")
    window = webview.create_window(
        "桌面宠物", server.url + "/index.html?desktop=1", width=PET_SIZE[0], height=PET_SIZE[1], min_size=(1, 1),
        frameless=True, easy_drag=False, transparent=os.name != "nt", hidden=os.name == "nt",
        on_top=True, resizable=False, text_select=True, js_api=api,
    )
    api._window = window
    from app.updater import Updates
    updates = Updates(server.url + "/index.html?desktop=1")
    api._data_url = updates.url if host == "127.0.0.1" else ""
    api._updates = updates if updates.supported() and host == "127.0.0.1" and not debug else None

    listener = threading.Thread(
        target=instance_lock.listen, args=(api._restore, reminder_stop), name="pet-restore", daemon=True,
    )

    def ready():
        if api._winforms and not listener.is_alive():
            api._bind_pet_mouse()
        api._restore()
        if not listener.is_alive():
            listener.start()
            if api._updates:
                # WebView loaded may precede the first successful API render.
                # Users can expand the pet immediately, even before this callback.
                for _ in range(100):
                    if reminder_stop.wait(.1) or not api._local():
                        return
                    if window.native.Visible and window.evaluate_js(
                        "!!window.startUpdates && !!document.querySelector('#desktopFull').onclick"
                        " && document.querySelectorAll('#board .quad').length === 4"
                        " && !!window.pywebview?.api?.install_release"
                    ):
                        updates.ready()
                        window.run_js("window.startUpdates()")
                        break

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
        webview.start(debug=debug, icon=icon)
    finally:
        reminder_stop.set()
        if tray:
            tray.stop()
        server.stop()
        if listener.is_alive():
            listener.join(timeout=1)
        instance_lock.release()
        if updates.restart:
            raise SystemExit(42)
        _beep()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="桌面宠物")
    parser.add_argument("--desktop", action="store_true", help="打开桌面悬浮窗")
    parser.add_argument("--port", type=int, default=None, help="桌面模式本地端口，默认自动选择")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--debug", action="store_true")
    return parser
