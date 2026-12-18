"""Snapjot: screenshots with numbered notes beside them. Everything stays on this computer."""
import sys
import safetext

VERSION = "0.2.0"

AMBER = dict(accent="#ffb020", light="#ffc85a", lighter="#ffe9b8", bg="#111419", base="#13161c",
             alt="#181c23", mid="#1f242c", bar="#171b22", line="#2a3039", sel="#4a3a16")


def _keep_a_log():
    """The packed program has no console: what goes wrong inside a slot or an event handler is written to snapjot.log in the
    program's folder (kept small), so a report has a traceback."""
    import os

    import store

    path = os.path.join(store.home(), "snapjot.log")
    try:
        os.makedirs(store.home(), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > 256 * 1024:
            os.replace(path, path + ".old")
        log = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    if sys.stderr is None:
        sys.stderr = log
    if sys.stdout is None:
        sys.stdout = log

    def hook(kind, value, tb):
        import time
        import traceback

        log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(kind, value, tb)))

    sys.excepthook = hook


def _hand_off(lock, editor: bool = False) -> bool:
    """A second start: asks the running copy (the one that holds the lock) to open its window (the Editor's, for a start of the Editor). True when it was asked."""
    import handoff

    try:
        got = lock.getLockInfo()
        pid = int(got[0]) if got and got[0] else 0  # (Qt gives pid, host, program)
    except Exception:
        pid = 0
    return handoff.ask_running(pid, editor=editor)


def _start_or_hand_off(lock, editor: bool = False) -> str:
    """Takes the lock, or tells the running copy to show its window. "started" (the lock is ours), "handed" (the running copy was asked: this start ends quietly),
    "running" (a copy holds the lock and cannot hear: the sentence), "folder" (the folder cannot be used)."""
    from PySide6.QtCore import QLockFile

    if lock.tryLock(100):
        return "started"
    if lock.error() != QLockFile.LockFailedError:
        return "folder"
    if _hand_off(lock, editor):
        return "handed"
    if lock.tryLock(100):  # (the copy that held it was ending: its event went before its lock did)
        return "started"
    return "running" if lock.error() == QLockFile.LockFailedError else "folder"


def _files_to_open(argv) -> list:
    """The files a start was asked to open: `--open PATH` (the installer's command for a double-clicked project file), or a project file given on its
    own (Windows' "Open with", a file dropped on the program's icon)."""
    import archive

    out = []
    for i, a in enumerate(argv):
        if not a or a.startswith("--"):
            continue
        if (i > 0 and argv[i - 1] == "--open") or archive.is_project_file(a):
            out.append(a)
    return out


def _open_waiting(ctl):
    """Opens the project files a start asked for (this one's, or a later start's that handed over). Only a project file is opened this way."""
    import archive
    import handoff

    for path in handoff.take_opens():
        if archive.is_project_file(path):
            ctl.open_project(path)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--version" in argv:
        print("Snapjot " + VERSION)
        return 0
    if "--render-pdf" in argv:  # the short-lived child that draws one PDF with Windows' PDF reader (pdfrender.py): nothing else of the program is started
        import pdfrender

        return pdfrender.child_main(argv[argv.index("--render-pdf") + 1:])
    if "--smoke" in argv:
        import selftest

        return selftest.smoke(argv[argv.index("--smoke") + 1])
    if "--selftest-backdrop" in argv:  # the self test's picture to record: a plain red window of a second process, for a minute
        import selftest

        return selftest.backdrop()
    if "--selftest" in argv:
        import selftest

        return selftest.run(argv[argv.index("--selftest") + 1])
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox

    import os
    import store
    from app import app_icon, apply_look, start_controller

    import handoff

    handoff.set_app_id()  # (before any window: the taskbar groups the windows under the icon of the shortcut)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Snapjot")
    app.setApplicationVersion(VERSION)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    if store.old_program_running():  # (the program from before the rename would write the same files at once)
        safetext.plain_message(None, QMessageBox.Warning, "Snapjot", "Snapjot is the new name of Sidenote, and Sidenote is still running. Quit Sidenote "
                               "(right-click its icon near the clock, Quit), then start Snapjot again.")
        return 1
    moved = store.move_old_folder()  # (the first start after the rename: %LOCALAPPDATA%\\Sidenote becomes %LOCALAPPDATA%\\Snapjot, before anything reads or makes the folder)
    if moved:
        safetext.plain_message(None, QMessageBox.Warning, "Snapjot", moved)
        return 1
    apply_look(store.load_settings().get("theme", 1))  # the dusk look (skin.py), Inter from the program's own files
    os.makedirs(store.home(), exist_ok=True)
    import ctypes

    ctypes.windll.kernel32.CreateMutexW(None, False, "SnapjotAppMutex")  # the installer and uninstaller look for it
    _keep_a_log()
    lock = QLockFile(os.path.join(store.home(), "snapjot.lock"))
    lock.setStaleLockTime(0)
    opens = _files_to_open(argv)
    editor = "--editor" in argv or bool(opens)  # (the "Snapjot Editor" shortcut, or a double-clicked project file: the Editor window, not the capture panel)
    queued = handoff.queue_open(opens) if opens else []  # (the copy that runs, this one or the one it hands over to, opens them)
    taken = _start_or_hand_off(lock, editor)
    if taken != "started":
        if taken != "handed":
            handoff.cancel_opens(queued)  # (nobody will open them: they are not left to open at some later start)
        if taken == "running":  # (a copy that listens opens its window and this one ends quietly; only one that cannot hear, an older version, gets the sentence)
            safetext.plain_message(None, QMessageBox.Information, "Snapjot", "Snapjot is already running (look for its icon near the clock).")
        elif taken == "folder":  # the folder cannot be written, or the file cannot be made: a different problem, said as one
            safetext.plain_message(None, QMessageBox.Warning, "Snapjot", "Snapjot could not start: it cannot use its folder (" + store.home() + "). "
                                "Check that the folder can be written to.")
        return 0
    listener = handoff.Listener()  # (made at once: a second start during start-up is answered when the window is ready)
    editor_listener = handoff.Listener(editor=True)
    ctl = start_controller()
    listener.attach(ctl.show_capture_window)  # a second start (Start menu, a pinned icon) opens and focuses the capture panel, never the Editor
    editor_listener.attach(lambda: (ctl.show_library(), _open_waiting(ctl)))  # a second start of the Editor opens and focuses the Editor window (and a double-clicked file)
    left = store.old_folder_notice()  # (captures from before the rename that could not be moved: said at each start until they are brought in)
    if left:
        ctl.notices.append(left)
    if ctl.notices:
        safetext.plain_message(None, QMessageBox.Information, "Snapjot", "\n\n".join(ctl.notices))
    if ctl.problems:
        safetext.plain_message(None, QMessageBox.Warning, "Snapjot", "Some hotkeys could not be set:\n\n" + "\n".join(ctl.problems) + "\n\nChange them in Settings.")
    if editor:
        ctl.show_library()
        _open_waiting(ctl)
    elif ctl.tray is None or "--show" in argv or not store.any_capture():
        ctl.show_capture_window()
    code = app.exec()
    listener.close()
    editor_listener.close()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
