from conftest import as_static
import safetext
"""The capture flow and dialogs with a made-up screen (the real one is never touched) and no real hotkeys registered."""
import os

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMessageBox

import app as appmod
from capturewindow import WAY_LABELS
import hotkeys
import store
from capture import Window
from conftest import noise_image
from document import Item


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


FAKE = (noise_image(800, 600, seed=5), QRect(0, 0, 800, 600))


def make(**kw):
    return appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False, **kw)


def settle(ms):
    """Lets the app work for `ms`: events are handled and the thread that joins pictures gets its turn (a plain qWait does not give
    it the interpreter, which the real event loop does)."""
    import time

    from PySide6.QtCore import QCoreApplication

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def run_later(ctl, mode):
    """Starts a capture and runs the timer that waits before taking it."""
    ctl.start(mode)
    from PySide6.QtTest import QTest

    QTest.qWait(400)


def test_the_whole_screen_capture_opens_the_editor_and_keeps_the_capture():
    ctl = make()
    run_later(ctl, "screen")
    assert len(ctl.editors) == 1
    doc = ctl.editors[0].canvas.doc
    assert doc.base.size() == FAKE[0].size() and doc.base == FAKE[0]
    assert store.load(doc.id) is not None
    ctl.editors[0]._dirty = False
    ctl.editors[0].close()
    assert ctl.editors == []


def test_an_area_capture_keeps_only_the_chosen_part():
    """By default a dragged area stays on the screen with its handles until Enter takes it."""
    ctl = make()
    run_later(ctl, "region")
    assert len(ctl.pickers) == 1
    pk = ctl.pickers[0]
    assert ctl.settings["adjust_area"] is True and pk.model.adjust
    pk.model.press(QPoint(100, 50)); pk.model.release(QPoint(299, 149))
    pk._finish()
    assert ctl.editors == [] and ctl.pickers == [pk]  # not taken yet: the area is waiting to be adjusted
    pk.key(Qt.Key_Return)
    doc = ctl.editors[0].canvas.doc
    assert (doc.base.width(), doc.base.height()) == (200, 100)
    assert doc.base.pixel(0, 0) == FAKE[0].pixel(100, 50) and doc.base.pixel(199, 99) == FAKE[0].pixel(299, 149)
    assert ctl.pickers == [] and not ctl._busy
    ctl.editors[0]._dirty = False


def test_with_adjusting_switched_off_a_dragged_area_is_taken_the_moment_the_mouse_is_let_go():
    ctl = make()
    ctl.settings["adjust_area"] = False
    run_later(ctl, "region")
    pk = ctl.pickers[0]
    assert not pk.model.adjust
    pk.model.press(QPoint(100, 50)); pk.model.release(QPoint(299, 149))
    pk._finish()
    doc = ctl.editors[0].canvas.doc
    assert (doc.base.width(), doc.base.height()) == (200, 100) and ctl.pickers == []
    ctl.editors[0]._dirty = False


def test_canceling_the_picker_keeps_nothing_and_allows_the_next_capture():
    ctl = make()
    run_later(ctl, "region")
    ctl.pickers[0].model.cancel()
    ctl.pickers[0]._finish()
    assert ctl.editors == [] and store.entries() == [] and not ctl._busy
    run_later(ctl, "screen")
    assert len(ctl.editors) == 1
    ctl.editors[0]._dirty = False


def test_a_window_capture_offers_the_windows_in_picture_positions(monkeypatch):
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: [(QRect(1000, 200, 800, 600), 1.0)])  # a screen where the picture is
    wins = [Window(7, "Settings", QRect(1100, 300, 300, 200))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(1000, 200, 800, 600)), windows=lambda own=(): wins,
                            use_tray=False, register_keys=False)
    run_later(ctl, "window")
    pk = ctl.pickers[0]
    assert pk.model.windows[0].rect == QRect(100, 100, 300, 200)  # desktop position minus the picture's origin
    pk.model.press(QPoint(150, 150)); pk.model.release(QPoint(150, 150))
    pk._finish()
    assert (ctl.editors[0].canvas.doc.base.width(), ctl.editors[0].canvas.doc.base.height()) == (300, 200)
    ctl.editors[0]._dirty = False


def test_a_second_key_press_during_a_capture_is_ignored():
    ctl = make()
    ctl.start("region")
    ctl.start("screen")
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    assert len(ctl.pickers) == 1 and ctl.editors == []
    ctl.pickers[0].model.cancel(); ctl.pickers[0]._finish()


def test_a_failing_grab_is_reported_and_does_not_leave_the_app_stuck(monkeypatch):
    shown = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: shown.append(a[2]), "warning"))

    def bad():
        raise RuntimeError("no screen")

    ctl = appmod.Controller(grab=bad, windows=lambda own=(): [], use_tray=False, register_keys=False)
    run_later(ctl, "screen")
    assert not ctl._busy and shown and "no screen" in shown[0]
    ctl.start("bogus")
    assert not ctl._busy


def test_a_capture_can_be_copied_straight_away_and_the_editor_can_stay_closed():
    ctl = make()
    ctl.settings.update(copy_after_capture=True, open_editor_after_capture=False)
    run_later(ctl, "screen")
    assert ctl.editors == [] and len(store.entries()) == 1


def test_the_wait_setting_delays_the_capture():
    ctl = make()
    ctl.settings["delay_seconds"] = 1
    ctl.start("screen")
    from PySide6.QtTest import QTest

    QTest.qWait(300)
    assert ctl.editors == []
    QTest.qWait(1000)
    assert len(ctl.editors) == 1
    ctl.editors[0]._dirty = False


def test_hotkeys_are_registered_from_the_settings_and_problems_are_reported(monkeypatch):
    seen = []
    monkeypatch.setattr(hotkeys, "_register", lambda mods, key, hwnd=None, ident=0: seen.append(key) or 0)
    monkeypatch.setattr(hotkeys.Hotkeys, "set", lambda self, name, spec: (False, "taken") if name == "window" else (True, ""))
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=True)
    assert len(ctl.problems) == 1 and "Capture a window" in ctl.problems[0] and "taken" in ctl.problems[0]


def test_settings_refuse_a_combination_that_is_taken_or_used_twice(monkeypatch):
    hk = hotkeys.Hotkeys(lambda n: None)
    dlg = appmod.SettingsDialog(store.load_settings(), hk)
    ok = dlg.buttons.button(appmod.QDialogButtonBox.Ok)
    assert ok.isEnabled()
    dlg.fields["screen"].setText(dlg.fields["region"].text())
    assert not ok.isEnabled() and "share" in dlg.notes["screen"].text()
    dlg.fields["screen"].setText("Ctrl+Shift+F10")
    assert ok.isEnabled()
    dlg.fields["screen"].setText("Win+Shift+S")
    assert not ok.isEnabled() and "snipping" in dlg.notes["screen"].text()
    dlg.fields["screen"].setText("nonsense")
    assert not ok.isEnabled()


def test_settings_dialog_returns_what_was_entered():
    hk = hotkeys.Hotkeys(lambda n: None)
    dlg = appmod.SettingsDialog(store.load_settings(), hk)
    dlg.fields["region"].setText("Ctrl+Alt+R")
    dlg.delay.setValue(4)
    dlg.dark.setChecked(True)
    r = dlg.result_settings()
    assert r["hotkeys"]["region"] == "Ctrl+Alt+R" and r["delay_seconds"] == 4 and r["dark_margin"] is True


def test_the_library_lists_captures_and_deletes_the_selected(monkeypatch):
    ctl = make()
    for _ in range(2):
        run_later(ctl, "screen")
        ctl.editors[-1]._dirty = False
    lib = appmod.Library(ctl)
    lib.show()
    assert lib.list.count() == 2 and not lib.empty.isVisible()
    lib.list.item(0).setSelected(True)
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    lib.delete()
    assert lib.list.count() == 1 and len(store.entries()) == 1 and not lib.empty.isVisible()


def test_the_guide_dialog_writes_the_steps_in_the_order_given(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    ctl = make()
    ids = []
    for t in ("First", "Second"):
        run_later(ctl, "screen")
        ctl.editors[-1].canvas.doc.title = t
        ctl.editors[-1].save_library()
        ids.append(ctl.editors[-1].canvas.doc.id)
        ctl.editors[-1]._dirty = False
    dlg = appmod.GuideDialog(list(reversed(ids)), str(tmp_path))
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(out)))
    dlg.title.setText("How to")
    dlg.write()
    md = next(out.rglob("guide.md")).read_text(encoding="utf-8")
    assert md.index("Second") < md.index("First")
    assert len(list(out.rglob("step-0*.png"))) == 2


def test_the_icon_draws_at_every_size():
    ic = appmod.app_icon()
    assert not ic.isNull() and all(not ic.pixmap(s).isNull() for s in (16, 32, 64, 256))


def test_printscreen_is_the_default_and_a_taken_default_falls_back_with_a_notice(monkeypatch):
    assert store.DEFAULT_SETTINGS["hotkeys"]["region"] == "PrintScreen"
    taken = {"PrintScreen", "Alt+PrintScreen"}

    def fake_set(self, name, spec):
        if spec in taken:
            return False, "Another program already uses " + spec + "."
        self.specs[name] = spec
        return True, ""

    monkeypatch.setattr(hotkeys.Hotkeys, "set", fake_set)
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=True)
    assert ctl.held("region") == "Ctrl+Shift+F9" and ctl.held("window") == "Ctrl+Shift+F11" and ctl.held("screen") == "Ctrl+PrintScreen"
    assert len(ctl.notices) == 2 and "PrintScreen" in ctl.notices[0] and "Ctrl+Shift+F9" in ctl.notices[0]
    assert ctl.problems == []
    assert ctl.settings["hotkeys"]["region"] == "PrintScreen", "the setting itself is not rewritten"


def test_a_combination_the_person_chose_is_never_replaced_by_a_fallback(monkeypatch):
    s = store.load_settings()
    s["hotkeys"]["region"] = "Ctrl+Alt+R"
    store.save_settings(s)
    monkeypatch.setattr(hotkeys.Hotkeys, "set", lambda self, name, spec: (False, "taken") if spec == "Ctrl+Alt+R" else (True, ""))
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=True)
    assert ctl.notices == [] and len(ctl.problems) == 1 and "Ctrl+Alt+R" in ctl.problems[0]


def _scroll_world(content_h=900, body=300, step=120):
    from PySide6.QtGui import QPainter

    content = noise_image(200, content_h, seed=21)
    state = {"off": 0, "scrolls": 0, "protected": []}

    def grab_rect(rect):
        out = QImage(rect.width(), rect.height(), QImage.Format_ARGB32)
        out.fill(0xFFFFFFFF)
        p = QPainter(out)
        p.drawImage(0, 0, content.copy(0, state["off"], rect.width(), min(rect.height(), content.height() - state["off"])))
        p.end()
        return out

    def scroller(point, notches):
        state["scrolls"] += 1
        state["off"] = min(state["off"] + step, content.height() - body)
        return True

    return content, state, grab_rect, scroller


def _start_scroll(ctl, wins):
    from PySide6.QtTest import QTest

    ctl.start("scroll")
    QTest.qWait(400)
    pk = ctl.pickers[0]
    c = pk.model.windows[0].rect.center()
    pk.model.press(c); pk.model.release(c)
    pk._finish()


def test_a_scrolling_capture_joins_the_pictures_into_one_and_opens_the_editor():
    from PySide6.QtTest import QTest

    content, state, grab_rect, scroller = _scroll_world()
    wins = [Window(5, "Long page", QRect(100, 80, 200, 300))]
    protected = []
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=grab_rect, scroller=scroller, protect=protected.append, scroll_pause_ms=20)
    _start_scroll(ctl, wins)
    settle(1500)
    assert len(ctl.editors) == 1
    doc = ctl.editors[0].canvas.doc
    assert doc.base == content
    assert protected, "the control window was kept out of the pictures"
    assert ctl.scroll_bar is None and not ctl._busy
    ctl.editors[0]._dirty = False


def test_stop_keeps_what_was_captured_so_far():
    from PySide6.QtTest import QTest

    content, state, grab_rect, scroller = _scroll_world(content_h=3000)
    wins = [Window(5, "Long page", QRect(100, 80, 200, 300))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=grab_rect, scroller=scroller, protect=lambda h: None, scroll_pause_ms=30)
    _start_scroll(ctl, wins)
    settle(250)
    ctl.scroll_bar.findChild(appmod.QPushButton).click()
    settle(300)
    assert len(ctl.editors) == 1
    h = ctl.editors[0].canvas.doc.base.height()
    assert 300 < h < 3000
    ctl.editors[0]._dirty = False


def test_pictures_that_cannot_be_joined_leave_the_first_one_with_a_note():
    from PySide6.QtTest import QTest

    content = noise_image(200, 4000, seed=22)
    state = {"off": 0}

    def grab_rect(rect):
        return content.copy(0, state["off"], rect.width(), rect.height())

    def scroller(point, notches):
        state["off"] += 1000  # far more than the window shows: nothing in common
        return True

    wins = [Window(5, "Long page", QRect(100, 80, 200, 300))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=grab_rect, scroller=scroller, protect=lambda h: None, scroll_pause_ms=20)
    _start_scroll(ctl, wins)
    settle(600)
    ed = ctl.editors[0]
    assert ed.canvas.doc.base.height() == 300 and "could not be joined" in ed.status.currentMessage()
    ed._dirty = False


