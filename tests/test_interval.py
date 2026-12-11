from conftest import as_static
import safetext
"""A picture every few seconds: each one a capture of its own in the library, tagged, with no editor. The clock, the grab, the windows and the disk are made
up (the helpers are test_timed.py's), so nothing sleeps and nothing real is photographed."""
import gc
import weakref

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialogButtonBox, QMessageBox

import app as appmod
import capturewindow as cw
import hotkeys
import presets
import store
import timedcapture as tc
from capture import Window
from conftest import noise_image
from test_timed import SAID, Tray, close_editors, isolated, make, screen_target  # noqa: F401  (isolated is the autouse fixture)


def test_the_pictures_a_time_lapse_by_minutes_takes_are_counted_with_the_first_one():
    assert tc.pictures_planned(20, 1) == 4 and tc.pictures_planned(60, 1) == 2 and tc.pictures_planned(1, 480) == 28801


def test_the_interval_dialog_has_its_limits_and_refuses_what_would_be_too_many_pictures(qapp):
    d = tc.IntervalDialog()
    ok = d.buttons.button(QDialogButtonBox.Ok)
    assert (d.seconds.minimum(), d.seconds.maximum()) == (1, 3600) and (d.count.minimum(), d.count.maximum()) == (1, 500)
    assert (d.minutes.minimum(), d.minutes.maximum()) == (1, 480) and not d.video.isChecked()
    d.seconds.setValue(5000)
    assert d.seconds.value() == 3600
    d.seconds.setValue(10)
    d.count.setValue(40)
    assert d.values() == {"seconds": 10, "count": 40, "minutes": 0, "video": False} and ok.isEnabled()
    d.by_minutes.setChecked(True)
    d.minutes.setValue(2)
    d.video.setChecked(True)
    assert d.values() == {"seconds": 10, "count": 0, "minutes": 2, "video": True} and "13" in d.note.text()
    d.seconds.setValue(1)
    d.minutes.setValue(10)  # 601 pictures
    assert not ok.isEnabled() and "500" in d.note.text() and d.problem()
    d.minutes.setValue(9)  # 541
    assert not ok.isEnabled()
    d.minutes.setValue(8)  # 481
    assert ok.isEnabled()


# ---- a picture every few seconds ----
def interval(ctl, seconds=5, count=3, minutes=0, video=False):
    screen_target(ctl)
    ctl.ask_interval = lambda: {"seconds": seconds, "count": count, "minutes": minutes, "video": video}
    assert ctl.start("interval") is True
    return ctl.timed


def test_a_time_lapse_keeps_each_picture_as_a_capture_of_its_own_with_the_tag_and_opens_no_editor(isolated):
    ctl = make(isolated)
    ctl.tray = Tray()
    job = interval(ctl)
    assert isinstance(job, tc.IntervalJob) and job.bar.button.text() == "Stop" and ctl.protected == [int(job.bar.winId())]
    assert len(job.ids) == 1 and ctl.editors == []  # (the first at once)
    assert job.bar.label.text() == "Time-lapse: 1 of 3 pictures" and ctl.tray.tips[-1] == "Sidenote: time-lapse, 1 picture(s)"
    job.tick()
    assert len(job.ids) == 1  # (not due yet)
    ctl.clock.advance(5)
    job.tick()
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is None and ctl.editors == [] and len(ctl.taken) == 3
    entries = sorted(store.entries(), key=lambda e: e["created"])
    assert len(entries) == 3 and all(e["tags"] == ["time-lapse"] for e in entries) and {e["id"] for e in entries} == set(job.ids)
    assert sorted(e["title"] for e in entries) == ["Time-lapse 1", "Time-lapse 2", "Time-lapse 3"]
    assert store.load(job.ids[0]).base.size() == QRect(0, 0, 400, 300).size()
    assert ctl.last_timed_note == "The time-lapse is finished. 3 picture(s) taken and kept." and ctl.tray.shown == [ctl.last_timed_note]
    assert ctl.library.isVisible() and ctl.library.facet == ("tag", "time-lapse") and ctl.library.list.count() == 3
    assert ctl.library.selected_ids() == [job.ids[-1]]  # (the newest)


