"""Taking the picture: the whole desktop (every screen), a window, or a region of it.

The functions that touch the screen (`grab_desktop`, `list_windows`) are kept small; the arithmetic around them (which
part of which screen, how to join screens of different sharpness, which windows are worth offering) is plain and tested
without a screen. Nothing here sends the picture anywhere: it returns a QImage.
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QRect, QRectF
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath


@dataclass
class Window:
    hwnd: int
    title: str
    rect: QRect  # in physical pixels of the virtual desktop


def physical_rect(geometry: QRect, ratio: float) -> QRect:
    """A screen's rectangle in physical pixels of the virtual desktop, from what Qt reports. Qt keeps a screen's top left in the
    desktop's own (physical) pixels and scales only its size, so only the size is multiplied by the scale."""
    return QRect(geometry.x(), geometry.y(), round(geometry.width() * ratio), round(geometry.height() * ratio))


def screens_logical() -> List[Tuple[QRect, float]]:
    """Each screen as Qt reports it (position in desktop pixels, size scaled) with its scale (1.0, 1.25, 1.5 ...)."""
    return [(s.geometry(), s.devicePixelRatio()) for s in QGuiApplication.screens()]


def screen_rects() -> List[Tuple[QRect, float]]:
    """Each screen's rectangle in physical pixels of the virtual desktop, and its scale."""
    return [(physical_rect(g, r), r) for g, r in screens_logical()]


def unscaled(img: QImage) -> QImage:
    """The same pixels with the scale taken off: a picture of a screen carries its scale, and drawing it would shrink it."""
    out = img.convertToFormat(QImage.Format_ARGB32)
    out.setDevicePixelRatio(1.0)
    return out


def desktop_rect(rects: Optional[Sequence[Tuple[QRect, float]]] = None) -> QRect:
    rects = screen_rects() if rects is None else rects
    out = QRect()
    for r, _ in rects:
        out = out.united(r)
    return out


def grab_desktop() -> Tuple[QImage, QRect]:
    """A picture of every screen joined in place, and where its top left is on the virtual desktop (negative when a screen sits left of the main one)."""
    shots = []
    for s in QGuiApplication.screens():
        img = unscaled(s.grabWindow(0).toImage())
        shots.append((img, physical_rect(s.geometry(), s.devicePixelRatio()).topLeft()))
    if not shots:
        raise RuntimeError("There is no screen to capture.")
    return join(shots)


def join(shots: Sequence[Tuple[QImage, QPoint]]) -> Tuple[QImage, QRect]:
    """Places each (picture, position) on one canvas covering all of them; gaps between screens stay black."""
    box = QRect()
    shots = [(unscaled(img), pos) for img, pos in shots]
    for img, pos in shots:
        box = box.united(QRect(pos, img.size()))
    out = QImage(box.size(), QImage.Format_ARGB32)
    out.fill(0xFF000000)
    p = QPainter(out)
    try:
        for img, pos in shots:
            p.drawImage(pos - box.topLeft(), img)
    finally:
        p.end()
    return out, box


def worth_offering(w: Window, desktop: QRect, own_hwnds=()) -> bool:
    """Whether a window should be offered when pointing at windows: visible, big enough, on the desktop, not ours."""
    if w.hwnd in own_hwnds or not w.title.strip():
        return False
    r = w.rect.intersected(desktop)
    return r.width() >= 40 and r.height() >= 30


def window_at(windows: Sequence[Window], point: QPoint) -> Optional[Window]:
    """The topmost window under `point` (the list is in front-to-back order, as Windows gives it)."""
    for w in windows:
        if w.rect.contains(point):
            return w
    return None


def list_windows(own_hwnds=()) -> List[Window]:
    """Visible top-level windows, front to back, with the area they really occupy (not the invisible resize border)."""
    if sys.platform != "win32":
        return []
    u32 = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi
    out: List[Window] = []
    desk = desktop_rect()
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x80

    def each(hwnd, _):
        if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
            return True
        cloaked = wintypes.DWORD(0)
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)  # DWMWA_CLOAKED: on another virtual desktop
        if cloaked.value:
            return True
        if u32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        r = wintypes.RECT()
        if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:  # DWMWA_EXTENDED_FRAME_BOUNDS
            if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
                return True
        n = u32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        w = Window(int(hwnd), buf.value, QRect(r.left, r.top, r.right - r.left, r.bottom - r.top))
        if worth_offering(w, desk, own_hwnds):
            out.append(w)
        return True

    u32.EnumWindows(WNDENUMPROC(each), 0)
    return out


MENU_CLASS = "#32768"  # the window class Windows gives every menu it draws (a cascade is one window for each level)


