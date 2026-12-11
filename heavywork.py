"""Slow work on a big picture (Simplify, Remove background, a big fill or Move and fill, a word change) off the window's thread, with a Cancel, and the limit
on size that keeps it from using all the memory of the computer.

`run(func, pixels, label)` is plain to call: it returns when the work is done. But while the work runs on a worker thread the window's own events go on
(the picture is repainted, the Cancel button can be pressed), and a window-modal progress window with a Cancel button comes up if it takes more than a
moment. Work on fewer than SLOW_AFTER pixels is done on the spot (a thread would cost more than it saves).

Cancel throws the result away and the picture is not changed: the worker is told to stop (`check()` raises `Canceled` at the next stage of Simplify) and
anything it still produces is dropped. The caller compares the picture before and after (see Document._heavy) so a change made meanwhile is never overwritten.
"""
from __future__ import annotations

from typing import Callable, Optional, Tuple

from PySide6.QtCore import QEventLoop, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal

SLOW_AFTER = 1_500_000  # work on this many pixels (or more) goes to a worker thread
MIN_SHOW_MS = 50  # the progress window (which blocks the window it belongs to) comes up when the work takes longer than this
SHOW_AT_ONCE = 6_000_000  # work on this many pixels or more takes a good while whatever it is: its progress window is up before the work starts (a timer callback can come late while the worker holds the interpreter)

STILL_BUSY = "Sidenote is still finishing the last change. Try again in a moment."
NOT_ENOUGH_MEMORY = "There is not enough memory for this on this computer. Crop the picture first."
CANCELLED = "Canceled: the picture was not changed."


class Canceled(Exception):
    pass


class Check:
    """Handed to the work: call it between stages, and it raises `Canceled` once Cancel was pressed."""

    def __init__(self):
        self.canceled = False

    def __call__(self):
        if self.canceled:
            raise Canceled()


class _Reply(QObject):
    done = Signal(object, str)  # the answer (or None), and "" or why there is none


class _Job(QRunnable):
    def __init__(self, func: Callable, check: Check, reply: _Reply):
        super().__init__()
        self.func, self.check, self.reply = func, check, reply

    def run(self):
        try:
            result, err = self.func(self.check), ""
        except Canceled:
            result, err = None, CANCELLED
        except MemoryError:
            result, err = None, NOT_ENOUGH_MEMORY
        except BaseException as e:  # nothing may leave the worker without telling the person
            result, err = None, "It could not be done: " + str(e)
        try:
            self.reply.done.emit(result, err)
        except RuntimeError:  # (the program is closing: nobody is left to tell)
            pass
        finally:
            _unfinished.discard(self)  # (the worker really is done: a canceled one is only done when it reaches its next check)


_window = None  # the editor window that the progress window belongs to (set by the editor)
_current = None  # the progress window of the work that is running now, if any
_running: set = set()  # the Python side of a running job is kept here until it reports (the pool does not keep it)
_unfinished: set = set()  # the jobs whose worker has not ended yet (a canceled one is still in here until it reaches its next check)


def set_window(window) -> None:
    """The editor window the progress window belongs to: the one the person is using (the editor sets it when it is made and each time it is activated)."""
    global _window
    _window = window


def clear_window(window) -> None:
    """A closing editor stops being the window the progress window belongs to."""
    global _window
    if _window is window:
        _window = None


def _usable(w):
    import shiboken6

    return w if w is not None and shiboken6.isValid(w) and w.isVisible() else None


def cancel_current() -> bool:
    """Presses Cancel for the work that is running now. False when none is."""
    if _current is None:
        return False
    _current.canceled.emit()  # (the same signal the Cancel button sends)
    return True


def run(func: Callable[[Check], object], pixels: int, label: str, window=None) -> Tuple[Optional[object], str]:
    """(func(check)'s answer, "") or (None, why there is none: canceled, not enough memory, or the error). `pixels` is how big the work is."""
    global _current
    from PySide6.QtWidgets import QApplication, QProgressDialog

    if _current is not None or _unfinished:  # one at a time: a second run (a click in the first 50 ms, a canceled one still stopping) never runs beside it
        return None, STILL_BUSY
    check = Check()
    parent = _usable(window) or _usable(_window) or _usable(QApplication.activeWindow())  # (never a window that was closed or deleted)
    if pixels < SLOW_AFTER or parent is None or QApplication.instance() is None:
        try:
            return func(check), ""
        except Canceled:
            return None, CANCELLED
        except MemoryError:
            return None, NOT_ENOUGH_MEMORY
        except Exception as e:  # the same sentence as from the worker: a failure on a small picture is not a crash in a Qt slot
            return None, "It could not be done: " + str(e)
    reply = _Reply()
    job = _Job(func, check, reply)
    keep = (reply, job)
    loop = QEventLoop()
    out: dict = {}

    def finished(result, err):
        out.setdefault("answer", (result, err))
        loop.quit()

    def pressed():
        check.canceled = True
        out.setdefault("answer", (None, CANCELLED))
        loop.quit()

    dlg = QProgressDialog(label, "Cancel", 0, 0, parent)
    dlg.setWindowTitle("Sidenote")
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(2_000_000_000)  # (it is shown by the timer below, not by the dialog's own idea of when)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.canceled.connect(pressed)
    _current = dlg
    _running.add(keep)

    def back(result, err):
        _running.discard(keep)
        finished(result, err)

    reply.done.connect(back, Qt.QueuedConnection)

    def show():
        if "answer" not in out:
            dlg.show()

    if pixels >= SHOW_AT_ONCE:
        dlg.show()
        QApplication.processEvents()  # (painted now: not left to a timer that the worker's long calls can hold up)
    else:
        QTimer.singleShot(MIN_SHOW_MS, show)
    _unfinished.add(job)
    QThreadPool.globalInstance().start(job)
    try:
        loop.exec()
    finally:
        _current = None
        try:
            dlg.canceled.disconnect(pressed)
        except (RuntimeError, TypeError):
            pass
        dlg.hide()
        dlg.setParent(None)
        dlg.deleteLater()
    result, err = out.get("answer", (None, "It could not be done."))
    return (result, "") if err == "" else (None, err)
