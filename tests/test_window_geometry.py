"""Synthetic monitors and a fake UI thread. Never show or focus a real window."""
import sys
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from app import desktop


def rect(x, y, width, height):
    def contains(*args):
        if len(args) == 1:
            r, = args
            return x <= r.X and y <= r.Y and r.Right <= x + width and r.Bottom <= y + height
        px, py = args
        return x <= px < x + width and y <= py < y + height

    return NS(X=x, Y=y, Left=x, Top=y, Width=width, Height=height,
              Right=x + width, Bottom=y + height, Contains=contains)


class Event:
    def __iadd__(self, callback):
        self.fire = lambda event=None: callback(None, event)
        return self


@pytest.fixture
def desktop_ui(monkeypatch):
    primary = rect(0, 0, 1366, 728)
    ui = NS(areas=[rect(-1920, -180, 1920, 1040), primary], dpi=96)
    form = Mock(Visible=True, WindowState=0, Controls=[Mock()], MouseDown=Event(),
                MouseMove=Event(), MouseUp=Event(), Disposed=Event())
    form.Invoke = lambda action: action()

    def move(x, y, w, h):
        form.Bounds = rect(x, y, w, h)
        form.Left, form.Top, form.Width, form.Height = x, y, w, h

    form.SetBounds = move

    def screen(bounds):
        def overlap(area):
            return (max(0, min(area.Right, bounds.Right) - max(area.Left, bounds.Left))
                    * max(0, min(area.Bottom, bounds.Bottom) - max(area.Top, bounds.Top)))
        return NS(WorkingArea=max(ui.areas, key=overlap))

    timer = Mock(Tick=Event())
    buttons = NS(Left=1, Right=2)
    setattr(buttons, "None", 0)
    forms = NS(Screen=NS(FromRectangle=screen), FormWindowState=NS(Normal=0),
               Timer=lambda: timer, MouseButtons=buttons, Control=NS(MouseButtons=0))
    monkeypatch.setitem(sys.modules, "System", NS(Action=lambda fn: fn))
    monkeypatch.setitem(sys.modules, "System.Drawing", NS(Region=Mock))
    monkeypatch.setitem(sys.modules, "System.Windows.Forms", forms)
    monkeypatch.setitem(sys.modules, "app.layered", NS(paint=Mock()))
    user32 = Mock()
    user32.GetDpiForWindow.side_effect = lambda hwnd: ui.dpi
    monkeypatch.setattr(desktop, "ctypes", NS(windll=NS(user32=user32)))
    monkeypatch.setattr(desktop.skins, "current", lambda: "orange")
    api = desktop.DesktopApi(NS(native=form), winforms=True)
    api._bind_pet_mouse()
    ui.api, ui.form, ui.timer, ui.control = api, form, timer, forms.Control
    return ui


@pytest.mark.parametrize("dpi", [96, 120, 144])
def test_monitor_seam_and_taskbar(desktop_ui, dpi):
    ui = desktop_ui
    ui.dpi = dpi
    f = ui.form
    f.SetBounds(-10, 680, 106, 128)
    ui.api.resize(*desktop.PET_SIZE)
    assert f.Left == 0
    assert f.Bounds.Bottom == 728
    origin = f.Left, f.Top
    for size in [(372, 428), (1120, 820)]:
        ui.api.resize(*size)
        assert ui.areas[1].Contains(f.Bounds)
        assert f.Width == min(1366, round(size[0] * dpi / 96))
        assert f.Height == min(728, round(size[1] * dpi / 96))
    ui.api.resize(*desktop.PET_SIZE)
    assert (f.Left, f.Top) == origin


def test_restore_keeps_title_drag_and_collapse_keeps_pet(desktop_ui):
    f, api = desktop_ui.form, desktop_ui.api
    f.SetBounds(-120, 700, 106, 128)
    api.resize(372, 428)
    assert (f.Left, f.Top) == (-372, 432)
    api.resize(1120, 820)
    f.SetBounds(-1650, -100, f.Width, f.Height)
    api._restore()
    assert (f.Left, f.Top) == (-1650, -100)
    f.Activate.assert_called_once()
    api.resize(*desktop.PET_SIZE)
    assert (f.Left, f.Top) == (-120, 700)


