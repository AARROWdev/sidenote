"""What the live probes and the packed program's self test have in common: a window painted in four known colors, and finding those
colors again in a real grab of the screen."""
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QWidget

COLORS = ["#e03131", "#2f9e44", "#1971c2", "#f08c00"]


class Swatch(QWidget):
    """A window whose four quarters are COLORS (top left, top right, bottom left, bottom right)."""

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width() // 2, self.height() // 2
        for i, c in enumerate(COLORS):
            p.fillRect((i % 2) * w, (i // 2) * h, w, h, QColor(c))
        p.end()


def quarter_colors(img: QImage, origin, sw: QWidget):
    """The color at the middle of each quarter of `sw` in a grab `img` whose top left is at `origin` (x, y) of the desktop."""
    r = sw.geometry()
    ratio = sw.devicePixelRatioF()
    out = []
    for i in range(4):
        cx = r.x() + (i % 2) * r.width() // 2 + r.width() // 4
        cy = r.y() + (i // 2) * r.height() // 2 + r.height() // 4
        out.append(QColor(img.pixel(round(cx * ratio) - origin[0], round(cy * ratio) - origin[1])).name())
    return out
