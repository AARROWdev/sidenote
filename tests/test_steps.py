from conftest import as_static
import safetext
"""Step capture: clicks become numbered, worded captures. The mouse hook, UI Automation and the screen are all made up here; the real
ones are only used by the Sandbox check (tests/sandbox_selftest.py)."""
import time

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QMessageBox

import app as appmod
import export
import hotkeys
import steps
import stepsession
import store
import uia
from capture import Window
from conftest import noise_image


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))


def settle(ms):
    from PySide6.QtCore import QCoreApplication

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def grabber(size=(120, 80)):
    def grab(point):
        rect = QRect(point.x() - 10, point.y() - 10, *size)
        return noise_image(size[0], size[1], seed=3), rect, "Notepad", "notepad"

    return grab


# ---- the words ----
def test_a_step_names_the_control_and_says_what_it_is_or_falls_back_to_the_window():
    assert steps.sentence("Click", "Save", "button") == "Click the “Save” button"
    assert steps.sentence("Right-click", "Open", "") == "Right-click “Open”"
    assert steps.sentence("Click", "", "") == "Click here"  # (a window's title is never in the words)
    assert steps.sentence("Double-click", "", "") == "Double-click here"
    long = steps.sentence("Click", "x" * 300, "button")
    assert len(long) <= steps.MAX_TEXT and long.startswith("Click the “") and long.endswith("” button")
    assert len(steps.sentence("Click", "", "")) <= steps.MAX_TEXT


def test_clicks_become_steps_with_the_picture_the_click_and_the_window():
    r = steps.StepRecorder(grabber())
    s = r.click(steps.Click(100, 50, "left", 1000))
    assert s is not None and s.point == QPoint(10, 10) and s.title == "Notepad" and s.app == "notepad"
    assert s.text == "Click here" and "Notepad" not in s.text and s.words_rect == QRect(0, 0, 120, steps.TITLE_BAND) and s.origin == QPoint(90, 40)
    r.described(s, "Save", "button", (95, 45, 135, 65))  # (the control's place on the desktop)
    assert s.text == "Click the “Save” button" and s.words_rect == QRect(5, 5, 40, 20)
    assert r.click(steps.Click(300, 90, "right", 5000)).verb == "Right-click"
    assert [x.verb for x in r.steps] == ["Click", "Right-click"]


def test_a_double_click_is_one_step_and_the_sentence_says_so():
    r = steps.StepRecorder(grabber())
    s = r.click(steps.Click(100, 50, "left", 1000))
    r.described(s, "Notes.txt", "list item")
    assert r.click(steps.Click(101, 50, "left", 1200)) is None
    assert len(r.steps) == 1 and s.verb == "Double-click" and s.text == "Double-click the “Notes.txt” list item"
    assert r.click(steps.Click(101, 50, "left", 1300)) is not None  # a third click close behind is a new step, not another fold


def test_two_clicks_far_apart_in_time_or_place_are_two_steps():
    r = steps.StepRecorder(grabber())
    r.click(steps.Click(100, 50, "left", 1000))
    assert r.click(steps.Click(100, 50, "left", 1900)) is not None
    assert r.click(steps.Click(160, 50, "left", 1950)) is not None
    assert len(r.steps) == 3


def test_paused_and_full_runs_make_no_steps_and_dropping_makes_room():
    r = steps.StepRecorder(grabber(), max_steps=2)
    r.paused = True
    assert r.click(steps.Click(1, 1, "left", 0)) is None
    r.paused = False
    r.click(steps.Click(1, 1, "left", 1000))
    r.click(steps.Click(500, 500, "left", 3000))
    assert r.full and r.click(steps.Click(900, 900, "left", 6000)) is None
    assert r.full and len(r.steps) == 2


def test_a_click_where_nothing_can_be_pictured_is_not_a_step():
    r = steps.StepRecorder(lambda p: None)
    assert r.click(steps.Click(1, 1, "left", 0)) is None and not r.steps


