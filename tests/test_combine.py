"""pictures put together as one editable canvas."""
import pytest
from PySide6.QtGui import QColor, QImage

import combine
from document import Document


def pic(w, h, c):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(c))
    return img


THREE = [pic(200, 100, "#ff0000"), pic(300, 150, "#00ff00"), pic(100, 50, "#0000ff")]


def test_a_grid_puts_the_pictures_in_rows_at_one_width():
    out, items = combine.build(THREE, "grid", columns=2, gap=20, background="#ffffff")
    # cell width is the narrowest (100): row 1 = red, green; row 2 = blue
    assert out.width() == 20 + 100 + 20 + 100 + 20 and out.pixelColor(30, 30) == QColor("#ff0000") and out.pixelColor(30 + 100 + 20, 30) == QColor("#00ff00")
    assert out.pixelColor(2, 2) == QColor("#ffffff") and items == []
    third_y = max(50, 50) + 20 + 20 + 5  # the second row starts below the tallest of the first (the scaled red and green are both 50 high)
    assert out.pixelColor(30, third_y) == QColor("#0000ff")


def test_side_by_side_shares_one_height_and_one_under_another_shares_one_width():
    row, _ = combine.build(THREE, "row", gap=10)
    assert row.height() == 10 + 50 + 10 and row.width() == 10 + 100 + 10 + 100 + 10 + 100 + 10
    col, _ = combine.build(THREE, "column", gap=10)
    assert col.width() >= 10 + 100 + 10 and col.height() == 10 + 50 + 10 + 50 + 10 + 50 + 10


def test_steps_have_a_title_numbers_and_captions_as_marks_you_can_edit():
    out, items = combine.build(THREE, "steps", title="Set it up", captions=["Open it", "", "Press go"], gap=24)
    kinds = [i.kind for i in items]
    assert kinds.count("pin") == 3 and kinds.count("text") == 3  # three numbers; the title and two captions (the empty one has none)
    assert [i.text for i in items if i.kind == "text"] == ["Set it up", "Open it", "Press go"]
    d = Document(out)
    for i in items:
        d.add(i)  # they are admitted as marks like any others
    assert len(d.items) == len(items)
    assert [d.pin_text(1)] and d.pins()[0].kind == "pin"
    ys = [i.y for i in items if i.kind == "pin"]
    assert ys == sorted(ys) and len(set(ys)) == 3  # one under another


def test_captions_in_a_grid_sit_under_their_pictures():
    out, items = combine.build(THREE[:2], "grid", columns=2, captions=["a", "b"], gap=20)
    assert [i.text for i in items] == ["a", "b"] and items[0].y > 20 + 100 and items[0].x == 20 and items[1].x == 20 + 200 + 20


def test_limits_and_bad_input(monkeypatch):
    with pytest.raises(ValueError):
        combine.build([])
    with pytest.raises(ValueError):
        combine.build([QImage()])
    out, _ = combine.build([pic(50, 50, "#123456")] * 40, "grid", columns=99)  # more than the most: the first 24, at most as many columns as pictures
    assert out.width() > 0
    out, items = combine.build(THREE, "nonsense", columns=0, gap=-5, captions=["x" * 5000], title="t" * 500)
    assert items and len(items[0].text) == combine.MAX_TITLE
    monkeypatch.setattr(combine, "MAX_PIXELS", 5000)
    with pytest.raises(ValueError):
        combine.build(THREE, "column")  # a result bigger than the program keeps is refused


def test_a_transparent_background_is_transparent():
    out, _ = combine.build(THREE, "grid", columns=2, gap=20, background="")
    assert out.pixelColor(2, 2).alpha() == 0 and out.pixelColor(30, 30) == QColor("#ff0000")


def test_a_result_that_is_too_big_is_refused_before_anything_is_scaled(monkeypatch):
    monkeypatch.setattr(combine, "MAX_PIXELS", 5000)
    called = []
    monkeypatch.setattr(combine, "_scaled", lambda *a: called.append(a) or a[0])
    with pytest.raises(ValueError):
        combine.build(THREE, "column")
    assert called == []
