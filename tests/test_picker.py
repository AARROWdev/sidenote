from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QImage

from capture import Window
from picker import Picker, PickerModel, rect_between

SIZE = QSize(800, 600)


def test_a_drag_in_any_direction_chooses_the_same_area_including_both_end_pixels():
    m = PickerModel(SIZE)
    m.press(QPoint(100, 100)); m.release(QPoint(150, 130))
    first = m.result
    m2 = PickerModel(SIZE)
    m2.press(QPoint(150, 130)); m2.release(QPoint(100, 100))
    assert first == m2.result == QRect(100, 100, 51, 31)


def test_the_area_is_kept_inside_the_picture():
    assert rect_between(QPoint(-50, -50), QPoint(10, 10), QRect(0, 0, 800, 600)) == QRect(0, 0, 11, 11)
    assert rect_between(QPoint(790, 590), QPoint(900, 700), QRect(0, 0, 800, 600)) == QRect(790, 590, 10, 10)


def test_a_click_without_a_drag_chooses_nothing():
    m = PickerModel(SIZE)
    m.press(QPoint(100, 100)); m.release(QPoint(101, 101))
    assert m.result is None


def test_the_area_shows_while_dragging():
    m = PickerModel(SIZE)
    assert m.current() is None
    m.press(QPoint(10, 10)); m.hover(QPoint(60, 40))
    assert m.current() == QRect(10, 10, 51, 31)


def test_pointing_at_windows_picks_the_one_in_front():
    wins = [Window(1, "front", QRect(100, 100, 200, 200)), Window(2, "back", QRect(0, 0, 500, 500))]
    m = PickerModel(SIZE, "window", wins)
    m.hover(QPoint(150, 150))
    assert m.current() == QRect(100, 100, 200, 200)
    m.press(QPoint(150, 150)); m.release(QPoint(150, 150))
    assert m.result == QRect(100, 100, 200, 200)
    m2 = PickerModel(SIZE, "window", wins)
    m2.press(QPoint(700, 550)); m2.release(QPoint(700, 550))
    assert m2.result is None  # nothing under the pointer


def test_a_window_partly_off_the_picture_is_trimmed():
    m = PickerModel(SIZE, "window", [Window(1, "w", QRect(700, 500, 400, 400))])
    m.press(QPoint(750, 550)); m.release(QPoint(750, 550))
    assert m.result == QRect(700, 500, 100, 100)


def test_enter_takes_the_whole_screen_and_escape_cancels():
    m = PickerModel(SIZE)
    m.whole()
    assert m.result == QRect(0, 0, 800, 600)
    m2 = PickerModel(SIZE)
    m2.press(QPoint(5, 5)); m2.cancel()
    assert m2.canceled and m2.start is None and m2.result is None


def test_arrow_keys_nudge_the_pointer_but_not_off_the_picture():
    m = PickerModel(SIZE)
    m.hover(QPoint(0, 0)); m.nudge(-1, -1)
    assert m.now == QPoint(0, 0)
    m.hover(QPoint(799, 599)); m.nudge(1, 1)
    assert m.now == QPoint(799, 599)


