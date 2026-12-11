from conftest import as_static
import safetext
"""Up to 60 capture presets: the limit, the saved file, the hotkey names, the capture window's Presets menu and the tray menu, the Settings checks."""
import json
import os

import pytest
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox

import app as appmod
import capturewindow as cw
import hotkeys
import presetdialogs
import presets
import store
from conftest import noise_image  # noqa: F401


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


def keys():
    """Sixty different combinations: Ctrl+Alt+Shift with each letter, digit and F key."""
    out = [f"Ctrl+Alt+Shift+{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"] + [f"Ctrl+Alt+Shift+F{i}" for i in range(1, 25)]
    assert len(out) == 60 and len({hotkeys.parse(k) for k in out}) == 60
    return out


def sixty(with_keys=True):
    return [presets.clean({"name": f"Preset number {i + 1}", "mode": "screen", "hotkey": k if with_keys else ""}) for i, k in enumerate(keys())]


def make(items=()):
    ctl = appmod.Controller(grab=lambda: None, windows=lambda own=(): [], use_tray=False, register_keys=False)
    ctl.settings["presets"] = list(items)
    return ctl


# ---- the limit ----
def test_the_limit_is_sixty_and_a_longer_list_is_cut_to_it():
    assert presets.MAX_PRESETS == 60
    assert len(presets.clean_list([{}] * 100)) == 60 and len(presets.clean_list([{"name": str(i)} for i in range(59)])) == 59


def test_sixty_of_the_largest_presets_are_kept_in_the_settings_file_and_read_back():
    big = [presets.clean({"name": "N" * 30, "mode": "panorama", "delay": 30, "effects": list(presets.EFFECT_CHOICES), "output": "file", "hotkey": "Ctrl+Alt+Shift+F" + str(i % 9 + 1) + " " * 20})
           for i in range(60)]
    s = store.load_settings()
    s["presets"] = big
    store.save_settings(s)
    size = os.path.getsize(os.path.join(store.home(), "settings.json"))
    assert size < 100_000 // 2  # (the settings reader refuses a file over 100,000 bytes: this must stay well under it)
    assert store.load_settings()["presets"] == big
    s["presets"] = big + big
    store.save_settings(s)
    assert len(store.load_settings()["presets"]) == 60


def test_a_settings_file_with_a_hundred_presets_loads_the_first_sixty():
    home = store.home()
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, "settings.json"), "w") as f:
        json.dump({"version": 1, "presets": [{"name": f"Name{i}"} for i in range(100)]}, f)
    got = store.load_settings()["presets"]
    assert len(got) == 60 and got[0]["name"] == "Name0" and got[59]["name"] == "Name59"


def test_the_hotkey_names_run_from_preset1_to_preset60_and_each_is_held_and_starts_its_preset():
    assert presets.hotkey_name(0) == "preset1" and presets.hotkey_name(59) == "preset60"
    ctl = make(sixty())
    ctl.apply_hotkeys()
    assert ctl.problems == [] and ctl.notices == []
    for i, k in enumerate(keys()):
        assert ctl.held(presets.hotkey_name(i)) == k and ctl.preset(presets.hotkey_name(i))["name"] == f"Preset number {i + 1}"
    assert ctl.preset("preset61") is None and ctl.preset("preset0") is None
    assert len([n for n, _l in ctl.all_actions() if n.startswith("preset")]) == 60
    started = []
    ctl.start = lambda mode, preset=None, from_key=False: started.append(preset["name"]) or True
    ctl._hotkey("preset60")
    ctl._hotkey("preset1")
    assert started == ["Preset number 60", "Preset number 1"]


def test_applying_the_keys_again_and_again_reuses_the_same_numbers_with_sixty_presets():
    ctl = make(sixty())
    ctl.apply_hotkeys()
    first = dict(ctl.hk.ids)
    for _ in range(5):
        ctl.apply_hotkeys()
    assert ctl.hk.ids == first and max(ctl.hk.ids) < 0x6000 + 100  # (numbers are 0x6000 and up, and never run towards the end of what Windows takes)


