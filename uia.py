"""What is under a point on the screen, in words, from Windows' own UI Automation (a service on this PC: nothing leaves it).

Used by step capture to write "Click the Save button" instead of "Click". Everything here is best effort: any failure gives an
empty answer and the step falls back to the window's title. The COM calls are made by hand through ctypes (no extra package).
The one function that really reaches the service is `_ask`; tests replace it.

What it will say is limited on purpose, because the words end up in the library (and in guides):
  * only a control whose name is a LABEL (a button, a check box, a menu item, an option, a drop-down) gives its name. A list item, a tab (a
    browser tab is the page's title), a link, a document, a table cell or a text box can carry the person's own content: those give only
    their kind ("Click the list item"), never their name;
  * a control that is a PASSWORD box (IsPassword), on the click or on anything this looked at above it, gives nothing at all
    (`Described.private`): the step says only "Click here". Neither its name nor its value is read;
  * a control with no name borrows the name of a label control above it (an icon inside a button), up to three levels, and the kind is the
    kind of the control the name came from;
  * the place of the control that gave the words is returned too (`rect`), so a redaction there can take the words away (document.py).
"""
from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import POINTER, byref, c_int, c_void_p, wintypes
from dataclasses import dataclass
from typing import Optional, Tuple

import com

# The control kinds worth naming in a sentence (Windows' ControlType ids); anything else is left out of the sentence.
CONTROL_WORDS = {
    50000: "button", 50002: "check box", 50003: "drop-down list", 50004: "text box", 50005: "link", 50006: "picture",
    50007: "list item", 50008: "list", 50009: "menu", 50010: "menu bar", 50011: "menu item", 50013: "option",
    50015: "slider", 50018: "tab strip", 50019: "tab", 50021: "toolbar", 50023: "tree", 50024: "tree item", 50031: "button",
    50032: "window", 50036: "table", 50037: "title bar",
}
# The ones whose Name is a label, not the person's content: only these are ever named.
LABEL_TYPES = (50000, 50002, 50003, 50011, 50013)  # button, check box, drop-down, menu item, option (a split button is a breadcrumb: kind only)
MAX_NAME = 100
MAX_CLIMB = 3  # a control without a name borrows its parent's (an icon inside a button), up to this many levels
MAX_DEPTH = 14  # parts inside parts, from a window down (the pick-a-part chain)
MAX_SIBLINGS = 400  # the parts of one level that are looked at (a list of thousands of rows is not walked to its end): a part after the 400th is not found, a decision and not an accident

# IUIAutomationElement: get_CurrentControlType 21, get_CurrentName 23, get_CurrentIsPassword 35, get_CurrentBoundingRectangle 43.
# IUIAutomation: ElementFromHandle 6, ElementFromPoint 7, get_ControlViewWalker 14.
# IUIAutomationTreeWalker: GetParentElement 3, GetFirstChildElement 4, GetNextSiblingElement 6.
V_CONTROL_TYPE, V_NAME, V_IS_PASSWORD, V_RECT = 21, 23, 35, 43
V_IS_OFFSCREEN = 38  # (after 36 CurrentNativeWindowHandle and 37 CurrentItemType in IUIAutomationElement)


@dataclass
class Described:
    name: str = ""  # what the control says ("Save"); only ever from a label control
    kind: str = ""  # what it is, in a word ("button"), "" when not worth saying
    rect: Optional[Tuple[int, int, int, int]] = None  # (left, top, right, bottom) on the desktop: where the words came from
    private: bool = False  # a password control: nothing was read from it and the step must say nothing about it


def _ask(x: int, y: int) -> Described:
    """THE call to UI Automation (tests replace it): the control at the screen point (x, y), in physical pixels."""
    if sys.platform != "win32":
        return Described()
    return _Session.get().describe(x, y)


def _ask_chain(hwnd: int, x: int, y: int) -> list:
    """THE call to UI Automation for the pick-a-part chain (tests replace it): the places, outermost first, of the window `hwnd` and of
    the part inside part under the desktop point (x, y), in physical pixels. Only places are read: no name, no value."""
    if sys.platform != "win32":
        return []
    return _Session.get().chain(int(hwnd), x, y)