def test_the_overlay_maps_its_own_pixels_to_the_picture_when_scaled():
    img = QImage(1600, 1200, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    pk = Picker(img, PickerModel(img.size()), [(QRect(0, 0, 800, 600), 2.0)])  # a 200% screen: the picture is twice the window
    from PySide6.QtCore import QPointF

    o = pk.overlays[0]
    assert o.to_img(QPointF(100, 50)) == QPoint(200, 100)
    assert o.to_view(QRect(200, 100, 400, 200)).toRect() == QRect(100, 50, 200, 100)
    got = []
    pk.picked.connect(got.append)
    pk.model.press(QPoint(200, 100)); pk.model.release(QPoint(399, 199))
    pk._finish()
    assert got == [QRect(200, 100, 200, 100)]


def test_the_overlay_paints_every_state_without_error():
    img = QImage(400, 300, QImage.Format_ARGB32)
    img.fill(0xFF303030)
    for mode in ("region", "window"):
        m = PickerModel(img.size(), mode, [Window(1, "w", QRect(20, 20, 100, 100))])
        pk = Picker(img, m, [(QRect(0, 0, 400, 300), 1.0)])
        pk.show()
        m.hover(QPoint(50, 50))
        if mode == "region":
            m.press(QPoint(10, 10))
        assert not pk.grab().isNull()
        pk.close()


TWO = [(QRect(0, 0, 1536, 864), 1.25), (QRect(1920, 0, 1280, 720), 1.5)]  # as Qt reports them: positions in desktop pixels, sizes scaled


def test_each_screen_has_its_own_overlay_with_its_own_scale_and_part_of_the_picture():
    img = QImage(3840, 1080, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    pk = Picker(img, PickerModel(img.size()), TWO)
    assert len(pk.overlays) == 2
    a, b = pk.overlays
    assert a.img_rect == QRect(0, 0, 1920, 1080) and b.img_rect == QRect(1920, 0, 1920, 1080)
    from PySide6.QtCore import QPointF

    assert a.to_img(QPointF(100, 100)) == QPoint(125, 125)  # 125%
    assert b.to_img(QPointF(100, 100)) == QPoint(1920 + 150, 150)  # 150%, starting where the second screen starts
    assert b.to_img(QPointF(-50, 5000)) == QPoint(1920, 1079)  # a drag that leaves the screen stays on it
    assert b.to_view(QRect(1920 + 150, 150, 150, 150)).toRect() == QRect(100, 100, 100, 100)


def test_a_picture_with_a_screen_to_the_left_of_the_main_one_places_its_overlay_correctly():
    img = QImage(3000, 1080, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    pk = Picker(img, PickerModel(img.size()), [(QRect(-1080, 0, 864, 1536), 1.25), (QRect(0, 0, 1920, 1080), 1.0)], QPoint(-1080, 0))
    left, main = pk.overlays
    assert left.img_rect == QRect(0, 0, 1080, 1920).intersected(QRect(0, 0, 3000, 1080))
    assert main.img_rect == QRect(1080, 0, 1920, 1080)


def test_enter_means_the_whole_desktop_only_when_choosing_an_area():
    img = QImage(400, 300, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    area = Picker(img, PickerModel(img.size(), "region"), [(QRect(0, 0, 400, 300), 1.0)])
    area.key(Qt.Key_Return)
    assert area.model.result == QRect(0, 0, 400, 300)
    win = Picker(img, PickerModel(img.size(), "window", [Window(1, "w", QRect(20, 20, 100, 100))]), [(QRect(0, 0, 400, 300), 1.0)])
    win.key(Qt.Key_Return)
    assert win.model.result is None and not win.model.canceled


def test_a_picker_closed_from_outside_counts_as_canceled_so_the_app_is_not_left_busy():
    img = QImage(400, 300, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    pk = Picker(img, PickerModel(img.size()), [(QRect(0, 0, 200, 300), 1.0), (QRect(200, 0, 200, 300), 1.0)])
    seen = []
    pk.canceled.connect(lambda: seen.append("canceled"))
    pk.picked.connect(lambda r: seen.append("picked"))
    pk.show()
    pk.overlays[1].close()  # Alt+F4 on one of the screens' overlays
    assert seen == ["canceled"]
    assert not any(o.isVisible() for o in pk.overlays)
    pk.close()
    assert seen == ["canceled"]  # told once only


def test_a_picture_that_no_screen_shows_cancels_at_once():
    """no overlay, nothing to click, and the program stayed busy."""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QImage
    from picker import Picker, PickerModel

    img = QImage(100, 100, QImage.Format_ARGB32)
    pk = Picker(img, PickerModel(img.size(), "region", []), [(QRect(5000, 5000, 100, 100), 1.0)], QPoint(0, 0))
    got = []
    pk.canceled.connect(lambda: got.append(1))
    pk.show_on_top()
    assert got == [1]


# ---- exact-size areas and the magnifier ----

def test_an_exact_size_area_is_taken_by_a_click_and_slid_back_inside_the_picture():
    m = PickerModel(SIZE, "region", fixed=(200, 100))
    m.hover(QPoint(50, 60))
    assert m.current() == QRect(50, 60, 200, 100)  # shown under the pointer before any click
    m.press(QPoint(50, 60)); m.release(QPoint(50, 60))
    assert m.result == QRect(50, 60, 200, 100)
    m2 = PickerModel(SIZE, "region", fixed=(200, 100))
    m2.press(QPoint(790, 590)); m2.release(QPoint(790, 590))
    assert m2.result == QRect(600, 500, 200, 100)  # it hung over the corner: moved back in
    m3 = PickerModel(QSize(100, 80), "region", fixed=(200, 100))
    m3.press(QPoint(10, 10)); m3.release(QPoint(10, 10))
    assert m3.result == QRect(0, 0, 100, 80)  # bigger than the screen: all of it
    assert PickerModel(SIZE, "window", fixed=(200, 100)).fixed is None  # only for areas
    assert PickerModel(SIZE, "region", fixed=(0, 5)).fixed is None


def test_the_magnifier_follows_the_pointer_and_stays_inside_the_picture():
    m = PickerModel(SIZE)
    m.hover(QPoint(400, 300))
    r = m.loupe()
    assert (r.width(), r.height()) == (15, 15) and r.contains(QPoint(400, 300))
    m.hover(QPoint(0, 0))
    assert m.loupe() == QRect(0, 0, 15, 15)
    m.hover(QPoint(799, 599))
    assert m.loupe() == QRect(785, 585, 15, 15)


def test_a_dragged_area_can_keep_a_shape_and_shift_makes_it_square():
    from picker import aspect_between

    b = QRect(0, 0, 800, 600)
    assert aspect_between(QPoint(100, 100), QPoint(299, 299), b, (16, 9)) == QRect(100, 100, 200, 112)
    assert aspect_between(QPoint(299, 299), QPoint(100, 100), b, (16, 9)) == QRect(100, 188, 200, 112)  # dragged up and left: anchored at the start
    m = PickerModel(SIZE, "region", aspect=(4, 3))
    m.press(QPoint(10, 10)); m.release(QPoint(210, 210))
    assert (m.result.width(), m.result.height()) == (201, 150)
    s = PickerModel(SIZE)
    s.square = True
    s.press(QPoint(10, 10)); s.hover(QPoint(110, 60))
    assert s.current() == QRect(10, 10, 51, 51)
    assert PickerModel(SIZE, "window", aspect=(4, 3)).aspect is None


# ---- adjust the area after drawing it (handles, a typed size, moving it), then take it ----

def _adjusting(size=SIZE, **kw):
    m = PickerModel(size, "region", adjust=True, **kw)
    m.press(QPoint(100, 100)); m.release(QPoint(299, 199))  # a 200 x 100 area at 100,100
    return m


def test_with_adjusting_on_a_dragged_area_stays_on_the_screen_until_it_is_taken():
    m = _adjusting()
    assert m.result is None and m.editing and m.area == QRect(100, 100, 200, 100)
    assert m.current() == QRect(100, 100, 200, 100)  # still shown, with its size
    m.confirm()
    assert m.result == QRect(100, 100, 200, 100) and not m.editing
    plain = PickerModel(SIZE, "region")  # the default: taken the moment the mouse is let go
    plain.press(QPoint(100, 100)); plain.release(QPoint(299, 199))
    assert plain.result == QRect(100, 100, 200, 100) and not plain.editing


def test_adjusting_is_only_for_a_dragged_area():
    assert PickerModel(SIZE, "window", adjust=True).adjust is False
    assert PickerModel(SIZE, "region", fixed=(200, 100), adjust=True).adjust is False  # an exact size is a click: nothing to adjust
    fixed = PickerModel(SIZE, "region", fixed=(200, 100), adjust=True)
    fixed.press(QPoint(50, 50)); fixed.release(QPoint(50, 50))
    assert fixed.result == QRect(50, 50, 200, 100)
    assert PickerModel(SIZE, "region", adjust=True).adjust is True


def test_every_handle_and_the_inside_are_found_and_a_small_area_keeps_an_inside():
    m = _adjusting()  # 100,100 to 300,200 (edges between pixels)
    for pt, want in ((QPoint(100, 100), "nw"), (QPoint(300, 100), "ne"), (QPoint(100, 200), "sw"), (QPoint(300, 200), "se"),
                     (QPoint(200, 100), "n"), (QPoint(200, 200), "s"), (QPoint(100, 150), "w"), (QPoint(300, 150), "e"),
                     (QPoint(200, 150), "move"), (QPoint(96, 96), "nw"), (QPoint(304, 150), "e")):
        assert m.hit(pt) == want, (pt, want)
    assert m.hit(QPoint(50, 50)) == "" and m.hit(QPoint(200, 220)) == ""  # outside, past the tolerance
    tiny = PickerModel(SIZE, "region", adjust=True)
    tiny.press(QPoint(10, 10)); tiny.release(QPoint(15, 15))  # 6 x 6: the tolerance shrinks so the middle still moves it
    assert tiny.hit(QPoint(13, 13)) == "move"
    assert PickerModel(SIZE, "region", adjust=True).hit(QPoint(5, 5)) == ""  # nothing chosen yet


def test_dragging_a_handle_changes_only_the_edges_it_holds():
    for which, to, want in (("e", QPoint(400, 150), QRect(100, 100, 300, 100)), ("w", QPoint(50, 150), QRect(50, 100, 250, 100)),
                            ("s", QPoint(200, 260), QRect(100, 100, 200, 160)), ("n", QPoint(200, 40), QRect(100, 40, 200, 160)),
                            ("se", QPoint(350, 250), QRect(100, 100, 250, 150)), ("nw", QPoint(60, 60), QRect(60, 60, 240, 140))):
        m = _adjusting()
        start = {"e": QPoint(300, 150), "w": QPoint(100, 150), "s": QPoint(200, 200), "n": QPoint(200, 100), "se": QPoint(300, 200), "nw": QPoint(100, 100)}[which]
        m.press(start); m.hover(to)
        assert m.current() == want, which  # it follows the pointer while it is held
        m.release(to)
        assert m.area == want and m.result is None and m.editing, which


def test_an_edge_never_passes_the_one_opposite_nor_leaves_the_picture():
    m = _adjusting()
    m.press(QPoint(300, 150)); m.release(QPoint(40, 150))  # the east edge dragged far past the west one
    assert m.area.width() == 3 and m.area.left() == 100
    m = _adjusting()
    m.press(QPoint(300, 200)); m.release(QPoint(5000, 5000))
    assert m.area == QRect(100, 100, 700, 500)  # to the picture's corner
    m = _adjusting()
    m.press(QPoint(100, 100)); m.release(QPoint(-500, -500))
    assert m.area == QRect(0, 0, 300, 200)


def test_dragging_the_inside_moves_the_area_whole_and_keeps_it_on_the_picture():
    m = _adjusting()
    m.press(QPoint(200, 150)); m.hover(QPoint(250, 120)); m.release(QPoint(250, 120))
    assert m.area == QRect(150, 70, 200, 100)
    m.press(QPoint(250, 120)); m.release(QPoint(9000, 9000))
    assert m.area == QRect(600, 500, 200, 100)  # stopped at the corner, the same size
    m.press(QPoint(700, 550)); m.release(QPoint(-9000, -9000))
    assert m.area == QRect(0, 0, 200, 100)


def test_a_typed_width_and_height_keep_the_top_left_and_stay_on_the_picture():
    m = _adjusting()
    m.set_size(500, 80)
    assert m.area == QRect(100, 100, 500, 80)
    m.set_size(5000, 5000)
    assert m.area == QRect(100, 100, 700, 500)  # to the picture's edge
    m.set_size(1, 1)
    assert m.area == QRect(100, 100, 3, 3)  # never smaller than a choosable area
    plain = PickerModel(SIZE, "region")
    plain.set_size(50, 50)  # nothing is being adjusted: nothing happens
    assert plain.area is None


def test_a_press_outside_starts_a_new_area_but_a_plain_click_outside_keeps_the_old_one():
    m = _adjusting()
    m.press(QPoint(500, 400)); m.release(QPoint(501, 401))  # a click, not a drag
    assert m.area == QRect(100, 100, 200, 100) and m.editing and m.result is None
    m.press(QPoint(500, 400)); m.hover(QPoint(600, 450))
    assert m.current() == QRect(500, 400, 101, 51)  # the new drag shows
    m.release(QPoint(600, 450))
    assert m.area == QRect(500, 400, 101, 51) and m.editing


def test_enter_takes_the_adjusted_area_the_arrows_move_it_and_escape_cancels():
    img = QImage(400, 300, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "region", adjust=True)
    pk = Picker(img, m, [(QRect(0, 0, 400, 300), 1.0)])
    got = []
    pk.picked.connect(got.append)
    m.press(QPoint(50, 50)); m.release(QPoint(149, 119))
    pk.key(Qt.Key_Right); pk.key(Qt.Key_Down)
    assert m.area == QRect(51, 51, 100, 70) and m.now == QPoint(149, 119)  # the area moved, not the pointer
    pk.key(Qt.Key_Left, Qt.ShiftModifier)
    assert m.area == QRect(41, 51, 100, 70)
    assert got == []
    pk.key(Qt.Key_Return)  # with an area on the screen, Enter takes it (it is not "the whole desktop" now)
    assert got == [QRect(41, 51, 100, 70)]
    canceled = Picker(img, PickerModel(img.size(), "region", adjust=True), [(QRect(0, 0, 400, 300), 1.0)])
    seen = []
    canceled.canceled.connect(lambda: seen.append(1))
    canceled.model.press(QPoint(5, 5)); canceled.model.release(QPoint(80, 80))
    canceled.key(Qt.Key_Escape)
    assert seen == [1]


def test_enter_with_nothing_chosen_is_still_the_whole_desktop_when_adjusting():
    img = QImage(400, 300, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    pk = Picker(img, PickerModel(img.size(), "region", adjust=True), [(QRect(0, 0, 400, 300), 1.0)])
    pk.key(Qt.Key_Return)
    assert pk.model.result == QRect(0, 0, 400, 300)


def _mouse(kind, x, y, button=Qt.LeftButton):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    return QMouseEvent(kind, QPointF(x, y), button, button if kind != QMouseEvent.Type.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)


def _adjusting_picker(w=900, h=300):  # (wide: the offscreen font is wide, and so is the bar)
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "region", adjust=True)
    pk = Picker(img, m, [(QRect(0, 0, w, h), 1.0)])
    pk.show()
    return pk, m, pk.overlays[0]


def test_the_overlay_shows_handles_and_a_bar_with_the_size_once_an_area_is_drawn():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    assert o.bar is not None and not o.bar.isVisible()  # nothing to adjust yet
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseMoveEvent(_mouse(QEvent.MouseMove, 149, 119))
    o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    assert m.editing and m.result is None
    assert o.bar.isVisible()
    assert (o.bar.width_box.value(), o.bar.height_box.value()) == (100, 70)
    bar = o.bar.geometry()
    assert bar.top() >= 120 and o.rect().contains(bar)  # under the area, on the screen
    img = o.grab().toImage()
    for corner in (QPoint(50, 50), QPoint(150, 50), QPoint(50, 120), QPoint(150, 120), QPoint(100, 50), QPoint(100, 120)):
        assert img.pixelColor(corner).name() == "#ffffff", corner  # a drawn handle at each corner and edge middle
    pk.close()
    plain = PickerModel(QSize(400, 300), "region")
    assert Picker(QImage(400, 300, QImage.Format_ARGB32), plain, [(QRect(0, 0, 400, 300), 1.0)]).overlays[0].bar is None


def test_the_bar_goes_above_or_inside_when_there_is_no_room_under_the_area():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 100, 240)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 200, 285))
    assert o.bar.isVisible() and o.bar.geometry().bottom() < 240  # above it
    pk.close()
    pk, m, o = _adjusting_picker()
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 2, 2)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 897, 297))
    assert o.bar.isVisible() and o.rect().contains(o.bar.geometry())  # the area is the whole screen: the bar sits inside it
    pk.close()


