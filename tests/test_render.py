import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage

from conftest import noise_image
from document import Document, Item
from render import PIN_R, bounds, hit, layout_margin, render


def blank(w=400, h=300):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    return Document(img)


def test_notes_sit_beside_their_pins_when_there_is_room():
    tops, need = layout_margin([100, 300], [40, 40], 500)
    assert tops == [80, 280] and need == 500


def test_notes_never_overlap_and_keep_their_pins_order():
    tops, need = layout_margin([100, 105, 110], [50, 50, 50], 500, gap=10)
    assert tops[1] >= tops[0] + 50 + 10 and tops[2] >= tops[1] + 50 + 10
    assert all(t >= 12 for t in tops)


def test_notes_that_do_not_fit_make_the_picture_taller():
    tops, need = layout_margin([20, 30, 40, 50], [100, 100, 100, 100], 200, gap=10, pad=12)
    assert need >= tops[-1] + 100 + 12 and need > 200


def test_notes_are_listed_by_pin_number_but_placed_by_height():
    tops, _ = layout_margin([300, 50], [40, 40], 500)  # pin 1 is lower than pin 2
    assert tops[1] < tops[0]


def test_a_picture_without_pins_has_no_margin():
    d = blank()
    d.add(Item("box", x=10, y=10, x2=100, y2=80))
    out = render(d)
    assert (out.width(), out.height()) == (400, 300)


def test_pins_add_a_margin_and_it_can_be_left_out():
    d = blank()
    d.add(Item("pin", x=100, y=100, text="First note"))
    with_m = render(d)
    assert with_m.width() > 400 and with_m.height() >= 300
    assert render(d, with_margin=False).width() == 400


def test_marks_are_drawn_where_they_belong():
    d = blank()
    d.add(Item("box", x=50, y=50, x2=150, y2=120, color="#ff0000", width=6))
    d.add(Item("pin", x=300, y=200, color="#0000ff", text="x"))
    out = render(d, with_margin=False)
    assert QColor(out.pixel(50, 85)).red() > 200 and QColor(out.pixel(50, 85)).green() < 80
    assert QColor(out.pixel(100, 85)).name() == "#ffffff"  # the inside of a box stays clear
    pin = QColor(out.pixel(300 - 8, 200))
    assert pin.blue() > 200 and pin.red() < 80


def test_a_highlight_tints_but_shows_through():
    d = Document(noise_image(120, 80))
    d.add(Item("highlight", x=10, y=10, x2=60, y2=40, color="#ffd60a"))
    out = render(d)
    assert out.pixel(30, 20) != d.base.pixel(30, 20)


def test_the_margin_grows_the_picture_when_the_notes_need_room():
    d = blank(300, 120)
    for n in range(6):
        d.add(Item("pin", x=20 + 40 * n, y=30, text="A note that is long enough to wrap onto more than one line " * 2))
    assert render(d).height() > 120


def test_hit_testing_finds_thin_things_with_some_slack():
    arrow = Item("arrow", x=0, y=0, x2=100, y2=0, width=4)
    assert hit(arrow, QPointF(50, 5)) and not hit(arrow, QPointF(50, 40))
    box = Item("box", x=10, y=10, x2=110, y2=110, width=4)
    assert hit(box, QPointF(10, 60)) and not hit(box, QPointF(60, 60))
    pin = Item("pin", x=40, y=40)
    assert hit(pin, QPointF(44, 44)) and not hit(pin, QPointF(80, 80))
    pen = Item("pen", points=[[0, 0], [100, 0]], width=3)
    assert hit(pen, QPointF(50, 4)) and not hit(pen, QPointF(50, 30))
    assert bounds(pin).width() == 2 * PIN_R


def test_a_four_k_capture_gets_bigger_marks():
    small, big = blank(1000, 600), blank(3840, 2160)
    for d in (small, big):
        d.add(Item("pin", x=500, y=300, text="x"))
    assert bounds(big.items[0], 3840 / 1400).width() > bounds(small.items[0]).width()


def test_a_mark_that_runs_past_the_picture_is_cut_there_and_does_not_cover_the_margin():
    d = blank(400, 300)
    d.add(Item("pin", x=100, y=100, text="a note", color="#ffffff"))
    d.add(Item("box", x=300, y=50, x2=700, y2=250, color="#ff0000", width=6))
    out = render(d, with_margin=True)
    assert out.width() > 400
    for x in range(404, out.width()):  # the margin has no red from the box
        c = out.pixelColor(x, 150)
        assert not (c.red() > 200 and c.green() < 60 and c.blue() < 60)


