from conftest import as_static
import safetext
"""Simplify and Remove the background (effects.py), their dialogs with a live preview, and how they sit in the document. Made-up pictures only."""
import time

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QImage, QPainter

import effects
import ocr
import imagedialogs
from conftest import noise_image
from document import PIXEL_EFFECTS, Document


def page():
    """A light page with a blue button, a beige panel with a line of small text, and a fine comb of one-pixel lines."""
    img = QImage(400, 300, QImage.Format_ARGB32)
    img.fill(QColor("#f4f4f4"))
    p = QPainter(img)
    p.fillRect(40, 40, 120, 40, QColor("#1e6fd9"))
    p.fillRect(200, 60, 160, 120, QColor("#e8e0c8"))
    p.setPen(QColor("#222222"))
    p.setFont(QFont("Segoe UI", 9))
    p.drawText(210, 90, "Reply to Jane Doe invoice 4471")
    for i in range(0, 60, 2):
        p.fillRect(50 + i, 200, 1, 40, QColor("#000000"))
    p.end()
    return img


def rgb(img, x, y):
    return img.pixelColor(x, y).getRgb()[:3]


def spread(img, rect):
    """How much the colors of an area differ from one pixel to the next (the sum over the area of the difference with the pixel to the right)."""
    return sum(abs(a - b) for y in range(rect.top(), rect.bottom()) for x in range(rect.left(), rect.right() - 1)
               for a, b in zip(rgb(img, x, y), rgb(img, x + 1, y)))


def test_simplify_keeps_the_size_and_the_big_shapes_and_flattens_the_detail():
    src = page()
    out, off = effects.simplify(src, 3)
    assert out.size() == src.size() and off == (0, 0)
    assert rgb(out, 100, 60)[2] > 180 and rgb(out, 100, 60)[0] < 90, "the blue button is still blue"
    assert rgb(out, 20, 20) == (255, 255, 255) or max(rgb(out, 20, 20)) > 240, "the light page is still light"
    comb = QRect(50, 200, 60, 40)
    assert spread(out, comb) < spread(src, comb) * 0.6, "the fine lines are smoothed away"
    text = QRect(205, 75, 150, 20)
    assert spread(out, text) < spread(src, text) * 0.6, "the small text is no longer readable detail"
    inside_panel = {rgb(out, x, y) for y in range(150, 170) for x in range(215, 345)}
    inside_button = {rgb(out, x, y) for y in range(50, 70) for x in range(60, 140)}
    assert len(inside_panel) <= 2 and len(inside_button) <= 2, "a flat color inside a shape"


def test_more_simplifying_keeps_less_and_every_level_runs_fast():
    src = page()
    spreads = []
    for lv in (1, 3, 5):
        t = time.time()
        out, _ = effects.simplify(src, lv)
        assert time.time() - t < 1.0
        spreads.append(spread(out, QRect(0, 0, 400, 300)))
    assert spreads[0] > spreads[1] > spreads[2]
    assert effects.simplify(src, 99)[0].size() == src.size() and effects.simplify(src, -4)[0].size() == src.size(), "an out-of-range level is clamped"


def test_simplify_of_a_flat_picture_is_flat_to_its_very_edge_at_every_level():
    # the first column and row used to hold the pixel's own brightness as an 'outline'
    for color in ("#ffffff", "#c0d0e0", "#202020"):
        flat = QImage(120, 80, QImage.Format_ARGB32)
        flat.fill(QColor(color))
        for lv in range(1, 6):
            out, _ = effects.simplify(flat, lv)
            seen = {rgb(out, x, y) for x in (0, 1, 60, 118, 119) for y in (0, 1, 40, 78, 79)}
            assert len(seen) == 1, (color, lv, seen)


@pytest.mark.skipif(not ocr.available(), reason="this computer has no Windows text recognition language")
@pytest.mark.parametrize("size", [(1920, 1080), (800, 500)])
@pytest.mark.parametrize("colors", [("#202020", "#ffffff"), ("#f4f4f4", "#1b2430"), ("#003399", "#ffeeaa")])
def test_at_the_default_level_no_word_of_text_from_12_to_24_pixels_survives_windows_own_recognition(size, colors):
    # with Windows' real engine: the plain picture is read, the simplified one is not
    from PySide6.QtGui import QFont, QFontDatabase

    fid = QFontDatabase.addApplicationFont("C:/Windows/Fonts/arial.ttf")
    family = QFontDatabase.applicationFontFamilies(fid)[0]
    lines = ["Invoice for Jane Doe account", "Total due 4471 on March tenth", "Please pay within thirty days", "Thank you for your business"]
    for px in (12, 14, 18, 24):
        img = QImage(size[0], size[1], QImage.Format_ARGB32)
        img.fill(QColor(colors[1]))
        p = QPainter(img)
        f = QFont(family)
        f.setPixelSize(px)
        p.setFont(f)
        p.setPen(QColor(colors[0]))
        y, n = px + 20, 0
        while y < size[1] - px:
            p.drawText(20, y, lines[n % 4])
            n += 1
            y += int(px * 1.6)
        p.end()
        assert len(ocr.recognize(img).words) > 20, ("the engine reads the plain picture", px)
        out, _ = effects.simplify(img, 3)
        assert [w.text for w in ocr.recognize(out).words] == [], (size, colors, px)


