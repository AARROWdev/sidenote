from conftest import as_static
import safetext
"""Capture presets: the data is made safe, the dialog catches clashes, and a preset's capture goes where it says with its effects on."""
import json
import os

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QDialog, QMessageBox

import app as appmod
import hotkeys
import presetdialogs
import presets
import store
from capture import Window
from conftest import noise_image


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


FAKE = (noise_image(400, 300, seed=5), QRect(0, 0, 400, 300))


def make(settings=None):
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False)
    ctl.settings.update(settings or {})
    return ctl


def test_a_preset_is_cleaned_whatever_the_file_held():
    assert presets.clean("nope") is None and presets.clean(None) is None
    p = presets.clean({"name": "  My   preset " + "x" * 80, "mode": "hack", "delay": 999, "effects": ["shadow", "evil", "border", "border"],
                       "output": "everywhere", "hotkey": "Ctrl+Shift+1"})
    assert p["mode"] == "region" and p["delay"] == 30 and p["output"] == "editor" and p["effects"] == ["border", "shadow"]
    assert len(p["name"]) == presets.MAX_NAME and p["name"].startswith("My preset") and p["hotkey"] == "Ctrl+Shift+1"
    assert presets.clean({"delay": True, "hotkey": "x" * 90})["delay"] == 0 and presets.clean({"hotkey": "x" * 90})["hotkey"] == ""
    assert len(presets.clean_list([{}] * 100)) == presets.MAX_PRESETS and presets.clean_list("x") == []


def test_effects_apply_in_a_fixed_order_whatever_order_they_were_ticked_in():
    calls = [n for n, _ in presets.effect_calls({"effects": ["shadow", "border", "grayscale"]})]
    assert calls == ["grayscale", "border", "shadow"]


def test_presets_are_read_back_from_the_settings_file_made_safe(tmp_path):
    home = store.home()
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, "settings.json"), "w") as f:
        json.dump({"version": 1, "presets": [{"name": "A", "mode": "screen", "output": "clipboard"}, 5, {"mode": "bad"}]}, f)
    got = store.load_settings()["presets"]
    assert [p["name"] for p in got] == ["A", "Preset"] and got[0]["mode"] == "screen" and got[1]["mode"] == "region"
    store.save_settings({**store.load_settings(), "presets": [presets.blank(1)]})
    assert store.load_settings()["presets"][0]["name"] == "Preset 1"


def test_the_dialog_adds_edits_removes_and_refuses_clashing_hotkeys(qapp):
    d = presetdialogs.PresetsDialog([], ["PrintScreen", "Ctrl+PrintScreen"])
    d.add()
    d.add()
    assert len(d.items) == 2 and d.list.count() == 2
    d.list.setCurrentRow(0)
    d.name.setText("Docs")
    d.mode.setCurrentIndex(d.mode.findData("window"))
    d.output.setCurrentIndex(d.output.findData("clipboard"))
    d.effects["border"].setChecked(True)
    d.hotkey.setText("Ctrl+Shift+1")
    assert d.items[0] == {"name": "Docs", "mode": "window", "delay": 0, "effects": ["border"], "output": "clipboard", "hotkey": "Ctrl+Shift+1"}
    from PySide6.QtWidgets import QDialogButtonBox as B

    ok = d.buttons.button(B.Ok)
    assert ok.isEnabled()
    d.list.setCurrentRow(1)
    d.hotkey.setText("ctrl+shift+1")  # the same as the first
    assert not ok.isEnabled() and "already used" in d.note.text()
    d.hotkey.setText("PrintScreen")  # a built-in action's
    assert not ok.isEnabled()
    d.hotkey.setText("Q")  # not allowed on its own
    assert not ok.isEnabled()
    d.hotkey.setText("")
    assert ok.isEnabled()
    d.remove()
    assert len(d.items) == 1 and [p["name"] for p in d.result_presets()] == ["Docs"]
    for _ in range(presets.MAX_PRESETS):
        d.add()
    assert len(d.items) == presets.MAX_PRESETS and not d.add_btn.isEnabled()


def test_a_preset_hotkey_is_held_and_starts_its_preset():
    held = {}
    ctl = make({"presets": [{"name": "One", "mode": "screen", "delay": 0, "effects": [], "output": "editor", "hotkey": "Ctrl+Shift+1"}]})
    ctl.apply_hotkeys()
    assert ctl.held("preset1") == "Ctrl+Shift+1" and ctl.held("region")
    started = []
    ctl.start = lambda mode, preset=None, from_key=False: started.append((mode, preset and preset["name"])) or True
    ctl._hotkey("preset1")
    ctl._hotkey("region")
    assert started == [("screen", "One"), ("region", None)]
    assert [n for n, _ in ctl.all_actions()][-1] == "preset1"
    assert ctl.preset("preset9") is None


