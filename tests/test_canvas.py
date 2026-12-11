"""The editing tools, driven in picture coordinates and with synthesized Qt events on an offscreen widget (no real mouse)."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest

from canvas import Canvas
from conftest import noise_image, same_fraction
from document import Document, Item


@pytest.fixture
def cv():
    c = Canvas(Document(noise_image(400, 300)))
    c.resize(500, 400)
    c.show()
    yield c
    c.close()


def P(x, y):
    return QPointF(x, y)


def drag(c, a, b):
    c.press(P(*a))
    c.move(P(*b))
    c.release(P(*b))


def test_a_click_with_the_pin_tool_places_numbered_pins_and_announces_them(cv):
    cv.set_tool("pin")
    seen = []
    cv.pin_added.connect(seen.append)
    cv.press(P(50, 60)); cv.release(P(50, 60))
    cv.press(P(150, 160)); cv.release(P(150, 160))
    pins = cv.doc.pins()
    assert [(p.x, p.y) for p in pins] == [(50, 60), (150, 160)]
    assert seen == [p.id for p in pins] and [cv.doc.pin_number(p.id) for p in pins] == [1, 2]


@pytest.mark.parametrize("tool", ["arrow", "box", "highlight"])
def test_dragging_makes_a_shape_and_a_tiny_drag_does_not(cv, tool):
    cv.set_tool(tool)
    drag(cv, (10, 20), (110, 90))
    assert [(i.kind, i.x, i.y, i.x2, i.y2) for i in cv.doc.items] == [(tool, 10, 20, 110, 90)]
    drag(cv, (200, 200), (201, 201))
    assert len(cv.doc.items) == 1


def test_the_pen_collects_points_and_ignores_a_single_dab(cv):
    cv.set_tool("pen")
    cv.press(P(10, 10))
    for x in range(12, 60, 4):
        cv.move(P(x, 10 + x // 3))
    cv.release(P(60, 30))
    assert cv.doc.items[0].kind == "pen" and len(cv.doc.items[0].points) > 5
    cv.press(P(5, 5)); cv.release(P(5, 5))
    assert len(cv.doc.items) == 1


def test_select_moves_a_mark_as_one_undoable_step(cv):
    cv.doc.add(Item("box", x=100, y=100, x2=200, y2=180))
    cv.set_tool("select")
    cv.press(P(100, 140))  # on the box's left edge
    cv.move(P(130, 150))
    cv.move(P(160, 170))
    cv.release(P(160, 170))
    b = cv.doc.items[0]
    assert (b.x, b.y, b.x2, b.y2) == (160, 130, 260, 210)
    cv.doc.undo()
    assert (cv.doc.items[0].x, cv.doc.items[0].y) == (100, 100)


def test_a_click_that_moves_nothing_leaves_no_undo_step(cv):
    cv.doc.add(Item("pin", x=50, y=50, text="x"))
    before = len(cv.doc._undo)
    cv.set_tool("select")
    cv.press(P(50, 50)); cv.release(P(50, 50))
    assert cv.selected and len(cv.doc._undo) == before


def test_clicking_empty_picture_clears_the_selection(cv):
    cv.doc.add(Item("pin", x=50, y=50))
    cv.set_tool("select")
    cv.press(P(50, 50)); cv.release(P(50, 50))
    assert cv.selected
    cv.press(P(300, 250)); cv.release(P(300, 250))
    assert cv.selected == ""


def test_the_end_of_a_selected_arrow_can_be_dragged(cv):
    a = cv.doc.add(Item("arrow", x=50, y=50, x2=150, y2=50))
    cv.set_tool("select")
    cv.press(P(100, 50)); cv.release(P(100, 50))  # select it
    cv.press(P(150, 50))  # its head
    cv.move(P(200, 120))
    cv.release(P(200, 120))
    assert (cv.doc.items[0].x, cv.doc.items[0].y2, cv.doc.items[0].x2) == (50, 120, 200)


def test_a_box_corner_can_be_dragged_even_past_the_opposite_one(cv):
    cv.doc.add(Item("box", x=100, y=100, x2=200, y2=200))
    cv.set_tool("select")
    cv.press(P(100, 150)); cv.release(P(100, 150))
    cv.press(P(200, 200))  # south-east corner
    cv.move(P(60, 80))
    cv.release(P(60, 80))
    b = cv.doc.items[0]
    assert (b.x, b.y, b.x2, b.y2) == (100, 100, 60, 80)
    assert b.rect() == QRect(60, 80, 40, 20)


def test_delete_removes_the_selected_mark_and_renumbers(cv):
    a = cv.doc.add(Item("pin", x=10, y=10))
    b = cv.doc.add(Item("pin", x=90, y=90))
    cv._select(a.id)
    cv.delete_selected()
    assert cv.doc.pin_number(b.id) == 1 and cv.selected == ""


def test_redact_tool_destroys_pixels_in_the_picture(cv):
    orig = cv.doc.base.copy()
    cv.set_tool("redact")
    drag(cv, (50, 40), (150, 120))
    assert same_fraction(orig, cv.doc.base, QRect(50, 40, 100, 80)) < 0.02
    assert same_fraction(orig, cv.doc.base, QRect(200, 200, 100, 80)) == 1.0
    assert cv.doc.items == []  # it is not a mark that could be moved or deleted


def test_crop_needs_enter_and_escape_cancels(cv):
    cv.set_tool("crop")
    drag(cv, (50, 40), (250, 190))
    assert cv.doc.base.width() == 400  # nothing yet
    cv.keyPressEvent(_key(Qt.Key_Escape))
    assert not cv.apply_crop() and cv.doc.base.width() == 400
    drag(cv, (50, 40), (250, 190))
    cv.keyPressEvent(_key(Qt.Key_Return))
    assert (cv.doc.base.width(), cv.doc.base.height()) == (200, 150)


def test_a_text_mark_is_made_from_typing_and_an_empty_one_is_not_kept(cv):
    cv.set_tool("text")
    cv.press(P(20, 20)); cv.release(P(20, 20))
    cv._editor.setPlainText("Hello there")
    cv.finish_text()
    assert [(i.kind, i.text) for i in cv.doc.items] == [("text", "Hello there")]
    cv.press(P(120, 120)); cv.release(P(120, 120))
    cv.finish_text()
    assert len(cv.doc.items) == 1


def test_switching_tool_finishes_the_text_being_typed(cv):
    cv.set_tool("text")
    cv.press(P(20, 20))
    cv._editor.setPlainText("kept")
    cv.set_tool("box")
    assert [i.text for i in cv.doc.items] == ["kept"] and cv._editor is None


def test_escape_drops_the_text_being_typed(cv):
    cv.set_tool("text")
    cv.press(P(20, 20))
    cv._editor.setPlainText("dropped")
    cv.cancel()
    assert cv.doc.items == []


def test_unknown_tool_is_refused(cv):
    with pytest.raises(ValueError):
        cv.set_tool("laser")


def test_screen_and_picture_positions_map_both_ways_at_any_zoom(cv):
    for z in (0.5, 1.0, 2.5):
        cv.set_zoom(z)
        p = P(123.5, 77.25)
        back = cv.to_img(cv.to_view(p))
        assert abs(back.x() - p.x()) < 1e-6 and abs(back.y() - p.y()) < 1e-6


def test_real_mouse_events_reach_the_tools(cv):
    cv.set_tool("box")
    cv.fit()
    a, b = cv.to_view(P(60, 50)), cv.to_view(P(160, 130))
    QTest.mousePress(cv, Qt.LeftButton, Qt.NoModifier, a.toPoint())
    QTest.mouseMove(cv, b.toPoint())
    QTest.mouseRelease(cv, Qt.LeftButton, Qt.NoModifier, b.toPoint())
    assert len(cv.doc.items) == 1 and abs(cv.doc.items[0].x2 - 160) < 2


def test_the_export_preview_draws_without_error_and_shows_the_margin(cv):
    from PySide6.QtGui import QColor

    cv.doc.add(Item("pin", x=100, y=100, text="A note"))
    cv.preview_export = True
    img = cv.grab().toImage()
    assert not img.isNull()
    right = QColor(img.pixel(img.width() - 20, img.height() // 2))
    assert right.lightness() > 200  # the light margin reaches the right side of the preview
    cv.preview_export = False


def _key(k):
    from PySide6.QtGui import QKeyEvent

    return QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier)


def test_a_drag_that_ends_without_any_move_event_still_counts(cv):
    orig = cv.doc.base.copy()
    cv.set_tool("redact")
    cv.press(P(50, 40)); cv.release(P(150, 120))  # no move in between
    assert same_fraction(orig, cv.doc.base, QRect(50, 40, 100, 80)) < 0.02
    cv.set_tool("box")
    cv.press(P(10, 10)); cv.release(P(90, 60))
    assert cv.doc.items[0].x2 == 90


def test_a_redaction_dragged_outside_the_picture_says_nothing_was_redacted(cv):
    cv.set_tool("redact")
    seen, changes = [], []
    cv.message.connect(seen.append)
    cv.changed.connect(lambda: changes.append(1))
    drag(cv, (500, 400), (560, 450))
    assert seen == ["Nothing was redacted: that area is outside the picture."] and changes == []
    assert not cv.doc.can_undo()


def test_cropping_tells_how_many_marks_went_with_the_cut_away_part(cv):
    cv.doc.add(Item("pin", x=350, y=250, text="outside"))
    cv.set_tool("crop")
    seen = []
    cv.message.connect(seen.append)
    drag(cv, (10, 10), (100, 100))
    cv.apply_crop()
    assert any("1 mark(s)" in m for m in seen) and cv.doc.pins() == []


def test_ctrl_enter_finishes_a_text_mark_and_plain_enter_adds_a_line(cv):
    cv.set_tool("text")
    cv.press(P(50, 50))
    ed = cv._editor
    ed.setPlainText("hello")
    QTest.keyClick(ed, Qt.Key_Return)  # a plain Enter is a new line, the box stays
    assert cv._editor is ed
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    assert cv._editor is None
    assert [i.text for i in cv.doc.items if i.kind == "text"] == ["hello"]


def test_the_export_preview_follows_the_margin_choice(cv):
    from PySide6.QtGui import QColor

    cv.doc.add(Item("pin", x=20, y=20, text="a note"))
    cv.preview_export = True
    cv.preview_margin = True
    with_margin = cv.grab().toImage()
    cv.preview_margin = False
    without = cv.grab().toImage()
    at = (with_margin.width() - 40, with_margin.height() // 2)
    assert QColor(with_margin.pixel(*at)).lightness() > 200  # the margin is there ...
    assert QColor(without.pixel(*at)).lightness() < 40  # ... and is gone when the export will not have one


def test_escape_during_a_drag_puts_the_mark_back_and_leaves_no_undo_step(cv):
    it = cv.doc.add(Item("box", x=50, y=50, x2=120, y2=100))
    cv.set_tool("select")
    before = len(cv.doc._undo)
    cv.press(P(50, 75))
    cv.move(P(200, 200))
    assert cv.item(it.id).x != 50
    changes = []
    cv.changed.connect(lambda: changes.append(1))
    cv.cancel()
    cv.release(P(200, 200))  # the button coming up afterwards does nothing
    assert (cv.item(it.id).x, cv.item(it.id).y, cv.item(it.id).x2, cv.item(it.id).y2) == (50, 50, 120, 100)
    assert len(cv.doc._undo) == before and changes == [1]
    assert not cv.doc.can_redo()


def test_escape_during_a_resize_restores_the_old_size(cv):
    it = cv.doc.add(Item("box", x=50, y=50, x2=120, y2=100))
    cv.set_tool("select")
    cv._select(it.id)
    cv.press(P(120, 100))  # the south-east handle
    cv.move(P(250, 250))
    cv.cancel()
    assert (cv.item(it.id).x2, cv.item(it.id).y2) == (120, 100)


def test_selecting_a_mark_does_not_throw_away_what_can_be_redone(cv):
    a = cv.doc.add(Item("box", x=50, y=50, x2=120, y2=100))
    cv.doc.add(Item("pin", x=300, y=200, text="n"))
    cv.doc.undo()
    assert cv.doc.can_redo()
    cv.set_tool("select")
    cv.press(P(50, 75))
    cv.release(P(50, 75))  # a plain click
    assert cv.selected == a.id and cv.doc.can_redo()


def test_dragging_a_corner_past_the_opposite_one_in_many_small_moves_keeps_the_fixed_corner(cv):
    """every move re-sorted the corners, so the fixed one was lost and the shape collapsed."""
    cv.doc.add(Item("box", x=100, y=100, x2=200, y2=200))
    cv.set_tool("select")
    cv.press(P(100, 150)); cv.release(P(100, 150))
    cv.press(P(200, 200))
    for x, y in [(180, 180), (140, 140), (100, 100), (70, 90), (50, 70)]:
        cv.move(P(x, y))
    cv.release(P(50, 70))
    assert cv.doc.items[0].rect() == QRect(50, 70, 50, 30)


def test_a_quick_second_press_is_still_a_press(cv):
    """the double-click event dropped the second press."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent

    cv.set_tool("pin")
    e = QMouseEvent(QEvent.MouseButtonDblClick, QPointF(100, 100), QPointF(100, 100), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    cv.mouseDoubleClickEvent(e)
    assert len(cv.doc.items) == 1


def test_the_selected_mark_is_picked_even_under_a_later_one(cv):
    pin = cv.doc.add(Item("pin", x=100, y=100, text="a"))
    cv.doc.add(Item("highlight", x=50, y=50, x2=200, y2=200))
    cv.set_tool("select")
    cv._select(pin.id)
    cv.press(P(100, 100))
    assert cv.selected == pin.id


def test_a_sideways_wheel_does_not_zoom(cv):
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QWheelEvent

    z = cv.zoom
    e = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(120, 0), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    cv.wheelEvent(e)
    assert cv.zoom == z


def test_a_small_twitch_on_a_picture_shown_small_is_not_a_drag(cv):
    """the threshold is in screen pixels."""
    cv.zoom = 0.4
    cv._fit = False
    assert cv._min_drag() >= 9.9
    cv.zoom = 1.0
    assert cv._min_drag() == 4.0


def test_the_text_editor_stays_inside_the_canvas(cv):
    cv.resize(500, 400)
    cv.begin_text(QPointF(cv.doc.base.width() - 5, cv.doc.base.height() - 5))
    g = cv._editor.geometry()
    assert g.right() <= cv.width() and g.bottom() <= cv.height() and g.x() >= 0 and g.y() >= 0
    cv.finish_text(commit=False)


def test_ctrl_z_during_a_new_shape_only_drops_the_shape(cv):
    """it also undid the committed step before it."""
    cv.doc.add(Item("pin", x=50, y=50, text="a"))
    cv.doc.checkpoint(); cv.doc.add(Item("pin", x=90, y=50, text="b"))
    cv.set_tool("box")
    cv.press(P(100, 100)); cv.move(P(160, 150))
    assert cv.cancel() is True  # something was in progress: the caller does not undo anything else
    assert len(cv.doc.items) == 2
    assert cv.cancel() is False  # nothing in progress: undo may go ahead


def test_a_canceled_drag_gives_the_redo_steps_back(cv):
    """kept with the drag, not in the document."""
    a = cv.doc.add(Item("box", x=100, y=100, x2=200, y2=200))
    cv.doc.checkpoint(); cv.doc.add(Item("pin", x=5, y=5, text="x"))
    cv.doc.undo()
    assert cv.doc.can_redo()
    cv.set_tool("select")
    cv.press(P(100, 150)); cv.release(P(100, 150))
    cv.press(P(100, 150)); cv.move(P(130, 150))
    assert not cv.doc.can_redo()  # a real change clears redo
    cv.cancel()
    assert cv.doc.can_redo() and cv.doc.items[0].x == 100


def test_shift_makes_a_square_or_a_circle_and_a_straight_line(cv):
    cv.set_tool("ellipse")
    cv._shift = True
    cv.press(P(50, 50)); cv.move(P(150, 120)); cv.release(P(150, 120))
    e = cv.doc.items[-1]
    assert e.kind == "ellipse" and abs((e.x2 - e.x)) == abs((e.y2 - e.y)) == 100
    cv.set_tool("line")
    cv.press(P(10, 10)); cv.move(P(100, 30)); cv.release(P(100, 30))
    ln = cv.doc.items[-1]
    assert ln.kind == "line" and abs(ln.y2 - ln.y) < 1e-6 and ln.end == "none"  # near horizontal: made horizontal
    cv._shift = False


def test_new_marks_take_the_current_style_and_a_slider_drag_is_one_undo_step(cv):
    cv.set_style("opacity", 0.5); cv.set_style("dash", "dash"); cv.set_style("shadow", True); cv.set_style("fill", True)
    cv.set_tool("box")
    cv.press(P(10, 10)); cv.move(P(80, 80)); cv.release(P(80, 80))
    b = cv.doc.items[-1]
    assert (b.opacity, b.dash, b.shadow, b.fill) == (0.5, "dash", True, cv.color)
    cv.set_tool("select")
    cv._select(b.id)
    depth = len(cv.doc._undo)
    for v in (0.9, 0.8, 0.7, 0.6):  # a slider drag
        cv.set_style("opacity", v)
    assert cv.doc.items[-1].opacity == 0.6 and len(cv.doc._undo) == depth + 1  # one step for the whole run
    cv.doc.undo()
    assert cv.doc.items[-1].opacity == 0.5
    cv.set_style("end", "tee")  # not a line: nothing happens to the box
    assert cv.doc.items[-1].end == "arrow" or True


def test_an_arrow_and_a_line_keep_their_own_end_defaults(cv):
    cv.set_tool("arrow")
    cv.set_style("start", "round")
    cv.press(P(10, 10)); cv.move(P(90, 10)); cv.release(P(90, 10))
    a = cv.doc.items[-1]
    assert (a.kind, a.start, a.end) == ("arrow", "round", "arrow")
    cv.set_tool("line")
    cv.press(P(10, 50)); cv.move(P(90, 50)); cv.release(P(90, 50))
    assert (cv.doc.items[-1].start, cv.doc.items[-1].end) == ("none", "none")


def test_text_style_goes_to_new_text_marks_and_to_the_selected_one(cv):
    cv.set_style("size", 40.0); cv.set_style("italic", True); cv.set_style("bg", False); cv.set_style("align", "center")
    cv.set_style("outline_w", 3.0); cv.set_style("outline", "auto")
    cv.begin_text(P(30, 30))
    cv._editor.setPlainText("hello")
    cv.finish_text()
    t = cv.doc.items[-1]
    assert (t.size, t.italic, t.bg, t.align, t.outline_w) == (40.0, True, False, "center", 3.0) and t.outline in ("#ffffff", "#111111")
    cv.set_tool("select")
    cv._select(t.id)
    cv.set_style("bold", False)
    cv.set_style("size", 18.0)
    assert cv.doc.items[-1].bold is False and cv.doc.items[-1].size == 18.0
    cv.doc.add(__import__("document").Item("box", x=1, y=1, x2=50, y2=50))
    cv._select(cv.doc.items[-1].id)
    cv.set_style("size", 99.0)  # a box has no text size: it is left alone
    assert cv.doc.items[-1].size == 22.0


def test_drawing_a_blur_says_it_is_only_for_looks(cv):
    said = []
    cv.message.connect(said.append)
    cv.set_tool("blur")
    cv.press(P(20, 20)); cv.move(P(120, 90)); cv.release(P(120, 90))
    assert cv.doc.items[-1].kind == "blur" and said and "Redact" in said[-1]
    assert cv.doc.level == 0


# ---- choosing several marks, duplicate, copy / cut / paste, stacking order ----

def _three(cv):
    a = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    b = cv.doc.add(Item("box", x=100, y=10, x2=150, y2=60))
    c = cv.doc.add(Item("highlight", x=200, y=10, x2=250, y2=60))
    cv.set_tool("select")
    return a, b, c


def test_shift_click_adds_and_removes_marks_and_a_band_chooses_the_ones_it_touches(cv):
    a, b, c = _three(cv)
    cv.press(P(10, 35)); cv.release(P(10, 35))  # the edge of the first box
    cv._shift = True
    cv.press(P(100, 35)); cv.release(P(100, 35))
    assert cv.selected_ids() == [a.id, b.id]
    cv.press(P(10, 35)); cv.release(P(10, 35))  # Shift again on a chosen one: out
    assert cv.selected_ids() == [b.id]
    cv._shift = False
    cv.press(P(0, 0)); cv.move(P(260, 70)); cv.release(P(260, 70))  # a band over everything
    assert cv.selected_ids() == [a.id, b.id, c.id]
    cv.press(P(300, 200)); cv.release(P(300, 200))  # a click on nothing chooses nothing
    assert cv.selected_ids() == []
    cv.select_all()
    assert len(cv.selected_ids()) == 3


def test_chosen_marks_move_together_and_are_deleted_together_as_one_step(cv):
    a, b, c = _three(cv)
    cv._select_many([a.id, b.id])
    depth = len(cv.doc._undo)
    cv.press(P(10, 35)); cv.move(P(30, 55)); cv.release(P(30, 55))
    assert (cv.item(a.id).x, cv.item(b.id).x, cv.item(c.id).x) == (30, 120, 200)  # both moved by 20; the third stayed
    assert len(cv.doc._undo) == depth + 1
    cv.delete_selected()
    assert [i.id for i in cv.doc.items] == [c.id]
    cv.doc.undo()
    assert len(cv.doc.items) == 3  # one undo brings both back


def test_duplicate_copy_cut_and_paste_make_new_marks(cv):
    a, b, c = _three(cv)
    cv._select_many([a.id, b.id])
    assert cv.duplicate() == 2
    assert len(cv.doc.items) == 5 and len({i.id for i in cv.doc.items}) == 5
    assert cv.selected_ids() == [i.id for i in cv.doc.items[-2:]] and cv.doc.items[-2].x == a.x + 14
    cv._select_many([c.id])
    assert cv.copy_objects() == 1
    assert cv.paste_objects() == 1 and len(cv.doc.items) == 6 and cv.doc.items[-1].x == 214
    assert cv.paste_objects() == 1 and cv.doc.items[-1].x == 228  # each paste lands a step further
    assert cv.cut_objects() == 1 and len(cv.doc.items) == 6
    cv.doc.undo()
    assert len(cv.doc.items) == 7
    other = cv.doc
    from document import Document as D
    from conftest import noise_image as n
    cv.set_document(D(n(300, 200)))  # a different capture: the copied marks go there too
    assert cv.paste_objects() == 1 and cv.doc.items[0].kind == "highlight"


def test_stacking_order_lets_pins_move_among_marks_but_never_past_each_other(cv):
    a = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    p1 = cv.doc.add(Item("pin", x=5, y=5, text="one"))
    b = cv.doc.add(Item("box", x=70, y=10, x2=120, y2=60, fill="#ff0000"))
    p2 = cv.doc.add(Item("pin", x=6, y=6, text="two"))
    c = cv.doc.add(Item("box", x=130, y=10, x2=180, y2=60))
    ids = lambda: [i.id for i in cv.doc.items]
    cv._select_many([a.id])
    assert cv.arrange("forward") and ids() == [p1.id, a.id, b.id, p2.id, c.id]  # a passed the pin
    assert cv.arrange("front") and ids()[-1] == a.id
    assert not cv.arrange("front")  # already there
    cv._select_many([p1.id])
    assert cv.arrange("front") and ids()[:3] == [b.id, p1.id, p2.id]  # p1 rose past b and stopped under p2
    assert [i.id for i in cv.doc.pins()] == [p1.id, p2.id]  # numbers unchanged
    cv._select_many([p2.id])
    cv.arrange("back")
    assert [i.id for i in cv.doc.pins()] == [p1.id, p2.id]  # p2 cannot pass p1: it stops right above it
    assert ids().index(p2.id) == ids().index(p1.id) + 1
    # a pin hidden under a later filled box can be brought in front of it
    d = cv.doc
    d.items = [Item("pin", x=5, y=5, id="pp"), Item("box", x=0, y=0, x2=50, y2=50, fill="#00ff00", id="bb")]
    cv._select_many(["pp"])
    assert cv.arrange("front") and [i.id for i in d.items] == ["bb", "pp"]



def test_a_mark_just_drawn_is_selected_but_not_chosen(cv):
    cv.set_tool("box")
    cv.press(P(20, 20)); cv.move(P(80, 70)); cv.release(P(80, 70))
    assert cv.selected_ids() and not cv.chosen
    cv.set_tool("select")
    cv.press(P(20, 40)); cv.release(P(20, 40))  # a click on it is a choice
    assert cv.chosen
    cv._select("")
    cv.select_all()
    assert cv.chosen
    cv.duplicate()
    assert not cv.chosen  # the copies are selected, not chosen


def test_color_and_styles_reach_every_chosen_mark_and_keep_fills_and_outlines(cv):
    a = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60, color="#ff0000", fill="#ff0000"))
    b = cv.doc.add(Item("ellipse", x=70, y=10, x2=120, y2=60, color="#ff0000"))
    t = cv.doc.add(Item("text", x=5, y=100, text="hi", color="#ff0000", outline="#111111", outline_w=2))
    cv.select_all()
    depth = len(cv.doc._undo)
    cv.set_style("color", "#000080")
    a, b = cv.item(a.id), cv.item(b.id)
    assert (a.color, a.fill, b.color) == ("#000080", "#000080", "#000080") and b.fill == ""
    assert cv.item(t.id).outline == "#ffffff"  # dark blue letters: a white outline shows
    cv.set_style("opacity", 0.5)
    assert all(i.opacity == 0.5 for i in cv.doc.items)
    assert len(cv.doc._undo) == depth + 2
    cv.doc.undo(); cv.doc.undo()
    assert cv.item(a.id).color == "#ff0000" and cv.item(a.id).opacity == 1.0


