import json

import pytest
from PySide6.QtCore import QRect

from conftest import noise_image, same_fraction
from document import Document, Item


def doc(w=200, h=120):
    return Document(noise_image(w, h))


def test_pins_are_numbered_by_order_and_renumber_when_one_goes():
    d = doc()
    ids = [d.add(Item("pin", x=10 * n, y=10, text=f"note {n}")).id for n in range(3)]
    assert [d.pin_number(i) for i in ids] == [1, 2, 3]
    d.remove(ids[0])
    assert [d.pin_number(i) for i in ids[1:]] == [1, 2]
    assert d.pin_number(ids[0]) == 0


def test_undo_and_redo_walk_back_and_forward():
    d = doc()
    d.add(Item("box", x=1, y=1, x2=20, y2=20))
    d.add(Item("arrow", x=1, y=1, x2=30, y2=30))
    assert len(d.items) == 2
    d.undo()
    assert [i.kind for i in d.items] == ["box"]
    d.redo()
    assert [i.kind for i in d.items] == ["box", "arrow"]
    d.undo()
    d.undo()
    d.undo()
    assert d.items == [] and not d.can_undo()


def test_a_new_change_clears_redo():
    d = doc()
    d.add(Item("box"))
    d.undo()
    assert d.can_redo()
    d.add(Item("box"))
    assert not d.can_redo()


def test_crop_keeps_only_the_rectangle_and_moves_the_marks():
    d = doc(200, 120)
    orig = d.base.copy()
    d.add(Item("pin", x=100, y=60, text="x"))
    d.crop(QRect(50, 20, 100, 80))
    assert (d.size().width(), d.size().height()) == (100, 80)
    assert (d.items[0].x, d.items[0].y) == (50, 40)
    assert d.base.pixel(0, 0) == orig.pixel(50, 20)
    d.crop(QRect(500, 500, 10, 10))  # outside: nothing happens
    assert (d.size().width(), d.size().height()) == (100, 80)


def test_block_redaction_blacks_out_the_area_and_nothing_else():
    d = doc()
    orig = d.base.copy()
    d.redact(QRect(40, 30, 60, 40), "block")
    assert all(d.base.pixel(x, y) == 0xFF000000 for x in range(40, 100) for y in range(30, 70))
    assert same_fraction(orig, d.base, QRect(0, 0, 200, 30)) == 1.0
    assert same_fraction(orig, d.base, QRect(0, 70, 200, 50)) == 1.0
    assert same_fraction(orig, d.base, QRect(0, 30, 40, 40)) == 1.0
    assert same_fraction(orig, d.base, QRect(100, 30, 100, 40)) == 1.0


def test_a_pixelate_request_is_the_black_box_because_squares_can_be_read_back():
    d = doc()
    orig = d.base.copy()
    r = QRect(40, 30, 80, 60)
    d.redact(r, "pixelate", block=12)  # (not a redaction any more: the same solid black as "block")
    assert d.base.pixel(r.x() + 5, r.y() + 5) == 0xFF000000
    assert same_fraction(orig, d.base, QRect(0, 0, 200, 30)) == 1.0


def test_redaction_can_be_undone_only_until_the_history_is_forgotten():
    d = doc()
    orig = d.base.copy()
    d.redact(QRect(0, 0, 50, 50))
    d.undo()
    assert same_fraction(orig, d.base, QRect(0, 0, 50, 50)) == 1.0
    d.redo()
    d.forget_history()
    d.undo()
    assert d.base.pixel(10, 10) == 0xFF000000


def test_an_empty_or_outside_redaction_changes_nothing():
    d = doc()
    orig = d.base.copy()
    d.redact(QRect(500, 500, 10, 10))
    d.redact(QRect(10, 10, 0, 0))
    assert d.base == orig and not d.can_undo()


def test_unknown_redaction_mode_is_refused():
    with pytest.raises(ValueError):
        doc().redact(QRect(0, 0, 10, 10), "blur")


def test_save_and_load_round_trip():
    d = doc()
    d.title = "Settings page"
    d.add(Item("pin", x=5, y=6, text="Click here", color="#2f9bff"))
    d.add(Item("pen", points=[[0, 0], [5, 5], [9, 2]], width=3))
    again = Document.from_dict(json.loads(d.dumps()), d.base)
    assert again.title == "Settings page"
    assert [(i.kind, i.text, i.color) for i in again.items] == [("pin", "Click here", "#2f9bff"), ("pen", "", "#ff3b30")]
    assert again.items[1].points == [[0, 0], [5, 5], [9, 2]]


