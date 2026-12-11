"""Picture effects (our own, small set). Each takes a QImage and returns (new image, (dx, dy)): where the old picture's top left now
is in the new one, so the marks can be moved with it. No numbers library: a lookup table over the raw bytes does the tone work."""
from __future__ import annotations

import math
import random
from typing import Callable, Dict, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QTransform

Result = Tuple[QImage, Tuple[int, int]]
MAX_BORDER = 400
MAX_SIMPLIFY_PIXELS = 25_000_000  # Simplify needs about five times the picture's own memory (764 MB more at 40 million pixels): a bigger picture is refused


def _argb(img: QImage) -> QImage:
    return img.convertToFormat(QImage.Format_ARGB32)


def _through_table(img: QImage, table: bytes) -> QImage:
    """Every color byte (not the transparency) replaced through a 256-entry table."""
    src = _argb(img)
    n = src.sizeInBytes()
    raw = bytes(src.constBits())[:n]
    out = bytearray(raw.translate(table))
    out[3::4] = raw[3::4]  # (little-endian ARGB32 is B, G, R, A in memory: the fourth byte is the transparency)
    res = QImage(bytes(out), src.width(), src.height(), src.bytesPerLine(), QImage.Format_ARGB32).copy()
    return res


def _clamp(v: float) -> int:
    return 0 if v < 0 else 255 if v > 255 else int(round(v))


def brightness(img: QImage, amount: int) -> Result:
    """amount -100 .. 100."""
    a = max(-100, min(100, int(amount))) * 2.55
    return _through_table(img, bytes(_clamp(i + a) for i in range(256))), (0, 0)


def contrast(img: QImage, amount: int) -> Result:
    """amount -100 .. 100."""
    a = max(-100, min(100, int(amount)))
    f = (259 * (a + 255)) / (255 * (259 - a))
    return _through_table(img, bytes(_clamp(f * (i - 128) + 128) for i in range(256))), (0, 0)


def invert(img: QImage, amount: int = 0) -> Result:
    return _through_table(img, bytes(255 - i for i in range(256))), (0, 0)


def grayscale(img: QImage, amount: int = 0) -> Result:
    src = _argb(img)
    gray = src.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32)
    p = QPainter(gray)  # put the transparency back
    try:
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, src)
    finally:
        p.end()
    return gray, (0, 0)


def sepia(img: QImage, amount: int = 0) -> Result:
    gray, _ = grayscale(img)
    p = QPainter(gray)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Multiply)
        p.fillRect(gray.rect(), QColor("#e3c28f"))
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        p.fillRect(gray.rect(), QColor(24, 12, 0))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, _argb(img))
    finally:
        p.end()
    return gray, (0, 0)


def border(img: QImage, width: int, color: str = "#000000") -> Result:
    """A frame of `width` pixels added round the picture."""
    w = max(1, min(MAX_BORDER, int(width)))
    out = QImage(img.width() + 2 * w, img.height() + 2 * w, QImage.Format_ARGB32)
    out.fill(QColor(color) if QColor(color).isValid() else QColor("#000000"))
    p = QPainter(out)
    try:
        p.drawImage(w, w, _argb(img))
    finally:
        p.end()
    return out, (w, w)