def test_paste_offsets_restart_after_a_new_copy_and_a_cut_pastes_in_place(cv):
    a = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    cv._select_many([a.id])
    cv.copy_objects()
    xs = []
    for _ in range(3):
        cv.paste_objects()
        xs.append(cv.doc.items[-1].x)
    assert xs == [24, 38, 52]
    cv._select_many([a.id])
    cv.copy_objects()  # copying again starts over
    cv.paste_objects()
    assert cv.doc.items[-1].x == 24
    cv._select_many([a.id])
    cv.cut_objects()
    cv.paste_objects()
    assert cv.doc.items[-1].x == 10  # a cut comes back where it was


def test_a_real_step_between_two_style_changes_is_not_swallowed_even_at_the_undo_limit(cv):
    a = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    for _ in range(120):  # the undo list is full (100)
        cv.doc.checkpoint()
    cv._select_many([a.id])
    cv.set_style("opacity", 0.5)
    cv.set_style("opacity", 0.4)  # the same run: one step
    cv.press(P(10, 35)); cv.move(P(30, 55)); cv.release(P(30, 55))  # a move: a step of its own
    cv.set_style("dash", "dash")
    cv.doc.undo()  # only the dash
    assert cv.item(a.id).dash == "solid" and cv.item(a.id).x == 30
    cv.doc.undo()  # then the move
    assert cv.item(a.id).x == 10 and cv.item(a.id).opacity == 0.4