def test_loading_a_file_that_was_edited_by_hand_keeps_only_what_makes_sense():
    base = noise_image(50, 50)
    bad = {
        "schema": 1,
        "title": "t" * 5000,
        "items": [
            {"kind": "script", "x": 1},
            {"kind": "box", "x": "not a number"},
            {"kind": "pin", "x": 1, "y": 2, "color": "javascript:alert(1)", "width": 1e9, "size": -4, "text": "ok"},
            "garbage",
            {"kind": "pen", "points": [[1, 2], [3]]},
        ],
    }
    d = Document.from_dict(bad, base)
    assert len(d.title) == 200
    assert [i.kind for i in d.items] == ["pin"]
    p = d.items[0]
    assert p.color == "#ff3b30" and p.width == 60.0 and p.size == 6.0
    assert Document.from_dict({"schema": 2, "items": [{"kind": "pin"}]}, base).items == []
    assert Document.from_dict("nonsense", base).items == []


def test_too_many_marks_are_refused():
    import document

    d = doc()
    for _ in range(document.MAX_ITEMS):
        d.items.append(Item("box"))
    with pytest.raises(ValueError):
        d.add(Item("box"))



def test_a_redaction_outside_the_picture_changes_nothing_and_says_so():
    d = doc(100, 80)
    before = d.base.copy()
    assert d.redact(QRect(500, 500, 40, 40)) is False
    assert d.base == before and not d.can_undo()
    assert d.redact(QRect(10, 10, 40, 40)) is True and d.can_undo()


def test_cropping_removes_the_marks_that_are_left_outside_and_their_notes():
    d = doc(200, 120)
    inside = d.add(Item("pin", x=60, y=40, text="stays"))
    outside = d.add(Item("pin", x=150, y=100, text="about cropped content"))
    box_part = d.add(Item("box", x=40, y=20, x2=140, y2=90))  # reaches into the crop: kept
    arrow_out = d.add(Item("arrow", x=150, y=90, x2=190, y2=110))
    pen_in = d.add(Item("pen", points=[[300, 300], [70, 50]]))
    pen_out = d.add(Item("pen", points=[[300, 300], [310, 310]]))
    removed = d.crop(QRect(20, 10, 100, 70))
    ids = {i.id for i in d.items}
    assert removed == 3 and ids == {inside.id, box_part.id, pen_in.id}
    assert [p.text for p in d.pins()] == ["stays"]
    d.undo()
    assert {i.id for i in d.items} == {inside.id, outside.id, box_part.id, arrow_out.id, pen_in.id, pen_out.id}


def test_a_crop_that_misses_the_picture_does_nothing():
    d = doc(100, 80)
    d.add(Item("pin", x=5, y=5))
    n = len(d._undo)
    assert d.crop(QRect(500, 500, 10, 10)) == 0 and len(d.items) == 1 and len(d._undo) == n


def test_numbers_that_are_not_finite_in_a_saved_file_are_refused():
    d = doc(100, 80)
    data = {"schema": 1, "id": "abc", "title": "t", "created": float("nan"), "items": [
        {"kind": "pin", "x": float("inf"), "y": 5, "text": "bad"},
        {"kind": "box", "x": 1, "y": 1, "x2": float("nan"), "y2": 4},
        {"kind": "text", "x": 5, "y": 5, "size": float("nan"), "text": "bad size"},
        {"kind": "pen", "points": [[1, 2], [float("-inf"), 3]]},
        {"kind": "pin", "x": 7, "y": 8, "text": "good"},
    ]}
    back = Document.from_dict(json.loads(json.dumps(data)), d.base)  # json.dumps writes NaN and Infinity; json.loads reads them back
    assert [i.text for i in back.items] == ["good"] and back.created == 0.0


