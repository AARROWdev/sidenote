"""Choosing what to capture: a frozen, dimmed copy of the desktop to drag a region over, or to point at a window.

The overlay shows a picture taken just before it opened (so nothing moves while choosing, and the overlay is not in the shot).
`PickerModel` holds the choosing logic in picture pixels so that it is tested without any screen; `Picker` is the thin window.
"""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QKeyEvent, QPainter, QPainterPath, QPen, QValidator
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSpinBox, QWidget

import shapes
from capture import Window, physical_rect, window_at
import safetext

MIN_SIDE = 3
HANDLE_DRAW = 9  # the side of a drawn handle
HANDLE_TOLERANCE = 8  # screen pixels either side of an edge that still count as holding it (scaled to picture pixels by the overlay)
_CROSS = None


def contrast_cross_cursor():
    """The region picker's plus: white with a thin dark outline, so it shows on a black page and on a white one (Windows'
    own crosshair is black and vanished on dark pages). Same 32 px across as the system cross, hot spot at its centre."""
    global _CROSS
    if _CROSS is None:
        from PySide6.QtGui import QPixmap
        img = QImage(32, 32, QImage.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        for width, color in ((3, QColor(0, 0, 0, 235)), (1, QColor(255, 255, 255))):   # the dark outline first, the white core on top
            p.setPen(QPen(color, width))
            p.drawLine(16, 4, 16, 28)
            p.drawLine(4, 16, 28, 16)
        p.end()
        _CROSS = QCursor(QPixmap.fromImage(img), 16, 16)
    return _CROSS


CURSORS = {"nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor, "ne": Qt.SizeBDiagCursor, "sw": Qt.SizeBDiagCursor, "n": Qt.SizeVerCursor,
           "s": Qt.SizeVerCursor, "e": Qt.SizeHorCursor, "w": Qt.SizeHorCursor, "move": Qt.SizeAllCursor}


class PickerModel:
    """What has been chosen so far, all in pixels of the frozen picture."""

    def __init__(self, size, mode: str = "region", windows: Optional[List[Window]] = None, fixed=None, aspect=None, allow_whole: bool = True,
                 adjust: bool = False, inside: bool = False):
        self.hint = ""  # the line shown while nothing is chosen, when the pick has its own
        self.allow_whole = allow_whole  # Enter takes the whole desktop (not for reading text: that would read every window on it)
        self.bounds = QRect(0, 0, size.width(), size.height())
        self.aspect = aspect if mode == "region" and aspect and aspect[0] > 0 and aspect[1] > 0 else None  # (w, h): a dragged area keeps this shape
        self.square = False  # Shift is held: 1:1
        self.fixed = fixed if mode == "region" and fixed and fixed[0] > 0 and fixed[1] > 0 else None  # (width, height): a click takes exactly this
        self.mode = mode  # "region", "window", "multiarea" (several areas, one picture) or "freehand" (a drawn shape)
        self.path: List[QPoint] = []  # freehand: the points of the line drawn so far
        self.drawing = False  # freehand: the button is down
        self.areas: List[QRect] = []  # multiarea: the areas added so far, in the order they were drawn (their numbers are their places)
        self.note = ""  # a plain sentence the overlay shows when something was not taken (too many areas, a shape too small)
        # adjust: a dragged area is not taken at once. It stays on the screen with handles, a typed size and a way to move it, and is
        # taken by Enter, a double click or the button. (An area of an exact size is a click that takes it: nothing to adjust.)
        self.adjust = bool(adjust) and mode == "region" and not self.fixed
        # inside: with Ctrl held, a window pick narrows to the part of the window under the pointer (a button, a pane, a dialog's field), and the
        # mouse wheel moves out to the part that holds it and back in. Only for the plain window pick.
        self.inside = bool(inside) and mode == "window"
        self.ctrl = False  # Ctrl is held
        self.parts: List[QRect] = []  # the parts under the pointer, the smallest first, ending with the window itself
        self.raws: List[QRect] = []  # the same parts as UI Automation gave them, not cut to the window or the picture (what Repeat remembers)
        self.parts_hwnd = 0  # the window those parts were read from
        self.level = 0  # which of them is shown
        self.editing = False  # an area is on the screen and can still be changed
        self.area: Optional[QRect] = None  # that area
        self.limit: Optional[QRect] = None  # the screen (in picture pixels) it was drawn on: adjusting keeps it there, as a drag is kept on one screen
        self._next_limit: Optional[QRect] = None  # the screen a drag in progress started on
        self._held = None  # while a handle (or the inside) is held: (which, where the pointer was, the area then)
        self.windows = list(windows or [])  # rectangles already in picture pixels, front to back
        self.start: Optional[QPoint] = None
        self.now = QPoint(0, 0)
        self.result: Optional[QRect] = None
        self.result_raw: Optional[QRect] = None  # a part of a window that was taken: that part uncut (None for a whole window)
        self.chosen: Optional[Window] = None  # the window that was clicked (window mode)
        self.canceled = False

    # ---- a part inside a window (the `inside` choice) ----
    def inside_shown(self) -> bool:
        self._keep_parts()
        return self.inside and self.ctrl and bool(self.parts)

    def _keep_parts(self):
        """The answer about the parts takes a moment to come, so the pointer can be somewhere else when it is used. Only the parts that hold
        the pointer now, and only while it is still on the window they came from, are kept: nothing is shown or taken that is not under it."""
        if not self.parts:
            return
        w = self.window_under()
        if w is None or w.hwnd != self.parts_hwnd:
            self.parts, self.raws, self.level = [], [], 0
            return
        keep = [i for i, r in enumerate(self.parts) if r.contains(self.now)]
        if len(keep) != len(self.parts):
            shown = self.parts[self.level]
            self.parts, self.raws = [self.parts[i] for i in keep], [self.raws[i] for i in keep]
            self.level = self.parts.index(shown) if shown in self.parts else 0

    def set_ctrl(self, on: bool):
        on = bool(on) and self.inside
        if on != self.ctrl:
            self.ctrl = on
            self.parts, self.raws, self.level, self.parts_hwnd = [], [], 0, 0

    def set_parts(self, hwnd: int, parts):
        """The answer to "what is under the pointer": `parts` are rectangles in picture pixels, outermost (the window) first. An answer
        for another window, or one that no longer holds the pointer, is dropped. The part that was shown stays shown when it is still there."""
        w = self.window_under()
        if not self.inside or not self.ctrl or w is None or w.hwnd != hwnd or not parts:
            return  # (no parts at all is a failed question, not "only the window": what is shown stays)
        clip = w.rect.intersected(self.bounds)
        raw_clip = QRect(w.rect)
        outer_first: List[QRect] = [QRect(clip)]  # (the window itself is always the outermost level, also when Windows gave no place for it)
        raw_outer: List[QRect] = [QRect(w.rect)]
        for r in parts:  # each part is cut to the one that holds it: a row scrolled half out of its list shows only what the list shows
            clip = QRect(r).intersected(clip)
            raw_clip = QRect(r).intersected(raw_clip)  # (cut to the parts outside it, but not to the picture: Repeat takes it again from the window)
            if clip.width() <= 0 or clip.height() <= 0:
                break  # (nothing of it, or of what is inside it, is in view)
            if outer_first[-1] != clip:
                outer_first.append(QRect(clip))
                raw_outer.append(QRect(raw_clip))
        pairs = [(c, raw) for c, raw in zip(reversed(outer_first), reversed(raw_outer)) if c.contains(self.now)]
        inner_first = [c for c, _ in pairs]
        if self.parts and len(inner_first) < 2 and len(outer_first) > 1:  # an answer about a place the pointer has left: the parts already shown are better
            return
        shown = self.parts[self.level] if self.parts else None
        self.parts, self.raws, self.parts_hwnd = inner_first, [raw for _, raw in pairs], int(hwnd)
        self.level = inner_first.index(shown) if shown in inner_first else 0

    def wheel(self, delta: int):
        """Ctrl and the wheel: up goes out to the part that holds this one, down comes back in."""
        if self.inside_shown() and delta:
            self.level = min(max(self.level + (1 if delta > 0 else -1), 0), len(self.parts) - 1)

    def hover(self, pt: QPoint):
        self.now = pt
        self._keep_parts()
        if self.drawing:
            shapes.add_point(self.path, pt)
        if self._held is not None:
            self.area = self._changed(*self._held, pt)

    def window_under(self) -> Optional[Window]:
        return window_at(self.windows, self.now) if self.mode == "window" else None

    def current(self) -> Optional[QRect]:
        """The rectangle to show right now: the one being dragged, or the window being pointed at."""
        if self.mode == "window":
            if self.inside_shown():
                return self.parts[self.level]
            w = self.window_under()
            return w.rect.intersected(self.bounds) if w else None
        if self.fixed:
            return self.fixed_rect(self.now)
        if self.start is not None and self.new_drag():
            return self._dragged(self.start, self.now)
        return QRect(self.area) if self.editing and self.area is not None else None

    def new_drag(self) -> bool:
        """A new area is being drawn. (While an area is being adjusted, a press outside it is a new drag only once it is big enough to
        be an area: a plain click outside leaves the area and its handles as they were.)"""
        if self.start is None:
            return False
        if not self.editing:
            return True
        r = self._dragged(self.start, self.now)
        return r.width() >= MIN_SIDE and r.height() >= MIN_SIDE

    def adjusting(self) -> bool:
        """An area is on the screen with its handles and bar."""
        return self.editing and not self.new_drag()

    def _dragged(self, a: QPoint, b: QPoint) -> QRect:
        shape = (1, 1) if self.square else self.aspect
        return aspect_between(a, b, self.bounds, shape) if shape else rect_between(a, b, self.bounds)

    def fixed_rect(self, pt: QPoint) -> QRect:
        """The exact-size rectangle with its top left at `pt`, slid back inside the picture when it would hang over the edge."""
        w, h = self.fixed
        x = min(max(pt.x(), 0), max(0, self.bounds.width() - w))
        y = min(max(pt.y(), 0), max(0, self.bounds.height() - h))
        return QRect(x, y, w, h).intersected(self.bounds)

    def loupe(self, radius: int = 7) -> QRect:
        """The few pixels round the pointer that the magnifier shows (kept inside the picture)."""
        n = 2 * radius + 1
        x = min(max(self.now.x() - radius, 0), max(0, self.bounds.width() - n))
        y = min(max(self.now.y() - radius, 0), max(0, self.bounds.height() - n))
        return QRect(x, y, n, n).intersected(self.bounds)

    def room(self) -> QRect:
        """Where an area being adjusted may go: its screen (or, with no screens given, the whole picture)."""
        return self.limit if self.limit is not None else self.bounds

    def press(self, pt: QPoint, tolerance: int = HANDLE_TOLERANCE, screen: Optional[QRect] = None):
        self.now = pt
        if self.mode == "freehand":
            self.path, self.drawing, self.note = [QPoint(pt)], True, ""
            return
        if self.mode == "multiarea":
            self.start, self.note = pt, ""
            return
        if self.editing:
            which = self.hit(pt, tolerance)
            if which:
                self._held = (which, pt, QRect(self.area))
                return
        if self.mode == "region" and not self.fixed:
            self.start = pt  # (a new drag; a click that does not become one leaves the area as it was)
            self._next_limit = screen

    def release(self, pt: QPoint):
        self.now = pt
        if self.mode == "freehand":
            self._release_shape(pt)
            return
        if self.mode == "multiarea":
            self._release_area(pt)
            return
        if self.mode == "window":
            w = self.window_under()
            if w:
                part = self.inside_shown()
                self.result = self.parts[self.level] if part else w.rect.intersected(self.bounds)
                self.result_raw = self.raws[self.level] if part and self.level < len(self.raws) else None
                self.chosen = w
            return
        if self.fixed:
            self.result = self.fixed_rect(pt)
            return
        if self._held is not None:
            self.area = self._changed(*self._held, pt)
            self._held = None
            return
        if self.start is None:
            return
        r = self._dragged(self.start, pt)
        self.start = None
        if r.width() >= MIN_SIDE and r.height() >= MIN_SIDE:
            if self.adjust:
                self.area, self.editing, self.limit = r, True, self._next_limit
            else:
                self.result = r

    # ---- several areas (the "multiarea" way) ----
    def _release_area(self, pt: QPoint):
        a, self.start = self.start, None
        if a is None:
            return
        r = self._dragged(a, pt)
        if r.width() >= MIN_SIDE and r.height() >= MIN_SIDE:  # a drag adds an area (even one that starts inside another: they may overlap)
            if len(self.areas) >= shapes.MAX_AREAS:
                self.note = f"That is the most: {shapes.MAX_AREAS} areas. Click inside one to remove it."
            else:
                self.areas.append(r)
        else:  # a click: inside an area it removes that area (the one drawn last when they overlap)
            i = self.area_at(a)
            if i is not None:
                del self.areas[i]

    def area_at(self, pt: QPoint) -> Optional[int]:
        """The place in the list of the last area drawn that holds `pt`, or None."""
        for i in range(len(self.areas) - 1, -1, -1):
            if self.areas[i].contains(pt):
                return i
        return None

    def take_areas(self):
        """Takes the areas as they are: the result is the smallest rectangle round them (the picture is made from `areas`)."""
        if not self.areas:
            self.note = "Drag to add an area first."
            return
        self.result = shapes.bounds_of(self.areas)

    # ---- a drawn shape (the "freehand" way) ----
    def _release_shape(self, pt: QPoint):
        if not self.drawing:
            return
        self.drawing = False
        shapes.add_point(self.path, pt, last=True)
        if shapes.shape_ok(self.path):
            self.result = shapes.path_box(self.path)  # (the picture is made from `path`)
        else:
            self.path = []
            self.note = "That shape is too small. Hold the button and draw a bigger one."

    # ---- adjusting the area (the `adjust` choice) ----
    def hit(self, pt: QPoint, tolerance: int = HANDLE_TOLERANCE) -> str:
        """What `pt` holds of the area being adjusted: a corner ("nw"), an edge ("n"), the inside ("move") or nothing ("")."""
        a = self.area
        if not self.editing or a is None:
            return ""
        x0, x1, y0, y1 = a.left(), a.right() + 1, a.top(), a.bottom() + 1  # (edges between pixels)
        if not (x0 - tolerance <= pt.x() <= x1 + tolerance and y0 - tolerance <= pt.y() <= y1 + tolerance):
            return ""
        # a small area is mostly handles: the tolerance is at most a third of a side, so there is still an inside to move it by
        tx, ty = min(tolerance, max(1, a.width() // 3)), min(tolerance, max(1, a.height() // 3))
        west, east = abs(pt.x() - x0) <= tx, abs(pt.x() - x1) <= tx
        north, south = abs(pt.y() - y0) <= ty, abs(pt.y() - y1) <= ty
        if west and north:
            return "nw"
        if east and north:
            return "ne"
        if west and south:
            return "sw"
        if east and south:
            return "se"
        if north:
            return "n"
        if south:
            return "s"
        if west:
            return "w"
        if east:
            return "e"
        return "move" if a.contains(pt) else ""

    def _changed(self, which: str, start: QPoint, was: QRect, pt: QPoint) -> QRect:
        """The area `was` after the pointer went from `start` to `pt` holding `which`: moved whole (kept inside its screen and the
        same size), or one or two edges moved (never smaller than MIN_SIDE, never off its screen)."""
        dx, dy = pt.x() - start.x(), pt.y() - start.y()
        b = self.room()
        if which == "move":
            x = min(max(was.x() + dx, b.left()), b.right() + 1 - was.width())
            y = min(max(was.y() + dy, b.top()), b.bottom() + 1 - was.height())
            return QRect(x, y, was.width(), was.height())
        x0, x1, y0, y1 = was.left(), was.right(), was.top(), was.bottom()
        if "w" in which:
            x0 = min(max(x0 + dx, b.left()), x1 - (MIN_SIDE - 1))
        if "e" in which:
            x1 = max(min(x1 + dx, b.right()), x0 + (MIN_SIDE - 1))
        if "n" in which:
            y0 = min(max(y0 + dy, b.top()), y1 - (MIN_SIDE - 1))
        if "s" in which:
            y1 = max(min(y1 + dy, b.bottom()), y0 + (MIN_SIDE - 1))
        free = QRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        shape = (1, 1) if self.square else self.aspect  # (Shift while holding a handle makes a square, as it does while drawing)
        return self._shaped(which, was, free, shape, b) if shape else free

    @staticmethod
    def _shaped(which: str, was: QRect, free: QRect, shape, room: QRect) -> QRect:
        """`free` (the area as the handle alone would leave it) brought to the shape `shape` (width, height): a corner keeps the opposite
        corner where it is and takes the largest area of that shape up to the pointer; an edge sets one side and the other follows,
        centered on the old area, the opposite edge staying put."""
        aw, ah = shape
        if len(which) == 2:
            anchor = QPoint(was.right() if "w" in which else was.left(), was.bottom() if "n" in which else was.top())
            corner = QPoint(free.left() if "w" in which else free.right(), free.top() if "n" in which else free.bottom())
            r = aspect_between(anchor, corner, room, shape)
            if r.width() >= MIN_SIDE and r.height() >= MIN_SIDE:
                return r
            # the pointer is at (or past) the opposite corner: the smallest area of the shape, on the handle's side of that corner
            w, h = (max(MIN_SIDE, round(MIN_SIDE * aw / ah)), MIN_SIDE) if aw >= ah else (MIN_SIDE, max(MIN_SIDE, round(MIN_SIDE * ah / aw)))
            small = QRect(anchor.x() - w + 1 if "w" in which else anchor.x(), anchor.y() - h + 1 if "n" in which else anchor.y(), w, h)
            return small if room.contains(small) else was
        if which in ("e", "w"):
            w = min(free.width(), room.width())
            h = max(MIN_SIDE, round(w * ah / aw))
            if h > room.height():
                h = room.height()
                w = max(MIN_SIDE, round(h * aw / ah))
            x = was.left() if which == "e" else was.right() + 1 - w
            y = min(max(was.top() + (was.height() - h) // 2, room.top()), room.bottom() + 1 - h)
        else:
            h = min(free.height(), room.height())
            w = max(MIN_SIDE, round(h * aw / ah))
            if w > room.width():
                w = room.width()
                h = max(MIN_SIDE, round(w * ah / aw))
            y = was.top() if which == "s" else was.bottom() + 1 - h
            x = min(max(was.left() + (was.width() - w) // 2, room.left()), room.right() + 1 - w)
        return QRect(x, y, w, h)

    def set_size(self, width: int, height: int, driver: str = ""):
        """A typed size: the top left stays, and the area is kept inside its screen. With a shape set (Settings, "Keep dragged areas this
        shape") the box that was typed in ("w" or "h") rules and the other follows."""
        if not self.editing or self.area is None:
            return
        a, b = self.area, self.room()
        most_w, most_h = b.right() + 1 - a.x(), b.bottom() + 1 - a.y()
        w = min(max(int(width), MIN_SIDE), most_w)
        h = min(max(int(height), MIN_SIDE), most_h)
        if self.aspect and driver in ("w", "h"):
            aw, ah = self.aspect
            if driver == "w":
                h = max(MIN_SIDE, round(w * ah / aw))
                if h > most_h:
                    h = most_h
                    w = max(MIN_SIDE, round(h * aw / ah))
            else:
                w = max(MIN_SIDE, round(h * aw / ah))
                if w > most_w:
                    w = most_w
                    h = max(MIN_SIDE, round(w * ah / aw))
        self.area = QRect(a.x(), a.y(), w, h)

    def move_by(self, dx: int, dy: int):
        """The arrow keys while adjusting: the whole area moves, staying inside the picture."""
        if self.editing and self.area is not None:
            self.area = self._changed("move", QPoint(0, 0), QRect(self.area), QPoint(dx, dy))

    def confirm(self):
        """Take the area as it is now."""
        if self.editing and self.area is not None:
            self.result = QRect(self.area)
            self.editing = False

    def whole(self):
        self.result = QRect(self.bounds)

    def cancel(self):
        self.canceled = True
        self.start = None
        self.drawing = False
        self._held = None

    def nudge(self, dx: int, dy: int):
        self.now = QPoint(min(max(self.now.x() + dx, 0), self.bounds.width() - 1), min(max(self.now.y() + dy, 0), self.bounds.height() - 1))


def hint_text(model: PickerModel) -> str:
    """The line shown over the picture while nothing is chosen yet."""
    if model.hint:  # a pick that is for something of its own (the place set in Settings) says so
        return model.hint
    if model.mode == "freehand":
        return "Hold the button and draw round what you want  ·  Let go to close the shape  ·  Esc: cancel"
    if model.mode == "multiarea":
        return "Drag to add an area (at most 12)  ·  Click inside one to remove it  ·  Enter: take them  ·  Esc: cancel"
    if model.mode != "region":
        return "Point at a window and click" + ("  ·  Hold Ctrl to point at a part inside it" if model.inside else "") + "  ·  Esc: cancel"
    if not model.allow_whole:
        return "Drag to choose the area to read the words of" + ("  ·  Then adjust it" if model.adjust else "") + "  ·  Esc: cancel"
    return "Drag to choose an area on one screen" + ("  ·  Then adjust it, and press Enter" if model.adjust else "") + "  ·  Enter: the whole desktop  ·  Esc: cancel"


def aspect_between(a: QPoint, b: QPoint, bounds: QRect, aspect) -> QRect:
    """The largest rectangle of the shape `aspect` (width, height) that starts at `a` and fits inside the dragged area to `b`."""
    aw, ah = aspect
    dx, dy = b.x() - a.x(), b.y() - a.y()
    w, h = abs(dx) + 1, abs(dy) + 1
    k = min(w / aw, h / ah)
    W, H = max(1, int(aw * k)), max(1, int(ah * k))
    x = a.x() if dx >= 0 else a.x() - W + 1
    y = a.y() if dy >= 0 else a.y() - H + 1
    return QRect(x, y, W, H).intersected(bounds)


def rect_between(a: QPoint, b: QPoint, bounds: QRect) -> QRect:
    """The rectangle covering both points (and the pixel under each), kept inside the picture."""
    x1, x2 = sorted((a.x(), b.x()))
    y1, y2 = sorted((a.y(), b.y()))
    return QRect(x1, y1, x2 - x1 + 1, y2 - y1 + 1).intersected(bounds)


class _Spin(QSpinBox):
    """A number box of the adjusting bar: a typed value is taken on Enter (which gives the keys back to the picker) and Esc cancels the pick."""

    entered = Signal()
    escaped = Signal()

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)  # (Tab reaches it; the overlay takes the keys on every press, so coming back to a screen does not leave them here)

    def validate(self, text, pos):
        """A QSpinBox refuses a keystroke that would pass its largest value, so "1000" became "100" and the smaller area was captured. Digits
        over the largest are let through (Intermediate) and then taken as the largest."""
        state, out, p = super().validate(text, pos)
        if state == QValidator.Invalid and text.isdecimal() and int(text) > self.maximum():  # (isdecimal: exactly what int() takes, so the digits of an Arabic or Persian Windows count, and "²" does not)
            return QValidator.Intermediate, text, pos
        return state, out, p

    def fixup(self, text):
        if text.isdecimal() and int(text) > self.maximum():
            return self.locale().toString(self.maximum())  # (in the digits the box shows)
        return super().fixup(text)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.interpretText()
            self.entered.emit()
            return
        if e.key() == Qt.Key_Escape:
            self.escaped.emit()
            return
        super().keyPressEvent(e)


class _AdjustBar(QWidget):
    """The width and height of the area being adjusted, typed, and the two buttons that end the choice. Drawn in fixed colors on the
    dimmed picture (like the rest of the picker), so it reads whatever the look is."""

    def __init__(self, overlay: "_Overlay"):
        super().__init__(overlay)
        self.setObjectName("adjustBar")
        self.setAttribute(Qt.WA_NoMousePropagation)  # (a press on its labels or padding is not a press on the picture under it)
        self.setStyleSheet("""
            #adjustBar{background:#0d132d;border:1px solid #6a76b8;border-radius:8px}
            #adjustBar QLabel{color:#ffffff;background:transparent;font-family:"Segoe UI";font-size:10pt;font-weight:600}
            #adjustBar QSpinBox{background:#1b2350;color:#ffffff;border:1px solid #6a76b8;border-radius:4px;padding:2px 4px;min-width:64px;font-family:"Segoe UI";font-size:10pt}
            #adjustBar QPushButton{background:#3b4478;color:#ffffff;border:0;border-radius:6px;padding:5px 12px;font-family:"Segoe UI";font-size:10pt;font-weight:600}
            #adjustBar QPushButton:hover{background:#4d579a}
            #adjustBar QPushButton#use{background:#ffb089;color:#1a1226}
            #adjustBar QPushButton#use:hover{background:#ffc1a3}""")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(6)
        self.width_box, self.height_box = _Spin(), _Spin()
        for box, name in ((self.width_box, "Width"), (self.height_box, "Height")):
            box.setKeyboardTracking(False)  # (a size is taken when typed in full, not after each digit)
            box.setAccessibleName(name)
            box.setToolTip(safetext.plain(name + " in pixels: type a number and press Enter to apply it (Enter again takes the area)"))
            box.entered.connect(overlay.owner.give_keys_back)
            box.escaped.connect(lambda: overlay.owner.key(Qt.Key_Escape))
        row.addWidget(QLabel(safetext.plain("Width")))
        row.addWidget(self.width_box)
        row.addWidget(QLabel(safetext.plain("Height")))
        row.addWidget(self.height_box)
        use = QPushButton("Use this area")
        use.setObjectName("use")
        cancel = QPushButton("Cancel")
        for b in (use, cancel):
            b.setFocusPolicy(Qt.NoFocus)  # (Enter and Esc stay with the picker)
            row.addWidget(b)
        use.setToolTip(safetext.plain("Enter"))
        cancel.setToolTip(safetext.plain("Esc"))
        use.clicked.connect(lambda: overlay.owner.key(Qt.Key_Return))
        cancel.clicked.connect(lambda: overlay.owner.key(Qt.Key_Escape))
        self.width_box.valueChanged.connect(lambda v: self._typed(v, "w"))
        self.height_box.valueChanged.connect(lambda v: self._typed(v, "h"))
        self.owner = overlay.owner
        self.adjustSize()

    def _typed(self, _v, driver: str = ""):
        self.owner.model.set_size(self.width_box.value(), self.height_box.value(), driver)
        self.owner.update()

    def commit(self):
        """A number typed but not yet applied (a box takes its text on Enter or when it loses focus) is applied now."""
        self.width_box.interpretText()
        self.height_box.interpretText()

    def show_area(self, area: QRect, bounds: QRect):
        """The numbers of `area`, and the largest each can be (the picture's edge). A box whose text is a number typed and not yet applied is
        left alone (setting a box rewrites its text even to the same value); one that merely has the keys is refreshed, so it never shows a
        size the area does not have (a shape, or the screen's edge, can make the area differ from what was typed)."""
        for box, value, most in ((self.width_box, area.width(), bounds.right() + 1 - area.x()), (self.height_box, area.height(), bounds.bottom() + 1 - area.y())):
            edit = box.lineEdit()
            text = edit.text()
            if text not in ("", str(box.value())) and text != box.textFromValue(box.value()):  # (a number typed and not yet applied is left alone)
                continue
            emptied = text == "" and box.hasFocus()  # (emptied to type a new number: its value and range are kept current, its text stays empty)
            box.blockSignals(True)
            edit.blockSignals(True)
            if box.maximum() != max(MIN_SIDE, most):
                box.setRange(MIN_SIDE, max(MIN_SIDE, most))
            if box.value() != value:
                box.setValue(value)
            if emptied:
                edit.clear()
            edit.blockSignals(False)
            box.blockSignals(False)


class _DoneBar(QWidget):
    """The several-areas way: how many areas there are, and the two buttons that end the choice. Drawn in fixed colors like the adjusting bar."""

    def __init__(self, overlay: "_Overlay"):
        super().__init__(overlay)
        self.setObjectName("doneBar")
        self.setAttribute(Qt.WA_NoMousePropagation)  # (a press on its label or padding is not a press on the picture under it)
        self.setStyleSheet("""
            #doneBar{background:#0d132d;border:1px solid #6a76b8;border-radius:8px}
            #doneBar QLabel{color:#ffffff;background:transparent;font-family:"Segoe UI";font-size:10pt;font-weight:600}
            #doneBar QPushButton{background:#3b4478;color:#ffffff;border:0;border-radius:6px;padding:5px 12px;font-family:"Segoe UI";font-size:10pt;font-weight:600}
            #doneBar QPushButton:hover{background:#4d579a}
            #doneBar QPushButton#use{background:#ffb089;color:#1a1226}
            #doneBar QPushButton#use:hover{background:#ffc1a3}""")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(8)
        self.count = QLabel(safetext.plain(""))
        row.addWidget(self.count)
        self.done = QPushButton("Done")
        self.done.setObjectName("use")
        cancel = QPushButton("Cancel")
        for b in (self.done, cancel):
            b.setFocusPolicy(Qt.NoFocus)  # (Enter and Esc stay with the picker)
            row.addWidget(b)
        self.done.setToolTip(safetext.plain("Enter"))
        cancel.setToolTip(safetext.plain("Esc"))
        self.done.clicked.connect(lambda: overlay.owner.key(Qt.Key_Return))
        cancel.clicked.connect(lambda: overlay.owner.key(Qt.Key_Escape))
        self.set_count(0)

    def set_count(self, n: int):
        self.count.setText("1 area" if n == 1 else f"{n} areas")
        self.adjustSize()


class _Overlay(QWidget):
    """One screen's share of the picker: that screen's part of the frozen picture, dimmed. Every screen has its own, so each one
    uses its own scale (a window across screens of different sharpness cannot map pixels exactly)."""

    def __init__(self, owner: "Picker", geometry: QRect, ratio: float, img_rect: QRect):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.owner = owner
        self.ratio = ratio
        self.img_rect = img_rect  # this screen's part of the picture, in picture pixels
        self._shape_cache = None  # the freehand line as painted so far (see _paint_shape)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)  # (a click on the picture takes the keys back from a box: Enter and the arrows are the picker's)
        self.setCursor(contrast_cross_cursor())
        self.setGeometry(geometry)
        self.bar = _AdjustBar(self) if owner.model.adjust else None
        self._bar_state = None  # what the bar was last placed for
        if self.bar is not None:
            self.bar.hide()
        self.done_bar = _DoneBar(self) if owner.model.mode == "multiarea" else None  # (the several-areas way: its count and buttons)
        if self.done_bar is not None:
            self.done_bar.hide()

    def to_img(self, p: QPointF) -> QPoint:
        r = self.img_rect
        x = r.x() + int(p.x() * self.ratio)
        y = r.y() + int(p.y() * self.ratio)
        return QPoint(min(max(x, r.left()), r.right()), min(max(y, r.top()), r.bottom()))

    def to_view(self, r: QRect) -> QRectF:
        o = self.img_rect
        return QRectF((r.x() - o.x()) / self.ratio, (r.y() - o.y()) / self.ratio, r.width() / self.ratio, r.height() / self.ratio)

    def paintEvent(self, _):
        owner, model = self.owner, self.owner.model
        p = QPainter(self)
        whole = QRectF(0, 0, self.width(), self.height())
        p.drawImage(whole, owner.image, QRectF(self.img_rect))
        p.fillRect(self.rect(), QColor(0, 0, 0, 120))
        if model.mode == "multiarea":
            self._paint_areas(p, whole)
        if model.mode == "freehand":
            self._paint_shape(p, whole)
        r = model.current()
        shown = r is not None and r.intersects(self.img_rect)
        if shown:
            v = self.to_view(r)
            p.setClipRect(v)
            p.drawImage(whole, owner.image, QRectF(self.img_rect))
            p.setClipping(False)
            p.setPen(QPen(QColor("#2f9bff"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(v)
            if model.adjusting():  # (its size is in the bar; the handles show where it can be held)
                p.setPen(QPen(QColor("#2f9bff"), 2))
                p.setBrush(QColor("#ffffff"))
                for c in self.handle_points(v):
                    p.drawRect(QRectF(c.x() - HANDLE_DRAW / 2, c.y() - HANDLE_DRAW / 2, HANDLE_DRAW, HANDLE_DRAW))
            else:
                label = f"{r.width()} × {r.height()}"
                p.setFont(QFont("Segoe UI", 10, QFont.Bold))
                tw = p.fontMetrics().horizontalAdvance(label) + 14
                ly = v.top() - 24 if v.top() > 26 else v.bottom() + 4
                p.fillRect(QRectF(v.left(), ly, tw, 20), QColor("#2f9bff"))
                p.setPen(QColor("#04121f"))
                p.drawText(QRectF(v.left(), ly, tw, 20), Qt.AlignCenter, label)
        elif r is None and not model.drawing:
            p.setFont(QFont("Segoe UI", 12))
            p.setPen(QColor("#ffffff"))
            p.drawText(self.rect().adjusted(0, 24, 0, 0), Qt.AlignHCenter | Qt.AlignTop, hint_text(model))
            if model.note:  # what was not taken, in a plain sentence under the hint
                p.setPen(QColor("#ffb089"))
                p.drawText(self.rect().adjusted(0, 52, 0, 0), Qt.AlignHCenter | Qt.AlignTop, model.note)
        if model.mode in ("region", "multiarea") and not model.adjusting() and self.img_rect.contains(model.now):
            self._paint_loupe(p)
        p.end()

    def _paint_shape(self, p: QPainter, whole: QRectF):
        """The line drawn so far, bright, with the picture inside the shape (as it would close now) not dimmed."""
        owner, model = self.owner, self.owner.model
        path = model.path
        if len(path) < 2:
            self._shape_cache = None  # (no line any more: its pictures are let go of)
            return
        o = self.img_rect
        cache = self._shape_cache  # the line is extended by the points that came since the last paint (not built again from every point at every mouse move)
        key = (o.x(), o.y(), o.width(), o.height(), self.ratio)
        if cache is None or cache["src"] is not path or cache["key"] != key or cache["n"] > len(path):
            first = path[0]
            line = QPainterPath()
            line.moveTo(QPointF((first.x() - o.x()) / self.ratio, (first.y() - o.y()) / self.ratio))
            cache = self._shape_cache = {"src": path, "key": key, "n": 1, "line": line, "box": QRect(first, first), "layer": None, "edge": None, "drawn": 1}
        line = cache["line"]
        for q in path[cache["n"]:]:
            line.lineTo(QPointF((q.x() - o.x()) / self.ratio, (q.y() - o.y()) / self.ratio))
            cache["box"] = cache["box"].united(QRect(q, q))
        cache["n"] = len(path)
        if not cache["box"].adjusted(0, 0, 1, 1).intersects(o):  # the shape is on another screen: nothing to draw here
            return
        if cache["layer"] is None:  # (the two pictures are made only here: on the screen the line is on, and not before it reaches it)
            dpr = self.devicePixelRatioF()
            layer = QImage(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)), QImage.Format_ARGB32_Premultiplied)
            layer.setDevicePixelRatio(dpr)
            layer.fill(0)
            cache["layer"], cache["edge"] = layer, layer.copy()  # (the dark edges are kept apart from the bright line: a new piece's edge never lies over the line that is already there)
        pts_first, pts_last = line.elementAt(0), line.elementAt(line.elementCount() - 1)
        closed = QPainterPath(line)
        closed.closeSubpath()
        closed.setFillRule(Qt.WindingFill)
        p.setClipPath(closed)
        p.drawImage(whole, owner.image, QRectF(self.img_rect))
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        self._extend_layer(cache, line)  # (only the part of the line that came since the last paint is drawn; the rest is the picture kept from before)
        dpr = cache["layer"].devicePixelRatio()
        where = line.boundingRect().adjusted(-4, -4, 4, 4).intersected(QRectF(self.rect()))  # (only the box of the line is blended: a short stroke costs little on a big screen)
        if not where.isEmpty():
            dev = QRectF(where.x() * dpr, where.y() * dpr, where.width() * dpr, where.height() * dpr).toAlignedRect()  # (whole device pixels: at 125% a fractional start would resample the line and make it wobble)
            source = QRectF(dev)
            target = QRectF(dev.x() / dpr, dev.y() / dpr, dev.width() / dpr, dev.height() / dpr)
            p.drawImage(target, cache["edge"], source)
            p.drawImage(target, cache["layer"], source)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#ffe14d"), 1, Qt.DashLine))  # where the shape will close
        p.drawLine(QPointF(pts_last.x, pts_last.y), QPointF(pts_first.x, pts_first.y))
        p.setRenderHint(QPainter.Antialiasing, False)

    def _extend_layer(self, cache: dict, line: QPainterPath):
        """Draws the new pieces of the line into the two transparent pictures kept for this stroke: the dark edge, and the bright line."""
        total = line.elementCount()
        if cache["drawn"] >= total:
            return
        piece = QPainterPath()
        el = line.elementAt(max(0, cache["drawn"] - 1))
        piece.moveTo(el.x, el.y)
        for i in range(cache["drawn"], total):
            el = line.elementAt(i)
            piece.lineTo(el.x, el.y)
        for image, pen in ((cache["edge"], QPen(QColor("#04121f"), 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)),  # (a dark edge under the bright line: it reads on a light picture and a dark one)
                           (cache["layer"], QPen(QColor("#ffe14d"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))):
            lp = QPainter(image)
            try:
                lp.setRenderHint(QPainter.Antialiasing)
                lp.setBrush(Qt.NoBrush)
                lp.setPen(pen)
                lp.drawPath(piece)
            finally:
                lp.end()
        cache["drawn"] = total

    def _paint_areas(self, p: QPainter, whole: QRectF):
        """The areas added so far: undimmed, outlined, and numbered in the order they were drawn."""
        owner, model = self.owner, self.owner.model
        shown = [(n, self.to_view(a)) for n, a in enumerate(model.areas, 1) if a.intersects(self.img_rect)]
        if not shown:
            return
        clip = QPainterPath()
        clip.setFillRule(Qt.WindingFill)  # (where two areas overlap it is all undimmed: the picture takes that part)
        for _n, v in shown:
            clip.addRect(v)
        p.setClipPath(clip)
        p.drawImage(whole, owner.image, QRectF(self.img_rect))
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        for n, v in shown:
            p.setPen(QPen(QColor("#2f9bff"), 2))
            p.drawRect(v)
            badge = QRectF(v.left(), v.top(), p.fontMetrics().horizontalAdvance(str(n)) + 14, 20)
            p.fillRect(badge, QColor("#2f9bff"))
            p.setPen(QColor("#04121f"))
            p.drawText(badge, Qt.AlignCenter, str(n))

    @staticmethod
    def handle_points(v: QRectF):
        """The eight places a handle is drawn, going round from the top left corner."""
        cx, cy = v.center().x(), v.center().y()
        return [QPointF(v.left(), v.top()), QPointF(cx, v.top()), QPointF(v.right(), v.top()), QPointF(v.right(), cy),
                QPointF(v.right(), v.bottom()), QPointF(cx, v.bottom()), QPointF(v.left(), v.bottom()), QPointF(v.left(), cy)]

    def sync_done_bar(self):
        """The several-areas bar: on the screen of the area drawn last, at the bottom (at the top, when the area is in the way)."""
        bar, model = self.done_bar, self.owner.model
        last = model.areas[-1] if model.areas else None
        if last is None or self.owner.home_of(last) is not self:
            bar.hide()
            return
        bar.set_count(len(model.areas))
        w, h = bar.width(), bar.height()
        x = (self.width() - w) // 2
        y = self.height() - h - 24
        if QRect(x, y, w, h).intersects(self.to_view(last).toRect()):
            y = 80
        bar.move(max(4, x), y)
        bar.show()
        bar.raise_()

    def sync_bar(self):
        """Shows the bar on the screen that holds most of the area, just under it (above it, or inside it, when there is no room)."""
        bar, model = self.bar, self.owner.model
        if self.done_bar is not None:
            self.sync_done_bar()
        r = model.area if model.adjusting() else None  # (hidden while a new area is being drawn)
        if bar is None or r is None or not self.owner.home_of(r) is self:
            if bar is not None:
                bar.hide()
                self._bar_state = None
            return
        state = (r.x(), r.y(), r.width(), r.height(), self.width(), self.height())
        if bar.isVisible() and state == self._bar_state:  # nothing changed (this runs on every mouse move): leave the bar and its boxes be
            return
        self._bar_state = state
        bar.show_area(r, model.room())
        v = self.to_view(r)
        bar.adjustSize()
        w, h = bar.width(), bar.height()
        x = min(max(v.left(), 4), max(4, self.width() - w - 4))
        y = v.bottom() + 8
        if y + h > self.height() - 4:
            y = v.top() - 8 - h
            if y < 4:
                y = max(4, v.bottom() - h - 8)
        bar.move(int(x), int(y))
        bar.show()
        bar.raise_()

    def _paint_loupe(self, p: QPainter):
        """A magnifier beside the pointer: the pixels under it enlarged, with the pointer's position and the color there."""
        owner, model = self.owner, self.owner.model
        src = model.loupe()
        zoom = 9
        box = src.width() * zoom, src.height() * zoom
        o = self.img_rect
        cx, cy = (model.now.x() - o.x()) / self.ratio, (model.now.y() - o.y()) / self.ratio
        x, y = cx + 22, cy + 22
        if x + box[0] > self.width():
            x = cx - 22 - box[0]
        if y + box[1] + 22 > self.height():
            y = cy - 22 - box[1] - 22
        target = QRectF(x, y, box[0], box[1])
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawImage(target, owner.image, QRectF(src))
        p.restore()
        p.setPen(QPen(QColor("#ffffff"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(target)
        mid = QRectF(x + (model.now.x() - src.x()) * zoom, y + (model.now.y() - src.y()) * zoom, zoom, zoom)
        p.setPen(QPen(QColor("#ff3b30"), 1))
        p.drawRect(mid)
        c = owner.image.pixelColor(model.now)
        label = f"{model.now.x()}, {model.now.y()}   {c.name().upper()}"
        p.setFont(QFont("Segoe UI", 9))
        p.fillRect(QRectF(x, y + box[1], box[0], 22), QColor(0, 0, 0, 200))
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(x, y + box[1], box[0], 22), Qt.AlignCenter, label)

    def mousePressEvent(self, e):
        self.setFocus()  # (applies a number typed in a box, which loses the keys)
        if e.button() == Qt.RightButton:
            self.owner.model.cancel()
            return self.owner._finish()
        if e.button() != Qt.LeftButton:  # (a middle or side button starts nothing: only the left one ends a drag, so it would never end)
            return
        self.owner.model.press(self.to_img(e.position()), self.tolerance(), self.img_rect)
        self.owner.update()

    def tolerance(self) -> int:
        return max(4, int(round(HANDLE_TOLERANCE * self.ratio)))

    def mouseMoveEvent(self, e):
        m = self.owner.model
        m.square = bool(e.modifiers() & Qt.ShiftModifier)
        m.hover(self.to_img(e.position()))
        self.owner.ctrl_is(bool(e.modifiers() & Qt.ControlModifier))
        if m.editing and m._held is None:
            self.setCursor(CURSORS.get(m.hit(m.now, self.tolerance()), contrast_cross_cursor()) if not m.new_drag() else contrast_cross_cursor())
        self.owner.update()

    def mouseDoubleClickEvent(self, e):
        m = self.owner.model
        if e.button() == Qt.LeftButton and m.editing and m.hit(self.to_img(e.position()), self.tolerance()) == "move":
            self.owner.take()
            return
        self.mousePressEvent(e)  # (the second press of a quick click-and-drag arrives as a double click: it is a press like any other)

    def mouseReleaseEvent(self, e):
        self.owner.model.square = bool(e.modifiers() & Qt.ShiftModifier)
        if e.button() == Qt.LeftButton:
            self.owner.model.release(self.to_img(e.position()))
            self.owner.update()
            self.owner._finish()

    def keyPressEvent(self, e: QKeyEvent):
        if e.key() == Qt.Key_Control:
            return self.owner.ctrl_is(True, fresh=not e.isAutoRepeat())
        self.owner.key(e.key(), e.modifiers())

    def keyReleaseEvent(self, e: QKeyEvent):
        if e.key() == Qt.Key_Control:
            self.owner.ctrl_is(False)

    def wheelEvent(self, e):
        m = self.owner.model
        if m.inside_shown():
            m.wheel(e.angleDelta().y())
            self.owner.update()
            e.accept()

    def closeEvent(self, e):
        # closed from outside (Alt+F4, another program): that is a cancel, so whoever waits for the picker is told
        try:
            if not self.owner._done:
                self.owner.model.cancel()
                self.owner._finish()
        except RuntimeError:  # the Picker was already deleted (its screen picture let go of): nobody is waiting for it any more
            pass
        super().closeEvent(e)


class Picker(QObject):
    """The overlay over every screen. Emits `picked` with the chosen rectangle in picture pixels, or `canceled`.

    `screens` are the screens as Qt reports them (a position in desktop pixels, a size already scaled, and the scale);
    `origin` is where the picture's top left sits on the desktop."""

    picked = Signal(QRect)
    canceled = Signal()

    def __init__(self, image: QImage, model: PickerModel, screens, origin: QPoint = QPoint(0, 0), finder=None):
        super().__init__()
        self.image = image
        self.model = model
        self.origin = origin  # where the picture's top left sits on the desktop
        self.finder = finder if model.inside else None  # (inside.InsideFinder: asks which part of a window is under the pointer)
        self._asked: Optional[tuple] = None  # the window and the point the finder was last asked about
        self._ctrl_was_up = False  # Ctrl has been up since the picker opened (a hotkey with Ctrl in it leaves it held)
        if self.finder is not None:
            self.finder.found.connect(self._found)
        self._done = False
        self.overlays: List[_Overlay] = []
        for geometry, ratio in screens:
            img_rect = physical_rect(geometry, ratio).translated(-origin).intersected(QRect(0, 0, image.width(), image.height()))
            if img_rect.width() > 0 and img_rect.height() > 0:
                self.overlays.append(_Overlay(self, geometry, ratio, img_rect))

    def update(self):
        for o in self.overlays:
            o.sync_bar()
            o.update()

    def home_of(self, area: QRect):
        """The overlay (screen) that holds the most of `area`: the one that shows its bar."""
        best, best_size = None, -1
        for o in self.overlays:
            r = area.intersected(o.img_rect)
            size = max(0, r.width()) * max(0, r.height())
            if size > best_size:
                best, best_size = o, size
        return best

    def ctrl_is(self, on: bool, fresh: bool = False):
        """Ctrl went down or up (or was seen held on a mouse move): a window pick narrows to a part, or goes back to the whole window.
        A Ctrl that was already held when the picker opened (it is part of the hotkey) does not count until it has been let go once."""
        m = self.model
        if not m.inside:
            return
        if fresh or not on:
            self._ctrl_was_up = True
        if on and not self._ctrl_was_up:
            return
        was = m.ctrl
        m.set_ctrl(on)
        if on:
            self._ask_parts(force=not was)
        elif was:
            self._asked = None
        self.update()

    def _ask_parts(self, force: bool = False):
        w = self.model.window_under()
        if self.finder is None or w is None:
            return
        now = self.model.now
        if not force and self._asked is not None and self._asked[0] == w.hwnd and (now - self._asked[1]).manhattanLength() < 3:
            return
        self._asked = (w.hwnd, QPoint(now))
        self.finder.request(w.hwnd, now.x() + self.origin.x(), now.y() + self.origin.y())

    def _found(self, hwnd: int, x: int, y: int, rects):
        shift = -self.origin
        self.model.set_parts(hwnd, [QRect(l, t, r - l, b - t).translated(shift) for (l, t, r, b) in rects])
        self.update()

    def take(self):
        """Takes the area as it is now: a number that was typed and not yet applied counts."""
        if not self.model.adjusting():
            return
        for o in self.overlays:
            if o.bar is not None:
                o.bar.commit()
        self.model.confirm()
        self._finish()

    def give_keys_back(self):
        """A number was typed and taken: Enter, Esc and the arrows go to the picker again."""
        home = self.home_of(self.model.area) if self.model.area is not None else None
        if home is not None:
            home.setFocus()
            home.activateWindow()

    def grab(self):
        return self.overlays[0].grab()

    def show(self):
        if not self.overlays:  # no screen shows any of the picture (the screens changed since it was taken): nothing to choose from
            self.model.cancel()
            self._finish()
            return
        for o in self.overlays:
            o.show()

    def close(self):
        for o in self.overlays:
            o.close()
        self.overlays = []
        if self.finder is not None:
            self.finder.close()

    def key(self, k: int, modifiers=Qt.NoModifier):
        m = self.model
        if k == Qt.Key_Escape:
            m.cancel()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            if m.editing:  # an area is on the screen: Enter takes it (with a number typed and not yet applied); not while a new one is being drawn
                if m.adjusting():
                    for o in self.overlays:
                        if o.bar is not None:
                            o.bar.commit()
                    m.confirm()
            elif m.mode == "multiarea":  # the areas drawn so far are taken (none yet: it says so)
                m.take_areas()
            elif m.mode == "region" and m.allow_whole:  # in window mode Enter has no meaning (it would give a plain whole-desktop picture)
                m.whole()
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            dx = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(k, 0)
            dy = {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(k, 0)
            if m.editing:  # the area moves (10 pixels with Shift); the hidden old one does not while a new one is being drawn
                if m.adjusting():
                    step = 10 if modifiers & Qt.ShiftModifier else 1
                    m.move_by(dx * step, dy * step)
            else:
                m.nudge(dx, dy)
            self.update()
            return
        self._finish()

    def _finish(self):
        if self._done:
            return
        if self.model.result is not None:
            self._done = True
            for o in self.overlays:  # (what happens next may ask a question, and a dialog must not sit under the frozen, always-on-top picture)
                o.hide()
            self.picked.emit(self.model.result)
            self.close()
        elif self.model.canceled:
            self._done = True
            self.canceled.emit()
            self.close()

    def show_on_top(self):
        self.show()
        for o in self.overlays:
            o.raise_()
        if self.overlays:
            first = next((o for o in self.overlays if o.geometry().contains(QCursor.pos())), self.overlays[0])
            first.activateWindow()
            first.setFocus()