def test_a_preset_with_effects_saves_the_picture_with_them_and_never_without(tmp_path):
    (tmp_path / "pics").mkdir()
    ctl = make({"open_editor_after_capture": False, "save_folder": str(tmp_path / "pics"),
                "presets": [{"name": "Shot", "mode": "screen", "delay": 0, "effects": ["grayscale", "border"], "output": "file", "hotkey": ""}]})
    ctl.start(ctl.preset("preset1")["mode"], ctl.preset("preset1"))
    from test_app import settle

    settle(900)
    files = os.listdir(tmp_path / "pics")
    assert len(files) == 1 and files[0].endswith(".png") and "Sidenote" in files[0]
    from PySide6.QtGui import QImage

    out = QImage(str(tmp_path / "pics" / files[0]))
    assert out.width() >= 400 and out.pixelColor(0, 0).red() == out.pixelColor(0, 0).green()  # gray, and the border made it wider or kept it
    entry = store.entries()[0]
    kept = store.load(entry["id"])
    c = kept.base.pixelColor(100, 100)
    assert c.red() == c.green() == c.blue()  # the library holds the effect too, never the unchanged picture
    assert ctl._preset is None and not ctl._busy


def test_a_preset_can_copy_to_the_clipboard_instead_of_opening_the_editor():
    from PySide6.QtWidgets import QApplication

    ctl = make({"open_editor_after_capture": True,
                "presets": [{"name": "Clip", "mode": "screen", "delay": 0, "effects": [], "output": "clipboard", "hotkey": ""}]})
    QApplication.clipboard().clear()
    ctl.start("screen", ctl.preset("preset1"))
    from test_app import settle

    settle(900)
    assert not ctl.editors and ctl.last_sent == "Copied to the clipboard."
    assert not QApplication.clipboard().image().isNull()


def test_a_canceled_preset_does_not_color_the_next_ordinary_capture():
    ctl = make({"open_editor_after_capture": False,
                "presets": [{"name": "Gray", "mode": "screen", "delay": 0, "effects": ["grayscale"], "output": "file", "hotkey": ""}]})
    ctl._preset = ctl.preset("preset1")  # a preset that was started and then abandoned
    ctl.start("screen")  # an ordinary start forgets it
    from test_app import settle

    settle(900)
    kept = store.load(store.entries()[0]["id"])
    colors = {(kept.base.pixelColor(x, 50).red() == kept.base.pixelColor(x, 50).green()) for x in range(0, 200, 5)}
    assert False in colors  # noise in color: not turned gray


def test_the_settings_dialog_carries_the_presets_through(monkeypatch):
    ctl = make({"presets": [presets.blank(1)]})
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk)
    assert dlg.result_settings()["presets"][0]["name"] == "Preset 1"
    new = [dict(presets.blank(2), name="Two")]
    monkeypatch.setattr(presetdialogs.PresetsDialog, "exec", lambda self: QDialog.Accepted)
    monkeypatch.setattr(presetdialogs.PresetsDialog, "result_presets", lambda self: new)
    dlg._presets()
    assert dlg.result_settings()["presets"] == new


def test_test_mode_refuses_to_write_a_picture_outside_the_temporary_folders(tmp_path):
    import export
    from document import Document

    doc = Document(noise_image(10, 10))
    export.save_image(doc, str(tmp_path / "fine.png"))
    with pytest.raises(OSError, match="refused in test mode"):
        export.save_image(doc, os.path.join(os.path.expanduser("~"), "Pictures", "never.png"))
    assert not os.path.exists(os.path.join(os.path.expanduser("~"), "Pictures", "never.png"))


def test_a_scrolling_preset_applies_its_effects_and_its_output(tmp_path, monkeypatch):
    from scrolling import ScrollRun

    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    (tmp_path / "pics").mkdir()
    ctl = make({"open_editor_after_capture": True, "save_folder": str(tmp_path / "pics"),
                "presets": [{"name": "S", "mode": "scroll", "delay": 0, "effects": ["grayscale"], "output": "file", "hotkey": ""}]})
    ctl._preset = ctl.preset("preset1")  # (what start() leaves for the scrolling flow)
    run = ScrollRun(lambda: noise_image(100, 80), lambda: None)
    run.frames.append(noise_image(100, 80))
    run.done, run.reason = True, "end"
    ctl._finish_scroll(run)
    from test_app import settle

    settle(900)
    files = os.listdir(tmp_path / "pics")
    assert len(files) == 1 and not ctl.editors  # saved as a file, not opened in the editor
    kept = store.load(store.entries()[0]["id"])
    c = kept.base.pixelColor(40, 40)
    assert c.red() == c.green() == c.blue()  # the effect is in the library copy too
    assert ctl._preset is None and ctl._join_preset is None


def test_a_capture_started_from_the_tray_or_library_is_not_tagged_with_the_shell(monkeypatch):
    ctl = make({"open_editor_after_capture": False})
    monkeypatch.setattr(ctl, "_app_name", lambda hwnd=0: "explorer")
    from test_app import settle

    ctl.start("screen")  # from the Library or the tray: no key was pressed
    settle(900)
    assert store.entries()[0]["app"] == ""
    ctl._hotkey("screen")  # a key press: the program in front is the one captured
    settle(900)
    assert sorted(e["app"] for e in store.entries()) == ["", "explorer"]


def test_a_built_in_key_that_a_preset_already_holds_is_refused_in_settings():
    from PySide6.QtWidgets import QDialogButtonBox

    ctl = make({"presets": [dict(presets.blank(1), hotkey="Ctrl+Shift+1")]})
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk)
    ok = dlg.buttons.button(QDialogButtonBox.Ok)
    assert ok.isEnabled()
    dlg.fields["screen"].setText("ctrl+shift+1")
    assert not ok.isEnabled() and "preset" in dlg.notes["screen"].text()
    dlg.fields["screen"].setText("Ctrl+PrintScreen")
    assert ok.isEnabled()
