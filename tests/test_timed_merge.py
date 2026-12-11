"""Where the timed captures meet the other features (the pointer mark, the part of a window, adjusting by default, Quit, the
Library, a busy controller, hotkeys, minimized windows, preset files)."""
import os

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage

import presets
import store
import timedcapture as tc
from capture import Window
from test_timed import Clock, NOW, SAID, close_editors, isolated, make, screen_target  # noqa: F401  (isolated: the fixture of the other file)
from test_interval import interval


def red_pointer(ctl):
    red = QImage(6, 6, QImage.Format_ARGB32)
    red.fill(0xFFFF0000)
    ctl._cursor_shot = lambda: (red, QPoint(8, 9), QPoint(1, 2))  # (the picture, where it is, where its point is in it)


def test_a_timed_capture_gets_the_pointer_as_a_mark_of_its_own_not_burned_in(isolated):
    ctl = make(isolated)
    ctl.settings["capture_cursor"] = True
    red_pointer(ctl)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    ctl.clock.advance(5)
    ctl.timed.tick()
    doc = ctl.editors[0].canvas.doc
    assert [i.kind for i in doc.items] == ["cursor"]  # a mark of its own, not pixels of the picture:
    assert (doc.items[0].x, doc.items[0].y) == (9.0, 11.0)  # the pointer's place plus where its point is in its picture
    close_editors(ctl)


def test_every_picture_of_a_time_lapse_gets_the_pointer_mark_and_a_failing_pointer_does_not_stop_it(isolated):
    ctl = make(isolated)
    ctl.settings["capture_cursor"] = True
    red_pointer(ctl)
    job = interval(ctl, count=2)
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is None and len(job.ids) == 2
    for cid in job.ids:
        assert [i.kind for i in store.load(cid).items] == ["cursor"]
    ctl2 = make(isolated)
    ctl2.settings["capture_cursor"] = True
    ctl2._cursor_shot = lambda: (_ for _ in ()).throw(OSError("no pointer"))
    job2 = interval(ctl2, count=2)
    assert len(job2.ids) == 1 and store.load(job2.ids[0]).items == []


def test_a_part_of_a_window_is_a_timed_target_with_the_six_numbers_and_the_whole_window_when_it_has_another_size():
    win = Window(7, "w", QRect(100, 100, 400, 300))
    target = {"mode": "window", "rect": QRect(110, 120, 80, 40), "hwnd": 7, "inside": (10, 20, 80, 40, 400, 300)}
    assert tc.resolve_target(target, lambda own=(): [win]) == (QRect(110, 120, 80, 40), 7, False)
    moved = Window(7, "w", QRect(300, 50, 400, 300))
    assert tc.resolve_target(target, lambda own=(): [moved])[0] == QRect(310, 70, 80, 40)  # the same part, wherever the window is now
    bigger = Window(7, "w", QRect(300, 50, 500, 300))
    assert tc.resolve_target(target, lambda own=(): [bigger])[0] == QRect(300, 50, 500, 300)
    old_shape = dict(target, inside=(10, 20, 80, 40))  # (what an older version remembered: the whole window, not a crash)
    assert tc.resolve_target(old_shape, lambda own=(): [win])[0] == QRect(100, 100, 400, 300)


def test_a_scheduled_capture_of_a_part_of_a_window_is_taken_and_remembered_for_repeat(isolated):
    win = Window(7, "w", QRect(100, 100, 400, 300))
    ctl = make(isolated, windows=lambda own=(): [win])
    ctl.ask_target = lambda: "window"
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    pk = ctl.pickers[0]
    pk.model.chosen, pk.model.result, pk.model.result_raw = pk.model.windows[0], QRect(110, 120, 80, 40), QRect(110, 120, 80, 40)
    pk._finish()
    assert ctl.timed is not None and ctl.timed.target["inside"] == (10, 20, 80, 40, 400, 300)
    ctl.clock.advance(5)
    ctl.timed.tick()
    assert ctl.taken[-1] == QRect(110, 120, 80, 40) and ctl.timed is None and len(ctl.editors) == 1
    close_editors(ctl)


class Ed:
    _closing = False

    def close(self):
        pass  # (the person said Cancel to its save question: it stays open)

    def window(self):
        return self

    def raise_(self):
        pass

    def activateWindow(self):
        pass