_cancel = threading.local()


def set_cancel(fn) -> None:
    """For the calling thread: a function that says "stop walking, nobody wants the answer" (None for none). The walk through a window's
    parts looks at it at every level and every few siblings."""
    _cancel.fn = fn


def _stop_asked() -> bool:
    fn = getattr(_cancel, "fn", None)
    try:
        return bool(fn()) if fn is not None else False
    except Exception:
        return False


def parts_at(hwnd: int, x: int, y: int) -> list:
    """[(left, top, right, bottom)] outermost first (the window, then what is inside it down to the point), without repeats. Never raises."""
    try:
        got = _ask_chain(hwnd, int(x), int(y))
    except Exception:
        return []
    out = []
    for r in got or []:
        try:
            l, t, rr, b = (int(v) for v in r)
        except (TypeError, ValueError):
            continue
        if rr > l and b > t and (not out or out[-1] != (l, t, rr, b)):
            out.append((l, t, rr, b))
    return out


def close_session():
    """Lets go of this thread's UI Automation objects (a thread that asked for names calls this when it is done: they are kept between
    questions, which is much faster than making them again for every click)."""
    s = _Session._by_thread.pop(threading.get_ident(), None)
    if s is not None:
        s.close()


def describe(x: int, y: int) -> Described:
    """The control at (x, y), or an empty answer. Never raises."""
    try:
        got = _ask(int(x), int(y))
    except Exception:
        return Described()
    if got.private:
        return Described("", "", None, True)
    name = " ".join((got.name or "").split())[:MAX_NAME]
    return Described(name, got.kind or "", tuple(got.rect) if got.rect else None, False)


# ---- the COM plumbing (one session per thread: COM objects belong to the thread that made them) ----
_CLSID_AUTOMATION = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
_IID_AUTOMATION = "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}"


