"""Changing the words in a picture, in place: the old words are taken out (the background is put back) and new words are drawn where they were, in a
matching size and color. Offline and classical: Windows' own text recognition (ocr.py) says where the words are, the colors are measured from the picture, and
the new words are drawn with a font of this computer. No model, no download, no network.

It is an honest approximation, not a font match: the new words use the dialog's size, a plain font and the measured color, so a change in a picture of an
interface shows (to a careful eye) that it was edited. It is for fixing a typo or a name in your own capture, not for making a picture look untouched.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

import fillin
import pixels

MAX_W, MAX_H = 1800, 200  # a line of words wider or taller than this is not changed in one go
MAX_PICTURE_PIXELS = 60_000_000  # a bigger picture is refused (the change itself reads only the line and what is near it, but the picture is copied once to put the line back)
WINDOW = 80  # pixels of the picture round the line (and the new words) that are read and worked on: the cost of a change is the line's, not the picture's
FAR = 44  # how far (largest difference of a color channel, 0 .. 255) from the background a pixel is part of a letter
FLAT = 10  # the background counts as plain when nine in ten of the pixels round the words are within this of their middle color (in every channel)
DEFAULT_FAMILY = "Segoe UI"


SOLID_W, SOLID_H = 24, 16  # a block of pure black at least this big is a redaction, not a letter (the heaviest letters of a 200 px line have strokes thinner than this)


def has_solid_black(img: QImage, rect: QRect) -> bool:
    """Whether `rect` of the picture holds a solid block of pure opaque black, at least SOLID_W wide and SOLID_H high: what a redaction leaves, wherever the
    picture has been turned, cropped or reopened since. Letters, even heavy ones, are never that wide in one solid run."""
    import re

    r = QRect(rect).intersected(img.rect())
    if r.width() < SOLID_W or r.height() < SOLID_H:
        return False
    sub = img.copy(r).convertToFormat(QImage.Format_ARGB32)
    data, stride, w = bytes(sub.constBits()), sub.bytesPerLine(), sub.width()
    run_of_black = re.compile(b"(?:\x00\x00\x00\xff){%d,}" % SOLID_W)
    rows = 0
    for y in range(sub.height()):
        if run_of_black.search(data[y * stride: y * stride + w * 4]):
            rows += 1
            if rows >= SOLID_H:
                return True
        else:
            rows = 0
    return False


def line_at(result, pt: QPoint, reach: int = 24):
    """The line of words under `pt` (or the nearest within `reach` pixels), from a text recognition result; None when there is none."""
    best, best_d = None, reach + 1
    for line in result.lines:
        r = line.rect
        if r.isEmpty():
            continue
        grown = r.adjusted(-6, -4, 6, 4)
        if grown.contains(pt):
            d = 0
        else:
            d = max(r.left() - pt.x(), pt.x() - r.right(), r.top() - pt.y(), pt.y() - r.bottom(), 0)
        if d < best_d:
            best, best_d = line, d
    return best


def _rgb_bytes(img: QImage):
    rgb = img.convertToFormat(QImage.Format_RGB32)
    return bytes(rgb.constBits()), rgb.bytesPerLine(), rgb


def _median(values: List[int]) -> int:
    values = sorted(values)
    return values[len(values) // 2]


def background_of(img: QImage, rect: QRect) -> Tuple[QColor, float]:
    """The color round the words (the middle of the pixels in a band just outside the box) and how far from it nine in ten of those pixels are (the
    largest difference of a color channel): what a flat color painted over the words would be out by at the edges. A gentle slope that is only
    a few levels across the box is flat enough; one that is 40 levels across a short line is not, however short the line."""
    data, stride, rgb = _rgb_bytes(img)
    outer = rect.adjusted(-5, -5, 5, 5).intersected(rgb.rect())
    inner = rect.adjusted(-1, -1, 1, 1)
    chans: List[List[int]] = [[], [], []]
    for y in range(outer.top(), outer.bottom() + 1):
        for x in range(outer.left(), outer.right() + 1):
            if inner.contains(x, y):
                continue
            o = y * stride + x * 4
            for c in range(3):
                chans[c].append(data[o + c])
    if not chans[0]:
        return QColor(255, 255, 255), 0.0
    mid = [_median(v) for v in chans]
    far = sorted(max(abs(chans[0][i] - mid[0]), abs(chans[1][i] - mid[1]), abs(chans[2][i] - mid[2])) for i in range(len(chans[0])))
    spread = float(far[min(len(far) - 1, int(len(far) * 0.9))])
    return QColor(mid[2], mid[1], mid[0]), spread


def letter_mask(img: QImage, rect: QRect, bg: QColor, grow: int = 2) -> QImage:
    """The pixels of the words in `rect`: those that differ from the background by more than FAR in some color, made `grow` pixels fatter (so the soft
    edge of a letter goes with it). A picture-sized mask."""
    data, stride, rgb = _rgb_bytes(img)
    r = rect.intersected(rgb.rect())
    small = pixels.new_mask(rgb.size())
    rows = {}
    b, g, rr = bg.blue(), bg.green(), bg.red()
    for y in range(r.top(), r.bottom() + 1):
        row = bytearray(rgb.width())
        o = y * stride
        any_ = False
        for x in range(r.left(), r.right() + 1):
            p = o + x * 4
            if abs(data[p] - b) > FAR or abs(data[p + 1] - g) > FAR or abs(data[p + 2] - rr) > FAR:
                row[x] = 255
                any_ = True
        if any_:
            rows[y] = bytes(row)
    if not rows:
        return small
    out_stride = small.bytesPerLine()
    raw = bytearray(out_stride * small.height())
    for y, row in rows.items():
        raw[y * out_stride: y * out_stride + rgb.width()] = row
    mask = QImage(bytes(raw), rgb.width(), rgb.height(), out_stride, QImage.Format_Alpha8).copy()
    if grow > 0:
        out = mask.copy()
        p = QPainter(out)
        try:
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            for dx in range(-grow, grow + 1):
                for dy in range(-grow, grow + 1):
                    if (dx or dy) and dx * dx + dy * dy <= grow * grow + 1:
                        p.drawImage(dx, dy, mask)
        finally:
            p.end()
        mask = out
    # (the grown mask may not leave the box by more than `grow`: it is the words' own place)
    clip = pixels.rect_mask(rgb.size(), r.adjusted(-grow, -grow, grow, grow))
    q = QPainter(mask)
    try:
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.drawImage(0, 0, clip)
    finally:
        q.end()
    return mask


def color_of_words(img: QImage, rect: QRect, bg: QColor) -> QColor:
    """The color the words were in: the average of the pixels farthest from the background."""
    data, stride, rgb = _rgb_bytes(img)
    r = rect.intersected(rgb.rect())
    far = []
    for y in range(r.top(), r.bottom() + 1):
        for x in range(r.left(), r.right() + 1):
            p = y * stride + x * 4
            d = abs(data[p] - bg.blue()) + abs(data[p + 1] - bg.green()) + abs(data[p + 2] - bg.red())
            if d > 3 * FAR:
                far.append((d, data[p + 2], data[p + 1], data[p]))
    if not far:
        lum = 0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()
        return QColor(0, 0, 0) if lum > 128 else QColor(255, 255, 255)
    far.sort(reverse=True)
    top = far[: max(1, len(far) // 4)]
    n = len(top)
    return QColor(sum(t[1] for t in top) // n, sum(t[2] for t in top) // n, sum(t[3] for t in top) // n)


def guess_size(rect: QRect) -> int:
    """A first guess at the size (pixels from one line to the next, roughly) from the height of the words' box."""
    return max(8, min(96, round(rect.height() / 0.95)))


