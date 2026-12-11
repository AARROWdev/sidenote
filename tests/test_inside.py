"""pick a part inside a window (a control, a pane, a dialog's field) with Ctrl held, in the window pick."""
import ctypes
import sys
import threading
import time
from ctypes import POINTER, c_int32, c_void_p

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent

import com
import inside
import uia
from capture import Window
from picker import Picker, PickerModel
from test_steps_checks import FakeCom, Node

WIN = Window(7, "Settings", QRect(100, 100, 400, 300))
SIZE = QSize(800, 600)


# ---- the walk through UI Automation, with made-up COM objects ----
class Part(Node):
    def __init__(self, rect, kids=(), name="secret name"):
        super().__init__(50033, name, rect=rect)
        self.kids = list(kids)
        self.parent = None
        for k in self.kids:
            k.parent = self


class TreeCom(FakeCom):
    def tree(self, root):
        sig = ctypes.WINFUNCTYPE
        self.asked_handles = []

        def from_handle(this, hwnd, out):
            self.asked_handles.append(hwnd)
            ctypes.cast(out, POINTER(c_void_p))[0] = self.element(root)["ptr"].value
            return 0

        def first(this, el, out):
            node = self.node_at[el]
            ctypes.cast(out, POINTER(c_void_p))[0] = self.element(node.kids[0])["ptr"].value if node.kids else None
            return 0

        def nxt(this, el, out):
            node = self.node_at[el]
            sibs = node.parent.kids if node.parent else []
            i = sibs.index(node) + 1 if node in sibs else len(sibs)
            ctypes.cast(out, POINTER(c_void_p))[0] = self.element(sibs[i])["ptr"].value if i < len(sibs) else None
            return 0

        auto = self.make({6: sig(c_int32, c_void_p, c_void_p, c_void_p)(from_handle)}, name="IUIAutomation")
        walker = self.make({4: sig(c_int32, c_void_p, c_void_p, c_void_p)(first), 6: sig(c_int32, c_void_p, c_void_p, c_void_p)(nxt)}, name="walker")
        return uia._Session(com.Obj(auto["ptr"], "IUIAutomation"), com.Obj(walker["ptr"], "IUIAutomationTreeWalker"))


def walk(root, x, y):
    fake = TreeCom()
    s = fake.tree(root)
    try:
        return s.chain(7, x, y), fake
    finally:
        s.close()


def test_the_chain_goes_from_the_window_down_to_the_smallest_part_that_holds_the_point():
    field = Part((120, 140, 220, 160))
    big_pane = Part((110, 120, 400, 380), [Part((110, 120, 400, 200)), field])
    other = Part((410, 120, 490, 380))
    window = Part((100, 100, 500, 400), [big_pane, other])
    live = com.live_count()
    got, fake = walk(window, 130, 150)
    assert got == [(100, 100, 500, 400), (110, 120, 400, 380), (120, 140, 220, 160)]
    assert fake.asked_handles == [7]
    assert fake.all_released_once() and com.live_count() == live
    assert all(n.name_reads == 0 for n in (window, big_pane, field, other)), "only places are read: never a name"


def test_a_point_outside_every_child_gives_just_the_window_and_siblings_that_overlap_give_the_smallest():
    window = Part((100, 100, 500, 400), [Part((110, 110, 200, 200))])
    got, fake = walk(window, 450, 350)
    assert got == [(100, 100, 500, 400)] and fake.all_released_once()
    overlapping = Part((100, 100, 500, 400), [Part((110, 110, 490, 390)), Part((150, 150, 250, 250))])
    got, fake = walk(overlapping, 160, 160)
    assert got[-1] == (150, 150, 250, 250) and fake.all_released_once()


def test_a_part_holds_its_left_and_top_edge_pixels_but_not_the_pixel_past_its_right_and_bottom_edge():
    window = Part((100, 100, 500, 400), [Part((110, 110, 200, 200))])
    assert walk(window, 110, 110)[0][-1] == (110, 110, 200, 200)
    assert walk(window, 199, 199)[0][-1] == (110, 110, 200, 200)
    assert walk(window, 200, 150)[0] == [(100, 100, 500, 400)]  # (right and bottom are the first pixel outside)
    assert walk(window, 150, 200)[0] == [(100, 100, 500, 400)]


def test_a_part_with_an_empty_or_unreadable_place_is_skipped_and_a_long_level_is_not_walked_to_the_end(monkeypatch):
    window = Part((100, 100, 500, 400), [Part((0, 0, 0, 0)), Part((110, 110, 300, 300))])
    got, fake = walk(window, 120, 120)
    assert got == [(100, 100, 500, 400), (110, 110, 300, 300)] and fake.all_released_once()
    monkeypatch.setattr(uia, "MAX_SIBLINGS", 5)
    many = Part((100, 100, 500, 400), [Part((110, 110, 120, 120)) for _ in range(5)] + [Part((110, 110, 400, 390))])
    got, fake = walk(many, 300, 300)
    assert got == [(100, 100, 500, 400)] and fake.all_released_once()  # the sixth was past the cap
    monkeypatch.setattr(uia, "MAX_DEPTH", 2)
    deep = Part((0, 0, 100, 100), [Part((0, 0, 90, 90), [Part((0, 0, 80, 80), [Part((0, 0, 70, 70), [Part((0, 0, 60, 60))])])])])
    got, fake = walk(deep, 5, 5)
    assert len(got) == 3 and fake.all_released_once()


