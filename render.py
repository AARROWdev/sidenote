"""Drawing a document: the marks on the picture, and the margin of notes beside it.

The editor's canvas and every export use these same functions, so what is on screen is what is saved.
"""
from __future__ import annotations

import math
import re
from typing import List, Optional, Sequence

import zlib
from collections import OrderedDict

from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPolygonF

from document import BOX_KINDS, LENS_KINDS, LINE_KINDS, MIN_BLUR, SHAPE_KINDS, Document, Item, cursor_picture, shadow_step

PIN_R = 14.0
POINT_K = 1.9  # how far above its spot a pointed pin's round part sits, in pin radii
MARGIN_W = 320.0
NOTE_PX = 16.0
PAD = 16.0
GAP = 10.0

WRAP = Qt.TextWordWrap | Qt.TextWrapAnywhere  # a long address or path with no spaces is broken, not cut off
NOTE_WRAP = Qt.TextWordWrap  # a margin note breaks only between words: with TextWrapAnywhere Qt also broke a word at the line's end ("hidd|en")
_ZWSP = "​"  # a zero-width break point: Qt may break a line there, and nowhere else
TEXT_WRAP = 320.0  # how wide (picture pixels at normal size) a text mark grows before it wraps
LIGHT = dict(bg="#f4f5f7", text="#1b1e24", muted="#6b7280", line="#d5d8de")
DARK = dict(bg="#161a21", text="#e6e8ec", muted="#9aa1ad", line="#2a3039")


def unit(size) -> float:
    """How much bigger than a normal screenshot the picture is: marks and notes grow with it so a 4K capture is still readable.
    It follows the width (a tall scrolling capture is as wide as the window, and its notes are no bigger for being long)."""
    return max(1.0, size.width() / 1400.0)


def layout_margin(anchors: Sequence[float], heights: Sequence[float], total_h: float, gap: float = GAP, pad: float = 12.0):
    """Where each note sits in the margin: as close to its pin's height as the others allow, in order, never overlapping.
    Returns (tops, height_needed). `anchors` are the pins' heights in the picture (in note order), `heights` the notes' heights."""
    n = len(anchors)
    if n == 0:
        return [], total_h
    order = sorted(range(n), key=lambda i: (anchors[i], i))  # notes keep their pins' order top to bottom
    tops = [0.0] * n
    prev_end = pad - gap
    for i in order:
        want = anchors[i] - heights[i] / 2.0
        tops[i] = max(want, prev_end + gap, pad)
        prev_end = tops[i] + heights[i]
    # when the notes need more room than the picture is tall, the margin (and so the exported picture) grows downward
    needed = max(total_h, prev_end + pad)
    return tops, needed


def _font(px: float, bold: bool = False) -> QFont:
    f = QFont()
    f.setPixelSize(max(6, round(px)))
    f.setBold(bold)
    return f


def _contrast(color: QColor) -> QColor:
    lum = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
    return QColor("#111111") if lum > 150 else QColor("#ffffff")


def _arrow_head(a: QPointF, b: QPointF, size: float) -> QPolygonF:
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    spread = math.radians(26)
    p1 = QPointF(b.x() - size * math.cos(ang - spread), b.y() - size * math.sin(ang - spread))
    p2 = QPointF(b.x() - size * math.cos(ang + spread), b.y() - size * math.sin(ang + spread))
    return QPolygonF([b, p1, p2])


def _pin_path(cx: float, cy: float, r: float, shape: str) -> QPainterPath:
    """The badge's outline. A pointed pin is a circle above its spot with a point down to it: (cx, cy) is the spot."""
    path = QPainterPath()
    if shape == "square":
        path.addRoundedRect(QRectF(cx - r, cy - r, 2 * r, 2 * r), r * 0.25, r * 0.25)
    elif shape == "pointed":
        c = QPointF(cx, cy - r * POINT_K)
        path.addEllipse(c, r, r)
        tip = QPainterPath()
        tip.addPolygon(QPolygonF([QPointF(cx, cy), QPointF(cx - r * 0.7, c.y() + r * 0.55), QPointF(cx + r * 0.7, c.y() + r * 0.55)]))
        tip.closeSubpath()
        path = path.united(tip)
    else:
        path.addEllipse(QPointF(cx, cy), r, r)
    return path.simplified()