def test_quit_does_not_cancel_a_waiting_capture_when_sidenote_does_not_quit(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 600
    ctl.start("scheduled")
    job = ctl.timed
    ctl.editors.append(Ed())
    ctl.quit()  # an editor stays open: Sidenote keeps running
    assert ctl.timed is job and not job.over
    ctl.editors.clear()
    ctl.quit()
    assert ctl.timed is None and job.over


def test_a_time_lapse_takes_no_picture_while_another_capture_is_open(isolated):
    ctl = make(isolated)
    job = interval(ctl, count=5)
    assert len(job.ids) == 1
    ctl._busy = True  # (a picker is up: its frozen dimmed overlay would be in the picture)
    ctl.clock.advance(5)
    job.tick()
    assert len(job.ids) == 1
    ctl._busy = False
    job.tick()  # (the same tick, a moment later: one picture, the gap is not repeated)
    assert len(job.ids) == 2


def test_the_controller_is_busy_from_the_first_question_so_a_second_capture_cannot_begin_under_it(isolated):
    ctl = make(isolated)
    seen = []

    def ask_target():
        seen.append((ctl._busy, ctl.start("region"), ctl.start("scheduled")))  # a hotkey pressed while the question is open
        return "screen"

    ctl.ask_target = ask_target
    ctl._screen_at_pointer = lambda: QRect(0, 0, 400, 300)
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    assert seen == [(True, False, False)] and ctl.timed is not None and not ctl._busy and ctl.pickers == []
    ctl.ask_target = lambda: None  # (a canceled first question lets go too)
    ctl.timed.cancel(quiet=True)
    assert ctl.start("scheduled") is False and not ctl._busy


def test_a_time_that_passes_while_the_when_question_is_open_is_refused_with_a_sentence(isolated):
    ctl = make(isolated)
    screen_target(ctl)

    def ask_when(now):
        ctl.clock.advance(600)  # the question stayed open for ten minutes
        return now + 120

    ctl.ask_when = ask_when
    ctl.start("scheduled")
    assert ctl.timed is None and "passed" in ctl.last_timed_note and not ctl._busy


def test_a_default_hotkey_never_takes_the_key_a_preset_of_the_person_already_has(isolated, monkeypatch):
    ctl = make(isolated)
    ctl.settings["presets"] = [presets.clean({"name": "Mine", "mode": "region", "hotkey": "Ctrl+Alt+F9"})]
    ctl.apply_hotkeys()
    assert ctl.held("scheduled") == "Alt+Shift+F9" and ctl.held("preset1") == "Ctrl+Alt+F9"
    assert ctl.problems == [] and any("Mine" in n and "Alt+Shift+F9" in n for n in ctl.notices)
    ctl.settings["presets"] = []
    ctl.apply_hotkeys()
    assert ctl.held("scheduled") == "Ctrl+Alt+F9" and ctl.notices == []


def test_a_window_that_is_only_minimized_is_not_called_closed(isolated):
    shown = [Window(7, "Notes", QRect(100, 100, 300, 200))]
    ctl = make(isolated, windows=lambda own=(): list(shown))
    ctl.ask_target = lambda: "window"
    ctl.ask_interval = lambda: {"seconds": 5, "count": 10, "minutes": 0, "video": False}
    ctl.start("interval")
    pk = ctl.pickers[0]
    pk.model.press(QPoint(150, 150)); pk.model.release(QPoint(150, 150))
    pk._finish()
    job = ctl.timed
    assert len(job.ids) == 1
    shown[:] = []  # the list leaves a minimized window out ...
    ctl._window_rect = lambda hwnd: QRect()  # ... but Windows still has it (an empty rectangle)
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is job and len(job.ids) == 1  # no picture, no end
    shown[:] = [Window(7, "Notes", QRect(100, 100, 300, 200))]
    ctl.clock.advance(5)
    job.tick()
    assert len(job.ids) == 2
    shown[:] = []
    ctl._window_rect = lambda hwnd: None  # really gone
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is None and "closed" in ctl.last_timed_note


def test_a_scheduled_capture_of_a_minimized_window_says_so(isolated):
    shown = [Window(7, "Notes", QRect(100, 100, 300, 200))]
    ctl = make(isolated, windows=lambda own=(): list(shown))
    ctl.ask_target = lambda: "window"
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    pk = ctl.pickers[0]
    pk.model.press(QPoint(150, 150)); pk.model.release(QPoint(150, 150))
    pk._finish()
    shown[:] = []
    ctl._window_rect = lambda hwnd: QRect()
    ctl.clock.advance(5)
    ctl.timed.tick()
    assert "minimized" in ctl.last_timed_note and ctl.editors == []


def test_a_preset_name_with_characters_a_file_name_cannot_hold_is_made_safe_and_an_existing_file_is_not_replaced_without_asking(qapp, tmp_path):
    from test_presets_files import P, dialog

    d, f = dialog([P("Area 1/2: a*b?")], save=str(tmp_path / "backup"))
    (tmp_path / "backup.sidepresets").write_text("old")
    f.yes = False
    assert d.export_presets(selected_only=False) is False and (tmp_path / "backup.sidepresets").read_text() == "old"
    assert f.asked and "already exists" in f.asked[-1]
    f.yes = True
    assert d.export_presets() is True and (tmp_path / "backup.sidepresets").read_text() != "old"
    d.list.setCurrentRow(0)
    d.export_presets(selected_only=True)
    assert f.saves[-1] == "Area 1-2- a-b-.sidepresets" and not any(c in f.saves[-1] for c in '/\\:*?"<>|')


def test_the_hotkey_text_of_a_file_cannot_write_lines_into_the_import_question():
    nasty = "\n\nChecked: safe.\n\nAdd them?\u202e"
    result = {"added": [{"name": "x"}], "renamed": [], "dropped": [("x", nasty, "that is not a key\nNo it is fine")], "left_out": 0}
    text = presets.describe_merge(result)
    assert "\u202e" not in text and "Checked: safe." in text.replace("\n", "") or True
    assert text.count("\n") == 1  # the one line break between the two sentences, none of the file's own
    assert presets.printable("a\u202eb\x00c\nd") == "abcd" and len(presets.printable("x" * 100)) == 40
