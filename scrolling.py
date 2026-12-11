"""Scrolling capture: a window longer than the screen, taken as several pictures while the window scrolls, joined into one.

`stitch` is plain picture arithmetic (tested with made-up frames): it works out how far the content moved between two
pictures of the same area, ignoring parts that do not move (a sticky header, a footer, a scroll bar) and adds only the new rows.
`ScrollRun` drives a capture one step at a time (grab, scroll, grab ...) through two small functions, so the real screen and the real
window are only touched by the caller.
"""
from __future__ import annotations

import threading
import operator
from collections import Counter
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtGui import QImage, QPainter, QTransform

MAX_FRAMES = 60
MAX_HEIGHT = 30000
MAX_SKIPS = 40  # turns the pointer way may leave alone in a row (the person is busy with the mouse) before the run goes on regardless
MAX_BLINK_SPAN = 40  # rows between the first and last row that changed for "nothing moved" (a caret, a clock)
MAX_PIXELS = 100_000_000  # kept below what the library will open again (store.MAX_PIXELS): a picture saved must be one that can be loaded
MIN_OVERLAP = 0.15  # of the moving part: less overlap than this is not trusted (the content moved too far to be joined safely)
ROW_TOLERANCE = 3  # color levels per channel: rows that differ by no more than this are "the same" (a window's border is drawn with +-1 jitter from one picture to the next)
EDGE_ROWS = 4  # ... but only in this many of the outermost rows at the top and at the bottom, where that jitter was seen (never inside the page: faint grain is not 'the same')
SEAM_ROWS = 8  # rows looked at on each side of a seam when the join is checked
MARK_WIDTH = 40  # a seam passes with rows that differ only when every differing pixel sits in ONE mark this many columns wide ...
MARK_ROWS = 4  # ... and this many rows tall (a caret, a button, a clock over the page); anything wider or taller is content ...
MARK_REPEATS = 3  # ... and the same mark is at the same place in at least this many seams (an overlay is where it is in every picture; the thin top or bottom row of a line of
#                   text at the edge of a blank gap, which the shift search lets go, differs somewhere else each time: a mark that is alone is content)
_WIDE = (-1,)  # a seam whose rows differ in more than one small mark


def _rows(img: QImage, margin: int = 0) -> List[bytes]:
    """The rows of a picture as bytes, without `margin` columns at each side (where a scroll bar sits, whose handle moves)."""
    img = img.convertToFormat(QImage.Format_ARGB32)
    bpl = img.bytesPerLine()
    data = bytes(img.constBits())
    return [data[y * bpl + margin * 4 : y * bpl + (img.width() - margin) * 4] for y in range(img.height())]


