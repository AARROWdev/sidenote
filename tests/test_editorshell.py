from conftest import as_static
import safetext
"""The Sidenote Editor window: the grid of captures and the open captures are pages of one window, one shown at a time (editorshell.py)."""
import os
import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

import app as appmod
import hotkeys
import store
from capture import Window
from conftest import noise_image
from document import Item

FAKE = (noise_image(400, 300, seed=3), QRect(0, 0, 400, 300))


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


def make():
    return appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False)


def two_captures(ctl):
    from PySide6.QtTest import QTest

    for n in (1, 2):
        ctl.start("screen")
        for _ in range(100):  # (waits for the capture itself, not a fixed time: a busy machine can take longer)
            QTest.qWait(50)
            if len(ctl.editors) == n:
                break
    assert len(ctl.editors) == 2
    for e in ctl.editors:
        e._dirty = False
    return ctl.editors


def test_every_capture_opens_in_the_one_editor_window_and_the_newest_is_shown():
    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    assert a.window() is shell and b.window() is shell
    assert shell.windowTitle().startswith("Sidenote Editor")
    assert shell.current_editor() is b and not shell.showing_library()
    assert shell.stack.count() == 3 and shell.stack.widget(0) is ctl.library  # (the grid first, then one page for each capture)
    assert shell.isVisible() and not a.isVisible() and b.isVisible()  # (one capture at a time)
    for e in ctl.editors:
        e.close()


def test_the_library_button_at_the_top_left_shows_the_grid_and_a_capture_chosen_there_comes_up_in_the_same_window():
    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    button = b.menuBar().cornerWidget(Qt.TopLeftCorner)
    assert isinstance(button, QPushButton) and button.text() == "Library"
    button.click()
    assert shell.showing_library() and ctl.library.isVisible() and ctl.library.list.count() == 2
    ctl.open_capture(a.canvas.doc.id)
    assert shell.current_editor() is a and len(ctl.editors) == 2  # (the page that was open is shown again, not a second one made)
    for e in ctl.editors:
        e.close()


def test_switching_to_another_capture_keeps_the_edits_of_the_one_that_is_left():
    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    shell.show_editor(a, save_current=False)
    a.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=50))
    a._dirty = True
    assert len(store.load(a.canvas.doc.id).items) == 0  # (not on disk yet: the autosave has not run)
    assert shell.show_editor(b)
    assert len(store.load(a.canvas.doc.id).items) == 1 and not a._dirty
    assert shell.show_editor(a)
    a.canvas.doc.add(Item("box", x=60, y=60, x2=80, y2=80))
    a._dirty = True
    assert shell.show_library_page()  # (the grid too)
    assert len(store.load(a.canvas.doc.id).items) == 2
    for e in ctl.editors:
        e.close()


def test_a_capture_that_cannot_be_kept_is_not_left_so_a_switch_never_costs_edits(monkeypatch):
    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    b._dirty = True
    monkeypatch.setattr(b, "save_library", lambda: setattr(b, "save_error", "disk full") or False)
    assert not shell.show_editor(a) and shell.current_editor() is b
    assert not shell.show_library_page() and shell.current_editor() is b
    assert "disk full" in b.status.currentMessage()
    b._dirty = False
    assert shell.show_library_page() and shell.showing_library()
    for e in ctl.editors:
        e.close()


def test_a_capture_opened_while_another_is_shown_keeps_the_first_ones_edits():
    ctl = make()
    a, b = two_captures(ctl)
    b.canvas.doc.add(Item("box", x=5, y=5, x2=35, y2=35))
    b._dirty = True
    ctl.open_capture(a.canvas.doc.id)
    assert len(store.load(b.canvas.doc.id).items) == 1 and ctl.shell.current_editor() is a
    for e in ctl.editors:
        e.close()


def test_closing_the_open_capture_goes_back_to_the_grid_and_the_window_title_follows_the_capture():
    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    b.title.setText("Login page")
    b.title.textEdited.emit("Login page")
    b.canvas.doc.title = "Login page"
    shell.retitle()
    assert shell.windowTitle() == "Sidenote Editor: Login page"
    b.close()
    assert ctl.editors == [a] and shell.showing_library() and shell.windowTitle() == "Sidenote Editor"
    a.close()
    assert ctl.editors == [] and shell.showing_library() and shell.stack.count() == 1


