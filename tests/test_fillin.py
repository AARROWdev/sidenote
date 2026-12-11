"""filling a place from what is round it (content-aware fill) and Move and fill. Made-up pictures only; nothing leaves the process."""
import time

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

import fillin
import pixels
from conftest import noise_image
from document import AROUND, Document


def flat(w=200, h=120, color="#336699"):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(color))
    return img


def rgb(img, x, y):
    return QColor(img.pixel(x, y)).getRgb()[:3]


def near(a, b, tol=3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def gradient(w=300, h=200):
    img = QImage(w, h, QImage.Format_ARGB32)
    for y in range(h):
        for x in range(w):
            img.setPixelColor(x, y, QColor(x * 255 // w, y * 255 // h, 128))
    return img


def stripes(w=300, h=200):
    """Rows of two grays of 12 pixels each, with dark ticks every 24 rows in every other 50 columns: a pattern that repeats, so a part can match."""
    img = QImage(w, h, QImage.Format_ARGB32)
    for y in range(h):
        for x in range(w):
            c = QColor("#ffffff") if (y // 12) % 2 == 0 else QColor("#dddddd")
            if (x // 50) % 2 == 0 and (y % 24) < 3:
                c = QColor("#222222")
            img.setPixelColor(x, y, c)
    return img


def test_a_flat_background_is_filled_with_its_own_color_and_nothing_outside_the_hole_changes():
    img = flat()
    p = QPainter(img)
    p.fillRect(60, 30, 80, 50, QColor("#ff0000"))
    p.end()
    mask = pixels.rect_mask(img.size(), QRect(60, 30, 80, 50))
    out = fillin.smooth_fill(img, mask)
    for x, y in ((60, 30), (100, 55), (139, 79), (70, 40)):
        assert near(rgb(out, x, y), (0x33, 0x66, 0x99)), (x, y, rgb(out, x, y))
    outside = [(x, y) for x in range(0, 200, 7) for y in range(0, 120, 7) if not (60 <= x < 140 and 30 <= y < 80)]
    assert all(out.pixel(x, y) == img.pixel(x, y) for x, y in outside), "only the chosen pixels change"


def test_a_gradient_is_carried_across_the_hole_and_a_ragged_hole_works_too():
    ref = gradient()
    img = ref.copy()
    p = QPainter(img)
    p.fillRect(100, 80, 60, 30, QColor("#000000"))
    p.end()
    out = fillin.smooth_fill(img, pixels.rect_mask(img.size(), QRect(100, 80, 60, 30)))
    worst = max(max(abs(a - b) for a, b in zip(rgb(out, x, y), rgb(ref, x, y))) for x in range(100, 160, 3) for y in range(80, 110, 3))
    assert worst <= 12, worst
    ragged = pixels.ellipse_mask(img.size(), QRect(90, 70, 80, 50))
    o2 = fillin.smooth_fill(ref.copy(), ragged)
    assert near(rgb(o2, 130, 95), rgb(ref, 130, 95), 8)


def test_nothing_left_round_it_is_said_and_a_whole_picture_chosen_is_refused():
    img = flat(40, 30)
    assert fillin.smooth_fill(img, pixels.rect_mask(img.size(), img.rect())) is None
    out, why = fillin.fill_area(img, pixels.rect_mask(img.size(), img.rect()))
    assert out is None and "nothing left" in why.lower()
    out, why = fillin.fill_area(img, pixels.new_mask(img.size()))
    assert out is None and "choose" in why.lower()


def test_a_repeating_pattern_is_filled_by_copying_the_part_that_matches_exactly():
    ref = stripes()
    img = ref.copy()
    p = QPainter(img)
    p.fillRect(60, 90, 40, 14, QColor("#00ff00"))
    p.end()
    out, how = fillin.fill_area(img, pixels.rect_mask(img.size(), QRect(60, 90, 40, 14)))
    assert "copying a part" in how
    assert all(out.pixel(x, y) == ref.pixel(x, y) for x in range(60, 100) for y in range(90, 104)), "the ticks and the rows continue exactly"


def test_noise_has_no_matching_part_so_it_is_filled_smoothly_not_copied():
    img = noise_image(160, 100, seed=7)
    out, how = fillin.fill_area(img, pixels.rect_mask(img.size(), QRect(60, 40, 30, 20)))
    assert out is not None and "smoothly" in how


def test_a_fill_is_fast_enough_for_a_big_picture():
    img = flat(1920, 1080)
    t = time.time()
    out, how = fillin.fill_area(img, pixels.rect_mask(img.size(), QRect(500, 300, 600, 400)))
    assert time.time() - t < 3.0 and near(rgb(out, 700, 500), (0x33, 0x66, 0x99), 4)


def test_a_fill_never_reads_what_a_redaction_destroyed():
    """Filling over a redacted block cannot bring its pixels back: the block is already black in the picture, so the fill comes from what is round it."""
    img = noise_image(120, 80, seed=3)
    d = Document(img, "x")
    secret = d.base.copy(QRect(40, 30, 30, 20))
    assert d.redact(QRect(40, 30, 30, 20))
    assert d.fill_from_around(pixels.rect_mask(d.base.size(), QRect(40, 30, 30, 20)))
    now = d.base.copy(QRect(40, 30, 30, 20))
    assert now != secret and now != img.copy(QRect(40, 30, 30, 20))
    same = sum(1 for x in range(30) for y in range(20) if now.pixel(x, y) == secret.pixel(x, y))
    assert same < 6, "the original pixels did not come back (random pixels agree only by chance)"


def test_move_and_fill_carries_the_object_and_fills_the_place_it_left():
    img = flat(200, 120)
    p = QPainter(img)
    p.fillRect(30, 30, 40, 30, QColor("#ff0000"))
    p.end()
    mask = pixels.rect_mask(img.size(), QRect(30, 30, 40, 30))
    out, how = fillin.move_and_fill(img, mask, 100, 40)
    assert near(rgb(out, 40, 40), (0x33, 0x66, 0x99)), "the old place is the background"
    assert rgb(out, 130, 70) == (255, 0, 0) and rgb(out, 169, 99) == (255, 0, 0), "the object is where it was carried"
    assert rgb(out, 170, 100) != (255, 0, 0) and rgb(out, 129, 69) != (255, 0, 0)
    assert fillin.move_and_fill(img, pixels.new_mask(img.size()), 5, 5)[0] is None


def test_the_document_does_it_in_one_undo_step_and_says_how():
    img = flat(200, 120)
    p = QPainter(img)
    p.fillRect(30, 30, 40, 30, QColor("#ff0000"))
    p.end()
    d = Document(img, "x")
    mask = pixels.rect_mask(d.base.size(), QRect(30, 30, 40, 30))
    assert d.move_pixels(mask, 100, 40, AROUND) and "Filled" in d.fill_note
    assert near(rgb(d.base, 40, 40), (0x33, 0x66, 0x99)) and rgb(d.base, 130, 70) == (255, 0, 0)
    d.undo()
    assert rgb(d.base, 40, 40) == (255, 0, 0) and rgb(d.base, 130, 70) != (255, 0, 0)
    assert d.delete_pixels(mask, AROUND) and near(rgb(d.base, 40, 40), (0x33, 0x66, 0x99))
    d.undo()
    assert d.fill_from_around(mask) and d.fill_from_around(pixels.new_mask(d.base.size())) == "" and "Choose" in d.fill_note
    whole = pixels.rect_mask(d.base.size(), d.base.rect())
    assert not d.delete_pixels(whole, AROUND) and "nothing left" in d.fill_note.lower()


def test_the_canvas_uses_it_for_the_third_choice_of_what_moved_pixels_leave():
    from PySide6.QtCore import QPointF

    from canvas import Canvas

    img = flat(200, 120)
    p = QPainter(img)
    p.fillRect(30, 30, 40, 30, QColor("#ff0000"))
    p.end()
    cv = Canvas(Document(img, "x"))
    said = []
    cv.message.connect(said.append)
    cv.set_selection(pixels.rect_mask(cv.doc.base.size(), QRect(30, 30, 40, 30)))
    cv.pixel_behind = "around"
    cv.set_tool("sel_rect")
    cv.press(QPointF(40, 40))
    cv.move(QPointF(140, 80))
    cv.release(QPointF(140, 80))
    assert near(rgb(cv.doc.base, 40, 40), (0x33, 0x66, 0x99)) and rgb(cv.doc.base, 130, 70) == (255, 0, 0)
    assert said and "Filled" in said[-1]
    cv.set_selection(pixels.rect_mask(cv.doc.base.size(), QRect(110, 70, 40, 30)))
    assert cv.delete_pixels() and near(rgb(cv.doc.base, 130, 70), (0x33, 0x66, 0x99))
    cv.set_selection(None)
    cv.pixel_behind = ""
    assert not cv.fill_around()
    cv.close()


def test_a_step_words_control_that_is_filled_over_loses_its_words():
    import steps

    d = Document(flat(200, 120), "Click the “Save” button")
    d.step = {"n": 2, "verb": "Click", "words": "Click the “Save” button", "named": True, "rect": [30, 30, 40, 30], "click": [50, 45]}
    d.add_pin = None
    assert d.fill_from_around(pixels.rect_mask(d.base.size(), QRect(30, 30, 40, 30))) or True
    # (a flat picture is identical before and after: the words only go when the pixels at the control really changed)
    p = QPainter(d.base)
    p.fillRect(30, 30, 40, 30, QColor("#ff0000"))
    p.end()
    assert d.fill_from_around(pixels.rect_mask(d.base.size(), QRect(30, 30, 40, 30)))
    assert d.step["words"] == "Click here (step 2)" and "Save" not in d.title


# ----
def icon_grid(spacing, cols=5, rows=3, size=30):
    colors = ["#cc2288", "#2222cc", "#555555", "#22aa44", "#dd8800", "#008899"]
    img = QImage(spacing * (cols + 1), spacing * (rows + 1), QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    n = 0
    for r in range(rows):
        for c in range(cols):
            p.fillRect(spacing * (c + 1) - size // 2, spacing * (r + 1) - size // 2, size, size, QColor(colors[n % len(colors)]))
            n += 1
    p.end()
    return img, QRect(spacing * 3 - size // 2 - 2, spacing * 2 - size // 2 - 2, size + 4, size + 4)  # the middle icon, with a margin


@pytest.mark.parametrize("spacing", [60, 80, 120])
def test_taking_one_icon_out_of_a_grid_on_a_plain_background_leaves_the_place_plain_not_the_next_icon(spacing):
    img, hole = icon_grid(spacing)
    out, how = fillin.fill_area(img, _rect_mask(img, hole))
    assert out is not None and "copying" not in how, how
    assert all(near(rgb(out, x, y), (255, 255, 255), 0) for x in range(hole.left(), hole.right() + 1, 2) for y in range(hole.top(), hole.bottom() + 1, 2))
    assert out.pixel(0, 0) == img.pixel(0, 0)


def _rect_mask(img, rect):
    m = pixels.new_mask(img.size())
    p = QPainter(m)
    p.fillRect(rect, QColor(255, 255, 255))
    p.end()
    return m


def test_a_ring_that_is_not_plain_still_copies_a_repeating_pattern_but_never_something_that_is_not_round_the_hole():
    img = stripes()
    hole = QRect(120, 80, 40, 30)
    out, how = fillin.fill_area(img, _rect_mask(img, hole))
    assert "copying" in how, "stripes are a pattern: a part of the picture matches"
    # a gradient with a bright red box elsewhere: the ring round the hole is not plain, and a copy would bring the red box into it
    g = gradient()
    p = QPainter(g)
    p.fillRect(220, 140, 40, 30, QColor("#ff0000"))
    p.end()
    box = QRect(100, 100, 40, 30)
    out, how = fillin.fill_area(g, _rect_mask(g, box))
    assert out is not None
    assert not any(rgb(out, x, y)[0] > 200 and rgb(out, x, y)[1] < 60 for x in range(box.left(), box.right(), 3) for y in range(box.top(), box.bottom(), 3))


def test_a_hole_in_a_transparent_area_stays_transparent_and_one_at_the_edge_of_an_object_takes_the_objects_color():
    img = QImage(200, 100, QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setCompositionMode(QPainter.CompositionMode_Source)
    p.fillRect(0, 0, 100, 100, QColor(255, 220, 0, 255))  # an opaque yellow left half, a transparent right half
    p.end()
    inside_clear = _rect_mask(img, QRect(150, 40, 20, 20))
    out, _ = fillin.fill_area(img, inside_clear)
    assert all(out.pixelColor(x, y).alpha() == 0 for x in range(150, 170, 3) for y in range(40, 60, 3)), "still transparent, not opaque black"
    assert all(out.pixel(x, y) == 0 for x in range(150, 170, 3) for y in range(40, 60, 3)), "and with no color left in it"
    straddle = _rect_mask(img, QRect(90, 40, 20, 20))
    out, _ = fillin.fill_area(img, straddle)
    left, right = out.pixelColor(92, 50), out.pixelColor(107, 50)
    assert left.alpha() > 200 and near((left.red(), left.green(), left.blue()), (255, 220, 0), 12), "the object's color on the object's side"
    assert right.alpha() < 60, "and clear on the far side"
    assert all(out.pixelColor(x, y).red() > 180 or out.pixelColor(x, y).alpha() < 60 for x in range(90, 110) for y in range(40, 60)), "never opaque black"
    opaque = _rect_mask(img, QRect(20, 20, 20, 20))
    out, _ = fillin.fill_area(img, opaque)
    assert near(rgb(out, 30, 30), (255, 220, 0), 3) and out.pixelColor(30, 30).alpha() == 255, "an opaque area is filled as before"


def test_taking_out_in_a_document_with_transparency_keeps_it_transparent_through_the_whole_edit():
    img = QImage(120, 80, QImage.Format_ARGB32)
    img.fill(0)
    d = Document(img)
    mask = _rect_mask(img, QRect(50, 30, 20, 20))
    assert d.fill_from_around(mask)
    assert all(d.base.pixelColor(x, y).alpha() == 0 for x in range(50, 70, 4) for y in range(30, 50, 4))


MEASURE = r'''
import ctypes, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, ROOT)
from ctypes import wintypes
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication
app = QApplication([])
import fillin, pixels

class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
def peak():
    pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    ps = ctypes.WinDLL("psapi")
    ps.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    ps.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PeakWorkingSetSize

W, H = 7000, 5500  # 38.5 million pixels
img = QImage(W, H, QImage.Format_ARGB32)
img.fill(QColor("#336699"))
p = QPainter(img); p.fillRect(3000, 2000, 60, 40, QColor("#ffcc00")); p.end()
mask = pixels.new_mask(img.size())
q = QPainter(mask); q.fillRect(QRect(2995, 1995, 70, 50), QColor(255, 255, 255)); q.end()
before = peak()
t = time.time()
out, how = fillin.fill_area(img, mask)
dt = time.time() - t
print(round(dt, 2), (peak() - before) // (1024 * 1024), out is not None and out.pixelColor(3020, 2020).getRgb()[:3] == (0x33, 0x66, 0x99), how)
'''


def test_a_small_hole_in_a_very_big_picture_fills_fast_and_in_little_memory():
    # the cost is the hole's, not the picture's: 38 million pixels (154 MB), one 70 x 50 hole
    import subprocess
    import sys

    root = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-I", "-c", "ROOT = " + repr(root) + chr(10) + MEASURE], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-800:]
    secs, extra_mb, ok, how = r.stdout.strip().split(" ", 3)
    assert ok == "True", how
    assert float(secs) < 3.0, secs
    assert int(extra_mb) < 1.5 * 154, f"{extra_mb} MB more than the picture itself"


def test_a_hole_over_forty_million_pixels_is_refused_with_a_sentence():
    img = QImage(7000, 6000, QImage.Format_ARGB32)  # 42 million pixels, all chosen but a border
    img.fill(QColor("#336699"))
    mask = pixels.new_mask(img.size())
    p = QPainter(mask)
    p.fillRect(QRect(10, 10, 6980, 5980), QColor(255, 255, 255))
    p.end()
    out, how = fillin.fill_area(img, mask)
    assert out is None and "too big" in how


def test_the_word_for_fill_from_around_is_defined_in_one_place():
    import inspect

    import document

    assert document.AROUND is fillin.AROUND
    assert 'AROUND = "around"' not in inspect.getsource(document), "document.py takes it from fillin.py"


def test_a_sentence_left_by_one_fill_is_not_said_again_for_the_next_action_that_does_nothing():
    img = flat()
    d = Document(img)
    assert d.fill_from_around(_rect_mask(img, QRect(10, 10, 20, 20))) and d.fill_note
    empty = pixels.new_mask(img.size())
    assert not d.delete_pixels(empty, AROUND) and d.fill_note == ""
    assert d.fill_from_around(_rect_mask(img, QRect(40, 40, 20, 20))) and d.fill_note
    assert not d.move_pixels(empty, 5, 5, AROUND) and d.fill_note == ""
    assert d.fill_from_around(_rect_mask(img, QRect(70, 40, 20, 20))) and d.fill_note
    assert d.replace_words(QRect(500, 500, 5, 5), "x") == "" and "no words" in d.fill_note.lower()
    d.fill_note = "old sentence"
    assert not d.replace_words(QRect(500, 500, 5, 5), "x") and d.fill_note != "old sentence"


# ----
def panel_on_white():
    """A gradient panel (blue at the top left, orange at the bottom right) on a white page."""
    img = QImage(300, 200, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    for y in range(40, 160):
        for x in range(50, 250):
            img.setPixelColor(x, y, QColor(30 + (x - 50), 54 + (y - 40) // 2, 92 + (250 - x) // 2 - (y - 40) // 3))
    return img


def two_corner_mask(img):
    m = pixels.new_mask(img.size())
    p = QPainter(m)
    p.fillRect(QRect(50, 40, 20, 14), QColor(255, 255, 255))  # the panel's top left corner
    p.fillRect(QRect(230, 146, 20, 14), QColor(255, 255, 255))  # and its bottom right corner: the box of both is exactly the panel, and the ring outside it is the white page
    p.end()
    return m


def test_two_small_holes_in_the_corners_of_a_panel_are_filled_from_the_panel_not_painted_with_the_page_color_round_the_whole_choice():
    img = panel_on_white()
    out, how = fillin.fill_area(img, two_corner_mask(img))
    assert out is not None and "plain color" not in how, how
    for (x, y) in ((60, 47), (240, 153)):
        got, beside = rgb(out, x, y), rgb(img, x + (25 if x < 100 else -25), y)
        assert got != (255, 255, 255) and max(abs(a - b) for a, b in zip(got, beside)) < 130, f"({x},{y}) {got} beside the panel {beside}: {how}"
        assert min(got) < 200, "not the page's white or near it"


def test_one_plain_hole_and_a_choice_with_two_holes_in_one_plain_color_still_give_that_color():
    img = flat(300, 200)
    m = pixels.new_mask(img.size())
    p = QPainter(m)
    p.fillRect(QRect(20, 20, 30, 30), QColor(255, 255, 255))
    p.fillRect(QRect(200, 120, 30, 30), QColor(255, 255, 255))
    p.end()
    out, how = fillin.fill_area(img, m)
    assert "plain color" in how and rgb(out, 30, 30) == (0x33, 0x66, 0x99) and rgb(out, 210, 130) == (0x33, 0x66, 0x99)


def test_what_touches_a_big_hole_is_read_along_its_edge_not_through_its_inside():
    import os as _os

    img = QImage(_os.urandom(3200 * 3200 * 4), 3200, 3200, 3200 * 4, QImage.Format_RGB32).copy()  # random pixels, a 10 million pixel hole
    m = pixels.rect_mask(img.size(), QRect(100, 100, 3000, 3000))
    t = time.time()
    color, spread = fillin.ring_color(img, m)
    assert time.time() - t < 0.5, "it took the hole's inside as well"
    assert spread > 50
    assert len(fillin.neighbour_pixels(img, m)) < 3000


def test_a_picture_over_sixty_million_pixels_is_refused_for_a_fill_with_a_sentence():
    from PySide6.QtGui import QImage as _QImage

    big = _QImage(8000, 7600, _QImage.Format_Grayscale8)  # 60.8 million pixels, one byte each: a cheap picture to make
    out, how = fillin.fill_area(big, pixels.rect_mask(big.size(), QRect(10, 10, 50, 50)))
    assert out is None and "too big" in how and "Crop" in how
