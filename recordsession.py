"""One screen recording as the program runs it: the recorder (recorder.py), its bar, and the guard that keeps Sidenote's own windows out of the
picture.

Every window Sidenote has open (the Library, an editor, a dialog, the tray menu, a message box) is asked to stay out of screen captures
(capture.hide_from_capture) for as long as the recording runs: the ones open at the start at once, any window shown later the moment it is shown
(an event filter on the application) and, as a second line, every 400 ms. When the recording ends each one is given back (capture.show_in_capture).
The bar is out of the picture before the first picture is taken, and if Windows will not do that for it a note on the bar says so.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

import capture
import recorder
import recordink


class RecordSession(QObject):
    """`finished(clip_id, note)` is emitted when the recording is over, the file is closed and every window is back in screen captures."""

    finished = Signal(str, str)

    def __init__(self, settings: "recorder.RecordSettings", protect: Callable = capture.hide_from_capture,
                 unprotect: Callable = capture.show_in_capture, grab_rect: Callable = capture.grab_rect, cursor: Callable = capture.cursor_image,
                 audio_factory: Optional[Callable] = None, clock: Callable[[], float] = time.monotonic, make_timers: bool = True,
                 camera_factory: Optional[Callable] = None, buttons: Optional[Callable] = None, pointer: Callable = capture.pointer_position,
                 own_windows: Optional[Callable] = None, follow: Optional[Callable] = None):
        super().__init__()
        self._protect, self._unprotect = protect, unprotect
        # (the program's real windows are only walked when the real protection is used: a test's made-up protection never reaches Windows)
        self._own_windows = own_windows if own_windows is not None else (capture.own_windows if protect is capture.hide_from_capture else (lambda: []))
        self.unhidden = 0  # windows that Windows would not keep out of the picture
        self._native_dialogs_before: Optional[bool] = None
        self._clock = clock
        self.rec = recorder.Recorder(settings, grab_rect=grab_rect, cursor=cursor, audio_factory=audio_factory, clock=clock, make_timers=make_timers,
                                     pointer=pointer, buttons=buttons, camera_factory=camera_factory, follow=follow)
        self.bar = recorder.RecordBar(self.rec)
        self.bar.draw_toggled.connect(self.set_drawing)
        self.overlay: Optional[recordink.InkOverlay] = None
        self.palette: Optional[recordink.InkPalette] = None
        self.shielded: dict = {}  # window handle -> the widget (kept so a window that closed is not asked about again)
        self.bar_hidden = False
        self._bar_handle = 0  # the bar's window handle when it was kept out of the picture (a window that is made again is not the same one)
        self.guard = QTimer(self)
        self.guard.setInterval(400)
        self.guard.timeout.connect(self.shield_all)
        self.rec.finished.connect(self._done)
        self.rec.state_changed.connect(self._state_changed)

    # ---- starting and stopping ----
    def start(self) -> str:
        """Begins (countdown, then recording). Returns "" or the reason it could not start; nothing is left running or open when it fails."""
        try:
            self.bar.place_near(self.rec.s.region)
            self.bar.show()
            self.bar_hidden = self._shield(self.bar, track=False)
            self._bar_handle = int(self.bar.winId())
            if not self.bar_hidden:
                self.bar.note = " (this bar may show in the recording)"
            app = QApplication.instance()
            app.installEventFilter(self)
            # A file dialog of Windows is not one of Qt's windows (nothing here would see it open); while recording, Qt draws its own, which the
            # shield below sees like any other window. The windows of the program that are not Qt's are looked for as well.
            self._native_dialogs_before = app.testAttribute(Qt.AA_DontUseNativeDialogs)
            app.setAttribute(Qt.AA_DontUseNativeDialogs, True)
            self.shield_all()
            self.guard.start()
            self.rec.begin()
            if self.rec.state == "done":  # it could not start at once (no count-down, and an input would not open): that is a failed start, with its reason
                raise OSError(self.rec.fail_note or self.rec.note or "The recording could not start.")  # (the note: a window that was closed or minimized in the very first beat)
        except BaseException as e:
            try:
                self.rec.stop()  # (a recorder that began before the failure must not keep the microphone or the camera open)
            except Exception:
                pass
            self._teardown()
            return str(e) or type(e).__name__
        return ""

    def stop(self):
        self.rec.stop()

    def _state_changed(self, state: str):
        """The pen is put away the instant Stop is pressed, not when the file has been saved: the save can take minutes on a slow disk, and the see-through
        window over the area would take every click for all of that time. (The recorder stops taking pictures before it says "stopping", so nothing that
        was drawn is lost.)"""
        if state == "stopping" and (self.overlay is not None or self.palette is not None):
            self.set_drawing(False)

    # ---- drawing on the screen ----
    @property
    def drawing(self) -> bool:
        return self.overlay is not None and self.overlay.isVisible()

    def set_drawing(self, on: bool):
        """Draw mode: a see-through window over the recorded area takes the pen and a palette shows the tools; ending it clears the marks. Both
        windows are asked to stay out of the picture BEFORE they are shown (the marks are painted into the pictures by the recorder itself)."""
        ink = self.rec.ink
        if ink is None or self.rec.follow is not None:  # (a recording of one window follows it: marks drawn on the screen would stay where the window was)
            return
        if on and not self.drawing:
            self.overlay = recordink.InkOverlay(ink, self.rec.s.region, self._clock)
            self.palette = recordink.InkPalette(ink, self.overlay)
            self.overlay.done.connect(lambda: self.bar.draw.setChecked(False))
            self.palette.stopped.connect(lambda: self.bar.draw.setChecked(False))
            for w in (self.overlay, self.palette):
                w.winId()  # (the window's handle exists now, so it can be kept out of the picture before it is shown)
                self._shield(w)
            self.palette.place_below(self.bar)
            self.overlay.show()
            self.palette.show()
            self.overlay.raise_()
            self.palette.raise_()
            self.bar.raise_()  # (the bar stays above the drawing: a recorded area that includes it must not make Pause and Stop draw marks instead)
            self.overlay.activateWindow()
            self.overlay.setFocus()
        elif not on:
            ink.clear()
            for w in (self.overlay, self.palette):
                if w is not None:
                    w.close()
                    w.deleteLater()
            self.overlay = self.palette = None
            if self.bar.draw.isChecked():
                self.bar.draw.setChecked(False)

    # ---- keeping Sidenote's own windows out of the picture ----
    def _shield(self, w: QWidget, track: bool = True) -> bool:
        try:
            handle = int(w.winId())
            ok = bool(self._protect(handle))
        except Exception:
            return False
        if ok and track:
            self.shielded[handle] = w
        elif not ok and track:
            self._say_not_hidden()
        return ok

    def _say_not_hidden(self):
        """A window that Windows would not keep out of the picture (an old Windows, or a window of a kind it cannot): said once, on the bar."""
        self.unhidden += 1
        if self.unhidden == 1 and self.bar_hidden and "may show in the recording" not in self.bar.note:
            self.bar.note += " (a window of Sidenote's could not be kept out of the picture and may show in the recording)"

    def shield_all(self):
        if self.bar_hidden and int(self.bar.winId()) != self._bar_handle:  # (the bar's native window was made again: the new one is kept out too)
            self.bar_hidden = self._shield(self.bar, track=False)
            self._bar_handle = int(self.bar.winId())
        for w in QApplication.topLevelWidgets():
            if w is not self.bar and w.isVisible() and int(w.winId()) not in self.shielded:
                self._shield(w)
        try:
            handles = self._own_windows()
        except Exception:
            handles = []
        bar_handle = int(self.bar.winId())
        for h in handles:  # the windows that are not Qt's (a Windows file dialog, the printing dialog ...)
            if h in self.shielded or h == bar_handle:
                continue
            try:
                ok = bool(self._protect(h))
            except Exception:
                ok = False
            if ok:
                self.shielded[h] = None
            else:
                self._say_not_hidden()
                self.shielded[h] = None  # (not asked again every beat)

    def eventFilter(self, obj, ev):  # a window shown from now on is shielded at once, not at the next beat of the guard
        if ev.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow() and obj is not self.bar:
            try:
                if int(obj.winId()) not in self.shielded:
                    self._shield(obj)
            except Exception:
                pass
        return False

    def _done(self, cid: str, note: str):
        self._teardown()
        self.finished.emit(cid, note)

    def _teardown(self):
        self.guard.stop()
        if self.overlay is not None or self.palette is not None:
            self.set_drawing(False)
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
            if self._native_dialogs_before is not None:
                app.setAttribute(Qt.AA_DontUseNativeDialogs, self._native_dialogs_before)
                self._native_dialogs_before = None
        for handle in list(self.shielded):
            try:
                self._unprotect(handle)
            except Exception:
                pass
        self.shielded.clear()
        self.bar.beat.stop()
        self.bar.close()
        self.bar.deleteLater()