def test_a_text_mark_wraps_instead_of_running_off_the_picture():
    """a typed sentence was one line wider than the picture."""
    d = blank(400, 300)
    t = d.add(Item("text", x=10, y=10, text="a long sentence that has to wrap before it leaves the picture altogether, so words stay visible", size=16, color="#ffcc00"))
    assert bounds(t).width() <= 340 and bounds(t).height() > 30


def test_the_pin_badge_in_the_margin_has_an_edge_even_when_it_is_white():
    """a white badge on the light margin was nearly invisible."""
    d = blank(400, 300)
    d.add(Item("pin", x=100, y=100, text="note", color="#ffffff"))
    out = render(d, with_margin=True)
    bg = out.pixelColor(out.width() - 1, 2)
    ring = [out.pixelColor(x, y) for x in range(400, out.width()) for y in range(60, 140)]
    assert any(abs(c.red() - bg.red()) + abs(c.green() - bg.green()) > 90 for c in ring)  # a dark edge pixel exists


# ---- shapes, lines, ends, opacity, dash, shadow, fill ----

def _px(img, x, y):
    return img.pixelColor(x, y)


def test_an_ellipse_is_round_and_a_rounded_box_has_rounded_corners():
    from document import Item as I

    d = blank(200, 200)
    d.add(I("ellipse", x=20, y=20, x2=180, y2=180, color="#ff0000", width=6))
    d.add(I("rounded", x=0, y=0, x2=0, y2=0))  # empty: draws nothing, does not fail
    out = render(d, with_margin=False)
    assert _px(out, 20, 100).red() > 200 and _px(out, 20, 100).green() < 80  # the left edge of the circle
    assert _px(out, 21, 21).green() > 240  # the corner of its bounding box is not drawn
    d2 = blank(200, 200)
    d2.add(I("rounded", x=20, y=20, x2=180, y2=180, color="#ff0000", width=6))
    out2 = render(d2, with_margin=False)
    assert _px(out2, 20, 20).green() > 240  # the very corner is cut by the rounding
    assert _px(out2, 100, 20).red() > 200  # the straight edge is there


def test_a_fill_covers_the_inside_and_a_dash_leaves_gaps():
    from document import Item as I

    d = blank(200, 100)
    d.add(I("box", x=10, y=10, x2=190, y2=90, color="#0000ff", width=4, fill="#00ff00"))
    out = render(d, with_margin=False)
    assert _px(out, 100, 50).green() > 200 and _px(out, 100, 50).red() < 60
    d2 = blank(300, 40)
    d2.add(I("line", x=5, y=20, x2=295, y2=20, color="#000000", width=4, dash="dash", end="none"))
    out2 = render(d2, with_margin=False)
    row = [_px(out2, x, 20).red() < 100 for x in range(10, 290)]
    assert any(row) and not all(row)  # dark where the dashes are, light between them


def test_opacity_and_a_shadow_change_what_is_drawn():
    from document import Item as I

    d = blank(100, 100)
    d.add(I("box", x=10, y=10, x2=90, y2=90, color="#000000", width=10, opacity=0.4))
    out = render(d, with_margin=False)
    c = _px(out, 12, 50)
    assert 120 < c.red() < 200  # a 40% black over white is gray
    d2 = blank(100, 100)
    d2.add(I("box", x=10, y=10, x2=60, y2=60, color="#000000", width=4, shadow=True))
    out2 = render(d2, with_margin=False)
    assert _px(out2, 62, 62).red() < 230  # the shadow shows just outside the corner, down and to the right
    assert _px(out, 2, 2).red() == 255  # outside the mark nothing changed


def test_line_ends_none_arrow_round_tee_and_a_double_headed_arrow():
    from document import Item as I

    def ends(start, end):
        d = blank(200, 60)
        d.add(I("arrow", x=30, y=30, x2=170, y2=30, color="#000000", width=3, start=start, end=end))
        return render(d, with_margin=False)

    plain = ends("none", "none")
    head = ends("none", "arrow")
    tee = ends("none", "tee")
    both = ends("arrow", "arrow")
    assert _px(plain, 160, 26).red() > 240 and _px(head, 160, 26).red() < 120  # an arrowhead is wider than the line
    assert _px(tee, 170, 24).red() < 120 and _px(tee, 150, 24).red() > 240  # a T bar at the end only
    assert _px(both, 40, 26).red() < 120 and _px(both, 160, 26).red() < 120  # heads at both ends


