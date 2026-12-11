from conftest import as_static
import safetext
"""Record a window: the hotkey and the ways lists, picking a window, the options, the recording that follows the window, the refusals in plain
sentences, and the end when the window goes. The screens, windows, sound inputs and the window's place are made up; the real encoder writes real
files into the test's own folder. No real screen or window is touched."""
import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QMessageBox

import app as appmod
import capture
import capturewindow
import hotkeys
import recorddialogs
import recorder
import store
from capture import Window
from conftest import noise_image
from test_record_follow import Where
from test_recorder import FakeSource
from test_recording_app import Shield
from test_steps import settle

WIN = Window(7, "Notes", QRect(100, 100, 300, 200))


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    FakeSource.opened, FakeSource.closed = [], []
    said.clear()
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda parent, title, text, *a, **k: said.append(text), "warning"))


said: list = []


class World:
    """A desktop with one window on it, a made-up place for that window, and a Controller that uses them."""

    def __init__(self, win=WIN):
        self.where = Where(win.rect)
        self.asked = set()  # the handles Windows was asked about
        self.content = noise_image(2000, 1200, seed=5)
        self.grabbed = []
        self.shield = Shield()
        self.wins = [win]
        self.ctl = appmod.Controller(grab=lambda: (noise_image(800, 600, seed=3), QRect(0, 0, 800, 600)), windows=lambda own=(): list(self.wins), use_tray=False,
                                     register_keys=False, grab_rect=self.grab_rect, protect=self.shield.protect, unprotect=self.shield.unprotect,
                                     cursor=lambda: None, audio_factory=FakeSource, window_rect=self.window_rect)

    def window_rect(self, hwnd):
        self.asked.add(hwnd)
        return self.where()

    def grab_rect(self, r):
        self.grabbed.append(QRect(r))
        return self.content.copy(r.intersected(QRect(0, 0, 800, 800)))

    def options(self, **kw):
        asked = []

        def ask(region, still, heading="", window=False):
            asked.append((QRect(region), still.size(), heading, window))
            return recorder.RecordSettings(region, **{"fps": 10, "countdown": 0, **kw})

        self.ctl.ask_record_settings = ask
        return asked

    def pick(self):
        self.ctl.start("recordwin")
        settle(400)
        pk = self.ctl.pickers[0]
        c = pk.model.windows[0].rect.center()
        pk.model.press(c)
        pk.model.release(c)
        pk._finish()
        settle(100)


def test_the_way_has_a_hotkey_a_fallback_and_is_in_every_list(monkeypatch):
    s = store.DEFAULT_SETTINGS
    assert s["hotkeys"]["recordwin"] == "Ctrl+Alt+F1" and store.FALLBACK_HOTKEYS["recordwin"] == "Alt+Shift+F10"
    assert len(set(s["hotkeys"].values())) == len(s["hotkeys"]), "no two ways share a key"
    for spec in list(s["hotkeys"].values()) + list(store.FALLBACK_HOTKEYS.values()):
        hotkeys.parse(spec)
    assert not set(store.FALLBACK_HOTKEYS.values()) & set(s["hotkeys"].values()), "a fallback is never another way's key"
    assert dict(appmod.ACTIONS)["recordwin"] == "Record a window" and capturewindow.WAY_LABELS["recordwin"] == "Record a window"
    assert capturewindow.CAPS["recordwin"] == capturewindow.CAPS["record"], "the same toggles and count-down as recording the screen"
    assert "recordwin" in store.VIDEO_LAUNCH and "recordwin" in store.ALL_MEMORY
    assert "recordwin" in capturewindow.VIDEO_WAYS and "recordwin" in capturewindow.ALL_WAYS[1]
    assert "recordwin" in appmod.RECORD_MODES


def test_the_way_is_in_the_capture_window_tabs_and_the_tray(tmp_path):
    w = World()
    w.ctl.show_capture_window("video")
    win = w.ctl.capture_window
    assert "recordwin" in [win.selection.itemData(i) for i in range(win.selection.count())]
    win.selection.setCurrentIndex(win.selection.findData("recordwin"))
    assert win.action.button.text() == "RECORD" and win.action.hotkey.text() == w.ctl.held("recordwin")
    win.tabs["all"].setChecked(True)
    assert "recordwin" in [win.selection.itemData(i) for i in range(win.selection.count())]
    labels = [label for name, label in w.ctl.all_actions()]
    assert "Record a window" in labels, "the tray menu is made from these"
    win.close()


