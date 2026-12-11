"""Captures that wait for a time: one at a set time, and a picture every few seconds (a time-lapse).

What to capture is chosen first (an area, the whole screen or a window: kept as a rectangle on the desktop, a window by its handle, as "the same as last
time" keeps it). Then a dialog asks when, or how often. The waiting is a small always-on-top bar, kept out of the pictures, with a Cancel (or Stop) button.
Everything here takes its clock from the controller (an epoch time in seconds), so tests never sleep; the picture itself goes through the controller
(`finish` for the one at a set time, a library capture of its own for each picture of a time-lapse).

Nothing here touches the network or the person's windows other than its own bar.
"""
from __future__ import annotations

import datetime as _dt
from typing import Callable, List, Optional

from PySide6.QtCore import QDateTime, QPoint, QRect, Qt, QTime, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QDateTimeEdit, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QRadioButton, QSpinBox, QTimeEdit, QVBoxLayout, QWidget)

import capture
from notelabel import Note
import safetext

TIMED_MODES = ("scheduled", "interval")
TAG = "time-lapse"
MAX_AHEAD_DAYS = 7  # a capture at a set time is at most this far away
LATE_GRACE = 60.0  # seconds: a capture later than this (the computer slept, or was busy) is not taken
MIN_SECONDS, MAX_SECONDS = 1, 3600  # the gap between two pictures of a time-lapse
MAX_PICTURES = 500
MAX_MINUTES = 480
MIN_FREE_TO_START = 300 * 1024 * 1024  # as a recording and a video: not started on a drive with less free space than this ...
MIN_FREE_TO_GO_ON = 100 * 1024 * 1024  # ... and a time-lapse that finds less than this stops, keeping what it has
TICK_MS = 500
VIDEO_SECONDS_EACH = 0.5  # a time-lapse video shows each picture for this long (the shortest the video code allows)
BAR_STYLE = "QWidget{background:#1f242c;color:#e6e8ec;} QPushButton{padding:4px 12px;}"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ---- the time, as plain functions ----
def resolve_time_of_day(now: float, hour: int, minute: int) -> float:
    """The next time the clock reads hour:minute: today when that is still ahead, otherwise tomorrow."""
    n = _dt.datetime.fromtimestamp(now)
    t = n.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if t.timestamp() <= now:
        t = (t + _dt.timedelta(days=1)).replace(hour=hour, minute=minute)
    return t.timestamp()


def check_when(now: float, when: float) -> str:
    """"" when `when` is a time a capture can be set for, otherwise why not."""
    if when <= now:
        return "That time has already passed."
    if when > now + MAX_AHEAD_DAYS * 86400:
        return f"Choose a time within the next {MAX_AHEAD_DAYS} days."
    return ""


def when_text(now: float, when: float) -> str:
    """"14:30", "14:30 tomorrow" or "14:30 on Mon 7 Dec" (the day is named only when it is not today)."""
    w = _dt.datetime.fromtimestamp(when)
    days = (w.date() - _dt.datetime.fromtimestamp(now).date()).days
    clock = f"{w.hour:02d}:{w.minute:02d}"
    if days <= 0:
        return clock
    if days == 1:
        return clock + " tomorrow"
    return f"{clock} on {DAYS[w.weekday()]} {w.day} {MONTHS[w.month - 1]}"


def left_text(seconds: float) -> str:
    s = max(0, int(seconds + 0.999))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f"{h} h {m} min"
    if m:
        return f"{m} min {s} s"
    return f"{s} s"