def test_a_handle_dragged_with_the_mouse_resizes_the_area_and_the_numbers_follow():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 150, 120))  # the south-east corner
    o.mouseMoveEvent(_mouse(QEvent.MouseMove, 200, 150))
    o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 200, 150))
    assert m.area == QRect(50, 50, 150, 100) and m.result is None and m.editing
    assert (o.bar.width_box.value(), o.bar.height_box.value()) == (150, 100)
    o.mouseMoveEvent(_mouse(QEvent.MouseMove, 125, 100))  # over the inside: the move cursor
    assert o.cursor().shape() == Qt.SizeAllCursor
    o.mouseMoveEvent(_mouse(QEvent.MouseMove, 200, 150))
    assert o.cursor().shape() == Qt.SizeFDiagCursor
    pk.close()


def test_typing_a_width_and_height_in_the_bar_changes_the_area_and_enter_takes_it():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    got = []
    pk.picked.connect(got.append)
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    o.bar.width_box.setValue(220)
    o.bar.height_box.setValue(90)
    assert m.area == QRect(50, 50, 220, 90)
    assert o.bar.width_box.maximum() == 850 and o.bar.height_box.maximum() == 250  # the picture's edge
    o.bar.width_box.setValue(850)
    assert m.area.width() == 850
    pk.key(Qt.Key_Return)
    assert got == [QRect(50, 50, 850, 90)]


def test_the_buttons_of_the_bar_take_or_cancel_the_area_and_a_double_click_inside_takes_it():
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QPushButton

    pk, m, o = _adjusting_picker()
    got, seen = [], []
    pk.picked.connect(got.append)
    pk.canceled.connect(lambda: seen.append(1))
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    buttons = {b.text(): b for b in o.bar.findChildren(QPushButton)}
    assert set(buttons) == {"Use this area", "Cancel"}
    buttons["Use this area"].click()
    assert got == [QRect(50, 50, 100, 70)] and not seen
    pk2, m2, o2 = _adjusting_picker()
    pk2.canceled.connect(lambda: seen.append(2))
    o2.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o2.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    {b.text(): b for b in o2.bar.findChildren(QPushButton)}["Cancel"].click()
    assert seen == [2]
    pk3, m3, o3 = _adjusting_picker()
    by_double_click = []
    pk3.picked.connect(by_double_click.append)
    o3.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o3.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    o3.mouseDoubleClickEvent(_mouse(QEvent.MouseButtonDblClick, 100, 85))
    assert by_double_click == [QRect(50, 50, 100, 70)]


def test_the_bar_is_readable_on_any_picture_it_has_its_own_colors():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    img = o.bar.grab().toImage()
    colors = {img.pixelColor(x, y).name() for x in range(0, img.width(), 3) for y in range(0, img.height(), 3)}
    assert "#0d132d" in colors and "#ffb089" in colors  # the bar's own ground and the main button, whatever is behind it
    pk.close()


def test_the_settings_choice_and_the_controller_switch_adjusting_for_areas_only(monkeypatch):
    import store
    from PySide6.QtWidgets import QMessageBox
    from test_app import make
    import app as appmod

    assert store.DEFAULT_SETTINGS["adjust_area"] is True  # the default: a dragged area is adjusted, then taken with Enter, unless switched off
    ctl = make()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk)
    assert dlg.adjust_box.isChecked() is True and dlg.result_settings()["adjust_area"] is True
    dlg.adjust_box.setChecked(False)
    assert dlg.result_settings()["adjust_area"] is False
    store.save_settings({**store.DEFAULT_SETTINGS, "adjust_area": False})
    assert store.load_settings()["adjust_area"] is False  # the choice is kept
    store.save_settings({**store.DEFAULT_SETTINGS, "adjust_area": "no"})
    assert store.load_settings()["adjust_area"] is True  # anything that is not a yes or no is the default
    from PySide6.QtTest import QTest

    for mode, want in (("region", True), ("text", True), ("window", False)):
        ctl = make()
        assert ctl.settings["adjust_area"] is True
        ctl.start(mode)
        QTest.qWait(400)
        pk = ctl.pickers[0]
        assert pk.model.adjust is want, mode
        pk.model.cancel()
        pk._finish()