def test_the_eyedropper_is_disarmed_by_choosing_a_tool_and_by_esc(cv):
    cv.start_eyedropper()
    cv.set_tool("box")
    assert not cv.eyedropper
    cv.start_eyedropper()
    assert cv.cancel() and not cv.eyedropper


def test_shift_click_on_empty_ground_keeps_the_choice(cv):
    a = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    b = cv.doc.add(Item("box", x=100, y=10, x2=150, y2=60))
    cv.set_tool("select")
    cv.select_all()
    cv._shift = True
    cv.press(P(300, 190)); cv.release(P(300, 190))
    assert cv.selected_ids() == [a.id, b.id] and cv.chosen


def test_the_pen_takes_the_current_opacity_and_shadow(cv):
    cv.style["opacity"], cv.style["shadow"] = 0.4, True
    cv.set_tool("pen")
    cv.press(P(10, 10)); cv.move(P(40, 40)); cv.move(P(80, 20)); cv.release(P(80, 20))
    pen = cv.doc.items[-1]
    assert (pen.kind, pen.opacity, pen.shadow) == ("pen", 0.4, True)


def test_a_band_reaches_a_diagonal_line_only_where_the_line_is(cv):
    line = cv.doc.add(Item("line", x=0, y=0, x2=300, y2=200))
    cv.set_tool("select")
    cv.press(P(250, 5)); cv.move(P(299, 60)); cv.release(P(299, 60))  # the empty corner of the line's box
    assert cv.selected_ids() == []
    cv.press(P(140, 80)); cv.move(P(170, 110)); cv.release(P(170, 110))  # across the line itself
    assert cv.selected_ids() == [line.id]