def test_parts_at_cleans_the_answer_and_never_raises(monkeypatch):
    monkeypatch.setattr(uia, "_ask_chain", lambda h, x, y: [(0, 0, 100, 100), (0, 0, 100, 100), (10, 10, 10, 50), "bad", (5, 5, 50, 50)])
    assert uia.parts_at(1, 2, 3) == [(0, 0, 100, 100), (5, 5, 50, 50)]
    monkeypatch.setattr(uia, "_ask_chain", lambda h, x, y: (_ for _ in ()).throw(OSError("COM")))
    assert uia.parts_at(1, 2, 3) == []
    monkeypatch.setattr(uia, "_ask_chain", lambda h, x, y: None)
    assert uia.parts_at(1, 2, 3) == []


def test_a_test_cannot_reach_the_real_ui_automation_by_accident():
    with pytest.raises(RuntimeError, match="UI Automation"):
        uia._ask_chain(1, 2, 3)
    assert uia.parts_at(1, 2, 3) == []  # (and the public call turns that into "nothing found")


# ---- the thread that asks ----
def _wait(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def test_the_finder_answers_the_newest_question_and_drops_the_ones_it_never_got_to():
    from PySide6.QtWidgets import QApplication

    gate, asked, got = threading.Event(), [], []

    def ask(hwnd, x, y):
        asked.append((hwnd, x, y))
        if len(asked) == 1:
            gate.wait(3)
        return [(0, 0, x, y)]

    f = inside.InsideFinder(ask)
    f.found.connect(lambda h, x, y, parts: got.append((h, x, y, parts)))
    f.request(1, 10, 10)
    assert _wait(lambda: asked)  # the first is being asked (and held)
    for i in range(2, 8):
        f.request(1, i * 10, i * 10)  # six more while it is busy: only the last should be asked
    gate.set()
    assert _wait(lambda: len(asked) == 2)
    assert asked[1] == (1, 70, 70)
    _wait(lambda: QApplication.processEvents() or len(got) == 2)
    assert [g[1] for g in got] == [10, 70] and got[1][3] == [(0, 0, 70, 70)]
    f.close()


def test_a_window_that_does_not_answer_keeps_one_thread_and_the_pointer_on_another_window_gets_one_fresh_thread(monkeypatch):
    from PySide6.QtWidgets import QApplication

    now = [1.0]  # (0.0 would mean "not busy")
    stop, asked, got = threading.Event(), [], []

    def ask(hwnd, x, y):
        asked.append((hwnd, x))
        if hwnd in (1, 2):
            stop.wait(5)  # these two windows do not answer
        return [(0, 0, 5, 5)]

    time.sleep(0.2)
    base = sum(t.name == "sidenote-inside" for t in threading.enumerate())  # (threads of earlier tests that are still ending)
    f = inside.InsideFinder(ask, clock=lambda: now[0])
    f.found.connect(lambda h, x, y, parts: got.append((h, x)))
    f.request(1, 1, 1)
    assert _wait(lambda: asked == [(1, 1)])
    now[0] = 1.0 + (inside.STUCK_MS + 100) / 1000
    for i in range(2, 6):  # the pointer keeps moving over the window that does not answer, for 12 seconds: no thread is added
        f.request(1, i, i)
        now[0] += 3
    time.sleep(0.1)
    assert f.restarts == 0 and asked == [(1, 1)]
    assert sum(t.name == "sidenote-inside" for t in threading.enumerate()) == base + 1
    f.request(3, 7, 7)  # another window: one fresh thread answers it
    assert _wait(lambda: (3, 7) in asked) and f.restarts == 1
    _wait(lambda: QApplication.processEvents() or (3, 7) in got)
    f.request(2, 8, 8)  # a second window that does not answer: it takes the one thread, nothing else is started
    assert _wait(lambda: (2, 8) in asked)
    now[0] += 10
    f.request(4, 9, 9)  # and a fourth window while one thread is already given up on: no more threads than that
    time.sleep(0.1)
    assert f.restarts == 1 and (4, 9) not in asked
    assert sum(t.name == "sidenote-inside" for t in threading.enumerate()) <= base + 2
    stop.set()
    _wait(lambda: QApplication.processEvents() or (4, 9) in got)
    assert (4, 9) in got
    f.close()


def test_a_walk_stops_when_a_newer_question_is_waiting_or_the_finder_is_closed_and_sends_no_half_answer():
    from PySide6.QtWidgets import QApplication

    started, release, got, finished = threading.Event(), threading.Event(), [], []

    def ask(hwnd, x, y):  # a long walk that looks at the stop signal as uia's walk does
        started.set()
        release.wait(3)
        stopped = uia._stop_asked()
        finished.append((x, stopped))
        return [(0, 0, 9, 9)]

    f = inside.InsideFinder(ask)
    f.found.connect(lambda h, x, y, parts: got.append(x))
    f.request(1, 1, 1)
    assert started.wait(2)
    f.request(2, 2, 2)  # a newer question about ANOTHER window while the first is walking
    release.set()
    assert _wait(lambda: len(finished) == 2)
    assert finished[0] == (1, True) and finished[1] == (2, False)
    _wait(lambda: QApplication.processEvents() or got == [2])
    assert got == [2]  # the cut-short walk sent nothing
    f.close()
    assert _wait(lambda: not any(t.name == "sidenote-inside" for t in threading.enumerate()))  # (the thread ends with the picker)



def test_a_newer_question_about_the_same_window_does_not_cut_the_walk_so_a_big_tree_still_gets_an_outline_while_the_pointer_moves():
    from PySide6.QtWidgets import QApplication

    started, release, got, finished = threading.Event(), threading.Event(), [], []

    def ask(hwnd, x, y):
        started.set()
        release.wait(3)
        finished.append((x, uia._stop_asked()))
        return [(0, 0, 9, 9)]

    f = inside.InsideFinder(ask)
    f.found.connect(lambda h, x, y, parts: got.append(x))
    f.request(1, 1, 1)
    assert started.wait(2)
    for i in range(2, 8):  # the pointer keeps moving over the same window while the walk goes on
        f.request(1, i, i)
    release.set()
    assert _wait(lambda: len(finished) == 2)
    assert finished == [(1, False), (7, False)]  # the first walk was let finish, and its answer was sent
    _wait(lambda: QApplication.processEvents() or got == [1, 7])
    assert got == [1, 7]
    f.close()


def test_a_failed_answer_keeps_the_part_that_is_shown():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    assert m.current() == PARTS[2]
    m.set_parts(7, [])  # uia gives nothing when a question fails
    assert m.current() == PARTS[2] and len(m.parts) == 3


def test_repeat_remembers_the_part_cut_to_the_parts_that_hold_it_so_it_does_not_take_more_than_was_taken():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 190))
    lst, row = QRect(110, 120, 380, 100), QRect(110, 180, 380, 100)  # the row hangs 60 px out of the bottom of its list
    m.set_parts(7, [QRect(100, 100, 400, 300), lst, row])
    m.press(QPoint(130, 190)); m.release(QPoint(130, 190))
    assert m.result == QRect(110, 180, 380, 40) and m.result_raw == QRect(110, 180, 380, 40)  # (not the whole 380 x 100 row)