def shadow(img: QImage, size: int = 16, color: str = "#000000") -> Result:
    """The picture lifted off a transparent background by a soft shadow (down and to the right)."""
    s = max(2, min(MAX_BORDER, int(size)))
    src = _argb(img)
    pad = s * 2
    w, h = src.width() + pad * 2, src.height() + pad * 2
    base = QImage(w, h, QImage.Format_ARGB32)
    base.fill(Qt.transparent)
    p = QPainter(base)
    try:
        c = QColor(color if QColor(color).isValid() else "#000000")
        c.setAlpha(200)
        p.fillRect(QRectF(pad + s / 3, pad + s / 2, src.width(), src.height()), c)
    finally:
        p.end()
    # soften by shrinking and growing again
    k = max(2.0, s / 3.0)
    soft = base.scaled(max(1, round(w / k)), max(1, round(h / k)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    soft = soft.scaled(max(1, round(w / (k / 2))), max(1, round(h / (k / 2))), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    soft = soft.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    p = QPainter(soft)
    try:
        p.drawImage(pad, pad, src)
    finally:
        p.end()
    return soft, (pad, pad)


def saturation(img: QImage, amount: int) -> Result:
    """amount -100 (gray) .. 100 (vivid). Less color is a blend with the gray picture; more is the picture laid over itself."""
    a = max(-100, min(100, int(amount)))
    src = _argb(img)
    out = QImage(src)
    p = QPainter(out)
    try:
        if a < 0:
            gray, _ = grayscale(src)
            p.setOpacity(-a / 100.0)
            p.drawImage(0, 0, gray)
        elif a > 0:
            p.setCompositionMode(QPainter.CompositionMode_Overlay)
            p.setOpacity(a / 100.0)
            p.drawImage(0, 0, src)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.setOpacity(1.0)
        p.drawImage(0, 0, src)  # (the transparency is the picture's own)
    finally:
        p.end()
    return out, (0, 0)


def _soft(img: QImage, radius: float) -> QImage:
    w, h = img.width(), img.height()
    f = max(2.0, float(radius))
    small = img.scaled(max(1, round(w / f)), max(1, round(h / f)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    mid = small.scaled(max(1, round(w / (f / 2))), max(1, round(h / (f / 2))), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return mid.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def soften(img: QImage, amount: int = 4) -> Result:
    """A gentle blur of the whole picture; amount 2 .. 40."""
    src = _argb(img)
    return _soft(src, max(2, min(40, int(amount)))), (0, 0)


def sharpen(img: QImage, amount: int = 50) -> Result:
    """Sharper edges (a high-pass layer laid over the picture); amount 1 .. 100."""
    a = max(1, min(100, int(amount)))
    src = _argb(img)
    blur = _soft(src, 6)
    blur.invertPixels(QImage.InvertRgb)  # the gray picture of "what is not edge" ...
    high = QImage(src)
    p = QPainter(high)
    try:
        p.setOpacity(0.5)
        p.drawImage(0, 0, blur)  # ... half of it added to the picture: mid gray where nothing changes, light and dark along edges
    finally:
        p.end()
    out = QImage(src)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_HardLight)
        p.setOpacity(a / 100.0)
        p.drawImage(0, 0, high)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.setOpacity(1.0)
        p.drawImage(0, 0, src)
    finally:
        p.end()
    return out, (0, 0)


def _clipped(img: QImage, path: QPainterPath) -> QImage:
    src = _argb(img)
    out = QImage(src.size(), QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setClipPath(path)
        p.drawImage(0, 0, src)
    finally:
        p.end()
    return out


def round_corners(img: QImage, radius: int = 24) -> Result:
    r = max(1, min(int(radius), min(img.width(), img.height()) // 2))
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, img.width(), img.height()), r, r)
    return _clipped(img, path), (0, 0)


def fade_edges(img: QImage, size: int = 24) -> Result:
    """The picture fades to transparent towards its edges."""
    s = max(1, min(int(size), min(img.width(), img.height()) // 2))
    w, h = img.width(), img.height()
    mask = QImage(w, h, QImage.Format_ARGB32)
    mask.fill(QColor(255, 255, 255, 255))
    p = QPainter(mask)
    try:
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)  # each side removes more the nearer the edge: they multiply at corners
        for (x0, y0, x1, y1, rect) in ((0, 0, s, 0, QRectF(0, 0, s, h)), (w, 0, w - s, 0, QRectF(w - s, 0, s, h)),
                                       (0, 0, 0, s, QRectF(0, 0, w, s)), (0, h, 0, h - s, QRectF(0, h - s, w, s))):
            g = QLinearGradient(x0, y0, x1, y1)
            g.setColorAt(0, QColor(0, 0, 0, 255))
            g.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(rect, QBrush(g))
    finally:
        p.end()
    out = QImage(_argb(img))
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mask)
    finally:
        p.end()
    return out, (0, 0)


def _edge_offsets(kind: str, length: int, size: float, seed: int):
    """How far the cut edge sits inside the picture at points along one side."""
    step = max(2.0, size / 2.0 if kind == "torn" else size)
    n = max(2, int(length / step) + 1)
    rnd = random.Random(seed)
    pts = []
    for k in range(n + 1):
        x = min(length, k * step)
        if kind == "wave":
            off = size * (0.5 + 0.5 * math.sin(2 * math.pi * x / (size * 6)))
        elif kind == "saw":
            off = size if k % 2 else 0.0
        else:  # torn
            off = size * rnd.random()
        pts.append((x, off))
    return pts


def _edged(img: QImage, kind: str, size: int) -> QImage:
    w, h = img.width(), img.height()
    s = float(max(2, min(int(size), min(w, h) // 4)))
    path = QPainterPath()
    top = _edge_offsets(kind, w, s, 1)
    right = _edge_offsets(kind, h, s, 2)
    bottom = _edge_offsets(kind, w, s, 3)
    left = _edge_offsets(kind, h, s, 4)
    path.moveTo(top[0][0], top[0][1])
    for x, o in top:
        path.lineTo(x, o)
    for y, o in right:
        path.lineTo(w - o, y)
    for x, o in reversed(bottom):
        path.lineTo(x, h - o)
    for y, o in reversed(left):
        path.lineTo(o, y)
    path.closeSubpath()
    return _clipped(img, path)


def torn_edge(img: QImage, size: int = 14) -> Result:
    return _edged(img, "torn", size), (0, 0)


def saw_edge(img: QImage, size: int = 12) -> Result:
    return _edged(img, "saw", size), (0, 0)


def wave_edge(img: QImage, size: int = 10) -> Result:
    return _edged(img, "wave", size), (0, 0)


SEAMS = (("none", "A plain join"), ("line", "A thin line"), ("zigzag", "A zigzag"), ("wave", "A wave"))


def cut_out(img: QImage, vertical: bool, start: int, end: int, seam: str = "none") -> QImage:
    """The picture with a strip taken out and the two sides joined. `vertical` cuts columns start..end-1 (end exclusive), otherwise
    rows. `seam` draws the join: nothing, a line, a zigzag or a wave, so a reader sees that something was left out. Null when the strip
    is empty or would leave nothing."""
    img = _argb(img)
    a, b = sorted((int(start), int(end)))
    length = img.width() if vertical else img.height()
    a, b = max(0, a), min(length, b)
    if b - a < 1 or b - a >= length:
        return QImage()
    cut = b - a
    out = QImage(img.width() - cut, img.height(), QImage.Format_ARGB32) if vertical else QImage(img.width(), img.height() - cut, QImage.Format_ARGB32)
    out.fill(QColor(0, 0, 0, 0))
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        if vertical:
            p.drawImage(0, 0, img, 0, 0, a, img.height())
            p.drawImage(a, 0, img, b, 0, img.width() - b, img.height())
        else:
            p.drawImage(0, 0, img, 0, 0, img.width(), a)
            p.drawImage(0, a, img, 0, b, img.width(), img.height() - b)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if seam != "none" and 0 < a < length - cut:
            _draw_seam(p, out.width(), out.height(), vertical, a, seam)
    finally:
        p.end()
    return out


def _draw_seam(p: QPainter, w: int, h: int, vertical: bool, at: int, seam: str):
    run = h if vertical else w
    step, amp = 10.0, 4.0
    path = QPainterPath()
    n = int(run / step) + 2
    for i in range(n + 1):
        t = min(run, i * step)
        if seam == "line":
            off = 0.0
        elif seam == "zigzag":
            off = amp if i % 2 else -amp
        else:  # wave
            off = amp * math.sin(i * math.pi / 2)
        pt = QPointF(at + off, t) if vertical else QPointF(t, at + off)
        if i == 0:
            path.moveTo(pt)
        elif seam == "wave":
            prev = path.currentPosition()
            mid = QPointF((prev.x() + pt.x()) / 2, (prev.y() + pt.y()) / 2)
            path.quadTo(QPointF(prev.x(), mid.y()) if vertical else QPointF(mid.x(), prev.y()), pt)
        else:
            path.lineTo(pt)
    p.setRenderHint(QPainter.Antialiasing, True)
    from PySide6.QtGui import QPen

    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, 70), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))  # a soft shadow under it
    p.drawPath(path)
    p.setPen(QPen(QColor(255, 255, 255, 235), 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


SIDES = ("top", "bottom", "left", "right")
WATERMARK_PLACES = ("tiled", "centre", "corner")
MAX_CAPTION_CHARS = 600


def perspective(img: QImage, amount: int = 25, side: str = "top") -> Result:
    """The picture tipped away from the viewer: the chosen side is drawn shorter (amount: how much, as a percent of that side, 5 .. 45), the
    rest follows, and the corners left over are transparent. The picture keeps its size."""
    src = _argb(img)
    w, h = src.width(), src.height()
    a = max(5, min(45, int(amount))) / 100.0
    side = side if side in SIDES else "top"
    # where the corners go: top left, top right, bottom right, bottom left
    if side == "top":
        corners = [QPointF(w * a / 2, 0), QPointF(w * (1 - a / 2), 0), QPointF(w, h), QPointF(0, h)]
    elif side == "bottom":
        corners = [QPointF(0, 0), QPointF(w, 0), QPointF(w * (1 - a / 2), h), QPointF(w * a / 2, h)]
    elif side == "left":
        corners = [QPointF(0, h * a / 2), QPointF(w, 0), QPointF(w, h), QPointF(0, h * (1 - a / 2))]
    else:
        corners = [QPointF(0, 0), QPointF(w, h * a / 2), QPointF(w, h * (1 - a / 2)), QPointF(0, h)]
    t = QTransform()
    if not QTransform.quadToQuad(QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(w, h), QPointF(0, h)]), QPolygonF(corners), t):
        return src, (0, 0)
    out = QImage(w, h, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    try:
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setTransform(t)
        p.drawImage(0, 0, src)
    finally:
        p.end()
    return out, (0, 0)


def page_curl(img: QImage, size: int = 60) -> Result:
    """The bottom right corner turned up like a page: a transparent corner, the turned flap with a soft shade, and a shadow under it."""
    src = _argb(img)
    w, h = src.width(), src.height()
    s = max(8, min(int(size), w - 2, h - 2, 600))
    if s < 8 or w < 10 or h < 10:
        return src, (0, 0)
    out = QImage(src)
    p = QPainter(out)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        a, b = QPointF(w - s, h), QPointF(w, h - s)  # the fold runs from a to b; the corner beyond it is turned over
        corner = QPointF(w, h)
        # a soft shadow on the page, along the fold
        sh = QLinearGradient(QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2), QPointF((a.x() + b.x()) / 2 - s * 0.35, (a.y() + b.y()) / 2 - s * 0.35))
        sh.setColorAt(0.0, QColor(0, 0, 0, 90))
        sh.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(sh))
        p.drawPolygon(QPolygonF([a, b, QPointF(b.x() - s * 0.35, b.y() - s * 0.35), QPointF(a.x() - s * 0.35, a.y() - s * 0.35)]))
        # the corner is cut away
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.drawPolygon(QPolygonF([a, b, corner]))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        # the flap: the corner mirrored across the fold, with a light gradient
        mirror = QPointF(w - s, h - s)
        flap = QLinearGradient(mirror, QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2))
        flap.setColorAt(0.0, QColor(250, 250, 250))
        flap.setColorAt(1.0, QColor(196, 198, 204))
        p.setBrush(QBrush(flap))
        p.setPen(QPen(QColor(0, 0, 0, 50), 1))
        p.drawPolygon(QPolygonF([a, b, mirror]))
    finally:
        p.end()
    return out, (0, 0)


def watermark(img: QImage, text: str = "SAMPLE", opacity: int = 25, place: str = "tiled", size: int = 0, color: str = "#808080") -> Result:
    """Words laid over the picture: tiled across it on a slant, in the middle, or in the bottom right corner. `opacity` is a percent
    (5 .. 90); `size` is the letter height in pixels (0: chosen from the picture). Written into the pixels (it cannot be moved afterwards)."""
    src = _argb(img)
    text = (text or "").strip()[:80]
    if not text:
        return src, (0, 0)
    w, h = src.width(), src.height()
    out = QImage(src)
    px = int(size) if int(size) > 0 else max(14, min(w, h) // 9)
    px = min(px, 600)
    c = QColor(color) if QColor(color).isValid() else QColor("#808080")
    c.setAlpha(int(255 * max(5, min(90, int(opacity))) / 100))
    f = QFont()
    f.setPixelSize(px)
    f.setBold(True)
    fm = QFontMetricsF(f)
    tw, th = fm.horizontalAdvance(text), fm.height()
    p = QPainter(out)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setFont(f)
        p.setPen(c)
        if place == "corner":
            p.drawText(QPointF(max(2, w - tw - px * 0.5), h - px * 0.5 - fm.descent()), text)
        elif place == "centre":
            p.translate(w / 2, h / 2)
            p.drawText(QPointF(-tw / 2, th / 4), text)
        else:
            p.translate(w / 2, h / 2)
            p.rotate(-30)
            diag = math.hypot(w, h)
            stepx, stepy = tw + px * 2, th * 2.6
            n = 0
            y = -diag / 2
            while y < diag / 2 and n < 400:
                x = -diag / 2 - (stepx / 2 if int(y / stepy) % 2 else 0)
                while x < diag / 2 and n < 400:
                    p.drawText(QPointF(x, y), text)
                    x += stepx
                    n += 1
                y += stepy
    finally:
        p.end()
    return out, (0, 0)


def caption(img: QImage, lines=(), dark: bool = False) -> Result:
    """A strip under the picture with a few lines of capture information (what it is, where from, when). The marks keep their places."""
    src = _argb(img)
    rows = [str(l).strip()[:MAX_CAPTION_CHARS] for l in list(lines)[:6] if str(l).strip()]
    if not rows:
        return src, (0, 0)
    w, h = src.width(), src.height()
    px = max(12, min(40, round(w / 60)))
    f = QFont()
    f.setPixelSize(px)
    fm = QFontMetricsF(f)
    pad = px * 0.7
    out_w = max(w, 80)
    wrapped = rows  # (a line longer than the picture is cut with an ellipsis)
    box_h = int(math.ceil(pad * 2 + fm.height() * len(wrapped)))
    out = QImage(out_w, h + box_h, QImage.Format_ARGB32)
    out.fill(QColor("#14171c") if dark else QColor("#f4f5f7"))
    p = QPainter(out)
    try:
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.drawImage(0, 0, src)
        p.setFont(f)
        p.setPen(QColor("#e6e8ec") if dark else QColor("#1b1e24"))
        for n, r in enumerate(wrapped):
            p.drawText(QRectF(pad, h + pad + n * fm.height(), out_w - 2 * pad, fm.height()), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine,
                       fm.elidedText(r, Qt.ElideRight, out_w - 2 * pad))
    finally:
        p.end()
    return out, (0, 0)


def replace_color(img: QImage, old: str = "#ff0000", new: str = "#00ff00", tolerance: int = 24) -> Result:
    """Every pixel near `old` (each of red, green and blue within `tolerance`, 0 .. 255) becomes `new`; its transparency is kept."""
    src = _argb(img)
    a, b = QColor(old), QColor(new)
    if not a.isValid() or not b.isValid() or (a.rgb() == b.rgb()):
        return src, (0, 0)
    tol = max(0, min(255, int(tolerance)))
    w, h = src.width(), src.height()
    raw = bytes(src.constBits())[:w * h * 4]  # B, G, R, A for every pixel
    n = w * h
    keep = None
    for chan, ref in ((0, a.blue()), (1, a.green()), (2, a.red())):  # which pixels are near, one color at a time
        table = bytes(255 if abs(v - ref) <= tol else 0 for v in range(256))
        m = int.from_bytes(raw[chan::4].translate(table), "little")
        keep = m if keep is None else keep & m
    out = bytearray(raw)
    for chan, target in ((0, b.blue()), (1, b.green()), (2, b.red())):
        orig = int.from_bytes(raw[chan::4], "little")
        full = int.from_bytes(bytes([target]) * n, "little")
        out[chan::4] = ((orig & ~keep) | (full & keep)).to_bytes(n, "little")
    return QImage(bytes(out), w, h, w * 4, QImage.Format_ARGB32).copy(), (0, 0)


SIMPLIFY_COLORS = {1: 14, 2: 10, 3: 7, 4: 5, 5: 4}  # how many levels of each color are kept, by how much is simplified
SIMPLIFY_SOFT = {1: 3.0, 2: 4.5, 3: 6.5, 4: 9.0, 5: 12.0}  # how much the small detail is smoothed away (the size of the smallest thing kept, in pixels, roughly).
# (Absolute pixels, not a part of the picture: at the default level 3, text from 12 to 24 pixels high is read as nothing by Windows' own recognition, on a small
# picture and on a 1080p screenshot alike. The dialog shows the middle of the real picture at its real size, so what it shows is what OK gives.)


def _posterize_table(levels: int) -> bytes:
    levels = max(2, int(levels))
    return bytes(min(255, round(round(v / 255 * (levels - 1)) * 255 / (levels - 1))) for v in range(256))


def _edge_strength(gray: QImage) -> QImage:
    """How sharply the brightness changes at each pixel (|difference with the pixel to the left| + |with the one above|), as a gray picture."""
    out = QImage(gray.size(), QImage.Format_RGB32)
    out.fill(0xFF000000)
    for dx, dy in ((1, 0), (0, 1)):
        d = gray.convertToFormat(QImage.Format_RGB32).copy()
        p = QPainter(d)
        try:
            p.setCompositionMode(QPainter.CompositionMode_Difference)
            p.drawImage(dx, dy, gray)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(0, 0, d.width() if dy else dx, d.height() if dx else dy, QColor(0, 0, 0))  # (the first column / row has no pixel before it: no difference, not the pixel's own brightness)
        finally:
            p.end()
        q = QPainter(out)
        try:
            q.setCompositionMode(QPainter.CompositionMode_Plus)
            q.drawImage(0, 0, d)
        finally:
            q.end()
    return out


def simplify(img: QImage, level: int = 3, check=None) -> Result:
    """A calmer version of the picture: small detail smoothed away, colors reduced to a few flat ones, and the outlines of what is left drawn in
    soft dark lines (level 1 keeps much, 5 keeps only the big shapes). Text becomes a smudge. This is NOT a redaction: it only hides detail the
    way a low-resolution picture does, and the picture is still the person's to keep or throw away. A picture over 25 million pixels is refused (an empty
    picture comes back). `check`, when given, is called between the stages and may raise to stop the work (the Cancel button)."""
    if img.width() * img.height() > MAX_SIMPLIFY_PIXELS:
        return QImage(), (0, 0)
    stage = check or (lambda: None)
    lv = max(1, min(5, int(level)))
    src = _argb(img)
    w, h = src.width(), src.height()
    flat = _through_table(_soft(src, SIMPLIFY_SOFT[lv]), _posterize_table(SIMPLIFY_COLORS[lv]))
    stage()
    smooth = _soft(src, max(2.0, SIMPLIFY_SOFT[lv] / 2)).convertToFormat(QImage.Format_RGB32)
    stage()
    edges = _edge_strength(smooth).convertToFormat(QImage.Format_Grayscale8)
    stage()
    cut = 18 + 6 * lv  # the weaker the change, the less of a line (small ripples of the picture are no outline)
    table = bytes(0 if v < cut else min(255, (v - cut) * 4) for v in range(256))
    stride = edges.bytesPerLine()
    raw = bytes(edges.constBits())[:stride * h].translate(table)
    mask = QImage(raw, w, h, stride, QImage.Format_Alpha8).copy()
    line = QImage(w, h, QImage.Format_ARGB32)
    line.fill(QColor(30, 30, 40, 150))
    p = QPainter(line)
    try:
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mask)
    finally:
        p.end()
    out = flat.copy()
    q = QPainter(out)
    try:
        q.setCompositionMode(QPainter.CompositionMode_SourceOver)
        q.drawImage(0, 0, line)
    finally:
        q.end()
    return out, (0, 0)


def _feathered(mask: QImage, edge: int) -> QImage:
    """The edge of a mask made soft over about `edge` pixels (0 leaves it hard)."""
    if edge <= 0:
        return mask
    w, h = mask.width(), mask.height()
    g = QImage(bytes(mask.constBits())[:mask.bytesPerLine() * h], w, h, mask.bytesPerLine(), QImage.Format_Grayscale8).copy()  # (same bytes: a gray picture)
    f = 1 + max(1, int(edge))
    small = g.scaled(max(1, w // f), max(1, h // f), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    back = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_Grayscale8)
    stride = back.bytesPerLine()
    table = bytes(0 if v < 64 else 255 if v > 192 else round((v - 64) * 255 / 128) for v in range(256))  # (a little contrast: the edge stays near where it was)
    return QImage(bytes(back.constBits())[:stride * h].translate(table), w, h, stride, QImage.Format_Alpha8).copy()


def remove_background(img: QImage, tolerance: int = 24, inside: bool = False, edge: int = 1, check=None) -> Result:
    """Makes the background transparent: the colors along the picture's border, and whatever joins them within `tolerance` (0 .. 255), go. `inside`
    also removes the same colors anywhere in the picture (the holes of letters and rings). The edge is softened over about `edge` pixels. Plain or
    gently graded backgrounds work well; a photograph of something on a busy background does not (it is a color rule, not a model, and nothing is
    downloaded). A picture too big for the color tools is refused (an empty picture comes back)."""
    import pixels

    src = _argb(img)
    w, h = src.width(), src.height()
    if w * h > pixels.MAX_WAND_PIXELS:
        return QImage(), (0, 0)
    step = max(6, (2 * (w + h)) // 40)
    seeds = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    seeds += [(x, 0) for x in range(step, w - 1, step)] + [(x, h - 1) for x in range(step, w - 1, step)]
    seeds += [(0, y) for y in range(step, h - 1, step)] + [(w - 1, y) for y in range(step, h - 1, step)]
    gone = None
    used = 0
    for x, y in seeds:
        if check is not None:
            check()
        if gone is not None and gone.pixelColor(x, y).alpha() == 255:
            continue
        if used >= 14:
            break
        m = pixels.wand_mask(src, x, y, tolerance, contiguous=not inside)
        if m is None:
            return QImage(), (0, 0)
        used += 1
        if gone is None:
            gone = m
        else:
            p = QPainter(gone)
            try:
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                p.drawImage(0, 0, m)
            finally:
                p.end()
    if gone is None or pixels.is_empty(gone):
        return src, (0, 0)
    keep = _feathered(pixels.invert(gone), edge)
    out = src.copy()
    pixels._apply_mask(out, keep)  # (the transparency it already had is multiplied in, not replaced)
    return out, (0, 0)


EFFECTS: Dict[str, Callable[..., Result]] = {
    "brightness": brightness, "contrast": contrast, "invert": invert, "grayscale": grayscale, "sepia": sepia,
    "border": border, "shadow": shadow, "saturation": saturation, "soften": soften, "sharpen": sharpen,
    "round_corners": round_corners, "fade_edges": fade_edges, "torn_edge": torn_edge, "saw_edge": saw_edge, "wave_edge": wave_edge,
    "perspective": perspective, "page_curl": page_curl, "watermark": watermark, "caption": caption, "replace_colour": replace_color,
    "simplify": simplify, "remove_background": remove_background,
}