@dataclass
class TopWindow:
    """What is known of one top-level window when looking for menus: its class, whether it shows, where it is, and which program owns it."""
    hwnd: int
    cls: str
    visible: bool
    rect: QRect  # in physical pixels of the virtual desktop
    pid: int


def menus_among(candidates: Sequence[TopWindow], desktop: QRect, own_pid: int = 0) -> List[Window]:
    """The open menus among some windows: shown, of the menu class, not this program's own, and with something on the desktop to
    take. (A menu's drop shadow is a window of another class, so it is not here.) Front to back, as given."""
    out: List[Window] = []
    for c in candidates:
        if c.cls != MENU_CLASS or not c.visible or (own_pid and c.pid == own_pid):
            continue
        on = c.rect.intersected(desktop)
        if on.width() < 1 or on.height() < 1:
            continue
        out.append(Window(c.hwnd, "", QRect(c.rect)))
    return out


def _ratio_at(point: QPoint) -> float:
    """The scale of the screen a desktop point is on (1.0 when it is on none)."""
    for geo, ratio in screens_logical():
        if physical_rect(geo, ratio).contains(point):
            return ratio
    return 1.0


MENU_CORNER = 8  # radius of the corners of a Windows 11 menu


def windows_11() -> bool:
    """Whether this is Windows 11 (build 22000 or later), whose menus have rounded corners."""
    try:
        return sys.platform == "win32" and sys.getwindowsversion().build >= 22000
    except Exception:
        return False


def frame_bounds(u32, dwm, hwnd) -> Optional[QRect]:
    """The area a window really occupies (DWM's extended frame, without the invisible resize border; the plain window rectangle when DWM will not say), in physical
    pixels, or None when Windows gives neither. `u32` and `dwm` are the two libraries (tests give their own)."""
    r = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:  # DWMWA_EXTENDED_FRAME_BOUNDS
        if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
    return QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def list_menus() -> List[Window]:
    """The menus that are open now (a menu, and the menus opened from it), as Windows draws them. Nothing here touches the menus."""
    if sys.platform != "win32":
        return []
    u32 = _user32()  # (the seam tests replace: they never list the real windows)
    dwm = ctypes.windll.dwmapi
    pid = ctypes.windll.kernel32.GetCurrentProcessId()
    found: List[TopWindow] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        name = ctypes.create_unicode_buffer(64)
        if not u32.GetClassNameW(hwnd, name, 64) or name.value != MENU_CLASS:  # (only menus are worth the rest of the questions)
            return True
        rect = frame_bounds(u32, dwm, hwnd)
        if rect is None:
            return True
        owner = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        found.append(TopWindow(int(hwnd), name.value, bool(u32.IsWindowVisible(hwnd)), rect, int(owner.value)))
        return True

    u32.EnumWindows(WNDENUMPROC(each), 0)
    return menus_among(found, desktop_rect(), pid)


def menu_picture(img: QImage, box: QRect, menus: Sequence[Window]) -> Tuple[Optional[QImage], QRect]:
    """The picture of open menus: the box around all of them, with only the menus' own rectangles taken from the desktop picture `img`
    (whose top left is at `box` on the desktop) and every other pixel clear, so a menu opened from a menu keeps its shape. Returns
    (None, empty) when none of the menus is on the picture."""
    rects = [m.rect.translated(-box.topLeft()).intersected(img.rect()) for m in menus]
    rects = [r for r in rects if r.width() >= 1 and r.height() >= 1]
    if not rects:
        return None, QRect()
    around = QRect()
    for r in rects:
        around = around.united(r)
    out = QImage(around.size(), QImage.Format_ARGB32)
    out.fill(0)
    p = QPainter(out)
    round_corners = windows_11()
    try:
        p.setRenderHint(QPainter.Antialiasing)
        for r in rects:
            where = r.translated(-around.topLeft())
            if round_corners:  # (Windows 11 rounds a menu's corners: what is outside them is the desktop, not the menu; the radius grows with the screen's scale)
                radius = MENU_CORNER * _ratio_at(r.center() + box.topLeft())
                path = QPainterPath()
                path.addRoundedRect(QRectF(where), radius, radius)
                p.setClipPath(path)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawImage(where.topLeft(), img, r)
    finally:
        p.end()
    return out, around.translated(box.topLeft())


