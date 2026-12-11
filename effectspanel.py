"""The Effects tab of the Editor's right-hand panel: the picture's effects in groups (grouped as the picture effects usually are), each with its
own setting and an Apply button. The effects are the same ones the Image menu's Effects list makes (effects.py does the work)."""
from __future__ import annotations

from typing import List, Tuple

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget
import safetext

PREVIEW = QSize(60, 42)  # the picture of an effect in its row

# (group, effect name, how it is named, the setting's own words, default, least, most, the parameter's name)
EFFECTS: List[Tuple[str, str, str, str, int, int, int, str]] = [
    ("Border and shadow", "border", "Border", "Width in pixels", 6, 1, 400, "width"),
    ("Border and shadow", "shadow", "Shadow", "How big, in pixels", 16, 2, 100, "size"),
    ("Edges", "round_corners", "Round corners", "Radius in pixels", 24, 1, 2000, "radius"),
    ("Edges", "fade_edges", "Fade the edges", "How far in, in pixels", 24, 1, 2000, "size"),
    ("Edges", "torn_edge", "Torn edge", "Depth in pixels", 14, 2, 400, "size"),
    ("Edges", "saw_edge", "Saw edge", "Depth in pixels", 12, 2, 400, "size"),
    ("Edges", "wave_edge", "Wave edge", "Depth in pixels", 10, 2, 400, "size"),
    ("Page", "page_curl", "Page curl", "How big the turned corner is, in pixels", 60, 8, 600, "size"),
    ("Filters", "soften", "Soften", "How much (2 to 40)", 4, 2, 40, "amount"),
    ("Filters", "sharpen", "Sharpen", "How much (1 to 100)", 50, 1, 100, "amount"),
    ("Filters", "grayscale", "Grayscale", "", 0, 0, 0, ""),  # (no setting: the whole picture is made gray)
    ("Filters", "sepia", "Sepia", "", 0, 0, 0, ""),
    ("Filters", "invert", "Invert colors", "", 0, 0, 0, ""),
    ("Color", "brightness", "Brightness", "-100 darker … 100 lighter", 0, -100, 100, "amount"),
    ("Color", "contrast", "Contrast", "-100 flatter … 100 stronger", 0, -100, 100, "amount"),
    ("Color", "saturation", "Saturation", "-100 gray … 100 vivid", 0, -100, 100, "amount"),
    ("Shape", "perspective", "Perspective…", "Opens the perspective settings (how far, and which side)", 0, 0, 0, ""),
    ("Text", "watermark", "Watermark…", "Opens the watermark settings (the text, where, how strong)", 0, 0, 0, ""),
]


def sample_picture() -> QImage:
    """A small picture to show an effect on: a blue band, an orange band, a white band with a dark bar (so a change shows)."""
    img = QImage(96, 64, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.fillRect(0, 0, 96, 22, QColor("#2f7de1"))
    p.fillRect(0, 22, 96, 20, QColor("#ff7a3d"))
    p.fillRect(14, 48, 68, 6, QColor("#1b3a6b"))
    p.end()
    return img


def preview_pixmap(name: str, value: int = 0, param: str = "") -> QPixmap:
    """What the effect does to the sample picture, with the setting the row shows: the effect itself, not a drawing of it."""
    import effects

    fn = effects.EFFECTS.get(name)
    if fn is None:
        return QPixmap()
    try:
        img, _offset = fn(sample_picture(), **({param: value} if param else {}))
    except Exception:  # (a preview is only a picture: when an effect cannot show itself, its row has no picture)
        return QPixmap()
    return QPixmap.fromImage(img).scaled(PREVIEW, Qt.KeepAspectRatio, Qt.SmoothTransformation)


class EffectsPanel(QWidget):
    """The effects, grouped. `applied` tells the editor which effect to make, with its setting."""

    applied = Signal(str, str, int)  # effect name, its parameter, its setting

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        head = QLabel(safetext.plain("Effects"))
        head.setAlignment(Qt.AlignCenter)
        head.setStyleSheet("font-weight:700;padding:4px;border-radius:4px;background:rgba(127,127,127,0.18);")
        outer.addWidget(head)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.rows = {}
        last_group = None
        for group, name, label, words, default, lo, hi, param in EFFECTS:
            if group != last_group:
                g = QLabel(safetext.plain(group))
                g.setStyleSheet("font-weight:700;margin-top:6px;")
                lay.addWidget(g)
                last_group = group
            row = QWidget()
            rl = QVBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(2)
            top = QHBoxLayout()
            picture = QLabel()
            picture.setFixedSize(PREVIEW)
            picture.setPixmap(preview_pixmap(name, default, param))  # (what the effect does: the row shows it)
            top.addWidget(picture)
            top.addWidget(QLabel(safetext.plain(label)), 1)
            apply_btn = QPushButton("Apply")
            apply_btn.setToolTip(safetext.plain(f"{label}: {words}"))
            top.addWidget(apply_btn)
            rl.addLayout(top)
            sl = QHBoxLayout()
            slider = QSlider(Qt.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(default)
            box = QSpinBox()
            box.setRange(lo, hi)
            box.setFixedWidth(64)
            box.setValue(default)
            box.setToolTip(safetext.plain(words))
            slider.valueChanged.connect(box.setValue)
            box.valueChanged.connect(slider.setValue)
            sl.addWidget(slider, 1)
            sl.addWidget(box)
            rl.addLayout(sl)
            if not param:
                slider.hide()
                box.hide()
            apply_btn.clicked.connect(lambda _=False, n=name, p=param, s=slider: self.applied.emit(n, p, s.value() if p else 0))
            if lo < 0:  # (brightness, contrast, saturation: at 0 they change nothing, so Apply waits until the setting is moved off 0)
                apply_btn.setEnabled(default != 0)
                slider.valueChanged.connect(lambda v, b=apply_btn: b.setEnabled(v != 0))
            lay.addWidget(row)
            self.rows[name] = (apply_btn, slider, box)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)
