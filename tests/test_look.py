"""The dusk look in Sidenote: the setting, the picker in Settings, the live change, the capture window's palette and the widths (Inter is wider)."""
import json
import os
import re

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QToolButton, QWidget

import app as appmod
import bluebird_style as bb
import skin
import store

FAKE = QImage(64, 48, QImage.Format_ARGB32)
FAKE.fill(0xFF204060)


@pytest.fixture(autouse=True)
def plain_look_afterwards():
    """Whatever a test does to the application's look is undone: the other tests run on the plain style."""
    yield
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet("")
        app.setPalette(app.style().standardPalette())
    bb.set_palette(None)


def make_controller():
    return appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False)


def write_settings(**kw):
    os.makedirs(store.home(), exist_ok=True)
    with open(os.path.join(store.home(), "settings.json"), "w", encoding="utf-8") as f:
        json.dump(kw, f)


def test_the_look_is_soft_dusk_until_one_is_chosen_and_a_bad_number_is_the_default():
    assert store.load_settings()["theme"] == 1
    for bad in (0, 21, -3, "7", 7.0, True, None, [2]):
        write_settings(theme=bad)
        assert store.load_settings()["theme"] == 1, bad
    write_settings(theme=12)
    assert store.load_settings()["theme"] == 12


def test_the_picker_lists_all_twenty_by_number_and_name_each_with_its_gradient():
    QApplication.instance() or QApplication([])
    ctl = make_controller()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    assert dlg.look.count() == 20
    assert [dlg.look.itemText(i) for i in range(20)] == [f"{i:02d}  {n}" for i, n in enumerate(skin.names(), 1)]
    assert all(not dlg.look.itemIcon(i).isNull() for i in range(20))
    assert dlg.look.currentIndex() == 0  # soft dusk
    assert dlg.look.accessibleName() == "Look"


def test_choosing_a_look_changes_every_window_at_once_and_is_kept():
    app = QApplication.instance() or QApplication([])
    ctl = make_controller()
    ctl.show_library()
    ctl.show_capture_window()
    appmod.apply_look(1)
    before = app.styleSheet()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, ctl.library)
    dlg.look_chosen.connect(ctl.set_look)
    dlg.look.setCurrentIndex(6)
    dlg.look.activated.emit(6)  # the person chose number 7, Aurora
    assert app.styleSheet() == before  # (not yet: the application is restyled when the choosing pauses)
    dlg.send_look()
    t = skin.theme(7)
    assert app.styleSheet() != before and t["accent"] in app.styleSheet() and t["bg"][0] in app.styleSheet()
    assert ctl.settings["theme"] == 7 and store.load_settings()["theme"] == 7  # kept
    assert bb.P.orange == t["accent"] and t["accent"] in ctl.capture_window.styleSheet()  # the capture window follows
    assert app.palette().color(app.palette().ColorRole.Window).name() == t["base_solid"]


def test_the_capture_window_is_the_bluebird_standard_until_a_look_is_applied():
    assert bb.P.orange == bb.ORANGE and bb.P.navy == bb.NAVY and bb.P.panel == bb.WHITE


@pytest.mark.parametrize("n", range(1, 21))
def test_the_capture_window_colors_of_every_preset_are_readable(n):
    t = skin.theme(n)
    c = bb.palette_from_theme(t)
    panel = c["panel"]
    stops = t["bg"]
    assert skin.ratio("#ffffff", c["blue"]) >= 4.5  # the letters on a button
    assert skin.ratio(c["navy"], panel) >= 4.5  # the letters on a drop-down list or a menu
    for stop in stops:  # the letters on the window and on the rail and footer (glass over the gradient)
        assert skin.ratio(c["navy"], stop) >= 4.5
        assert skin.ratio(c["navy"], skin.blend(c["sky"], stop)) >= 4.5
    assert skin.ratio(c["on_action"], c["orange"]) >= 4.5  # CAPTURE on the big button
    assert skin.ratio(c["on_action"], c["orange_hover"]) >= 4.5
    assert skin.ratio(c["teal"], panel) >= 3  # a switch that is on is a shape: 3 is what a shape needs
    assert skin.ratio(c["orange"], stops[1]) >= 3  # the big round button stands out from the window
    assert skin.ratio(c["navy"], c["tab_on"]) >= 4.5 and skin.ratio(c["navy"], c["tab_hover"]) >= 4.5  # the name on the chosen tab of the rail (a solid face)
    assert skin.ratio(c["stripe"], c["tab_on"]) >= 4.5 and skin.ratio(c["stripe"], c["tab_hover"]) >= 4.5  # its stripe and the focus ring are seen on it
    for stop in skin.spots(stops, t["corner"]):  # the words on the footer (a panel over the whole gradient, the glow too)
        assert skin.ratio(c["navy"], skin.blend(t["pane"], stop)) >= 4.5


def test_no_button_is_cut_off_in_the_library_at_its_smallest_width():
    """Inter is wider than the type before it: the thirteen buttons of one row needed 1649 px. In two rows the window is narrow again and every
    button has the width its words need."""
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    ctl = make_controller()
    ctl.show_library()
    lib = ctl.library
    lib.resize(lib.minimumSizeHint())
    QTest.qWait(50)
    assert lib.minimumSizeHint().width() <= 1000
    for b in lib.findChildren(QPushButton) + lib.findChildren(QToolButton):
        if b.isVisible() and b.text():
            assert b.width() >= b.sizeHint().width(), (b.text(), b.width(), b.sizeHint().width())


def test_no_label_of_the_capture_window_is_cut_off_at_its_smallest_size():
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    ctl = make_controller()
    ctl.show_capture_window()
    w = ctl.capture_window
    w.setMinimumSize(0, 0)
    w.resize(w.minimumSizeHint())
    QTest.qWait(50)
    for lab in w.findChildren(QLabel):
        if lab.isVisible() and lab.text() and not lab.wordWrap():
            assert lab.width() >= lab.fontMetrics().horizontalAdvance(lab.text()), (lab.text(), lab.width())


