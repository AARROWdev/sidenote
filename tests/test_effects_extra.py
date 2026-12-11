"""perspective, page curl, watermark, capture information strip, color replacement."""
import effects
from PySide6.QtGui import QColor, QImage, QPainter

from document import Document


def solid(w=200, h=120, c="#3366cc"):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(c))
    return img


def test_perspective_shortens_the_chosen_side_and_leaves_transparent_corners():
    out, off = effects.perspective(solid(), 40, "top")
    assert out.size() == solid().size() and off == (0, 0)
    assert out.pixelColor(2, 2).alpha() == 0 and out.pixelColor(100, 2).alpha() == 255  # the far edge is narrower: its corners are empty
    assert out.pixelColor(2, 117).alpha() == 255  # the near edge is the full width
    for side in ("bottom", "left", "right", "nonsense"):
        assert not effects.perspective(solid(), 30, side)[0].isNull()
    assert effects.perspective(solid(), 9999, "top")[0].pixelColor(2, 2).alpha() == 0  # clamped, not an error


def test_page_curl_cuts_the_corner_and_draws_a_flap():
    out, _ = effects.page_curl(solid(), 60)
    assert out.pixelColor(199, 119).alpha() == 0  # the corner is gone
    flap = out.pixelColor(155, 85)
    assert flap.alpha() == 255 and flap != QColor("#3366cc")  # the turned corner is drawn in its own light color
    assert out.pixelColor(10, 10) == QColor("#3366cc")
    assert effects.page_curl(solid(30, 30), 600)[0].size() == solid(30, 30).size()  # too big a curl for a small picture: clamped


def test_watermark_marks_the_picture_and_blank_text_does_nothing(qapp):
    from PySide6.QtGui import QFontDatabase

    QFontDatabase.addApplicationFont("C:/Windows/Fonts/arial.ttf")
    base = solid(400, 300, "#ffffff")
    for place in ("tiled", "centre", "corner"):
        out, _ = effects.watermark(base, "DRAFT", 40, place)
        assert out != base and out.size() == base.size()
    assert effects.watermark(base, "   ")[0] == base
    assert effects.watermark(base, "x" * 500, 90, "tiled", 9999)[0].size() == base.size()  # long text and a huge size are clamped


def test_caption_adds_a_strip_under_the_picture_and_the_marks_stay(qapp):
    d = Document(solid(300, 100))
    assert d.effect("caption", lines=["Login page", "From chrome", "", "  "])
    assert d.base.width() == 300 and d.base.height() > 100
    assert d.base.pixelColor(5, 5) == QColor("#3366cc") and d.base.pixelColor(2, d.base.height() - 2) != QColor("#3366cc")
    out, _ = effects.caption(solid(), [])  # nothing to say: the picture is as it was
    assert out.size() == solid().size()


def test_replace_color_swaps_only_what_is_near_and_keeps_transparency():
    img = solid(100, 60, "#336699")
    p = QPainter(img)
    p.fillRect(10, 10, 30, 30, QColor("#ff0000"))
    p.fillRect(50, 10, 20, 20, QColor(250, 8, 8))  # nearly red
    p.setCompositionMode(QPainter.CompositionMode_Source)
    p.fillRect(80, 10, 10, 10, QColor(255, 0, 0, 100))  # red, half see-through
    p.end()
    out, _ = effects.replace_color(img, "#ff0000", "#00ff00", 0)
    assert out.pixelColor(20, 20) == QColor("#00ff00") and out.pixelColor(60, 20) == QColor(250, 8, 8) and out.pixelColor(2, 2) == QColor("#336699")
    loose, _ = effects.replace_color(img, "#ff0000", "#00ff00", 20)
    assert loose.pixelColor(60, 20) == QColor("#00ff00")
    assert loose.pixelColor(85, 15).alpha() == 100 and loose.pixelColor(85, 15).green() == 255  # the new color, the old transparency
    assert effects.replace_color(img, "#ff0000", "#ff0000")[0] == img and effects.replace_color(img, "bad", "#00ff00")[0] == img