def test_the_new_way_is_kept_in_the_settings_and_a_bad_value_is_replaced(tmp_path):
    import json
    import os

    os.makedirs(store.home(), exist_ok=True)
    path = os.path.join(store.home(), "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "launcher_video_mode": "recordwin", "capture_all_mode": "recordwin", "hotkeys": {"recordwin": "Ctrl+Alt+F4"}}, f)
    s = store.load_settings()
    assert s["launcher_video_mode"] == "recordwin" and s["capture_all_mode"] == "recordwin" and s["hotkeys"]["recordwin"] == "Ctrl+Alt+F4"
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "launcher_video_mode": "recordwindow", "capture_all_mode": "nonsense", "hotkeys": {"recordwin": 5}}, f)
    s = store.load_settings()
    assert s["launcher_video_mode"] == "" and s["capture_all_mode"] == "" and s["hotkeys"]["recordwin"] == "Ctrl+Alt+F1"


def test_the_hotkey_is_held_and_a_taken_one_is_replaced_by_its_fallback(monkeypatch):
    tried = []

    def register(mods, key, hwnd=None, ident=0x5AFE):
        tried.append((mods, key))
        return 0 if (mods, key) != hotkeys.parse("Ctrl+Alt+F1") else 1409  # (another program has Ctrl+Alt+F1)

    monkeypatch.setattr(hotkeys, "_register", register)
    ctl = appmod.Controller(grab=lambda: (noise_image(80, 60), QRect(0, 0, 80, 60)), windows=lambda own=(): [], use_tray=False, register_keys=True)
    assert ctl.held("recordwin") == "Alt+Shift+F10"
    assert any("Record a window" in n and "Alt+Shift+F10" in n for n in ctl.notices)


def test_pointing_at_a_window_leads_to_the_options_of_that_window():
    w = World()
    asked = w.options()
    asked_none = []
    w.ctl.ask_record_settings = lambda region, still, heading="", window=False: asked_none.append((QRect(region), still.size(), heading, window)) or None
    w.pick()
    assert asked_none == [(QRect(100, 100, 300, 200), QRect(0, 0, 300, 200).size(), "Record a window", True)]
    assert not w.ctl._busy and w.ctl.record_session is None and not w.ctl.pickers and said == []
    assert asked == []


def test_the_recording_starts_where_the_window_is_then_follows_it_and_the_same_key_stops_it():
    w = World()
    w.options(title="Notes")

    def moved_while_choosing(region, still, heading="", window=False):
        w.where.rect = QRect(150, 120, 300, 200)  # the window was dragged before Start was pressed
        return recorder.RecordSettings(region, fps=10, countdown=0, title="Notes")

    w.ctl.ask_record_settings = moved_while_choosing
    w.pick()
    s = w.ctl.record_session
    assert s is not None and w.ctl._busy and s.bar.isVisible() and int(s.bar.winId()) in w.shield.hidden
    assert s.rec.s.region == QRect(150, 120, 300, 200), "the recording starts where the window is now"
    settle(700)
    w.where.rect = QRect(300, 250, 300, 200)
    settle(700)
    assert w.ctl.start("recordwin"), "the second press stops it"
    settle(600)
    assert w.ctl.record_session is None and not w.ctl._busy
    assert w.asked == {7}, "it asks about the window that was chosen, nothing else"
    assert w.grabbed[0] == QRect(150, 120, 300, 200) and w.grabbed[-1] == QRect(300, 250, 300, 200)
    assert {(r.width(), r.height()) for r in w.grabbed} == {(300, 200)}
    m = store.clip_entries()[0]
    assert (m["width"], m["height"]) == (300, 200) and m["title"] == "Notes" and not m["audio"]
    assert w.ctl.recordings_dialog is not None and w.ctl.recordings_dialog.current() == m["id"]
    w.ctl.recordings_dialog.close()
    settle(50)


def test_the_screens_recording_key_stops_a_window_recording_too():
    w = World()
    w.options()
    w.pick()
    assert w.ctl.record_session is not None
    settle(400)
    assert w.ctl.start("record")  # (the other recording key)
    settle(600)
    assert w.ctl.record_session is None and len(store.clip_entries()) == 1
    w.ctl.recordings_dialog.close()


def test_a_window_that_is_closed_ends_the_recording_and_the_note_is_shown_with_what_was_kept():
    w = World()
    w.options()
    w.pick()
    settle(700)
    w.where.rect = None  # the window is closed
    settle(700)
    assert w.ctl.record_session is None and not w.ctl._busy, "it ended by itself"
    entries = store.clip_entries()
    assert len(entries) == 1 and entries[0]["duration"] > 0
    assert "The window was closed, so the recording stopped." in w.ctl.recordings_dialog.msg.text()
    w.ctl.recordings_dialog.close()


def test_a_window_that_is_minimized_ends_it_with_its_own_sentence():
    w = World()
    w.options()
    w.pick()
    settle(500)
    w.where.rect = QRect()
    settle(500)
    assert w.ctl.record_session is None
    assert "The window was minimized, so the recording stopped." in w.ctl.recordings_dialog.msg.text()
    w.ctl.recordings_dialog.close()


