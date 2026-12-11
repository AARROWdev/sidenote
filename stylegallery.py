"""The Style presets gallery of the Editor: a grid of pictures, one for each saved style of the tool in hand. Each picture is drawn from the
style's own properties (its color, its line, its fill, its opacity), so the person sees what a style will draw before choosing it.
A click tells the caller which style was chosen; the caller applies it (the same way the drop-down did)."""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QGridLayout, QLabel, QToolButton, QVBoxLayout, QWidget
from safetext import plain
import safetext

TILE = QSize(52, 38)  # one picture: the size a swatch is drawn at (the screen's pixel ratio is applied when it is painted)
COLUMNS = 4
DEFAULT_INK = "#1B3A6B"


def _ink(props: dict) -> QColor:
    c = QColor(props.get("color") or DEFAULT_INK)
    c.setAlphaF(float(props.get("opacity", 1.0)))
    return c


def dash_pen(color: QColor, width: float, dash: str = "solid", join=Qt.RoundJoin) -> QPen:
    """A pen for a line of this dash ("solid", "dash" or "dot"): the one dash pattern the pictures and the swatches share."""
    pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, join)
    if dash == "dash":
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([3.0, 2.2])
    elif dash == "dot":
        pen.setStyle(Qt.CustomDashLine)
        pen.setDashPattern([0.8, 2.0])
    return pen


def _mark(p: QPainter, tool: str, props: dict, ink: QColor, w: float, h: float):
    """The mark a style draws, on the tile (drawn once for the shadow, which is the same mark in black, and once in the style's own color)."""
    width = min(float(props.get("width", 3)), 9.0)
    dash = props.get("dash", "solid")
    if tool == "text":
        if props.get("bg"):  # a text box: solid in the color, as the mark draws it, with the letters in the contrasting color
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 255))
            p.drawRoundedRect(QRectF(6, 9, w - 12, h - 18), 6, 6)
            ink = QColor("#111111") if ink.lightness() > 140 else QColor("#ffffff")
        f = QFont("Segoe UI", 15)
        f.setBold(bool(props.get("bold", True)))
        f.setItalic(bool(props.get("italic")))
        p.setFont(f)
        p.setPen(ink)
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "Aa")
    elif tool == "highlight":
        # the render draws a highlight at 95/255 of its opacity; the picture uses the same rule, scaled up 1.6 so it shows on the dark panel
        fill = QColor(ink)
        fill.setAlphaF(min(1.0, 1.6 * (95 / 255) * float(props.get("opacity", 1.0))))
        p.setBrush(fill)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(9, 15, w - 18, 16), 3, 3)
    elif tool == "pin":
        p.setBrush(ink)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(w / 2, h / 2), 13, 13)
        p.setPen(QColor("#FFFFFF"))
        f = QFont("Segoe UI", 11)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "1")
    elif tool == "blur":
        # a blur is a soft patch: how strong it is shows in how many soft rings it has (the amount of the style, 6 to 40)
        strength = float(props.get("amount", 12))
        rings = max(1, min(6, round(strength / 6)))
        for k in range(rings):
            c = QColor(ink)
            c.setAlpha(max(20, 150 - k * 22))
            p.setBrush(c)
            p.setPen(Qt.NoPen)
            grow = k * 3.0
            p.drawRoundedRect(QRectF(10 - grow, 11 - grow, w - 20 + 2 * grow, h - 22 + 2 * grow), 6 + grow, 6 + grow)
    elif tool in ("box", "ellipse", "rounded", "redact"):
        p.setPen(dash_pen(ink, max(1.5, width * 0.6), dash))
        p.setBrush(ink if props.get("fill") else Qt.NoBrush)
        rect = QRectF(11, 10, w - 22, h - 20)
        if tool == "ellipse":
            p.drawEllipse(rect)
        elif tool == "rounded":
            p.drawRoundedRect(rect, 7, 7)
        else:
            p.drawRect(rect)
    else:  # arrow, line, pen: a stroke from the lower left to the upper right, with its arrowhead when it has one
        p.setPen(dash_pen(ink, max(1.8, width * 0.7), dash))
        a, b = QPointF(9, h - 10), QPointF(w - 10, 10)
        path = QPainterPath(a)
        if tool == "pen":
            path.cubicTo(QPointF(w * 0.35, 4), QPointF(w * 0.55, h - 4), b)
        else:
            path.lineTo(b)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        if tool == "arrow" and props.get("end", "arrow") == "arrow":
            p.setPen(Qt.NoPen)
            p.setBrush(ink)
            p.drawPolygon([b, QPointF(b.x() - 9, b.y() + 1.5), QPointF(b.x() - 1.5, b.y() + 9)])


