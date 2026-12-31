"""Per-pixel Windows compositor for the collapsed desktop pet."""
import ctypes as c
from ctypes import wintypes as w
import struct
from io import BytesIO
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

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
def _pixels(path, width, height, full_height=None):
    # Resample already-premultiplied channels, including the thin whiskers.
    with Image.open(BytesIO(path) if isinstance(path, bytes) else path) as source:
        size = (round(source.width * height / source.height), height)
        pose = source.convert("RGBa").resize(size, Image.Resampling.LANCZOS)
    # Lanczos can overshoot on high-contrast edges. Keep RGB <= alpha,
    # especially for zero-alpha samples just outside the silhouette.
    r, g, b, alpha = pose.split()
    pose = Image.merge("RGBa", tuple(ImageChops.darker(ch, alpha) for ch in (r, g, b)) + (alpha,))
    canvas = Image.new("RGBa", (width, height))
    offset = 0
    if full_height:
        # Rounding the transparent foot margin can shift a pose by a pixel.
        # Match the last solid scanline of the original, ignoring Lanczos halos.
        full = _pixels(path, width, full_height)
        original = Image.frombytes("L", (width, full_height), full[3::4])
        solid = [0] * 128 + [255] * 128
        bottom = original.point(solid).getbbox()
        scaled = alpha.point(solid).getbbox()
        if bottom and scaled:
            offset = (bottom[3] - full_height) - (scaled[3] - height)
    canvas.paste(pose, ((width - size[0]) // 2, offset))
    return canvas.tobytes("raw", "BGRa")


@lru_cache(maxsize=1)
def _clock_font():
    try:
        return ImageFont.truetype("segoeuib.ttf", 56)
    except OSError:
        return ImageFont.truetype("arialbd.ttf", 56)


def _clock_pixels(path, width, height, clock):
    # Keep the feet on the same baseline. Only the top strip changes per tick.
    phase, status, seconds, fraction = clock
    strip = max(1, round(height * 24 / 128))
    if strip >= height:
        return _pixels(path, width, height)
    badge = Image.new("RGBA", (272, 88))
    draw = ImageDraw.Draw(badge)
    ink, paper = "#322C38", "#FFF9ED"
    accent = "#80E3CC" if phase == "rest" else "#FFA276"
    draw.rounded_rectangle((0, 0, 271, 87), 43, ink, paper, 4)
    if status == "paused":
        for x in (34, 54):
            draw.rounded_rectangle((x, 20, x + 10, 55), 4, accent)
    elif phase == "rest":
        draw.ellipse((52, 26, 73, 47), outline=accent, width=6)
        draw.rounded_rectangle((24, 26, 60, 54), 12, accent)
        draw.rectangle((24, 26, 60, 38), accent)
        draw.line((35, 12, 35, 19), accent, 5)
        draw.line((49, 12, 49, 19), accent, 5)
    else:
        draw.ellipse((27, 21, 69, 56), accent)
        draw.polygon([(32, 17), (46, 20), (57, 11), (55, 22), (66, 25),
                      (49, 31), (34, 26)], "#9BE2AF")
    label = "%02d:%02d" % divmod(seconds, 60)
    draw.text((163, 34), label, font=_clock_font(), fill=paper, anchor="mm")
    draw.rounded_rectangle((40, 66, 231, 73), 4, "#685C6A")
    progress = round(192 * (1 - fraction))
    if progress:
        draw.rounded_rectangle((40, 66, 39 + progress, 73), 4, accent)
    row = Image.new("RGBa", (width, strip))
    size = (min(width, round(68 * height / 128)), max(1, round(22 * height / 128)))
    row.paste(badge.convert("RGBa").resize(size, Image.Resampling.BOX), ((width - size[0]) // 2, 0))
    return row.tobytes("raw", "BGRa") + _pixels(path, width, height - strip, height)


def paint(hwnd, width, height, path, clock=None):
    """Use the same HWND for native pet pixels and ordinary WebView panels."""
    style = user.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if path is None:
        user.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
        return
    pixels = (_clock_pixels(path, width, height, clock) if clock
              else _pixels(path, width, height))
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
