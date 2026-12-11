"""A plain area that has the look's glow in its bottom right corner (skin.py: `paint_glow`) behind whatever is put in it. It is only used where no words
can land on the glow: behind the Library's thumbnails (each thumbnail's name is on a tile of its own) and in the empty corner of the capture window.
Dialogs and the rest of every window have the three colors of the gradient and no glow."""
from PySide6.QtWidgets import QWidget

import skin


class GlowFrame(QWidget):
    def __init__(self, parent=None, radius: float | None = None, round_by: float = 0.0):
        super().__init__(parent)
        self._radius = radius
        self._round = round_by

    def paintEvent(self, _event):
        from PySide6.QtGui import QPainter
        p = QPainter(self)
        skin.paint_glow(p, self.rect(), radius=self._radius, round_by=self._round)
        p.end()
