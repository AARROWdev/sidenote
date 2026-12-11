from conftest import as_static
import safetext
"""Capturing an open menu: found through an injected list (no real window is ever listed), cut from the frozen desktop picture, and
carried through the same ways as every other capture (hotkey, tray, capture window, Library, presets, repeat, settings)."""
import os

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QMessageBox

import app as appmod
import capturewindow as cw
import hotkeys
import presets
import store
from capture import Window
from conftest import noise_image

NONE_FOUND = "No open menu was found. Open the menu, then press the key, or use the Wait."


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))  # (a real box would wait for a click: tests that look at what was said replace this)


SCREEN = noise_image(800, 600, seed=9)
FAKE = (SCREEN, QRect(0, 0, 800, 600))
FIRST = Window(1, "", QRect(100, 80, 120, 200))   # a menu ...
SECOND = Window(2, "", QRect(230, 120, 90, 60))   # ... and the menu opened from it (a gap lies between them)
BOX = QRect(100, 80, 220, 200)


class World:
    """The menus open "now": tests change `open` between captures."""

    def __init__(self, *menus):
        self.open = list(menus)
        self.looked = 0

    def __call__(self):
        self.looked += 1
        return list(self.open)


def make(world, **kw):
    return appmod.Controller(grab=lambda: (SCREEN.copy(), QRect(0, 0, 800, 600)), windows=lambda own=(): [], menus=world, use_tray=False, register_keys=False, **kw)  # (a copy: a pointer is drawn into the grabbed picture)


def run_later(ctl, mode):
    from PySide6.QtTest import QTest

    assert ctl.start(mode, None, True)  # (the key: a menu is still open when the key is pressed; from a button or the tray it waits longer)
    QTest.qWait(400)


def close_all(ctl):
    for e in list(ctl.editors):
        e._dirty = False
        e.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


def told(monkeypatch):
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "information"))
    return said


def only_menus(img, menus):
    """Every pixel inside a menu is the screen's, every other one is clear."""
    for y in range(img.height()):
        for x in range(img.width()):
            dx, dy = x + BOX.x(), y + BOX.y()
            if any(m.rect.contains(dx, dy) for m in menus):
                assert img.pixel(x, y) == SCREEN.pixel(dx, dy), (x, y)
            else:
                assert QColor.fromRgba(img.pixel(x, y)).alpha() == 0, (x, y)


def test_a_cascade_of_open_menus_is_one_picture_with_everything_else_clear(monkeypatch):
    ctl = make(World(FIRST, SECOND))
    run_later(ctl, "menu")
    assert len(ctl.editors) == 1 and not ctl._busy
    doc = ctl.editors[0].canvas.doc
    assert doc.base.size() == BOX.size()
    only_menus(doc.base, [FIRST, SECOND])
    assert store.load(doc.id).base == doc.base  # kept in the library with its clear parts
    assert ctl.last_capture["mode"] == "menu"
    close_all(ctl)


def test_the_menus_are_looked_for_after_the_wait_not_when_the_key_is_pressed(monkeypatch):
    from PySide6.QtTest import QTest

    world = World()
    ctl = make(world)
    ctl.settings["delay_seconds"] = 1
    assert ctl.start("menu", None, True)
    QTest.qWait(300)
    assert world.looked == 0 and ctl._busy and not ctl.editors  # still waiting
    world.open = [FIRST]  # the person opens the menu during the wait
    QTest.qWait(1100)
    assert world.looked == 2 and len(ctl.editors) == 1 and ctl.editors[0].canvas.doc.base.size() == FIRST.rect.size()  # (once before the picture and once after it)
    close_all(ctl)


def test_when_no_menu_is_open_the_person_is_told_nothing_is_taken_and_the_next_capture_works(monkeypatch):
    said = told(monkeypatch)
    ctl = make(World())
    run_later(ctl, "menu")
    assert said == [NONE_FOUND]
    assert not ctl.editors and store.entries() == [] and not ctl._busy and ctl.last_capture == {}
    run_later(ctl, "screen")  # ready for the next one
    assert len(ctl.editors) == 1
    close_all(ctl)


def test_a_menu_that_is_not_on_the_picture_counts_as_none_and_a_failing_look_does_too(monkeypatch):
    said = told(monkeypatch)
    ctl = make(World(Window(5, "", QRect(5000, 5000, 100, 100))))
    run_later(ctl, "menu")
    assert said == [NONE_FOUND] and not ctl._busy and not ctl.editors

    def broken():
        raise OSError("windows would not say")

    ctl2 = make(broken)
    run_later(ctl2, "menu")
    assert said == [NONE_FOUND] * 2 and not ctl2._busy and not ctl2.editors