class _Session:
    _by_thread: dict = {}

    @classmethod
    def get(cls) -> "_Session":
        tid = threading.get_ident()
        s = cls._by_thread.get(tid)
        if s is None:
            s = cls._by_thread[tid] = cls()
        return s

    def __init__(self, auto: Optional["com.Obj"] = None, walker: Optional["com.Obj"] = None):
        """(`auto` and `walker` are given only by the tests, with made-up COM objects.)"""
        if auto is not None:
            self.auto, self.walker = auto, walker
            return
        com.ensure_apartment()
        ole = ctypes.WinDLL("ole32")  # a private copy: argument types set on the shared windll.ole32 would change it for the whole program
        ole.CoCreateInstance.argtypes = [POINTER(com.GUID), c_void_p, wintypes.DWORD, POINTER(com.GUID), POINTER(c_void_p)]
        ole.CoCreateInstance.restype = ctypes.c_int32
        out = c_void_p()
        com.check(ole.CoCreateInstance(byref(com.guid(_CLSID_AUTOMATION)), None, 1, byref(com.guid(_IID_AUTOMATION)), byref(out)), "CoCreateInstance UIAutomation")
        self.auto = com.Obj(out, "IUIAutomation")
        try:
            self.walker = self.auto.get_pointer(14, "IUIAutomationTreeWalker")
        except BaseException:
            self.auto.release()
            raise

    def close(self):
        self.walker.release()
        self.auto.release()

    def _string(self, el: "com.Obj", index: int) -> str:
        bstr = c_void_p()
        el.call_ok(index, [POINTER(c_void_p)], byref(bstr), what="UIA property")
        if not bstr.value:
            return ""
        try:
            return ctypes.wstring_at(bstr.value)
        finally:
            com.free_bstr(bstr.value)

    @staticmethod
    def _is_password(el: "com.Obj") -> bool:
        flag = c_int()
        el.call_ok(V_IS_PASSWORD, [POINTER(c_int)], byref(flag), what="UIA IsPassword")
        return bool(flag.value)

    @staticmethod
    def _rect(el: "com.Obj") -> Optional[Tuple[int, int, int, int]]:
        r = wintypes.RECT()
        if el.call(V_RECT, [POINTER(wintypes.RECT)], byref(r)) < 0:
            return None
        return (int(r.left), int(r.top), int(r.right), int(r.bottom)) if r.right > r.left and r.bottom > r.top else None

    @staticmethod
    def _offscreen(el: "com.Obj") -> bool:
        """Windows says this part is scrolled out of view or hidden (it keeps a place, but nobody sees it there). An unreadable answer is "not"."""
        flag = c_int()
        return el.call(V_IS_OFFSCREEN, [POINTER(c_int)], byref(flag)) >= 0 and bool(flag.value)

    def chain(self, hwnd: int, x: int, y: int) -> list:
        """The places of the window and, level by level, of the smallest part that holds the point (x, y). It starts at the window and
        walks down instead of asking Windows what is at the point: Sidenote's own picker is the window on top at that point."""
        out: list = []
        el = c_void_p()
        self.auto.call_ok(6, [c_void_p, POINTER(c_void_p)], c_void_p(hwnd), byref(el), what="ElementFromHandle")
        if not el.value:
            return out
        with com.Bag() as bag:
            cur = bag.add(com.Obj(el, "IUIAutomationElement"))
            first = self._rect(cur)
            if first is not None:
                out.append(first)
            for _ in range(MAX_DEPTH):
                if _stop_asked():
                    break
                nxt = self._smallest_child_at(cur, x, y, bag)
                if nxt is None:
                    break
                r = self._rect(nxt)
                if r is not None:
                    out.append(r)
                cur = nxt
        return out

    def _smallest_child_at(self, parent: "com.Obj", x: int, y: int, bag: "com.Bag"):
        """Of the parts directly inside `parent`, the smallest one whose place holds (x, y); kept in `bag`. None when there is none."""
        scan = com.Bag()
        best, best_area = None, 0
        try:
            kid = c_void_p()
            self.walker.call(4, [c_void_p, POINTER(c_void_p)], parent.ptr, byref(kid))
            seen = 0
            while kid.value:
                obj = scan.add(com.Obj(kid, "IUIAutomationElement"))
                seen += 1
                if seen % 16 == 0 and _stop_asked():  # (a wide level: stop as soon as a newer question is waiting)
                    break
                nxt = c_void_p()
                if seen < MAX_SIBLINGS:
                    self.walker.call(6, [c_void_p, POINTER(c_void_p)], obj.ptr, byref(nxt))
                r = self._rect(obj)
                if r is not None and r[0] <= x < r[2] and r[1] <= y < r[3] and not self._offscreen(obj):  # (a part scrolled out of view or hidden keeps its place)
                    area = (r[2] - r[0]) * (r[3] - r[1])
                    if best is None or area < best_area:
                        best, best_area = obj, area
                kid = nxt
            if best is not None:
                scan.items.remove(best)
                bag.add(best)
        finally:
            scan.release_all()
        return best

    def describe(self, x: int, y: int) -> Described:
        el = c_void_p()
        self.auto.call_ok(7, [wintypes.POINT, POINTER(c_void_p)], wintypes.POINT(x, y), byref(el), what="ElementFromPoint")
        if not el.value:
            return Described()
        out = Described()
        with com.Bag() as bag:  # every element this walk met is let go of on every way out
            cur = bag.add(com.Obj(el, "IUIAutomationElement"))
            for level in range(MAX_CLIMB + 1):
                # a password control, here or above: nothing is read from it (not its name, not its value), and the step says nothing
                if self._is_password(cur):
                    return Described("", "", None, True)
                kind = c_int()
                cur.call_ok(V_CONTROL_TYPE, [POINTER(c_int)], byref(kind), what="UIA control type")
                if level == 0:
                    out.kind = CONTROL_WORDS.get(kind.value, "")
                    out.rect = self._rect(cur)
                if kind.value in LABEL_TYPES:
                    name = self._string(cur, V_NAME).strip()
                    if name:
                        out.name, out.kind, out.rect = name, CONTROL_WORDS.get(kind.value, ""), self._rect(cur)  # (the kind and place of what gave the name)
                        break
                parent = c_void_p()
                self.walker.call_ok(3, [c_void_p, POINTER(c_void_p)], cur.ptr, byref(parent), what="UIA parent")
                if not parent.value:
                    break
                cur = bag.add(com.Obj(parent, "IUIAutomationElement"))
        return out
