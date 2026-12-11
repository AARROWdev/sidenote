"""The Editor's colored symbols (friendlyicons.py): every one is drawn, in color, inside its square, and at the screen's pixel ratio."""
import pytest
from PySide6.QtGui import QColor

import friendlyicons as fi
from conftest import qapp  # noqa: F401  (a QApplication for QPixmap)


@pytest.mark.parametrize("key", sorted(fi.GLYPHS))
def test_every_symbol_is_drawn_in_color_and_stays_inside_its_square(qapp, key):
    pm = fi.pixmap(key, 32, ratio=2.0)
    assert pm.width() == 64 and pm.devicePixelRatio() == 2.0
    img = pm.toImage()
    seen = set()
    for y in range(img.height()):
        for x in range(img.width()):
            c = QColor(img.pixel(x, y))
            if img.pixelColor(x, y).alpha() > 200:
                seen.add((c.red() // 64, c.green() // 64, c.blue() // 64))
    assert len(seen) >= 2, key  # (not one flat color: an outline and at least one fill)
    # nothing touches the very edge: a symbol is not cut off by its square
    for i in range(img.width()):
        edge = (img.pixelColor(i, 0), img.pixelColor(0, i), img.pixelColor(i, img.height() - 1), img.pixelColor(img.width() - 1, i))
        assert all(c.alpha() < 60 for c in edge), (key, i)


def test_a_palette_can_be_given_and_unknown_symbols_draw_nothing(qapp):
    from PySide6.QtGui import QImage, QPainter

    img = QImage(32, 32, QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    fi.draw(p, "no-such-symbol", 0, 0, 32)
    p.end()
    assert img.pixelColor(16, 16).alpha() == 0
    mine = fi.pixmap("capture", 32, {"orange": "#00FF00"}, ratio=1.0).toImage()
    greens = sum(1 for y in range(32) for x in range(32) if mine.pixelColor(x, y).green() > 200 and mine.pixelColor(x, y).red() < 60)
    assert greens > 20  # (the dot is drawn in the color that was given)