def test_a_dragged_edge_stops_at_the_smallest_area_and_does_not_flip():
    for start, to in ((QPoint(100, 150), QPoint(900, 150)), (QPoint(200, 100), QPoint(200, 900)), (QPoint(300, 150), QPoint(0, 150)), (QPoint(200, 200), QPoint(200, 0))):
        m = _adjusting()
        m.press(start); m.release(to)
        assert min(m.area.width(), m.area.height()) >= 3 and m.area.width() > 0 and m.area.height() > 0
    m = _adjusting()
    m.press(QPoint(100, 150)); m.release(QPoint(900, 150))
    assert m.area == QRect(297, 100, 3, 100)  # the west edge stops three pixels before the east one


def test_the_bar_is_on_the_screen_that_holds_the_area_and_only_there():
    from PySide6.QtCore import QEvent

    img = QImage(1800, 300, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "region", adjust=True)
    pk = Picker(img, m, [(QRect(0, 0, 900, 300), 1.0), (QRect(900, 0, 900, 300), 1.0)])
    pk.show()
    first, second = pk.overlays
    m.press(QPoint(1000, 50)); m.release(QPoint(1099, 119))  # (the picker's own mouse events stay on one screen: the model is driven directly)
    pk.update()
    assert second.bar.isVisible() and not first.bar.isVisible()
    m.confirm()
    m.editing = True
    m.area = QRect(100, 50, 100, 70)
    pk.update()
    assert first.bar.isVisible() and not second.bar.isVisible()
    pk.close()


def test_the_magnifier_is_not_drawn_while_an_area_is_being_adjusted():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    m.hover(QPoint(300, 100))
    plain = o.grab().toImage()
    assert plain.pixelColor(322, 122).name() == "#ffffff"  # (the magnifier's frame, with nothing chosen yet)
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    m.hover(QPoint(300, 100))
    adjusting = o.grab().toImage()
    assert adjusting.pixelColor(322, 122).name() != "#ffffff"
    pk.close()


# ---- a number typed and not yet applied counts when the area is taken ----

def _typed_into(box, text):
    from PySide6.QtTest import QTest

    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, text)  # (a box takes its text on Enter or when it loses focus: neither has happened)


def _drawn(pk, o):
    from PySide6.QtCore import QEvent

    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))


def test_a_typed_height_is_applied_when_use_this_area_is_clicked_before_enter_was_pressed():
    from PySide6.QtWidgets import QPushButton

    pk, m, o = _adjusting_picker()
    got = []
    pk.picked.connect(got.append)
    _drawn(pk, o)
    _typed_into(o.bar.height_box, "200")
    assert m.area == QRect(50, 50, 100, 70)  # not applied yet: that is how the box works
    {b.text(): b for b in o.bar.findChildren(QPushButton)}["Use this area"].click()
    assert got == [QRect(50, 50, 100, 200)]


def test_a_typed_width_is_applied_by_a_double_click_inside_the_area():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    got = []
    pk.picked.connect(got.append)
    _drawn(pk, o)
    _typed_into(o.bar.width_box, "300")
    o.mouseDoubleClickEvent(_mouse(QEvent.MouseButtonDblClick, 100, 85))
    assert got == [QRect(50, 50, 300, 70)]


def test_enter_on_the_picture_applies_a_number_typed_and_not_yet_applied_and_both_numbers_count():
    pk, m, o = _adjusting_picker()
    got = []
    pk.picked.connect(got.append)
    _drawn(pk, o)
    _typed_into(o.bar.width_box, "120")
    o.bar.height_box.setFocus()  # (leaving the first box applies it; the second one is typed and left)
    _typed_into(o.bar.height_box, "90")
    pk.key(Qt.Key_Return)
    assert got == [QRect(50, 50, 120, 90)]


def test_the_tooltip_of_a_box_says_what_enter_does_in_it():
    pk, m, o = _adjusting_picker()
    tip = o.bar.width_box.toolTip()
    assert "apply" in tip and "again" in tip
    pk.close()


# ---- the bar is not rewritten on every mouse move ----

def test_a_number_being_typed_survives_moving_the_mouse_over_the_picture_and_the_bar():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    _typed_into(o.bar.width_box, "300")
    for x, y in ((200, 200), (60, 60), (500, 100)):
        o.mouseMoveEvent(_mouse(QEvent.MouseMove, x, y))
    assert o.bar.width_box.lineEdit().text() == "300"
    pk.key(Qt.Key_Return)  # (and Enter then takes it)
    assert m.result == QRect(50, 50, 300, 70)


def test_a_box_with_a_number_typed_is_not_rewritten_when_the_other_one_changes_the_area():
    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    _typed_into(o.bar.height_box, "90")
    o.bar.width_box.setValue(200)  # the other box applied: the area changes, the bar is refreshed
    assert o.bar.height_box.lineEdit().text() == "90" and m.area == QRect(50, 50, 200, 70)
    pk.key(Qt.Key_Return)
    assert m.result == QRect(50, 50, 200, 90)  # both numbers count (the earlier test's sequence)


def test_the_bar_is_only_refreshed_when_the_area_changes_not_on_every_mouse_move():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    seen = []
    real = o.bar.show_area
    o.bar.show_area = lambda *a: (seen.append(a), real(*a))
    for i in range(20):
        o.mouseMoveEvent(_mouse(QEvent.MouseMove, 300 + i, 100))
    assert seen == []  # twenty moves, no work on the bar
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 150, 120)); o.mouseMoveEvent(_mouse(QEvent.MouseMove, 180, 140))
    o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 180, 140))
    assert len(seen) >= 1 and o.bar.width_box.value() == 130  # a real change is shown
    pk.close()


# ---- a quick click and then a drag is a drag, with adjusting on or off ----

def test_a_quick_click_and_then_a_drag_chooses_the_dragged_area_through_qts_own_dispatch_adjusting_on_or_off():
    from PySide6.QtTest import QTest

    for adjust in (False, True):
        img = QImage(900, 300, QImage.Format_ARGB32)
        img.fill(0xFF202020)
        m = PickerModel(img.size(), "region", adjust=adjust)
        pk = Picker(img, m, [(QRect(0, 0, 900, 300), 1.0)])
        pk.show()
        o = pk.overlays[0]
        QTest.mouseClick(o, Qt.LeftButton, Qt.NoModifier, QPoint(100, 100))  # a click that chooses nothing
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication

        QApplication.sendEvent(o, QMouseEvent(QEvent.MouseButtonDblClick, QPointF(101, 101), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))  # what Qt makes of a second press inside the double-click time
        QTest.mouseMove(o, QPoint(250, 250))
        QTest.mouseRelease(o, Qt.LeftButton, Qt.NoModifier, QPoint(250, 250))
        assert (m.area if adjust else m.result) == QRect(101, 101, 150, 150), adjust
        pk.close()


def test_a_double_click_that_is_not_inside_the_area_is_a_press():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    o.mouseDoubleClickEvent(_mouse(QEvent.MouseButtonDblClick, 400, 200))  # outside the area: the start of a new one
    o.mouseMoveEvent(_mouse(QEvent.MouseMove, 500, 250))
    o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 500, 250))
    assert m.area == QRect(400, 200, 101, 51) and m.result is None
    pk.close()


# ---- focus, keys, and presses on the bar ----

def _active(pk):
    from PySide6.QtWidgets import QApplication

    for o in pk.overlays:
        o.activateWindow()
    QApplication.processEvents()


def _click(o, x, y):
    from PySide6.QtTest import QTest

    QTest.mouseClick(o, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))