def test_a_window_that_went_before_start_or_changed_size_in_the_options_is_not_recorded_and_says_so():
    w = World()
    w.options()
    w.where.rect = None
    w.pick()
    assert said == ["The window is not open any more."] and w.ctl.record_session is None and not w.ctl._busy and store.clip_entries() == []
    said.clear()
    w2 = World()
    w2.options()
    w2.where.rect = QRect()
    w2.pick()
    assert said == ["The window is minimized, so it cannot be recorded. Bring it back first."] and w2.ctl.record_session is None
    said.clear()
    w3 = World()
    w3.options()
    w3.where.rect = QRect(100, 100, 500, 300)
    w3.pick()
    assert said == ["The window changed size while the options were open. Choose it again."] and w3.ctl.record_session is None and w3.grabbed == []


def test_canceling_the_options_records_nothing_and_asks_nothing_of_the_window():
    w = World()
    w.ctl.ask_record_settings = lambda *a, **k: None
    w.pick()
    assert w.ctl.record_session is None and not w.ctl._busy and w.where.calls == 0 and w.grabbed == []


def test_a_window_partly_off_the_screen_is_recorded_for_the_part_that_shows_and_follows_by_that_part():
    w = World(Window(7, "Wide", QRect(-50, 100, 300, 200)))
    seen = []

    def ask(region, still, heading="", window=False):
        seen.append((QRect(region), still.copy()))
        return recorder.RecordSettings(region, fps=10, countdown=0)

    w.ctl.ask_record_settings = ask
    w.pick()
    desk = noise_image(800, 600, seed=3)
    assert seen[0][0] == QRect(0, 100, 250, 200) and seen[0][1] == desk.copy(0, 100, 250, 200), "the preview is the part that shows, not shifted"
    assert w.ctl.record_session.rec.s.region == QRect(0, 100, 250, 200)
    settle(500)
    w.where.rect = QRect(100, 150, 300, 200)  # the whole window is on the screen now: the same 250 pixels of it (from its second column of 50) are followed
    settle(500)
    assert w.ctl.start("recordwin")
    settle(600)
    assert w.grabbed[0] == QRect(0, 100, 250, 200) and w.grabbed[-1] == QRect(150, 150, 250, 200)
    w.ctl.recordings_dialog.close()


# ---- what can be recorded ----
def area(w, rect, size=(300, 200)):
    return w.ctl._record_window_area(rect, noise_image(*size))


def test_a_window_is_cut_to_an_even_size_with_its_part_of_the_picture():
    w = World()
    a, part = area(w, QRect(100, 100, 301, 201), (301, 201))
    assert a == QRect(100, 100, 300, 200) and (part.width(), part.height()) == (300, 200)


def test_a_window_too_small_too_big_off_every_screen_or_on_two_screens_is_refused_in_a_plain_sentence(monkeypatch):
    w = World()
    with pytest.raises(ValueError, match="^That window is too small to record.$"):
        area(w, QRect(100, 100, 10, 10), (10, 10))
    with pytest.raises(ValueError, match="^That window is not on any screen.$"):
        area(w, QRect(5000, 5000, 300, 200))
    w.ctl.MAX_RECORD = (200, 100)
    with pytest.raises(ValueError, match="^That window is too big to record .at most 200 x 100 pixels.. Choose a smaller one.$"):
        area(w, QRect(100, 100, 300, 200))
    w.ctl.MAX_RECORD = (4096, 2304)
    left, right = QRect(0, 0, 400, 400), QRect(400, 0, 400, 400)
    monkeypatch.setattr(capture, "screens_logical", lambda: [(left, 1.0), (right, 1.0)])
    with pytest.raises(ValueError, match="^That window is on more than one screen. Move it onto one screen first.$"):
        area(w, QRect(300, 100, 300, 200))
    a, _part = area(w, QRect(420, 100, 300, 200))
    assert a == QRect(420, 100, 300, 200), "a window on one of the two screens is fine"


def test_a_refused_window_is_said_in_a_box_and_nothing_starts(monkeypatch):
    w = World(Window(7, "Huge", QRect(0, 0, 700, 500)))
    w.ctl.MAX_RECORD = (200, 100)
    asked = w.options()
    w.pick()
    assert said and said[0].startswith("That window is too big to record") and asked == []
    assert w.ctl.record_session is None and not w.ctl._busy and w.grabbed == [] and store.clip_entries() == []


