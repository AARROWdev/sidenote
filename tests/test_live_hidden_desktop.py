"""The real screen grab, the real window list and the real hotkey message, run on a hidden desktop: never on the person's screen."""
import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope="module")
def probe():
    from hidden import run_on_hidden_desktop

    try:
        res = run_on_hidden_desktop(os.path.join(HERE, "live_probe.py"))
    except OSError as e:
        pytest.skip(str(e))
    assert res and "fatal" not in res, res
    return res


def test_the_probe_ran_on_a_real_screen_that_is_not_the_persons(probe):
    assert probe["platform"] == "windows"
    assert probe["screens"], "the hidden desktop has a screen of its own"


def test_the_real_grab_returns_a_picture_of_that_screen(probe):
    # Windows does not draw windows of a hidden desktop to the screen, so the pixels of a real grab are checked in the Sandbox
    # (tests/sandbox_selftest.py, with the packaged program); here only that the real calls work and give the screen's size.
    g = probe["steps"]["grab"]
    assert "error" not in g, g
    # every screen joined: from the leftmost edge to the rightmost, and from the top-most to the lowest
    left = min(round(x * r) for x, y, w, h, r in probe["screens"])
    right = max(round((x + w) * r) for x, y, w, h, r in probe["screens"])
    top = min(round(y * r) for x, y, w, h, r in probe["screens"])
    bottom = max(round((y + h) * r) for x, y, w, h, r in probe["screens"])
    assert g["size"] == [right - left, bottom - top] and g["origin"] == [left, top]


def test_the_real_window_list_offers_the_window_with_its_true_area(probe):
    w = probe["steps"]["windows"]
    assert "error" not in w, w
    assert len(w["mine"]) == 1
    x, y, width, height = w["mine"][0]
    sx, sy, sw_, sh = probe["swatch"]
    # the area the window really occupies: the client area plus its title bar and thin borders, not the invisible resize margin
    assert sw_ <= width <= sw_ + 16 and sh <= height <= sh + 60
    assert abs(x - sx) <= 8 and sy - 60 <= y <= sy + 2


def test_a_whole_screen_capture_ends_in_the_editor_with_the_real_pixels(probe):
    f = probe["steps"]["flow_screen"]
    assert "error" not in f, f
    assert f["size"][0] > 400 and f["size"][1] > 300


def test_a_window_capture_keeps_just_that_window(probe):
    f = probe["steps"]["flow_window"]
    assert "error" not in f, f
    assert f["mine"] == 1
    assert probe["swatch"][2] <= f["size"][0] <= probe["swatch"][2] + 16
    assert probe["swatch"][3] <= f["size"][1] <= probe["swatch"][3] + 60


def test_the_hotkey_message_reaches_the_program(probe):
    h = probe["steps"]["hotkey"]
    assert h.get("ok") is True and h["seen"] == ["region"], h