def part_of_window(win_rect: QRect, inside) -> QRect:
    """The part of a window remembered as `inside` = (x, y, width, height, window width, window height), the part measured from the window's top
    left, as it is now that the window is at `win_rect`: the whole window when the window has another size than it had (or when what was
    remembered is not in that shape), and never more than the window."""
    try:
        ix, iy, iw, ih, ww, wh = (int(v) for v in inside)
    except (TypeError, ValueError):
        return QRect(win_rect)
    if (win_rect.width(), win_rect.height()) != (ww, wh):
        return QRect(win_rect)
    return QRect(win_rect.x() + ix, win_rect.y() + iy, iw, ih).intersected(win_rect)


def window_frame_rect(hwnd: int) -> Optional[QRect]:
    """Where a window is now (the area it really occupies, as `list_windows` gives it, in physical pixels of the virtual desktop): None when it is gone,
    an empty rectangle when it is minimized. (A recording of one window asks this every beat.)"""
    if sys.platform != "win32":
        return None
    _user32()  # (the seam tests refuse)
    u32, dwm = _frame_libraries()
    if not hwnd or not u32.IsWindow(wintypes.HWND(hwnd)):
        return None
    if u32.IsIconic(wintypes.HWND(hwnd)):
        return QRect()
    if not u32.IsWindowVisible(wintypes.HWND(hwnd)):  # hidden (an app that went to its tray icon) counts as gone, as `list_windows` leaves it out
        return None
    cloaked = wintypes.DWORD(0)
    dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)  # DWMWA_CLOAKED: on another virtual desktop, or hidden by its app
    if cloaked.value:
        return None
    return frame_bounds(u32, dwm, hwnd)


_FRAME_LIBS = None


def _frame_libraries():
    """The two libraries `window_frame_rect` asks, with their argument types set, made once (it is asked every beat of a recording)."""
    global _FRAME_LIBS
    if _FRAME_LIBS is None:
        u32 = ctypes.WinDLL("user32")  # private copies: the argument types below are for these only
        dwm = ctypes.WinDLL("dwmapi")
        u32.IsWindow.argtypes = [wintypes.HWND]
        u32.IsIconic.argtypes = [wintypes.HWND]
        u32.IsWindowVisible.argtypes = [wintypes.HWND]
        u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        _FRAME_LIBS = (u32, dwm)
    return _FRAME_LIBS


def grab_rect(rect: QRect) -> QImage:
    """The picture of a rectangle (virtual-desktop pixels) of the screen it is on, taken now."""
    for s in QGuiApplication.screens():
        ratio = s.devicePixelRatio()
        phys = physical_rect(s.geometry(), ratio)
        if phys.contains(rect.center()):
            local = rect.translated(-phys.topLeft()).intersected(QRect(0, 0, phys.width(), phys.height()))
            if local.width() < 1 or local.height() < 1:
                break
            # Only the part that is wanted is grabbed (a whole 4K screen every half second is slow). grabWindow's rectangle is in
            # logical pixels, so it is widened to whole logical pixels and the exact physical part is cut from what comes back.
            lx, ly = math.floor(local.x() / ratio), math.floor(local.y() / ratio)
            lr, lb = math.ceil((local.x() + local.width()) / ratio), math.ceil((local.y() + local.height()) / ratio)
            shot = unscaled(s.grabWindow(0, lx, ly, lr - lx, lb - ly).toImage())
            ox, oy = local.x() - int(lx * ratio + 0.5), local.y() - int(ly * ratio + 0.5)
            return shot.copy(QRect(ox, oy, local.width(), local.height()).intersected(shot.rect()))
    raise ValueError("That area is not on any screen.")


def scroll_window_at(point: QPoint, notches: int = 3, horizontal: bool = False) -> bool:
    """Asks the window under `point` (virtual-desktop pixels) to scroll down (or, with `horizontal`, to the right) by posting it
    mouse-wheel messages: the real mouse does not move and nothing is clicked. Returns whether a window was found."""
    if sys.platform != "win32":
        return False
    u32 = ctypes.windll.user32

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    u32.WindowFromPoint.argtypes = [POINT]
    u32.WindowFromPoint.restype = wintypes.HWND
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    hwnd = u32.WindowFromPoint(POINT(point.x(), point.y()))
    if not hwnd:
        return False
    WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x020A, 0x020E
    notches = max(1, min(int(notches), 250))  # (the amount is 16 bits wide: more would wrap round and turn the other way)
    delta = ((120 if horizontal else -120) * notches) & 0xFFFF  # (a positive horizontal turn moves the content to the left: the view goes right)
    wparam = delta << 16
    lparam = ((point.y() & 0xFFFF) << 16) | (point.x() & 0xFFFF)
    return bool(u32.PostMessageW(hwnd, WM_MOUSEHWHEEL if horizontal else WM_MOUSEWHEEL, wparam, lparam))