def test_pins_can_be_numbers_or_letters_from_any_start_and_undo_brings_that_back():
    from conftest import noise_image
    from document import Document, Item

    d = Document(noise_image(100, 100))
    for i in range(3):
        d.add(Item("pin", x=10 + i, y=10))
    assert [d.pin_text(n) for n in (1, 2, 3)] == ["1", "2", "3"]
    assert d.set_numbering("letter") and [d.pin_text(n) for n in (1, 2, 3)] == ["A", "B", "C"]
    assert d.set_numbering(start=25) and [d.pin_text(n) for n in (1, 2, 3, 4)] == ["Y", "Z", "AA", "AB"]
    assert not d.set_numbering("letter", 25)  # nothing changed: no undo step
    assert d.set_numbering("number", 5) and [d.pin_text(n) for n in (1, 2)] == ["5", "6"]
    d.undo()
    assert (d.pin_label, d.pin_start) == ("letter", 25)
    d.undo()
    assert (d.pin_label, d.pin_start) == ("letter", 1)
    back = Document.from_dict(__import__("json").loads(d.dumps()), d.base)
    assert (back.pin_label, back.pin_start) == ("letter", 1)
    bad = Document.from_dict({"schema": 1, "pin_label": "roman", "pin_start": "x", "items": []}, d.base)
    assert (bad.pin_label, bad.pin_start) == ("number", 1)
    assert Document.from_dict({"schema": 1, "pin_start": 10**9, "items": []}, d.base).pin_start == 999


# ---- whole-picture changes ----

def _marked():
    from conftest import noise_image
    from document import Document, Item

    d = Document(noise_image(100, 60))
    d.add(Item("box", x=10, y=10, x2=30, y2=20))
    d.add(Item("pin", x=50, y=40, text="p"))
    d.add(Item("pen", points=[[5, 5], [95, 55]]))
    return d


def test_resize_scales_picture_and_marks_and_undoes():
    d = _marked()
    assert not d.resize(100, 60) and not d.resize(0, 5) and not d.resize(20000, 20000)
    assert d.resize(200, 120)
    assert (d.base.width(), d.base.height()) == (200, 120)
    assert (d.items[0].x, d.items[0].x2, d.items[1].y) == (20, 60, 80) and d.items[2].points[1] == [190, 110]
    d.undo()
    assert (d.base.width(), d.items[0].x) == (100, 10)


def test_canvas_size_adds_room_and_moves_marks_with_the_picture():
    d = _marked()
    assert not d.expand(0, 0, 0, 0)
    assert d.expand(10, 20, 5, 0, "#ff0000")
    assert (d.base.width(), d.base.height()) == (115, 80)
    assert d.base.pixelColor(0, 0).name() == "#ff0000" and d.items[0].x == 20 and d.items[0].y == 30
    d2 = _marked()
    d2.expand(1, 1, 1, 1, "")
    assert d2.base.pixelColor(0, 0).alpha() == 0  # transparent room


def test_rotate_and_flip_turn_the_marks_with_the_picture():
    d = _marked()
    assert d.rotate(90) and (d.base.width(), d.base.height()) == (60, 100)
    # the box corner (10,10) of a 100x60 picture lands at (60-10, 10) after a clockwise quarter turn
    assert (d.items[0].x, d.items[0].y) == (50, 10)
    assert not d.rotate(45)
    d.undo()
    assert d.base.width() == 100 and d.items[0].x == 10
    assert d.rotate(180) and (d.items[0].x, d.items[0].y) == (90, 50)
    d.undo()
    assert d.rotate(270) and (d.items[0].x, d.items[0].y) == (10, 90)
    d.undo()
    marker = d.base.pixelColor(0, 0).rgb()
    assert d.flip(True) and d.base.pixelColor(99, 0).rgb() == marker and d.items[0].x == 90
    assert d.flip(False) and d.items[0].y == 50
    # four quarter turns bring the picture back
    e = _marked()
    f = _marked()
    for _ in range(4):
        e.rotate(90)
    assert e.items[0].x == 10 and e.items[1].y == 40 and (e.base.width(), e.base.height()) == (100, 60)
    assert all(e.base.pixelColor(x, y) == f.base.pixelColor(x, y) for x in range(0, 100, 9) for y in range(0, 60, 7))


