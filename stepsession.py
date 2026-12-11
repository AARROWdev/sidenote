"""A step-capture run: the bar that stays on top, the mouse hook, the pictures, and keeping each step in the library.

How a click is handled (and what that can and cannot promise):
  * the hook (its own thread) notes the click the moment it happens and, right then, asks UI Automation what is under it (on a second thread
    of its own), so the words are asked for before the program has had the click for long;
  * a moment later (the next turn of the Qt event loop, usually a few hundredths of a second) the screen is pictured. That is AFTER the click
    was delivered, so a click that closes what it clicked on (OK on a dialog, a menu item, Close) may show the screen behind it: the
    picture is "the screen just after the click", not a promise of the screen before it;
  * the step is kept in the library by a worker thread, so the clicks never wait for a disk. A picture is held in memory for about a second
    at most (longer while saves are behind).
Windows of Sidenote itself (every one that is open, a dialog or the tray menu too) are never pictured, and a click on them is not a step.
If Windows turns the click listener off (it does so, without a word, when a hook is too slow) a watchdog notices and the bar says so.
"""
from __future__ import annotations

import collections
import queue
import threading
import time
from typing import Callable, List, Optional

from PySide6.QtCore import QObject, QPoint, QRect, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

import capture
import steps
import store
import uia
import safetext

ANSWER_WAIT_MS = 900  # how long a step waits for the control's own name before it is kept with the window's title
DOUBLE_WAIT_MS = 560  # a step is kept only after this long, so a second click of a double click can still join it
MAX_IN_FLIGHT = 12  # steps waiting to be kept at once: past this, clicks are not made into steps (and the bar says so)
STUCK_MS = 2500  # a UI Automation call that has not come back after this long is given up on (a fresh thread takes the next questions)
WATCH_EVERY = 1.0  # seconds between looks at whether the hook still hears the mouse
WATCH_STRIKES = 3  # that many looks in a row where the pointer moved and the hook heard nothing: Windows has turned it off
DEAD_TEXT = "Recording stopped: Windows turned off the click listener"
MAX_EARLY = 64


