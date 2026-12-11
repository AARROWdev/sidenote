from conftest import as_static
import safetext
"""a freehand shape ("freehand"): the pure mask and picture-making, the picker's choosing, the overlay and the controller flow."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

import app as appmod
import shapes
import store
from conftest import noise_image
from picker import Picker, PickerModel

SIZE = QSize(800, 600)


def pts(*xy):
    return [QPoint(x, y) for x, y in xy]


def alpha(img, x, y):
    return img.pixel(x, y) >> 24


# ---- the points of the line ----
def test_points_nearer_than_two_pixels_to_the_one_before_are_left_out_and_the_same_point_never_twice():
    path = pts((10, 10))
    assert not shapes.add_point(path, QPoint(11, 10))  # 1 pixel
    assert not shapes.add_point(path, QPoint(11, 11))  # 1.41 pixels
    assert shapes.add_point(path, QPoint(12, 10))  # 2 pixels
    assert shapes.add_point(path, QPoint(13, 11), last=False) is False  # 1.41 from (12, 10)
    assert not shapes.add_point(path, QPoint(12, 10), last=True)  # the very same point
    assert shapes.add_point(path, QPoint(13, 10), last=True)  # the end of the line is kept, near or not
    assert path == pts((10, 10), (12, 10), (13, 10))


def test_a_path_does_not_grow_without_end():
    path = []
    for i in range(shapes.MAX_POINTS + 50):
        shapes.add_point(path, QPoint(i * 3, 0))
    assert len(path) == shapes.MAX_POINTS
    assert shapes.add_point(path, QPoint(10**6, 5), last=True)  # (the end of the line still counts)


def test_the_box_of_a_shape_runs_from_its_smallest_to_its_largest_coordinates():
    assert shapes.path_box(pts((10, 10), (20, 5), (15, 25))) == QRect(10, 5, 10, 20)
    assert shapes.path_box(pts((-30, -10), (-5, 40), (0, 0))) == QRect(-30, -10, 30, 50)
    assert shapes.path_box([]).isNull()


def test_a_path_of_fewer_than_three_points_or_under_three_by_three_pixels_is_no_shape():
    assert not shapes.shape_ok(pts((0, 0), (50, 50)))
    assert not shapes.shape_ok([])
    assert not shapes.shape_ok(pts((0, 0), (2, 50), (1, 30)))  # 2 wide
    assert not shapes.shape_ok(pts((0, 0), (50, 2), (30, 1)))  # 2 high
    assert shapes.shape_ok(pts((0, 0), (3, 0), (3, 3)))
    assert shapes.shape_ok(pts((0, 0), (50, 0), (25, 40)))


# ---- the picture inside a shape ----
def test_a_square_shape_gives_exactly_its_pixels_and_nothing_transparent_inside():
    src = noise_image(100, 100, seed=11)
    out = shapes.compose_shape(src, pts((10, 20), (30, 20), (30, 40), (10, 40)))
    assert out.size() == QSize(20, 20) and out.format() == QImage.Format_ARGB32
    for y in range(20):
        for x in range(20):
            assert out.pixel(x, y) == src.pixel(x + 10, y + 20), (x, y)


def test_a_triangle_keeps_what_is_inside_and_makes_every_other_pixel_of_its_box_transparent():
    src = noise_image(200, 200, seed=12)
    tri = pts((50, 50), (150, 50), (50, 150))  # the upper left half of a 100 x 100 box
    out = shapes.compose_shape(src, tri)
    assert out.size() == QSize(100, 100)
    assert out.pixel(10, 10) == src.pixel(60, 60) and out.pixel(40, 30) == src.pixel(90, 80) and out.pixel(2, 90) == src.pixel(52, 140)
    for x, y in ((95, 95), (90, 90), (99, 99), (70, 70), (99, 40), (40, 99)):  # beyond the slanting side
        assert alpha(out, x, y) == 0, (x, y)
    inside = sum(1 for y in range(100) for x in range(100) if alpha(out, x, y) == 255)
    assert 4700 < inside < 5000  # half of 10,000 (a few pixels along the slanting edge are partly covered)


def test_a_shape_that_crosses_itself_fills_everything_it_goes_round():
    src = noise_image(200, 200, seed=13)
    star = pts((100, 10), (160, 190), (10, 70), (190, 70), (40, 190))  # a five-pointed star drawn in one stroke
    out = shapes.compose_shape(src, star)
    cx, cy = 100 - 10, 100 - 10
    assert alpha(out, cx, cy) == 255 and out.pixel(cx, cy) == src.pixel(100, 100)  # the middle: a plain even-odd fill would leave it out
    assert alpha(out, 2, 2) == 0


def test_a_round_shape_has_the_area_of_a_circle_and_the_corners_of_its_box_are_transparent():
    import math

    src = noise_image(200, 200, seed=14)
    circle = [QPoint(int(round(100 + 80 * math.cos(a / 60 * 2 * math.pi))), int(round(100 + 80 * math.sin(a / 60 * 2 * math.pi)))) for a in range(60)]
    out = shapes.compose_shape(src, circle)
    assert out.width() >= 159 and out.height() >= 159
    total = sum(alpha(out, x, y) / 255 for y in range(out.height()) for x in range(out.width()))
    assert abs(total - math.pi * 80 * 80) < 0.02 * math.pi * 80 * 80
    assert alpha(out, 0, 0) == 0 and alpha(out, out.width() - 1, out.height() - 1) == 0 and alpha(out, out.width() // 2, out.height() // 2) == 255


def test_the_shape_is_closed_with_a_straight_line_from_the_last_point_to_the_first():
    path = shapes.shape_path(pts((10, 10), (50, 10), (50, 50)))  # an open L: the line back from (50,50) to (10,10) closes it
    assert path.contains(QPointF(40, 20)) and not path.contains(QPointF(20, 40))
    assert path.currentPosition() == QPointF(10, 10)  # (the last line goes back to the first point)


def test_a_shape_partly_off_the_picture_is_cut_and_one_wholly_off_or_too_small_takes_nothing():
    src = noise_image(100, 100, seed=15)
    out = shapes.compose_shape(src, pts((-20, -20), (40, -20), (40, 40), (-20, 40)))
    assert out.size() == QSize(40, 40) and out.pixel(0, 0) == src.pixel(0, 0) and out.pixel(39, 39) == src.pixel(39, 39)
    assert shapes.compose_shape(src, pts((200, 200), (260, 200), (260, 260))) is None
    assert shapes.compose_shape(src, pts((10, 10), (11, 10), (10, 11))) is None
    assert shapes.compose_shape(src, []) is None


# ---- the choosing (model) ----
def draw(m, *points):
    m.press(QPoint(*points[0]))
    for p in points[1:-1]:
        m.hover(QPoint(*p))
    m.release(QPoint(*points[-1]))


def test_holding_and_drawing_a_closed_shape_takes_the_box_of_it_on_release():
    m = PickerModel(SIZE, "freehand")
    m.press(QPoint(100, 100))
    for p in ((140, 100), (180, 130), (150, 170), (110, 150)):
        m.hover(QPoint(*p))
    assert m.result is None and m.drawing and m.current() is None
    m.release(QPoint(100, 120))
    assert m.result == QRect(100, 100, 80, 70) and not m.drawing and len(m.path) == 6
    assert m.path[0] == QPoint(100, 100) and m.path[-1] == QPoint(100, 120)


def test_the_line_is_thinned_while_drawing_and_the_last_point_is_always_kept():
    m = PickerModel(SIZE, "freehand")
    m.press(QPoint(100, 100))
    for x in range(101, 140):  # a pixel at a time
        m.hover(QPoint(x, 100))
    assert len(m.path) < 22 and all((b - a).manhattanLength() >= 2 for a, b in zip(m.path, m.path[1:]))
    m.hover(QPoint(139, 101))
    m.release(QPoint(139, 140))
    assert m.path[-1] == QPoint(139, 140)


def test_a_click_a_short_scribble_or_a_thin_line_takes_nothing_and_says_so_and_the_pick_goes_on():
    for points in (((100, 100), (100, 100)), ((100, 100), (101, 101)), ((100, 100), (130, 101), (160, 100)), ((100, 100), (101, 140), (101, 170), (100, 190))):
        m = PickerModel(SIZE, "freehand")
        draw(m, *points)
        assert m.result is None and not m.canceled and m.path == [] and "too small" in m.note, points
        draw(m, (200, 200), (260, 200), (260, 260))  # and a good one is taken after it
        assert m.result == QRect(200, 200, 60, 60) and m.note == ""


def test_a_new_press_clears_the_old_line_and_escape_stops_drawing():
    m = PickerModel(SIZE, "freehand")
    m.press(QPoint(10, 10)); m.hover(QPoint(60, 60))
    m.cancel()
    assert m.canceled and not m.drawing and m.result is None
    m.hover(QPoint(90, 90))  # (nothing more is added after the cancel)
    assert m.path == [QPoint(10, 10), QPoint(60, 60)]


def test_a_press_while_a_line_is_still_being_drawn_starts_a_new_one():
    m = PickerModel(SIZE, "freehand")
    m.press(QPoint(10, 10)); m.hover(QPoint(60, 60))  # (the release never came)
    m.press(QPoint(300, 300))
    assert m.path == [QPoint(300, 300)] and m.drawing


def test_exact_sizes_shapes_and_adjusting_do_not_apply_to_a_freehand_shape():
    m = PickerModel(SIZE, "freehand", fixed=(300, 200), aspect=(16, 9), adjust=True)
    assert m.fixed is None and m.aspect is None and m.adjust is False
    draw(m, (50, 50), (150, 60), (100, 130))
    assert m.result == QRect(50, 50, 100, 80) and not m.editing


def test_enter_does_not_take_the_whole_desktop_in_this_way():
    img = QImage(400, 300, QImage.Format_ARGB32)
    m = PickerModel(img.size(), "freehand")
    pk = Picker(img, m, [(QRect(0, 0, 400, 300), 1.0)])
    pk.key(Qt.Key_Return)
    assert m.result is None and not m.canceled
    pk.key(Qt.Key_Escape)
    assert m.canceled


# ---- the overlay, through Qt's own dispatch ----
def send(o, kind, x, y, button=Qt.LeftButton):
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    QApplication.sendEvent(o, QMouseEvent(kind, QPointF(x, y), o.mapToGlobal(QPointF(x, y)), button if kind != QEvent.MouseMove else Qt.NoButton, held, Qt.NoModifier))


def picker(w=900, h=400, screens=None, origin=QPoint(0, 0), size=None):
    img = QImage(size or QSize(w, h), QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "freehand")
    pk = Picker(img, m, screens or [(QRect(0, 0, w, h), 1.0)], origin)
    pk.show()
    return pk, m


def test_the_line_shows_bright_over_the_dimmed_picture_and_the_inside_is_not_dimmed_while_drawing():
    pk, m = picker()
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 100, 100)
    for x, y in ((300, 100), (300, 250), (100, 250)):
        send(o, QEvent.MouseMove, x, y)
    assert m.drawing and m.result is None
    shot = o.grab().toImage()
    bright = "#ffe14d"
    for x, y in ((200, 100), (300, 175), (200, 250)):  # on the line (between its points: the lines are straight)
        near = {shot.pixelColor(x + dx, y + dy).name() for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
        assert bright in near, (x, y, near)
    closing = [shot.pixelColor(100, y + dy) for y in range(120, 240, 7) for dy in (-1, 0, 1)]  # the thin dashed line back to the start
    assert any(c.red() > 0x70 and c.green() > 0x60 and c.blue() < 0x60 for c in closing)
    assert shot.pixelColor(200, 175).name() == "#202020"  # inside the shape as it would close now: as the picture is
    assert shot.pixelColor(500, 175).name() == "#111111"  # outside: dimmed
    send(o, QEvent.MouseButtonRelease, 100, 250)
    assert m.result == QRect(100, 100, 200, 150)
    pk.close()


def test_a_shape_too_small_shows_its_sentence_and_the_overlay_stays_open_and_a_right_click_cancels():
    pk, m = picker()
    o = pk.overlays[0]
    before = o.grab().toImage()
    send(o, QEvent.MouseButtonPress, 100, 100); send(o, QEvent.MouseMove, 101, 101); send(o, QEvent.MouseButtonRelease, 101, 101)
    assert m.result is None and not m.canceled and o.isVisible() and "too small" in m.note
    with_note = o.grab().toImage()
    m.note = ""
    assert o.grab().toImage() != with_note and before != with_note  # (the sentence is painted)
    send(o, QEvent.MouseButtonPress, 300, 300, Qt.RightButton)
    assert m.canceled
    pk.close()


def test_the_hint_says_how_it_works_in_one_line_and_goes_while_drawing():
    pk, m = picker()
    o = pk.overlays[0]
    shown = o.grab().toImage()
    send(o, QEvent.MouseButtonPress, 100, 100); send(o, QEvent.MouseMove, 300, 100); send(o, QEvent.MouseMove, 300, 250)
    drawing = o.grab().toImage()
    top = QRect(0, 20, 900, 30)
    assert shown.copy(top) != drawing.copy(top)  # (the hint line at the top is gone while the button is down)
    pk.close()


def test_a_shape_on_the_second_screen_is_placed_where_it_was_drawn():
    two = [(QRect(0, 0, 800, 400), 1.0), (QRect(800, 0, 800, 400), 1.0)]
    pk, m = picker(screens=two, size=QSize(1600, 400))
    a, b = pk.overlays
    send(b, QEvent.MouseButtonPress, 100, 100)
    for x, y in ((300, 100), (300, 250)):
        send(b, QEvent.MouseMove, x, y)
    shot = b.grab().toImage()  # (the line is where the pointer went on that screen)
    near = {shot.pixelColor(200 + dx, 100 + dy).name() for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    assert "#ffe14d" in near
    send(b, QEvent.MouseButtonRelease, 100, 250)
    assert m.result == QRect(900, 100, 200, 150) and m.path[0] == QPoint(900, 100)
    pk.close()


# ---- the controller ----
@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    import hotkeys

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


def close_all(ctl):
    for e in list(ctl.editors):
        e._dirty = False
        e.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


def controller(monkeypatch, box=QRect(0, 0, 800, 600), screens=None, seed=7, **kw):
    state = {"img": noise_image(box.width(), box.height(), seed=seed)}
    monkeypatch.setattr(appmod.capture, "screens_logical", lambda: screens or [(box, 1.0)])
    ctl = appmod.Controller(grab=lambda: (state["img"].copy(), box), windows=lambda own=(): [], use_tray=False, register_keys=False, **kw)
    ctl.state = state
    return ctl


def start(ctl, mode="freehand"):
    ctl.start(mode)
    QTest.qWait(400)
    return ctl.pickers[0] if ctl.pickers else None


def trace(o, *points):
    send(o, QEvent.MouseButtonPress, *points[0])
    for p in points[1:-1]:
        send(o, QEvent.MouseMove, *p)
    send(o, QEvent.MouseButtonRelease, *points[-1])


TRI = ((100, 100), (300, 100), (100, 300))


def test_a_shape_becomes_a_picture_of_its_box_with_only_the_inside_in_the_editor(monkeypatch):
    ctl = controller(monkeypatch)
    pk = start(ctl)
    assert pk.model.mode == "freehand"
    trace(pk.overlays[0], *TRI)
    assert len(ctl.editors) == 1 and ctl.pickers == [] and not ctl._busy
    base = ctl.editors[0].canvas.doc.base
    src = ctl.state["img"]
    assert base.size() == QSize(200, 200)
    assert base.pixel(20, 20) == src.pixel(120, 120) and base.pixel(5, 150) == src.pixel(105, 250)
    assert alpha(base, 190, 190) == 0 and alpha(base, 199, 100) == 0 and alpha(base, 150, 100) == 0
    close_all(ctl)


def test_escape_keeps_nothing_and_a_too_small_shape_keeps_the_picker_open(monkeypatch):
    ctl = controller(monkeypatch)
    pk = start(ctl)
    trace(pk.overlays[0], (100, 100), (101, 101), (101, 101))
    assert ctl.editors == [] and ctl.pickers == [pk] and ctl._busy  # (still choosing)
    pk.key(Qt.Key_Escape)
    assert ctl.editors == [] and ctl.pickers == [] and not ctl._busy


def test_the_pointer_setting_does_not_draw_a_pointer_into_a_shape_nor_its_repeat(monkeypatch):
    cur = QImage(10, 10, QImage.Format_ARGB32)
    cur.fill(0xFFFF00FF)
    ctl = controller(monkeypatch, cursor=lambda: (cur, QPoint(130, 130)))
    ctl.settings["capture_cursor"] = True
    pk = start(ctl)
    trace(pk.overlays[0], *TRI)
    assert ctl.editors[0].canvas.doc.base.pixel(35, 35) == ctl.state["img"].pixel(135, 135)
    start(ctl, "repeat")
    assert ctl.editors[-1].canvas.doc.base.pixel(35, 35) == ctl.state["img"].pixel(135, 135)
    close_all(ctl)


def test_repeat_takes_the_same_shape_again_from_the_new_screen_picture(monkeypatch):
    ctl = controller(monkeypatch)
    pk = start(ctl)
    trace(pk.overlays[0], *TRI)
    assert ctl.last_capture["mode"] == "freehand" and ctl.last_capture["points"][0] == QPoint(100, 100) and ctl.last_capture["rect"] == QRect(100, 100, 200, 200)
    close_all(ctl)
    ctl.state["img"] = noise_image(800, 600, seed=99)
    start(ctl, "repeat")
    base = ctl.editors[0].canvas.doc.base
    assert base.size() == QSize(200, 200) and base.pixel(20, 20) == ctl.state["img"].pixel(120, 120) and alpha(base, 190, 190) == 0
    close_all(ctl)


def test_negative_desktop_coordinates_and_a_second_screen_with_an_offset(monkeypatch):
    box = QRect(-800, -100, 1600, 600)
    screens = [(QRect(-800, -100, 800, 600), 1.0), (QRect(0, 0, 800, 500), 1.0)]
    ctl = controller(monkeypatch, box=box, screens=screens)
    pk = start(ctl)
    left, right = pk.overlays
    trace(right, (300, 100), (500, 100), (300, 300))  # picture (1100,200).. = desktop (300,100)..
    assert ctl.last_capture["points"] == [QPoint(300, 100), QPoint(500, 100), QPoint(300, 300)] and ctl.last_capture["rect"] == QRect(300, 100, 200, 200)
    base = ctl.editors[0].canvas.doc.base
    src = ctl.state["img"]
    assert base.size() == QSize(200, 200) and base.pixel(20, 20) == src.pixel(1120, 220) and alpha(base, 190, 190) == 0
    close_all(ctl)
    ctl.state["img"] = noise_image(1600, 600, seed=100)
    start(ctl, "repeat")
    again = ctl.editors[0].canvas.doc.base
    assert again.size() == QSize(200, 200) and again.pixel(20, 20) == ctl.state["img"].pixel(1120, 220) and alpha(again, 190, 190) == 0
    close_all(ctl)
    # a shape on the left screen: negative desktop coordinates
    pk = start(ctl)
    trace(pk.overlays[0], (50, 50), (250, 50), (50, 250))
    assert ctl.last_capture["points"][0] == QPoint(-750, -50) and ctl.last_capture["rect"] == QRect(-750, -50, 200, 200)
    close_all(ctl)
    ctl.state["img"] = noise_image(1600, 600, seed=101)
    start(ctl, "repeat")
    assert ctl.editors[0].canvas.doc.base.pixel(20, 20) == ctl.state["img"].pixel(70, 70)
    close_all(ctl)


def test_repeat_of_a_shape_no_longer_on_any_screen_says_so_and_takes_nothing(monkeypatch):
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    ctl = controller(monkeypatch)
    far = pts((3000, 3000), (3100, 3000), (3000, 3100))
    ctl.last_capture = {"mode": "freehand", "rect": QRect(3000, 3000, 100, 100), "hwnd": 0, "points": far}
    start(ctl, "repeat")
    assert ctl.editors == [] and said and "no longer" in said[0] and not ctl._busy


def test_a_preset_for_a_freehand_shape_sends_the_picture_where_it_says(monkeypatch):
    import presets
    from PySide6.QtGui import QGuiApplication

    ctl = controller(monkeypatch)
    ctl.settings["presets"] = [{**presets.blank(1), "mode": "freehand", "output": "clipboard"}]
    assert presets.clean_list(ctl.settings["presets"])[0]["mode"] == "freehand"
    ctl.start("freehand", ctl.settings["presets"][0])
    QTest.qWait(400)
    trace(ctl.pickers[0].overlays[0], *TRI)
    assert ctl.editors == [] and ctl.last_sent == "Copied to the clipboard."
    clip = QGuiApplication.clipboard().image()
    assert clip.size() == QSize(200, 200) and alpha(clip, 190, 190) == 0 and alpha(clip, 20, 20) == 255


def test_the_new_way_is_in_every_table_with_its_hotkeys():
    import capturewindow
    import hotkeys
    import presets

    assert "freehand" in dict(appmod.ACTIONS) and "freehand" in store.IMAGE_LAUNCH and "freehand" in dict(presets.MODES)
    assert capturewindow.WAY_LABELS["freehand"] == "Freehand shape" and capturewindow.CAPS["freehand"][1] is None
    assert store.DEFAULT_SETTINGS["hotkeys"]["freehand"] == "Ctrl+Alt+F6" and store.FALLBACK_HOTKEYS["freehand"] == "Alt+Shift+F6"
    for spec in ("Ctrl+Alt+F6", "Alt+Shift+F6"):
        hotkeys.parse(spec)
    assert "freehand" in capturewindow.IMAGE_WAYS


def test_adjusting_does_not_touch_this_way_and_the_other_ways_still_work_beside_it(monkeypatch):
    ctl = controller(monkeypatch)
    ctl.settings["adjust_area"] = True
    pk = start(ctl)
    assert pk.model.adjust is False and pk.overlays[0].bar is None
    pk.model.cancel(); pk._finish()
    pk = start(ctl, "region")
    assert pk.model.adjust is True
    pk.model.cancel(); pk._finish()
    pk = start(ctl, "multiarea")
    assert pk.model.mode == "multiarea"
    pk.model.cancel(); pk._finish()


def test_the_hotkey_and_the_tray_start_the_way(monkeypatch):
    ctl = controller(monkeypatch)
    assert ("freehand", "Capture a freehand shape") in ctl.all_actions()
    ctl._hotkey("freehand", False)
    QTest.qWait(400)
    assert len(ctl.pickers) == 1 and ctl.pickers[0].model.mode == "freehand"
    ctl.pickers[0].model.cancel(); ctl.pickers[0]._finish()


def test_a_shape_that_encloses_nothing_is_no_shape():
    line = pts((100, 100), (200, 200), (300, 300))  # a straight stroke: a big box and no inside
    assert shapes.path_box(line).width() == 200 and not shapes.shape_ok(line) and shapes.filled_area(line) == 0
    assert not shapes.shape_ok(pts((100, 100), (300, 100), (100, 100)))  # there and back along the same line
    assert shapes.compose_shape(noise_image(400, 400, seed=3), line) is None
    assert shapes.shape_ok(pts((0, 0), (50, 0), (25, 40))) and shapes.filled_area(pts((0, 0), (50, 0), (25, 40))) in range(900, 1100)
    assert shapes.filled_area(pts((0, 0), (2000, 0), (2000, 1500), (0, 1500))) in range(2_900_000, 3_100_000), "(a big shape is measured on a smaller copy, and scaled back)"


def test_a_straight_stroke_takes_nothing_and_says_so_and_the_pick_goes_on():
    m = PickerModel(SIZE, "freehand")
    draw(m, (100, 100), (200, 200), (300, 300))
    assert m.result is None and not m.canceled and m.path == [] and "too small" in m.note


def test_the_line_is_extended_as_it_grows_and_a_screen_without_the_shape_paints_nothing_of_it(monkeypatch):
    from PySide6.QtGui import QPainter

    clips = []
    real_clip = QPainter.setClipPath
    monkeypatch.setattr(QPainter, "setClipPath", lambda self, *a, **k: (clips.append(1), real_clip(self, *a, **k))[1])
    two = [(QRect(0, 0, 800, 400), 1.0), (QRect(800, 0, 800, 400), 1.0)]
    pk, m = picker(screens=two, size=QSize(1600, 400))
    a, b = pk.overlays
    base_b = b.grab().toImage()
    send(a, QEvent.MouseButtonPress, 100, 100)
    send(a, QEvent.MouseMove, 300, 100)
    a.grab()
    first = a._shape_cache["line"]
    for x, y in ((300, 250), (150, 250), (120, 180)):
        send(a, QEvent.MouseMove, x, y)
    a.grab()
    cache = a._shape_cache
    assert cache["line"] is first and cache["n"] == len(m.path) >= 5, "the same line, with the new points added"
    assert cache["line"].elementCount() == len(m.path)
    assert b.grab().toImage().copy(0, 60, 800, 340) == base_b.copy(0, 60, 800, 340), "the other screen is as it was: no clip, no line"
    clips.clear()
    b.grab()
    assert clips == [], "the screen the shape is not on does not build a clip over its whole picture at every move"
    a.grab()
    assert clips == [1], "(and the one it is on does)"
    send(a, QEvent.MouseButtonPress, 500, 300)  # a new line starts again
    send(a, QEvent.MouseMove, 600, 300)
    a.grab()
    assert a._shape_cache["line"] is not first and a._shape_cache["n"] == len(m.path)
    pk.close()


GAPPED = [(QRect(0, 0, 800, 400), 1.0), (QRect(800, 0, 800, 300), 1.0)]  # the second screen is shorter: below it, x 800-1600, y 300-400, is no screen


def test_repeat_of_a_shape_partly_over_a_gap_between_the_screens_has_transparent_not_picture_there(monkeypatch):
    box = QRect(0, 0, 1600, 400)
    ctl = controller(monkeypatch, box=box, screens=GAPPED)
    ctl.state["img"] = noise_image(1600, 400, seed=61)  # (the fake grab has picture in the gap too: the real one has black)
    over = pts((850, 250), (1000, 250), (1000, 350), (850, 350))
    ctl.last_capture = {"mode": "freehand", "rect": shapes.path_box(over), "hwnd": 0, "points": over}
    start(ctl, "repeat")
    base = ctl.editors[0].canvas.doc.base
    assert base.size() == QSize(150, 100), "the whole box of the shape is the picture"
    assert base.pixel(10, 10) == ctl.state["img"].pixel(860, 260) and alpha(base, 10, 10) == 255, "the part on the screen is the screen"
    assert alpha(base, 10, 80) == 0 and alpha(base, 140, 90) == 0, "the part over the gap is transparent: not the picture that happens to be there"
    close_all(ctl)


def test_repeat_of_a_shape_wholly_over_the_gap_says_it_is_no_longer_on_any_screen(monkeypatch):
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    ctl = controller(monkeypatch, box=QRect(0, 0, 1600, 400), screens=GAPPED)
    gap = pts((850, 320), (1000, 320), (1000, 380), (850, 380))
    ctl.last_capture = {"mode": "freehand", "rect": shapes.path_box(gap), "hwnd": 0, "points": gap}
    start(ctl, "repeat")
    assert ctl.editors == [] and said and "no longer" in said[0] and not ctl._busy


def test_a_stroke_of_whole_pixels_at_any_angle_takes_nothing_and_a_small_real_shape_is_still_taken():
    def line(x0, y0, x1, y1, n=60):
        return [QPoint(round(x0 + (x1 - x0) * i / n), round(y0 + (y1 - y0) * i / n)) for i in range(n + 1)]

    for a in ((100, 100, 400, 200), (100, 100, 500, 150), (0, 0, 300, 70), (50, 400, 400, 20)):
        assert not shapes.shape_ok(line(*a)), a
    jitter = [QPoint(p.x(), p.y() + (1 if i % 3 == 0 else 0)) for i, p in enumerate(line(100, 100, 400, 100))]  # a hand that shakes by a pixel
    assert not shapes.shape_ok(jitter)
    there_and_back = line(100, 100, 400, 140) + line(400, 140, 100, 100)
    assert not shapes.shape_ok(there_and_back)
    assert shapes.shape_ok(pts((0, 0), (4, 0), (0, 4))), "a tiny shape is judged by its area"
    assert shapes.shape_ok(pts((0, 0), (2000, 0), (2000, 10))), "a long thin shape that really has width is taken"
    m = PickerModel(SIZE, "freehand")
    draw(m, *[(p.x() % 400, p.y() % 400) for p in line(100, 100, 390, 200)])
    assert m.result is None and "too small" in m.note


def test_the_line_layer_grows_with_the_line_and_equals_a_line_drawn_in_one_go():
    pk, m = picker()
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 100, 100)
    pts_seq = [(100 + 3 * i, 100 + int(60 * ((i * 7) % 11) / 11)) for i in range(1, 120)]
    for x, y in pts_seq[:60]:
        send(o, QEvent.MouseMove, x, y)
        o.grab()  # (a paint after every move, as the screen does)
    for x, y in pts_seq[60:]:
        send(o, QEvent.MouseMove, x, y)
    o.grab()
    step = o._shape_cache["layer"].copy()
    o._shape_cache = None
    o.grab()  # (the same line drawn in one go)
    whole = o._shape_cache["layer"]
    assert step.size() == whole.size()
    diff = sum(1 for x in range(0, step.width(), 2) for y in range(0, step.height(), 2) if abs((step.pixel(x, y) >> 24) - (whole.pixel(x, y) >> 24)) > 40)
    lit = sum(1 for x in range(0, whole.width(), 2) for y in range(0, whole.height(), 2) if (whole.pixel(x, y) >> 24) > 200)
    assert lit > 400 and diff <= 40, "the pieces drawn one at a time give the same line as drawing it whole (a pixel or two at the joints)"
    pk.close()


def test_a_long_line_is_not_drawn_again_from_its_first_point_at_every_move():
    import time

    pk, m = picker(w=1900, h=1000, size=QSize(1900, 1000))
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 50, 500)
    for i in range(1, 6000):
        send(o, QEvent.MouseMove, 50 + (i * 3) % 1800, 500 + int(400 * ((i * 13) % 17) / 17) - 200)
    t = time.perf_counter()
    o.grab()
    first = time.perf_counter() - t  # (the whole line, once)
    send(o, QEvent.MouseMove, 900, 300)
    t = time.perf_counter()
    o.grab()
    again = time.perf_counter() - t
    assert again < first * 0.6, (first, again)
    pk.close()


def test_repeat_on_a_screen_of_another_scale_uses_the_screens_real_pixels(monkeypatch):
    ctl = controller(monkeypatch, box=QRect(0, 0, 801, 600), screens=[(QRect(0, 0, 534, 400), 1.5)], seed=71)  # (801 x 600 real pixels)
    inside = pts((600, 300), (750, 300), (750, 400), (600, 400))
    ctl.last_capture = {"mode": "freehand", "rect": shapes.path_box(inside), "hwnd": 0, "points": inside}
    start(ctl, "repeat")
    base = ctl.editors[0].canvas.doc.base
    assert alpha(base, 10, 10) == 255 and base.pixel(10, 10) == ctl.state["img"].pixel(610, 310), "(real pixels past the logical size of the screen are still the screen)"
    close_all(ctl)


def test_the_line_is_drawn_with_its_dark_edge_over_a_light_picture():
    pk, m = picker()
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 100, 100)
    send(o, QEvent.MouseMove, 300, 100)
    send(o, QEvent.MouseMove, 300, 250)
    img = o.grab().toImage()
    edge = [img.pixelColor(200, y).getRgb()[:3] for y in (98, 101)]
    assert edge == [(4, 18, 31)] * 2, "the dark edge shows on both sides of the bright line"
    pk.close()


def test_the_line_pictures_are_made_only_on_the_screen_the_line_is_on_and_let_go_of_with_the_line():
    two = [(QRect(0, 0, 800, 400), 1.0), (QRect(800, 0, 800, 400), 1.0)]
    pk, m = picker(screens=two, size=QSize(1600, 400))
    a, b = pk.overlays
    send(a, QEvent.MouseButtonPress, 100, 100)
    send(a, QEvent.MouseMove, 300, 100)
    send(a, QEvent.MouseMove, 300, 250)
    a.grab()
    b.grab()
    assert a._shape_cache["layer"] is not None and a._shape_cache["edge"] is not None
    assert b._shape_cache is None or b._shape_cache["layer"] is None, "the other screen makes no full-screen pictures for a line that is not on it"
    send(a, QEvent.MouseButtonRelease, 100, 250)
    send(a, QEvent.MouseButtonPress, 500, 300)  # (a new line begins: one point)
    a.grab()
    assert a._shape_cache is None, "no line any more, no pictures"
    pk.close()


def test_the_line_pictures_follow_a_screen_of_another_scale_and_only_the_box_of_the_line_is_blended(monkeypatch):
    from PySide6.QtGui import QPainter

    import picker as picker_mod

    monkeypatch.setattr(picker_mod._Overlay, "devicePixelRatioF", lambda self: 1.5)
    pk, m = picker()
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 100, 100)
    send(o, QEvent.MouseMove, 300, 100)
    send(o, QEvent.MouseMove, 300, 250)
    blended = []
    real = QPainter.drawImage

    def spy(self, *a):
        if len(a) == 3 and isinstance(a[0], QRectF) and a[1].devicePixelRatio() == 1.5:  # (the line's pictures: target rectangle, picture, source rectangle)
            blended.append((a[0], a[2]))
        return real(self, *a)

    monkeypatch.setattr(QPainter, "drawImage", spy)
    img = o.grab().toImage()
    monkeypatch.setattr(QPainter, "drawImage", real)
    layer = o._shape_cache["layer"]
    assert layer.devicePixelRatio() == 1.5 and layer.width() == int(o.width() * 1.5) and layer.height() == int(o.height() * 1.5)
    assert len(blended) == 2 and all(t.width() < 260 and t.height() < 200 and abs(src.width() - t.width() * 1.5) < 0.01 for t, src in blended), blended
    edge = [img.pixelColor(200, y).getRgb()[:3] for y in (98, 101)]
    assert edge == [(4, 18, 31)] * 2, "the line is where it was drawn, at the screen's scale"
    pk.close()


def test_the_picker_pictures_are_gone_before_whatever_follows_a_pick_may_ask_a_question():
    pk, m = picker()
    seen = []
    pk.picked.connect(lambda r: seen.append([o.isVisible() for o in pk.overlays]))
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 100, 100)
    send(o, QEvent.MouseMove, 300, 100)
    send(o, QEvent.MouseMove, 300, 250)
    send(o, QEvent.MouseButtonRelease, 100, 250)
    assert seen == [[False]], "(a dialog opened by the pick must not sit under the frozen, always-on-top picture)"


def test_the_line_is_blended_on_whole_device_pixels_at_125_percent(monkeypatch):
    from PySide6.QtGui import QPainter
    import picker as picker_mod

    monkeypatch.setattr(picker_mod._Overlay, "devicePixelRatioF", lambda self: 1.25)
    pk, m = picker()
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 101, 103)
    boxes = []
    real = QPainter.drawImage

    def spy(self, *a):
        if len(a) == 3 and isinstance(a[0], QRectF) and a[1].devicePixelRatio() == 1.25:
            boxes.append((a[0], a[2]))
        return real(self, *a)

    monkeypatch.setattr(QPainter, "drawImage", spy)
    for x, y in ((173, 111), (251, 137), (263, 211), (199, 233)):
        send(o, QEvent.MouseMove, x, y)
        o.grab()
    assert boxes
    for target, source in boxes:
        assert all(abs(v - round(v)) < 1e-9 for v in (source.x(), source.y(), source.width(), source.height())), ("the source starts on a whole device pixel", source)
        assert abs(target.x() * 1.25 - source.x()) < 1e-9 and abs(target.width() * 1.25 - source.width()) < 1e-9, "and the target is the same pixels"
    pk.close()

