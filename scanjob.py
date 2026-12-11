"""Work that talks to a scanner or camera, run on a thread of its own so a device that does not answer cannot freeze the program.

The person can always stop it (`cancel`): the answer "Canceled." comes at once, whatever the device is doing, and the thread is left to finish
or to die on its own (it cleans up after itself and its late answer is thrown away). A job that has shown no sign of life for `stuck_s` seconds
(the work calls `beat()` whenever the device does something) is given up on the same way, with a sentence, when `check()` is called (a timer calls
it). The same idea as inside.py and stepsession._Describer: a stuck thread is left to its fate and nothing waits for it.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal

CANCELLED = "Canceled."
DID_NOT_ANSWER = "The scanner or camera did not answer. Turn it off and on again, then try again."


class Job(QObject):
    done = Signal(bool, object, str)  # worked, the answer (None when not), a sentence when not

    def __init__(self, work: Callable[[threading.Event, Callable[[], None]], object], stuck_s: float = 120.0,
                 clock: Callable[[], float] = time.monotonic):
        """`work(cancel, beat)` runs on the thread and returns the answer; an exception's text is the sentence."""
        super().__init__()
        self._work, self._stuck_s, self._clock = work, stuck_s, clock
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._finished = False  # the answer has been given (by the thread, or by cancel / check giving up)
        self._last = 0.0
        self._thread: Optional[threading.Thread] = None
        self.given_up = False

    # ---- from the program's thread ----
    def start(self):
        with self._lock:
            if self._thread is not None:
                return
            self._last = self._clock()
            self._thread = threading.Thread(target=self._run, daemon=True, name="sidenote-scan")
            self._thread.start()

    @property
    def running(self) -> bool:
        return self._thread is not None and not self._finished

    def cancel(self):
        """Stops it: the work is told, and the answer is "Canceled." now (a late answer from the thread is thrown away)."""
        self._cancel.set()
        self._finish(False, None, CANCELLED)

    def check(self):
        """Gives up on a job that has been silent too long. Returns True when it did."""
        with self._lock:
            silent = not self._finished and self._thread is not None and self._clock() - self._last > self._stuck_s
        if silent:
            self._cancel.set()
            self.given_up = True
            self._finish(False, None, DID_NOT_ANSWER)
        return silent

    def _finish(self, ok: bool, value, why: str) -> bool:
        with self._lock:
            if self._finished:
                return False
            self._finished = True
        self.done.emit(ok, value, why)
        return True

    # ---- on the thread ----
    def _beat(self):
        self._last = self._clock()

    def _run(self):
        try:
            value = self._work(self._cancel, self._beat)
        except BaseException as e:  # (any failure is a sentence, never a crash of the thread)
            self._finish(False, None, CANCELLED if self._cancel.is_set() else (str(e) or "The scanner or camera did not give a picture."))
            return
        if self._cancel.is_set():
            self._finish(False, None, CANCELLED)
        else:
            self._finish(True, value, "")