def test_after_typing_in_a_box_a_click_on_the_picture_gives_enter_and_the_arrows_back_to_the_picker():
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QSpinBox

    pk, m, o = _adjusting_picker()
    got = []
    pk.picked.connect(got.append)
    _drawn(pk, o)
    _active(pk)
    _typed_into(o.bar.width_box, "120")
    _click(o, 400, 200)  # the picture (outside the area; it changes nothing)
    assert QApplication.focusWidget() is o and m.area.width() == 120  # the number was applied as the box lost the keys
    QTest.keyClick(o, Qt.Key_Down)
    assert m.area == QRect(50, 51, 120, 70)  # the area moves; the width is not shrunk
    QTest.keyClick(o, Qt.Key_Return)
    assert got == [QRect(50, 51, 120, 70)]  # and Enter takes it (it did not take it before: the box had the keys)
    assert not isinstance(QApplication.focusWidget(), QSpinBox)


def test_dragging_a_handle_also_takes_the_keys_back():
    from PySide6.QtWidgets import QApplication

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    _active(pk)
    o.bar.width_box.setFocus()
    from PySide6.QtCore import QEvent

    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 150, 120)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 160, 130))
    assert QApplication.focusWidget() is o
    pk.close()


def test_on_two_screens_coming_back_to_a_screen_does_not_give_its_width_box_the_keys():
    from PySide6.QtCore import QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QSpinBox

    img = QImage(1800, 300, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "region", adjust=True)
    pk = Picker(img, m, [(QRect(0, 0, 900, 300), 1.0), (QRect(900, 0, 900, 300), 1.0)])
    pk.show()
    first, second = pk.overlays
    second.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); second.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    area = QRect(m.area)
    first.activateWindow(); QApplication.processEvents()
    _click(first, 400, 200)  # screen 1: the area stays
    second.activateWindow(); QApplication.processEvents()
    _click(second, 600, 250)
    assert not isinstance(QApplication.focusWidget(), QSpinBox)
    QTest.keyClick(QApplication.focusWidget() or second, Qt.Key_Up)
    assert m.area.width() == area.width() and m.area.y() == area.y() - 1  # the area moved up: the width was not changed
    pk.close()


def test_a_press_on_the_bar_labels_or_padding_is_not_a_press_on_the_picture_under_it():
    from PySide6.QtCore import QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    pk, m, o = _adjusting_picker()
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 2, 2)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 897, 297))  # the whole screen: the bar is inside the area
    area = QRect(m.area)
    label = next(w for w in o.bar.findChildren(QLabel) if w.text() == "Width")
    QTest.mousePress(label, Qt.LeftButton, Qt.NoModifier, QPoint(3, 3))
    QTest.mouseMove(o, QPoint(10, 10))
    QTest.mouseRelease(label, Qt.LeftButton, Qt.NoModifier, QPoint(3, 3))
    assert m._held is None and m.area == area and m.result is None
    QTest.mouseDClick(o.bar, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))  # the bar's own padding
    assert m.result is None and m.area == area
    pk.close()


def test_enter_in_a_box_applies_its_number_and_gives_the_keys_to_the_picker_and_esc_in_it_cancels():
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    _active(pk)
    _typed_into(o.bar.width_box, "300")
    assert m.area.width() == 100
    QTest.keyClick(o.bar.width_box, Qt.Key_Return)
    assert m.area.width() == 300 and m.result is None  # applied, not taken (the tooltip says so)
    assert QApplication.focusWidget() is o  # the keys went back to the picker
    seen = []
    pk.canceled.connect(lambda: seen.append(1))
    o.bar.height_box.setFocus()
    QTest.keyClick(o.bar.height_box, Qt.Key_Escape)
    assert seen == [1] and m.canceled


def test_the_buttons_of_the_bar_never_take_the_keys_and_a_right_click_cancels_while_adjusting():
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QPushButton

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    assert all(b.focusPolicy() == Qt.NoFocus for b in o.bar.findChildren(QPushButton))
    assert o.bar.width_box.focusPolicy() == Qt.StrongFocus and o.focusPolicy() == Qt.StrongFocus
    seen = []
    pk.canceled.connect(lambda: seen.append(1))
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 400, 200, Qt.RightButton))
    assert seen == [1] and m.canceled


# ---- an area being adjusted stays on the screen it was drawn on ----

def _two_screens(heights=(300, 300)):
    from PySide6.QtCore import QEvent

    img = QImage(1800, max(heights), QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "region", adjust=True)
    pk = Picker(img, m, [(QRect(0, 0, 900, heights[0]), 1.0), (QRect(900, 0, 900, heights[1]), 1.0)])
    pk.show()
    return pk, m, pk.overlays


def test_the_arrow_keys_a_move_drag_and_a_typed_size_stop_at_the_edge_of_the_screen_the_area_was_drawn_on():
    from PySide6.QtCore import QEvent

    pk, m, (first, second) = _two_screens()
    first.mousePressEvent(_mouse(QEvent.MouseButtonPress, 800, 50)); first.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 849, 99))
    assert m.area == QRect(800, 50, 50, 50) and m.limit == QRect(0, 0, 900, 300)
    for _ in range(12):
        pk.key(Qt.Key_Right, Qt.ShiftModifier)
    assert m.area.right() == 899 and m.area.width() == 50  # it did not cross to the second screen
    first.mousePressEvent(_mouse(QEvent.MouseButtonPress, 880, 70)); first.mouseMoveEvent(_mouse(QEvent.MouseMove, 880, 70))
    first.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 5000 - 4000, 70))  # dragged far to the right
    assert m.area.right() <= 899
    m.set_size(900, 900)
    assert m.area.right() == 899 and m.area.bottom() == 299  # to the screen's corner, not past it
    pk.close()


def test_with_screens_of_different_heights_the_area_never_goes_into_the_gap_under_the_shorter_one():
    from PySide6.QtCore import QEvent

    pk, m, (first, second) = _two_screens((300, 600))
    first.mousePressEvent(_mouse(QEvent.MouseButtonPress, 100, 100)); first.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 199, 199))
    for _ in range(40):
        pk.key(Qt.Key_Down, Qt.ShiftModifier)
    assert m.area.bottom() == 299 and m.area.height() == 100  # the bottom of the shorter screen
    assert first.bar.isVisible() and first.rect().contains(first.bar.geometry())
    assert second.bar is not None and not second.bar.isVisible()
    pk.close()


def test_an_area_drawn_on_the_second_screen_stays_on_it_and_its_box_limits_are_that_screens():
    from PySide6.QtCore import QEvent

    pk, m, (first, second) = _two_screens()
    second.mousePressEvent(_mouse(QEvent.MouseButtonPress, 50, 50)); second.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 149, 119))
    assert m.limit == QRect(900, 0, 900, 300) and m.area == QRect(950, 50, 100, 70)
    for _ in range(12):
        pk.key(Qt.Key_Left, Qt.ShiftModifier)
    assert m.area.left() == 900  # not back onto the first screen
    assert second.bar.width_box.maximum() == 900 and second.bar.height_box.maximum() == 250
    pk.close()


def test_without_screens_given_an_area_may_use_the_whole_picture_as_before():
    m = PickerModel(SIZE, "region", adjust=True)
    m.press(QPoint(100, 100)); m.release(QPoint(299, 199))
    assert m.limit is None and m.room() == QRect(0, 0, 800, 600)
    m.move_by(9999, 9999)
    assert m.area == QRect(600, 500, 200, 100)


# ---- adjusting keeps the shape set in Settings (and Shift makes a square) ----

def _shaped_area(aspect=(16, 9)):
    m = PickerModel(SIZE, "region", aspect=aspect, adjust=True)
    m.press(QPoint(100, 100)); m.release(QPoint(260, 190))  # 161 x 90 (16:9, as a drag gives)
    assert (m.area.width(), m.area.height()) == (161, 90)
    return m


def _ratio_ok(r, aw=16, ah=9):
    return abs(r.width() * ah - r.height() * aw) <= max(aw, ah)


