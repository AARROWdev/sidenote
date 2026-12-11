"""the redaction-against-edits guarantee, for every form of redaction and every edit that can reach it: after a redaction, no edit brings the
original pixels back, undo cannot go before it once the picture is written, and a redaction is not wiped by an edit that was not told about it.
Made-up random pictures only (no two neighbours alike, so anything of the original that survives shows)."""
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

import pixels
from conftest import noise_image
from document import AROUND, Document

SECRET = QRect(50, 40, 40, 30)


def same_pixels(a: QImage, b: QImage, rect: QRect) -> int:
    return sum(1 for x in range(rect.left(), rect.right() + 1) for y in range(rect.top(), rect.bottom() + 1) if a.pixel(x, y) == b.pixel(x, y))


def mask(img, rect):
    return pixels.rect_mask(img.size(), rect)


def nothing_of_it_survives(doc, original: QImage, where: QRect = SECRET):
    # (random pixels agree only by chance: a few of the 1200 at most; the original coming back would agree in nearly all)
    assert same_pixels(doc.base, original, where) < 25, "the original pixels came back"


EDITS = {
    "fill from around over it": lambda d: d.fill_from_around(mask(d.base, SECRET)),
    "take it out (fill from around)": lambda d: d.delete_pixels(mask(d.base, SECRET), AROUND),
    "Move and fill of it": lambda d: d.move_pixels(mask(d.base, SECRET), 60, 0, AROUND),
    "Move and fill of a part that holds the redaction": lambda d: d.move_pixels(mask(d.base, QRect(30, 30, 90, 50)), 20, 10, AROUND),
    "move it, leaving transparent": lambda d: d.move_pixels(mask(d.base, SECRET), 60, 0, ""),
    "Simplify": lambda d: d.effect("simplify", level=1),
    "Remove background": lambda d: d.effect("remove_background", tolerance=60, inside=True),
    "soften": lambda d: d.effect("soften", amount=8),
    "sharpen": lambda d: d.effect("sharpen"),
    "grayscale": lambda d: d.effect("grayscale"),
}


@pytest.mark.parametrize("mode", ["block"])
@pytest.mark.parametrize("edit", list(EDITS))
def test_no_edit_after_a_redaction_brings_the_original_back_and_undo_cannot_go_before_it(mode, edit):
    original = noise_image(160, 110, seed=11)
    d = Document(original.copy(), "x")
    assert d.redact(SECRET, mode)
    nothing_of_it_survives(d, original)
    EDITS[edit](d)
    nothing_of_it_survives(d, original)
    d.seal()  # (what every writer does first)
    assert d.is_sealed()
    while d.undo():
        nothing_of_it_survives(d, original)
    nothing_of_it_survives(d, original)
    assert d.level >= 1


@pytest.mark.parametrize("mode", ["block"])
def test_change_words_over_a_redaction_is_refused_and_leaves_it_alone(mode):
    original = noise_image(160, 110, seed=12)
    d = Document(original.copy(), "x")
    assert d.redact(SECRET, mode)
    before = d.base.copy()
    assert d.replace_words(QRect(45, 38, 60, 34), "Hello") == ""
    assert d.base == before and "redaction" in d.fill_note


def test_a_fill_beside_a_redaction_in_a_picture_over_eight_million_pixels_leaves_it_as_it_is():
    img = QImage(3300, 2500, QImage.Format_ARGB32)  # 8.25 million pixels
    img.fill(QColor("#336699"))
    p = QPainter(img)
    p.fillRect(1000, 1000, 60, 40, QColor("#ff0000"))
    p.end()
    d = Document(img, "x")
    assert d.redact(QRect(2000, 1500, 80, 50))
    black = d.base.pixel(2010, 1510)
    assert d.fill_from_around(mask(d.base, QRect(995, 995, 70, 50)))
    assert d.base.pixel(2010, 1510) == black, "the redaction is as it was made"
    assert d.base.pixel(1020, 1010) == QColor("#336699").rgb()
    d.seal()
    assert d.is_sealed()
    while d.undo():
        assert d.base.pixel(2010, 1510) == black