def test_a_time_lapse_by_minutes_stops_when_the_time_is_up(isolated):
    ctl = make(isolated)
    job = interval(ctl, seconds=20, count=0, minutes=1)
    for _ in range(2):
        ctl.clock.advance(20)
        job.tick()
    assert len(job.ids) == 3 and ctl.timed is job and "Time left" in job.bar.detail.text()
    ctl.clock.advance(20)  # a minute since it began
    job.tick()
    assert ctl.timed is None and len(job.ids) == 3 and ctl.last_timed_note == "The time-lapse is finished. 3 picture(s) taken and kept."


def test_the_stop_button_stops_and_keeps_what_was_taken(isolated):
    ctl = make(isolated)
    job = interval(ctl, count=10)
    ctl.clock.advance(5)
    job.tick()
    job.bar.button.click()
    assert ctl.timed is None and len(store.entries()) == 2 and ctl.last_timed_note == "The time-lapse was stopped. 2 picture(s) taken and kept."
    ctl.clock.advance(50)
    job.tick()
    assert len(store.entries()) == 2


def test_quitting_a_time_lapse_keeps_its_pictures_without_a_word(isolated):
    ctl = make(isolated)
    job = interval(ctl, count=10)
    ctl.clock.advance(5)
    job.tick()
    ctl.quit()
    assert ctl.timed is None and len(store.entries()) == 2 and ctl.last_timed_note == "" and SAID == [] and ctl.library is None


def test_a_time_lapse_stops_by_itself_when_a_capture_fails_and_keeps_what_it_has(isolated):
    calls = []

    def flaky(rect):
        calls.append(1)
        if len(calls) == 3:
            raise OSError("the screen went away")
        return noise_image(40, 30, seed=len(calls))

    ctl = make(isolated, grab_rect=flaky)
    job = interval(ctl, count=10)
    for _ in range(2):
        ctl.clock.advance(5)
        job.tick()
    assert ctl.timed is None and len(store.entries()) == 2 and not ctl._busy
    assert ctl.last_timed_note == "The time-lapse stopped because the screen could not be captured: the screen went away 2 picture(s) taken and kept."


def test_a_blank_picture_stops_it_too_and_nothing_taken_says_so(isolated):
    ctl = make(isolated, grab_rect=lambda r: QImage())
    interval(ctl, count=10)
    assert ctl.timed is None and store.entries() == [] and ctl.last_timed_note == "The time-lapse stopped because the screen could not be captured. No picture was taken."
    assert ctl.library is None


def test_a_picture_that_cannot_be_kept_stops_it(isolated, monkeypatch):
    ctl = make(isolated)
    job = interval(ctl, count=10)
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disk error")))
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is None and len(job.ids) == 1 and "could not be kept: disk error" in ctl.last_timed_note


def test_a_time_lapse_of_a_window_stops_with_a_note_when_the_window_closes(isolated):
    shown = [Window(7, "Notes", QRect(100, 100, 300, 200))]
    ctl = make(isolated, windows=lambda own=(): list(shown))
    ctl.ask_target = lambda: "window"
    ctl.ask_interval = lambda: {"seconds": 5, "count": 10, "minutes": 0, "video": False}
    ctl.start("interval")
    pk = ctl.pickers[0]
    pk.model.press(QPoint(150, 150)); pk.model.release(QPoint(150, 150))
    pk._finish()
    job = ctl.timed
    assert len(job.ids) == 1 and ctl.taken[-1] == QRect(100, 100, 300, 200)
    shown[:] = [Window(7, "Notes", QRect(120, 120, 300, 200))]  # moved: the picture follows it
    ctl.clock.advance(5)
    job.tick()
    assert ctl.taken[-1] == QRect(120, 120, 300, 200) and len(job.ids) == 2
    shown[:] = []
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is None and len(store.entries()) == 2
    assert ctl.last_timed_note == "The time-lapse stopped because the window was closed. 2 picture(s) taken and kept."


