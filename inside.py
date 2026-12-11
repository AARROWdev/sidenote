"""Asking, off the screen's thread, which part inside a window the pointer is on (the "pick a part of a window" choice of the picker).

UI Automation can stall on a program that is not answering, so the question is asked on a thread of its own. Only the newest question
matters while the pointer moves (older ones are dropped, and a walk through a big tree stops as soon as a newer question is waiting or the
picker is closed). A question about one window that does not come back within STUCK_MS keeps its thread (Windows cannot take a call back);
the pointer moving to ANOTHER window gets one fresh thread, and never more than one stuck thread is left behind: a program that does not
answer costs one thread, not one every few seconds. Only places (rectangles) come back; no name, no text, no value.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal

import ctypes

import uia

STUCK_MS = 3000


def owner_of(hwnd: int) -> int:
    """The thread a window belongs to (the one that answers for it): windows of one thread share a hang, so a thread that stops answering stops them all. Windows of other
    threads of the same program (Explorer runs each folder window, the desktop and the taskbar on threads of their own) are not held up by it. A handle that is not a window is its own owner."""
    try:
        thread = ctypes.WinDLL("user32").GetWindowThreadProcessId(ctypes.c_void_p(int(hwnd)), None)
        return int(thread) or -int(hwnd)
    except Exception:
        return -int(hwnd)


class InsideFinder(QObject):
    found = Signal(object, int, int, object)  # the window (object: a handle can pass 31 bits), the point asked about (desktop pixels), [(l, t, r, b)] outermost first

    def __init__(self, ask: Optional[Callable[[int, int, int], list]] = None, clock: Callable[[], float] = time.monotonic, owner: Callable[[int], int] = owner_of):
        super().__init__()
        self._owner = owner
        self._ask = ask or uia.parts_at
        self._clock = clock
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._latest: Optional[tuple] = None
        self._thread: Optional[threading.Thread] = None
        self._gen = 0
        self._busy_since = 0.0
        self._job_hwnd = 0  # the window the running question is about
        self._abandoned = 0  # stuck threads given up on that have not come back yet (at most one)
        self._stuck_owner = 0  # the thread (of another program or window) that one is stuck on: no question about any window of it is given to a fresh thread
        self._closed = False
        self.restarts = 0

    def request(self, hwnd: int, x: int, y: int):
        """Quick and thread safe: the newest question replaces any that has not been taken up yet."""
        with self._lock:
            if self._closed:
                return
            now = self._clock()
            stuck = self._thread is not None and self._busy_since and (now - self._busy_since) * 1000 > STUCK_MS
            same_program = stuck and self._owner(int(hwnd)) == self._owner(self._job_hwnd)  # (another window of the program that is not answering is as stuck as the first)
            if stuck and not same_program and self._abandoned == 0:  # a window of another program: one fresh thread (the stuck one cannot be stopped)
                self._busy_since = 0.0
                self.restarts += 1
                self._abandoned += 1
                self._stuck_owner = self._owner(self._job_hwnd)
                self._thread = None  # (the stuck one finds out when it comes back: its generation is old)
            if same_program or (self._abandoned and self._owner(int(hwnd)) == self._stuck_owner):  # a program that is not answering: nothing is asked about any of its windows
                return
            if self._thread is None:
                self._start_thread()
            self._latest = (int(hwnd), int(x), int(y))
            self._wake.set()

    def _start_thread(self):
        self._gen += 1
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._gen, self._wake), daemon=True, name="sidenote-inside")
        self._thread.start()

    def close(self):
        with self._lock:
            self._closed = True
            self._latest = None
            self._wake.set()

    def _run(self, gen: int, wake: threading.Event):
        stopped = [False]

        def should_stop() -> bool:  # (asked by the walk through the tree: nobody wants the answer any more)
            late = self._latest  # a newer question about the SAME window does not stop this walk: while the pointer moves it asks every few
            # pixels, and a big tree would never finish a walk; its answer is still good (the model keeps only the parts that hold the pointer now)
            if self._closed or gen != self._gen or (late is not None and late[0] != self._job_hwnd):
                stopped[0] = True
            return stopped[0]

        uia.set_cancel(should_stop)
        try:
            while True:
                wake.wait()
                with self._lock:
                    if self._closed or gen != self._gen:
                        return
                    job, self._latest = self._latest, None
                    wake.clear()
                    if job is not None:
                        self._busy_since = self._clock()
                        self._job_hwnd = job[0]
                        stopped[0] = False
                if job is None:
                    continue
                try:
                    parts = self._ask(*job)
                except Exception:
                    parts = []
                with self._lock:
                    if gen != self._gen or self._closed:  # given up on while it was stuck, or the picker is gone: nobody wants this
                        return
                    self._busy_since = 0.0
                if stopped[0]:  # the walk was cut short for a newer question: its half answer is not sent
                    continue
                self.found.emit(job[0], job[1], job[2], list(parts or []))
        finally:
            with self._lock:
                if gen != self._gen and self._abandoned > 0:  # a thread given up on has come back
                    self._abandoned -= 1
                    if self._abandoned == 0:
                        self._stuck_owner = 0
            uia.set_cancel(None)
            try:
                uia.close_session()  # this thread's UI Automation objects go back before it ends
            except Exception:
                pass