@pytest.mark.parametrize("width", (760, 800, 920))
def test_no_label_of_the_capture_window_is_cut_off_at_the_sizes_a_small_screen_gives_it(width):
    """"Wait before capturing" was cut to "Wait before captur" at the 760 px an 800-px screen allows. The window really is that wide here (the layout
    itself fits in it: it is not held at a wider minimum, which hid the cut-off from this test before), a label that wraps has the lines it needs, and the
    longest answer still fits its button."""
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    ctl = make_controller()
    ctl.show_capture_window()
    w = ctl.capture_window
    ctl.settings["delay_seconds"] = 30
    w.load()
    w.setMinimumSize(0, 0)
    w.resize(width, 380)
    QTest.qWait(50)
    assert w.width() == width, (width, w.width(), w.minimumSizeHint())
    wait_label = None
    for lab in w.findChildren(QLabel):
        if lab.isVisible() and lab.text():
            if lab.wordWrap():
                assert lab.height() >= lab.heightForWidth(lab.width()) and lab.minimumSizeHint().width() <= lab.width(), (width, lab.text(), lab.size())
            else:
                assert lab.width() >= lab.fontMetrics().horizontalAdvance(lab.text()), (width, lab.text(), lab.width())
        if lab.text() == "Wait before capturing":
            wait_label = lab
    assert wait_label is not None and wait_label.isVisible()
    assert w.wait.text().startswith("30 seconds") and w.wait.width() >= w.wait.sizeHint().width() - 1, (w.wait.text(), w.wait.width(), w.wait.sizeHint())


def test_inter_is_the_application_font():
    app = QApplication.instance() or QApplication([])
    appmod.apply_look(3)
    assert app.font().family() == "Inter"


def test_the_notes_under_a_hotkey_take_their_colors_from_the_look():
    QApplication.instance() or QApplication([])
    ctl = make_controller()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    first = next(iter(dlg.fields))
    dlg.fields[first].setText("Ctrl+Alt+Q")
    dlg.recheck(first)
    assert dlg.notes[first].objectName() in ("okay", "problem") and not dlg.notes[first].styleSheet()


# ----
def _ground(img, x, y):
    c = img.pixelColor(x, y)
    return "#%02x%02x%02x" % (c.red(), c.green(), c.blue())


def _no_glow(w, t) -> bool:
    """the bottom right corner of a dialog is the third color of the gradient, not the glow (the glow is drawn only where no words can be)."""
    from PySide6.QtGui import QColor
    img = w.grab().toImage()
    dpr = img.devicePixelRatio()
    c = img.pixelColor(img.width() - round(4 * dpr), img.height() - round(4 * dpr))
    stop = QColor(t["bg"][2])
    return max(abs(c.red() - stop.red()), abs(c.green() - stop.green()), abs(c.blue() - stop.blue())) <= 10


def _find_details():
    import autoredact
    import imagedialogs as idg
    from PySide6.QtCore import QRect
    return idg.FindDetailsDialog([autoredact.Match("email", "a@b.co", QRect(0, 0, 10, 10)), autoredact.Match("email", "b@c.co", QRect(0, 20, 10, 10))], lambda boxes: None)


def _change_words():
    import imagedialogs as idg
    from PySide6.QtCore import QRect
    return idg.ChangeWordsDialog(FAKE, QRect(10, 10, 40, 20), "Hello World 4471")


def _a_clip_listed(**meta):
    from test_clips import _listed_clip
    return _listed_clip(None, "a recording", **meta)


def _recordings(ctl):
    import recorddialogs
    _a_clip_listed()
    d = recorddialogs.RecordingsDialog(ctl)
    d.refresh()
    return d


def _gif():
    import recorddialogs

    class Ctl:
        def default_folder(self):
            return store.home()

    return recorddialogs.GifDialog(Ctl(), _a_clip_listed())


def _trim():
    import mf
    import recorddialogs
    from test_clips import make_clip

    class Ctl:
        pass

    folder = os.path.join(store.home(), "made")
    os.makedirs(folder, exist_ok=True)
    cid = store.new_clip_id()
    os.makedirs(store.clip_path(cid))
    os.replace(make_clip(__import__("pathlib").Path(folder), seconds=2), store.clip_video(cid))
    store.save_clip_meta(cid, {"title": "t", "created": 1, "width": 160, "height": 96, "fps": 10, "duration": 2 * mf.TICKS, "frames": 20, "hide": []})
    return recorddialogs.TrimDialog(Ctl(), cid)


def _windows():
    """The windows words can land on the corner glow in (made the way the program makes them), by name."""
    import imagedialogs as idg
    import presetdialogs
    import recorddialogs
    import styledialogs
    from PySide6.QtCore import QRect
    from document import Document, Item
    from editor import Editor
    ctl = make_controller()
    ctl.show_library()
    ctl.shell.resize(900, 640)
    ctl.show_capture_window()
    doc = Document(FAKE)
    doc.add(Item("pin", x=20, y=20, text="a note", color="#ff3b30"))
    ed = Editor(doc, settings={})
    ed.resize(1300, 800)
    return {"settings": lambda: appmod.SettingsDialog(ctl.settings, ctl.hk, None), "library": lambda: ctl.library, "capture": lambda: ctl.capture_window,
            "editor": lambda: ed, "presets": lambda: presetdialogs.PresetsDialog([], [], None), "blank": lambda: idg.BlankDialog(),
            "canvas": lambda: idg.CanvasDialog(), "resize": lambda: idg.ResizeDialog(800, 600), "batch": lambda: idg.BatchDialog(5),
            "cutout": lambda: idg.CutOutDialog(320, 200), "text": lambda: idg.TextDialog("some words"), "theme": lambda: styledialogs.ThemeDialog(),
            "record": lambda: recorddialogs.RecordDialog(QRect(0, 0, 320, 200), FAKE, {}), "guide": lambda: appmod.GuideDialog([], store.home()),
            "tags": lambda: appmod.TagsDialog(["a", "b"], ["x"]), "video": lambda: idg.VideoDialog([("a" * 12, "One"), ("b" * 12, "Two")]),
            "combine": lambda: idg.CombineDialog([("a" * 12, "One"), ("b" * 12, "Two")]), "finddetails": lambda: _find_details(), "changewords": lambda: _change_words(),
            "recordings": lambda: _recordings(ctl), "gif": lambda: _gif(), "trim": lambda: _trim()}, ed