def pictures_planned(seconds: int, minutes: int) -> int:
    """How many pictures a time-lapse of `minutes` takes with `seconds` between them (the first is taken at once)."""
    return int(minutes * 60 // max(1, seconds)) + 1


def is_minimized(ctl, hwnd: int) -> bool:
    """A window that is not in the list of open windows but still exists, minimized (the list leaves such windows out): not the same as closed."""
    try:
        r = ctl._window_rect(int(hwnd))
    except Exception:
        return False
    return r is not None and r.isEmpty()


def resolve_target(target: dict, windows: Callable, own=()):
    """(rectangle on the desktop, window handle (0 for none), whether the window is gone) for a target chosen earlier. A window is found by its
    handle wherever it is now (and the same part inside it, when only a part was chosen); one that is gone is never replaced by whatever is on its spot."""
    rect = QRect(target["rect"])
    hwnd = int(target.get("hwnd") or 0)
    if target.get("mode") == "window" and hwnd:
        found = next((w for w in windows(own) if w.hwnd == hwnd), None)
        if found is None:
            return rect, hwnd, True
        rect = QRect(found.rect)
        if target.get("inside"):  # (the same part, when the window still has the size it had)
            rect = capture.part_of_window(found.rect, target["inside"])
    return rect, hwnd, False


# ---- the dialogs ----
class TargetDialog(QDialog):
    """What to capture: the same three choices as the Area, Whole screen and A window ways (the picker comes next where one is needed)."""

    CHOICES = (("region", "An area of the screen"), ("screen", "The whole screen"), ("window", "A window"))

    def __init__(self, title: str = "What to capture", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("What do you want to capture? You pick the area or the window next.")))
        self.radios = {}
        for key, text in self.CHOICES:
            r = QRadioButton(text)
            self.radios[key] = r
            lay.addWidget(r)
        self.radios["region"].setChecked(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def mode(self) -> str:
        return next(k for k, r in self.radios.items() if r.isChecked())


class WhenDialog(QDialog):
    """When to take it: a time of day (today, or tomorrow when it has passed), or a date and time up to seven days ahead."""

    def __init__(self, now: float, parent=None):
        super().__init__(parent)
        self.now = now
        self.setWindowTitle("Capture at a set time")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("When should Sidenote take the picture? It must be running, and the computer awake, at that time.")))
        self.by_clock = QRadioButton("At a time of day")
        self.by_date = QRadioButton("On a date and time")
        self.by_clock.setChecked(True)
        self.clock = QTimeEdit()
        self.clock.setDisplayFormat("HH:mm")
        soon = _dt.datetime.fromtimestamp(now) + _dt.timedelta(minutes=5)
        self.clock.setTime(QTime(soon.hour, soon.minute))
        self.stamp = QDateTimeEdit()
        self.stamp.setDisplayFormat("ddd d MMM yyyy  HH:mm")
        self.stamp.setCalendarPopup(True)
        self.stamp.setMinimumDateTime(QDateTime.fromSecsSinceEpoch(int(now)))
        self.stamp.setMaximumDateTime(QDateTime.fromSecsSinceEpoch(int(now + MAX_AHEAD_DAYS * 86400)))
        self.stamp.setDateTime(QDateTime.fromSecsSinceEpoch(int(now) + 300))
        for r, w in ((self.by_clock, self.clock), (self.by_date, self.stamp)):
            row = QHBoxLayout()
            row.addWidget(r, 1)
            row.addWidget(w)
            lay.addLayout(row)
        self.note = Note("")
        lay.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        for w in (self.by_clock, self.by_date):
            w.toggled.connect(lambda _c: self._check())
        self.clock.timeChanged.connect(lambda _t: self._check())
        self.stamp.dateTimeChanged.connect(lambda _t: self._check())
        self._check()

    def when(self) -> float:
        """The chosen time as an epoch time."""
        if self.by_clock.isChecked():
            t = self.clock.time()
            return resolve_time_of_day(self.now, t.hour(), t.minute())
        d = self.stamp.dateTime()
        return float(d.toSecsSinceEpoch() - d.time().second())  # (whole minutes)

    def problem(self) -> str:
        return check_when(self.now, self.when())

    def _check(self):
        why = self.problem()
        self.note.say(why or "The picture will be taken at " + when_text(self.now, self.when()) + ".", bool(why))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not why)
        self.clock.setEnabled(self.by_clock.isChecked())
        self.stamp.setEnabled(self.by_date.isChecked())