def hide_from_capture(hwnd: int) -> bool:
    """Keeps one of our own windows out of every screen capture (so a small control window is never in the picture)."""
    if sys.platform != "win32":
        return False
    u = ctypes.windll.user32
    if u.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0x11):  # WDA_EXCLUDEFROMCAPTURE (Windows 10 version 2004 and later: the window is simply not there)
        return True
    return bool(u.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0x01))  # WDA_MONITOR (older Windows: the window is a black rectangle in a capture)


def show_in_capture(hwnd: int) -> bool:
    """Gives a window back to screen captures (undoes hide_from_capture) when a recording that kept it out of the picture is over."""
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0))  # WDA_NONE


def _user32():
    return ctypes.windll.user32


def own_windows(min_width: int = 40, min_height: int = 30) -> list:
    """The handles of every visible top-level window of THIS program, also the ones that are not Qt's own (a Windows file dialog is one), so
    a recording can keep them out of the picture too. Tiny windows (helper windows, the input method's) are left out."""
    if sys.platform != "win32":
        return []
    _user32()  # (the seam tests refuse)
    u32 = ctypes.WinDLL("user32")  # a private copy: the argument types below are for this function only
    pid = ctypes.WinDLL("kernel32").GetCurrentProcessId()
    found: list = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _lparam):
        try:
            owner = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and u32.IsWindowVisible(hwnd):
                r = wintypes.RECT()
                if u32.GetWindowRect(hwnd, ctypes.byref(r)) and r.right - r.left >= min_width and r.bottom - r.top >= min_height:
                    found.append(int(hwnd or 0))
        except Exception:
            pass
        return True

    u32.EnumWindows.argtypes = [proc, wintypes.LPARAM]
    u32.EnumWindows.restype = wintypes.BOOL
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u32.EnumWindows(proc(each), 0)
    return found


def app_name(hwnd: int = 0) -> str:
    """The name of the program that owns a window (the one in front when `hwnd` is 0), without ".exe": "chrome", "Code". Empty when
    it cannot be told, and for Sidenote's own windows."""
    if sys.platform != "win32":
        return ""
    try:
        _user32()  # (the seam tests refuse)
        u32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")  # private copies: the argument types set below are for this function only
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        h = wintypes.HWND(hwnd) if hwnd else u32.GetForegroundWindow()
        if not h:
            return ""
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if not pid.value or pid.value == os.getpid():
            return ""
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        ph = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not ph:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if not k32.QueryFullProcessImageNameW(ph, 0, buf, ctypes.byref(size)):
                return ""
            return os.path.splitext(os.path.basename(buf.value))[0][:120]
        finally:
            k32.CloseHandle(ph)
    except Exception:
        return ""


def pointer_position() -> Optional[QPoint]:
    """Where the mouse pointer's point is on the desktop, in screen pixels, or None when it cannot be read."""
    if sys.platform != "win32":
        return None
    pt = wintypes.POINT()
    if not _user32().GetCursorPos(ctypes.byref(pt)):  # (the seam tests refuse: no test reads the real pointer)
        return None
    return QPoint(pt.x, pt.y)


def cursor_image() -> Optional[Tuple[QImage, QPoint]]:
    """The mouse pointer as it looks now: (its picture with transparency, where the picture's top left is on the desktop), or None
    when it is hidden or cannot be read. (Windows will not hand over a pointer's transparency, so it is drawn once on black and once
    on white and the difference is the transparency.)"""
    got = cursor_shot()
    return None if got is None else got[:2]


