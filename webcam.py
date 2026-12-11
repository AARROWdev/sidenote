"""The camera picture for a screen recording: a thread keeps the latest small picture of a camera (or, for tests and for the Sandbox check, of a
video file standing in for one), and the recorder asks for it once a beat. The camera is opened only for a recording that asked for it, is
closed when the recording is paused or over (its light goes out), and is never opened by anything else.

Windows' own Media Foundation does the reading (mf.VideoReader over a camera); no extra package and no network.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

import mf

MAX_WIDTH = 640  # the picture is kept at most this wide: it is shown small
KEEP_SLACK = 0.8  # a picture that comes at least this share of the time asked for after the last one kept is kept too
KEEP_EVERY = 0.08  # a picture is kept at most 12 times a second (a corner picture needs no more)


_unreleased: List = []  # cameras that did not answer when asked to stop and are still not given back: kept HERE, not by one recording, so the next recording waits too
_unreleased_lock = threading.Lock()


def hold(camera) -> None:
    """Remembers a camera that has not been given back (see `unreleased`)."""
    with _unreleased_lock:
        if not any(c is camera for c in _unreleased):
            _unreleased.append(camera)


def unreleased() -> List:
    """The cameras that did not answer when they were stopped and have still not been given back (each one drops out the moment its stuck read returns
    and its reading thread has closed it). While there is one, no camera is opened on top of it."""
    with _unreleased_lock:
        _unreleased[:] = [c for c in _unreleased if not getattr(c, "released", True)]
        return list(_unreleased)


def cameras() -> List[str]:
    """The names of the cameras on this computer (nothing is opened)."""
    return mf.list_cameras()


def devices() -> List[tuple]:
    """The cameras as (name, identity) pairs (nothing is opened): the identity is what finds the same camera again."""
    return mf.list_camera_devices()


def _smooth(gap: Optional[float], new: float) -> float:
    """The camera's pace as a running mean of how long its pictures take to come (one late or early picture does not change it much)."""
    return new if gap is None else 0.8 * gap + 0.2 * new


def open_camera(index: int, device_id: str = "", name: str = "", max_width: int = MAX_WIDTH, keep_every: float = KEEP_EVERY) -> "Camera":
    """Opens a camera and starts keeping its latest picture: the one with this identity wherever it is in the list now (with no identity, the one with
    this name; with neither, the one at this place). Raises mf.MediaError with a sentence, "that camera is not there any more" when it is not found.
    (A recording of the camera itself asks for bigger pictures, as often as the video needs them.)"""
    return Camera(lambda: mf.VideoReader(device=index, device_id=device_id, device_name=name, audio=False), live=True, max_width=max_width, keep_every=keep_every)


def open_file(path: str, loop: bool = True) -> "Camera":
    """A video file standing in for a camera (tests and the Sandbox check): the same reading and the same thread, paced like a camera."""
    return Camera(lambda: mf.VideoReader(path, audio=False), live=False, loop=loop)