@pytest.mark.parametrize("n", range(1, 21))
def test_every_word_in_the_main_windows_is_readable_on_what_is_really_drawn(n):
    """on pixels: each letter of every label, check box and button of Settings, the Library, the capture window and the editor, against the ground
    drawn behind it (the window drawn again with its words invisible), in all 20 looks, the corner glow included (tests\renderaudit.py)."""
    import renderaudit
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(n)
    wins, ed = _windows()
    for name in ("settings", "library", "capture", "editor"):
        w = wins[name]()
        if name == "settings":
            w.resize(w.sizeHint())
        assert renderaudit.unreadable(w, t) == [], (n, name)
        if name == "editor":  # (a maximized editor on a big screen: the side panel is far from the middle of the gradient)
            w.resize(2560, 1400)
            assert renderaudit.unreadable(w, t) == [], (n, name, "2560x1400")
        if name == "settings":
            w.close()
    ed._dirty = False
    ed.close()


@pytest.mark.parametrize("n", (1, 7, 13, 18))
def test_every_word_in_the_other_dialogs_is_readable_on_what_is_really_drawn(n):
    import renderaudit
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(n)
    wins, ed = _windows()
    for name in ("presets", "blank", "canvas", "resize", "batch", "cutout", "text", "theme", "record", "guide", "tags", "video", "combine", "finddetails", "changewords", "recordings", "gif", "trim"):
        w = wins[name]()
        w.resize(w.sizeHint())
        assert renderaudit.unreadable(w, t) == [], (n, name)
        assert _no_glow(w, t), (n, name)  # a dialog has the gradient and no glow: no word of it, now or later, can land on the glow
        w.close()
    ed._dirty = False
    ed.close()