def test_two_presets_with_one_hotkey_are_reported_by_name_at_start_and_the_first_keeps_it(monkeypatch):
    items = sixty()
    items[40]["hotkey"] = items[3]["hotkey"]
    ctl = make(items)
    real = hotkeys.check

    def check(spec, own=None):  # (Windows: the second one to ask for a combination is refused)
        if hotkeys.same(spec, items[3]["hotkey"]) and any(hotkeys.same(s, spec) for s in ctl.hk.specs.values()):
            return False, "Another program already uses it."
        return real(spec, own)

    monkeypatch.setattr(hotkeys, "check", check)
    ctl.apply_hotkeys()
    assert ctl.held("preset4") == keys()[3] and "preset41" not in ctl.hk.specs
    assert len(ctl.problems) == 1 and "Preset number 41" in ctl.problems[0]


# ---- the menus ----
def test_a_menu_plan_lists_twelve_directly_and_pages_the_rest():
    assert presets.menu_plan(0) == (0, []) and presets.menu_plan(5) == (5, []) and presets.menu_plan(12) == (12, []) and presets.menu_plan(-3) == (0, [])
    assert presets.menu_plan(13) == (12, [("More presets", 12, 13)]) and presets.menu_plan(24) == (12, [("More presets", 12, 24)])
    direct, pages = presets.menu_plan(25)
    assert direct == 12 and pages == [("Presets 13 to 24", 12, 24), ("Presets 25 to 25", 24, 25)]
    direct, pages = presets.menu_plan(60)
    assert direct == 12 and [t for t, _a, _b in pages] == ["Presets 13 to 24", "Presets 25 to 36", "Presets 37 to 48", "Presets 49 to 60"]
    assert [b - a for _t, a, b in pages] == [12, 12, 12, 12] and pages[0][1] == 12 and pages[-1][2] == 60
    covered = list(range(direct)) + [i for _t, a, b in pages for i in range(a, b)]
    assert covered == list(range(60))  # (every preset is somewhere, once)


def window(monkeypatch, items):
    ctl = make(items)
    starts = []
    monkeypatch.setattr(ctl, "start", lambda mode, preset=None, from_key=False: (starts.append(preset["name"] if preset else mode), True)[1])
    win = cw.CaptureWindow(ctl)
    return ctl, win, starts


def names_of(menu):
    return [a.text().split("\t")[0] for a in menu.actions() if a.text() and not a.menu()]


def test_up_to_twelve_presets_are_in_the_menu_itself_as_before(monkeypatch):
    for n in (0, 1, 12):
        ctl, win, _s = window(monkeypatch, sixty(False)[:n])
        win.presets_button.menu().aboutToShow.emit()
        acts = win.presets_button.menu().actions()
        assert not any(a.menu() for a in acts)
        assert [a.text() for a in acts][-2:] == ["Save these choices as a preset…", "Change presets…"]
        assert len(names_of(win.presets_button.menu())) == (n if n else 1) + 2
        win.close()


def test_the_menu_pages_the_presets_beyond_twelve_and_each_still_starts_its_own(monkeypatch):
    ctl, win, starts = window(monkeypatch, sixty(False))
    menu = win.presets_button.menu()
    menu.aboutToShow.emit()
    acts = menu.actions()
    direct = [a for a in acts if not a.menu() and not a.isSeparator()]
    assert [a.text() for a in direct][:12] == [f"Preset number {i}" for i in range(1, 13)] and [a.text() for a in direct][-2:] == ["Save these choices as a preset…", "Change presets…"]
    assert len(direct) == 14
    more = next(a for a in acts if a.menu())
    assert more.text() == "More presets"
    pages = [a for a in more.menu().actions() if a.menu()]
    assert [a.text() for a in pages] == ["Presets 13 to 24", "Presets 25 to 36", "Presets 37 to 48", "Presets 49 to 60"]
    assert all(len(a.menu().actions()) == 12 for a in pages)
    pages[3].menu().actions()[11].trigger()
    pages[0].menu().actions()[0].trigger()
    direct[11].trigger()
    assert starts == ["Preset number 60", "Preset number 13", "Preset number 12"]
    win.close()


