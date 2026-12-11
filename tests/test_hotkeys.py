"""The hotkey rules. The real-Windows tests use Ctrl+Alt+Shift+F22/F23, which no program uses, and release them at once."""
import sys

import os

import pytest

import hotkeys
from hotkeys import HotkeyError, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, check, describe, parse

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
# These register a real combination for a moment in the developer's own session: only when asked for (SIDENOTE_REAL_WINDOWS=1).
real_keys = pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("SIDENOTE_REAL_WINDOWS"),
                               reason="registers a real hotkey: set SIDENOTE_REAL_WINDOWS=1")
RARE = "Ctrl+Alt+Shift+F22"


def test_parsing_gives_modifiers_and_key():
    assert parse("Ctrl+Alt+S") == (MOD_CONTROL | MOD_ALT, ord("S"))
    assert parse("ctrl + shift + 4") == (MOD_CONTROL | MOD_SHIFT, ord("4"))
    assert parse("F9") == (0, 0x78)
    assert parse("Win+Shift+F12") == (MOD_WIN | MOD_SHIFT, 0x7B)
    assert parse("PrintScreen") == (0, 0x2C)
    assert parse("Ctrl+PrtSc") == (MOD_CONTROL, 0x2C)


@pytest.mark.parametrize("bad", ["", "+", "Ctrl", "Ctrl+Alt", "S", "5", "Ctrl+A+B", "Ctrl+Hyper", "Ctrl+F25", "Ctrl+é", "Ctrl+Alt+Del!"])
def test_unusable_combinations_are_refused_with_a_reason(bad):
    with pytest.raises(HotkeyError) as e:
        parse(bad)
    assert str(e.value)


def test_describe_round_trips():
    for spec in ("Ctrl+Alt+S", "Ctrl+Shift+F9", "Win+Shift+4", "Alt+PrintScreen", "Ctrl+Space"):
        assert parse(describe(*parse(spec))) == parse(spec)


def test_every_named_key_is_written_back_by_name():
    for name, code in hotkeys._NAMED.items():
        text = describe(hotkeys.MOD_CONTROL, code)
        assert text.startswith("Ctrl+") and len(text) > len("Ctrl+") + 1, (name, text)  # not a stray character such as "Ctrl+%"
        assert parse(text) == (hotkeys.MOD_CONTROL, 0x03 if code in (0x13, 0x91) else code)  # (with Ctrl held, Pause and ScrollLock are VK_CANCEL)


def test_windows_own_and_editing_keys_are_refused():
    for spec in ("Win+Shift+S", "Ctrl+C", "Ctrl+V", "Alt+Tab", "Alt+F4"):
        ok, msg = check(spec)
        assert not ok and msg, spec


def test_printscreen_is_refused_while_snagit_runs(monkeypatch):
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: {"explorer.exe", "snagitcapture.exe"})
    ok, msg = check("PrintScreen")
    assert not ok and "capture tool" in msg


def test_printscreen_is_warned_about_while_snagit_is_installed(monkeypatch):
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: {"explorer.exe"})
    monkeypatch.setattr(hotkeys, "capture_tool_installed", lambda: True)
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    ok, msg = check("PrintScreen")
    assert ok and "capture tool" in msg


def test_other_keys_do_not_care_about_snagit(monkeypatch):
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: {"snagitcapture.exe"})
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    assert check("Ctrl+Alt+S") == (True, "")


@real_keys
def test_a_free_combination_is_accepted_and_released_again():
    assert check(RARE) == (True, "")
    assert check(RARE) == (True, "")  # it was released, so a second check still finds it free


@real_keys
def test_a_combination_that_is_taken_is_reported_as_a_clash():
    mods, key = parse(RARE)
    assert hotkeys._register(mods, key, None, 0x7001) == 0  # "another program" holds it
    try:
        ok, msg = check(RARE)
        assert not ok and "Another program" in msg and "F22" in msg
        assert check(RARE, own=RARE) == (True, "")  # re-checking our own current setting is not a clash
    finally:
        hotkeys._unregister(None, 0x7001)


@windows_only
def test_the_snagit_process_list_comes_from_windows():
    names = hotkeys.running_process_names()
    assert names and all(n == n.lower() for n in names)