def test_settings_has_no_glow_and_its_ok_and_cancel_have_solid_faces():
    """the dialog's corner is the gradient's last color (no glow), and OK and Cancel are drawn on a solid face."""
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(1)
    ctl = make_controller()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    dlg.resize(dlg.sizeHint())
    dlg.show()
    QTest.qWait(30)
    assert _no_glow(dlg, t)
    img = dlg.grab().toImage()
    cancel = dlg.buttons.button(dlg.buttons.StandardButton.Cancel)
    r = cancel.rect()
    p = cancel.mapTo(dlg, r.center())
    face = _ground(img, p.x() - r.width() // 2 + 7, p.y())
    assert face in (t["face"], t["face_low"], skin.mix(t["face"], t["face_low"], 0.5)) or skin.ratio(t["text"], face) >= 4.5
    dlg.close()


def test_the_glow_is_drawn_in_the_thumbnails_the_editors_picture_area_and_the_capture_windows_empty_corner_only():
    """the three places the glow is drawn are the ones with no words on them; the rest of those windows is the plain gradient."""
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QWidget
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(1)
    wins, ed = _windows()
    glow = QColor(t["corner"])

    def away(img, x, y):  # how far a pixel is from the glow color
        c = img.pixelColor(x, y)
        return abs(c.red() - glow.red()) + abs(c.green() - glow.green()) + abs(c.blue() - glow.blue())

    def corner_of(win, child, inset=6):
        r = child.mapTo(win, child.rect().bottomRight())
        return r.x() - inset, r.y() - inset

    lib = wins["library"]()
    lib.show()
    QTest.qWait(30)
    img = lib.grab().toImage()
    x, y = corner_of(lib, lib.list)
    assert away(img, x, y) < away(img, x - 300, y - 300) - 60  # the corner of the thumbnails is near the glow, the middle of them is not
    assert _no_glow(lib, t)  # the rest of the window is the gradient
    cap = wins["capture"]()
    cap.show()
    QTest.qWait(30)
    img = cap.grab().toImage()
    panel = cap.findChild(QWidget, "bbPanel")
    x, y = corner_of(cap, panel, 8)
    assert away(img, x, y) < away(img, x - 200, y - 150) - 60
    ed.show()
    QTest.qWait(30)
    img = ed.grab().toImage()
    x, y = corner_of(ed, ed.canvas)
    assert away(img, x, y) < away(img, x - 500, y - 400) - 100
    ed._dirty = False
    ed.close()


LONG_FAILURE = ("This recording could not be opened: [WinError 32] The process cannot access the file because it is being used by another process: "
                "'C:\\Folder\\someone\\Data\\Local\\Sidenote\\recordings\\0a1b2c3d\\video.mp4' (try again in a moment).")


@pytest.mark.parametrize("n", (1, 7, 12, 13, 18))
def test_the_words_that_come_after_something_happens_are_readable_and_red_when_they_are_a_problem(n):
    """the dialogs drawn with the words they show after an event (a failure in Trim, Recordings and the guide, a hotkey clash in the last
    rows of Settings, the Presets error, a size that is too big), not empty: each on a panel, in the look's red where it is a problem."""
    import presetdialogs
    import renderaudit
    from notelabel import Note
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(n)
    wins, ed = _windows()
    for name in ("trim", "recordings", "guide"):
        w = wins[name]()
        assert isinstance(w.msg, Note)
        w.msg.say(LONG_FAILURE, True)
        w.resize(w.sizeHint())
        assert renderaudit.unreadable(w, t) == [], (n, name)
        assert renderaudit.letter_color(w.msg) == t["bad"], (n, name)
        w.close()
    dlg = wins["settings"]()
    a, b = list(dlg.fields)[-2:]
    dlg.fields[a].setText(dlg.fields[b].text())
    dlg.recheck(a)
    dlg.resize(dlg.sizeHint())
    assert dlg.notes[b].text() == appmod.DUPLICATE_NOTE
    assert renderaudit.unreadable(dlg, t) == [], (n, "settings with a clash")
    assert renderaudit.letter_color(dlg.notes[b]) == t["bad"]
    dlg.close()
    pd = wins["presets"]()
    pd.add()
    pd.hotkey.setText("nonsense")
    pd.resize(pd.sizeHint())
    assert pd.note.property("bad") is True and renderaudit.letter_color(pd.note) == t["bad"]
    assert renderaudit.unreadable(pd, t) == [], (n, "presets with an error")
    pd.close()
    for name in ("resize", "blank"):
        w = wins[name]()
        w.width_box.setValue(w.width_box.maximum())
        w.height_box.setValue(w.height_box.maximum())
        w.resize(w.sizeHint())
        assert not w.buttons.button(w.buttons.StandardButton.Ok).isEnabled(), name  # (too big)
        assert w.note.property("bad") is True and renderaudit.letter_color(w.note) == t["bad"], (n, name)
        assert renderaudit.unreadable(w, t) == [], (n, name, "too big")
        w.close()
    for name in ("presets", "blank", "canvas", "resize", "batch", "cutout", "video", "combine", "finddetails", "changewords"):
        w = wins[name]()
        for attr in ("note", "msg"):
            if isinstance(getattr(w, attr, None), QLabel):
                assert isinstance(getattr(w, attr), Note), (name, attr)  # (a plain label would bring its words with no panel)
        w.close()
    ed._dirty = False
    ed.close()


def test_a_note_has_a_panel_only_while_it_has_words():
    from notelabel import Note
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    n = Note("")
    assert n.property("empty") is True
    n.setText("some words")
    assert n.property("empty") is False  # (a note that starts empty brings its words with its panel)
    n.say("it failed", True)
    assert n.property("bad") is True
    n.say("it is fine")
    assert n.property("bad") is False
    n.say("it failed", True)
    n.setText("it worked now")  # a plain setText after a failure is not the failure's red
    assert n.property("bad") is False and n.property("empty") is False
    n.setText("")
    assert n.property("empty") is True


@pytest.mark.parametrize("n", (1, 7, 12, 18))
def test_a_button_is_a_solid_face_under_the_pointer_when_pressed_and_when_off(n):
    """the hover, pressed and disabled faces are drawn solid in the colors the look gives them (a see-through one would be over the gradient)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QDialog, QVBoxLayout
    import renderaudit
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(n)
    dlg = QDialog()
    lay = QVBoxLayout(dlg)
    b = QPushButton("A button with some room for its words")
    b.setFixedWidth(360)
    lay.addWidget(b)
    dlg.show()
    QTest.qWait(30)
    y = b.mapTo(dlg, QPoint(0, b.height() // 2)).y()
    x = b.mapTo(dlg, QPoint(0, 0)).x() + 24  # (left of the words, clear of the round end)
    QTest.mouseMove(b, QPoint(40, b.height() // 2))
    QTest.qWait(30)
    assert b.underMouse()
    assert _ground(dlg.grab().toImage(), x, y) == t["face_hot"]
    assert renderaudit.unreadable(dlg, t, only=[b]) == []
    QTest.mousePress(b, Qt.LeftButton, Qt.NoModifier, QPoint(40, b.height() // 2))
    QTest.qWait(30)
    assert b.isDown()
    face = _ground(dlg.grab().toImage(), x, y)
    assert face == t["face_low"], (face, t["face_low"])
    assert renderaudit.unreadable(dlg, t, only=[b]) == []
    QTest.mouseRelease(b, Qt.LeftButton, Qt.NoModifier, QPoint(-60, -60))
    b.setEnabled(False)
    QTest.mouseMove(dlg, QPoint(2, 2))
    QTest.qWait(30)
    assert _ground(dlg.grab().toImage(), x, y) == t["face_off"]
    assert renderaudit.unreadable(dlg, t, only=[b]) == []
    dlg.close()


def test_a_look_is_applied_when_the_choosing_pauses_not_at_every_step_of_a_list_walk():
    """five arrow keys down the list make one change; the wheel over a list without the keyboard chooses nothing; closing sends what is waiting."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    app = QApplication.instance() or QApplication([])
    ctl = make_controller()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    got = []
    dlg.look_chosen.connect(got.append)
    dlg.show()
    dlg.look.setFocus()
    for _ in range(5):
        QTest.keyClick(dlg.look, Qt.Key_Down)
    assert got == [] and dlg.look.currentData() == 6
    QTest.qWait(appmod.LOOK_PAUSE_MS + 150)
    assert got == [6]
    dlg.look.clearFocus()
    before = dlg.look.currentIndex()
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    app.sendEvent(dlg.look, ev)
    assert dlg.look.currentIndex() == before
    dlg.look.setCurrentIndex(8)
    dlg.look.activated.emit(8)  # chosen, and the window closed before the pause is over
    dlg.reject()
    assert got == [6, 9]


def test_the_picker_opens_on_the_saved_look_and_the_look_comes_back_at_start(monkeypatch):
    """The start is always on 1, and the picker is always on 01."""
    QApplication.instance() or QApplication([])
    write_settings(theme=7)
    ctl = make_controller()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    assert dlg.look.currentIndex() == 6 and dlg.look.currentData() == 7
    import inspect
    import sidenote
    src = inspect.getsource(sidenote.main)
    assert 'apply_look(store.load_settings().get("theme", 1))' in src  # the saved look, not a fixed one, at start
    t = appmod.apply_look(store.load_settings().get("theme", 1))
    assert t["number"] == 7 and t["accent"] in QApplication.instance().styleSheet()


def test_the_capture_windows_icons_follow_the_look_and_the_notes_say_yes_and_no_in_the_right_colors():
    from PySide6.QtGui import QColor
    app = QApplication.instance() or QApplication([])
    ctl = make_controller()
    ctl.show_capture_window()
    ctl.set_look(9)
    t = skin.theme(9)
    img = ctl.capture_window.gear.icon().pixmap(26, 26).toImage()
    want = QColor(bb.P.navy)
    found = {(img.pixelColor(x, y).red(), img.pixelColor(x, y).green(), img.pixelColor(x, y).blue())
             for x in range(26) for y in range(26) if img.pixelColor(x, y).alpha() > 240}
    assert found and (want.red(), want.green(), want.blue()) in found and bb.P.navy == t["text"]  # drawn in the look's letters, not the old navy
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    names = list(dlg.fields)
    dlg.fields[names[0]].setText("Ctrl+Alt+Q")
    dlg.recheck(names[0])
    assert dlg.notes[names[0]].objectName() == "okay"
    dlg.fields[names[0]].setText(dlg.fields[names[1]].text())
    dlg.recheck(names[0])
    assert dlg.notes[names[0]].objectName() == "problem"


def test_a_clash_note_goes_when_the_clash_is_fixed():
    """field 1 takes field 2's keys (both notes say so), field 1 changes again: field 2's note is gone too."""
    QApplication.instance() or QApplication([])
    ctl = make_controller()
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk, None)
    a, b = list(dlg.fields)[:2]
    dlg.fields[a].setText(dlg.fields[b].text())
    dlg.recheck(a)
    assert dlg.notes[a].text() == appmod.DUPLICATE_NOTE and dlg.notes[b].text() == appmod.DUPLICATE_NOTE
    dlg.fields[a].setText("Ctrl+Alt+Q")
    dlg.recheck(a)
    assert dlg.notes[b].text() != appmod.DUPLICATE_NOTE and dlg.notes[a].text() != appmod.DUPLICATE_NOTE