def test_the_new_properties_survive_a_save_and_old_files_still_load():
    from document import Document as D, Item as I

    d = blank(50, 50)
    d.add(I("arrow", x=1, y=1, x2=5, y2=5, opacity=0.5, dash="dot", shadow=True, start="round", end="tee"))
    d.add(I("box", x=1, y=1, x2=5, y2=5, fill="#123456"))
    back = D.from_dict(__import__("json").loads(d.dumps()), d.base)
    a, b = back.items
    assert (a.opacity, a.dash, a.shadow, a.start, a.end, b.fill) == (0.5, "dot", True, "round", "tee", "#123456")
    old = {"schema": 1, "items": [{"kind": "arrow", "x": 1, "y": 1, "x2": 9, "y2": 9, "opacity": "nan", "dash": "zigzag", "end": "bogus"}]}
    it = D.from_dict(old, d.base).items
    assert (it[0].dash, it[0].end) == ("solid", "arrow") if it else True  # a damaged value is replaced by the default
    plain = {"schema": 1, "items": [{"kind": "arrow", "x": 1, "y": 1, "x2": 9, "y2": 9}]}
    assert D.from_dict(plain, d.base).items[0].end == "arrow"  # a file from before these properties: the arrow keeps its head


def test_text_marks_have_a_font_size_style_alignment_outline_and_an_optional_box():
    from document import Item as I

    def one(**kw):
        d = blank(300, 80)
        kw.setdefault("size", 30)
        d.add(I("text", x=10, y=10, text="Hello", color="#ff0000", **kw))
        return render(d, with_margin=False)

    boxed = one()
    plain = one(bg=False)
    assert boxed.pixelColor(12, 12).red() > 200 and boxed.pixelColor(12, 12).green() < 80  # the red box behind
    assert plain.pixelColor(12, 12).green() > 240  # no box: the page shows
    assert any(plain.pixelColor(x, y).green() < 120 for x in range(10, 120) for y in range(10, 50))  # but the letters are red
    big = one(bg=False, size=60)
    assert bounds_h(big) > bounds_h(plain)
    outlined = one(bg=False, outline="#0000ff", outline_w=3)
    assert any(outlined.pixelColor(x, y).blue() > 200 and outlined.pixelColor(x, y).red() < 80 for x in range(5, 130) for y in range(5, 60))
    d = blank(300, 80)
    for al in ("left", "right"):
        d.add(I("text", x=10, y=10, text="Hi", color="#ff0000", size=20, bg=False, align=al))
    from render import text_box

    assert text_box(d.items[0]).width() == text_box(d.items[1]).width()  # the alignment moves the words inside the box, not the box
    it = I("text", x=0, y=0, text="Hello world", size=24, italic=True, underline=True, font="Arial")
    assert text_box(it).width() > 0


def bounds_h(img):
    ys = [y for y in range(img.height()) for x in range(0, img.width(), 2) if img.pixelColor(x, y).green() < 120]
    return (max(ys) - min(ys)) if ys else 0


def test_a_blur_mark_softens_the_picture_for_looks_and_hides_nothing_for_good():
    from conftest import noise_image, same_fraction
    from PySide6.QtCore import QRect
    from document import Document as D, Item as I

    d = D(noise_image(200, 120, seed=5))
    before = d.base.copy()
    d.add(I("blur", x=40, y=30, x2=140, y2=90, amount=8))
    out = render(d, with_margin=False)
    assert same_fraction(before, out, QRect(40, 30, 100, 60)) < 0.2  # the blurred area is not the original any more
    assert same_fraction(before, out, QRect(0, 0, 30, 120)) > 0.99  # and outside it nothing changed
    assert d.base == before and d.level == 0  # the picture itself is untouched: a blur is not a redaction
    # random noise, blurred, has far less variation between neighbours
    def jag(img):
        return sum(abs(img.pixelColor(x, 60).red() - img.pixelColor(x + 1, 60).red()) for x in range(45, 135))

    assert jag(out) < jag(before) / 3


def test_a_blur_survives_a_save_and_has_a_strength():
    from document import Document as D, Item as I

    d = blank(50, 50)
    d.add(I("blur", x=1, y=1, x2=40, y2=40, amount=25))
    assert D.from_dict(__import__("json").loads(d.dumps()), d.base).items[0].amount == 25
    bad = {"schema": 1, "items": [{"kind": "blur", "x": 1, "y": 1, "x2": 9, "y2": 9, "amount": 9999}]}
    assert D.from_dict(bad, d.base).items[0].amount == 40