def test_the_window_that_is_not_answering_is_not_asked_again_by_a_fresh_thread_so_crossing_it_twice_does_not_starve_the_others():
    from PySide6.QtWidgets import QApplication

    now, stop, asked, got = [1.0], threading.Event(), [], []

    def ask(hwnd, x, y):
        asked.append((hwnd, x))
        if hwnd == 1:
            stop.wait(5)
        return [(0, 0, 5, 5)]

    f = inside.InsideFinder(ask, clock=lambda: now[0])
    f.found.connect(lambda h, x, y, parts: got.append((h, x)))
    f.request(1, 1, 1)
    assert _wait(lambda: asked == [(1, 1)])
    now[0] += 4
    f.request(2, 2, 2)  # the pointer goes to B: a fresh thread answers
    assert _wait(lambda: (2, 2) in asked) and f.restarts == 1
    f.request(1, 3, 3)  # back to the hung window: nothing is asked (it would hang the fresh thread too)
    time.sleep(0.2)
    assert (1, 3) not in asked
    now[0] += 4
    f.request(2, 4, 4)  # and to B again: it still gets its answer
    assert _wait(lambda: (2, 4) in asked)
    _wait(lambda: QApplication.processEvents() or (2, 4) in got)
    assert (2, 4) in got
    stop.set()
    time.sleep(0.2)
    f.request(1, 5, 5)  # the hung window answers again at last: it is asked again
    assert _wait(lambda: (1, 5) in asked)
    f.close()


def test_the_walk_through_a_wide_level_stops_when_told_to(monkeypatch):
    window = Part((100, 100, 500, 400), [Part((110, 110, 120, 120)) for _ in range(100)] + [Part((110, 110, 400, 390))])
    full, fake = walk(window, 300, 300)
    assert full[-1] == (110, 110, 400, 390)  # (the wide pane after the hundred buttons is found when nobody stops the walk)
    uia.set_cancel(lambda: True)
    try:
        cut, fake = walk(window, 300, 300)
    finally:
        uia.set_cancel(None)
    assert cut == [(100, 100, 500, 400)] and fake.all_released_once()  # stopped before the first level; every object let go of
    seen = [0]

    def after_a_few():
        seen[0] += 1
        return seen[0] > 3

    uia.set_cancel(after_a_few)
    try:
        cut2, fake = walk(window, 300, 300)
    finally:
        uia.set_cancel(None)
    assert cut2[-1] != (110, 110, 400, 390) and fake.all_released_once()  # stopped in the middle of the hundred and one


def test_a_failing_question_gives_an_empty_answer_and_a_closed_finder_asks_nothing():
    from PySide6.QtWidgets import QApplication

    got = []

    def boom(h, x, y):
        raise RuntimeError("x")

    f = inside.InsideFinder(boom)
    f.found.connect(lambda h, x, y, parts: got.append(parts))
    f.request(1, 1, 1)
    _wait(lambda: QApplication.processEvents() or got)
    assert got == [[]]
    f.close()
    f.request(1, 2, 2)
    time.sleep(0.1)
    QApplication.processEvents()
    assert got == [[]]


# ---- the model ----
def _model(**kw):
    m = PickerModel(SIZE, "window", [WIN, Window(8, "Back", QRect(0, 0, 800, 600))], inside=True, **kw)
    m.hover(QPoint(150, 150))
    return m


PARTS = [QRect(100, 100, 400, 300), QRect(110, 120, 380, 200), QRect(120, 140, 100, 20)]  # outermost first, as the finder gives them


def test_inside_is_only_for_the_plain_window_pick():
    assert PickerModel(SIZE, "region", inside=True).inside is False
    assert PickerModel(SIZE, "window").inside is False
    assert PickerModel(SIZE, "window", [WIN], inside=True).inside is True