def test_the_words_the_report_did_not_see_take_their_colors_from_the_look():
    """the presets' error note, a closed capture in the strip and the join badge have no fixed colors."""
    import presetdialogs
    import strip
    QApplication.instance() or QApplication([])
    src_strip = open(strip.__file__, encoding="utf-8").read()
    src_presets = open(presetdialogs.__file__, encoding="utf-8").read()
    assert "#888" not in src_strip and "#ff7b72" not in src_presets
    sheet = skin.stylesheet(skin.theme(1))
    assert "QLabel#problem" in sheet and "QLabel#muted" in sheet and "QLabel#closed" in sheet
    assert re.search(r"QPushButton#joinwarn \{ color:" + re.escape(skin.theme(1)["accent"]) + r"[^}]*background:transparent", sheet)


@pytest.mark.parametrize("n", (1, 7, 13))
def test_a_closed_capture_in_the_strip_shows_it_is_closed_by_more_than_its_color(n):
    """the look's muted words are, by design, nearly the plain ones (they have to reach 4.5 on the gradient): the cue is the name in italics."""
    import strip
    QApplication.instance() or QApplication([])
    appmod.apply_look(n)
    item = {"id": "abcdef012345", "title": "A capture", "open": True, "pinned": False, "thumb": None}
    tiles = {}
    for is_open in (True, False):
        tile = strip.Tile(dict(item, open=is_open), False)
        tile.ensurePolished()
        tile.show()
        QApplication.instance().processEvents()
        lab = next(w for w in tile.findChildren(QLabel) if w.text() == "A capture")
        lab.ensurePolished()
        tiles[is_open] = lab
    assert not tiles[True].font().italic() and tiles[False].font().italic()
    assert tiles[False].objectName() == "closed" and tiles[True].objectName() != "closed"


def test_a_click_where_a_minimized_window_used_to_be_is_a_step():
    """with no tray the Library and the capture window are minimized for a step session; their old places are then the screen again."""
    from PySide6.QtCore import QPoint
    import steps
    from test_steps import FakeHook

    app = QApplication.instance() or QApplication([])
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False, hook_factory=FakeHook)
    ctl.settings["steps_area"] = "screen"
    ctl.show_library()
    ctl.shell.move(100, 100)
    ctl.shell.resize(900, 640)
    QTest.qWait(30)
    try:
        assert ctl.start("steps", None, True) and ctl.shell.isMinimized()
        c = ctl.shell.geometry().center()
        before = len(ctl.step_session.recorder.steps)
        ctl.step_session.on_click(steps.Click(c.x(), c.y(), "left", 1000))
        assert len(ctl.step_session.recorder.steps) == before + 1
    finally:
        ctl.step_session.discard()
        ctl.step_session, ctl._busy = None, False


def test_a_refused_step_start_brings_a_maximized_window_back_maximized():
    """with no tray the windows are minimized for a step recording; when it cannot start they come back as they were."""
    from test_steps import FakeHook

    QApplication.instance() or QApplication([])
    ctl = appmod.Controller(grab=lambda: FAKE, windows=lambda own=(): [], use_tray=False, register_keys=False, hook_factory=FakeHook)
    ctl.show_library()
    ctl.shell.showMaximized()
    QTest.qWait(50)
    assert ctl.shell.isMaximized()
    ctl.begin_steps = lambda: False  # (it could not begin: the hook was refused)
    assert ctl.start("steps", None, True) is False
    QTest.qWait(50)
    assert ctl.shell.isVisible() and not ctl.shell.isMinimized() and ctl.shell.isMaximized()
    ctl.shell.close()


def test_the_standard_palette_comes_back_whole_after_a_look():
    """set_palette(None) after a look leaves no gradient of the look behind (the test files no longer depend on their order)."""
    bb.set_palette(bb.palette_from_theme(skin.theme(7)))
    assert getattr(bb.P, "gradient", None)
    bb.set_palette(None)
    assert not getattr(bb.P, "gradient", None) and bb._window_bg() == bb.WHITE and bb.P.navy == bb.NAVY


