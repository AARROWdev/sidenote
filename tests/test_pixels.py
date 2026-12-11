"""Choosing and changing pixels: masks, the magic wand, moving, deleting, copying, flood fill and the eraser."""
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

import pixels
from conftest import noise_image
from document import Document, Item


def board():
    """100 x 80: white, with a red square (20..49, 20..49) and a blue bar (60..99, 0..9)."""
    img = QImage(100, 80, QImage.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.fillRect(QRect(20, 20, 30, 30), QColor("#ff0000"))
    p.fillRect(QRect(60, 0, 40, 10), QColor("#0000ff"))
    p.end()
    return img


def chosen(mask, x, y):
    return mask.pixelColor(x, y).alpha() == 255


def test_rectangle_ellipse_and_free_masks_cover_the_right_pixels():
    r = pixels.rect_mask(board().size(), QRect(10, 10, 20, 20))
    assert chosen(r, 10, 10) and chosen(r, 29, 29) and not chosen(r, 30, 30) and not chosen(r, 9, 9)
    assert pixels.bounds(r) == QRect(10, 10, 20, 20)
    e = pixels.ellipse_mask(board().size(), QRect(10, 10, 40, 40))
    assert chosen(e, 30, 30) and not chosen(e, 11, 11) and not chosen(e, 48, 48)  # the corners of its rectangle are not in it
    f = pixels.free_mask(board().size(), [(10, 10), (60, 10), (10, 60)])
    assert chosen(f, 20, 20) and not chosen(f, 55, 55)
    assert pixels.is_empty(pixels.free_mask(board().size(), [(1, 1), (2, 2)])) and pixels.is_empty(None)
    inv = pixels.invert(r)
    assert not chosen(inv, 15, 15) and chosen(inv, 0, 0) and chosen(inv, 99, 79)


def test_the_wand_takes_the_joined_area_or_every_pixel_of_that_color_within_the_tolerance():
    img = board()
    red = pixels.wand_mask(img, 30, 30, 0)
    assert pixels.bounds(red) == QRect(20, 20, 30, 30)
    white = pixels.wand_mask(img, 5, 5, 0)
    assert chosen(white, 5, 5) and not chosen(white, 30, 30) and not chosen(white, 70, 5)
    p = QPainter(img)
    p.fillRect(QRect(0, 60, 100, 4), QColor("#ff0000"))  # a second red area, not joined to the first
    p.end()
    assert not chosen(pixels.wand_mask(img, 30, 30, 0, True), 5, 61) and chosen(pixels.wand_mask(img, 30, 30, 0, False), 5, 61)
    near = QImage(img)
    near.setPixelColor(25, 25, QColor(250, 5, 5))  # almost red
    assert not chosen(pixels.wand_mask(near, 30, 30, 0), 25, 25) and chosen(pixels.wand_mask(near, 30, 30, 20), 25, 25)
    assert pixels.wand_mask(img, -1, 5) is None and pixels.wand_mask(img, 5, 500) is None


def test_the_wand_follows_a_ring_and_stays_inside_it():
    img = QImage(30, 30, QImage.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(QColor("black"))
    p.drawRect(5, 5, 20, 20)
    p.end()
    inside = pixels.wand_mask(img, 15, 15, 0)
    assert chosen(inside, 15, 15) and not chosen(inside, 2, 2) and not chosen(inside, 5, 5)
    assert pixels.bounds(inside) == QRect(6, 6, 19, 19)


def test_delete_leaves_transparent_or_a_color_and_is_one_undo_step():
    d = Document(board())
    m = pixels.rect_mask(d.base.size(), QRect(20, 20, 30, 30))
    assert d.delete_pixels(m) and d.base.pixelColor(30, 30).alpha() == 0 and d.base.pixelColor(5, 5) == QColor("white")
    d.undo()
    assert d.base.pixelColor(30, 30) == QColor("#ff0000")
    assert d.delete_pixels(m, "#00ff00") and d.base.pixelColor(30, 30) == QColor("#00ff00")
    assert not d.delete_pixels(pixels.new_mask(d.base.size()))
    assert not d.delete_pixels(pixels.rect_mask(QImage(5, 5, QImage.Format_ARGB32).size(), QRect(0, 0, 2, 2)))  # a mask of another size


def test_move_lifts_the_pixels_and_sets_them_down_leaving_transparent_or_flat_color_behind():
    d = Document(board())
    m = pixels.wand_mask(d.base, 30, 30, 0)
    assert d.move_pixels(m, 40, 10, "")
    assert d.base.pixelColor(70, 40) == QColor("#ff0000") and d.base.pixelColor(30, 30).alpha() == 0  # moved; the hole is clear
    assert d.base.pixelColor(65, 5) == QColor("#0000ff") and d.base.pixelColor(5, 5) == QColor("white")
    d.undo()
    assert d.move_pixels(m, -10, 0, "#112233")
    assert d.base.pixelColor(15, 30) == QColor("#ff0000") and d.base.pixelColor(45, 30) == QColor("#112233")
    assert not d.move_pixels(m, 0, 0)
    d.undo()
    assert d.move_pixels(m, 200, 0)  # carried off the edge: lost, not an error
    assert d.base.pixelColor(30, 30).alpha() == 0 and d.base.size() == board().size()


def test_copy_gives_the_chosen_pixels_only_and_changes_nothing():
    d = Document(board())
    before = d.base.copy()
    m = pixels.ellipse_mask(d.base.size(), QRect(20, 20, 30, 30))
    got = d.copy_pixels(m)
    assert abs(got.width() - 30) <= 1 and abs(got.height() - 30) <= 1 and got.pixelColor(15, 15) == QColor("#ff0000") and got.pixelColor(0, 0).alpha() == 0
    assert d.base == before and not d.can_undo()
    assert d.copy_pixels(pixels.new_mask(d.base.size())).isNull()


def test_flood_fill_and_the_eraser():
    d = Document(board())
    assert d.flood_fill(5, 5, "#00ff00", 0)
    assert d.base.pixelColor(5, 5) == QColor("#00ff00") and d.base.pixelColor(30, 30) == QColor("#ff0000") and d.base.pixelColor(70, 5) == QColor("#0000ff")
    assert not d.flood_fill(-5, 5, "#000000")
    d.undo()
    assert d.erase([(30, 30), (45, 30)], 6) and d.base.pixelColor(38, 30).alpha() == 0 and d.base.pixelColor(38, 45) == QColor("#ff0000")
    assert d.erase([(5, 5)], 8) and d.base.pixelColor(5, 5).alpha() == 0
    assert not d.erase([], 5)


def test_marks_stay_where_they_are_and_undo_walks_back_through_pixel_edits():
    d = Document(board())
    d.add(Item("box", x=1, y=1, x2=9, y2=9))
    d.move_pixels(pixels.wand_mask(d.base, 30, 30, 0), 10, 10)
    d.flood_fill(5, 5, "#ffff00", 0)
    assert d.items[0].x == 1 and len(d.items) == 1
    d.undo()
    d.undo()
    assert d.base.pixelColor(30, 30) == QColor("#ff0000") and d.base.pixelColor(5, 5) == QColor("white")


def test_a_redaction_stays_redacted_whatever_is_done_after_it():
    d = Document(noise_image(60, 60, seed=3))
    original = d.base.pixelColor(10, 10)
    d.redact(QRect(0, 0, 30, 30))
    d.seal()  # (the editor does this at once: the redaction is final)
    d.flood_fill(10, 10, "#ffffff", 255)
    d.move_pixels(pixels.rect_mask(d.base.size(), QRect(0, 0, 30, 30)), 5, 5)
    d.erase([(10, 10)], 4)
    while d.can_undo():
        d.undo()
    assert d.base.pixelColor(10, 10) != original  # no way back to the pixels the redaction destroyed


def test_a_click_with_the_eraser_clears_as_wide_as_a_drag_of_the_same_size():
    img = QImage(200, 60, QImage.Format_ARGB32)
    img.fill(QColor("#ff0000"))
    click = pixels.erased(img, [(50, 30)], 20)
    drag = pixels.erased(img, [(120, 30), (121, 30)], 20)
    w_click = sum(1 for x in range(200) if click.pixelColor(x, 30).alpha() == 0)
    w_drag = sum(1 for x in range(200) if drag.pixelColor(x, 30).alpha() == 0)
    assert abs(w_click - 20) <= 2 and abs(w_drag - 21) <= 2


def _reference_wand(img, x, y, tol, contiguous):
    w, h = img.width(), img.height()
    ref = img.pixelColor(x, y)

    def like(px, py):
        c = img.pixelColor(px, py)
        return all(abs(a - b) <= tol for a, b in ((c.red(), ref.red()), (c.green(), ref.green()), (c.blue(), ref.blue()), (c.alpha(), ref.alpha())))

    if not contiguous:
        return {(px, py) for py in range(h) for px in range(w) if like(px, py)}
    seen, todo = set(), [(x, y)]
    while todo:
        px, py = todo.pop()
        if (px, py) in seen or not (0 <= px < w and 0 <= py < h) or not like(px, py):
            continue
        seen.add((px, py))
        todo += [(px + 1, py), (px - 1, py), (px, py + 1), (px, py - 1)]
    return seen


def test_the_wand_agrees_with_a_plain_pixel_by_pixel_flood_on_awkward_shapes():
    import random

    rnd = random.Random(7)
    for w, h in ((37, 29), (61, 40), (16, 16)):  # (odd widths too)
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(QColor("#ffffff"))
        p = QPainter(img)
        for _ in range(25):
            c = QColor(rnd.choice(["#ffffff", "#000000", "#101010", "#f0f0f0", "#ff0000"]))
            p.fillRect(rnd.randrange(w), rnd.randrange(h), rnd.randrange(1, 10), rnd.randrange(1, 10), c)
        p.end()
        for tol in (0, 20):
            for contiguous in (True, False):
                x, y = rnd.randrange(w), rnd.randrange(h)
                got = pixels.wand_mask(img, x, y, tol, contiguous)
                have = {(px, py) for py in range(h) for px in range(w) if got.pixelColor(px, py).alpha() == 255}
                assert have == _reference_wand(img, x, y, tol, contiguous), (w, h, tol, contiguous)


def test_a_big_picture_is_done_in_well_under_a_few_seconds():
    import time

    img = QImage(3000, 2000, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    t = time.time()
    m = pixels.wand_mask(img, 5, 5, 24)
    assert pixels.bounds(m) == img.rect() and time.time() - t < 3.0