def test_a_corner_handle_keeps_the_shape_and_the_opposite_corner():
    for which, grab, to in (("se", QPoint(261, 190), QPoint(400, 300)), ("nw", QPoint(100, 100), QPoint(40, 60)),
                            ("ne", QPoint(261, 100), QPoint(380, 50)), ("sw", QPoint(100, 190), QPoint(60, 300))):
        m = _shaped_area()
        was = QRect(m.area)
        m.press(grab); m.release(to)
        assert _ratio_ok(m.area) and m.area != was, which
        anchor = {"se": was.topLeft(), "nw": was.bottomRight(), "ne": was.bottomLeft(), "sw": was.topRight()}[which]
        corner = {"se": m.area.topLeft(), "nw": m.area.bottomRight(), "ne": m.area.bottomLeft(), "sw": m.area.topRight()}[which]
        assert corner == anchor, which  # the opposite corner did not move


def test_an_edge_handle_keeps_the_shape_the_other_side_follows_centered_and_the_far_edge_stays():
    m = _shaped_area()
    was = QRect(m.area)
    m.press(QPoint(261, 145)); m.release(QPoint(461, 145))  # the east edge, 200 px to the right
    assert m.area.left() == was.left() and m.area.width() == was.width() + 200 and _ratio_ok(m.area)
    assert abs((m.area.top() + m.area.bottom()) - (was.top() + was.bottom())) <= 1  # centered on where it was
    m2 = _shaped_area()
    m2.press(QPoint(100, 145)); m2.release(QPoint(60, 145))  # the west edge
    assert m2.area.right() == was.right() and m2.area.width() == was.width() + 40 and _ratio_ok(m2.area)
    m3 = _shaped_area()
    m3.press(QPoint(180, 190)); m3.release(QPoint(180, 300))  # the south edge
    assert m3.area.top() == was.top() and _ratio_ok(m3.area) and m3.area.height() > was.height()
    m4 = _shaped_area()
    m4.press(QPoint(180, 100)); m4.release(QPoint(180, 60))  # the north edge
    assert m4.area.bottom() == was.bottom() and _ratio_ok(m4.area) and m4.area.height() == was.height() + 40


def test_a_shaped_area_never_leaves_the_screen_or_gets_smaller_than_a_choosable_area():
    m = _shaped_area()
    m.press(QPoint(261, 190)); m.release(QPoint(9000, 9000))
    assert m.room().contains(m.area) and _ratio_ok(m.area)
    m = _shaped_area()
    m.press(QPoint(261, 145)); m.release(QPoint(-500, 145))  # the east edge dragged far past the west one
    assert m.area.width() >= 3 and m.area.height() >= 3


def test_typing_a_width_or_a_height_keeps_the_shape_and_the_screen():
    m = _shaped_area()
    m.set_size(320, 90, "w")
    assert (m.area.width(), m.area.height()) == (320, 180)
    m.set_size(320, 45, "h")
    assert (m.area.width(), m.area.height()) == (80, 45)
    m.set_size(5000, 90, "w")
    assert m.room().contains(m.area) and _ratio_ok(m.area) and m.area.width() <= 700
    m.set_size(100, 5000, "h")
    assert m.room().contains(m.area) and _ratio_ok(m.area)
    free = PickerModel(SIZE, "region", adjust=True)
    free.press(QPoint(100, 100)); free.release(QPoint(299, 199))
    free.set_size(500, 80, "w")
    assert (free.area.width(), free.area.height()) == (500, 80)  # no shape set: both numbers are the person's


def test_shift_while_holding_a_handle_makes_a_square_and_without_a_shape_a_handle_is_free():
    m = PickerModel(SIZE, "region", adjust=True)
    m.press(QPoint(100, 100)); m.release(QPoint(299, 199))
    m.square = True
    m.press(QPoint(300, 200)); m.hover(QPoint(450, 260))
    assert m.current().width() == m.current().height()
    m.square = False
    m.release(QPoint(450, 260))
    m2 = PickerModel(SIZE, "region", adjust=True)
    m2.press(QPoint(100, 100)); m2.release(QPoint(299, 199))
    m2.press(QPoint(300, 150)); m2.release(QPoint(450, 150))
    assert m2.area == QRect(100, 100, 350, 100)  # nothing set: the handle moves one edge


def test_the_box_that_is_typed_in_rules_when_a_shape_is_set_and_the_other_box_follows():
    pk, m, o = _adjusting_picker()
    m.aspect = (16, 9)
    _drawn(pk, o)  # 100 x 70 (drawn free: the shape is set after, as the typed size is what is tested)
    o.bar.width_box.setValue(320)
    assert (m.area.width(), m.area.height()) == (320, 180)
    assert o.bar.height_box.value() == 180  # the other box shows what followed
    o.bar.height_box.setValue(90)
    assert (m.area.width(), m.area.height()) == (160, 90) and o.bar.width_box.value() == 160
    pk.close()


def test_a_corner_dragged_onto_or_past_the_opposite_one_leaves_the_smallest_area_of_the_shape_not_the_old_size():
    from picker import MIN_SIDE

    m = _shaped_area()
    far = QPoint(m.area.right(), m.area.bottom())  # the south-east corner stays where it is
    m.press(QPoint(100, 100)); m.release(QPoint(5000, 5000))  # the north-west corner dragged past it
    r = m.area
    assert QPoint(r.right(), r.bottom()) == far and r.height() == MIN_SIDE and _ratio_ok(r) and r.width() < 161
    m2 = _shaped_area()
    m2.press(QPoint(100, 100)); m2.move(QPoint(250, 185)) if hasattr(m2, "move") else m2.hover(QPoint(250, 185))
    mid = m2.current()
    assert mid.width() > MIN_SIDE and _ratio_ok(mid)  # (a corner 10 px from the anchor is a small area of the shape)
    m2.hover(QPoint(256, 188))  # 4 px from the anchor: the smallest area, not a jump back to 161 x 90
    near = m2.current()
    assert near.height() == MIN_SIDE and near.width() < 161 and QPoint(near.right(), near.bottom()) == far
    m2.hover(QPoint(5000, 5000))
    assert m2.current() == near  # past it: the same smallest area
    m2.release(QPoint(256, 188))
    assert m2.area == near


# ---- scale, tiny areas, the hint, and a new drag while adjusting ----

def test_the_handle_tolerance_is_in_screen_pixels_whatever_the_screens_scale():
    from PySide6.QtCore import QEvent

    img = QImage(1800, 900, QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "region", adjust=True)
    pk = Picker(img, m, [(QRect(0, 0, 1200, 600), 1.5)])  # a 150% screen: 1800 x 900 picture pixels
    pk.show()
    o = pk.overlays[0]
    assert o.tolerance() == 12  # 8 screen pixels are 12 picture pixels
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 100, 100)); o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 300, 200))
    assert m.area == QRect(150, 150, 301, 151)
    east = m.area.right() + 1
    assert m.hit(QPoint(east + 11, 200), o.tolerance()) == "e" and m.hit(QPoint(east + 11, 200), 8) == ""  # (11 picture pixels out: held at 150%, not at 100%)
    pk.close()


def test_a_point_just_outside_a_tiny_area_holds_nothing_and_the_middle_still_moves_it():
    m = PickerModel(SIZE, "region", adjust=True)
    m.press(QPoint(100, 100)); m.release(QPoint(105, 105))  # 6 x 6
    assert m.hit(QPoint(95, 103)) == "" and m.hit(QPoint(103, 111)) == ""  # 5 px outside, inside the bounding band, no edge held
    assert m.hit(QPoint(103, 103)) == "move"


def test_the_hint_tells_what_to_do_in_each_kind_of_pick():
    plain = PickerModel(SIZE, "region")
    assert "adjust" not in picker_hint(plain) and "Enter: the whole desktop" in picker_hint(plain)
    adj = PickerModel(SIZE, "region", adjust=True)
    assert "adjust it" in picker_hint(adj) and "Enter: the whole desktop" in picker_hint(adj)
    text = PickerModel(SIZE, "region", allow_whole=False, adjust=True)
    assert "read the words" in picker_hint(text) and "adjust it" in picker_hint(text) and "whole desktop" not in picker_hint(text)
    win = PickerModel(SIZE, "window", [WIN_])
    assert "Point at a window" in picker_hint(win) and "Ctrl" not in picker_hint(win)
    assert "Hold Ctrl" in picker_hint(PickerModel(SIZE, "window", [WIN_], inside=True))