def paint_pin(p: QPainter, cx: float, cy: float, label, color: QColor, u: float, ring: bool = True,
              outline: Optional[QColor] = None, shape: str = "circle"):
    r = PIN_R * u
    if outline is not None:  # on the notes margin a white or near-black badge needs its own edge to be seen
        p.setPen(QPen(outline, max(1.2, 1.5 * u)))
    elif ring:
        p.setPen(QPen(QColor(255, 255, 255, 230), max(1.5, 2 * u)))
    else:
        p.setPen(Qt.NoPen)
    p.setBrush(QBrush(color))
    p.drawPath(_pin_path(cx, cy, r, shape))
    text = str(label)
    cy_text = cy - r * POINT_K if shape == "pointed" else cy  # a pointed pin's label sits in its round part
    p.setPen(_contrast(color))
    p.setFont(_font(r * (1.15 if len(text) < 2 else 0.95 if len(text) < 3 else 0.75), True))
    p.drawText(QRectF(cx - r, cy_text - r, 2 * r, 2 * r), Qt.AlignCenter, text)


_DASH = {"solid": Qt.SolidLine, "dash": Qt.DashLine, "dot": Qt.DotLine}
SHADOW_OFFSET = 3.0  # picture pixels at normal size


def _end(p: QPainter, tip: QPointF, away: QPointF, style: str, w: float, head: float, c: QColor):
    """The end of a line at `tip`; `away` is a point along the line, back from the tip."""
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(c))
    if style == "arrow":
        p.drawPolygon(_arrow_head(away, tip, head))
    elif style == "round":
        r = max(w * 1.4, head * 0.22)
        p.drawEllipse(tip, r, r)
    elif style == "tee":
        ang = math.atan2(tip.y() - away.y(), tip.x() - away.x()) + math.pi / 2
        dx, dy = math.cos(ang) * head * 0.55, math.sin(ang) * head * 0.55
        p.setPen(QPen(c, w, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(tip.x() - dx, tip.y() - dy), QPointF(tip.x() + dx, tip.y() + dy))


def _paint_line(p: QPainter, it: Item, c: QColor, u: float):
    a, b = QPointF(it.x, it.y), QPointF(it.x2, it.y2)
    w = max(1.0, it.width * u)
    head = max(14.0 * u, w * 3.6)
    d = math.hypot(b.x() - a.x(), b.y() - a.y())
    if d <= 1:
        return
    ux, uy = (b.x() - a.x()) / d, (b.y() - a.y()) / d
    cut_a = head * 0.7 if it.start == "arrow" else 0.0  # the shaft stops where an arrowhead begins
    cut_b = head * 0.7 if it.end == "arrow" else 0.0
    if cut_a + cut_b < d:
        a2 = QPointF(a.x() + ux * cut_a, a.y() + uy * cut_a)
        b2 = QPointF(b.x() - ux * cut_b, b.y() - uy * cut_b)
        p.setPen(QPen(c, w, _DASH.get(it.dash, Qt.SolidLine), Qt.RoundCap if it.dash == "solid" else Qt.FlatCap))
        p.drawLine(a2, b2)
    _end(p, b, a, it.end, w, head, c)
    _end(p, a, b, it.start, w, head, c)


_BLUR_CACHE: "OrderedDict" = OrderedDict()  # softened pieces by what they were made from: a repaint of an unchanged picture is free
_BLUR_CACHE_MAX = 24


def blurred(part: QImage, amount: float) -> QImage:
    """`part` softened (shrunk and grown again in steps: a smooth blur, nothing like a pixelate). A look only: nothing is
    removed from the picture, so this hides nothing for good (Redact does that). Never weaker than MIN_BLUR."""
    part = part.convertToFormat(QImage.Format_ARGB32)
    if part.isNull():
        return part
    w, h = part.width(), part.height()
    f = max(MIN_BLUR, float(amount))
    key = (w, h, round(f, 2), zlib.crc32(bytes(part.constBits())[:part.sizeInBytes()]))
    hit_ = _BLUR_CACHE.get(key)
    if hit_ is not None:
        _BLUR_CACHE.move_to_end(key)
        return hit_
    small = part.scaled(max(1, round(w / f)), max(1, round(h / f)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    mid = small.scaled(max(1, round(w / (f / 2))), max(1, round(h / (f / 2))), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    out = mid.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    _BLUR_CACHE[key] = out
    while len(_BLUR_CACHE) > _BLUR_CACHE_MAX:
        _BLUR_CACHE.popitem(last=False)
    return out


def _blur_rect(it: Item, bounds_: QRect) -> QRect:
    return QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y)).toAlignedRect().intersected(bounds_)


def _lens_path(it: Item, r: QRectF) -> QPainterPath:
    path = QPainterPath()
    if it.shape == "square":
        path.addRoundedRect(r, 6, 6)
    else:
        path.addEllipse(r)
    return path


def paint_lens(p: QPainter, it: Item, below: QImage, u: float):
    """A magnifying lens: what is under its middle, enlarged `zoom` times to fill it, with a ring round it."""
    r = QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y))
    if r.width() < 4 or r.height() < 4:
        return
    z = min(max(it.zoom, 1.2), 8.0)
    sw, sh = r.width() / z, r.height() / z
    src = QRectF(r.center().x() - sw / 2, r.center().y() - sh / 2, sw, sh)
    p.save()
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setOpacity(p.opacity() * min(max(it.opacity, 0.1), 1.0))
        path = _lens_path(it, r)
        if it.shadow:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 90))
            sx, sy = shadow_step(it)
            p.drawPath(path.translated(sx * SHADOW_OFFSET * u, sy * SHADOW_OFFSET * u))
        p.setClipPath(path, Qt.IntersectClip)
        p.drawImage(r, below, src)
        p.setClipping(False)
        p.setPen(QPen(QColor(it.color), max(1.0, it.width * u)))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    finally:
        p.restore()


