from conftest import as_static
import safetext
"""a fixed place on the screen for areas of an exact size: "Put it at" in Settings, "Choose on screen", and the plain area way taking that rectangle at once."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QMessageBox

import app as appmod
import store
from conftest import noise_image


# ---- the setting ----
def test_a_place_is_two_whole_numbers_that_may_be_negative():
    assert store.parse_position("100,200") == (100, 200)
    assert store.parse_position(" 100 , 200 ") == (100, 200)
    assert store.parse_position("-1920,-40") == (-1920, -40)
    assert store.parse_position("0,0") == (0, 0)
    for bad in ("", "100", "100,", ",200", "100x200", "100 200", "a,b", "1,2,3", "1.5,2", "--1,2", "1234567,2", "200000,0", None):
        assert store.parse_position(bad) is None, bad


def test_the_fixed_rectangle_needs_both_a_size_and_a_place():
    assert store.fixed_capture_rect({"fixed_capture_size": "300x200", "fixed_capture_position": "10,20"}) == (10, 20, 300, 200)
    assert store.fixed_capture_rect({"fixed_capture_size": "300x200", "fixed_capture_position": ""}) is None
    assert store.fixed_capture_rect({"fixed_capture_size": "", "fixed_capture_position": "10,20"}) is None
    assert store.fixed_capture_rect({"fixed_capture_size": "300x200", "fixed_capture_position": "x"}) is None
    assert store.fixed_capture_rect({}) is None


def test_the_place_is_kept_and_a_wrong_one_is_replaced_by_the_default_on_load(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    assert store.DEFAULT_SETTINGS["fixed_capture_position"] == ""  # (nothing changes until it is set)
    assert store.load_settings()["fixed_capture_position"] == ""
    store.save_settings({**store.DEFAULT_SETTINGS, "fixed_capture_position": "-30,40", "fixed_capture_size": "640x480"})
    got = store.load_settings()
    assert got["fixed_capture_position"] == "-30,40" and got["fixed_capture_size"] == "640x480"
    for bad in ("somewhere", "10x20", 5, ["1", "2"], None):
        store.save_settings({**store.DEFAULT_SETTINGS, "fixed_capture_position": bad})
        assert store.load_settings()["fixed_capture_position"] == "", bad


# ---- the Settings window ----
@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    import hotkeys

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())


@pytest.fixture
def said(monkeypatch):
    out = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: out.append(a[2]), "warning"))
    return out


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


def dialog(ctl):
    return appmod.SettingsDialog(ctl.settings, ctl.hk)


def test_settings_has_a_place_field_beside_the_exact_size_and_it_round_trips(monkeypatch, said):
    ctl = controller(monkeypatch)
    dlg = dialog(ctl)
    assert dlg.fixed_at.text() == "" and dlg.result_settings()["fixed_capture_position"] == ""
    dlg.fixed.setText("640x480"); dlg.fixed_at.setText(" 100 , -20 ")
    got = dlg.result_settings()
    assert got["fixed_capture_size"] == "640x480" and got["fixed_capture_position"] == " 100 , -20 ".strip()
    ctl.settings.update(got)
    assert dialog(ctl).fixed_at.text() == "100 , -20"  # (shown as it was kept)
    form = dlg.layout()
    labels = [form.itemAt(i, QFormLayout.LabelRole).widget().text() for i in range(form.rowCount()) if form.itemAt(i, QFormLayout.LabelRole) is not None]
    assert "Put it at" in labels and "Area captures of an exact size" in labels
    assert labels.index("Put it at") == labels.index("Area captures of an exact size") + 1


def test_ok_says_why_a_wrong_place_or_a_place_without_a_size_is_not_kept(monkeypatch, said):
    ctl = controller(monkeypatch)
    dlg = dialog(ctl)
    dlg.fixed.setText("640x480"); dlg.fixed_at.setText("somewhere")
    dlg.accept()
    assert dlg.result() != QDialog.Accepted and said and "100,200" in said[-1]
    dlg.fixed_at.setText("100,200"); dlg.fixed.setText("")
    n = len(said)
    dlg.accept()
    assert dlg.result() != QDialog.Accepted and len(said) == n + 1 and "size" in said[-1]
    dlg.fixed.setText("640x480")
    dlg.accept()
    assert dlg.result() == QDialog.Accepted
    ctl2 = controller(monkeypatch)
    dlg2 = dialog(ctl2)
    dlg2.fixed_at.setText("")
    dlg2.accept()  # (no place is fine, with or without a size)
    assert dlg2.result() == QDialog.Accepted


def test_choosing_on_screen_hides_the_window_and_the_chosen_area_fills_the_size_and_the_place(monkeypatch, said):
    ctl = controller(monkeypatch)
    dlg = dialog(ctl)
    dlg.show()
    assert not dlg.choosing
    dlg._choose()
    assert dlg.choosing and not dlg.isVisible()
    dlg.take_area(QRect(-1280, 40, 1024, 768))
    assert dlg.fixed.text() == "1024x768" and dlg.fixed_at.text() == "-1280,40"
    got = dlg.result_settings()
    assert store.parse_size(got["fixed_capture_size"]) == (1024, 768) and store.parse_position(got["fixed_capture_position"]) == (-1280, 40)
    dlg.take_area(None)  # (a canceled pick changes nothing)
    assert dlg.fixed.text() == "1024x768" and dlg.fixed_at.text() == "-1280,40"


# ---- choosing on the screen (the picker, run once) ----
def send(o, kind, x, y, button=Qt.LeftButton):
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    QApplication.sendEvent(o, QMouseEvent(kind, QPointF(x, y), o.mapToGlobal(QPointF(x, y)), button if kind != QEvent.MouseMove else Qt.NoButton, held, Qt.NoModifier))


def drive(ctl, action):
    """Runs `action(picker)` as soon as the controller has opened its picker (the choosing waits in its own event loop)."""
    t = QTimer()
    t.setInterval(20)
    t.errors = []  # (a failed check inside the action is kept here, and the picker is canceled so the choosing never waits for ever)

    def poll():
        if ctl.pickers:
            t.stop()
            pk = ctl.pickers[0]
            try:
                action(pk)
            except Exception as e:
                t.errors.append(e)
                pk.model.cancel()
                pk._finish()

    t.timeout.connect(poll)
    t.start()
    return t


def test_the_area_chosen_on_screen_comes_back_in_desktop_pixels(monkeypatch):
    box = QRect(-800, -100, 1600, 600)
    screens = [(QRect(-800, -100, 800, 600), 1.0), (QRect(0, 0, 800, 500), 1.0)]
    ctl = controller(monkeypatch, box=box, screens=screens)

    def drag(pk):
        o = pk.overlays[1]  # the main screen (picture x 800 on)
        assert pk.model.fixed is None and pk.model.allow_whole is False
        send(o, QEvent.MouseButtonPress, 100, 50); send(o, QEvent.MouseMove, 399, 249); send(o, QEvent.MouseButtonRelease, 399, 249); pk.key(Qt.Key_Return)  # (the area waits for Enter: adjusting is the default)

    t = drive(ctl, drag)
    got = ctl.choose_area()
    t.stop()
    assert t.errors == [] and got == QRect(100, 50, 300, 200) and not ctl._busy and ctl.pickers == []


def test_canceling_the_choice_gives_nothing_and_a_busy_controller_does_not_start_one(monkeypatch):
    ctl = controller(monkeypatch)
    t = drive(ctl, lambda pk: pk.key(Qt.Key_Escape))
    assert ctl.choose_area() is None and not ctl._busy
    t.stop()
    ctl._busy = True
    opened = []
    t = drive(ctl, lambda pk: (opened.append(pk), pk.key(Qt.Key_Escape)))  # (if a picker did open, this would show, and cancel it)
    assert ctl.choose_area() is None and opened == []  # (a capture is running: nothing is opened over it)
    t.stop()
    ctl._busy = False


def test_the_settings_window_comes_back_after_the_choice_with_everything_typed_kept_and_ok_saves_it(monkeypatch, said):
    ctl = controller(monkeypatch)
    seen = []
    real_exec = appmod.SettingsDialog.exec

    def fake_exec(self):
        seen.append(self.choosing)
        if len(seen) == 1:  # the first time the person presses "Choose on screen" after typing a wait
            self.delay.setValue(5)
            self._choose()
            return QDialog.Rejected
        self.accept()  # the second time OK is pressed
        return QDialog.Accepted

    monkeypatch.setattr(appmod.SettingsDialog, "exec", fake_exec)

    def drag(pk):
        o = pk.overlays[0]
        send(o, QEvent.MouseButtonPress, 120, 80); send(o, QEvent.MouseMove, 519, 379); send(o, QEvent.MouseButtonRelease, 519, 379); pk.key(Qt.Key_Return)  # (the area waits for Enter: adjusting is the default)

    t = drive(ctl, drag)
    ctl.settings_dialog()
    t.stop()
    assert seen == [False, False]
    assert ctl.settings["fixed_capture_size"] == "400x300" and ctl.settings["fixed_capture_position"] == "120,80" and ctl.settings["delay_seconds"] == 5
    on_disk = store.load_settings()
    assert on_disk["fixed_capture_size"] == "400x300" and on_disk["fixed_capture_position"] == "120,80"
    assert real_exec is not None


def test_the_area_can_be_chosen_again_and_a_canceled_choice_changes_nothing(monkeypatch, said):
    ctl = controller(monkeypatch)
    calls = []

    def fake_exec(self):
        calls.append(1)
        if len(calls) <= 2:  # "Choose on screen" twice in one visit
            self._choose()
            return QDialog.Rejected
        self.accept()
        return QDialog.Accepted

    monkeypatch.setattr(appmod.SettingsDialog, "exec", fake_exec)
    answers = iter([None, QRect(-50, 20, 640, 480)])  # the first is canceled, the second is an area
    monkeypatch.setattr(ctl, "choose_area", lambda: next(answers))
    ctl.settings["fixed_capture_size"] = "100x100"
    ctl.settings_dialog()
    assert len(calls) == 3 and ctl.settings["fixed_capture_size"] == "640x480" and ctl.settings["fixed_capture_position"] == "-50,20"


def test_with_the_real_window_choose_on_screen_steps_aside_and_the_same_window_comes_back_with_everything_typed(monkeypatch, said):
    ctl = controller(monkeypatch)
    stage = []

    def watch():
        modal = QApplication.activeModalWidget()
        if not stage and isinstance(modal, appmod.SettingsDialog):  # the window is up: type a wait, press "Choose on screen"
            stage.append(modal)
            modal.delay.setValue(7)
            modal._choose()
        elif ctl.pickers and len(stage) == 1:  # the picker is up: drag an area
            o = ctl.pickers[0].overlays[0]
            stage.append(1)
            send(o, QEvent.MouseButtonPress, 120, 80); send(o, QEvent.MouseMove, 519, 379); send(o, QEvent.MouseButtonRelease, 519, 379); ctl.pickers[0].key(Qt.Key_Return)  # (the area waits for Enter: adjusting is the default)
        elif len(stage) == 2 and isinstance(modal, appmod.SettingsDialog) and modal.isVisible():  # the same window is back: press OK
            stage.append(2)
            assert modal is stage[0] and modal.fixed.text() == "400x300" and modal.fixed_at.text() == "120,80" and modal.delay.value() == 7
            modal.accept()

    t = QTimer()
    t.setInterval(30)
    t.timeout.connect(watch)
    t.start()
    ctl.settings_dialog()
    t.stop()
    assert len(stage) == 3 and ctl.settings["fixed_capture_size"] == "400x300" and ctl.settings["fixed_capture_position"] == "120,80" and ctl.settings["delay_seconds"] == 7


def test_the_windows_of_sidenote_are_out_of_the_way_while_choosing_and_come_back(monkeypatch):
    ctl = controller(monkeypatch)
    ctl.show_library()
    assert ctl.shell.isVisible()
    states = []
    t = drive(ctl, lambda pk: (states.append(ctl.shell.isVisible() and not ctl.shell.isMinimized()), pk.key(Qt.Key_Escape)))
    ctl.choose_area()
    t.stop()
    assert states == [False] and ctl.shell.isVisible() and not ctl.shell.isMinimized()  # (gone while choosing, back after)
    ctl.shell.close()


# ---- the capture ----
def start(ctl, mode="region", wait=400):
    ctl.start(mode)
    QTest.qWait(wait)
    return ctl.pickers[0] if ctl.pickers else None


def with_place(ctl, size="300x200", place="100,50"):
    ctl.settings["fixed_capture_size"] = size
    ctl.settings["fixed_capture_position"] = place


def test_with_a_size_and_a_place_the_area_way_takes_that_rectangle_at_once_with_no_picker(monkeypatch):
    ctl = controller(monkeypatch)
    with_place(ctl)
    assert start(ctl) is None
    assert len(ctl.editors) == 1 and ctl.pickers == [] and not ctl._busy
    base = ctl.editors[0].canvas.doc.base
    assert base == ctl.state["img"].copy(QRect(100, 50, 300, 200))
    assert ctl.last_capture["mode"] == "region" and ctl.last_capture["rect"] == QRect(100, 50, 300, 200)
    close_all(ctl)
    ctl.state["img"] = noise_image(800, 600, seed=77)  # Repeat takes the same place again
    start(ctl, "repeat")
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(100, 50, 300, 200))
    close_all(ctl)


def test_the_wait_comes_first_and_the_pointer_setting_still_applies_to_this_area(monkeypatch):
    cur = QImage(10, 10, QImage.Format_ARGB32)
    cur.fill(0xFFFF00FF)
    ctl = controller(monkeypatch, cursor=lambda: (cur, QPoint(120, 70)))
    with_place(ctl)
    ctl.settings["delay_seconds"] = 1
    ctl.settings["capture_cursor"] = True
    ctl.start("region")
    QTest.qWait(500)
    assert ctl.editors == [] and ctl._busy  # (still waiting)
    QTest.qWait(1000)
    assert len(ctl.editors) == 1
    assert [i.kind for i in ctl.editors[0].canvas.doc.items] == ["cursor"]  # (the pointer is a mark of its own, as for every way)
    close_all(ctl)


def test_a_rectangle_partly_off_the_screens_is_cut_to_them(monkeypatch):
    ctl = controller(monkeypatch)
    with_place(ctl, "300x200", "700,500")
    start(ctl)
    base = ctl.editors[0].canvas.doc.base
    assert base == ctl.state["img"].copy(QRect(700, 500, 100, 100))
    assert ctl.last_capture["rect"] == QRect(700, 500, 100, 100)
    close_all(ctl)
    with_place(ctl, "300x200", "-100,-50")
    start(ctl)
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(0, 0, 200, 150))
    close_all(ctl)


def test_a_rectangle_with_nothing_on_any_screen_says_so_in_a_plain_sentence_and_takes_nothing(monkeypatch, said):
    ctl = controller(monkeypatch)
    ctl.last_capture = {"mode": "screen", "rect": QRect(0, 0, 5, 5)}
    for place in ("900,700", "-500,-500", "800,0", "0,600"):
        with_place(ctl, "300x200" if place != "-500,-500" else "100x100", place)
        said.clear()
        assert start(ctl) is None
        assert ctl.editors == [] and ctl.pickers == [] and not ctl._busy, place
        assert len(said) == 1 and "not on any screen" in said[0], place
    assert ctl.last_capture == {"mode": "screen", "rect": QRect(0, 0, 5, 5)}  # (nothing was recorded)
    with_place(ctl, "300x200", "100,50")  # and the next capture works
    start(ctl)
    assert len(ctl.editors) == 1
    close_all(ctl)


def test_negative_coordinates_and_a_second_screen_with_an_offset(monkeypatch, said):
    box = QRect(-800, -100, 1600, 600)
    screens = [(QRect(-800, -100, 800, 600), 1.0), (QRect(0, 0, 800, 500), 1.0)]
    ctl = controller(monkeypatch, box=box, screens=screens)
    with_place(ctl, "400x300", "-600,-80")  # wholly on the left screen: picture (200,20)
    start(ctl)
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(200, 20, 400, 300))
    assert ctl.last_capture["rect"] == QRect(-600, -80, 400, 300)
    close_all(ctl)
    with_place(ctl, "300x200", "100,100")  # wholly on the main screen: picture (900,200)
    start(ctl)
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(900, 200, 300, 200))
    close_all(ctl)
    with_place(ctl, "300x200", "700,450")  # off the main screen's right and bottom edges
    start(ctl)
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(1500, 550, 100, 50))
    close_all(ctl)
    with_place(ctl, "300x200", "-900,-150")  # off the left screen's top left
    start(ctl)
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(0, 0, 200, 150))
    close_all(ctl)


def test_a_rectangle_over_two_screens_keeps_both_parts_with_the_gap_transparent_and_repeats(monkeypatch, said):
    box = QRect(0, 0, 1400, 600)
    screens = [(QRect(0, 0, 600, 600), 1.0), (QRect(800, 0, 600, 400), 1.0)]  # a gap of 200 pixels between them
    ctl = controller(monkeypatch, box=box, screens=screens)
    with_place(ctl, "400x100", "500,100")  # 100 pixels on the first screen, 100 on the second
    start(ctl)
    base = ctl.editors[0].canvas.doc.base
    src = ctl.state["img"]
    assert base.size() == QSize(400, 100) and ctl.last_capture["mode"] == "multiarea"  # (500..599 on the first screen, 800..899 on the second)
    assert base.pixel(0, 0) == src.pixel(500, 100) and base.pixel(99, 99) == src.pixel(599, 199)
    assert base.pixel(300, 0) == src.pixel(800, 100) and base.pixel(399, 99) == src.pixel(899, 199)
    assert (base.pixel(150, 50) >> 24) == 0 and (base.pixel(250, 50) >> 24) == 0  # the gap
    close_all(ctl)
    ctl.state["img"] = noise_image(1400, 600, seed=3)
    start(ctl, "repeat")
    assert ctl.editors[0].canvas.doc.base.pixel(300, 0) == ctl.state["img"].pixel(800, 100)
    close_all(ctl)


def test_only_a_size_behaves_as_before_a_click_takes_that_size_and_only_a_place_does_nothing(monkeypatch):
    ctl = controller(monkeypatch)
    ctl.settings["fixed_capture_size"] = "300x200"
    pk = start(ctl)
    assert pk is not None and pk.model.fixed == (300, 200)
    o = pk.overlays[0]
    send(o, QEvent.MouseButtonPress, 50, 60); send(o, QEvent.MouseButtonRelease, 50, 60)
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"].copy(QRect(50, 60, 300, 200))
    close_all(ctl)
    ctl2 = controller(monkeypatch)
    ctl2.settings["fixed_capture_position"] = "100,50"  # (a place alone is not used)
    pk = start(ctl2)
    assert pk is not None and pk.model.fixed is None
    pk.model.cancel(); pk._finish()


def test_the_other_ways_are_not_moved_to_the_place(monkeypatch):
    ctl = controller(monkeypatch)
    with_place(ctl)
    for mode, fixed in (("record", (300, 200)), ("text", None), ("window", None), ("multiarea", None), ("freehand", None)):
        pk = start(ctl, mode)
        assert pk is not None and pk.model.fixed == fixed, mode  # (a recording still opens its picker with the exact size, as before)
        pk.model.cancel(); pk._finish()
    start(ctl, "screen")
    assert ctl.editors[0].canvas.doc.base == ctl.state["img"]  # the whole screen, as ever
    close_all(ctl)


def test_the_hotkey_the_tray_a_preset_and_the_capture_window_all_take_the_rectangle(monkeypatch):
    import presets
    from capturewindow import CaptureWindow

    ctl = controller(monkeypatch)
    with_place(ctl)
    want = ctl.state["img"].copy(QRect(100, 50, 300, 200))
    ctl._hotkey("region", True)  # the hotkey
    QTest.qWait(400)
    assert ctl.editors[0].canvas.doc.base == want
    close_all(ctl)
    ctl._hotkey("region", False)  # the tray menu
    QTest.qWait(400)
    assert ctl.editors[0].canvas.doc.base == want
    close_all(ctl)
    ctl.settings["presets"] = [{**presets.blank(1), "mode": "region", "effects": ["border"]}]
    ctl._hotkey("preset1", True)  # a preset (its border went on: 2 pixels a side)
    QTest.qWait(400)
    assert ctl.editors[0].canvas.doc.base.size() == QSize(304, 204)
    close_all(ctl)
    ctl.settings["presets"] = []
    win = CaptureWindow(ctl)  # the capture window's Area way
    win.show()
    win.selection.setCurrentIndex(win.selection.findData("region"))
    win.action.button.click()
    QTest.qWait(600)
    assert ctl.editors and ctl.editors[0].canvas.doc.base == want
    close_all(ctl)
    win.close()


def test_choosing_on_screen_has_its_own_hint_and_follows_adjusting(monkeypatch):
    import picker as pickermod

    ctl = controller(monkeypatch)
    seen = []
    t = drive(ctl, lambda pk: (seen.append(pickermod.hint_text(pk.model)), pk.key(Qt.Key_Escape)))
    ctl.choose_area()
    t.stop()
    assert seen and "capture each time" in seen[0] and "press Enter" in seen[0] and "read the words" not in seen[0]
    ctl.settings["adjust_area"] = False
    t = drive(ctl, lambda pk: (seen.append(pickermod.hint_text(pk.model)), pk.key(Qt.Key_Escape)))
    ctl.choose_area()
    t.stop()
    assert "press Enter" not in seen[-1] and "capture each time" in seen[-1]