WIN_ = Window(1, "w", QRect(10, 10, 100, 100))


def picker_hint(m):
    from picker import hint_text

    return hint_text(m)


def test_a_new_drag_while_adjusting_has_no_handles_and_no_bar_and_a_plain_click_outside_changes_nothing():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    assert o.bar.isVisible() and m.adjusting()
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 400, 200))
    assert m.editing and not m.new_drag() and m.current() == QRect(50, 50, 100, 70)  # a press only: the area is still the one shown
    assert o.bar.isVisible()  # (no flash of a one-pixel box, the bar and handles stay)
    o.mouseMoveEvent(_mouse(QEvent.MouseMove, 520, 260))
    assert m.new_drag() and m.current() == QRect(400, 200, 121, 61)
    assert not o.bar.isVisible()  # hidden while the new area is drawn
    img = o.grab().toImage()
    assert img.pixelColor(400, 200).name() != "#ffffff"  # no handle on the rubber band (its corner is the outline's blue)
    o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 520, 260))
    assert m.area == QRect(400, 200, 121, 61) and o.bar.isVisible() and o.bar.width_box.value() == 121
    pk.close()


def test_the_magnifier_and_the_cursor_follow_a_new_drag_while_adjusting():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    m.hover(QPoint(300, 100))
    assert o.grab().toImage().pixelColor(322, 122).name() != "#ffffff"  # no magnifier over a standing area
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 300, 40)); o.mouseMoveEvent(_mouse(QEvent.MouseMove, 330, 70))
    assert m.new_drag() and is_contrast_cross(o.cursor())
    assert o.grab().toImage().pixelColor(352, 92).name() == "#ffffff"  # the magnifier's frame is back during the new drag
    o.mouseMoveEvent(_mouse(QEvent.MouseMove, 150, 120))  # the new drag passes over a handle of the old area: still the plain cross
    assert m.hit(m.now, o.tolerance()) == "se" and is_contrast_cross(o.cursor())
    pk.close()


# ---- a number over the largest a box allows is the largest, not a sliver ----

def test_a_number_bigger_than_the_largest_is_taken_as_the_largest_on_every_way_of_taking_the_area():
    from PySide6.QtWidgets import QPushButton

    for way in ("enter on the picture", "button", "double click", "enter in the box"):
        from PySide6.QtCore import QEvent

        pk, m, o = _adjusting_picker()  # 900 x 300; the area at 50,50: the largest width is 850, the largest height 250
        got = []
        pk.picked.connect(got.append)
        _drawn(pk, o)
        _typed_into(o.bar.width_box, "99999")
        if way == "enter in the box":
            from PySide6.QtTest import QTest

            QTest.keyClick(o.bar.width_box, Qt.Key_Return)
            assert m.area.width() == 850, way
        _typed_into(o.bar.height_box, "1000")
        if way == "enter in the box":
            QTest.keyClick(o.bar.height_box, Qt.Key_Return)
            assert m.area == QRect(50, 50, 850, 250), way
            QTest.keyClick(o, Qt.Key_Return)
        elif way == "enter on the picture":
            pk.key(Qt.Key_Return)
        elif way == "button":
            {b.text(): b for b in o.bar.findChildren(QPushButton)}["Use this area"].click()
        else:
            o.mouseDoubleClickEvent(_mouse(QEvent.MouseButtonDblClick, 100, 85))
        assert got == [QRect(50, 50, 850, 250)], way
        pk.close()


def test_digits_that_pass_the_largest_are_shown_as_typed_until_the_box_is_left_and_then_as_the_largest():
    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    _typed_into(o.bar.width_box, "1000")
    assert o.bar.width_box.lineEdit().text() == "1000"  # (it was "100" before: the fourth digit was refused)
    o.bar.width_box.interpretText()
    assert m.area.width() == 850 and o.bar.width_box.value() == 850
    _typed_into(o.bar.width_box, "abc")  # letters are still refused
    assert o.bar.width_box.lineEdit().text() == "850"
    pk.close()


# ---- a box never shows a size the area does not have ----

def test_with_a_shape_set_the_width_box_shows_the_width_the_area_got_when_the_height_ran_out():
    from PySide6.QtTest import QTest

    pk, m, o = _adjusting_picker()  # 900 x 300
    m.aspect = (16, 9)
    _drawn(pk, o)  # the area is at 50,50: at most 250 high
    _active(pk)
    _typed_into(o.bar.width_box, "800")
    assert o.bar.width_box.hasFocus()  # (the box has the keys, as in the real program)
    QTest.keyClick(o.bar.width_box, Qt.Key_Return)
    assert (m.area.width(), m.area.height()) == (444, 250)  # the height ran out: the width followed
    assert o.bar.width_box.value() == 444 and o.bar.width_box.lineEdit().text() == "444"
    _click(o, 700, 100)  # and a click on the picture does not bring the typed number back
    assert o.bar.width_box.lineEdit().text() == "444"
    pk.key(Qt.Key_Return)
    assert m.result == QRect(50, 50, 444, 250)


# ---- the boxes can be reached with the keyboard ----

def test_tab_goes_from_the_picture_to_the_width_box_then_the_height_box_and_back_without_a_mouse():
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    _active(pk)
    o.setFocus()
    QTest.keyClick(o, Qt.Key_Tab)
    assert QApplication.focusWidget() is o.bar.width_box
    QTest.keyClicks(QApplication.focusWidget(), "250")  # a size typed with the keyboard alone
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Tab)  # (leaving the box applies the number)
    assert QApplication.focusWidget() is o.bar.height_box and m.area.width() == 250
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Backtab)
    assert QApplication.focusWidget() is o.bar.width_box
    pk.close()


# ---- Enter and the arrows leave the hidden old area alone while a new area is being drawn ----

def test_enter_and_the_arrows_do_nothing_to_the_hidden_old_area_while_a_new_one_is_drawn():
    from PySide6.QtCore import QEvent

    pk, m, o = _adjusting_picker()
    got = []
    pk.picked.connect(got.append)
    _drawn(pk, o)
    o.mousePressEvent(_mouse(QEvent.MouseButtonPress, 400, 200)); o.mouseMoveEvent(_mouse(QEvent.MouseMove, 600, 260))
    assert m.new_drag() and not m.adjusting()
    pk.key(Qt.Key_Right, Qt.ShiftModifier)
    pk.key(Qt.Key_Down)
    pk.key(Qt.Key_Return)
    assert m.area == QRect(50, 50, 100, 70) and got == [] and m.result is None and m.now == QPoint(600, 260)  # nothing moved, taken, or nudged
    pk.take()
    assert got == []
    o.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, 600, 260))
    assert m.area == QRect(400, 200, 201, 61) and got == []  # the new area, waiting
    pk.key(Qt.Key_Return)
    assert got == [QRect(400, 200, 201, 61)]


# ---- only the left button draws ----

def test_a_middle_or_side_button_press_starts_no_drag_while_adjusting_or_not():
    from PySide6.QtCore import QEvent

    for adjust in (True, False):
        pk, m, o = _adjusting_picker()
        m.adjust = adjust
        if adjust:
            _drawn(pk, o)
        before = (QRect(m.area) if m.area else None, m.start, m._held)
        for button in (Qt.MiddleButton, Qt.BackButton, Qt.ForwardButton):
            ev = _mouse(QEvent.MouseButtonPress, 300, 150)
            ev = type(ev)(QEvent.MouseButtonPress, ev.position(), ev.globalPosition(), button, button, Qt.NoModifier)
            o.mousePressEvent(ev)
            o.mouseDoubleClickEvent(type(ev)(QEvent.MouseButtonDblClick, ev.position(), ev.globalPosition(), button, button, Qt.NoModifier))
        assert (QRect(m.area) if m.area else None, m.start, m._held) == before and not m.new_drag()
        assert not adjust or o.bar.isVisible()
        pk.close()


