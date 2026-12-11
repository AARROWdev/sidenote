from conftest import as_static
import safetext
"""several areas in one capture ("multiarea"): the pure picture-making, the picker's choosing, the overlay and the controller flow."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

import app as appmod
import shapes
import store
from conftest import noise_image
from picker import Picker, PickerModel

SIZE = QSize(800, 600)


# ---- the picture made from the areas (no screen) ----
def test_the_picture_is_the_box_round_the_areas_with_only_their_pixels_and_the_rest_transparent():
    src = noise_image(300, 200, seed=3)
    a, b = QRect(10, 20, 30, 40), QRect(100, 120, 50, 20)
    out = shapes.compose_areas(src, [a, b])
    assert out.size() == QSize(140, 120) and out.format() == QImage.Format_ARGB32  # from (10,20) to (150,140)
    inside = 0
    for y in range(out.height()):
        for x in range(out.width()):
            pt = QPoint(x + 10, y + 20)
            if a.contains(pt) or b.contains(pt):
                assert out.pixel(x, y) == src.pixel(pt.x(), pt.y()), (x, y)
                inside += 1
            else:
                assert (out.pixel(x, y) >> 24) == 0, (x, y)  # transparent
    assert inside == 30 * 40 + 50 * 20


def test_overlapping_areas_use_their_union_once():
    src = noise_image(100, 100, seed=4)
    out = shapes.compose_areas(src, [QRect(10, 10, 40, 40), QRect(30, 30, 40, 40)])
    assert out.size() == QSize(60, 60)
    assert out.pixel(25, 25) == src.pixel(35, 35) and (out.pixel(45, 45) >> 24) == 255  # in both
    assert (out.pixel(55, 5) >> 24) == 0 and (out.pixel(5, 55) >> 24) == 0  # in the box, in neither


def test_a_part_off_the_picture_is_cut_and_areas_with_nothing_on_it_are_dropped():
    src = noise_image(100, 80, seed=5)
    out = shapes.compose_areas(src, [QRect(-20, -10, 50, 40), QRect(500, 500, 10, 10)])
    assert out.size() == QSize(30, 30) and out.pixel(0, 0) == src.pixel(0, 0) and out.pixel(29, 29) == src.pixel(29, 29)
    assert shapes.compose_areas(src, [QRect(500, 500, 10, 10)]) is None
    assert shapes.compose_areas(src, []) is None


def test_bounds_of_nothing_and_of_several():
    assert shapes.bounds_of([]).isNull()
    assert shapes.bounds_of([QRect(5, 5, 10, 10), QRect(0, 20, 3, 3)]) == QRect(0, 5, 15, 18)


# ---- the choosing (model) ----
def drag(m, a, b):
    m.press(QPoint(*a)); m.hover(QPoint(*b)); m.release(QPoint(*b))


def test_every_drag_adds_an_area_that_stays_and_nothing_is_taken_until_enter():
    m = PickerModel(SIZE, "multiarea")
    drag(m, (10, 10), (59, 39))
    drag(m, (100, 100), (199, 199))
    assert m.areas == [QRect(10, 10, 50, 30), QRect(100, 100, 100, 100)] and m.result is None
    assert m.current() is None  # (nothing is being dragged now)
    m.press(QPoint(300, 300)); m.hover(QPoint(340, 330))
    assert m.current() == QRect(300, 300, 41, 31)  # the one being dragged shows


def test_a_click_inside_an_area_removes_it_and_a_click_outside_or_a_tiny_drag_outside_does_nothing():
    m = PickerModel(SIZE, "multiarea")
    drag(m, (10, 10), (59, 59)); drag(m, (100, 100), (159, 159)); drag(m, (200, 200), (259, 259))
    drag(m, (400, 400), (400, 400))  # outside every area
    drag(m, (400, 400), (401, 401))
    assert len(m.areas) == 3
    drag(m, (120, 120), (121, 121))  # a click (a wobble of a pixel) inside the second
    assert m.areas == [QRect(10, 10, 50, 50), QRect(200, 200, 60, 60)]  # the others are numbered 1 and 2 now


def test_a_drag_that_starts_inside_an_area_adds_an_overlapping_one_and_a_click_on_both_removes_the_last_drawn():
    m = PickerModel(SIZE, "multiarea")
    drag(m, (10, 10), (109, 109))
    drag(m, (60, 60), (159, 159))
    assert len(m.areas) == 2 and m.areas[0].intersects(m.areas[1])
    drag(m, (80, 80), (80, 80))  # in both: the one drawn last goes
    assert m.areas == [QRect(10, 10, 100, 100)]
    assert m.area_at(QPoint(20, 20)) == 0 and m.area_at(QPoint(300, 300)) is None


def test_at_most_twelve_areas_and_the_next_one_says_why():
    m = PickerModel(SIZE, "multiarea")
    for i in range(shapes.MAX_AREAS):
        drag(m, (10 + i * 40, 10), (40 + i * 40, 40))
    assert len(m.areas) == 12 and m.note == ""
    drag(m, (10, 100), (80, 160))
    assert len(m.areas) == 12 and "12" in m.note and "remove" in m.note
    drag(m, (15, 15), (15, 15))  # one goes: there is room again, and the sentence is gone with the next press
    assert len(m.areas) == 11
    drag(m, (10, 100), (80, 160))
    assert len(m.areas) == 12 and m.note == ""


def test_enter_takes_the_areas_as_the_box_round_them_and_with_none_it_takes_nothing_not_the_desktop():
    img = QImage(400, 300, QImage.Format_ARGB32)
    m = PickerModel(img.size(), "multiarea")
    pk = Picker(img, m, [(QRect(0, 0, 400, 300), 1.0)])
    got = []
    pk.picked.connect(got.append)
    pk.key(Qt.Key_Return)
    assert m.result is None and got == [] and m.note and not m.canceled  # (the desktop is not taken)
    drag(m, (10, 20), (49, 59)); drag(m, (200, 100), (299, 199))
    pk.key(Qt.Key_Return)
    assert got == [QRect(10, 20, 290, 180)] and m.result == QRect(10, 20, 290, 180)


def test_escape_cancels_and_the_areas_are_not_taken():
    img = QImage(400, 300, QImage.Format_ARGB32)
    m = PickerModel(img.size(), "multiarea")
    pk = Picker(img, m, [(QRect(0, 0, 400, 300), 1.0)])
    gone = []
    pk.canceled.connect(lambda: gone.append(1))
    drag(m, (10, 20), (49, 59))
    pk.key(Qt.Key_Escape)
    assert m.canceled and m.result is None and gone == [1]


# ---- the overlay, through Qt's own dispatch ----
def send(o, kind, x, y, button=Qt.LeftButton):
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    QApplication.sendEvent(o, QMouseEvent(kind, QPointF(x, y), o.mapToGlobal(QPointF(x, y)), button if kind != QEvent.MouseMove else Qt.NoButton, held, Qt.NoModifier))


def mouse_drag(o, a, b):
    send(o, QEvent.MouseButtonPress, *a)
    send(o, QEvent.MouseMove, *b)
    send(o, QEvent.MouseButtonRelease, *b)


def picker(w=900, h=400, screens=None, origin=QPoint(0, 0), size=None):
    img = QImage(size or QSize(w, h), QImage.Format_ARGB32)
    img.fill(0xFF202020)
    m = PickerModel(img.size(), "multiarea")
    pk = Picker(img, m, screens or [(QRect(0, 0, w, h), 1.0)], origin)
    pk.show()
    return pk, m


def test_areas_stay_outlined_and_numbered_on_the_overlay_and_are_undimmed():
    pk, m = picker()
    o = pk.overlays[0]
    mouse_drag(o, (50, 100), (199, 199))
    mouse_drag(o, (400, 150), (599, 299))
    assert len(m.areas) == 2 and m.result is None
    shot = o.grab().toImage()
    for r in m.areas:  # a blue outline round each
        assert shot.pixelColor(r.left() + 60, r.top()).name() == "#2f9bff" or shot.pixelColor(r.left() + 60, r.top() + 1).name() == "#2f9bff"
    assert shot.pixelColor(100, 150).name() == "#202020"  # inside: as the picture is
    assert shot.pixelColor(300, 150).name() == "#111111"  # outside: dimmed
    assert shot.pixelColor(500, 200).name() == "#202020"
    badges = []
    for r in m.areas:  # a numbered badge at each one's top left: its fill, and the digit's dark pixels
        crop = shot.copy(QRect(r.left() + 2, r.top() + 2, 24, 17))
        assert crop.pixelColor(1, 1).name() == "#2f9bff"
        badges.append(crop)
        assert sum(1 for y in range(crop.height()) for x in range(crop.width()) if crop.pixelColor(x, y).lightness() < 90) > 8, "the digit is drawn"
    pk.close()


def test_the_areas_are_numbered_in_the_order_they_were_drawn_and_the_numbers_close_up_after_a_removal(monkeypatch):
    from PySide6.QtGui import QPainter

    drawn = []
    real = QPainter.drawText

    def spy(self, *a):
        drawn.append(a[-1] if isinstance(a[-1], str) else a[-1])
        return real(self, *a)

    pk, m = picker()
    o = pk.overlays[0]
    for i in range(3):
        mouse_drag(o, (20 + i * 120, 100), (100 + i * 120, 180))
    monkeypatch.setattr(QPainter, "drawText", spy)
    o.grab()
    assert [t for t in drawn if t in ("1", "2", "3", "4")] == ["1", "2", "3"]
    send(o, QEvent.MouseButtonPress, 150, 140); send(o, QEvent.MouseButtonRelease, 150, 140)  # the second one goes
    drawn.clear()
    o.grab()
    assert [t for t in drawn if t in ("1", "2", "3", "4")] == ["1", "2"]
    pk.close()


def test_a_badge_grows_with_the_digits_of_its_number():
    pk, m = picker(w=1500)
    o = pk.overlays[0]
    for i in range(10):
        mouse_drag(o, (10 + i * 140, 100), (140 + i * 140, 180))
    shot = o.grab().toImage()

    def badge_width(r):
        n = 0
        while shot.pixelColor(r.left() + 2 + n, r.top() + 3).name() == "#2f9bff":
            n += 1
        return n

    assert badge_width(m.areas[9]) > badge_width(m.areas[0]) > 8  # "10" is wider than "1"
    pk.close()


def test_the_magnifier_follows_the_pointer_in_this_way_too():
    pk, m = picker()
    o = pk.overlays[0]
    send(o, QEvent.MouseMove, 200, 200)
    shot = o.grab().toImage()
    assert shot.pixelColor(240, 240).name() == "#202020"  # inside the magnifier (22 pixels right and down of the pointer): not dimmed
    assert shot.pixelColor(400, 300).name() == "#111111"
    pk.close()


def test_the_bar_counts_the_areas_and_its_buttons_take_or_cancel():
    pk, m = picker()
    o = pk.overlays[0]
    assert not o.done_bar.isVisible()
    mouse_drag(o, (50, 100), (199, 199))
    assert o.done_bar.isVisible() and o.done_bar.count.text() == "1 area"
    mouse_drag(o, (400, 100), (499, 199))
    assert o.done_bar.count.text() == "2 areas" and o.rect().contains(o.done_bar.geometry())
    got = []
    pk.picked.connect(got.append)
    done = next(b for b in o.done_bar.findChildren(QPushButton) if b.text() == "Done")
    QTest.mouseClick(done, Qt.LeftButton)
    assert got == [QRect(50, 100, 450, 100)]
    pk2, m2 = picker()
    o2 = pk2.overlays[0]
    mouse_drag(o2, (50, 100), (199, 199))
    cancel = next(b for b in o2.done_bar.findChildren(QPushButton) if b.text() == "Cancel")
    QTest.mouseClick(cancel, Qt.LeftButton)
    assert m2.canceled and m2.result is None


def test_a_click_on_the_bar_does_not_start_an_area_and_removing_the_last_area_hides_the_bar():
    pk, m = picker()
    o = pk.overlays[0]
    mouse_drag(o, (50, 100), (199, 199))
    b = o.done_bar.geometry()
    QTest.mouseClick(o.done_bar, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))  # its padding
    assert len(m.areas) == 1 and m.start is None
    send(o, QEvent.MouseButtonPress, 100, 150); send(o, QEvent.MouseButtonRelease, 100, 150)  # a click inside the area
    assert m.areas == [] and not o.done_bar.isVisible() and b.width() > 0
    pk.close()


def test_a_right_click_cancels_and_the_hint_and_the_note_are_painted():
    pk, m = picker()
    o = pk.overlays[0]
    for i in range(13):
        mouse_drag(o, (10 + i * 60, 50), (50 + i * 60, 90))
    assert len(m.areas) == 12 and m.note
    with_note = o.grab().toImage()
    m.note = ""
    assert o.grab().toImage() != with_note  # (the sentence under the hint is painted)
    send(o, QEvent.MouseButtonPress, 300, 300, Qt.RightButton)
    assert m.canceled
    pk.close()


def test_a_drag_stays_on_the_screen_it_started_on_and_the_bar_is_on_the_screen_of_the_last_area():
    two = [(QRect(0, 0, 800, 400), 1.0), (QRect(800, 0, 800, 400), 1.0)]
    pk, m = picker(screens=two, size=QSize(1600, 400))
    a, b = pk.overlays
    mouse_drag(a, (700, 50), (1200, 150))  # leaves the first screen: kept on it
    assert m.areas == [QRect(700, 50, 100, 101)]
    mouse_drag(b, (100, 100), (300, 200))
    assert m.areas[1] == QRect(900, 100, 201, 101)
    assert b.done_bar.isVisible() and not a.done_bar.isVisible() and b.done_bar.count.text() == "2 areas"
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


def start(ctl, mode="multiarea"):
    ctl.start(mode)
    QTest.qWait(400)
    return ctl.pickers[0] if ctl.pickers else None


def test_several_areas_become_one_picture_with_the_rest_transparent_in_the_editor(monkeypatch):
    ctl = controller(monkeypatch)
    pk = start(ctl)
    assert pk.model.mode == "multiarea" and pk.model.fixed is None
    o = pk.overlays[0]
    mouse_drag(o, (100, 50), (199, 99))
    mouse_drag(o, (400, 300), (459, 379))
    pk.key(Qt.Key_Return)
    assert len(ctl.editors) == 1 and ctl.pickers == [] and not ctl._busy
    base = ctl.editors[0].canvas.doc.base
    src = ctl.state["img"]
    assert base.size() == QSize(360, 330)  # (100,50) to (459,379)
    assert base.pixel(0, 0) == src.pixel(100, 50) and base.pixel(99, 49) == src.pixel(199, 99)
    assert base.pixel(300, 250) == src.pixel(400, 300) and base.pixel(359, 329) == src.pixel(459, 379)
    assert (base.pixel(150, 20) >> 24) == 0 and (base.pixel(0, 329) >> 24) == 0 and (base.pixel(200, 100) >> 24) == 0
    close_all(ctl)


def test_canceling_keeps_nothing_and_the_next_capture_can_start(monkeypatch):
    ctl = controller(monkeypatch)
    pk = start(ctl)
    mouse_drag(pk.overlays[0], (100, 50), (199, 99))
    pk.key(Qt.Key_Escape)
    assert ctl.editors == [] and ctl.pickers == [] and not ctl._busy
    pk = start(ctl)
    pk.model.cancel(); pk._finish()


def test_the_pointer_setting_does_not_draw_a_pointer_into_this_picture_nor_into_its_repeat(monkeypatch):
    cur = QImage(10, 10, QImage.Format_ARGB32)
    cur.fill(0xFFFF00FF)
    ctl = controller(monkeypatch, cursor=lambda: (cur, QPoint(120, 60)))
    ctl.settings["capture_cursor"] = True
    pk = start(ctl)
    mouse_drag(pk.overlays[0], (100, 50), (199, 99))
    pk.key(Qt.Key_Return)
    base = ctl.editors[0].canvas.doc.base
    assert base.pixel(25, 15) == ctl.state["img"].pixel(125, 65)  # where the pointer was: the screen, not the pointer
    start(ctl, "repeat")
    assert ctl.editors[-1].canvas.doc.base.pixel(25, 15) == ctl.state["img"].pixel(125, 65)
    close_all(ctl)
    ctl.settings["capture_cursor"] = True  # (the plain area way still draws it)
    pk = start(ctl, "region")
    mouse_drag(pk.overlays[0], (100, 50), (199, 99))
    pk.key(Qt.Key_Return)  # (an area waits for Enter now)
    doc = ctl.editors[0].canvas.doc
    assert [i.kind for i in doc.items] == ["cursor"] and doc.base.pixel(25, 15) == ctl.state["img"].pixel(125, 65)  # (the plain area way still gets the pointer, as a mark of its own)
    close_all(ctl)


def test_repeat_takes_the_same_areas_again_from_the_new_screen_picture(monkeypatch):
    ctl = controller(monkeypatch)
    pk = start(ctl)
    mouse_drag(pk.overlays[0], (100, 50), (199, 99))
    mouse_drag(pk.overlays[0], (300, 200), (349, 249))
    pk.key(Qt.Key_Return)
    assert ctl.last_capture["mode"] == "multiarea" and ctl.last_capture["areas"] == [QRect(100, 50, 100, 50), QRect(300, 200, 50, 50)]
    close_all(ctl)
    ctl.state["img"] = noise_image(800, 600, seed=99)  # the screen has changed
    start(ctl, "repeat")
    base = ctl.editors[0].canvas.doc.base
    assert base.size() == QSize(250, 200)
    assert base.pixel(0, 0) == ctl.state["img"].pixel(100, 50) and base.pixel(249, 199) == ctl.state["img"].pixel(349, 249)
    assert (base.pixel(150, 20) >> 24) == 0
    close_all(ctl)


def test_negative_desktop_coordinates_and_a_second_screen_with_an_offset(monkeypatch):
    box = QRect(-800, -100, 1600, 600)  # a screen to the left of and above the main one
    screens = [(QRect(-800, -100, 800, 600), 1.0), (QRect(0, 0, 800, 500), 1.0)]
    ctl = controller(monkeypatch, box=box, screens=screens)
    pk = start(ctl)
    left, right = pk.overlays
    assert left.img_rect == QRect(0, 0, 800, 600) and right.img_rect == QRect(800, 100, 800, 500)
    mouse_drag(left, (10, 20), (109, 69))  # picture (10,20)..(109,69): desktop (-790,-80)..
    mouse_drag(right, (300, 100), (399, 199))  # picture (1100,200)..(1199,299)
    pk.key(Qt.Key_Return)
    assert ctl.last_capture["areas"] == [QRect(-790, -80, 100, 50), QRect(300, 100, 100, 100)]
    base = ctl.editors[0].canvas.doc.base
    src = ctl.state["img"]
    assert base.size() == QSize(1190, 280)  # picture x 10..1199, y 20..299
    assert base.pixel(0, 0) == src.pixel(10, 20) and base.pixel(99, 49) == src.pixel(109, 69)
    assert base.pixel(1090, 180) == src.pixel(1100, 200) and base.pixel(1189, 279) == src.pixel(1199, 299)
    assert (base.pixel(500, 100) >> 24) == 0  # between the screens: nothing
    close_all(ctl)
    ctl.state["img"] = noise_image(1600, 600, seed=100)
    start(ctl, "repeat")  # desktop coordinates map back through the negative origin
    again = ctl.editors[0].canvas.doc.base
    assert again.size() == QSize(1190, 280) and again.pixel(0, 0) == ctl.state["img"].pixel(10, 20)
    assert again.pixel(1090, 180) == ctl.state["img"].pixel(1100, 200)
    close_all(ctl)


def test_repeat_with_areas_that_are_no_longer_on_any_screen_says_so_and_takes_nothing(monkeypatch):
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    ctl = controller(monkeypatch)
    ctl.last_capture = {"mode": "multiarea", "rect": QRect(3000, 3000, 20, 20), "hwnd": 0, "areas": [QRect(3000, 3000, 20, 20)]}
    start(ctl, "repeat")
    assert ctl.editors == [] and said and "no longer" in said[0] and not ctl._busy


def test_a_preset_for_several_areas_sends_the_picture_where_it_says(monkeypatch):
    import presets

    ctl = controller(monkeypatch)
    ctl.settings["presets"] = [{**presets.blank(1), "mode": "multiarea", "output": "clipboard", "effects": ["border"]}]
    assert presets.clean_list(ctl.settings["presets"])[0]["mode"] == "multiarea"
    ctl.start("multiarea", ctl.settings["presets"][0])
    QTest.qWait(400)
    pk = ctl.pickers[0]
    mouse_drag(pk.overlays[0], (100, 50), (199, 99))
    pk.key(Qt.Key_Return)
    assert ctl.editors == [] and ctl.last_sent == "Copied to the clipboard."
    from PySide6.QtGui import QGuiApplication

    clip = QGuiApplication.clipboard().image()
    assert clip.width() == 100 + 4 and clip.height() == 50 + 4  # the border (2 pixels a side) went on
    close_all(ctl)


def test_the_new_way_is_in_every_table_with_its_hotkeys():
    import capturewindow
    import hotkeys

    assert "multiarea" in dict(appmod.ACTIONS) and "multiarea" in store.IMAGE_LAUNCH and "multiarea" in dict(__import__("presets").MODES)
    assert capturewindow.WAY_LABELS["multiarea"] == "Several areas" and capturewindow.CAPS["multiarea"][1] is None
    assert store.DEFAULT_SETTINGS["hotkeys"]["multiarea"] == "Ctrl+Alt+F5" and store.FALLBACK_HOTKEYS["multiarea"] == "Alt+Shift+F5"
    for spec in ("Ctrl+Alt+F5", "Alt+Shift+F5"):
        hotkeys.parse(spec)  # both can be held
    assert "multiarea" in capturewindow.IMAGE_WAYS


def test_the_adjusting_setting_does_not_touch_this_way_and_the_plain_area_way_still_adjusts(monkeypatch):
    ctl = controller(monkeypatch)
    ctl.settings["adjust_area"] = True
    pk = start(ctl)
    assert pk.model.adjust is False and pk.overlays[0].bar is None
    pk.model.cancel(); pk._finish()
    pk = start(ctl, "region")
    assert pk.model.adjust is True
    pk.model.cancel(); pk._finish()


def test_the_hotkey_and_the_tray_start_the_way(monkeypatch):
    ctl = controller(monkeypatch)
    assert ("multiarea", "Capture several areas as one picture") in ctl.all_actions()
    ctl._hotkey("multiarea", False)
    QTest.qWait(400)
    assert len(ctl.pickers) == 1 and ctl.pickers[0].model.mode == "multiarea"
    ctl.pickers[0].model.cancel(); ctl.pickers[0]._finish()


def test_where_two_areas_overlap_the_picture_is_not_dimmed():
    pk, m = picker()
    o = pk.overlays[0]
    mouse_drag(o, (100, 100), (299, 249))
    mouse_drag(o, (200, 150), (399, 299))
    assert len(m.areas) == 2
    shot = o.grab().toImage()
    assert shot.pixelColor(250, 200).name() == "#202020", "the overlap is in both: as the picture is"
    assert shot.pixelColor(150, 120).name() == "#202020" and shot.pixelColor(350, 280).name() == "#202020"
    assert shot.pixelColor(700, 100).name() == "#111111"
    pk.close()


GAPPED = [(QRect(0, 0, 800, 400), 1.0), (QRect(800, 0, 800, 300), 1.0)]  # the second screen is shorter: below it is no screen


def test_repeat_of_areas_partly_over_a_gap_between_the_screens_is_transparent_there(monkeypatch):
    box = QRect(0, 0, 1600, 400)
    ctl = controller(monkeypatch, box=box, screens=GAPPED)
    ctl.state["img"] = noise_image(1600, 400, seed=62)  # (the fake grab has picture in the gap too)
    ctl.last_capture = {"mode": "multiarea", "rect": QRect(850, 250, 150, 100), "hwnd": 0, "areas": [QRect(850, 250, 150, 100)]}
    start(ctl, "repeat")
    base = ctl.editors[0].canvas.doc.base
    assert base.size() == QSize(150, 100)
    assert base.pixel(10, 10) == ctl.state["img"].pixel(860, 260) and (base.pixel(10, 10) >> 24) == 255
    assert (base.pixel(10, 80) >> 24) == 0 and (base.pixel(140, 90) >> 24) == 0, "(over the gap: nothing, not the picture there)"
    close_all(ctl)


def test_repeat_of_areas_wholly_over_the_gap_says_they_are_no_longer_on_any_screen(monkeypatch):
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    ctl = controller(monkeypatch, box=QRect(0, 0, 1600, 400), screens=GAPPED)
    ctl.last_capture = {"mode": "multiarea", "rect": QRect(850, 320, 150, 60), "hwnd": 0, "areas": [QRect(850, 320, 150, 60)]}
    start(ctl, "repeat")
    assert ctl.editors == [] and said and "no longer" in said[0] and not ctl._busy