class IntervalDialog(QDialog):
    """How often, and until when: a number of pictures (up to 500) or a number of minutes (up to 480)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Capture every few seconds")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("Each picture is kept as a capture of its own, tagged “" + TAG + "”. No editor opens for them.")))
        self.seconds = QSpinBox()
        self.seconds.setRange(MIN_SECONDS, MAX_SECONDS)
        self.seconds.setValue(10)
        self.seconds.setSuffix(" seconds")
        row = QHBoxLayout()
        row.addWidget(QLabel(safetext.plain("Take a picture every")), 1)
        row.addWidget(self.seconds)
        lay.addLayout(row)
        self.by_count = QRadioButton("Stop after this many pictures")
        self.by_minutes = QRadioButton("Stop after this many minutes")
        self.by_count.setChecked(True)
        self.count = QSpinBox()
        self.count.setRange(1, MAX_PICTURES)
        self.count.setValue(30)
        self.minutes = QSpinBox()
        self.minutes.setRange(1, MAX_MINUTES)
        self.minutes.setValue(10)
        self.minutes.setSuffix(" minutes")
        for r, w in ((self.by_count, self.count), (self.by_minutes, self.minutes)):
            row = QHBoxLayout()
            row.addWidget(r, 1)
            row.addWidget(w)
            lay.addLayout(row)
        self.video = QCheckBox("Make a video from them")
        lay.addWidget(self.video)
        self.note = Note("")
        lay.addWidget(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        for w in (self.seconds, self.count, self.minutes):
            w.valueChanged.connect(lambda _v: self._check())
        for w in (self.by_count, self.by_minutes):
            w.toggled.connect(lambda _c: self._check())
        self._check()

    def planned(self) -> int:
        if self.by_count.isChecked():
            return self.count.value()
        return pictures_planned(self.seconds.value(), self.minutes.value())

    def problem(self) -> str:
        if self.planned() > MAX_PICTURES:
            return f"That would be more than {MAX_PICTURES} pictures. Choose a longer gap or fewer minutes."
        return ""

    def values(self) -> dict:
        """{"seconds", "count" (0 when it stops by time), "minutes" (0 when it stops by count), "video"}."""
        by_count = self.by_count.isChecked()
        return {"seconds": self.seconds.value(), "count": self.count.value() if by_count else 0,
                "minutes": 0 if by_count else self.minutes.value(), "video": self.video.isChecked()}

    def _check(self):
        why = self.problem()
        self.note.say(why or f"About {self.planned()} picture(s).", bool(why))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not why)
        self.count.setEnabled(self.by_count.isChecked())
        self.minutes.setEnabled(self.by_minutes.isChecked())


def ask_target() -> Optional[str]:
    dlg = TargetDialog()
    return dlg.mode() if dlg.exec() == QDialog.Accepted else None


def ask_when(now: float) -> Optional[float]:
    dlg = WhenDialog(now)
    return dlg.when() if dlg.exec() == QDialog.Accepted else None


def ask_interval() -> Optional[dict]:
    dlg = IntervalDialog()
    return dlg.values() if dlg.exec() == QDialog.Accepted else None


# ---- the bar ----
class TimedBar(QWidget):
    """A small window on top of everything, kept out of the pictures (capture.hide_from_capture): what is waiting, the time left or the count, and a button."""

    def __init__(self, on_press: Callable, button: str = "Cancel"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setStyleSheet(BAR_STYLE)
        self.note = ""  # appended to the first line (a warning that should stay on the bar)
        self.title = ""
        lay = QHBoxLayout(self)
        words = QVBoxLayout()
        self.label = QLabel(safetext.plain(""))
        self.detail = QLabel(safetext.plain(""))
        words.addWidget(self.label)
        words.addWidget(self.detail)
        lay.addLayout(words, 1)
        self.button = QPushButton(button)
        self.button.clicked.connect(lambda _=False: on_press())
        lay.addWidget(self.button)

    def say(self, title: Optional[str] = None, detail: Optional[str] = None):
        if title is not None:
            self.title = title
        self.label.setText(safetext.plain(self.title + self.note))
        if detail is not None:
            self.detail.setText(detail)

    def place(self):
        """Top center of the main screen."""
        self.adjustSize()
        screens = capture.screens_logical()
        if screens:
            r = screens[0][0]
            self.move(r.x() + (r.width() - self.width()) // 2, r.y() + 8)


class _Job:
    """What the two kinds share: the bar, the timer, the controller's clock and the way out. `ctl.timed` is the one job that exists."""

    def __init__(self, ctl, target: dict, preset: Optional[dict] = None):
        self.ctl, self.target, self.preset = ctl, target, preset
        self.over = False
        self.bar: Optional[TimedBar] = None
        self.timer = QTimer()
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)

    def _own(self) -> set:
        return self.ctl._own_window_ids()  # (the Editor window the open captures are pages of)

    def _show_bar(self, button: str):
        self.bar = TimedBar(self.cancel, button)
        self.bar.say(self.bar_title(), self.bar_detail(self.ctl._clock()))
        self.bar.place()
        self.bar.show()
        try:
            hidden = self.ctl._protect(int(self.bar.winId()))
        except Exception:
            hidden = False
        if not hidden:  # an older Windows cannot keep the bar out of the pictures: the person is told, and can move the bar
            self.bar.note = " (this bar may show in the pictures)"
            self.bar.say()

    def _close_bar(self):
        self.timer.stop()
        if self.bar is not None:
            self.bar.close()
            self.bar.deleteLater()
            self.bar = None

    def _release(self):
        """The job is over: its bar and timer are gone and the controller may start another."""
        self.over = True
        self._close_bar()
        if self.ctl.timed is self:
            self.ctl.timed = None
        self.ctl.set_tray_tip("")

    # (what each kind says and does)
    def bar_title(self) -> str:
        return ""

    def bar_detail(self, now: float) -> str:
        return ""

    def tick(self):
        pass

    def cancel(self, quiet: bool = False):
        pass