def paint_spotlight(p: QPainter, it: Item, size):
    """Dims everything outside the lit area (the mark's opacity says how much)."""
    full = QPainterPath()
    full.addRect(QRectF(0, 0, size.width(), size.height()))
    hole = _lens_path(it, QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y)))
    p.save()
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, int(230 * min(max(it.opacity, 0.1), 1.0))))
        p.drawPath(full.subtracted(hole))
    finally:
        p.restore()


def paint_item(p: QPainter, it: Item, number, u: float):
    """One mark, with its opacity and (when it has one) its drop shadow. (A blur needs the picture under it, so paint_marks draws
    it; drawn here it is only its outline.)"""
    p.save()
    try:
        if it.kind in ("blur", "magnify", "spotlight"):  # drawn from the picture under them by paint_marks; here only their outline
            p.setPen(QPen(QColor("#2f9bff"), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y)))
            return
        p.setOpacity(p.opacity() * min(max(it.opacity, 0.1), 1.0))
        if it.shadow and it.kind not in ("pin", "cursor"):
            p.save()
            sx, sy = shadow_step(it)
            p.translate(sx * SHADOW_OFFSET * u, sy * SHADOW_OFFSET * u)
            _paint_one(p, it, number, u, QColor(0, 0, 0, 130))
            p.restore()
        _paint_one(p, it, number, u, None)
    finally:
        p.restore()


