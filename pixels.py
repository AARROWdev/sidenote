"""Working on the pixels of the picture itself: choosing an area (rectangle, ellipse, free shape, or by color with the magic wand),
moving, deleting or copying it, flood fill and an eraser.

A choice is a mask: an image the size of the picture whose alpha is 255 where a pixel is chosen. Everything here takes and gives
plain QImages; Document wraps each change in one undo step. These are edits of the picture (like an effect), so they pass the same
gate as everything else on the way out, and they never bring back pixels a redaction destroyed.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

MAX_WAND_PIXELS = 40_000_000  # the magic wand and fill work on the whole picture in memory: a bigger one is refused


def new_mask(size) -> QImage:
    m = QImage(size, QImage.Format_Alpha8)
    m.fill(0)
    return m


def _paint_mask(size, draw) -> QImage:
    m = new_mask(size)
    p = QPainter(m)
    try:
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 255))
        draw(p)
    finally:
        p.end()
    return m


def rect_mask(size, rect: QRect) -> QImage:
    return _paint_mask(size, lambda p: p.drawRect(rect.normalized()))


def ellipse_mask(size, rect: QRect) -> QImage:
    return _paint_mask(size, lambda p: p.drawEllipse(QRectF(rect.normalized())))


def free_mask(size, points: Sequence[Tuple[float, float]]) -> QImage:
    """The area inside a freehand outline (closed from its last point back to its first)."""
    if len(points) < 3:
        return new_mask(size)
    path = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        path.lineTo(QPointF(x, y))
    path.closeSubpath()
    return _paint_mask(size, lambda p: p.drawPath(path))


def is_empty(mask: Optional[QImage]) -> bool:
    return mask is None or bounds(mask).isEmpty()


def bounds(mask: QImage) -> QRect:
    """The smallest rectangle that holds every chosen pixel (empty when none is chosen)."""
    w, h = mask.width(), mask.height()
    data = bytes(mask.constBits())
    stride = mask.bytesPerLine()
    top = left = None
    bottom = right = -1
    empty = bytes(w)
    for y in range(h):
        row = data[y * stride:y * stride + w]
        if row == empty:
            continue
        if top is None:
            top = y
        bottom = y
        first = next(i for i, v in enumerate(row) if v)
        last = w - 1 - next(i for i, v in enumerate(reversed(row)) if v)
        left = first if left is None else min(left, first)
        right = max(right, last)
    if top is None:
        return QRect()
    return QRect(left, top, right - left + 1, bottom - top + 1)


def invert(mask: QImage) -> QImage:
    w, h = mask.width(), mask.height()
    stride = mask.bytesPerLine()
    data = bytes(mask.constBits())
    flip = bytes.maketrans(bytes(range(256)), bytes(255 if i == 0 else 0 for i in range(256)))
    out = bytearray(stride * h)
    for y in range(h):
        out[y * stride:y * stride + w] = data[y * stride:y * stride + w].translate(flip)
    return QImage(bytes(out), w, h, stride, QImage.Format_Alpha8).copy()


def translated(mask: QImage, dx: int, dy: int) -> QImage:
    out = new_mask(mask.size())
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(dx, dy, mask)
    finally:
        p.end()
    return out


# ---- the magic wand and flood fill ------------------------------------------------------------------------------
def _like_rows(img: QImage, x: int, y: int, tol: int) -> Tuple[bytes, int, int, int]:
    """(mask, w, h, row length): one byte per pixel, 255 where the pixel is like the one at (x, y) in every channel (colors and transparency)
    within `tol`. Done a channel at a time on whole rows of bytes (a lookup table, then an AND of big numbers), so a big picture takes
    a fraction of a second, not a pass of Python over every pixel."""
    img = img.convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    raw = bytes(img.constBits())[:img.bytesPerLine() * h]  # B, G, R, A for each pixel
    stride = img.bytesPerLine() // 4
    ref = raw[(y * stride + x) * 4:(y * stride + x) * 4 + 4]
    keep = None
    for c in range(4):
        table = bytes(255 if abs(v - ref[c]) <= tol else 0 for v in range(256))
        m = int.from_bytes(raw[c::4].translate(table), "little")
        keep = m if keep is None else keep & m
    return keep.to_bytes(stride * h, "little"), w, h, stride


def wand_mask(img: QImage, x: int, y: int, tolerance: int = 24, contiguous: bool = True) -> Optional[QImage]:
    """The pixels like the one at (x, y), within `tolerance` (0 to 255, per color channel and transparency): those joined to it
    (contiguous) or all of them. None when (x, y) is outside the picture or the picture is too big for this."""
    w, h = img.width(), img.height()
    if not (0 <= x < w and 0 <= y < h) or w * h > MAX_WAND_PIXELS:
        return None
    like, w, h, stride = _like_rows(img, x, y, max(0, min(255, int(tolerance))))
    out_stride = (w + 3) & ~3  # (rows of a mask are padded to 4 bytes, as Qt wants)
    mask = bytearray(out_stride * h)
    if not contiguous:
        for r in range(h):
            mask[r * out_stride:r * out_stride + w] = like[r * stride:r * stride + w]
    else:
        runs: dict = {}  # row -> sorted [start, end) of the runs of "like" pixels in it (found when the row is first reached)
        seen: set = set()

        def row_runs(r):
            got = runs.get(r)
            if got is None:
                row = like[r * stride:r * stride + w]
                got = runs[r] = [(m.start(), m.end()) for m in _RUNS.finditer(row)]
            return got

        todo = []
        for s, e in row_runs(y):
            if s <= x < e:
                todo.append((y, s, e))
                seen.add((y, s))
        while todo:
            r, s, e = todo.pop()
            mask[r * out_stride + s:r * out_stride + e] = b"\xff" * (e - s)
            for nr in (r - 1, r + 1):
                if 0 <= nr < h:
                    for s2, e2 in row_runs(nr):
                        if s2 >= e:
                            break
                        if e2 > s and (nr, s2) not in seen:
                            seen.add((nr, s2))
                            todo.append((nr, s2, e2))
    return QImage(bytes(mask), w, h, out_stride, QImage.Format_Alpha8).copy()


_RUNS = re.compile(b"\xff+")


# ---- changing the picture ---------------------------------------------------------------------------------------
def _fill_color(color: str) -> QColor:
    c = QColor(color) if color else QColor(0, 0, 0, 0)
    return c if c.isValid() else QColor(0, 0, 0, 0)


def filled(img: QImage, mask: QImage, color: str = "") -> QImage:
    """`img` with the chosen pixels replaced by `color` ("" for transparent)."""
    out = img.convertToFormat(QImage.Format_ARGB32).copy()
    _apply_mask(out, invert(mask))  # the chosen pixels are cleared
    layer = QImage(out.size(), QImage.Format_ARGB32)
    layer.fill(_fill_color(color))
    _apply_mask(layer, mask)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawImage(0, 0, layer)
    finally:
        p.end()
    return out


def _apply_mask(img: QImage, mask: QImage):
    """Makes `img` transparent wherever the mask is not chosen."""
    p = QPainter(img)
    try:
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mask)
    finally:
        p.end()


def lifted(img: QImage, mask: QImage) -> Tuple[QImage, QRect]:
    """The chosen pixels as a picture of their own (transparent elsewhere), cut to the smallest rectangle that holds them, and where that
    rectangle is in the picture."""
    r = bounds(mask)
    if r.isEmpty():
        return QImage(), QRect()
    part = img.convertToFormat(QImage.Format_ARGB32).copy(r)
    _apply_mask(part, mask.copy(r))
    return part, r


def moved(img: QImage, mask: QImage, dx: int, dy: int, behind: str = "") -> QImage:
    """The chosen pixels cut out and put down again `dx`, `dy` further on; where they were is left `behind` ("" for transparent, or a color).
    What is carried off the edge of the picture is lost."""
    part, r = lifted(img, mask)
    if part.isNull():
        return img.convertToFormat(QImage.Format_ARGB32).copy()
    cleared = filled(img, mask, behind)
    p = QPainter(cleared)
    try:
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawImage(r.x() + dx, r.y() + dy, part)
    finally:
        p.end()
    return cleared


def flood_filled(img: QImage, x: int, y: int, color: str, tolerance: int = 24) -> Optional[QImage]:
    """The picture with the area joined to (x, y) and like it painted `color` ("" for transparent); None when there is nothing to do."""
    mask = wand_mask(img, x, y, tolerance, True)
    if mask is None or is_empty(mask):
        return None
    return filled(img, mask, color)


def erased(img: QImage, points: Sequence[Tuple[float, float]], size: float) -> QImage:
    """The picture with a round brush of this diameter rubbed along `points` (transparent where it passed)."""
    out = img.convertToFormat(QImage.Format_ARGB32).copy()
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(Qt.black, max(1.0, size), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        pts = list(points)
        if len(pts) == 1:
            r = max(1.0, size) / 2
            p.setPen(Qt.NoPen)  # (the pen would add its own width round the dot: twice the size of a dragged stroke)
            p.setBrush(Qt.black)
            p.drawEllipse(QPointF(*pts[0]), r, r)
        else:
            for a, b in zip(pts, pts[1:]):
                p.drawLine(QPointF(*a), QPointF(*b))
    finally:
        p.end()
    return out