def test_the_scroll_action_has_a_hotkey_a_fallback_and_a_button():
    assert store.DEFAULT_SETTINGS["hotkeys"]["scroll"] == "Shift+PrintScreen"
    assert store.FALLBACK_HOTKEYS["scroll"] == "Ctrl+Shift+F12"
    assert "scroll" in dict(appmod.ACTIONS)


def _redact_and_close_state(ed):
    from PySide6.QtCore import QRect as R

    ed.canvas.doc.redact(R(0, 0, 400, 300))
    ed._changed()


def test_opening_a_capture_twice_raises_the_open_window_instead_of_making_a_second_one():
    ctl = make()
    run_later(ctl, "screen")
    first = ctl.editors[-1]
    cid = first.canvas.doc.id
    again = ctl.open_capture(cid)
    assert again is first and len(ctl.editors) == 1
    assert ctl.open_document(first.canvas.doc) is first


def test_a_redaction_is_not_overwritten_by_a_second_window_of_the_same_capture():
    ctl = make()
    run_later(ctl, "screen")
    first = ctl.editors[-1]
    second = ctl.open_capture(first.canvas.doc.id)  # a second window, opened before the first redacts
    second.canvas.doc.title = "renamed in the second window"
    second._mark_dirty()
    _redact_and_close_state(first)
    first.save_library()
    second.close()  # as a separate window it would save its stale (unredacted) picture over the library's
    first.close()
    back = store.load(first.canvas.doc.id)
    from conftest import same_fraction

    assert same_fraction(FAKE[0], back.base, QRect(0, 0, 400, 300)) < 0.02


def test_deleting_a_capture_closes_its_open_window_and_it_does_not_come_back(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    cid = ed.canvas.doc.id
    ctl.pending_guide.append(cid)
    ed.canvas.doc.title = "typed after"
    ed._mark_dirty()
    lib = appmod.Library(ctl)
    lib.list.item(0).setSelected(True)
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    lib.delete()
    assert ctl.editors == [] and ctl.pending_guide == []
    assert store.entries() == [] and not os.path.exists(store.capture_path(cid))  # the closing window did not save it again


def test_a_failed_save_at_close_asks_and_keeps_the_window_when_told_to_stay(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    _redact_and_close_state(ed)  # the redaction cannot be kept: the person is told, and the window stays
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: "stay")
    ed.close()
    assert ed.isVisible() and ed in ctl.editors  # nothing was thrown away


def test_leaving_after_a_failed_save_does_not_leave_the_unredacted_picture_in_the_library(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    cid = ed.canvas.doc.id
    assert os.path.exists(store.capture_path(cid))
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    _redact_and_close_state(ed)
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: "leave")
    ed.close()
    assert ed not in ctl.editors
    assert not os.path.exists(store.capture_path(cid))  # the library does not keep what the person redacted


def test_leaving_after_a_failed_save_of_marks_alone_keeps_the_picture_in_the_library(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    cid = ed.canvas.doc.id
    ed.canvas.doc.title = "only a title"
    ed._mark_dirty()
    with monkeypatch.context() as m:
        m.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
        m.setattr(ed, "ask_unsaved", lambda err: "leave")
        ed.close()
    assert store.load(cid) is not None


def test_try_again_saves_when_the_disk_is_back(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    real = store.save
    calls = []

    def flaky(doc, *a, **k):
        calls.append(1)
        if len(calls) <= 2:  # the save right after the redaction, and the first one at close
            raise OSError("busy")
        return real(doc, *a, **k)

    monkeypatch.setattr(store, "save", flaky)
    _redact_and_close_state(ed)
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: "retry")
    ed.close()
    assert ed not in ctl.editors and len(calls) == 3


def test_closing_forgets_undo_so_the_unredacted_picture_does_not_stay_in_memory():
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    doc = ed.canvas.doc
    _redact_and_close_state(ed)
    ed.canvas.doc.add(__import__("document").Item("pin", x=5, y=5, text="n"))  # something undoable after the (final) redaction
    ed._changed()
    assert doc.can_undo()
    ed.close()
    assert not doc.can_undo()


def test_a_note_still_being_typed_is_part_of_what_is_copied_and_added_to_the_guide():
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    ed.canvas.set_tool("text")
    from PySide6.QtCore import QPointF

    ed.canvas.press(QPointF(30, 30))
    ed.canvas._editor.setPlainText("typed but not finished")
    got = []
    ed.add_to_guide.connect(got.append)
    ed.to_guide()
    assert [i.text for i in got[0].items] == ["typed but not finished"]



def test_a_settings_file_that_stops_start_up_is_moved_aside_and_the_defaults_are_used(monkeypatch):
    from PySide6.QtCore import QCoreApplication

    os.makedirs(store.home(), exist_ok=True)
    with open(os.path.join(store.home(), "settings.json"), "w", encoding="utf-8") as f:
        f.write('{"delay_seconds": 3}')
    real = appmod.Controller
    calls = []

    def flaky(**kw):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("settings made start-up fail")
        return real(**kw)

    monkeypatch.setattr(appmod, "Controller", flaky)
    ctl = appmod.start_controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False)
    assert len(calls) == 2 and ctl.settings["delay_seconds"] == 0
    assert os.path.exists(os.path.join(store.home(), "settings.broken.json"))
    assert not os.path.exists(os.path.join(store.home(), "settings.json"))
    assert any("defaults" in n for n in ctl.notices)


def test_remaking_the_tray_icon_removes_the_old_one(monkeypatch):
    made = []

    class FakeTray:
        def __init__(self, *a):
            self.log = []
            made.append(self)

        def setToolTip(self, *a): pass
        def setContextMenu(self, *a): pass
        def show(self): self.log.append("show")
        def hide(self): self.log.append("hide")
        def deleteLater(self): self.log.append("delete")

        class _Sig:
            def connect(self, *a): pass

        activated = _Sig()

    monkeypatch.setattr(appmod, "QSystemTrayIcon", FakeTray)
    ctl = make()
    ctl._make_tray()
    ctl._make_tray()
    assert made[0].log == ["show", "hide", "delete"] and made[1].log == ["show"]



def test_settings_after_a_fallback_show_what_is_held_and_can_be_saved_unchanged():
    hk = hotkeys.Hotkeys(lambda n: None)
    hk.specs["region"] = "Ctrl+Shift+F9"  # held after PrintScreen was taken
    s = store.load_settings()
    assert s["hotkeys"]["region"] == "PrintScreen"
    dlg = appmod.SettingsDialog(s, hk)
    assert dlg.fields["region"].text() == "Ctrl+Shift+F9"
    assert dlg.buttons.button(appmod.QDialogButtonBox.Ok).isEnabled()
    assert dlg.result_settings()["hotkeys"]["region"] == "PrintScreen"  # saved as it was: the fallback is not "chosen"
    dlg.fields["region"].setText("Ctrl+Alt+R")
    assert dlg.result_settings()["hotkeys"]["region"] == "Ctrl+Alt+R"


def test_a_held_combination_stays_acceptable_when_another_capture_tool_starts(monkeypatch):
    hk = hotkeys.Hotkeys(lambda n: None)
    hk.specs["region"] = "PrintScreen"
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: {hotkeys.CAPTURE_TOOL_PROCESSES[0]})
    dlg = appmod.SettingsDialog(store.load_settings(), hk)
    assert dlg.buttons.button(appmod.QDialogButtonBox.Ok).isEnabled()


def test_the_same_combination_written_two_ways_counts_as_used_twice():
    dlg = appmod.SettingsDialog(store.load_settings(), hotkeys.Hotkeys(lambda n: None))
    dlg.fields["region"].setText("Ctrl+Alt+R")
    dlg.fields["screen"].setText("alt + control + r")
    assert not dlg.buttons.button(appmod.QDialogButtonBox.Ok).isEnabled()
    assert "share" in dlg.notes["screen"].text()


def test_a_default_written_another_way_still_gets_its_fallback(monkeypatch):
    s = store.load_settings()
    s["hotkeys"]["region"] = "printscreen"
    store.save_settings(s)

    def fake_set(self, name, spec):
        if hotkeys.same(spec, "PrintScreen"):
            return False, "taken"
        self.specs[name] = spec
        return True, ""

    monkeypatch.setattr(hotkeys.Hotkeys, "set", fake_set)
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=True)
    assert ctl.held("region") == "Ctrl+Shift+F9" and ctl.problems == []


def test_accepting_settings_changes_the_one_dict_the_editors_hold_and_tells_about_fallbacks(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    ed._dirty = False
    assert ed.settings is ctl.settings

    def fake_exec(self):
        self.delay.setValue(9)
        self.dark.setChecked(True)
        return appmod.QDialog.Accepted

    monkeypatch.setattr(appmod.SettingsDialog, "exec", fake_exec)
    ctl.notices = ["a notice"]
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    ctl.settings_dialog()
    assert ed.settings is ctl.settings and ed.settings["dark_margin"] is True and ed.settings["delay_seconds"] == 9
    assert store.load_settings()["delay_seconds"] == 9


def test_a_failed_settings_save_is_reported_not_raised(monkeypatch):
    ctl = make()
    monkeypatch.setattr(appmod.SettingsDialog, "exec", lambda self: appmod.QDialog.Accepted)
    monkeypatch.setattr(store, "save_settings", lambda s: (_ for _ in ()).throw(OSError("read-only")))
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    ctl.settings_dialog()
    assert any("could not be saved" in m for m in said)


def test_a_capture_key_pressed_while_a_dialog_is_open_is_ignored(monkeypatch):
    ctl = make()
    monkeypatch.setattr(appmod.QApplication, "activeModalWidget", staticmethod(lambda: object()))
    ctl.start("screen")
    assert ctl._busy is False


def test_deleting_captures_that_cannot_be_removed_says_so_and_still_refreshes(monkeypatch):
    ctl = make()
    for _ in range(2):
        run_later(ctl, "screen")
        ctl.editors[-1]._dirty = False
    lib = appmod.Library(ctl)
    lib.list.selectAll()
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    real = store.delete
    monkeypatch.setattr(store, "delete", lambda cid: (_ for _ in ()).throw(OSError("in use")) if cid == lib.selected_ids()[0] else real(cid))
    lib.delete()
    assert said and "could not be deleted" in said[0] and lib.list.count() >= 1


def test_adding_to_the_guide_reports_on_the_editor_that_was_used_and_survives_a_failed_save(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    first = ctl.editors[-1]
    run_later(ctl, "screen")
    second = ctl.editors[-1]
    first.to_guide()
    assert "Added to the guide" in first.status.currentMessage() and second.status.currentMessage() == ""
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    ctl.pending_guide.clear()
    second.to_guide()
    assert said and ctl.pending_guide == []
    first._dirty = second._dirty = False


def test_steps_that_went_into_a_guide_are_not_offered_again(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    ed._dirty = False
    ctl.pending_guide.append(ed.canvas.doc.id)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    monkeypatch.setattr(appmod.GuideDialog, "exec", lambda self: self.write() or 0)
    lib = appmod.Library(ctl)
    lib.guide()
    assert ctl.pending_guide == []


def test_a_scrolling_capture_that_stopped_on_an_error_says_so():
    from scrolling import ScrollRun

    ctl = make()
    run = ScrollRun(lambda: noise_image(100, 80), lambda: None)
    run.frames.append(noise_image(100, 80))
    run.done, run.reason, run.error = True, "error", "the window closed"
    ctl._finish_scroll(run)
    settle(600)
    ed = ctl.editors[-1]
    assert "stopped early" in ed.status.currentMessage() and "the window closed" in ed.status.currentMessage()
    ed._dirty = False


def test_the_guide_dialog_takes_the_titles_from_the_list_without_opening_the_pictures(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    ed.canvas.doc.title = "Step title"
    ed.save_library()
    monkeypatch.setattr(store, "load", lambda cid: (_ for _ in ()).throw(AssertionError("opened a picture")))
    dlg = appmod.GuideDialog([ed.canvas.doc.id, "000000000000"], "x")
    assert [dlg.list.item(i).text() for i in range(dlg.list.count())] == ["Step title"]
    ed._dirty = False


def test_joining_and_keeping_a_scrolling_capture_happens_off_the_screens_thread(monkeypatch):
    """the join and the save no longer freeze the screen; no other capture starts until the result is kept."""
    import threading

    from scrolling import ScrollRun

    seen = []
    real = store.save
    monkeypatch.setattr(store, "save", lambda *a, **k: (seen.append(threading.get_ident()), real(*a, **k))[1])
    ctl = make()
    run = ScrollRun(lambda: noise_image(100, 80), lambda: None)
    run.frames.append(noise_image(100, 80))
    run.reason = "end"
    ctl._finish_scroll(run)
    assert ctl._busy is True  # until the result is kept
    settle(800)
    assert seen and seen[0] != threading.get_ident()
    assert ctl._busy is False and len(ctl.editors) == 1
    ctl.editors[-1]._dirty = False


def test_leaving_when_the_original_cannot_be_removed_keeps_the_window_and_says_so(monkeypatch):
    """a failed delete used to be swallowed and the window closed with the unredacted original still in the library."""
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    cid = ed.canvas.doc.id
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    _redact_and_close_state(ed)
    monkeypatch.setattr(store, "delete", lambda *a, **k: (_ for _ in ()).throw(OSError("locked too")))
    answers = iter(["leave", "stay"])
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: next(answers))
    ed.close()
    assert ed.isVisible() and ed in ctl.editors
    assert any("original picture is still in the library" in t for t in told)
    assert os.path.exists(store.capture_path(cid))


def test_a_redaction_saved_earlier_then_undone_and_not_saved_again_is_not_deleted_on_leaving(monkeypatch):
    """what counts is whether the library holds the redaction, not an in-memory key."""
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    cid = ed.canvas.doc.id
    _redact_and_close_state(ed)  # kept at once
    ed.canvas.doc.title = "later"
    ed._mark_dirty()
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: "leave")
    ed.close()
    assert store.load(cid) is not None  # the redacted capture stays; only the title was lost


def test_quitting_stops_when_an_editor_refuses_to_close(monkeypatch):
    """Keep editing at quit must keep the program running."""
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    ed.canvas.doc.title = "x"
    ed._mark_dirty()
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: "stay")
    exited = []
    monkeypatch.setattr(appmod.QGuiApplication, "quit", staticmethod(lambda: exited.append(1)))
    ctl.quit()
    assert exited == [] and ed.isVisible()


def test_a_fault_while_keeping_a_scrolled_capture_does_not_leave_sidenote_busy(monkeypatch):
    """only OSError was caught, so any other error left the controller busy and every later capture was ignored."""
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(MemoryError("too big")))
    doc, err = appmod._new_document(QImage(10, 10, QImage.Format_ARGB32))
    assert doc is not None and "too big" in err