def _paint_one(p: QPainter, it: Item, number, u: float, flat: Optional[QColor]):
    """`flat` paints the mark in that one color (its shadow)."""
    c = flat or QColor(it.color)
    p.setRenderHint(QPainter.Antialiasing, True)
    if it.kind == "pin":
        paint_pin(p, it.x, it.y, number, c, u, shape=it.shape)
    elif it.kind == "cursor":  # a mouse pointer: its own picture, at its own size, whole pixels (never smoothed, whatever the zoom)
        r = it.cursor_rect()
        pic = cursor_picture(it.png)
        if not pic.isNull() and not r.isEmpty():
            p.drawImage(r.topLeft(), pic)
    elif it.kind in LINE_KINDS:
        _paint_line(p, it, c, u)
    elif it.kind in SHAPE_KINDS:
        p.setPen(QPen(c, max(1.0, it.width * u), _DASH.get(it.dash, Qt.SolidLine), Qt.SquareCap, Qt.MiterJoin))
        p.setBrush(QBrush(flat or QColor(it.fill)) if it.fill else Qt.NoBrush)
        r = QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y))
        if it.kind == "ellipse":
            p.drawEllipse(r)
        elif it.kind == "rounded":
            rad = min(18.0 * u, min(r.width(), r.height()) / 4.0)
            p.drawRoundedRect(r, rad, rad)
        else:
            p.drawRect(r)
    elif it.kind == "highlight":
        fill = QColor(c)
        fill.setAlpha(95)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(fill))
        p.drawRect(QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y)))
    elif it.kind == "pen":
        if len(it.points) >= 2:
            path = QPainterPath(QPointF(*it.points[0]))
            for pt in it.points[1:]:
                path.lineTo(QPointF(*pt))
            p.setPen(QPen(c, max(1.0, it.width * u), _DASH.get(it.dash, Qt.SolidLine), Qt.RoundCap if it.dash == "solid" else Qt.FlatCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
    elif it.kind == "text" and it.text:
        f = _text_font(it, u)
        box = text_box(it, u)
        pad = 6 * u
        inner = box.adjusted(pad, pad, -pad, -pad)
        flags = WRAP | _ALIGN.get(it.align, Qt.AlignLeft) | Qt.AlignTop
        tails = callout_tails(it, u)
        if it.bg:
            bg = QColor(c)
            bg.setAlpha(min(235, c.alpha()))  # (a shadow stays as see-through as it was)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(bg))
            if tails:  # a callout: the box and its tails are one shape
                shape = QPainterPath()
                shape.addRoundedRect(box, 5 * u, 5 * u)
                for tri in tails:
                    tail = QPainterPath()
                    tail.addPolygon(tri)
                    tail.closeSubpath()
                    shape = shape.united(tail)
                p.drawPath(shape)
            else:
                p.drawRoundedRect(box, 5 * u, 5 * u)
            ink = _contrast(c)
        else:
            ink = c  # no box: the letters themselves are in the mark's color
            if tails:  # no box to grow a tail from: a line from the words to where it points
                p.setPen(QPen(c, max(1.5, 2 * u), Qt.SolidLine, Qt.RoundCap))
                for tri in tails:
                    p.drawLine((tri.at(0) + tri.at(1)) / 2, tri.at(2))
        p.setFont(f)
        if flat is not None:
            ink = flat
        if it.outline and it.outline_w > 0 and flat is None:  # an outline: the letters again, in its color, round the real ones
            o, ow = QColor(it.outline), max(1.0, it.outline_w * u)
            p.setPen(o)
            for k in range(16):
                a = k * math.pi / 8
                p.drawText(inner.translated(ow * math.cos(a), ow * math.sin(a)), flags, it.text)
        p.setPen(ink)
        p.drawText(inner, flags, it.text)


_ALIGN = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}


def _text_font(it: Item, u: float) -> QFont:
    f = _font(it.size * u, it.bold)
    if it.font:
        f.setFamily(it.font)
    f.setItalic(it.italic)
    f.setUnderline(it.underline)
    return f


def callout_tails(it: Item, u: float = 1.0) -> List[QPolygonF]:
    """The triangles of a text mark's tails (Item.points: where each one points): [base left, base right, tip]. A tip inside the box
    makes no tail."""
    if it.kind != "text" or not it.points or not it.text:
        return []
    box = text_box(it, u)
    c = box.center()
    out = []
    for tx, ty in it.points[:4]:
        tip = QPointF(tx, ty)
        if box.contains(tip):
            continue
        dx, dy = tip.x() - c.x(), tip.y() - c.y()
        hw, hh = box.width() / 2, box.height() / 2
        half = max(4.0 * u, min(11.0 * u, min(hw, hh) / 2))
        if abs(dx) * hh > abs(dy) * hw:  # leaves through the left or right side
            sx = hw if dx > 0 else -hw
            ey = max(-hh + half, min(hh - half, dy * hw / abs(dx)))
            base = QPointF(c.x() + sx, c.y() + ey)
            a, b = QPointF(base.x(), base.y() - half), QPointF(base.x(), base.y() + half)
        else:  # through the top or the bottom
            sy = hh if dy > 0 else -hh
            ex = max(-hw + half, min(hw - half, dx * hh / abs(dy))) if dy else 0.0
            base = QPointF(c.x() + ex, c.y() + sy)
            a, b = QPointF(base.x() - half, base.y()), QPointF(base.x() + half, base.y())
        out.append(QPolygonF([a, b, tip]))
    return out


def text_box(it: Item, u: float = 1.0) -> QRectF:
    r = QFontMetrics(_text_font(it, u)).boundingRect(QRect(0, 0, int(TEXT_WRAP * u), 100000), WRAP | Qt.AlignLeft, it.text or " ")
    return QRectF(it.x, it.y, r.width() + 12 * u, r.height() + 12 * u)


def bounds(it: Item, u: float = 1.0) -> QRectF:
    """The area an item occupies (for choosing and moving it)."""
    if it.kind == "pin":
        r = PIN_R * u
        if it.shape == "pointed":  # the round part above its spot, and the point
            return QRectF(it.x - r, it.y - r * (POINT_K + 1), 2 * r, r * (POINT_K + 1))
        return QRectF(it.x - r, it.y - r, 2 * r, 2 * r)
    if it.kind == "cursor":
        return QRectF(it.cursor_rect())
    if it.kind == "text":
        r = text_box(it, u)
        for tri in callout_tails(it, u):
            r = r.united(tri.boundingRect())
        return r
    if it.kind == "pen":
        if not it.points:
            return QRectF()
        xs = [q[0] for q in it.points]
        ys = [q[1] for q in it.points]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-it.width, -it.width, it.width, it.width)
    pad = max(it.width, 6.0) if it.kind in LINE_KINDS + SHAPE_KINDS else 0.0
    return QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y)).adjusted(-pad, -pad, pad, pad)