class ScheduledJob(_Job):
    """One picture, taken when the clock reaches `when` (an epoch time). Later than a minute (the computer slept): not taken, and said so."""

    def __init__(self, ctl, target: dict, when: float, preset: Optional[dict] = None):
        super().__init__(ctl, target, preset)
        self.when = when
        self.text = when_text(ctl._clock(), when)

    def bar_title(self) -> str:
        return "Capturing at " + self.text

    def bar_detail(self, now: float) -> str:
        return "Time left: " + left_text(self.when - now)

    def start(self):
        self.ctl.timed = self
        self._show_bar("Cancel")
        self.ctl.set_tray_tip("Sidenote: capturing at " + self.text)
        self.timer.start()

    def tick(self):
        if self.over:
            return
        now = self.ctl._clock()
        if now < self.when:
            if self.bar is not None:
                self.bar.say(detail=self.bar_detail(now))
            return
        if now - self.when > LATE_GRACE:
            self._release()
            self.ctl.say_timed(f"The computer was asleep or busy at {self.text}, so that capture was not taken.", True)
            return
        if self.ctl._busy or QApplication.activeModalWidget() is not None:  # another capture or a dialog is in the way: tried again at the next tick
            return
        self._close_bar()  # (the bar is not in the picture, whether or not Windows could keep it out)
        gone = self.ctl.hide_own_windows()
        self.ctl.after_hidden(lambda: self._take(gone))

    def _take(self, gone):
        if self.over:  # canceled (Quit) in the moment the windows were going
            return
        ctl = self.ctl
        why = ""
        rect, hwnd, closed = resolve_target(self.target, ctl._windows, self._own())
        img = None
        if closed:
            why = ("The window to capture is minimized, so nothing was captured." if is_minimized(ctl, hwnd)
                   else "The window to capture is not open any more, so nothing was captured.")
        else:
            try:
                img = ctl._grab_rect(rect)
            except Exception as e:
                why = "The screen could not be captured: " + str(e)
            else:
                if img.isNull():
                    why = "The screen could not be captured."
        if why:
            self._release()
            ctl.bring_back(gone)
            ctl.say_timed(why, True)
            return
        ctl._pending_cursor = ctl._read_cursor(rect) if ctl.settings.get("capture_cursor") else None  # (a mark of its own on the picture, see finish)
        ctl._source = ctl._app_name(hwnd) if hwnd else ""
        ctl.last_capture = {"mode": self.target["mode"], "rect": QRect(rect), "hwnd": hwnd, **({"inside": self.target["inside"]} if self.target.get("inside") else {})}
        ctl._preset = self.preset
        self._release()
        ctl.finish(img, QPoint(0, 0))

    def cancel(self, quiet: bool = False):
        if self.over:
            return
        self._release()
        if not quiet:
            self.ctl.say_timed("The timed capture was canceled.")