def test_a_time_lapse_is_refused_on_a_nearly_full_drive_and_says_so_before_asking_anything(isolated):
    free = [299 * 1024 * 1024]
    ctl = make(isolated, disk=lambda path: free[0])
    asked = []
    ctl.ask_target = lambda: asked.append(1) or "screen"
    assert ctl.start("interval") is False
    assert asked == [] and ctl.timed is None and len(SAID) == 1 and "300 MB" in SAID[0]
    free[0] = 300 * 1024 * 1024  # (exactly enough)
    interval(ctl)
    assert ctl.timed is not None


def test_a_time_lapse_stops_when_the_drive_fills_up_while_it_runs(isolated):
    free = [10 ** 12]
    ctl = make(isolated, disk=lambda path: free[0])
    job = interval(ctl, count=10)
    free[0] = 150 * 1024 * 1024  # (below the start rule, above the stopping rule: it goes on)
    ctl.clock.advance(5)
    job.tick()
    assert len(job.ids) == 2
    free[0] = 99 * 1024 * 1024
    ctl.clock.advance(5)
    job.tick()
    assert ctl.timed is None and len(store.entries()) == 2 and "the drive is almost full. 2 picture(s) taken and kept." in ctl.last_timed_note


def test_no_picture_is_kept_in_memory_between_pictures(isolated):
    ctl = make(isolated)
    docs = []
    real = ctl.new_timed_document

    def watching(*a, **k):
        doc, err = real(*a, **k)
        docs.append(weakref.ref(doc))
        return doc, err

    ctl.new_timed_document = watching
    job = interval(ctl, count=4)
    for _ in range(3):
        ctl.clock.advance(5)
        job.tick()
    gc.collect()
    assert len(docs) == 4 and all(d() is None for d in docs)


def test_a_time_lapse_that_fell_behind_goes_on_one_gap_later_not_in_a_burst(isolated):
    ctl = make(isolated)
    job = interval(ctl, seconds=10, count=50)
    ctl.clock.advance(3600)  # asleep for an hour
    job.tick()
    job.tick()
    job.tick()
    assert len(job.ids) == 2
    ctl.clock.advance(10)
    job.tick()
    assert len(job.ids) == 3


def test_the_video_is_made_only_when_it_was_asked_for_and_from_the_pictures_taken(isolated, monkeypatch):
    made = []
    for want in (False, True):
        ctl = make(isolated)
        ctl.make_video = lambda ids, *a, **k: made.append((list(ids), a, k)) or ""
        job = interval(ctl, count=2, video=want)
        ctl.clock.advance(5)
        job.tick()
        ctl.shell.close()
    assert len(made) == 1 and len(made[0][0]) == 2 and made[0][1][0] == 0.5


def test_a_video_has_at_most_as_many_pictures_as_the_video_code_takes(isolated, monkeypatch):
    import export

    monkeypatch.setattr(export, "MAX_VIDEO_PICTURES", 2)
    made = []
    ctl = make(isolated)
    ctl.tray = Tray()
    ctl.make_video = lambda ids, *a, **k: made.append(list(ids)) or ""
    job = interval(ctl, count=3, video=True)
    for _ in range(2):
        ctl.clock.advance(5)
        job.tick()
    assert made == [job.ids[:2]] and any("at most 2 pictures" in t for t in ctl.tray.shown)