def test_a_preset_that_took_a_menu_is_forgotten_when_none_was_found(monkeypatch):
    told(monkeypatch)
    ctl = make(World(), **{})
    ctl.settings["presets"] = [{"name": "M", "mode": "menu", "delay": 0, "effects": ["grayscale"], "output": "file", "hotkey": ""}]
    ctl.start("menu", ctl.preset("preset1"), True)
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    assert ctl._preset is None and not ctl._busy


def test_the_pointer_is_not_drawn_into_a_menu_picture_even_with_the_setting_on(monkeypatch):
    cursor = QImage(12, 12, QImage.Format_ARGB32)
    cursor.fill(0xFFFF0000)
    ctl = make(World(FIRST), cursor=lambda: (cursor, QPoint(130, 100)))  # the pointer is over the menu
    ctl.settings["capture_cursor"] = True
    run_later(ctl, "menu")
    only_menus(ctl.editors[0].canvas.doc.base, [FIRST])
    assert ctl.editors[0].canvas.doc.items == []  # (no pointer mark either)
    close_all(ctl)
    run_later(ctl, "screen")  # (the setting does work for the other ways: the pointer comes as a mark of its own)
    assert [i.kind for i in ctl.editors[0].canvas.doc.items] == ["cursor"]
    close_all(ctl)


def test_repeating_takes_whatever_menus_are_open_now(monkeypatch):
    said = told(monkeypatch)
    cursor = QImage(12, 12, QImage.Format_ARGB32)
    cursor.fill(0xFFFF0000)
    world = World(FIRST)
    ctl = make(world, cursor=lambda: (cursor, QPoint(240, 130)))  # (over the second menu, which is the one repeated)
    ctl.settings["capture_cursor"] = True
    run_later(ctl, "menu")
    close_all(ctl)
    world.open = [SECOND]  # a different menu is open now
    run_later(ctl, "repeat")
    assert len(ctl.editors) == 1 and not ctl._busy
    base = ctl.editors[0].canvas.doc.base
    assert base.size() == SECOND.rect.size() and base == SCREEN.copy(SECOND.rect)  # (and no pointer drawn for the repeat either)
    assert ctl.last_capture["mode"] == "menu"
    close_all(ctl)
    world.open = []  # nothing open now: said, nothing taken, the way is still the menu
    n = len(store.entries())
    run_later(ctl, "repeat")
    assert said == [NONE_FOUND] and len(store.entries()) == n and not ctl.editors and not ctl._busy and ctl.last_capture["mode"] == "menu"


def test_a_preset_for_a_menu_applies_its_effects_and_its_output(tmp_path):
    (tmp_path / "pics").mkdir()
    ctl = make(World(FIRST, SECOND))
    ctl.settings.update({"open_editor_after_capture": False, "save_folder": str(tmp_path / "pics"),
                         "presets": [{"name": "Menu", "mode": "menu", "delay": 0, "effects": ["grayscale"], "output": "file", "hotkey": ""}]})
    ctl.start(ctl.preset("preset1")["mode"], ctl.preset("preset1"), True)
    from test_app import settle

    settle(900)
    files = os.listdir(tmp_path / "pics")
    assert len(files) == 1 and files[0].endswith(".png")
    out = QImage(str(tmp_path / "pics" / files[0]))
    assert out.size() == BOX.size()
    inside = QColor.fromRgba(out.pixel(10, 10))
    assert inside.red() == inside.green() == inside.blue() and inside.alpha() == 255  # the effect is on
    assert QColor.fromRgba(out.pixel(130, 10)).alpha() == 0  # the gap between the menus is still clear
    assert ctl._preset is None and not ctl._busy


def test_a_preset_can_hold_a_menu_and_a_bad_mode_is_still_replaced():
    assert "menu" in dict(presets.MODES) and presets.clean({"mode": "menu"})["mode"] == "menu"
    assert presets.clean({"mode": "menus"})["mode"] == "region"


def test_the_hotkey_names_the_program_in_front_as_the_source_of_the_menu():
    ctl = make(World(FIRST), app_name=lambda hwnd=0: "notepad")
    ctl._hotkey("menu")
    from PySide6.QtTest import QTest

    QTest.qWait(400)
    assert ctl.editors[0].canvas.doc.source_app == "notepad"
    close_all(ctl)