@real_keys
def test_holding_changing_and_releasing_a_combination_with_real_windows():
    seen = []
    h = hotkeys.Hotkeys(seen.append)
    try:
        assert h.set("capture", RARE)[0]
        assert h.specs == {"capture": RARE} and len(h.ids) == 1
        assert not check(RARE)[0]  # held by us now: a second holder is refused
        assert h.set("capture", "Ctrl+Alt+Shift+F23")[0]
        assert check(RARE)[0]  # the old one was let go
        ok, msg = h.set("capture", "Win+Shift+S")  # refused: the old one stays
        assert not ok and h.specs["capture"] == "Ctrl+Alt+Shift+F23"
        h.pressed("capture")
        assert seen == ["capture"]
    finally:
        h.clear()
    assert check("Ctrl+Alt+Shift+F23")[0] and not h.specs and not h.ids


def test_a_failing_handler_does_not_break_the_next_press():
    calls = []

    def cb(name):
        calls.append(name)
        raise RuntimeError("boom")

    h = hotkeys.Hotkeys(cb)
    h.pressed("a")
    h.pressed("b")
    assert calls == ["a", "b"]



@pytest.mark.parametrize("odd", ["F²", "F٣", "Ctrl+F¹", "F１"])
def test_digits_that_are_not_plain_ones_are_refused_not_a_crash(odd):
    with pytest.raises(HotkeyError):
        parse(odd)
    ok, msg = check(odd)
    assert not ok and msg


def test_a_combination_already_held_is_never_a_clash_with_itself_even_when_snagit_starts(monkeypatch):
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: {"snagitcapture.exe"})
    assert check("PrintScreen", own="PrintScreen") == (True, "")
    assert check("printscreen", own="PrtSc") == (True, "")  # another spelling of the same combination


def test_windows_is_asked_before_the_snagit_note_so_a_real_clash_is_reported(monkeypatch):
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: {"explorer.exe"})
    monkeypatch.setattr(hotkeys, "capture_tool_installed", lambda: True)
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED)
    monkeypatch.setattr(hotkeys.sys, "platform", "win32")
    ok, msg = check("PrintScreen")
    assert not ok and "Another program" in msg


def test_respellings_are_the_same_combination():
    assert hotkeys.same("Ctrl+Alt+S", "alt + control + s")
    assert hotkeys.same("Win+F9", "Meta+f9")
    assert not hotkeys.same("Ctrl+Alt+S", "Ctrl+Alt+D")
    assert hotkeys.same("zzz", "ZZZ")  # unreadable text is compared as text


def test_shift_with_a_typing_key_is_refused_and_the_fallbacks_are_not_altgr_combinations():
    import store
    from hotkeys import HotkeyError, MOD_ALT, MOD_CONTROL, parse

    for spec in ("Shift+A", "Shift+4", "Shift+Space", "Shift+Enter", "Shift+Left", "Shift+Insert"):
        with pytest.raises(HotkeyError):
            parse(spec)
    assert parse("Shift+PrintScreen")[1] == 0x2C and parse("Shift+F5")[1] == 0x74
    for spec in store.FALLBACK_HOTKEYS.values():
        mods, key = parse(spec)
        assert not (mods & MOD_CONTROL and mods & MOD_ALT)  # Ctrl+Alt is AltGr on many keyboards


def test_holding_changing_and_releasing_a_combination_on_a_fake_table(monkeypatch):
    """the same behavior without touching the real keys."""
    held = {}
    monkeypatch.setattr(hotkeys, "_register", lambda mods, key, hwnd=None, ident=0x5AFE:
                        hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED if (mods, key) in held.values() else held.__setitem__(ident, (mods, key)) or 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda hwnd=None, ident=0x5AFE: held.pop(ident, None))
    seen = []
    h = hotkeys.Hotkeys(seen.append)
    try:
        assert h.set("capture", RARE)[0] and len(held) == 1
        assert not check(RARE)[0]  # taken (by us)
        assert h.set("capture", "Ctrl+Alt+Shift+F23")[0] and len(held) == 1  # the old one let go
        h.pressed("capture")
        assert seen == ["capture"]
    finally:
        h.clear()
    assert not held and not h.specs
