"""Small dialogs for the picture-wide changes (size, canvas, new blank picture, effects). Each one only asks; the editor applies the answer."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QListWidget, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from document import MAX_PIXELS
from notelabel import Note
import safetext


class _PrivateCopy:
    """Copies and cuts made in these fields go through export.copy_text: Windows keeps them out of the clipboard history and the cloud
    clipboard, and a redaction of the picture the words were read from (the dialog's own capture and area) clears them. The built-in
    copy and cut do neither, so they are replaced."""

    def _selected(self) -> str:
        if hasattr(self, "textCursor"):
            return self.textCursor().selectedText()
        return self.selectedText()

    def _capture(self):
        win = self.window()
        return getattr(win, "doc", None), getattr(win, "area", None)

    def _copy_selection(self) -> bool:
        from export import copy_text

        text = self._selected()
        if not text:
            return False
        doc, area = self._capture()
        copy_text(text, doc, area)
        return True

    def _cut_selection(self) -> bool:
        if not self._copy_selection():
            return False
        if hasattr(self, "textCursor"):
            cursor = self.textCursor()
            cursor.removeSelectedText()
            self.setTextCursor(cursor)
        else:
            self.insert("")  # (replaces the selection with nothing)
        return True

    def keyPressEvent(self, event):
        from PySide6.QtGui import QKeySequence

        if event.matches(QKeySequence.Copy) and self._copy_selection():
            event.accept()
            return
        if event.matches(QKeySequence.Cut) and self._cut_selection():
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        from PySide6.QtGui import QAction

        menu = self.createStandardContextMenu()
        for act in list(menu.actions()):
            # Qt's own items read "&Copy<TAB>Ctrl+C" and "Cu&t<TAB>Ctrl+X": the label is the part before the tab, without the mnemonic
            label = act.text().split("\t")[0].replace("&", "").strip().lower()
            if label in ("copy", "cut"):
                menu.removeAction(act)  # (the built-in Copy and Cut are replaced by the private ones, below)
        has = bool(self._selected())
        copy = QAction("Copy", menu)
        copy.setEnabled(has)
        copy.triggered.connect(self._copy_selection)
        cut = QAction("Cut", menu)
        cut.setEnabled(has)
        cut.triggered.connect(self._cut_selection)
        first = menu.actions()[0] if menu.actions() else None
        menu.insertAction(first, copy)
        menu.insertAction(first, cut)
        menu.exec(event.globalPos())
        menu.deleteLater()


class _NoCopyList(QListWidget):
    """The Find details list: its rows show the details the person is about to hide. Copy and Cut are refused here, and there is no menu."""

    def keyPressEvent(self, event):
        from PySide6.QtGui import QKeySequence

        if event.matches(QKeySequence.Copy) or event.matches(QKeySequence.Cut):
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        event.accept()


class _PrivatePlainEdit(_PrivateCopy, QPlainTextEdit):
    pass


class _PrivateLineEdit(_PrivateCopy, QLineEdit):
    pass


class TextDialog(QDialog):
    """The words read from a picture: edit them if the reading got a letter wrong, then copy."""

    def __init__(self, text: str, parent=None, doc=None, area=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QPlainTextEdit

        self.doc, self.area = doc, area  # the capture the words came from (and the area of it): a redaction there clears them from the clipboard

        self.setWindowTitle("Text in the picture")
        self.resize(520, 360)
        lay = QVBoxLayout(self)
        self.edit = _PrivatePlainEdit(text)
        lay.addWidget(self.edit, 1)
        self.note = Note("Read on this computer by Windows. Check it before you rely on it: a reading can get a letter wrong.")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setDefault(True)
        self.copy_btn.clicked.connect(self.copy)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(self.copy_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self.copied = False

    def copy(self):
        import export

        export.copy_text(self.edit.toPlainText(), self.doc, self.area)
        self.copied = True
        self.accept()


class FindDetailsDialog(QDialog):
    """What the automatic search found (emails, numbers, addresses): every match is listed and shown on the picture, the person ticks the
    ones to hide, and nothing is redacted until the button is pressed."""

    def __init__(self, matches, on_change, parent=None):
        super().__init__(parent)
        import autoredact
        from PySide6.QtWidgets import QListWidget, QListWidgetItem

        self.setWindowTitle("Find private details")
        self.resize(460, 420)
        self.matches = list(matches)
        self.on_change = on_change
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("Found on this picture (shown with orange boxes). Tick what to hide, then press the button. Nothing is hidden before that.")))
        self.kind_boxes = {}
        row = QHBoxLayout()
        for kind, label in autoredact.KINDS.items():
            n = sum(1 for m in self.matches if m.kind == kind)
            if n:
                b = QCheckBox(f"{label} ({n})")
                b.setChecked(True)
                b.toggled.connect(lambda _c: self._changed())
                self.kind_boxes[kind] = b
                row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.list = _NoCopyList()
        self.items = []
        for m in self.matches:
            it = QListWidgetItem(f"{m.label}: {m.text}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.list.addItem(it)
            self.items.append(it)
        self.list.itemChanged.connect(lambda _i: self._changed())
        lay.addWidget(self.list, 1)
        self.note = Note(__import__("autoredact").LIMITS)
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        row2 = QHBoxLayout()
        self.go = QPushButton("")
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        cancel = QPushButton("Close without hiding anything")
        cancel.clicked.connect(self.reject)
        row2.addStretch(1)
        row2.addWidget(self.go)
        row2.addWidget(cancel)
        lay.addLayout(row2)
        self._changed()

    def _ticked(self, i: int) -> bool:
        m = self.matches[i]
        box = self.kind_boxes.get(m.kind)
        return box is not None and box.isChecked() and self.items[i].checkState() == Qt.Checked

    def checked_rects(self):
        return [self.matches[i].rect for i in range(len(self.matches)) if self._ticked(i)]

    def _changed(self):
        n = len(self.checked_rects())
        self.go.setText(f"Hide the {n} ticked" if n else "Nothing ticked")
        self.go.setEnabled(n > 0)
        self.on_change([(m.rect, self._ticked(i)) for i, m in enumerate(self.matches)])


class _ClickLabel(QLabel):
    """A label that says where in it the person clicked (the preview: a click moves the part of the picture that is shown)."""

    clicked = Signal(object)  # the QPoint in the label

    def mousePressEvent(self, e):
        self.clicked.emit(e.position().toPoint())
        super().mousePressEvent(e)


class _PreviewDialog(QDialog):
    """A picture-wide change with a live preview: the preview is the real effect run on a small copy of the picture (so what is shown is what a click on
    OK does), shown over a chequered background so a transparent part can be seen. Subclasses say which effect and give its values."""

    EFFECT = ""
    TITLE = ""
    SIDE = 360
    REAL = False  # the preview is the MIDDLE of the real picture at its real size (not a small copy of all of it): for a change whose look depends on the size of the detail
    REAL_SIZE = (480, 320)
    REAL_MARGIN = 64  # extra picture round the part shown, so the edges of the part are what they would be in the whole picture

    def __init__(self, base, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QTimer

        self.setWindowTitle(self.TITLE)
        if self.REAL:
            self.small = None
            self.base = base  # (a shared copy, not a second picture; let go of when the window closes)
        else:
            self.small = base.scaled(self.SIDE, self.SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation) if max(base.width(), base.height()) > self.SIDE else base.copy()
            self.base = None
        self.form = QFormLayout(self)
        self.view = _ClickLabel()
        self.center = None  # (REAL previews) where in the real picture the part shown is centerd: None is the middle; a click on the preview moves it
        self._part_origin = None
        if self.REAL:
            self.view.setFixedSize(*self.REAL_SIZE)
            self.view.setCursor(Qt.PointingHandCursor)
            self.view.setToolTip(safetext.plain("Click to look at another part of the picture"))
            self.view.clicked.connect(self.look_at)
        else:
            self.view.setFixedSize(self.SIDE, int(self.SIDE * 0.75))
        self.view.setAlignment(Qt.AlignCenter)
        self.form.addRow(self.view)
        self.note = Note("")
        self.note.setWordWrap(True)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.refresh)

    def finish(self):
        self.form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.form.addRow(bb)
        self.refresh()

    def changed(self, *_):
        self.timer.start()

    def done(self, result):
        self.timer.stop()
        self.small = self.base = None  # (the picture is not kept by a window that has closed)
        super().done(result)

    def preview_result(self):
        """(the picture shown, where its top left is in the real picture). For a REAL preview the effect is run on the middle part of the real picture (with a
        margin that is cut off again) and nothing is made smaller, so a pixel shown is a pixel OK gives."""
        import effects
        from PySide6.QtCore import QPoint, QRect

        if not self.REAL:
            new, _off = effects.EFFECTS[self.EFFECT](self.small, **self.values())
            return new, QPoint(0, 0)
        whole = self.base.rect()
        w, h = min(self.REAL_SIZE[0], whole.width()), min(self.REAL_SIZE[1], whole.height())
        cx, cy = (whole.width() // 2, whole.height() // 2) if self.center is None else (self.center.x(), self.center.y())
        part = QRect(max(0, min(whole.width() - w, cx - w // 2)), max(0, min(whole.height() - h, cy - h // 2)), w, h)
        self._part_origin = part.topLeft()
        area = part.adjusted(-self.REAL_MARGIN, -self.REAL_MARGIN, self.REAL_MARGIN, self.REAL_MARGIN).intersected(whole)
        new, _off = effects.EFFECTS[self.EFFECT](self.base.copy(area), **self.values())
        if new.isNull():
            return new, part.topLeft()
        return new.copy(part.translated(-area.topLeft())), part.topLeft()

    def look_at(self, pos):
        """A click on the preview: the part shown is now centerd on the place clicked (in the real picture)."""
        from PySide6.QtCore import QPoint

        if not self.REAL or self.base is None or self._part_origin is None:
            return
        self.center = QPoint(self._part_origin.x() + pos.x(), self._part_origin.y() + pos.y())
        self.refresh()

    def refresh(self):
        from PySide6.QtGui import QBrush, QImage, QPainter, QPixmap

        if self.small is None and self.base is None:
            return
        new, _origin = self.preview_result()
        if new.isNull():
            self.view.setText("This picture is too big for this.")
            return
        shown = QImage(new.size(), QImage.Format_ARGB32)
        shown.fill(QColor("#ffffff"))
        p = QPainter(shown)
        try:
            tile = QImage(16, 16, QImage.Format_RGB32)
            tile.fill(QColor("#e4e4e4"))
            q = QPainter(tile)
            q.fillRect(0, 0, 8, 8, QColor("#ffffff"))
            q.fillRect(8, 8, 8, 8, QColor("#ffffff"))
            q.end()
            p.fillRect(shown.rect(), QBrush(tile))
            p.drawImage(0, 0, new)
        finally:
            p.end()
        pix = QPixmap.fromImage(shown)
        self.view.setPixmap(pix if self.REAL else pix.scaled(self.view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def values(self) -> dict:
        return {}


class ChangeWordsDialog(QDialog):
    """The words found under a click, to be changed: what they should say, how big and whether bold, with a preview of the real change on that part
    of the picture. The new words are drawn in a plain font in the color measured from the old ones: it is an approximation, and the dialog says so."""

    def __init__(self, base, rect, text: str, parent=None):
        super().__init__(parent)
        import textedit
        from PySide6.QtCore import QTimer

        self.base, self.rect = base, rect
        self.setWindowTitle("Change the words")
        form = QFormLayout(self)
        self.view = QLabel()
        self.view.setMinimumHeight(60)
        self.view.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.addRow(self.view)
        self.text = _PrivateLineEdit(text)
        form.addRow("It should say", self.text)
        self.size = QSpinBox()
        self.size.setRange(6, 120)
        self.size.setValue(textedit.guess_size(rect))
        self.size.setSuffix(" pixels")
        form.addRow("Size", self.size)
        self.bold = QCheckBox("Bold")
        form.addRow(self.bold)
        self.note = Note("Windows read these words on this computer; check them. The new words are drawn in a plain font in the color of the old ones, so a "
                           "careful eye can tell the picture was edited: this is for fixing your own capture, not for making it look untouched.")
        self.note.setWordWrap(True)
        form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.refresh)
        for w in (self.text.textChanged, self.size.valueChanged, self.bold.toggled):
            w.connect(lambda *_: self.timer.start())
        self.refresh()

    def refresh(self):
        import textedit
        from PySide6.QtGui import QPixmap

        if self.base is None:
            return
        part = self.rect.adjusted(-12, -8, 12, 8).intersected(self.base.rect())
        v = self.values()
        new, how, window = textedit.changed_window(self.base, self.rect, v["text"], size=v["size"], bold=v["bold"])  # (the window round the line: never the whole picture)
        if new is None:
            self.view.setText(how)
            return
        shown = new.copy(part.translated(-window.topLeft()).intersected(new.rect()))
        if shown.width() > 520:
            shown = shown.scaledToWidth(520, Qt.SmoothTransformation)
        self.view.setPixmap(QPixmap.fromImage(shown))

    def done(self, result):
        self.timer.stop()
        self.base = None  # (the picture is not kept by a window that has closed)
        super().done(result)

    def values(self) -> dict:
        return {"text": self.text.text(), "size": self.size.value(), "bold": self.bold.isChecked()}


class SimplifyDialog(_PreviewDialog):
    EFFECT = "simplify"
    TITLE = "Simplify the picture"
    REAL = True  # (how much detail goes depends on how big the detail is in pixels: the preview must be the real size)

    def __init__(self, base, parent=None):
        super().__init__(base, parent)
        self.level = QSpinBox()
        self.level.setRange(1, 5)
        self.level.setValue(3)
        self.level.setSuffix("  (1 keeps much, 5 only the big shapes)")
        self.level.valueChanged.connect(self.changed)
        self.form.addRow("How much", self.level)
        self.note.setText(safetext.plain("Small detail is smoothed away, colors are reduced to a few flat ones and outlines are drawn. The preview is the middle of your picture at its real "
                          "size (click on it to look at another part). At 3 and up, text from 12 to 24 pixels high turns into a smudge; at 1 and 2 it can still be read, and "
                          "bigger text can be read at any level. This is not a redaction: use Redact to hide something for good."))
        self.finish()

    def values(self) -> dict:
        return {"level": self.level.value()}


class BackgroundDialog(_PreviewDialog):
    EFFECT = "remove_background"
    TITLE = "Remove the background"

    def __init__(self, base, parent=None):
        super().__init__(base, parent)
        self.alike = QSpinBox()
        self.alike.setRange(0, 100)
        self.alike.setValue(12)
        self.alike.setSuffix(" %  (how alike the colors along the edge have to be)")
        self.alike.valueChanged.connect(self.changed)
        self.form.addRow("How alike", self.alike)
        self.inside = QCheckBox("Also take out the same colors inside the picture (the holes of letters and rings)")
        self.inside.toggled.connect(self.changed)
        self.form.addRow(self.inside)
        self.note.setText(safetext.plain("The colors along the picture's edge, and what joins them, become transparent. It is a color rule that runs on this computer, "
                          "not a model: it works for a plain or gently graded background, not for a photograph on a busy one."))
        self.finish()

    def values(self) -> dict:
        return {"tolerance": round(self.alike.value() * 2.55), "inside": self.inside.isChecked()}


class CutOutDialog(QDialog):
    """Which strip of the picture to take out (rows or columns), and how the join looks."""

    def __init__(self, width: int, height: int, parent=None):
        super().__init__(parent)
        import effects

        self.setWindowTitle("Cut out a strip")
        self.w, self.h = width, height
        form = QFormLayout(self)
        self.direction = QComboBox()
        self.direction.addItem("A band across (rows from top to bottom)", False)
        self.direction.addItem("A band down (columns from left to right)", True)
        self.direction.currentIndexChanged.connect(self._range)
        form.addRow("Take out", self.direction)
        self.first = QSpinBox()
        self.last = QSpinBox()
        form.addRow("From (pixels)", self.first)
        form.addRow("Up to (pixels)", self.last)
        self.seam = QComboBox()
        for key, label in effects.SEAMS:
            self.seam.addItem(label, key)
        self.seam.setCurrentIndex(self.seam.findData("zigzag"))
        form.addRow("The join looks like", self.seam)
        self.note = Note("")
        form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.buttons = bb
        for b in (self.first, self.last):
            b.valueChanged.connect(lambda _v: self._check())
        self._range()

    def _range(self):
        length = self.w if self.direction.currentData() else self.h
        for b in (self.first, self.last):
            b.setRange(0, length)
        self.first.setValue(length // 3)
        self.last.setValue(length // 3 * 2)
        self._check()

    def _check(self):
        length = self.w if self.direction.currentData() else self.h
        a, b = sorted((self.first.value(), self.last.value()))
        ok = 0 < b - a < length
        self.note.say("" if ok else "Choose a strip that is not empty and does not take the whole picture.", not ok)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(ok)

    def values(self):
        a, b = sorted((self.first.value(), self.last.value()))
        return bool(self.direction.currentData()), a, b, self.seam.currentData()


class VideoDialog(QDialog):
    """Makes a video of several kept captures: how long each is shown, the fade between them, the speed, a name, and the order (drag)."""

    def __init__(self, entries, parent=None):
        """`entries`: (capture id, its title) in the order they were chosen."""
        super().__init__(parent)
        import export
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtWidgets import QAbstractItemView, QDoubleSpinBox, QListWidget, QListWidgetItem

        self.setWindowTitle("Make a video from captures")
        self.resize(480, 480)
        form = QFormLayout(self)
        self.seconds = QDoubleSpinBox()
        self.seconds.setRange(0.5, 30.0)
        self.seconds.setSingleStep(0.5)
        self.seconds.setValue(3.0)
        self.seconds.setSuffix(" seconds each")
        form.addRow("Each capture is shown for", self.seconds)
        self.fade = QDoubleSpinBox()
        self.fade.setRange(0.0, 2.0)
        self.fade.setSingleStep(0.25)
        self.fade.setValue(0.5)
        self.fade.setSuffix(" seconds")
        form.addRow("Fade into the next", self.fade)
        self.fps = QComboBox()
        for n in export.VIDEO_FPS:
            self.fps.addItem(f"{n} pictures a second", n)
        self.fps.setCurrentIndex(max(0, self.fps.findData(15)))
        form.addRow("Speed", self.fps)
        self.title = QLineEdit()
        self.title.setPlaceholderText("Captures video")
        self.title.setMaxLength(120)
        form.addRow("Name", self.title)
        about = Note("Pictures, in order (drag to reorder). The video is a new recording; the captures are not changed. A redaction made in a capture later is not "
                       "carried into a video already made: delete the video and make it again.")
        about.setWordWrap(True)
        form.addRow(about)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        for cid, name in list(entries)[:export.MAX_VIDEO_PICTURES]:
            it = QListWidgetItem(name or cid)
            it.setData(_Qt.UserRole, cid)
            self.list.addItem(it)
        form.addRow(self.list)
        self.note = Note("" if len(entries) <= export.MAX_VIDEO_PICTURES else f"Only the first {export.MAX_VIDEO_PICTURES} are used.")
        form.addRow(self.note)
        self.length = QLabel()
        self.length.setWordWrap(True)
        form.addRow(self.length)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.buttons = bb
        self.seconds.valueChanged.connect(self._show_length)
        self.fps.currentIndexChanged.connect(self._show_length)
        self.list.model().rowsRemoved.connect(self._show_length)
        self._show_length()

    def _show_length(self, *_):
        """How long the video will be, and no OK when it would be longer than a video from captures may be."""
        import export

        secs = self.list.count() * round(self.seconds.value() * int(self.fps.currentData() or 15)) / int(self.fps.currentData() or 15)
        m, s = divmod(int(round(secs)), 60)
        too_long = secs > export.MAX_VIDEO_SECONDS
        self.length.setText(f"This video will be {m}:{s:02d} long." + (f" That is too long: at most {export.MAX_VIDEO_SECONDS // 60}:00. Use fewer pictures or a shorter time for "
                                                                       "each." if too_long else ""))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not too_long and self.list.count() > 0)

    def values(self) -> dict:
        from PySide6.QtCore import Qt as _Qt

        return {"ids": [self.list.item(n).data(_Qt.UserRole) for n in range(self.list.count())], "seconds_each": self.seconds.value(),
                "fade": self.fade.value(), "fps": int(self.fps.currentData()), "title": self.title.text().strip()}


class CombineDialog(QDialog):
    """Puts several captures together as one new picture: the layout, the order (drag), a title and a caption for each."""

    BACKGROUNDS = (("White", "#ffffff"), ("Light gray", "#e9ebef"), ("Dark", "#1b1e24"), ("Transparent", ""))

    def __init__(self, entries, parent=None):
        """`entries`: (capture id, its title) in the order they were chosen."""
        super().__init__(parent)
        import combine
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

        self.setWindowTitle("Put captures together")
        self.resize(520, 560)
        form = QFormLayout(self)
        self.layout_box = QComboBox()
        for key, label in combine.LAYOUTS:
            self.layout_box.addItem(label, key)
        form.addRow("Layout", self.layout_box)
        self.columns = QSpinBox()
        self.columns.setRange(1, 8)
        self.columns.setValue(2)
        form.addRow("Columns (for a grid)", self.columns)
        self.gap = QSpinBox()
        self.gap.setRange(0, 200)
        self.gap.setValue(24)
        self.gap.setSuffix(" px between")
        form.addRow("Space", self.gap)
        self.background = QComboBox()
        for label, color in self.BACKGROUNDS:
            self.background.addItem(label, color)
        form.addRow("Background", self.background)
        self.title = QLineEdit()
        self.title.setPlaceholderText("(none)")
        self.title.setMaxLength(combine.MAX_TITLE)
        form.addRow("Title", self.title)
        form.addRow(QLabel(safetext.plain("Pictures, in order (drag to reorder; double-click a line to change its caption):")))
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        for cid, name in list(entries)[:combine.MAX_IMAGES]:
            it = QListWidgetItem(name or "")
            it.setData(_Qt.UserRole, cid)
            it.setFlags(it.flags() | _Qt.ItemIsEditable)
            self.list.addItem(it)
        form.addRow(self.list)
        self.note = Note("" if len(entries) <= combine.MAX_IMAGES else f"Only the first {combine.MAX_IMAGES} are used.")
        form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.buttons = bb

    def values(self) -> dict:
        from PySide6.QtCore import Qt as _Qt

        rows = [self.list.item(n) for n in range(self.list.count())]
        return {"ids": [r.data(_Qt.UserRole) for r in rows], "captions": [r.text() for r in rows],
                "layout": self.layout_box.currentData(), "columns": self.columns.value(), "gap": self.gap.value(),
                "background": self.background.currentData(), "title": self.title.text()}


class BatchDialog(QDialog):
    """Writes the chosen captures as picture files: a format, a largest size, and effects, all at once."""

    FORMATS = (("PNG (sharp, any picture)", ".png"), ("JPEG (small photos)", ".jpg"), ("WebP", ".webp"), ("Bitmap", ".bmp"), ("TIFF", ".tif"),
               ("PDF (one page each)", ".pdf"))

    def __init__(self, count: int, parent=None):
        super().__init__(parent)
        import presets

        self.setWindowTitle(f"Export {count} capture(s) as files")
        form = QFormLayout(self)
        self.format = QComboBox()
        for label, ext in self.FORMATS:
            self.format.addItem(label, ext)
        form.addRow("Format", self.format)
        self.width_limit = QSpinBox()
        self.width_limit.setRange(0, 20000)
        self.width_limit.setSpecialValueText("as it is")
        self.width_limit.setSuffix(" px")
        form.addRow("No wider than", self.width_limit)
        self.height_limit = QSpinBox()
        self.height_limit.setRange(0, 20000)
        self.height_limit.setSpecialValueText("as it is")
        self.height_limit.setSuffix(" px")
        form.addRow("No taller than", self.height_limit)
        self.effect_boxes = {}
        for key, (label, _settings) in presets.EFFECT_CHOICES.items():
            box = QCheckBox(label)
            self.effect_boxes[key] = box
            form.addRow(box)
        self.margin = QCheckBox("Put the notes in a margin beside the picture (when it has pins)")
        self.margin.setChecked(True)
        form.addRow(self.margin)
        form.addRow(Note("The captures in the library are not changed. Files never replace ones that are already there."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Choose the folder…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self) -> dict:
        import presets

        chosen = {"effects": [k for k, b in self.effect_boxes.items() if b.isChecked()]}
        return {"ext": self.format.currentData(), "max_width": self.width_limit.value(), "max_height": self.height_limit.value(),
                "effects": presets.effect_calls(chosen), "with_margin": self.margin.isChecked()}


class ResizeDialog(QDialog):
    """New size in pixels or per cent, with the proportions kept when asked."""

    def __init__(self, width: int, height: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Resize picture")
        self.w0, self.h0 = width, height
        self._busy = False
        form = QFormLayout(self)
        self.unit = QComboBox()
        self.unit.addItem("pixels", "px")
        self.unit.addItem("per cent", "pct")
        self.unit.currentIndexChanged.connect(self._unit_changed)
        form.addRow("In", self.unit)
        self.width_box = QSpinBox()
        self.height_box = QSpinBox()
        for box in (self.width_box, self.height_box):
            box.setRange(1, 60000)
        self.width_box.setValue(width)
        self.height_box.setValue(height)
        self.width_box.valueChanged.connect(lambda v: self._changed("w", v))
        self.height_box.valueChanged.connect(lambda v: self._changed("h", v))
        form.addRow("Width", self.width_box)
        form.addRow("Height", self.height_box)
        self.keep = QCheckBox("Keep the proportions")
        self.keep.setChecked(True)
        form.addRow(self.keep)
        self.note = Note("")
        form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.buttons = bb
        self._show_note()

    def _unit_changed(self):
        self._busy = True
        try:
            if self.unit.currentData() == "pct":
                self.width_box.setRange(1, 1000)
                self.height_box.setRange(1, 1000)
                self.width_box.setValue(100)
                self.height_box.setValue(100)
            else:
                self.width_box.setRange(1, 60000)
                self.height_box.setRange(1, 60000)
                self.width_box.setValue(self.w0)
                self.height_box.setValue(self.h0)
        finally:
            self._busy = False
        self._show_note()

    def _changed(self, which: str, v: int):
        if self._busy:
            return
        if self.keep.isChecked():
            self._busy = True
            try:
                if self.unit.currentData() == "pct":
                    (self.height_box if which == "w" else self.width_box).setValue(v)
                elif which == "w":
                    self.height_box.setValue(max(1, round(v * self.h0 / self.w0)))
                else:
                    self.width_box.setValue(max(1, round(v * self.w0 / self.h0)))
            finally:
                self._busy = False
        self._show_note()

    def pixel_size(self):
        """(width, height) in pixels."""
        if self.unit.currentData() == "pct":
            return max(1, round(self.w0 * self.width_box.value() / 100)), max(1, round(self.h0 * self.height_box.value() / 100))
        return self.width_box.value(), self.height_box.value()

    def _show_note(self):
        w, h = self.pixel_size()
        big = w * h > MAX_PIXELS
        self.note.say(f"New size: {w} × {h} pixels" + ("  (too big)" if big else ""), big)
        ok = getattr(self, "buttons", None)
        if ok is not None:
            ok.button(QDialogButtonBox.Ok).setEnabled(not big)


class CanvasDialog(QDialog):
    """Room added round the picture, and what color it is (or transparent)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Canvas size")
        form = QFormLayout(self)
        self.boxes = {}
        for key, label in (("left", "Add on the left"), ("top", "Add on the top"), ("right", "Add on the right"), ("bottom", "Add on the bottom")):
            b = QSpinBox()
            b.setRange(0, 20000)
            b.setSuffix(" px")
            self.boxes[key] = b
            form.addRow(label, b)
        self.fill = QComboBox()
        for label, key in (("Transparent", ""), ("White", "#ffffff"), ("Black", "#000000"), ("Another color…", "other")):
            self.fill.addItem(label, key)
        self.other = "#808080"
        self.fill.activated.connect(self._pick)
        form.addRow("Fill with", self.fill)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _pick(self, _i: int):
        if self.fill.currentData() == "other":
            c = QColorDialog.getColor(QColor(self.other), self, "Canvas color")
            if c.isValid():
                self.other = c.name()
            else:
                self.fill.setCurrentIndex(0)

    def values(self):
        """(left, top, right, bottom, color) with "" for transparent."""
        col = self.fill.currentData()
        return (*(self.boxes[k].value() for k in ("left", "top", "right", "bottom")), self.other if col == "other" else col)


class BlankDialog(QDialog):
    """A new empty picture: its size and background."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New blank picture")
        form = QFormLayout(self)
        self.width_box = QSpinBox()
        self.height_box = QSpinBox()
        for b, v in ((self.width_box, 1280), (self.height_box, 720)):
            b.setRange(1, 12000)
            b.setValue(v)
            b.setSuffix(" px")
        form.addRow("Width", self.width_box)
        form.addRow("Height", self.height_box)
        self.fill = QComboBox()
        for label, key in (("White", "#ffffff"), ("Black", "#000000"), ("Light gray", "#e8e8e8"), ("Transparent", "")):
            self.fill.addItem(label, key)
        form.addRow("Background", self.fill)
        self.note = Note("")
        form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.buttons = bb
        for b in (self.width_box, self.height_box):
            b.valueChanged.connect(lambda _v: self._check())
        self._check()

    def _check(self):
        big = self.width_box.value() * self.height_box.value() > MAX_PIXELS
        self.note.say("That is too big for Sidenote." if big else "", big)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not big)

    def values(self):
        return self.width_box.value(), self.height_box.value(), self.fill.currentData()