def hit(it: Item, pt: QPointF, u: float = 1.0) -> bool:
    """Whether a click at `pt` is on the item (thin things get a few pixels of slack)."""
    slack = 6.0 * u
    if it.kind == "cursor":  # the pointer is small: a few pixels round it count
        return bounds(it, u).adjusted(-slack / 2, -slack / 2, slack / 2, slack / 2).contains(pt)
    if it.kind in LINE_KINDS:
        a, b = QPointF(it.x, it.y), QPointF(it.x2, it.y2)
        d = math.hypot(b.x() - a.x(), b.y() - a.y())
        if d < 1:
            return math.hypot(pt.x() - a.x(), pt.y() - a.y()) <= slack + it.width
        t = max(0.0, min(1.0, ((pt.x() - a.x()) * (b.x() - a.x()) + (pt.y() - a.y()) * (b.y() - a.y())) / (d * d)))
        px, py = a.x() + t * (b.x() - a.x()), a.y() + t * (b.y() - a.y())
        return math.hypot(pt.x() - px, pt.y() - py) <= slack + it.width
    if it.kind == "spotlight":  # only its edge: a click inside the lit area goes through to what is there
        r = QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y))
        outer, inner = r.adjusted(-slack, -slack, slack, slack), r.adjusted(slack, slack, -slack, -slack)
        return outer.contains(pt) and not (inner.width() > 0 and inner.height() > 0 and inner.contains(pt))
    if it.kind in SHAPE_KINDS:
        r = QRectF(min(it.x, it.x2), min(it.y, it.y2), abs(it.x2 - it.x), abs(it.y2 - it.y))
        outer = r.adjusted(-slack, -slack, slack, slack)
        inner = r.adjusted(slack, slack, -slack, -slack)
        if it.kind in ("ellipse", "rounded"):  # the real outline, not its rectangle
            def inside(rect: QRectF) -> bool:
                if rect.width() <= 0 or rect.height() <= 0:
                    return False
                path = QPainterPath()
                if it.kind == "ellipse":
                    path.addEllipse(rect)
                else:
                    rad = min(18.0 * u, min(r.width(), r.height()) / 4.0)
                    path.addRoundedRect(rect, rad, rad)
                return path.contains(pt)

            if it.fill:
                return inside(outer)
            return inside(outer) and not inside(inner)
        if it.fill:  # a filled shape is taken anywhere inside
            return outer.contains(pt)
        return outer.contains(pt) and not (inner.width() > 0 and inner.height() > 0 and inner.contains(pt))
    if it.kind == "pen":
        for (x1, y1), (x2, y2) in zip(it.points, it.points[1:]):
            d = math.hypot(x2 - x1, y2 - y1) or 1.0
            t = max(0.0, min(1.0, ((pt.x() - x1) * (x2 - x1) + (pt.y() - y1) * (y2 - y1)) / (d * d)))
            if math.hypot(pt.x() - (x1 + t * (x2 - x1)), pt.y() - (y1 + t * (y2 - y1))) <= slack + it.width:
                return True
        return False
    if it.kind == "text" and it.points:  # a callout: its box, or one of its tails
        if text_box(it, u).contains(pt):
            return True
        for tri in callout_tails(it, u):
            path = QPainterPath()
            path.addPolygon(tri)
            path.closeSubpath()
            if path.contains(pt) or math.hypot(pt.x() - tri.at(2).x(), pt.y() - tri.at(2).y()) <= slack:
                return True
        return False
    return bounds(it, u).contains(pt)


