"""The Editor's symbols: chunky, rounded, friendly, in color, each drawn here from simple shapes (no picture files, nothing borrowed).

Every symbol is drawn on a 32 x 32 grid with the seven colors of the Bluebird standard (blue, navy, sky, orange, teal, gray, white): a navy outline, flat color
fills, a little white shine. `pixmap(key, size)` gives it sharp at the screen's pixel ratio; `icon(key, size)` is the same as a QIcon.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Callable, Dict

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

GRID = 32.0


# THE PALETTE OF THE SYMBOLS, in one place: change a color here and every symbol in the program follows. (The seven keys; the
# Bluebird standard. A wider palette for the tool icons only will be a second set here, chosen by the look in use.)
PALETTE = {"blue": "#2F7DE1", "navy": "#1B3A6B", "sky": "#E8F1FC", "orange": "#FF7A3D", "teal": "#1FB5A5", "gray": "#C9D2DE", "white": "#FFFFFF"}


def colors(p: dict | None = None) -> SimpleNamespace:
    """The seven colors: PALETTE, unless another set is given."""
    p = {**PALETTE, **(p or {})}
    q = lambda k, d: QColor(p.get(k, d))
    return SimpleNamespace(b=q("blue", "#2F7DE1"), n=q("navy", "#1B3A6B"), s=q("sky", "#E8F1FC"), o=q("orange", "#FF7A3D"), t=q("teal", "#1FB5A5"),
                           g=q("gray", "#C9D2DE"), w=QColor("#FFFFFF"))


def _line(c, w=2.0) -> QPen:
    return QPen(c, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _dash(c, w=1.8) -> QPen:
    pen = QPen(c, w, Qt.CustomDashLine, Qt.RoundCap, Qt.RoundJoin)
    pen.setDashPattern([1.6, 1.7])
    return pen


def _pts(*xy) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in xy])


def _solid(p, fill, edge, w=2.0):
    p.setPen(_line(edge, w))
    p.setBrush(fill)


def _shine(p, K, x, y, w, h):
    p.setPen(Qt.NoPen)
    c = QColor(K.w)
    c.setAlpha(150)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(x, y, w, h), min(w, h) / 2, min(w, h) / 2)


# ---- marks ----
def g_select(p, K):
    _solid(p, K.b, K.n, 2)
    p.drawPolygon(_pts((8, 4.5), (8, 22.5), (13, 18), (16.4, 25.6), (19.6, 24.2), (16.2, 16.8), (23, 16.4)))
    _shine(p, K, 10.2, 8.2, 2.2, 6)
    _solid(p, K.o, K.n, 1.6)  # the little "move" cross: this is the tool that moves things
    p.drawEllipse(QPointF(24.5, 24.5), 4.2, 4.2)
    p.setPen(_line(K.w, 1.5))
    p.drawLine(QPointF(24.5, 22), QPointF(24.5, 27))
    p.drawLine(QPointF(22, 24.5), QPointF(27, 24.5))


def g_arrow(p, K):
    _solid(p, K.o, K.n, 2)
    p.drawPolygon(_pts((5, 22.5), (18.2, 9.3), (15.2, 6.3), (27, 5), (25.7, 16.8), (22.7, 13.8), (9.5, 27)))
    _shine(p, K, 9.5, 18.2, 8, 2.2)


def g_line(p, K):
    p.setPen(_line(K.n, 5.2))
    p.drawLine(QPointF(6.5, 25.5), QPointF(25.5, 6.5))
    p.setPen(_line(K.b, 3))
    p.drawLine(QPointF(6.5, 25.5), QPointF(25.5, 6.5))
    for x, y in ((6.5, 25.5), (25.5, 6.5)):
        _solid(p, K.w, K.n, 1.8)
        p.drawEllipse(QPointF(x, y), 3, 3)


def g_text(p, K):
    _solid(p, K.s, K.n, 2)
    p.drawRoundedRect(QRectF(4, 5, 24, 22), 5, 5)
    p.setPen(_line(K.n, 3.2))
    p.drawLine(QPointF(10, 11.5), QPointF(22, 11.5))
    p.drawLine(QPointF(16, 11.5), QPointF(16, 23))
    p.setPen(_line(K.b, 3.2))
    p.drawLine(QPointF(12.4, 23), QPointF(19.6, 23))
    _solid(p, K.o, K.n, 1.4)
    p.drawRoundedRect(QRectF(23, 17, 3, 8), 1.4, 1.4)


def g_callout(p, K):
    _solid(p, K.b, K.n, 2)
    path = QPainterPath()
    path.addRoundedRect(QRectF(3.5, 5, 25, 17), 6, 6)
    tail = QPainterPath()
    tail.addPolygon(_pts((8.5, 21), (7, 28.5), (15.5, 21.5)))
    p.drawPath(path.united(tail))
    p.setPen(_line(K.w, 2.2))
    p.drawLine(QPointF(9, 11), QPointF(23, 11))
    p.drawLine(QPointF(9, 16), QPointF(18, 16))


def g_shape(p, K):
    _solid(p, K.b, K.n, 2)
    p.drawRoundedRect(QRectF(3.5, 4.5, 16, 16), 3, 3)
    _solid(p, K.o, K.n, 2)
    p.drawEllipse(QPointF(20.5, 20.5), 8, 8)
    _shine(p, K, 7, 8, 2.2, 6)


def g_box(p, K):
    _solid(p, K.s, K.b, 3)
    p.drawRoundedRect(QRectF(4.5, 7, 23, 18), 2.5, 2.5)


def g_rounded(p, K):
    _solid(p, K.s, K.t, 3)
    p.drawRoundedRect(QRectF(4.5, 7, 23, 18), 8, 8)


def g_ellipse(p, K):
    _solid(p, K.s, K.o, 3)
    p.drawEllipse(QRectF(4.5, 6.5, 23, 19))


def g_stamp(p, K):
    _solid(p, K.t, K.n, 2)
    p.drawRoundedRect(QRectF(11, 3.5, 10, 9), 4, 4)
    p.drawRect(QRectF(13.5, 11, 5, 5))
    _solid(p, K.n, K.n, 2)
    p.drawRoundedRect(QRectF(5.5, 15.5, 21, 6.5), 2.5, 2.5)
    p.setPen(_line(K.o, 3))
    p.drawLine(QPointF(6.5, 27), QPointF(25.5, 27))


def g_step(p, K):
    _solid(p, K.o, K.n, 2)
    p.drawEllipse(QPointF(12.5, 14.5), 9.5, 9.5)
    p.setPen(_line(K.w, 2.6))
    p.drawLine(QPointF(10.5, 10.5), QPointF(13.2, 8.8))
    p.drawLine(QPointF(13.2, 8.8), QPointF(13.2, 20))
    _solid(p, K.t, K.n, 2)
    p.drawEllipse(QPointF(23.5, 22.5), 6, 6)
    p.setPen(_line(K.w, 2))
    p.drawPolyline(_pts((21.2, 20.4), (23.6, 19.4), (25.4, 20.8), (21.4, 25.4), (25.8, 25.4)))


def g_highlight(p, K):
    swash = QColor(K.o)
    swash.setAlpha(150)
    p.setPen(Qt.NoPen)
    p.setBrush(swash)
    p.drawRoundedRect(QRectF(4, 21, 24, 7), 3, 3)
    _solid(p, K.b, K.n, 2)
    p.drawPolygon(_pts((19.5, 4.5), (26.5, 11.5), (15, 22.5), (8, 22.5), (8, 17)))
    p.setPen(_line(K.n, 2))
    p.drawLine(QPointF(15.5, 8.5), QPointF(22.5, 15.5))
    _solid(p, K.w, K.n, 1.8)
    p.drawPolygon(_pts((8, 17), (8, 22.5), (13.2, 22.5)))


def g_blur(p, K):
    for r, a in ((13.5, 70), (10.5, 120), (7.5, 190)):
        c = QColor(K.b)
        c.setAlpha(a)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(16, 17.5), r, r)
    _solid(p, K.b, K.n, 2)
    path = QPainterPath()
    path.moveTo(16, 6.5)
    path.cubicTo(20.5, 12.5, 23, 15.5, 23, 19)
    path.cubicTo(23, 22.9, 19.9, 25.5, 16, 25.5)
    path.cubicTo(12.1, 25.5, 9, 22.9, 9, 19)
    path.cubicTo(9, 15.5, 11.5, 12.5, 16, 6.5)
    p.drawPath(path)
    _shine(p, K, 12.2, 17, 2.2, 5)


def g_redact(p, K):
    _solid(p, K.n, K.n, 2)
    p.drawRoundedRect(QRectF(3.5, 10, 25, 12), 3, 3)
    p.setPen(_line(K.g, 2.2))
    for x in (8.5, 14.5, 20.5):
        p.drawLine(QPointF(x, 14), QPointF(x + 3.5, 14))
        p.drawLine(QPointF(x + 1, 18.5), QPointF(x + 4.5, 18.5))
    _solid(p, K.o, K.n, 1.6)
    p.drawEllipse(QPointF(25.5, 7.5), 3.4, 3.4)


def g_magnify(p, K):
    p.setPen(_line(K.n, 6.4))
    p.drawLine(QPointF(19.5, 19.5), QPointF(27, 27))
    p.setPen(_line(K.o, 3.6))
    p.drawLine(QPointF(19.5, 19.5), QPointF(27, 27))
    _solid(p, K.s, K.n, 2)
    p.drawEllipse(QPointF(13, 13), 9, 9)
    p.setPen(_line(K.b, 3))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(13, 13), 6.2, 6.2)
    _shine(p, K, 8.2, 9, 2.2, 5)


def g_spotlight(p, K):
    _solid(p, K.n, K.n, 2)
    p.drawRoundedRect(QRectF(3.5, 5, 25, 22), 4, 4)
    _solid(p, K.w, K.t, 2.4)
    p.drawEllipse(QPointF(16, 16), 6.6, 6.6)
    _shine(p, K, 12, 11.5, 2.2, 4)


def g_fill(p, K):
    _solid(p, K.b, K.n, 2)
    p.drawPolygon(_pts((15, 4.5), (25.5, 15), (16, 24.5), (5.5, 14)))
    p.setPen(_line(K.w, 2))
    p.drawLine(QPointF(9.5, 12.2), QPointF(20, 12.2))
    _solid(p, K.o, K.n, 1.8)
    path = QPainterPath()
    path.moveTo(26.5, 18)
    path.cubicTo(28.6, 21.4, 29.5, 22.6, 29.5, 24.4)
    path.cubicTo(29.5, 26.6, 28.2, 28, 26.5, 28)
    path.cubicTo(24.8, 28, 23.5, 26.6, 23.5, 24.4)
    path.cubicTo(23.5, 22.6, 24.4, 21.4, 26.5, 18)
    p.drawPath(path)


def g_pen(p, K):
    path = QPainterPath(QPointF(4.5, 22))
    path.cubicTo(7, 8, 12, 6, 14.5, 15)
    path.cubicTo(16.5, 22, 21, 24, 27.5, 9)
    p.setPen(_line(K.n, 6))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setPen(_line(K.o, 3.2))
    p.drawPath(path)


def g_eraser(p, K):
    _solid(p, K.o, K.n, 2)
    p.drawPolygon(_pts((9.5, 25.5), (4, 20), (15, 8.5), (23, 16.5), (14, 25.5)))
    _solid(p, K.s, K.n, 2)
    p.drawPolygon(_pts((15, 8.5), (23, 16.5), (18.8, 20.8), (10.8, 12.8)))
    p.setPen(_line(K.n, 2))
    p.drawLine(QPointF(14, 25.5), QPointF(28, 25.5))


def g_wand(p, K):
    p.setPen(_line(K.n, 5.6))
    p.drawLine(QPointF(5.5, 26.5), QPointF(18, 14))
    p.setPen(_line(K.b, 3))
    p.drawLine(QPointF(5.5, 26.5), QPointF(18, 14))
    p.setPen(_line(K.o, 2.4))
    for a, b in (((22, 4), (22, 11)), ((18.5, 7.5), (25.5, 7.5)), ((26, 14), (28.5, 16.5)), ((12, 7), (14, 9))):
        p.drawLine(QPointF(*a), QPointF(*b))


def g_grab(p, K):
    p.setPen(_dash(K.n))
    p.setBrush(K.s)
    p.drawRoundedRect(QRectF(3.5, 5, 25, 22), 4, 4)
    p.setPen(_line(K.b, 3.4))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(10, 12, 8, 8))
    p.drawLine(QPointF(18, 12.2), QPointF(18, 20))
    _solid(p, K.o, K.n, 1.4)
    p.drawEllipse(QPointF(24, 22.5), 2.6, 2.6)


def g_edit_text(p, K):
    p.setPen(_line(K.n, 3))
    p.drawLine(QPointF(10, 5.5), QPointF(22, 5.5))
    p.drawLine(QPointF(10, 26.5), QPointF(22, 26.5))
    p.drawLine(QPointF(16, 5.5), QPointF(16, 26.5))
    _solid(p, K.o, K.n, 1.6)
    p.drawRoundedRect(QRectF(21.5, 13, 7, 7), 2, 2)


def g_crop(p, K):
    p.setPen(_line(K.n, 4.4))
    p.drawPolyline(_pts((9, 3.5), (9, 23), (28.5, 23)))
    p.drawPolyline(_pts((3.5, 9), (23, 9), (23, 28.5)))
    p.setPen(_line(K.t, 2.2))
    p.drawPolyline(_pts((9, 3.5), (9, 23), (28.5, 23)))
    p.drawPolyline(_pts((3.5, 9), (23, 9), (23, 28.5)))


def g_cutout(p, K):
    _solid(p, K.s, K.n, 2)
    p.drawRoundedRect(QRectF(4, 4.5, 24, 8.5), 2.5, 2.5)
    p.drawRoundedRect(QRectF(4, 19.5, 24, 8), 2.5, 2.5)
    p.setPen(_line(K.o, 2.6))
    zig = _pts((3.5, 16.2), (7.5, 14.4), (11.5, 18), (15.5, 14.4), (19.5, 18), (23.5, 14.4), (28.5, 17))
    p.drawPolyline(zig)


def g_simplify(p, K):
    _solid(p, K.s, K.n, 2)
    p.drawRoundedRect(QRectF(3.5, 5, 25, 22), 4, 4)
    p.setPen(Qt.NoPen)
    p.setBrush(K.b)
    p.drawRoundedRect(QRectF(7, 9, 8, 15), 2, 2)
    p.setBrush(K.o)
    p.drawRoundedRect(QRectF(17.5, 9, 7.5, 4.5), 2, 2)
    p.setBrush(K.t)
    p.drawRoundedRect(QRectF(17.5, 16, 7.5, 3.2), 1.6, 1.6)
    p.drawRoundedRect(QRectF(17.5, 21, 7.5, 3.2), 1.6, 1.6)


def g_sel_rect(p, K):
    p.setPen(_dash(K.n, 2.2))
    p.setBrush(K.s)
    p.drawRoundedRect(QRectF(5, 6, 22, 20), 2.5, 2.5)
    for x, y in ((5, 6), (27, 6), (5, 26), (27, 26)):
        _solid(p, K.b, K.n, 1.4)
        p.drawEllipse(QPointF(x, y), 2.5, 2.5)


def g_sel_ellipse(p, K):
    p.setPen(_dash(K.n, 2.2))
    p.setBrush(K.s)
    p.drawEllipse(QRectF(4.5, 6, 23, 20))
    _solid(p, K.b, K.n, 1.4)
    for x, y in ((16, 6), (16, 26), (4.5, 16), (27.5, 16)):
        p.drawEllipse(QPointF(x, y), 2.4, 2.4)


def g_sel_free(p, K):
    path = QPainterPath(QPointF(6, 18))
    path.cubicTo(3, 6, 17, 3, 24, 8)
    path.cubicTo(29, 13, 20, 16, 17, 25)
    path.cubicTo(11, 28, 7, 23, 6, 18)
    p.setPen(_dash(K.n, 2.2))
    p.setBrush(K.s)
    p.drawPath(path)
    _solid(p, K.o, K.n, 1.4)
    p.drawEllipse(QPointF(6, 18), 2.5, 2.5)


# ---- the rest of the window ----
def g_star(p, K):
    path = QPainterPath()
    cx, cy = 16.0, 17.0
    import math

    for i in range(10):
        r = 12.5 if i % 2 == 0 else 5.6
        a = -math.pi / 2 + i * math.pi / 5
        pt = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    _solid(p, K.o, K.n, 2)
    p.drawPath(path)
    _shine(p, K, 12.6, 10.5, 2, 5)


def g_undo(p, K):
    p.setPen(_line(K.n, 5))
    path = QPainterPath(QPointF(8, 14))
    path.cubicTo(11, 6.5, 24, 6.5, 26, 17)
    path.cubicTo(26.8, 21.5, 24.5, 24.5, 21, 25.5)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setPen(_line(K.b, 2.8))
    p.drawPath(path)
    _solid(p, K.b, K.n, 1.8)
    p.drawPolygon(_pts((3.5, 14.5), (12.5, 8), (13, 19.5)))


def g_redo(p, K):
    p.save()
    p.translate(GRID, 0)
    p.scale(-1, 1)
    g_undo(p, K)
    p.restore()


def g_library(p, K):
    p.setPen(_line(K.n, 3.2))
    for y in (8, 16, 24):
        p.drawLine(QPointF(5.5, y), QPointF(26.5, y))
    p.setPen(_line(K.b, 1.6))
    for y in (8, 16, 24):
        p.drawLine(QPointF(6, y), QPointF(26, y))


def g_capture(p, K):
    _solid(p, K.w, K.n, 2)
    p.drawEllipse(QPointF(16, 16), 11.5, 11.5)
    _solid(p, K.o, K.n, 1.8)
    p.drawEllipse(QPointF(16, 16), 6.4, 6.4)
    _shine(p, K, 12.6, 11.6, 2, 4.4)


def g_create(p, K):
    _solid(p, K.t, K.n, 2)
    p.drawEllipse(QPointF(16, 16), 11.5, 11.5)
    p.setPen(_line(K.w, 3.4))
    p.drawLine(QPointF(16, 9.5), QPointF(16, 22.5))
    p.drawLine(QPointF(9.5, 16), QPointF(22.5, 16))


def g_copy(p, K):
    _solid(p, K.s, K.n, 2)
    p.drawRoundedRect(QRectF(11, 4.5, 16, 19), 3, 3)
    _solid(p, K.b, K.n, 2)
    p.drawRoundedRect(QRectF(5, 9.5, 16, 19), 3, 3)
    p.setPen(_line(K.w, 2))
    p.drawLine(QPointF(9, 15), QPointF(17, 15))
    p.drawLine(QPointF(9, 20), QPointF(15, 20))


def g_save(p, K):
    _solid(p, K.b, K.n, 2)
    p.drawRoundedRect(QRectF(4.5, 4.5, 23, 23), 4, 4)
    _solid(p, K.w, K.n, 1.6)
    p.drawRect(QRectF(9, 4.5, 14, 8.5))
    p.drawRoundedRect(QRectF(9, 18, 14, 9.5), 2, 2)
    p.setPen(_line(K.o, 2.4))
    p.drawLine(QPointF(18.5, 7), QPointF(18.5, 10.8))


def g_effects(p, K):
    p.setPen(_line(K.n, 5))
    p.drawLine(QPointF(5.5, 26.5), QPointF(17, 15))
    p.setPen(_line(K.b, 2.6))
    p.drawLine(QPointF(5.5, 26.5), QPointF(17, 15))
    _solid(p, K.o, K.n, 1.4)
    for cx, cy, r in ((21, 9, 5.2), (11.5, 8, 2.4), (26.5, 20, 2.6)):
        path = QPainterPath()
        path.moveTo(cx, cy - r)
        path.quadTo(cx, cy, cx + r, cy)
        path.quadTo(cx, cy, cx, cy + r)
        path.quadTo(cx, cy, cx - r, cy)
        path.quadTo(cx, cy, cx, cy - r)
        p.drawPath(path)


def g_properties(p, K):
    import math

    cx = cy = 16.0
    path = QPainterPath()
    for i in range(16):
        a = i * math.pi / 8
        r = 12.6 if i % 2 == 0 else 9.6
        a2 = a + math.pi / 16
        for aa, rr in ((a - math.pi / 20, r), (a + math.pi / 20, r)):
            pt = QPointF(cx + rr * math.cos(aa), cy + rr * math.sin(aa))
            path.moveTo(pt) if path.elementCount() == 0 else path.lineTo(pt)
    path.closeSubpath()
    _solid(p, K.b, K.n, 2)
    p.drawPath(path)
    _solid(p, K.w, K.n, 2)
    p.drawEllipse(QPointF(cx, cy), 4.4, 4.4)


def g_recent(p, K):
    _solid(p, K.w, K.n, 2)
    p.drawEllipse(QPointF(16, 16), 11.5, 11.5)
    p.setPen(_line(K.b, 2.8))
    p.drawLine(QPointF(16, 9), QPointF(16, 16))
    p.drawLine(QPointF(16, 16), QPointF(21, 19))


def g_tag(p, K):
    _solid(p, K.t, K.n, 2)
    p.drawPolygon(_pts((4.5, 5.5), (16.5, 5.5), (28, 17), (17, 28), (4.5, 16)))
    _solid(p, K.w, K.n, 1.6)
    p.drawEllipse(QPointF(10.5, 11.5), 2.4, 2.4)


def g_more(p, K):
    for x, c in ((6, K.b), (16, K.o), (26, K.t)):
        _solid(p, c, K.n, 1.6)
        p.drawEllipse(QPointF(x, 16), 3.4, 3.4)


GLYPHS: Dict[str, Callable] = {
    "select": g_select, "arrow": g_arrow, "line": g_line, "text": g_text, "callout": g_callout, "shape": g_shape, "box": g_box, "rounded": g_rounded,
    "ellipse": g_ellipse, "stamp": g_stamp, "step": g_step, "pin": g_step, "highlight": g_highlight, "blur": g_blur, "redact": g_redact, "magnify": g_magnify,
    "spotlight": g_spotlight, "fill": g_fill, "pen": g_pen, "eraser": g_eraser, "wand": g_wand, "grab": g_grab, "edit_text": g_edit_text, "crop": g_crop,
    "cutout": g_cutout, "simplify": g_simplify, "sel_rect": g_sel_rect, "sel_ellipse": g_sel_ellipse, "sel_free": g_sel_free, "star": g_star,
    "undo": g_undo, "redo": g_redo, "library": g_library, "capture": g_capture, "create": g_create, "copy": g_copy, "save": g_save,
    "effects": g_effects, "properties": g_properties, "recent": g_recent, "tag": g_tag, "more": g_more,
}


def draw(p: QPainter, key: str, x: float, y: float, size: float, palette: dict | None = None):
    """Paints the symbol into the square at (x, y) with sides `size`."""
    fn = GLYPHS.get(key)
    if fn is None:
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(x, y)
    p.scale(size / GRID, size / GRID)
    fn(p, colors(palette))
    p.restore()


def pixmap(key: str, size: int = 32, palette: dict | None = None, ratio: float | None = None) -> QPixmap:
    if ratio is None:
        screen = QGuiApplication.primaryScreen()
        ratio = max(1.0, screen.devicePixelRatio() if screen is not None else 1.0)
    pm = QPixmap(int(size * ratio), int(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw(p, key, 0, 0, size, palette)
    p.end()
    return pm


def icon(key: str, size: int = 32, palette: dict | None = None) -> QIcon:
    return QIcon(pixmap(key, size, palette))