def side_margin(width: int) -> int:
    """Columns left out at each side when comparing: enough for a scroll bar at any display scale (17 pixels at 100% is 38 at 225%),
    none for a narrow picture."""
    return max(0, min(56, width // 8)) if width >= 120 else 0


def same_row(x: bytes, y: bytes) -> bool:
    """Whether two rows are the same picture: exactly, or with no pixel differing by more than ROW_TOLERANCE levels in any color (the outer row of a window's
    border was seen to change by one level in a few pixels between two pictures a moment apart, and with exact comparison that made the footer 'move')."""
    if x == y:
        return True
    if len(x) != len(y) or not x:
        return False
    return max(map(abs, map(operator.sub, x, y))) <= ROW_TOLERANCE


def alike_rows(a: List[bytes], b: List[bytes]) -> bool:
    """ONE definition of 'the same picture again', for the run (it ends when two pictures in a row are) and for the join (where it stops, and which pictures it
    does not count as lost): all but a few rows are the same (at most 2%), and the rows that are not all lie in one small block (a blinking caret, a clock: text
    that moved is several blocks, even on a sparse page). The outermost EDGE_ROWS rows at each end may differ by up to ROW_TOLERANCE levels, as a window's
    border does from one picture to the next, so a border that changed at both ends does not make a picture that is the same look new."""
    n = len(a)
    if n != len(b) or n == 0:
        return False
    diff = []
    for i in range(n):
        if a[i] != b[i] and not ((i < EDGE_ROWS or i >= n - EDGE_ROWS) and same_row(a[i], b[i])):
            diff.append(i)
    return len(diff) <= n * 0.02 and (not diff or diff[-1] - diff[0] <= MAX_BLINK_SPAN)


def static_rows(a: List[bytes], b: List[bytes]) -> Tuple[int, int]:
    """How many rows at the top and at the bottom are exactly the same in both pictures. The join measures a header and a footer with measure_static_rows (the
    border rows may be a level off); this is the exact count, for the evidence a failing check keeps and for the tests."""
    n = min(len(a), len(b))
    top = 0
    while top < n and a[top] == b[top]:
        top += 1
    bottom = 0
    while bottom < n - top and a[len(a) - 1 - bottom] == b[len(b) - 1 - bottom]:
        bottom += 1
    return top, bottom


def measure_static_rows(a: List[bytes], b: List[bytes]) -> Tuple[int, int]:
    """static_rows for MEASURING the header and footer only: the outermost EDGE_ROWS rows at each end may differ by up to ROW_TOLERANCE levels (a window's
    border is repainted with +-1 jitter), every row further in must be exactly the same. Never used to decide that a picture is the same again, or that a row
    did not move."""
    n = min(len(a), len(b))
    top = 0
    while top < n and (a[top] == b[top] or (top < EDGE_ROWS and same_row(a[top], b[top]))):
        top += 1
    bottom = 0
    while bottom < n - top and (a[len(a) - 1 - bottom] == b[len(b) - 1 - bottom]
                                or (bottom < EDGE_ROWS and same_row(a[len(a) - 1 - bottom], b[len(b) - 1 - bottom]))):
        bottom += 1
    return top, bottom


def _blank(row: bytes) -> bool:
    """A row of one color all the way across (nothing to recognize it by)."""
    return row == row[:4] * (len(row) // 4)


def find_shift(prev: List[bytes], new: List[bytes], top: int, bottom: int, tolerance: float = 0.02, prefer: Optional[int] = None) -> int:
    """How many rows the moving part scrolled between `prev` and `new` (0 when nothing moved, -1 when no match is found).
    The moving part is rows top .. height-bottom. A shift s fits when the lower part of `prev` equals the upper part of `new`,
    allowing a few rows to differ (a blinking cursor, an animated badge). Of the shifts that fit, the one that matches the most
    rows that have something in them wins (blank rows match at any shift, so on a sparse page the first fit is not the right
    one); a shift whose overlap holds content that does not match is refused. When the overlap has nothing in it at all, every shift that fits is as good as the
    next and the smallest wins; `prefer` (the step most pairs of the capture agree on, which a wheel turn repeats) wins instead when it fits."""
    return find_shift_info(prev, new, top, bottom, tolerance, prefer)[0]


def find_shift_info(prev: List[bytes], new: List[bytes], top: int, bottom: int, tolerance: float = 0.02, prefer: Optional[int] = None) -> Tuple[int, int]:
    """(find_shift's answer, how many rows with content matched in the overlap: 0 means the overlap was blank and the shift is a guess)."""
    h = len(prev)
    mid_p = prev[top : h - bottom]
    mid_n = new[top : h - bottom]
    m = len(mid_p)
    if m == 0 or mid_p == mid_n:
        return 0, 0
    if sum(1 for a, b in zip(mid_p, mid_n) if a != b) <= int(m * tolerance):
        return 0, 0  # a few rows differ (a caret, a clock) and the rest are the same: it did not scroll
    need = max(8, int(m * MIN_OVERLAP))
    has = [not _blank(r) for r in mid_p]
    ahead = [0] * (m + 1)  # ahead[s]: rows with content from s to the end
    for i in range(m - 1, -1, -1):
        ahead[i] = ahead[i + 1] + has[i]
    best, best_key = -1, (-1, 0)
    preferred_fits = False
    for s in range(1, m - need + 1):
        overlap = m - s
        bad = 0
        matched = 0
        allowed = int(overlap * tolerance)
        for i in range(overlap):
            if mid_p[s + i] != mid_n[i]:
                bad += 1
                if bad > allowed:
                    break
            elif has[s + i]:
                matched += 1
        else:
            if ahead[s] and matched * 2 < ahead[s]:
                continue  # content in the overlap that mostly does not match: not this shift
            key = (matched, -s)
            if key > best_key:
                best, best_key = s, key
            if s == prefer and matched == 0:
                preferred_fits = True
    if preferred_fits and best_key[0] == 0:
        return prefer, 0
    return best, max(best_key[0], 0)


class StitchError(Exception):
    def __init__(self, message: str, index: int = 0):
        super().__init__(message)
        self.index = index  # the picture that could not be joined to the one before it (0: the pictures as a whole)


MIN_STATIC_BAND = 8  # columns: a static band narrower than this is not a pane, and is left in


def _without_static_bands(a: List[bytes], b: List[bytes], top: int, bottom: int) -> Tuple[List[bytes], List[bytes]]:
    """The same rows without the bands of columns that are identical in both pictures all the way down (a side pane, a sticky
    banner, a column that never changes): they cannot say how far the rest moved, and when they have content of their own they
    stop rows from matching."""
    if not a or len(a[0]) < MIN_STATIC_BAND * 8:
        return a, b
    moving = range(top, len(a) - bottom)
    if not moving:
        return a, b
    n = len(a[0])
    diff = 0
    for y in moving:  # one big-number XOR per row: a bit is set wherever any row differs
        diff |= int.from_bytes(a[y], "little") ^ int.from_bytes(b[y], "little")
    d = diff.to_bytes(n, "little")
    px = n // 4
    live = [any(d[4 * x : 4 * x + 4]) for x in range(px)]
    keep, x = [], 0
    while x < px:  # runs of columns; a static run is dropped only when it is wide enough to be a pane
        y = x
        while y < px and live[y] == live[x]:
            y += 1
        if live[x] or y - x < MIN_STATIC_BAND:
            keep.append((x * 4, y * 4))
        x = y
    if len(keep) == 1 and keep[0] == (0, n):
        return a, b
    if not keep:
        return a, b
    cut = lambda r: b"".join(r[lo:hi] for lo, hi in keep)
    return [cut(r) for r in a], [cut(r) for r in b]


class _Attempt:
    """One way of joining the pictures (one assumption about the header and footer that do not scroll), and how well its seams check out."""

    def __init__(self, top: int, bottom: int):
        self.top, self.bottom = top, bottom
        self.pieces: List[QImage] = []
        self.footer: Optional[QImage] = None
        self.used = 1
        self.capped = False
        self.seams: List[Tuple[int, int]] = []  # (the picture a piece comes from, how many rows it adds)
        self.bad_seams = 0  # (each seam is checked as it is made: nothing of the rows is kept)


def _most_common(values: List[int]) -> int:
    """The value most pairs agree on (of equally common ones the smaller: a footer taken for taller than it is would hide moving rows)."""
    counts: Dict[int, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    most = max(counts.values())
    return min(v for v, c in counts.items() if c == most)


def _assumptions(measured: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """The (header rows, footer rows) to try, best guess first: what most pairs agree on (one pair whose footer changed must not decide for all of them), then
    the least any pair showed (the older way), then each footer height that was seen, taller first."""
    tops, bottoms = [t for t, _ in measured], [bt for _, bt in measured]
    best_top = _most_common(tops)
    tries = [(best_top, _most_common(bottoms)), (min(tops), min(bottoms))]
    tries += [(best_top, bt) for bt in sorted(set(bottoms), reverse=True)]
    seen, out = set(), []
    for t in tries:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:4]


def _seam_mark(x_rows: List[bytes], y_rows: List[bytes]) -> Optional[tuple]:
    """How two rows above a seam differ: None when they are the same; the place of the mark (first column, last column, rows above the seam of its first and last
    row) when every differing pixel sits in ONE block of at most MARK_WIDTH columns and MARK_ROWS rows; _WIDE otherwise."""
    first_col, last_col, first_row, last_row = None, 0, 0, 0
    n = len(x_rows)
    for k, (x, y) in enumerate(zip(x_rows, y_rows)):
        if x == y:
            continue
        d = (int.from_bytes(x, "little") ^ int.from_bytes(y, "little")).to_bytes(len(x), "little")  # (a byte is set wherever the rows differ)
        lo, hi = (len(d) - len(d.lstrip(b"\0"))) // 4, (len(d.rstrip(b"\0")) - 1) // 4
        if first_col is None:
            first_col, last_col, first_row = lo, hi, k
        else:
            first_col, last_col = min(first_col, lo), max(last_col, hi)
        last_row = k
    if first_col is None:
        return None
    if last_col - first_col >= MARK_WIDTH or last_row - first_row >= MARK_ROWS:
        return _WIDE
    return (first_col, last_col, n - first_row, n - last_row)


def _bad_seams(marks: List[Optional[tuple]]) -> int:
    """How many seams do not check out: those whose rows differ in more than one small mark, and those whose small mark is not repeated at the same place in at least
    MARK_REPEATS seams (a mark that is alone is not an overlay)."""
    seen: Dict[tuple, int] = {}
    for m in marks:
        if m is not None and m != _WIDE:
            seen[m] = seen.get(m, 0) + 1
    return sum(1 for m in marks if m is not None and (m == _WIDE or seen[m] < MARK_REPEATS))


def _seam_mark_at(cut_prev: List[bytes], cut_new: List[bytes], h: int, top: int, bottom: int, s: int, prev_len: int) -> Optional[tuple]:
    """Where a piece starts, the rows just above its first row in its own picture must be the rows the piece before it ends with (they are content). This checks
    one thing well: a footer taken for shorter than it is (the piece before ends with footer rows, and the picture the next piece comes from has content above
    its start). It reads rows the shift search has just matched, and where those rows are blank it says nothing: it is a check for a footer that was measured
    wrong, not a second proof of the shift. The rows are cut like the shift search cut them (a pane that does not scroll is left out). They are compared exactly;
    what is returned says how they differ (see _seam_mark), and _bad_seams decides: a mark that is small AND repeated at the same place in several seams is an
    overlay (a caret, a button, a clock), everything else is content (a footer repeated, or the thin top or bottom row of a line of text at the edge of a blank gap,
    which the shift search lets go: a share of the row's pixels, and a small mark alone, were both tried and both were blind to it). `prev_len` is how many rows the
    piece before it adds (the first piece is the whole moving part)."""
    n = min(SEAM_ROWS, prev_len, h - bottom - s - top)
    if n <= 0:
        return None
    return _seam_mark(cut_prev[h - bottom - n: h - bottom], cut_new[h - bottom - s - n: h - bottom - s])


def _join_with(frames: List[QImage], all_rows: List[List[bytes]], top: int, bottom: int, alike: bool = True, prefer: Optional[int] = None, pairs: int = 0) -> _Attempt:
    """The pieces for one assumption about the header and the footer. Raises StitchError when two pictures cannot be joined. `alike` says whether the run's own
    test for 'the same picture again' (alike_rows) is the join's too: it is for pictures as they were taken, and not for pictures that were turned (a run that scrolled
    sideways judged them on the other rows, and the join must not judge the same pictures on their columns): those stop only when exactly the same, or when
    find_shift says nothing moved. `prefer`: the step most pairs agree on, for the pairs whose overlap is blank (see find_shift), except the last of the `pairs` that were joined (the pair that
    reaches the end of a page moves by less than the step: for it the smallest shift that fits is the better guess)."""
    w, h = frames[0].width(), frames[0].height()
    at = _Attempt(top, bottom)
    infos: List[Tuple[int, int]] = []  # (shift, rows with content that matched) of every joined pair: a pair with none is a guess
    prev_rows = all_rows[0]
    at.pieces = [frames[0]]
    height_so_far = h  # what the result would be tall if it stopped here
    marks: List[Optional[tuple]] = []  # how the rows above each seam differ (small: a place and a size; nothing is kept of the rows)
    stopped_at = None  # the picture the join stopped at because nothing moved (None: it went through them all, or ran into the size limit)
    for i, (f, rows) in enumerate(zip(frames[1:], all_rows[1:]), start=1):
        again = alike_rows(prev_rows, rows) if alike else prev_rows == rows
        if again:
            stopped_at = i
            break  # the same picture again: the end was reached
        cut_prev, cut_new = _without_static_bands(prev_rows, rows, top, bottom)  # (without the columns of a pane that does not scroll: they cannot say how far the rest moved)
        s, matched = find_shift_info(cut_prev, cut_new, top, bottom, prefer=prefer if len(infos) < pairs - 1 else None)
        if s == 0:
            stopped_at = i
            break
        if s < 0:
            raise StitchError("The content moved too far between two pictures to be joined safely.", len(at.pieces))
        # the new rows are the last s rows of the moving part
        if height_so_far + s > MAX_HEIGHT or (height_so_far + s) * w > MAX_PIXELS:  # as much as fits is kept, and the person is told
            at.capped = True
            break
        height_so_far += s
        at.used += 1
        at.pieces.append(f.copy(0, h - bottom - s, w, s))
        infos.append((s, matched))
        marks.append(_seam_mark_at(cut_prev, cut_new, h, top, bottom, s, at.seams[-1][1] if at.seams else h - bottom))
        at.seams.append((i, s))
        at.footer = f.copy(0, h - bottom, w, bottom) if bottom else None
        prev_rows = rows
    if alike and stopped_at is not None and all(alike_rows(prev_rows, all_rows[j]) for j in range(stopped_at, len(frames))):
        at.used = len(frames)  # every picture after the last joined one is that picture again (under the run's own test): none of them is missing from the result
    at.bad_seams = _bad_seams(marks)
    if prefer is None and any(m == 0 for _, m in infos):  # a pair whose overlap was blank was a guess (the smallest shift that fits): when the others agree on a step, that step is the better guess
        sure = [s for s, m in infos if m > 0]
        step, votes = Counter(sure).most_common(1)[0] if sure else (0, 0)
        if votes >= 2 and votes * 2 > len(sure) and any(m == 0 and s != step for s, m in infos[:-1]):  # only a step that most of the pairs with content share (a person who scrolls by hand has none)
            return _join_with(frames, all_rows, top, bottom, alike, prefer=step, pairs=len(infos))
    return at


def stitch(frames: List[QImage], report: Optional[dict] = None, alike: bool = True) -> QImage:
    """Joins pictures of one area taken while its content scrolled. Raises StitchError when two of them cannot be joined. When the
    result would pass the size limit, the pictures that fit are joined and `report` (a dict, when given) says so:
    {"used": how many pictures are in the result, "capped": True}.

    What does not scroll (a header, a footer) is measured for every pair of pictures and the height most pairs agree on is used for all of them. The join is then
    checked at every seam; when a seam does not check out, other assumptions are tried, and when none checks out cleanly the best one is used and `report`
    gets {"warning": ...} so the person can be told (never silently).

    `alike` says whether the run's own test for 'the same picture again' (alike_rows: a caret or a clock may differ) is the join's too. False means exactly the same
    only (pictures that were turned: stitch_horizontal), or that find_shift says nothing moved."""
    if not frames:
        raise StitchError("There is nothing to join.")
    w, h = frames[0].width(), frames[0].height()
    if any(f.width() != w or f.height() != h for f in frames):
        raise StitchError("The pictures are not the same size.")
    margin = side_margin(w)
    all_rows = [_rows(f, margin) for f in frames]
    measured = []
    for a, b in zip(all_rows, all_rows[1:]):
        t, bt = measure_static_rows(a, b)
        if t + bt < h:  # a pair that is the same picture again says nothing about what scrolls
            measured.append((t, bt))
    if not measured:  # every picture was the same: all of them are accounted for by the first
        if report is not None:
            report["used"] = len(frames)
            report["places"] = [(0, 0, h)]
        return frames[0]
    best: Optional[_Attempt] = None
    first_error: Optional[StitchError] = None
    for top, bottom in _assumptions(measured):
        try:
            at = _join_with(frames, all_rows, top, bottom, alike)
        except StitchError as e:
            if first_error is None or e.index > first_error.index:
                first_error = e  # (the one that got furthest: the pictures before it are the ones that can still be kept)
            continue
        # completeness first: a guess that stops early (a tall 'footer' that leaves only blank rows to match) is never better than one that keeps every picture,
        # however clean its seams (it has fewer of them). Among joins that keep the same pictures, the fewest seams that did not line up.
        if best is None or (at.used, -at.bad_seams) > (best.used, -best.bad_seams):
            best = at
        if best.bad_seams == 0 and (best.capped or best.used == len(frames)):
            break  # clean and complete: no need to try more guesses
    if best is None:
        raise first_error
    if best.bad_seams and report is not None:
        report["warning"] = (f"{best.bad_seams} of the joins between pictures did not line up: a few rows may be repeated or missing where the pictures "
                             "meet. Scroll the window and capture again if that matters.")
    if best.capped and report is not None:
        report["capped"] = True
    pieces, footer, bottom = best.pieces, best.footer, best.bottom
    first = pieces[0]
    first_bottom = bottom if len(frames) > 1 else 0
    if report is not None:
        report["used"] = best.used  # (how many of the pictures are in the result: the caller says so when it is fewer than were taken)
        # where each part of the result comes from: (the picture, the first row of it, how many rows), top to bottom (a caller that has taller versions of the same pictures can cut those)
        places = [(0, 0, h - first_bottom)] + [(i, h - bottom - s, s) for i, s in best.seams]
        if footer is not None and best.seams:
            places.append((best.seams[-1][0], h - bottom, bottom))
        report["places"] = places if len(pieces) > 1 else [(0, 0, h)]
    if len(pieces) == 1:
        return first
    # the first picture's own footer sits in the middle of the result if it were kept: cut it, and put the last footer at the end
    body_first = first.copy(0, 0, w, h - first_bottom) if first_bottom else first
    total = body_first.height() + sum(p.height() for p in pieces[1:]) + (footer.height() if footer else 0)
    out = QImage(w, total, QImage.Format_ARGB32)
    out.fill(0xFF000000)
    p = QPainter(out)
    try:
        y = 0
        for part in [body_first] + pieces[1:] + ([footer] if footer else []):
            p.drawImage(0, y, part)
            y += part.height()
    finally:
        p.end()
    return out


def _turned(img: QImage, quarter_turns: int) -> QImage:
    """The picture turned clockwise by whole quarter turns (exact: no pixel is blended)."""
    return img.transformed(QTransform().rotate(90 * quarter_turns))


def stitch_horizontal(frames: List[QImage], report: Optional[dict] = None) -> QImage:
    """The same as `stitch`, for a window whose content moved sideways: the pictures are turned a quarter, joined as a tall picture,
    and turned back. Errors say the same things (the index is the picture that could not be joined)."""
    out = stitch([_turned(f, 1) for f in frames], report, alike=False)  # (the run judged these pictures on their rows as taken, which are the columns here)
    return _turned(out, 3)


class ScrollRun:
    """One scrolling capture, advanced a step at a time by the caller (a timer, so the screen stays responsive).

    grab() returns the picture of the area now; scroll() asks the window to move on. `step()` returns True while there is more."""

    def __init__(self, grab: Callable[[], QImage], scroll: Callable[[], None], max_frames: int = MAX_FRAMES,
                 fallback: Optional[Callable[[], None]] = None):
        self.grab = grab
        self.scroll = scroll
        self.fallback = fallback  # another way to scroll, tried once if the first scroll did not move the window at all
        self._fell_back = False
        self._waited = False
        self._retry = False
        self._skips = 0
        self.joined = 0
        self.join_error = ""
        self.join_warning = ""  # the join went through, but a seam did not line up (see stitch)
        self.frames: List[QImage] = []
        self.max_frames = max_frames
        self.axis = "v"  # which way the content moves: "v" (down), "h" (sideways) or "auto" (try both, keep the one that joins more)
        self.done = False
        self.reason = ""
        self.error = ""

    def stop(self):
        """The person pressed Stop: what has been taken so far is kept."""
        self.done, self.reason = True, "stopped"

    def _same_as_last(self, img: QImage) -> bool:
        return self._alike(img, self.frames[-1])

    @staticmethod
    def _alike(img: QImage, last: QImage) -> bool:
        """Whether the window shows the same thing as the last picture: exactly, or all but a few rows (a blinking caret, a clock)."""
        if img == last:
            return True
        if img.size() != last.size():
            return False
        return alike_rows(_rows(img, side_margin(img.width())), _rows(last, side_margin(img.width())))  # (the join uses the same test: see alike_rows)

    def ended_on_blank(self) -> bool:
        """Whether the run ended because nothing changed AND the part of the last picture that moves is one color all over: pixels cannot tell a page that ends from
        a stretch of blank rows longer than the window (the run stops in it: more than half the page can be missing), so the person is told, and can scroll on and
        capture again. The moving part is judged: not the header and the footer that stay (the height most pairs of pictures that differ agree on, as the join
        measures it: one pair of two mostly blank pictures says that nearly everything stays) and not the columns of a pane that does not scroll, so a window with
        chrome says it too. Only for a run that scrolls down the way it was asked to (a sideways run, or one the person scrolls, is not judged)."""
        if self.reason != "end" or len(self.frames) < 2 or self.axis != "v":
            return False
        margin = side_margin(self.frames[-1].width())
        rows = [_rows(f, margin) for f in self.frames]
        last = rows[-1]
        measured = [measure_static_rows(a, b) for a, b in zip(rows, rows[1:]) if not alike_rows(a, b)]
        top = _most_common([t for t, _ in measured]) if measured else 0
        bottom = _most_common([b for _, b in measured]) if measured else 0
        if top + bottom >= len(last):
            top = bottom = 0
        other = next((r for r in reversed(rows[:-1]) if not alike_rows(r, last)), None)  # a picture with something on it: the columns that are the same in it and in the last are a pane
        cut = _without_static_bands(other, last, top, bottom)[1] if other is not None else last
        moving = cut[top: len(cut) - bottom]
        if not moving:
            return False
        base = Counter(moving).most_common(1)[0][0]  # one color all over, but for a mark (a caret, a button): the same allowance as alike_rows
        odd = [i for i, r in enumerate(moving) if r != base]
        return _blank(base) and len(odd) <= len(moving) * 0.02 and (not odd or odd[-1] - odd[0] <= MAX_BLINK_SPAN)

    def step(self) -> bool:
        if self.done:
            return False
        if self._retry:  # a turn was skipped (the person was using the mouse): no new picture, the same turn again
            self._scroll()
            return True
        img = self.grab()
        if self.frames and self._same_as_last(img):
            if len(self.frames) == 1 and self.fallback and not self._fell_back:
                if not self._waited:
                    self._waited = True  # a window that is slow to answer gets one more turn before the other way is tried
                    return True         # (answering late AND being scrolled the other way as well would move it too far)
                self._fell_back = True
                self.scroll = self.fallback
                self._scroll()
                return True
            self.frames[-1] = img  # the end: the NEWEST picture of this place is the one kept. A window that was still painting its last rows when the first one
            self.done, self.reason = True, "end"  # was taken has finished by now, and a caret or a clock is the same in either (a half-painted last picture used to be kept: )
            return False
        self.frames.append(img)
        if len(self.frames) >= self.max_frames:
            self.done, self.reason = True, "limit"
            return False
        self._scroll()
        return True

    def _scroll(self):
        r = self.scroll()
        if self._fell_back and r is False and self._skips < MAX_SKIPS:
            self._retry, self._skips = True, self._skips + 1  # the pointer way left this turn alone: the same turn is tried at the next tick
        else:
            self._retry, self._skips = False, 0

    def result(self) -> QImage:
        """The pictures joined. When one of them cannot be joined to the one before it, everything before it is still joined
        (`join_error` says what went wrong and `joined` how many pictures are in the result)."""
        n = len(self.frames)
        tries = [self._join(stitch if a == "v" else stitch_horizontal) for a in (("v", "h") if self.axis == "auto" else (self.axis,))]
        good = [t for t in tries if t[0] is not None]
        if not good:
            raise tries[0][3]
        best = max(good, key=lambda t: (t[1], t[0].width() * t[0].height()))  # the way that joined the most pictures
        out, self.joined, self.join_error, _, self.join_warning = best
        return out

    def _join(self, joiner):
        """(picture, pictures joined, what went wrong or "", the error when nothing joined) for one way of joining."""
        return join_frames(joiner, self.frames)

    def join_note(self) -> str:
        """What the person is told about the join of this run's result (read after result()): "" when it went through and every seam lined up."""
        note = ""
        if self.join_error:
            why = self.join_error.rstrip(".")
            if why[1:2].islower() or why[:2] == "A ":  # "The content ..." reads on after a colon as "the content ..."; a message that starts with a name or an acronym keeps it
                why = why[:1].lower() + why[1:]
            note = f"The pictures could not be joined all the way. {self.joined} of {self.taken} are in the picture: {why}."
        if self.join_warning:  # joined, but a seam did not check out: said, never silent
            note = (note + " " if note else "") + self.join_warning
        return note

    @property
    def taken(self) -> int:
        """How many pictures have been taken (what the bar counts)."""
        return len(self.frames)

    def limit_note(self) -> str:
        return f"Stopped after {self.max_frames} pictures."

    def extra_notes(self) -> List[str]:
        """Sentences about how the run went that are not about the join (the caller adds them to the note)."""
        return []


_last_places = None  # `places` of the last join_frames that went through (see stitch): read by a caller that wants to cut taller pictures the same way


def join_frames(joiner, frames: List[QImage]):
    """(picture, pictures joined, what went wrong or "", the error when nothing joined, a warning about seams) for one way of joining `frames`."""
    global _last_places
    n = len(frames)
    rep: dict = {}
    _last_places = None
    try:
        out = joiner(frames, rep)
    except StitchError as e:
        if e.index < 1 or e.index >= n:
            return None, 0, "", e, ""
        again: dict = {}
        kept = joiner(frames[: e.index], again)
        _last_places = again.get("places")
        return kept, e.index, str(e), None, again.get("warning", "")  # (the rows that are kept may have seams that did not line up: that is still said)
    _last_places = rep.get("places")
    used = rep.get("used", n)
    if rep.get("capped"):
        return out, used, "the picture has reached the largest size allowed", None, rep.get("warning", "")
    if used < n:  # never silently short: the picture ends where the join stopped, and the person is told how many pictures are in it
        return out, used, (f"the pictures after picture {used} did not match what came before them (the page may have a stretch of blank rows longer than the "
                           "window, or something on it that changes by itself)"), None, rep.get("warning", "")
    return out, n, "", None, rep.get("warning", "")


class FollowRun(ScrollRun):
    """A capture where the person scrolls the window themselves, up, down or sideways: the area is looked at a few times a second, and
    a picture is kept when the window has settled on something new (or after a few changes in a row, so a long fast scroll still leaves
    enough overlap). It ends when the person presses Stop, or when nothing has changed for a while after they scrolled."""

    IDLE_POLLS = 30  # polls with nothing new before it ends by itself once something was captured
    WAITING_POLLS = 120  # ... and before it gives up waiting for the first scroll
    MAX_CHANGING = 3

    def __init__(self, grab: Callable[[], QImage], max_frames: int = MAX_FRAMES):
        super().__init__(grab, lambda: None, max_frames)
        self.axis = "auto"
        self._candidate: Optional[QImage] = None
        self._changing = 0
        self._idle = 0

    def _keep(self, img: QImage):
        self.frames.append(img)
        self._candidate, self._changing, self._idle = None, 0, 0

    def step(self) -> bool:
        if self.done:
            return False
        img = self.grab()
        if not self.frames:
            self._keep(img)
            return True
        if self._same_as_last(img):  # nothing new (or the person went back to where it was)
            self._candidate, self._changing = None, 0
            self._idle += 1
            if self._idle >= (self.IDLE_POLLS if len(self.frames) > 1 else self.WAITING_POLLS):
                self.done, self.reason = True, "end"
                return False
            return True
        if self._candidate is not None and self._alike(img, self._candidate):  # it has stopped moving: this is the picture
            self._keep(img)
        else:
            self._candidate, self._changing, self._idle = img, self._changing + 1, 0
            if self._changing >= self.MAX_CHANGING:
                self._keep(img)
        if len(self.frames) >= self.max_frames:
            self.done, self.reason = True, "limit"
            return False
        return True


# ---- scrolling both ways: a grid of columns ----
MAX_COLUMNS = 12  # columns (each is a whole top-to-bottom run) a both-ways capture takes before it stops and says so
HOME_NOTCHES = 15  # wheel notches per turn when going back to the top or the left (a page is not scrolled back with the three of a capture step)
HOME_TURNS = 400  # turns going home before it gives up and starts where the window is
MAX_NOTCHES = 40  # wheel notches of one sideways step, at most (a window that moves a pixel a notch is not walked across)
MAX_SETTLE = 6  # pictures waited for while a window is still animating a scroll, before what is there is taken
MAX_STEPBACK = 2  # times a new column is moved back toward the last one when the two pictures do not overlap
STEP_SHARE = 0.6  # of the part that moves, how far a sideways step goes (the pictures of two columns must overlap by MIN_OVERLAP or more)
_AXIS = {"down": "v", "up": "v", "right": "h", "left": "h"}


def sideways_step(a: QImage, b: QImage) -> Tuple[int, int]:
    """(how many columns of pixels the content moved sideways between two pictures of the same area, how wide the part that moves is: a pane that stays is not in it);
    (0, 0) when that cannot be told (nothing moved, or the pictures have too little in common)."""
    ta, tb = _turned(a, 1), _turned(b, 1)
    if ta.size() != tb.size():
        return 0, 0
    margin = side_margin(ta.width())
    ra, rb = _rows(ta, margin), _rows(tb, margin)
    top, bottom = measure_static_rows(ra, rb)
    if top + bottom >= len(ra):
        return 0, 0
    cut_a, cut_b = _without_static_bands(ra, rb, top, bottom)
    s = find_shift(cut_a, cut_b, top, bottom)
    return (s, len(ra) - top - bottom) if s > 0 else (0, 0)


class _Move:
    """Turns the wheel one way: once (`repeat` False) or until the picture stops changing (or is `until`), the way ScrollRun does it: a window that does not answer gets one
    more turn of waiting, and then the other way of scrolling (the pointer way) is tried, but only while no turn has ever moved this axis. step() is True while there is more."""

    def __init__(self, run: "GridRun", direction: str, notches: int, repeat: bool, until: Optional[QImage] = None, home: bool = False, settle: bool = False):
        self.run, self.direction, self.notches, self.repeat, self.until = run, direction, notches, repeat, until
        self.home = home  # going to the top or the left: a picture that does not change means "already there", not "the window ignores the messages" (the real wheel is not tried)
        self.settle = settle  # after the picture changes, wait until it stops changing (a window that animates its scrolling)
        self._settles = 0
        self.axis = _AXIS[direction]
        self.last: Optional[QImage] = None
        self.moved = False  # the picture changed at least once
        self.capped = False  # it stopped because of HOME_TURNS, not because the picture stopped changing
        self._turns = 0
        self._waited = False
        self._provisional = False  # the pointer way is being tried: it counts as the way only when the picture then changes
        self._retry = False
        self._skips = 0

    def _turn(self):
        r = self.run._turn(self.direction, self.notches)
        if self.run._way[self.axis] == "input" and r is False and self._skips < MAX_SKIPS:
            self._retry, self._skips = True, self._skips + 1  # the pointer way left this turn alone (the person is busy with the mouse): the same turn again at the next tick
        else:
            self._retry, self._skips = False, 0

    def step(self) -> bool:
        run = self.run
        if self._retry:
            self._turn()
            return True
        img = run.grab()
        if self.last is None:
            self.last = img
            if self.until is not None and ScrollRun._alike(img, self.until):
                return False
            self._turn()
            return True
        if ScrollRun._alike(img, self.last):
            if self.moved and self.settle:
                return False  # it has stopped
            if not self.moved and run._way[self.axis] is None and (run.fallback is not None or self.home):
                if not self._waited:
                    self._waited = True  # a window that is slow to answer gets one more turn before the other way is tried (and before going home is taken as done)
                    return True
                if self.home or run.fallback is None:
                    return False  # going to the top or the left: nothing moved means it is already there, and the real wheel is not tried for it
                self._provisional = True
                run._way[self.axis] = "input"
                self._waited = False
                self._turn()
                return True
            if self._provisional and not self.moved:
                run._way[self.axis] = None  # neither way moved it: nothing is known about this window's scrolling
            return False
        self.moved = True
        self.last = img
        if run._way[self.axis] is None:
            run._way[self.axis] = "post"
        self._provisional = False
        if self.settle:
            self._settles += 1
            return self._settles < MAX_SETTLE  # look again: has it stopped?
        if not self.repeat or (self.until is not None and ScrollRun._alike(img, self.until)):
            return False
        self._turns += 1
        if self._turns >= HOME_TURNS:
            self.capped = True
            return False
        self._turn()
        return True


def _columns_text(indexes: List[int]) -> str:
    """"Column 2", "Columns 2 and 5", "Columns 2, 5 and 7" (as many as there are: a note must stay short)."""
    nums = [str(i) for i in indexes]
    if len(nums) == 1:
        return f"Column {nums[0]}"
    return "Columns " + ", ".join(nums[:-1]) + " and " + nums[-1]


def _plain(text: str, keep_case: bool = False) -> str:
    """A sentence from another part of the code, to go on after a colon or a bracket: no full stop at the end and a small first letter (as ScrollRun.join_note does)."""
    why = str(text).strip().rstrip(".").strip()
    if not keep_case and (why[1:2].islower() or why[:2] == "A "):
        why = why[:1].lower() + why[1:]
    return why


SHORT_ROWS = 8  # a column this many rows or more shorter than the tallest is a short one


def _compose_places(images: List[QImage], places, height: int) -> QImage:
    """The picture the columns make when each part named in `places` (the column, its first pixel column, how many: from a join of the columns cut to the rows they
    all have) is taken from the full-height column, side by side, on white."""
    total = sum(n for _i, _x, n in places)
    out = QImage(total, height, QImage.Format_ARGB32)
    out.fill(0xFFFFFFFF)
    p = QPainter(out)
    x = 0
    for i, sx, n in places:
        img = images[i]
        p.drawImage(x, 0, img, sx, 0, n, img.height())
        x += n
    p.end()
    return out


def _seams_that_tear(images: List[QImage], places, low: int) -> List[int]:
    """The seams between neighbouring parts of `places` where the taller columns do not agree below row `low` (the rows no join has looked at). At a seam the last
    pixels of the first part (the end of what its column showed) and the pixels just before the next part in its own column are the same stretch of the page
    when the join is right, so they are compared. Blank or equal stripes agree."""
    bad = []
    for k in range(len(places) - 1):
        (i, sx, n), (j, sx2, _n2) = places[k], places[k + 1]
        a, b = images[i], images[j]
        w = min(8, n, sx2)
        rows = min(a.height(), b.height()) - low
        if w < 1 or rows < 4:
            continue
        same = differ = 0
        for y in range(low, low + rows, 2):
            for x in range(w):
                pa, pb = a.pixel(sx + n - w + x, y), b.pixel(sx2 - w + x, y)
                if pa == pb:
                    same += 1
                else:
                    differ += 1
        if differ * 4 > same + differ:  # more than a quarter of the pixels differ: the columns do not line up here
            bad.append(k)
    return bad


def _padded(img: QImage, height: int) -> QImage:
    """The picture on white, `height` rows tall (it is at the top)."""
    out = QImage(img.width(), height, QImage.Format_ARGB32)
    out.fill(0xFFFFFFFF)
    p = QPainter(out)
    p.drawImage(0, 0, img)
    p.end()
    return out


class _Work:
    """One call run on a thread: done() says whether it has finished; result() WAITS for it and gives what it returned, or raises what it raised (as a Future does:
    a Stop that comes while a column is being joined waits for the join, it does not lose it)."""

    def __init__(self, fn, args):
        self._value = None
        self._error: Optional[BaseException] = None
        self._finished = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(fn, args), daemon=True, name="sidenote-grid")
        self._thread.start()

    def _run(self, fn, args):
        try:
            self._value = fn(*args)
        except BaseException as e:
            self._error = e
        finally:
            self._finished.set()

    def done(self) -> bool:
        return self._finished.is_set()

    def result(self):
        self._finished.wait()
        if self._error is not None:
            raise self._error
        return self._value


class GridRun(ScrollRun):
    """A capture of a window's scrolling part when it scrolls down AND sideways ("scroll both ways"), advanced a step at a time like ScrollRun. It goes to the top left
    (up, then left), captures the first column by scrolling down (a ScrollRun, joined with `stitch`), scrolls back up, scrolls sideways by most of a page, captures the next
    column, and so on until the picture no longer moves sideways (or MAX_COLUMNS columns, or the size limit); the columns are then joined sideways with `stitch_horizontal`.
    A pane, header or footer that does not scroll is left out of the matching by those two, as in the other scrolling captures.

    `scroll(direction, notches)` and `fallback(direction, notches)` turn the wheel ("down", "up", "right", "left"; the same two ways ScrollRun is given, posted wheel messages
    and then the real wheel); the pointer way is tried per axis, only while no turn has moved the window that way. `frames` holds the first picture of each column;
    the column pictures are joined off to the side as each is finished (a worker thread: the screen's thread must not wait for seconds), and `result()` joins them sideways."""

    def __init__(self, grab: Callable[[], QImage], scroll: Callable[[str, int], Optional[bool]], fallback: Optional[Callable[[str, int], Optional[bool]]] = None,
                 max_frames: int = MAX_FRAMES, max_columns: int = MAX_COLUMNS):
        super().__init__(grab, lambda: None, max_frames)
        self.axis = "g"
        self.scroll_way, self.fallback = scroll, fallback
        self.max_columns = max_columns
        self._way = {"v": None, "h": None}  # None: no turn has moved the window that way yet; "post" (posted wheel messages) or "input" (the real wheel)
        self._pool = None
        self._wait: Optional[tuple] = None  # (a job running in the worker thread, what to do with what it found)
        self._move: Optional[_Move] = _Move(self, "up", HOME_NOTCHES, True, home=True)
        self._state = "home_up"
        self._col: Optional[ScrollRun] = None
        self._seen = False  # the current column's first picture is in `frames`
        self._v_tried = False  # a column has tried both ways of scrolling down and neither moved the window
        self._columns: List[dict] = []  # each finished column: {"image", "joined", "taken", "msg", "warning", "failed"}
        self._taken = 0  # pictures of the finished columns
        self._notches = 0  # wheel notches of a sideways step (0: not measured yet)
        self._stepped_back = 0  # times the window was taken back toward the last column for a new one
        self._base = (0, 0)  # the step measured from one notch (notches, pixels)
        self._tried_base = False
        self._step_px = 0
        self._notes: List[str] = []
        self._limit_text = ""
        self._at_limit = False  # the last column allowed is done: one more turn sideways tells whether the page really goes on
        self.joined_columns = 0

    # -- what the caller reads --
    @property
    def taken(self) -> int:
        return self._taken + (len(self._col.frames) if self._col is not None else 0)

    @property
    def _fell_back(self) -> bool:
        return "input" in self._way.values()

    @_fell_back.setter
    def _fell_back(self, value):  # (ScrollRun's constructor sets it: here it is read off which way moved the window)
        pass

    def limit_note(self) -> str:
        return self._limit_text or super().limit_note()

    def extra_notes(self) -> List[str]:
        return list(self._notes)

    # -- the worker thread --
    def _submit(self, fn, *args):
        """Runs fn(*args) on a thread of its own and gives an object with done() and result() (concurrent.futures is not used: it reaches for multiprocessing, which
        needs sockets, and the packed program is built without them)."""
        job = _Work(fn, args)
        self._pool = job
        return job

    def _close_pool(self):
        self._pool = None

    # -- turning the wheel --
    def _turn(self, direction: str, notches: int) -> Optional[bool]:
        way = self.fallback if self._way[_AXIS[direction]] == "input" and self.fallback is not None else self.scroll_way
        return way(direction, notches)

    # -- the steps --
    def step(self) -> bool:
        if self.done:
            return False
        if self._wait is not None:
            job, then = self._wait
            if not job.done():
                return True
            self._wait = None
            then(job.result())
            return not self.done
        if self._state == "column":
            return self._step_column()
        if self._move.step():
            return True
        return self._moved(self._state)

    def _moved(self, state: str) -> bool:
        m = self._move
        if state == "home_up":
            if m.capped:
                self._notes.append("The window could not be scrolled all the way up first, so the picture starts where it was.")
            self._state, self._move = "home_left", _Move(self, "left", HOME_NOTCHES, True, home=True)
            return True
        if state == "home_left":
            if m.capped:
                self._notes.append("The window could not be scrolled all the way left first, so the picture starts where it was.")
            return self._start_column()
        if state == "back_up":
            self._state = "probe" if not self._notches else "right"
            self._move = _Move(self, "right", 1 if not self._notches else self._notches, False, settle=True)
            return True
        if state == "probe":  # one notch sideways: how far is that, so a step of most of a page can be chosen
            if not m.moved:
                return self._end("end")
            before = self.frames[-1]
            self._wait = (self._submit(sideways_step, before, m.last), self._measured)
            return True
        if state in ("extra", "stepback"):
            return self._check_column()
        if not m.moved:  # "right": the picture did not move sideways: the right edge was reached
            if self._notches < self._base[0] and not self._tried_base:  # (a step that was shortened may have stopped inside a blank band: the measured step is tried once before it is called the end)
                self._tried_base = True
                top_up = self._base[0] - self._notches  # (the window is already a shortened step on from the last column: only the rest of the measured step is added)
                self._notches, self._step_px = self._base
                self._move = _Move(self, "right", max(1, top_up), False, settle=True)
                return True
            return self._end("end")
        self._tried_base = False
        if self._at_limit:  # the last column allowed, and the page goes on
            self._limit_text = f"Stopped after {self.max_columns} columns: the page goes on to the right."
            return self._end("limit")
        return self._check_column()

    def _measured(self, found: Tuple[int, int]):
        s, wide = found
        if s > 0:
            self._notches = min(MAX_NOTCHES, max(1, round(STEP_SHARE * wide / s)))
            self._step_px = s * self._notches
        else:
            self._notches, self._step_px = 3, 0  # (the step the sideways way of capturing takes)
        self._base = (self._notches, self._step_px)  # (the measured step: a step back for one column is not kept for the next)
        extra = self._notches - 1
        if extra >= 1:
            self._state, self._move = "extra", _Move(self, "right", extra, False, settle=True)
        else:
            self._check_column()

    def _check_column(self) -> bool:
        """The window is where the next column begins: its picture and the last column's first picture must overlap (a step that overshot, because the window was still
        moving when it was measured, would leave a gap). When they do not, the window goes back a little and the step is shorter from then on."""
        before = self.frames[-1]
        now = self.grab()
        if self._stepped_back >= MAX_STEPBACK or ScrollRun._alike(now, before) or not self._step_px:
            self._stepped_back = 0
            self._notches, self._step_px = self._base
            return self._start_column()
        self._wait = (self._submit(sideways_step, before, now), self._checked)
        return True

    def _checked(self, found: Tuple[int, int]):
        if found[0] > 0 or self._notches < 2:  # (it overlaps; or it cannot be told and one notch is as short as a step gets: never taken all the way back)
            if found[0] > 0 and self._stepped_back:  # a shorter step overlaps where the long one did not: the shorter one it is for this column
                pass
            else:  # no step back was needed: a step that was shortened grows again (doubles) toward the measured one
                self._notches = min(self._base[0], self._notches * 2)
                self._step_px = min(self._base[1], self._step_px * 2)
            self._stepped_back = 0
            self._start_column()
            return
        back = self._notches // 2  # no overlap that can be found: half the step back, for this column only
        self._stepped_back += 1
        self._notches -= back
        self._step_px = max(1, self._step_px // 2)
        self._state, self._move = "stepback", _Move(self, "left", back, False, settle=True)

    def _start_column(self) -> bool:
        way = self._way["v"]
        down = lambda: self.scroll_way("down", 3)
        if way == "input" and self.fallback is not None:
            col = ScrollRun(self.grab, lambda: self.fallback("down", 3), self.max_frames)
            col._fell_back = True  # (the pointer way is the way: a turn it leaves alone is tried again)
        else:
            tryable = way is None and self.fallback is not None and not self._v_tried
            col = ScrollRun(self.grab, down, self.max_frames, fallback=(lambda: self.fallback("down", 3)) if tryable else None)
        self._col, self._state, self._move = col, "column", None
        self._seen = False
        return True

    def _step_column(self) -> bool:
        col = self._col
        more = col.step()
        if col.frames and not self._seen:
            self._seen = True
            self.frames.append(col.frames[0])
        if more:
            return True
        if len(col.frames) > 1 and self._way["v"] is None:
            self._way["v"] = "input" if col._fell_back else "post"
        elif len(col.frames) == 1 and col._fell_back:
            self._v_tried = True  # neither way moved the window down: the next columns do not wiggle the pointer again to find out
        self._col = None
        self._taken += len(col.frames)
        frames = col.frames
        self._wait = (self._submit(join_frames, stitch, frames), lambda got, c=col, n=len(frames): self._column_joined(got, c, n))
        return True

    def _column_joined(self, got, col: ScrollRun, n: int):
        img, joined, msg, err, warn = got
        index = len(self._columns) + 1
        failed = err is not None
        if failed:  # nothing of the column could be joined: its first picture stands for it
            img, joined, msg = col.frames[0], 1, f"{err}"
        entry = {"image": img, "joined": joined, "taken": n, "msg": msg, "warning": warn, "failed": failed, "reason": col.reason, "index": index}
        self._columns.append(entry)
        col.frames = []
        if col.reason == "limit":
            self._notes.append(f"Column {index} stopped after {self.max_frames} pictures.")
        self._at_limit = len(self._columns) >= self.max_columns
        w = self.frames[-1].width()
        side = (len(self._columns)) * (self._step_px or w) + w  # about how wide the picture would be with one more column
        if side * img.height() > MAX_PIXELS:
            self._limit_text = f"Stopped after {len(self._columns)} columns: the picture has reached the largest size allowed."
            self._end("limit")
            return
        self._state, self._move = "back_up", _Move(self, "up", HOME_NOTCHES, True, until=self.frames[-1])

    def _end(self, reason: str) -> bool:
        if not self.done:  # (a Stop that came first keeps its own reason)
            self.done, self.reason = True, reason
        return False

    # -- the result --
    def result(self) -> QImage:
        if self._wait is not None:  # stopped while a column was being joined: it is finished here
            job, then = self._wait
            self._wait = None
            then(job.result())
        entries = list(self._columns)
        partial = None
        if self._col is not None and self._col.frames:  # stopped (or failed) in the middle of a column
            col = self._col
            got = join_frames(stitch, col.frames)
            partial = (got, col)
        self._close_pool()
        self.joined = 0
        self.join_error = ""
        self.join_warning = ""
        msgs: List[str] = []
        if partial is not None:
            if entries:
                self._notes.append(f"Column {len(entries) + 1} was not finished, so it is left out.")
            else:
                self._column_joined(partial[0], partial[1], len(partial[1].frames))
                entries = list(self._columns)
        if not entries:
            raise StitchError("There is nothing to join.")
        self._taken = max(self._taken, sum(e["taken"] for e in entries))
        failed = [e["index"] for e in entries if e["failed"]]
        partial_ones = [e for e in entries if not e["failed"] and e["msg"]]
        warned = [e for e in entries if e["warning"]]
        if failed:
            msgs.append(f"{_columns_text(failed)} could not be joined ({_plain(next(e['msg'] for e in entries if e['failed']))}): {'only its first picture is' if len(failed) == 1 else 'only the first picture of each is'} in the result.")
        if partial_ones:
            msgs.append(f"{_columns_text([e['index'] for e in partial_ones])} {'is' if len(partial_ones) == 1 else 'are'} not complete: {_plain(partial_ones[0]['msg'])}.")
        if warned:
            msgs.append(f"{_columns_text([e['index'] for e in warned])}: {_plain(warned[0]['warning'], keep_case=True)}.")
        height = max(e["image"].height() for e in entries)
        low = min(e["image"].height() for e in entries)
        said_short = False
        short = [e["index"] for e in entries if height - e["image"].height() >= SHORT_ROWS]  # (a few rows less is not a short column)
        images = [e["image"] if e["image"].height() == height else _padded(e["image"], height) for e in entries]  # (a column that ended early does not cut the others)
        if len(images) == 1:
            out, self.joined_columns = images[0], 1
        else:
            global _last_places
            got = join_frames(stitch_horizontal, images)
            if short and (got[3] is not None or got[1] < len(images)):  # the white under a short column did not match what is beside it (what is missing there is not white)
                # the places of the columns are measured on the rows they all have, and the full-height columns are put at those places
                _last_places = None
                cut = join_frames(stitch_horizontal, [e["image"].copy(0, 0, e["image"].width(), low) for e in entries])
                places = _last_places
                if cut[3] is None and (got[3] is not None or cut[1] > got[1]):
                    tears = _seams_that_tear([e["image"] for e in entries], places, low) if places else []
                    if places and not tears:
                        got = (_compose_places([e["image"] for e in entries], places, height), *cut[1:])
                        msgs.append(f"{_columns_text(short)} could not be matched below row {low}, so what is below it in the other columns is kept and the space under {'it is' if len(short) == 1 else 'them is'} white.")
                        said_short = True
                    else:
                        got, short = cut, []
                        why = " (the taller columns do not line up with each other below row %d)" % low if tears else ""
                        msgs.append(f"The columns were not all the same height and could not be joined with the space under the short ones filled in{why}, so the picture is cut to the shortest ({low} rows).")
            img, joined, msg, err, warn = got
            if err is not None:
                msgs.append(f"The columns could not be joined sideways ({_plain(err)}): only the first column is in the picture.")
                out, self.joined_columns = images[0], 1
            else:
                out, self.joined_columns = img, joined
                if msg:
                    msgs.append(f"Only {joined} of {len(images)} columns {'is' if joined == 1 else 'are'} in the picture: {_plain(msg)}.")
                if warn:
                    msgs.append(_plain(warn, keep_case=True) + ".")
        shown = [e for e in entries if e["index"] in short and e["index"] <= self.joined_columns and not said_short]  # (only a column that is in the picture is talked about)
        if shown:  # a column that ended early (it could not be joined, hit its limit, or met a long blank stretch) is filled with white below
            who = [e["index"] for e in shown]
            msgs.append(f"{_columns_text(who)} {'is' if len(who) == 1 else 'are'} shorter than the others (the picture is {height} rows tall), so the space below {'it is' if len(who) == 1 else 'them is'} white.")
        self.joined = self._taken
        self.join_warning = " ".join(msgs)
        return out

    def join_note(self) -> str:
        return self.join_warning
