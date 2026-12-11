"""The arithmetic around capturing. Nothing here grabs the real screen: the pictures are made up."""
import ctypes
import sys

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage

import capture
from capture import Window, desktop_rect, join, window_at, worth_offering


def solid(w, h, color):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(color))
    return img


def test_two_screens_are_joined_in_place_and_the_gap_is_black():
    main = solid(100, 80, "#ff0000")
    left = solid(60, 50, "#00ff00")  # sits left of the main screen and higher up
    out, box = join([(main, QPoint(0, 0)), (left, QPoint(-60, -20))])
    assert box == QRect(-60, -20, 160, 100)
    assert QColor(out.pixel(0, 0)).name() == "#00ff00"  # the left screen's corner
    assert QColor(out.pixel(60, 20)).name() == "#ff0000"  # the main screen's corner
    assert out.pixel(10, 90) == 0xFF000000  # below the left screen: nothing there


def test_the_desktop_is_the_union_of_the_screens():
    assert desktop_rect([(QRect(0, 0, 1920, 1080), 1.0), (QRect(1920, 0, 1280, 1024), 1.0)]) == QRect(0, 0, 3200, 1080)


def test_only_windows_worth_showing_are_offered():
    desk = QRect(0, 0, 1920, 1080)
    good = Window(1, "Notepad", QRect(100, 100, 600, 400))
    assert worth_offering(good, desk)
    assert not worth_offering(Window(2, "", QRect(0, 0, 600, 400)), desk)  # no title: a helper window
    assert not worth_offering(Window(3, "tiny", QRect(0, 0, 10, 10)), desk)
    assert not worth_offering(Window(4, "off", QRect(5000, 5000, 600, 400)), desk)
    assert not worth_offering(good, desk, own_hwnds=(1,))  # never offer our own window


def test_the_topmost_window_under_the_pointer_wins():
    front = Window(1, "front", QRect(100, 100, 200, 200))
    back = Window(2, "back", QRect(0, 0, 500, 500))
    assert window_at([front, back], QPoint(150, 150)).hwnd == 1
    assert window_at([front, back], QPoint(400, 400)).hwnd == 2
    assert window_at([front, back], QPoint(900, 900)) is None


def test_screens_report_physical_pixels(monkeypatch):
    class S:
        def __init__(self, g, r):
            self._g, self._r = g, r

        def geometry(self):
            return self._g

        def devicePixelRatio(self):
            return self._r

    from PySide6.QtGui import QGuiApplication

    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [S(QRect(0, 0, 1536, 864), 1.25), S(QRect(1536, 0, 1280, 720), 1.0)]))
    rects = capture.screen_rects()
    assert rects[0][0] == QRect(0, 0, 1920, 1080)
    assert rects[1][0].width() == 1280


class FakeScreen:
    """A screen as Qt reports it on Windows: the position in desktop (physical) pixels, the size scaled; grabWindow gives physical pixels carrying the scale."""

    def __init__(self, geometry, ratio, color):
        self._g, self._r, self._c = geometry, ratio, color

    def geometry(self):
        return self._g

    def devicePixelRatio(self):
        return self._r

    def grabWindow(self, wid, *rect):
        """The whole screen in one color; with a rectangle (logical pixels of this screen) only that part, each physical pixel
        carrying its own position on the screen so a test can tell exactly which pixels were taken."""
        from PySide6.QtGui import QImage, QPixmap

        self.asked = rect
        if not rect:
            pm = QPixmap(round(self._g.width() * self._r), round(self._g.height() * self._r))
            pm.fill(QColor(self._c))
            pm.setDevicePixelRatio(self._r)
            return pm
        x, y, w, h = rect
        img = QImage(round(w * self._r), round(h * self._r), QImage.Format_ARGB32)
        ox, oy = int(x * self._r + 0.5), int(y * self._r + 0.5)
        for j in range(img.height()):
            for i in range(img.width()):
                img.setPixel(i, j, 0xFF000000 | (((ox + i) & 255) << 16) | (((oy + j) & 255) << 8))
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(self._r)
        return pm


def two_screens(monkeypatch):
    from PySide6.QtGui import QGuiApplication

    screens = [FakeScreen(QRect(0, 0, 1536, 864), 1.25, "#ff0000"), FakeScreen(QRect(1920, 0, 1280, 720), 1.5, "#00ff00")]
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: screens))


def test_a_second_screen_above_100_percent_sits_where_windows_puts_it(monkeypatch):
    two_screens(monkeypatch)
    rects = capture.screen_rects()
    assert rects[0][0] == QRect(0, 0, 1920, 1080)  # 1536 x 1.25
    assert rects[1][0] == QRect(1920, 0, 1920, 1080)  # it starts at 1920, not at 1920 x 1.5
    assert capture.desktop_rect() == QRect(0, 0, 3840, 1080)