def test_the_simplify_window_shows_the_middle_of_the_real_picture_at_its_real_size(qapp):
    # not a small copy: what is shown is what OK gives, pixel for pixel, where it is shown
    big = QImage(2400, 1200, QImage.Format_ARGB32)
    big.fill(QColor("#ffffff"))
    p = QPainter(big)
    p.setPen(QColor("#102030"))
    for x in range(0, 2400, 6):
        p.drawLine(x, 0, x, 1200)  # fine lines: they only survive if the preview is the real size
    p.end()
    dlg = imagedialogs.SimplifyDialog(big)
    shown, origin = dlg.preview_result()
    full, _ = effects.simplify(big, dlg.level.value())
    assert shown.width() == 480 and shown.height() == 320 and origin.x() > 0 and origin.y() > 0, "the real size: not the whole picture made small"
    diffs = [abs(a - b) for y in range(0, shown.height(), 7) for x in range(0, shown.width(), 7)
             for a, b in zip(rgb(shown, x, y), rgb(full, origin.x() + x, origin.y() + y))]
    assert sum(diffs) / len(diffs) < 6, "the part shown is the part of the real result that is there"
    dlg.level.setValue(5)
    shown5, origin5 = dlg.preview_result()
    assert shown5 != shown
    dlg.close()


def test_simplify_is_not_a_redaction_and_says_so_in_its_dialog(qapp):
    dlg = imagedialogs.SimplifyDialog(page())
    assert "not a redaction" in dlg.note.text().lower()
    assert dlg.values() == {"level": 3}
    dlg.level.setValue(5)
    assert dlg.values() == {"level": 5}
    assert dlg.view.pixmap() is not None and not dlg.view.pixmap().isNull()
    dlg.close()