def test_without_ctrl_a_window_pick_is_the_whole_window_as_it_was():
    m = _model()
    m.set_parts(7, PARTS)  # (an answer that arrives with Ctrl up is dropped)
    assert m.parts == [] and m.current() == QRect(100, 100, 400, 300)
    m.press(QPoint(150, 150)); m.release(QPoint(150, 150))
    assert m.result == QRect(100, 100, 400, 300) and m.chosen is WIN


def test_with_ctrl_the_smallest_part_under_the_pointer_is_shown_and_taken():
    m = _model()
    m.set_ctrl(True)
    assert m.current() == QRect(100, 100, 400, 300)  # no answer yet: the window
    m.hover(QPoint(130, 145))
    m.set_parts(7, PARTS)
    assert m.parts[0] == QRect(120, 140, 100, 20) and m.current() == QRect(120, 140, 100, 20)
    m.press(QPoint(130, 145)); m.release(QPoint(130, 145))
    assert m.result == QRect(120, 140, 100, 20) and m.chosen is WIN  # (the window is still the program the capture is tagged with)


def test_the_wheel_goes_out_to_the_part_that_holds_this_one_and_back_in_and_stops_at_the_ends():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    seen = []
    for delta in (120, 120, 120, 120, -120, -120, -120, -120):
        m.wheel(delta)
        seen.append(m.current())
    assert seen == [PARTS[1], PARTS[0], PARTS[0], PARTS[0], PARTS[1], PARTS[2], PARTS[2], PARTS[2]]
    m.wheel(0)
    assert m.current() == PARTS[2]


def test_an_answer_for_another_window_or_not_holding_the_pointer_is_dropped_and_the_shown_part_stays_when_still_there():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145))
    m.set_parts(8, PARTS)  # the other window
    assert m.parts == []
    m.set_parts(7, [QRect(300, 300, 10, 10)])  # does not hold the pointer: only the window does
    assert m.parts == [QRect(100, 100, 400, 300)]
    m.set_ctrl(False); m.set_ctrl(True)
    m.set_parts(7, PARTS)
    m.wheel(120)  # out one level
    assert m.current() == PARTS[1]
    m.hover(QPoint(135, 146))
    m.set_parts(7, PARTS)  # a newer answer with the same parts: the choice stays
    assert m.current() == PARTS[1]
    m.hover(QPoint(400, 380))  # inside the window, outside the small parts
    m.set_parts(7, [PARTS[0]])
    assert m.parts == [PARTS[0]] and m.level == 0


def test_the_parts_are_cleared_when_the_pointer_leaves_the_window_or_ctrl_is_let_go_and_are_clipped_to_the_picture():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    m.hover(QPoint(700, 500))  # onto the other window
    assert m.parts == [] and m.current() == QRect(0, 0, 800, 600)
    m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    m.set_ctrl(False)
    assert m.parts == [] and m.current() == QRect(100, 100, 400, 300)
    edge = PickerModel(QSize(300, 300), "window", [Window(1, "w", QRect(100, 100, 400, 400))], inside=True)
    edge.set_ctrl(True); edge.hover(QPoint(150, 150)); edge.set_parts(1, [QRect(100, 100, 400, 400), QRect(120, 120, 500, 50)])
    assert edge.parts == [QRect(120, 120, 180, 50), QRect(100, 100, 200, 200)]  # nothing past the picture


# ---- the window: Ctrl on a mouse move, the finder, the wheel ----
class FakeFinder:
    def __init__(self):
        from PySide6.QtCore import QObject, Signal

        class Sig(QObject):
            found = Signal(object, int, int, object)

        self._s = Sig()
        self.found = self._s.found
        self.asked, self.closed = [], False

    def request(self, hwnd, x, y):
        self.asked.append((hwnd, x, y))

    def close(self):
        self.closed = True


def _picker(origin=QPoint(0, 0)):
    img = QImage(SIZE, QImage.Format_ARGB32)
    img.fill(0xFF303030)
    m = PickerModel(SIZE, "window", [WIN, Window(8, "Back", QRect(0, 0, 800, 600))], inside=True)
    f = FakeFinder()
    pk = Picker(img, m, [(QRect(origin.x(), origin.y(), 800, 600), 1.0)], origin, f)
    pk.show()
    return pk, m, f, pk.overlays[0]


def _move(o, x, y, mods=Qt.NoModifier):
    o.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(x, y), Qt.NoButton, Qt.NoButton, mods))


def test_a_move_with_ctrl_asks_the_finder_in_desktop_pixels_once_per_place_and_the_answer_shows_the_part():
    pk, m, f, o = _picker(origin=QPoint(-500, 20))
    _move(o, 130, 145)
    assert f.asked == []  # no Ctrl: nothing is asked, and nothing is read from the screen
    _move(o, 130, 145, Qt.ControlModifier)
    assert f.asked == [(7, 130 - 500, 145 + 20)] and m.ctrl
    _move(o, 131, 146, Qt.ControlModifier)
    assert len(f.asked) == 1  # (less than 3 pixels: not asked again)
    _move(o, 140, 146, Qt.ControlModifier)
    assert len(f.asked) == 2
    f.found.emit(7, 140 - 500, 146 + 20, [(100 - 500, 100 + 20, 500 - 500, 400 + 20), (120 - 500, 140 + 20, 220 - 500, 160 + 20)])
    assert m.current() == QRect(120, 140, 100, 20)
    img = o.grab().toImage()
    assert img.pixelColor(170, 150).name() == "#303030" and img.pixelColor(400, 300).name() != "#303030"  # the part is lit, the rest dimmed
    _move(o, 140, 146)  # Ctrl let go (seen on the next move)
    assert not m.ctrl and m.current() == QRect(100, 100, 400, 300)
    pk.close()
    assert f.closed