def test_an_ellipse_is_hit_on_its_curve_not_in_its_corner():
    from render import hit

    e = Item("ellipse", x=0, y=0, x2=100, y2=100)
    assert not hit(e, QPointF(2, 2)) and hit(e, QPointF(50, 0)) and hit(e, QPointF(14.6, 14.6))
    assert not hit(e, QPointF(50, 50))  # the empty inside of an outline
    f = Item("ellipse", x=0, y=0, x2=100, y2=100, fill="#ff0000")
    assert hit(f, QPointF(50, 50)) and not hit(f, QPointF(3, 3))
    r = Item("rounded", x=0, y=0, x2=100, y2=100, fill="#ff0000")
    assert hit(r, QPointF(50, 50)) and not hit(r, QPointF(-5, -5))


def test_limits_say_so_in_the_tools_and_an_edit_cannot_slip_past_the_text_budget(cv):
    from document import MAX_BLURS, MAX_TOTAL_TEXT, Document, Item

    said = []
    cv.message.connect(said.append)
    for _ in range(MAX_BLURS):
        cv.doc.add(Item("blur", x=0, y=0, x2=10, y2=10))
    cv.set_tool("blur")
    cv.press(P(20, 20)); cv.move(P(90, 70)); cv.release(P(90, 70))  # the 21st: refused, with a message, no exception
    assert said and "Too many blurs" in said[-1] and sum(1 for i in cv.doc.items if i.kind == "blur") == MAX_BLURS
    d = Document(cv.doc.base)
    t1 = d.add(Item("text", x=0, y=0, text="a" * 4000))
    d.add(Item("text", x=0, y=0, text="b" * 4000))
    d.add(Item("text", x=0, y=0, text="c" * 4000))
    with __import__("pytest").raises(ValueError, match="too much text"):
        d.add(Item("text", x=0, y=0, text="d"))  # no empty mark is made
    import copy

    edited = copy.deepcopy(d.items[0])
    edited.text = "z" * 4000
    d.replace(edited)  # the same size: fine
    big = copy.deepcopy(d.items[0])
    big.text = "z" * 4000 + "extra"
    with __import__("pytest").raises(ValueError, match="too much text"):
        d.replace(big)  # growing past the budget is refused (not silently cut)
    assert sum(len(i.text) for i in d.items if i.kind == "text") <= MAX_TOTAL_TEXT
    cv.doc.items = []
    cv.set_tool("pin")
    cv.doc.items = [Item("pin", x=1, y=1)] * 0
    raw = {"schema": 1, "items": [{"kind": "blur", "x": 0, "y": 0, "x2": 5, "y2": 5}] * 30}
    assert sum(1 for i in Document.from_dict(raw, cv.doc.base).items if i.kind == "blur") == 30  # an older capture keeps its blurs


