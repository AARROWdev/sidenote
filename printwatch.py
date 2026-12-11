"""Capture what a program prints, as far as a per-user install can: a folder that Sidenote watches for PDF files.

A virtual printer needs a printer driver and a port, and Windows lets only an administrator add those. What any user can do is print to the
"Microsoft Print to PDF" printer that comes with Windows 10 and 11 and save the PDF into this folder. Each PDF that APPEARS here while Sidenote
is running (the ones already there when the watching starts are left alone) is drawn page by page (pdfrender.py) into one capture per page,
tagged "printed". The PDF itself is never changed, moved or deleted: it is the person's file.

  * a file is taken up only when its size and time have stayed the same between two looks (a file still being written is waited for) and
    it can be opened for reading; only names ending in .pdf are looked at, and only in this folder (no folders inside it, no links);
  * a file bigger than 20 MB, one that is not a PDF inside, or one with more than 30 pages is left alone, with a sentence;
  * a file is taken up once for each path + size + time: a new print saved under the same name (so the size or the time changes) is a new file;
  * the drawing happens on a thread (scanjob.py): a PDF that Windows cannot finish is given up on, and nothing waits for it.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer, Signal

import pdfrender
import scanjob
import store

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 30
POLL_MS = 2000
STUCK_S = 90
MAX_LOOKED_AT = 5000  # PDFs looked at in one go (only PDFs count: a folder of other files is walked past)
MAX_REMEMBERED = 2 * MAX_LOOKED_AT  # (more than are looked at: a file still in the folder is never forgotten to make room)
MAX_WALKED = 20000  # entries of any kind read in one go (about 25 ms: the poll runs on the window thread)
TAG = "printed"
APP = "Printed"
FOLDER_NAME = "printed"
TOO_LONG = "Windows did not finish drawing this PDF in time, so Sidenote left it alone."


def from_the_internet(path: str) -> bool:
    """Whether Windows marked the file as downloaded from the internet (its Zone.Identifier stream)."""
    return os.path.exists(path + ":Zone.Identifier")


def default_folder() -> str:
    return os.path.join(store.home(), FOLDER_NAME)


def folder_for(settings: dict) -> str:
    """The watched folder: the one chosen in Settings if it is a plain local path, else %LOCALAPPDATA%\\Sidenote\\printed."""
    chosen = str(settings.get("printed_folder", "") or "").strip()
    if chosen and os.path.isabs(chosen) and not store.is_network(chosen) and not store.has_link(chosen):  # (a link or junction to a share is a share)
        return os.path.normpath(chosen)
    return default_folder()


class PrintWatcher(QObject):
    captured = Signal(str, object)  # the file's name, [QImage] one picture for each page
    said = Signal(str)  # a sentence about a file that was left alone or could not be read

    def __init__(self, folder: Callable[[], str], render: Callable = None, clock: Callable[[], float] = time.monotonic, poll_ms: int = POLL_MS,
                 stuck_s: float = STUCK_S):
        super().__init__()
        self._folder = folder
        self._render = render or pdfrender.render
        self._clock, self._stuck_s = clock, stuck_s
        self._handled: Dict[Tuple[str, int, int], bool] = {}
        self._pending: Dict[str, Tuple[int, int]] = {}  # path -> (size, time) at the last look
        self._job: Optional[scanjob.Job] = None
        self._current: Optional[Tuple[str, int, int]] = None
        self._cut = False  # the last look stopped at a limit (MAX_WALKED entries or MAX_LOOKED_AT PDFs): it did not see the whole folder
        self._since = 0  # when the watching began, in ns, if the first look was cut: a PDF older than that, first seen later, is not a new print
        self._unfinished: Optional[Tuple[str, int, int]] = None  # the file that was being drawn when the watching was stopped: not 'already there' when it starts again
        self.watching = False
        self.timer = QTimer(self)
        self.timer.setInterval(poll_ms)
        self.timer.timeout.connect(self.poll)

    # ---- on and off ----
    def start(self) -> bool:
        """Makes the folder if it is not there, leaves what is in it alone, and begins to look. False (and a sentence) when it cannot."""
        if self.watching:
            return True
        folder = self._folder()
        try:
            os.makedirs(folder, exist_ok=True)
            known = self._scan(folder)
        except OSError as e:
            self.said.emit(f"Sidenote cannot watch {folder}: {e.strerror or e}")
            return False
        self._handled.clear()
        self._pending.clear()
        for path, size, mtime in known:
            if (path, size, mtime) != self._unfinished:
                self._remember((path, size, mtime))
        self._unfinished = None
        self._since = time.time_ns() if self._cut else 0
        if self._cut:
            self.said.emit("The folder for printed PDFs is too big to look through (more than %d files or %d PDFs): only the part Sidenote can see is watched, and only PDFs saved from now on are taken up." % (MAX_WALKED, MAX_LOOKED_AT))
        self.watching = True
        self.timer.start()
        return True

    def stop(self):
        self.timer.stop()
        self.watching = False
        job, self._job = self._job, None
        if job is not None:
            try:
                job.done.disconnect()
            except (RuntimeError, TypeError):
                pass
            job.cancel()
        if self._current is not None:
            self._unfinished = self._current
        self._current = None
        self._pending.clear()

    # ---- looking ----
    def _scan(self, folder: str) -> List[Tuple[str, int, int]]:
        out = []
        self._cut = False
        with os.scandir(folder) as it:
            for n, entry in enumerate(it):
                if n >= MAX_WALKED or len(out) >= MAX_LOOKED_AT:
                    self._cut = True
                    break
                try:
                    if not entry.name.lower().endswith(".pdf") or entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                out.append((entry.path, st.st_size, st.st_mtime_ns))
        return out

    def _remember(self, key):
        self._handled[key] = True
        while len(self._handled) > MAX_REMEMBERED:
            self._handled.pop(next(iter(self._handled)))

    def poll(self):
        """One look at the folder (the timer calls it): at most one file is taken up, and only when nothing is being drawn."""
        if not self.watching:
            return
        if self._job is not None:
            self._job.check()
            return
        try:
            entries = self._scan(self._folder())
        except OSError:
            return
        here = {p for p, _s, _m in entries}
        for gone in [p for p in self._pending if p not in here]:
            del self._pending[gone]
        cut = self._cut
        if not cut:  # a whole look: what was taken and is gone (or was overwritten) is forgotten, so the list never fills with dead keys
            alive = {(p, s, m) for p, s, m in entries}
            for key in [k for k in self._handled if k not in alive and k != self._current]:
                del self._handled[key]
        for path, size, mtime in entries:
            key = (path, size, mtime)
            if key in self._handled:
                continue
            if self._since and mtime < self._since - 5_000_000_000:  # (the first look was cut: an old PDF that comes into view later is not a print made now)
                self._remember(key)
                continue
            if self._pending.get(path) != (size, mtime) or size == 0:  # new, still growing, or empty so far: wait for the next look
                self._pending[path] = (size, mtime)
                continue
            if not self._can_read(path):  # still held by the program that is writing it
                continue
            self._take_up(key)
            return

    @staticmethod
    def _can_read(path: str) -> bool:
        try:
            with open(path, "rb"):
                return True
        except OSError:
            return False

    def _take_up(self, key):
        path, size, _m = key
        name = os.path.basename(path)
        self._pending.pop(path, None)
        if size > MAX_BYTES:
            self._remember(key)
            self.said.emit(f"{name} is bigger than {MAX_BYTES // (1024 * 1024)} MB, so Sidenote left it alone.")
            return
        try:
            with open(path, "rb") as f:
                head = f.read(1024)
        except OSError:
            return  # (looked at again next time)
        if b"%PDF-" not in head:
            self._remember(key)
            self.said.emit(f"{name} is not a PDF file, so Sidenote left it alone.")
            return
        if from_the_internet(path):  # (Windows marks a downloaded file; such a PDF is not drawn: it is not one the person printed)
            self._remember(key)
            self.said.emit(f"{name} came from the internet (Windows marks it), so Sidenote left it alone.")
            return
        self._current = key
        job = scanjob.Job(lambda cancel, beat: self._render(path, MAX_PAGES, beat, cancel), self._stuck_s, self._clock)
        self._job = job
        job.done.connect(self._drawn)
        job.start()

    def _drawn(self, ok: bool, pages, why: str):
        key, self._current = self._current, None
        job, self._job = self._job, None
        gave_up = job is not None and job.given_up
        if job is not None:
            try:
                job.done.disconnect()
            except (RuntimeError, TypeError):
                pass
        if key is None:
            return
        self._remember(key)  # (a file that failed is not tried again at every look: a new print is a new size or time)
        name = os.path.basename(key[0])
        if ok and pages:
            self.captured.emit(name, list(pages))
        else:
            self.said.emit(f"{name}: " + (TOO_LONG if gave_up else (why or pdfrender.UNREADABLE)))