def test_pressing_and_releasing_the_ctrl_key_asks_and_clears_and_the_wheel_changes_the_level():
    pk, m, f, o = _picker()
    _move(o, 130, 145)
    from PySide6.QtGui import QKeyEvent

    o.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier))
    assert m.ctrl and f.asked == [(7, 130, 145)]
    o.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier, "", True))  # key repeat
    assert len(f.asked) == 1
    f.found.emit(7, 130, 145, [(100, 100, 500, 400), (110, 120, 490, 320), (120, 140, 220, 160)])
    assert m.level == 0
    o.wheelEvent(QWheelEvent(QPointF(130, 145), QPointF(130, 145), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False))
    assert m.current() == QRect(110, 120, 380, 200)
    o.keyReleaseEvent(QKeyEvent(QEvent.KeyRelease, Qt.Key_Control, Qt.NoModifier))
    assert not m.ctrl and m.parts == []
    pk.close()


def test_a_click_with_ctrl_takes_the_part_and_the_window_pick_without_a_finder_is_unchanged():
    pk, m, f, o = _picker()
    got = []
    pk.picked.connect(got.append)
    _move(o, 129, 145)  # (Ctrl is pressed after the picker is open)
    _move(o, 130, 145, Qt.ControlModifier)
    f.found.emit(7, 130, 145, [(100, 100, 500, 400), (120, 140, 220, 160)])
    o.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, QPointF(130, 145), Qt.LeftButton, Qt.LeftButton, Qt.ControlModifier))
    o.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(130, 145), Qt.LeftButton, Qt.NoButton, Qt.ControlModifier))
    assert got == [QRect(120, 140, 100, 20)]
    img = QImage(SIZE, QImage.Format_ARGB32)
    img.fill(0xFF303030)
    plain = Picker(img, PickerModel(SIZE, "window", [WIN]), [(QRect(0, 0, 800, 600), 1.0)])
    assert plain.finder is None
    plain.overlays[0].mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(130, 145), Qt.NoButton, Qt.NoButton, Qt.ControlModifier))
    assert plain.model.ctrl is False
    plain.close()


def test_the_hint_of_the_window_pick_tells_about_ctrl():
    pk, m, f, o = _picker()
    pk2 = Picker(QImage(SIZE, QImage.Format_ARGB32), PickerModel(SIZE, "window", [WIN]), [(QRect(0, 0, 800, 600), 1.0)])
    assert not pk2.grab().isNull() and not pk.grab().isNull()  # both paint their hint with nothing under the pointer
    pk.close()
    pk2.close()


# ---- the controller ----
def _controller(monkeypatch):
    from test_app import noise_image
    import app as appmod

    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: [(QRect(1000, 200, 800, 600), 1.0)])
    wins = [Window(7, "Settings", QRect(1100, 300, 300, 200))]
    return appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(1000, 200, 800, 600)), windows=lambda own=(): wins,
                             use_tray=False, register_keys=False)


def test_only_the_plain_window_pick_gets_a_finder(monkeypatch):
    from test_app import run_later

    for mode, want in (("window", True), ("scroll", False), ("region", False), ("hscroll", False)):
        ctl = _controller(monkeypatch)
        run_later(ctl, mode)
        pk = ctl.pickers[0]
        assert (pk.finder is not None) is want and pk.model.inside is want, mode
        pk.model.cancel()
        pk._finish()


def _close_all(ctl):
    """Closes the editors a capture opened and lets them be deleted (a later test counts the editors still alive)."""
    from PySide6.QtCore import QCoreApplication

    for e in list(ctl.editors):
        e._dirty = False
        e.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


def test_a_part_of_a_window_is_taken_as_a_picture_and_repeated_as_the_same_part_of_the_window(monkeypatch):
    from test_app import run_later

    ctl = _controller(monkeypatch)
    run_later(ctl, "window")
    pk = ctl.pickers[0]
    w = pk.model.windows[0]
    assert w.rect == QRect(100, 100, 300, 200)
    pk.model.chosen = w
    pk.model.result = QRect(110, 120, 80, 40)  # a part of the window (what Ctrl and a click give)
    pk._finish()
    assert (ctl.editors[0].canvas.doc.base.width(), ctl.editors[0].canvas.doc.base.height()) == (80, 40)
    assert ctl.last_capture["inside"] == (10, 20, 80, 40, 300, 200)  # (the part, and the size of the window it was in)
    ctl.editors[0]._dirty = False
    run_later(ctl, "repeat")
    assert (ctl.editors[-1].canvas.doc.base.width(), ctl.editors[-1].canvas.doc.base.height()) == (80, 40)  # the same part, not the whole window
    _close_all(ctl)
    # a whole window leaves no part behind
    ctl2 = _controller(monkeypatch)
    run_later(ctl2, "window")
    pk2 = ctl2.pickers[0]
    pk2.model.press(QPoint(150, 150)); pk2.model.release(QPoint(150, 150))
    pk2._finish()
    assert "inside" not in ctl2.last_capture
    _close_all(ctl2)


# ---- a click never takes a part the pointer is not on ----

def test_a_move_and_a_click_before_the_answer_arrives_takes_nothing_the_pointer_is_not_on():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    assert m.current() == PARTS[2]
    m.press(QPoint(400, 380)); m.release(QPoint(400, 380))  # no hover and no new answer in between: the click point is all there is
    assert m.result == PARTS[0] and m.chosen is WIN  # only the window holds that point (the field and the pane do not)


