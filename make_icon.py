"""Writes sidenote.ico (the program's icon, drawn by app.app_icon) with PNG pictures of every size inside."""
import os
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtWidgets import QApplication

import app as appmod

SIZES = (16, 24, 32, 48, 64, 128, 256)


def main(path: str):
    qa = QApplication.instance() or QApplication([])
    icon = appmod.app_icon()
    pngs = []
    for s in SIZES:
        buf = QByteArray()
        dev = QBuffer(buf)
        dev.open(QIODevice.WriteOnly)
        icon.pixmap(s, s).toImage().save(dev, "PNG")
        pngs.append((s, bytes(buf)))
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for s, png in pngs:
        entries += struct.pack("<BBBBHHII", 0 if s == 256 else s, 0 if s == 256 else s, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    with open(path, "wb") as f:
        f.write(head + entries + data)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "sidenote.ico"))
