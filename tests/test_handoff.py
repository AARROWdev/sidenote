"""A second start of Sidenote hands over to the running copy (no message), and every window groups under the shortcut's taskbar identity."""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

import handoff

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows events")


def _pump(until, seconds=5.0):
    app = QApplication.instance() or QApplication([])
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def name():
    return "SidenoteTestShow%d" % os.getpid()


def test_a_second_start_makes_the_running_copy_show_its_window_once_for_each_start(name):
    QApplication.instance() or QApplication([])
    shown = []
    ln = handoff.Listener(name)
    ln.attach(lambda: shown.append(1))
    try:
        assert ln.ok and handoff.ask_running(0, name, wait_s=0)
        assert _pump(lambda: len(shown) == 1)
        _pump(lambda: False, 0.7)
        assert shown == [1], "one set is one call"
        assert handoff.ask_running(0, name, wait_s=0) and _pump(lambda: len(shown) == 2)
    finally:
        ln.close()


def test_a_start_that_came_while_the_running_copy_was_still_starting_is_answered_when_it_listens(name):
    QApplication.instance() or QApplication([])
    ln = handoff.Listener(name)  # (the event exists, nobody waits on it yet)
    shown = []
    try:
        assert handoff.ask_running(0, name, wait_s=0)
        ln.attach(lambda: shown.append(1))
        assert _pump(lambda: shown == [1])
    finally:
        ln.close()


def test_with_no_running_copy_that_listens_nobody_is_asked_and_the_sentence_stays_for_it(name):
    slept = []
    assert handoff.ask_running(0, name, wait_s=0.25, sleep=lambda s: (slept.append(s), time.sleep(s))) is False
    assert slept, "it asked again for a moment (a copy that is still starting)"


def test_the_second_start_in_sidenote_py_asks_the_copy_that_holds_the_lock_and_says_nothing(name, monkeypatch):
    import sidenote

    asked = []
    monkeypatch.setattr(handoff, "ask_running", lambda pid=0, *a, **k: (asked.append(pid), True)[1])

    class Lock:
        def getLockInfo(self):
            return 4321, "host", "Sidenote"  # (the shape Qt gives: pid, host, program)

    assert sidenote._hand_off(Lock()) is True and asked == [4321]

    class NoInfo:
        def getLockInfo(self):
            raise RuntimeError("no file")

    assert sidenote._hand_off(NoInfo()) is True and asked == [4321, 0]


def test_main_says_the_old_sentence_only_when_nobody_could_be_asked_and_the_start_order_is_right():
    import inspect
    import sidenote

    src = inspect.getsource(sidenote.main)
    assert "_start_or_hand_off(lock, editor)" in src and src.index("_start_or_hand_off(lock, editor)") < src.index("already running")
    assert src.index("handoff.set_app_id()") < src.index("QApplication(sys.argv[:1])"), "the identity is set before any window"
    assert src.index("handoff.Listener()") < src.index("start_controller()") < src.index("listener.attach(ctl.show_capture_window)")
    assert "listener.close()" in src


def test_the_process_takes_the_identity_of_the_shortcut_and_the_installer_gives_both_shortcuts_the_same():
    code = "import handoff; assert handoff.current_app_id() is None; assert handoff.set_app_id(); print(handoff.current_app_id())"
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); %s" % (str(ROOT), code)], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == handoff.APP_ID, r
    iss = (ROOT / "installer" / "sidenote.iss").read_text(encoding="utf-8")
    icons = [ln for ln in iss.splitlines() if re.match(r'\s*Name: "\{auto(programs|desktop)\}', ln)]
    assert len(icons) == 4
    for ln in icons:
        editor = "Sidenote Editor" in ln
        assert 'AppUserModelID: "%s"' % (handoff.EDITOR_APP_ID if editor else handoff.APP_ID) in ln, ln
        assert ('Parameters: "--editor"' in ln) == editor, ln  # (the Editor's shortcuts start the program with --editor, the others plainly)
    assert handoff.APP_ID != handoff.EDITOR_APP_ID