def test_pin_badges_are_circles_squares_or_pointed_and_say_their_letter():
    from document import Item as I

    def one(shape, spot=(60, 60)):
        d = blank(120, 120)
        d.add(I("pin", x=spot[0], y=spot[1], color="#ff0000", shape=shape))
        return d, render(d, with_margin=False)

    d, circle = one("circle")
    _, square = one("square")
    d3, pointed = one("pointed")
    corner = lambda img: img.pixelColor(60 - 12, 60 - 12).green()  # the corner of the badge's box
    assert corner(circle) > 240 and corner(square) < 80  # a circle leaves the corner empty, a square fills it
    assert pointed.pixelColor(60, 60 - 7).green() < 80  # the point reaches down to the spot
    assert pointed.pixelColor(60, 60 + 12).green() > 240  # and no further
    assert bounds(d3.items[0]).top() < bounds(one("circle")[0].items[0]).top()  # a pointed pin stands above its spot
    d.set_numbering("letter")
    assert d.pin_text(1) == "A"  # (the offscreen test platform has no fonts, so the letter itself is checked in the document test)



def test_a_blur_softens_the_marks_drawn_before_it_too():
    from document import Item as I

    d = blank(120, 120)
    d.add(I("box", x=20, y=20, x2=100, y2=100, color="#000000", fill="#000000"))
    d.add(I("blur", x=0, y=0, x2=120, y2=120, amount=12))
    out = render(d, with_margin=False)
    assert out.pixelColor(60, 60).red() < 200 and out.pixelColor(60, 60).red() != 255  # the black box shows through the blur
    bare = blank(120, 120)
    bare.add(I("blur", x=0, y=0, x2=120, y2=120, amount=12))
    assert render(bare, with_margin=False).pixelColor(60, 60).red() == 255  # (a blur of nothing but white stays white)
    d2 = blank(120, 120)
    d2.add(I("blur", x=0, y=0, x2=120, y2=120, amount=12))
    d2.add(I("box", x=20, y=20, x2=100, y2=100, color="#000000", fill="#000000"))
    assert render(d2, with_margin=False).pixelColor(60, 60).red() == 0  # a mark drawn after the blur is sharp on top of it


def test_a_repeated_blur_is_cached_and_the_number_of_blurs_and_letters_is_bounded():
    from document import MAX_BLURS, MAX_BLURS_LOADED, MAX_TOTAL_TEXT, Document as D, Item as I
    from render import blurred

    d = blank(80, 80)
    part = d.base.copy(0, 0, 40, 40)
    assert blurred(part, 10) is blurred(part, 10)
    for _ in range(MAX_BLURS):
        d.add(I("blur", x=0, y=0, x2=10, y2=10))
    with pytest.raises(ValueError, match="Too many blurs"):
        d.add(I("blur", x=0, y=0, x2=10, y2=10))
    raw = {"schema": 1, "items": [{"kind": "blur", "x": 0, "y": 0, "x2": 5, "y2": 5}] * 150
           + [{"kind": "text", "x": 0, "y": 0, "text": "x" * 4000}] * 5}
    back = D.from_dict(raw, d.base)
    assert sum(1 for i in back.items if i.kind == "blur") == MAX_BLURS_LOADED
    assert sum(len(i.text) for i in back.items if i.kind == "text") == 20000  # (a saved file may hold what older versions allowed)
    e = D(d.base)
    for _ in range(3):
        e.add(I("text", x=0, y=0, text="y" * 4000))
    with pytest.raises(ValueError, match="too much text"):
        e.add(I("text", x=0, y=0, text="y" * 4000))
    assert sum(len(i.text) for i in e.items) == MAX_TOTAL_TEXT


def test_a_blur_is_never_weak_and_never_see_through():
    from document import MIN_BLUR, Document as D, Item as I
    from conftest import noise_image

    weak = D(noise_image(60, 60, seed=4))
    weak.add(I("blur", x=0, y=0, x2=60, y2=60, amount=1))
    assert weak.items[0].amount == 1  # (added raw) ...
    strong = D(noise_image(60, 60, seed=4))
    strong.add(I("blur", x=0, y=0, x2=60, y2=60, amount=MIN_BLUR))
    assert render(weak, with_margin=False) == render(strong, with_margin=False)  # ... but drawn no weaker than the minimum
    assert D.from_dict({"schema": 1, "items": [{"kind": "blur", "x": 0, "y": 0, "x2": 9, "y2": 9, "amount": 1}]}, weak.base).items[0].amount == MIN_BLUR
    faint = D(noise_image(60, 60, seed=4))
    faint.add(I("blur", x=0, y=0, x2=60, y2=60, amount=MIN_BLUR, opacity=0.1))
    assert render(faint, with_margin=False) == render(strong, with_margin=False)  # opacity does not make it show the sharp picture


