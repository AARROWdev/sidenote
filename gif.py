"""An animated GIF encoder of Sidenote's own (no Pillow, no numpy): a shared palette chosen from the frames, Qt's own (fast, compiled)
nearest-color or dithered mapping to it, only the part of each frame that changed, and a GIF LZW compressor.

It only builds the bytes of a GIF from pictures it is given. Nothing may call `encode` except export.py (test_writers checks it): the
pictures it receives have been through the redaction gate there.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

MAX_FRAMES = 600
MAX_SIDE = 2000
SAMPLE_PIXELS = 24000  # pixels looked at to choose the palette

# Ways to make a GIF: (how many colors, dither, widest picture, frames per second)
PRESETS = {
    "screen": {"colors": 256, "dither": False, "max_width": 800, "fps": 10},  # sharp text and flat color
    "motion": {"colors": 256, "dither": True, "max_width": 640, "fps": 15},  # smoother movement and photos
    "small": {"colors": 64, "dither": False, "max_width": 480, "fps": 8},  # the smallest file
}


class GifError(ValueError):
    pass


# ---- the palette: median cut over a sample of the pixels ----
def _sample(frames: Sequence[QImage]) -> List[Tuple[int, int, int]]:
    per = max(1, SAMPLE_PIXELS // max(1, len(frames)))
    out: List[Tuple[int, int, int]] = []
    for img in frames:
        rgb = img.convertToFormat(QImage.Format_RGB32)
        n = rgb.width() * rgb.height()
        raw = bytes(rgb.constBits())[: rgb.bytesPerLine() * rgb.height()]
        step = max(1, n // per)
        stride = rgb.bytesPerLine() // 4
        w = rgb.width()
        for i in range(0, n, step):
            o = ((i // w) * stride + (i % w)) * 4
            out.append((raw[o + 2], raw[o + 1], raw[o]))
    return out


def median_cut(pixels: List[Tuple[int, int, int]], colors: int) -> List[Tuple[int, int, int]]:
    """Up to `colors` colors that stand for `pixels` (the average of each of the boxes the pixels are cut into, widest side first)."""
    if not pixels:
        return [(0, 0, 0)]
    boxes = [pixels]
    while len(boxes) < colors:
        # the box with the widest spread in one channel is cut at its median
        best, best_range, best_ch = None, 0, 0
        for bi, b in enumerate(boxes):
            if len(b) < 2:
                continue
            for ch in range(3):
                lo = min(p[ch] for p in b)
                hi = max(p[ch] for p in b)
                if hi - lo > best_range:
                    best, best_range, best_ch = bi, hi - lo, ch
        if best is None or best_range == 0:
            break
        b = boxes.pop(best)
        b.sort(key=lambda p: p[best_ch])
        mid = len(b) // 2
        boxes.append(b[:mid])
        boxes.append(b[mid:])
    out = []
    for b in boxes:
        n = len(b)
        out.append((sum(p[0] for p in b) // n, sum(p[1] for p in b) // n, sum(p[2] for p in b) // n))
    return out


def palette_for(frames: Sequence[QImage], colors: int = 256) -> List[Tuple[int, int, int]]:
    colors = max(2, min(256, int(colors)))
    return median_cut(_sample(frames), colors)


# ---- LZW (the GIF flavour) ----
def lzw(data: bytes, min_code: int) -> bytes:
    """GIF's LZW: codes grow from min_code+1 bits up to 12, and the table is cleared when it is full."""
    clear, end = 1 << min_code, (1 << min_code) + 1
    out = bytearray()
    acc = nbits = 0
    size = min_code + 1
    table: dict = {}
    nxt = end + 1

    def emit(code: int):
        nonlocal acc, nbits
        acc |= code << nbits
        nbits += size
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    emit(clear)
    if not data:
        emit(end)
    else:
        cur = data[0]
        for byte in data[1:]:
            key = (cur << 8) | byte
            code = table.get(key)
            if code is not None:
                cur = code
                continue
            emit(cur)
            if nxt < 4096:
                if nxt >= (1 << size) and size < 12:  # (the code about to be made no longer fits: later codes are one bit longer)
                    size += 1
                table[key] = nxt
                nxt += 1
            else:
                emit(clear)
                table.clear()
                nxt = end + 1
                size = min_code + 1
            cur = byte
        emit(cur)
        emit(end)
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def _blocks(data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 255):
        chunk = data[i:i + 255]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


def _u16(v: int) -> bytes:
    return int(v).to_bytes(2, "little")


# ---- one picture to palette indexes ----
def indexed(img: QImage, palette: Sequence[Tuple[int, int, int]], dither: bool) -> bytes:
    """The picture as one palette index per pixel, rows back to back (no padding)."""
    table = [0xFF000000 | (r << 16) | (g << 8) | b for r, g, b in palette]
    flags = Qt.DiffuseDither if dither else Qt.ThresholdDither
    ix = img.convertToFormat(QImage.Format_RGB32).convertToFormat(QImage.Format_Indexed8, table, flags)
    w, h, bpl = ix.width(), ix.height(), ix.bytesPerLine()
    raw = bytes(ix.constBits())[: bpl * h]
    if bpl == w:
        return raw
    return b"".join(raw[y * bpl:y * bpl + w] for y in range(h))