def test_the_whole_desktop_picture_has_every_screen_at_full_size_in_place(monkeypatch):
    two_screens(monkeypatch)
    img, box = capture.grab_desktop()
    assert box == QRect(0, 0, 3840, 1080) and img.size().width() == 3840 and img.size().height() == 1080
    assert QColor(img.pixel(1900, 1070)).name() == "#ff0000"  # the first screen reaches its far corner (it was shrunk before)
    assert QColor(img.pixel(1930, 5)).name() == "#00ff00"  # the second starts at 1920, with no black gap
    assert QColor(img.pixel(3830, 1070)).name() == "#00ff00"
    assert img.devicePixelRatio() == 1.0


def test_an_area_on_the_second_screen_is_cut_from_that_screen(monkeypatch):
    two_screens(monkeypatch)
    got = capture.grab_rect(QRect(2000, 100, 200, 100))
    assert (got.width(), got.height()) == (200, 100)
    c = QColor(got.pixel(0, 0))
    assert (c.red(), c.green()) == (80, 100)  # taken from the second screen, at its own x of 80 (not at 2000)
    with pytest.raises(ValueError):
        capture.grab_rect(QRect(5000, 100, 200, 100))


def test_joined_pictures_that_carry_a_scale_are_not_shrunk():
    from PySide6.QtGui import QPixmap

    pm = QPixmap(300, 200)
    pm.fill(QColor("#123456"))
    pm.setDevicePixelRatio(1.5)
    out, box = join([(pm.toImage(), QPoint(0, 0))])
    assert box == QRect(0, 0, 300, 200) and QColor(out.pixel(299, 199)).name() == "#123456"


def test_only_the_wanted_part_of_a_screen_is_taken_and_it_is_exactly_those_pixels(monkeypatch):
    """not the whole screen for every scrolling step, and still the exact pixels asked for at a fractional scale."""
    two_screens(monkeypatch)
    from PySide6.QtGui import QGuiApplication

    screen2 = QGuiApplication.screens()[1]
    got = capture.grab_rect(QRect(2003, 101, 7, 5))  # on the 150% screen, starting at physical (83, 101) of it
    assert (got.width(), got.height()) == (7, 5)
    assert sum(screen2.asked[2:]) < 20  # a few logical pixels, not 1280 x 720
    for j in range(5):
        for i in range(7):
            c = QColor(got.pixel(i, j))
            assert (c.red(), c.green()) == ((83 + i) & 255, (101 + j) & 255), (i, j)


class FakeUser32:
    def __init__(self, pos=(300, 400), can_read=True):
        self.pos, self.can_read, self.log = pos, can_read, []

    def GetCursorPos(self, ref):
        if not self.can_read:
            return 0
        ref._obj.x, ref._obj.y = self.pos
        return 1

    def SetCursorPos(self, x, y):
        self.log.append(("move", x, y))
        return 1

    buttons_down = 0

    def GetAsyncKeyState(self, vk):
        if self.buttons_down:
            self.buttons_down -= 1
            return -32768
        return 0

    def mouse_event(self, *a):
        self.log.append(("wheel", a[3]) if a[0] == 0x0800 else ("hwheel", a[3]))