class IntervalJob(_Job):
    """A picture every `seconds` seconds until `count` pictures are taken or `minutes` minutes have passed. Each one is a capture of its own in the library
    (tagged "time-lapse"), kept at once and let go of: no editor opens and no picture stays in memory."""

    def __init__(self, ctl, target: dict, seconds: int, count: int = 0, minutes: int = 0, video: bool = False, preset: Optional[dict] = None):
        super().__init__(ctl, target, preset)
        self.seconds = min(max(int(seconds), MIN_SECONDS), MAX_SECONDS)
        self.count = min(max(int(count), 0), MAX_PICTURES)
        self.minutes = min(max(int(minutes), 0), MAX_MINUTES)
        if not self.count and not self.minutes:
            self.count = 1
        self.video = bool(video)
        self.ids: List[str] = []
        self.gone: list = []
        self.started = 0.0
        self.next = 0.0

    def bar_title(self) -> str:
        n = len(self.ids)
        return f"Time-lapse: {n} of {self.count} pictures" if self.count else f"Time-lapse: {n} pictures"

    def bar_detail(self, now: float) -> str:
        if self.minutes:
            return f"Every {self.seconds} s. Time left: " + left_text(self.started + self.minutes * 60 - now)
        return f"Every {self.seconds} s"

    @staticmethod
    def _folder() -> str:
        import store

        return store.captures_dir()

    def start(self) -> bool:
        """False (and the person told) when the drive has too little room."""
        ctl = self.ctl
        if ctl._disk_free(self._folder()) < MIN_FREE_TO_START:
            safetext.plain_message(None, QMessageBox.Warning, "Sidenote", "There is not enough free space on the drive the captures are kept on (at least 300 MB are needed). Free some space first.")
            return False
        ctl.timed = self
        self.gone = ctl.hide_own_windows()
        self.started = self.next = ctl._clock()
        self._show_bar("Stop")
        ctl.set_tray_tip("Sidenote: time-lapse running")
        ctl.after_hidden(self._begin)
        return True

    def _begin(self):
        if self.over:
            return
        self.timer.start()
        self.tick()

    def tick(self):
        if self.over:
            return
        ctl = self.ctl
        now = ctl._clock()
        if self.minutes and now - self.started >= self.minutes * 60:
            self._end("")
            return
        if now < self.next:
            if self.bar is not None:
                self.bar.say(detail=self.bar_detail(now))
            return
        if ctl._busy or QApplication.activeModalWidget() is not None:  # another capture's picker or a dialog is in the way: tried again at the next tick
            return
        if ctl._disk_free(self._folder()) < MIN_FREE_TO_GO_ON:
            self._end("the drive is almost full.", True)
            return
        rect, hwnd, closed = resolve_target(self.target, ctl._windows, self._own())
        if closed:
            if is_minimized(ctl, hwnd):  # (only out of sight for now: no picture this time, the time-lapse goes on)
                self.next = now + self.seconds if self.next + self.seconds <= now else self.next + self.seconds
                return
            self._end("the window was closed.", True)
            return
        try:
            img = ctl._grab_rect(rect)
        except Exception as e:
            self._end("the screen could not be captured: " + str(e), True)
            return
        if img.isNull():
            self._end("the screen could not be captured.", True)
            return
        from presets import effect_calls

        doc, err = ctl.new_timed_document(img, ctl._app_name(hwnd) if hwnd else "", f"Time-lapse {len(self.ids) + 1}",
                                          effect_calls(self.preset) if self.preset else (), [TAG], ctl.pointer_mark(rect, img.size()))
        img = None
        if err:  # (the picture is not in the library: it is not counted)
            self._end("the picture could not be kept: " + err, True)
            return
        self.ids.append(doc.id)
        doc = None  # (nothing of the picture stays in memory)
        self.next = now + self.seconds if self.next + self.seconds <= now else self.next + self.seconds  # (behind after a sleep: a whole gap, not a burst)
        if self.bar is not None:
            self.bar.say(self.bar_title(), self.bar_detail(now))
        ctl.set_tray_tip(f"Sidenote: time-lapse, {len(self.ids)} picture(s)")
        if len(self.ids) >= (self.count or MAX_PICTURES):
            self._end("")

    def cancel(self, quiet: bool = False):
        """Stop and keep what was taken (the Stop button; Quit, with no words and no question)."""
        if not self.over:
            self._end("", quiet=quiet, stopped=True)

    def _end(self, why: str, problem: bool = False, quiet: bool = False, stopped: bool = False):
        ctl = self.ctl
        self._release()
        n = len(self.ids)
        kept = f"{n} picture(s) taken and kept." if n else "No picture was taken."
        if problem:
            text = f"The time-lapse stopped because {why} {kept}"
        elif stopped:
            text = f"The time-lapse was stopped. {kept}"
        else:
            text = f"The time-lapse is finished. {kept}"
        ctl.bring_back(self.gone)
        if quiet:
            return
        ctl.say_timed(text, problem)
        if not n:
            return
        ctl.show_timelapse(self.ids)
        if self.video:
            from export import MAX_VIDEO_PICTURES

            ids = self.ids
            if len(ids) > MAX_VIDEO_PICTURES:
                ctl.say_timed(f"A video can have at most {MAX_VIDEO_PICTURES} pictures, so it is made from the first {MAX_VIDEO_PICTURES}.")
                ids = ids[:MAX_VIDEO_PICTURES]
            ctl.make_video(ids, VIDEO_SECONDS_EACH, 0.0, 15, "Time-lapse")