def test_a_real_second_start_ends_without_a_window_and_the_first_copy_is_told(tmp_path):
    """Two real processes: the first holds the event, the second (the real sidenote._hand_off with a fake lock) sets it and ends at once."""
    name = "SidenoteTestReal%d" % os.getpid()
    ln = handoff.Listener(name)
    QApplication.instance() or QApplication([])
    shown = []
    ln.attach(lambda: shown.append(1))
    code = ("import sys; sys.path.insert(0, %r); import handoff; sys.exit(0 if handoff.ask_running(0, %r, wait_s=0) else 3)" % (str(ROOT), name))
    try:
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and r.stdout == "" and r.stderr == "", r
        assert _pump(lambda: shown == [1])
    finally:
        ln.close()


def test_qts_own_lock_info_has_the_shape_the_hand_off_reads(tmp_path):
    from PySide6.QtCore import QLockFile

    lock = QLockFile(str(tmp_path / "x.lock"))
    assert lock.tryLock(100)
    try:
        seen = []
        import sidenote

        real = handoff.ask_running
        handoff.ask_running = lambda pid=0, *a, **k: (seen.append(pid), True)[1]
        try:
            other = QLockFile(str(tmp_path / "x.lock"))
            other.setStaleLockTime(0)
            assert not other.tryLock(50)
            assert sidenote._hand_off(other) and seen == [os.getpid()], seen
        finally:
            handoff.ask_running = real
    finally:
        lock.unlock()


