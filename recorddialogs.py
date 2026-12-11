"""The dialogs of screen recording: the options of one recording (with the areas to hide), the list of recordings, trimming and cutting, and
making a GIF. They only ask; what is written goes through the Controller (app.py) to export.py, which seals every picture."""
from __future__ import annotations

import time
from typing import Callable, List, Optional

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QRadioButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

import clips
import export
import gif
import liveeffects
import mf
import recorder
import store
from notelabel import Note, problem_of
import safetext

PREVIEW_W, PREVIEW_H = 640, 360
RETRY_DELETE_MS = 3000
SCRUB_SETTLE_MS = 60


def clock_text(ticks: int) -> str:
    s = max(0, ticks) / mf.TICKS
    return f"{int(s) // 60}:{s % 60:04.1f}"


class AreaEditor(QWidget):
    """A still of the area being recorded: drag to cover a part of it (it will be black in the recording), right-click a cover to take it off."""

    changed = Signal()

    def __init__(self, still: QImage, rects=(), limit: int = export.MAX_HIDE_AREAS):
        super().__init__()
        self.still = still
        self.rects: List[QRect] = export.clean_hide(rects)
        self.limit = limit
        self._scale = min(PREVIEW_W / max(1, still.width()), PREVIEW_H / max(1, still.height()), 1.0)
        self.setFixedSize(max(40, int(still.width() * self._scale)), max(30, int(still.height() * self._scale)))
        self._start: Optional[QPoint] = None
        self._now = QPoint()
        self.setCursor(Qt.CrossCursor)

    def _to_still(self, p: QPoint) -> QPoint:
        return QPoint(round(p.x() / self._scale), round(p.y() / self._scale))

    def _to_view(self, r: QRect) -> QRect:
        return QRect(round(r.x() * self._scale), round(r.y() * self._scale), round(r.width() * self._scale), round(r.height() * self._scale))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.drawImage(self.rect(), self.still)
        for r in self.rects:
            p.fillRect(self._to_view(r), QColor(0, 0, 0, 235))
            p.setPen(QPen(QColor("#ffb020"), 2, Qt.DashLine))
            p.drawRect(self._to_view(r))
        if self._start is not None:
            p.setPen(QPen(QColor("#ff3b30"), 2))
            p.drawRect(QRect(self._start, self._now).normalized())
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            pt = self._to_still(e.position().toPoint())
            for r in reversed(self.rects):
                if r.contains(pt):
                    self.rects.remove(r)
                    self.update()
                    self.changed.emit()
                    return
        elif e.button() == Qt.LeftButton:
            self._start = e.position().toPoint()
            self._now = self._start

    def mouseMoveEvent(self, e):
        if self._start is not None:
            self._now = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._start is None:
            return
        a, b = self._to_still(self._start), self._to_still(e.position().toPoint())
        self._start = None
        r = QRect(a, b).normalized().intersected(self.still.rect())
        if r.width() >= 4 and r.height() >= 4 and len(self.rects) < self.limit:
            self.rects.append(r)
            self.changed.emit()
        self.update()


