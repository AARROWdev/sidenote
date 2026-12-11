"""Draws the README pictures (real fonts, nothing is shown on screen) from a made-up screenshot (a pretend settings window with a pretend key): nothing real is shown.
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


def mock_window() -> QImage:
    img = QImage(1100, 700, QImage.Format_ARGB32)
    img.fill(QColor("#f3f4f6"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.fillRect(0, 0, 1100, 44, QColor("#ffffff"))
    p.setPen(QColor("#1b1e24"))
    p.setFont(QFont("Segoe UI", 12, QFont.Bold))
    p.drawText(20, 29, "Acme Photos  ·  Settings")
    p.fillRect(0, 44, 230, 656, QColor("#e5e7eb"))
    p.setFont(QFont("Segoe UI", 11))
    for i, name in enumerate(["General", "Sync", "Sharing", "API access", "Billing", "About"]):
        if i == 3:
            p.fillRect(8, 64 + i * 44, 214, 36, QColor("#ffffff"))
        p.setPen(QColor("#111827"))
        p.drawText(24, 88 + i * 44, name)
    p.setFont(QFont("Segoe UI", 15, QFont.Bold))
    p.drawText(270, 100, "API access")
    p.setFont(QFont("Segoe UI", 11))
    p.setPen(QColor("#4b5563"))
    p.drawText(270, 130, "Let other programs use your library. Keep this key private.")
    p.fillRect(270, 160, 560, 44, QColor("#ffffff"))
    p.setPen(QPen(QColor("#d1d5db"), 1))
    p.drawRect(270, 160, 560, 44)
    p.setPen(QColor("#111827"))
    p.setFont(QFont("Consolas", 12))
    p.drawText(286, 188, "EXAMPLE-KEY-not-a-real-secret-0000")
    p.fillRect(850, 160, 120, 44, QColor("#2563eb"))
    p.setPen(QColor("#ffffff"))
    p.setFont(QFont("Segoe UI", 11, QFont.Bold))
    p.drawText(QRect(850, 160, 120, 44), Qt.AlignCenter, "Copy key")
    p.setPen(QColor("#111827"))
    p.setFont(QFont("Segoe UI", 11))
    p.drawText(270, 260, "Allow access from")
    for i, (label, on) in enumerate([("This computer only", True), ("My home network", False), ("Anywhere", False)]):
        y = 290 + i * 46
        p.setPen(QPen(QColor("#9ca3af"), 2))
        p.setBrush(QColor("#2563eb") if on else QColor("#ffffff"))
        p.drawEllipse(272, y, 20, 20)
        p.setPen(QColor("#111827"))
        p.drawText(306, y + 16, label)
    p.fillRect(270, 460, 200, 44, QColor("#dc2626"))
    p.setPen(QColor("#ffffff"))
    p.setFont(QFont("Segoe UI", 11, QFont.Bold))
    p.drawText(QRect(270, 460, 200, 44), Qt.AlignCenter, "Reset key")
    p.end()
    return img


def annotated() -> Document:
    d = Document(mock_window())
    d.title = "Reset your API key"
    d.redact(QRect(272, 162, 556, 40), "block")
    d.add(Item("box", x=262, y=150, x2=980, y2=214, color="#ffb020", width=4))
    d.add(Item("pin", x=262, y=150, text="Your key is shown here. It is hidden in this picture, so it is safe to share.", color="#ffb020"))
    d.add(Item("pin", x=244, y=300, text="Keep this on “This computer only” unless something else needs it.", color="#2f9bff"))
    d.add(Item("arrow", x=620, y=560, x2=475, y2=500, color="#ff3b30", width=5))
    d.add(Item("pin", x=620, y=560, text="Press Reset key if the old one leaked. The old key stops working at once.", color="#ff3b30"))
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