def test_ctrl_z_during_a_drag_puts_the_mark_back_and_nothing_more(monkeypatch):
    """the cancel rolled the drag back and then undo took the step before it too."""
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    from document import Item

    ed.canvas.doc.checkpoint(); ed.canvas.doc.add(Item("pin", x=50, y=50, text="a"))
    ed.canvas.doc.checkpoint(); ed.canvas.doc.add(Item("pin", x=150, y=50, text="b"))
    ed._changed()
    ed.canvas._select(ed.canvas.doc.items[1].id)
    ed.canvas._drag = {"mode": "move", "moved": True}
    ed.canvas.doc.checkpoint()
    ed.canvas.doc.items[1].x = 300
    ed.undo()
    assert len(ed.canvas.doc.items) == 2 and ed.canvas.doc.items[1].x == 150


def test_a_fault_opening_the_picker_does_not_leave_sidenote_busy(monkeypatch):
    """only the grab was guarded, so a fault in the window list left every later capture ignored."""
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl = make()
    monkeypatch.setattr(ctl, "_windows", lambda own: (_ for _ in ()).throw(RuntimeError("list failed")))
    ctl._busy = True
    ctl._take("window")
    assert ctl._busy is False and told


def test_a_combination_held_for_another_action_is_not_reported_as_another_program(monkeypatch):
    """moving a combination from one action to another in the dialog asked Windows, which answered for Sidenote itself."""
    ctl = make()
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED)
    dlg = appmod.SettingsDialog(store.load_settings(), ctl.hk)
    names = list(dlg.fields)
    ctl.hk.specs = {"window": "Ctrl+Alt+F8"}  # held by Sidenote for the window action
    held = "Ctrl+Alt+F8"
    dlg.fields[names[0]].setText(held)  # whichever action holds it now, this field may take it
    ok, msg = dlg._check(names[0])
    assert ok, msg
    dlg.fields[names[0]].setText("Ctrl+Alt+F9")  # a combination nobody in Sidenote holds still asks Windows
    assert not dlg._check(names[0])[0]


def test_a_failed_delete_keeps_the_open_window_and_its_edits(monkeypatch):
    """the window was closed before the delete was tried."""
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    ed.canvas.doc.title = "unsaved edit"
    ed._mark_dirty()
    lib = appmod.Library(ctl)
    lib.list.item(0).setSelected(True)
    monkeypatch.setattr(store, "delete", lambda cid: (_ for _ in ()).throw(OSError("locked")))
    lib.delete()
    assert ed in ctl.editors and ed.isVisible() and ed.canvas.doc.title == "unsaved edit"


def test_the_bar_says_when_it_cannot_be_kept_out_of_the_pictures():
    ctl = make()
    ctl._protect = lambda hwnd: False
    from capture import Window

    # nothing real is reached: the pictures, the scroller and the pointer way are all fakes, and the run is stopped at the end
    ctl._grab_rect = lambda area: QImage(50, 50, QImage.Format_ARGB32)
    ctl._scroller = lambda point, notches: True
    ctl._scroller_fallback = lambda point, notches: True
    ctl.scroll_pause_ms = 3_000_000  # the timer never fires during the test
    ctl._begin_scroll(Window(1, "w", QRect(0, 0, 100, 100)))
    assert "may show in the pictures" in ctl.scroll_bar.label.text()
    ctl.scroll_bar.close()
    ctl._busy = False


def test_deleting_a_capture_forgets_its_caches():
    ctl = make()
    run_later(ctl, "screen")
    cid = ctl.editors[-1].canvas.doc.id
    assert cid in store._pictures_saved
    ctl.editors[-1].discard()
    store.delete(cid)
    assert cid not in store._pictures_saved


def test_the_library_opens_a_capture_with_enter_and_asks_before_deleting_with_the_delete_key(monkeypatch):
    """the keyboard works, and the confirmation defaults to No."""
    ctl = make()
    run_later(ctl, "screen")
    ctl.editors[-1]._dirty = False
    opened = []
    monkeypatch.setattr(ctl, "open_capture", lambda cid: opened.append(cid))
    lib = appmod.Library(ctl)
    item = lib.list.item(0)
    lib.list.itemActivated.emit(item)
    assert opened == [item.data(appmod.Qt.UserRole)]
    seen = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: seen.append(a[3:]) or QMessageBox.No, "question"))
    lib.list.setCurrentItem(item)
    item.setSelected(True)
    lib.delete()
    assert seen and seen[0][1] == QMessageBox.No  # No is the default button
    assert store.entries()  # and nothing was deleted


def test_the_folder_field_takes_no_more_than_the_store_keeps():
    dlg = appmod.SettingsDialog(store.load_settings(), appmod.hotkeys.Hotkeys(lambda n: None) if False else make().hk)
    assert dlg.folder.maxLength() == store.MAX_PATH_TEXT


def test_the_note_being_typed_in_is_scrolled_into_view(qtbot=None):
    from PySide6.QtWidgets import QApplication

    from document import Document
    import editor as editormod

    img = noise_image(600, 1500)
    ed = editormod.Editor(Document(img), settings=store.load_settings())
    ed.resize(900, 500)
    ed.show()
    for i in range(14):
        ed.canvas.doc.add(__import__("document").Item("pin", x=50, y=40 + i * 90, text="n"))
    ed._changed()
    last = ed.canvas.doc.pins()[-1].id
    ed._focus_note(last)
    import time

    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        QApplication.processEvents()
    row = ed._rows[last]
    assert ed.notes_area.verticalScrollBar().value() > 0 or ed.notes_area.viewport().rect().contains(row.mapTo(ed.notes_area.viewport(), row.rect().center()))
    ed._dirty = False
    ed.close()


def test_an_unhandled_error_is_written_to_the_log_file(monkeypatch):
    """the packed program has no console, so a traceback used to vanish."""
    import sys

    import sidenote

    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(sys, "stderr", None)
    sidenote._keep_a_log()
    try:
        raise ValueError("something broke in a slot")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    print("also a print", file=sys.stderr)
    log = open(os.path.join(store.home(), "sidenote.log"), encoding="utf-8").read()
    assert "something broke in a slot" in log and "also a print" in log


# ---- the redaction rule lives in the writers (store.save, export._gate), not in the window ----

def _redacted_editor(monkeypatch=None, fail_save=False):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    if fail_save:
        monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    _redact_and_close_state(ed)
    return ctl, ed


def test_the_guide_is_not_written_while_an_open_capture_cannot_be_kept(monkeypatch):
    """it ignored the failure and wrote the original from the library into the guide."""
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl, ed = _redacted_editor(monkeypatch, fail_save=True)
    cid = ed.canvas.doc.id
    dlg = appmod.GuideDialog([cid], "", before_write=ctl.save_open_editors)
    wrote = []
    monkeypatch.setattr(appmod.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: wrote.append(1) or ""))
    dlg.write()
    assert wrote == [] and told and "could not be kept" in told[-1]  # refused before it even asked where to write
    ed._dirty = False
    ed._discarded = True


def test_the_guide_has_the_redacted_picture_when_the_capture_can_be_kept(tmp_path, monkeypatch):
    ctl, ed = _redacted_editor()
    cid = ed.canvas.doc.id
    dlg = appmod.GuideDialog([cid], str(tmp_path), before_write=ctl.save_open_editors)
    monkeypatch.setattr(appmod.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    dlg.write()
    from conftest import same_fraction

    step = QImage(str(next(tmp_path.rglob("step-01.png"))))
    assert same_fraction(FAKE[0], step, QRect(0, 0, 400, 300)) < 0.02


def test_add_to_guide_goes_through_the_same_gate_and_undo_cannot_put_the_original_back(monkeypatch):
    """Add to guide wrote with a bare store.save, so the window still allowed Ctrl+Z over the redacted library copy."""
    ctl, ed = _redacted_editor()
    cid = ed.canvas.doc.id
    ctl._to_guide(ed.canvas.doc)
    ed.undo()
    ed.undo()
    from conftest import same_fraction

    assert same_fraction(FAKE[0], store.load(cid).base, QRect(0, 0, 400, 300)) < 0.02
    assert same_fraction(FAKE[0], ed.canvas.doc.base, QRect(0, 0, 400, 300)) < 0.02
    ed._dirty = False
    ed._discarded = True


def test_a_second_quit_while_the_question_is_open_does_not_quit(monkeypatch):
    """close() returned True without a close event, and quit went on with the original in the library."""
    ctl, ed = _redacted_editor(monkeypatch, fail_save=True)
    exited = []
    monkeypatch.setattr(appmod.QGuiApplication, "quit", staticmethod(lambda: exited.append(1)))

    def ask(err):  # the question is open: the person (or the tray) quits again meanwhile
        ctl.quit()
        return "stay"

    monkeypatch.setattr(ed, "ask_unsaved", ask)
    ctl.quit()
    assert exited == [] and ed in ctl.editors and ed.isVisible()
    ed._dirty = False
    ed._discarded = True


def test_quit_goes_ahead_when_every_window_closes(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ctl.editors[-1]._dirty = False
    exited = []
    monkeypatch.setattr(appmod.QGuiApplication, "quit", staticmethod(lambda: exited.append(1)))
    ctl.quit()
    assert exited == [1] and ctl.editors == []


def test_a_fault_that_is_not_the_disk_is_a_failed_save_not_a_stuck_window(monkeypatch):
    """a MemoryError or UnicodeEncodeError escaped the editor, left the window half closed and a stale preview."""
    ctl, ed = _redacted_editor()
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(MemoryError("no memory")))
    ed.canvas.doc.title = "x"
    ed._mark_dirty()
    monkeypatch.setattr(ed, "ask_unsaved", lambda err: "stay")
    ed.close()
    assert ed.isVisible() and ed in ctl.editors and "no memory" in ed.save_error
    ed._dirty = False
    ed._discarded = True


def test_a_failed_save_after_a_redaction_is_tried_again(monkeypatch):
    """the autosave was stopped and never started again."""
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    ctl, ed = _redacted_editor(monkeypatch, fail_save=True)
    assert ed.autosave.isActive()
    ed._dirty = False
    ed._discarded = True


def test_the_copy_status_says_when_the_capture_could_not_be_kept(monkeypatch):
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    ctl, ed = _redacted_editor(monkeypatch, fail_save=True)
    ed.copy()
    assert "could not be kept" in ed.status.currentMessage() and "Copied" in ed.status.currentMessage()
    ed._dirty = False
    ed._discarded = True


def test_a_note_still_being_typed_is_in_the_guide(monkeypatch):
    ctl = make()
    run_later(ctl, "screen")
    ed = ctl.editors[-1]
    cv = ed.canvas
    cv.set_tool("text")
    cv.begin_text(__import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(20, 20))
    cv._editor.setPlainText("typed but not finished")
    assert ctl.save_open_editors([ed.canvas.doc.id]) == ""
    assert any(i.kind == "text" and i.text == "typed but not finished" for i in store.load(ed.canvas.doc.id).items)
    ed._dirty = False


def test_undo_stops_at_a_redaction_after_the_capture_is_written_whichever_way(monkeypatch):
    """The document level and seal, directly."""
    from document import Document
    from conftest import noise_image as noise

    d = Document(noise(100, 100))
    d.checkpoint(); d.add(__import__("document").Item("pin", x=5, y=5, text="a"))
    assert d.redact(QRect(0, 0, 50, 50)) and d.level == 1 and not d.is_sealed()
    d.seal()
    assert d.is_sealed() and d.level == 1
    d.undo()  # the redaction itself cannot be undone any more
    assert d.level == 1 and not d.can_undo()


def test_swapping_two_combinations_in_settings_is_applied_without_a_false_clash(monkeypatch):
    """Windows refuses a combination this process still holds, so the second set() of a swap failed."""
    held = {}

    def register(mods, key, hwnd=None, ident=0x5AFE):
        if (mods, key) in held.values():
            return hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED
        held[ident] = (mods, key)
        return 0

    monkeypatch.setattr(hotkeys, "_register", register)
    monkeypatch.setattr(hotkeys, "_unregister", lambda hwnd=None, ident=0x5AFE: held.pop(ident, None))
    ctl = make()
    ctl.apply_hotkeys()
    first, second = ctl.hotkey_text("region"), ctl.hotkey_text("screen")
    s = ctl.settings
    s["hotkeys"]["region"], s["hotkeys"]["screen"] = second, first
    ctl.apply_hotkeys()
    assert ctl.problems == [] and ctl.held("region") == second and ctl.held("screen") == first
    ctl.hk.clear()


# ---- pictures that are not captures ----

def _close_all(ctl):
    for e in list(ctl.editors):
        e._dirty = False
        e.discard() if hasattr(e, "discard") else None


def test_opening_picture_files_makes_captures_and_refuses_what_is_not_a_picture(tmp_path, monkeypatch):
    ctl = make()
    ctl.settings["copy_after_capture"] = True  # an opened file is not a capture: it must not be copied
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.clipboard().clear()
    good = tmp_path / "holiday photo.jpg"
    noise_image(90, 40, seed=2).save(str(good), "JPG")
    png = tmp_path / "b.png"
    noise_image(30, 20, seed=3).save(str(png), "PNG")
    junk = tmp_path / "c.png"
    junk.write_bytes(b"not a picture at all")
    shown = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: shown.append(a[2]), "warning"))
    got = ctl.import_files([str(good), str(png), str(junk), str(tmp_path / "missing.png")])
    assert len(got) == 2 and got[0].canvas.doc.title == "holiday photo" and got[0].canvas.doc.base.width() == 90
    assert store.load(got[0].canvas.doc.id) is not None  # kept in the library like any capture
    assert len(shown) == 1 and "c.png" in shown[0] and "missing.png" in shown[0]
    assert QGuiApplication.clipboard().image().isNull()
    for e in got:
        e._dirty = False