def test_closing_the_window_closes_every_capture_and_one_that_wants_to_stay_keeps_the_window(monkeypatch):
    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    b._dirty = True
    monkeypatch.setattr(b, "save_library", lambda: setattr(b, "save_error", "disk full") or False)
    monkeypatch.setattr(b, "ask_unsaved", lambda why: "stay")
    shell.close()
    assert shell.isVisible() and b in ctl.editors  # (it said Stay: the window and the capture stay)
    b._dirty = False
    shell.close()
    assert not shell.isVisible() and ctl.editors == []


def test_the_editor_window_is_one_of_the_windows_a_capture_leaves_out_of_the_choices():
    ctl = make()
    a, b = two_captures(ctl)
    assert ctl._own_window_ids() == {int(ctl.shell.winId())}
    for e in ctl.editors:
        e.close()


def test_the_capture_panel_opens_on_its_own_and_never_brings_up_the_editor_window():
    ctl = make()
    ctl.show_capture_window()
    assert ctl.capture_window.isVisible() and ctl.shell is None and ctl.library is None
    ctl.capture_window.close()


def test_the_editor_window_has_no_capture_buttons_but_one_to_open_the_panel(monkeypatch):
    ctl = make()
    ctl.show_library()
    assert ctl.shell.isVisible() and ctl.shell.showing_library()
    texts = [b.text() for b in ctl.library.findChildren(QPushButton)]
    assert "Capture…" in texts and "CAPTURE IMAGE" not in texts and "CAPTURE VIDEO" not in texts
    shown = []
    monkeypatch.setattr(ctl, "show_capture_window", lambda tab=None: shown.append(tab))
    next(b for b in ctl.library.findChildren(QPushButton) if b.text() == "Capture…").click()
    assert shown == [None]
    ctl.shell.close()


def test_the_capture_panel_hides_and_returns_the_editor_window_while_it_shows_the_grid(monkeypatch):
    ctl = make()
    ctl.tray = object()  # (a tray icon exists, so the windows are hidden, not minimized)
    ctl.show_library()
    ctl.show_capture_window()
    gone = ctl.hide_own_windows()
    assert ctl.shell in gone and ctl.capture_window in gone and not ctl.shell.isVisible()
    ctl.bring_back(gone)
    assert ctl.shell.isVisible() and ctl.capture_window.isVisible()
    ctl.shell.close()
    ctl.capture_window.close()


def test_a_timed_capture_leaves_out_the_editor_window_not_a_native_window_made_for_each_page():
    import timedcapture as tc

    ctl = make()
    a, b = two_captures(ctl)
    job = tc._Job.__new__(tc._Job)
    job.ctl = ctl
    assert job._own() == {int(ctl.shell.winId())}
    assert not a.testAttribute(Qt.WA_NativeWindow) and not b.testAttribute(Qt.WA_NativeWindow)  # (asking for the window handle of a page would make one)
    for e in ctl.editors:
        e.close()


def test_a_picture_dropped_on_the_editor_window_is_imported_whichever_page_is_shown(tmp_path, monkeypatch):
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDropEvent

    ctl = make()
    a, b = two_captures(ctl)
    got = []
    monkeypatch.setattr(ctl, "import_files", lambda paths: got.append(list(paths)))
    path = tmp_path / "x.png"
    FAKE[0].save(str(path))
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(path))])
    ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
    assert ctl.shell.acceptDrops()
    ctl.shell.dropEvent(ev)
    assert [[os.path.normpath(p) for p in g] for g in got] == [[str(path)]]
    for e in ctl.editors:
        e.close()


