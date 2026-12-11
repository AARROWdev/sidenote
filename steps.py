"""Step capture: the person does a task, and every click becomes a numbered picture with a sentence ("Click the “Save” button").

Three parts, kept apart so each can be tested without the others:
  * `MouseHook`: a low-level mouse hook that only LISTENS (it passes every click on, unchanged, and keeps nothing but the point and the button).
    It lives on a thread of its own that does nothing else, so a busy window can never make Windows turn it off;
  * `StepRecorder`: turns clicks into steps (which window to picture, double clicks folded into one, the sentence, the limit);
  * the Controller (app.py), which gives each step its own capture in the library, with a numbered pin at the click.
Nothing here types, sends or records keys, and nothing leaves the PC. The words come from Windows' UI Automation (uia.py), on this PC.

The words are private by default. They describe what was under the click, which a redaction of the picture would not reach, so each step
keeps them together with the place on the picture they describe (`Step.words_rect`); a redaction there replaces them everywhere
(Document.remove_step_words). A password box never gives any words at all.
"""
from __future__ import annotations

import ctypes
import itertools
import re
import sys
import threading
import time
from ctypes import POINTER, c_int, c_size_t, c_void_p, wintypes
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QImage

MAX_STEPS = 200
MAX_TEXT = 60  # a step's sentence is also its title in the library
DOUBLE_CLICK_MS = 500  # used only when Windows cannot say what the person's own double-click time is
DOUBLE_CLICK_PIXELS = 6
TITLE_BAND = 64  # pixels at the top of a window's picture where its title is (the place a step's words are taken from when Windows gave none)
VERBS = {"left": "Click", "right": "Right-click", "middle": "Middle-click", "double": "Double-click"}
TAG = "step capture"


@dataclass
class Click:
    x: int
    y: int
    button: str = "left"  # left, right, middle
    t: int = 0  # milliseconds, from the system clock (only the gaps between clicks are used)
    seq: int = 0  # numbered by the hook as the click happens (0: not from the hook); the control's name is asked for under this number
    asked: bool = False  # the hook has already asked UI Automation about this click


@dataclass
class Step:
    image: QImage
    point: QPoint  # where the click was, in the picture
    click: Click
    origin: QPoint = field(default_factory=QPoint)  # where the picture's top left is on the desktop
    verb: str = "Click"
    text: str = ""
    title: str = ""  # the title of the window that was pictured
    app: str = ""  # the program it belongs to
    private: bool = False  # a password control: the sentence says nothing about it
    words_rect: Optional[QRect] = None  # where on the picture the words came from (None: they say nothing private)
    extra: dict = field(default_factory=dict)