def test_the_pointer_way_of_scrolling_puts_the_pointer_back_even_when_the_wheel_fails(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")
    fake = FakeUser32()
    monkeypatch.setattr(capture, "_user32", lambda: fake)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert capture.scroll_window_with_input(QPoint(900, 500), 3) is True
    assert fake.log[0] == ("move", 900, 500) and fake.log[-1] == ("move", 300, 400) and ("wheel", (-360) & 0xFFFFFFFF) in fake.log
    fake2 = FakeUser32()
    fake2.mouse_event = lambda *a: (_ for _ in ()).throw(OSError("blocked"))
    monkeypatch.setattr(capture, "_user32", lambda: fake2)
    with pytest.raises(OSError):
        capture.scroll_window_with_input(QPoint(900, 500), 3)
    assert fake2.log[-1] == ("move", 300, 400)  # restored on the way out of the error as well


def test_the_pointer_is_not_moved_when_its_place_cannot_be_read(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")
    fake = FakeUser32(can_read=False)
    monkeypatch.setattr(capture, "_user32", lambda: fake)
    assert capture.scroll_window_with_input(QPoint(900, 500), 3) is False
    assert fake.log == []


def test_the_pointer_way_leaves_the_pointer_alone_while_a_button_is_down(monkeypatch):
    """a click of the person's is not sent into the captured window, the turn is reported as skipped (False) without
    waiting on the screen's thread, and the pointer is read only when it is about to be moved."""
    if sys.platform != "win32":
        pytest.skip("Windows only")
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    held = FakeUser32()
    held.buttons_down = 10_000
    monkeypatch.setattr(capture, "_user32", lambda: held)
    assert capture.scroll_window_with_input(QPoint(900, 500), 3) is False and held.log == [] and sleeps == []
    free = FakeUser32()
    monkeypatch.setattr(capture, "_user32", lambda: free)
    assert capture.scroll_window_with_input(QPoint(900, 500), 3) is True and free.log[0] == ("move", 900, 500)


def test_the_pointer_way_can_turn_the_wheel_sideways(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")
    fake = FakeUser32()
    monkeypatch.setattr(capture, "_user32", lambda: fake)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert capture.scroll_window_with_input(QPoint(900, 500), 3, horizontal=True) is True
    assert ("hwheel", 360) in fake.log and fake.log[-1] == ("move", 300, 400)


# ---- menus ----
def _top(hwnd, rect, cls="#32768", visible=True, pid=500):
    return capture.TopWindow(hwnd, cls, visible, QRect(*rect), pid)


def test_only_open_menus_of_other_programs_on_the_desktop_are_found():
    desk = QRect(0, 0, 1920, 1080)
    found = capture.menus_among([
        _top(1, (100, 100, 200, 300)),                      # a menu
        _top(2, (300, 120, 150, 90)),                       # the menu opened from it
        _top(3, (100, 100, 200, 300), cls="SysShadow"),     # a drop shadow is another class
        _top(4, (50, 50, 80, 80), cls="Notepad"),           # a window that is not a menu
        _top(5, (400, 400, 100, 100), visible=False),       # a menu that is not showing
        _top(6, (400, 400, 100, 100), pid=77),              # one of Sidenote's own
        _top(7, (400, 400, 0, 40)),                         # nothing to take
        _top(8, (400, 400, 40, 0)),
        _top(9, (5000, 5000, 100, 100)),                    # off every screen
    ], desk, own_pid=77)
    assert [w.hwnd for w in found] == [1, 2]
    assert found[0].rect == QRect(100, 100, 200, 300)


def test_a_menu_partly_off_the_desktop_is_found_and_the_program_without_a_pid_filter_keeps_everything():
    desk = QRect(0, 0, 1920, 1080)
    assert [w.hwnd for w in capture.menus_among([_top(1, (1900, 1000, 100, 200), pid=0)], desk)] == [1]
    assert [w.hwnd for w in capture.menus_among([_top(1, (1900, 1000, 100, 200), pid=9)], desk, own_pid=0)] == [1]
    assert capture.menus_among([], desk) == []


def test_the_picture_of_a_cascade_is_the_bounding_box_with_only_the_menus_copied_and_the_rest_clear():
    img = QImage(400, 300, QImage.Format_ARGB32)
    for y in range(300):
        for x in range(400):
            img.setPixel(x, y, 0xFF000000 | ((x * 7 % 256) << 16) | ((y * 5 % 256) << 8) | ((x + y) % 256))
    box = QRect(-100, -50, 400, 300)  # the desktop picture starts left of and above the main screen
    first = Window(1, "", QRect(-80, -30, 60, 100))      # a menu ...
    second = Window(2, "", QRect(-10, 10, 50, 40))        # ... and its sub menu, with a gap between them
    out, where = capture.menu_picture(img, box, [first, second])
    assert where == QRect(-80, -30, 120, 100) and out.size() == where.size()
    assert out.format() == QImage.Format_ARGB32
    for r in (first.rect, second.rect):
        for p in (r.topLeft(), r.center(), r.bottomRight()):
            assert out.pixel(p.x() - where.x(), p.y() - where.y()) == img.pixel(p.x() - box.x(), p.y() - box.y())
    inside = lambda x, y: any(r.contains(x + where.x(), y + where.y()) for r in (first.rect, second.rect))
    for y in range(out.height()):
        for x in range(out.width()):
            if inside(x, y):
                assert out.pixel(x, y) == img.pixel(x + where.x() - box.x(), y + where.y() - box.y())
            else:
                assert QColor.fromRgba(out.pixel(x, y)).alpha() == 0, (x, y)
    assert QColor.fromRgba(out.pixel(first.rect.width() + 2, 5)).alpha() == 0  # the gap between the two menus


def test_a_menu_is_cut_from_the_picture_where_it_is_and_what_is_off_the_picture_is_left_out():
    img = solid(100, 100, "#336699")
    out, where = capture.menu_picture(img, QRect(1000, 0, 100, 100), [Window(1, "", QRect(1090, 90, 40, 40))])
    assert where == QRect(1090, 90, 10, 10) and out.size().width() == 10
    assert capture.menu_picture(img, QRect(1000, 0, 100, 100), [Window(1, "", QRect(0, 0, 40, 40))]) == (None, QRect())
    assert capture.menu_picture(img, QRect(0, 0, 100, 100), []) == (None, QRect())


def test_the_picture_of_menus_does_not_change_the_desktop_picture():
    img = solid(60, 60, "#abcdef")
    before = img.copy()
    capture.menu_picture(img, QRect(0, 0, 60, 60), [Window(1, "", QRect(5, 5, 20, 20))])
    assert img == before


class _FakeMenuUser32:
    """Windows' own window list, made up: (hwnd, class, shown, rect, pid)."""
    ROWS = {11: ("#32768", True, (10, 20, 110, 220), 500), 12: ("Notepad", True, (0, 0, 300, 300), 500),
            13: ("#32768", False, (0, 0, 50, 50), 500), 14: ("#32768", True, (30, 40, 90, 70), 99), 15: ("#32768", True, (300, 40, 380, 70), 500)}

    def EnumWindows(self, proc, lparam):
        for h in self.ROWS:
            if not proc(h, 0):
                break
        return 1

    def GetClassNameW(self, hwnd, buf, n):
        buf.value = self.ROWS[hwnd][0]
        return len(self.ROWS[hwnd][0])

    def GetWindowRect(self, hwnd, ref):
        l, t, r, b = self.ROWS[hwnd][2]
        o = ref._obj
        o.left, o.top, o.right, o.bottom = l, t, r, b
        return 1

    def GetWindowThreadProcessId(self, hwnd, ref):
        ref._obj.value = self.ROWS[hwnd][3]
        return 1

    def IsWindowVisible(self, hwnd):
        return 1 if self.ROWS[hwnd][1] else 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_listing_the_open_menus_asks_windows_for_menu_class_windows_that_are_shown_and_not_ours(monkeypatch):
    monkeypatch.setattr(capture, "_user32", lambda: _FakeMenuUser32())
    monkeypatch.setattr(capture, "desktop_rect", lambda rects=None: QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(ctypes.windll.kernel32, "GetCurrentProcessId", lambda: 99, raising=False)
    found = capture.list_menus()
    assert [(w.hwnd, w.rect) for w in found] == [(11, QRect(10, 20, 100, 200)), (15, QRect(300, 40, 80, 30))]


# ---- where a followed window is ----
class _FakeFrameU32:
    def __init__(self, exists=True, iconic=False, visible=True):
        self.exists, self.iconic, self.visible = exists, iconic, visible

    def IsWindow(self, h):
        return 1 if self.exists else 0

    def IsIconic(self, h):
        return 1 if self.iconic else 0

    def IsWindowVisible(self, h):
        return 1 if self.visible else 0

    def GetWindowRect(self, h, ref):
        o = ref._obj
        o.left, o.top, o.right, o.bottom = 10, 20, 310, 220
        return 1


class _FakeFrameDwm:
    def __init__(self, cloaked=0):
        self.cloaked = cloaked

    def DwmGetWindowAttribute(self, h, attr, ref, size):
        if attr == 14:
            ref._obj.value = self.cloaked
            return 0
        return 1  # (no extended frame: the plain rectangle is used)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("kw, cloaked, expected", [({}, 0, QRect(10, 20, 300, 200)), ({"exists": False}, 0, None), ({"iconic": True}, 0, QRect()),
                                                   ({"visible": False}, 0, None), ({}, 2, None)])
def test_a_followed_window_is_gone_when_it_is_closed_hidden_or_on_another_desktop_and_empty_when_minimized(monkeypatch, kw, cloaked, expected):
    monkeypatch.setattr(capture, "_user32", lambda: None)
    monkeypatch.setattr(capture, "_frame_libraries", lambda: (_FakeFrameU32(**kw), _FakeFrameDwm(cloaked)))
    assert capture.window_frame_rect(77) == expected
    assert capture.window_frame_rect(0) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_two_libraries_of_the_frame_question_are_made_once(monkeypatch):
    monkeypatch.setattr(capture, "_FRAME_LIBS", None)
    made = []
    real = ctypes.WinDLL
    monkeypatch.setattr(capture.ctypes, "WinDLL", lambda name: (made.append(name), real(name))[1])
    first = capture._frame_libraries()
    assert capture._frame_libraries() is first and made == ["user32", "dwmapi"]