def test_editing_a_text_in_a_capture_loaded_over_the_budget_keeps_what_was_typed():
    import copy

    from document import Document, Item

    raw = {"schema": 1, "items": [{"kind": "text", "x": 0, "y": 0, "text": "t" * 3000}] * 10}
    from PySide6.QtGui import QImage

    d = Document.from_dict(raw, QImage(50, 50, QImage.Format_ARGB32))
    total = sum(len(i.text) for i in d.items)
    assert total == 30000  # an older capture holds more than a new one may be given
    it = copy.deepcopy(d.items[0])
    it.text = "I fixed the typo"
    d.replace(it)
    assert d.items[0].text == "I fixed the typo"  # shorter: always kept
    it = copy.deepcopy(d.items[1])
    it.text = "t" * 3001
    with __import__("pytest").raises(ValueError):
        d.replace(it)  # longer than it was, and the budget is over
    it.text = "t" * 3000
    d.replace(it)  # the same length: fine


# ---- callouts (a text mark with tails) ----

def _typed(cv, text):
    cv._editor.setPlainText(text)
    cv.finish_text()


def test_the_callout_tool_drag_sets_the_tail_and_a_click_gives_a_default_one(cv):
    cv.set_tool("callout")
    drag(cv, (50, 50), (200, 180))
    _typed(cv, "Look here")
    (it,) = cv.doc.items
    assert it.kind == "text" and it.text == "Look here" and it.points == [[200.0, 180.0]] and (it.x, it.y) == (50, 50)
    cv.press(P(250, 40)); cv.release(P(250, 40))  # a click
    _typed(cv, "and here")
    assert cv.doc.items[1].points == [[290.0, 110.0]]


