from conftest import as_static
import safetext
"""A capture at a set time. The clock, the screen grab, the windows and the disk are all made up, so nothing sleeps, nothing is photographed and no real
window is touched."""
import datetime as dt

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

import app as appmod
import capturewindow as cw
import hotkeys
import presets
import store
import timedcapture as tc
from capture import Window
from conftest import noise_image

NOW = dt.datetime(2026, 12, 7, 10, 0, 30).timestamp()  # a Monday morning
SCREEN = QRect(0, 0, 800, 600)
SAID = []
QUITS = []


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    SAID.clear()
    for name in ("warning", "information"):
        monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: SAID.append(a[2]), name))
    QUITS.clear()
    monkeypatch.setattr(appmod.QGuiApplication, "quit", staticmethod(lambda: QUITS.append(1)))
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: [(SCREEN, 1.0)])
    made = []
    yield made
    for ctl in made:  # (nothing is left waiting, open or listed for the next test)
        if ctl.timed is not None:
            ctl.timed.cancel(quiet=True)
        if ctl.library is not None:
            ctl.shell.close()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, tc.TimedBar):
            w.close()


class Tray:
    def __init__(self):
        self.tips, self.shown = [], []

    def setToolTip(self, t):
        self.tips.append(t)

    def showMessage(self, title, text, icon=None, ms=0):
        self.shown.append(text)


def make(made, clock=None, windows=None, grab_rect=None, disk=None, desktop=None, **kw):
    clock = clock or Clock()
    taken = []

    def grab(rect):
        taken.append(QRect(rect))
        return noise_image(rect.width(), rect.height(), seed=len(taken))

    protected = []
    ctl = appmod.Controller(grab=lambda: desktop or (noise_image(800, 600, seed=5), SCREEN), windows=windows or (lambda own=(): []), use_tray=False, register_keys=False,
                            grab_rect=grab_rect or grab, protect=lambda h: protected.append(h) or True, clock=clock,
                            disk_free=disk or (lambda path: 10 ** 12), **kw)
    ctl.TIMED_HIDE_MS = 0

    def unexpected(*_a):
        raise AssertionError("a dialog this test did not answer (it would have waited for a person)")

    ctl.ask_target = ctl.ask_when = ctl.ask_interval = unexpected  # (a test that wants a dialog gives its answer)
    ctl.taken, ctl.protected, ctl.clock = taken, protected, clock
    made.append(ctl)
    return ctl


def screen_target(ctl):
    ctl.ask_target = lambda: "screen"
    ctl._screen_at_pointer = lambda: QRect(0, 0, 400, 300)


def close_editors(ctl):
    from PySide6.QtCore import QCoreApplication, QEvent

    for e in list(ctl.editors):
        e._dirty = False
        e.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


# ---- the time, as plain functions ----
def test_a_time_of_day_is_today_when_it_is_ahead_and_tomorrow_when_it_has_passed():
    today = dt.datetime.fromtimestamp(tc.resolve_time_of_day(NOW, 14, 30))
    assert (today.day, today.hour, today.minute, today.second) == (7, 14, 30, 0)
    tomorrow = dt.datetime.fromtimestamp(tc.resolve_time_of_day(NOW, 9, 15))
    assert (tomorrow.day, tomorrow.hour, tomorrow.minute) == (8, 9, 15)
    this_minute = dt.datetime.fromtimestamp(tc.resolve_time_of_day(NOW, 10, 0))  # 10:00 has begun: the next 10:00 is tomorrow
    assert this_minute.day == 8
    nxt = dt.datetime.fromtimestamp(tc.resolve_time_of_day(NOW, 10, 1))
    assert (nxt.day, nxt.hour, nxt.minute) == (7, 10, 1)


def test_a_time_is_refused_when_it_has_passed_or_is_more_than_seven_days_away():
    assert tc.check_when(NOW, NOW + 60) == ""
    assert "passed" in tc.check_when(NOW, NOW) and "passed" in tc.check_when(NOW, NOW - 5)
    assert tc.check_when(NOW, NOW + 7 * 86400) == ""
    assert "7 days" in tc.check_when(NOW, NOW + 7 * 86400 + 1)