def test_a_text_shadow_is_as_see_through_as_any_other_shadow():
    from document import Item as I
    from render import text_box

    d = blank(200, 120)
    it = d.add(I("text", x=20, y=20, text="hello", color="#ffd60a", shadow=True))
    box = text_box(it, 1.0)
    out = render(d, with_margin=False)
    x, y = int(box.center().x()), int(box.bottom()) + 1  # just under the box: only the shadow reaches it
    assert 90 < out.pixelColor(x, y).red() < 200  # a soft gray over white (130/255 black), not near-black


# ---- magnifying lens and spotlight ----

def _checker():
    from PySide6.QtGui import QColor, QImage, QPainter

    img = QImage(200, 120, QImage.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.fillRect(95, 55, 10, 10, QColor("#ff0000"))  # a small red square in the middle
    p.end()
    return img


def test_a_lens_enlarges_what_is_under_its_middle_and_the_rest_is_untouched():
    from PySide6.QtGui import QColor

    d = Document(_checker())
    d.add(Item("magnify", x=70, y=30, x2=130, y2=90, zoom=3.0, color="#000000"))  # 60 x 60 round lens over the red square
    out = render(d, with_margin=False)
    # the 10 px square, enlarged 3x, covers 30 px: a point 12 px from the center is red now, and was white before
    assert _checker().pixelColor(112, 60) == QColor("white") and out.pixelColor(112, 60) == QColor("#ff0000")
    assert out.pixelColor(10, 10) == QColor("white") and out.pixelColor(190, 110) == QColor("white")
    # round: the corner of its rectangle is not lens
    assert out.pixelColor(71, 31) == QColor("white")


def test_a_lens_reads_what_is_drawn_before_it_and_a_square_lens_fills_its_corners():
    from PySide6.QtGui import QColor

    d = Document(_checker())
    d.add(Item("box", x=96, y=56, x2=104, y2=64, color="#0000ff", width=2, fill=False))
    d.add(Item("magnify", x=70, y=30, x2=130, y2=90, zoom=3.0, shape="square", color="#000000"))
    out = render(d, with_margin=False)
    assert any(out.pixelColor(x, y) == QColor("#0000ff") for x in range(70, 130) for y in range(30, 90))  # the box was enlarged too
    assert out.pixelColor(75, 35).name() in ("#ffffff", "#fefefe", "#fdfdfd")  # the square lens has its corner (it shows white, enlarged)


def test_a_spotlight_dims_everything_outside_it_and_a_click_inside_goes_through():
    from PySide6.QtCore import QPointF

    import render as r

    d = Document(_checker())
    s = d.add(Item("spotlight", x=60, y=30, x2=140, y2=90, opacity=0.6))
    out = render(d, with_margin=False)
    assert out.pixelColor(100, 60).red() > 200 and out.pixelColor(5, 5).red() < 140  # lit inside, dimmed outside
    assert not r.hit(s, QPointF(100, 60), 1.0) and r.hit(s, QPointF(60, 60), 1.0)  # only its edge can be picked


def test_lenses_are_limited_saved_and_loaded_with_their_zoom():
    import pytest

    d = Document(_checker())
    for _ in range(10):
        d.add(Item("magnify", x=10, y=10, x2=40, y2=40))
    with pytest.raises(ValueError):
        d.add(Item("magnify", x=10, y=10, x2=40, y2=40))
    for _ in range(3):
        d.add(Item("spotlight", x=10, y=10, x2=40, y2=40))
    with pytest.raises(ValueError):
        d.add(Item("spotlight", x=10, y=10, x2=40, y2=40))
    z = Document(_checker())
    z.add(Item("magnify", x=10, y=10, x2=40, y2=40, zoom=999))
    assert z.items[0].zoom == 8.0
    back = Document.from_dict(z.to_dict(), _checker())
    assert back.items[0].kind == "magnify" and back.items[0].zoom == 8.0