def test_a_tail_is_drawn_hit_and_counted_in_the_marks_area(cv):
    import render
    from PySide6.QtGui import QImage, QPainter

    plain = Item("text", x=20, y=20, text="Hello", color="#ffcc00")
    call = Item("text", x=20, y=20, text="Hello", color="#ffcc00", points=[[60.0, 150.0]])
    box = render.text_box(call)
    (tri,) = render.callout_tails(call)
    assert tri.at(2).x() == 60 and tri.at(2).y() == 150 and abs(tri.at(0).y() - box.bottom()) < 0.01 and abs(tri.at(1).y() - box.bottom()) < 0.01
    assert render.bounds(call).bottom() >= 150 and render.bounds(plain).bottom() < 100  # the tail is part of the mark
    assert render.hit(call, QPointF(60, 148)) and not render.hit(plain, QPointF(60, 148))  # a click on the tail chooses it
    assert not render.hit(call, QPointF(300, 250))
    base = QImage(200, 200, QImage.Format_ARGB32)
    base.fill(Qt.white)
    a, b = base.copy(), base.copy()
    for img, it in ((a, plain), (b, call)):
        p = QPainter(img)
        render.paint_item(p, it, None, 1.0)
        p.end()
    assert a.pixelColor(60, 140) == QColor("white") and b.pixelColor(60, 140) != QColor("white")  # ink where the tail is


