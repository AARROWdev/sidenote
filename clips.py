"""Reading recordings back: one picture at a moment (to look at, step through, or keep as a capture) and the pictures of a stretch (for a
GIF). This module only READS video (mf.VideoReader); anything that writes a video or a GIF goes through export.py, which seals every
picture. A picture read from a recording was sealed when it was recorded.
"""
from __future__ import annotations

from typing import Iterator, List, Optional, Tuple

from PySide6.QtGui import QImage

import mf

MAX_GIF_FRAMES = 600


def _image(data: bytes, w: int, h: int) -> QImage:
    return QImage(data, w, h, w * 4, QImage.Format_RGB32).copy()


def _frame_at(r, t: int) -> Tuple[Optional[QImage], int]:
    r.seek(max(0, t))
    best = None
    while True:
        got = r.read_video()
        if got is None:
            break
        data, ft, _dur = got
        if ft > t and best is not None:
            break
        best = (data, ft)
        if ft > t:
            break
    if best is None:
        return None, 0
    return _image(best[0], r.width, r.height), best[1]


def frame_at(path: str, t: int) -> Tuple[Optional[QImage], int]:
    """The picture on screen at time `t` (100 ns units) and its own time: the last picture that starts at or before `t`, or the first one
    when `t` is before it. (None, 0) when the video has no pictures."""
    with mf.VideoReader(path, audio=False) as r:
        return _frame_at(r, t)


def _step_time(r, t: int, direction: int) -> int:
    fps = max(1.0, r.fps or 30.0)
    _img, here = _frame_at(r, t)
    # (pictures are 1/fps apart; look for the neighbour inside a window of three of them)
    window = int(3 * mf.TICKS / fps)
    lo = max(0, here - window) if direction < 0 else here
    r.seek(lo)
    times = []
    while True:
        got = r.read_video()
        if got is None:
            break
        ft = got[1]
        times.append(ft)
        if ft > here + window:
            break
    if direction < 0:
        before = [x for x in times if x < here]
        return before[-1] if before else here
    after = [x for x in times if x > here]
    return after[0] if after else here


def step_time(path: str, t: int, direction: int) -> int:
    """The time of the picture before (-1) or after (+1) the one at `t`, so a frame stepper moves exactly one picture."""
    with mf.VideoReader(path, audio=False) as r:
        return _step_time(r, t, direction)


class Scrubber:
    """One recording open for looking through it: the reader is opened once and kept (opening one costs a tenth of a second or more, and a slider
    drag asks many times), and "one picture" uses the same reader for both of its questions. The caller must call `close()`."""

    def __init__(self, path: str):
        self.path = path
        self.reader: Optional[mf.VideoReader] = mf.VideoReader(path, audio=False)

    def frame_at(self, t: int) -> Tuple[Optional[QImage], int]:
        return _frame_at(self.reader, t)

    def step_time(self, t: int, direction: int) -> int:
        return _step_time(self.reader, t, direction)

    def close(self):
        if self.reader is not None:
            reader, self.reader = self.reader, None
            reader.close()


def iter_frames_between(path: str, start: int, end: int, every: int, limit: int = MAX_GIF_FRAMES) -> Iterator[QImage]:
    """Pictures from `start` to `end`, one about every `every` ticks (100 ns units), at most `limit`, one at a time (nothing is kept here: the
    caller seals and shrinks each before it asks for the next)."""
    count = 0
    nxt = start
    with mf.VideoReader(path, audio=False) as r:
        r.seek(start)
        while count < limit:
            got = r.read_video()
            if got is None:
                break
            data, ft, dur = got
            if ft + max(dur, 1) <= start:
                continue
            if ft >= end:
                break
            if ft >= nxt or not count:
                count += 1
                yield _image(data, r.width, r.height)
                nxt = max(nxt + every, ft + 1)


def frames_between(path: str, start: int, end: int, every: int, limit: int = MAX_GIF_FRAMES) -> List[QImage]:
    """The same, all at once (small stretches and tests)."""
    return list(iter_frames_between(path, start, end, every, limit))