def test_the_time_is_written_plainly_and_the_day_only_when_it_is_not_today():
    at = lambda days, h, m: dt.datetime(2026, 12, 7 + days, h, m).timestamp()
    assert tc.when_text(NOW, at(0, 14, 30)) == "14:30"
    assert tc.when_text(NOW, at(1, 9, 5)) == "09:05 tomorrow"
    assert tc.when_text(NOW, at(3, 23, 59)) == "23:59 on Thu 10 Dec"
    assert tc.left_text(3900) == "1 h 5 min" and tc.left_text(125) == "2 min 5 s" and tc.left_text(0.2) == "1 s" and tc.left_text(-4) == "0 s"


# ---- the dialogs ----
def test_the_what_dialog_offers_the_three_ways_and_starts_on_the_area(qapp):
    d = tc.TargetDialog()
    assert d.mode() == "region" and [k for k, _t in d.CHOICES] == ["region", "screen", "window"]
    d.radios["window"].setChecked(True)
    assert d.mode() == "window"


def test_the_when_dialog_takes_a_time_of_day_and_says_tomorrow_when_it_has_passed(qapp):
    d = tc.WhenDialog(NOW)
    ok = d.buttons.button(QDialogButtonBox.Ok)
    assert d.by_clock.isChecked() and ok.isEnabled()
    from PySide6.QtCore import QTime

    d.clock.setTime(QTime(14, 30))
    assert d.when() == dt.datetime(2026, 12, 7, 14, 30).timestamp() and "14:30." in d.note.text() and "tomorrow" not in d.note.text()
    d.clock.setTime(QTime(9, 0))
    assert d.when() == dt.datetime(2026, 12, 8, 9, 0).timestamp() and "tomorrow" in d.note.text() and ok.isEnabled()


def test_the_when_dialog_takes_a_date_and_time_up_to_seven_days_ahead_and_refuses_the_rest(qapp):
    from PySide6.QtCore import QDateTime

    d = tc.WhenDialog(NOW)
    ok = d.buttons.button(QDialogButtonBox.Ok)
    d.by_date.setChecked(True)
    assert not d.clock.isEnabled() and d.stamp.isEnabled()
    d.stamp.setDateTime(QDateTime.fromSecsSinceEpoch(int(dt.datetime(2026, 12, 10, 8, 15, 40).timestamp())))
    assert d.when() == dt.datetime(2026, 12, 10, 8, 15).timestamp() and ok.isEnabled()  # (whole minutes)
    assert d.stamp.maximumDateTime().toSecsSinceEpoch() == int(NOW) + 7 * 86400  # the box itself will not go further
    d.stamp.setDateTime(QDateTime.fromSecsSinceEpoch(int(NOW) + 30 * 86400))
    assert d.when() <= NOW + 7 * 86400 and ok.isEnabled()
    d.stamp.setDateTime(QDateTime.fromSecsSinceEpoch(int(NOW)))  # this minute: it has begun, so it has passed
    assert d.problem() and not ok.isEnabled() and "passed" in d.note.text()


# ---- a capture at a set time ----
def test_a_capture_at_a_set_time_waits_with_a_bar_and_takes_the_picture_at_the_time(isolated):
    ctl = make(isolated)
    ctl.tray = Tray()
    screen_target(ctl)
    asked = []
    ctl.ask_when = lambda now: asked.append(now) or now + 120
    assert ctl.start("scheduled") is True
    job = ctl.timed
    assert isinstance(job, tc.ScheduledJob) and asked == [NOW] and not ctl._busy
    assert job.bar.isVisible() and job.bar.label.text() == "Capturing at 10:02" and "2 min" in job.bar.detail.text()
    assert job.bar.button.text() == "Cancel" and ctl.tray.tips[-1] == "Sidenote: capturing at 10:02" and ctl.protected == [int(job.bar.winId())]
    ctl.clock.advance(100)
    job.tick()
    assert ctl.taken == [] and "20 s" in job.bar.detail.text() and ctl.timed is job
    ctl.clock.advance(20)
    job.tick()
    assert ctl.taken == [QRect(0, 0, 400, 300)] and ctl.timed is None and ctl.tray.tips[-1] == "Sidenote"
    assert len(ctl.editors) == 1 and ctl.editors[0].canvas.doc.base.size() == QRect(0, 0, 400, 300).size()  # (the normal path: the editor, and the library)
    assert store.load(ctl.editors[0].canvas.doc.id) is not None
    assert ctl.last_capture["mode"] == "screen" and ctl.last_capture["rect"] == QRect(0, 0, 400, 300)  # (the Repeat key takes it again)
    close_editors(ctl)


