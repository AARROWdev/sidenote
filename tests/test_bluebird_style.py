"""The Bluebird standard (bluebird_style.py): its colors, its contrast, its rules for shape, and its parts."""
import os
import re

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import bluebird_style as bb
from bluebird_specimen import specimen


def test_the_seven_colors_are_exactly_the_agreed_ones():
    assert bb.COLORS == {"blue": "#2F7DE1", "navy": "#1B3A6B", "sky": "#E8F1FC", "orange": "#FF7A3D", "teal": "#1FB5A5", "gray": "#C9D2DE",
                         "white": "#FFFFFF"}


def test_orange_is_in_the_action_button_rules_and_nowhere_else():
    css = bb.stylesheet()
    rules = [r for r in re.split(r"(?<=\})", css) if bb.ORANGE.lower() in r.lower() or any(x in r for x in ("#FF8B58", "#F26A2A"))]
    assert rules and all("#bbAction" in r for r in rules)


def test_the_stylesheet_uses_only_the_seven_colors_and_their_hover_shades():
    used = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", bb.stylesheet())}
    allowed = {c.upper() for c in bb.COLORS.values()} | {"#2468C8", "#1D57AB", "#FF8B58", "#F26A2A", bb.NAVY_FADED.upper()}  # (hover and pressed shades of blue and orange; navy at half strength)
    assert used <= allowed, used - allowed


def test_the_text_colors_are_readable():
    assert bb.contrast(bb.NAVY, bb.WHITE) >= 7  # body text
    assert bb.contrast(bb.NAVY, bb.SKY) >= 7  # text on the rail and the footer
    assert bb.contrast(bb.NAVY, bb.ORANGE) >= 4.3  # the action button's letters are navy (20 px bold: large text needs 3)
    assert bb.contrast(bb.WHITE, bb.BLUE) >= 4  # white on blue: bold letters (the header, the buttons) need 3 when large
    assert bb.contrast(bb.WHITE, bb.ORANGE) < 3  # why the action button does not use white letters


def test_targets_are_big_and_corners_are_soft():
    assert 8 <= bb.RADIUS <= 12 and bb.TARGET >= 44
    css = bb.stylesheet()
    radii = {int(n) for n in re.findall(r"border-radius:(\d+)px", css)}
    assert radii <= {bb.RADIUS, 8, 60}  # the cards and buttons, the menu entries, the round action button


def test_every_icon_draws_something_and_a_wrong_name_is_refused():
    for name in bb.ICONS:
        img = bb.icon_pixmap(name, 36).toImage()
        assert any(img.pixelColor(x, y).alpha() for x in range(36) for y in range(36)), name
    with pytest.raises(ValueError):
        bb.icon_pixmap("sparkle")


def test_a_window_made_bluebird_has_big_controls_and_one_action_button():
    from PySide6.QtWidgets import QComboBox, QPushButton

    w = specimen()
    w.show()
    QApplication.processEvents()
    assert w.objectName() == "bbWindow"
    for c in w.findChildren(QComboBox):
        assert c.height() >= bb.TARGET - 4, c.height()
    for t in w.toggles + w.tabs:
        assert t.height() >= 30
    assert all(t.height() >= 90 for t in w.tabs)
    actions = [b for b in w.findChildren(QPushButton) if b.objectName() == "bbAction"]
    assert len(actions) == 1 and actions[0].width() == actions[0].height() == 120
    assert w.action.hotkey.text() == "PrintScreen"


def test_the_toggle_flips_with_the_mouse_and_with_space_and_is_painted_in_the_right_color():
    w = specimen()
    w.show()
    t = w.toggles[1]
    assert not t.isChecked()
    QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(t.width() // 2, t.height() // 2))
    assert t.isChecked()
    t.setFocus()
    QTest.keyClick(t, Qt.Key_Space)
    assert not t.isChecked()

    def knob_side(tg):
        img = QImage(tg.size(), QImage.Format_ARGB32)
        img.fill(0)
        tg.render(img)
        return img

    on_img = knob_side(w.toggles[0])  # on: teal track
    off_img = knob_side(w.toggles[2])  # off: gray track
    mid = (on_img.width() // 2, 3)
    assert on_img.pixelColor(*mid).name().upper() == bb.TEAL
    assert off_img.pixelColor(*mid).name().upper() == bb.GRAY


def test_the_rail_chooses_one_tab_at_a_time():
    w = specimen()
    w.show()
    assert [t.isChecked() for t in w.tabs] == [False, True, False]
    w.tabs[2].click()
    assert [t.isChecked() for t in w.tabs] == [False, False, True]


def test_the_standard_styles_one_window_only():
    app = QApplication.instance()
    before = app.styleSheet()
    specimen()
    assert app.styleSheet() == before


# ----
def _messages_while(fn):
    from PySide6.QtCore import qInstallMessageHandler

    seen = []
    qInstallMessageHandler(lambda kind, ctx, msg: seen.append(msg))
    try:
        fn()
    finally:
        qInstallMessageHandler(None)
    return seen


@pytest.mark.parametrize("folder", ["O'Brien", "Zoë Ünï", "R&D", "$x{y}", "plain folder"])
def test_the_style_does_not_depend_on_where_the_temp_folder_is(tmp_path, monkeypatch, folder):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / folder))
    (tmp_path / folder).mkdir()
    seen = _messages_while(lambda: specimen())
    assert not [m for m in seen if "stylesheet" in m.lower()], seen
    css = bb.stylesheet()
    assert "url(" not in css and ".png" not in css  # no picture file anywhere: the arrow is painted
    assert list((tmp_path / folder).iterdir()) == []  # and nothing was written to the temp folder