def test_a_new_capture_does_not_switch_away_from_a_page_whose_save_failed(monkeypatch):
    """a hotkey, tray or file-open capture arriving while the shown capture cannot be kept: that one stays shown, with its message in view."""
    from PySide6.QtTest import QTest

    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    assert shell.show_editor(a)
    a.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=50))
    a._dirty = True
    real = a.save_library
    monkeypatch.setattr(a, "save_library", lambda: setattr(a, "save_error", "disk full") or False)
    ctl.start("screen")  # (a new capture, as a hotkey or the tray makes one)
    QTest.qWait(400)
    assert len(ctl.editors) == 3
    c = ctl.editors[-1]
    assert shell.current_editor() is a and a.isVisible() and not c.isVisible()  # (nothing was switched away from)
    import heavywork

    assert heavywork._window is a  # (a slow change's Cancel box still belongs to the capture that is shown)
    msg = a.status.currentMessage()
    assert "could not be kept" in msg and "disk full" in msg and "new capture" in msg and "strip" in msg  # (said on the page that stays in view)
    assert a._dirty and any(t.cid == c.canvas.doc.id for t in a.strip.tiles)  # (the edits are still there, and the new capture is in the strip)
    monkeypatch.setattr(a, "save_library", real)
    assert ctl.open_capture(c.canvas.doc.id) is c and shell.current_editor() is c  # (once a is kept the strip's click shows it)
    assert len(store.load(a.canvas.doc.id).items) == 1
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_a_new_capture_is_shown_as_before_when_the_shown_one_was_kept():
    from PySide6.QtTest import QTest

    ctl = make()
    a, b = two_captures(ctl)
    ctl.start("screen")
    QTest.qWait(400)
    assert ctl.shell.current_editor() is ctl.editors[-1] and len(ctl.editors) == 3
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def _failing_disk(monkeypatch, why="disk full"):
    def boom(doc, *a, **k):
        raise OSError(why)

    real = store.save
    monkeypatch.setattr(store, "save", boom)
    return real


def _tile(page, ed):
    return next(t for t in page.strip.tiles if t.cid == ed.canvas.doc.id)


def _keep_again(monkeypatch, real):
    monkeypatch.setattr(store, "save", real)


def test_a_capture_out_of_sight_that_cannot_be_kept_is_told_on_the_page_in_view_and_marked_in_the_strip(monkeypatch):
    """A hidden capture's failed save reaches the person on the shown page, its tile is marked (with its name),
    a capture waiting behind a failed page is marked "Waiting", and it is all undone once kept."""
    from PySide6.QtTest import QTest

    ctl = make()
    a, b = two_captures(ctl)
    shell = ctl.shell
    assert shell.show_editor(a)
    a.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=50))
    a._dirty = True
    real = _failing_disk(monkeypatch)
    ctl.start("screen")  # (a is shown and cannot be kept: the new capture waits)
    QTest.qWait(400)
    c = ctl.editors[-1]
    assert shell.current_editor() is a and not c.isVisible() and c.waiting and not a.waiting
    assert "Waiting" in _tile(a, c).label.text() and "Waiting" in _tile(a, c).toolTip()  # (the waiting one is marked)
    assert "Click its picture" in _tile(a, c).toolTip() and "shown once" not in _tile(a, c).toolTip()  # (no promise that nothing keeps)
    assert "Not kept" in _tile(a, a).label.text() and "disk full" in _tile(a, a).toolTip()  # (the page in view is marked too)
    c.canvas.doc.title = "Login page"
    c._dirty = True
    assert not c.save_library()  # (the autosave of a hidden page: it retries by itself, and tells the first time only)
    assert "Not kept" in _tile(a, c).label.text() and "disk full" in _tile(a, c).toolTip() and "Login page" in _tile(a, c).label.text()
    said = a.status.currentMessage()
    assert "Login page" in said and "disk full" in said and "red" in said and "strip" in said  # (said where the person looks)
    a.status.showMessage("x")
    assert not c.save_library() and a.status.currentMessage() == "x"  # (only the change is said, not every retry)
    _keep_again(monkeypatch, real)
    a.status.showMessage(said, 0)
    assert c.save_library() and c.unkept == ""
    assert a.status.currentMessage() == ""  # (the words that said it was not kept go with it)
    assert "Waiting" in _tile(a, c).label.text()  # (still waiting to be shown: kept, not shown)
    assert a.save_library() and "Not kept" not in _tile(a, a).label.text()
    assert ctl.open_capture(c.canvas.doc.id) is c and not c.waiting and "Waiting" not in _tile(c, c).label.text()
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_two_captures_that_cannot_be_kept_at_quit_are_asked_about_each_by_name(monkeypatch):
    """each question names its own capture (its title, or for an untitled capture when and from what it was taken), and sits
    over that capture's page, so "Close without keeping" can only be answered about the capture it is shown over."""
    ctl = make()
    a, b = two_captures(ctl)
    a.canvas.doc.title = "Login page"
    b.canvas.doc.title = ""
    b.canvas.doc.created = 1_700_000_000.0
    b.canvas.doc.source_app = "notepad.exe"
    asked = []

    def exec_(self):
        asked.append((self.text(), ctl.shell.current_editor()))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    _failing_disk(monkeypatch)
    for e in (a, b):
        e._dirty = True
    ctl.shell.close()
    assert len(asked) == 2 and ctl.editors == [a, b]  # (neither was closed: the box was dismissed, which is Keep editing)
    texts = [t for t, _ in asked]
    assert any("\u201cLogin page\u201d" in t and "disk full" in t for t in texts)
    untitled = next(t for t in texts if "notepad.exe" in t)
    assert "(untitled)" not in untitled and "from notepad.exe" in untitled and "taken " in untitled and "disk full" in untitled
    assert texts[0] != texts[1]
    for text, page in asked:  # each box sat over the capture it names
        assert page._name_for_boxes() in text
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_two_untitled_captures_are_told_apart_by_when_and_from_what_they_were_taken():
    ctl = make()
    a, b = two_captures(ctl)
    a.canvas.doc.created = 1_700_000_000.0
    b.canvas.doc.created = 1_700_000_060.0
    assert a._name_for_boxes() != b._name_for_boxes() and "(untitled)" not in a._name_for_boxes()
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def _shown_that_cannot_be_kept(ctl, monkeypatch):
    """a is shown with changes that cannot be kept (the disk is full): a new capture is opened, hidden, and it cannot be kept either."""
    from PySide6.QtTest import QTest

    a, b = two_captures(ctl)
    assert ctl.shell.show_editor(a)
    a.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=50))
    a._dirty = True
    real = _failing_disk(monkeypatch)
    ctl.start("screen")
    QTest.qWait(400)
    return a, ctl.editors[-1], real


