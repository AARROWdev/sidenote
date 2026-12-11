"""The dusk look (skin.py): twenty presets, every text pair at a contrast of 4.5 or more, Inter from the program's own files."""
import os
import re

import pytest
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

import skin


def test_there_are_twenty_presets_with_distinct_names_and_gradients():
    assert len(skin.PRESETS) == 20
    assert len(set(skin.names())) == 20
    assert len({p[1] for p in skin.PRESETS}) == 20
    assert skin.names()[0] == "Soft dusk"  # number 1 is the default


def test_every_text_pair_of_every_preset_reaches_4_5():
    rows = skin.contrast_report()
    assert len(rows) == 20 * 23
    low = [(n, what, round(got, 2)) for n, what, got, need in rows if got < need]
    assert not low, low
    assert min(got for _n, _w, got, _need in rows) >= 4.5


def test_the_contrast_is_measured_on_the_real_gradient_not_one_color():
    """The lightest stop of the gradient is the hardest background: a pair that passes on the first stop alone must still be held to the last."""
    t = skin.theme(8)  # Periwinkle haze has the lightest stops
    last = skin.blend(t["glass"], t["bg"][2])
    assert skin.ratio(t["muted"], last) >= 4.5
    assert skin.ratio(t["text"], t["bg"][2]) >= 4.5


DESIGNED = {  # the gradient of each look as designed: a pair that fails is never mended by darkening these
    1: (('#1e2a63', '#40367f', '#8a4f8e'), "#e8a088"),
    2: (('#141a45', '#2c2a6e', '#8c3f7a'), "#f0899a"),
    3: (('#0b2a5b', '#1b4f8f', '#3a67a0'), "#ff8a6b"),
    4: (('#1c1f63', '#35307f', '#5a3f8f'), "#f2c26b"),
    5: (('#0d3d4f', '#2a4f7d', '#6a58a8'), "#c9a3ff"),
    6: (('#06223d', '#0d3a5e', '#14507a'), "#ff9a3c"),
    7: (('#0a2a3f', '#16506a', '#4a4a9a'), "#7fe8b5"),
    8: (('#27327a', '#4a52a8', '#605e9c'), "#f4c5e0"),
    9: (('#0e2f5a', '#245a8c', '#316c84'), "#ffd1a1"),
    10: (('#241a5c', '#4b2d86', '#8a45a0'), "#ffa8d0"),
    11: (('#0a1840', '#14286a', '#223c86'), "#ffb48a"),
    12: (('#12336b', '#2f5c98', '#54658a'), "#ffd6a0"),
    13: (('#2a1c55', '#5a3a82', '#954e7f'), "#ffb39a"),
    14: (('#16365e', '#386292', '#546484'), "#f7b8c8"),
    15: (('#0f2060', '#1f3a94', '#3b5cb8'), "#ff7f5a"),
    16: (('#0a3a44', '#176275', '#2e6c70'), "#f9d79a"),
    17: (('#1b1450', '#3a2178', '#6d3a9a'), "#ff9fe0"),
    18: (('#0c3a4a', '#1f5f7a', '#446879'), "#b8f0c8"),
    19: (('#1d2f6a', '#43457f', '#8e5179'), "#ffc6b8"),
    20: (('#13234f', '#2c3573', '#7a4a78'), "#ffcf75"),
}


@pytest.mark.parametrize("n", range(1, 21))
def test_the_gradient_and_the_glow_of_every_look_are_the_designed_ones(n):
    """nothing darkens the gradient to make a test pass: its three colors and the glow are exactly the designed ones."""
    t = skin.theme(n)
    stops, corner = DESIGNED[n]
    assert tuple(t["bg"]) == stops and t["corner"] == corner == skin.PRESETS[n - 1][2]


@pytest.mark.parametrize("n", range(1, 21))
def test_the_window_gradient_has_no_glow_and_the_words_that_can_meet_it_have_solid_ground(n):
    """the gradient of a window or dialog is the three colors only, so words anywhere on it are safe by construction; the glow is drawn only where
    none are (skin.paint_glow). Panels, faces and the status bar are still made for the glow, over the whole gradient."""
    t = skin.theme(n)
    g = skin.gradient(t)
    assert t["corner"] not in g and g.count("stop:") == 3 and "stop:1 " + t["bg"][2] in g
    for back in skin.spots(t["bg"], t["corner"]):
        panel = skin.blend(t["pane"], back)
        assert min(skin.ratio(t[k], panel) for k in ("text", "muted", "good", "bad", "heading")) >= 4.5  # a panel (glass, tinted) over the gradient
        assert skin.ratio(t["accent"], skin.blend(t["bar"], back)) >= 4.5  # the join badge in the status bar
        assert min(skin.ratio(t["text"], skin.blend(t["bar"], back)), skin.ratio(t["muted"], skin.blend(t["bar"], back))) >= 4.5
    for face in (t["face"], t["face_low"], t["face_hot"]):  # a button is solid: its words are on the face alone
        assert len(face) == 7 and skin.ratio(t["text"], face) >= 4.5
    assert len(t["tile_sel"]) == 7 and skin.ratio(t["sel_text"], t["tile_sel"]) >= 4.5  # (a chosen thumbnail is solid too)


def test_the_corner_glow_of_the_first_look_is_the_peach_one_and_is_not_in_the_window_gradient():
    t = skin.theme(1)
    assert skin.PRESETS[0][2] == "#e8a088" and t["corner"] not in skin.gradient(t)


def test_a_preset_number_that_is_not_one_to_twenty_is_the_default():
    for bad in (0, 21, -1, "3", 3.0, None, True, [1]):
        assert skin.clean(bad) == 1, bad
    assert skin.clean(7) == 7 and skin.clean(20) == 20


def test_inter_is_bundled_with_its_license():
    folder = skin.fonts_folder()
    for f in skin.FONT_FILES:
        assert os.path.getsize(os.path.join(folder, f)) > 100_000, f
    lic = open(os.path.join(folder, "Inter-OFL-LICENSE.txt"), encoding="utf-8").read()
    assert "SIL OPEN FONT LICENSE Version 1.1" in lic and "The Inter Project Authors" in lic


def test_apply_loads_inter_from_the_files_and_sets_the_palette_and_sheet():
    app = QApplication.instance() or QApplication([])
    t = skin.apply(app, 1)
    assert "Inter" in QFontDatabase.families() and app.font().family() == "Inter"
    assert t["name"] == "Soft dusk"
    sheet1 = app.styleSheet()
    assert t["bg"][0] in sheet1 and t["accent"] in sheet1
    skin.apply(app, 5)  # live: another preset replaces the colors, the font stays
    assert app.styleSheet() != sheet1 and skin.theme(5)["accent"] in app.styleSheet()
    assert app.palette().color(app.palette().ColorRole.Window).name() == skin.theme(5)["base_solid"]
    skin.apply(app, 1)


def test_the_sheet_keeps_the_words_of_a_split_button_clear_of_its_arrow():
    assert re.search(r'QToolButton\[popupMode="1"\]\s*\{\s*padding-right:26px', skin.stylesheet(skin.theme(1)))


def test_the_swatch_is_the_gradient_with_the_button_color_in_it():
    app = QApplication.instance() or QApplication([])
    pm = skin.swatch(3, 96, 22)
    assert (pm.width(), pm.height()) == (96, 22)
    img = pm.toImage()
    t = skin.theme(3)
    assert img.pixelColor(4, 3).name() != img.pixelColor(90, 18).name()  # a gradient, not one color
    assert img.pixelColor(96 - 7 - 5, 11).name() == t["accent"]  # the button color's dot
