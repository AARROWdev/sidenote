"""Snapjot itself: the tray icon, the hotkeys, the capture flow, the library, the guide builder and the settings."""
from __future__ import annotations

import os
import time
from typing import Callable, List, Optional

from PySide6.QtCore import QEventLoop, QObject, QPoint, QRect, QRunnable, QSize, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import (QAction, QColor, QCursor, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QSpinBox, QSystemTrayIcon, QVBoxLayout, QWidget)

import archive
import capture
import export
import hotkeys
import imagedialogs
import render
import library_model
import presetdialogs
import presets
import skin
import clips
import gif
import mf
import recorddialogs
import recorder
import recordsession
import inside
import webcam
import spellunderline
import steps
import stepsession
import store
import timedcapture
from document import Document, Item, clean_tags, cursor_to_png
import printwatch
from editor import Editor
from editorshell import EditorShell
from glowframe import GlowFrame
from notelabel import Note, Said
from capture import app_name
import shapes
from picker import Picker, PickerModel
from scrolling import FollowRun, GridRun, ScrollRun, StitchError
from safetext import plain
import safetext

APP_NAME = "Snapjot"
SCROLL_MODES = ("scroll", "hscroll", "panorama", "scroll2d")
SHAPE_MODES = ("multiarea", "freehand")  # the pictures made of parts of the screen with the rest transparent
RECORD_MODES = ("record", "recordwin", "recordcam")  # the ways of recording a part of the screen (the same key that starts one stops it)
ACTIONS = (("region", "Capture an area"), ("screen", "Capture the whole screen"), ("window", "Capture a window"),
           ("scroll", "Capture a scrolling window"), ("hscroll", "Capture a window scrolling sideways"),
           ("menu", "Capture an open menu"),
           ("multiarea", "Capture several areas as one picture"), ("freehand", "Capture a freehand shape"),
           ("panorama", "Capture while I scroll"), ("scroll2d", "Capture a window scrolling both ways"), ("repeat", "Repeat the last capture"),
           ("text", "Grab text from the screen"), ("steps", "Record steps as I click"),
           ("record", "Record the screen"), ("recordwin", "Record a window"), ("recordcam", "Record the camera"), ("scanner", "Capture from a scanner or camera"))
ACTIONS += (("scheduled", "Capture at a set time"), ("interval", "Capture every few seconds"))  #


# The two kinds of way the capture window remembers (the way last used of each kind): the setting each one is kept in.
LAUNCHERS = (("image", "CAPTURE IMAGE", store.IMAGE_LAUNCH, "launcher_image_mode", "Take a picture"),
             ("video", "CAPTURE VIDEO", store.VIDEO_LAUNCH, "launcher_video_mode", "Record"))


def app_icon(size: int = 256) -> QIcon:
    """The icon, drawn here (a page with a numbered pin and a note line beside it), so there is no image file to lose."""
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        img = QImage(s, s, QImage.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)
        u = s / 64.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1f242c"))
        p.drawRoundedRect(4 * u, 4 * u, 56 * u, 56 * u, 12 * u, 12 * u)
        p.setBrush(QColor("#f4f5f7"))
        p.drawRoundedRect(10 * u, 12 * u, 28 * u, 40 * u, 4 * u, 4 * u)
        p.setBrush(QColor("#ffb020"))
        p.drawEllipse(int(22 * u), int(18 * u), int(14 * u), int(14 * u))
        p.setPen(QPen(QColor("#ffb020"), max(1.0, 3.2 * u), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(int(40 * u), int(25 * u), int(46 * u), int(25 * u))
        p.setPen(QPen(QColor("#9aa1ad"), max(1.0, 3.2 * u), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(int(46 * u), int(25 * u), int(54 * u), int(25 * u))
        p.drawLine(int(46 * u), int(36 * u), int(54 * u), int(36 * u))
        p.drawLine(int(46 * u), int(47 * u), int(54 * u), int(47 * u))
        p.end()
        ic.addPixmap(QPixmap.fromImage(img))
    return ic


class ScrollBar(QWidget):
    """A small window that stays on top while a scrolling capture runs: it counts the pictures and has a Stop button. It is kept
    out of the pictures themselves (see capture.hide_from_capture)."""

    def __init__(self, on_stop, title: str = "Scrolling capture"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.title = title
        self.setStyleSheet("QWidget{background:#1f242c;color:#e6e8ec;} QPushButton{padding:4px 12px;}")
        lay = QHBoxLayout(self)
        self.note = ""  # appended to the count (a warning that should stay on the bar)
        self.label = QLabel(safetext.plain(title + "…"))
        stop = QPushButton("Stop and keep")
        stop.clicked.connect(on_stop)
        lay.addWidget(self.label)
        lay.addWidget(stop)

    def set_count(self, n: int):
        self.label.setText(safetext.plain(f"{self.title}: {n} picture(s){self.note}"))

    def place_near(self, area: QRect):
        """Top center of the screen the window is on, as far from the window's own content as the screen allows."""
        for r, ratio in capture.screens_logical():
            if capture.physical_rect(r, ratio).contains(area.center()):
                self.adjustSize()
                self.move(r.x() + (r.width() - self.width()) // 2, r.y() + 8)
                return


def apply_look(n) -> dict:
    """The dusk look, preset `n`, for the whole application (Inter, palette and style sheet) and for the Bluebird parts (the capture window)."""
    import bluebird_style

    t = skin.apply(QApplication.instance(), n)
    bluebird_style.set_palette(bluebird_style.palette_from_theme(t))
    return t


def _entry_name(entry: dict) -> str:
    """The name of a capture that is not open, the same as its name while it is (see editor.capture_name)."""
    from editor import capture_name

    return capture_name(entry.get("title"), entry.get("app"), entry.get("created"))


def _entry_short(entry: dict) -> str:
    from editor import capture_short

    return capture_short(entry.get("title"), entry.get("app"), entry.get("created"))


DUPLICATE_NOTE = "Two actions (or a preset) cannot share one combination."
LOOK_PAUSE_MS = 300  # how long the Look list waits after a choice before the whole application is restyled


class _LookList(QComboBox):
    """The Look list: a wheel turning over it (on the way down a tall window) does not choose, only a list that has the keyboard does."""

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class SettingsDialog(QDialog):
    look_chosen = Signal(int)  # a preset was chosen in the Look list: the application shows it now

    def __init__(self, settings: dict, hk: "hotkeys.Hotkeys", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Snapjot settings")
        self.settings = settings
        self.hk = hk
        self.fields = {}
        self.notes = {}
        self.seed = {}
        form = QFormLayout(self)
        for name, label in ACTIONS:
            row = QWidget()
            rl = QVBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            seed = hk.specs.get(name) or settings["hotkeys"].get(name, "")  # what is really held now (a fallback after a clash, say)
            self.seed[name] = seed
            f = QLineEdit(seed)
            note = QLabel(safetext.plain(""))
            note.setWordWrap(True)
            f.textChanged.connect(lambda _t, n=name: self.recheck(n))
            rl.addWidget(f)
            rl.addWidget(note)
            self.fields[name] = f
            self.notes[name] = note
            form.addRow(label + " (hotkey)", row)
        self.presets = presets.clean_list(settings.get("presets", []))
        pb = QPushButton("Capture presets…")
        pb.clicked.connect(self._presets)
        form.addRow("Ready-made ways to capture", pb)
        self.delay = QSpinBox()
        self.delay.setRange(0, 30)
        self.delay.setSuffix(" seconds")
        self.delay.setValue(int(settings["delay_seconds"]))
        form.addRow("Wait before capturing", self.delay)
        self.look = _LookList()  # the look: each preset by name, with its gradient (a change shows at once and is kept)
        self.look.setIconSize(QSize(96, 22))
        ratio = self.devicePixelRatioF()
        for i, name in enumerate(skin.names(), 1):
            self.look.addItem(QIcon(skin.swatch(i, 96, 22, ratio)), f"{i:02d}  {name}", i)
        self.look.setCurrentIndex(skin.clean(settings.get("theme", 1)) - 1)
        self._look_sent = self.look.currentData()
        self.look.setAccessibleName("Look")
        self._look_timer = QTimer(self)  # a change is applied when the choosing stops (a key walking down the list or a wheel would restyle every window at each step)
        self._look_timer.setSingleShot(True)
        self._look_timer.setInterval(LOOK_PAUSE_MS)
        self._look_timer.timeout.connect(self.send_look)
        self.look.activated.connect(lambda _i: self._look_timer.start())
        form.addRow("Look (changes at once)", self.look)
        self.margin = QCheckBox("Put the notes in a margin beside the picture")
        self.margin.setChecked(settings["margin_on_export"])
        form.addRow(self.margin)
        self.dark = QCheckBox("Dark margin")
        self.dark.setChecked(settings["dark_margin"])
        form.addRow(self.dark)
        self.copy_after = QCheckBox("Copy every capture to the clipboard straight away")
        self.copy_after.setChecked(settings["copy_after_capture"])
        form.addRow(self.copy_after)
        self.open_after = QCheckBox("Open the editor after each capture")
        self.open_after.setChecked(settings["open_editor_after_capture"])
        form.addRow(self.open_after)
        self.cursor_box = QCheckBox("Include the mouse pointer in screen, area and window captures")
        self.cursor_box.setChecked(bool(settings.get("capture_cursor", False)))
        form.addRow(self.cursor_box)
        self.spell_box = QCheckBox("Underline misspelled words in text, callouts and notes (uses Windows' own dictionary; nothing leaves this computer)")
        self.spell_box.setChecked(bool(settings.get("spellcheck", True)))
        form.addRow(self.spell_box)
        self.steps_screen = QCheckBox("Step capture pictures the whole screen (not just the window that was clicked)")
        self.steps_screen.setChecked(settings.get("steps_area", "window") == "screen")
        form.addRow(self.steps_screen)
        self.adjust_box = QCheckBox("After I drag an area, let me adjust it (handles, typed width and height, move it) and press Enter to take it")
        self.adjust_box.setChecked(bool(settings.get("adjust_area", True)))
        form.addRow(self.adjust_box)
        self.aspect = QLineEdit(settings.get("capture_aspect", ""))
        self.aspect.setPlaceholderText("for example 16:9 (empty: any shape; Shift makes a square)")
        self.aspect.setMaxLength(8)
        form.addRow("Keep dragged areas this shape", self.aspect)
        self.fixed = QLineEdit(settings.get("fixed_capture_size", ""))
        self.fixed.setPlaceholderText("for example 1280x720 (empty: drag any area)")
        self.fixed.setMaxLength(16)
        form.addRow("Area captures of an exact size", self.fixed)
        self.fixed_at = QLineEdit(settings.get("fixed_capture_position", ""))
        self.fixed_at.setPlaceholderText("for example 100,200 (empty: wherever you click)")
        self.fixed_at.setToolTip(safetext.plain("Left, then top, in desktop pixels (a screen left of or above the main one is negative). With an exact size and a place, "
                                 "the area way takes that rectangle at once, with no picker."))
        self.fixed_at.setMaxLength(16)
        self.choosing = False  # "Choose on screen" hid this window: whoever runs it chooses the area and calls take_area
        choose = QPushButton("Choose on screen…")
        choose.clicked.connect(self._choose)
        ar = QWidget()
        al = QHBoxLayout(ar)
        al.setContentsMargins(0, 0, 0, 0)
        al.addWidget(self.fixed_at, 1)
        al.addWidget(choose)
        form.addRow("Put it at", ar)
        self.folder = QLineEdit(settings["save_folder"])
        self.folder.setPlaceholderText("Pictures")
        self.folder.setMaxLength(store.MAX_PATH_TEXT)  # longer is not kept at the next start
        pick = QPushButton("Choose…")
        pick.clicked.connect(self._pick)
        fr = QWidget()
        fl = QHBoxLayout(fr)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.folder, 1)
        fl.addWidget(pick)
        form.addRow("Save pictures in", fr)
        self.printed_box = QCheckBox("Capture what a program prints: print to “Microsoft Print to PDF”, save the PDF in the folder below, and Snapjot makes a capture of each page")
        self.printed_box.setChecked(bool(settings.get("watch_printed", False)))
        form.addRow(self.printed_box)
        self.printed = QLineEdit(settings.get("printed_folder", ""))
        self.printed.setPlaceholderText(printwatch.default_folder())
        self.printed.setMaxLength(store.MAX_PATH_TEXT)
        pick_printed = QPushButton("Choose…")
        pick_printed.clicked.connect(self._pick_printed)
        pr = QWidget()
        pl = QHBoxLayout(pr)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.printed, 1)
        pl.addWidget(pick_printed)
        form.addRow("Folder for printed PDFs", pr)
        where = QLabel(safetext.plain("Captures stay on this computer, in " + store.home() + ". Snapjot never connects to the internet."))
        where.setObjectName("note")  # (a glass panel under it: the corner glow can be behind the end of this line)
        form.addRow(where)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        for n in self.fields:
            self.recheck(n)

    def _presets(self):
        taken = [f.text() for f in self.fields.values()]
        dlg = presetdialogs.PresetsDialog(self.presets, taken, self)
        if dlg.exec() == QDialog.Accepted:
            self.presets = dlg.result_presets()
            self._sync_ok()

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Save pictures in", self.folder.text() or os.path.expanduser("~"))
        if d:
            self.folder.setText(d)

    def _pick_printed(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for printed PDFs", self.printed.text() or printwatch.default_folder())
        if d:
            self.printed.setText(d)

    def _choose(self):
        """"Choose on screen": this window steps aside (everything typed stays in it) while the person drags the area."""
        self.choosing = True
        self.hide()

    def take_area(self, rect):
        """The area that was chosen on the screen (desktop pixels), as the exact size and the place; None (canceled) changes nothing."""
        if rect is not None and rect.width() > 0 and rect.height() > 0:
            self.fixed.setText(f"{rect.width()}x{rect.height()}")
            self.fixed_at.setText(f"{rect.x()},{rect.y()}")

    def _unchanged(self, name: str) -> bool:
        return hotkeys.same(self.fields[name].text(), self.seed[name])

    def _check(self, name: str):
        """(ok, message) for one field: a combination left as it is now is fine whatever else is running."""
        if self._unchanged(name):
            return True, ""
        text = self.fields[name].text()
        # a combination Snapjot holds for any of its actions is not "another program" (moving or swapping them is fine; two fields
        # with the same text are refused by _sync_ok)
        held = next((s for s in self.hk.specs.values() if s and hotkeys.same(text, s)), None)
        return hotkeys.check(text, own=held)

    def send_look(self):
        """The look in the list is the one in use now (called when the choosing has paused, and when the window closes)."""
        self._look_timer.stop()
        n = self.look.currentData()
        if n != self._look_sent:
            self._look_sent = n
            self.look_chosen.emit(n)

    def done(self, result):
        self.send_look()  # (a choice made in the last moments is not lost)
        super().done(result)

    def recheck_note(self, name: str):
        ok, msg = self._check(name)
        self.notes[name].setText(("" if ok and not msg else msg))
        self.notes[name].setObjectName("okay" if ok else "problem")  # (the colors come from the look)
        self.notes[name].style().unpolish(self.notes[name])
        self.notes[name].style().polish(self.notes[name])

    def recheck(self, name: str):
        self.recheck_note(name)
        self._sync_ok()

    def accept(self):
        """OK: a size or shape that cannot be used is said, not thrown away."""
        size, shape = self.fixed.text().strip(), self.aspect.text().strip()
        if size and store.parse_size(size) is None:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, "The exact size must look like 1280x720 (width x height, each from 1 to 20000).")
            return
        if shape and store.parse_aspect(shape) is None:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, "The shape must look like 16:9.")
            return
        where = self.printed.text().strip()
        if where and self.printed_box.isChecked() and (not os.path.isabs(where) or store.is_network(where) or store.has_link(where)):  # (only when watching is on: a folder left in the box is not in the way of saving the rest)
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, "The folder for printed PDFs must be a folder on this computer (Snapjot does not watch folders on other computers).")
            return
        place = self.fixed_at.text().strip()
        if place and store.parse_position(place) is None:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, "The place must look like 100,200 (from the left, then from the top, in desktop pixels; it can be negative).")
            return
        if place and not size:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, "A place needs an exact size too. Fill in both, or empty the place.")
            return
        super().accept()

    def _sync_ok(self):
        names = list(self.fields)
        dup_names = {n for n in names if sum(hotkeys.same(self.fields[n].text(), self.fields[m].text()) for m in names) > 1}
        for n in names:  # a built-in key typed after a preset took it: said now, not at the next start
            if any(p["hotkey"] and hotkeys.same(self.fields[n].text(), p["hotkey"]) for p in self.presets):
                dup_names.add(n)
        ok = all(self._check(n)[0] for n in names) and not dup_names
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(ok)
        for n in names:  # (a note left from a clash that has since been fixed)
            if n not in dup_names and self.notes[n].text() == DUPLICATE_NOTE:
                self.recheck_note(n)
        for n in dup_names:
            self.notes[n].setText(DUPLICATE_NOTE)
            self.notes[n].setObjectName("problem")
            self.notes[n].style().unpolish(self.notes[n])
            self.notes[n].style().polish(self.notes[n])

    def result_settings(self) -> dict:
        s = dict(self.settings)
        # a combination left as it was keeps what was saved (a fallback in use today does not become the person's choice)
        s["hotkeys"] = {n: (self.settings["hotkeys"].get(n, f.text().strip()) if self._unchanged(n) else f.text().strip())
                        for n, f in self.fields.items()}
        s["delay_seconds"] = self.delay.value()
        s["margin_on_export"] = self.margin.isChecked()
        s["dark_margin"] = self.dark.isChecked()
        s["copy_after_capture"] = self.copy_after.isChecked()
        s["open_editor_after_capture"] = self.open_after.isChecked()
        s["save_folder"] = self.folder.text().strip()
        s["watch_printed"] = self.printed_box.isChecked()
        s["printed_folder"] = self.printed.text().strip()
        s["capture_cursor"] = self.cursor_box.isChecked()
        s["adjust_area"] = self.adjust_box.isChecked()
        s["steps_area"] = "screen" if self.steps_screen.isChecked() else "window"
        s["spellcheck"] = self.spell_box.isChecked()
        s["presets"] = self.presets
        size = self.fixed.text().strip()
        s["fixed_capture_size"] = size if store.parse_size(size) else ""
        place = self.fixed_at.text().strip()
        s["fixed_capture_position"] = place if store.parse_position(place) else ""
        shape = self.aspect.text().strip()
        s["capture_aspect"] = shape if store.parse_aspect(shape) else ""
        return s


class GuideDialog(QDialog):
    """Orders several captures into a step guide and writes it."""

    def __init__(self, ids: List[str], default_folder: str, parent=None, before_write=None):
        super().__init__(parent)
        self.before_write = before_write  # called with the ids before anything is read: "" or why the guide cannot be written
        self.setWindowTitle("Make a guide")
        self.resize(460, 480)
        self.default_folder = default_folder
        self.written = False
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("Guide title")))
        self.title = QLineEdit("My guide")
        lay.addWidget(self.title)
        lay.addWidget(QLabel(safetext.plain("Steps (drag to put them in order)")))
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        titles = {e["id"]: e["title"] for e in store.entries()}  # the titles come from the list: no picture is opened to read one
        for cid in ids:
            if cid not in titles:
                continue
            it = QListWidgetItem(titles[cid] or "(no title)")
            it.setData(Qt.UserRole, cid)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        self.msg = Note("")  # (a panel from the look: it holds what was done or why not)
        lay.addWidget(self.msg)
        b = QDialogButtonBox()
        self.go = b.addButton("Write the guide…", QDialogButtonBox.AcceptRole)
        b.addButton(QDialogButtonBox.Close)
        self.go.clicked.connect(self.write)
        b.rejected.connect(self.reject)
        lay.addWidget(b)

    def order(self) -> List[str]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]

    def write(self):
        problem = self.before_write(self.order()) if self.before_write else ""
        if problem:  # a guide that does not match what the person sees is not written
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, problem)
            return
        with store.holding(self.order()):
            docs = [d for d in (store.load(c) for c in self.order()) if d]
        if not docs:
            self.msg.say("There is nothing to put in a guide.", True)
            return
        folder = QFileDialog.getExistingDirectory(self, "Write the guide into this folder", self.default_folder)
        if not folder:
            return
        sub = os.path.join(folder, export.safe_name(self.title.text(), "guide"))  # a guide already there is kept: this one gets its own folder
        try:
            with store.holding(self.order()):
                r = export.export_guide(docs, sub, self.title.text().strip() or "Guide")
            skipped = len(self.order()) - len(docs)
            self.written = True
            self.msg.setText("Wrote " + r["html"] + (f"  ({skipped} step(s) could not be read and were left out.)" if skipped else ""))
        except (OSError, ValueError) as e:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, str(e))