def test_a_picture_that_is_too_big_is_refused_before_it_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "MAX_PIXELS", 100)
    p = tmp_path / "big.png"
    noise_image(20, 20, seed=1).save(str(p), "PNG")
    img, why = store.read_picture(str(p))
    assert img is None and "too big" in why


def test_paste_and_new_blank_make_captures(monkeypatch):
    from PySide6.QtGui import QGuiApplication

    ctl = make()
    QGuiApplication.clipboard().clear()
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    assert ctl.from_clipboard() is None and told
    QGuiApplication.clipboard().setImage(noise_image(40, 30, seed=9))
    e = ctl.from_clipboard()
    assert e is not None and e.canvas.doc.base.size().width() == 40
    b = ctl.new_blank(64, 48, "#336699")
    assert (b.canvas.doc.base.width(), b.canvas.doc.base.height()) == (64, 48) and b.canvas.doc.base.pixelColor(3, 3).name() == "#336699"
    t = ctl.new_blank(10, 10, "")
    assert t.canvas.doc.base.pixelColor(3, 3).alpha() == 0
    for x in (e, b, t):
        x._dirty = False
    QGuiApplication.clipboard().clear()


def test_repeat_the_last_capture_takes_the_same_area_again_and_says_when_there_is_none(monkeypatch):
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    ctl = make()
    assert ctl.start("repeat") is False and told  # nothing to repeat yet
    ctl.last_capture = {"mode": "region", "rect": QRect(100, 50, 200, 120)}
    run_later(ctl, "repeat")
    assert len(ctl.editors) == 1
    doc = ctl.editors[0].canvas.doc
    assert doc.base == FAKE[0].copy(QRect(100, 50, 200, 120))
    ctl.editors[0]._dirty = False


def test_repeat_finds_the_same_window_wherever_it_is_now():
    win = Window(77, "doc", QRect(300, 200, 150, 90))
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [win], use_tray=False, register_keys=False)
    ctl.last_capture = {"mode": "window", "rect": QRect(0, 0, 50, 50), "hwnd": 77}  # it has moved since
    run_later(ctl, "repeat")
    assert ctl.editors[0].canvas.doc.base == FAKE[0].copy(QRect(300, 200, 150, 90))
    ctl.editors[0]._dirty = False


def _pointer_controller(cursor, **kw):
    ctl = appmod.Controller(grab=lambda: (FAKE[0].copy(), FAKE[1]), windows=lambda own=(): [], use_tray=False, register_keys=False, cursor=cursor, **kw)
    ctl.settings["capture_cursor"] = True
    return ctl


def _magenta():
    from PySide6.QtGui import QColor

    cur = QImage(10, 10, QImage.Format_ARGB32)
    cur.fill(QColor("#ff00ff"))
    return cur


def test_the_mouse_pointer_is_a_mark_of_its_own_when_asked_and_not_burned_into_the_picture(monkeypatch):
    from render import render

    ctl = _pointer_controller(lambda: (_magenta(), QPoint(20, 30)))
    run_later(ctl, "screen")
    doc = ctl.editors[0].canvas.doc
    assert doc.base == FAKE[0], "the picture has no pointer burned in"
    assert [i.kind for i in doc.items] == ["cursor"]
    it = doc.items[0]
    assert it.cursor_rect() == QRect(20, 30, 10, 10) and (it.x, it.y, it.hot_x, it.hot_y) == (20, 30, 0, 0)
    shown = render(doc, False)
    assert shown.pixelColor(25, 35).name() == "#ff00ff" and shown.pixelColor(40, 40) == FAKE[0].pixelColor(40, 40)
    assert [i.kind for i in store.load(doc.id).items] == ["cursor"], "kept in the library with the capture"
    ctl.editors[0]._dirty = False
    off = _pointer_controller(lambda: (_magenta(), QPoint(20, 30)))
    off.settings["capture_cursor"] = False
    run_later(off, "screen")
    assert off.editors[0].canvas.doc.items == [] and off.editors[0].canvas.doc.base == FAKE[0]
    off.editors[0]._dirty = False


def test_the_pointer_mark_is_where_the_pointers_point_was_and_keeps_the_point_the_reader_gave():
    ctl = _pointer_controller(lambda: (_magenta(), QPoint(20, 30), QPoint(2, 3)))  # a reader that also says where the point is in the picture
    run_later(ctl, "screen")
    it = ctl.editors[0].canvas.doc.items[0]
    assert (it.x, it.y, it.hot_x, it.hot_y) == (22, 33, 2, 3) and it.cursor_rect() == QRect(20, 30, 10, 10)
    ctl.editors[0]._dirty = False
    odd = _pointer_controller(lambda: (_magenta(), QPoint(20, 30), QPoint(50, -4)))  # a point outside its own picture is brought to the picture's edge
    run_later(odd, "screen")
    assert (odd.editors[0].canvas.doc.items[0].hot_x, odd.editors[0].canvas.doc.items[0].hot_y) == (10, 0)
    assert odd.editors[0].canvas.doc.items[0].cursor_rect().topLeft() == QPoint(20, 30), "(drawn from the same point it keeps: not shifted by how far the reader's point was outside)"
    odd.editors[0]._dirty = False


def test_an_area_capture_puts_the_pointer_where_it_is_on_the_area_and_leaves_it_out_when_it_is_not_on_it():
    inside = _pointer_controller(lambda: (_magenta(), QPoint(120, 90)))
    inside.start("region")
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    pk = inside.pickers[0]
    pk.model.press(QPoint(100, 50)); pk.model.release(QPoint(299, 149))
    pk._finish()
    pk.key(Qt.Key_Return)  # (an area waits for Enter: adjusting is the default)
    doc = inside.editors[0].canvas.doc
    assert doc.base == FAKE[0].copy(QRect(100, 50, 200, 100))
    assert doc.items[0].cursor_rect() == QRect(20, 40, 10, 10), "(from the top left of the area, not of the screen)"
    inside.editors[0]._dirty = False
    for where, name in ((QPoint(10, 10), "outside"), (QPoint(295, 145), "partly")):
        ctl = _pointer_controller(lambda w=where: (_magenta(), w))
        ctl.start("region")
        QTest.qWait(400)
        pk = ctl.pickers[0]
        pk.model.press(QPoint(100, 50)); pk.model.release(QPoint(299, 149))
        pk._finish()
        pk.key(Qt.Key_Return)
        items = ctl.editors[0].canvas.doc.items
        assert (items == []) if name == "outside" else (len(items) == 1 and items[0].cursor_rect() == QRect(195, 95, 10, 10)), name
        ctl.editors[0]._dirty = False


def test_a_pointer_that_cannot_be_read_or_is_empty_leaves_no_mark_and_the_capture_goes_on():
    for cursor in (lambda: None, lambda: (QImage(), QPoint(5, 5)), lambda: (QImage(600, 10, QImage.Format_ARGB32), QPoint(5, 5))):
        ctl = _pointer_controller(cursor)
        run_later(ctl, "screen")
        assert ctl.editors[0].canvas.doc.items == [] and ctl.editors[0].canvas.doc.base == FAKE[0]
        ctl.editors[0]._dirty = False


def test_a_pointer_read_for_a_capture_that_was_canceled_never_goes_on_a_later_picture():
    ctl = _pointer_controller(lambda: (_magenta(), QPoint(20, 30)))
    run_later(ctl, "region")  # the pointer is read, then the person cancels the picker
    assert ctl._pending_cursor is not None
    ctl.pickers[0].model.cancel()
    ctl.pickers[0]._finish()
    ed = ctl.finish(noise_image(60, 40))  # (a picture that comes from somewhere else: a frame of a recording)
    assert ed.canvas.doc.items == [] and ctl._pending_cursor is None
    ed._dirty = False


def test_the_pointer_is_not_added_to_scrolling_text_and_record_ways_as_before(monkeypatch):
    asked = []
    content, state, grab_rect, scroller = _scroll_world()
    wins = [Window(5, "Long page", QRect(100, 80, 200, 300))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=grab_rect, scroller=scroller, protect=lambda h: None, scroll_pause_ms=20,
                            cursor=lambda: asked.append(1) or (_magenta(), QPoint(120, 100)))
    ctl.settings["capture_cursor"] = True
    _start_scroll(ctl, wins)
    settle(1500)
    assert ctl.editors[0].canvas.doc.items == [] and ctl.editors[0].canvas.doc.base == content and asked == []
    ctl.editors[0]._dirty = False
    for mode in ("text", "record"):  # (these only choose an area: the pointer is not read for them)
        ctl2 = _pointer_controller(lambda: asked.append(2) or (_magenta(), QPoint(1, 1)))
        run_later(ctl2, mode)
        assert ctl2._pending_cursor is None
        ctl2.pickers[0].model.cancel()
        ctl2.pickers[0]._finish()
    assert asked == []


def test_the_pointer_is_in_the_plain_copy_of_a_new_capture_and_in_a_preset_that_adds_room_it_goes_with_the_picture():
    from PySide6.QtGui import QGuiApplication

    ctl = _pointer_controller(lambda: (_magenta(), QPoint(20, 30)))
    ctl.settings.update(copy_after_capture=True, open_editor_after_capture=False)
    run_later(ctl, "screen")
    on_board = QGuiApplication.clipboard().image()
    if not on_board.isNull():
        assert on_board.convertToFormat(QImage.Format_ARGB32).pixelColor(25, 35).name() == "#ff00ff", "as before: the copy has the pointer"
    import presets
    from document import Item as _Item
    from document import cursor_to_png

    mark = _Item("cursor", x=20, y=30, png=cursor_to_png(_magenta()))
    plain, _ = appmod._new_document(noise_image(100, 80, seed=3), cursor=mark)
    bordered, _ = appmod._new_document(noise_image(100, 80, seed=3), effects=presets.effect_calls({"effects": ["border"]}), cursor=_Item("cursor", x=20, y=30, png=mark.png))
    grew = bordered.base.width() - plain.base.width()
    assert grew > 0 and (bordered.items[0].x, bordered.items[0].y) == (20 + grew // 2, 30 + grew // 2), "an effect that adds room moves the pointer with the picture"
    ctl2 = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False,
                             cursor=lambda: (_ for _ in ()).throw(RuntimeError("no pointer")))
    ctl2.settings["capture_cursor"] = True
    run_later(ctl2, "screen")  # a pointer that cannot be read must not stop the capture
    assert len(ctl2.editors) == 1
    ctl2.editors[0]._dirty = False


# ---- tags, search, programs ----

