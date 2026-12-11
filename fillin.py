"""Filling a place in a picture from what is around it: the "content-aware" fill that takes an object out, and Move and fill, which carries an object
somewhere else and fills the place it left. Classical, small and offline: no model, no download, no network.

Two ways, tried in this order by `fill_area`:
  * `patch_fill` looks for a part of the SAME picture that matches what surrounds the hole (a list of rows, a table, stripes, a repeated icon) and
    copies it in. It is used only when a part matches closely; otherwise it says so and nothing is copied.
  * `smooth_fill` carries the colors round the hole inwards (every level of a pyramid of smaller pictures hands its average to the level above),
    which is exact on a flat background and a good gradient otherwise.
Only the chosen pixels (the mask) ever change: everything outside it is the picture as it was. Neither way can bring back pixels a redaction
destroyed: they read the picture as it is now, and a hole filled over a redaction is filled from what is around it, never from what was under it.
"""
from __future__ import annotations

from typing import Optional, Tuple

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

import pixels

AROUND = "around"  # the value of "what is left behind" that means: fill it from what is around

PATCH_RING = 8  # pixels round the hole that a candidate part must match
PATCH_MAX_POINTS = 420  # how many of those pixels are compared
PATCH_GOOD = 9.0  # the mean difference (per color, 0 .. 255) under which a part counts as matching
PATCH_MAX_HOLE = 600  # a hole wider or taller than this is filled smoothly only
RING_FLAT = 10  # the ring round a hole is plain when nine in ten of its pixels are within this of their middle color (in every channel)
RING_EXACT = 3  # ... and it is one color, to be painted as it is, when they are within this
SMOOTH_MARGIN = 32  # the smooth fill reads this much of the picture round the hole (or half the hole's size, if that is more): the cost of a fill is the hole's, not the picture's
MAX_PICTURE_PIXELS = 60_000_000  # a bigger picture is refused (the fill works on a window, but the picture is copied once to put the result in)
MAX_HOLE_PIXELS = 40_000_000  # a hole whose bounding box is bigger than this is refused, as the wand and the fill bucket refuse a picture over it
PATCH_INSIDE_SHARE = 0.9  # the part copied must be made of the colors that are round the hole: at least this share of it


def _opaque(img: QImage) -> QImage:
    return img.convertToFormat(QImage.Format_RGB32)


def _gray(weights: QImage) -> QImage:
    """An opaque gray picture whose brightness is the weight (Alpha8, 0 .. 255) at each pixel."""
    g = QImage(weights.size(), QImage.Format_RGB32)
    g.fill(0)
    p = QPainter(g)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Plus)  # (white where the weight is, added to black)
        white = QImage(weights.size(), QImage.Format_ARGB32)
        white.fill(0xFFFFFFFF)
        pixels._apply_mask(white, weights)
        p.drawImage(0, 0, white)
    finally:
        p.end()
    return g


def _combined(base: QImage, layer: QImage, mode) -> QImage:
    out = base.copy()
    p = QPainter(out)
    try:
        p.setCompositionMode(mode)
        p.drawImage(0, 0, layer)
    finally:
        p.end()
    return out


def _stage(check) -> None:
    """The work stops here when Cancel was pressed (`check` raises); a no-op without one."""
    if check is not None:
        check()


