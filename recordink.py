"""Drawing on the screen while it is recorded: a see-through window over the recorded area that takes the pen, and a small palette to choose the
tool and the color. The marks live in liveeffects.Ink, in screen pixels; the recorder paints them into every picture itself, and these windows
(Sidenote's own, so kept out of the recording like all of them) only show them to the person drawing.

Drawing is a mode: it is switched on from the recording bar, Esc (or the bar's button) ends it, and ending it clears the marks.
"""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

import capture
import liveeffects
import safetext


def logical_area(region: QRect):
    """(where the recorded area is as a Qt window geometry, the number of screen pixels in one such unit): the area is kept in screen pixels."""
    for r, ratio in capture.screens_logical():
        phys = capture.physical_rect(r, ratio)
        if phys.contains(region.center()):
            return QRect(r.x() + round((region.x() - phys.x()) / ratio), r.y() + round((region.y() - phys.y()) / ratio),
                         max(1, round(region.width() / ratio)), max(1, round(region.height() / ratio))), ratio
    return QRect(region), 1.0


class InkOverlay(QWidget):
    """Covers the recorded area; while it is shown it takes the mouse: press and drag to draw."""

    done = Signal()  # Esc was pressed

    def __init__(self, ink: "liveeffects.Ink", region: QRect, clock: Callable[[], float] = time.monotonic):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.ink, self.region, self._clock = ink, QRect(region), clock
        geo, self.ratio = logical_area(region)
        self.setGeometry(geo)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._drawing = False

    def _screen_point(self, p: QPoint) -> QPoint:
        return QPoint(self.region.x() + round(p.x() * self.ratio), self.region.y() + round(p.y() * self.ratio))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 2))  # (not quite nothing: a fully see-through window lets the mouse through)
        p.scale(1 / self.ratio, 1 / self.ratio)
        self.ink.paint(p, self.region.topLeft(), self._clock())
        p.resetTransform()
        p.setPen(QPen(QColor(255, 255, 255, 200)))
        p.drawText(12, 22, "Drawing: Esc stops")
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drawing = True
            self.ink.begin(self._screen_point(e.position().toPoint()), self._clock())
            self.update()
        elif e.button() == Qt.RightButton:
            self.ink.undo()
            self.update()

    def mouseMoveEvent(self, e):
        if self._drawing:
            self.ink.extend(self._screen_point(e.position().toPoint()))
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drawing:
            self._drawing = False
            self.ink.end(self._screen_point(e.position().toPoint()), self._clock())
            self.update()

    def keyPressEvent(self, e: QKeyEvent):
        if e.key() == Qt.Key_Escape:
            self.done.emit()
        elif e.key() == Qt.Key_Delete:
            self.ink.clear()
            self.update()
        elif e.key() == Qt.Key_Z and e.modifiers() & Qt.ControlModifier:
            self.ink.undo()
            self.update()
        else:
            super().keyPressEvent(e)

    def refresh(self):
        self.update()


class InkPalette(QWidget):
    """The tool, the color, undo and clear, in a small bar beside the recording bar."""

    stopped = Signal()

    def __init__(self, ink: "liveeffects.Ink", overlay: InkOverlay):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.ink, self.overlay = ink, overlay
        self.setStyleSheet("QWidget{background:#1f242c;color:#e6e8ec;} QPushButton{padding:3px 8px;} QPushButton:checked{background:#3a4658;border:1px solid #8fb4ff;}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        self.tools = {}
        for tool, label in (("pen", "Pen"), ("highlighter", "Highlighter"), ("arrow", "Arrow"), ("box", "Box")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, t=tool: self.pick_tool(t))
            self.tools[tool] = b
            lay.addWidget(b)
        self.colors = {}
        for name, c in liveeffects.INK_COLORS.items():
            b = QPushButton("")
            b.setFixedWidth(26)
            b.setCheckable(True)
            b.setStyleSheet(f"QPushButton{{background:{c.name()};}} QPushButton:checked{{border:2px solid white;}}")
            b.setToolTip(safetext.plain(name))
            b.clicked.connect(lambda _c=False, n=name: self.pick_color(n))
            self.colors[name] = b
            lay.addWidget(b)
        undo, clear, stop = QPushButton("Undo"), QPushButton("Clear"), QPushButton("Done")
        undo.clicked.connect(lambda: (ink.undo(), overlay.refresh()))
        clear.clicked.connect(lambda: (ink.clear(), overlay.refresh()))
        stop.clicked.connect(self.stopped.emit)
        for b in (undo, clear, stop):
            lay.addWidget(b)
        self.pick_tool(ink.tool)
        self.pick_color(ink.color)

    def pick_tool(self, tool: str):
        self.ink.tool = tool
        for t, b in self.tools.items():
            b.setChecked(t == tool)

    def pick_color(self, name: str):
        self.ink.color = name
        for n, b in self.colors.items():
            b.setChecked(n == name)

    def place_below(self, bar: QWidget):
        self.adjustSize()
        self.move(bar.x() + max(0, (bar.width() - self.width()) // 2), bar.y() + bar.height() + 4)