def test_the_library_filters_by_search_branch_and_tags_that_survive_a_restart(monkeypatch):
    from document import Document

    ctl = make()
    docs = []
    for title, tags, app in (("Login page", ["web"], "chrome"), ("Invoice", [], "Code"), ("Other", ["web", "x"], "")):
        d, _err = appmod._new_document(noise_image(40, 30, seed=len(docs)), app)
        d.title = title
        d.tags = tags
        store.save(d)
        docs.append(d)
    lib = appmod.Library(ctl)
    assert lib.list.count() == 3
    lib.search.setText("login")
    assert lib.list.count() == 3  # (the list follows when the typing pauses, not at every key)
    settle(400)
    assert lib.list.count() == 1
    lib.search.setText("")
    settle(400)
    labels = [lib.facets.item(i).text() for i in range(lib.facets.count())]
    assert any(t.startswith("Tag: web") and "(2)" in t for t in labels) and any(t.startswith("Program: chrome") for t in labels)
    row = next(i for i, t in enumerate(labels) if t.startswith("Tag: web"))
    lib.facets.setCurrentRow(row)
    assert lib.list.count() == 2
    lib.list.selectAll()
    assert ctl.change_tags([d.id for d in docs], ["new"], ["web"]) == 0  # nothing open: edited on disk, tags only
    lib.refresh()
    assert store.entries_by_id()[docs[0].id]["tags"] == ["new"] and store.entries_by_id()[docs[2].id]["tags"] == ["x", "new"]
    assert store.load(docs[1].id).tags == ["new"] and store.load(docs[1].id).source_app == "Code"


def test_tags_on_an_open_capture_go_through_its_window_and_the_source_program_is_recorded(monkeypatch):
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False, app_name=lambda hwnd=0: "notepad")
    ctl._hotkey("screen")  # a key press: the program in front is the one captured
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    ed = ctl.editors[0]
    doc = ed.canvas.doc
    assert doc.source_app == "notepad" and store.entries_by_id()[doc.id]["app"] == "notepad"
    assert ctl.change_tags([doc.id], ["a", "b"], []) == 0
    assert doc.tags == ["a", "b"] and ed.tag_box.text() == "a, b"
    assert store.entries_by_id()[doc.id]["tags"] == ["a", "b"]  # and kept at once
    ed.tag_box.setText("b, c, B")
    ed.tag_box.editingFinished.emit()
    assert doc.tags == ["b", "c"] and ed._dirty
    ed._dirty = False


# ---- the strip of open captures ----

def test_the_strip_lists_open_captures_switches_pins_and_closes(monkeypatch):
    ctl = make()
    docs = []
    for n in range(3):
        d, _e = appmod._new_document(noise_image(60, 40, seed=n), "")
        d.title = f"cap{n}"
        store.save(d)
        docs.append(d)
    e0 = ctl.open_capture(docs[0].id)
    e1 = ctl.open_capture(docs[1].id)
    assert [t.cid for t in e0.strip.tiles if not t.recent] == [docs[0].id, docs[1].id] and not e0.strip.isHidden() and not e1.strip.isHidden()
    assert [t.cid for t in e0.strip.tiles if t.recent] == [docs[2].id] and not e0.strip.tiles[-1].close_btn.isVisibleTo(e0.strip.host)  # (nothing to close in a recent one)
    assert ctl.open_capture(docs[0].id) is e0  # a click on its tile raises the window it already has: no second one
    ctl.strip_pin(docs[1].id)
    assert store.load_settings()["pinned_captures"] == [docs[1].id]
    e1._dirty = False
    ctl.strip_close(docs[1].id)  # the window goes, its pinned tile stays
    assert [t.cid for t in e0.strip.tiles if not t.recent] == [docs[0].id, docs[1].id] and not e0.strip.tiles[1].close_btn.toolTip().startswith("Close")
    e2 = ctl.open_capture(docs[1].id)  # clicking the pinned tile opens it again
    assert e2 is not None and len(ctl.editors) == 2
    ctl.strip_pin(docs[1].id)  # unpin
    e2._dirty = False
    ctl.strip_close(docs[1].id)
    assert [t.cid for t in e0.strip.tiles if not t.recent] == [docs[0].id]
    assert {t.cid for t in e0.strip.tiles if t.recent} == {docs[1].id, docs[2].id} and not e0.strip.isHidden()  # (the newest captures are offered, so there is something to switch to)
    store.delete(docs[2].id)
    ctl.settings["pinned_captures"] = [docs[2].id]
    ctl.refresh_strips()
    assert [t.cid for t in e0.strip.tiles] == [docs[0].id, docs[1].id]  # a pinned capture that no longer exists is not offered (and a deleted one is not recent)
    e0._dirty = False


def test_pinned_ids_in_the_settings_file_are_checked():
    store.save_settings({**store.DEFAULT_SETTINGS, "pinned_captures": ["a" * 8, "../evil", 5, "b" * 8] + ["c" * 8] * 50})
    got = store.load_settings()["pinned_captures"]
    assert "../evil" not in got and 5 not in got and len(got) <= store.MAX_PINNED


# ---- opening pictures ----

def test_text_chunks_from_an_opened_picture_are_not_kept(tmp_path):
    img = noise_image(30, 20, seed=2)
    img.setText("Comment", "SECRETMETA taken at 51.5N")
    p = tmp_path / "with text.png"
    img.save(str(p), "PNG")
    assert b"SECRETMETA" in p.read_bytes()
    got, _note = store.read_picture(str(p))
    assert got.textKeys() == [] and got.size() == img.size()
    ctl = make()
    e = ctl.import_files([str(p)])[0]
    folder = store.capture_path(e.canvas.doc.id)
    for name in ("base.png", "thumb.png"):
        assert b"SECRETMETA" not in open(os.path.join(folder, name), "rb").read()
    e._dirty = False
    pasted = noise_image(10, 10)
    pasted.setText("Comment", "SECRETMETA")
    assert store.plain_picture(pasted).textKeys() == []


def test_pictures_over_the_limit_are_refused_everywhere_and_the_dialogs_say_so(monkeypatch):
    import imagedialogs
    from PySide6.QtWidgets import QDialogButtonBox

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    monkeypatch.setattr(store, "MAX_PIXELS", 1000)
    ctl = make()
    assert ctl.import_image(noise_image(100, 100)) is None and told[-1].startswith("That picture is too big")
    assert ctl.new_blank(100, 100) is None and "too big" in told[-1]
    assert ctl.new_blank(0, 10) is None
    monkeypatch.setattr(imagedialogs, "MAX_PIXELS", 1000)
    b = imagedialogs.BlankDialog()
    b.width_box.setValue(100)
    b.height_box.setValue(100)
    assert not b.buttons.button(QDialogButtonBox.Ok).isEnabled() and "too big" in b.note.text()
    b.height_box.setValue(5)
    assert b.buttons.button(QDialogButtonBox.Ok).isEnabled()
    r = imagedialogs.ResizeDialog(40, 20)
    r.width_box.setValue(1000)
    r.keep.setChecked(False)
    r.height_box.setValue(1000)
    assert not r.buttons.button(QDialogButtonBox.Ok).isEnabled()


def test_opening_many_files_asks_first_and_the_library_read_restores_qts_limit(tmp_path, monkeypatch):
    from PySide6.QtGui import QImageReader

    before = QImageReader.allocationLimit()
    d, _e = appmod._new_document(noise_image(20, 20), "")
    store.save(d)
    assert store.load(d.id) is not None
    assert QImageReader.allocationLimit() == before  # the library lifted it only for its own read
    paths = []
    for n in range(7):
        p = tmp_path / f"p{n}.png"
        noise_image(10, 10, seed=n).save(str(p), "PNG")
        paths.append(str(p))
    asked = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: asked.append(a[2]) or QMessageBox.No, "question"))
    ctl = make()
    assert ctl.import_files(paths) == [] and asked and "7 pictures" in asked[0]
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    got = ctl.import_files(paths)
    assert len(got) == 7
    for e in got:
        e._dirty = False


def test_an_opened_file_keeps_its_name_in_the_library_from_the_start(tmp_path):
    p = tmp_path / "holiday snap.png"
    noise_image(20, 20).save(str(p), "PNG")
    ctl = make()
    ctl.settings["open_editor_after_capture"] = False  # no window to save it again
    ctl.import_files([str(p)])
    assert [e["title"] for e in store.entries()] == ["holiday snap"]


def test_network_paths_are_not_opened_and_animations_are_noted(tmp_path, monkeypatch):
    bs = chr(92)
    for p in (bs * 2 + "server" + bs + "share" + bs + "a.png", "//server/share/a.png"):
        img, why = store.read_picture(p)
        assert img is None and "other computers" in why
    class FakeReader:
        def __init__(self, path):
            pass
        def setAutoTransform(self, _v): pass
        def format(self): return b"png"  # (the format the file really has: a picture reader is asked for it)
        def size(self): return noise_image(5, 5).size()
        def read(self): return noise_image(5, 5)
        def imageCount(self): return 3
    import PySide6.QtGui as qg
    monkeypatch.setattr(qg, "QImageReader", FakeReader)
    png = tmp_path / "x.png"
    noise_image(5, 5).save(str(png), "PNG")
    img, note = store.read_picture(str(png))
    assert img is not None and "first picture of the animation" in note



def test_a_wrong_exact_size_or_shape_is_refused_with_a_message(monkeypatch):
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *x, **k: told.append(x[2]), "warning"))
    ctl = make()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk)
    dlg.fixed.setText("1920 by 1080")
    dlg.accept()
    assert told and "1280x720" in told[-1] and dlg.result() != 1
    dlg.fixed.setText("1920x1080")
    dlg.aspect.setText("wide")
    dlg.accept()
    assert "16:9" in told[-1] and dlg.result() != 1
    dlg.aspect.setText("16:9")
    dlg.accept()
    assert dlg.result() == 1 and dlg.result_settings()["fixed_capture_size"] == "1920x1080"


def test_repeat_does_scrolling_captures_and_never_takes_the_spot_of_a_closed_window(monkeypatch):
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    win = Window(55, "page", QRect(10, 10, 300, 200))
    scrolled = []
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [win], use_tray=False, register_keys=False)
    monkeypatch.setattr(ctl, "_begin_scroll", lambda w, mode="scroll": scrolled.append(w.hwnd))
    ctl.last_capture = {"mode": "scroll", "rect": QRect(10, 10, 300, 200), "hwnd": 55}
    run_later(ctl, "repeat")
    assert scrolled == [55]
    ctl.last_capture = {"mode": "window", "rect": QRect(10, 10, 300, 200), "hwnd": 99}  # that window is gone
    run_later(ctl, "repeat")
    assert told and "not open any more" in told[-1] and not ctl.editors


# ---- project files, backup, library folder ----

def test_open_project_file_makes_a_new_capture_and_save_project_writes_one(tmp_path):
    import archive

    ctl = make()
    ctl.settings["open_editor_after_capture"] = False
    d, _ = appmod._new_document(noise_image(50, 40, seed=7), "", "mine")
    d.add(Item("box", x=2, y=2, x2=20, y2=20))
    store.save(d)
    p = archive.save_project(d, str(tmp_path / "m.sidenote"))
    assert ctl.open_project(p) is None  # (no window: the settings say so)
    ids = {e["id"] for e in store.entries()}
    assert len(ids) == 2 and d.id in ids  # the original stays, the opened one is new
    bad = tmp_path / "bad.sidenote"
    bad.write_bytes(b"nope")
    told = []
    import PySide6.QtWidgets as qw
    old = safetext.plain_message
    safetext.plain_message = as_static(lambda *a, **k: told.append(a[2]), "warning")
    try:
        assert ctl.open_project(str(bad)) is None and told and "project" in told[0]
    finally:
        safetext.plain_message = old
    assert len(store.entries()) == 2


def test_backup_and_restore_through_the_controller(tmp_path):
    ctl = make()
    d, _ = appmod._new_document(noise_image(30, 30, seed=9), "", "keep")
    z = str(tmp_path / "b.zip")
    assert ctl.make_backup(z) == "" and os.path.exists(z)
    store.delete(d.id)
    assert store.entries() == []
    got, err = ctl.restore_backup(z)
    assert err == "" and got == (1, 0, 0) and [e["title"] for e in store.entries()] == ["keep"]
    (tmp_path / "nope.zip").write_text("x")
    assert ctl.restore_backup(str(tmp_path / "nope.zip"))[1]


def test_a_library_cannot_be_moved_into_itself_and_its_captures_stay(tmp_path):
    """a folder inside the current library is refused; the captures are still there afterwards."""
    ctl = make()
    a, _ = appmod._new_document(noise_image(30, 30, seed=1), "", "A")
    msg = ctl.move_library(os.path.join(store.captures_dir(), "inner"))
    assert msg and "cannot be inside" in msg
    assert sorted(e["title"] for e in store.entries()) == ["A"]
    assert os.path.exists(os.path.join(store.captures_dir(), a.id, "doc.json"))


def test_the_library_can_be_moved_to_another_folder_and_back_and_the_old_copy_goes(tmp_path):
    ctl = make()
    a, _ = appmod._new_document(noise_image(30, 30, seed=1), "", "A")
    b, _ = appmod._new_document(noise_image(30, 30, seed=2), "", "B")
    default = store.captures_dir()
    where = tmp_path / "elsewhere"
    assert ctl.move_library(str(where)) == "" and ctl.move_left == []
    assert store.captures_dir() == str(where / store.LIBRARY_FOLDER_NAME) and not store.library_is_default()
    assert sorted(e["title"] for e in store.entries()) == ["A", "B"]
    assert store.captures_in(default) == [] and not os.path.exists(os.path.join(default, a.id))  # copied, checked, then removed
    c, _ = appmod._new_document(noise_image(30, 30, seed=3), "", "C")  # new captures go to the new place
    assert os.path.exists(os.path.join(store.captures_dir(), c.id, "doc.json"))
    store._location_cache.clear()  # (a new start of the program reads the choice from the disk)
    assert store.captures_dir() == str(where / store.LIBRARY_FOLDER_NAME)
    assert ctl.move_library(None) == "" and store.library_is_default()
    assert sorted(e["title"] for e in store.entries()) == ["A", "B", "C"]
    assert store.captures_in(str(where / store.LIBRARY_FOLDER_NAME)) == []