def test_the_event_is_named_for_the_data_folder_so_a_copy_with_its_own_folder_never_answers_anothers_starts(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    na, nb = handoff.event_name(str(a)), handoff.event_name(str(b))
    assert na != nb and na.startswith(handoff.EVENT_PREFIX)
    assert handoff.event_name(str(a)) == na and handoff.event_name(str(a).upper()) == na, "the same folder, however it is spelled"
    assert handoff.event_name() == handoff.event_name(os.environ["SIDENOTE_DATA"]), "by default the copy's own folder"
    QApplication.instance() or QApplication([])
    shown_a, shown_b = [], []
    la, lb = handoff.Listener(na), handoff.Listener(nb)
    la.attach(lambda: shown_a.append(1))
    lb.attach(lambda: shown_b.append(1))
    try:
        assert handoff.ask_running(0, na, wait_s=0) and _pump(lambda: shown_a == [1])
        _pump(lambda: False, 0.7)
        assert shown_b == [], "the other folder's copy was not asked"
    finally:
        la.close()
        lb.close()


class _FakeLock:
    def __init__(self, takes, error):
        self.takes, self.err, self.tried = list(takes), error, 0

    def tryLock(self, ms):
        self.tried += 1
        return self.takes.pop(0)

    def error(self):
        return self.err

    def getLockInfo(self):
        return 77, "host", "Sidenote"


def test_a_start_that_loses_the_lock_asks_the_holder_and_takes_the_lock_once_more_before_giving_the_sentence(monkeypatch):
    from PySide6.QtCore import QLockFile
    import sidenote

    failed = QLockFile.LockFailedError
    monkeypatch.setattr(handoff, "ask_running", lambda *a, **k: True)
    assert sidenote._start_or_hand_off(_FakeLock([True], failed)) == "started"
    lock = _FakeLock([False], failed)
    assert sidenote._start_or_hand_off(lock) == "handed" and lock.tried == 1
    monkeypatch.setattr(handoff, "ask_running", lambda *a, **k: False)
    ending = _FakeLock([False, True], failed)  # (the first copy was ending: its event went before its lock did)
    assert sidenote._start_or_hand_off(ending) == "started" and ending.tried == 2
    assert sidenote._start_or_hand_off(_FakeLock([False, False], failed)) == "running"
    assert sidenote._start_or_hand_off(_FakeLock([False], QLockFile.PermissionError)) == "folder"
    assert sidenote._start_or_hand_off(_FakeLock([False, False], QLockFile.UnknownError)) == "folder"


def test_the_default_event_of_both_sides_is_the_one_of_this_data_folder():
    QApplication.instance() or QApplication([])
    shown = []
    ln = handoff.Listener()
    ln.attach(lambda: shown.append(1))
    try:
        assert handoff.ask_running(0, wait_s=0) and _pump(lambda: shown == [1])
    finally:
        ln.close()



def _hidden_window():
    import ctypes

    u = ctypes.WinDLL("user32")
    u.CreateWindowExW.restype = ctypes.c_void_p
    u.CreateWindowExW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    u.DestroyWindow.argtypes = [ctypes.c_void_p]
    h = u.CreateWindowExW(0, "STATIC", "probe", 0, 0, 0, 10, 10, None, None, None, None)  # (never shown: no window on anyone's screen)
    return h, lambda: u.DestroyWindow(h)


def test_a_window_can_carry_its_own_taskbar_identity_other_than_the_process():
    h, destroy = _hidden_window()
    try:
        assert handoff.window_app_id(h) is None
        assert handoff.set_window_properties(h, handoff.EDITOR_APP_ID, '"C:\\x\\Sidenote.exe" --editor', "Sidenote Editor", "C:\\x\\Sidenote.exe,0")
        assert handoff.window_app_id(h) == handoff.EDITOR_APP_ID
    finally:
        destroy()
    assert handoff.set_window_properties(0, "x") is False and handoff.window_app_id(0) is None
    assert handoff.set_window_properties(12345, "x") is False  # (not a window)


def test_the_editor_has_an_event_of_its_own_so_each_start_opens_its_own_window(name):
    assert handoff.event_name(editor=True) != handoff.event_name() and handoff.event_name(editor=True).startswith(handoff.EDITOR_EVENT_PREFIX)
    QApplication.instance() or QApplication([])
    panel, editor = [], []
    a, b = handoff.Listener(name), handoff.Listener(name + "Editor")
    a.attach(lambda: panel.append(1))
    b.attach(lambda: editor.append(1))
    try:
        assert handoff.ask_running(0, name + "Editor", wait_s=0)
        assert _pump(lambda: editor == [1])
        assert panel == []
        assert handoff.ask_running(0, name, wait_s=0)
        assert _pump(lambda: panel == [1]) and editor == [1]
    finally:
        a.close()
        b.close()


def test_a_start_of_the_editor_asks_for_the_editor_and_a_plain_start_for_the_panel(monkeypatch):
    import sidenote

    got = []
    monkeypatch.setattr(handoff, "ask_running", lambda pid=0, name=None, wait_s=0, sleep=None, editor=False: (got.append(editor), True)[1])

    class Lock:
        def getLockInfo(self):
            return 1, "h", "p"

    sidenote._hand_off(Lock())
    sidenote._hand_off(Lock(), editor=True)
    assert got == [False, True]


def test_main_shows_the_editor_for_the_editor_shortcut_and_listens_for_both_events():
    import inspect
    import sidenote

    src = inspect.getsource(sidenote.main)
    assert '"--editor" in argv' in src and "_start_or_hand_off(lock, editor)" in src
    assert "handoff.Listener(editor=True)" in src and "editor_listener.attach(ctl.show_library)" in src and "editor_listener.close()" in src
    assert src.index("    if editor:\n        ctl.show_library()") < src.index("ctl.show_capture_window()\n    code = app.exec()")


def test_the_editor_window_gets_its_own_identity_when_it_is_made(tmp_path, monkeypatch):
    import app as appmod
    import hotkeys

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    told = []
    monkeypatch.setattr(handoff, "set_window_properties", lambda hwnd, app_id, command="", name="", icon="": (told.append((app_id, name)), True)[1])
    ctl = appmod.Controller(grab=lambda: None, windows=lambda own=(): [], use_tray=False, register_keys=False)
    ctl.show_library()
    assert told == [(handoff.EDITOR_APP_ID, "Sidenote Editor")]
    ctl.show_library()
    assert len(told) == 1  # (once, when the window is made)
    ctl.shell.close()


def test_reading_a_windows_identity_frees_what_the_property_store_handed_over(monkeypatch):
    """IPropertyStore::GetValue gives the caller a string to free (PropVariantClear)."""
    h, destroy = _hidden_window()
    cleared = []
    real = handoff._clear
    monkeypatch.setattr(handoff, "_clear", lambda pv: (cleared.append(pv.vt), real(pv)))
    try:
        assert handoff.set_window_properties(h, handoff.EDITOR_APP_ID)
        assert handoff.window_app_id(h) == handoff.EDITOR_APP_ID
    finally:
        destroy()
    assert cleared == [31]  # (once, for the VT_LPWSTR that was read)
    pv = handoff._PROPVARIANT()
    real(pv)  # (a cleared empty one is harmless)