def test_one_page_of_extra_presets_is_listed_in_more_presets_itself(monkeypatch):
    ctl, win, starts = window(monkeypatch, sixty(False)[:20])
    win.presets_button.menu().aboutToShow.emit()
    more = next(a for a in win.presets_button.menu().actions() if a.menu())
    assert more.text() == "More presets" and [a.text() for a in more.menu().actions()] == [f"Preset number {i}" for i in range(13, 21)]
    more.menu().actions()[7].trigger()
    assert starts == ["Preset number 20"]
    win.close()


def test_a_hotkey_and_an_ampersand_are_shown_in_the_paged_menu_too(monkeypatch):
    items = sixty()
    items[30] = presets.clean({"name": "A & B", "mode": "screen", "hotkey": "Ctrl+Alt+Shift+F20"})
    ctl, win, _s = window(monkeypatch, items)
    win.presets_button.menu().aboutToShow.emit()
    more = next(a for a in win.presets_button.menu().actions() if a.menu())
    page = more.menu().actions()[1].menu()  # presets 25 to 36
    assert page.actions()[6].text() == "A && B\tCtrl+Alt+Shift+F20"
    win.close()


def test_saving_a_new_preset_works_until_there_are_sixty_and_then_says_so(monkeypatch):
    ctl, win, _s = window(monkeypatch, sixty(False)[:59])
    monkeypatch.setattr(cw.QInputDialog, "getText", staticmethod(lambda *a, **k: ("Last one", True)))
    win.selection.setCurrentIndex(win.selection.findData("screen"))
    win.save_as_preset()
    assert len(store.load_settings()["presets"]) == 60 and ctl.settings["presets"][-1]["name"] == "Last one"
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    win.save_as_preset()
    assert told == ["There are already 60 presets. Remove one in Settings first."] and len(ctl.settings["presets"]) == 60
    win.close()


def test_the_tray_menu_lists_the_actions_then_twelve_presets_and_pages_the_rest():
    ctl = make(sixty())
    ctl._make_tray()
    try:
        acts = ctl._menu.actions()
        plain = [a for a in acts if not a.menu() and not a.isSeparator()]
        n_actions = len(appmod.ACTIONS)
        assert [a.text().split("\t")[0] for a in plain][n_actions:n_actions + 12] == [f"Preset: Preset number {i}" for i in range(1, 13)]
        assert plain[n_actions].text() == "Preset: Preset number 1\tCtrl+Alt+Shift+A"
        assert len(plain) == n_actions + 12 + 5 and sum(1 for a in acts if a.menu()) == 1
        more = next(a for a in acts if a.menu())
        assert more.text() == "More presets" and [a.text() for a in more.menu().actions()] == ["Presets 13 to 24", "Presets 25 to 36", "Presets 37 to 48", "Presets 49 to 60"]
        started = []
        ctl.start = lambda mode, preset=None, from_key=False: started.append((preset["name"], from_key)) or True
        more.menu().actions()[3].menu().actions()[11].trigger()
        plain[n_actions].trigger()
        assert started == [("Preset number 60", False), ("Preset number 1", False)]  # (from the tray: the program in front is not the one being captured)
        assert [a.text() for a in acts if not a.isSeparator()][-5:] == ["Capture window…", "Sidenote Editor…", "Recordings…", "Settings…", "Quit"]
    finally:
        ctl.tray.hide()
        ctl.tray.deleteLater()
        ctl.tray = None


def test_one_page_of_extra_presets_is_listed_in_the_tray_more_presets_itself():
    ctl = make(sixty()[:20])
    ctl._make_tray()
    try:
        more = next(a for a in ctl._menu.actions() if a.menu())
        assert more.text() == "More presets" and not any(a.menu() for a in more.menu().actions())
        assert [a.text().split("\t")[0] for a in more.menu().actions()] == [f"Preset: Preset number {i}" for i in range(13, 21)]
    finally:
        ctl.tray.hide()
        ctl.tray.deleteLater()
        ctl.tray = None