def test_sound_is_off_for_a_window_recording_unless_ticked_now_and_is_opened_at_the_start_only():
    w = World()
    w.options()
    w.pick()
    settle(300)
    assert FakeSource.opened == [], "nothing listens when the boxes are not ticked"
    w.ctl.start("recordwin")
    settle(500)
    w2 = World()
    w2.options(mic=True, countdown=0)
    w2.pick()
    settle(300)
    assert FakeSource.opened == ["mic"]
    w2.ctl.start("recordwin")
    settle(600)
    assert FakeSource.closed == ["mic"]
    for x in (w, w2):
        if x.ctl.recordings_dialog is not None:
            x.ctl.recordings_dialog.close()


def test_the_options_window_of_a_window_says_what_it_is():
    import recorddialogs

    still = noise_image(300, 200)
    dlg = recorddialogs.RecordDialog(QRect(100, 100, 300, 200), still, store.DEFAULT_SETTINGS, heading="Record a window", window=True)
    assert dlg.windowTitle() == "Record a window" and dlg.size_note.text() == "Window: 300 x 200 pixels"
    assert not dlg.mic.isChecked() and not dlg.system.isChecked() and dlg.camera.currentData() is None, "sound and camera start off, every time"
    plain = recorddialogs.RecordDialog(QRect(100, 100, 300, 200), still, store.DEFAULT_SETTINGS)
    assert plain.windowTitle() == "Record the screen" and plain.size_note.text() == "Area: 300 x 200 pixels"
    dlg.close()
    plain.close()


def test_where_a_window_is_is_asked_of_windows_only_through_the_seam_tests_refuse():
    with pytest.raises(RuntimeError, match="fake capture._user32"):
        capture.window_frame_rect(12345)


def test_the_area_refusals_still_say_area_and_the_window_ones_say_window():
    w = World()
    still = noise_image(300, 200)
    with pytest.raises(ValueError, match="^That area is not on any screen.$"):
        w.ctl._record_area(QRect(5000, 5000, 300, 200), still)
    with pytest.raises(ValueError, match="^That area is too small to record.$"):
        w.ctl._record_area(QRect(100, 100, 8, 8), noise_image(8, 8))
    w.ctl.MAX_RECORD = (200, 100)
    with pytest.raises(ValueError, match="^That area is too big to record .at most 200 x 100 pixels.. Choose a smaller one.$"):
        w.ctl._record_area(QRect(0, 0, 300, 200), still)

def test_a_recording_that_ends_on_its_first_beat_says_why_and_not_that_it_could_not_start():
    w = World()
    w.options(title="Notes")
    calls = {"n": 0}

    def once_then_gone():
        calls["n"] += 1
        return QRect(100, 100, 300, 200) if calls["n"] == 1 else None  # (the window is closed in the very first beat)

    w.where = once_then_gone
    w.pick()
    settle(300)
    assert w.ctl.record_session is None and not w.ctl._busy
    assert said and "The window was closed" in said[-1] and said[-1].count("could not start") <= 1 and "could not start: The recording could not start" not in said[-1]


def test_drawing_on_the_screen_is_not_offered_when_one_window_is_recorded():
    w = World()
    w.options(ink=True)
    w.pick()
    s = w.ctl.record_session
    assert s is not None
    s.set_drawing(True)
    assert not s.drawing and s.overlay is None, "(marks drawn on the screen would stay where the window was)"
    w.ctl.start("recordwin")
    settle(500)
    dlg = recorddialogs.RecordDialog(QRect(0, 0, 300, 200), noise_image(300, 200), {"record_ink": True}, window=True)
    assert not dlg.ink.isChecked() and not dlg.ink.isEnabled() and not dlg.ink_fade.isEnabled()
    assert dlg.result_settings().ink is False
    other = recorddialogs.RecordDialog(QRect(0, 0, 300, 200), noise_image(300, 200), {"record_ink": True})
    assert other.ink.isChecked() and other.ink.isEnabled()
    dlg.close()
    other.close()
    settle(200)


def test_a_window_half_off_the_desktop_is_recorded_on_the_screen_most_of_it_is_on(monkeypatch):
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: [(QRect(0, 0, 800, 600), 1.0)])
    w = World(Window(7, "Notes", QRect(-500, 100, 600, 200)))  # 100 px on the screen, 500 off to the left: the middle is off every screen
    area, part = w.ctl._record_window_area(QRect(-500, 100, 600, 200), noise_image(600, 200))
    assert area.x() == 0 and area.width() == 100 and part.width() == 100
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: [(QRect(0, 0, 800, 600), 1.0), (QRect(800, 0, 800, 600), 1.0)])
    area, _p = w.ctl._record_area(QRect(700, 100, 300, 200), noise_image(300, 200), "area")
    assert area == QRect(800, 100, 200, 200), "(the screen with the larger part of it: 100 px on the first, 200 on the second)"