def test_a_step_capture_has_a_pin_numbered_by_the_step_a_title_and_tags():
    r = steps.StepRecorder(grabber())
    s = r.click(steps.Click(100, 50, "left", 0))
    r.described(s, "Save", "button")
    doc = steps.make_document(s, 5, ["step capture", "steps 2026"], "#00ff00", 123.0)
    pins = doc.pins()
    assert len(pins) == 1 and (pins[0].x, pins[0].y) == (10, 10) and pins[0].color == "#00ff00"
    assert doc.pin_text(1) == "5" and doc.title == "Click the “Save” button" and doc.tags == ["step capture", "steps 2026"]
    assert doc.source_app == "notepad" and doc.created == 123.0


def test_a_guide_does_not_print_a_note_that_only_repeats_the_steps_heading(tmp_path):
    r = steps.StepRecorder(grabber())
    s = r.click(steps.Click(100, 50, "left", 0))
    r.described(s, "Save", "button")
    doc = steps.make_document(s, 1, [])
    assert export.guide_notes(doc) == []
    doc.pins()[0].text = "Wait for the green light"
    assert export.guide_notes(doc) == ["Wait for the green light"]
    out = export.export_guide([steps.make_document(s, 1, [])], str(tmp_path / "g"), "G")
    md = open(out["markdown"], encoding="utf-8").read()
    assert "## 1. Click the “Save” button" in md and "(no note)" not in md
    assert md.count("1. ") == 1  # no numbered note list under the picture


# ---- UI Automation (made up) ----
def test_uia_answers_are_trimmed_and_a_failure_is_an_empty_answer(monkeypatch):
    monkeypatch.setattr(uia, "_ask", lambda x, y: uia.Described("  Save \n as…  ", "button"))
    assert uia.describe(1, 2) == uia.Described("Save as…", "button")
    monkeypatch.setattr(uia, "_ask", lambda x, y: uia.Described("n" * 500, ""))
    assert len(uia.describe(1, 2).name) == uia.MAX_NAME

    def boom(x, y):
        raise OSError("no service")

    monkeypatch.setattr(uia, "_ask", boom)
    assert uia.describe(1, 2) == uia.Described()


# ---- a whole run (made up hook, made up screen) ----
class FakeHook:
    def __init__(self, on_click):
        self.on_click, self.running = on_click, False

    def start(self):
        self.running = True
        return True

    def stop(self):
        self.running = False


def make_session(settings=None, ask=None, wins=None, own=lambda: []):
    settings = {"pin_color": "#ff3b30", **(settings or {})}
    wins = wins if wins is not None else [Window(7, "Notepad", QRect(100, 100, 400, 300))]
    content = noise_image(2000, 1200, seed=11)
    return stepsession.StepSession(settings, lambda own_ids=(): wins, lambda rect: content.copy(rect), lambda hwnd=0: "notepad",
                                   lambda h: True, own, ask=ask or (lambda x, y: uia.Described("Save", "button")), hook_factory=FakeHook)


def drive(sess, clicks, pause=0.05):
    for c in clicks:
        sess.hook.on_click(c)
        settle(int(pause * 1000))


def test_a_run_keeps_each_click_as_a_numbered_capture_in_click_order():
    sess = make_session()
    got = []
    sess.finished.connect(lambda ids, note: got.append((ids, note)))
    assert sess.start(QPoint(150, 150)) and sess.hook.running
    drive(sess, [steps.Click(150, 150, "left", 1000), steps.Click(300, 200, "right", 3000), steps.Click(250, 250, "left", 6000)], pause=0.1)
    sess.stop()
    settle(1500)
    assert not sess.hook.running and len(got) == 1
    ids, note = got[0]
    assert len(ids) == 3 and note == ""
    docs = [store.load(i) for i in ids]
    assert [d.title for d in docs] == ["Click the “Save” button", "Right-click the “Save” button", "Click the “Save” button"]
    assert [d.pin_text(1) for d in docs] == ["1", "2", "3"]
    assert all(d.tags[0] == "step capture" and d.base.size().width() == 400 for d in docs)
    assert (docs[0].pins()[0].x, docs[0].pins()[0].y) == (50, 50)  # the click, in the window's own pixels