# ----
def test_the_recordings_play_message_is_not_red_after_a_failure_and_a_failure_of_the_controller_is(monkeypatch):
    """"Pick a recording first." is red; Play's answer after it is plain, and red when Windows could not open the video."""
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    ctl = make_controller()
    d = _recordings(ctl)
    d.msg.say("Pick a recording first.", True)
    assert d.msg.property("bad") is True
    d.list.setCurrentRow(0)
    monkeypatch.setattr(ctl, "_open_path", lambda path: None)
    d.play()
    assert d.msg.text() == "Opened in your video player." and d.msg.property("bad") is False
    def refuse(path):
        raise OSError("no program opens this")
    monkeypatch.setattr(ctl, "_open_path", refuse)
    d.play()
    assert d.msg.text().startswith("Windows could not open it") and d.msg.property("bad") is True
    d.close()


def _library_with_captures(n_captures=7):
    from document import Document
    from conftest import noise_image
    ctl = make_controller()
    names = ["Login page", "A very long name for a capture that goes on and on and on and on", "x", "Invoice 2026-12-05", "Dashboard", "Settings", "Zzz last one"]
    for i, name in enumerate(names[:n_captures]):
        d = Document(noise_image(120, 80, seed=i))
        d.title = name
        d.tags = ["web", "a long tag", "another tag"] if i % 2 else []
        store.save(d)
    lib = appmod.Library(ctl)
    lib.resize(900, 640)
    lib.show()
    QTest.qWait(80)
    return ctl, lib


def _item_words_worst(lib, t, letters) -> float:
    """The lowest contrast of the letters of the thumbnail names, over the pixels they really touch (the list drawn again with the names taken out)."""
    img = lib.grab().toImage()
    lib.list.setStyleSheet("QListWidget#thumbs::item, QListWidget#thumbs::item:hover, QListWidget#thumbs::item:selected { color:transparent; }")  # (the names clear, the tiles stay)
    QTest.qWait(30)
    clear = lib.grab().toImage()
    lib.list.setStyleSheet("")
    QTest.qWait(30)
    worst = 99.0
    dpr = img.devicePixelRatio()
    for i in range(lib.list.count()):
        r = lib.list.visualItemRect(lib.list.item(i))
        tl = lib.list.viewport().mapTo(lib, r.topLeft())
        for y in range(round(tl.y() * dpr), round((tl.y() + r.height()) * dpr)):
            for x in range(round(tl.x() * dpr), round((tl.x() + r.width()) * dpr)):
                if 0 <= x < img.width() and 0 <= y < img.height() and img.pixel(x, y) != clear.pixel(x, y):
                    worst = min(worst, skin.ratio(letters(i), _ground(clear, x, y)))
    assert worst < 99.0  # (the letters were found: the measure is not empty)
    return worst