def test_a_redaction_made_after_a_move_is_still_there_after_moving_back(tmp_path):
    """A past hole: the old folder kept the unredacted picture and a move back brought it over the redacted one."""
    from PySide6.QtCore import QRect

    ctl = make()
    d, _ = appmod._new_document(noise_image(60, 60, seed=11), "", "R")
    original = d.base.pixelColor(10, 10)
    assert ctl.move_library(str(tmp_path / "b")) == ""
    moved = store.load(d.id)
    moved.redact(QRect(0, 0, 30, 30))
    store.save(moved)
    assert store.load(d.id).base.pixelColor(10, 10) != original
    assert ctl.move_library(None) == ""
    assert store.load(d.id).base.pixelColor(10, 10) != original  # still redacted: no stale copy could come back
    for root, _dirs, files in os.walk(tmp_path / "b"):  # and no picture is left in the folder the library was moved out of
        assert not any(f == "base.png" for f in files), root


def test_a_move_refuses_a_folder_that_already_holds_captures(tmp_path):
    ctl = make()
    appmod._new_document(noise_image(30, 30, seed=1), "", "A")
    assert ctl.move_library(str(tmp_path / "b")) == ""
    appmod._new_document(noise_image(30, 30, seed=2), "", "B")  # now in b; the default folder is empty again
    stale = os.path.join(store.home(), "captures", "aaaaaaaaaaaa")
    os.makedirs(stale)
    open(os.path.join(stale, "doc.json"), "w").write("{}")
    msg = ctl.move_library(None)
    assert "already holds captures" in msg and not store.library_is_default()
    assert len(store.entries()) == 2


def test_discard_right_after_a_move_does_not_delete_a_redacted_capture(tmp_path):
    from PySide6.QtCore import QRect

    ctl = make()
    ctl.settings["open_editor_after_capture"] = True
    d, _ = appmod._new_document(noise_image(60, 60, seed=12), "", "D")
    e = ctl.open_document(d)
    e.canvas.doc.redact(QRect(0, 0, 30, 30))
    assert e.save_library() and not store.lacks_redaction(e.canvas.doc)
    assert ctl.move_library(str(tmp_path / "b")) == ""
    assert not store.lacks_redaction(e.canvas.doc)  # the redaction is in the new place and the window knows it
    assert e._remove_unsafe_copy() is True
    assert store.load(d.id) is not None  # Discard did not delete the capture
    e._dirty = False
    e.close()


def test_a_move_that_cannot_copy_leaves_everything_where_it_was(tmp_path, monkeypatch):
    import archive

    ctl = make()
    appmod._new_document(noise_image(30, 30, seed=1), "", "A")
    default = store.captures_dir()
    real = archive.restore_backup
    monkeypatch.setattr(archive, "restore_backup", lambda p: (lambda r: (r[0] - 1, r[1], 1))(real(p)))
    assert "not moved" in ctl.move_library(str(tmp_path / "b"))
    assert store.captures_dir() == default and len(store.entries()) == 1
    assert store.captures_in(str(tmp_path / "b" / store.LIBRARY_FOLDER_NAME)) == []  # what was copied is taken away again


def test_what_cannot_be_removed_from_the_old_folder_is_listed_and_is_no_longer_a_capture(tmp_path, monkeypatch):
    import shutil

    ctl = make()
    d, _ = appmod._new_document(noise_image(30, 30, seed=1), "", "A")
    old = store.captures_dir()
    held = os.path.join(old, d.id)
    real = shutil.rmtree
    monkeypatch.setattr(shutil, "rmtree", lambda p, **k: None if os.path.normcase(str(p)) == os.path.normcase(held) else real(p, **k))
    assert ctl.move_library(str(tmp_path / "b")) == ""
    assert ctl.move_left == [held] and store.captures_in(old) == []  # listed, and nothing there pretends to be a capture
    assert [e["title"] for e in store.entries()] == ["A"]


def test_the_library_folder_must_be_on_this_computer_and_writable(tmp_path):
    ctl = make()
    bs = chr(92)
    assert "network" in ctl.move_library(bs * 2 + "server" + bs + "share")
    assert ctl.move_library("relative/path") != ""
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert ctl.move_library(str(blocker / "sub")) != ""  # a path under a file cannot be made
    assert store.library_is_default()  # nothing changed


def test_a_failed_move_leaves_the_library_where_it_was(tmp_path, monkeypatch):
    import archive

    ctl = make()
    appmod._new_document(noise_image(30, 30, seed=1), "", "A")
    before = store.captures_dir()
    monkeypatch.setattr(archive, "restore_backup", lambda p: (0, 0, 1))
    assert "not moved" in ctl.move_library(str(tmp_path / "x"))
    assert store.captures_dir() == before and len(store.entries()) == 1


def test_dropping_a_project_file_on_the_library_opens_it(tmp_path):
    import archive

    ctl = make()
    ctl.settings["open_editor_after_capture"] = False
    d, _ = appmod._new_document(noise_image(30, 30, seed=4), "", "p")
    p = archive.save_project(d, str(tmp_path / "p.sidenote"))
    ctl.library_window = None
    lib = appmod.Library(ctl)
    lib.import_dropped([p])
    assert len(store.entries()) == 2


def test_grab_text_from_the_screen_copies_the_words_and_keeps_nothing(monkeypatch):
    import ocr
    from PySide6.QtWidgets import QApplication
    from test_ocr import text_image

    if not ocr.available():
        pytest.skip("no Windows text recognition language")
    assert "text" in dict(appmod.ACTIONS) and store.DEFAULT_SETTINGS["hotkeys"]["text"]
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    ctl = make()
    QApplication.clipboard().clear()
    ctl._grab_text(text_image(["Order 99120 shipped", "to: bob@example.org"]))
    end = __import__("time").time() + 20
    while not ctl.last_sent and __import__("time").time() < end:
        settle(50)
    assert ctl.last_sent.startswith("Copied") and not ctl._busy
    text = QApplication.clipboard().text()
    assert "Order 99120" in text and "bob@example.org" in text
    assert store.entries() == [] and not ctl.editors  # nothing was kept: not the picture, not a capture
    blank = text_image([" "])
    ctl.last_sent = ""
    ctl._grab_text(blank)
    end = __import__("time").time() + 20
    while not ctl.last_sent and __import__("time").time() < end:
        settle(50)
    assert ctl.last_sent == "No text was found there."


def test_new_blank_really_closes_with_ok(monkeypatch):
    from PySide6.QtCore import QTimer

    ctl = make()
    ctl.settings["open_editor_after_capture"] = False
    ctl.library = lib = appmod.Library(ctl)

    def press():
        w = QApplication.activeModalWidget()
        if w is None:
            QTimer.singleShot(30, press)
        else:
            w.accept()

    QTimer.singleShot(30, press)
    lib.new_blank()  # (regression: dlg.Accepted does not exist in PySide6)
    assert len(store.entries()) == 1


def test_putting_captures_together_makes_one_new_capture_with_editable_marks_and_leaves_the_originals(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: 0, "warning"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: 0, "information"))
    ctl = make()
    ids = []
    for t in ("First", "Second"):
        run_later(ctl, "screen")
        ctl.editors[-1].canvas.doc.title = t
        ctl.editors[-1].save_library()
        ids.append(ctl.editors[-1].canvas.doc.id)
        ctl.editors[-1]._dirty = False
    before = {i: store.load(i).base.size() for i in ids}
    n = len(store.entries())
    assert ctl.combine(ids[:1]) is None  # one is not enough
    e = ctl.combine(ids, "steps", 2, 20, "#ffffff", "How to", ["Do this", "Then this"])
    assert e is not None and len(store.entries()) == n + 1
    doc = e.canvas.doc
    assert [i.kind for i in doc.items].count("pin") == 2 and [i.text for i in doc.items if i.kind == "text"] == ["How to", "Do this", "Then this"]
    assert not doc.can_undo() and doc.title == "How to"
    assert {i: store.load(i).base.size() for i in ids} == before  # the originals are as they were
    saved = store.load(doc.id)
    assert saved is not None and len(saved.items) == len(doc.items)
    assert ctl.combine(ids + ["000000000000"]) is None  # one that cannot be read: nothing is made
    assert len(store.entries()) == n + 1
    e._dirty = False


def test_the_combine_dialog_keeps_the_order_and_captions_the_person_gave():
    from imagedialogs import CombineDialog

    d = CombineDialog([("a" * 12, "One"), ("b" * 12, "Two")])
    d.list.item(1).setText("Second one")
    d.layout_box.setCurrentIndex(3)
    d.title.setText("T")
    v = d.values()
    assert v["ids"] == ["a" * 12, "b" * 12] and v["captions"] == ["One", "Second one"] and v["layout"] == "steps" and v["title"] == "T"


def _picker_start(ctl, mode):
    from PySide6.QtTest import QTest

    ctl.start(mode)
    QTest.qWait(400)
    pk = ctl.pickers[0]
    c = pk.model.windows[0].rect.center()
    pk.model.press(c); pk.model.release(c)
    pk._finish()


def test_a_sideways_scrolling_capture_joins_the_pictures_into_one_wide_picture():
    from PySide6.QtGui import QTransform

    content = noise_image(900, 200, seed=31)  # a wide page
    state = {"off": 0, "dirs": []}

    def grab_rect(rect):
        return content.copy(state["off"], 0, rect.width(), rect.height())

    def scroller(point, notches, horizontal=False):
        state["dirs"].append(horizontal)
        state["off"] = min(state["off"] + 130, content.width() - 300)
        return True

    wins = [Window(5, "Wide page", QRect(100, 80, 300, 200))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=grab_rect, scroller=scroller, protect=lambda h: None, scroll_pause_ms=20)
    _picker_start(ctl, "hscroll")
    settle(1500)
    assert len(ctl.editors) == 1
    doc = ctl.editors[0].canvas.doc
    assert doc.base == content and state["dirs"] and all(state["dirs"])  # asked to scroll sideways, every time
    assert ctl.last_capture["mode"] == "hscroll"
    ctl.editors[0]._dirty = False


def test_the_person_scrolls_and_the_capture_follows_until_they_stop(monkeypatch):
    content = noise_image(200, 1200, seed=32)
    state = {"off": 0}

    def grab_rect(rect):
        return content.copy(0, state["off"], rect.width(), rect.height())

    wins = [Window(5, "Long page", QRect(100, 80, 200, 300))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=grab_rect, scroller=lambda p, n: False, protect=lambda h: None, scroll_pause_ms=20)
    _picker_start(ctl, "panorama")
    from scrolling import FollowRun

    monkeypatch.setattr(FollowRun, "IDLE_POLLS", 25)  # (half a second of nothing new ends it: no waiting around in the test)
    from PySide6.QtTest import QTest

    for off in (0, 90, 90, 90, 180, 180, 180, 270, 270, 270):  # the person scrolls by hand, in steps
        state["off"] = off
        QTest.qWait(70)
    settle(1500)
    assert len(ctl.editors) == 1
    doc = ctl.editors[0].canvas.doc
    assert doc.base == content.copy(0, 0, 200, 270 + 300) and ctl.last_capture["mode"] == "panorama"
    assert ctl.scroll_bar is None and not ctl._busy
    ctl.editors[0]._dirty = False


def test_the_new_scroll_actions_have_hotkeys_fallbacks_buttons_and_preset_modes():
    import presets

    for name in ("hscroll", "panorama", "scroll2d"):
        assert name in dict(appmod.ACTIONS) and store.DEFAULT_SETTINGS["hotkeys"][name] and store.FALLBACK_HOTKEYS[name]
        assert name in dict(presets.MODES)
    assert len(set(store.DEFAULT_SETTINGS["hotkeys"].values())) == len(store.DEFAULT_SETTINGS["hotkeys"])


def _kept_captures(ctl, n=3):
    ids = []
    for t in ("Alpha", "Beta", "Gamma")[:n]:
        run_later(ctl, "screen")
        ctl.editors[-1].canvas.doc.title = t
        ctl.editors[-1].save_library()
        ids.append(ctl.editors[-1].canvas.doc.id)
        ctl.editors[-1]._dirty = False
    return ids


def test_batch_export_writes_every_capture_smaller_with_effects_and_leaves_the_library_alone(tmp_path):
    from PySide6.QtGui import QImage

    import presets

    ctl = make()
    ids = _kept_captures(ctl)
    sizes = {i: store.load(i).base.size() for i in ids}
    out = tmp_path / "out"
    written, failed = ctl.export_files(ids, str(out), ext=".png", max_width=100, max_height=0,
                                       effects=presets.effect_calls({"effects": ["grayscale", "border"]}), with_margin=True)
    assert not failed and len(written) == 3
    names = sorted(p.name for p in out.iterdir())
    assert names == ["Alpha.png", "Beta.png", "Gamma.png"]
    img = QImage(str(out / "Alpha.png"))
    w0 = sizes[ids[0]].width()
    assert img.width() == min(100, w0) + 4  # fitted to 100 wide (never enlarged), then a 2 px border each side
    assert {i: store.load(i).base.size() for i in ids} == sizes  # the library holds them as they were
    again, failed2 = ctl.export_files(ids, str(out), ext=".png")
    assert len(again) == 3 and sorted(p.name for p in out.iterdir()).count("Alpha-2.png") == 1  # nothing is overwritten