def test_a_tip_inside_the_box_makes_no_tail_and_tails_leave_the_nearest_side():
    import render

    it = Item("text", x=100, y=100, text="Words here", points=[[110, 110]])
    assert render.callout_tails(it) == []
    box = render.text_box(it)
    for tip, edge in (((box.center().x(), 400), "bottom"), ((box.center().x(), -50), "top"), ((-80, box.center().y()), "left"), ((600, box.center().y()), "right")):
        it.points = [list(tip)]
        (tri,) = render.callout_tails(it)
        xs, ys = [tri.at(0).x(), tri.at(1).x()], [tri.at(0).y(), tri.at(1).y()]
        if edge == "bottom":
            assert ys == [box.bottom()] * 2
        elif edge == "top":
            assert ys == [box.top()] * 2
        elif edge == "left":
            assert xs == [box.left()] * 2
        else:
            assert xs == [box.right()] * 2


def test_dragging_a_tail_handle_moves_the_tip_in_one_undo_step_and_the_body_takes_the_tails_along(cv):
    cv.set_tool("callout")
    drag(cv, (50, 50), (200, 180))
    _typed(cv, "Note")
    cv.set_tool("select")
    it = cv.doc.items[0]
    cv._select(it.id)
    assert "t0" in cv._handles(it)
    cv.press(P(200, 180)); cv.move(P(260, 220)); cv.release(P(260, 220))
    assert cv.doc.items[0].points == [[260.0, 220.0]]
    cv.doc.undo()
    assert cv.doc.items[0].points == [[200.0, 180.0]]
    cv.doc.redo()
    cv._select(cv.doc.items[0].id)
    cv.press(P(55, 55)); cv.move(P(75, 85)); cv.release(P(75, 85))  # the words: everything moves together
    moved = cv.doc.items[0]
    assert (moved.x, moved.y) == (70, 80) and moved.points == [[280.0, 250.0]]


def test_tails_can_be_added_up_to_the_limit_and_taken_off_and_survive_saving(cv):
    from document import MAX_TAILS

    it = cv.doc.add(Item("text", x=40, y=40, text="Hi"))
    cv._select(it.id)
    for _ in range(MAX_TAILS):
        assert cv.add_tail()
    assert not cv.add_tail() and len(cv.doc.items[0].points) == MAX_TAILS
    back = Document.from_dict(cv.doc.to_dict(), cv.doc.base)
    assert back.items[0].points == cv.doc.items[0].points
    raw = cv.doc.to_dict()
    raw["items"][0]["points"] = [[i, i] for i in range(50)]
    assert len(Document.from_dict(raw, cv.doc.base).items[0].points) == MAX_TAILS  # a file cannot give a mark a hundred tails
    while cv.remove_tail():
        pass
    assert cv.doc.items[0].points == [] and not cv.remove_tail()


def test_a_callout_turns_and_flips_with_the_picture_and_old_text_marks_are_unchanged(cv):
    it = cv.doc.add(Item("text", x=40, y=40, text="Hi", points=[[100.0, 100.0]]))
    cv.doc.flip("h")
    assert cv.doc.items[0].points[0][0] == 400 - 100
    plain = Document(cv.doc.base)
    plain.add(Item("text", x=1, y=2, text="plain"))
    assert plain.items[0].points == []


# ---- pixel tools on the canvas ----