def ring_on_white():
    img = QImage(300, 200, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setBrush(QColor("#cc2222"))
    p.setPen(QColor("#cc2222"))
    p.drawEllipse(80, 40, 140, 120)
    p.setBrush(QColor("#ffffff"))
    p.setPen(QColor("#ffffff"))
    p.drawEllipse(130, 80, 40, 40)
    p.end()
    return img


def test_the_background_along_the_edge_goes_and_the_object_stays_with_a_soft_edge():
    out, off = effects.remove_background(ring_on_white(), 30)
    assert out.size() == (300, 200) or (out.width(), out.height()) == (300, 200)
    assert out.pixelColor(5, 5).alpha() == 0 and out.pixelColor(295, 195).alpha() == 0
    assert out.pixelColor(100, 100).alpha() == 255 and rgb(out, 100, 100) == (204, 34, 34), "the object keeps its pixels"
    assert out.pixelColor(150, 100).alpha() == 255, "the white inside the ring does not join the edge, so it stays"
    profile = [out.pixelColor(x, 100).alpha() for x in range(70, 90)]
    assert profile[0] == 0 and profile[-1] == 255 and profile == sorted(profile), "one clean edge, going from clear to solid"


def test_the_same_colors_inside_go_too_when_asked():
    out, _ = effects.remove_background(ring_on_white(), 30, inside=True)
    assert out.pixelColor(150, 100).alpha() == 0 and out.pixelColor(100, 100).alpha() == 255


def test_a_gradient_background_and_the_transparency_a_picture_already_had():
    img = QImage(300, 200, QImage.Format_ARGB32)
    for y in range(200):
        for x in range(300):
            img.setPixelColor(x, y, QColor(200 + x // 12, 210 + y // 20, 255))
    p = QPainter(img)
    p.fillRect(100, 60, 100, 80, QColor("#aa0000"))
    p.end()
    out, _ = effects.remove_background(img, 40)
    assert out.pixelColor(5, 5).alpha() == 0 and out.pixelColor(290, 190).alpha() == 0 and out.pixelColor(150, 100).alpha() == 255
    again, _ = effects.remove_background(out, 40)
    assert again.pixelColor(150, 100).alpha() == 255 and again.pixelColor(5, 5).alpha() == 0, "a picture that is already transparent is left transparent"


def test_nothing_to_remove_and_a_picture_too_big_for_the_color_tools(monkeypatch):
    noisy = noise_image(60, 40, seed=2)
    out, _ = effects.remove_background(noisy, 3)
    assert out.pixelColor(30, 20).alpha() == 255, "random pixels have no background"
    import pixels

    monkeypatch.setattr(pixels, "MAX_WAND_PIXELS", 100)
    out, _ = effects.remove_background(ring_on_white(), 30)
    assert out.isNull()
    d = Document(ring_on_white(), "x")
    assert d.effect("remove_background", tolerance=30) is False, "refused: nothing changes, nothing is added to undo"
    assert not d.can_undo()


def test_the_document_does_them_as_one_undo_step_and_a_steps_words_follow_the_pixels():
    assert PIXEL_EFFECTS == ("simplify", "remove_background", "perspective")
    d = Document(ring_on_white(), "Click the “Save” button")
    d.step = {"n": 4, "verb": "Click", "words": "Click the “Save” button", "named": True, "rect": [100, 90, 20, 20], "click": [110, 100]}
    before = d.base.copy()
    assert d.effect("remove_background", tolerance=30)
    assert d.base != before and d.base.pixelColor(5, 5).alpha() == 0
    assert d.step["words"] == "Click the “Save” button", "the control is inside the object: it is where it was and looks as it did"
    d.undo()
    assert d.base == before
    d.step["rect"], d.step["click"] = [5, 5, 30, 20], [10, 10]  # (now the control sits on the background that goes)
    assert d.effect("remove_background", tolerance=30)
    assert d.step["words"] == "Click here (step 4)" and "Save" not in d.title, "what the words described is gone"
    d.undo()
    assert d.step["words"] == "Click the “Save” button" and d.title == "Click the “Save” button"


def test_the_background_dialog_previews_on_a_chequer_and_hands_over_its_values(qapp):
    dlg = imagedialogs.BackgroundDialog(ring_on_white())
    assert dlg.values() == {"tolerance": round(12 * 2.55), "inside": False}
    dlg.alike.setValue(30)
    dlg.inside.setChecked(True)
    assert dlg.values() == {"tolerance": round(30 * 2.55), "inside": True}
    dlg.refresh()
    shown = dlg.view.pixmap().toImage()
    assert not shown.isNull() and "color rule" in dlg.note.text()
    dlg.close()


def test_the_editor_offers_both_in_the_image_menu(tmp_path, monkeypatch):
    import app as appmod
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    ctl = appmod.Controller(grab=lambda: (noise_image(100, 80), QRect(0, 0, 100, 80)), use_tray=False, register_keys=False)
    ctl.finish(ring_on_white())
    ed = ctl.editors[0]
    texts = [a.text() for m in ed.menuBar().findChildren(type(ed.menuBar().addMenu("x"))) for a in m.actions()]
    assert "Simplify…" in texts and "Remove the background…" in texts
    ed.canvas.doc.effect("remove_background", tolerance=30)
    ed.close()


def test_a_click_on_the_simplify_preview_moves_the_part_shown_to_that_place_and_never_off_the_picture(qapp):
    """a 1920 x 3000 picture with text only in its top 600 px previewed blank, and nothing said so."""
    from PySide6.QtCore import QPoint

    img = QImage(1920, 3000, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setPen(QColor("#000000"))
    p.fillRect(100, 100, 400, 200, QColor("#000000"))  # something only up at the top left
    p.end()
    dlg = imagedialogs.SimplifyDialog(img)

    def dark(shown):
        return sum(1 for y in range(0, shown.height(), 4) for x in range(0, shown.width(), 4) if shown.pixelColor(x, y).red() < 80)

    first, origin = dlg.preview_result()
    assert origin.y() == 1340 and dark(first) == 0, "the middle of this picture is blank"
    dlg.center = QPoint(300, 200)  # (what a click does: the part is centerd on the place clicked)
    shown, origin = dlg.preview_result()
    assert origin.x() == 60 and origin.y() == 40 and dark(shown) > 100, "the black block is in view now"
    dlg.center = QPoint(5, 5)
    _shown, origin = dlg.preview_result()
    assert origin.x() == 0 and origin.y() == 0, "never off the edge of the picture"
    dlg.center = QPoint(1919, 2999)
    _shown, origin = dlg.preview_result()
    assert origin.x() == 1920 - 480 and origin.y() == 3000 - 320
    dlg.view.clicked.emit(QPoint(100, 50))  # (a real click goes through the label's signal)
    assert dlg.center == QPoint(1920 - 480 + 100, 3000 - 320 + 50)
    assert "bigger text can be read" in dlg.note.text() and "click on it" in dlg.note.text()
    dlg.close()