def test_batch_export_reports_the_ones_it_could_not_do_and_goes_on(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl = make()
    ids = _kept_captures(ctl, 2)
    written, failed = ctl.export_files(ids + ["000000000000"], str(tmp_path / "o"), ext=".jpg")
    assert len(written) == 2 and len(failed) == 1 and told and "not" in told[0]
    assert all(p.endswith(".jpg") for _, p in written)
    import export
    import pytest

    with pytest.raises(ValueError):
        export.export_batch(ids, str(tmp_path / "o"), ext=".exe")
    with pytest.raises(ValueError):
        export.export_batch([], str(tmp_path / "o"))


def test_the_batch_dialog_reports_what_was_chosen_in_the_order_effects_are_applied():
    from imagedialogs import BatchDialog

    d = BatchDialog(3)
    d.format.setCurrentIndex(1)
    d.width_limit.setValue(800)
    d.effect_boxes["shadow"].setChecked(True)
    d.effect_boxes["border"].setChecked(True)
    v = d.values()
    assert v["ext"] == ".jpg" and v["max_width"] == 800 and [n for n, _ in v["effects"]] == ["border", "shadow"]


def test_exporting_combining_or_a_guide_does_not_make_an_open_redacted_capture_look_unkept(tmp_path):
    from PySide6.QtCore import QRect

    ctl = make()
    ctl.settings["open_editor_after_capture"] = True
    d, _ = appmod._new_document(noise_image(60, 60, seed=12), "", "D")
    other, _ = appmod._new_document(noise_image(60, 60, seed=13), "", "O")
    e = ctl.open_document(d)
    e.canvas.doc.redact(QRect(0, 0, 30, 30))
    assert e.save_library() and not store.lacks_redaction(e.canvas.doc)
    written, failed = ctl.export_files([d.id, other.id], str(tmp_path / "out"), ext=".png")
    assert len(written) == 2 and not failed
    assert not store.lacks_redaction(e.canvas.doc)
    ctl.combine([d.id, other.id], "grid", 2, 10, "#ffffff", "", [])
    assert not store.lacks_redaction(e.canvas.doc)
    e.canvas.doc.title = "changed"
    assert e._remove_unsafe_copy() is True  # Discard
    assert store.load(d.id) is not None  # the redacted capture is still in the library
    e._dirty = False
    e.close()


def test_discard_after_a_guide_or_a_move_also_leaves_the_redacted_capture_and_a_job_in_progress_blocks_it(tmp_path, monkeypatch):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QFileDialog

    ctl = make()
    ctl.settings["open_editor_after_capture"] = True
    d, _ = appmod._new_document(noise_image(60, 60, seed=14), "", "G")
    e = ctl.open_document(d)
    e.canvas.doc.redact(QRect(0, 0, 30, 30))
    assert e.save_library()
    out = tmp_path / "g"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(out)))
    dlg = appmod.GuideDialog([d.id], str(tmp_path))
    dlg.write()
    assert dlg.written and not store.lacks_redaction(e.canvas.doc)
    assert ctl.move_library(str(tmp_path / "m")) == "" and not store.lacks_redaction(e.canvas.doc)
    # an unkept redaction (the library still has the old picture) is removed by Discard, unless a job is reading the capture just then
    e.canvas.doc.redact(QRect(30, 30, 20, 20))
    assert store.lacks_redaction(e.canvas.doc)
    with store.holding([d.id]):
        assert store.discard_copy(e.canvas.doc) == "busy" and store.load(d.id) is not None
    assert store.discard_copy(e.canvas.doc) == "removed" and store.load(d.id) is None
    assert not store.is_held(d.id)
    e._dirty = False
    e._discarded = True
    e.close()


def test_reading_the_words_of_the_screen_has_no_whole_desktop_shortcut():
    from picker import PickerModel

    assert PickerModel(QRect(0, 0, 100, 100).size(), "region").allow_whole is True
    assert PickerModel(QRect(0, 0, 100, 100).size(), "region", allow_whole=False).allow_whole is False
    ctl = make()
    ctl.start("text")
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    pk = ctl.pickers[0]
    assert pk.model.allow_whole is False
    from PySide6.QtCore import Qt as _Qt

    pk.key(_Qt.Key_Return)
    assert pk.model.result is None  # Enter did nothing
    pk.model.cancel()
    pk._finish()


def test_restoring_a_backup_from_the_library_window_runs_off_the_screens_thread_behind_a_box(tmp_path, monkeypatch):
    import threading

    import archive
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl = make()
    d, _ = appmod._new_document(noise_image(30, 30, seed=19), "", "keep")
    z = str(tmp_path / "b.zip")
    assert ctl.make_backup(z) == ""
    store.delete(d.id)
    lib = appmod.Library(ctl)
    ctl.library = lib
    ran_on = []
    real = archive.restore_backup
    monkeypatch.setattr(archive, "restore_backup", lambda p: (ran_on.append(threading.current_thread()), real(p))[1])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (z, "")))
    lib.restore()
    assert ran_on and ran_on[0] is not threading.main_thread()
    assert [e["title"] for e in store.entries()] == ["keep"] and told and "Restored 1" in told[-1]
    # a failure on the worker comes back as a sentence, not an uncaught error
    monkeypatch.setattr(archive, "restore_backup", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    lib.restore()
    assert "could not be read" in told[-1] and "boom" in told[-1]


# ---- a video from kept captures ----
def test_the_library_makes_a_video_of_the_chosen_captures_as_a_new_recording_and_leaves_the_captures_alone(tmp_path, monkeypatch):
    import mf

    ctl = make()
    ids = _kept_captures(ctl, 3)
    before = {i: store.load(i).base for i in ids}
    shown = []
    monkeypatch.setattr(ctl, "show_recordings", lambda select="", note="": shown.append((select, note)))
    why = ctl.make_video(ids, seconds_each=0.5, fade=0.0, fps=10, title="Three")
    assert why == "" and len(shown) == 1
    cid = shown[0][0]
    meta = store.load_clip_meta(cid)
    assert meta["title"] == "Three" and meta["frames"] == 15 and meta["fps"] == 10 and meta["hide"] == [] and meta["audio"] is False
    assert os.path.getsize(store.clip_video(cid)) > 1000
    with mf.VideoReader(store.clip_video(cid), audio=False) as r:
        assert (r.width, r.height) == (meta["width"], meta["height"])
    assert {i: store.load(i).base for i in ids} == before, "the captures are not changed"
    assert not [e for e in store.entries() if e["id"] not in ids], "and no capture was added"


def test_a_video_that_cannot_be_made_says_why_and_leaves_no_recording(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl = make()
    ids = _kept_captures(ctl, 2)
    monkeypatch.setattr(ctl, "show_recordings", lambda *a, **k: told.append("SHOWN"))
    why = ctl.make_video(ids + ["000000000000"], seconds_each=0.5, fade=0.0, fps=10)
    assert "could not be read" in why and told == [why] and store.clip_entries() == []
    import export

    def cancel(*a, **k):
        raise appmod._Canceled()

    monkeypatch.setattr(export, "video_from_pictures", cancel)
    told.clear()
    assert ctl.make_video(ids).startswith("Canceled") and told == [] and store.clip_entries() == []


def test_the_video_window_lists_the_captures_in_order_and_hands_back_what_was_chosen():
    import imagedialogs

    dlg = imagedialogs.VideoDialog([("a" * 12, "One"), ("b" * 12, "Two")])
    dlg.seconds.setValue(2.0)
    dlg.fade.setValue(0.25)
    dlg.fps.setCurrentIndex(dlg.fps.findData(24))
    dlg.title.setText("  My tour ")
    v = dlg.values()
    assert v == {"ids": ["a" * 12, "b" * 12], "seconds_each": 2.0, "fade": 0.25, "fps": 24, "title": "My tour"}
    dlg.close()


def test_the_sentence_for_captures_that_could_not_be_kept_names_what_is_being_made_without_a_string_replace(tmp_path, monkeypatch):
    import app as appmod
    import inspect
    from conftest import noise_image
    from document import Document
    from editor import Editor

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    e = Editor(Document(noise_image(100, 80, seed=2)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    e._dirty = True
    e.save_library = lambda: False
    e.save_error = "the drive is full"

    class Stub:  # (save_open_editors only reads the list of windows)
        editors = [e]

    ids = {e.canvas.doc.id}
    for purpose in ("guide", "video", "files", "result"):
        why = appmod.Controller.save_open_editors(Stub(), ids, purpose)
        assert f"so the {purpose} would not match" in why and "the drive is full" in why
    assert appmod.Controller.save_open_editors(Stub(), ids).count("the guide would not match") == 1, "(the default is still the guide)"
    assert ".replace(\"the guide would not match\"" not in inspect.getsource(appmod), "no caller patches another function's sentence"
    e._dirty = False
    e.close()


def test_back_up_and_move_library_say_what_they_are_when_an_open_capture_cannot_be_kept(tmp_path, monkeypatch):
    """both said 'so the guide would not match what you see'."""
    ctl, ed = _redacted_editor(monkeypatch, fail_save=True)
    said = ctl.make_backup(str(tmp_path / "b.zip"))
    assert "backup would not match" in said and "guide" not in said
    moved = ctl.move_library(str(tmp_path / "new"))
    assert "move would not match" in moved and "guide" not in moved
    ed._dirty = False
    ed._discarded = True


def test_what_the_office_program_answered_after_the_window_was_closed_is_said_in_the_tray(monkeypatch):
    ctl = make()
    said = []
    monkeypatch.setattr(ctl, "tray", type("T", (), {"showMessage": lambda self, *a: said.append(a)})())
    ctl._office_told("Word did not answer in 30 seconds.", True)
    assert said and said[0][1] == "Word did not answer in 30 seconds." and ctl.last_sent == "Word did not answer in 30 seconds."
    run_later(ctl, "screen")
    assert ctl.editors[-1].on_office_result == ctl._office_told, "every window is given it"
    ctl.editors[-1]._dirty = False
    ctl.editors[-1]._discarded = True


def test_a_scrolling_capture_whose_seam_could_not_be_checked_tells_the_person(monkeypatch):
    """A join that went through but did not line up is said, not silent."""
    import scrolling
    from scrolling import ScrollRun

    ctl = make()
    run = ScrollRun(lambda: noise_image(100, 80), lambda: None)
    run.frames.append(noise_image(100, 80))
    run.done, run.reason = True, "end"
    monkeypatch.setattr(ScrollRun, "result", lambda self: (setattr(self, "join_warning", "2 of the joins between pictures did not line up: look."), noise_image(100, 80))[1])
    ctl._finish_scroll(run)
    settle(600)
    ed = ctl.editors[-1]
    assert "did not line up" in ed.status.currentMessage()
    ed._dirty = False
    ed._discarded = True


def test_a_note_about_a_join_that_may_be_wrong_stays_on_the_status_line_for_a_minute(monkeypatch):
    """it was a 12 second status line, for a picture the person goes on to save and share."""
    from PySide6.QtWidgets import QStatusBar
    from scrolling import ScrollRun

    shown = []
    real = QStatusBar.showMessage
    monkeypatch.setattr(QStatusBar, "showMessage", lambda self, text, ms=0: (shown.append((text, ms)), real(self, text, ms))[1])
    ctl = make()
    run = ScrollRun(lambda: noise_image(100, 80), lambda: None)
    run.frames.append(noise_image(100, 80))
    run.done, run.reason = True, "end"
    monkeypatch.setattr(ScrollRun, "result", lambda self: (setattr(self, "join_warning", "1 of the joins between pictures did not line up: x"), noise_image(100, 80))[1])
    ctl._finish_scroll(run)
    settle(600)
    notes = [ms for text, ms in shown if "did not line up" in text]
    assert notes and notes[-1] >= 60000, shown
    ed = ctl.editors[-1]
    ed._dirty = False
    ed._discarded = True


def _scroll_with(monkeypatch, warning="", error="", joined=1, reason="end", frames=1):
    """A scrolling capture finished with the join saying `warning` / `error`; returns the controller and its new editor."""
    from scrolling import ScrollRun

    ctl = make()
    run = ScrollRun(lambda: noise_image(100, 80), lambda: None)
    for _ in range(frames):
        run.frames.append(noise_image(100, 80))
    run.done, run.reason = True, reason

    def result(self):
        self.join_warning, self.join_error, self.joined = warning, error, joined
        return noise_image(100, 80)

    monkeypatch.setattr(ScrollRun, "result", result)
    ctl._finish_scroll(run)
    settle(600)
    return ctl, ctl.editors[-1]


def test_a_scrolling_capture_keeps_what_its_join_was_told_and_shows_it_in_the_editor_and_the_library(monkeypatch):
    """the note was a status line for a minute and then gone: nothing about the saved capture said its join was not fully checked."""
    said = []
    import editor as _editor_for_join
    monkeypatch.setattr(safetext, "plain_message", lambda parent, icon, title, text, *a, **k: said.append(text) if text.startswith("2 of the joins") else 0)  # (the join note is shown as plain text: its box is the editor's plain message)
    note = "2 of the joins between pictures did not line up: a few rows may be repeated or missing where the pictures meet."
    ctl, ed = _scroll_with(monkeypatch, warning=note)
    assert not ed.join_badge.isHidden() and ed.join_badge.text() == "Join not fully checked" and ed.join_badge.toolTip() == note
    ed.join_badge.click()
    assert said == [note], "a click on the badge says the note again"
    kept = store.entries()[0]
    assert kept["join"] == note, "it is on the capture itself, not only on the screen"
    lib = appmod.Library(ctl)
    lib.show()
    card = lib.list.item(0)
    assert "Join not fully checked" in card.text() and note in card.toolTip()
    lib.close()
    ed._dirty = False
    ed._discarded = True


def test_a_scrolling_capture_cut_short_keeps_the_sentence_about_the_join_not_the_one_about_how_the_run_ended(monkeypatch):
    ctl, ed = _scroll_with(monkeypatch, error="the content moved too far", joined=3, reason="limit", frames=6)
    kept = store.entries()[0]["join"]
    assert "could not be joined all the way. 3 of 6 are in the picture: the content moved too far" in kept
    assert "(" not in kept and kept.count(":") == 1, "one colon, and no brackets inside brackets: the count first, then the reason"
    assert "Stopped after" not in kept, "that is about the run, and stays a status line"
    assert "Stopped after" in ed.status.currentMessage() and "3 of 6" in ed.status.currentMessage()
    assert not ed.join_badge.isHidden()
    ed._dirty = False
    ed._discarded = True


def test_a_capture_whose_join_was_clean_has_no_badge_and_no_line_in_the_library(monkeypatch):
    ctl, ed = _scroll_with(monkeypatch)
    assert ed.join_badge.isHidden()
    assert store.entries()[0]["join"] == ""
    lib = appmod.Library(ctl)
    lib.show()
    assert "Join not fully checked" not in lib.list.item(0).text()
    lib.close()
    ed._dirty = False
    ed._discarded = True


def test_a_scrolling_capture_that_ended_on_a_blank_picture_tells_the_person(monkeypatch):
    """more than half a page could be missing with no word."""
    import scrolling
    from PySide6.QtGui import QImage

    ctl = make()
    blank = QImage(100, 80, QImage.Format_ARGB32)
    blank.fill(0xFFFFFFFF)
    run = scrolling.ScrollRun(lambda: blank, lambda: None)
    run.frames.extend([noise_image(100, 80), blank.copy()])
    run.done, run.reason = True, "end"
    monkeypatch.setattr(scrolling.ScrollRun, "result", lambda self: noise_image(100, 80))
    ctl._finish_scroll(run)
    settle(600)
    ed = ctl.editors[-1]
    assert "The last picture is blank" in ed.status.currentMessage()
    assert ed.join_badge.isHidden(), "(it is about how the run ended, not about the join: no badge)"
    ed._dirty = False
    ed._discarded = True


@pytest.mark.parametrize("error,expected", [("The content moved too far.", "the content moved too far"), ("OCR could not read it.", "OCR could not read it"), ("X is not here", "X is not here"), ("A seam could not be found.", "a seam could not be found"), ("I could not read it.", "I could not read it")])
def test_the_reason_in_the_note_starts_in_lower_case_only_when_it_starts_with_an_ordinary_word(monkeypatch, error, expected):
    ctl, ed = _scroll_with(monkeypatch, error=error, joined=3, reason="limit", frames=6)
    assert f"are in the picture: {expected}." in store.entries()[0]["join"]


def test_the_join_note_is_said_again_when_the_picture_leaves_not_only_as_a_badge(monkeypatch):
    """the status line was replaced by the next thing the person did, and sharing the picture is what the note is about."""
    note = "2 of the joins between pictures did not line up: a few rows may be repeated or missing where the pictures meet."
    ctl, ed = _scroll_with(monkeypatch, warning=note)
    ed.copy()
    assert "Copied picture" in ed.status.currentMessage() and "join was not fully checked" in ed.status.currentMessage()
    ed._dirty = False
    ed._discarded = True
    ctl2, ed2 = _scroll_with(monkeypatch, warning="")
    ed2.copy()
    assert "Copied picture" in ed2.status.currentMessage() and "join" not in ed2.status.currentMessage(), "a capture whose join was fine says nothing of it"
    ed2._dirty = False
    ed2._discarded = True


def test_the_join_note_is_said_again_when_the_picture_is_dragged_out(monkeypatch):
    """copy, save, print and open-with said it; the drag, the way the picture most often leaves, did not."""
    note = "2 of the joins between pictures did not line up: a few rows may be repeated or missing where the pictures meet."
    ctl, ed = _scroll_with(monkeypatch, warning=note)
    ed.drag_handle.start_drag()
    assert ed.drag_handle.started == 1
    assert "Dragging the picture out" in ed.status.currentMessage() and "join was not fully checked" in ed.status.currentMessage()
    ed._dirty = False
    ed._discarded = True
    ctl2, ed2 = _scroll_with(monkeypatch, warning="")
    ed2.status.showMessage("before")
    ed2.drag_handle.start_drag()
    assert ed2.status.currentMessage() == "before", "a capture whose join was fine says nothing"
    ed2._dirty = False
    ed2._discarded = True


def test_a_copy_with_a_failing_library_and_a_join_note_says_both(monkeypatch):
    """(e): the library failure and the join note are both told (the second added to the first, not instead of it)."""
    note = "2 of the joins between pictures did not line up: a few rows may be repeated or missing where the pictures meet."
    ctl, ed = _scroll_with(monkeypatch, warning=note)
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("[Errno 28] No space left on device")))
    ed._mark_dirty()
    ed.copy()
    said = ed.status.currentMessage()
    assert "could not be kept in the library" in said and "No space left on device" in said and "join was not fully checked" in said
    ed._dirty = False
    ed._discarded = True


def test_the_library_failure_sentence_ends_with_a_stop_before_the_join_sentence(monkeypatch):
    """an error text without a stop ran straight into the next sentence."""
    note = "2 of the joins between pictures did not line up: a few rows may be repeated or missing where the pictures meet."
    ctl, ed = _scroll_with(monkeypatch, warning=note)
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("[Errno 28] No space left on device")))
    ed._mark_dirty()
    assert "No space left on device. The join was not fully checked" in ed._before_export()
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("The drive is full.")))
    ed._mark_dirty()
    said = ed._before_export()
    assert "The drive is full. The join" in said and ".." not in said
    ed._dirty = False
    ed._discarded = True