def test_a_double_click_in_a_run_is_kept_once_as_a_double_click():
    sess = make_session()
    got = []
    sess.finished.connect(lambda ids, note: got.append(ids))
    sess.start(QPoint(150, 150))
    drive(sess, [steps.Click(150, 150, "left", 1000), steps.Click(151, 150, "left", 1150)], pause=0.05)
    sess.stop()
    settle(1500)
    assert len(got[0]) == 1 and store.load(got[0][0]).title == "Double-click the “Save” button"


def test_clicks_on_sidenotes_own_windows_and_on_its_bar_are_not_steps():
    from PySide6.QtWidgets import QWidget

    mine = QWidget()
    mine.setGeometry(1000, 600, 200, 100)
    mine.show()
    sess = make_session(own=lambda: [mine])
    sess.start(QPoint(150, 150))
    try:
        drive(sess, [steps.Click(1100, 650, "left", 1000)], pause=0.05)
        bar = stepsession.widget_rect(sess.bar)
        drive(sess, [steps.Click(bar.center().x(), bar.center().y(), "left", 2000)], pause=0.05)
        assert not sess.recorder.steps
        drive(sess, [steps.Click(150, 150, "left", 3000)], pause=0.05)
        assert len(sess.recorder.steps) == 1
    finally:
        sess.stop()
        settle(1200)
        mine.close()


def test_a_slow_answer_does_not_hold_a_step_up_for_ever_and_it_falls_back_to_click_here():
    import threading

    gate = threading.Event()

    def slow(x, y):
        gate.wait(5)
        return uia.Described("Late", "button")

    sess = make_session(ask=slow)
    got = []
    sess.finished.connect(lambda ids, note: got.append(ids))
    sess.start(QPoint(150, 150))
    drive(sess, [steps.Click(150, 150, "left", 1000)], pause=0.05)
    sess.stop()
    settle(2200)
    gate.set()
    assert got and store.load(got[0][0]).title == "Click here"


def test_the_whole_screen_option_pictures_the_screen_under_the_click(monkeypatch):
    import capture

    monkeypatch.setattr(capture, "screen_rects", lambda: [(QRect(0, 0, 640, 480), 1.0)])
    sess = make_session(settings={"steps_area": "screen"})
    got = []
    sess.finished.connect(lambda ids, note: got.append(ids))
    sess.start(QPoint(150, 150))
    drive(sess, [steps.Click(150, 150, "left", 1000)], pause=0.05)
    sess.stop()
    settle(1500)
    doc = store.load(got[0][0])
    assert doc.base.size().width() == 640 and doc.base.size().height() == 480 and doc.title == "Click the “Save” button"


def test_pause_stops_steps_and_go_on_starts_them_again():
    sess = make_session()
    sess.start(QPoint(150, 150))
    sess.toggle_pause()
    assert sess.bar.paused
    drive(sess, [steps.Click(150, 150, "left", 1000)], pause=0.05)
    assert not sess.recorder.steps
    sess.toggle_pause()
    drive(sess, [steps.Click(150, 150, "left", 3000)], pause=0.05)
    assert len(sess.recorder.steps) == 1
    sess.stop()
    settle(1500)