def test_a_few_presets_keep_the_tray_menu_as_it_was():
    ctl = make(sixty()[:3])
    ctl._make_tray()
    try:
        assert not any(a.menu() for a in ctl._menu.actions())
        assert [a.text().split("\t")[0] for a in ctl._menu.actions() if "Preset:" in a.text()] == ["Preset: Preset number 1", "Preset: Preset number 2", "Preset: Preset number 3"]
    finally:
        ctl.tray.hide()
        ctl.tray.deleteLater()
        ctl.tray = None


# ---- the Settings window ----
def test_the_preset_window_holds_sixty_and_stops_adding_at_sixty(qapp):
    d = presetdialogs.PresetsDialog(sixty(False)[:58], [])
    d.add()
    assert len(d.items) == 59 and d.add_btn.isEnabled() and d.list.count() == 59
    d.add()
    d.add()
    assert len(d.items) == 60 and d.list.count() == 60 and not d.add_btn.isEnabled() and d.items[-1]["name"] == "Preset 60"
    d.list.setCurrentRow(59)
    d.remove()
    assert len(d.items) == 59 and d.add_btn.isEnabled()
    assert len(presetdialogs.PresetsDialog([{}] * 100, []).items) == 60


def test_a_clash_between_presets_far_apart_in_the_list_is_found_and_the_list_of_problems_stays_short(qapp):
    items = sixty()
    d = presetdialogs.PresetsDialog(items, ["Ctrl+Alt+Shift+Z"])
    ok = d.buttons.button(QDialogButtonBox.Ok)
    assert not ok.isEnabled() and "Preset number 26" in d.note.text() and "already used" in d.note.text()  # (preset 26 has Ctrl+Alt+Shift+Z: an action has it)
    d = presetdialogs.PresetsDialog(items, [])
    assert d.buttons.button(QDialogButtonBox.Ok).isEnabled()
    d.list.setCurrentRow(55)
    d.hotkey.setText(items[2]["hotkey"].lower())
    assert not d.buttons.button(QDialogButtonBox.Ok).isEnabled() and "Preset number 56" in d.note.text()
    for i in range(60):  # every preset the same hotkey: sixty problems, but the note stays a few lines long
        d.list.setCurrentRow(i)
        d.hotkey.setText("Ctrl+Alt+Shift+Q")
    lines = d.note.text().splitlines()
    assert len(lines) == presetdialogs.MAX_SHOWN_PROBLEMS + 1 and lines[-1] == "…and 53 more." and not d.buttons.button(QDialogButtonBox.Ok).isEnabled()  # (59 problems: six shown)
    few = presetdialogs.PresetsDialog([presets.clean({"name": f"P{i}", "hotkey": "Ctrl+Alt+Shift+Q"}) for i in range(7)], [])  # six problems: all shown, nothing "more"
    assert len(few.note.text().splitlines()) == 6 and "more" not in few.note.text()


def test_settings_refuses_a_built_in_key_that_one_of_sixty_presets_already_has(qapp, monkeypatch):
    s = store.load_settings()
    s["presets"] = sixty()
    hk = hotkeys.Hotkeys(lambda n: None)
    dlg = appmod.SettingsDialog(s, hk)
    ok = dlg.buttons.button(QDialogButtonBox.Ok)
    assert len(dlg.presets) == 60
    monkeypatch.setattr(hotkeys, "check", lambda spec, own=None: (True, ""))
    dlg.fields["region"].setText(keys()[59].lower())  # the last preset's
    assert not ok.isEnabled() and appmod.DUPLICATE_NOTE in dlg.notes["region"].text()
    dlg.fields["region"].setText("PrintScreen")
    assert ok.isEnabled()
    assert dlg.result_settings()["presets"] == s["presets"]
    dlg.close()