def test_the_parts_that_no_longer_hold_the_pointer_go_and_the_ones_that_do_stay():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    m.hover(QPoint(300, 250))  # inside the pane (PARTS[1]) but not in the field
    assert m.parts == [PARTS[1], PARTS[0]] and m.current() == PARTS[1]
    m.hover(QPoint(105, 105))  # only the window holds it
    assert m.parts == [PARTS[0]] and m.current() == PARTS[0]


def test_parts_of_one_window_are_not_used_for_a_window_in_front_of_it():
    front = Window(9, "Dialog", QRect(120, 130, 200, 100))  # a dialog lying inside the main window, in front of it
    m = PickerModel(SIZE, "window", [front, WIN], inside=True)
    m.set_ctrl(True); m.hover(QPoint(400, 380)); m.set_parts(7, PARTS)  # parts of the main window, the pointer is on it
    assert m.parts and m.parts_hwnd == 7
    m.hover(QPoint(130, 145))  # now on the dialog, which also lies inside the parts' rectangles
    assert m.parts == []
    m.press(QPoint(130, 145)); m.release(QPoint(130, 145))
    assert m.chosen is front and m.result == QRect(120, 130, 200, 100)  # the dialog as a whole, not a part of the other window


# ---- any window handle gets through the finder's signal ----

@pytest.mark.parametrize("hwnd", [0x00F30244, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x1_0000_0001])
def test_a_window_handle_of_any_size_comes_back_through_the_signal_unchanged(hwnd):
    from PySide6.QtCore import QCoreApplication

    f = inside.InsideFinder(lambda h, x, y: [(0, 0, 10, 10)])
    got = []
    f.found.connect(lambda h, x, y, parts: got.append((h, x, y, parts)))
    f.request(hwnd, 5, 6)
    assert _wait(lambda: QCoreApplication.processEvents() or got)
    assert got == [(hwnd, 5, 6, [(0, 0, 10, 10)])]
    f.close()


def test_a_walk_in_progress_is_told_to_stop_when_the_finder_is_closed():
    started, release, seen = threading.Event(), threading.Event(), []

    def ask(hwnd, x, y):
        started.set()
        release.wait(3)
        seen.append(uia._stop_asked())
        return []

    f = inside.InsideFinder(ask)
    f.request(1, 1, 1)
    assert started.wait(2)
    f.close()
    release.set()
    assert _wait(lambda: seen) and seen == [True]


def test_after_a_stuck_thread_comes_back_the_next_stuck_window_gets_a_fresh_thread_again():
    now, stop, asked = [1.0], threading.Event(), []

    def ask(hwnd, x, y):
        asked.append(hwnd)
        if hwnd in (1, 2):
            stop.wait(5)
        return []

    f = inside.InsideFinder(ask, clock=lambda: now[0])
    f.request(1, 0, 0)
    assert _wait(lambda: asked == [1])
    now[0] += 4
    f.request(2, 0, 0)
    assert _wait(lambda: 2 in asked) and f.restarts == 1
    stop.set()  # both come back
    time.sleep(0.3)
    stop.clear()
    now[0] += 4
    f.request(1, 0, 0)  # stuck again on the thread that remains ...
    assert _wait(lambda: asked.count(1) == 2)
    now[0] += 4
    f.request(2, 0, 0)  # ... and the pointer moves to another window: allowed again, as nothing is left behind
    assert _wait(lambda: f.restarts == 2)
    stop.set()
    f.close()


def test_a_walk_stops_between_levels_too_not_only_inside_a_wide_level():
    deep = Part((0, 0, 100, 100), [Part((0, 0, 90, 90), [Part((0, 0, 80, 80), [Part((0, 0, 70, 70))])])])
    assert len(walk(deep, 5, 5)[0]) == 4
    calls = [0]

    def second_call_stops():
        calls[0] += 1
        return calls[0] >= 2

    uia.set_cancel(second_call_stops)
    try:
        got, fake = walk(deep, 5, 5)
    finally:
        uia.set_cancel(None)
    assert got == [(0, 0, 100, 100), (0, 0, 90, 90)] and fake.all_released_once()


# ---- a part that is scrolled out of view or hidden is not the part under the pointer ----

def test_a_part_windows_says_is_out_of_view_is_not_chosen_even_when_it_is_the_smallest_that_holds_the_point():
    hidden = Part((150, 150, 250, 250))
    hidden.offscreen = True  # scrolled under a header: it keeps its place
    pane = Part((110, 110, 490, 390))
    window = Part((100, 100, 500, 400), [pane, hidden])
    got, fake = walk(window, 160, 160)
    assert got == [(100, 100, 500, 400), (110, 110, 490, 390)] and fake.all_released_once()
    shown = Part((150, 150, 250, 250))
    got, _ = walk(Part((100, 100, 500, 400), [pane, shown]), 160, 160)
    assert got[-1] == (150, 150, 250, 250)  # (the same part in view is chosen)
    inside_hidden = Part((120, 120, 140, 140))
    inside_hidden.offscreen = True
    got, _ = walk(Part((100, 100, 500, 400), [Part((110, 110, 490, 390), [inside_hidden])]), 125, 125)
    assert got == [(100, 100, 500, 400), (110, 110, 490, 390)]


# ---- a part is cut to the part that holds it ----