def touches(it: Item, rect: QRectF, u: float = 1.0) -> bool:
    """Whether a band `rect` reaches the mark itself (a diagonal arrow is not reached by the empty corner of its box)."""
    if it.kind in LINE_KINDS:
        pts = [(it.x, it.y), (it.x2, it.y2)]
    elif it.kind == "pen":
        pts = [tuple(q) for q in it.points]
    else:
        return rect.intersects(bounds(it, u))
    if not pts:
        return False
    grow = rect.adjusted(-it.width, -it.width, it.width, it.width)
    if len(pts) == 1:
        return grow.contains(QPointF(*pts[0]))
    edges = [QLineF(grow.topLeft(), grow.topRight()), QLineF(grow.topRight(), grow.bottomRight()),
             QLineF(grow.bottomRight(), grow.bottomLeft()), QLineF(grow.bottomLeft(), grow.topLeft())]
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        if grow.contains(QPointF(x1, y1)) or grow.contains(QPointF(x2, y2)):
            return True
        seg = QLineF(x1, y1, x2, y2)
        if any(seg.intersects(e)[0] == QLineF.BoundedIntersection for e in edges):
            return True
    return False


def note_break_text(text: str, fm: QFontMetrics, width: float) -> str:
    """The note's text with a break point inside each word that is wider than the column (a long address), so it is broken and not cut;
    every other word is left whole, so the note wraps between words only."""
    out = []
    for tok in re.split(r"(\s+)", text):
        if not tok or tok.isspace() or fm.horizontalAdvance(tok) <= width:
            out.append(tok)
            continue
        acc = ""
        for ch in tok:
            if acc and fm.horizontalAdvance(acc + ch) > width:
                out.append(acc + _ZWSP)
                acc = ""
            acc += ch
        out.append(acc)
    return "".join(out)


def _measure_notes(doc: Document, u: float, width: float) -> List[float]:
    f = _font(NOTE_PX * u)
    fm = QFontMetrics(f)
    heights = []
    for pin in doc.pins():
        r = fm.boundingRect(QRect(0, 0, int(width), 1000000), NOTE_WRAP | Qt.AlignLeft, note_break_text(pin.text or " ", fm, width))
        heights.append(max(2 * PIN_R * u * 0.8, float(r.height())))
    return heights


def margin_geometry(doc: Document):
    """(unit, margin width, note tops, total height) for the document as it is exported with its margin."""
    u = unit(doc.base.size())
    mw = MARGIN_W * u
    text_w = mw - 3 * PAD * u - PIN_R * 1.6 * u
    pins = doc.pins()
    heights = _measure_notes(doc, u, text_w)
    tops, needed = layout_margin([p.y for p in pins], heights, float(doc.base.height()), GAP * u, 12 * u)
    return u, mw, tops, heights, needed