def _clip(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def sentence(verb: str, name: str = "", kind: str = "") -> str:
    """The step in words, at most MAX_TEXT letters: the verb, then the control if it has a name, else its kind ("Click the tab").
    A window's title is never in the words: a page title can be a private thing (a bank statement), and the words are kept."""
    if name:
        # (the name is cut first: the words around it always stay)
        frame = f"{verb} the “{{}}” {kind}" if kind else f"{verb} “{{}}”"
        room = MAX_TEXT - len(frame.format(""))
        return frame.format(_clip(name, max(room, 8)))
    if kind:
        return f"{verb} the {kind}"
    return f"{verb} here"


def system_double_click() -> Tuple[int, int]:
    """(milliseconds, pixels) Windows itself uses to tell a double click from two clicks: the person's own setting."""
    try:
        u, _k = _hook_api()
        ms = int(u.GetDoubleClickTime())
        px = int(u.GetSystemMetrics(36)) // 2  # SM_CXDOUBLECLK is the width of the box: the distance from the first click is half of it
        if 100 <= ms <= 5000 and 1 <= px <= 100:
            return ms, px
    except Exception:
        pass
    return DOUBLE_CLICK_MS, DOUBLE_CLICK_PIXELS


# (a separator between word characters is a folder: "Desktop\x", "Finance/2026"; a drive letter not followed by a space: "C:x";
# a home folder; a dot folder; a host and a path; an address; an e-mail; an environment variable)
_LOOKS_PRIVATE = re.compile(
    r"(?<!\w)[A-Za-z]:(?!\s)|~[\\/]|\w[\\/]\w|(?:^|\s)\.{1,2}[\\/]|[\\/]{2}|https?://|www\.|[\w.+-]+@[\w-]+\.|%[A-Za-z]+%"
    r"|(?<!\d)\d{1,3}(?:\.\d{1,3}){3}(?!\d)|\b[\w-]+\.[a-z]{2,}[\\/]",
    re.IGNORECASE,
)


def private_looking(name: str) -> bool:
    """A control's name that carries a file path, a network path, an address or an e-mail is not written into a step (it can be a
    recent file, a page address or a person): the step falls back to the kind of control."""
    return bool(name) and bool(_LOOKS_PRIVATE.search(name))


class StepRecorder:
    """Turns clicks into steps. `grab(point)` gives (picture, its place on the desktop, window title, program) for the click, or None
    when nothing can be pictured there; it is called as soon as the click reaches the recorder (see in stepsession.py: a moment after
    the program received it)."""

    def __init__(self, grab: Callable[[QPoint], Optional[Tuple[QImage, QRect, str, str]]], max_steps: int = MAX_STEPS,
                 double_ms: Optional[int] = None, double_px: Optional[int] = None):
        self.grab = grab
        self.max_steps = max(1, max_steps)
        sys_ms, sys_px = system_double_click() if double_ms is None or double_px is None else (0, 0)
        self.double_ms = sys_ms if double_ms is None else double_ms
        self.double_px = sys_px if double_px is None else double_px
        self.steps: List[Step] = []
        self.paused = False
        self.full = False
        self._last: Optional[Click] = None

    def click(self, c: Click) -> Optional[Step]:
        """One click. The new step, or None when it was not made into one (paused, full, a double click folded into the last step).
        If the picture cannot be taken the click is forgotten entirely (it does not count as the first click of a double click)."""
        if self.paused or self.full:
            return None
        prev = self._last
        if (prev is not None and self.steps and c.button == "left" and prev.button == "left"
                and 0 <= c.t - prev.t <= self.double_ms and abs(c.x - prev.x) <= self.double_px and abs(c.y - prev.y) <= self.double_px):
            last = self.steps[-1]
            if last.verb == "Click" and last.click is prev:  # the second click of a double click: the one step becomes "Double-click"
                self._last = c
                last.verb = "Double-click"
                last.text = self._words(last, last.extra.get("name", ""), last.extra.get("kind", ""))
                return None
        got = self.grab(QPoint(c.x, c.y))  # (may raise: nothing has changed yet, so the next click starts clean)
        self._last = c
        if got is None:
            return None
        img, rect, title, app = got
        step = Step(img, QPoint(c.x - rect.x(), c.y - rect.y()), c, QPoint(rect.x(), rect.y()), VERBS.get(c.button, "Click"), "", title, app)
        step.text = self._words(step, "", "")
        if title:  # the words are the window's title, which is shown in the strip along the top of its picture
            step.words_rect = QRect(0, 0, img.width(), TITLE_BAND)
        self.steps.append(step)
        if len(self.steps) >= self.max_steps:
            self.full = True
        return step

    def _words(self, step: Step, name: str, kind: str) -> str:
        if step.private:
            return f"{step.verb} here"
        return sentence(step.verb, name, kind)

    def described(self, step: Step, name: str, kind: str, rect: Optional[Tuple[int, int, int, int]] = None, private: bool = False):
        """The control's own words arrived for a step (they come a moment after the picture). `rect` is the control's place on the desktop
        (left, top, right, bottom). A password control gives no words at all: the step says only "Click here"."""
        if not private and private_looking(name):
            name = ""  # (a path, an address or an e-mail is not a step's words: the kind of control says it)
        step.extra["name"], step.extra["kind"] = ("", "") if private else (name, kind)
        if private:
            step.private, step.words_rect = True, None
            step.text = self._words(step, "", "")
            return
        if name:
            step.text = self._words(step, name, kind)
            step.words_rect = self._to_picture(step, rect)

    @staticmethod
    def _to_picture(step: Step, rect) -> QRect:
        """Where the control is on the picture. When Windows did not say, the words are taken to come from around the click."""
        w, h = step.image.width(), step.image.height()
        if rect:
            l, t, r, b = [int(v) for v in rect]
            got = QRect(l - step.origin.x(), t - step.origin.y(), max(1, r - l), max(1, b - t)).intersected(QRect(0, 0, w, h))
            if got.width() >= 1 and got.height() >= 1:
                return got
        return QRect(step.point.x() - 160, step.point.y() - 40, 320, 80).intersected(QRect(0, 0, w, h))


def make_document(step: Step, number: int, tags, pin_color: str = "#ff3b30", created: Optional[float] = None):
    """The capture for one step: its picture, titled with its sentence, with a pin on the click numbered `number` (so step 5's pin says 5).
    The pin's note is the sentence too; a guide does not print a note that is still just that sentence (export.guide_notes). The sentence is
    also kept with the place it describes, so a redaction there takes it away (Document.remove_step_words)."""
    from document import Document, Item

    doc = Document(step.image)
    doc.title = step.text[:MAX_TEXT]
    doc.created = time.time() if created is None else created
    doc.source_app = (step.app or "")[:120]
    doc.pin_start = max(1, int(number))
    doc.tags = list(tags)
    doc.add(Item(kind="pin", x=float(step.point.x()), y=float(step.point.y()), text=doc.title, color=pin_color))
    zone = step.words_rect
    doc.step = {"n": int(number), "verb": step.verb, "words": doc.title,
                "rect": [zone.x(), zone.y(), zone.width(), zone.height()] if zone is not None else None,
                "click": [step.point.x(), step.point.y()], "named": bool(step.extra.get("name")) and not step.private}
    return doc


# ---- the mouse hook (the one place that reaches the system: tests replace `_hook_api`) ----
WH_MOUSE_LL = 14
WM_QUIT = 0x0012
_DOWN = {0x201: "left", 0x204: "right", 0x207: "middle"}  # WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN


def _hook_api():
    """The two system libraries the hook needs (private copies, so the argument types set here are for this module only)."""
    return ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", c_size_t)]


class MouseHook:
    """Reports each press of a mouse button as `on_click(Click)` and lets it through untouched.

    The hook is installed on a thread of its own that only waits for messages: Windows calls a low-level hook on the thread that installed it
    and takes it away, without a word, if that thread is slow to answer (300 ms), and the Qt thread is the one that grabs the screen. The
    callback only counts and notes the click (`on_click` is called on the hook's thread and must be quick and thread safe). `events` counts
    every mouse message seen (moves too): a hook that is alive but sees none while the pointer moves has been turned off (stepsession's watchdog)."""

    def __init__(self, on_click: Callable[[Click], None]):
        self.on_click = on_click
        self._handle = None
        self._proc = None
        self._u = None
        self._thread: Optional[threading.Thread] = None
        self._tid = 0
        self._ready = threading.Event()
        self._seq = itertools.count(1)
        self.events = 0

    @property
    def running(self) -> bool:
        return self._handle is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        if sys.platform != "win32":
            return False
        self._ready.clear()
        self._handle = None
        self.events = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="sidenote-mouse-hook")
        self._thread.start()
        self._ready.wait(5)
        if self._handle is None:
            self._thread.join(2)
            self._thread = None
            return False
        return True

    def _run(self):
        handle = None
        u = None
        try:
            u, k = _hook_api()
            lresult = ctypes.c_ssize_t
            proc_type = ctypes.WINFUNCTYPE(lresult, c_int, wintypes.WPARAM, wintypes.LPARAM)
            u.CallNextHookEx.argtypes = [c_void_p, c_int, wintypes.WPARAM, wintypes.LPARAM]
            u.CallNextHookEx.restype = lresult
            u.SetWindowsHookExW.argtypes = [c_int, proc_type, wintypes.HMODULE, wintypes.DWORD]
            u.SetWindowsHookExW.restype = c_void_p
            u.UnhookWindowsHookEx.argtypes = [c_void_p]
            u.GetMessageW.argtypes = [POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            u.PeekMessageW.argtypes = [POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
            u.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            k.GetModuleHandleW.restype = wintypes.HMODULE
            k.GetCurrentThreadId.restype = wintypes.DWORD

            def proc(code, wparam, lparam):
                if code >= 0:
                    self.events += 1
                    if wparam in _DOWN:
                        try:
                            s = ctypes.cast(lparam, POINTER(_MSLLHOOKSTRUCT)).contents
                            self.on_click(Click(int(s.pt.x), int(s.pt.y), _DOWN[wparam], int(s.time), next(self._seq), True))
                        except Exception:
                            pass  # a fault here must never reach Windows: the click goes on
                return u.CallNextHookEx(None, code, wparam, lparam)

            self._proc = proc_type(proc)
            self._u = u
            self._tid = int(k.GetCurrentThreadId())
            msg = wintypes.MSG()
            u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # (makes this thread's message queue, so stop() can always reach it)
            handle = u.SetWindowsHookExW(WH_MOUSE_LL, self._proc, k.GetModuleHandleW(None), 0)
            self._handle = handle or None
        finally:
            self._ready.set()
        if not handle:
            self._proc = None
            return
        try:
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            try:
                u.UnhookWindowsHookEx(handle)
            except Exception:
                pass
            self._handle = None

    def stop(self):
        t, u = self._thread, self._u
        if t is not None and u is not None and t.is_alive():
            try:
                u.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            except Exception:
                pass
            t.join(3)
        self._thread = None
        self._handle = None
        self._proc = None