def test_a_part_scrolled_half_out_of_its_pane_is_cut_to_the_pane_and_one_wholly_out_is_dropped():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145))
    pane = QRect(110, 120, 380, 100)
    row = QRect(110, 180, 380, 100)  # hangs 60 px out of the bottom of the pane
    m.set_parts(7, [QRect(100, 100, 400, 300), pane, row])
    assert m.parts == [pane, QRect(100, 100, 400, 300)]  # (the row is not under the pointer at 145)
    m.hover(QPoint(130, 200))
    m.set_parts(7, [QRect(100, 100, 400, 300), pane, row])
    assert m.parts[0] == QRect(110, 180, 380, 40)  # cut at the pane's bottom edge (220), not at 280
    m2 = _model()
    m2.set_ctrl(True); m2.hover(QPoint(130, 145))
    m2.set_parts(7, [QRect(100, 100, 400, 300), pane, QRect(110, 250, 380, 40), QRect(120, 255, 50, 20)])  # a part wholly below the pane, and one inside it
    assert m2.parts == [pane, QRect(100, 100, 400, 300)]  # neither shows


def test_a_deeper_part_is_cut_to_every_part_outside_it_not_only_to_the_window():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 120))
    outer, mid, leaf = QRect(100, 100, 400, 300), QRect(110, 110, 100, 100), QRect(105, 105, 300, 30)  # the leaf is wider than the part holding it
    m.set_parts(7, [outer, mid, leaf])
    assert m.parts == [QRect(110, 110, 100, 25), mid, outer]


# ---- the window is always the outermost level ----

def test_the_wheel_can_go_out_to_the_whole_window_when_windows_gave_no_place_for_the_window_itself():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145))
    m.set_parts(7, [QRect(110, 120, 380, 200), QRect(120, 140, 100, 20)])  # no rectangle for the window
    assert m.parts == [QRect(120, 140, 100, 20), QRect(110, 120, 380, 200), QRect(100, 100, 400, 300)]
    for _ in range(5):
        m.wheel(120)
    assert m.current() == QRect(100, 100, 400, 300)
    m.set_parts(7, [])  # an empty answer: the window alone, as without Ctrl
    assert m.current() == QRect(100, 100, 400, 300)


def test_a_late_answer_about_a_place_the_pointer_has_left_does_not_replace_better_parts_with_just_the_window():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    assert m.parts[0] == PARTS[2]
    m.set_parts(7, [PARTS[0], QRect(300, 300, 10, 10)])  # asked about another place: only the window of it holds the pointer here
    assert m.parts[0] == PARTS[2] and len(m.parts) == 3


# ---- a Ctrl that is part of the hotkey does not turn the part pick on ----

def test_ctrl_held_since_the_hotkey_does_nothing_until_it_has_been_let_go_once():
    from PySide6.QtGui import QKeyEvent

    pk, m, f, o = _picker()
    _move(o, 130, 145, Qt.ControlModifier)  # the hotkey was Ctrl+Shift+F11 and the key is still down
    _move(o, 140, 150, Qt.ControlModifier)
    o.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier, "", True))  # (the repeat of the held key)
    assert f.asked == [] and not m.ctrl and m.current() == QRect(100, 100, 400, 300)
    _move(o, 141, 150)  # let go
    _move(o, 150, 150, Qt.ControlModifier)  # pressed again on purpose
    assert m.ctrl and len(f.asked) == 1
    pk.close()


def test_a_fresh_press_of_the_ctrl_key_counts_even_if_the_picker_opened_with_ctrl_held():
    from PySide6.QtGui import QKeyEvent

    pk, m, f, o = _picker()
    _move(o, 130, 145, Qt.ControlModifier)
    assert not m.ctrl
    o.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier, "", False))  # a new press (it must have been up)
    assert m.ctrl and f.asked
    pk.close()


# ---- Repeat remembers the whole part and the window size ----

def test_the_part_is_remembered_whole_even_when_it_hangs_off_the_picture_and_the_model_keeps_it_uncut():
    wide = Window(7, "w", QRect(-200, 100, 1000, 300))  # hangs 200 px off the left of the picture
    m = PickerModel(SIZE, "window", [wide], inside=True)
    m.set_ctrl(True); m.hover(QPoint(100, 150))
    m.set_parts(7, [QRect(-200, 100, 1000, 300), QRect(-150, 120, 900, 100)])
    assert m.current() == QRect(0, 120, 750, 100)  # what is shown and taken is cut to the picture
    m.press(QPoint(100, 150)); m.release(QPoint(100, 150))
    assert m.result == QRect(0, 120, 750, 100) and m.result_raw == QRect(-150, 120, 900, 100)
    m2 = PickerModel(SIZE, "window", [wide], inside=True)
    m2.hover(QPoint(100, 150)); m2.press(QPoint(100, 150)); m2.release(QPoint(100, 150))
    assert m2.result_raw is None  # a whole window leaves no part