def test_a_dropdown_paints_its_navy_arrow_and_a_grayed_one_in_gray():
    w = specimen()
    w.show()
    QApplication.processEvents()

    def arrow_pixel(combo):
        img = QImage(combo.size(), QImage.Format_ARGB32)
        img.fill(0)
        combo.render(img)
        cx, cy = combo.width() - 19, combo.height() // 2 + 2
        return min(img.pixelColor(x, y).lightness() for x in range(cx - 2, cx + 3) for y in range(cy - 2, cy + 3))

    assert arrow_pixel(w.combo) < 80  # navy ink where the arrow is
    w.combo.setEnabled(False)
    assert arrow_pixel(w.combo) > 150  # gray, not navy


def test_icons_are_drawn_at_the_screens_pixel_ratio():
    pm = bb.icon_pixmap("image", 36, ratio=2)
    assert pm.width() == 72 and pm.devicePixelRatio() == 2
    assert bb.icon_pixmap("image", 36, ratio=1).width() == 36
    img = pm.toImage()
    assert any(img.pixelColor(x, y).alpha() for x in range(72) for y in range(72))


def test_teal_is_only_painted_on_the_toggle_never_in_the_style_sheet():
    assert bb.TEAL.lower() not in bb.stylesheet().lower()


def test_the_contrast_numbers_in_the_document_are_the_real_ones():
    doc = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "BLUEBIRD.md"), encoding="utf-8").read()
    for fg, bg, want in ((bb.NAVY, bb.WHITE, 11.3), (bb.NAVY, bb.SKY, 9.9), (bb.NAVY, bb.ORANGE, 4.3), (bb.WHITE, bb.BLUE, 4.1), (bb.WHITE, bb.ORANGE, 2.6),
                         (bb.GRAY, bb.WHITE, 1.5)):
        assert abs(bb.contrast(fg, bg) - want) < 0.06, (fg, bg)
        assert str(want) in doc, want


def test_the_hover_and_pressed_blues_keep_the_white_letters_readable():
    css = bb.stylesheet()
    for shade in ("#2468C8", "#1D57AB"):
        assert shade in css and bb.contrast(bb.WHITE, shade) >= 4.5, shade


def test_return_presses_the_buttons_and_flips_the_toggles():
    w = specimen()
    w.show()
    pressed = []
    w.editor.clicked.connect(lambda: pressed.append("editor"))
    QTest.keyClick(w.editor, Qt.Key_Return)
    QTest.keyClick(w.action.button, Qt.Key_Enter)
    t = w.toggles[1]
    QTest.keyClick(t, Qt.Key_Return)
    assert pressed == ["editor"] and t.isChecked()


def test_the_arrows_move_along_the_rail_and_choose_the_tab():
    w = specimen()
    w.show()
    w.tabs[0].setFocus()
    QTest.keyClick(w.tabs[0], Qt.Key_Down)
    assert w.tabs[1].isChecked() and w.focusWidget() is w.tabs[1]
    QTest.keyClick(w.tabs[1], Qt.Key_Up)
    QTest.keyClick(w.tabs[0], Qt.Key_Up)  # (round the end)
    assert w.tabs[2].isChecked()


def test_a_menu_button_opens_its_list_from_the_keyboard(monkeypatch):
    shown = []
    monkeypatch.setattr(bb.MenuButton, "showMenu", lambda self: shown.append(1))
    b = bb.MenuButton()
    b.show()
    for key, mods in ((Qt.Key_Down, Qt.NoModifier), (Qt.Key_F4, Qt.NoModifier), (Qt.Key_Return, Qt.NoModifier), (Qt.Key_Enter, Qt.NoModifier),
                      (Qt.Key_Menu, Qt.NoModifier), (Qt.Key_F10, Qt.ShiftModifier)):
        QTest.keyClick(b, key, mods)
    assert len(shown) == 6


def test_the_words_of_a_control_that_does_not_apply_are_paler():
    from PySide6.QtWidgets import QLabel

    w = specimen()
    w.show()
    lab = next(x for x in w.findChildren(QLabel) if x.text() == "Copy to clipboard")

    def ink(label):
        img = QImage(label.size(), QImage.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        label.render(img)
        dark = [img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).lightness() < 200]
        return min(c.lightness() for c in dark)

    on = ink(lab)
    lab.setEnabled(False)
    assert ink(lab) > on + 30
    assert "QLabel:disabled" in bb.stylesheet() and bb.NAVY_FADED in bb.stylesheet()


def test_a_held_return_presses_once_not_again_and_again():
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    w = specimen()
    w.show()
    pressed = []
    w.editor.clicked.connect(lambda: pressed.append(1))
    t = w.toggles[1]
    first = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r", False, 1)
    repeat = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r", True, 1)
    for target in (w.editor, t):
        QApplication.sendEvent(target, first)
        QApplication.sendEvent(target, repeat)
        QApplication.sendEvent(target, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r", True, 1))
    assert pressed == [1] and t.isChecked()  # (one press each)
