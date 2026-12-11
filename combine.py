"""Several pictures put together as one new picture: in a grid, side by side, one under another, or as numbered steps with a title and a
caption for each. The pictures become the base of a new capture; the title, the numbers and the captions are ordinary marks on it
(text and pins), so they can be edited, moved or deleted afterwards like any others."""
from __future__ import annotations

from typing import List, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from document import MAX_PIXELS, Item
from render import PIN_R, text_box, unit

LAYOUTS = (("grid", "A grid"), ("row", "Side by side"), ("column", "One under another"), ("steps", "Numbered steps"))
MAX_IMAGES = 24
MAX_CELL_WIDTH = 1600
MAX_CAPTION = 300
MAX_TITLE = 120


def _scaled(img: QImage, w: int, h: int) -> QImage:
    return img if (img.width(), img.height()) == (w, h) else img.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def _fit_width(img: QImage, w: int) -> QImage:
    return _scaled(img, w, max(1, round(img.height() * w / img.width())))


def build(images: Sequence[QImage], layout: str = "grid", columns: int = 2, gap: int = 24, background: str = "#ffffff", title: str = "",
          captions: Sequence[str] = ()) -> Tuple[QImage, List[Item]]:
    """The finished picture and the marks that go on it. Raises ValueError when there is nothing to combine or the result would be
    bigger than the program keeps."""
    imgs = [i.convertToFormat(QImage.Format_ARGB32) for i in images if i is not None and not i.isNull()][:MAX_IMAGES]
    if not imgs:
        raise ValueError("There are no pictures to put together.")
    if layout not in dict(LAYOUTS):
        layout = "grid"
    n = len(imgs)
    gap = max(0, min(200, int(gap)))
    caps = [str(c).strip()[:MAX_CAPTION] for c in list(captions)[:n]] + [""] * max(0, n - len(captions))
    title = (title or "").strip()[:MAX_TITLE]
    cols = n if layout == "row" else 1 if layout in ("column", "steps") else max(1, min(int(columns), n))
    if layout == "row":  # one height for all
        height = min(i.height() for i in imgs)
        dims = [(max(1, round(i.width() * height / i.height())), height) for i in imgs]
    else:  # one width for all
        width = min(MAX_CELL_WIDTH, min(i.width() for i in imgs))
        dims = [(width, max(1, round(i.height() * width / i.width()))) for i in imgs]
    drows = [dims[r:r + cols] for r in range(0, n, cols)]
    est_w = gap + sum(max(row[c][0] for row in drows if c < len(row)) for c in range(cols)) + gap * cols
    est_h = gap + sum(max(d[1] for d in row) + gap for row in drows)
    if max(est_w, 2 * gap + 200) * est_h > MAX_PIXELS:  # known from the sizes alone: nothing is scaled or allocated for a result that is refused
        raise ValueError("These pictures put together would be too big for Sidenote.")
    cells = [_scaled(i, *d) for i, d in zip(imgs, dims)]
    rows = [cells[r:r + cols] for r in range(0, n, cols)]
    col_w = [max(row[c].width() for row in rows if c < len(row)) for c in range(cols)]
    total_w = gap + sum(col_w) + gap * cols
    total_w = max(total_w, 2 * gap + 200)
    u = unit(_Size(total_w))

    def text(x, y, s, size=22.0, bold=False) -> Item:
        return Item("text", x=x, y=y, text=s, size=size, bold=bold, bg=False, color="#1b1e24")

    items: List[Item] = []
    y = float(gap)
    if title:
        t = text(gap, y, title, 30.0, True)
        items.append(t)
        y += text_box(t, u).height() + gap
    placed = []  # (picture, x, y)
    pin_r = PIN_R * u
    k = 0
    for row in rows:
        row_caps = [caps[k + c] for c in range(len(row))]
        head = 0.0
        if layout == "steps":  # the number and the caption sit above each picture
            probe = [text(0, 0, c) for c in row_caps if c]
            head = max([2 * pin_r] + [text_box(p, u).height() for p in probe]) + gap / 2
        x = float(gap)
        row_h = 0.0
        foot = 0.0
        for c, img in enumerate(row):
            if layout == "steps":
                items.append(Item("pin", x=x + pin_r, y=y + pin_r, color="#2f7df6"))
                if row_caps[c]:
                    items.append(text(x + 2 * pin_r + 8 * u, y + pin_r - 10 * u, row_caps[c]))
            placed.append((img, x, y + head))
            row_h = max(row_h, img.height())
            if layout != "steps" and row_caps[c]:
                cap = text(x, y + img.height() + gap / 3, row_caps[c])
                items.append(cap)
                foot = max(foot, text_box(cap, u).height() + gap / 3)
            x += col_w[c] + gap
        y += head + row_h + foot + gap
        k += len(row)
    total_h = max(1, int(y))
    if total_w * total_h > MAX_PIXELS:
        raise ValueError("These pictures put together would be too big for Sidenote.")
    out = QImage(total_w, total_h, QImage.Format_ARGB32)
    if not background:
        out.fill(Qt.transparent)  # "Transparent" in the dialog
    else:
        out.fill(QColor(background) if QColor(background).isValid() else QColor("#ffffff"))
    p = QPainter(out)
    try:
        for img, px, py in placed:
            p.drawImage(round(px), round(py), img)
    finally:
        p.end()
    return out, items


class _Size:
    """Just enough of a QSize for render.unit."""

    def __init__(self, w):
        self._w = w

    def width(self):
        return self._w
