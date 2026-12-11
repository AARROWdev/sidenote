"""The small window of the scanner and camera way: look for devices, choose one (and a resolution and color or gray for a scanner), scan.

Everything that talks to a device runs on a thread (scanjob.py): the window stays alive, and Cancel always works at once. The picture comes
out as `image` (a QImage) when the window is accepted; nothing is kept as a file.
"""
from __future__ import annotations

import time
from typing import Callable, List, Optional

from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QComboBox, QDialog, QFormLayout, QHBoxLayout, QPushButton, QVBoxLayout

import scanjob
import scanner
import wia
from notelabel import Note

LOOK_STUCK_S = 20  # a list that has not come back in this long
COOLOFF_MS = 30000  # after a scan was given up the stuck thread may still hold the device: Scan is offered again after this long
SCAN_STUCK_S = 120  # a scan that has shown no sign of life in this long (a slow scanner still calls back while it works)


class ScannerDialog(QDialog):
    def __init__(self, parent=None, list_work: Callable = scanner.list_work, scan_work: Callable = scanner.scan_work,
                 clock: Callable[[], float] = time.monotonic, look_stuck_s: float = LOOK_STUCK_S, scan_stuck_s: float = SCAN_STUCK_S,
                 cooloff_ms: int = COOLOFF_MS):
        super().__init__(parent)
        self.setWindowTitle("From a scanner or camera")
        self._list_work, self._scan_work, self._clock = list_work, scan_work, clock
        self._look_stuck_s, self._scan_stuck_s = look_stuck_s, scan_stuck_s
        self.image: Optional[QImage] = None
        self.devices: List[wia.Device] = []
        self.state = "idle"  # idle, looking, ready, scanning
        self._job: Optional[scanjob.Job] = None
        self._closing = False
        self.looked = False  # the list of devices has come back at least once (the window is then ready, or has said why not)
        self._cooling = False
        self._cool = QTimer(self)
        self._cool.setSingleShot(True)
        self._cool.setInterval(cooloff_ms)
        self._cool.timeout.connect(self._cooled)
        form = QFormLayout()
        self.device = QComboBox()
        self.device.setAccessibleName("Scanner or camera")
        self.device.currentIndexChanged.connect(self._device_changed)
        form.addRow("Scanner or camera", self.device)
        self.resolution = QComboBox()
        self.resolution.setAccessibleName("Resolution")
        for dpi in scanner.DPI_CHOICES:
            self.resolution.addItem(f"{dpi} dpi", dpi)
        self.resolution.setCurrentIndex(self.resolution.findData(scanner.DEFAULT_DPI))
        form.addRow("Resolution", self.resolution)
        self.color = QComboBox()
        self.color.setAccessibleName("Color")
        for key, text in scanner.COLOR_CHOICES:
            self.color.addItem(text, key == "color")
        form.addRow("Color", self.color)
        self.msg = Note("")
        self.msg.setAccessibleName("Status")
        self.scan_button = QPushButton("Scan")
        self.scan_button.setDefault(True)
        self.scan_button.clicked.connect(self.scan)
        self.again_button = QPushButton("Look again")
        self.again_button.clicked.connect(self.look)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel_clicked)
        row = QHBoxLayout()
        row.addWidget(self.again_button)
        row.addStretch(1)
        row.addWidget(self.scan_button)
        row.addWidget(self.cancel_button)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.msg)
        lay.addLayout(row)
        self.timer = QTimer(self)  # (watches for a device that stopped answering)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._watch)
        self._set_state("idle")

    # ---- what the window offers now ----
    def showEvent(self, e):
        super().showEvent(e)
        if self.state == "idle" and self._job is None:
            QTimer.singleShot(0, self.look)

    def choice(self):
        """(device id, dpi, color) for the scan, or None when it cannot be asked for now."""
        i = self.device.currentIndex()
        if self.state != "ready" or i < 0 or i >= len(self.devices):
            return None
        d = self.devices[i]
        dpi, color = self.resolution.currentData(), self.color.currentData()
        if d.kind == "camera":
            dpi, color = scanner.DEFAULT_DPI, True  # (a camera is asked for neither)
        return (d.id, dpi, color) if scanner.valid_choice(d.id, dpi, color) else None

    def _set_state(self, state: str):
        self.state = state
        busy = state in ("looking", "scanning")
        self.device.setEnabled(state == "ready" and bool(self.devices))
        camera = self._current_kind() == "camera"
        self.resolution.setEnabled(state == "ready" and not camera)
        self.color.setEnabled(state == "ready" and not camera)
        self.scan_button.setEnabled(state == "ready" and bool(self.devices) and not self._cooling)
        self.scan_button.setText("Get the newest picture" if camera else "Scan")
        self.again_button.setEnabled(not busy)
        self.cancel_button.setText("Cancel" if busy else "Close")

    def _current_kind(self) -> str:
        i = self.device.currentIndex()
        return self.devices[i].kind if 0 <= i < len(self.devices) else ""

    def _device_changed(self, _i):
        if self.state == "ready":
            self._set_state("ready")

    # ---- looking for devices ----
    def look(self):
        if self._job is not None and self._job.running:
            return
        self.devices = []
        self.device.clear()
        self.msg.say("Looking for scanners and cameras…")
        self._set_state("looking")
        self._begin(scanjob.Job(self._list_work, self._look_stuck_s, self._clock), self._listed)

    def _begin(self, job: "scanjob.Job", slot):
        self._job = job
        job.done.connect(slot)
        self.timer.start()
        job.start()

    def _listed(self, ok: bool, value, why: str):
        if self._closing:
            return
        self.looked = True
        self._end_job()
        if not ok:
            self.msg.say(why or wia.NO_DEVICE, why != scanjob.CANCELLED)
            self._set_state("idle")
            return
        self.devices = list(value or [])
        if not self.devices:
            self.msg.say(wia.NO_DEVICE, True)
            self._set_state("idle")
            return
        for d in self.devices:
            self.device.addItem(f"{d.name} ({'camera' if d.kind == 'camera' else 'scanner'})", d.id)
        self.device.setCurrentIndex(0)
        self.msg.say("")
        self._set_state("ready")

    # ---- scanning ----
    def scan(self):
        got = self.choice()
        if got is None:
            return
        self.msg.say("Getting the picture… A scan can take a minute. Press Cancel to stop.")
        self._set_state("scanning")
        self._begin(scanjob.Job(self._scan_work(*got), self._scan_stuck_s, self._clock), self._scanned)

    def _scanned(self, ok: bool, value, why: str):
        if self._closing:
            return
        self._end_job()
        if not ok or not isinstance(value, QImage) or value.isNull():
            gave_up = why == scanjob.DID_NOT_ANSWER
            self._cooling = gave_up  # (the stuck thread still holds the device: a second try at once would only say "another program is using it")
            if gave_up:
                self._cool.start()
            self.msg.say((why or "The scanner or camera did not give a picture.") + (" Wait about half a minute before pressing Scan again." if gave_up else ""), why != scanjob.CANCELLED)
            self._set_state("ready")
            return
        self.image = value
        self.accept()

    def _cooled(self):
        self._cooling = False
        if not self._closing and self.state == "ready":
            self._set_state("ready")

    def _end_job(self):
        self.timer.stop()
        job, self._job = self._job, None
        if job is not None:
            try:
                job.done.disconnect()
            except (RuntimeError, TypeError):
                pass

    def _watch(self):
        if self._job is not None:
            self._job.check()

    # ---- leaving ----
    def cancel_clicked(self):
        if self._job is not None and self._job.running:
            self._job.cancel()  # (the answer "Canceled." arrives at once, and the window stays for another try)
        else:
            self.reject()

    def done(self, result):
        """Whatever closes the window (Cancel, Escape, the close button, the picture arriving) stops the work first."""
        self._closing = True
        job = self._job
        if job is not None:
            self._end_job()
            if job.running:
                job.cancel()
        super().done(result)