def test_the_menu_way_is_everywhere_the_other_ways_are():
    assert "menu" in store.IMAGE_LAUNCH and "menu" in cw.IMAGE_WAYS and "menu" in dict(appmod.ACTIONS) and "menu" in dict(presets.MODES)
    assert cw.WAY_LABELS["menu"] == "A menu" and "menu" in cw.CAPS
    ctl = make(World())
    assert dict(ctl.all_actions())["menu"] == "Capture an open menu"
    assert ctl.held("menu") == "Ctrl+Shift+Insert"


def test_the_default_key_and_its_fallback_are_valid_and_nobody_else_uses_them():
    assert store.DEFAULT_SETTINGS["hotkeys"]["menu"] == "Ctrl+Shift+Insert" and store.FALLBACK_HOTKEYS["menu"] == "Ctrl+Shift+Pause"
    for spec in ("Ctrl+Shift+Insert", "Ctrl+Shift+Pause"):
        hotkeys.parse(spec)
    others = [v for k, v in store.DEFAULT_SETTINGS["hotkeys"].items() if k != "menu"] + [v for k, v in store.FALLBACK_HOTKEYS.items() if k != "menu"]
    assert not any(hotkeys.same(o, s) for o in others for s in ("Ctrl+Shift+Insert", "Ctrl+Shift+Pause"))


def test_a_taken_default_key_falls_back_with_a_notice(monkeypatch):
    def fake_set(self, name, spec):
        if spec == "Ctrl+Shift+Insert":
            return False, "Another program already uses " + spec + "."
        self.specs[name] = spec
        return True, ""

    monkeypatch.setattr(hotkeys.Hotkeys, "set", fake_set)
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], menus=World(), use_tray=False, register_keys=True)
    assert ctl.held("menu") == "Ctrl+Shift+Pause" and ctl.problems == []
    assert len(ctl.notices) == 1 and "Capture an open menu" in ctl.notices[0] and "Ctrl+Shift+Pause" in ctl.notices[0]
    assert ctl.settings["hotkeys"]["menu"] == "Ctrl+Shift+Insert"


def test_the_settings_list_has_the_menu_key_and_its_default_is_kept_or_changed():
    ctl = make(World())
    hk = hotkeys.Hotkeys(lambda n: None)
    dlg = appmod.SettingsDialog(store.load_settings(), hk)
    assert dlg.fields["menu"].text() == "Ctrl+Shift+Insert"
    assert dlg.result_settings()["hotkeys"]["menu"] == "Ctrl+Shift+Insert"
    dlg.fields["menu"].setText("Ctrl+Alt+F12")
    assert dlg.result_settings()["hotkeys"]["menu"] == "Ctrl+Alt+F12"
    assert ctl.settings["hotkeys"]["menu"] == "Ctrl+Shift+Insert"


def test_a_saved_hotkey_for_the_menu_is_read_back_and_a_missing_one_gets_the_default():
    s = store.load_settings()
    s["hotkeys"]["menu"] = "Ctrl+Alt+F11"
    store.save_settings(s)
    assert store.load_settings()["hotkeys"]["menu"] == "Ctrl+Alt+F11"
    old = store.load_settings()
    del old["hotkeys"]["menu"]  # a settings file from before this way
    store.save_settings(old)
    assert store.load_settings()["hotkeys"]["menu"] == "Ctrl+Shift+Insert"


def test_the_menu_is_a_valid_remembered_way_for_the_library_button_and_the_capture_window():
    store.save_settings({**store.load_settings(), "launcher_image_mode": "menu", "capture_all_mode": "menu"})
    got = store.load_settings()
    assert got["launcher_image_mode"] == "menu" and got["capture_all_mode"] == "menu"
    store.save_settings({**store.load_settings(), "launcher_video_mode": "menu"})
    assert store.load_settings()["launcher_video_mode"] == ""  # (a menu is not a video way)