class Camera:
    """`latest()` is the newest picture (a QImage, at most MAX_WIDTH wide) or None until the first one has come. `close()` stops the thread and
    gives the camera back."""

    def __init__(self, make_reader: Callable[[], "mf.VideoReader"], live: bool = True, loop: bool = False, max_width: int = MAX_WIDTH,
                 keep_every: float = KEEP_EVERY):
        self._reader = make_reader()  # (opened here, so that a camera that will not open is known before the recording starts)
        self.live, self.loop, self.max_width, self.keep_every = live, loop, max_width, keep_every
        self.name = ""
        self.error = ""
        self.frames = 0
        self._latest: Optional[QImage] = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._released = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="sidenote-camera")
        self._thread.start()

    @property
    def size(self) -> tuple:
        """(width, height) of the pictures `latest()` gives: the camera's own, made narrower when it is wider than `max_width`."""
        w, h = int(self._reader.width), int(self._reader.height)
        if w > self.max_width:
            w, h = self.max_width, max(1, round(h * self.max_width / w))
        return w, h

    def latest(self) -> Optional[QImage]:
        with self._lock:
            return None if self._latest is None else QImage(self._latest)  # (a copy that shares nothing with the thread's)

    def _run(self):
        """The reading thread. Whatever ends it (a stop, a camera that went away, an error, or a read that was stuck and finally returned), the reader is
        closed HERE, last: the camera is always given back by the one thread that was inside it."""
        try:
            self._read_loop()
        finally:
            try:
                self._reader.close()
            except Exception:
                pass
            self._released = True

    def _read_loop(self):
        r = self._reader
        want_every = self.keep_every  # a picture is kept at most this often; the rest are taken and dropped
        last_kept: Optional[float] = None  # when (the arrival of) the picture last kept came
        arrived: Optional[float] = None  # when the last picture, kept or not, came
        gap: Optional[float] = None  # how long a picture takes to come (the camera's own pace)
        start = time.monotonic()
        first_t: Optional[int] = None
        try:
            while not self._stop.is_set():
                # the next picture comes about `gap` after the last: it is dropped unread when that is too soon after the last one kept (a little short of the time
                # asked for is enough: the pictures come in steps of the camera's own pace, and 'at least this long' would drop every second one)
                if self.live and last_kept is not None and arrived is not None and gap is not None and arrived + gap - last_kept < want_every * KEEP_SLACK:
                    ok = r.skip_video()
                    now = time.monotonic()
                    gap, arrived = _smooth(gap, now - arrived), now
                    if not ok:
                        return
                    continue
                got = r.read_video()
                now = time.monotonic()
                if arrived is not None:
                    gap = _smooth(gap, now - arrived)
                arrived = now
                if got is None:
                    if not self._rewind(r):
                        return
                    start, first_t = time.monotonic(), None
                    continue
                data, t, _dur = got
                if not self.live:  # a file is shown at the pace it was filmed at
                    first_t = t if first_t is None else first_t
                    wait = (t - first_t) / mf.TICKS - (time.monotonic() - start)
                    if wait > 0 and self._stop.wait(min(wait, 1.0)):
                        return
                img = QImage(data, r.width, r.height, r.width * 4, QImage.Format_RGB32).copy()
                if img.width() > self.max_width:
                    img = img.scaledToWidth(self.max_width, Qt.SmoothTransformation)
                with self._lock:
                    self._latest = img
                self.frames += 1
                last_kept = arrived
        except BaseException as e:  # the camera went away: the last picture stays and the recorder is told
            self.error = str(e) or type(e).__name__

    def _rewind(self, r) -> bool:
        if self.live or not self.loop:
            return False
        try:
            r.seek(0)
            return True
        except Exception as e:
            self.error = str(e)
            return False

    @property
    def alive(self) -> bool:
        return self._thread.is_alive() and not self.error

    @property
    def released(self) -> bool:
        """Whether the camera really has been given back (the reading thread ended and closed it)."""
        return self._released

    def close(self, wait: float = 0.7, force: float = 1.5) -> bool:
        """Stops the camera. A read that is stuck (a hung driver, a USB hiccup) is first given `wait` seconds, then the camera's source is shut down from
        here, which makes the stuck read return, and `force` seconds more are given. Returns True when the camera has been released. When it has not
        (nothing made the read return), False: the reading thread closes the reader the moment the read does return, and `released` says when."""
        self._stop.set()
        self._thread.join(timeout=wait)
        if self._thread.is_alive():
            abort = getattr(self._reader, "abort_camera", None)
            if abort is not None:  # (in a thread of its own: a shut-down that hangs in the driver must not hold the caller, whatever it does)
                threading.Thread(target=self._abort, args=(abort,), daemon=True, name="sidenote-camera-abort").start()
            self._thread.join(timeout=force)
        if self._thread.is_alive():
            hold(self)
        return not self._thread.is_alive()

    @staticmethod
    def _abort(abort):
        try:
            abort()
        except Exception:
            pass