def test_a_note_about_a_capture_that_is_closed_is_taken_away(monkeypatch):
    """closing the hidden failing capture (answering "Close without keeping") takes its words off the shown page."""
    ctl = make()
    a, c, real = _shown_that_cannot_be_kept(ctl, monkeypatch)
    c.canvas.doc.title = "Bee"
    c._dirty = True
    assert not c.save_library()
    assert "Bee" in a.status.currentMessage()
    monkeypatch.setattr(c, "ask_unsaved", lambda why: "leave")
    c.close()
    assert c not in ctl.editors and "Bee" not in a.status.currentMessage() and ctl._hidden_note is None
    monkeypatch.setattr(store, "save", real)
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_the_words_follow_the_page_in_view_and_a_second_failure_is_not_lost(monkeypatch):
    """the words stay on the page they were said on (they go when the person moves), and when one capture is kept while another
    still cannot be, the words are about the one that still cannot be kept."""
    ctl = make()
    a, bb, real = _shown_that_cannot_be_kept(ctl, monkeypatch)
    bb.canvas.doc.title = "First"
    bb._dirty = True
    assert not bb.save_library()
    ctl.start("screen")
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    cc = ctl.editors[-1]
    cc.canvas.doc.title = "Second"
    cc._dirty = True
    assert not cc.save_library()
    assert "First" in a.status.currentMessage() and "Second" in a.status.currentMessage()  # (both are said on the page in view)
    monkeypatch.setattr(store, "save", real)  # (the disk is back)
    assert cc.save_library()  # (the second is kept; the first still cannot be)
    assert "First" in a.status.currentMessage() and "Second" not in a.status.currentMessage()  # (the first is still said)
    assert ctl.open_capture(bb.canvas.doc.id) is bb  # (the person moves to the first: a is kept on the way)
    assert "could not be kept" not in a.status.currentMessage()  # (the words go with the page they were said on)
    assert bb.save_library() and ctl.open_capture(a.canvas.doc.id) is a
    assert "could not be kept" not in a.status.currentMessage()
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def _answer(monkeypatch, label):
    """The real unsaved-changes box, answered with the button of this name (its page switch and its words are the real ones)."""
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == label))