def _pyramid_fill(color: QImage, weight: QImage, check=None) -> QImage:
    """`color` (known colors times how much they count, black where unknown) and `weight` (a gray picture: how much each pixel counts, 0 for the hole) come
    in; what comes out is the plain weighted average of the known colors spread over the whole picture: at the hole, smoothly from what is round it.
    Every level of a pyramid of smaller pictures keeps both; from the smallest level up, a level is its own known colors plus what the level below made, in
    the share that its own pixel is NOT known."""
    cs, ws = [color], [weight]
    while len(cs) < 18 and (cs[-1].width() > 1 or cs[-1].height() > 1):
        _stage(check)
        w2, h2 = max(1, (cs[-1].width() + 1) // 2), max(1, (cs[-1].height() + 1) // 2)
        cs.append(cs[-1].scaled(w2, h2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32))
        ws.append(ws[-1].scaled(w2, h2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32))
    acc = _combined(cs[-1], _inverted(ws[-1]), QPainter.CompositionMode_ColorDodge)  # (known colors / known share: their plain average)
    for c, w in zip(reversed(cs[:-1]), reversed(ws[:-1])):
        _stage(check)
        up = acc.scaled(c.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
        up = _combined(up, _inverted(w), QPainter.CompositionMode_Multiply)  # (what the level below may give: the share that is NOT known)
        acc = _combined(up, c, QPainter.CompositionMode_Plus)
    return acc


def smooth_fill(img: QImage, mask: QImage, check=None) -> Optional[QImage]:
    """The picture with the chosen pixels filled by the colors round them, smoothly. None when nothing is left to fill from (the whole picture
    is chosen). A picture with transparent parts is filled in its colors AND its transparency (see _smooth_fill_with_alpha)."""
    if pixels.is_empty(mask) or mask.size() != img.size():
        return None
    known = pixels.invert(mask)
    if pixels.is_empty(known):
        return None
    if not _opaque_all(img):
        return _smooth_fill_with_alpha(img, mask, known, check)
    color = _opaque(img).convertToFormat(QImage.Format_ARGB32)
    pixels._apply_mask(color, known)
    color = _opaque(_combined(_black(img.size()), color, QPainter.CompositionMode_SourceOver))  # (unknown pixels black)
    acc = _levelled(_pyramid_fill(color, _gray(known), check), img, mask)
    out = img.convertToFormat(QImage.Format_ARGB32).copy()
    layer = acc.convertToFormat(QImage.Format_ARGB32)
    pixels._apply_mask(layer, mask)
    pixels._apply_mask(out, known)
    r = QPainter(out)
    try:
        r.setCompositionMode(QPainter.CompositionMode_SourceOver)
        r.drawImage(0, 0, layer)
    finally:
        r.end()
    return out


def _opaque_all(img: QImage) -> bool:
    """Whether every pixel is fully opaque."""
    if not img.hasAlphaChannel():
        return True
    a = img.convertToFormat(QImage.Format_Alpha8)
    raw, w, stride = bytes(a.constBits()), a.width(), a.bytesPerLine()
    if stride == w:
        return raw.count(b"\xff") == len(raw)
    return all(raw[y * stride: y * stride + w].count(b"\xff") == w for y in range(a.height()))


def _to_alpha8(gray: QImage) -> QImage:
    """An opaque gray picture read as a transparency picture (the brightness becomes the opacity)."""
    g = gray.convertToFormat(QImage.Format_Grayscale8)
    stride = g.bytesPerLine()
    return QImage(bytes(g.constBits())[:stride * g.height()], g.width(), g.height(), stride, QImage.Format_Alpha8).copy()


def _smooth_fill_with_alpha(img: QImage, mask: QImage, known: QImage, check=None) -> QImage:
    """smooth_fill for a picture with transparent parts. The colors come only from the pixels that are there, each counted by how opaque it is (a
    transparent pixel's own color means nothing), and the transparency is filled by the same method from the transparency round the hole: a hole in a
    transparent area stays transparent, and one at the edge of an object takes the object's color with the share of transparency that is round it."""
    argb = img.convertToFormat(QImage.Format_ARGB32)
    solid = argb.copy()
    pixels._apply_mask(solid, known)  # (the hole counts as unknown)
    color = _opaque(_combined(_black(img.size()), solid, QPainter.CompositionMode_SourceOver))  # (color times opacity; unknown pixels black)
    rgb = _levelled(_pyramid_fill(color, _gray(solid.convertToFormat(QImage.Format_Alpha8)), check), img, mask)
    seen = _gray(argb.convertToFormat(QImage.Format_Alpha8)).convertToFormat(QImage.Format_ARGB32)  # (the opacity as a gray picture ...)
    pixels._apply_mask(seen, known)
    opacity = _pyramid_fill(_opaque(_combined(_black(img.size()), seen, QPainter.CompositionMode_SourceOver)), _gray(known), check)  # ... filled like one
    layer = rgb.convertToFormat(QImage.Format_ARGB32)
    pixels._apply_mask(layer, _to_alpha8(opacity))
    pixels._apply_mask(layer, mask)
    out = argb.copy()
    pixels._apply_mask(out, known)
    r = QPainter(out)
    try:
        r.setCompositionMode(QPainter.CompositionMode_SourceOver)
        r.drawImage(0, 0, layer)
    finally:
        r.end()
    return out.convertToFormat(QImage.Format_ARGB32_Premultiplied).convertToFormat(QImage.Format_ARGB32)  # (a fully transparent pixel keeps no color at all)


def _levelled(filled: QImage, img: QImage, mask: QImage) -> QImage:
    """The eight-bit averages of every level lose a little each time (a flat color comes out two or three levels dark, more across a big hole):
    the filled picture is brought level with the known pixels that touch the hole, by the average difference along its left and right edges
    (a transparent pixel is no guide to the color)."""
    hole = pixels.bounds(mask)
    md, ms = bytes(mask.constBits()), mask.bytesPerLine()
    fd, fs = bytes(filled.constBits()), filled.bytesPerLine()
    argb = img.convertToFormat(QImage.Format_ARGB32)
    idata, istride = bytes(argb.constBits()), argb.bytesPerLine()
    w = mask.width()
    step = max(1, hole.height() // 200)
    total, n = [0, 0, 0], 0
    for y in range(hole.top(), hole.bottom() + 1, step):
        row = md[y * ms: y * ms + w]
        a, b = row.find(b"\xff"), row.rfind(b"\xff")
        if a < 0:
            continue
        for x_in, x_out in ((a, a - 1), (b, b + 1)):
            if 0 <= x_out < w and row[x_out] == 0 and idata[y * istride + x_out * 4 + 3] >= 250:
                for c in range(3):
                    total[c] += idata[y * istride + x_out * 4 + c] - fd[y * fs + x_in * 4 + c]
                n += 1
    if n < 4:
        return filled
    off = [round(t / n) for t in total]  # (blue, green, red: the order of the bytes)
    if not any(off):
        return filled
    pos = QImage(filled.size(), QImage.Format_RGB32)
    neg = QImage(filled.size(), QImage.Format_RGB32)
    pos.fill(QColor(max(0, off[2]), max(0, off[1]), max(0, off[0])))
    neg.fill(QColor(max(0, -off[2]), max(0, -off[1]), max(0, -off[0])))
    out = _combined(filled, pos, QPainter.CompositionMode_Plus)
    out.invertPixels(QImage.InvertRgb)
    out = _combined(out, neg, QPainter.CompositionMode_Plus)
    out.invertPixels(QImage.InvertRgb)
    return out


def _black(size) -> QImage:
    g = QImage(size, QImage.Format_RGB32)
    g.fill(0xFF000000)
    return g


def _inverted(gray: QImage) -> QImage:
    g = gray.copy()
    g.invertPixels(QImage.InvertRgb)
    return g


def _candidates(hole: QRect, bounds: QRect):
    """Shifts to try: along the rows and along the columns in steps of two pixels, and a few diagonals. The part shifted by one of them must lie
    wholly inside the picture and clear of the hole."""
    seen = set()
    far_x = min(bounds.width(), 5 * hole.width() + 80)
    far_y = min(bounds.height(), 5 * hole.height() + 80)
    for dx in range(hole.width(), far_x, 2):
        for s in (1, -1):
            seen.add((s * dx, 0))
    for dy in range(hole.height(), far_y, 2):
        for s in (1, -1):
            seen.add((0, s * dy))
    for kx in (1, 2, 3):
        for ky in (1, 2, 3):
            for sx in (1, -1):
                for sy in (1, -1):
                    seen.add((sx * kx * (hole.width() + PATCH_RING), sy * ky * (hole.height() + PATCH_RING)))
    out = []
    for dx, dy in sorted(seen, key=lambda d: abs(d[0]) + abs(d[1])):
        src = hole.translated(dx, dy)
        if bounds.contains(src) and not src.intersects(hole):
            out.append((dx, dy))
    return out


def ring_is_plain(img: QImage, mask: QImage) -> bool:
    """Whether what surrounds the hole is one plain color (a desktop, a page, a flat panel): then there is nothing to copy, and nothing may be copied, because
    a plain ring matches the ring round ANY other plain place, including the one that holds the next icon."""
    return ring_color(img, mask)[1] <= RING_FLAT


NEIGHBOUR_LINES = 200  # how many rows (and as many columns) are looked along for what touches the chosen pixels
NEIGHBOUR_REACH = 2  # pixels outward from a chosen run that are read
PATCH_MIN_FILL = 0.6  # copying a matching part is only tried for a choice that fills at least this much of its box (the ring round the box is what is matched)


def neighbour_pixels(img: QImage, mask: QImage, check=None) -> list:
    """The (r, g, b) of the unchosen pixels that TOUCH the chosen ones (each run of chosen pixels along up to NEIGHBOUR_LINES rows and as many columns, a
    couple of pixels either side of it). Only these lines are read, never the inside of the choice, so it costs the same for a hole of a million pixels as for
    a hundred; and they are the true neighbours of every part of the choice, not a ring round its box (two small holes in the corners of a panel have the
    panel next to them, not the page round it)."""
    import re

    hole = pixels.bounds(mask)
    if hole.isEmpty():
        return []
    rgb = _opaque(img)
    data, stride = bytes(rgb.constBits()), rgb.bytesPerLine()
    md, ms = bytes(mask.constBits()), mask.bytesPerLine()
    w, h = mask.width(), mask.height()
    run = re.compile(b"[^\\x00]+")
    out = []

    def add(x, y):
        o = y * stride + x * 4
        out.append((data[o + 2], data[o + 1], data[o]))

    for y in range(hole.top(), hole.bottom() + 1, max(1, hole.height() // NEIGHBOUR_LINES)):
        row = md[y * ms: y * ms + w]
        for m in run.finditer(row):
            a, b = m.span()
            for x in range(max(0, a - NEIGHBOUR_REACH), a):
                add(x, y)
            for x in range(b, min(w, b + NEIGHBOUR_REACH)):
                add(x, y)
    if check is not None:
        check()
    for x in range(hole.left(), hole.right() + 1, max(1, hole.width() // NEIGHBOUR_LINES)):
        col = md[x: h * ms: ms]
        for m in run.finditer(col):
            a, b = m.span()
            for y in range(max(0, a - NEIGHBOUR_REACH), a):
                add(x, y)
            for y in range(b, min(h, b + NEIGHBOUR_REACH)):
                add(x, y)
    return out


def ring_color(img: QImage, mask: QImage, check=None):
    """(the middle color of what touches the chosen pixels as (r, g, b), how far nine in ten of those pixels are from it): the spread is 255 when nothing
    touches them."""
    cols = neighbour_pixels(img, mask, check)
    if len(cols) < 24:
        return (0, 0, 0), 255.0
    if len(cols) > PATCH_MAX_POINTS:
        step = len(cols) / PATCH_MAX_POINTS
        cols = [cols[int(i * step)] for i in range(PATCH_MAX_POINTS)]
    mid = [sorted(c[k] for c in cols)[len(cols) // 2] for k in range(3)]
    far = sorted(max(abs(c[k] - mid[k]) for k in range(3)) for c in cols)
    return (mid[0], mid[1], mid[2]), float(far[min(len(far) - 1, int(len(far) * 0.9))])


def patch_fill(img: QImage, mask: QImage, check=None) -> Optional[QImage]:
    """Fills the chosen pixels by copying a part of the picture that matches what surrounds the hole; None when no part matches closely."""
    hole = pixels.bounds(mask)
    if hole.isEmpty() or mask.size() != img.size() or hole.width() > PATCH_MAX_HOLE or hole.height() > PATCH_MAX_HOLE:
        return None
    rgb = _opaque(img)
    bounds = rgb.rect()
    data = bytes(rgb.constBits())
    stride = rgb.bytesPerLine()
    md = bytes(mask.constBits())
    mstride = mask.bytesPerLine()

    def chosen(x, y):
        return md[y * mstride + x] != 0

    box = hole.adjusted(-PATCH_RING, -PATCH_RING, PATCH_RING, PATCH_RING).intersected(bounds)
    pts = [(x, y) for y in range(box.top(), box.bottom() + 1) for x in range(box.left(), box.right() + 1)
           if not (hole.left() <= x <= hole.right() and hole.top() <= y <= hole.bottom())]
    if len(pts) < 24:
        return None
    if len(pts) > PATCH_MAX_POINTS:
        step = len(pts) / PATCH_MAX_POINTS
        pts = [pts[int(i * step)] for i in range(PATCH_MAX_POINTS)]
    best, best_score = None, 1e9
    for tried, (dx, dy) in enumerate(_candidates(hole, bounds)):
        if tried % 32 == 0:
            _stage(check)
        total, count = 0, 0
        for x, y in pts:
            x2, y2 = x + dx, y + dy
            if not (0 <= x2 < bounds.width() and 0 <= y2 < bounds.height()) or chosen(x2, y2):
                continue
            a, b = y * stride + x * 4, y2 * stride + x2 * 4
            total += abs(data[a] - data[b]) + abs(data[a + 1] - data[b + 1]) + abs(data[a + 2] - data[b + 2])
            count += 1
        if count < 0.7 * len(pts):
            continue
        score = total / (3.0 * count)
        if score < best_score:
            best, best_score = (dx, dy), score
            if score == 0:
                break
    if best is None or best_score > PATCH_GOOD:
        return None
    dx, dy = best
    if not _made_of_the_colors_round(data, stride, pts, hole, md, mstride, dx, dy):
        return None  # (what would be copied holds something that is not round the hole: another object, not more of the same)
    out = img.convertToFormat(QImage.Format_ARGB32).copy()
    source = rgb.copy(hole.translated(dx, dy))
    layer = QImage(out.size(), QImage.Format_ARGB32)
    layer.fill(0)
    q = QPainter(layer)
    try:
        q.setCompositionMode(QPainter.CompositionMode_Source)
        q.drawImage(hole.topLeft(), source)
    finally:
        q.end()
    pixels._apply_mask(layer, mask)
    pixels._apply_mask(out, pixels.invert(mask))
    r = QPainter(out)
    try:
        r.setCompositionMode(QPainter.CompositionMode_SourceOver)
        r.drawImage(0, 0, layer)
    finally:
        r.end()
    return out


def _made_of_the_colors_round(data: bytes, stride: int, ring_pts, hole: QRect, md: bytes, mstride: int, dx: int, dy: int) -> bool:
    """Whether the part that would be copied in (the hole's pixels, shifted) is made of the colors that surround the hole: a repeated pattern is, the next
    icon of a toolbar is not. Colors are compared in steps of 16, with the steps next to them."""
    around = set()
    for x, y in ring_pts:
        o = y * stride + x * 4
        around.add((data[o + 2] >> 4, data[o + 1] >> 4, data[o] >> 4))
    inside = [(x, y) for y in range(hole.top(), hole.bottom() + 1, max(1, hole.height() // 40)) for x in range(hole.left(), hole.right() + 1, max(1, hole.width() // 40))
              if md[y * mstride + x] != 0]
    if not inside:
        return True
    ok = 0
    for x, y in inside:
        o = (y + dy) * stride + (x + dx) * 4
        q = (data[o + 2] >> 4, data[o + 1] >> 4, data[o] >> 4)
        if any((q[0] + a, q[1] + b, q[2] + c) in around for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)):
            ok += 1
    return ok >= PATCH_INSIDE_SHARE * len(inside)


def work_pixels(img: QImage, mask: QImage) -> int:
    """About how much work filling this hole is, in pixels: the biggest window it reads, or an eighth of the picture (which is copied once to put the result
    in), whichever is more."""
    hole = pixels.bounds(mask)
    if hole.isEmpty():
        return 0
    big = max(hole.width(), hole.height())
    far = _window(hole, img.rect(), 5 * big + 100)
    return max(far.width() * far.height(), img.width() * img.height() // 8)


def _window(hole: QRect, frame: QRect, margin: int) -> QRect:
    return hole.adjusted(-margin, -margin, margin, margin).intersected(frame)


def pasted(img: QImage, area: QRect, part: QImage) -> QImage:
    """The whole picture with `part` (the result for the window `area` of it) put in; everything outside the window is the picture as it was."""
    out = img.convertToFormat(QImage.Format_ARGB32)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(area.topLeft(), part.convertToFormat(QImage.Format_ARGB32))
    finally:
        p.end()
    return out


def fill_area(img: QImage, mask: QImage, check=None) -> Tuple[Optional[QImage], str]:
    """The picture with the chosen pixels filled from what is around them, and a sentence saying how. (None, why) when it cannot be done.
    Only a window of the picture round the hole is read and worked on (the cost of a fill is the hole's, not the picture's; a hole of over 40 million pixels is
    refused). Where the ring round the hole is one color, that color is painted as it is; copying a matching part is only tried where it can help: not when
    the ring is plain (a plain ring matches the ring round ANY plain place, including the one that holds the next icon), and not in a picture with
    transparent parts (the matching compares colors only)."""
    if pixels.is_empty(mask) or mask.size() != img.size():
        return None, "Choose the pixels to fill first."
    hole = pixels.bounds(mask)
    if hole.width() * hole.height() > MAX_HOLE_PIXELS:
        return None, "The chosen part is too big to fill (over 40 million pixels): choose a smaller part."
    if img.width() * img.height() > MAX_PICTURE_PIXELS:
        return None, "This picture is too big for a fill (over 60 million pixels). Crop it first."
    frame = img.rect()
    near = _window(hole, frame, max(SMOOTH_MARGIN, max(hole.width(), hole.height()) // 2))
    sub, sub_mask = img.copy(near), mask.copy(near)
    color, spread = ring_color(sub, sub_mask, check)
    if spread <= RING_EXACT and _opaque_all(sub):
        flat = pixels.filled(sub, sub_mask, QColor(*color).name())
        return pasted(img, near, flat), "Filled with the plain color round it."
    chosen = len(bytes(sub_mask.constBits())) - bytes(sub_mask.constBits()).count(0)
    if spread > RING_FLAT and _opaque_all(sub) and chosen >= PATCH_MIN_FILL * hole.width() * hole.height():  # (a scattered choice: its box ring is not next to it)
        far = _window(hole, frame, 5 * max(hole.width(), hole.height()) + 100)
        got_part = patch_fill(img.copy(far), mask.copy(far), check)
        if got_part is not None:
            return pasted(img, far, got_part), "Filled by copying a part of the picture that matches what is round it."
    _stage(check)
    got = smooth_fill(sub, sub_mask, check)
    if got is None:
        return None, "There is nothing left round it to fill from."
    return pasted(img, near, got), "Filled smoothly from the colors round it."


def move_and_fill(img: QImage, mask: QImage, dx: int, dy: int, check=None) -> Tuple[Optional[QImage], str]:
    """The chosen pixels carried `dx`, `dy` further on, and the place they left filled from what is round it."""
    part, where = pixels.lifted(img, mask)
    if part.isNull():
        return None, "Choose the pixels to move first."
    out, how = fill_area(img, mask, check)
    if out is None:
        return None, how
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawImage(where.x() + dx, where.y() + dy, part)
    finally:
        p.end()
    return out, how