def changed_box(prev: bytes, cur: bytes, w: int, h: int) -> Optional[QRect]:
    """The smallest rectangle that holds every pixel that differs between two pictures of the same size, or None when they are the same."""
    if prev == cur:
        return None
    top = bottom = None
    left, right = w, -1
    for y in range(h):
        a, b = prev[y * w:(y + 1) * w], cur[y * w:(y + 1) * w]
        if a == b:
            continue
        if top is None:
            top = y
        bottom = y
        x = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
        first = ((x & -x).bit_length() - 1) >> 3
        last = (x.bit_length() - 1) >> 3
        left, right = min(left, first), max(right, last)
    return QRect(left, top, right - left + 1, bottom - top + 1)


def _fit(img: QImage, max_width: int) -> QImage:
    img = img.convertToFormat(QImage.Format_RGB32)
    if max_width and img.width() > max_width:
        img = img.scaledToWidth(max_width, Qt.SmoothTransformation)
    if img.width() > MAX_SIDE or img.height() > MAX_SIDE:
        img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


def fade_frames(last: QImage, n: int) -> List[QImage]:
    """`n` pictures that take the last one to black."""
    out = []
    for i in range(1, n + 1):
        img = last.convertToFormat(QImage.Format_RGB32)
        p = QPainter(img)
        p.fillRect(img.rect(), QColor(0, 0, 0, int(255 * i / n)))
        p.end()
        out.append(img)
    return out


def fit(img: QImage, max_width: int) -> QImage:
    """A picture shrunk to `max_width` (as encode does it; a picture already that small is left as it is): the callers that hold many pictures
    shrink each as it comes, so memory holds small ones only."""
    return _fit(img, max_width)


def encode(frames: Sequence[QImage], delays_cs: Sequence[int], loop: int = 0, colors: int = 256, dither: bool = False,
           max_width: int = 0, fade: int = 0, progress=None) -> bytes:
    """A GIF of these pictures, each shown for its delay (in hundredths of a second). `loop` is how many times it plays again (0: for ever).
    `fade` adds that many pictures at the end that fade to black. `progress(done, total)` is called as frames are written; it may raise to stop."""
    if not frames:
        raise GifError("There is nothing to put in a GIF.")
    if len(frames) > MAX_FRAMES:
        raise GifError(f"A GIF can have at most {MAX_FRAMES} pictures (this has {len(frames)}).")
    if len(delays_cs) != len(frames):
        raise GifError("Every picture needs a delay.")
    pics = [_fit(f, max_width) for f in frames]
    size = pics[0].size()
    pics = [p if p.size() == size else p.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation) for p in pics]
    delays = [max(2, int(d)) for d in delays_cs]  # (browsers show less than 2/100 s as 10/100 s)
    if fade > 0:
        extra = fade_frames(pics[-1], int(fade))
        pics += extra
        delays += [max(4, delays[-1] // 2)] * len(extra)
    w, h = size.width(), size.height()
    palette = palette_for(pics, colors)
    bits = max(1, (len(palette) - 1).bit_length())
    table_size = 1 << bits
    palette = list(palette) + [(0, 0, 0)] * (table_size - len(palette))
    out = bytearray(b"GIF89a")
    out += _u16(w) + _u16(h) + bytes([0x80 | ((bits - 1) << 4) | (bits - 1), 0, 0])
    for r, g, b in palette:
        out += bytes([r, g, b])
    if loop != 1:  # (a loop block says how many EXTRA times to play: a play once has none, a play three times says 2)
        out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01" + _u16(0 if loop == 0 else loop - 1) + b"\x00"
    prev: Optional[bytes] = None
    delay_at = -1  # where the last picture's delay is written (a picture identical to it only makes that longer)
    for n, pic in enumerate(pics):
        cur = indexed(pic, palette, dither)
        if prev is None:
            box = QRect(0, 0, w, h)
        else:
            box = changed_box(prev, cur, w, h)
            if box is None:  # nothing changed: the last picture just stays longer
                old = int.from_bytes(out[delay_at:delay_at + 2], "little")
                out[delay_at:delay_at + 2] = _u16(min(65535, old + delays[n]))
                if progress is not None:
                    progress(n + 1, len(pics))
                continue
        bw, bh = box.width(), box.height()
        if box == QRect(0, 0, w, h):
            part = cur
        else:
            part = b"".join(cur[(box.y() + y) * w + box.x():(box.y() + y) * w + box.x() + bw] for y in range(bh))
        out += b"\x21\xF9\x04\x04"
        delay_at = len(out)
        out += _u16(delays[n]) + b"\x00\x00"  # (leave the picture in place; no transparency)
        out += b"\x2C" + _u16(box.x()) + _u16(box.y()) + _u16(bw) + _u16(bh) + b"\x00"
        mc = max(2, bits)
        out += bytes([mc]) + _blocks(lzw(part, mc))
        prev = cur
        if progress is not None:
            progress(n + 1, len(pics))
    out += b"\x3B"
    return bytes(out)