class RecordDialog(QDialog):
    """The options of one recording. Sound is never remembered: both boxes start empty every time, so nothing listens unless it is ticked now."""

    def __init__(self, region: QRect, still: QImage, defaults: dict, parent=None, cameras=(), heading: str = "Record the screen", window: bool = False):
        super().__init__(parent)
        self.setWindowTitle(heading)
        self.region = QRect(region)
        form = QFormLayout(self)
        self.title = QLineEdit(time.strftime("Recording %Y-%m-%d %H:%M"))
        form.addRow("Name", self.title)
        self.fps = QComboBox()
        for f in recorder.FPS_CHOICES:
            self.fps.addItem(f"{f} pictures a second", f)
        self.fps.setCurrentIndex(max(0, self.fps.findData(int(defaults.get("record_fps", 15)))))
        form.addRow("Smoothness", self.fps)
        self.pointer = QCheckBox("Show the mouse pointer")
        self.pointer.setChecked(bool(defaults.get("record_pointer", True)))
        form.addRow(self.pointer)
        self.halo = QCheckBox("Highlight the pointer with a soft yellow disc")
        self.halo.setChecked(bool(defaults.get("record_halo", False)))
        self.ripple = QCheckBox("Show a ring where I click")
        self.ripple.setChecked(bool(defaults.get("record_ripple", False)))
        form.addRow(self.halo)
        form.addRow(self.ripple)
        self.ink = QCheckBox("Let me draw on the screen while recording (a Draw button on the bar)")
        self.ink.setChecked(bool(defaults.get("record_ink", False)))
        form.addRow(self.ink)
        self.ink_fade = QComboBox()
        for s in liveeffects.INK_FADE_CHOICES:
            self.ink_fade.addItem("Marks stay until I clear them" if s == 0 else f"Marks fade after {s} seconds", s)
        self.ink_fade.setCurrentIndex(max(0, self.ink_fade.findData(int(defaults.get("record_ink_fade", 6)))))
        form.addRow(self.ink_fade)
        self.camera = QComboBox()  # never remembered: every recording starts without a camera
        self.camera.addItem("No camera", None)
        for i, entry in enumerate(cameras):  # (each is a name, or a (name, identity) pair: the identity is what finds the same camera again later)
            name, ident = (entry, "") if isinstance(entry, str) else (entry[0], entry[1])
            self.camera.addItem(f"Show my camera: {name}", (i, ident, name))
        self.camera.setEnabled(bool(cameras))
        if not cameras:
            self.camera.setItemText(0, "No camera (none was found on this computer)")
        form.addRow("Camera", self.camera)
        self.corner = QComboBox()
        for key, text in (("br", "Bottom right"), ("bl", "Bottom left"), ("tr", "Top right"), ("tl", "Top left")):
            self.corner.addItem(text, key)
        self.corner.setCurrentIndex(max(0, self.corner.findData(defaults.get("record_camera_corner", "br"))))
        self.cam_size = QComboBox()
        for key, text in (("small", "Small picture"), ("medium", "Medium picture"), ("large", "Large picture")):
            self.cam_size.addItem(text, key)
        self.cam_size.setCurrentIndex(max(0, self.cam_size.findData(defaults.get("record_camera_size", "medium"))))
        cam_row = QHBoxLayout()
        cam_row.addWidget(self.corner)
        cam_row.addWidget(self.cam_size)
        form.addRow("", cam_row)
        cam_note = QLabel(safetext.plain("The camera is off unless you choose it here, every time. It is opened when the recording starts, given back while it is "
                          "paused and when it ends, and the bar says when it is on."))
        cam_note.setWordWrap(True)
        form.addRow(cam_note)
        self.countdown = QComboBox()
        for c in recorder.COUNTDOWN_CHOICES:
            self.countdown.addItem("Start at once" if c == 0 else f"Count down {c} seconds", c)
        self.countdown.setCurrentIndex(max(0, self.countdown.findData(int(defaults.get("record_countdown", 3)))))
        form.addRow("Start", self.countdown)
        self.mic = QCheckBox("Record my microphone (for this recording only)")
        self.system = QCheckBox("Record the sound this computer plays (for this recording only)")
        form.addRow(self.mic)
        form.addRow(self.system)
        note = QLabel(safetext.plain("Sound is off unless you tick it here, every time. Nothing listens before the recording starts or after it ends."))
        note.setWordWrap(True)
        form.addRow(note)
        form.addRow(QLabel(safetext.plain("Cover anything private: drag over it (right-click a cover to remove it). Covered parts are black in the file; "
                           "the original pixels are never recorded.")))
        self.areas = AreaEditor(still, defaults.get("record_hide", []))
        form.addRow(self.areas)
        self.size_note = QLabel(safetext.plain(f"{'Window' if window else 'Area'}: {region.width()} x {region.height()} pixels"))
        form.addRow(self.size_note)
        if window:
            follow_note = QLabel(safetext.plain("The recording follows the window if you move it, and stops (keeping what it has) if the window is closed or minimized. "
                                 "Anything that covers the window, another window or a menu, is in the picture."))
            follow_note.setWordWrap(True)
            form.addRow(follow_note)
            self.ink.setChecked(False)  # (marks drawn on the screen would stay where the window was when it moves)
            self.ink.setEnabled(False)
            self.ink_fade.setEnabled(False)
            self.ink.setText("Drawing on the screen is not offered when one window is recorded (it can move)")
        box = QDialogButtonBox()
        self.go = box.addButton("Start recording", QDialogButtonBox.AcceptRole)
        box.addButton(QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def result_settings(self) -> "recorder.RecordSettings":
        hide = [(r.x(), r.y(), r.width(), r.height()) for r in self.areas.rects]
        return recorder.RecordSettings(self.region, fps=int(self.fps.currentData()), pointer=self.pointer.isChecked(), hide=hide, mic=self.mic.isChecked(),
                                       system=self.system.isChecked(), countdown=int(self.countdown.currentData()), title=self.title.text().strip(),
                                       halo=self.halo.isChecked(), ripple=self.ripple.isChecked(), camera=(self.camera.currentData() or (None,))[0],
                                       camera_id=(self.camera.currentData() or (None, ""))[1], camera_name=(self.camera.currentData() or (None, "", ""))[2],
                                       camera_corner=self.corner.currentData(), camera_size=self.cam_size.currentData(), ink=self.ink.isChecked(),
                                       ink_fade=self.ink_fade.currentData())


class CameraRecordDialog(QDialog):
    """The options of a recording of the camera: which camera, how smooth, the count-down, and the two sound boxes (empty every time). There is no screen
    in it, so nothing to cover, point at or draw on."""

    def __init__(self, defaults: dict, cameras, region: QRect, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Record the camera")
        self.region = QRect(region)  # (only where the bar is put: nothing is taken from the screen)
        form = QFormLayout(self)
        self.title = QLineEdit(time.strftime("Camera %Y-%m-%d %H:%M"))
        form.addRow("Name", self.title)
        self.camera = QComboBox()  # never remembered: it is chosen for every recording, and nothing is opened until the recording starts
        for i, entry in enumerate(cameras):  # (each is a name, or a (name, identity) pair: the identity is what finds the same camera again later)
            name, ident = (entry, "") if isinstance(entry, str) else (entry[0], entry[1])
            self.camera.addItem(name, (i, ident, name))
        if not cameras:
            self.camera.addItem("No camera was found on this computer", None)
        self.camera.setEnabled(bool(cameras))
        form.addRow("Camera", self.camera)
        self.fps = QComboBox()
        for f in recorder.FPS_CHOICES:
            self.fps.addItem(f"{f} pictures a second", f)
        self.fps.setCurrentIndex(max(0, self.fps.findData(int(defaults.get("record_fps", 15)))))
        form.addRow("Smoothness", self.fps)
        self.countdown = QComboBox()
        for c in recorder.COUNTDOWN_CHOICES:
            self.countdown.addItem("Start at once" if c == 0 else f"Count down {c} seconds", c)
        self.countdown.setCurrentIndex(max(0, self.countdown.findData(int(defaults.get("record_countdown", 3)))))
        form.addRow("Start", self.countdown)
        cam_note = QLabel(safetext.plain("The camera is opened when the recording starts (not before), given back while it is paused and when it ends, and the bar says "
                          "when it is on."))
        cam_note.setWordWrap(True)
        form.addRow(cam_note)
        self.mic = QCheckBox("Record my microphone (for this recording only)")
        self.system = QCheckBox("Record the sound this computer plays (for this recording only)")
        form.addRow(self.mic)
        form.addRow(self.system)
        note = QLabel(safetext.plain("Sound is off unless you tick it here, every time. Nothing listens before the recording starts or after it ends."))
        note.setWordWrap(True)
        form.addRow(note)
        box = QDialogButtonBox()
        self.go = box.addButton("Start recording", QDialogButtonBox.AcceptRole)
        self.go.setEnabled(bool(cameras))
        box.addButton(QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def result_settings(self) -> "recorder.RecordSettings":
        index, ident, name = self.camera.currentData() or (None, "", "")
        return recorder.RecordSettings(self.region, fps=int(self.fps.currentData()), mic=self.mic.isChecked(), system=self.system.isChecked(),
                                       countdown=int(self.countdown.currentData()), title=self.title.text().strip(), kind="camera", camera=index,
                                       camera_id=ident, camera_name=name)


class RecordingsDialog(QDialog):
    """The recordings: play, trim or cut, keep a picture, make a GIF, rename, delete."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle("Recordings")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setIconSize(QSize(96, 54))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.buttons = {}
        for text, slot in (("Play", self.play), ("Trim or cut…", self.trim), ("Make a GIF…", self.make_gif), ("Rename…", self.rename), ("Delete", self.delete)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
            self.buttons[text] = b
        lay.addLayout(row)
        self.msg = Note("")  # (words that come after something is done or fails: a panel from the look, the red one for a failure)
        lay.addWidget(self.msg)
        self.held: set = set()  # recordings that could not be deleted yet (a program has the video open): listed as such, and tried again
        self.retry = QTimer(self)
        self.retry.setInterval(RETRY_DELETE_MS)
        self.retry.timeout.connect(self.retry_deletes)
        self.refresh()

    def refresh(self, select: str = ""):
        self.list.clear()
        for m in store.clip_entries():
            sound = " · sound" if m["audio"] else ""
            stuck = "  ·  could not delete, close the player" if m["id"] in self.held else ""
            it = QListWidgetItem(f"{m['title'] or '(no name)'}{stuck}\n{clock_text(m['duration'])} · {m['width']} x {m['height']}{sound}")
            it.setData(Qt.UserRole, m["id"])
            if m["thumb"]:
                it.setIcon(QIcon(QPixmap(m["thumb"])))
            self.list.addItem(it)
            if m["id"] == select:
                self.list.setCurrentItem(it)
        if self.list.count() and self.list.currentRow() < 0:
            self.list.setCurrentRow(0)

    def current(self) -> str:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else ""

    def _need(self) -> str:
        cid = self.current()
        if not cid:
            self.msg.say("Pick a recording first.", True)
        return cid

    def play(self):
        cid = self._need()
        if cid:
            said = self.ctl.clip_play(cid)
            self.msg.say(said, problem_of(said))

    def trim(self):
        cid = self._need()
        if cid:
            dlg = TrimDialog(self.ctl, cid, self)
            dlg.exec()
            self.refresh(dlg.made or cid)

    def make_gif(self):
        cid = self._need()
        if cid:
            dlg = GifDialog(self.ctl, cid, self)
            dlg.exec()
            self.msg.say(dlg.message, problem_of(dlg.message))

    def rename(self):
        cid = self._need()
        if not cid:
            return
        from PySide6.QtWidgets import QInputDialog

        m = store.load_clip_meta(cid)
        text, ok = QInputDialog.getText(self, "Rename", "Name", text=m["title"] if m else "")
        if ok and text.strip():
            store.rename_clip(cid, text.strip())
            self.refresh(cid)

    def delete(self):
        cid = self._need()
        if not cid:
            return
        m = store.load_clip_meta(cid)
        title = (m["title"] if m else "") or "(no name)"
        got = self.ctl.clip_delete(cid, self)
        if got == "deleted":
            self.held.discard(cid)
            self.refresh()
        elif got == "held":
            self.held.add(cid)
            self.msg.say(f"“{title}” could not be deleted: a program still has the video open (close the video player). It stays in the list, "
                         f"and Sidenote tries again every few seconds while this window is open.", True)
            self.retry.start()
            self.refresh(cid)

    def retry_deletes(self):
        """Another try at every recording that was held; the ones that go are reported, the rest stay marked."""
        gone = []
        for cid in sorted(self.held):
            m = store.load_clip_meta(cid)
            if self.ctl.clip_delete(cid, self, ask=False) == "deleted":
                self.held.discard(cid)
                gone.append((m["title"] if m else "") or "(no name)")
        if gone:
            self.msg.setText("Deleted: " + ", ".join(f"“{t}”" for t in gone) + ".")
            self.refresh()
        if not self.held:
            self.retry.stop()


class TrimDialog(QDialog):
    """Look through a recording picture by picture, mark a start and an end, and keep that part or cut it out. The result is a NEW recording:
    the original stays as it was. A picture can also be kept as a capture."""

    def __init__(self, ctl, cid: str, parent=None):
        super().__init__(parent)
        self.ctl, self.cid = ctl, cid
        self.made = ""
        self.meta = store.load_clip_meta(cid)
        self.video = store.clip_video(cid)
        self.setWindowTitle("Trim or cut: " + (self.meta["title"] if self.meta else ""))
        self.duration = max(1, self.meta["duration"] if self.meta else 1)
        self.start, self.end = 0, self.duration
        self.t = 0
        lay = QVBoxLayout(self)
        self.view = QLabel()
        self.view.setFixedSize(PREVIEW_W, PREVIEW_H)
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setStyleSheet("background:#111;")
        lay.addWidget(self.view)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, max(1, self.duration // 10_000))  # (milliseconds)
        self.slider.valueChanged.connect(self._moved)
        lay.addWidget(self.slider)
        row = QHBoxLayout()
        self.prev_b, self.next_b = QPushButton("◀ One picture"), QPushButton("One picture ▶")
        self.set_start, self.set_end = QPushButton("Start here"), QPushButton("End here")
        self.prev_b.clicked.connect(lambda: self.step(-1))
        self.next_b.clicked.connect(lambda: self.step(1))
        self.set_start.clicked.connect(self.mark_start)
        self.set_end.clicked.connect(self.mark_end)
        for w in (self.prev_b, self.next_b, self.set_start, self.set_end):
            row.addWidget(w)
        lay.addLayout(row)
        self.info = QLabel(safetext.plain(""))
        lay.addWidget(self.info)
        self.keep_r = QRadioButton("Keep only the part between Start and End")
        self.cut_r = QRadioButton("Cut the part between Start and End out")
        self.keep_r.setChecked(True)
        lay.addWidget(self.keep_r)
        lay.addWidget(self.cut_r)
        box = QDialogButtonBox()
        self.save_b = box.addButton("Make a new recording", QDialogButtonBox.AcceptRole)
        self.frame_b = box.addButton("Keep this picture as a capture", QDialogButtonBox.ActionRole)
        box.addButton(QDialogButtonBox.Close)
        self.save_b.clicked.connect(self.save)
        self.frame_b.clicked.connect(self.keep_picture)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.msg = Note("")  # (words that come after something is done or fails: a panel from the look, the red one for a failure)
        lay.addWidget(self.msg)
        self.scrub: Optional[clips.Scrubber] = None
        try:
            self.scrub = clips.Scrubber(self.video)  # (one reader for the whole time the window is open)
        except Exception as e:
            self.msg.say(f"This recording could not be opened: {e}", True)
        self._pending = 0
        self.settle = QTimer(self)  # (a slider drag fires many changes: only the one it rests on is looked at)
        self.settle.setSingleShot(True)
        self.settle.setInterval(SCRUB_SETTLE_MS)
        self.settle.timeout.connect(lambda: self.show_at(self._pending))
        self.show_at(0)

    def release(self):
        if self.scrub is not None:
            self.scrub.close()
            self.scrub = None
        self.settle.stop()

    def done(self, r):
        self.release()
        super().done(r)

    def closeEvent(self, ev):
        self.release()
        super().closeEvent(ev)

    # ---- looking ----
    def show_at(self, t: int):
        if self.scrub is None:
            return
        img, ft = self.scrub.frame_at(t)
        self.t = ft
        if img is not None:
            self.view.setPixmap(QPixmap.fromImage(img).scaled(PREVIEW_W, PREVIEW_H, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._label()

    def _label(self):
        self.info.setText(f"Now {clock_text(self.t)}   ·   Start {clock_text(self.start)}   ·   End {clock_text(self.end)}   ·   of {clock_text(self.duration)}")

    def _moved(self, ms: int):
        self._pending = ms * 10_000
        self.settle.start()

    def _catch_up(self):
        """Looks at the place the slider was moved to right now when the short wait for it to rest has not run out yet (every button that uses
        the picture on show asks first)."""
        if self.settle.isActive():
            self.settle.stop()
            self.show_at(self._pending)

    def step(self, direction: int):
        if self.scrub is None:
            return
        self._catch_up()
        t = self.scrub.step_time(self.t, direction)
        self.slider.blockSignals(True)
        self.slider.setValue(min(self.slider.maximum(), t // 10_000))
        self.slider.blockSignals(False)
        self.show_at(t)

    def mark_start(self):
        self._catch_up()
        self.start = min(self.t, self.end - 1_000_000) if self.end - self.t >= 1_000_000 else self.start
        self._label()

    def mark_end(self):
        self._catch_up()
        self.end = max(self.t, self.start + 1_000_000) if self.t - self.start >= 1_000_000 else self.end
        self._label()

    # ---- keeping ----
    def ranges(self):
        if self.keep_r.isChecked():
            return [(self.start, self.end)]
        return [(0, self.start), (self.end, self.duration)]

    def save(self):
        keep = export.clean_ranges(self.ranges(), self.duration)
        if not keep:
            self.msg.say("Nothing would be left: the parts are too short.", True)
            return
        self.made, err = self.ctl.clip_trim(self.cid, keep, self)
        self.msg.say(err or "Made a new recording; the original is unchanged.", bool(err) and not err.startswith("Canceled"))  # (a cancel is not a failure)
        if self.made:
            self.accept()

    def keep_picture(self):
        if self.scrub is None:
            return
        self._catch_up()
        img, _t = self.scrub.frame_at(self.t)
        if img is None:
            return
        said = self.ctl.clip_picture(self.cid, img, self.t)
        self.msg.say(said, problem_of(said))


class GifDialog(QDialog):
    """Make an animated GIF of a stretch of a recording."""

    def __init__(self, ctl, cid: str, parent=None):
        super().__init__(parent)
        self.ctl, self.cid = ctl, cid
        self.message = ""
        m = store.load_clip_meta(cid)
        self.duration = max(1, m["duration"] if m else 1)
        self.setWindowTitle("Make a GIF")
        form = QFormLayout(self)
        self.preset = QComboBox()
        for key, label in (("screen", "Screen (sharp text, flat colors)"), ("motion", "Lots of movement (smoother, bigger)"), ("small", "Smallest file")):
            self.preset.addItem(label, key)
        self.preset.currentIndexChanged.connect(self._preset)
        form.addRow("Kind", self.preset)
        self.start = QSpinBox()
        self.end = QSpinBox()
        for sp in (self.start, self.end):
            sp.setRange(0, max(1, int(self.duration / mf.TICKS * 10)))
            sp.setSingleStep(5)
        self.start.setSuffix(" tenths of a second")
        self.end.setSuffix(" tenths of a second")
        self.end.setValue(min(self.end.maximum(), 300))
        form.addRow("From", self.start)
        form.addRow("To", self.end)
        self.fps = QSpinBox()
        self.fps.setRange(2, 25)
        form.addRow("Pictures a second", self.fps)
        self.max_width_box = QSpinBox()  # (not `width`: that would hide QWidget.width())
        self.max_width_box.setRange(120, gif.MAX_SIDE)
        self.max_width_box.setSuffix(" pixels wide")
        form.addRow("Widest", self.max_width_box)
        self.loop = QComboBox()
        self.loop.addItem("Play for ever", 0)
        self.loop.addItem("Play once", 1)
        self.loop.addItem("Play three times", 3)
        form.addRow("Repeat", self.loop)
        self.fade = QCheckBox("Fade to black at the end")
        form.addRow(self.fade)
        self.count = QLabel(safetext.plain(""))
        form.addRow(self.count)
        self.start.valueChanged.connect(self._count)
        self.end.valueChanged.connect(self._count)
        self.fps.valueChanged.connect(self._count)
        box = QDialogButtonBox()
        self.go = box.addButton("Make the GIF…", QDialogButtonBox.AcceptRole)
        box.addButton(QDialogButtonBox.Close)
        self.go.clicked.connect(self.make)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._preset()

    def _preset(self):
        spec = gif.PRESETS[self.preset.currentData()]
        self.fps.setValue(spec["fps"])
        self.max_width_box.setValue(spec["max_width"])
        self._count()

    def frames_wanted(self) -> int:
        return int(max(0, self.end.value() - self.start.value()) / 10 * self.fps.value()) + 1

    def _count(self):
        n = self.frames_wanted()
        self.count.setText(f"About {n} pictures" + ("" if n <= gif.MAX_FRAMES else f" (more than the limit of {gif.MAX_FRAMES}: shorten it or lower the speed)"))
        self.go.setEnabled(0 < n <= gif.MAX_FRAMES and self.end.value() > self.start.value())

    def settings(self) -> dict:
        return {"start": int(self.start.value() * mf.TICKS / 10), "end": int(self.end.value() * mf.TICKS / 10), "fps": self.fps.value(),
                "preset": self.preset.currentData(), "max_width": self.max_width_box.value(), "loop": int(self.loop.currentData()),
                "fade": 6 if self.fade.isChecked() else 0}

    def make(self):
        self.message = self.ctl.clip_gif(self.cid, self.settings(), self)
        if self.message:
            self.accept()