class TagsDialog(QDialog):
    """Adding tags to the chosen captures, and taking tags off them."""

    def __init__(self, on_these: List[str], known: List[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tags")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("Add tags (separated by commas):")))
        self.add = QLineEdit()
        self.add.setPlaceholderText(", ".join(known[:4]) or "for example: bug, invoice")
        lay.addWidget(self.add)
        self.boxes = {}
        if on_these:
            lay.addWidget(QLabel(safetext.plain("On these captures (untick to remove):")))
            for t in on_these:
                b = QCheckBox(t)
                b.setChecked(True)
                lay.addWidget(b)
                self.boxes[t] = b
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def result_tags(self):
        """(tags to add, tags to take off)"""
        from document import clean_tags

        return clean_tags(self.add.text()), [t for t, b in self.boxes.items() if not b.isChecked()]


class Library(QMainWindow):
    def __init__(self, ctl: "Controller"):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle("Snapjot: captures")
        self.setAcceptDrops(True)
        QShortcut(QKeySequence.Paste, self, activated=self.paste_picture, context=Qt.WindowShortcut)
        self.resize(900, 640)
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()  # two rows: the ways to bring a picture in (and Settings), then what is done with the ones chosen
        for text, slot in (("Capture…", lambda *_: self.ctl.show_capture_window()), ("Open picture…", self.open_pictures), ("New blank…", self.new_blank),
                           ("Paste picture", self.paste_picture), ("Recordings…", lambda *_: self.ctl.show_recordings())):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        bar.addStretch(1)
        b = QPushButton("Settings…")
        b.clicked.connect(ctl.settings_dialog)
        bar.addWidget(b)
        lay.addLayout(bar)
        bar2 = QHBoxLayout()
        for text, slot in (("Tags…", self.tags), ("Make a guide from selected", self.guide), ("Put selected together…", self.combine),
                           ("Make a video from selected…", self.make_video),
                           ("Export selected as files…", self.export_files), ("Delete selected", self.delete)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar2.addWidget(b)
        bar2.addStretch(1)
        lay.addLayout(bar2)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search titles, tags, programs and the words in notes")
        self.search.setClearButtonEnabled(True)
        self._search_timer = QTimer(self)  # (the previews are redrawn once the typing pauses, not at every key)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        lay.addWidget(self.search)
        body = QHBoxLayout()
        self.facets = QListWidget()
        self.facets.setFixedWidth(190)
        self.facets.currentItemChanged.connect(lambda cur, _old: self._facet_chosen(cur))
        body.addWidget(self.facets)
        self.facet = library_model.ALL
        self._filling = False
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setIconSize(QPixmap(store.THUMB, store.THUMB).size())
        self.list.setResizeMode(QListView.Adjust)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setSpacing(8)
        self.list.setMovement(QListView.Static)
        self.list.itemDoubleClicked.connect(lambda it: ctl.open_capture(it.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda it: ctl.open_capture(it.data(Qt.UserRole)))  # Enter, for the keyboard
        QShortcut(QKeySequence(Qt.Key_Delete), self.list, activated=self.delete, context=Qt.WidgetShortcut)  # which asks first
        self.list.setObjectName("thumbs")  # (its ground is made for the glow drawn behind it: skin.py)
        pictures = GlowFrame(round_by=skin.theme()["radius"])  # (the one place of this window the glow is drawn: no words but the names of the thumbnails)
        pl = QVBoxLayout(pictures)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.list)
        body.addWidget(pictures, 1)
        lay.addLayout(body, 1)
        self.empty = QLabel(safetext.plain("No captures yet. Press " + ctl.held("region") + " to capture an area."))
        self.empty.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.empty)
        self.setCentralWidget(w)
        self._menus()
        self.refresh()

    def open_pictures(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Open pictures", self.ctl.default_folder(), store.PICTURE_FILTER)
        if paths:
            self.import_dropped(paths)

    def import_dropped(self, paths):
        """Pictures and project files from a dialog or a drop: each one opened the way it should be."""
        projects = [p for p in paths if archive.is_project_file(p)]
        if len(projects) > self.ctl.MANY_FILES and safetext.plain_message(self, QMessageBox.Question, APP_NAME, f"Open {len(projects)} project files? Each one opens in its own window.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            projects = []
            paths = [p for p in paths if not archive.is_project_file(p)]
        for p in projects:
            self.ctl.open_project(p)
        rest = [p for p in paths if p not in projects]
        if rest:
            self.ctl.import_files(rest)

    def _menus(self):
        m = self.menuBar().addMenu("&Library")
        for text, slot in (("Open project file…", self.open_project), ("Back up the library…", self.back_up), ("Restore from a backup…", self.restore),
                           ("Library folder…", self.library_folder)):
            a = m.addAction(text)
            a.triggered.connect(lambda _=False, s=slot: s())

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project file", self.ctl.default_folder(), self.ctl.PROJECT_FILTER)
        if path:
            self.ctl.open_project(path)

    def back_up(self):
        import time

        name = "Snapjot backup " + time.strftime("%Y-%m-%d") + ".zip"
        path, _ = QFileDialog.getSaveFileName(self, "Back up the library", os.path.join(self.ctl.default_folder(), name), "Backup (*.zip)")
        if path:
            if not path.lower().endswith(".zip"):
                path += ".zip"
            err = self.ctl.make_backup(path)
            (QMessageBox.warning if err else QMessageBox.information)(self, APP_NAME, err or "The library was backed up to " + path + ".")

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "Restore from a backup", self.ctl.default_folder(), "Backup (*.zip)")
        if path:
            (a, b, c), err = self.ctl.restore_backup(path, self)
            if err:
                safetext.plain_message(self, QMessageBox.Warning, APP_NAME, err)
            else:
                safetext.plain_message(self, QMessageBox.Information, APP_NAME, f"Restored {a} captures. {b} were already in the library and were left as they are."
                                        + (f" {c} could not be read and were skipped." if c else ""))

    def library_folder(self):
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setText("The captures are kept in:" + chr(10) + store.captures_dir())
        choose = box.addButton("Choose another folder…", QMessageBox.AcceptRole)
        default = box.addButton("Use the default folder", QMessageBox.ActionRole) if not store.library_is_default() else None
        box.addButton(QMessageBox.Close)
        box.exec()
        clicked = box.clickedButton()
        if clicked is choose:
            folder = QFileDialog.getExistingDirectory(self, "Keep the library in this folder", os.path.expanduser("~"))
            if not folder:
                return
            err = self.ctl.move_library(folder)
        elif default is not None and clicked is default:
            err = self.ctl.move_library(None)
        else:
            return
        if err:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, err)
        elif self.ctl.move_left:
            safetext.plain_message(self, QMessageBox.Warning, APP_NAME, "The library is now in " + store.captures_dir() + ", but these old folders could not be removed "
                                "(something is holding them open). They no longer count as captures; delete them yourself:" + chr(10) * 2
                                + chr(10).join(self.ctl.move_left))
        else:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, "The library is now in " + store.captures_dir() + ". The captures were copied and checked, "
                                    "and the old ones were removed.")

    def new_blank(self):
        dlg = imagedialogs.BlankDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.ctl.new_blank(*dlg.values())

    def paste_picture(self):
        self.ctl.from_clipboard()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        if paths:
            self.import_dropped(paths)
        elif md.hasImage():
            self.ctl.import_image(QImage(md.imageData()))
        e.acceptProposedAction()

    def _facet_chosen(self, item):
        if self._filling or item is None:
            return
        self.facet = item.data(Qt.UserRole)
        self.refresh()

    def refresh(self):
        import time

        entries = store.entries()
        self._filling = True  # (rebuilding the tree must not count as the person choosing a branch)
        self.facets.clear()
        keep = None
        for label, facet, n in library_model.build_facets(entries):
            it = QListWidgetItem(f"{label}  ({n})")
            it.setData(Qt.UserRole, facet)
            self.facets.addItem(it)
            if facet == self.facet:
                keep = it
        if keep is None:  # that branch has nothing in it any more
            self.facet = library_model.ALL
            keep = self.facets.item(0)
        self.facets.setCurrentItem(keep)
        self._filling = False
        chosen = set(self.selected_ids())
        self.list.clear()
        self.empty.setText("No captures yet. Press " + self.ctl.held("region") + " to capture an area.")
        for e in library_model.visible(entries, self.facet, self.search.text()):
            pm = QPixmap(e["thumb"]) if e["thumb"] else QPixmap()
            line = (e["title"] or "Capture") + "\n" + time.strftime("%d %b %Y %H:%M", time.localtime(e["created"] or 0))
            if e["tags"]:
                line += "\n" + ", ".join(e["tags"])
            if e.get("join"):  # a scrolling capture whose join was cut short or did not line up: the card says so, the tip says how
                line += "\nJoin not fully checked"
            it = QListWidgetItem(QIcon(pm), line)
            it.setData(Qt.UserRole, e["id"])
            it.setToolTip(safetext.plain((("Program: " + plain(e["app"])) if e["app"] else "Program: unknown") + ("\nTags: " + plain(", ".join(e["tags"])) if e["tags"] else "")
                          + ("\nJoin not fully checked: " + plain(e["join"]) if e.get("join") else "")))
            it.setSizeHint(it.sizeHint())
            self.list.addItem(it)
            if e["id"] in chosen:
                it.setSelected(True)
        self.empty.setText(self.empty.text() if not entries else "Nothing matches.")
        self.empty.setVisible(self.list.count() == 0)

    def show_tagged(self, tag: str, select: str = ""):
        """Only the captures with this tag are listed, and `select` (the newest, say) is the one chosen and in view."""
        self.search.clear()
        self.facet = ("tag", tag)
        self.refresh()
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == select:
                self.list.clearSelection()
                it.setSelected(True)
                self.list.setCurrentItem(it)
                self.list.scrollToItem(it)
                break

    def tags(self):
        ids = self.selected_ids()
        if not ids:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, "Select the captures to tag first.")
            return
        by_id = {e["id"]: e for e in store.entries()}
        on = []
        for i in ids:
            for t in by_id.get(i, {}).get("tags", []):
                if t not in on:
                    on.append(t)
        known = sorted({t for e in by_id.values() for t in e["tags"]})
        dlg = TagsDialog(on, known, self)
        if dlg.exec() == QDialog.Accepted:
            add, remove = dlg.result_tags()
            failed = self.ctl.change_tags(ids, add, remove)
            self.refresh()
            if failed:
                safetext.plain_message(self, QMessageBox.Warning, APP_NAME, f"{failed} capture(s) could not be tagged.")

    def selected_ids(self) -> List[str]:
        return [i.data(Qt.UserRole) for i in self.list.selectedItems()]

    def export_files(self):
        ids = self.selected_ids()
        if not ids:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, "Select the captures to export first.")
            return
        dlg = imagedialogs.BatchDialog(len(ids), self)
        if dlg.exec() != QDialog.Accepted:
            return
        folder = QFileDialog.getExistingDirectory(self, "Write the files in this folder", self.ctl.default_folder())
        if not folder:
            return
        written, failed = self.ctl.export_files(ids, folder, **dlg.values())
        if written and not failed:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, f"{len(written)} file(s) written to {folder}.")

    def combine(self):
        ids = self.selected_ids()
        if len(ids) < 2:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, "Select two or more captures to put together first.")
            return
        titles = {e["id"]: e["title"] for e in store.entries()}
        dlg = imagedialogs.CombineDialog([(i, titles.get(i, "")) for i in ids], self)
        if dlg.exec() == QDialog.Accepted:
            self.ctl.combine(**dlg.values())

    def make_video(self):
        ids = self.selected_ids()
        if not ids:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, "Select the captures to put in the video first.")
            return
        titles = {e["id"]: e["title"] for e in store.entries()}
        dlg = imagedialogs.VideoDialog([(i, titles.get(i, "")) for i in ids], self)
        if dlg.exec() == QDialog.Accepted:
            self.ctl.make_video(parent=self, **dlg.values())

    def guide(self):
        ids = self.selected_ids() or self.ctl.pending_guide
        if not ids:
            safetext.plain_message(self, QMessageBox.Information, APP_NAME, "Select the captures to put in the guide first.")
            return
        dlg = GuideDialog(ids, self.ctl.default_folder(), self, before_write=self.ctl.save_open_editors)
        dlg.exec()
        if dlg.written:  # these steps are done with: they are not offered again
            self.ctl.pending_guide[:] = [i for i in self.ctl.pending_guide if i not in dlg.order()]

    def delete(self):
        ids = self.selected_ids()
        if not ids:
            return
        if safetext.plain_message(self, QMessageBox.Question, APP_NAME, f"Delete {len(ids)} capture(s) from this computer? This cannot be undone.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            failed = []
            for i in ids:
                try:
                    store.delete(i)  # first: a delete that fails must not cost the open window its edits
                except OSError as e:
                    failed.append(str(e))
                    ed = self.ctl.editor_for(i)
                    if ed is not None:  # it may have failed part way: what the window holds is written again, so the capture still loads
                        ed.save_library()
                    continue
                self.ctl.forget_capture(i)
            self.refresh()
            if failed:
                safetext.plain_message(self, QMessageBox.Warning, APP_NAME, f"{len(failed)} capture(s) could not be deleted (a program may still have one of their files open: close it, "
                                                    f"then try again). They are still in the list.\n\n" + failed[0])


class _Waiting(QObject):
    finished_with = Signal(object, object)  # (result, error) from the worker thread, delivered on the screen's thread


class _WorkJob(QRunnable):
    def __init__(self, fn, reply: "_Waiting"):
        super().__init__()
        self.fn, self.reply = fn, reply

    def run(self):
        try:
            self.reply.finished_with.emit(self.fn(), None)
        except BaseException as e:  # whatever it was goes back to the window: a worker thread never ends with an uncaught error
            self.reply.finished_with.emit(None, e)


def work_with_waiting_box(parent, text: str, fn):
    """Runs fn() on a worker thread while a small box says `text` and the windows keep redrawing (nothing else can be clicked: the box is
    modal). Returns (result, error), one of them None. For long jobs that only touch files, never the windows."""
    box = QDialog(parent)
    box.setWindowTitle(APP_NAME)
    box.setWindowFlag(Qt.WindowCloseButtonHint, False)
    lay = QVBoxLayout(box)
    lay.addWidget(QLabel(safetext.plain(text)))
    out = {}
    reply = _Waiting()

    def got(result, err):
        out["r"], out["e"] = result, err
        box.accept()

    reply.finished_with.connect(got, Qt.QueuedConnection)
    job = _WorkJob(fn, reply)
    QThreadPool.globalInstance().start(job)
    box.exec()
    return out.get("r"), out.get("e")


class _Joined(QObject):
    """Carries a finished join from the worker thread back to the screen's thread (a queued call into this object, which lives there)."""

    done = Signal(object, str, str)  # the kept document, a note for the person, why it could not be kept in the library ("" when it was)

    def __init__(self, handler: Callable):
        super().__init__()
        self._handler = handler
        self.done.connect(self._relay, Qt.QueuedConnection)

    def _relay(self, doc, note, err):
        self._handler(doc, note, err)


class _JoinJob(QRunnable):
    """Joins the pictures of a scrolling capture and keeps the result, off the screen's thread (it takes seconds on a big window)."""

    def __init__(self, run: "ScrollRun", signals: _Joined, app: str = "", effects=()):
        super().__init__()
        self.app = app
        self.effects = effects
        self.scroll = run
        self.signals = signals

    def run(self):
        r = self.scroll
        note = ""
        join_note = ""  # the part of the note about the join itself: it is kept with the capture (the rest is about how the run ended)
        try:
            try:
                img = r.result()
                note = r.join_note()  # (cut short, or a seam that did not check out: said, never silent)
            except Exception as e:  # StitchError, or a fault while joining: what was captured is not lost
                img = r.frames[0]
                note = f"The pictures could not be joined ({e}). Only the first one is kept."
            join_note = note
            extra = []
            if r.reason == "end" and r.taken == 1:  # nothing moved: the person is told (a window that cannot scroll, or one that fits)
                extra.append("Only one picture was taken: the window did not change when it was scrolled (it may not scroll, or it is all in view).")
            if r.ended_on_blank():  # (the end of the page, or a blank stretch longer than the window: only the person can tell)
                extra.append("The last picture is blank. If the window has more below, scroll to it and capture again.")
            if r.reason == "limit":
                extra.append(r.limit_note())
            extra.extend(r.extra_notes())
            if r.reason == "error":  # the window closed or moved part way: what was taken is kept, and the person is told it is cut short
                extra.append(f"The capture stopped early ({r.error}); the picture ends where it stopped.")
            note = " ".join(([note] if note else []) + extra)
            doc, err = _new_document(img, self.app, "", self.effects, join_note)
        except BaseException as e:  # nothing above may leave without telling the controller: it would stay busy for ever
            doc, err = None, str(e)
        finally:
            r.frames.clear()
        self.signals.done.emit(doc, note, err)


def _new_document(img: QImage, app: str = "", title: str = "", effects=(), join_warning: str = "", tags=(), cursor: Optional[Item] = None):
    """A document for a new capture, kept in the library: (document, "" or why it could not be kept). `effects` are applied to the
    picture first, before anything is written (a preset's: the library never holds the picture without them). `join_warning` is what a
    scrolling capture was told about its join (cut short, or a seam that did not line up): it is kept with the capture. `tags` are put on it before it is kept."""
    import time

    doc = Document(img)
    if cursor is not None:  # the mouse pointer, as a mark of its own (before the effects: one that adds room moves it with the picture)
        doc.items.append(cursor)
    for name, params in effects:
        doc.effect(name, **params)
    doc.created = time.time()
    doc.source_app = app[:120]
    doc.join_warning = _cut_sentences(join_warning, 600)
    doc.title = title[:60]  # (before the first save: the library has it from the start)
    doc.tags = clean_tags(tags)
    try:
        store.save(doc)
    except Exception as e:  # any fault: the picture is still in memory, and the capture must finish (not stay busy for ever)
        return doc, str(e)
    return doc, ""


def start_controller(**kw) -> "Controller":
    """The controller, however damaged the saved settings are: if it cannot start with them, they are moved aside (kept, as
    settings.broken.json) and it starts with the defaults, so one bad file never stops Snapjot from opening at every launch."""
    try:
        return Controller(**kw)
    except Exception as first:
        path = os.path.join(store.home(), "settings.json")
        aside = os.path.join(store.home(), "settings.broken.json")
        if not os.path.exists(path):
            raise
        os.replace(path, aside)
        try:
            c = Controller(**kw)
        except Exception:  # the file was not the cause: it is put back untouched, and the real error is the one raised
            try:
                os.replace(aside, path)
            except OSError:
                pass
            raise first
        c.notices.append("Your saved settings could not be used, so Snapjot started with the defaults. The old file was kept as settings.broken.json.")
        return c


def _bring_up(w):
    """A window shown again: one that was minimized comes back as it was (a maximized one maximized: showNormal would clear that too)."""
    if w.isMinimized():
        w.showMaximized() if w.isMaximized() else w.showNormal()
    else:
        w.show()


class _Canceled(Exception):
    """The person pressed Cancel on a progress box."""


MENU_MIN_WAIT = 3  # seconds a menu capture started from Snapjot's own windows or the tray waits at least (the click closes the menu, and it is opened again)


def _cut_sentences(text: str, limit: int) -> str:
    """`text` at most `limit` long, cut after a whole sentence when it is longer (not in the middle of a word)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("."))
    return cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "…"


class Controller:
    """Owns the settings, the hotkeys and the open windows, and runs a capture from the key press to the editor."""

    def __init__(self, grab: Callable = capture.grab_desktop, windows: Callable = capture.list_windows, use_tray: bool = True,
                 register_keys: bool = True, grab_rect: Callable = capture.grab_rect, scroller: Callable = capture.scroll_window_at,
                 protect: Callable = capture.hide_from_capture, scroll_pause_ms: int = 450,
                 scroller_fallback: Callable = capture.scroll_window_with_input, cursor: Callable = capture.cursor_image,
                 app_name: Callable = capture.app_name, uia_ask: Callable = None, hook_factory: Callable = None, inside_ask: Callable = None,
                 menus: Callable = capture.list_menus,
                 unprotect: Callable = capture.show_in_capture, audio_factory: Callable = None, open_path: Callable = None, ask_save: Callable = None,
                 camera_factory: Callable = None, cameras: Callable = None, buttons: Callable = None, pointer: Callable = capture.pointer_position,
                 cursor_shot: Callable = None,
                 clock: Callable = time.time, disk_free: Callable = store.free_bytes,
                 window_rect: Callable = capture.window_frame_rect):
        store.protect_home()  # the data folder is private to this account before anything is read or written in it
        self.settings = store.load_settings()
        spellunderline.set_spellcheck(bool(self.settings.get("spellcheck", True)))
        self._unprotect = unprotect
        self._audio_factory = audio_factory  # (None: the real sound inputs, opened only for a recording that asked for them)
        self._camera_factory = camera_factory  # (None: the real camera, opened only for a recording that asked for it)
        self._cameras = cameras or webcam.devices  # (the cameras as (name, identity) pairs; nothing is opened by asking)
        self._buttons, self._pointer = buttons, pointer
        self._clock, self._disk_free = clock, disk_free  # (the time, as an epoch time; the free bytes on a drive: tests give their own)
        self.timed = None  # the one capture that is waiting for its time, or the time-lapse that is running (see timedcapture.py)
        self.last_timed_note = ""  # what a timed capture last said (the tray shows it; a box does when there is no tray)
        self._tray_tip = APP_NAME
        self._window_rect = window_rect  # (where a window is now: None when it is gone, an empty rectangle when it is minimized; tests give their own)
        self._open_path = open_path or os.startfile
        self._ask_save = ask_save or (lambda parent, name: QFileDialog.getSaveFileName(parent, "Save the GIF", os.path.join(self.default_folder(), name), "GIF (*.gif)")[0])
        self._grab = grab
        self._windows = windows
        self._menus = menus  # (the open menus as capture.Window rectangles; tests give their own list)
        self._grab_rect = grab_rect
        self._scroller = scroller
        self._scroller_fallback = scroller_fallback
        self._protect = protect
        self._cursor = cursor
        # what reads the pointer for a picture: the real reader also says where the pointer's point is inside its picture (a reader a test gives says only the picture and where it is)
        self._cursor_shot = cursor_shot or (capture.cursor_shot if cursor is capture.cursor_image else cursor)
        self._pending_cursor: Optional[dict] = None  # the pointer read for the capture being taken (see _read_cursor)
        if not store.in_test_mode():
            import pdfrender
            from editor import sweep_temp

            sweep_temp()  # pictures handed to other programs and left behind by a crash
            import scanner
            sweep_temp(prefix=scanner.PREFIX, max_age_days=1)  # the private folders of a scan that a crash left behind
            sweep_temp(prefix=pdfrender.PREFIX, max_age_days=10 / 1440)  # pages of a printed PDF that the helper left when the program ended while it drew (not the ones of a drawing that may be going on)
            for old_prefix, days in (("sidenote-open-", 1.0), ("sidenote-scan-", 1.0), ("sidenote-pdf-", 10 / 1440)):  # the same, left by the program before it was renamed
                sweep_temp(prefix=old_prefix, max_age_days=days)
            try:
                store.sweep_unlisted_clips()  # the video and preview of a recording a power cut or a kill left unfinished
            except Exception:
                pass
        self._strip_thumbs: dict = {}
        self._app_name = app_name
        self._source = ""  # the program in front when the current capture was started
        self.scroll_pause_ms = scroll_pause_ms
        self.last_scroll: dict = {}
        self.last_capture: dict = {}  # how the last screen, area or window capture was made, for "repeat the last capture"
        self.scroll_bar = None
        self.step_session = None
        self.record_session = None
        self._was_maximized = {}  # (window id -> it was maximized when a step recording took it out of the way)
        self.delete_problem = ""  # what Windows said the last time a recording could not be deleted
        self.recordings_dialog = None
        self._quit_after_steps = False  # Quit was asked while steps or the screen were being recorded: stop and keep them, then quit
        self.guide_dialog = None
        self.print_watcher: Optional[printwatch.PrintWatcher] = None  # (watches the printed folder while "Capture what a program prints" is on)
        self._print_folder = ""
        self._print_render = None  # (None: Windows' own PDF reader; tests give their own)
        self._uia_ask = uia_ask
        self._inside_ask = inside_ask  # (what is inside a window at a point; tests give their own)
        self._hook_factory = hook_factory
        self.editors: List[Editor] = []
        self.pickers: List[Picker] = []
        self._joined = _Joined(self._scroll_joined)
        self.pending_guide: List[str] = []
        self.hk = hotkeys.Hotkeys(self._hotkey)
        self.problems: List[str] = []
        self.notices: List[str] = []
        self.library: Optional[Library] = None  # the grid page of the Editor window
        self.shell: Optional[EditorShell] = None  # the Snapjot Editor window: the grid, and the open captures one at a time
        self.capture_window = None
        self.tray: Optional[QSystemTrayIcon] = None
        self._busy = False
        self._preset: Optional[dict] = None
        self._join_preset: Optional[dict] = None
        self.last_sent = ""
        self.move_left: List[str] = []
        self._started = False
        if register_keys:
            self.apply_hotkeys()
        if use_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self._make_tray()
        self.apply_print_watch()  # (after the tray: a sentence about a folder that cannot be watched is shown from it)
        self._started = True

    # ---- hotkeys ----
    def all_actions(self):
        """The built-in actions, then one for each preset: (hotkey name, label)."""
        return list(ACTIONS) + [(presets.hotkey_name(i), "Preset: " + p["name"]) for i, p in enumerate(self.settings.get("presets", []))]

    def preset(self, name: str) -> Optional[dict]:
        """The preset a hotkey name stands for (preset1, preset2, ...), or None."""
        for i, p in enumerate(self.settings.get("presets", [])):
            if presets.hotkey_name(i) == name:
                return p
        return None

    def hotkey_text(self, name: str) -> str:
        p = self.preset(name)
        return p["hotkey"] if p is not None else self.settings["hotkeys"].get(name, "")

    def apply_hotkeys(self):
        """Holds the chosen combinations. A factory default that another program already uses is replaced by its fallback (and
        the person is told); a combination the person chose is never replaced, only reported."""
        self.problems = []
        self.notices = []
        self.hk.clear()  # all of Snapjot's own are let go first: moving or swapping combinations between actions is not a clash with itself
        defaults = store.DEFAULT_SETTINGS["hotkeys"]
        mine = [(p.get("hotkey", ""), p.get("name", "")) for p in self.settings.get("presets", []) if isinstance(p, dict) and p.get("hotkey")]
        for name, label in self.all_actions():  # (the keys the person chose themselves: an action's own that is not its default, and the presets')
            spec = self.hotkey_text(name)
            if spec and name in defaults and not hotkeys.same(spec, defaults[name]):
                mine.append((spec, label))
        for name, label in self.all_actions():
            spec = self.hotkey_text(name)
            if not spec:  # a preset without a hotkey is started from the tray menu
                continue
            preset = self.preset(name)
            if (name == "menu" or (preset is not None and preset.get("mode") == "menu")) and "alt" in [part.strip().lower() for part in spec.split("+")]:
                self.notices.append(f"{spec} for “{plain(label)}” has Alt in it, and Windows closes an open menu when Alt is pressed, so the menu is gone before it is captured. Use a combination without Alt (Settings), or the Wait.")
            if name in defaults and hotkeys.same(spec, defaults[name]):
                taken = next((n for k, n in mine if hotkeys.same(k, spec)), None)  # a default (new in this version, say) never takes a key the person already gave to another action or a preset
                fallback = store.FALLBACK_HOTKEYS.get(name)
                if taken is not None:
                    if fallback and not any(hotkeys.same(k, fallback) for k, _ in mine) and self.hk.set(name, fallback)[0]:
                        self.notices.append(f"{spec} for “{label}” is the key you gave “{taken}”, so Snapjot uses {fallback} for it instead. You can change it in Settings.")
                    else:
                        self.problems.append(f"{spec} for “{label}” is the key you gave “{taken}”: choose another key for one of them in Settings.")
                    continue
            ok, msg = self.hk.set(name, spec)
            if ok:
                continue
            fallback = store.FALLBACK_HOTKEYS.get(name)
            if (fallback and hotkeys.same(spec, store.DEFAULT_SETTINGS["hotkeys"][name]) and not hotkeys.same(spec, fallback)
                    and not any(hotkeys.same(k, fallback) for k, _ in mine) and self.hk.set(name, fallback)[0]):  # (never a key the person gave to something else)
                self.notices.append(f"{spec} for “{label}” is used by another program ({msg}) so Snapjot uses {fallback} instead. You can change it in Settings.")
            else:
                self.problems.append(f"{spec} for “{label}”: {msg}")

    def held(self, name: str) -> str:
        """The combination really held for an action (it differs from the setting after a fallback)."""
        return self.hk.specs.get(name) or self.hotkey_text(name)

    def _hotkey(self, name: str, from_key: bool = True):
        """An action named by a hotkey (from_key: the program in front is then the one being captured) or by the tray menu."""
        p = self.preset(name)
        if p is not None:
            self.start(p["mode"], p, from_key)
        else:
            self.start(name, None, from_key)

    # ---- tray ----
    def _make_tray(self):
        old = getattr(self, "tray", None)
        if old is not None:  # remaking it (after Settings) must not leave the old icon beside the new one
            old.hide()
            old.deleteLater()
        self.tray = QSystemTrayIcon(app_icon(), QGuiApplication.instance())
        self.tray.setToolTip(safetext.plain(self._tray_tip))
        m = QMenu()
        every = self.all_actions()
        saved = every[len(ACTIONS):]  # (the presets: the first twelve are listed here, the rest under "More presets", in pages of twelve)
        direct, pages = presets.menu_plan(len(saved))

        def add(menu, name, label):
            a = QAction(f"{label}\t{self.held(name)}", menu)
            a.triggered.connect(lambda _=False, n=name: self._hotkey(n, False))
            menu.addAction(a)

        for name, label in every[:len(ACTIONS)] + saved[:direct]:
            add(m, name, label)
        if pages:
            more = m.addMenu("More presets")
            for title, first, end in pages:
                page = more if len(pages) == 1 else more.addMenu(title)
                for name, label in saved[first:end]:
                    add(page, name, label)
        m.addSeparator()
        m.addAction("Capture window…").triggered.connect(lambda: self.show_capture_window())
        m.addAction("Snapjot Editor…").triggered.connect(self.show_library)
        m.addAction("Recordings…").triggered.connect(lambda: self.show_recordings())
        m.addAction("Settings…").triggered.connect(self.settings_dialog)
        m.addSeparator()
        m.addAction("Quit").triggered.connect(self.quit)
        self._menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.show_capture_window() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _office_told(self, said: str, failed: bool):
        """What Word, PowerPoint or Excel answered after the window it was sent from was closed: said in the tray (or in a box when there is no tray), never lost."""
        self.last_sent = said
        if self.tray is not None:
            self.tray.showMessage(APP_NAME, said, QSystemTrayIcon.Warning if failed else QSystemTrayIcon.Information, 8000)
        elif failed:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, said)

    def save_open_editors(self, ids=None, purpose: str = "guide") -> str:
        """Open windows keep what they hold (a redaction, a note still being typed) before the library is read for a guide (or `purpose`: "video", "files",
        "result"). Returns "" when every one did, otherwise a sentence saying which could not: what is made is then not written."""
        failed = []
        for e in list(self.editors):
            if ids is not None and e.canvas.doc.id not in ids:
                continue
            e.canvas.finish_text()
            if (e._dirty or store.lacks_redaction(e.canvas.doc)) and not e.save_library():
                failed.append(f"'{e.canvas.doc.title or e.canvas.doc.id}': {e.save_error}")
        if failed:
            return f"These open captures could not be kept in the library, so the {purpose} would not match what you see:\n\n" + "\n".join(failed)
        return ""

    def quit(self):
        """Quits only when every window is gone: each open capture is closed in turn (one that was told to stay does not stop the others from closing; the
        Editor window is raised for it), so one that could not keep its changes and was told to stay keeps Snapjot running, and
        so does one that is still asking (a second Quit while its question is open does not get past it). Steps that are being recorded are
        stopped and kept first (they are in the library afterwards), and then it quits."""
        running = self.step_session or self.record_session
        if running is not None:
            self._quit_after_steps = True
            running.stop()
            return
        for e in list(self.editors):
            if not e._closing:
                e.close()
        if self.editors:
            w = self.editors[0].window()
            w.raise_()
            w.activateWindow()
            return
        if self.timed is not None:  # a capture that is waiting, or a time-lapse: stopped (a time-lapse keeps its pictures) with no question, now that Snapjot really quits
            self.timed.cancel(quiet=True)
        self.hk.clear()
        if self.print_watcher is not None:
            self.print_watcher.stop()
        QGuiApplication.quit()

    # ---- windows ----
    def hide_own_windows(self):
        """The capture window and the Library are not photographed, and are not offered as a window to capture: a capture that begins takes them away
        (the tray, or the next hotkey, brings them back)."""
        gone = []
        for w in (self.capture_window, self._library_window()):
            if w is not None and w.isVisible() and not w.isMinimized():
                self._was_maximized[id(w)] = w.isMaximized()
                w.hide() if self.tray is not None else w.showMinimized()
                gone.append(w)
        return gone

    def _library_window(self):
        """The Editor window while it shows the grid of captures (a capture that is being edited is left where it is, as its own window always was)."""
        if self.shell is not None and self.shell.showing_library():
            return self.shell
        return self.library if self.shell is None else None

    def _own_window_ids(self) -> set:
        """The native windows the editors are in (the pictures a capture may choose from never include Snapjot's own windows)."""
        return {int(e.window().winId()) for e in self.editors}

    def bring_back(self, windows):
        """The windows `hide_own_windows` took away, as they were (a maximized Library comes back maximized)."""
        for w in windows:
            if self.tray is not None:
                w.show()
            elif self._was_maximized.pop(id(w), False):
                w.showMaximized()
            else:
                w.showNormal()

    def settings_changed(self):
        """Something other than the capture window changed the settings (the Settings window, a recording's options): the window shows them now."""
        if self.capture_window is not None and self.capture_window.isVisible():
            self.capture_window.load()

    def set_look(self, n: int):
        """The look changes now, in every window (and is kept): the application's colors and the capture window's."""
        n = skin.clean(n)
        self.change_setting("theme", n)
        apply_look(n)
        if self.capture_window is not None:
            self.capture_window.restyle()
        for e in self.editors:
            e.settings["theme"] = n
            e.set_tool_icons()  # (the tool buttons' pictures are drawn in the new look's text color)

    def change_setting(self, key: str, value):
        """One setting changed from a window (kept at once; if it cannot be written it applies until Snapjot is closed)."""
        self.settings[key] = value
        try:
            store.save_settings(self.settings)
        except OSError:
            pass

    def remember_launch(self, mode: str):
        """The way a capture was scheduled from a window's buttons is what the button of its kind does next time (a pick that is then canceled
        counts: it was chosen). Saved every time, so a save that failed once is tried again."""
        for _kind, _text, modes, key, _hint in LAUNCHERS:
            if mode in modes:
                self.change_setting(key, mode)

    def show_capture_window(self, tab: Optional[str] = None):
        """The capture window (the main way to start a capture), on its own tab when one is named."""
        from capturewindow import CaptureWindow

        if tab in ("all", "image", "video"):
            self.change_setting("capture_tab", tab)
        if self.capture_window is None:  # (made after the tab is chosen: a new window loads once, from the settings)
            self.capture_window = CaptureWindow(self)
        w = self.capture_window
        shown = w.isVisible() and not w.isMinimized()  # (a window that is being shown loads itself; one that is already up is told)
        _bring_up(w)
        if shown:
            w.load()
        w.raise_()
        w.activateWindow()

    def show_library(self):
        shell = self._editor_window()
        shell.show_library_page()
        self.library.refresh()
        _bring_up(shell)
        shell.raise_()
        shell.activateWindow()

    def _editor_window(self) -> EditorShell:
        """The Snapjot Editor window (made when it is first needed)."""
        if self.shell is None:
            if self.library is None:
                self.library = Library(self)
            self.shell = EditorShell(app_icon())
            self.shell.set_library(self.library)
            import handoff

            command, icon = handoff.relaunch_for("--editor")
            handoff.set_window_properties(int(self.shell.winId()), handoff.EDITOR_APP_ID, command, "Snapjot Editor", icon)  # (the taskbar groups this window under the Editor's own icon)
            self.shell.page_changed.connect(self._page_changed)
        return self.shell

    def _page_changed(self):
        if self.library is not None and self.shell is not None and self.shell.showing_library():
            self.library.refresh()
        self.refresh_strips()
        self._say_unkept_hidden()  # what is said belongs to the page in view

    def default_folder(self) -> str:
        return store.default_folder(self.settings)

    # ---- project files, backup, library folder ----
    PROJECT_FILTER = archive.PROJECT_FILTER

    def open_project(self, path: str) -> Optional[Editor]:
        """Opens a project file as a new capture in the library (it never replaces one)."""
        doc, why = archive.load_project(path)
        if doc is None:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, why)
            return None
        try:
            store.save(doc)
            err = ""
        except Exception as e:
            err = str(e)
        return self._present(doc, err, copy=False)

    def make_backup(self, path: str) -> str:
        """A backup of the whole library: "" when it was made, otherwise why not (a capture that could not be read is named: the
        backup is then not complete, and the person is told so). Open windows keep what they hold first."""
        err = self.save_open_editors(purpose="backup")
        if err:
            return err
        try:
            _n, skipped = archive.write_backup(path)
        except OSError as e:
            return "The backup could not be written: " + str(e)
        if skipped:
            return ("The backup was written, but " + str(len(skipped)) + " captures could not be read and are NOT in it: "
                    + ", ".join(skipped[:10]) + (" ..." if len(skipped) > 10 else "") + ".")
        return ""

    def restore_backup(self, path: str, wait_parent=None):
        """Puts a backup's captures back: ((restored, already there, damaged), "" or why not). Given a window to wait in, the work is done on
        a worker thread behind a small box (the windows keep redrawing); without one it is done here."""
        try:
            if wait_parent is None:
                got = archive.restore_backup(path)
            else:
                got, err = work_with_waiting_box(wait_parent, "Restoring the backup…" + chr(10) + "Please wait.", lambda: archive.restore_backup(path))
                if err is not None:
                    raise err
        except ValueError as e:
            return (0, 0, 0), str(e)
        except Exception as e:  # whatever a file provokes: a message, never an uncaught error
            return (0, 0, 0), "That backup could not be read: " + str(e)
        if self.library:
            self.library.refresh()
        return got, ""

    def move_library(self, parent: Optional[str]) -> str:
        """Moves the library to a new folder (None: back to the data folder): copy every capture, check the copy, then remove the old
        ones. The sealed library as it is now is the only source, and the old folder is never read again, so an old copy can never come
        back over a newer one. The new folder must hold no captures. "" when it worked, otherwise why not (the library then stays where
        it was, as it was). Whatever could not be removed from the old folder is listed in `move_left` (its doc.json is taken away first,
        so nothing that is left looks like a capture of the library)."""
        import shutil
        import tempfile

        from editor import TEMP_PREFIX

        self.move_left = []
        err = self.save_open_editors(purpose="move")
        if err:
            return err
        old = store.captures_dir()
        target = None
        if parent is not None:
            # the refusals come first, on the folder the library would be in: a restricted folder would hide the captures in it
            guess = store.library_target(parent) if parent and os.path.isabs(parent) else None
            if guess and os.path.normcase(os.path.abspath(guess)) != os.path.normcase(os.path.abspath(old)):
                if store.overlaps(guess, old):
                    return "The new library cannot be inside the current one, or hold it: choose a folder beside it. Nothing was moved."
                if store.captures_in(guess):
                    return ("That folder already holds captures (" + guess + "). Snapjot moves the library only into a folder with none, so an "
                            "old copy can never replace a newer one. Choose an empty folder, or remove those captures first.")
            target, why = store.check_library_folder(parent)
            if target is None:
                return why
        default = os.path.join(store.home(), "captures")
        new_dir = target or default
        if os.path.normcase(os.path.abspath(new_dir)) == os.path.normcase(os.path.abspath(old)):
            return ""
        if store.overlaps(new_dir, old):  # (the copies would go into the folder the move then deletes)
            return ("The new library cannot be inside the current one, or hold it: choose a folder beside it. Nothing was moved.")
        if store.captures_in(new_dir):
            return ("That folder already holds captures (" + new_dir + "). Snapjot moves the library only into a folder with none, so an "
                    "old copy can never replace a newer one. Choose an empty folder, or remove those captures first.")
        ids = store.captures_in(old)
        levels = store.written_levels()
        revert = None if os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(default)) else old
        tmp = tempfile.mkdtemp(prefix=TEMP_PREFIX)
        switched = False
        hold = store.holding(ids)
        hold.__enter__()
        try:
            zip_path = os.path.join(tmp, "move.zip")
            count, skipped = archive.write_backup(zip_path)
            if skipped or count != len(ids):
                raise OSError(f"{len(ids) - count} captures could not be read, so none were moved.")
            store.set_library_location(target)
            switched = True
            restored, _already, bad = archive.restore_backup(zip_path)
            if bad or restored != len(ids):
                raise OSError(f"{len(ids) - restored} captures could not be copied.")
            for cid in ids:  # the copy is checked before anything is removed
                if store.load(cid) is None:
                    raise OSError(f"the copy of {cid} could not be read back.")
        except Exception as e:
            if switched:
                for cid in ids:  # take away what was copied into the new place
                    shutil.rmtree(os.path.join(new_dir, cid), ignore_errors=True)
                store.set_library_location(revert)
            store.restore_written_levels(levels)
            return "The library was not moved: " + str(e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            hold.__exit__(None, None, None)
        store.restore_written_levels(levels)  # an open window still knows its redactions are kept (in the new place now)
        for cid in ids:
            folder = os.path.join(old, cid)
            shutil.rmtree(folder, ignore_errors=True)
            if os.path.exists(folder):
                try:
                    os.remove(os.path.join(folder, "doc.json"))  # whatever stays is no longer a capture of any library
                except OSError:
                    pass
                self.move_left.append(folder)
        if not self.move_left and os.path.normcase(os.path.abspath(old)) != os.path.normcase(os.path.abspath(default)):
            try:
                os.rmdir(old)
            except OSError:
                pass
        if self.library:
            self.library.refresh()
        return ""

    def settings_dialog(self):
        dlg = SettingsDialog(self.settings, self.hk, self.library)
        dlg.look_chosen.connect(self.set_look)
        accepted = dlg.exec() == QDialog.Accepted
        while dlg.choosing:  # "Choose on screen" stepped the window aside: the area is chosen, then the same window (with what was typed) is back
            dlg.choosing = False
            dlg.take_area(self.choose_area())
            accepted = dlg.exec() == QDialog.Accepted
        if accepted:
            new = dlg.result_settings()
            self.settings.clear()  # one dict for everyone: open editors and the Library see the change at once
            self.settings.update(new)
            spellunderline.set_spellcheck(bool(self.settings.get("spellcheck", True)))
            try:
                store.save_settings(self.settings)
            except OSError as e:
                safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The settings could not be saved (they apply until Snapjot is closed): " + str(e))
            self.apply_hotkeys()
            self.apply_print_watch()
            if self.library is not None:
                self.library.refresh()
            if self.notices:
                safetext.plain_message(None, QMessageBox.Information, APP_NAME, "\n\n".join(self.notices))
            if self.problems:
                safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "Some hotkeys could not be set:\n\n" + "\n".join(self.problems))
            if self.tray:
                self._make_tray()
            self.settings_changed()

    def choose_area(self) -> Optional[QRect]:
        """The picker, once, on a fresh picture of the desktop (Snapjot's own windows are out of it): the area the person drags, as a rectangle
        of the desktop in pixels, or None when it is canceled or a capture is running."""
        if self._busy:
            return None
        self._busy = True
        gone = self.hide_own_windows()
        got: List[QRect] = []
        loop = QEventLoop()
        try:
            QTimer.singleShot(250, loop.quit)  # (the window that was in the way is gone from the screen before the picture is taken)
            loop.exec()
            img, box = self._grab()
            model = PickerModel(img.size(), "region", [], None, None, allow_whole=False, adjust=bool(self.settings.get("adjust_area", True)))
            model.hint = "Drag the area to capture each time" + ("  ·  Then adjust it, and press Enter" if model.adjust else "") + "  ·  Esc: cancel"
            pk = Picker(img, model, capture.screens_logical(), box.topLeft())
            self.pickers.append(pk)
            pk.picked.connect(lambda r: got.append(QRect(r).translated(box.topLeft())))
            pk.picked.connect(loop.quit)
            pk.canceled.connect(loop.quit)
            pk.show_on_top()
            if pk.overlays:  # (a picture no screen shows cancels at once, before there is anything to wait for)
                loop.exec()
            self.pickers.remove(pk) if pk in self.pickers else None
            pk.deleteLater()
        except Exception as e:  # a failed grab must not leave the controller stuck
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The screen could not be captured: " + str(e))
        finally:
            self._busy = False
            self.bring_back(gone)
        return got[0] if got else None

    def change_tags(self, ids, add, remove) -> int:
        """Adds and removes tags on captures (an open window keeps its own copy: it is changed and kept, the rest are edited on
        disk, tags only). Returns how many could not be changed."""
        from document import clean_tags

        failed = 0
        known = None  # the library's list is read once, and only if a capture without a window is in the way
        for cid in ids:
            ed = self.editor_for(cid)
            if ed is not None:
                doc = ed.canvas.doc
                doc.tags = clean_tags([t for t in doc.tags if t not in remove] + list(add))
                ed.show_tags()
                ed._mark_dirty()
                if not ed.save_library():
                    failed += 1
                continue
            if known is None:
                known = store.entries_by_id()
            d = known.get(cid)
            if d is None:
                failed += 1
                continue
            new = clean_tags([t for t in d["tags"] if t not in remove] + list(add))
            if not store.update_meta(cid, tags=new):
                failed += 1
        return failed

    def editor_for(self, cid: str) -> Optional[Editor]:
        return next((e for e in self.editors if e.canvas.doc.id == cid), None)

    def forget_capture(self, cid: str):
        """The capture is being deleted: its window (if open) is closed without keeping anything, and it leaves the guide."""
        e = self.editor_for(cid)
        if e is not None:
            e.discard()
        if cid in self.pending_guide:
            self.pending_guide.remove(cid)

    def open_document(self, doc: Document) -> Editor:
        existing = self.editor_for(doc.id)
        if existing is not None:  # one page per capture: a second one would overwrite the first one's changes
            shell = self._editor_window()
            shell.show_editor(existing)
            _bring_up(shell)
            shell.raise_()
            shell.activateWindow()
            return existing
        e = Editor(doc, self.settings, on_saved=self._editor_saved, on_office_result=self._office_told)
        e.setWindowIcon(app_icon())
        e.add_to_guide.connect(self._to_guide)
        e.closed.connect(self._editor_closed)
        e.strip.chosen.connect(self.open_capture)
        e.strip.closed.connect(self.strip_close)
        e.strip.pin_toggled.connect(self.strip_pin)
        shell = self._editor_window()
        kept = shell.leave_current()  # the capture that is shown is kept first
        shown = shell.current_editor()
        self.editors.append(e)
        e.waiting = not kept
        e.keep_changed.connect(self._keep_changed)
        shell.add_editor(e, show=kept)  # (one that could not be kept stays SHOWN with its edits, and the new capture waits in the strip: nothing is switched away from)
        if not kept and shown is not None:
            shown.status.showMessage(f"This capture could not be kept ({shown.save_error}), so it stays here with its changes. A new capture was opened as well: "
                                     "it is in the strip below: click its picture to see it.", 60000)
        e.title.textEdited.connect(lambda _t: shell.retitle())
        self.refresh_strips()
        _bring_up(shell)
        shell.raise_()
        shell.activateWindow()
        return e

    def _keep_changed(self, ed):
        """A capture went from kept to not kept in the library (or back). Its tile in the strip is marked, and the shown page says which
        captures out of sight could not be kept (see _say_unkept_hidden)."""
        self.refresh_strips()
        self._say_unkept_hidden()

    def _clear_hidden_note(self):
        """Takes away the words _say_unkept_hidden put on a page (only those: a message another part put there stays)."""
        note = getattr(self, "_hidden_note", None)
        self._hidden_note = None
        if note is None:
            return
        page, text = note
        try:
            if page.status.currentMessage() == text:
                page.status.clearMessage()
        except RuntimeError:  # the page was deleted meanwhile
            pass

    def _say_unkept_hidden(self):
        """Says on the shown page which captures out of sight could not be kept: one sentence for all of them, kept up to date. Called
        whenever a save changes, a capture closes or the page changes, so the words are never about a capture that is gone or kept."""
        self._clear_hidden_note()
        shell = self.shell
        page = shell.current_editor() if shell is not None else None
        if page is None or page._closed:
            return
        waiting = [e for e in self.editors if e is not page and e.unkept and not e._closed]
        if not waiting:
            return
        names = ", ".join(f"“{e._name_for_boxes()}”" for e in waiting)
        if len(waiting) == 1:
            head = f"{names} could not be kept in the library ({waiting[0].unkept})."
        else:
            head = f"{len(waiting)} captures out of sight could not be kept in the library: {names}."
        if len(waiting) == 1:
            text = head + " It is marked in red in the strip below: it keeps its changes and is tried again."
        else:
            text = head + " They are marked in red in the strip below: they keep their changes and are tried again."
        page.status.showMessage(text, 0)
        self._hidden_note = (page, text)

    def _editor_saved(self, _doc):
        if self.library and self.library.isVisible():
            self.library.refresh()
        self.refresh_strips()

    def _editor_closed(self, ed):
        if ed in self.editors:
            self.editors.remove(ed)
        if not self.editors:  # the last window: the words that were chosen to be ignored are not kept (nothing was ever written)
            import spellcheck

            spellcheck.forget_ignored()
        self.refresh_strips()
        self._say_unkept_hidden()  # a capture that is gone is no longer named

    # ---- the strip of open captures along every editor ----
    RECENT_IN_STRIP = 10  # the newest captures that are neither open nor pinned, after those in the strip

    def strip_items(self) -> List[dict]:
        """The open captures (in the order they were opened) and the pinned ones that are not open."""
        pinned = [c for c in self.settings.get("pinned_captures", []) if os.path.exists(os.path.join(store.captures_dir(), c, "doc.json"))]
        out = []
        for e in self.editors:
            doc = e.canvas.doc
            key = doc.base.cacheKey()
            cached = self._strip_thumbs.get(doc.id)
            if cached is None or cached[0] != key:
                small = doc.base.scaled(192, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                cached = (key, QPixmap.fromImage(small))
                self._strip_thumbs[doc.id] = cached
            out.append({"id": doc.id, "title": doc.title, "name": e._name_for_boxes(), "short": e._short_name(), "pinned": doc.id in pinned,
                        "open": True, "thumb": cached[1], "failed": e.unkept, "waiting": e.waiting})
        for cid in pinned:
            if not any(i["id"] == cid for i in out):
                entry = store.entries_by_id().get(cid)
                if entry is not None:
                    out.append({"id": cid, "title": entry["title"], "pinned": True, "open": False, "name": _entry_name(entry), "short": _entry_short(entry),
                                "thumb": QPixmap(entry["thumb"]) if entry["thumb"] else QPixmap()})
        have = {i["id"] for i in out}
        recent = 0
        for entry in store.entries():  # (newest first) the strip also offers the captures taken last: one click opens them in this window
            if recent >= self.RECENT_IN_STRIP:
                break
            if entry["id"] not in have:
                out.append({"id": entry["id"], "title": entry["title"], "pinned": False, "open": False, "recent": True, "name": _entry_name(entry), "short": _entry_short(entry),
                            "thumb": QPixmap(entry["thumb"]) if entry["thumb"] else QPixmap()})
                recent += 1
        return out

    def refresh_strips(self):
        items = self.strip_items()
        for e in self.editors:
            e.strip.set_items(items, e.canvas.doc.id)

    def strip_pin(self, cid: str):
        had = self.settings.get("pinned_captures", [])
        pins = [c for c in had if c != cid]
        if cid not in had:
            pins.append(cid)
        self.settings["pinned_captures"] = pins[-store.MAX_PINNED:]
        try:
            store.save_settings(self.settings)
        except OSError:
            pass
        self.refresh_strips()

    def strip_close(self, cid: str):
        e = self.editor_for(cid)
        if e is not None:
            e.close()  # it asks about anything unsaved, as always; the strip is redrawn when the window is gone
        elif cid in self.settings.get("pinned_captures", []):
            self.strip_pin(cid)

    def open_capture(self, cid: str):
        existing = self.editor_for(cid)
        if existing is not None:
            return self.open_document(existing.canvas.doc)
        d = store.load(cid, track=True)
        if d is None:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "That capture could not be read.")
            return None
        return self.open_document(d)

    def _to_guide(self, doc: Document):
        ed = self.editor_for(doc.id)
        try:
            if ed is not None:
                ed.canvas.finish_text()
                if not ed.save_library():
                    raise OSError(ed.save_error)
            else:
                store.save(doc)
        except Exception as e:
            safetext.plain_message(ed, QMessageBox.Warning, APP_NAME, "This could not be kept, so it was not added to the guide: " + str(e))
            return
        if doc.id not in self.pending_guide:
            self.pending_guide.append(doc.id)
        if ed is not None:
            ed.status.showMessage(f"Added to the guide: {len(self.pending_guide)} step(s). Click Library, then Make a guide from selected, to write it. (The list is forgotten when Snapjot closes.)", 8000)

    # ---- the capture flow ----
    def start(self, mode: str, preset: Optional[dict] = None, from_key: bool = False) -> bool:
        """Takes the picture after the chosen wait, then lets the person choose what to keep. False when it could not begin now.
        A preset brings its own wait, its effects and where the picture goes."""
        if mode in RECORD_MODES and self.record_session is not None:  # the key that starts a recording also stops it
            self.record_session.stop()
            return True
        if self._busy or mode not in dict(ACTIONS):
            return False
        if QApplication.activeModalWidget() is not None:  # a dialog is open (Settings ...): a picture now would hide behind it
            return False
        if mode in timedcapture.TIMED_MODES:
            return self._begin_timed(mode, preset)
        if mode == "recordcam":  # no picture of the screen is needed: the options come at once (after this key press has been handled)
            self._busy = True
            self._preset = None
            QTimer.singleShot(0, self._record_camera_options)
            return True
        if mode == "steps":
            gone = self.hide_own_windows()  # (the capture window and the Library are not in the steps' pictures, as they are in every other capture:
            began = self.begin_steps()  # gone before the first click can come in)
            if not began:
                self.bring_back(gone)
            return began
        if mode == "scanner":
            return self.begin_scanner()
        if mode == "repeat" and not self.last_capture:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "Nothing has been captured yet this time, so there is nothing to repeat.")
            return False
        self._busy = True
        self._preset = preset  # (a start without one clears what an abandoned capture left)
        # who was in front when the key was pressed (a capture started from the tray or the Library has no such program: the front
        # window is then the taskbar or Snapjot itself, and tagging the capture with that would be wrong)
        self._source = self._app_name(0) if from_key and mode not in SCROLL_MODES else ""
        delay = 0 if mode in RECORD_MODES else int(preset["delay"] if preset else self.settings.get("delay_seconds", 0))  # (a recording has its own count-down)
        if (mode == "menu" or (mode == "repeat" and (self.last_capture or {}).get("mode") == "menu")) and not from_key:  # pressing a button of Snapjot's own (or the tray) closes the menu: it has to be opened again in the wait
            delay = max(delay, MENU_MIN_WAIT)
        self.hide_own_windows()
        QTimer.singleShot(max(150, delay * 1000), lambda: self._take(mode))
        return True

    # ---- what a program prints ----
    def apply_print_watch(self):
        """Starts or stops watching the printed folder to match the setting (the folder is made when the watching starts)."""
        want = bool(self.settings.get("watch_printed", False))
        if self.print_watcher is not None and not want:
            self.print_watcher.stop()
            self.print_watcher.deleteLater()
            self.print_watcher = None
        if not want:
            return
        folder = printwatch.folder_for(self.settings)
        if self.print_watcher is not None and self._print_folder == folder:
            if not self.print_watcher.watching:  # one that could not start (the folder was blocked) is tried again at each Settings OK
                self.print_watcher.start()
            return
        if self.print_watcher is not None:  # (another folder now)
            self.print_watcher.stop()
            self.print_watcher.deleteLater()
        w = self.print_watcher = printwatch.PrintWatcher(lambda: printwatch.folder_for(self.settings), self._print_render)
        self._print_folder = folder
        w.captured.connect(self._printed)
        w.said.connect(self._print_said)
        w.start()

    def _print_said(self, text: str):
        self.last_sent = text
        if self.tray is not None:
            self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.Warning, 6000)
        elif not self._started:
            self.notices.append(text)  # (no tray, and the program is still starting: the start-up box says it)

    def _printed(self, name: str, pages: list):
        """The pages of a PDF that was printed into the watched folder: one capture each, tagged "printed" (a single page opens like any capture;
        several are only kept, so a long printout does not open a window for every page)."""
        stem = os.path.splitext(name)[0][:40]
        kept, failed = [], ""
        for i, img in enumerate(pages, 1):
            if img.isNull() or img.width() * img.height() > store.MAX_PIXELS:
                failed = "A page was too big for Snapjot and was left out."
                continue
            doc, err = _new_document(img, printwatch.APP, f"{stem} page {i}" if len(pages) > 1 else stem, tags=(printwatch.TAG,))
            if err:
                failed = "A page could not be kept: " + err
                continue
            kept.append(doc)
        if len(kept) == 1 and len(pages) == 1 and not self._busy:  # (another capture, a recording or a question is in the middle: the page is only kept, not opened over it)
            self._present(kept[0], "", copy=False)
        elif self.library and self.library.isVisible():
            self.library.refresh()
        said = f"Kept {len(kept)} page(s) of {name} in your captures (tag “{printwatch.TAG}”)." + (" " + failed if failed else "")
        self.last_sent = said
        if self.tray is not None:
            self.tray.showMessage(APP_NAME, said, QSystemTrayIcon.Information, 5000)

    # ---- a scanner or camera ----
    def begin_scanner(self) -> bool:
        """Opens the scanner window (once this key press or click has returned). Nothing is asked of a device until the person presses Scan."""
        if self._busy:
            return False
        self._busy = True
        QTimer.singleShot(0, self._scanner_flow)
        return True

    def _scanner_flow(self):
        try:
            img = self.ask_scanner()
        except Exception as e:  # (whatever goes wrong, the controller must not stay busy for ever)
            img = None
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The scanner window could not be opened: " + str(e))
        finally:
            self._busy = False
        if img is not None:
            self.keep_scan(img)

    def ask_scanner(self) -> Optional[QImage]:
        """The scanner window (tests replace this): the picture, or None when the person closed it without one."""
        from scandialog import ScannerDialog

        dlg = ScannerDialog()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        accepted = dlg.exec() == QDialog.Accepted
        img = dlg.image if accepted else None
        dlg.deleteLater()
        return img

    def keep_scan(self, img: QImage) -> Optional[Editor]:
        """A picture from a scanner or camera becomes a capture like any other (the program is "Scanner", the tag "scanner")."""
        import scanner

        if img.isNull():
            return None
        if img.width() * img.height() > store.MAX_PIXELS:  # a picture the library could not read back would be lost
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "That picture is too big for Snapjot.")
            return None
        doc, err = _new_document(img, scanner.APP, "", tags=(scanner.TAG,))
        return self._present(doc, err)

    # ---- captures that wait: at a set time, and every few seconds (see timedcapture.py) ----
    TIMED_HIDE_MS = 150  # how long Snapjot's own windows are given to go before a timed picture (as the wait before any capture)

    def ask_target(self):
        return timedcapture.ask_target()  # (what to capture: "region", "screen", "window", or None; tests give their own answer)

    def ask_when(self, now: float):
        return timedcapture.ask_when(now)

    def ask_interval(self):
        return timedcapture.ask_interval()

    def after_hidden(self, fn: Callable):
        """`fn` runs once Snapjot's own windows have had time to go (at once when there is no time to give: tests)."""
        if self.TIMED_HIDE_MS <= 0:
            fn()
        else:
            QTimer.singleShot(self.TIMED_HIDE_MS, fn)

    def set_tray_tip(self, text: str = ""):
        self._tray_tip = text or APP_NAME
        if self.tray is not None:
            self.tray.setToolTip(safetext.plain(self._tray_tip))

    def say_timed(self, text: str, problem: bool = False):
        """What a timed capture says: in the tray when there is one (nothing to click), otherwise in a box."""
        self.last_timed_note = text
        if self.tray is not None:
            self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.Warning if problem else QSystemTrayIcon.Information, 8000)
        elif problem:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, text)
        else:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, text)

    def new_timed_document(self, img: QImage, app: str, title: str, effects, tags, cursor: Optional[Item] = None):
        """A picture of a time-lapse, kept in the library as a capture of its own: (document, "" or why it could not be kept)."""
        return _new_document(img, app, title, effects, "", tags, cursor)

    def pointer_mark(self, rect: QRect, size) -> Optional[Item]:
        """The mouse pointer as a mark for a picture of `rect` of the desktop taken just now (None when "show the pointer" is off, or it is not on the picture)."""
        if not self.settings.get("capture_cursor"):
            return None
        self._pending_cursor = self._read_cursor(rect)
        return self._cursor_mark(QPoint(0, 0), size)

    def show_timelapse(self, ids):
        """The Library, on the time-lapse pictures, with the newest one chosen."""
        self.show_library()
        if self.library is not None and ids:
            self.library.show_tagged(timedcapture.TAG, ids[-1])

    def _screen_at_pointer(self) -> QRect:
        screens = capture.screens_logical()
        pos = QCursor.pos()
        for r, ratio in screens:
            if r.contains(pos):
                return capture.physical_rect(r, ratio)
        return capture.physical_rect(*screens[0]) if screens else QRect(0, 0, 1, 1)

    def _begin_timed(self, mode: str, preset: Optional[dict]) -> bool:
        """Chooses what to capture, then asks when (or how often), then waits. False when it did not begin (one is waiting already, a drive is
        too full, or the first question was canceled)."""
        if self.timed is not None:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "A timed capture is already waiting.")
            return False
        if self._busy:
            return False
        if mode == "interval" and self._disk_free(store.captures_dir()) < timedcapture.MIN_FREE_TO_START:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "There is not enough free space on the drive the captures are kept on (at least 300 MB are needed). Free some space first.")
            return False
        self._busy = True  # (from the first question on: a hotkey pressed while a question is open does not begin another capture under it)
        try:
            what = self.ask_target()
        except BaseException:
            self._busy = False
            raise
        if what not in ("region", "screen", "window"):
            self._busy = False
            return False
        if what == "screen":  # (the screen the pointer is on now: kept as a rectangle on the desktop)
            self._timed_chosen(mode, preset, {"mode": "screen", "rect": self._screen_at_pointer(), "hwnd": 0}, [])
            return True
        gone = self.hide_own_windows()
        self.after_hidden(lambda: self._timed_pick(mode, preset, what, gone))
        return True

    def _timed_pick(self, mode: str, preset: Optional[dict], what: str, gone: list):
        try:
            img, box = self._grab()
            self._pick(what, img, box, lambda target: self._timed_chosen(mode, preset, target, gone))
        except Exception as e:  # a failed grab or picker must not leave the controller stuck
            self._busy = False
            self.bring_back(gone)
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The picker could not be opened: " + str(e))

    def _timed_chosen(self, mode: str, preset: Optional[dict], target: Optional[dict], gone: list):
        self._busy = True  # (kept through the questions that follow; let go just before the job begins, or when the person gives up)
        self.bring_back(gone)
        try:
            if target is None or self.timed is not None:  # (a pick that was canceled, or a job that began in the meantime)
                return
            if mode == "scheduled":
                when = self.ask_when(self._clock())
                now = self._clock()  # (read again: the question may have been open for minutes, and the time is checked against the time it is NOW)
                if when is None:
                    return
                why = timedcapture.check_when(now, when)
                if why:  # (it was fine when the question opened, and not any more)
                    self.say_timed(why, True)
                    return
                self._busy = False
                timedcapture.ScheduledJob(self, target, when, preset).start()
                return
            got = self.ask_interval()
            if not got:
                return
            job = timedcapture.IntervalJob(self, target, got["seconds"], got["count"], got["minutes"], got["video"], preset)
            self._busy = False
            job.start()
        finally:
            self._busy = False

    # ---- step capture ----
    def begin_steps(self) -> bool:
        """Starts listening to clicks: each one becomes a numbered capture with a sentence (see steps.py). Stops with the bar's button."""
        if self._busy:
            return False
        own = lambda: [w for w in QApplication.topLevelWidgets() if w.isVisible() and not w.isMinimized()]  # every open window of Snapjot's that can be clicked, dialogs and menus too
        session = stepsession.StepSession(self.settings, self._windows, self._grab_rect, self._app_name, self._protect, own,
                                          ask=self._uia_ask, hook_factory=self._hook_factory)
        try:
            started = session.start(QCursor.pos())
        except Exception as e:
            started = False
            why = str(e)
        else:
            why = ""
        if not started:  # (start() has let go of everything it began)
            session.deleteLater()
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "Windows would not let Snapjot listen for clicks, so steps cannot be recorded now." + (" " + why if why else ""))
            return False
        self._busy = True
        self.step_session = session
        session.finished.connect(self._steps_finished, Qt.QueuedConnection)
        return True

    def _steps_finished(self, ids: list, note: str):
        session, self.step_session = self.step_session, None
        self._busy = False
        if session is not None:
            session.deleteLater()
        if self._quit_after_steps:  # Snapjot was being quit: the steps are kept in the library, and now it quits
            self._quit_after_steps = False
            self.quit()
            return
        if not ids:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "No steps were recorded." + (" " + note if note else ""))
            return
        self.pending_guide[:] = [i for i in self.pending_guide if i not in ids] + list(ids)
        if self.library is not None and self.library.isVisible():
            self.library.refresh()
        dlg = GuideDialog(list(ids), self.default_folder(), None, before_write=self.save_open_editors)
        dlg.title.setText("Steps " + time.strftime("%Y-%m-%d"))
        dlg.msg.say(f"{len(ids)} step(s) are in the library (tag “{steps.TAG}”). Drag to reorder, then write the guide, or close this and edit them first." + (" " + note if note else ""), bool(note))
        dlg.finished.connect(lambda _r, d=dlg: self._guide_closed(d))
        self.guide_dialog = dlg
        dlg.show()

    def _guide_closed(self, dlg):
        if dlg.written:
            self.pending_guide[:] = [i for i in self.pending_guide if i not in dlg.order()]
        if getattr(self, "guide_dialog", None) is dlg:
            self.guide_dialog = None
        dlg.deleteLater()

    # ---- screen recording ----
    MAX_RECORD = (4096, 2304)  # the largest area the video encoder takes
    MIN_RECORD = (16, 16)

    def _record_area(self, region: QRect, still: QImage, what: str = "area"):
        """The part of the chosen area (`what`: or window) that is on ONE screen (the one under its middle), with the matching part of the still picture.
        Raises ValueError with a sentence when it cannot be recorded."""
        area, most = QRect(), 0
        for r, ratio in capture.screens_logical():  # the screen most of it is on (not the one under its middle: a window half off the desktop has its middle off every screen)
            part = region.intersected(capture.physical_rect(r, ratio))
            if part.width() * part.height() > most:
                area, most = part, part.width() * part.height()
        if not most:
            raise ValueError(f"That {what} is not on any screen.")
        if area.width() < self.MIN_RECORD[0] or area.height() < self.MIN_RECORD[1]:
            raise ValueError(f"That {what} is too small to record.")
        if area.width() > self.MAX_RECORD[0] or area.height() > self.MAX_RECORD[1]:
            raise ValueError(f"That {what} is too big to record (at most {self.MAX_RECORD[0]} x {self.MAX_RECORD[1]} pixels). Choose a smaller one.")
        part = still.copy(area.x() - region.x(), area.y() - region.y(), area.width(), area.height())
        return area, part

    def _record_window_area(self, win: QRect, still: QImage):
        """The part of a window that is on ONE screen, with an even width and height (the encoder needs them), and the matching part of the still picture.
        Raises ValueError with a sentence when the window cannot be recorded: too small, too big, on no screen, or on more than one."""
        if win.width() < self.MIN_RECORD[0] or win.height() < self.MIN_RECORD[1]:
            raise ValueError("That window is too small to record.")
        shown = [phys for phys in (capture.physical_rect(r, ratio) for r, ratio in capture.screens_logical())
                 if win.intersected(phys).width() >= self.MIN_RECORD[0] and win.intersected(phys).height() >= self.MIN_RECORD[1]]
        if not shown:
            raise ValueError("That window is not on any screen.")
        if len(shown) > 1:
            raise ValueError("That window is on more than one screen. Move it onto one screen first.")
        area, part = self._record_area(win, still, "window")
        even = QRect(area.x(), area.y(), area.width() - area.width() % 2, area.height() - area.height() % 2)
        return even, part.copy(0, 0, even.width(), even.height())

    def _record_window_options(self, still: QImage, hwnd: int, win: QRect):
        """The options of a recording of the chosen window, then the recording: it follows the window where it goes (same size) and ends, keeping what it
        has, when the window is closed or minimized. `win` is where the window was when it was chosen."""
        try:
            area, part = self._record_window_area(win, still)
        except ValueError as e:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, str(e))
            return
        chosen = self.ask_record_settings(area, part, heading="Record a window", window=True)
        if chosen is None:
            return
        now = self._window_rect(hwnd)  # (the recording begins where the window is NOW, which may not be where it was when it was chosen)
        if now is None or now.isNull():
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The window is not open any more." if now is None else "The window is minimized, so it cannot be recorded. Bring it back first.")
            return
        if now.size() != win.size():  # (the covers were drawn on the window as it was: they must not land on other parts of it)
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The window changed size while the options were open. Choose it again.")
            return
        offset = area.topLeft() - win.topLeft()  # (where the recorded part sits inside the window: it is the same part wherever the window goes)
        size = area.size()

        def follow():
            cur = self._window_rect(hwnd)
            return cur if cur is None or cur.isNull() else QRect(cur.topLeft() + offset, size)

        chosen.region = QRect(now.topLeft() + offset, size)
        self._start_recording(chosen, follow)

    def ask_record_settings(self, region: QRect, still: QImage, heading: str = "", window: bool = False) -> Optional["recorder.RecordSettings"]:
        """The options of one recording (tests replace this): None when the person cancels."""
        dlg = recorddialogs.RecordDialog(region, still, self.settings, cameras=self._cameras(), heading=heading or "Record the screen", window=window)
        return dlg.result_settings() if dlg.exec() == QDialog.Accepted else None

    def _record_options(self, still: QImage, region: QRect):
        try:
            area, part = self._record_area(region, still)
        except ValueError as e:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, str(e))
            return
        chosen = self.ask_record_settings(area, part)
        if chosen is None:
            return
        self._start_recording(chosen)

    def ask_camera_settings(self, cameras) -> Optional["recorder.RecordSettings"]:
        """The options of a recording of the camera (tests replace this): None when the person cancels."""
        screens = capture.screen_rects()
        dlg = recorddialogs.CameraRecordDialog(self.settings, cameras, screens[0][0] if screens else QRect(0, 0, 800, 600))
        return dlg.result_settings() if dlg.exec() == QDialog.Accepted else None

    def _record_camera_options(self):
        """A recording of the camera: the options (which camera, sound), then the recording. Nothing is opened before the recording starts."""
        self._busy = False
        try:
            cameras = list(self._cameras())
        except Exception:
            cameras = []
        if not cameras:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "No camera was found on this computer, so there is nothing to record.")
            return
        chosen = self.ask_camera_settings(cameras)
        if chosen is not None:
            self._start_recording(chosen)

    def _start_recording(self, chosen: "recorder.RecordSettings", follow: Optional[Callable] = None):
        """What was chosen is kept (not the sound or the camera), and the recording begins (a bar that is kept out of the picture, then the count-down)."""
        self.settings["record_fps"], self.settings["record_countdown"] = chosen.fps, chosen.countdown  # (shared by every kind of recording: a camera recording at 30 a second makes 30 the screen recording's default too)
        if chosen.kind == "screen":  # (a recording of the camera has no pointer, effects or corner picture: what the screen recording remembers stays)
            self.settings["record_pointer"] = chosen.pointer
            self.settings["record_halo"], self.settings["record_ripple"] = chosen.halo, chosen.ripple
            if follow is None:  # (drawing is not offered when one window is recorded: what the screen recording remembers stays)
                self.settings["record_ink"], self.settings["record_ink_fade"] = chosen.ink, int(chosen.ink_fade)
            self.settings["record_camera_corner"], self.settings["record_camera_size"] = chosen.camera_corner, chosen.camera_size
        try:
            store.save_settings(self.settings)  # (the sound and the camera are never kept: they are asked again every time)
        except OSError:
            pass
        self.settings_changed()
        session = recordsession.RecordSession(chosen, self._protect, self._unprotect, self._grab_rect, self._cursor, self._audio_factory,
                                              camera_factory=self._camera_factory, buttons=self._buttons, pointer=self._pointer, follow=follow)
        why = session.start()
        if why:
            session.deleteLater()
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The recording could not start: " + why)
            return
        self._busy = True
        self.record_session = session
        session.finished.connect(self._record_finished, Qt.QueuedConnection)
        self.settings_changed()  # (the capture window's big button says STOP now)

    def _record_finished(self, cid: str, note: str):
        session, self.record_session = self.record_session, None
        self._busy = False
        if session is not None:
            session.deleteLater()
        self.settings_changed()  # (the capture window's big button says RECORD again, not STOP)
        if self._quit_after_steps:
            self._quit_after_steps = False
            self.quit()
            return
        if not cid:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "Nothing was kept. " + note)
            return
        self.show_recordings(cid, note, problem=True)  # (what a recording says when it ends is a warning)

    def show_recordings(self, select: str = "", note: str = "", problem: bool = False):
        dlg = self.recordings_dialog
        if dlg is None:
            dlg = self.recordings_dialog = recorddialogs.RecordingsDialog(self)
            dlg.setAttribute(Qt.WA_DeleteOnClose)
            dlg.destroyed.connect(lambda *_: setattr(self, "recordings_dialog", None))
        dlg.refresh(select)
        if note:
            dlg.msg.say(note, problem)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def make_video(self, ids, seconds_each: float = 3.0, fade: float = 0.5, fps: int = 15, title: str = "", parent=None) -> str:
        """A NEW recording (a video, no sound) of the chosen captures, each shown for a while with a fade into the next. What is open in a window is kept first, so
        the video matches what is on screen; every capture goes through the gate and every picture through the recording's own sealing. The captures are not
        changed. Returns "" (the Recordings window opens on the new video) or a sentence saying why not."""
        why = self.save_open_editors(set(ids), "video")
        if why:
            safetext.plain_message(parent, QMessageBox.Warning, APP_NAME, why)
            return why
        new = store.new_clip_id()
        dlg, step = self._progress(parent, "Making the video…")
        try:
            r = export.video_from_pictures(ids, store.clip_video(new), seconds_each, fade, fps, progress=step, clip_id=new)
            store.save_clip_meta(new, {"title": (title or "Captures video")[:200], "created": time.time(), "width": r["width"], "height": r["height"], "fps": r["fps"],
                                       "duration": r["duration"], "frames": r["frames"], "hide": []})
        except _Canceled:
            why = "Canceled: no video was made."
        except Exception as e:
            why = f"The video could not be made: {e}"
        finally:
            dlg.close()
        if why:
            try:
                store.delete_clip(new)
            except OSError:
                pass
            if not why.startswith("Canceled"):
                safetext.plain_message(parent, QMessageBox.Warning, APP_NAME, why)
            return why
        self.show_recordings(select=new, note="The video is in the list: Play it, trim it, or make a GIF of it.")
        return ""

    @staticmethod
    def _said(text: str, problem: bool = False) -> "Said":
        """A sentence for the person that says, as `.problem`, whether it is a failure (shown in red)."""
        return Said(text, problem)

    def clip_play(self, cid: str) -> str:
        try:
            self._open_path(store.clip_video(cid))
        except OSError as e:
            return self._said(f"Windows could not open it: {e}", True)
        return self._said("Opened in your video player.")

    def clip_delete(self, cid: str, parent=None, ask: bool = True) -> str:
        """Deletes a recording after asking. Returns "deleted", "canceled", or "held" (a program, the video player that Play started, still has
        the file open: nothing was removed, the recording stays listed and `delete_problem` says what Windows answered)."""
        m = store.load_clip_meta(cid)
        title = m["title"] if m else cid
        if ask and safetext.plain_message(parent, QMessageBox.Question, APP_NAME, f"Delete the recording “{title}”? This cannot be undone.") != QMessageBox.Yes:
            return "canceled"
        try:
            store.delete_clip(cid)
        except OSError as e:
            self.delete_problem = str(e)
            return "held"
        return "deleted"

    def _progress(self, parent, text: str):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtWidgets import QProgressDialog

        dlg = QProgressDialog(text, "Cancel", 0, 100, parent)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)

        def step(done, total):
            dlg.setValue(min(99, int(100 * done / max(1, total))))
            QCoreApplication.processEvents()
            if dlg.wasCanceled():
                raise _Canceled()

        return dlg, step

    def clip_trim(self, cid: str, keep, parent=None):
        """A NEW recording made of the parts of this one inside `keep`. Returns (the new id, "") or ("", why not)."""
        src = store.load_clip_meta(cid)
        if not src:
            return "", "That recording is gone."
        new = store.new_clip_id()
        dlg, step = self._progress(parent, "Making the new recording…")
        try:
            r = export.trim_clip(store.clip_video(cid), store.clip_video(new), keep, hide=src["hide"], progress=step, clip_id=new)
            meta = dict(src, title=(src["title"] + " (trimmed)")[:200], created=time.time(), duration=r["duration"], frames=r["frames"])
            store.save_clip_meta(new, meta)
        except _Canceled:
            try:
                store.delete_clip(new)
            except OSError:
                pass  # (a folder a player still holds is swept away the next time Snapjot starts)
            return "", "Canceled: nothing was made."
        except Exception as e:
            try:
                store.delete_clip(new)
            except OSError:
                pass
            return "", f"The new recording could not be made: {e}"
        finally:
            dlg.close()
        return new, ""

    def clip_picture(self, cid: str, img: QImage, t: int) -> str:
        """One picture of a recording, kept as a capture (it was sealed when it was recorded) and opened in the editor."""
        self._source = ""
        self._preset = None
        if self.finish(img) is None:
            return self._said("The picture could not be opened.", True)
        return self._said("The picture is a capture now: it is open in the editor.")

    def clip_gif(self, cid: str, s: dict, parent=None) -> str:
        """Writes a GIF of a stretch of a recording; returns the sentence to show ("" when the person canceled)."""
        m = store.load_clip_meta(cid)
        if not m:
            return self._said("That recording is gone.", True)
        every = max(1, int(mf.TICKS / max(1, s["fps"])))
        end = min(s["end"], m["duration"])
        if end <= s["start"]:
            return self._said("There are no pictures in that stretch.", True)
        base = "".join(c for c in (m["title"] or "Recording") if c not in '\\/:*?"<>|').strip() or "Recording"
        path = self._ask_save(parent, base + ".gif")
        if not path:
            return self._said("")
        if not path.lower().endswith(".gif"):
            path += ".gif"
        dlg, step = self._progress(parent, "Making the GIF…")  # (open before the first picture is read: the window answers and can be canceled all along)
        expected = max(1, min(clips.MAX_GIF_FRAMES, (end - s["start"]) // every + 1))
        count = [0]

        def reading(n):  # (the first half of the bar: reading, sealing and shrinking each picture; the second half: writing the GIF)
            count[0] = n
            step(n, 2 * expected)

        def writing(done, total):
            step(expected + int(expected * done / max(1, total)), 2 * expected)

        try:
            export.write_gif(clips.iter_frames_between(store.clip_video(cid), s["start"], end, every), path, delays_cs=max(2, round(100 / s["fps"])),
                             hide=m["hide"], preset=s["preset"], loop=s["loop"], fade=s["fade"], max_width=s["max_width"], progress=writing, on_frame=reading)
        except _Canceled:
            return self._said("Canceled: no GIF was made.")
        except MemoryError:
            return self._said("The GIF could not be made: it would need more memory than this computer has free. Choose a shorter stretch, fewer pictures a second or the smallest kind.", True)
        except (OSError, ValueError, gif.GifError) as e:
            return self._said(f"The GIF could not be written: {e}", True)
        finally:
            dlg.close()
        return self._said(f"Saved {path} ({os.path.getsize(path) // 1024} KB, {count[0]} pictures).")

    def _take(self, mode: str):
        before = None
        if mode == "menu" or (mode == "repeat" and (self.last_capture or {}).get("mode") == "menu"):  # (the menus before and after the picture: only one that is there both times, in the same place, is in the picture)
            try:
                before = list(self._menus())
            except Exception:
                before = []
        try:
            img, box = self._grab()
        except Exception as e:  # a failed grab must not leave the controller stuck
            self._busy = False
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The screen could not be captured: " + str(e))
            return
        pointer = mode not in SCROLL_MODES + RECORD_MODES + ("text", "menu") + SHAPE_MODES and not (mode == "repeat" and self.last_capture.get("mode") in SHAPE_MODES + ("menu",))
        self._pending_cursor = self._read_cursor(box) if self.settings.get("capture_cursor") and pointer else None  # (not part of a picture made of areas, a shape or menus)
        if mode == "menu":
            self._busy = False
            self._menu_capture(img, box, before)
            return
        if mode == "repeat":
            self._busy = False
            self._repeat(img, box, before)
            return
        if mode == "region" and store.fixed_capture_rect(self.settings) is not None:  # an exact size at an exact place: no picker
            self._busy = False
            self._take_fixed(img, box, QRect(*store.fixed_capture_rect(self.settings)))
            return
        if mode == "screen":
            self._busy = False
            r = self._screen_under_pointer(img, box)
            self.last_capture = {"mode": "screen", "rect": r.translated(box.topLeft())}
            self.finish(img.copy(r), r.topLeft())
            return
        try:
            self._pick(mode, img, box)
        except Exception as e:  # the window list or the picker failed: the next capture must still work
            self._busy = False
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The picker could not be opened: " + str(e))

    def _take_fixed(self, img: QImage, box: QRect, want: QRect):
        """The rectangle the settings name (desktop pixels), cut to the screens that exist. Over two screens each part is kept with the gap
        between them transparent (as several areas are)."""
        pieces = []
        for geo, ratio in capture.screens_logical():
            r = want.intersected(capture.physical_rect(geo, ratio)).translated(-box.topLeft()).intersected(img.rect())
            if r.width() > 0 and r.height() > 0:
                pieces.append(r)
        if not pieces:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The place set in Settings is not on any screen now, so nothing was captured.")
            return
        if len(pieces) == 1:
            self.last_capture = {"mode": "region", "rect": pieces[0].translated(box.topLeft()), "hwnd": 0}
            self.finish(img.copy(pieces[0]), pieces[0].topLeft())  # (the pointer, when it is on, as a mark)
            return
        areas = [r.translated(box.topLeft()) for r in pieces]
        self.last_capture = {"mode": "multiarea", "rect": shapes.bounds_of(areas), "hwnd": 0, "areas": areas}
        self.finish(shapes.compose_areas(img, pieces))

    def _read_cursor(self, box: QRect) -> Optional[dict]:
        """The mouse pointer as it is now, for the capture being taken: its picture (a PNG), where its point is inside it, and where the point is in the frozen
        desktop picture. It is NOT drawn into the picture: the capture gets it as a mark of its own (see _cursor_mark), which the person can move or delete."""
        try:
            got = self._cursor_shot()
        except Exception:  # a pointer that cannot be read must not stop the capture
            return None
        if got is None:
            return None
        cur, pos = got[0], got[1]
        hot = got[2] if len(got) > 2 else QPoint(0, 0)  # (a reader that does not say where the point is gives the picture's top left)
        png = cursor_to_png(cur)
        if not png:
            return None
        hx, hy = min(max(hot.x(), 0), cur.width()), min(max(hot.y(), 0), cur.height())  # (the point as the mark keeps it: the mark is drawn from the same one)
        return {"png": png, "hot": (hx, hy), "at": QPoint(pos - box.topLeft() + QPoint(hx, hy))}

    def _cursor_mark(self, origin: QPoint, size) -> Optional[Item]:
        """The pointer read for this capture as a mark on the picture that was cut from the frozen desktop picture at `origin` (None when there was none, or none
        of it is on the picture)."""
        cur, self._pending_cursor = self._pending_cursor, None
        if cur is None:
            return None
        it = Item("cursor", x=float(cur["at"].x() - origin.x()), y=float(cur["at"].y() - origin.y()), png=cur["png"], hot_x=float(cur["hot"][0]), hot_y=float(cur["hot"][1]))
        return it if it.cursor_rect().intersects(QRect(0, 0, size.width(), size.height())) else None

    def _menu_capture(self, img: QImage, box: QRect, before=None):
        """The menus that are open now, from the desktop picture just taken: one picture, clear everywhere but on the menus. When none is
        open, the person is told and nothing is taken."""
        try:
            menus = list(self._menus())
        except Exception:  # (a failed look at the windows is the same as no menu)
            menus = []
        if before is not None:  # a menu that opened, moved or went while the picture was taken is not trusted (one that is only fading in has its final rectangle at once: not caught)
            menus = [m for m in menus if any(QRect(m.rect) == QRect(b.rect) for b in before)]
        pic, where = capture.menu_picture(img, box, menus)
        if pic is None:
            self._preset = None
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "No open menu was found. Open the menu, then press the key, or use the Wait.")
            return
        self.last_capture = {"mode": "menu", "rect": QRect(where)}
        self.finish(pic)

    def _repeat(self, img: QImage, box: QRect, before=None):
        """The same screen, area or window as last time, taken again now."""
        last = self.last_capture
        if last["mode"] == "menu":  # whatever menus are open now, not the ones of last time
            self._menu_capture(img, box, before)
            return
        rect = QRect(last["rect"])
        if last["mode"] == "window" or last["mode"] in SCROLL_MODES:
            own = self._own_window_ids()
            found = next((w for w in self._windows(own) if w.hwnd == last.get("hwnd")), None)  # the same window, wherever it is now
            if found is None:  # it was closed: not whatever happens to be on that spot now (it could be somebody else's)
                safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The window of the last capture is not open any more, so it cannot be repeated.")
                return
            if last["mode"] in SCROLL_MODES:
                self._begin_scroll(capture.Window(found.hwnd, found.title, QRect(found.rect)), last["mode"])
                return
            rect = capture.part_of_window(found.rect, last["inside"]) if last.get("inside") else QRect(found.rect)  # (the same part, wherever the window is now)
            self._source = self._app_name(found.hwnd)
        if last["mode"] in ("multiarea", "freehand"):  # (what is no longer on a screen is transparent, not the black of the gaps in the desktop picture)
            img, on_screen = self._clear_off_screens(img, box)  # (on_screen: the parts of the picture that are screens)
        if last["mode"] == "multiarea":  # the same areas, each cut from the new picture
            areas = [QRect(a).translated(-box.topLeft()) for a in last["areas"]]
            piece = shapes.compose_areas(img, areas) if any(a.intersects(s) for a in areas for s in on_screen) else None
            if piece is None:
                safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "Those areas are no longer on any screen.")
                return
            self.finish(piece)
            return
        if last["mode"] == "freehand":  # the same shape, cut from the new picture
            points = [QPoint(q) - box.topLeft() for q in last["points"]]
            piece = shapes.compose_shape(img, points) if any(shapes.path_box(points).intersects(s) for s in on_screen) else None
            if piece is None:
                safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "That shape is no longer on any screen.")
                return
            self.finish(piece)
            return
        r = rect.translated(-box.topLeft()).intersected(img.rect())
        if r.width() < 1 or r.height() < 1:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "That area is no longer on any screen.")
            return
        self.finish(img.copy(r), r.topLeft())

    def _clear_off_screens(self, img: QImage, box: QRect):
        """(a copy of the desktop picture with everything that is not on a screen made transparent, the parts of the picture that are screens)."""
        out = QImage(img.size(), QImage.Format_ARGB32)
        out.fill(0)
        p = QPainter(out)
        parts = []
        for geo, ratio in capture.screens_logical():
            r = capture.physical_rect(geo, ratio).translated(-box.topLeft()).intersected(img.rect())
            if r.width() > 0 and r.height() > 0:
                p.drawImage(r.topLeft(), img, r)
                parts.append(r)
        p.end()
        return out, parts

    def _pick(self, mode: str, img: QImage, box: QRect, deliver: Optional[Callable] = None):
        """The picker. `deliver(target or None)` (a timed capture's choice) is called instead of keeping a picture: the chosen place, or None when it was canceled."""
        own = self._own_window_ids()
        wins = []
        if mode == "window" or mode == "recordwin" or mode in SCROLL_MODES:
            for w in self._windows(own):
                wins.append(capture.Window(w.hwnd, w.title, w.rect.translated(-box.topLeft())))
        shaped = mode in ("region", "record")  # (a recording's area is chosen like a picture's)
        fixed = store.parse_size(self.settings.get("fixed_capture_size", "")) if shaped else None
        finder = inside.InsideFinder(self._inside_ask) if mode == "window" else None  # (Ctrl narrows a window pick to a part inside it)
        model = PickerModel(img.size(), "window" if mode in SCROLL_MODES + ("recordwin",) else "region" if mode in ("text", "record") else mode, wins, fixed,
                            store.parse_aspect(self.settings.get("capture_aspect", "")) if shaped else None,
                            allow_whole=mode != "text", adjust=bool(self.settings.get("adjust_area", True)),  # (only an area is adjusted: a window is a click)
                            inside=finder is not None)
        pk = Picker(img, model, capture.screens_logical(), box.topLeft(), finder)
        self.pickers.append(pk)

        def done(rect: QRect):
            self._busy = False
            self.pickers.remove(pk) if pk in self.pickers else None
            pk.deleteLater()  # nothing else lets go of it and the frozen desktop picture it holds
            if deliver is not None:
                deliver(self._picked_target(mode, rect, box, model))
                return
            if mode in SCROLL_MODES and model.chosen is not None:
                chosen = model.chosen
                # the window's real position on the desktop (the picker's own are relative to the frozen picture)
                self._begin_scroll(capture.Window(chosen.hwnd, chosen.title, chosen.rect.translated(box.topLeft())), mode)
                return
            if mode == "text":  # nothing is kept: the words go to the clipboard and the picture is let go
                self._grab_text(img.copy(rect))
                return
            if mode == "record":  # the area is chosen: now the options (sound, what to cover), then the recording
                self._record_options(img.copy(rect), rect.translated(box.topLeft()))
                return
            if mode == "multiarea":  # one picture of the areas, laid out as they were (the rest transparent)
                piece = shapes.compose_areas(img, model.areas)
                if piece is None:  # (cannot happen: every area was drawn on the picture)
                    return
                self.last_capture = {"mode": mode, "rect": rect.translated(box.topLeft()), "hwnd": 0,
                                     "areas": [QRect(a).translated(box.topLeft()) for a in model.areas]}
                self.finish(piece)
                return
            if mode == "freehand":  # the inside of the shape, the rest transparent
                piece = shapes.compose_shape(img, model.path)
                if piece is None:
                    return
                self.last_capture = {"mode": mode, "rect": rect.translated(box.topLeft()), "hwnd": 0,
                                     "points": [QPoint(q) + box.topLeft() for q in model.path]}
                self.finish(piece)
                return
            if mode == "recordwin":  # the window is chosen (a click): the same options, then the recording of that window
                if model.chosen is not None:
                    c = model.chosen
                    self._record_window_options(img.copy(c.rect), c.hwnd, QRect(c.rect).translated(box.topLeft()))  # (the whole window's picture: the part off the desktop is blank)
                return
            if model.chosen is not None:
                self._source = self._app_name(model.chosen.hwnd)
            self.last_capture = self._picked_target(mode, rect, box, model)
            self.finish(img.copy(rect), rect.topLeft())

        def canceled():
            self._busy = False
            self.pickers.remove(pk) if pk in self.pickers else None
            pk.deleteLater()
            if deliver is not None:
                deliver(None)

        pk.picked.connect(done)
        pk.canceled.connect(canceled)
        pk.show_on_top()

    @staticmethod
    def _picked_target(mode: str, rect: QRect, box: QRect, model: PickerModel) -> dict:
        """What a pick chose, as a place on the desktop that can be taken again (a window by its handle, and the part inside it when only a part was chosen)."""
        target = {"mode": mode, "rect": rect.translated(box.topLeft()), "hwnd": model.chosen.hwnd if model.chosen is not None else 0}
        if model.chosen is not None and rect != model.chosen.rect.intersected(model.bounds):  # a part inside the window: repeated as the same part of it
            win = model.chosen.rect
            raw = model.result_raw if model.result_raw is not None else rect  # (the part as a whole, also when it hangs off the screen)
            target["inside"] = (raw.x() - win.x(), raw.y() - win.y(), raw.width(), raw.height(), win.width(), win.height())
        return target

    # ---- scrolling capture ----
    def _begin_scroll(self, win: "capture.Window", mode: str = "scroll"):
        """Takes a picture of the window, asks it to scroll (down, or sideways; or, for "panorama", waits while the person scrolls it),
        and repeats until it stops moving; then joins the pictures."""
        self._busy = True
        self._source = self._app_name(win.hwnd)
        self.last_capture = {"mode": mode, "rect": QRect(win.rect), "hwnd": win.hwnd}  # (the scrolling capture can be repeated too)
        area = win.rect
        if mode == "panorama":
            run = FollowRun(lambda: self._grab_rect(area))
            title = "Scroll the window yourself"
        elif mode == "hscroll":
            run = ScrollRun(lambda: self._grab_rect(area), lambda: self._scroller(area.center(), 3, horizontal=True),
                            fallback=lambda: self._scroller_fallback(area.center(), 3, horizontal=True))
            run.axis = "h"
            title = "Sideways capture"
        elif mode == "scroll2d":
            run = GridRun(lambda: self._grab_rect(area), lambda d, n: self._scroller(area.center(), -n if d in ("up", "left") else n, horizontal=d in ("left", "right")),
                          fallback=lambda d, n: self._scroller_fallback(area.center(), -n if d in ("up", "left") else n, horizontal=d in ("left", "right")))
            title = "Scrolling both ways"
        else:
            run = ScrollRun(lambda: self._grab_rect(area), lambda: self._scroller(area.center(), 3),
                            fallback=lambda: self._scroller_fallback(area.center(), 3))
            title = "Scrolling capture"
        bar = ScrollBar(run.stop, title)
        self.scroll_bar = bar
        bar.place_near(area)
        bar.show()
        try:
            hidden = self._protect(int(bar.winId()))
        except Exception:
            hidden = False
        if not hidden:  # an older Windows cannot keep the bar out of the pictures: the person is told, and can move the bar
            bar.note = " (this bar may show in the pictures)"
            bar.set_count(0)
        timer = QTimer()
        timer.setInterval(min(self.scroll_pause_ms, 200) if mode == "panorama" else self.scroll_pause_ms)

        def tick():
            try:
                more = not run.done and run.step()
            except Exception as e:  # the window closed, a screen went away ...
                run.done, run.reason, run.error = True, "error", str(e)
                more = False
            bar.set_count(run.taken)
            if more:
                return
            timer.stop()
            timer.deleteLater()  # nothing keeps the timer, the bar or the run (up to 60 pictures) alive after this
            self.last_scroll = {"pictures": run.taken, "reason": run.reason, "fell_back": run._fell_back, "error": run.error}
            bar.close()
            bar.deleteLater()
            self.scroll_bar = None
            self._finish_scroll(run)

        timer.timeout.connect(tick)
        timer.start()

    def _finish_scroll(self, run: "ScrollRun"):
        if not run.frames:
            self._busy = False
            self._preset = None
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "Nothing could be captured from that window" + (": " + run.error if run.error else "."))
            return
        self._busy = True  # no other capture until this one is joined and kept
        self._join_preset, self._preset = self._preset, None  # a scrolling preset's effects and output apply to the joined picture
        effects = presets.effect_calls(self._join_preset) if self._join_preset else ()
        self._job = _JoinJob(run, self._joined, self._source, effects)  # kept here: the pool does not keep the Python side of the job alive
        QThreadPool.globalInstance().start(self._job)

    def _scroll_joined(self, doc: Document, note: str, err: str):
        self._busy = False
        self._job = None
        preset, self._join_preset = self._join_preset, None
        if doc is None:  # the join itself failed in a way nothing could recover from: say so, and stay usable
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, f"The scrolling capture could not be finished: {err}")
            return
        if preset and preset["output"] != "editor":
            self._send(doc, err, preset["output"])
            if note:
                safetext.plain_message(None, QMessageBox.Information, APP_NAME, note)
            return
        ed = self._present(doc, err)
        if note and ed:
            ed.status.showMessage(note, 60000)  # (a note here says the picture may be cut or may repeat rows: a minute, not a glance, before the person goes on to save or share it)
        elif note:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, note)

    def _grab_text(self, img: QImage):
        """The words in a picked area of the screen go straight to the clipboard (Windows' offline text recognition, off the screen's
        thread). Neither the picture nor the text is kept anywhere else."""
        import ocr

        if not ocr.available():
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "This computer has no text recognition language installed. Add one in Windows Settings, "
                                    "Time and language, Language and region.")
            return
        self._busy = True

        def done(result, err):
            self._busy = False
            if err:
                self.last_sent = err
                safetext.plain_message(None, QMessageBox.Warning, APP_NAME, err)
                return
            text = result.text.strip()
            if not text:
                said = "No text was found there."
            else:
                export.copy_text(text)
                said = f"Copied {len(result.words)} words to the clipboard."
            self.last_sent = said
            if self.tray is not None:
                self.tray.showMessage(APP_NAME, said, QSystemTrayIcon.Information, 4000)
            elif not text:
                safetext.plain_message(None, QMessageBox.Information, APP_NAME, said)

        ocr.run_async(img, None, done)

    def _screen_under_pointer(self, img: QImage, box: QRect) -> QRect:
        pos = QCursor.pos()  # in the same units as a screen's reported position, so it is looked for in those
        for r, ratio in capture.screens_logical():
            if r.contains(pos):
                return capture.physical_rect(r, ratio).translated(-box.topLeft()).intersected(img.rect())
        return img.rect()

    # ---- pictures that are not captures: a file, the clipboard, a blank one ----
    def import_image(self, img: QImage, title: str = "") -> Optional[Editor]:
        """A picture that is not a capture (a file, the clipboard, a drop): kept in the library as a plain picture."""
        if img.isNull():
            return None
        if img.width() * img.height() > store.MAX_PIXELS:  # a picture the library could not read back would be lost
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "That picture is too big for Snapjot.")
            return None
        doc, err = _new_document(store.plain_picture(img), "", title)
        return self._present(doc, err, copy=False)

    MANY_FILES = 5

    def import_files(self, paths) -> List[Editor]:
        paths = list(paths)
        if len(paths) > self.MANY_FILES and safetext.plain_message(None, QMessageBox.Question, APP_NAME, f"Open {len(paths)} pictures? Each one opens in its own window.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return []
        opened = []
        bad = []
        notes = []
        for path in paths:
            img, why = store.read_picture(path)
            if img is None:
                bad.append(f"{os.path.basename(path)}: {why}")
                continue
            if why:
                notes.append(f"{os.path.basename(path)}: {why}")
            e = self.import_image(img, os.path.splitext(os.path.basename(path))[0])
            if e is not None:
                opened.append(e)
        if bad:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "These could not be opened:" + chr(10) * 2 + chr(10).join(bad))
        if notes:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, chr(10).join(notes))
        return opened

    def from_clipboard(self) -> Optional[Editor]:
        img = QGuiApplication.clipboard().image()
        if img.isNull():
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "There is no picture on the clipboard.")
            return None
        return self.import_image(img)

    def export_files(self, ids, folder: str, **options) -> tuple:
        """The chosen captures written as files (see export.export_batch). What is open in a window is kept first, so the files match
        what is on screen. Returns (written, failed); the person is told when anything failed."""
        why = self.save_open_editors(set(ids), "files")
        if why:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, why)
            return [], [(i, "not kept") for i in ids]
        try:
            written, failed = export.export_batch(ids, folder, **options)
        except (ValueError, OSError) as e:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, str(e))
            return [], [(i, str(e)) for i in ids]
        if failed:
            titles = {e["id"]: e["title"] for e in store.entries()}
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, f"{len(written)} written, {len(failed)} not:" + chr(10) * 2 + chr(10).join(
                f"{titles.get(i) or i}: {w}" for i, w in failed))
        return written, failed

    def combine(self, ids, layout: str = "grid", columns: int = 2, gap: int = 24, background: str = "#ffffff", title: str = "",
                captions=()) -> Optional[Editor]:
        """Several kept captures as one new capture: their pictures (with their marks and notes as they look) laid out, and the title, numbers
        and captions as marks of the new one. The originals are not changed. Returns the editor, or None (the person was told why)."""
        import combine

        if len(ids) < 2:
            safetext.plain_message(None, QMessageBox.Information, APP_NAME, "Choose at least two captures to put together.")
            return None
        why = self.save_open_editors(set(ids), "result")  # what is on screen is what is kept
        if why:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, why)
            return None
        pictures, missing = [], []
        with store.holding(ids):  # (while they are read, Discard in an open window may not touch them)
            for cid in ids[:combine.MAX_IMAGES]:
                doc = store.load(cid)
                if doc is None:
                    missing.append(cid)
                    continue
                pictures.append(render.render(doc, True))
        if missing or not pictures:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, f"{len(missing)} of the captures could not be read, so nothing was put together.")
            return None
        try:
            img, items = combine.build(pictures, layout, columns, gap, background, title, captions)
        except ValueError as e:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, str(e))
            return None
        doc, err = _new_document(store.plain_picture(img), "", (title or "Combined")[:60])
        try:
            for it in items:
                doc.add(it)
        except ValueError as e:  # (too much text for one picture: the pictures are kept, the rest is left off)
            err = err or str(e)
        doc.forget_history()  # (the new capture starts here: nothing to undo yet)
        try:
            store.save(doc)
        except Exception as e:
            err = err or str(e)
        return self._present(doc, err, copy=False)

    def new_blank(self, width: int, height: int, color: str = "#ffffff") -> Optional[Editor]:
        if width < 1 or height < 1 or width * height > store.MAX_PIXELS:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "That size is too big for Snapjot.")
            return None
        img = QImage(width, height, QImage.Format_ARGB32)
        img.fill(QColor(color) if color else QColor(0, 0, 0, 0))
        return self.import_image(img)

    def finish(self, img: QImage, origin: Optional[QPoint] = None) -> Optional[Editor]:
        """`origin`: where `img` was cut from in the frozen desktop picture (a capture taken with 'show the pointer' gets the pointer as a mark on it)."""
        preset, self._preset = self._preset, None
        pointer = self._cursor_mark(origin, img.size()) if origin is not None else None
        self._pending_cursor = None
        doc, err = _new_document(img, self._source, "", presets.effect_calls(preset) if preset else (), cursor=pointer)
        if preset and preset["output"] != "editor":
            return self._send(doc, err, preset["output"])
        return self._present(doc, err)

    def _send(self, doc: Document, err: str, output: str) -> None:
        """Where a preset sends its picture when it is not the editor: the clipboard, or a file in the pictures folder."""
        import time

        if err:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The capture could not be kept: " + err)
        try:
            if output == "clipboard":
                export.copy_capture(doc)
                said = "Copied to the clipboard."
            else:
                folder = self.default_folder()
                os.makedirs(folder, exist_ok=True)
                stem = "Snapjot " + time.strftime("%Y-%m-%d %H.%M.%S")
                path = os.path.join(folder, stem + ".png")
                n = 1
                while os.path.exists(path):  # two in one second: neither replaces the other
                    n += 1
                    path = os.path.join(folder, f"{stem} ({n}).png")
                export.save_image(doc, path, False, False)
                said = "Saved " + path
        except OSError as e:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The picture could not be sent: " + str(e))
            return None
        if self.tray is not None:
            self.tray.showMessage(APP_NAME, said, QSystemTrayIcon.Information, 4000)
        self.last_sent = said
        if self.library and self.library.isVisible():
            self.library.refresh()
        return None

    def _present(self, doc: Document, err: str, copy: bool = True) -> Optional[Editor]:
        """What happens to a new capture once it is taken (and kept, or not): the clipboard, the Library, the editor.
        (A picture opened from a file or pasted is not a capture: it is not copied to the clipboard.)"""
        if err:
            safetext.plain_message(None, QMessageBox.Warning, APP_NAME, "The capture could not be kept: " + err)
        if copy and self.settings.get("copy_after_capture"):
            export.copy_capture(doc)
        if self.library and self.library.isVisible():
            self.library.refresh()
        if self.settings.get("open_editor_after_capture", True):
            return self.open_document(doc)
        return None