def preview(tool: str, props: dict, size: QSize = TILE, ratio: float = 1.0) -> QPixmap:
    """The picture of one style: what the tool draws with these properties, on the panel (no card behind it). A shadow is drawn under the mark."""
    pm = QPixmap(int(size.width() * ratio), int(size.height() * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    w, h = float(size.width()), float(size.height())
    p.setPen(Qt.NoPen)
    ink = _ink(props)
    solid = props.get("dash", "solid") == "solid" and float(props.get("opacity", 1.0)) >= 0.9
    if ink.lightness() < 90 and tool not in ("highlight", "blur") and solid:  # (a dark solid ink on the dark panel gets a light ring; dotted lines and blur tiles do not)
        for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5)):
            p.save()
            p.translate(dx, dy)
            _mark(p, tool, props, QColor(255, 255, 255, 235), w, h)
            p.restore()
    if props.get("shadow") and tool not in ("blur", "highlight", "pin"):
        shade = QColor(0, 0, 0, 90)
        p.save()
        p.translate(2.5, 2.5)
        _mark(p, tool, props, shade, w, h)
        p.restore()
    _mark(p, tool, props, ink, w, h)
    p.end()
    return pm


class StyleGallery(QWidget):
    """The grid of styles: `set_styles` shows them (each with its name as the tooltip), a click emits `chosen` with the style, and a
    right-click emits `menu_requested` with the style and the place of the pointer."""

    chosen = Signal(object)
    menu_requested = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)
        lay.addWidget(self.grid_host)
        self.empty = QLabel(safetext.plain("No saved styles for this tool yet: set the properties, then Save."))
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet("font-size:11px;")
        lay.addWidget(self.empty)
        self.buttons: List[QToolButton] = []
        self.styles: List[dict] = []
        self.current: Optional[str] = None

    def set_styles(self, styles: List[dict], tool: str, starred: Optional[List[bool]] = None, current: Optional[int] = None, ratio: float = 1.0):
        """Shows `styles` (dicts with "name" and "props") for `tool`. `starred` says, for each in turn, whether it is a favorite (by position,
        so two styles with one name stay apart); `current` is the place of the style in use (it is marked)."""
        starred = starred or [False] * len(styles)
        for b in self.buttons:
            b.deleteLater()
        self.buttons, self.styles, self.current = [], list(styles), current
        for i, s in enumerate(self.styles):
            b = QToolButton()
            b.setAutoRaise(True)
            b.setIcon(QIcon(preview(tool, s.get("props", {}), TILE, ratio)))
            b.setIconSize(TILE)
            b.setFixedSize(TILE.width() + 6, TILE.height() + 6)  # (four columns fit the panel: no frame, the swatch is the thing)
            b.setStyleSheet("QToolButton{border:none;background:transparent;padding:0px;}"
                            "QToolButton:hover{background:rgba(127,127,127,0.14);border-radius:5px;}"
                            "QToolButton:checked{background:rgba(127,127,127,0.30);border-radius:5px;}")
            star = "★ " if starred[i] else ""
            b.setToolTip(safetext.plain(star + plain(s["name"])))
            b.setAccessibleName(s["name"])
            b.setCheckable(True)
            b.setChecked(i == current)
            b.clicked.connect(lambda _=False, st=s: self.chosen.emit(st))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, st=s, bb=b: self.menu_requested.emit(st, bb.mapToGlobal(pos)))
            self.grid.addWidget(b, i // COLUMNS, i % COLUMNS)
            self.buttons.append(b)
        self.empty.setVisible(not self.styles)
        self.grid_host.setVisible(bool(self.styles))


class ShadowGrid(QWidget):
    """A 3 x 3 grid for where a drop shadow falls: the middle cell is no shadow; each other cell is a direction (dx, dy). The chosen cell is
    shown pressed. `chosen` gives (dx, dy) when a cell is clicked."""

    chosen = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        self.setStyleSheet("QToolButton{padding:0px;margin:0px;border:none;font-size:11px;font-weight:700;}"
                           "QToolButton:checked{background:rgba(127,127,127,0.35);border-radius:3px;}")  # (no padding inside a cell: the cross is drawn whole)
        grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.cells = {}
        for row, dy in enumerate((-1, 0, 1)):
            for col, dx in enumerate((-1, 0, 1)):
                b = QToolButton()
                b.setCheckable(True)
                b.setFixedSize(18, 18)  # (compact)
                b.setToolTip(safetext.plain("No shadow" if (dx, dy) == (0, 0) else f"Shadow {'top' if dy < 0 else 'bottom' if dy > 0 else ''}{' left' if dx < 0 else ' right' if dx > 0 else ''}".replace("  ", " ").strip()))
                b.clicked.connect(lambda _=False, x=dx, y=dy: self.chosen.emit(x, y))
                self.group.addButton(b)
                self.cells[(dx, dy)] = b
                grid.addWidget(b, row, col)
        self.set_value(False, "1,1")

    def set_value(self, shadow: bool, direction: str):
        """Shows the shadow in use: the cell of its direction, or the middle when there is no shadow."""
        from document import clean_shadow_dir

        dx, dy = (int(v) for v in clean_shadow_dir(direction).split(","))
        key = (dx, dy) if shadow else (0, 0)
        for k, b in self.cells.items():
            b.setChecked(k == key)
            b.setText("×" if k == (0, 0) else "")  # (the middle is "no shadow": a cross, a glyph the look's font has)