def test_a_failed_save_is_reported_and_the_rest_are_kept(monkeypatch):
    real = store.save
    calls = {"n": 0}

    def flaky(doc, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        return real(doc, *a, **k)

    monkeypatch.setattr(store, "save", flaky)
    sess = make_session()
    got = []
    sess.finished.connect(lambda ids, note: got.append((ids, note)))
    sess.start(QPoint(150, 150))
    drive(sess, [steps.Click(150, 150, "left", 1000), steps.Click(300, 200, "left", 4000)], pause=0.1)
    sess.stop()
    settle(1800)
    ids, note = got[0]
    assert len(ids) == 1 and "could not be kept" in note and "disk full" in note


def test_the_pictures_are_not_held_in_memory_once_kept():
    sess = make_session()
    sess.start(QPoint(150, 150))
    drive(sess, [steps.Click(150, 150, "left", 1000)], pause=0.05)
    sess.stop()
    settle(1500)
    assert sess.recorder.steps[0].image.isNull()


# ---- inside the app ----
def make_ctl(**kw):
    wins = [Window(7, "Notepad", QRect(100, 100, 400, 300))]
    content = noise_image(2000, 1200, seed=11)
    return appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                             register_keys=False, grab_rect=lambda r: content.copy(r), protect=lambda h: True,
                             uia_ask=lambda x, y: uia.Described("OK", "button"), hook_factory=FakeHook, **kw)


def test_the_steps_action_has_a_hotkey_a_fallback_a_button_and_a_setting():
    assert "steps" in dict(appmod.ACTIONS) and store.DEFAULT_SETTINGS["hotkeys"]["steps"] and store.FALLBACK_HOTKEYS["steps"]
    assert len(set(store.DEFAULT_SETTINGS["hotkeys"].values())) == len(store.DEFAULT_SETTINGS["hotkeys"])
    assert store.DEFAULT_SETTINGS["steps_area"] == "window"
    assert make_ctl().settings["steps_area"] == "window"


def test_start_steps_listens_runs_and_ends_with_a_guide_dialog_of_the_steps_and_nothing_left_busy():
    ctl = make_ctl()
    assert ctl.start("steps") and ctl._busy and ctl.step_session is not None
    assert not ctl.start("region")  # busy: no other capture meanwhile
    sess = ctl.step_session
    drive(sess, [steps.Click(150, 150, "left", 1000), steps.Click(300, 200, "left", 4000)], pause=0.1)
    sess.stop()
    settle(1800)
    assert not ctl._busy and ctl.step_session is None and len(ctl.pending_guide) == 2
    dlg = ctl.guide_dialog
    assert dlg is not None and dlg.list.count() == 2 and "Steps" in dlg.title.text()
    assert [store.load(i).pin_text(1) for i in dlg.order()] == ["1", "2"]
    dlg.close()
    settle(100)
    assert ctl.guide_dialog is None


def test_stopping_with_no_clicks_says_so_and_frees_the_controller():
    ctl = make_ctl()
    ctl.start("steps")
    ctl.step_session.stop()
    settle(600)
    assert not ctl._busy and ctl.step_session is None and ctl.guide_dialog is None


def test_a_hook_that_cannot_be_installed_leaves_the_controller_free():
    class Refusing(FakeHook):
        def start(self):
            return False

    ctl = make_ctl()
    ctl._hook_factory = Refusing
    assert not ctl.start("steps") and not ctl._busy and ctl.step_session is None


class FakeUser32:
    """A made-up user32 for the hook thread: GetMessageW waits until PostThreadMessageW(WM_QUIT), like the real message loop."""

    class Fn:  # a system function: callable, and (like the real ones) able to carry argument types
        def __init__(self, f):
            self.f = f

        def __call__(self, *a):
            return self.f(*a)

    def __init__(self, refuse=False):
        import queue

        self.q = queue.Queue()
        self.calls = {"next": 0, "set": None, "unhook": 0, "unhook_thread": None, "set_thread": None}
        self.refuse = refuse
        self.CallNextHookEx = self.Fn(self._next)
        self.SetWindowsHookExW = self.Fn(self._set)
        self.UnhookWindowsHookEx = self.Fn(self._unhook)
        self.GetMessageW = self.Fn(self._get)
        self.PeekMessageW = self.Fn(lambda *a: 0)
        self.PostThreadMessageW = self.Fn(lambda tid, msg, w, l: self.q.put(msg))

    def _next(self, *a):
        self.calls["next"] += 1
        return 0

    def _set(self, kind, proc, module, tid):
        import threading

        self.calls["set"] = (kind, proc, tid)
        self.calls["set_thread"] = threading.get_ident()
        return 0 if self.refuse else 77

    def _unhook(self, h):
        import threading

        self.calls["unhook"] += 1
        self.calls["unhook_thread"] = threading.get_ident()

    def _get(self, msg, hwnd, a, b):
        return 0 if self.q.get() == steps.WM_QUIT else 1


