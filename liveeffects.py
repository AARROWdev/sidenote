"""What is drawn onto the pictures of a screen recording on top of the screen itself: a halo round the mouse pointer, a ripple where a button was
pressed, the marks drawn live with the pen, and a small picture of the camera in a corner.

Everything here only paints into a picture the recorder is about to hand to the writer, so every one of these effects goes through the one gate
(export.seal_frame, which paints the covers black) afterwards: a cover is black even where a halo, a mark or the camera picture was drawn over it.
Nothing in this module reads the screen, the camera or the mouse: those come in as made-up or real values from the recorder.
"""
from __future__ import annotations

import math
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

LEFT, RIGHT, MIDDLE = 1, 2, 4  # the buttons, as bits

HALO_RADIUS = 30
HALO_COLOR = QColor(255, 214, 0, 90)
RIPPLE_SECONDS = 0.6
RIPPLE_FROM, RIPPLE_TO = 8, 46
RIPPLE_COLORS = {LEFT: QColor(0, 160, 255), RIGHT: QColor(255, 90, 160), MIDDLE: QColor(120, 220, 120)}

PIP_CORNERS = ("tl", "tr", "bl", "br")
PIP_SIZES = {"small": 0.15, "medium": 0.22, "large": 0.30}  # the width of the camera picture as a part of the recorded width
PIP_MARGIN = 14
MIN_FRAME_FOR_CAMERA = (64, 48)  # a recorded area smaller than this (in either direction) shows no camera picture

INK_COLORS = {"red": QColor(255, 59, 48), "yellow": QColor(255, 214, 0), "green": QColor(52, 199, 89), "blue": QColor(10, 132, 255)}
INK_TOOLS = ("pen", "highlighter", "arrow", "box")
INK_WIDTH = {"pen": 4.0, "highlighter": 22.0, "arrow": 5.0, "box": 4.0}
INK_FADE_CHOICES = (0, 3, 6, 10)  # seconds a mark stays; 0 = until it is cleared
INK_FADE_OUT = 0.8  # the last part of a mark's life is spent fading away


def mouse_buttons() -> int:
    """The buttons that are down now or were pressed since this was last asked (a quick click between two beats is not lost). Real input state,
    read with the system's own call; tests pass a made-up function instead."""
    import capture

    u = capture._user32()
    got = 0
    for bit, vk in ((LEFT, 0x01), (RIGHT, 0x02), (MIDDLE, 0x04)):
        if u.GetAsyncKeyState(vk) & 0x8001:
            got |= bit
    return got


# ---- the halo and the ripples ----
class PointerEffects:
    """A soft disc round the pointer and a ring that spreads from the place a button went down. The picture's point of (0, 0) is `origin`
    (the top left of the recorded area, in screen pixels), the pointer and the clicks come in in screen pixels."""

    def __init__(self, halo: bool = False, ripple: bool = False):
        self.halo = bool(halo)
        self.ripple = bool(ripple)
        self._down = 0
        self._ripples: List[Tuple[float, QPoint, int]] = []  # (the time it began, where, which button)

    def feed(self, now: float, pos: Optional[QPoint], buttons: int):
        """Called once a beat with the pointer's place (None when it cannot be read) and the buttons (see mouse_buttons)."""
        fresh = buttons & ~self._down
        self._down = buttons
        if self.ripple and pos is not None:
            for bit in (LEFT, RIGHT, MIDDLE):
                if fresh & bit:
                    self._ripples.append((now, QPoint(pos), bit))

    def paint(self, img: QImage, origin: QPoint, now: float, pos: Optional[QPoint]):
        if not (self.halo or self.ripple):
            return
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self.ripple:
            alive = []
            for t0, at, bit in self._ripples:
                age = now - t0
                if age < 0 or age >= RIPPLE_SECONDS:
                    continue
                alive.append((t0, at, bit))
                k = age / RIPPLE_SECONDS
                r = RIPPLE_FROM + (RIPPLE_TO - RIPPLE_FROM) * (1 - (1 - k) ** 2)
                c = QColor(RIPPLE_COLORS.get(bit, RIPPLE_COLORS[LEFT]))
                c.setAlpha(int(230 * (1 - k)))
                p.setPen(QPen(c, 5 * (1 - 0.5 * k)))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(at - origin), r, r)
            self._ripples = alive
        if self.halo and pos is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(HALO_COLOR)
            c = QPointF(pos - origin)
            p.drawEllipse(c, HALO_RADIUS, HALO_RADIUS)
        p.end()


# ---- the marks drawn live ----
class Mark:
    def __init__(self, tool: str, color: str, points: List[QPoint], born: float):
        self.tool, self.color = tool, color
        self.points = list(points)
        self.born = born  # when it was finished (None while it is being drawn)
        self.done = False