def cursor_shot() -> Optional[Tuple[QImage, QPoint, QPoint]]:
    """cursor_image, and where the pointer's point (its hot spot) is inside the picture as a third answer."""
    if sys.platform != "win32":
        return None
    _user32()  # (the seam tests refuse: no test reads the real pointer)
    u32, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # private copies: the argument types set below are for this function only

    class BITMAP(ctypes.Structure):
        _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long), ("bmHeight", ctypes.c_long), ("bmWidthBytes", ctypes.c_long),
                    ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD), ("bmBits", ctypes.c_void_p)]

    class CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE), ("pt", wintypes.POINT)]

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
                    ("hbmColor", wintypes.HBITMAP)]

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    u32.GetCursorInfo.argtypes = [ctypes.c_void_p]  # (handles are 64 bits wide: without these ctypes would pass them as 32-bit ints)
    u32.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not u32.GetCursorInfo(ctypes.byref(ci)) or not (ci.flags & 1) or not ci.hCursor:  # 1 = CURSOR_SHOWING
        return None
    ii = ICONINFO()
    if not u32.GetIconInfo(ci.hCursor, ctypes.byref(ii)):
        return None
    gdi.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    side = 32
    bm = BITMAP()
    if ii.hbmColor and gdi.GetObjectW(ii.hbmColor, ctypes.sizeof(BITMAP), ctypes.byref(bm)):
        side = max(bm.bmWidth, bm.bmHeight)
    elif ii.hbmMask and gdi.GetObjectW(ii.hbmMask, ctypes.sizeof(BITMAP), ctypes.byref(bm)):
        side = max(bm.bmWidth, bm.bmHeight // 2)  # (a black and white pointer keeps its mask and picture one above the other)
    for h in (ii.hbmMask, ii.hbmColor):
        if h:
            gdi.DeleteObject(h)
    size = min(max(side, 16), 512)  # whatever size the person made their pointer
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateDIBSection.restype = wintypes.HBITMAP
    gdi.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    u32.DrawIconEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HANDLE, ctypes.c_int, ctypes.c_int, wintypes.UINT,
                              wintypes.HANDLE, wintypes.UINT]
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        return None
    bih = BIH()
    bih.biSize, bih.biWidth, bih.biHeight, bih.biPlanes, bih.biBitCount = ctypes.sizeof(BIH), size, -size, 1, 32
    bits = ctypes.c_void_p()
    bmp = gdi.CreateDIBSection(dc, ctypes.byref(bih), 0, ctypes.byref(bits), None, 0)
    if not bmp or not bits.value:
        gdi.DeleteDC(dc)
        return None
    old = gdi.SelectObject(dc, bmp)
    n = size * size * 4
    try:
        shots = []
        for fill in (0x00, 0xFF):
            ctypes.memset(bits, fill, n)
            if not u32.DrawIconEx(dc, 0, 0, ci.hCursor, 0, 0, 0, None, 3):  # DI_NORMAL
                return None
            shots.append(ctypes.string_at(bits, n))
    finally:
        gdi.SelectObject(dc, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(dc)
    black, white = shots
    out = bytearray(n)
    for i in range(0, n, 4):
        a = 255 - (white[i + 1] - black[i + 1])  # the green channel's change from black to white is how see-through the pixel is
        if a <= 0:
            continue
        if a > 255:  # it turns light on dark and dark on light (the text I-beam): drawn as plain black, which shows on a page
            out[i + 3] = 255
            continue
        out[i] = min(255, black[i] * 255 // a)
        out[i + 1] = min(255, black[i + 1] * 255 // a)
        out[i + 2] = min(255, black[i + 2] * 255 // a)
        out[i + 3] = a
    img = QImage(bytes(out), size, size, size * 4, QImage.Format_ARGB32).copy()
    xs = [i // 4 % size for i in range(3, n, 4) if out[i]]  # trim the empty space round the arrow
    ys = [i // 4 // size for i in range(3, n, 4) if out[i]]
    if not xs:
        return None
    box = QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
    return (img.copy(box), QPoint(ci.pt.x - ii.xHotspot + box.x(), ci.pt.y - ii.yHotspot + box.y()),
            QPoint(int(ii.xHotspot) - box.x(), int(ii.yHotspot) - box.y()))


def scroll_window_with_input(point: QPoint, notches: int = 3, horizontal: bool = False) -> bool:
    """The fallback for windows that ignore posted wheel messages: the real pointer is moved over the window for a moment, one wheel
    turn is sent, and the pointer is put back. (This is the only place Sidenote moves the pointer, and only while a scrolling
    capture the person asked for is running.)"""
    if sys.platform != "win32":
        return False
    import time

    u32 = _user32()
    if u32.GetAsyncKeyState(0x01) & 0x8000 or u32.GetAsyncKeyState(0x02) & 0x8000:
        return False  # the person is clicking or dragging (Stop and keep, say): the pointer is left alone, and the turn is tried again
    old = wintypes.POINT()  # read now, just before the move, so it goes back exactly where the person has it
    if not u32.GetCursorPos(ctypes.byref(old)):
        return False  # where the pointer is cannot be known, so it is not moved (it could not be put back)
    try:
        u32.SetCursorPos(point.x(), point.y())
        time.sleep(0.02)
        flag, turn = (0x1000, 120) if horizontal else (0x0800, -120)  # MOUSEEVENTF_HWHEEL / MOUSEEVENTF_WHEEL
        u32.mouse_event(flag, 0, 0, ctypes.c_ulong((turn * notches) & 0xFFFFFFFF).value, 0)
        time.sleep(0.04)
    finally:
        u32.SetCursorPos(old.x, old.y)
    return True