def test_trim_takes_off_a_solid_border_only():
    from PySide6.QtGui import QColor, QImage
    from document import Document, Item

    img = QImage(60, 40, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    for x in range(20, 40):
        for y in range(10, 30):
            img.setPixelColor(x, y, QColor("#000000"))
    d = Document(img)
    d.add(Item("box", x=22, y=12, x2=30, y2=20))
    assert d.trim()
    assert (d.base.width(), d.base.height()) == (20, 20) and d.items[0].x == 2
    assert not d.trim()  # no border left
    flat = QImage(10, 10, QImage.Format_ARGB32)
    flat.fill(QColor("#123456"))
    assert not Document(flat).trim()  # one color all over: nothing to keep


def test_effects_change_the_picture_keep_transparency_and_undo():
    from PySide6.QtGui import QColor, QImage
    from document import Document, Item

    img = QImage(20, 10, QImage.Format_ARGB32)
    img.fill(QColor(200, 100, 50, 255))
    img.setPixelColor(0, 0, QColor(10, 20, 30, 0))  # a transparent pixel
    d = Document(img)
    d.add(Item("box", x=2, y=2, x2=5, y2=5))
    assert d.effect("invert")
    c = d.base.pixelColor(5, 5)
    assert (c.red(), c.green(), c.blue()) == (55, 155, 205) and d.base.pixelColor(0, 0).alpha() == 0
    d.undo()
    assert d.base.pixelColor(5, 5).red() == 200
    assert d.effect("grayscale") and d.base.pixelColor(5, 5).red() == d.base.pixelColor(5, 5).green() == d.base.pixelColor(5, 5).blue()
    assert d.base.pixelColor(0, 0).alpha() == 0
    d.undo()
    assert d.effect("brightness", amount=50) and d.base.pixelColor(5, 5).red() > 200
    d.undo()
    assert d.effect("brightness", amount=-50) and d.base.pixelColor(5, 5).red() < 200
    d.undo()
    assert d.effect("contrast", amount=60) and d.base.pixelColor(5, 5).red() > 200 and d.base.pixelColor(5, 5).blue() < 50
    d.undo()
    assert d.effect("sepia")
    s = d.base.pixelColor(5, 5)
    assert s.red() >= s.green() >= s.blue() and s.red() > s.blue()
    d.undo()
    assert d.effect("border", width=4, color="#00ff00")
    assert (d.base.width(), d.base.height()) == (28, 18) and d.base.pixelColor(0, 0).name() == "#00ff00" and d.items[0].x == 6
    d.undo()
    assert d.effect("shadow", size=8)
    assert d.base.width() > 20 and d.base.pixelColor(0, 0).alpha() == 0 and d.items[0].x > 2
    assert not d.effect("nonsense")


def test_effects_set_one_saturation_soften_sharpen_corners_fades_and_cut_edges():
    from conftest import noise_image
    from PySide6.QtGui import QColor, QImage
    from document import Document

    flat = QImage(80, 60, QImage.Format_ARGB32)
    flat.fill(QColor(200, 80, 40))
    d = Document(flat.copy())
    assert d.effect("saturation", amount=-100)
    c = d.base.pixelColor(40, 30)
    assert abs(c.red() - c.green()) < 3 and abs(c.green() - c.blue()) < 3
    d.undo()
    assert d.effect("saturation", amount=60)
    assert d.base.pixelColor(40, 30).alpha() == 255
    d.undo()
    n = Document(noise_image(60, 40, seed=3))
    rough = n.base.copy()
    assert n.effect("soften", amount=8)
    diff = lambda img: sum(abs(img.pixelColor(x, 20).red() - img.pixelColor(x + 1, 20).red()) for x in range(5, 50))
    assert diff(n.base) < diff(rough) / 3
    n.undo()
    assert n.effect("sharpen", amount=80) and n.base.size() == rough.size()
    d2 = Document(flat.copy())
    assert d2.effect("round_corners", radius=20)
    assert d2.base.pixelColor(0, 0).alpha() == 0 and d2.base.pixelColor(40, 30).alpha() == 255
    d2.undo()
    assert d2.effect("fade_edges", size=15)
    assert d2.base.pixelColor(0, 30).alpha() < 40 and d2.base.pixelColor(40, 30).alpha() == 255 and d2.base.pixelColor(0, 0).alpha() < 10
    for name in ("torn_edge", "saw_edge", "wave_edge"):
        d2.undo() if d2.can_undo() else None
        e = Document(flat.copy())
        assert e.effect(name, size=10)
        assert e.base.size() == flat.size()
        assert e.base.pixelColor(40, 30).alpha() == 255
        assert sum(1 for x in range(80) if e.base.pixelColor(x, 0).alpha() < 128) >= 8  # the top edge is cut, not straight


def test_sharpen_overshoots_at_an_edge_and_leaves_flat_areas_alone():
    from PySide6.QtGui import QColor, QImage, QPainter
    from document import Document

    img = QImage(60, 20, QImage.Format_ARGB32)
    img.fill(QColor(100, 100, 100))
    p = QPainter(img)
    p.fillRect(30, 0, 30, 20, QColor(160, 160, 160))
    p.end()
    d = Document(img)
    assert d.effect("sharpen", amount=100)
    row = [d.base.pixelColor(x, 10).red() for x in range(60)]
    assert row[2] == 100 and row[57] == 160  # flat parts unchanged
    assert min(row[25:30]) < 100 and max(row[30:36]) > 160  # a dip before the edge, a peak after it


def test_tags_are_cleaned_bounded_and_saved():
    from conftest import noise_image
    from document import MAX_TAG, MAX_TAGS, Document, clean_tags

    assert clean_tags("Bug, web ,  BUG,,  two   words ") == ["bug", "web", "two words"]
    assert clean_tags(["a,b", 5, None, "x" * 200])[0] == "a b" and len(clean_tags(["x" * 200])[0]) == MAX_TAG
    assert len(clean_tags([str(i) for i in range(100)])) == MAX_TAGS and clean_tags(7) == [] and clean_tags({"a": 1}) == []
    d = Document(noise_image(10, 10))
    d.tags = ["one", "two"]
    d.source_app = "chrome"
    back = Document.from_dict(__import__("json").loads(d.dumps()), d.base)
    assert back.tags == ["one", "two"] and back.source_app == "chrome"
    old = Document.from_dict({"schema": 1, "items": []}, d.base)  # a capture from before tags
    assert old.tags == [] and old.source_app == ""
    bad = Document.from_dict({"schema": 1, "tags": "a, b", "source_app": 5, "items": []}, d.base)
    assert bad.tags == ["a", "b"] and bad.source_app == ""


def test_trim_is_quick_on_a_big_plain_picture_and_agrees_with_the_slow_way():
    import time

    from PySide6.QtGui import QColor, QImage
    from document import Document

    big = QImage(3840, 2160, QImage.Format_ARGB32)
    big.fill(QColor("#ffffff"))
    t0 = time.perf_counter()
    d = Document(big)
    assert not d.trim()  # one color all over
    assert time.perf_counter() - t0 < 1.0
    small = QImage(400, 300, QImage.Format_ARGB32)
    small.fill(QColor("#ffffff"))
    for x in range(100, 110):
        for y in range(50, 70):
            small.setPixelColor(x, y, QColor("#000000"))
    d2 = Document(small)
    assert d2.trim_rect() == d2.trim_rect(tolerance=1) == QRect(100, 50, 10, 20)  # the bytes way and the pixel way agree
    clear = QImage(50, 40, QImage.Format_ARGB32)
    clear.fill(QColor(9, 9, 9, 0))
    clear.setPixelColor(10, 5, QColor(1, 2, 3, 255))
    assert Document(clear).trim_rect() == QRect(10, 5, 1, 1)  # a transparent border of any color


# ---- a capture keeps what its join was told ----
def test_a_join_warning_is_saved_with_the_capture_and_a_capture_without_one_is_saved_as_before():
    d = doc()
    assert "join_warning" not in json.loads(d.dumps()), "nothing is added to a capture that has none"
    d.join_warning = "2 of the joins between pictures did not line up: look."
    data = json.loads(d.dumps())
    assert data["join_warning"] == d.join_warning
    assert Document.from_dict(data, d.base).join_warning == d.join_warning
    del data["join_warning"]  # a capture saved before this existed
    assert Document.from_dict(data, d.base).join_warning == ""


def test_a_join_warning_that_is_not_text_or_is_too_long_is_not_trusted():
    d = doc()
    data = json.loads(d.dumps())
    for bad in (7, ["a"], {"a": 1}, None, True):
        assert Document.from_dict(dict(data, join_warning=bad), d.base).join_warning == ""
    assert len(Document.from_dict(dict(data, join_warning="x" * 5000), d.base).join_warning) == 600