def paint_marks(p: QPainter, doc: Document, skip_id: Optional[str] = None, draft_ids=()):
    """Every mark in order. A blur softens the picture as it is at that point (with the marks drawn before it), so what it covers
    is covered. `draft_ids`: blurs being dragged are only outlined until they are let go (softening at every mouse move is slow)."""
    u = unit(doc.base.size())
    n = 0
    below: Optional[QImage] = None  # the picture and the marks so far, kept only when a blur or a lens needs it
    bp: Optional[QPainter] = None
    if any(i.kind in ("blur", "magnify") for i in doc.items):
        below = doc.base.convertToFormat(QImage.Format_ARGB32)
        bp = QPainter(below)
    try:
        for it in doc.items:
            if it.kind == "pin":
                n += 1
            if it.id == skip_id:
                continue
            label = doc.pin_text(n) if it.kind == "pin" else 0
            if it.kind == "blur":
                r = _blur_rect(it, below.rect())
                if it.id in draft_ids or r.width() < 1 or r.height() < 1:
                    paint_item(p, it, label, u)
                else:
                    soft = blurred(below.copy(r), it.amount * max(1.0, u))
                    p.drawImage(r.topLeft(), soft)
                    bp.drawImage(r.topLeft(), soft)
                continue
            if it.kind == "magnify":
                if it.id in draft_ids:
                    paint_item(p, it, label, u)
                else:
                    paint_lens(p, it, below, u)
                    paint_lens(bp, it, below.copy(), u)
                continue
            if it.kind == "spotlight":
                if it.id in draft_ids:
                    paint_item(p, it, label, u)
                else:
                    paint_spotlight(p, it, doc.base.size())
                    if bp is not None:
                        paint_spotlight(bp, it, doc.base.size())
                continue
            paint_item(p, it, label, u)
            if bp is not None:
                paint_item(bp, it, label, u)
    finally:
        if bp is not None:
            bp.end()


def render(doc: Document, with_margin: bool = True, dark: bool = False) -> QImage:
    """The finished picture: the capture, the marks on it and (when there are pins and `with_margin`) the margin of notes."""
    iw, ih = doc.base.width(), doc.base.height()
    pins = doc.pins()
    margin = with_margin and bool(pins)
    u, mw, tops, heights, needed = margin_geometry(doc) if margin else (unit(doc.base.size()), 0.0, [], [], float(ih))
    total_h = int(math.ceil(needed)) if margin else ih
    total_w = iw + (int(math.ceil(mw)) if margin else 0)
    theme = DARK if dark else LIGHT
    out = QImage(total_w, total_h, QImage.Format_ARGB32)
    out.fill(QColor(theme["bg"]) if margin else QColor(0, 0, 0, 0))
    p = QPainter(out)
    try:
        p.drawImage(0, 0, doc.base)
        p.setClipRect(QRectF(0, 0, iw, ih))  # a mark that runs past the picture is cut there, margin or not (it must not cover the notes)
        paint_marks(p, doc)
        p.setClipping(False)
        if margin:
            p.setRenderHint(QPainter.Antialiasing, True)
            f = _font(NOTE_PX * u)
            r = PIN_R * u * 0.8
            text_x = iw + PAD * u + 2 * r + 8 * u
            text_w = mw - (text_x - iw) - PAD * u
            for n, (pin, top, h) in enumerate(zip(pins, tops, heights), 1):
                cy = top + max(r, min(h, 2 * r) / 2.0)
                bx = iw + PAD * u + r
                line = QColor(pin.color)
                line.setAlpha(215)
                p.setPen(QPen(line, max(1.0, 1.6 * u)))
                p.drawLine(QPointF(iw, pin.y), QPointF(bx - r, cy))  # only in the margin: nothing is drawn across the picture
                p.setPen(QPen(QColor(theme["line"]), 1))
                edge = QColor(theme["text"])
                edge.setAlpha(170)
                paint_pin(p, bx, cy, doc.pin_text(n), QColor(pin.color), u * 0.8, ring=False, outline=edge,
                          shape="square" if pin.shape == "square" else "circle")
                p.setPen(QColor(theme["text"]))
                p.setFont(f)
                p.drawText(QRectF(text_x, top, text_w, h + 4), NOTE_WRAP | Qt.AlignLeft | Qt.AlignTop, note_break_text(pin.text, QFontMetrics(f), text_w))
    finally:
        p.end()
    return out