def _font(size: int, bold: bool, family: str = "") -> QFont:
    f = QFont(family or DEFAULT_FAMILY)
    f.setPixelSize(max(6, int(size)))
    f.setBold(bool(bold))
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


def _plan(img_size, rect: QRect, new_text: str, size: int, bold: bool, family: str):
    """What a change needs to know before it starts: (the words' box inside the picture, the text, the pixel size, the font, the window of the picture it
    works on) or (None, why it cannot be done). The window holds the line, the new words (which may be longer) and WINDOW pixels all round."""
    whole = QRect(0, 0, img_size.width(), img_size.height())
    r = QRect(rect).intersected(whole)
    if r.isEmpty():
        return None, "There are no words there."
    if rect.width() > MAX_W or rect.height() > MAX_H:
        return None, "That line is too big to change in one go."
    if img_size.width() * img_size.height() > MAX_PICTURE_PIXELS:
        return None, "This picture is too big for the words to be changed (over 60 million pixels). Crop it first."
    text = (new_text or "").replace("\r", " ").replace("\n", " ")
    px = int(size) if size else guess_size(r)
    f = _font(px, bold, family)
    reach = int(QFontMetricsF(f).horizontalAdvance(text)) + 2 if text else 0
    margin = max(WINDOW, r.height())
    window = QRect(r.left() - margin, r.top() - margin, max(r.width(), reach) + 2 * margin, r.height() + 2 * margin).intersected(whole)
    return r, text, px, f, window