def test_the_bar_of_a_waiting_capture_is_closed_before_the_picture_is_taken(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    job = ctl.timed
    seen = []
    real = ctl._grab_rect
    ctl._grab_rect = lambda r: seen.append(job.bar) or real(r)
    ctl.clock.advance(5)
    job.tick()
    assert seen == [None] and len(ctl.taken) == 1  # (the bar is gone when the picture is taken)
    close_editors(ctl)


def test_a_late_wake_takes_nothing_when_it_is_more_than_a_minute_late_and_says_so_plainly(isolated):
    ctl = make(isolated)
    ctl.tray = Tray()
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 600
    ctl.start("scheduled")
    job = ctl.timed
    ctl.clock.advance(600 + 61)  # the computer slept
    job.tick()
    assert ctl.taken == [] and ctl.timed is None and ctl.editors == []
    assert ctl.last_timed_note == "The computer was asleep or busy at 10:10, so that capture was not taken." and ctl.tray.shown == [ctl.last_timed_note]
    assert SAID == [] and job.bar is None


def test_a_capture_less_than_a_minute_late_is_still_taken(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 600
    ctl.start("scheduled")
    ctl.clock.advance(600 + 60)  # exactly a minute: the rule is "more than"
    ctl.timed.tick()
    assert len(ctl.taken) == 1
    close_editors(ctl)


def test_cancel_on_the_bar_cancels_and_nothing_is_taken_later(isolated):
    ctl = make(isolated)
    ctl.tray = Tray()
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    job = ctl.timed
    job.bar.button.click()
    assert ctl.timed is None and job.bar is None and ctl.last_timed_note == "The timed capture was canceled." and ctl.tray.tips[-1] == "Sidenote"
    ctl.clock.advance(120)
    job.tick()
    assert ctl.taken == [] and ctl.editors == []
    assert not job.timer.isActive()


def test_quitting_while_it_waits_cancels_without_a_question(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 3600
    ctl.start("scheduled")
    ctl.quit()
    assert QUITS == [1] and ctl.timed is None and ctl.last_timed_note == "" and SAID == []


def test_only_one_timed_capture_at_a_time(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 3600
    ctl.start("scheduled")
    first = ctl.timed
    asked = []
    ctl.ask_target = lambda: asked.append(1) or "screen"
    assert ctl.start("scheduled") is False
    assert SAID == ["A timed capture is already waiting."] and asked == [] and ctl.timed is first


def test_a_waiting_capture_does_not_block_an_ordinary_capture_and_waits_while_one_is_running(isolated, monkeypatch):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 30
    ctl.start("scheduled")
    job = ctl.timed
    assert not ctl._busy
    ctl.clock.advance(30)
    ctl._busy = True  # an ordinary capture is being picked right now
    job.tick()
    assert ctl.taken == [] and ctl.timed is job
    ctl._busy = False
    with monkeypatch.context() as m:
        m.setattr(tc.QApplication, "activeModalWidget", staticmethod(lambda: object()))  # a dialog is open (Settings, say): the picture would be of it
        job.tick()
        assert ctl.taken == []
    job.tick()
    assert len(ctl.taken) == 1
    close_editors(ctl)


def test_an_area_is_chosen_with_the_picker_first_and_then_the_time_is_asked(isolated):
    ctl = make(isolated)
    ctl.ask_target = lambda: "region"
    asked = []
    ctl.ask_when = lambda now: asked.append(1) or now + 60
    assert ctl.start("scheduled") is True
    assert len(ctl.pickers) == 1 and ctl._busy and asked == [] and ctl.timed is None
    pk = ctl.pickers[0]
    pk.model.press(QPoint(100, 50)); pk.model.release(QPoint(299, 149))
    pk.key(Qt.Key_Return)  # (an area waits for Enter now: adjusting is the default)
    assert asked == [1] and not ctl._busy and ctl.pickers == [] and ctl.editors == []
    job = ctl.timed
    assert job.target["mode"] == "region" and job.target["rect"] == QRect(100, 50, 200, 100)
    ctl.clock.advance(60)
    job.tick()
    assert ctl.taken == [QRect(100, 50, 200, 100)] and ctl.editors[0].canvas.doc.base.size() == QRect(0, 0, 200, 100).size()
    close_editors(ctl)


def test_an_area_on_a_screen_that_does_not_begin_at_the_corner_is_kept_where_it_is_on_the_desktop(isolated, monkeypatch):
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: [(QRect(1000, 200, 800, 600), 1.0)])
    ctl = make(isolated, desktop=(noise_image(800, 600, seed=5), QRect(1000, 200, 800, 600)))  # (a second screen to the right and lower)
    ctl.ask_target = lambda: "region"
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    pk = ctl.pickers[0]
    pk.model.press(QPoint(100, 50)); pk.model.release(QPoint(299, 149))
    pk.key(Qt.Key_Return)  # (an area waits for Enter now: adjusting is the default)
    assert ctl.timed.target["rect"] == QRect(1100, 250, 200, 100)
    ctl.clock.advance(60)
    ctl.timed.tick()
    assert ctl.taken == [QRect(1100, 250, 200, 100)] and ctl.last_capture["rect"] == QRect(1100, 250, 200, 100)
    close_editors(ctl)


def test_canceling_the_picker_or_either_dialog_sets_nothing(isolated):
    ctl = make(isolated)
    ctl.ask_target = lambda: None
    assert ctl.start("scheduled") is False and ctl.timed is None and not ctl._busy
    ctl.ask_target = lambda: "region"
    ctl.start("scheduled")
    ctl.pickers[0].model.cancel(); ctl.pickers[0]._finish()
    assert ctl.timed is None and not ctl._busy and ctl.pickers == []
    screen_target(ctl)
    ctl.ask_when = lambda now: None
    ctl.start("scheduled")
    assert ctl.timed is None and not ctl._busy
    ctl.ask_when = lambda now: now - 5  # (a time that has passed is not set, whatever asked)
    ctl.start("scheduled")
    assert ctl.timed is None
    ctl.ask_target = lambda: "bogus"
    assert ctl.start("scheduled") is False and ctl.timed is None


def test_a_window_is_found_by_its_handle_where_it_is_when_the_time_comes(isolated, monkeypatch):
    shown = [Window(7, "Notes", QRect(100, 100, 300, 200))]
    ctl = make(isolated, windows=lambda own=(): list(shown))
    monkeypatch.setattr(ctl, "_app_name", lambda hwnd: "notes.exe")
    ctl.ask_target = lambda: "window"
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    pk = ctl.pickers[0]
    pk.model.press(QPoint(150, 150)); pk.model.release(QPoint(150, 150))
    pk._finish()
    job = ctl.timed
    assert job.target["mode"] == "window" and job.target["hwnd"] == 7
    shown[:] = [Window(7, "Notes", QRect(300, 250, 300, 200))]  # moved meanwhile
    ctl.clock.advance(60)
    job.tick()
    assert ctl.taken == [QRect(300, 250, 300, 200)] and ctl.editors[0].canvas.doc.source_app == "notes.exe"
    assert ctl.last_capture["hwnd"] == 7
    close_editors(ctl)


def test_a_window_that_is_gone_is_not_replaced_by_whatever_is_on_its_spot(isolated):
    shown = [Window(7, "Notes", QRect(100, 100, 300, 200))]
    ctl = make(isolated, windows=lambda own=(): list(shown))
    ctl.tray = Tray()
    ctl.ask_target = lambda: "window"
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    pk = ctl.pickers[0]
    pk.model.press(QPoint(150, 150)); pk.model.release(QPoint(150, 150))
    pk._finish()
    shown[:] = [Window(9, "Bank", QRect(100, 100, 300, 200))]  # somebody else's window now covers the spot
    ctl.clock.advance(60)
    ctl.timed.tick()
    assert ctl.taken == [] and ctl.editors == [] and ctl.timed is None and "not open any more" in ctl.last_timed_note and ctl.tray.shown == [ctl.last_timed_note]


def test_a_failed_grab_is_said_and_leaves_nothing_stuck(isolated):
    def broken(rect):
        raise OSError("no screen")

    ctl = make(isolated, grab_rect=broken)
    ctl.tray = Tray()
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    ctl.clock.advance(5)
    ctl.timed.tick()
    assert ctl.timed is None and not ctl._busy and "no screen" in ctl.last_timed_note and ctl.editors == []
    assert ctl.tray.shown == [ctl.last_timed_note]
    null = make(isolated, grab_rect=lambda r: QImage())
    screen_target(null)
    null.ask_when = lambda now: now + 5
    null.start("scheduled")
    null.clock.advance(5)
    null.timed.tick()
    assert null.timed is None and null.last_timed_note == "The screen could not be captured."


def test_the_windows_that_went_away_for_the_picture_come_back_when_it_could_not_be_taken(isolated):
    from PySide6.QtWidgets import QWidget

    ctl = make(isolated, grab_rect=lambda r: QImage())
    win = QWidget()
    win.show()
    ctl.capture_window = win
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    ctl.clock.advance(5)
    ctl.timed.tick()
    assert win.isVisible() and not win.isMinimized()
    win.close()
    ctl.capture_window = None


def test_the_windows_go_away_while_an_area_is_picked_and_come_back_whether_or_not_one_was_chosen(isolated):
    from PySide6.QtWidgets import QWidget

    ctl = make(isolated)
    win = QWidget()
    win.show()
    ctl.capture_window = win
    ctl.ask_target = lambda: "region"
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    assert win.isMinimized() or not win.isVisible()
    pk = ctl.pickers[0]
    pk.model.press(QPoint(10, 10)); pk.model.release(QPoint(60, 60))
    pk.key(Qt.Key_Return)  # (an area waits for Enter now: adjusting is the default)
    assert win.isVisible() and not win.isMinimized() and ctl.timed is not None
    ctl.timed.cancel(quiet=True)
    ctl.start("scheduled")
    ctl.pickers[0].model.cancel(); ctl.pickers[0]._finish()
    assert win.isVisible() and not win.isMinimized() and ctl.timed is None
    win.close()
    ctl.capture_window = None


def test_a_scheduled_capture_takes_the_effects_and_the_destination_of_a_preset_it_was_started_with(isolated, tmp_path):
    (tmp_path / "pics").mkdir()
    ctl = make(isolated)
    ctl.settings["save_folder"] = str(tmp_path / "pics")
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    preset = presets.clean({"name": "x", "mode": "screen", "effects": ["grayscale"], "output": "file"})
    ctl.start("scheduled", preset)
    ctl.clock.advance(5)
    ctl.timed.tick()
    assert ctl.editors == [] and len(list((tmp_path / "pics").iterdir())) == 1 and ctl._preset is None
    kept = store.load(store.entries()[0]["id"])
    c = kept.base.pixelColor(50, 50)
    assert c.red() == c.green() == c.blue()


def test_the_tray_tip_of_a_waiting_capture_survives_the_tray_being_made_again(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 3600
    ctl.start("scheduled")
    ctl._make_tray()  # (Settings makes it again after any change)
    try:
        assert ctl.tray.toolTip() == "Sidenote: capturing at 11:00"
        ctl.timed.cancel(quiet=True)
        ctl._make_tray()
        assert ctl.tray.toolTip() == "Sidenote"
    finally:
        ctl.tray.hide()
        ctl.tray.deleteLater()
        ctl.tray = None


def test_the_bar_says_when_windows_cannot_keep_it_out_of_the_pictures(isolated):
    ctl = make(isolated)
    ctl._protect = lambda h: False
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 60
    ctl.start("scheduled")
    assert "may show in the pictures" in ctl.timed.bar.label.text()


# ---- the ways, the hotkeys, the presets ----
def test_the_way_is_in_the_tables_with_its_hotkey_and_fallback(isolated):
    assert "scheduled" in dict(appmod.ACTIONS) and "scheduled" in store.IMAGE_LAUNCH and "scheduled" in store.ALL_MEMORY
    assert store.DEFAULT_SETTINGS["hotkeys"]["scheduled"] == "Ctrl+Alt+F9" and store.FALLBACK_HOTKEYS["scheduled"] == "Alt+Shift+F9"
    every = list(store.DEFAULT_SETTINGS["hotkeys"].values()) + list(store.FALLBACK_HOTKEYS.values())
    assert len({hotkeys.parse(s) for s in every}) == len(every)  # (no combination is the default or fallback of two actions)
    assert cw.WAY_LABELS["scheduled"] == "At a set time…"


def test_the_hotkey_starts_the_way_and_a_taken_default_uses_its_fallback(isolated, monkeypatch):
    ctl = make(isolated)
    started = []
    ctl.start = lambda mode, preset=None, from_key=False: started.append(mode) or True
    ctl._hotkey("scheduled")
    assert started == ["scheduled"]
    real = hotkeys.check
    monkeypatch.setattr(hotkeys, "check", lambda spec, own=None: (False, "Another program already uses it.") if hotkeys.same(spec, "Ctrl+Alt+F9") else real(spec, own))
    ctl.apply_hotkeys()
    assert ctl.held("scheduled") == "Alt+Shift+F9"
    assert any("Alt+Shift+F9" in n and "Capture at a set time" in n for n in ctl.notices)


def test_the_way_cannot_be_a_preset(isolated, monkeypatch):
    assert "scheduled" not in dict(presets.MODES)
    assert presets.clean({"mode": "scheduled"})["mode"] == "region"
    ctl = make(isolated)
    win = cw.CaptureWindow(ctl)
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    for mode in ("scheduled",):
        win.selection.setCurrentIndex(win.selection.findData(mode))
        win.save_as_preset()
    assert ctl.settings.get("presets", []) == [] and len(told) == 1
    win.close()


def test_the_capture_window_offers_the_way_and_starts_it_without_a_wait(isolated, monkeypatch):
    ctl = make(isolated)
    starts = []
    monkeypatch.setattr(ctl, "start", lambda mode, preset=None, from_key=False: starts.append((mode, preset)) or True)
    win = cw.CaptureWindow(ctl)
    win.show()
    win.selection.setCurrentIndex(win.selection.findData("scheduled"))
    assert win.wait.text() == "Not used" and not win.wait.isEnabled()
    assert win.action.button.text() == "CAPTURE" and win.action.button.isEnabled()
    win.capture()
    assert starts == [("scheduled", None)]
    assert win.toggles["editor"].isEnabled() and win.effects.isEnabled()
    win.close()


def test_the_wait_before_capturing_is_still_used_by_the_other_ways(isolated):
    ctl = make(isolated)
    win = cw.CaptureWindow(ctl)
    win.selection.setCurrentIndex(win.selection.findData("screen"))
    assert win.wait.isEnabled() and win.wait.text().startswith("Off")
    win.close()


def test_the_one_picture_is_taken_once_even_if_the_timer_ticks_while_the_windows_go(isolated):
    from PySide6.QtTest import QTest

    ctl = make(isolated)
    ctl.TIMED_HIDE_MS = 40
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    job = ctl.timed
    ctl.clock.advance(5)
    job.tick()
    job.tick()
    assert ctl.taken == [] and ctl.timed is job and job.bar is None
    QTest.qWait(150)
    assert len(ctl.taken) == 1 and ctl.timed is None
    close_editors(ctl)


def test_quitting_in_the_moment_the_windows_go_takes_no_picture(isolated):
    from PySide6.QtTest import QTest

    ctl = make(isolated)
    ctl.TIMED_HIDE_MS = 40
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 5
    ctl.start("scheduled")
    ctl.clock.advance(5)
    ctl.timed.tick()
    ctl.quit()
    QTest.qWait(150)
    assert ctl.taken == [] and ctl.editors == [] and ctl.timed is None


def test_the_screen_of_a_whole_screen_choice_is_the_one_the_pointer_is_on(isolated, monkeypatch):
    two = [(QRect(0, 0, 800, 600), 1.0), (QRect(800, 0, 1000, 500), 1.5)]
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: two)
    ctl = make(isolated)
    monkeypatch.setattr(appmod.QCursor, "pos", staticmethod(lambda: QPoint(900, 100)))
    assert ctl._screen_at_pointer() == QRect(800, 0, 1500, 750)
    monkeypatch.setattr(appmod.QCursor, "pos", staticmethod(lambda: QPoint(5000, 5000)))
    assert ctl._screen_at_pointer() == QRect(0, 0, 800, 600)

