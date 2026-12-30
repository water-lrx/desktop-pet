"""Per-pixel Windows compositor for the collapsed desktop pet."""
import ctypes as c
from ctypes import wintypes as w
import struct
from io import BytesIO
from functools import lru_cache

from PIL import Image, ImageChops

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x80000
ULW_ALPHA = 2
AC_SRC_ALPHA = 1

user = c.WinDLL("user32", use_last_error=True)
gdi = c.WinDLL("gdi32", use_last_error=True)
gdi.CreateCompatibleDC.argtypes = [w.HDC]
gdi.CreateCompatibleDC.restype = w.HDC
gdi.CreateDIBSection.argtypes = [w.HDC, w.LPVOID, w.UINT, c.POINTER(w.LPVOID), w.HANDLE, w.DWORD]
gdi.CreateDIBSection.restype = w.HBITMAP
gdi.SelectObject.argtypes = [w.HDC, w.HANDLE]
gdi.SelectObject.restype = w.HANDLE
gdi.DeleteObject.argtypes = [w.HANDLE]
gdi.DeleteDC.argtypes = [w.HDC]
user.UpdateLayeredWindow.argtypes = [
    w.HWND, w.HDC, c.POINTER(w.POINT), c.POINTER(w.SIZE), w.HDC,
    c.POINTER(w.POINT), w.DWORD, w.LPVOID, w.DWORD,
]


@lru_cache(maxsize=9)
def _pixels(path, width, height):
    # Resample already-premultiplied channels, including the thin whiskers.
    with Image.open(BytesIO(path) if isinstance(path, bytes) else path) as source:
        size = (round(source.width * height / source.height), height)
        pose = source.convert("RGBa").resize(size, Image.Resampling.LANCZOS)
    # Lanczos can overshoot on high-contrast edges. Keep RGB <= alpha,
    # especially for zero-alpha samples just outside the silhouette.
    r, g, b, alpha = pose.split()
    pose = Image.merge("RGBa", tuple(ImageChops.darker(ch, alpha) for ch in (r, g, b)) + (alpha,))
    canvas = Image.new("RGBa", (width, height))
    canvas.paste(pose, ((width - size[0]) // 2, 0))
    return canvas.tobytes("raw", "BGRa")


def paint(hwnd, width, height, path):
    """Use the same HWND for native pet pixels and ordinary WebView panels."""
    style = user.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if path is None:
        user.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
        return
    pixels = _pixels(path, width, height)
    # A negative DIB height puts the first scan line at the top.
    header = struct.pack("<IiiHHIIIIII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = w.LPVOID()
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        raise c.WinError(c.get_last_error())
    try:
        bitmap = gdi.CreateDIBSection(dc, header, 0, c.byref(bits), None, 0)
        if not bitmap:
            raise c.WinError(c.get_last_error())
        old = gdi.SelectObject(dc, bitmap)
        try:
            c.memmove(bits, pixels, len(pixels))
            user.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
            blend = bytes((0, 0, 255, AC_SRC_ALPHA))
            if not user.UpdateLayeredWindow(hwnd, None, None, w.SIZE(width, height),
                                            dc, w.POINT(), 0, blend, ULW_ALPHA):
                raise c.WinError(c.get_last_error())
        finally:
            gdi.SelectObject(dc, old)
            gdi.DeleteObject(bitmap)
    finally:
        gdi.DeleteDC(dc)