class FakeKernel:
    class Fn(FakeUser32.Fn):
        pass

    def __init__(self):
        self.GetModuleHandleW = self.Fn(lambda name: 1)
        self.GetCurrentThreadId = self.Fn(lambda: 4242)


def test_the_mouse_hook_does_nothing_but_report_and_pass_on_and_lives_on_a_thread_of_its_own(monkeypatch):
    """With a made-up user32: the hook reports presses of the three buttons, ignores everything else, always calls the next hook, counts every
    message it hears, and is installed and removed by a thread that only waits for messages."""
    import ctypes
    import threading

    u = FakeUser32()
    monkeypatch.setattr(steps, "_hook_api", lambda: (u, FakeKernel()))
    seen = []
    hook = steps.MouseHook(seen.append)
    assert hook.start() and hook.running and u.calls["set"][0] == steps.WH_MOUSE_LL and u.calls["set"][2] == 0
    assert u.calls["set_thread"] != threading.get_ident(), "the hook is not installed on the caller's (the Qt) thread"
    proc = u.calls["set"][1]
    ms = steps._MSLLHOOKSTRUCT()
    ms.pt.x, ms.pt.y, ms.time = 40, 50, 999
    addr = ctypes.addressof(ms)
    proc(0, 0x201, addr)
    proc(0, 0x204, addr)
    proc(0, 0x200, addr)  # a move: not a click, but it is heard
    proc(-1, 0x201, addr)  # code < 0 must only be passed on
    assert [(c.x, c.y, c.button, c.t, c.seq, c.asked) for c in seen] == [(40, 50, "left", 999, 1, True), (40, 50, "right", 999, 2, True)]
    assert u.calls["next"] == 4 and hook.events == 3
    thread = hook._thread
    hook.stop()
    assert u.calls["unhook"] == 1 and not hook.running and not thread.is_alive()
    assert u.calls["unhook_thread"] == u.calls["set_thread"], "it is removed by the thread that installed it"

    def failing(c):
        raise RuntimeError("bug")

    hook2 = steps.MouseHook(failing)
    assert hook2.start()
    u.calls["next"] = 0
    u.calls["set"][1](0, 0x201, addr)  # a fault in the listener never reaches Windows, and the click goes on
    assert u.calls["next"] == 1
    hook2.stop()


def test_a_hook_windows_refuses_leaves_no_thread_behind_and_a_dropped_hook_thread_is_noticed(monkeypatch):
    import threading

    u = FakeUser32(refuse=True)
    monkeypatch.setattr(steps, "_hook_api", lambda: (u, FakeKernel()))
    hook = steps.MouseHook(lambda c: None)
    before = threading.active_count()
    assert not hook.start() and not hook.running
    assert threading.active_count() == before
    u2 = FakeUser32()
    monkeypatch.setattr(steps, "_hook_api", lambda: (u2, FakeKernel()))
    hook2 = steps.MouseHook(lambda c: None)
    assert hook2.start()
    u2.q.put(steps.WM_QUIT)  # the message loop ends by itself (a thread that died)
    hook2._thread.join(2)
    assert not hook2.running
    hook2.stop()