def test_answering_a_box_over_a_hidden_capture_goes_back_to_the_page_the_person_was_on(monkeypatch):
    """closing a hidden capture that cannot be kept ("Close without keeping") leaves the page the person was on in view."""
    ctl = make()
    a, b = two_captures(ctl)
    assert ctl.shell.show_editor(a)
    b._dirty = True
    real = _failing_disk(monkeypatch)
    assert not b.save_library()
    _answer(monkeypatch, "Close without keeping")
    ctl.strip_close(b.canvas.doc.id)
    assert b not in ctl.editors and ctl.shell.current_editor() is a and ctl.shell.isVisible()
    monkeypatch.setattr(store, "save", real)
    a._dirty = False
    a.close()


def test_keep_editing_on_a_hidden_capture_keeps_it_in_view_when_the_window_closes(monkeypatch):
    """a capture the person chose to keep editing is still in view after the window's close loop, not hidden behind the grid."""
    ctl = make()
    a, b = two_captures(ctl)
    assert ctl.shell.show_editor(a)
    a._dirty = False
    b._dirty = True
    real = _failing_disk(monkeypatch)
    assert not b.save_library()
    _answer(monkeypatch, "Keep editing")
    ctl.shell.close()
    assert b in ctl.editors and ctl.shell.current_editor() is b and ctl.shell.isVisible()
    monkeypatch.setattr(store, "save", real)
    b._dirty = False
    b.close()


def test_an_untitled_failing_tile_is_named_as_the_note_names_it_and_a_single_capture_is_said_with_it(monkeypatch):
    """the tile's name is the note's name (the label is its short form); one capture gets "It", not "They"."""
    ctl = make()
    a, c, real = _shown_that_cannot_be_kept(ctl, monkeypatch)
    c.canvas.doc.created = 1_700_000_000.0
    c.canvas.doc.source_app = "notepad.exe"
    c._dirty = True
    assert not c.save_library()
    name = c._name_for_boxes()
    assert name in _tile(a, c).toolTip() and name in a.status.currentMessage()
    assert "It is marked in red" in a.status.currentMessage() and "They" not in a.status.currentMessage()
    assert "notepad" in _tile(a, c).label.text()
    monkeypatch.setattr(store, "save", real)
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_a_capture_from_another_day_says_its_date():
    import re

    ctl = make()
    a, b = two_captures(ctl)
    a.canvas.doc.created = 1_600_000_000.0
    assert re.search(r"\d{2} [A-Z][a-z]{2} \d{2}:\d{2}:\d{2}$", a._name_for_boxes()), a._name_for_boxes()
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_a_damaged_time_of_a_capture_does_not_break_the_strip_while_it_is_open(monkeypatch):
    """a stored "created" time the system cannot show (negative, or far past the year 3000) names the capture without a time: every strip
    refresh still works, and the other captures are still in the strip."""
    ctl = make()
    a, b = two_captures(ctl)
    for bad in (-1.0, 1.7e12, float("nan")):
        a.canvas.doc.created = bad
        ctl.refresh_strips()
        items = ctl.strip_items()
        assert any(i["id"] == b.canvas.doc.id for i in items) and any(i["id"] == a.canvas.doc.id for i in items)
        assert "Capture" in a._name_for_boxes() and a._short_name()
    from editor import capture_name, capture_short

    assert capture_name("", "x", -1.0) == "Capture from x" and capture_short("", "x", -1.0) == "x"  # (the guard itself, for a closed capture too)
    for e in list(ctl.editors):
        e._dirty = False
        e.close()


def test_the_page_the_person_was_on_comes_back_only_once_the_capture_has_closed(monkeypatch):
    """"Close without keeping" whose unredacted copy cannot be removed keeps the capture open in view: the page is not switched
    before the answer is carried out."""
    ctl = make()
    a, b = two_captures(ctl)
    assert ctl.shell.show_editor(a)
    b._dirty = True
    real = _failing_disk(monkeypatch)
    assert not b.save_library()
    _answer(monkeypatch, "Close without keeping")
    monkeypatch.setattr(b, "_remove_unsafe_copy", lambda: False)  # (the copy cannot be removed: the window must stay)
    ctl.strip_close(b.canvas.doc.id)
    assert b in ctl.editors and ctl.shell.current_editor() is b  # (the capture is still open, and in view)
    monkeypatch.setattr(store, "save", real)
    b._dirty = False
    b._remove_unsafe_copy = lambda: True
    b.close()
    assert b not in ctl.editors and ctl.shell.showing_library()  # (closing the page in view leads to the grid: nothing stale is shown)
    a._dirty = False
    a.close()


