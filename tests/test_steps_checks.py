from conftest import as_static
import safetext
"""The step capture checks: the words of a step are private and a redaction takes them away everywhere; a password control says
nothing; UI Automation is walked with made-up COM objects (and every one is released); the hook is watched, removed on every way out and kept
off the Qt thread; a stuck UI Automation call is given up on; and the small things (double-click settings, the in-flight limit, GUIDs)."""
import ctypes
import json
import threading
import time
from ctypes import POINTER, c_int, c_int32, c_uint32, c_void_p, wintypes

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QMessageBox, QWidget

import app as appmod
import com
import export
import hotkeys
import steps
import stepsession
import store
import uia
from capture import Window
from conftest import noise_image
from document import Document
from test_steps import FakeHook, FakeKernel, FakeUser32, drive, grabber, make_ctl, make_session, settle

NAME = "Invoice 4471 for Jane Doe"
SENTENCE = "Click the “Invoice 4471 for Jane Doe” button"
NEUTRAL = "Click here (step 3)"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))


def step_doc(name=NAME, number=3, rect=(95, 45, 135, 65), private=False):
    r = steps.StepRecorder(grabber((300, 200)), double_ms=500, double_px=6)
    s = r.click(steps.Click(100, 50, "left", 1000))
    r.described(s, name, "button", rect, private)
    return steps.make_document(s, number, ["step capture"], created=5.0)