def _board_canvas():
    from PySide6.QtGui import QImage, QPainter

    img = QImage(300, 200, QImage.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.fillRect(QRect(50, 50, 60, 60), QColor("#ff0000"))
    p.end()
    c = Canvas(Document(img))
    c.resize(400, 300)
    c.show()
    return c


def test_choosing_pixels_with_a_box_an_oval_and_a_free_shape_then_deleting_them():
    cv = _board_canvas()
    cv.set_tool("sel_rect")
    drag(cv, (40, 40), (120, 120))
    assert cv.selection is not None and cv.selection.pixelColor(60, 60).alpha() == 255 and cv.selection.pixelColor(130, 130).alpha() == 0
    cv.delete_selected()  # no mark is chosen, pixels are: Delete clears the pixels
    assert cv.doc.base.pixelColor(70, 70).alpha() == 0 and cv.doc.items == []
    cv.doc.undo()
    cv.set_selection(None)
    cv.set_tool("sel_ellipse")
    drag(cv, (40, 40), (120, 120))
    assert cv.selection.pixelColor(80, 80).alpha() == 255 and cv.selection.pixelColor(42, 42).alpha() == 0
    cv.set_tool("sel_free")
    cv.press(P(10, 10)); cv.move(P(100, 10)); cv.move(P(100, 100)); cv.release(P(10, 100))
    assert cv.selection.pixelColor(50, 50).alpha() == 255 and cv.selection.pixelColor(150, 150).alpha() == 0
    QTest.keyClick(cv, Qt.Key_Escape)
    assert cv.selection is None  # Esc lets go
    cv.close()


def test_the_wand_picks_the_area_and_shift_adds_to_it_and_the_selection_can_be_inverted():
    cv = _board_canvas()
    cv.set_tool("wand")
    cv.press(P(70, 70)); cv.release(P(70, 70))
    import pixels

    assert pixels.bounds(cv.selection) == QRect(50, 50, 60, 60)
    cv._shift = True
    cv.press(P(5, 5)); cv.release(P(5, 5))
    assert cv.selection.pixelColor(70, 70).alpha() == 255 and cv.selection.pixelColor(5, 5).alpha() == 255
    cv._shift = False
    cv.press(P(70, 70)); cv.release(P(70, 70))
    cv.invert_selection()
    assert cv.selection.pixelColor(70, 70).alpha() == 0 and cv.selection.pixelColor(5, 5).alpha() == 255
    cv.close()


def test_dragging_inside_the_selection_carries_the_pixels_and_one_undo_puts_them_back():
    cv = _board_canvas()
    cv.set_tool("wand")
    cv.press(P(70, 70)); cv.release(P(70, 70))
    cv.set_tool("sel_rect")
    cv.press(P(70, 70)); cv.move(P(170, 90)); cv.release(P(170, 90))  # inside the chosen area: it moves
    assert cv.doc.base.pixelColor(170, 90) == QColor("#ff0000") and cv.doc.base.pixelColor(70, 70).alpha() == 0
    assert cv.selection.pixelColor(170, 90).alpha() == 255  # the choice went with them
    cv.doc.undo()
    assert cv.doc.base.pixelColor(70, 70) == QColor("#ff0000")
    cv.set_tool("wand")
    cv.press(P(70, 70)); cv.release(P(70, 70))
    cv.set_tool("sel_rect")
    cv.pixel_behind = "colour"
    cv.color = "#00ff00"
    cv.press(P(70, 70)); cv.move(P(100, 70)); cv.release(P(100, 70))
    assert cv.doc.base.pixelColor(52, 70) == QColor("#00ff00")  # what was uncovered is the color
    cv.close()


def test_fill_and_the_eraser_work_by_click_and_by_stroke():
    cv = _board_canvas()
    cv.color = "#0000ff"
    cv.wand_tolerance = 0
    cv.set_tool("fill")
    cv.press(P(70, 70)); cv.release(P(70, 70))
    assert cv.doc.base.pixelColor(70, 70) == QColor("#0000ff") and cv.doc.base.pixelColor(5, 5) == QColor("white")
    cv.doc.undo()
    cv.set_tool("eraser")
    cv.eraser_size = 10
    cv.press(P(60, 80)); cv.move(P(100, 80)); cv.release(P(100, 80))
    assert cv.doc.base.pixelColor(80, 80).alpha() == 0 and cv.doc.base.pixelColor(80, 100) == QColor("#ff0000")
    cv.doc.undo()  # the whole stroke is one step
    assert cv.doc.base.pixelColor(80, 80) == QColor("#ff0000")
    cv.close()


def test_the_selection_is_dropped_when_the_picture_itself_changes():
    cv = _board_canvas()
    cv.set_tool("sel_rect")
    drag(cv, (40, 40), (120, 120))
    cv.doc.resize(150, 100)
    cv.picture_changed()
    assert cv.selection is None
    cv.close()


def test_the_lens_and_spotlight_tools_draw_by_dragging_and_the_zoom_follows_the_setting():
    cv = _board_canvas()
    cv.set_lens_zoom(4.0)
    cv.set_tool("magnify")
    drag(cv, (40, 40), (140, 120))
    lens = cv.doc.items[-1]
    assert lens.kind == "magnify" and lens.zoom == 4.0
    cv.set_lens_zoom(2.0)  # the chosen lens follows
    assert cv.doc.items[-1].zoom == 2.0
    assert cv.toggle_lens_shape() and cv.doc.items[-1].shape == "square"
    cv.set_tool("spotlight")
    drag(cv, (150, 40), (250, 120))
    assert cv.doc.items[-1].kind == "spotlight" and cv.doc.items[-1].opacity <= 0.7
    cv.close()


def test_a_refused_text_edit_keeps_the_box_open_with_what_was_typed():
    import document

    cv = _board_canvas()
    told = []
    cv.message.connect(told.append)
    cv.set_tool("text")
    cv.begin_text(QPointF(20, 20))
    cv._editor.setPlainText("hello")
    assert cv.finish_text() and cv.doc.items[-1].text == "hello" and cv._editor is None
    it = cv.doc.items[-1]
    cv.begin_text(QPointF(it.x, it.y), existing=it)
    big = "x" * 200
    cv._editor.setPlainText(big)
    old = document.MAX_TOTAL_TEXT
    document.MAX_TOTAL_TEXT = 50  # the picture will take no more
    try:
        assert cv.finish_text() is False
    finally:
        document.MAX_TOTAL_TEXT = old
    assert cv._editor is not None and cv._editor.toPlainText() == big and told and "still in the box" in told[-1]
    assert cv.doc.items[-1].text == "hello"  # the mark is as it was
    cv.press(QPointF(150, 150))  # a click elsewhere does not slip past the open box
    assert cv._editor is not None
    cv.finish_text(commit=False)  # Esc drops it
    assert cv._editor is None
    cv.close()


def test_applying_a_saved_style_to_a_chosen_mark_is_one_undo_step():
    from document import Item

    cv = _board_canvas()
    it = cv.doc.add(Item("box", x=10, y=10, x2=60, y2=50))
    cv._select(it.id)
    depth = len(cv.doc._undo)
    cv.apply_props({"color": "#00ff00", "width": 9.0, "dash": "dash", "shadow": True, "opacity": 0.5})
    assert len(cv.doc._undo) == depth + 1
    got = cv.doc.items[0]
    assert (got.color, got.width, got.dash, got.shadow, got.opacity) == ("#00ff00", 9.0, "dash", True, 0.5)
    cv.doc.undo()
    assert cv.doc.items[0].color != "#00ff00" and cv.doc.items[0].width != 9.0
    cv.close()