def test_a_closed_capture_keeps_its_name_in_the_strip(monkeypatch):
    """an untitled capture is named the same way while it is open and once it is closed (its tile, the question about it)."""
    ctl = make()
    a, b = two_captures(ctl)
    b.canvas.doc.title = ""
    b.canvas.doc.source_app = "chrome"
    b.canvas.doc.created = 1_700_000_000.0
    assert b.save_library()  # (kept as it is named: the closed tile reads what is on disk)
    name, short = b._name_for_boxes(), b._short_name()
    b._dirty = False
    ctl.strip_close(b.canvas.doc.id)
    assert b not in ctl.editors
    item = next(i for i in ctl.strip_items() if i["id"] == b.canvas.doc.id)
    assert item["name"] == name and item["short"] == short and "chrome" in item["short"]
    a._dirty = False
    a.close()


def test_a_successful_try_again_brings_the_person_back_to_the_page_they_were_on(monkeypatch):
    """"Try again" that works closes the capture and the page the person was on is shown (as "Close without keeping" does)."""
    ctl = make()
    a, b = two_captures(ctl)
    assert ctl.shell.show_editor(a)
    b._dirty = True
    real = _failing_disk(monkeypatch)
    assert not b.save_library()
    _answer(monkeypatch, "Try again")
    monkeypatch.setattr(store, "save", real)  # (the disk is back before the retry)
    ctl.strip_close(b.canvas.doc.id)
    assert b not in ctl.editors and ctl.shell.current_editor() is a
    a._dirty = False
    a.close()


def test_a_refused_close_leaves_no_page_to_come_back_to_later(monkeypatch):
    """"Close without keeping" that the unredacted copy refuses keeps the capture open and leaves nothing behind: once the person has gone
    to the grid, a later close of that capture (which asks nothing) leaves them on the grid, not on the page they were on before."""
    ctl = make()
    a, b = two_captures(ctl)
    assert ctl.shell.show_editor(a)
    b._dirty = True
    real = _failing_disk(monkeypatch)
    assert not b.save_library()
    _answer(monkeypatch, "Close without keeping")
    monkeypatch.setattr(b, "_remove_unsafe_copy", lambda: False)
    ctl.strip_close(b.canvas.doc.id)
    assert b in ctl.editors and b._back_to is None  # (refused: nothing is left to come back to)
    ctl.shell.show_library_page()
    monkeypatch.setattr(store, "save", real)
    monkeypatch.setattr(b, "_remove_unsafe_copy", lambda: True)
    b._dirty = False
    b.close()
    assert b not in ctl.editors and ctl.shell.showing_library()  # (the grid, where the person was)
    a._dirty = False
    a.close()


def test_the_window_title_drops_step_words_when_a_redaction_removes_them(tmp_path, monkeypatch):
    """the window title (taskbar, Alt+Tab, screen-share pickers) is refreshed when the words are removed, not only when the
    page changes. Expected: after the removal the title holds the neutral sentence."""
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    ctl = make()
    words = "Click “Invoice 4471 for Jane Doe” button"
    d, _ = appmod._new_document(noise_image(120, 80, seed=25), "", "S")
    d.title = words  # the title is the step words, as the recorder sets it
    d.step = {"words": words, "verb": "Click", "n": 1, "rect": [0, 0, 120, 80], "click": None}
    e = ctl.open_document(d)
    try:
        assert "Jane Doe" in ctl.shell.windowTitle()
        d.redact(QRect(0, 0, 120, 80), "block")  # the redaction covers the step: its words are removed
        e.canvas.changed.emit()
        assert "Jane Doe" not in ctl.shell.windowTitle(), ctl.shell.windowTitle()
    finally:
        e._dirty = False
        e.close()