def strings(obj, path=""):
    """Every string in a saved document, with where it is."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from strings(v, f"{path}[{i}]")


# ---- the words go when the place they describe is redacted ----
def test_a_step_keeps_its_words_with_the_place_they_describe():
    doc = step_doc()
    assert doc.title == SENTENCE and doc.pins()[0].text == SENTENCE
    assert doc.step == {"n": 3, "verb": "Click", "words": SENTENCE, "named": True, "rect": [5, 5, 40, 20], "click": [10, 10]}
    assert json.loads(doc.dumps())["step"]["rect"] == [5, 5, 40, 20]
    store.save(doc)
    back = store.load(doc.id)
    assert back.step == doc.step


def test_every_place_the_words_are_stored_is_known_and_a_redaction_there_clears_all_of_them():
    doc = step_doc()
    found = sorted(p for p, s in strings(doc.to_dict()) if "Jane Doe" in s)
    assert found == ["items[0].text", "step.words", "title"], "a new place that holds the words must be added to Document.remove_step_words"
    assert doc.redact(QRect(0, 0, 20, 20)) and doc.take_notice() == "Step words removed" and doc.take_notice() == ""
    assert not [p for p, s in strings(doc.to_dict()) if "Jane" in s or "4471" in s]
    assert doc.title == NEUTRAL and doc.pins()[0].text == NEUTRAL and doc.step["words"] == NEUTRAL and doc.step["rect"] is None


def test_a_redaction_elsewhere_leaves_the_words_and_one_over_the_click_alone_takes_them():
    doc = step_doc()
    assert doc.redact(QRect(100, 100, 50, 50)) and doc.title == SENTENCE and doc.take_notice() == ""
    doc2 = step_doc()
    doc2.step["rect"] = None  # (no place known: the click itself counts)
    assert doc2.redact(QRect(8, 8, 6, 6)) and doc2.title == NEUTRAL
    doc3 = step_doc()
    assert doc3.redact(QRect(46, 26, 10, 10)) and doc3.title == NEUTRAL, "a redaction right beside the control counts as touching it"


def test_the_library_its_search_the_saved_file_and_a_written_guide_follow_the_redaction(tmp_path):
    doc = step_doc()
    store.save(doc)
    before = store.entries_by_id()[doc.id]
    assert "jane doe" in before["text"] and "Jane Doe" in before["title"]
    loaded = store.load(doc.id)
    assert loaded.redact(QRect(0, 0, 30, 30))
    store.save(loaded)
    after = store.entries_by_id()[doc.id]
    assert after["title"] == NEUTRAL and "jane" not in after["text"] and "4471" not in after["text"]
    raw = open(store.capture_path(doc.id) + "/doc.json", encoding="utf-8").read()
    assert "Jane" not in raw and "4471" not in raw
    out = export.export_guide([store.load(doc.id)], str(tmp_path / "g"), "G")
    md = open(out["markdown"], encoding="utf-8").read()
    assert "Jane" not in md and "step 3" in md
    assert not loaded.can_undo() and "Jane" not in repr(loaded._undo) + repr(loaded._redo), "sealed: undo cannot bring the words back with the pixels"


def test_undo_before_it_is_saved_brings_the_words_back_with_the_pixels():
    doc = step_doc()
    before = doc.base.copy()
    doc.redact(QRect(0, 0, 30, 30))
    assert doc.title == NEUTRAL
    doc.undo()
    assert doc.title == SENTENCE and doc.step["words"] == SENTENCE and doc.step["rect"] == [5, 5, 40, 20] and doc.level == 0
    assert doc.base == before


def test_what_the_person_wrote_is_theirs_and_only_the_recorded_sentence_is_replaced():
    doc = step_doc()
    doc.title = "Pay Jane's invoice"
    doc.redact(QRect(0, 0, 30, 30))
    assert doc.title == "Pay Jane's invoice" and doc.pins()[0].text == NEUTRAL and doc.step["words"] == NEUTRAL
    note = step_doc()
    note.pins()[0].text = "Then wait for Jane Doe"
    note.redact(QRect(0, 0, 30, 30))
    assert note.pins()[0].text == "Then wait for Jane Doe" and note.title == NEUTRAL


def test_the_status_line_says_when_step_words_were_removed():
    from canvas import Canvas

    cv = Canvas(step_doc())
    msgs = []
    cv.message.connect(msgs.append)
    assert cv.redact_areas([QRect(0, 0, 30, 30)]) == 1
    assert msgs and msgs[-1].endswith("Step words removed.")
    cv.close()


def test_a_neutral_step_is_not_changed_again_and_a_capture_that_is_not_a_step_is_untouched():
    doc = step_doc()
    doc.redact(QRect(0, 0, 30, 30))
    doc.take_notice()
    assert doc.redact(QRect(0, 0, 30, 30)) and doc.take_notice() == "" and doc.title == NEUTRAL
    plain = Document(noise_image(100, 100), "Notes from Jane Doe")
    plain.redact(QRect(0, 0, 50, 50))
    assert plain.title == "Notes from Jane Doe" and plain.step is None and "step" not in plain.to_dict()


def test_a_saved_step_record_is_read_back_carefully():
    doc = step_doc()
    data = doc.to_dict()
    data["step"] = {"n": "x", "words": 5}
    assert Document.from_dict(data, noise_image(10, 10)).step is None
    data["step"] = {"n": 99999999, "verb": "V" * 99, "words": "w" * 999, "rect": [1, 2, 3], "click": "ab"}
    d = Document.from_dict(data, noise_image(10, 10)).step
    assert d["n"] == 100000 and len(d["verb"]) <= 20 and len(d["words"]) <= 200 and d["rect"] is None and d["click"] is None


# ---- a password control says nothing ----
def test_a_password_step_is_always_click_here_with_no_window_title_and_no_place():
    doc = step_doc(name="the secret value", private=True)
    assert doc.title == "Click here" and doc.pins()[0].text == "Click here" and doc.step["rect"] is None and doc.step["words"] == "Click here"
    assert "secret" not in doc.dumps()
    r = steps.StepRecorder(grabber())
    s = r.click(steps.Click(100, 50, "left", 1000))
    assert s.text == "Click here"
    r.described(s, "", "text box", None, True)
    assert s.text == "Click here" and s.private and s.words_rect is None
    assert r.click(steps.Click(101, 50, "left", 1200)) is None and s.verb == "Double-click" and s.text == "Double-click here"


# ---- UI Automation with made-up COM objects ----
class Node:
    def __init__(self, ctype, name="", password=False, rect=(10, 20, 110, 60), parent=None):
        self.ctype, self.name, self.password, self.rect, self.parent = ctype, name, password, rect, parent
        self.name_reads = 0
        self.fail_type = False


class FakeCom:
    """COM objects made in Python: each reference handed out is its own object with its own Release count."""

    ole = ctypes.WinDLL("oleaut32")
    ole.SysAllocString.restype = c_void_p
    ole.SysAllocString.argtypes = [ctypes.c_wchar_p]

    def __init__(self):
        self.refs = []  # every object made
        self.node_at = {}

    def make(self, slots, node=None, name="fake"):
        ref = {"rel": 0, "node": node, "name": name}
        self.refs.append(ref)
        fns = {}

        def rel(this):
            ref["rel"] += 1
            return 1

        sig = ctypes.WINFUNCTYPE
        fns[0] = sig(c_int32, c_void_p, c_void_p, c_void_p)(lambda this, iid, out: -2147467262)
        fns[1] = sig(c_uint32, c_void_p)(lambda this: 2)
        fns[2] = sig(c_uint32, c_void_p)(rel)
        fns.update(slots)
        size = max(fns) + 1
        nope = sig(c_int32, c_void_p)(lambda this: -2147467263)
        keep = [nope]
        for i in range(size):
            if i not in fns:
                fns[i] = nope
        table = (c_void_p * size)(*[ctypes.cast(fns[i], c_void_p).value for i in range(size)])
        obj = ctypes.c_void_p(ctypes.addressof(table))
        ref.update(fns=fns, table=table, obj=obj, keep=keep, ptr=c_void_p(ctypes.addressof(obj)))
        return ref

    def element(self, node):
        sig = ctypes.WINFUNCTYPE

        def ctype(this, out):
            if node.fail_type:
                return -2147467259
            ctypes.cast(out, POINTER(c_int))[0] = node.ctype
            return 0

        def name(this, out):
            node.name_reads += 1
            ctypes.cast(out, POINTER(c_void_p))[0] = FakeCom.ole.SysAllocString(node.name) if node.name else None
            return 0

        def password(this, out):
            ctypes.cast(out, POINTER(c_int))[0] = 1 if node.password else 0
            return 0

        def rect(this, out):
            r = ctypes.cast(out, POINTER(wintypes.RECT)).contents
            r.left, r.top, r.right, r.bottom = node.rect
            return 0

        def offscreen(this, out):
            ctypes.cast(out, POINTER(c_int))[0] = 1 if getattr(node, "offscreen", False) else 0
            return 0

        slots = {21: sig(c_int32, c_void_p, c_void_p)(ctype), 23: sig(c_int32, c_void_p, c_void_p)(name),
                 35: sig(c_int32, c_void_p, c_void_p)(password), 38: sig(c_int32, c_void_p, c_void_p)(offscreen),
                 43: sig(c_int32, c_void_p, c_void_p)(rect)}
        ref = self.make(slots, node, "element")
        self.node_at[ref["ptr"].value] = node
        return ref

    def session(self, start_node):
        sig = ctypes.WINFUNCTYPE

        def from_point(this, pt, out):
            ctypes.cast(out, POINTER(c_void_p))[0] = self.element(start_node)["ptr"].value
            return 0

        def parent(this, el, out):
            node = self.node_at[el]
            ctypes.cast(out, POINTER(c_void_p))[0] = self.element(node.parent)["ptr"].value if node.parent else None
            return 0

        auto = self.make({7: sig(c_int32, c_void_p, ctypes.c_int64, c_void_p)(from_point)}, name="IUIAutomation")
        walker = self.make({3: sig(c_int32, c_void_p, c_void_p, c_void_p)(parent)}, name="walker")
        return uia._Session(com.Obj(auto["ptr"], "IUIAutomation"), com.Obj(walker["ptr"], "IUIAutomationTreeWalker"))

    def all_released_once(self):
        return all(r["rel"] == 1 for r in self.refs)


def walk(node):
    fake = FakeCom()
    s = fake.session(node)
    try:
        return s.describe(5, 5), fake
    finally:
        s.close()


def test_a_button_is_named_with_its_own_kind_and_place_and_every_object_is_released():
    live = com.live_count()
    win = Node(50032, "Report - Jane Doe.docx", rect=(0, 0, 800, 600))
    button = Node(50000, "Save", rect=(100, 40, 180, 70), parent=win)
    icon = Node(50006, "", rect=(104, 44, 124, 64), parent=button)  # an unnamed picture inside the button
    got, fake = walk(icon)
    assert got == uia.Described("Save", "button", (100, 40, 180, 70), False), "the kind and the place are those of what gave the name"
    assert fake.all_released_once() and com.live_count() == live


def test_a_list_item_a_tab_or_a_link_gives_its_kind_and_never_its_name():
    for ctype, kind in ((50007, "list item"), (50019, "tab"), (50005, "link"), (50004, "text box"), (50036, "table")):
        node = Node(ctype, "Invoice 4471 for Jane Doe", parent=Node(50032, "Mail - Jane Doe"))
        got, fake = walk(node)
        assert got.name == "" and got.kind == kind and not got.private, ctype
        assert node.name_reads == 0 and node.parent.name_reads == 0, "the name was never even read"
        assert fake.all_released_once()


def test_an_unnamed_label_control_does_not_borrow_the_name_of_a_window_above_it():
    win = Node(50032, "Budget 2026 - Jane Doe.xlsx")
    got, fake = walk(Node(50000, "", parent=win))
    assert got.name == "" and got.kind == "button" and fake.all_released_once() and win.name_reads == 0


def test_a_password_control_or_anything_above_it_gives_nothing_and_its_name_is_never_read():
    pw = Node(50004, "hunter2 is my password", password=True)
    got, fake = walk(pw)
    assert got == uia.Described("", "", None, True) and pw.name_reads == 0 and fake.all_released_once()
    icon = Node(50006, "", parent=Node(50000, "Show password", password=True))  # the control the name would come from is a password one
    got, fake = walk(icon)
    assert got.private and got.name == "" and icon.parent.name_reads == 0 and fake.all_released_once()


def test_describe_keeps_a_private_answer_private(monkeypatch):
    monkeypatch.setattr(uia, "_ask", lambda x, y: uia.Described("secret", "text box", (1, 2, 3, 4), True))
    assert uia.describe(1, 1) == uia.Described("", "", None, True)
    monkeypatch.setattr(uia, "_ask", lambda x, y: uia.Described("OK", "button", [1, 2, 3, 4]))
    assert uia.describe(1, 1) == uia.Described("OK", "button", (1, 2, 3, 4), False)


def test_a_failure_part_way_down_the_walk_still_releases_everything():
    live = com.live_count()
    win = Node(50032, "w")
    inner = Node(50006, "", parent=win)
    win.fail_type = True  # the second level cannot be read
    fake = FakeCom()
    s = fake.session(inner)
    with pytest.raises(com.ComError):
        s.describe(1, 1)
    s.close()
    assert fake.all_released_once() and com.live_count() == live


# ---- the hook is watched, and removed on every way out ----
class CountingHook(FakeHook):
    def __init__(self, on_click):
        super().__init__(on_click)
        self.events = 0
        self.stops = 0

    def stop(self):
        self.stops += 1
        super().stop()


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def wait_for(cond, seconds=3.0):
    """Waits for something another thread does (its signals reach this thread through the event loop)."""
    from PySide6.QtCore import QCoreApplication

    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)
    return cond()


def make_watched(positions):
    clock = Clock()
    it = iter(positions)
    last = [(0, 0)]

    def cursor():
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]

    wins = [Window(7, "Notepad", QRect(100, 100, 400, 300))]
    content = noise_image(2000, 1200, seed=11)
    sess = stepsession.StepSession({"pin_color": "#ff3b30"}, lambda own=(): wins, lambda r: content.copy(r), lambda hwnd=0: "notepad", lambda h: True,
                                   lambda: [], ask=lambda x, y: uia.Described(), hook_factory=CountingHook, clock=clock, cursor_pos=cursor)
    return sess, clock


def test_a_hook_that_windows_turned_off_is_noticed_and_the_bar_says_so_instead_of_recording():
    sess, clock = make_watched([(i, i) for i in range(1, 20)])
    assert sess.start(QPoint(1, 1))
    for _ in range(stepsession.WATCH_STRIKES):  # the pointer moves, the hook hears nothing
        clock.t += 1.1
        sess._tick()
    assert sess.dead and sess.bar.dead and "Recording stopped: Windows turned off the click listener" in sess.bar.label.text()
    assert not sess.hook.running and not sess.bar.pause.isEnabled()
    got = []
    sess.finished.connect(lambda ids, note: got.append(note))
    sess.stop()
    settle(300)
    assert got and "Windows turned off the click listener" in got[0]


def test_a_hook_that_hears_the_mouse_is_not_taken_for_dead_and_a_still_pointer_is_not_either():
    sess, clock = make_watched([(i, i) for i in range(1, 20)])
    sess.start(QPoint(1, 1))
    for _ in range(8):
        clock.t += 1.1
        sess.hook.events += 40  # moves heard
        sess._tick()
    assert not sess.dead
    sess2, clock2 = make_watched([(5, 5)] * 20)  # the pointer does not move: nothing to hear
    sess2.start(QPoint(1, 1))
    for _ in range(8):
        clock2.t += 1.1
        sess2._tick()
    assert not sess2.dead
    for s in (sess, sess2):
        s.stop()
    settle(300)


def test_a_hook_thread_that_ended_is_noticed_at_once():
    sess, clock = make_watched([(1, 1)] * 5)
    sess.start(QPoint(1, 1))
    sess.hook.running = False
    clock.t += 1.1
    sess._tick()
    assert sess.dead
    sess.stop()
    settle(300)


def test_a_start_that_fails_after_the_hook_went_in_takes_the_hook_out_again():
    class Boom(CountingHook):
        pass

    wins = [Window(7, "Notepad", QRect(100, 100, 400, 300))]
    sess = stepsession.StepSession({}, lambda own=(): wins, lambda r: noise_image(10, 10), lambda hwnd=0: "", lambda h: True, lambda: [],
                                   ask=lambda x, y: uia.Described(), hook_factory=Boom)
    sess.bar.place_top_center = lambda p: (_ for _ in ()).throw(RuntimeError("no screen"))
    with pytest.raises(RuntimeError):
        sess.start(QPoint(1, 1))
    assert not sess.hook.running and sess.hook.stops >= 1 and sess.ended


def test_a_refused_hook_leaves_no_describer_thread_and_no_session_behind():
    class Refusing(CountingHook):
        def start(self):
            return False

    def uia_threads():
        return [t for t in threading.enumerate() if t.name == "sidenote-uia"]

    before = len(uia_threads())
    ctl = make_ctl()
    ctl._hook_factory = Refusing
    for _ in range(2):
        assert not ctl.start("steps") and not ctl._busy and ctl.step_session is None
    end = time.monotonic() + 3
    while len(uia_threads()) > before and time.monotonic() < end:
        time.sleep(0.02)
    assert len(uia_threads()) == before


# ---- Quit while steps are being recorded ----
def test_quit_stops_and_keeps_the_steps_first_and_then_quits(monkeypatch):
    ctl = make_ctl()
    quits = []
    monkeypatch.setattr(appmod.QGuiApplication, "quit", staticmethod(lambda: quits.append(1)))
    ctl.start("steps")
    sess = ctl.step_session
    drive(sess, [steps.Click(150, 150, "left", 1000)], pause=0.1)
    ctl.quit()
    assert sess.stopping and not sess.hook.running and not quits, "it has not quit yet: the step is still being kept"
    settle(1800)
    assert quits == [1] and ctl.step_session is None and not ctl._busy
    assert len([e for e in store.entries() if "step capture" in e["tags"]]) == 1
    assert ctl.guide_dialog is None, "no dialog is opened for a program that is quitting"


# ----
def test_an_answer_that_comes_before_its_step_is_made_is_used_when_the_step_arrives():
    sess = make_session()
    sess.start(QPoint(150, 150))
    sess._answer(7, uia.Described("Save", "button", (160, 140, 200, 170)))
    sess.on_click(steps.Click(150, 150, "left", 1000, seq=7, asked=True))
    step = sess.recorder.steps[0]
    assert step.text == "Click the “Save” button" and step.words_rect is not None and not sess._early
    sess.stop()
    settle(1200)


def test_clicks_on_any_open_window_of_sidenotes_are_not_steps_and_are_not_offered_as_windows():
    ctl = make_ctl()
    box = QWidget()
    box.setGeometry(1000, 600, 200, 100)
    box.show()
    seen = []
    ctl._windows = lambda own=(): seen.append(set(own)) or [Window(7, "Notepad", QRect(100, 100, 400, 300))]
    ctl.start("steps")
    sess = ctl.step_session
    try:
        drive(sess, [steps.Click(1100, 650, "left", 1000)], pause=0.05)
        assert not sess.recorder.steps
        drive(sess, [steps.Click(150, 150, "left", 2000)], pause=0.05)
        assert len(sess.recorder.steps) == 1 and int(box.winId()) in seen[-1]
    finally:
        sess.stop()
        settle(1300)
        box.close()


def test_one_click_that_cannot_be_pictured_does_not_lose_the_rest_of_the_batch_or_confuse_the_next_double_click(monkeypatch):
    import capture

    monkeypatch.setattr(capture, "screen_rects", lambda: [(QRect(0, 0, 640, 480), 1.0)])
    content = noise_image(2000, 1200, seed=11)
    calls = {"n": 0}

    def grab(rect):
        calls["n"] += 1
        if calls["n"] <= 2:  # the window's picture fails, and so does the screen fallback, for the first click
            raise ValueError("That area is not on any screen.")
        return content.copy(rect)

    wins = [Window(7, "Notepad", QRect(100, 100, 400, 300))]
    sess = stepsession.StepSession({"pin_color": "#ff3b30"}, lambda own=(): wins, grab, lambda hwnd=0: "notepad", lambda h: True, lambda: [],
                                   ask=lambda x, y: uia.Described("Save", "button"), hook_factory=FakeHook)
    sess.start(QPoint(150, 150))
    sess.hook.on_click(steps.Click(150, 150, "left", 1000))
    sess.hook.on_click(steps.Click(151, 150, "left", 1100))  # (close behind: but the first was never a step, so this is no double click)
    settle(200)
    assert sess.failed == 1 and len(sess.recorder.steps) == 1 and sess.recorder.steps[0].verb == "Click"
    assert "could not be pictured" in sess.bar.label.text()
    got = []
    sess.finished.connect(lambda ids, note: got.append((ids, note)))
    sess.stop()
    settle(1500)
    assert len(got[0][0]) == 1 and "1 click(s) could not be pictured" in got[0][1]


def test_a_window_that_cannot_be_pictured_falls_back_to_the_screen_with_no_title_band(monkeypatch):
    import capture

    monkeypatch.setattr(capture, "screen_rects", lambda: [(QRect(0, 0, 640, 480), 1.0)])
    content = noise_image(2000, 1200, seed=11)

    def grab(rect):
        if rect.width() == 400:
            raise ValueError("That area is not on any screen.")
        return content.copy(rect)

    wins = [Window(7, "Secret plans.docx", QRect(100, 100, 400, 300))]
    sess = stepsession.StepSession({}, lambda own=(): wins, grab, lambda hwnd=0: "winword", lambda h: True, lambda: [],
                                   ask=lambda x, y: uia.Described(), hook_factory=FakeHook)
    sess.start(QPoint(1, 1))
    sess.on_click(steps.Click(150, 150, "left", 1000))
    s = sess.recorder.steps[0]
    assert s.image.width() == 640 and s.title == "" and s.words_rect is None and s.text == "Click here" and s.app == "winword"
    sess.stop()
    settle(1200)


def test_a_stuck_ui_automation_call_is_given_up_on_and_a_fresh_thread_answers_the_next_question():
    release = threading.Event()
    asked = []

    def ask(x, y):
        asked.append(x)
        if x == 1:
            release.wait(10)  # stuck
        return uia.Described(f"n{x}", "button")

    clock = Clock()
    d = stepsession._Describer(ask, clock)
    got = []
    d.got.connect(lambda token, ans: got.append((token, ans.name)))
    d.start()
    d.request(1, 1, 0)
    assert wait_for(lambda: asked)
    clock.t += stepsession.STUCK_MS / 1000 + 1
    d.request(2, 2, 0)
    assert wait_for(lambda: (2, "n2") in got) and d.restarts == 1
    release.set()
    wait_for(lambda: False, 0.3)
    assert (1, "n1") not in got, "the answer of the call that was given up on is not wanted"
    d.close()


def test_a_question_that_waited_too_long_is_not_asked_at_all():
    asked = []
    clock = Clock()
    d = stepsession._Describer(lambda x, y: asked.append(x) or uia.Described("x", "button"), clock)
    got = []
    d.got.connect(lambda token, ans: got.append((token, ans.name)))
    d.start()
    d.request(5, 5, 5, wait_ms=-1)  # its deadline has passed
    assert wait_for(lambda: got)
    assert got == [(5, "")] and asked == []
    d.close()


def test_the_limit_counts_each_waiting_step_once(monkeypatch):
    monkeypatch.setattr(stepsession, "MAX_IN_FLIGHT", 3)
    gate = threading.Event()
    sess = make_session(ask=lambda x, y: (gate.wait(2.5), uia.Described())[1])
    sess.start(QPoint(150, 150))
    drive(sess, [steps.Click(150 + 40 * i, 150, "left", 1000 + 2000 * i) for i in range(5)], pause=0.02)
    assert len(sess.recorder.steps) == 3 and sess.skipped == 2
    sess.stop()
    gate.set()
    settle(1800)


# ---- the person's own double-click settings ----
def test_the_double_click_time_and_distance_are_the_systems(monkeypatch):
    class U:
        class Fn(FakeUser32.Fn):
            pass

        def __init__(self, ms, cx):
            self.GetDoubleClickTime = self.Fn(lambda: ms)
            self.GetSystemMetrics = self.Fn(lambda i: cx if i == 36 else 0)

    monkeypatch.setattr(steps, "_hook_api", lambda: (U(900, 8), FakeKernel()))
    assert steps.system_double_click() == (900, 4)
    r = steps.StepRecorder(grabber())
    assert r.double_ms == 900 and r.double_px == 4
    a = r.click(steps.Click(100, 50, "left", 1000))
    assert r.click(steps.Click(102, 50, "left", 1800)) is None and a.verb == "Double-click"  # 800 ms apart is a double click for this person
    monkeypatch.setattr(steps, "_hook_api", lambda: (U(20, 0), FakeKernel()))
    assert steps.system_double_click() == (steps.DOUBLE_CLICK_MS, steps.DOUBLE_CLICK_PIXELS), "a nonsense answer is not trusted"


def test_without_windows_saying_the_double_click_uses_the_old_numbers():
    assert steps.system_double_click() == (steps.DOUBLE_CLICK_MS, steps.DOUBLE_CLICK_PIXELS)  # (conftest refuses the real user32)


def test_a_click_whose_picture_fails_is_not_remembered_as_the_first_of_a_double_click():
    seq = iter([ValueError("off screen"), None])
    base = grabber()

    def grab(p):
        e = next(seq, None)
        if isinstance(e, Exception):
            raise e
        return base(p)

    r = steps.StepRecorder(grab, double_ms=500, double_px=6)
    with pytest.raises(ValueError):
        r.click(steps.Click(100, 50, "left", 1000))
    s = r.click(steps.Click(101, 50, "left", 1100))
    assert s is not None and s.verb == "Click" and len(r.steps) == 1


# ---- a guide prints a note that is not the recorded sentence ----
def test_a_guide_prints_the_old_sentence_under_an_edited_title_no_more_and_keeps_a_note_the_person_wrote(tmp_path):
    doc = step_doc(name="Save")
    assert export.guide_notes(doc) == []
    doc.title = "Press Save to keep your work"
    assert export.guide_notes(doc) == [], "the recorder's own sentence is not printed under the person's heading"
    doc.pins()[0].text = "Wait for the green light"
    assert export.guide_notes(doc) == ["Wait for the green light"]
    plain = Document(noise_image(20, 20), "Same words")
    from document import Item

    plain.add(Item(kind="pin", x=1, y=1, text="Same words"))
    assert export.guide_notes(plain) == ["Same words"], "a capture that is not a recorded step keeps its single note, even if it repeats the title"
    legacy = Document(noise_image(20, 20), "Click here")
    legacy.tags = ["step capture"]
    legacy.add(Item(kind="pin", x=1, y=1, text="Click here"))
    assert export.guide_notes(legacy) == []


# ----
def test_a_bad_guid_is_a_value_error_whatever_is_wrong_with_it():
    for bad in ("{1-2-3-4-5}", "", "{zzzzzzzz-0000-0000-0000-000000000000}", "{12345678-1234-1234-1234-12345678901}", "{1-2}"):
        with pytest.raises(ValueError):
            com.guid(bad)
    assert com.guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}").a == 0xBCDE0395


def test_starting_com_checks_the_answer(monkeypatch):
    class Ole:
        def __init__(self, hr):
            self.CoInitializeEx = lambda *a: hr

    monkeypatch.setattr(com, "_local", threading.local())
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: Ole(-2147467259))
    with pytest.raises(com.ComError):
        com.ensure_apartment()
    for ok in (0, 1, -2147417850):  # S_OK, S_FALSE, RPC_E_CHANGED_MODE (Qt started COM the other way)
        monkeypatch.setattr(com, "_local", threading.local())
        monkeypatch.setattr(ctypes, "WinDLL", lambda name, ok=ok: Ole(ok))
        com.ensure_apartment()


def test_the_unused_helpers_are_gone():
    assert not hasattr(steps, "now_ms") and not hasattr(steps.StepRecorder, "edit") and not hasattr(steps.StepRecorder, "drop")
    assert not hasattr(steps.StepRecorder, "drop_last") and not hasattr(steps.Step, "named")


# ---- the words follow the picture through every change to it ----
def mid_doc():
    """A step whose control is away from the corners (the words came from (120, 90, 60, 24), the click at (140, 100) of a 300x200 picture)."""
    doc = step_doc()
    doc.step["rect"] = [120, 90, 60, 24]
    doc.step["click"] = [140, 100]
    return doc


def _bordered_then_trimmed(doc):
    assert doc.expand(30, 20, 10, 10, "#ffffff")
    assert doc.trim()


TRANSFORMS = {
    # name: (what to do, where a point of the old picture is afterwards)
    "crop": (lambda d: d.crop(QRect(20, 10, 200, 150)), lambda x, y: (x - 20, y - 10)),
    "trim": (_bordered_then_trimmed, lambda x, y: (x, y)),
    "resize": (lambda d: d.resize(150, 100), lambda x, y: (x / 2, y / 2)),
    "expand": (lambda d: d.expand(100, 40, 10, 10, "#ffffff"), lambda x, y: (x + 100, y + 40)),
    "rotate90": (lambda d: d.rotate(90), lambda x, y: (200 - y, x)),
    "rotate180": (lambda d: d.rotate(180), lambda x, y: (300 - x, 200 - y)),
    "rotate270": (lambda d: d.rotate(270), lambda x, y: (y, 300 - x)),
    "flip_h": (lambda d: d.flip(True), lambda x, y: (300 - x, y)),
    "flip_v": (lambda d: d.flip(False), lambda x, y: (x, 200 - y)),
    "cut": (lambda d: d.cut_strip(True, 20, 60), lambda x, y: (x - 40 if x >= 60 else x, y)),
}


@pytest.mark.parametrize("name", sorted(TRANSFORMS))
def test_after_the_picture_is_changed_a_redaction_over_the_control_where_it_now_is_still_takes_the_words(name):
    do, where = TRANSFORMS[name]
    doc = mid_doc()
    do(doc)
    assert doc.title == SENTENCE, "changing the picture does not touch the words"
    cx, cy = where(140, 100)  # (the click: the middle of the control)
    assert doc.redact(QRect(round(cx) - 3, round(cy) - 3, 6, 6)), "the picture is big enough to hold the redaction"
    assert doc.title == NEUTRAL and doc.step["words"] == NEUTRAL and all(p.text == NEUTRAL for p in doc.pins())  # (a crop takes the pin with it)
    store.save(doc)
    raw = open(store.capture_path(doc.id) + "/doc.json", encoding="utf-8").read()
    assert "Jane" not in raw and "4471" not in raw
    entry = store.entries_by_id()[doc.id]
    assert entry["title"] == NEUTRAL and "jane" not in entry["text"] and "4471" not in entry["text"]
    assert not [p for p, t in strings(doc.to_dict()) if "Jane" in t]


@pytest.mark.parametrize("name", ["crop", "expand", "cut"])
def test_a_redaction_at_the_old_place_that_is_no_longer_the_control_leaves_the_words(name):
    do, where = TRANSFORMS[name]
    doc = mid_doc()
    do(doc)
    ox, oy = {"crop": (40, 20), "expand": (140, 100), "cut": (250, 100)}[name]  # (a place that is not the control now)
    assert doc.redact(QRect(ox - 3, oy - 3, 6, 6)) and doc.title == SENTENCE and doc.step["words"] == SENTENCE


def test_the_stored_place_moves_with_the_picture_and_undo_brings_it_back():
    doc = mid_doc()
    doc.expand(100, 40, 0, 0, "#ffffff")
    assert doc.step["rect"] == [220, 130, 60, 24] and doc.step["click"] == [240, 140]
    doc.resize(275, 120)  # (a quarter smaller each way is no whole number: it only has to stay close)
    assert abs(doc.step["rect"][0] - 220 * 275 / 400) <= 1 and abs(doc.step["rect"][1] - 130 * 120 / 240) <= 1
    doc.undo()
    doc.undo()
    assert doc.step["rect"] == [120, 90, 60, 24] and doc.step["click"] == [140, 100] and doc.title == SENTENCE


def test_cropping_the_control_out_of_the_picture_replaces_the_words_at_once():
    doc = mid_doc()
    assert doc.crop(QRect(0, 0, 100, 80)) == 0
    assert doc.title == NEUTRAL and doc.pins()[0].text == NEUTRAL and doc.step["words"] == NEUTRAL and doc.take_notice() == "Step words removed"
    keep = mid_doc()
    keep.crop(QRect(100, 70, 120, 100))  # the control is still in it
    assert keep.title == SENTENCE and keep.step["rect"] == [20, 20, 60, 24]


@pytest.mark.parametrize("vertical", [True, False])
def test_cutting_the_control_out_with_a_strip_replaces_the_words_at_once_wherever_the_seam_is(vertical):
    # a strip cut wholly over the control, and over the click, took the control out of the picture: the words may not stay in the title, the pin note,
    # doc.json or the library because the click was moved onto the seam
    ax = 0 if vertical else 1
    doc = mid_doc()
    lo, hi = (50, 250) if vertical else (70, 140)
    assert doc.cut_strip(vertical, lo, hi) != -1
    assert doc.title == NEUTRAL and doc.step["words"] == NEUTRAL and all(p.text == NEUTRAL for p in doc.pins())
    store.save(doc)
    raw = open(store.capture_path(doc.id) + "/doc.json", encoding="utf-8").read()
    assert "Jane" not in raw and "4471" not in raw
    assert store.entries_by_id()[doc.id]["title"] == NEUTRAL

    only_click = mid_doc()  # the same with only the click left as the place
    only_click.step["rect"] = None
    assert only_click.cut_strip(vertical, 130 if vertical else 90, 150 if vertical else 110) != -1
    assert only_click.title == NEUTRAL and only_click.step["words"] == NEUTRAL

    beside = mid_doc()  # a strip that does not touch the control or the click leaves the words
    assert beside.cut_strip(vertical, 20, 60) != -1
    assert beside.title == SENTENCE and beside.step["words"] == SENTENCE

    part = mid_doc()  # a strip over only a part of the control: the control is still there
    assert part.cut_strip(vertical, 150 if vertical else 95, 170 if vertical else 105) != -1
    assert part.title == SENTENCE


def test_rubbing_out_or_moving_pixels_over_the_control_replaces_the_words_but_elsewhere_does_not():
    from PySide6.QtGui import QImage
    import pixels

    far = mid_doc()
    assert far.erase([(20.0, 20.0)], 10) and far.title == SENTENCE
    over = mid_doc()
    assert over.erase([(150.0, 100.0)], 30) and over.title == NEUTRAL and over.step["words"] == NEUTRAL
    filled = mid_doc()
    assert filled.delete_pixels(pixels.rect_mask(filled.base.size(), QRect(130, 95, 20, 10)), "#00ff00") and filled.title == NEUTRAL
    moved = mid_doc()
    assert moved.move_pixels(pixels.rect_mask(moved.base.size(), QRect(125, 92, 50, 20)), 0, 60) and moved.title == NEUTRAL
    elsewhere = mid_doc()
    assert elsewhere.delete_pixels(pixels.rect_mask(elsewhere.base.size(), QRect(0, 150, 40, 40)), "#00ff00") and elsewhere.title == SENTENCE

