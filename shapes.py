"""Pictures made of parts of the frozen desktop picture: several areas laid out as they were, or the inside of a freehand shape.

Everything here is a plain function on pictures and points (no screen, no window), so it is tested without one. Positions are
pixels of the picture they are cut from. The result is always ARGB: what was not chosen is transparent.
"""
from __future__ import annotations

import math
from typing import List, Optional, Sequence

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

MAX_AREAS = 12  # most areas in one capture
MIN_SIDE = 3  # a shape or an area narrower or lower than this takes nothing
MIN_GAP = 2  # a freehand point nearer than this (in pixels) to the one before it is left out
MAX_POINTS = 20000  # a freehand path is not allowed to grow without end


def bounds_of(rects: Sequence[QRect]) -> QRect:
    """The smallest rectangle that holds all of them (an empty one when there are none)."""
    box = QRect()
    for r in rects:
        box = box.united(r) if not box.isNull() else QRect(r)
    return box


def clipped_areas(img: QImage, areas: Sequence[QRect]) -> List[QRect]:
    """The areas cut to the picture, with any that has nothing of the picture left dropped."""
    out = []
    for a in areas:
        r = QRect(a).normalized().intersected(img.rect())
        if r.width() > 0 and r.height() > 0:
            out.append(r)
    return out


def compose_areas(img: QImage, areas: Sequence[QRect]) -> Optional[QImage]:
    """One picture holding the smallest rectangle round the areas, with only the areas' pixels from `img` and every other pixel
    transparent (so the areas are laid out as they were on the screen). Areas may overlap: their union is used. None when no
    area has anything of the picture in it."""
    parts = clipped_areas(img, areas)
    if not parts:
        return None
    box = bounds_of(parts)
    out = QImage(box.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(0)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        for r in parts:
            p.drawImage(r.topLeft() - box.topLeft(), img, r)
    finally:
        p.end()
    return out.convertToFormat(QImage.Format_ARGB32)


def add_point(path: List[QPoint], pt: QPoint, last: bool = False) -> bool:
    """Adds `pt` to a freehand path unless it is nearer than MIN_GAP to the point before it (`last`: the end of the line is kept
    whatever, unless it is the very same point). True when it was added."""
    if len(path) >= MAX_POINTS and not last:
        return False
    if path:
        d = pt - path[-1]
        if d.x() == 0 and d.y() == 0:
            return False
        if not last and d.x() * d.x() + d.y() * d.y() < MIN_GAP * MIN_GAP:
            return False
    path.append(QPoint(pt))
    return True


MIN_AREA = 3  # pixels a shape must fill: a line drawn across, or there and back, encloses nothing
MIN_WIDTH = 2.0  # and, for a shape longer than SMALL, it must be this wide on average (its area over its length): a mouse line rounded to whole pixels is a thin zig-zag, not a shape
SMALL = 12  # a shape no longer than this (half its outline) is judged by its area alone


def path_box(points: Sequence[QPoint]) -> QRect:
    """The rectangle a shape fills: from its smallest to its largest x and y (a shape through the corners of 10,10 and 20,20 is 10 x 10)."""
    if not points:
        return QRect()
    xs, ys = [p.x() for p in points], [p.y() for p in points]
    return QRect(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def filled_area(points: Sequence[QPoint]) -> int:
    """About how many pixels the closed shape fills (a straight line, or a line there and back, fills none). Measured on a copy no bigger than 400 pixels a side."""
    b = path_box(points)
    scale = min(1.0, 400.0 / max(1, b.width(), b.height()))
    w, h = max(4, int(b.width() * scale) + 4) // 4 * 4 + 4, max(1, int(b.height() * scale) + 2)
    mask = QImage(w, h, QImage.Format_Alpha8)  # (a width that is a multiple of 4: no padding bytes at the end of a row)
    mask.fill(0)
    p = QPainter(mask)
    p.setRenderHint(QPainter.Antialiasing)  # (the sliver of a zig-zag counts for what it really covers, not for the pixels it happens to touch)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255))
    p.scale(scale, scale)
    p.translate(-b.x() + 1 / scale, -b.y() + 1 / scale)
    p.drawPath(shape_path(points))
    p.end()
    return round(sum(bytes(mask.constBits())) / 255 / (scale * scale))


def half_outline(points: Sequence[QPoint]) -> float:
    """Half the length of the shape's outline, closing line included: the length of a line drawn there and back."""
    total = sum(math.hypot(b.x() - a.x(), b.y() - a.y()) for a, b in zip(points, list(points[1:]) + list(points[:1])))
    return total / 2


def shape_ok(points: Sequence[QPoint]) -> bool:
    """Whether a path can be taken: at least three points, at least MIN_SIDE x MIN_SIDE pixels, and some area inside (not a line)."""
    if len(points) < 3:
        return False
    b = path_box(points)
    if b.width() < MIN_SIDE or b.height() < MIN_SIDE:
        return False
    area, length = filled_area(points), half_outline(points)
    return area >= MIN_AREA and (length <= SMALL or area >= MIN_WIDTH * length)


def shape_path(points: Sequence[QPoint]) -> QPainterPath:
    """The closed shape: the points in order, and a straight line from the last back to the first. A line that crosses itself
    still fills everything it goes round (winding fill)."""
    path = QPainterPath()
    if points:
        path.moveTo(QPointF(points[0]))
        for p in points[1:]:
            path.lineTo(QPointF(p))
        path.closeSubpath()
    path.setFillRule(Qt.WindingFill)
    return path


def compose_shape(img: QImage, points: Sequence[QPoint]) -> Optional[QImage]:
    """The part of `img` inside the shape: a picture the size of the shape's rectangle (cut to the picture) with the pixels inside
    the shape and every other pixel transparent. None when the path is not a shape, or none of it is on the picture."""
    if not shape_ok(points):
        return None
    box = path_box(points).intersected(img.rect())
    if box.width() < 1 or box.height() < 1:
        return None
    out = img.copy(box).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    mask = QImage(box.size(), QImage.Format_ARGB32_Premultiplied)
    mask.fill(0)
    p = QPainter(mask)
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255))
        p.drawPath(shape_path(points).translated(-box.x(), -box.y()))
    finally:
        p.end()
    q = QPainter(out)
    try:
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)  # (what stays is what the mask covers)
        q.drawImage(0, 0, mask)
    finally:
        q.end()
    return out.convertToFormat(QImage.Format_ARGB32)