class Ink:
    """The marks drawn while recording, in screen pixels. They fade away `fade` seconds after they were finished (0: they stay until cleared). The
    recorder paints them into every picture; the overlay window shows them to the person drawing."""

    def __init__(self, fade: float = 6.0):
        self.fade = float(fade) if fade in INK_FADE_CHOICES else 6.0
        self.marks: List[Mark] = []
        self.tool = "pen"
        self.color = "red"
        self._open: Optional[Mark] = None

    # -- drawing
    def begin(self, p: QPoint, now: float):
        self._open = Mark(self.tool, self.color, [QPoint(p)], now)
        self.marks.append(self._open)

    def extend(self, p: QPoint):
        m = self._open
        if m is None:
            return
        if m.tool in ("pen", "highlighter"):
            if (p - m.points[-1]).manhattanLength() >= 2:
                m.points.append(QPoint(p))
        else:  # an arrow and a box are two points: where it began and where it is now
            if len(m.points) == 1:
                m.points.append(QPoint(p))
            else:
                m.points[1] = QPoint(p)

    def end(self, p: QPoint, now: float):
        m = self._open
        if m is None:
            return
        self.extend(p)
        m.done, m.born = True, now
        self._open = None
        if m.tool in ("arrow", "box") and (len(m.points) < 2 or (m.points[1] - m.points[0]).manhattanLength() < 3):
            self.marks.remove(m)  # a click without a drag draws no arrow or box

    def clear(self):
        self.marks.clear()
        self._open = None

    def undo(self):
        if self.marks:
            m = self.marks.pop()
            if m is self._open:
                self._open = None

    def expire(self, now: float):
        if self.fade > 0:
            self.marks = [m for m in self.marks if not m.done or now - m.born < self.fade]

    # -- painting
    def paint(self, p: QPainter, origin: QPoint, now: float):
        """Paints every live mark onto `p` (a painter on a picture whose (0, 0) is the screen point `origin`)."""
        self.expire(now)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        for m in self.marks:
            alpha = 1.0
            if m.done and self.fade > 0:
                left = self.fade - (now - m.born)
                if left < INK_FADE_OUT:
                    alpha = max(0.0, left / INK_FADE_OUT)
            c = QColor(INK_COLORS.get(m.color, INK_COLORS["red"]))
            width = INK_WIDTH.get(m.tool, 4.0)
            if m.tool == "highlighter":
                c.setAlpha(int(110 * alpha))
            else:
                c.setAlpha(int(255 * alpha))
            pen = QPen(c, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            pts = [QPointF(q - origin) for q in m.points]
            if m.tool in ("pen", "highlighter"):
                if len(pts) == 1:
                    p.drawPoint(pts[0])
                else:
                    path = QPainterPath(pts[0])
                    for q in pts[1:]:
                        path.lineTo(q)
                    p.drawPath(path)
            elif m.tool == "box" and len(pts) == 2:
                p.drawRect(QRectF(pts[0], pts[1]).normalized())
            elif m.tool == "arrow" and len(pts) == 2:
                _arrow(p, pts[0], pts[1], c, width)
        p.restore()


def _arrow(p: QPainter, a: QPointF, b: QPointF, color: QColor, width: float):
    p.drawLine(a, b)
    ang = math.atan2(a.y() - b.y(), a.x() - b.x())
    size = 12 + width * 2
    for turn in (0.5, -0.5):
        p.drawLine(b, QPointF(b.x() + size * math.cos(ang + turn), b.y() + size * math.sin(ang + turn)))


# ---- the camera's picture ----
def pip_rect(frame: Tuple[int, int], cam: Tuple[int, int], corner: str, size: str) -> QRect:
    """Where the camera's picture goes in a recorded picture of `frame` (width, height): in a corner, as wide as the chosen part of the frame,
    in the camera's own proportions, never larger than half the frame's width or half its height. A recorded area under MIN_FRAME_FOR_CAMERA in either
    direction is too small to hold a camera picture and gets none (an empty rectangle)."""
    fw, fh = frame
    if fw < MIN_FRAME_FOR_CAMERA[0] or fh < MIN_FRAME_FOR_CAMERA[1]:
        return QRect()
    cw, ch = max(1, cam[0]), max(1, cam[1])
    w = max(32, int(fw * PIP_SIZES.get(size, PIP_SIZES["medium"])))
    h = max(24, int(w * ch / cw))
    if h > fh // 2:
        h = max(24, fh // 2)
        w = max(32, int(h * cw / ch))
    if w > fw // 2:
        w = max(32, fw // 2)
        h = max(24, int(w * ch / cw))
    w, h = min(w, fw // 2), min(h, fh // 2)
    m = min(PIP_MARGIN, max(0, (fw - w) // 2), max(0, (fh - h) // 2))
    x = m if corner in ("tl", "bl") else fw - w - m
    y = m if corner in ("tl", "tr") else fh - h - m
    return QRect(x, y, w, h)


def draw_pip(img: QImage, cam: QImage, corner: str = "br", size: str = "medium"):
    """Draws the camera's picture (scaled, with a thin light edge and rounded corners) into a corner of `img`."""
    if cam is None or cam.isNull():
        return
    r = pip_rect((img.width(), img.height()), (cam.width(), cam.height()), corner, size)
    if r.isEmpty():
        return
    scaled = cam.scaled(r.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(r), 10, 10)
    p.setClipPath(path)
    p.drawImage(r.topLeft(), scaled)
    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 220), 2))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(r).adjusted(1, 1, -1, -1), 10, 10)
    p.end()