def test_closing_an_overlay_whose_picker_was_already_deleted_is_quiet():
    import shiboken6

    pk, m, o = _adjusting_picker()
    shiboken6.delete(pk)  # (the controller's deleteLater has run while an overlay was still there)
    o.close()  # used to raise "Signal source has been deleted" out of closeEvent
    assert not o.isVisible()



def test_with_a_shape_set_a_box_emptied_to_type_a_new_number_is_not_refilled_when_the_other_box_changes_the_area():
    from PySide6.QtTest import QTest

    pk, m, o = _adjusting_picker()
    m.aspect = (16, 9)
    _drawn(pk, o)
    _active(pk)
    wb = o.bar.width_box
    wb.setFocus(); wb.selectAll()
    QTest.keyClick(wb, Qt.Key_Backspace)
    assert wb.lineEdit().text() == "" and wb.hasFocus()
    before = QRect(m.area)
    o.bar.height_box.stepBy(3)  # the wheel over the Height box: it changes the area (and, with a shape, the width) without taking the keys
    assert m.area != before
    assert wb.lineEdit().text() == "" and wb.hasFocus()  # (used to be refilled with the old width, and what is typed next was added to it)
    QTest.keyClicks(wb, "300")
    assert wb.lineEdit().text() == "300"
    QTest.keyClick(wb, Qt.Key_Return)
    assert (m.area.width(), m.area.height()) == (300, 169)
    pk.key(Qt.Key_Return)
    assert m.result == QRect(50, 50, 300, 169)


def test_a_superscript_or_other_non_ascii_digit_is_refused_quietly_not_with_an_error():
    from PySide6.QtGui import QValidator

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    box = o.bar.width_box
    for text in ("²", "١٠٠٠", "１０００", "3²"):
        state, _, _ = box.validate(text, len(text))  # used to raise ValueError ("²".isdigit() is True, int("²") fails)
        assert state != QValidator.Acceptable or text.isascii()
        assert box.fixup(text) is not None
    assert box.validate("99999", 5)[0] == QValidator.Intermediate
    pk.close()


def test_a_corner_dragged_onto_the_opposite_one_with_a_tall_shape_gives_the_smallest_tall_area():
    from picker import MIN_SIDE

    m = PickerModel(SIZE, "region", aspect=(9, 16), adjust=True)
    m.press(QPoint(100, 100)); m.release(QPoint(260, 190))  # 51 x 91
    far = QPoint(m.area.right(), m.area.bottom())
    m.press(QPoint(m.area.left(), m.area.top())); m.release(QPoint(5000, 5000))
    r = m.area
    assert QPoint(r.right(), r.bottom()) == far and r.width() == MIN_SIDE and r.height() > r.width() and r.height() < 10 and _ratio_ok(r, 9, 16)


def test_the_smallest_area_of_a_shape_that_would_leave_the_screen_is_not_used_the_old_area_stays():
    room = QRect(0, 0, 800, 600)
    was = QRect(797, 100, 3, 3)  # right at the screen's edge: the smallest 16:9 area (5 x 3) would hang off it
    free = QRect(797, 100, 1, 1)
    assert PickerModel._shaped("se", was, free, (16, 9), room) == was


def test_a_box_emptied_while_the_other_box_changes_the_area_still_takes_the_number_it_held_when_typed_back():
    from PySide6.QtTest import QTest

    pk, m, o = _adjusting_picker()
    m.aspect = (16, 9)
    _drawn(pk, o)
    _active(pk)
    wb = o.bar.width_box
    old = wb.value()
    wb.setFocus(); wb.selectAll()
    QTest.keyClick(wb, Qt.Key_Backspace)
    o.bar.height_box.stepBy(20)  # the wheel over Height: the area (and the width with it) changes
    assert m.area.width() != old and wb.lineEdit().text() == "" and wb.value() == m.area.width(), "the box's number is kept current though its text is empty"
    QTest.keyClicks(wb, str(old))
    QTest.keyClick(wb, Qt.Key_Return)
    assert m.area.width() == old, "typing the number it held is a change like any other"
    pk.close()


def test_the_digits_of_an_arabic_or_persian_windows_count_and_a_superscript_does_not():
    from PySide6.QtGui import QValidator

    pk, m, o = _adjusting_picker()
    _drawn(pk, o)
    box = o.bar.width_box
    for text in ("١٠٠٠٠", "۱۰۰۰۰", "１００００"):  # (over the largest: let through, and taken as the largest)
        assert box.validate(text, len(text))[0] == QValidator.Intermediate, text
        assert int(box.fixup(text)) == box.maximum() or box.fixup(text) == box.locale().toString(box.maximum())
    assert box.validate("²", 1)[0] != QValidator.Intermediate or not "²".isdecimal()
    pk.close()


def test_a_box_that_has_the_keys_and_shows_its_number_follows_the_area_when_the_other_box_changes_it():
    pk, m, o = _adjusting_picker()
    m.aspect = (16, 9)
    _drawn(pk, o)
    _active(pk)
    wb = o.bar.width_box
    wb.setFocus()
    o.bar.height_box.stepBy(10)
    assert wb.value() == m.area.width() and wb.lineEdit().text() == str(m.area.width())
    pk.close()


def test_region_cross_cursor_is_white_with_a_dark_edge(qapp):
    """The picker's plus is drawn in code: a white core with a dark outline, so it shows on black and on white (Windows' own
    crosshair is black and vanished on dark pages). 32 px across, hot spot at the centre, like the system cross."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor
    from picker import contrast_cross_cursor
    cur = contrast_cross_cursor()
    img = cur.pixmap().toImage()
    assert img.width() == 32 and img.height() == 32 and cur.hotSpot() == QPoint(16, 16)
    core = QColor(img.pixelColor(16, 10))
    edge = QColor(img.pixelColor(15, 10))
    assert core.alpha() == 255 and min(core.red(), core.green(), core.blue()) >= 250, core.getRgb()
    assert edge.alpha() > 200 and max(edge.red(), edge.green(), edge.blue()) <= 10, edge.getRgb()
    for x, y in ((17, 10), (10, 15), (10, 17), (22, 15), (22, 17)):   # the right edge of the upright, and both edges of the flat arm
        e = QColor(img.pixelColor(x, y))
        assert e.alpha() > 200 and max(e.red(), e.green(), e.blue()) <= 10, (x, y, e.getRgb())
    assert QColor(img.pixelColor(16, 10)).alpha() == 255 and QColor(img.pixelColor(10, 16)).alpha() == 255   # the core of both arms
    assert QColor(img.pixelColor(16, 2)).alpha() == 0   # outside the arms: transparent


def test_region_cross_cursor_shows_on_black_and_on_white(qapp, tmp_path):
    """Composed over a black background and over a white one (no pointer is read here): the core is white on black and the
    dark edge is dark on white, so the plus shows on either."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor, QImage, QPainter
    from picker import contrast_cross_cursor
    cross = contrast_cross_cursor().pixmap().toImage()
    for name, bg, want in (("black", QColor(0, 0, 0), QColor(255, 255, 255)), ("white", QColor(255, 255, 255), QColor(0, 0, 0))):
        frame = QImage(64, 64, QImage.Format_ARGB32)
        frame.fill(bg)
        p = QPainter(frame)
        p.drawImage(QPoint(16, 16), cross)
        p.end()
        frame.save(str(tmp_path / f"cross-on-{name}.png"))
        core = QColor(frame.pixelColor(32, 26))   # on the vertical arm, the white core
        edge = QColor(frame.pixelColor(31, 26))   # the dark outline beside it
        assert min(core.red(), core.green(), core.blue()) >= 250 and max(edge.red(), edge.green(), edge.blue()) <= 40, (name, core.getRgb(), edge.getRgb())
        shown = core if name == "black" else edge   # the part that differs from its background is what the eye sees
        assert shown.getRgb()[:3] != bg.getRgb()[:3], (name, shown.getRgb())


def is_contrast_cross(cursor):
    """True when the cursor is the picker's own white plus (contrast_cross_cursor), not some other bitmap."""
    from picker import contrast_cross_cursor
    return cursor.shape() == Qt.BitmapCursor and cursor.pixmap().cacheKey() == contrast_cross_cursor().pixmap().cacheKey()