def test_the_capture_window_lists_the_menu_way_and_starts_it_with_the_wait(monkeypatch):
    from PySide6.QtTest import QTest

    world = World()
    ctl = make(world)
    win = cw.CaptureWindow(ctl)
    win.show()
    win.tabs["image"].setChecked(True)
    modes = [win.selection.itemData(i) for i in range(win.selection.count()) if win.selection.itemData(i)]
    assert "menu" in modes and "A menu" in [win.selection.itemText(i) for i in range(win.selection.count())]
    win.selection.setCurrentIndex(win.selection.findData("menu"))
    assert win.mode == "menu" and win.action.hotkey.text() == "Ctrl+Shift+Insert"
    assert win.toggles["editor"].isEnabled() and win.toggles["copy"].isEnabled() and win.wait.isEnabled() and win.effects.isEnabled()
    assert not win.toggles["cursor"].isEnabled()  # (no pointer in a menu picture)
    next(a for a in win.wait.menu().actions() if a.text() == "1 second").trigger()
    win.action.button.click()
    QTest.qWait(300)
    assert world.looked == 0 and ctl._busy  # the window waits before it looks
    world.open = [SECOND]  # the person opens the menu while it waits
    QTest.qWait(1400)
    assert world.looked == 0 and not ctl.editors, "(a click on Sidenote closes a menu: from here the wait is at least 3 seconds, however little was chosen)"
    QTest.qWait(1900)
    assert len(ctl.editors) == 1 and ctl.editors[0].canvas.doc.base.size() == SECOND.rect.size()
    close_all(ctl)
    win.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_the_capture_window_choices_become_a_preset_for_the_menu_way(monkeypatch):
    ctl = make(World())
    win = cw.CaptureWindow(ctl)
    win.show()
    win.selection.setCurrentIndex(win.selection.findData("menu"))
    p = win.choices_as_preset("menu", "Mine")
    assert p is not None and p["mode"] == "menu" and p["name"] == "Mine"
    win.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_the_menu_keys_have_no_alt_because_alt_closes_an_open_menu():
    for spec in (store.DEFAULT_SETTINGS["hotkeys"]["menu"], store.FALLBACK_HOTKEYS["menu"]):
        assert "alt" not in [p.lower() for p in spec.split("+")], spec


def test_a_menu_key_with_alt_is_said_to_close_the_menu(monkeypatch):
    ctl = make(World())
    ctl.settings["hotkeys"]["menu"] = "Ctrl+Alt+PrintScreen"
    ctl.apply_hotkeys()
    assert any("Alt" in n and "closes an open menu" in n for n in ctl.notices)
    ctl.settings["hotkeys"]["menu"] = store.DEFAULT_SETTINGS["hotkeys"]["menu"]
    ctl.apply_hotkeys()
    assert not any("closes an open menu" in n for n in ctl.notices)


def test_from_a_button_or_the_tray_the_menu_waits_at_least_three_seconds_and_from_the_key_it_does_not(monkeypatch):
    delays = []
    monkeypatch.setattr(appmod.QTimer, "singleShot", staticmethod(lambda ms, fn: delays.append(ms)))
    ctl = make(World())
    assert ctl.start("menu") and delays == [3000]
    ctl._busy = False
    ctl.settings["delay_seconds"] = 10
    ctl.start("menu")
    assert delays[-1] == 10000, "(more than the minimum is kept)"
    ctl._busy = False
    ctl.settings["delay_seconds"] = 0
    ctl.start("menu", None, True)
    assert delays[-1] == 150
    ctl._busy = False
    ctl.start("screen")
    assert delays[-1] == 150, "(only the menu way)"
    ctl._busy = False


def test_a_default_key_never_takes_a_key_the_person_gave_to_another_action(monkeypatch):
    ctl = make(World())
    menu_default = store.DEFAULT_SETTINGS["hotkeys"]["menu"]
    ctl.settings["hotkeys"]["text"] = menu_default  # the person gave the menu's default key to the words way
    ctl.apply_hotkeys()
    assert ctl.held("text") == menu_default and ctl.held("menu") == store.FALLBACK_HOTKEYS["menu"] and ctl.problems == []
    assert any("you gave" in n and menu_default in n for n in ctl.notices)
    assert ctl.hk.specs.get("menu") != menu_default


def test_only_menus_that_are_open_both_before_and_after_the_picture_are_taken(monkeypatch):
    calls = {"n": 0}
    sub = Window(3, "", QRect(230, 120, 90, 60))

    def menus():
        calls["n"] += 1
        return [FIRST] if calls["n"] == 1 else [FIRST, sub]  # a submenu opened while the picture was taken

    ctl = make(menus)
    run_later(ctl, "menu")
    assert ctl.editors[0].canvas.doc.base.size() == FIRST.rect.size() and ctl.last_capture["rect"] == FIRST.rect
    close_all(ctl)
    calls["n"] = 0

    def moved():
        calls["n"] += 1
        return [FIRST] if calls["n"] == 1 else [Window(1, "", QRect(100, 90, 120, 200))]  # the same menu, somewhere else now (it was sliding)

    ctl2 = make(moved)
    said = told(monkeypatch)
    run_later(ctl2, "menu")
    assert said == [NONE_FOUND] and not ctl2.editors