# ---- the way last used (the capture window remembers one for images and one for videos) ----
def test_a_bad_remembered_way_in_the_settings_file_is_ignored():
    for image, video in (("record", "../../x"), ("steps", "region"), (7, True), ("REGION", "record "), ("repeat", None)):
        store.save_settings({**store.load_settings(), "launcher_image_mode": image, "launcher_video_mode": video})
        s = store.load_settings()
        assert s["launcher_image_mode"] == "" and s["launcher_video_mode"] == "", (image, video)


def test_every_way_in_a_list_has_a_label_a_key_and_an_action():
    for mode in store.IMAGE_LAUNCH + store.VIDEO_LAUNCH:
        assert mode in WAY_LABELS and mode in dict(appmod.ACTIONS) and store.DEFAULT_SETTINGS["hotkeys"][mode]


# ---- scrolling both ways ----

def _both_ways_controller(world, **kw):
    """A controller whose window is `world` (test_scroll2d.World: a made-up picture seen through a moving viewport) and whose wheel moves it."""
    seen = []

    def wheel(way):
        def turn(point, notches, horizontal=False):
            direction = ("right" if notches > 0 else "left") if horizontal else ("down" if notches > 0 else "up")
            seen.append((direction, abs(notches)))
            return getattr(world, way)(direction, abs(notches))
        return turn

    from test_scroll2d import WIN_H, WIN_W

    wins = [Window(5, "Big page", QRect(100, 80, WIN_W, WIN_H))]
    ctl = appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), windows=lambda own=(): wins, use_tray=False,
                            register_keys=False, grab_rect=lambda rect: world.grab(), scroller=wheel("post"), scroller_fallback=wheel("real"),
                            protect=lambda h: None, scroll_pause_ms=15, **kw)
    return ctl, seen


def test_scrolling_both_ways_captures_a_page_wider_and_taller_than_the_window():
    from test_scroll2d import World

    content = noise_image(420, 560, seed=61)
    world = World(content)
    ctl, seen = _both_ways_controller(world)
    _picker_start(ctl, "scroll2d")
    settle(8000)
    assert len(ctl.editors) == 1
    ed = ctl.editors[0]
    assert ed.canvas.doc.base == content and ctl.last_capture["mode"] == "scroll2d"
    assert ctl.scroll_bar is None and not ctl._busy
    assert {d for d, _ in seen} == {"up", "down", "left", "right"}, "the wheel was turned every way: home, down, back up, sideways"
    assert ed.join_badge.isHidden() and ed.canvas.doc.join_warning == ""
    assert ctl.last_scroll["reason"] == "end" and ctl.last_scroll["pictures"] > 4
    ed._dirty = False


def test_scrolling_both_ways_with_a_join_that_could_not_be_checked_sets_the_badge():
    from test_scroll2d import World

    content = noise_image(900, 260, seed=62)
    world = World(content, h_unit=140)  # a notch moves nearly a whole window sideways: the columns share too little
    ctl, seen = _both_ways_controller(world)
    _picker_start(ctl, "scroll2d")
    settle(8000)
    ed = ctl.editors[0]
    assert ed.canvas.doc.join_warning and not ed.join_badge.isHidden() and ed.join_badge.text() == "Join not fully checked"
    assert store.entries()[0]["join"] == ed.canvas.doc.join_warning
    ed._dirty = False


def test_stop_and_keep_while_scrolling_both_ways_keeps_what_was_taken():
    from test_scroll2d import World

    content = noise_image(900, 700, seed=63)
    world = World(content)
    ctl, seen = _both_ways_controller(world)
    _picker_start(ctl, "scroll2d")
    settle(900)
    assert ctl.scroll_bar is not None, "still running"
    ctl.scroll_bar.findChild(appmod.QPushButton).click()
    settle(3000)
    assert len(ctl.editors) == 1 and ctl.last_scroll["reason"] == "stopped"
    doc = ctl.editors[0].canvas.doc
    assert doc.base.width() >= 160 and doc.base.height() >= 200
    assert doc.base == content.copy(0, 0, doc.base.width(), doc.base.height())
    ctl.editors[0]._dirty = False


def test_repeating_a_both_ways_capture_scrolls_both_ways_again(monkeypatch):
    began = []
    ctl = make()
    monkeypatch.setattr(ctl, "_begin_scroll", lambda w, mode="scroll": began.append((w.hwnd, mode)))
    monkeypatch.setattr(ctl, "_windows", lambda own=(): [Window(55, "Big page", QRect(10, 10, 300, 200))])
    ctl.last_capture = {"mode": "scroll2d", "rect": QRect(10, 10, 300, 200), "hwnd": 55}
    ctl._repeat(FAKE[0], QRect(0, 0, 800, 600))
    assert began == [(55, "scroll2d")]


def test_the_both_ways_action_has_its_hotkeys_a_button_a_label_and_a_preset_mode():
    import capturewindow
    import presets

    assert store.DEFAULT_SETTINGS["hotkeys"]["scroll2d"] == "Ctrl+Alt+F7" and store.FALLBACK_HOTKEYS["scroll2d"] == "Alt+Shift+F7"
    assert "scroll2d" in appmod.SCROLL_MODES and "scroll2d" in dict(appmod.ACTIONS) and "scroll2d" in store.IMAGE_LAUNCH
    assert capturewindow.WAY_LABELS["scroll2d"] == "Scroll both ways" and capturewindow.CAPS["scroll2d"][1] is None, "no pointer toggle: the pointer is not added to scrolling captures"
    assert "scroll2d" in dict(presets.MODES)
    hk = store.DEFAULT_SETTINGS["hotkeys"]
    assert len(set(hk.values())) == len(hk)


def test_a_refused_library_folder_keeps_its_permissions(tmp_path):
    """a folder that already holds another library's captures is refused, and its permissions are not rewritten on the
    way (the refusal comes before the ACL step). Before the fix the Everyone entry was removed as well."""
    import subprocess
    import sys

    import pytest

    if sys.platform != "win32":
        pytest.skip("Windows permissions")
    ctl = make()
    appmod._new_document(noise_image(30, 30, seed=3), "", "A")
    other = tmp_path / "Sidenote library" / "aaaaaaaaaaaa"
    other.mkdir(parents=True)
    (other / "doc.json").write_text("{}")
    subprocess.run([store._system32("icacls.exe"), str(tmp_path / "Sidenote library"), "/grant", "*S-1-1-0:(OI)(CI)R"],
                   capture_output=True, check=True)
    msg = ctl.move_library(str(tmp_path))
    assert "already holds captures" in msg or "cannot" in msg
    listing = subprocess.run([store._system32("icacls.exe"), str(tmp_path / "Sidenote library")], capture_output=True, text=True).stdout
    assert "Everyone" in listing, "the refused folder's permissions were rewritten"