class StepBar(QWidget):
    """A small window on top of everything: the count, Pause and Stop. It is kept out of the pictures (capture.hide_from_capture)."""

    def __init__(self, on_stop, on_pause):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setStyleSheet("QWidget{background:#1f242c;color:#e6e8ec;} QPushButton{padding:4px 12px;}")
        lay = QHBoxLayout(self)
        self.note = ""
        self.count = 0
        self.paused = False
        self.dead = False  # Windows turned the click listener off: nothing more is being recorded
        self.label = QLabel(safetext.plain(""))
        self.pause = QPushButton("Pause")
        self.pause.clicked.connect(on_pause)
        stop = QPushButton("Stop and keep")
        stop.clicked.connect(on_stop)
        for w in (self.label, self.pause, stop):
            lay.addWidget(w)
        self.refresh()

    def refresh(self):
        if self.dead:
            self.label.setText(safetext.plain(f"Steps: {self.count}. {DEAD_TEXT}"))
            self.label.setStyleSheet("color:#ff6b60;")
            self.pause.setEnabled(False)
            return
        state = "paused" if self.paused else "recording"
        self.label.setText(safetext.plain(f"Steps: {self.count} ({state}){self.note}"))
        self.pause.setText("Go on" if self.paused else "Pause")

    def place_top_center(self, point: QPoint):
        """Top center of the screen the first click is likely on (the one under the pointer)."""
        for r, ratio in capture.screens_logical():
            if capture.physical_rect(r, ratio).contains(point):
                self.adjustSize()
                self.move(r.x() + (r.width() - self.width()) // 2, r.y() + 8)
                return
        self.adjustSize()


def widget_rect(w: QWidget) -> QRect:
    """A window's place in physical pixels of the desktop (what the mouse hook reports clicks in)."""
    g = w.frameGeometry()
    for r, ratio in capture.screens_logical():
        if r.contains(g.center()):
            return QRect(r.x() + round((g.x() - r.x()) * ratio), r.y() + round((g.y() - r.y()) * ratio), round(g.width() * ratio),
                         round(g.height() * ratio))
    return g


class _Describer(QObject):
    """Asks UI Automation what is under each click, on a thread of its own (a stuck program must not stall the clicks).

    A question that waited longer than its deadline is not asked (its step has been kept without the words), and one that does not come back
    within STUCK_MS is given up on: the thread is left to its fate and a fresh one answers the next questions."""

    got = Signal(int, object)  # token, the answer (a uia.Described)

    def __init__(self, ask: Callable[[int, int], "uia.Described"], clock: Callable[[], float] = time.monotonic):
        super().__init__()
        self._ask = ask
        self._clock = clock
        self._lock = threading.Lock()
        self._q: Optional["queue.Queue"] = None
        self._thread: Optional[threading.Thread] = None
        self._gen = 0
        self._busy_since = 0.0
        self._closed = False
        self.restarts = 0

    def start(self):
        with self._lock:
            self._start_thread()

    def _start_thread(self):
        self._gen += 1
        self._q = queue.Queue()
        self._thread = threading.Thread(target=self._run, args=(self._gen, self._q), daemon=True, name="sidenote-uia")
        self._thread.start()

    def request(self, token: int, x: int, y: int, wait_ms: int = ANSWER_WAIT_MS + 300):
        """Thread safe and quick (the mouse hook calls it)."""
        with self._lock:
            if self._closed:
                return
            now = self._clock()
            if self._thread is not None and self._busy_since and (now - self._busy_since) * 1000 > STUCK_MS:
                self._busy_since = 0.0
                self.restarts += 1
                self._thread = None  # (the stuck one finds out when it comes back: its generation is old)
            if self._thread is None:
                self._start_thread()
            self._q.put((token, x, y, now + wait_ms / 1000))

    def close(self):
        with self._lock:
            self._closed = True
            if self._q is not None:
                self._q.put(None)

    def _run(self, gen: int, q: "queue.Queue"):
        try:
            while True:
                job = q.get()
                if job is None or gen != self._gen:
                    return
                token, x, y, deadline = job
                if self._clock() > deadline:
                    self.got.emit(token, uia.Described())  # too late to matter
                    continue
                self._busy_since = self._clock()
                try:
                    d = self._ask(x, y)
                except Exception:
                    d = uia.Described()
                if gen != self._gen:  # given up on while it was stuck: nobody wants this answer
                    return
                self._busy_since = 0.0
                self.got.emit(token, d)
        finally:
            try:
                uia.close_session()  # this thread's UI Automation objects go back before it ends
            except Exception:
                pass


class _Kept(QObject):
    done = Signal(int, str, str)  # token, the kept capture's id ("" when it could not be kept), why not


class _KeepJob(QRunnable):
    def __init__(self, token: int, step: "steps.Step", number: int, tags, color: str, reply: _Kept):
        super().__init__()
        self.token, self.step, self.number, self.tags, self.color, self.reply = token, step, number, tags, color, reply

    def run(self):
        cid, err = "", ""
        try:
            doc = steps.make_document(self.step, self.number, self.tags, self.color)
            store.save(doc)
            cid = doc.id
        except BaseException as e:
            err = str(e) or type(e).__name__
        finally:
            self.step.image = steps.QImage()  # the picture is in the library now (or is lost with the error): not held in memory any more
        self.reply.done.emit(self.token, cid, err)


class _Pending:
    def __init__(self, token: int, step: "steps.Step", number: int, at: float):
        self.token, self.step, self.number, self.at = token, step, number, at
        self.answered = False
        self.submitted = False


class StepSession(QObject):
    """One run. `finished(ids, note)` is emitted when the person stopped it and every step is kept (or has failed)."""

    finished = Signal(list, str)
    changed = Signal(int)  # how many steps there are
    _clicked = Signal()  # the hook's thread tells the Qt thread there is a click to handle

    def __init__(self, settings: dict, windows: Callable, grab_rect: Callable, app_name: Callable, protect: Callable,
                 own_widgets: Callable[[], List[QWidget]], ask: Callable = None, hook_factory: Callable = None,
                 clock: Callable[[], float] = time.monotonic, cursor_pos: Callable = None):
        super().__init__()
        self.settings = settings
        self._windows, self._grab_rect, self._app_name, self._protect = windows, grab_rect, app_name, protect
        self._own_widgets = own_widgets
        self._clock = clock
        self._cursor = cursor_pos or (lambda: (QCursor.pos().x(), QCursor.pos().y()))
        self.recorder = steps.StepRecorder(self._picture)
        self.bar = StepBar(self.stop, self.toggle_pause)
        self.hook = (hook_factory or steps.MouseHook)(self._hook_click)
        self._describer = _Describer(ask or uia.describe)
        self._describer.got.connect(self._answer, Qt.QueuedConnection)
        self._clicked.connect(self._drain, Qt.QueuedConnection)
        self._kept = _Kept()
        self._kept.done.connect(self._saved, Qt.QueuedConnection)
        self._pending: List[_Pending] = []
        self._clicks: "collections.deque" = collections.deque()  # filled on the hook's thread, emptied on the Qt thread
        self._early: "collections.OrderedDict" = collections.OrderedDict()  # answers that came before their step was made
        self._kept_ids: dict = {}  # step number -> the kept capture's id (the guide is in click order, whatever finished first)
        self._tokens = 0
        self.ids: List[str] = []
        self.problems: List[str] = []
        self.skipped = 0  # clicks not made into steps because saving was behind
        self.failed = 0  # clicks whose picture could not be taken
        self.stopping = False
        self.ended = False
        self.dead = False
        self._started = False
        self._watch_at = 0.0
        self._last_pos = None
        self._last_events = 0
        self._strikes = 0
        self.tags = [steps.TAG, "steps " + time.strftime("%Y-%m-%d %H:%M")]
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._tick)
        self._jobs: list = []  # the pool does not keep the Python side of a job alive

    # ---- running ----
    def start(self, near: Optional[QPoint] = None) -> bool:
        """Shows the bar and starts listening. False when the system would not let a mouse hook in (nothing is left running then). The hook
        goes in LAST, so that nothing that can fail comes after it."""
        try:
            self.bar.place_top_center(near if near is not None else QPoint(0, 0))
            self.bar.show()
            try:
                hidden = self._protect(int(self.bar.winId()))
            except Exception:
                hidden = False
            if not hidden:
                self.bar.note = " (this bar may show in the pictures)"
            self.bar.refresh()
            self._describer.start()
            self._timer.start()
            if not self.hook.start():
                self.discard()
                return False
        except BaseException:
            self.discard()
            raise
        self._started = True
        self._watch_at = self._clock()
        self._last_pos = self._where()
        return True

    def discard(self):
        """Lets go of everything a run that never got going (or failed) holds: the hook, the threads, the bar."""
        self.ended = True
        self._timer.stop()
        self.hook.stop()
        self._describer.close()
        self.bar.close()
        self.bar.deleteLater()

    def toggle_pause(self):
        if self.dead:
            return
        self.recorder.paused = not self.recorder.paused
        self.bar.paused = self.recorder.paused
        self.bar.refresh()

    def stop(self):
        """The person is done: no more clicks are listened to; what is waiting is kept, then `finished` is emitted."""
        if self.stopping:
            return
        self.stopping = True
        self.hook.stop()
        self.bar.hide()
        self._tick()

    # ---- the hook ----
    def _hook_click(self, c: "steps.Click"):
        """Called by the mouse hook ON THE HOOK'S THREAD: quick and thread safe. The click is noted, UI Automation is asked about it at once,
        and the Qt thread is told. (No Qt object is touched.)"""
        if self.stopping or self.ended or self.recorder.paused or self.dead:
            return
        self._clicks.append(c)
        if c.seq:
            self._describer.request(c.seq, c.x, c.y)
        self._clicked.emit()

    def _where(self):
        try:
            return tuple(self._cursor())
        except Exception:
            return None

    def _watch(self, now: float):
        """Windows takes a hook away without telling anyone when its thread is too slow. The hook counts every mouse message it hears: if the
        pointer keeps moving and the count does not, the listener is gone, and the bar says so instead of going on saying "recording"."""
        if self.dead or self.stopping or not self._started or now - self._watch_at < WATCH_EVERY:
            return
        self._watch_at = now
        if not self.hook.running:
            self._hook_died()
            return
        pos, events = self._where(), getattr(self.hook, "events", None)
        if events is not None:
            if events != self._last_events:
                self._strikes = 0
            elif pos is not None and pos != self._last_pos:
                self._strikes += 1
            self._last_events = events
        self._last_pos = pos
        if self._strikes >= WATCH_STRIKES:
            self._hook_died()

    def _hook_died(self):
        self.dead = True
        self.hook.stop()
        self.bar.dead = True
        self.bar.refresh()

    # ---- a click ----
    def _drain(self):
        while True:
            try:
                c = self._clicks.popleft()
            except IndexError:
                return
            try:
                self.on_click(c)
            except Exception:  # one click that cannot be pictured (a window mostly off the screen) must not lose the ones behind it
                self.failed += 1
                self.bar.note = f" ({self.failed} click(s) could not be pictured)"
                self.bar.refresh()

    def on_click(self, c: "steps.Click"):
        if self.stopping or self.ended:
            return
        pt = QPoint(c.x, c.y)
        if any(widget_rect(w).contains(pt) for w in self._own_widgets() if w.isVisible()) or widget_rect(self.bar).contains(pt):
            return  # a click on any window of Sidenote's own is not a step (the Stop button is one of them)
        if len(self._pending) >= MAX_IN_FLIGHT:
            self.skipped += 1
            self.bar.note = " (saving is behind: some clicks were skipped)"
            self.bar.refresh()
            return
        before = len(self.recorder.steps)
        step = self.recorder.click(c)
        if step is None:
            return
        token = c.seq or self._new_token()
        if not c.asked:  # (a click that did not come from the hook: the question is asked now)
            self._describer.request(token, c.x, c.y)
        pending = _Pending(token, step, before + 1, self._clock())
        self._pending.append(pending)
        early = self._early.pop(token, None)
        if early is not None:
            self._apply(pending, early)
        self.bar.count = len(self.recorder.steps)
        if self.recorder.full:
            self.bar.note = f" (the limit of {steps.MAX_STEPS} steps)"
        self.bar.refresh()
        self.changed.emit(self.bar.count)

    def _new_token(self) -> int:
        self._tokens += 1
        return -self._tokens  # (negative: never the number of a click the hook made)

    def _picture(self, point: QPoint):
        """(picture, its place, title, program) for a click: the window under it, or the screen when it is not on a window (or the
        person chose whole screens, or the window cannot be pictured)."""
        own = {int(w.winId()) for w in self._own_widgets() if w.isVisible()}
        if self.settings.get("steps_area", "window") == "window":
            w = capture.window_at(self._windows(own), point)
            if w is not None:
                try:
                    return self._grab_rect(w.rect), QRect(w.rect), w.title, self._app_name(w.hwnd)
                except Exception:
                    return self._screen_picture(point, self._app_name(w.hwnd))  # (a window mostly off the screen: the whole screen instead)
        return self._screen_picture(point, None)

    def _screen_picture(self, point: QPoint, app: Optional[str]):
        for rect, _ratio in capture.screen_rects():
            if rect.contains(point):
                return self._grab_rect(rect), QRect(rect), "", (app if app is not None else self._app_name(0))
        return None

    def _answer(self, token: int, d):
        for p in self._pending:
            if p.token == token:
                self._apply(p, d)
                return
        self._early[token] = d  # (the click's step is not made yet, or never will be: the answer waits a little)
        while len(self._early) > MAX_EARLY:
            self._early.popitem(last=False)

    def _apply(self, p: _Pending, d):
        self.recorder.described(p.step, d.name, d.kind, d.rect, d.private)
        p.answered = True

    # ---- keeping ----
    def _tick(self):
        now = self._clock()
        self._watch(now)
        for p in list(self._pending):
            if p.submitted:
                continue
            waited = (now - p.at) * 1000
            ready = (p.answered or waited >= ANSWER_WAIT_MS) and (waited >= DOUBLE_WAIT_MS or self.stopping)
            if ready:
                self._submit(p)
        if self.stopping and not self._pending:
            self._end()

    def _submit(self, p: _Pending):
        p.submitted = True
        job = _KeepJob(p.token, p.step, p.number, self.tags, self.settings.get("pin_color", "#ff3b30"), self._kept)
        self._jobs.append(job)
        QThreadPool.globalInstance().start(job)

    def _saved(self, token: int, cid: str, err: str):
        number = next((p.number for p in self._pending if p.token == token), 0)
        self._pending = [p for p in self._pending if p.token != token]
        if cid:
            self._kept_ids[number] = cid
            self.ids = [self._kept_ids[n] for n in sorted(self._kept_ids)]
        elif err:
            self.problems.append(err)
        self._jobs = [j for j in self._jobs if j.token != token]
        if self.stopping:
            self._tick()

    def _end(self):
        if self.ended:
            return
        self.ended = True
        self._timer.stop()
        self._describer.close()
        self.hook.stop()
        self.bar.close()
        self.bar.deleteLater()
        note = ""
        if self.dead:
            note = DEAD_TEXT + ", so the steps after that were not recorded."
        if self.problems:
            note = (note + " " if note else "") + f"{len(self.problems)} step(s) could not be kept: {self.problems[0]}"
        if self.skipped:
            note = (note + " " if note else "") + f"{self.skipped} click(s) were skipped because saving was behind."
        if self.failed:
            note = (note + " " if note else "") + f"{self.failed} click(s) could not be pictured."
        self.finished.emit(list(self.ids), note)