def test_repeating_a_menu_also_looks_before_and_after(monkeypatch):
    seen = []
    ctl = make(lambda: seen.append(1) or [FIRST])
    run_later(ctl, "menu")
    close_all(ctl)
    seen.clear()
    run_later(ctl, "repeat")
    assert len(seen) == 2
    close_all(ctl)


def test_the_pointer_switch_is_off_for_the_same_as_last_time_after_a_menu_or_a_shape():
    ctl = make(World())
    win = cw.CaptureWindow(ctl)
    win.show()
    win.tabs["image"].setChecked(True)
    ctl.last_capture = {"mode": "region", "rect": QRect(0, 0, 10, 10), "hwnd": 0}
    win.selection.setCurrentIndex(win.selection.findData("repeat"))
    assert win.toggles["cursor"].isEnabled()
    for last in ("menu", "multiarea", "freehand"):
        ctl.last_capture = {"mode": last, "rect": QRect(0, 0, 10, 10), "hwnd": 0}
        win._refresh_way()
        assert not win.toggles["cursor"].isEnabled(), last
    win.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_the_corners_of_a_windows_11_menu_are_clear_and_the_rest_is_the_screen(monkeypatch):
    import capture

    monkeypatch.setattr(capture, "windows_11", lambda: True)
    img = noise_image(200, 200, seed=4)
    out, where = capture.menu_picture(img, QRect(0, 0, 200, 200), [Window(1, "", QRect(20, 20, 100, 120))])
    assert QColor.fromRgba(out.pixel(0, 0)).alpha() == 0 and QColor.fromRgba(out.pixel(99, 0)).alpha() == 0 and QColor.fromRgba(out.pixel(0, 119)).alpha() == 0
    assert out.pixel(50, 60) == img.pixel(70, 80) and out.pixel(8, 8) == img.pixel(28, 28) and QColor.fromRgba(out.pixel(50, 0)).alpha() == 255
    monkeypatch.setattr(capture, "windows_11", lambda: False)
    square, _w = capture.menu_picture(img, QRect(0, 0, 200, 200), [Window(1, "", QRect(20, 20, 100, 120))])
    assert square.pixel(0, 0) == img.pixel(20, 20)


def test_the_frame_of_a_menu_is_the_dwm_frame_and_the_plain_rectangle_when_dwm_will_not_say():
    import capture

    class Dwm:
        def __init__(self, ok):
            self.ok = ok

        def DwmGetWindowAttribute(self, hwnd, attr, ref, size):
            assert attr == 9
            if self.ok:
                o = ref._obj
                o.left, o.top, o.right, o.bottom = 11, 22, 111, 222
            return 0 if self.ok else 0x80070006

    class Unsigned32:
        def __init__(self, ok=True):
            self.ok = ok

        def GetWindowRect(self, hwnd, ref):
            o = ref._obj
            o.left, o.top, o.right, o.bottom = 10, 20, 130, 240
            return 1 if self.ok else 0

    assert capture.frame_bounds(Unsigned32(), Dwm(True), 5) == QRect(11, 22, 100, 200)
    assert capture.frame_bounds(Unsigned32(), Dwm(False), 5) == QRect(10, 20, 120, 220)
    assert capture.frame_bounds(Unsigned32(False), Dwm(False), 5) is None


def test_ctrl_and_pause_is_registered_as_ctrl_break_because_that_is_what_the_keyboard_sends():
    assert hotkeys.parse("Ctrl+Shift+Pause") == (hotkeys.MOD_CONTROL | hotkeys.MOD_SHIFT, 0x03)
    assert hotkeys.parse("Shift+Pause") == (hotkeys.MOD_SHIFT, 0x13) and hotkeys.parse("Pause")[1] == 0x13
    assert hotkeys.describe(*hotkeys.parse("Ctrl+Shift+Pause")) == "Ctrl+Shift+Pause" and hotkeys.same("ctrl+shift+pause", "Shift+Ctrl+Pause")
    assert hotkeys.parse(store.DEFAULT_SETTINGS["hotkeys"]["menu"])[1] not in (0x13, 0x03), "(the default is a key with no such trap)"
    assert hotkeys.parse("Ctrl+ScrollLock") == hotkeys.parse("Ctrl+Pause") == (hotkeys.MOD_CONTROL, 0x03) and hotkeys.same("Ctrl+Shift+ScrollLock", "Ctrl+Shift+Pause")
    assert hotkeys.parse("Shift+ScrollLock") == (hotkeys.MOD_SHIFT, 0x91), "(without Ctrl it is ScrollLock)"
    assert store.FALLBACK_HOTKEYS["menu"] == "Ctrl+Shift+Pause"