@pytest.mark.parametrize("n", (1, 7, 13, 18))
def test_the_names_of_the_thumbnails_are_readable_plain_chosen_and_under_the_pointer(n, monkeypatch):
    """the Library's tiles hold the names (the glow is behind them): measured on the pixels with captures in the list, long names and tags too, and
    with the glow at its full strength under every tile (the worst place a tile can be in)."""
    from PySide6.QtGui import QColor
    QApplication.instance() or QApplication([])
    t = appmod.apply_look(n)
    monkeypatch.setattr(skin, "paint_glow", lambda p, rect, *a, **k: p.fillRect(rect, QColor(t["corner"])))
    ctl, lib = _library_with_captures()
    assert lib.list.count() >= 6
    lib.list.setCurrentItem(None)
    lib.list.clearSelection()
    assert _item_words_worst(lib, t, lambda i: t["text"]) >= 4.5  # plain
    last = lib.list.count() - 1  # (the one at the bottom right is the one the glow is under)
    lib.list.scrollToItem(lib.list.item(last))
    QTest.qWait(30)
    lib.list.item(last).setSelected(True)
    chosen = _item_words_worst(lib, t, lambda i: t["sel_text"] if i == last else t["text"])
    assert chosen >= 4.5
    lib.list.clearSelection()
    center = lib.list.visualItemRect(lib.list.item(last)).center()
    QApplication.sendEvent(lib.list.viewport(), QMouseEvent(QEvent.MouseMove, QPointF(center), QPointF(lib.list.viewport().mapToGlobal(center)), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    QTest.qWait(60)
    assert lib.list.indexAt(center).isValid() and lib.list.viewport().rect().contains(center)
    assert _item_words_worst(lib, t, lambda i: t["text"]) >= 4.5  # under the pointer
    lib.close()


def test_a_see_through_picture_in_the_editor_shows_the_dark_it_always_had_not_the_glow():
    """the glow is in the dark around the picture, not under it (a cut-out or a removed background is see-through)."""
    from PySide6.QtGui import QColor
    from document import Document
    from editor import Editor
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    clear = QImage(1200, 700, QImage.Format_ARGB32)
    clear.fill(0)
    ed = Editor(Document(clear), settings={})
    ed.resize(1400, 900)
    ed.show()
    QTest.qWait(60)
    c = ed.canvas
    pic_corner = c.to_view(QPointF(1195, 695))
    img = c.grab().toImage()
    x, y = round(pic_corner.x()), round(pic_corner.y())
    got = img.pixelColor(x, y)
    assert (got.red(), got.green(), got.blue()) == (0x0d, 0x10, 0x14)  # the dark, as designed
    ed._dirty = False
    ed.close()


@pytest.mark.parametrize("n", (1, 7, 12, 18))
def test_the_glow_of_the_capture_window_touches_none_of_its_words_even_with_a_long_hotkey(n, monkeypatch):
    """the pixels under every label and button text are the same with the glow and without it; a long hotkey wraps and the window stays narrow."""
    from PySide6.QtWidgets import QAbstractButton
    QApplication.instance() or QApplication([])
    appmod.apply_look(n)
    ctl = make_controller()
    ctl.show_capture_window()
    w = ctl.capture_window
    w.show()
    w.action.set_hotkey("Ctrl + Alt + Shift + Print Screen")
    QTest.qWait(60)
    assert w.minimumSizeHint().width() <= 760  # (what an 800 px screen gives it)
    with_glow = w.grab().toImage()
    real = skin.paint_glow
    monkeypatch.setattr(skin, "paint_glow", lambda *a, **k: None)
    w.update()
    for ch in w.findChildren(QWidget):
        ch.update()
    QTest.qWait(60)
    without = w.grab().toImage()
    monkeypatch.setattr(skin, "paint_glow", real)
    assert with_glow != without  # (the glow is drawn at all)
    dpr = with_glow.devicePixelRatio()
    for ch in w.findChildren(QWidget):
        if not ch.isVisible() or not (isinstance(ch, (QLabel, QAbstractButton)) and (ch.text() or "").strip()):
            continue
        tl = ch.mapTo(w, ch.rect().topLeft())
        for y in range(round(tl.y() * dpr), round((tl.y() + ch.height()) * dpr)):
            for x in range(round(tl.x() * dpr), round((tl.x() + ch.width()) * dpr)):
                assert with_glow.pixel(x, y) == without.pixel(x, y), (ch.text(), x, y)
    wait_label = next(ch for ch in w.findChildren(QLabel) if ch.text() == "Wait before capturing")
    assert wait_label.height() <= 2 * wait_label.fontMetrics().lineSpacing() + 4  # (two lines at the most)


def test_a_ticked_check_box_or_radio_button_is_read_by_the_audit_like_any_words():
    """only the chosen tool (a checked button with colors of its own) is left to the report."""
    from PySide6.QtWidgets import QCheckBox, QRadioButton
    import renderaudit
    QApplication.instance() or QApplication([])
    box, radio, tool = QCheckBox("Keep it"), QRadioButton("Or this"), QToolButton()
    for b in (box, radio, tool):
        b.setCheckable(True)
        b.setChecked(True)
    assert not renderaudit._own_colors(box) and not renderaudit._own_colors(radio) and renderaudit._own_colors(tool)


def test_the_standard_palette_has_no_glow_of_a_look_left_behind():
    """with no look in use (skin.reset: the tests' fixture does it after each test) the standard Bluebird capture window's panel is white, not the
    peach of the look that was in use; the palette setter itself does not touch the application's look."""
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    assert skin.current() is not None
    bb.set_palette(None)
    assert skin.current() is not None  #
    skin.reset()
    assert skin.current() is None
    ctl = make_controller()
    ctl.show_capture_window()
    w = ctl.capture_window
    w.show()
    QTest.qWait(40)
    img = w.grab().toImage()
    panel = w.findChild(QWidget, "bbPanel")
    p = panel.mapTo(w, panel.rect().bottomRight())
    dpr = img.devicePixelRatio()
    assert _ground(img, round((p.x() - 8) * dpr), round((p.y() - 8) * dpr)) == "#ffffff"


def test_the_glow_paints_only_the_square_it_reaches():
    """the area outside its reach is not touched (a repaint of a big canvas does not fill all of it with a fade), and nothing leaves a rounded corner."""
    from PySide6.QtGui import QColor, QPainter
    t = skin.theme(1)
    img = QImage(600, 400, QImage.Format_ARGB32)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    skin.paint_glow(p, img.rect(), t, radius=100)
    p.end()
    assert img.pixelColor(10, 10).name() == "#000000" and img.pixelColor(300, 200).name() == "#000000" and img.pixelColor(480, 380).name() == "#000000"
    assert img.pixelColor(595, 395).name() != "#000000"
    img.fill(QColor("#000000"))
    p = QPainter(img)
    skin.paint_glow(p, img.rect(), t, radius=100, round_by=40)
    p.end()
    assert img.pixelColor(599, 399).name() == "#000000" and img.pixelColor(580, 380).name() != "#000000"  # (the corner is round)


# ----


def test_what_the_recordings_window_says_after_each_thing_is_red_when_it_is_a_failure_and_plain_when_it_is_not(monkeypatch):
    """Keep picture and the GIF, a failure of each in red and a success plain (a cancel is plain)."""
    import recorddialogs
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    ctl = make_controller()
    d = _recordings(ctl)
    # the GIF dialog: the controller's sentence and whether it is a failure
    for sentence, problem in (("There are no pictures in that stretch.", True), ("Canceled: no GIF was made.", False), ("The GIF could not be written: disk full", True),
                              ("Saved x.gif (1 KB, 3 pictures).", False)):
        monkeypatch.setattr(recorddialogs.GifDialog, "exec", lambda self, s=sentence, p=problem: setattr(self, "message", appmod.Controller._said(s, p)) or 1)
        d.list.setCurrentRow(0)
        d.make_gif()
        assert d.msg.text() == sentence and d.msg.property("bad") is problem, sentence
    # keep picture: failed and kept
    ctl.clip_picture = lambda cid, img, t: appmod.Controller._said("The picture could not be opened.", True)
    t = _trim_with_scrub(monkeypatch)
    t.keep_picture()
    assert t.msg.property("bad") is True
    ctl.clip_picture = lambda cid, img, t_: appmod.Controller._said("The picture is a capture now: it is open in the editor.")
    t.ctl = ctl
    t.keep_picture()
    assert t.msg.property("bad") is False
    t.close()
    d.close()


def test_a_warning_a_recording_ends_with_is_red_and_the_note_of_a_finished_video_is_plain():
    """what show_recordings is given as a warning (a recording that stopped early) is a problem; the video's own note is not."""
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    ctl = make_controller()
    _a_clip_listed()
    ctl.show_recordings("", "The recording stopped because the file could not be written.", problem=True)
    assert ctl.recordings_dialog.msg.property("bad") is True
    ctl.show_recordings("", "The video is in the list: Play it.")
    assert ctl.recordings_dialog.msg.property("bad") is False
    ctl.recordings_dialog.close()


def _trim_with_scrub(monkeypatch):
    import recorddialogs
    t = _trim()
    ctl = make_controller()
    t.ctl = ctl
    ctl.clip_picture = lambda cid, img, tt: appmod.Controller._said("The picture could not be opened.", True)

    class Scrub:
        def frame_at(self, tick):
            return FAKE, tick

        def close(self):
            pass

    t.scrub = Scrub()
    monkeypatch.setattr(t, "_catch_up", lambda: None)
    return t


def test_a_canceled_trim_is_not_shown_as_a_failure(monkeypatch):
    """"Canceled: nothing was made." is plain, as the GIF's cancel is."""
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    t = _trim()
    t.ctl = type("C", (), {"clip_trim": lambda self, cid, keep, parent: ("", "Canceled: nothing was made.")})()
    t.save()
    assert t.msg.text() == "Canceled: nothing was made." and t.msg.property("bad") is False
    t.ctl = type("C", (), {"clip_trim": lambda self, cid, keep, parent: ("", "The new recording could not be made: boom")})()
    t.save()
    assert t.msg.property("bad") is True
    t.close()


def test_a_sentence_of_the_controller_without_a_flag_is_plain_not_a_stale_failure():
    """the flag travels with the sentence (a plain str has none): a method that forgot to say is never read as the last one's answer."""
    from notelabel import Said, problem_of
    assert problem_of(Said("it failed", True)) is True and problem_of(Said("fine")) is False and problem_of("a plain str") is False
    assert Said("same words", True) == "same words"


@pytest.mark.parametrize("case", ("fit", "small", "big_panned", "preview"))
def test_the_glow_is_beside_the_picture_at_any_zoom_and_never_under_it(case):
    """a see-through picture keeps its dark inside its rectangle, at the fit zoom, zoomed out, zoomed in and panned, and in the export preview; the corner
    of the editor beside the picture (when the picture does not cover it) has the glow."""
    from document import Document
    from editor import Editor
    QApplication.instance() or QApplication([])
    appmod.apply_look(1)
    clear = QImage(1200, 700, QImage.Format_ARGB32)
    clear.fill(0)
    ed = Editor(Document(clear), settings={})
    ed.resize(1400, 900)
    ed.show()
    QTest.qWait(60)
    c = ed.canvas
    if case == "small":
        c._fit = False
        c.zoom = 0.4
        c._off = QPointF(60.5, 40.25)
    elif case == "big_panned":
        c._fit = False
        c.zoom = 2.0
        c._off = QPointF(-300.0, -200.0)
    elif case == "preview":
        c.preview_export = True
        c.preview_margin = False
    c.update()
    QTest.qWait(40)
    img = c.grab().toImage()
    dpr = img.devicePixelRatio()
    if case == "preview":
        out_w, out_h = 1200, 700
        z = min(max(c.width() - 24, 50) / out_w, max(c.height() - 24, 50) / out_h, 1.0)
        pic = (round((c.width() - out_w * z) / 2), round((c.height() - out_h * z) / 2), round(out_w * z), round(out_h * z))
    else:
        tl = c.to_view(QPointF(0, 0))
        pic = (round(tl.x()), round(tl.y()), round(1200 * c.zoom), round(700 * c.zoom))
    dark = "#0d1014"
    inside = [(pic[0] + pic[2] // 2, pic[1] + pic[3] // 2), (pic[0] + pic[2] - 6, pic[1] + pic[3] - 6), (pic[0] + 6, pic[1] + 6)]
    for x, y in inside:
        if 0 <= x < c.width() and 0 <= y < c.height():
            assert _ground(img, round(x * dpr), round(y * dpr)) == dark, (case, x, y)
    corner = (c.width() - 10, c.height() - 10)
    covered = pic[0] <= corner[0] < pic[0] + pic[2] and pic[1] <= corner[1] < pic[1] + pic[3]
    if not covered:
        assert _ground(img, round(corner[0] * dpr), round(corner[1] * dpr)) != dark  # (the glow is there, beside the picture)
    else:
        assert case == "big_panned"
    ed._dirty = False
    ed.close()


def test_the_controllers_sentences_about_a_recording_say_whether_they_are_failures(monkeypatch):
    """the real clip_picture / clip_gif / clip_play, each failure flagged and each success not (the windows' tests use stand-ins for these)."""
    from notelabel import problem_of
    QApplication.instance() or QApplication([])
    ctl = make_controller()
    cid = _a_clip_listed()
    monkeypatch.setattr(ctl, "finish", lambda img: None)
    assert problem_of(ctl.clip_picture(cid, FAKE, 0)) is True
    monkeypatch.setattr(ctl, "finish", lambda img: object())
    assert problem_of(ctl.clip_picture(cid, FAKE, 0)) is False
    assert problem_of(ctl.clip_gif("0" * 12, {"start": 0, "end": 10, "fps": 5}, None)) is True  # (that recording is gone)
    m = store.load_clip_meta(cid)
    said = ctl.clip_gif(cid, {"start": 5, "end": 5, "fps": 5, "preset": None, "max_width": 100, "loop": 0, "fade": 0}, None)
    assert said == "There are no pictures in that stretch." and problem_of(said) is True
    monkeypatch.setattr(ctl, "_ask_save", lambda parent, name: store.home() + "/x.gif")
    import export
    monkeypatch.setattr(export, "write_gif", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    said = ctl.clip_gif(cid, {"start": 0, "end": max(1, m["duration"]), "fps": 5, "preset": None, "max_width": 100, "loop": 0, "fade": 0}, None)
    assert said.startswith("The GIF could not be written") and problem_of(said) is True
    monkeypatch.setattr(ctl, "_open_path", lambda p: None)
    assert problem_of(ctl.clip_play(cid)) is False
