from conftest import as_static
import safetext
"""The capture window (capturewindow.py): the rail, the choices, the toggles and the wait, the round button and the footer."""
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QComboBox, QInputDialog, QMessageBox, QPushButton

import app as appmod
import bluebird_style as bb
import capturewindow as cw
import presets
import store

FAKE = QImage(300, 200, QImage.Format_ARGB32)


def make():
    return appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False)


def window(monkeypatch, ok=True):
    ctl = make()
    starts = []
    monkeypatch.setattr(ctl, "start", lambda mode, preset=None, from_key=False: (starts.append((mode, preset)), ok)[1])
    win = cw.CaptureWindow(ctl)
    win.show()
    return ctl, win, starts


def texts(combo):
    return [combo.itemText(i) for i in range(combo.count()) if combo.itemData(i)]


def modes(combo):
    return [combo.itemData(i) for i in range(combo.count()) if combo.itemData(i)]


def pick(win, mode):
    win.selection.setCurrentIndex(win.selection.findData(mode))


def test_three_tabs_and_the_ways_of_each(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    assert [t.text() for t in win.tabs.values()] == ["Everything", "Image", "Video"] and win.tab == "all"
    assert modes(win.selection) == ["region", "screen", "window", "scroll", "hscroll", "scroll2d", "panorama", "text", "menu", "scanner", "multiarea", "freehand", "scheduled", "interval", "repeat", "record", "recordwin", "recordcam", "steps"]
    win.tabs["image"].setChecked(True)
    assert modes(win.selection) == ["region", "screen", "window", "scroll", "hscroll", "scroll2d", "panorama", "text", "menu", "scanner", "multiarea", "freehand", "scheduled", "interval", "repeat"]
    win.tabs["video"].setChecked(True)
    assert modes(win.selection) == ["record", "recordwin", "recordcam", "steps"] and texts(win.selection) == ["Record the screen", "Record a window", "Record the camera", "Record steps as I click"]


def test_every_way_the_program_has_can_be_chosen_here():
    assert set(cw.IMAGE_WAYS + cw.VIDEO_WAYS) == set(dict(appmod.ACTIONS))


def test_the_tab_and_the_last_way_of_each_are_remembered(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    win.tabs["video"].setChecked(True)
    assert store.load_settings()["capture_tab"] == "video"
    ctl.settings["launcher_video_mode"] = "steps"
    win.tabs["image"].setChecked(True)
    win.tabs["video"].setChecked(True)
    assert win.mode == "steps"  # (the same memory as the Library's CAPTURE VIDEO button)
    win2 = cw.CaptureWindow(ctl)
    assert win2.tab == "video" and win2.mode == "steps"


def test_the_big_button_says_record_for_the_video_ways_and_capture_for_the_rest(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    assert win.action.button.text() == "CAPTURE"
    win.tabs["video"].setChecked(True)
    assert win.action.button.text() == "RECORD" and win.action.button.toolTip() == "Start recording"
    pick(win, "steps")
    assert win.action.button.text() == "RECORD"
    win.tabs["all"].setChecked(True)
    pick(win, "record")
    assert win.action.button.text() == "RECORD"  # (a video way chosen on Everything too)
    pick(win, "region")
    assert win.action.button.text() == "CAPTURE" and win.action.button.toolTip() == "Take it now"


def test_the_hotkey_under_the_button_is_the_one_held_for_the_way(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    for mode in modes(win.selection):
        pick(win, mode)
        assert win.action.hotkey.text() == ctl.held(mode) and ctl.held(mode)
    ctl.hk.specs["region"] = "Ctrl+F9"
    pick(win, "region")
    win.load()
    assert win.action.hotkey.text() == "Ctrl+F9"


def test_the_toggles_are_the_settings_and_write_them(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    pick(win, "region")
    s = ctl.settings
    assert win.toggles["editor"].isChecked() == s["open_editor_after_capture"]
    before = (s["open_editor_after_capture"], s["copy_after_capture"], s["capture_cursor"])
    for k in ("editor", "copy", "cursor"):
        win.toggles[k].click()
    got = store.load_settings()
    assert (got["open_editor_after_capture"], got["copy_after_capture"], got["capture_cursor"]) == tuple(not v for v in before)


def test_for_a_recording_the_pointer_toggle_is_the_recordings_pointer(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    pick(win, "record")
    now = ctl.settings["record_pointer"]
    assert win.toggles["cursor"].isChecked() == now and win.toggles["cursor"].isEnabled() and not win.toggles["editor"].isEnabled()
    win.toggles["cursor"].click()
    got = store.load_settings()
    assert got["record_pointer"] is (not now) and got["capture_cursor"] == store.DEFAULT_SETTINGS["capture_cursor"]


def test_a_toggle_that_does_not_apply_is_off_limits_and_says_so(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    pick(win, "scroll")
    assert win.toggles["editor"].isEnabled() and not win.toggles["cursor"].isEnabled() and win.toggles["cursor"].toolTip()
    pick(win, "text")
    assert not win.toggles["editor"].isEnabled() and not win.toggles["copy"].isEnabled() and not win.effects.isEnabled()
    pick(win, "steps")
    assert not win.wait.isEnabled()


def test_the_wait_is_the_pictures_wait_or_the_recordings_countdown(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    pick(win, "region")
    assert win.wait.text().startswith("Off")
    labels = [a.text() for a in win.wait.menu().actions()]
    assert labels == ["Off", "1 second", "2 seconds", "3 seconds", "5 seconds", "10 seconds", "15 seconds", "30 seconds"]
    next(a for a in win.wait.menu().actions() if a.text() == "5 seconds").trigger()
    assert store.load_settings()["delay_seconds"] == 5 and win.wait.text().startswith("5 seconds")
    pick(win, "record")
    assert [a.text() for a in win.wait.menu().actions()] == ["Off", "3 seconds", "5 seconds"]
    next(a for a in win.wait.menu().actions() if a.text() == "Off").trigger()
    got = store.load_settings()
    assert got["record_countdown"] == 0 and got["delay_seconds"] == 5


def test_effects_become_a_one_time_preset_only_where_they_apply(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    pick(win, "region")
    assert win.one_off_preset("region") is None  # nothing chosen: a plain capture
    win.effects.setCurrentIndex(win.effects.findData("sepia"))
    p = win.one_off_preset("region")
    assert p["mode"] == "region" and p["effects"] == ["sepia"] and p["output"] == "editor" and p["hotkey"] == ""
    assert win.one_off_preset("text") is None and win.one_off_preset("record") is None  # (not pictures)
    st = store.load_settings()
    assert st["capture_effect"] == "sepia" and "capture_share" not in st
    assert win.toggles["editor"].isEnabled()  # (the picture always opens in the editor when the switch is on: there is no sharing)


def test_capture_starts_the_way_with_its_preset_and_remembers_it(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    pick(win, "window")
    win.effects.setCurrentIndex(win.effects.findData("border"))
    win.action.button.click()
    assert starts[0][0] == "window" and starts[0][1]["effects"] == ["border"]
    got = store.load_settings()
    assert got["launcher_image_mode"] == "window" and got["capture_all_mode"] == "window"


def test_a_start_that_did_not_happen_brings_the_window_back_and_is_not_remembered(monkeypatch):
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    ctl, win, starts = window(monkeypatch, ok=False)
    ctl._busy = True
    pick(win, "screen")
    win.action.button.click()
    assert starts and win.isVisible() and told and "already running" in told[0]
    assert store.load_settings()["launcher_image_mode"] == ""


def test_the_repeat_way_is_started_but_not_kept_as_the_last_way_of_the_image_button(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    pick(win, "repeat")
    win.action.button.click()
    assert starts[0][0] == "repeat" and starts[0][1] is None
    assert store.load_settings()["launcher_image_mode"] == ""


def test_presets_in_the_footer_run_and_a_new_one_can_be_saved(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    ctl.settings["presets"] = [presets.clean({"name": "Quick", "mode": "screen", "hotkey": "Ctrl+Alt+Q"})]
    win.presets_button.menu().aboutToShow.emit()
    items = win.presets_button.menu().actions()
    assert items[0].text() == "Quick" + chr(9) + "Ctrl+Alt+Q"
    items[0].trigger()
    assert starts[0][0] == "screen" and starts[0][1]["name"] == "Quick"
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Mine", True)))
    pick(win, "window")
    win.effects.setCurrentIndex(win.effects.findData("shadow"))
    win.save_as_preset()
    saved = store.load_settings()["presets"]
    assert [p["name"] for p in saved] == ["Quick", "Mine"] and saved[1]["mode"] == "window" and saved[1]["effects"] == ["shadow"]
    ctl.settings["presets"] = [presets.clean({"name": f"P{i}"}) for i in range(presets.MAX_PRESETS)]
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    win.save_as_preset()
    assert told and len(ctl.settings["presets"]) == presets.MAX_PRESETS


def test_the_gear_opens_settings_and_the_footer_opens_the_captures(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    calls = []
    monkeypatch.setattr(ctl, "settings_dialog", lambda: calls.append("settings"))
    monkeypatch.setattr(ctl, "show_library", lambda: calls.append("library"))
    win.gear.click()
    win.captures_button.click()
    assert calls == ["settings", "library"]


def test_the_window_is_shown_again_with_what_the_settings_hold_now(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    ctl.settings["copy_after_capture"] = True
    ctl.settings["capture_effect"] = "grayscale"
    win.hide()
    win.show()
    assert win.toggles["copy"].isChecked() and win.effects.currentData() == "grayscale"


def test_the_controller_shows_the_window_on_a_named_tab_and_keeps_one_window():
    ctl = make()
    ctl.show_capture_window("video")
    w = ctl.capture_window
    assert w.isVisible() and w.tab == "video"
    ctl.show_capture_window("image")
    assert ctl.capture_window is w and w.tab == "image"


def test_the_window_is_bluebird_with_one_round_button_and_big_targets(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    assert win.objectName() == "bbWindow"
    assert len([b for b in win.findChildren(QPushButton) if b.objectName() == "bbAction"]) == 1
    for c in win.findChildren(QComboBox):
        assert c.height() >= bb.TARGET - 4
    assert win.gear.width() >= bb.TARGET and win.wait.height() >= bb.TARGET


def test_bad_values_of_the_new_settings_are_ignored():
    for tab, allm, eff in (("x", "record ", "nope"), (3, 5, 7), (None, "../", [])):
        store.save_settings({**store.load_settings(), "capture_tab": tab, "capture_all_mode": allm, "capture_effect": eff})
        s = store.load_settings()
        assert (s["capture_tab"], s["capture_all_mode"], s["capture_effect"]) == ("all", "", "")


# ----
def test_the_chosen_way_stays_chosen_when_the_window_is_shown_again_or_settings_open(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    pick(win, "screen")  # a way that was never captured with
    win.hide()
    win.show()
    assert win.mode == "screen"
    monkeypatch.setattr(ctl, "settings_dialog", lambda: None)
    win.gear.click()
    assert win.mode == "screen"
    win.presets_button.menu().aboutToShow.emit()
    next(a for a in win.presets_button.menu().actions() if a.text() == "Change presets…").trigger()
    assert win.mode == "screen"
    win.action.button.click()
    assert starts[-1][0] == "screen"
    win.tabs["video"].setChecked(True)  # a new tab starts from what that tab remembers
    assert win.mode == "record"


def test_settings_changed_by_the_settings_window_show_in_an_open_capture_window(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    ctl.capture_window = win  # (the one the controller shows)
    pick(win, "region")
    assert not win.toggles["copy"].isChecked() and win.wait.text().startswith("Off")
    new = dict(ctl.settings)
    new["copy_after_capture"] = True
    new["delay_seconds"] = 2
    new["hotkeys"] = {**ctl.settings["hotkeys"], "region": "Ctrl+Alt+F8"}
    ctl.hk.specs["region"] = "Ctrl+Alt+F8"

    class Dlg:
        look_chosen = type("Signal", (), {"connect": lambda self, fn: None})()  # (the real dialog tells when a look is chosen)
        choosing = False  # (and whether it was stepped aside to choose an area on the screen)

        def __init__(self, *a, **k):
            pass

        def exec(self):
            return appmod.QDialog.Accepted

        def result_settings(self):
            return new

    monkeypatch.setattr(appmod, "SettingsDialog", Dlg)
    monkeypatch.setattr(ctl, "apply_hotkeys", lambda: None)
    ctl.settings_dialog()  # (from the tray, not through the window's own gear)
    assert win.toggles["copy"].isChecked() and win.wait.text().startswith("2 seconds") and win.action.hotkey.text() == "Ctrl+Alt+F8"


def test_a_recording_does_not_wait_the_pictures_delay(monkeypatch):
    waits = []
    monkeypatch.setattr(appmod.QTimer, "singleShot", staticmethod(lambda ms, fn: waits.append(ms)))
    ctl = make()
    ctl.settings["delay_seconds"] = 7
    assert ctl.start("region") and waits == [7000]
    ctl._busy = False
    assert ctl.start("record") and waits == [7000, 150]  # its own count-down comes after the options


def test_a_capture_that_begins_takes_the_capture_window_and_the_library_out_of_the_picture(monkeypatch):
    monkeypatch.setattr(appmod.QTimer, "singleShot", staticmethod(lambda ms, fn: None))
    ctl = make()
    ctl.show_capture_window()
    ctl.show_library()
    assert ctl.capture_window.isVisible() and ctl.shell.isVisible()
    ctl._busy = True
    assert not ctl.start("screen")  # a refused start hides nothing
    assert not ctl.capture_window.isMinimized() and not ctl.shell.isMinimized()
    ctl._busy = False
    assert ctl.start("screen", None, True)  # (a hotkey, with no window involved)
    assert ctl.capture_window.isMinimized() and ctl.shell.isMinimized()


def test_a_refused_start_leaves_the_window_up(monkeypatch):
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    ctl, win, starts = window(monkeypatch, ok=False)
    ctl._busy = True
    pick(win, "screen")
    win.action.button.click()
    assert told and win.isVisible() and not win.isMinimized()


def test_the_same_as_last_time_has_the_pointer_effects_and_share_it_really_has(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    pick(win, "repeat")
    assert win.toggles["cursor"].isEnabled() and win.effects.isEnabled()
    win.toggles["cursor"].click()
    assert store.load_settings()["capture_cursor"] is True
    win.effects.setCurrentIndex(win.effects.findData("sepia"))
    win.action.button.click()
    assert starts[-1][0] == "repeat" and starts[-1][1]["effects"] == ["sepia"]


def test_the_repeat_way_is_remembered_by_the_any_capture_tab_only(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    pick(win, "repeat")
    win.action.button.click()
    got = store.load_settings()
    assert got["capture_all_mode"] == "repeat" and got["launcher_image_mode"] == ""
    assert cw.CaptureWindow(ctl).mode == "repeat"


def test_while_a_recording_runs_the_big_button_says_stop_and_only_stops(monkeypatch):
    ctl, win, starts = window(monkeypatch)
    stops = []
    ctl.record_session = type("Running", (), {"stop": lambda self: stops.append(1)})()
    win.tabs["video"].setChecked(True)
    assert win.action.button.text() == "STOP" and win.action.button.toolTip() == "Stop the recording"
    win.action.button.click()
    assert stops == [1] and starts == [] and store.load_settings()["launcher_video_mode"] == ""
    pick(win, "steps")
    win.action.button.click()  # (a recording is running: steps cannot start, the button stops the recording)
    assert stops == [1, 1] and starts == []
    ctl.record_session = None
    win.load()
    assert win.action.button.text() == "RECORD"


def test_presets_saved_from_the_window_carry_the_wait_and_choices_and_names_are_cleaned(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    ctl.settings["delay_seconds"] = 5
    pick(win, "window")
    win.effects.setCurrentIndex(win.effects.findData("border"))
    answers = iter([("   ", True), ("A & B", True)])
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: next(answers)))
    win.save_as_preset()
    win.save_as_preset()
    a, b = store.load_settings()["presets"]
    assert a["name"] == "A window" and b["name"] == "A & B"  # (spaces only is no name)
    assert a["delay"] == 5 and a["effects"] == ["border"] and a["output"] == "editor"
    assert win.one_off_preset("window")["delay"] == 5
    win.presets_button.menu().aboutToShow.emit()
    assert win.presets_button.menu().actions()[1].text() == "A && B"  # (an & is shown as an &, not made a shortcut)


def test_a_canceled_name_makes_no_preset_and_text_recording_and_steps_cannot_be_presets(monkeypatch):
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    ctl, win, _ = window(monkeypatch)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Named", False)))
    pick(win, "region")
    win.save_as_preset()
    assert ctl.settings.get("presets", []) == []
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Named", True)))
    for way in ("text", "record", "steps"):
        pick(win, way)
        win.save_as_preset()
    assert ctl.settings.get("presets", []) == [] and len(told) == 3


def test_the_gear_reloads_what_settings_changed(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    monkeypatch.setattr(ctl, "settings_dialog", lambda: ctl.settings.update(copy_after_capture=True))
    assert not win.toggles["copy"].isChecked()
    win.gear.click()
    assert win.toggles["copy"].isChecked()


class FakeTray:
    made = []

    class _Signal:
        def __init__(self):
            self.slots = []

        def connect(self, fn):
            self.slots.append(fn)

    Trigger = 3

    def __init__(self, *a):
        self.activated = self._Signal()
        self.menu = None
        FakeTray.made.append(self)

    def setToolTip(self, *a): pass
    def setContextMenu(self, m): self.menu = m
    def show(self): pass
    def hide(self): pass
    def deleteLater(self): pass

    @staticmethod
    def isSystemTrayAvailable():
        return True


def test_the_tray_icon_opens_the_capture_window_and_its_menu_names_it(monkeypatch):
    FakeTray.made.clear()
    monkeypatch.setattr(appmod, "QSystemTrayIcon", FakeTray)
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=True, register_keys=False)
    tray = FakeTray.made[0]
    texts_ = [a.text() for a in tray.menu.actions()]
    assert "Capture window…" in texts_ and texts_.index("Capture window…") < texts_.index("Sidenote Editor…")
    shown = []
    monkeypatch.setattr(ctl, "show_capture_window", lambda tab=None: shown.append(tab))
    monkeypatch.setattr(ctl, "show_library", lambda: shown.append("library"))
    tray.activated.slots[0](FakeTray.Trigger)
    next(a for a in tray.menu.actions() if a.text() == "Capture window…").trigger()
    assert shown == [None, None]  # (the Library is not what a click opens now)


# ----
def FakeRecording(*a, **k):
    """What the controller holds while a recording runs (the real one needs the screen, the encoder and sound)."""
    from PySide6.QtCore import QObject, Signal

    class _Recording(QObject):
        finished = Signal(str, str)

        def start(self):
            return ""

        def stop(self):
            self.stopped = True

    return _Recording()


def test_the_big_button_says_stop_while_a_recording_runs_and_record_again_when_it_ends(monkeypatch):
    import recorder
    from PySide6.QtCore import QRect

    ctl = make()
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    monkeypatch.setattr(appmod.recordsession, "RecordSession", FakeRecording)
    ctl.ask_record_settings = lambda region, still: recorder.RecordSettings(region, fps=10, countdown=0)
    ctl.show_capture_window("video")
    win = ctl.capture_window
    assert win.action.button.text() == "RECORD"
    ctl._record_options(QImage(320, 200, QImage.Format_ARGB32), QRect(100, 100, 320, 200))  # (what a recording's start does)
    assert ctl.record_session is not None
    assert win.action.button.text() == "STOP"  # (shown again from the tray while it runs: the label follows the start)
    ctl._record_finished("", "")  # (the recording ends: the key, the bar's button or the window's STOP)
    assert ctl.record_session is None
    assert win.action.button.text() == "RECORD" and win.action.button.toolTip() != "Stop the recording"
    starts = []
    monkeypatch.setattr(ctl, "start", lambda mode, preset=None, from_key=False: (starts.append(mode), True)[1])
    win.action.button.click()
    assert starts == [win.mode]  # one more click is a new recording on purpose, not a stop that finds nothing to stop


def test_a_step_recording_takes_the_capture_window_and_the_library_out_of_the_picture(monkeypatch):
    from test_steps import FakeHook

    monkeypatch.setattr(appmod.QTimer, "singleShot", staticmethod(lambda ms, fn: None))
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False, hook_factory=FakeHook)
    ctl.show_capture_window()
    ctl.show_library()
    assert ctl.capture_window.isVisible() and ctl.shell.isVisible()
    try:
        assert ctl.start("steps", None, True) and ctl.step_session is not None
        assert ctl.capture_window.isMinimized() and ctl.shell.isMinimized()
    finally:
        ctl.step_session.discard()  # (not stop(): that ends in a "No steps were recorded" box, which would wait for a click in the next test)
        ctl.step_session, ctl._busy = None, False


def test_a_steps_start_that_is_refused_leaves_the_windows_up(monkeypatch):
    from test_steps import FakeHook

    class Refusing(FakeHook):
        def start(self):
            return False

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False, hook_factory=Refusing)
    ctl.show_capture_window()
    assert not ctl.start("steps") and told
    assert ctl.capture_window.isVisible() and not ctl.capture_window.isMinimized()


def test_the_recording_options_reach_an_open_capture_window(monkeypatch):
    import recorder
    from PySide6.QtCore import QRect

    ctl = make()
    monkeypatch.setattr(appmod.recordsession, "RecordSession", FakeRecording)
    ctl.show_capture_window("video")
    win = ctl.capture_window
    seen = []
    monkeypatch.setattr(win, "load", lambda: seen.append(1))
    ctl.ask_record_settings = lambda region, still: recorder.RecordSettings(region, fps=10, countdown=0)
    ctl._record_options(QImage(320, 200, QImage.Format_ARGB32), QRect(100, 100, 320, 200))
    assert seen  # (a recording's options are settings too: the window shows them)


def test_the_big_button_is_named_with_its_hotkey_for_a_screen_reader(monkeypatch):
    ctl, win, _ = window(monkeypatch)
    pick(win, "region")
    held = win.action.hotkey.text()
    assert held and held in win.action.button.accessibleName() and win.action.button.accessibleName().startswith("Capture")


def test_the_window_fits_a_small_screen(monkeypatch):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    class Small:
        def availableGeometry(self):
            return QRect(0, 0, 800, 600)

        def devicePixelRatio(self):
            return 1.0

    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: Small()))
    ctl = make()
    win = cw.CaptureWindow(ctl)
    assert win.width() <= 760 and win.height() <= 380 + 20 and win.minimumWidth() <= 760


def test_there_is_no_share_choice_and_an_old_share_setting_is_ignored(monkeypatch):
    store.save_settings({**store.load_settings(), "capture_share": "file"})
    raw = store.load_settings()
    assert "capture_share" not in raw  # (an old settings file that still has it loads, and the key is dropped)
    ctl, win, _ = window(monkeypatch)
    assert not hasattr(win, "share") and not [c for c in win.findChildren(QComboBox) if c.accessibleName() == "Share"]
    assert win.toggles["editor"].isEnabled()