def test_another_program_holding_the_menu_key_does_not_make_the_fallback_take_a_key_the_person_gave(monkeypatch):
    held = []

    def register(mods, key, hwnd=None, ident=0x5AFE):
        held.append((mods, key))
        return 1409 if (mods, key) == hotkeys.parse(store.DEFAULT_SETTINGS["hotkeys"]["menu"]) else 0  # (another program has the menu key)

    monkeypatch.setattr(hotkeys, "_register", register)
    ctl = appmod.Controller(grab=lambda: (SCREEN.copy(), QRect(0, 0, 800, 600)), windows=lambda own=(): [], menus=World(), use_tray=False, register_keys=True)
    ctl.settings["hotkeys"]["text"] = store.FALLBACK_HOTKEYS["menu"]  # the person gave the menu's fallback to the words way
    ctl.apply_hotkeys()
    assert ctl.held("text") == store.FALLBACK_HOTKEYS["menu"] and "menu" not in ctl.hk.specs
    assert any("Capture an open menu" in p for p in ctl.problems) and not any("text" in p.lower() and "Another program" in p for p in ctl.problems)


def test_a_menu_preset_with_alt_in_its_key_gets_the_notice_too(monkeypatch):
    ctl = make(World())
    ctl.settings["presets"] = [{"name": "Menu shot", "mode": "menu", "delay": 0, "effects": [], "output": "editor", "hotkey": "Ctrl+Alt+M"}]
    ctl.apply_hotkeys()
    assert any("Menu shot" in n and "closes an open menu" in n for n in ctl.notices)
    ctl.settings["presets"] = [{"name": "Area shot", "mode": "region", "delay": 0, "effects": [], "output": "editor", "hotkey": "Ctrl+Alt+M"}]
    ctl.apply_hotkeys()
    assert not any("closes an open menu" in n for n in ctl.notices)


def test_a_preset_named_like_an_action_cannot_keep_the_default_from_taking_its_key_either_way():
    ctl = make(World())
    ctl.settings["presets"] = [{"name": "Capture an open menu", "mode": "region", "delay": 0, "effects": [], "output": "editor", "hotkey": store.DEFAULT_SETTINGS["hotkeys"]["menu"]}]
    ctl.apply_hotkeys()
    assert ctl.held("menu") == store.FALLBACK_HOTKEYS["menu"] and ctl.problems == []


def test_the_same_as_last_time_after_a_menu_also_waits_three_seconds_from_a_button(monkeypatch):
    delays = []
    monkeypatch.setattr(appmod.QTimer, "singleShot", staticmethod(lambda ms, fn: delays.append(ms)))
    ctl = make(World())
    ctl.last_capture = {"mode": "menu", "rect": QRect(0, 0, 10, 10)}
    ctl.start("repeat")
    assert delays == [3000]
    ctl._busy = False
    ctl.start("repeat", None, True)
    assert delays[-1] == 150
    ctl._busy = False
    ctl.last_capture = {"mode": "region", "rect": QRect(0, 0, 10, 10)}
    ctl.start("repeat")
    assert delays[-1] == 150
    ctl._busy = False


def test_the_corners_of_a_windows_11_menu_grow_with_the_screens_scale(monkeypatch):
    import capture

    monkeypatch.setattr(capture, "windows_11", lambda: True)
    img = noise_image(400, 400, seed=5)
    monkeypatch.setattr(capture, "screens_logical", lambda: [(QRect(0, 0, 400, 400), 1.0)])
    one, _w = capture.menu_picture(img, QRect(0, 0, 400, 400), [Window(1, "", QRect(20, 20, 200, 200))])
    monkeypatch.setattr(capture, "screens_logical", lambda: [(QRect(0, 0, 267, 267), 1.5)])
    one_half, _w = capture.menu_picture(img, QRect(0, 0, 400, 400), [Window(1, "", QRect(20, 20, 200, 200))])
    clear = lambda im: sum(1 for y in range(30) for x in range(30) if QColor.fromRgba(im.pixel(x, y)).alpha() < 128)
    assert clear(one_half) > clear(one) * 1.8, "(12 px against 8: about 2.25 times the clear corner)"

