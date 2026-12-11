"""Draws the README pictures (real fonts, nothing is shown on screen) from a placeholder screenshot, with Sidenote's own marks on it.
usage: python docs/make_screenshots.py     (writes docs/editor.png and docs/exported.png)"""
import os
import sys
import tempfile

os.environ["SIDENOTE_DATA"] = tempfile.mkdtemp(prefix="sidenote-shots-")  # (a scratch library: never the person's)
os.environ.setdefault("SIDENOTE_TEST", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication

import app as appmod
from document import Document, Item
from editor import Editor
from render import render


def placeholder_screenshot() -> QImage:
    """A neutral stand-in for a screenshot: a soft light-grey canvas with one large centered label and three grey bars where
    text would be (nothing that belongs to any program)."""
    img = QImage(1100, 700, QImage.Format_ARGB32)
    img.fill(QColor("#e9ecef"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QColor("#8b95a1"))
    p.setFont(QFont("Segoe UI", 56, QFont.Bold))
    p.drawText(QRect(0, 0, 1100, 700), Qt.AlignCenter, "YOUR SCREENSHOT HERE")
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#d3d8de"))
    for y, w in ((430, 520), (474, 380), (518, 460)):
        p.drawRoundedRect(QRect(300, y, w, 22), 11, 11)
    p.end()
    return img


def annotated() -> Document:
    """Sidenote's own marks, on the placeholder, describing Sidenote (no other program's name or content)."""
    d = Document(placeholder_screenshot())
    d.title = "Sidenote"
    d.redact(QRect(296, 470, 390, 30), "block")  # the solid black box over the second bar
    d.add(Item("highlight", x=296, y=426, x2=840, y2=458, color="#ffe066"))
    d.add(Item("pin", x=330, y=180, text="Numbered pins point at anything", color="#ffb020"))
    d.add(Item("pin", x=300, y=300, text="Notes line up in a margin beside the picture", color="#2f9bff"))
    d.add(Item("pin", x=470, y=470, text="Redaction really removes the pixels", color="#ff3b30"))
    d.add(Item("arrow", x=860, y=600, x2=720, y2=540, color="#ff3b30", width=5))
    d.add(Item("text", x=560, y=620, text="Arrows, boxes, text and highlights", color="#1b1e24", size=18.0))
    return d


def main():
    app = QApplication([])
    appmod.apply_look(1)  # the look the program starts with (Soft dusk)
    d = annotated()
    out = render(d, True, True)
    out.save(os.path.join(HERE, "exported.png"))
    ed = Editor(d, settings={"margin_on_export": True, "dark_margin": True})
    ed.resize(1240, 800)  # (the editor's default size: the Properties panel shows whole at it)
    ed.ensurePolished()
    ed.centralWidget().layout().activate()  # drawn without being shown: nothing appears on any screen
    ed.canvas.fit()
    app.processEvents()
    ed.grab().save(os.path.join(HERE, "editor.png"))
    ed._dirty = False
    ed.close()


if __name__ == "__main__":
    main()
