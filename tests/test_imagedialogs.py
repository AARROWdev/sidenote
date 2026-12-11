from PySide6.QtWidgets import QApplication

import imagedialogs


def test_resize_keeps_proportions_in_pixels_and_per_cent():
    QApplication.instance() or QApplication([])
    d = imagedialogs.ResizeDialog(200, 100)
    d.width_box.setValue(100)
    assert d.height_box.value() == 50 and d.pixel_size() == (100, 50)
    d.height_box.setValue(20)
    assert d.width_box.value() == 40
    d.keep.setChecked(False)
    d.width_box.setValue(300)
    assert d.height_box.value() == 20 and d.pixel_size() == (300, 20)
    d.unit.setCurrentIndex(1)  # per cent: starts at 100 each
    assert d.pixel_size() == (200, 100)
    d.keep.setChecked(True)
    d.width_box.setValue(50)
    assert d.height_box.value() == 50 and d.pixel_size() == (100, 50)
    d.unit.setCurrentIndex(0)
    assert d.pixel_size() == (200, 100)


def test_resize_says_when_too_big():
    d = imagedialogs.ResizeDialog(50000, 50000)
    assert "too big" in d.note.text()


def test_canvas_and_blank_dialogs_give_their_values():
    c = imagedialogs.CanvasDialog()
    c.boxes["left"].setValue(5)
    c.boxes["bottom"].setValue(7)
    assert c.values() == (5, 0, 0, 7, "")
    c.fill.setCurrentIndex(1)
    assert c.values()[4] == "#ffffff"
    b = imagedialogs.BlankDialog()
    assert b.values() == (1280, 720, "#ffffff")


# ---- cut out a strip ----

def _rows():
    from PySide6.QtGui import QColor, QImage, QPainter

    img = QImage(60, 90, QImage.Format_ARGB32)
    p = QPainter(img)
    for n, c in enumerate(("#ff0000", "#00ff00", "#0000ff")):  # three bands of 30 rows
        p.fillRect(0, n * 30, 60, 30, QColor(c))
    p.end()
    return img


def test_cut_out_rows_joins_the_two_sides_and_a_seam_is_drawn_only_on_the_join():
    import effects
    from PySide6.QtGui import QColor

    img = _rows()
    out = effects.cut_out(img, False, 30, 60)  # the green band
    assert out.size() == img.size().__class__(60, 60) and out.pixelColor(10, 10) == QColor("#ff0000") and out.pixelColor(10, 40) == QColor("#0000ff")
    assert out.pixelColor(10, 29) == QColor("#ff0000") and out.pixelColor(10, 30) == QColor("#0000ff")  # a plain join
    seamed = effects.cut_out(img, False, 30, 60, "zigzag")
    assert seamed.pixelColor(10, 5) == QColor("#ff0000") and seamed.pixelColor(10, 55) == QColor("#0000ff")  # away from the seam: untouched
    assert any(seamed.pixelColor(x, y) != out.pixelColor(x, y) for x in range(60) for y in range(24, 36))  # on it: drawn
    for style in ("line", "wave"):
        assert not effects.cut_out(img, False, 30, 60, style).isNull()


def test_cut_out_columns_and_bad_strips():
    import effects
    from PySide6.QtGui import QColor, QImage

    img = QImage(90, 40, QImage.Format_ARGB32)
    img.fill(QColor("#ff0000"))
    from PySide6.QtGui import QPainter

    p = QPainter(img)
    p.fillRect(30, 0, 30, 40, QColor("#00ff00"))
    p.end()
    out = effects.cut_out(img, True, 60, 30)  # given the other way round
    assert out.width() == 60 and out.height() == 40 and out.pixelColor(35, 5) == QColor("#ff0000")
    assert effects.cut_out(img, True, 10, 10).isNull() and effects.cut_out(img, True, 0, 90).isNull() and effects.cut_out(img, True, 200, 300).isNull()


def test_the_document_moves_the_marks_and_drops_the_ones_inside_the_strip_and_undo_returns_all_of_it():
    from document import Document, Item

    d = Document(_rows())
    below = d.add(Item("box", x=5, y=70, x2=20, y2=85))
    above = d.add(Item("box", x=5, y=5, x2=20, y2=15))
    inside = d.add(Item("box", x=5, y=35, x2=20, y2=50))
    across = d.add(Item("arrow", x=5, y=20, x2=30, y2=70))
    assert d.cut_strip(False, 30, 60, "line") == 1
    by = {i.id: i for i in d.items}
    assert inside.id not in by and (by[below.id].y, by[below.id].y2) == (40, 55) and by[above.id].y == 5
    assert (by[across.id].y, by[across.id].y2) == (20, 40)  # one end moved up with the lower part
    assert d.base.height() == 60
    d.undo()
    assert d.base.height() == 90 and len(d.items) == 4
    assert d.cut_strip(False, 40, 40) == -1 and d.cut_strip(False, 0, 90) == -1 and d.base.height() == 90
    assert d.cut_strip(True, 10, 20) == 0 and d.base.width() == 50


def test_pins_text_and_pen_strokes_inside_the_strip_go_with_it():
    from document import Document, Item

    d = Document(_rows())
    img_w = d.base.width()  # 60
    pin = d.add(Item("pin", x=10, y=40, text="inside"))
    txt = d.add(Item("text", x=5, y=45, text="gone"))
    pen = d.add(Item("pen", points=[[5, 35], [20, 50], [30, 55]]))
    keep_pin = d.add(Item("pin", x=10, y=10, text="above"))
    keep_txt = d.add(Item("text", x=5, y=75, text="below"))
    straddle = d.add(Item("pen", points=[[5, 50], [20, 70]]))  # starts in the strip, ends below it: stays
    assert d.cut_strip(False, 30, 60) == 3
    ids = {i.id for i in d.items}
    assert ids == {keep_pin.id, keep_txt.id, straddle.id}
    left = Document(_rows())
    left.add(Item("text", x=40, y=10, text="right"))
    left.add(Item("pin", x=20, y=10, text="in"))
    assert left.cut_strip(True, 10, 30) == 1 and [i.text for i in left.items] == ["right"] and left.items[0].x == 20
