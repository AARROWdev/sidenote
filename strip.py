"""The strip of open captures along the bottom of the editor: switch between them, keep one there (pin), or close it."""
from __future__ import annotations

import html
from typing import List

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout, QWidget
import safetext

THUMB = QSize(96, 60)


class Tile(QFrame):
    chosen = Signal(str)
    closed = Signal(str)
    pin_toggled = Signal(str)

    def __init__(self, item: dict, current: bool, parent=None):
        super().__init__(parent)
        self.cid = item["id"]
        self.recent = bool(item.get("recent"))  # one of the newest captures, offered although it is neither open nor pinned
        self.setFrameShape(QFrame.StyledPanel)
        self.setLineWidth(2 if current else 1)
        failed, waiting = str(item.get("failed") or ""), bool(item.get("waiting"))
        tip = html.escape(item.get("name") or item["title"] or "Capture")  # (a title from a file is text, never markup; the same name as the question about it)
        if failed:
            tip += "<br><b>Not kept in the library:</b> " + html.escape(failed) + "<br>It keeps its changes and is tried again."
        elif waiting:
            tip += "<br>Waiting: it was opened while the capture shown could not be kept. Click its picture to see it."
        self.setToolTip(safetext.plain(tip))
        if failed or waiting:
            self.setObjectName("failedTile" if failed else "waitingTile")
            self.setStyleSheet("QFrame#failedTile{border:2px solid #c0392b;border-radius:4px;}" if failed
                               else "QFrame#waitingTile{border:2px dashed #2b6cb0;border-radius:4px;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(2)
        self.pin = QToolButton()
        self.pin.setText("Pinned" if item["pinned"] else "Pin")
        self.pin.setCheckable(True)
        self.pin.setChecked(item["pinned"])
        self.pin.setToolTip(safetext.plain("Keep this capture in the strip after its window is closed"))
        self.pin.clicked.connect(lambda _=False: self.pin_toggled.emit(self.cid))
        top.addWidget(self.pin)
        top.addStretch(1)
        self.kind = QLabel(safetext.plain(str(item.get("kind") or "PNG")))  # the kind of capture in its corner: every capture in the Editor is a PNG for now (no other kind is set yet)
        self.kind.setTextFormat(Qt.PlainText)
        self.kind.setObjectName("kindBadge")
        self.kind.setStyleSheet("font-size:9px;font-weight:700;color:#FFFFFF;background:#FF7A3D;border-radius:6px;padding:0 4px;")
        self.kind.setAlignment(Qt.AlignCenter)
        top.addWidget(self.kind)
        self.close_btn = QToolButton()
        self.close_btn.setText("×")
        self.close_btn.setToolTip(safetext.plain("Close this capture" if item["open"] else "Remove it from the strip"))
        self.close_btn.setVisible(item["open"] or item["pinned"])  # (a recent capture is in the strip because it is recent: nothing to close or remove)
        self.close_btn.clicked.connect(lambda _=False: self.closed.emit(self.cid))
        top.addWidget(self.close_btn)
        lay.addLayout(top)
        self.picture = QToolButton()
        self.picture.setIconSize(THUMB)
        pm = item.get("thumb")
        self.picture.setIcon(QIcon(pm) if isinstance(pm, QPixmap) and not pm.isNull() else QIcon())
        self.picture.setFixedSize(THUMB.width() + 8, THUMB.height() + 8)
        self.picture.clicked.connect(lambda _=False: self.chosen.emit(self.cid))
        lay.addWidget(self.picture)
        label = QLabel(safetext.plain(item.get("short") or (item["title"] or "Capture")[:16]))
        label.setTextFormat(Qt.PlainText)  # a title in a project file may hold <img src=...>: it is shown as the letters it is
        label.setAlignment(Qt.AlignCenter)
        if not item["open"]:
            label.setObjectName("closed")  # (a capture whose window is closed: its name in italics; the look keeps the color, which is not paler: see skin.py)
        label.setStyleSheet("font-size:10px;")
        if failed or waiting:
            label.setText(safetext.plain(label.text() + chr(10) + ("Not kept" if failed else "Waiting")))
            label.setStyleSheet("font-size:10px;font-weight:bold;color:" + ("#c0392b;" if failed else "#2b6cb0;"))
        self.label = label
        lay.addWidget(label)


class StripBar(QScrollArea):
    """Shows `items` ({id, title, pinned, open, thumb}: the open captures, the pinned ones and the newest others); tells the caller what was clicked. Hidden while there is nothing to switch to."""

    chosen = Signal(str)
    closed = Signal(str)
    pin_toggled = Signal(str)
    has_more = Signal(bool)  # there is something to show in the strip (another capture): the caller's Recent button follows it

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFixedHeight(122)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.host = QWidget()
        self.row = QHBoxLayout(self.host)
        self.row.setContentsMargins(4, 2, 4, 2)
        self.row.setSpacing(6)
        self.setWidget(self.host)
        self.tiles: List[Tile] = []
        self.setVisible(False)
        self.hidden_by_person = False
        self.last_wanted = False

    def set_hidden_by_person(self, hidden: bool):
        """The person hid the strip (the Recent button of the footer): it stays hidden until they show it again."""
        self.hidden_by_person = hidden
        self.setVisible(not hidden and bool(self.tiles) and self.last_wanted)

    def set_items(self, items: List[dict], current: str):
        while self.row.count():
            item = self.row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.tiles = []
        for it in items:
            t = Tile(it, it["id"] == current, self.host)
            t.chosen.connect(self.chosen)
            t.closed.connect(self.closed)
            t.pin_toggled.connect(self.pin_toggled)
            self.row.insertWidget(len(self.tiles), t)
            self.tiles.append(t)
        self.row.addStretch(1)
        self.last_wanted = len(items) > 1 or any(i["pinned"] for i in items)
        self.setVisible(self.last_wanted and not self.hidden_by_person)
        self.has_more.emit(self.last_wanted)
