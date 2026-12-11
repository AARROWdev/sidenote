"""The color drop-down of the editor: a popup with the presets, the person's own colors, the eyedropper, a chooser and a #RRGGBB entry.

The swatches are one focus stop: Tab enters a row of swatches once and Tab leaves it; the arrow keys move between swatches (wrapping
at the row's ends); Enter or Space takes the color; the focused swatch has a ring, and its screen-reader name is its color."""
from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget
import safetext


class SwatchRow(QWidget):
    """A row of color swatches that is one focus stop. `picked(color)` is emitted when a swatch is chosen."""

    picked = Signal(str)

    def __init__(self, colors: List[str], name: str, size: int = 20, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)
        self.colors: List[str] = []
        self.index = 0
        self.buttons: List[QPushButton] = []
        self._size = size
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(3, 3, 3, 3)
        self._lay.setSpacing(3)
        self.set_colors(colors)

    def set_colors(self, colors: List[str]):
        for b in self.buttons:
            self._lay.removeWidget(b)
            b.deleteLater()
        self.buttons, self.colors = [], list(colors)
        self.index = min(self.index, max(0, len(self.colors) - 1))
        for i, c in enumerate(self.colors):
            b = QPushButton()
            b.setFixedSize(self._size, self._size)
            b.setFocusPolicy(Qt.NoFocus)  # (the row is the focus stop: the swatches are not Tab stops of their own)
            b.setStyleSheet(f"background:{c};border:1px solid #555;border-radius:3px;")
            b.setAccessibleName(c.upper())
            b.setToolTip(safetext.plain(c.upper()))
            b.clicked.connect(lambda _=False, col=c, k=i: self._choose(k, col))
            self._lay.addWidget(b)
            self.buttons.append(b)
        self._lay.addStretch(1)
        self.setAccessibleDescription(self._describe())
        self.update()

    def _describe(self) -> str:
        return f"{self.colors[self.index].upper()}, {self.index + 1} of {len(self.colors)}" if self.colors else ""

    def _choose(self, i: int, color: str):
        self.index = i
        self.setAccessibleDescription(self._describe())
        self.update()
        self.picked.emit(color)

    def keyPressEvent(self, ev):
        n = len(self.colors)
        k = ev.key()
        if n and k == Qt.Key_Right:
            self.index = (self.index + 1) % n
        elif n and k == Qt.Key_Left:
            self.index = (self.index - 1) % n
        elif n and k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._choose(self.index, self.colors[self.index])
            return
        else:
            super().keyPressEvent(ev)  # (Up, Down, Tab and Escape belong to the window: the row is one line of swatches)
            return
        self.setAccessibleDescription(self._describe())
        self.update()

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.update()

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not (self.hasFocus() and self.buttons):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.setBrush(Qt.NoBrush)
        r = self.buttons[self.index].geometry()
        p.drawRoundedRect(QRectF(r).adjusted(-3, -3, 3, 3), 5, 5)  # the ring round the swatch that Enter would take
        p.end()


class ColorPopup(QFrame):
    """The color drop-down. `take(color)` gets the color a swatch gives; `eyedropper()` and `chooser()` are the two actions; `hex_entered()`
    is called when the hex entry is accepted (its color is then in `hex_box`). A bad entry is said under the box in `hex_note`."""

    def __init__(self, take: Callable[[str], None], eyedropper: Callable[[], None], chooser: Callable[[], None],
                 hex_entered: Callable[[], None], parent: Optional[QWidget] = None):
        super().__init__(parent, Qt.Popup)
        self.setFrameShape(QFrame.StyledPanel)
        self.take = take
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.presets = SwatchRow([], "Presets")
        self.presets.picked.connect(self._picked)
        lay.addWidget(self.presets)
        self.mine_label = QLabel(safetext.plain("Your colors"))
        self.mine = SwatchRow([], "Your colors")
        self.mine.picked.connect(self._picked)
        lay.addWidget(self.mine_label)
        lay.addWidget(self.mine)
        self.eyedropper_button = QPushButton("Eyedropper: take a color from the picture")
        self.eyedropper_button.clicked.connect(lambda: (self.hide(), eyedropper()))
        self.chooser_button = QPushButton("Choose any color…")
        self.chooser_button.clicked.connect(lambda: (self.hide(), chooser()))
        lay.addWidget(self.eyedropper_button)
        lay.addWidget(self.chooser_button)
        self.hex_box = QLineEdit()
        self.hex_box.setPlaceholderText("#RRGGBB")
        self.hex_box.setMaxLength(7)
        self.hex_box.setToolTip(safetext.plain("Type a color as #RRGGBB (or RRGGBB) and press Enter"))
        self.hex_box.setAccessibleName("Color as #RRGGBB")
        self.hex_box.returnPressed.connect(hex_entered)
        lay.addWidget(self.hex_box)
        self.hex_note = QLabel(safetext.plain(""))
        self.hex_note.setWordWrap(True)
        self.hex_note.setStyleSheet("color:#e5484d;font-size:11px;")
        self.hex_note.hide()
        lay.addWidget(self.hex_note)
        self.hex_box.textEdited.connect(lambda _t: self.hex_note.hide())
        self.set_mine([])

    def set_presets(self, colors: List[str]):
        self.presets.set_colors(colors)

    def set_mine(self, colors: List[str]):
        """The person's own colors: the heading and the row show only when there are some."""
        self.mine.set_colors(colors)
        shown = bool(colors)
        self.mine_label.setVisible(shown)
        self.mine.setVisible(shown)

    def _picked(self, color: str):
        self.hide()
        self.take(color)

    def show_below(self, pos: QPoint):
        self.move(pos)
        self.show()
        self.presets.setFocus(Qt.PopupFocusReason)