def test_unplug_and_taskbar_change_do_not_steal_focus(desktop_ui):
    ui = desktop_ui
    f, api = ui.form, ui.api
    f.SetBounds(-1400, -120, 106, 128)
    api.resize(372, 428)
    ui.areas = [rect(0, 60, 1366, 708)]
    ui.dpi = 144
    f.Visible = False
    ui.timer.Tick.fire()
    assert f.Left == -1400
    f.Visible = True
    ui.control.MouseButtons = 1
    ui.timer.Tick.fire()
    assert f.Left == -1400
    ui.control.MouseButtons = 0
    ui.timer.Tick.fire()
    assert (f.Left, f.Top, f.Width, f.Height) == (0, 60, 558, 642)
    api.resize(*desktop.PET_SIZE)
    assert (f.Left, f.Top) == (0, 60)
    f.SetBounds(1400, 900, f.Width, f.Height)
    ui.timer.Tick.fire()
    assert ui.areas[0].Contains(f.Bounds)
    f.Show.assert_not_called()
    f.Activate.assert_not_called()
    f.Disposed.fire()
    ui.timer.Dispose.assert_called_once()


def test_double_click_dispatches_one_open_and_drag_updates_pet(desktop_ui):
    f, api = desktop_ui.form, desktop_ui.api
    f.SetBounds(100, 100, 106, 128)
    for clicks in (1, 2):
        f.MouseDown.fire(NS(Button=1, Clicks=clicks, Location=NS(X=53, Y=64)))
        f.MouseUp.fire()
    f.MouseDown.fire(NS(Button=1, Clicks=1, Location=NS(X=53, Y=64)))
    f.MouseMove.fire(NS(X=85, Y=75))
    f.MouseUp.fire()
    f.Controls[0].ExecuteScriptAsync.assert_called_once()
    api.resize(372, 428)
    api.resize(*desktop.PET_SIZE)
    assert (f.Left, f.Top) == (132, 111)


def test_clock_follows_pose_without_layout_or_activation(desktop_ui):
    f, api = desktop_ui.form, desktop_ui.api
    f.SetBounds(100, 100, 106, 128)
    paint = sys.modules["app.layered"].paint
    api.pet_clock("focus", "ready", 1500, 1)
    api.pet_clock("focus", "running", 0, 0)
    api.pet_clock("focus", "running", 1, float("nan"))
    paint.assert_not_called()
    tick = ("focus", "running", 1, 0.0001)
    api.pet_clock(*tick)
    api.pet_clock(*tick)
    paint.assert_called_once()
    api.pose("question")
    assert paint.call_args.args[-2:] == (api._frames["question"], tick)
    api.pet_clock("focus", "finished", 0, 0)
    assert paint.call_args.args[-2:] == (api._frames["question"], None)
    api.pose("remind")
    api.resize(372, 428)
    paint.reset_mock()
    paused = ("rest", "paused", 300, 1)
    api.pet_clock(*paused)
    paint.assert_not_called()
    api.resize(*desktop.PET_SIZE)
    assert paint.call_args.args[-2:] == (api._frames["remind"], paused)
    assert (f.Left, f.Top, f.Width, f.Height) == (100, 100, 106, 128)
    f.Activate.assert_not_called()
    f.Show.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows per-pixel compositor")
@pytest.mark.parametrize("width,height", [(106, 128), (132, 160), (159, 192), (212, 256)])
def test_clock_alpha_and_stable_hit_area(width, height):
    from app.layered import _clock_pixels, _pixels
    path = desktop.PET_DIR / "idle.png"
    start = _clock_pixels(path, width, height, ("focus", "running", 1500, 1))
    end = _clock_pixels(path, width, height, ("rest", "paused", 1, 0.001))
    strip = round(height * 24 / 128)
    assert len(start) == width * height * 4
    assert start != end and start[3::4] == end[3::4]

    def feet(pixels):
        return max(i // width for i, a in enumerate(pixels[3::4]) if a >= 128)

    assert feet(start) == feet(_pixels(path, width, height))
    assert start[strip * width * 4:] == end[strip * width * 4:]
    assert not start[3] and not start[width * 4 - 1]
    assert all(max(b, g, r) <= a for b, g, r, a in zip(*[start[i::4] for i in range(4)]))