def test_the_effects_of_a_preset_are_put_on_every_picture(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_interval = lambda: {"seconds": 5, "count": 1, "minutes": 0, "video": False}
    ctl.start("interval", presets.clean({"mode": "screen", "effects": ["grayscale"]}))
    c = store.load(store.entries()[0]["id"]).base.pixelColor(10, 10)
    assert c.red() == c.green() == c.blue()


def test_the_capture_windows_and_the_library_go_away_for_a_time_lapse_and_come_back(isolated):
    from PySide6.QtWidgets import QWidget

    ctl = make(isolated)
    win = QWidget()
    win.show()
    ctl.capture_window = win
    job = interval(ctl, count=2)
    assert win.isMinimized() or not win.isVisible()
    ctl.clock.advance(5)
    job.tick()
    assert win.isVisible() and not win.isMinimized()
    win.close()
    ctl.capture_window = None


def test_a_canceled_time_lapse_before_its_first_picture_leaves_nothing(isolated):
    ctl = make(isolated)
    ctl.TIMED_HIDE_MS = 60000  # (the windows are still going when it is stopped)
    screen_target(ctl)
    ctl.ask_interval = lambda: {"seconds": 5, "count": 3, "minutes": 0, "video": False}
    ctl.start("interval")
    job = ctl.timed
    ctl.quit()
    job._begin()
    assert ctl.timed is None and store.entries() == [] and ctl.taken == []


def test_a_time_lapse_by_minutes_never_takes_more_than_the_picture_limit(isolated, monkeypatch):
    monkeypatch.setattr(tc, "MAX_PICTURES", 3)
    ctl = make(isolated)
    job = interval(ctl, seconds=1, count=0, minutes=10)
    for _ in range(5):
        ctl.clock.advance(1)
        job.tick()
    assert ctl.timed is None and len(store.entries()) == 3 and "3 picture(s) taken and kept" in ctl.last_timed_note


def test_the_job_itself_refuses_a_nearly_full_drive(isolated):
    ctl = make(isolated, disk=lambda path: 1)
    job = tc.IntervalJob(ctl, {"mode": "screen", "rect": QRect(0, 0, 40, 30), "hwnd": 0}, 5, 3)
    assert job.start() is False and ctl.timed is None and ctl.taken == [] and len(SAID) == 1 and "300 MB" in SAID[0]


def test_the_pictures_keep_their_rhythm_when_one_tick_is_a_little_late(isolated):
    ctl = make(isolated)
    job = interval(ctl, seconds=10, count=10)
    ctl.clock.advance(12)  # two seconds late
    job.tick()
    assert len(job.ids) == 2
    ctl.clock.advance(8)  # twenty seconds after the first: the third is due on the rhythm, not twelve plus ten
    job.tick()
    assert len(job.ids) == 3


def test_the_job_holds_its_limits_whatever_it_is_given(isolated):
    ctl = make(isolated)
    where = {"mode": "screen", "rect": QRect(0, 0, 40, 30), "hwnd": 0}
    a = tc.IntervalJob(ctl, where, 0, 9999, 0)
    b = tc.IntervalJob(ctl, where, 99999, 0, 99999)
    c = tc.IntervalJob(ctl, where, -5, -3, -7)
    assert (a.seconds, a.count, a.minutes) == (1, 500, 0) and (b.seconds, b.count, b.minutes) == (3600, 0, 480) and (c.seconds, c.count, c.minutes) == (1, 1, 0)


def test_the_picture_that_was_grabbed_is_let_go_as_soon_as_it_is_kept(isolated):
    seen = []

    def grab(rect):
        img = noise_image(40, 30, seed=len(seen) + 1)
        seen.append(weakref.ref(img))
        return img

    ctl = make(isolated, grab_rect=grab)
    job = interval(ctl, count=3)
    for _ in range(2):
        ctl.clock.advance(5)
        job.tick()
    gc.collect()
    assert len(seen) == 3 and all(r() is None for r in seen)


def test_a_timed_capture_waiting_or_a_time_lapse_running_refuses_the_other_kind(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_when = lambda now: now + 3600
    ctl.start("scheduled")
    first = ctl.timed
    asked = []
    ctl.ask_target = lambda: asked.append(1) or "screen"
    assert ctl.start("interval") is False
    assert SAID == ["A timed capture is already waiting."] and asked == [] and ctl.timed is first
    first.cancel(quiet=True)
    SAID.clear()
    interval(ctl, count=5)
    running = ctl.timed
    assert ctl.start("scheduled") is False and ctl.start("interval") is False
    assert SAID == ["A timed capture is already waiting."] * 2 and ctl.timed is running


def test_canceling_the_interval_dialog_or_the_picker_sets_nothing(isolated):
    ctl = make(isolated)
    screen_target(ctl)
    ctl.ask_interval = lambda: None
    ctl.start("interval")
    assert ctl.timed is None and not ctl._busy and store.entries() == []
    ctl.ask_target = lambda: "region"
    ctl.start("interval")
    ctl.pickers[0].model.cancel(); ctl.pickers[0]._finish()
    assert ctl.timed is None and not ctl._busy and ctl.pickers == []


def test_a_time_lapse_of_an_area_asks_the_picker_first_then_how_often(isolated):
    ctl = make(isolated)
    ctl.ask_target = lambda: "region"
    asked = []
    ctl.ask_interval = lambda: asked.append(1) or {"seconds": 5, "count": 2, "minutes": 0, "video": False}
    ctl.start("interval")
    assert asked == [] and len(ctl.pickers) == 1
    pk = ctl.pickers[0]
    pk.model.press(QPoint(10, 20)); pk.model.release(QPoint(109, 79))
    pk.key(Qt.Key_Return)  # (an area waits for Enter now: adjusting is the default)
    assert asked == [1] and ctl.taken == [QRect(10, 20, 100, 60)] and ctl.timed.target["rect"] == QRect(10, 20, 100, 60)


def test_the_way_is_in_the_tables_with_its_hotkey_and_fallback(isolated):
    assert "interval" in dict(appmod.ACTIONS) and "interval" in store.IMAGE_LAUNCH and "interval" in store.ALL_MEMORY
    assert store.DEFAULT_SETTINGS["hotkeys"]["interval"] == "Ctrl+Alt+F8" and store.FALLBACK_HOTKEYS["interval"] == "Alt+Shift+F8"
    every = list(store.DEFAULT_SETTINGS["hotkeys"].values()) + list(store.FALLBACK_HOTKEYS.values())
    assert len({hotkeys.parse(s) for s in every}) == len(every)
    assert cw.WAY_LABELS["interval"] == "Every few seconds…"


def test_the_hotkey_starts_the_way_and_a_taken_default_uses_its_fallback(isolated, monkeypatch):
    ctl = make(isolated)
    started = []
    ctl.start = lambda mode, preset=None, from_key=False: started.append(mode) or True
    ctl._hotkey("interval")
    assert started == ["interval"]
    real = hotkeys.check
    monkeypatch.setattr(hotkeys, "check", lambda spec, own=None: (False, "Another program already uses it.") if hotkeys.same(spec, "Ctrl+Alt+F8") else real(spec, own))
    ctl.apply_hotkeys()
    assert ctl.held("interval") == "Alt+Shift+F8" and ctl.held("scheduled") == "Ctrl+Alt+F9"
    assert any("Alt+Shift+F8" in n and "Capture every few seconds" in n for n in ctl.notices)


def test_the_way_cannot_be_a_preset(isolated, monkeypatch):
    assert "interval" not in dict(presets.MODES) and presets.clean({"mode": "interval"})["mode"] == "region"
    ctl = make(isolated)
    win = cw.CaptureWindow(ctl)
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    win.selection.setCurrentIndex(win.selection.findData("interval"))
    win.save_as_preset()
    assert ctl.settings.get("presets", []) == [] and len(told) == 1
    win.close()


def test_the_capture_window_offers_the_way_and_starts_it_without_a_wait(isolated, monkeypatch):
    ctl = make(isolated)
    starts = []
    monkeypatch.setattr(ctl, "start", lambda mode, preset=None, from_key=False: starts.append((mode, preset)) or True)
    win = cw.CaptureWindow(ctl)
    win.show()
    win.selection.setCurrentIndex(win.selection.findData("interval"))
    assert win.wait.text() == "Not used" and not win.wait.isEnabled()
    assert win.action.button.text() == "CAPTURE" and win.action.button.isEnabled()
    win.capture()
    assert starts == [("interval", None)]
    assert not win.toggles["editor"].isEnabled() and win.effects.isEnabled()  # (no editor opens; effects apply)
    win.close()