def replace_text(img: QImage, rect: QRect, new_text: str, size: int = 0, bold: bool = False, family: str = "", color: str = "", check=None) -> Tuple[Optional[QImage], str]:
    """The picture with the words in `rect` taken out (the background put back: exactly when it is plain, filled from round it otherwise) and `new_text`
    drawn there from the left edge, in `color` (measured from the old words when empty), `size` pixels and the plain font. Returns (picture, a sentence
    saying how it went) or (None, why it could not be done). Only a window of the picture round the line is read and worked on."""
    part, how, window = changed_window(img, rect, new_text, size, bold, family, color, check)
    if part is None:
        return None, how
    return fillin.pasted(img, window, part), how


def changed_window(img: QImage, rect: QRect, new_text: str, size: int = 0, bold: bool = False, family: str = "", color: str = "", check=None):
    """(the window of the picture with the change made in it, a sentence, where the window is in the picture) or (None, why, None): what `replace_text` puts
    back into the picture. The preview of the Change words window shows this much and never copies the whole picture."""
    plan = _plan(img.size(), rect, new_text, size, bold, family)
    if plan[0] is None:
        return None, plan[1], None
    r, text, px, f, window = plan
    done, how = _change_in(img.copy(window), r.translated(-window.topLeft()), text, px, f, color, check)
    if done is None:
        return None, how, None
    if text and r.left() + QFontMetricsF(f).horizontalAdvance(text) > img.width():
        how += " The new words run past the right edge of the picture."
    return done, how, window


def _change_in(img: QImage, r: QRect, text: str, px: int, f: QFont, color: str, check=None) -> Tuple[Optional[QImage], str]:
    """The work of replace_text on a picture that is the window itself: `r` is the words' box in it. `check`, when given, may raise to stop (Cancel)."""
    bg, spread = background_of(img, r)
    if check is not None:
        check()
    mask = letter_mask(img, r, bg)
    if check is not None:
        check()
    base = img.convertToFormat(QImage.Format_ARGB32)
    how = ""
    if not pixels.is_empty(mask):
        if spread <= FLAT:
            cleared = pixels.filled(base, mask, bg.name())
            how = "The old words were taken out of a plain background."
        else:
            filled, why = fillin.fill_area(base, mask, check)
            if filled is None:
                return None, why
            cleared = filled
            how = "The old words were taken out and the background filled from round it (it is not plain, so look at the result)."
    else:
        cleared = base.copy()
        how = "No old words were found in that box; the new ones were just drawn."
    words_color = QColor(color) if color and QColor(color).isValid() else color_of_words(img, r, bg)
    if text:
        p = QPainter(cleared)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.TextAntialiasing, True)
            p.setFont(f)
            p.setPen(words_color)
            baseline = r.center().y() + 0.27 * px  # (the middle of a line of words with tall and hanging letters sits about this far above the baseline)
            p.drawText(QPointF(r.left(), baseline), text)
        finally:
            p.end()
    return cleared, how