def test_repeat_takes_the_whole_part_when_the_window_is_the_same_size_and_the_whole_window_when_it_is_not(monkeypatch):
    from test_app import run_later

    ctl = _controller(monkeypatch)
    run_later(ctl, "window")
    pk = ctl.pickers[0]
    w = pk.model.windows[0]
    pk.model.chosen = w
    pk.model.result = QRect(110, 120, 80, 40)
    pk.model.result_raw = QRect(110, 120, 80, 40)
    pk._finish()
    assert ctl.last_capture["inside"] == (10, 20, 80, 40, 300, 200)
    ctl.editors[0]._dirty = False
    run_later(ctl, "repeat")
    assert (ctl.editors[-1].canvas.doc.base.width(), ctl.editors[-1].canvas.doc.base.height()) == (80, 40)
    ctl.editors[-1]._dirty = False
    run_later(ctl, "window")  # a part that was cut when taken (the window hung off the screen): the whole part is what is remembered
    pk = ctl.pickers[0]
    pk.model.chosen = pk.model.windows[0]
    pk.model.result = QRect(110, 120, 40, 40)
    pk.model.result_raw = QRect(90, 120, 100, 40)
    pk._finish()
    assert ctl.last_capture["inside"] == (-10, 20, 100, 40, 300, 200)
    ctl.editors[-1]._dirty = False
    run_later(ctl, "repeat")
    assert (ctl.editors[-1].canvas.doc.base.width(), ctl.editors[-1].canvas.doc.base.height()) == (90, 40)  # (the whole part, cut to the window it is in now)
    pk = None
    ctl.editors[-1]._dirty = False
    ctl._windows = lambda own=(): [Window(7, "Settings", QRect(1100, 300, 400, 250))]  # resized since
    run_later(ctl, "repeat")
    assert (ctl.editors[-1].canvas.doc.base.width(), ctl.editors[-1].canvas.doc.base.height()) == (400, 250)
    _close_all(ctl)


def test_the_uncut_part_follows_the_part_that_is_shown_when_some_parts_drop_out():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145))
    m.set_parts(7, [QRect(90, 90, 420, 320), QRect(110, 120, 380, 200), QRect(120, 140, 100, 20)])
    m.hover(QPoint(300, 250))  # the field no longer holds the pointer: the pane is the smallest part left
    m.press(QPoint(300, 250)); m.release(QPoint(300, 250))
    assert m.result == QRect(110, 120, 380, 200) and m.result_raw == QRect(110, 120, 380, 200)
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145))
    m.set_parts(7, [QRect(90, 90, 420, 320), QRect(110, 120, 380, 200), QRect(120, 140, 100, 20)])
    m.hover(QPoint(105, 105))
    m.press(QPoint(105, 105)); m.release(QPoint(105, 105))
    assert m.result == QRect(100, 100, 400, 300) and m.result_raw == QRect(100, 100, 400, 300)


def test_the_part_the_wheel_chose_stays_when_the_pointer_moves_within_it_and_smaller_parts_drop_out():
    m = _model()
    m.set_ctrl(True); m.hover(QPoint(130, 145)); m.set_parts(7, PARTS)
    m.wheel(120); m.wheel(120)  # out to the window
    assert m.current() == PARTS[0]
    m.hover(QPoint(300, 250))  # still inside the pane, off the field: the window stays chosen, the field drops out
    assert m.current() == PARTS[0] and m.parts == [PARTS[1], PARTS[0]] and m.level == 1


def test_another_window_of_the_program_that_is_not_answering_is_not_asked_either_so_the_other_programs_still_get_answers():
    now, stop, asked = [1.0], threading.Event(), []
    owners = {1: 100, 11: 100, 2: 200, 3: 300}  # (window 11 is a dialog of the same program as window 1)

    def ask(hwnd, x, y):
        asked.append((hwnd, x))
        if owners[hwnd] == 100:
            stop.wait(5)
        return [(0, 0, 5, 5)]

    f = inside.InsideFinder(ask, clock=lambda: now[0], owner=lambda h: owners.get(h, -h))
    f.request(1, 1, 1)
    assert _wait(lambda: asked == [(1, 1)])
    now[0] += 4
    f.request(11, 9, 9)  # the hung program's own dialog is the very next window: no fresh thread is given to it
    time.sleep(0.2)
    assert (11, 9) not in asked and f.restarts == 0
    f.request(2, 2, 2)  # another program: a fresh thread answers
    assert _wait(lambda: (2, 2) in asked) and f.restarts == 1
    f.request(11, 3, 3)  # the dialog of the hung program: it would hang the fresh thread too
    time.sleep(0.2)
    assert (11, 3) not in asked
    now[0] += 4
    f.request(2, 4, 4)
    f.request(3, 5, 5)  # and a third program still gets its answer
    assert _wait(lambda: (3, 5) in asked or (2, 4) in asked) and _wait(lambda: (3, 5) in asked)
    stop.set()
    f.close()


def test_a_handle_that_is_not_a_window_is_its_own_owner():
    assert inside.owner_of(0x7FFFFFF1) < 0 and inside.owner_of(0x7FFFFFF2) != inside.owner_of(0x7FFFFFF1)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows windows")
def test_the_owner_is_the_thread_that_made_the_window_so_two_windows_of_one_program_on_two_threads_do_not_share_a_hang():
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    made, release = {}, threading.Event()

    def make(name):
        made[name] = (user32.CreateWindowExW(0, "STATIC", name, 0, 0, 0, 10, 10, None, None, None, None), kernel32.GetCurrentThreadId())
        release.wait(10)
        user32.DestroyWindow(ctypes.c_void_p(made[name][0]))

    threads = [threading.Thread(target=make, args=(n,)) for n in ("a", "b")]
    for t in threads:
        t.start()
    assert _wait(lambda: len(made) == 2)
    try:
        (ha, ta), (hb, tb) = made["a"], made["b"]
        assert ha and hb and ta != tb
        assert inside.owner_of(ha) == ta and inside.owner_of(hb) == tb and inside.owner_of(ha) != inside.owner_of(hb)
    finally:
        release.set()
        for t in threads:
            t.join(5)

