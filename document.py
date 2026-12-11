"""The document model of Sidenote: one captured picture plus what is drawn on it.

Everything is in picture pixels. The picture (`base`) is the only thing that carries pixels from the screen; the
annotations are plain numbers and text. Redaction changes `base` itself (see `redact`), so what was blacked out or
blacked out is gone from the document, from the autosaved copy and from every export.
"""
from __future__ import annotations

import base64
import copy
import json
import re
import math
import uuid
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import List, Optional, Tuple

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from fillin import AROUND  # (the one place the word is defined; canvas.py and the tests still take it from here)

DEFAULT_COLORS = ["#ff3b30", "#ff9f0a", "#ffd60a", "#30d158", "#2f9bff", "#bf5af2", "#ffffff", "#111111"]
SCHEMA = 1
MAX_ITEMS = 2000
MAX_TEXT = 4000
MAX_TAGS = 20
MAX_TAG = 40
MAX_APP = 120
MAX_JOIN_NOTE = 600  # the note a scrolling capture keeps when its join was not fully checked (see Document.join_warning)
MAX_BLURS = 20  # a blur is softened again at every repaint: more than this is refused (and left out of a saved file)
MAX_TAILS = 4  # a text mark with tails is a callout: where each tail points (Item.points)
MAX_BLURS_LOADED = 100  # a saved capture may hold more than a new one may be given (older versions had no limit)
MAX_TOTAL_TEXT_LOADED = 60000
MAX_TOTAL_TEXT = 12000  # letters drawn on the picture in all its text marks (each costs a dozen passes when outlined)
MAX_TITLE = 200
REDACT_MODES = ("block",)  # the only redaction: a solid black box (a pixelate can be reversed, so it is not offered as a redaction)
MAX_PIXELS = 120_000_000  # the biggest picture the program keeps (the library refuses to read more)
PIXEL_EFFECTS = ("simplify", "remove_background", "perspective")  # effects that change what a control looks like (a step's words are replaced when they do)
LINE_KINDS = ("arrow", "line")  # two end points, with a style at each end
BOX_KINDS = ("box", "ellipse", "rounded", "highlight", "blur", "magnify", "spotlight")  # a rectangle given by two corners
LENS_KINDS = ("magnify", "spotlight")  # these read the picture under them
MAX_LENSES = 10  # magnifying lenses and spotlights are drawn from the picture at every repaint: more than this is refused
MAX_SPOTLIGHTS = 3
MIN_ZOOM, MAX_ZOOM = 1.2, 8.0
SHAPE_KINDS = ("box", "ellipse", "rounded")  # the ones that can have an outline style and a fill
DASHES = ("solid", "dash", "dot")
END_STYLES = ("none", "arrow", "round", "tee")
ALIGNS = ("left", "center", "right")
MIN_BLUR = 6.0  # weaker than this still shows what is under it
PIN_SHAPES = ("circle", "square", "pointed")
PIN_LABELS = ("number", "letter")
MAX_PIN_START = 999
MAX_CURSORS = 20  # mouse pointers on one picture (each is a small picture drawn at every repaint)
MAX_CURSOR_SIDE = 512  # the biggest a pointer's picture may be, in pixels each way
MAX_CURSOR_TOTAL = 3_000_000  # characters of all the pointers' pictures on one document together (a saved document bigger than store.MAX_JSON is not ours: the capture would vanish from the library)
MAX_CURSOR_PNG = 1_500_000  # characters of the pointer's picture as the program keeps it (a PNG written in base 64: a 512 x 512 one of noise would be a megabyte)


# (the words and their replacement of every step-words removal this session: the object clipboard is scrubbed with them)
REMOVED_STEP_WORDS: list = []


@dataclass
class Item:
    """One thing drawn on the picture. `kind` is pin, arrow, box, highlight, pen or text."""

    kind: str
    color: str = "#ff3b30"
    width: float = 4.0
    x: float = 0.0  # pin / text anchor, arrow start, rectangle left
    y: float = 0.0
    x2: float = 0.0  # arrow end, rectangle right
    y2: float = 0.0
    text: str = ""  # a pin's note, a text item's words
    size: float = 22.0  # text size in picture pixels
    points: List[List[float]] = field(default_factory=list)  # pen strokes
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    opacity: float = 1.0  # 0.1 .. 1: how solid the whole mark is
    dash: str = "solid"  # solid, dash, dot: for lines and outlines
    shadow: bool = False  # a soft drop shadow behind the mark
    shadow_dir: str = "1,1"  # where the shadow falls: "dx,dy", each -1, 0 or 1 (1,1 is bottom right, as it always was; see clean_shadow_dir)
    fill: str = ""  # a color inside a shape (box, ellipse, rounded box); "" for none
    start: str = "none"  # the start of an arrow or line: none, arrow, round, tee
    end: str = "arrow"  # its end: the same choices ("arrow" is what an arrow has always had)
    font: str = ""  # a text mark's font family ("" for the program's own)
    bold: bool = True  # (text marks have always been bold)
    italic: bool = False
    underline: bool = False
    outline: str = ""  # a color round the letters, "" for none
    outline_w: float = 0.0  # how thick that outline is, in picture pixels
    align: str = "left"  # left, center, right
    bg: bool = True  # the colored box behind the words (off: just the letters, in the mark's color)
    amount: float = 12.0  # how strong a blur is (6 .. 40)
    shape: str = "circle"  # a pin's badge: circle, square, pointed; a lens or spotlight: circle (round) or square
    zoom: float = 2.5  # how many times a magnifying lens enlarges what is under it
    png: str = ""  # a mouse pointer's picture: a PNG, written in base 64 (so it is kept in the library and the project file like any other mark)
    hot_x: float = 0.0  # where the pointer's point is inside that picture (x, y of the mark is where the point is on the capture)
    hot_y: float = 0.0

    KINDS = ("pin", "arrow", "line", "box", "ellipse", "rounded", "highlight", "blur", "pen", "text", "magnify", "spotlight", "cursor")

    def cursor_rect(self) -> QRect:
        """Where a mouse pointer's picture lies on the capture (an empty rectangle for anything else, or a picture that cannot be read)."""
        size = cursor_size(self.png) if self.kind == "cursor" else None
        if size is None:
            return QRect()
        return QRect(round(self.x - self.hot_x), round(self.y - self.hot_y), size[0], size[1])

    def rect(self) -> QRect:
        """The rectangle of a box or highlight, normalised."""
        x1, x2 = sorted((self.x, self.x2))
        y1, y2 = sorted((self.y, self.y2))
        return QRect(round(x1), round(y1), round(x2 - x1), round(y2 - y1))

    def mapped(self, fn) -> "Item":
        """A copy with every point of the mark sent through `fn(x, y) -> (x, y)` (for a rotation, a flip or a resize)."""
        c = copy.deepcopy(self)
        c.x, c.y = fn(c.x, c.y)
        c.x2, c.y2 = fn(c.x2, c.y2)
        c.points = [list(fn(px, py)) for px, py in c.points]
        return c

    def moved(self, dx: float, dy: float) -> "Item":
        c = copy.deepcopy(self)
        c.x += dx
        c.y += dy
        c.x2 += dx
        c.y2 += dy
        c.points = [[px + dx, py + dy] for px, py in c.points]
        return c


def cursor_size(png) -> Optional[Tuple[int, int]]:
    """(width, height) of a mouse pointer's picture kept in a mark, read from the PNG's own header without decoding it; None when it is not a PNG, is empty,
    or is bigger than MAX_CURSOR_SIDE either way (such a mark is never kept)."""
    if not isinstance(png, str) or not png or len(png) > MAX_CURSOR_PNG:
        return None
    try:
        head = base64.b64decode(png[:44], validate=True) if len(png) >= 44 else base64.b64decode(png, validate=True)
    except (ValueError, TypeError):
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    w, h = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return (w, h) if 1 <= w <= MAX_CURSOR_SIDE and 1 <= h <= MAX_CURSOR_SIDE else None


def cursor_to_png(img: QImage) -> str:
    """A mouse pointer's picture as a mark keeps it ("" when it is empty or bigger than MAX_CURSOR_SIDE)."""
    if img.isNull() or img.width() > MAX_CURSOR_SIDE or img.height() > MAX_CURSOR_SIDE:
        return ""
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.convertToFormat(QImage.Format_ARGB32).save(buf, "PNG")
    return base64.b64encode(bytes(buf.data())).decode("ascii")


@lru_cache(maxsize=32)
def cursor_picture(png: str) -> QImage:
    """The picture of a mouse pointer mark (a null picture when it cannot be read). Kept for a while: it is drawn at every repaint."""
    if cursor_size(png) is None:
        return QImage()
    img = QImage()
    try:
        img.loadFromData(base64.b64decode(png), "PNG")
    except ValueError:
        return QImage()
    return img.convertToFormat(QImage.Format_ARGB32) if not img.isNull() else QImage()


def clean_tags(value) -> List[str]:
    """A tag list from a saved file or the person's typing: each tag trimmed, lower-cased, without commas, no duplicates, bounded."""
    out: List[str] = []
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        return out
    for t in value:
        if not isinstance(t, str):
            continue
        t = " ".join(t.replace(",", " ").split()).lower()[:MAX_TAG].strip()
        if t and t not in out:
            out.append(t)
        if len(out) >= MAX_TAGS:
            break
    return out


def _valid_color(value: str, fallback: str = "#ff3b30") -> str:
    c = QColor(value) if isinstance(value, str) else QColor()
    return c.name() if c.isValid() else fallback


def _finite(v) -> float:
    """A number from a saved file; NaN and infinity (which JSON readers let through) are refused, not trusted."""
    f = float(v)
    if not math.isfinite(f):
        raise ValueError("not a finite number")
    return f


class Document:
    """A capture: the picture, the title and the annotations, with undo and redo."""

    def __init__(self, base: QImage, title: str = ""):
        self.base = base.convertToFormat(QImage.Format_ARGB32)
        self.title = title
        self.items: List[Item] = []
        self.created = 0.0
        self.id = uuid.uuid4().hex[:12]
        self.clip = ""  # what of this capture was last put on the clipboard: "" nothing, "base" the plain picture, "picture" the exported one
        self.clip_level = 0  # the level the clipboard copy above was made at
        self.clip_area: Optional[QRect] = None  # for words read from the picture ("text"): the area they came from (None: the whole picture)
        self.redacted: List[Tuple[int, QRect]] = []  # (the level it brought the picture to, the area) of each redaction made in this session
        self.tags: List[str] = []  # the person's own labels for finding it again (library)
        self.source_app = ""  # the program that was in front when it was captured ("chrome", "Code"), "" when unknown
        self.join_warning = ""  # a scrolling capture whose join was cut short or did not line up at every seam: what was said at the time ("" when it is as taken)
        self.step: Optional[dict] = None  # a recorded step (steps.py): its number, verb, the words and where on the picture they came from
        self.fill_note = ""  # how the last fill from around was done (or why it could not be): the canvas says it
        self.notice = ""  # something the person should be told after the last change ("Step words removed"); taken by take_notice()
        self.edits = 0  # counts every step taken, undone or redone (a run of style changes ends when this moves on its own)
        self.pin_label = "number"  # pins are numbered 1, 2, 3 or lettered A, B, C
        self.pin_start = 1  # and begin at this value
        self.level = 0  # how many redactions the picture in hand has (undo and redo move it with the picture)
        self._rev_counter = 0  # (a shape id is never used twice: an undone crop brings back its own id, not a new one)
        self.geometry_rev = 0  # counts every change of the picture's shape (crop, resize, expand, turn, flip): words copied from it are checked against it
        self._undo: list = []
        self._redo: list = []

    # ---- undo ----
    def _new_shape(self):
        """A change of the picture's shape gets an id no shape had before."""
        self._rev_counter += 1
        self.geometry_rev = self._rev_counter

    def _snapshot(self):
        return (self.base, copy.deepcopy(self.items), self.title, self.level, (self.pin_label, self.pin_start), copy.deepcopy(self.step), self.geometry_rev)

    def _restore(self, snap):
        self.base, self.items, self.title, self.level, (self.pin_label, self.pin_start), self.step = snap[:6]
        self.geometry_rev = snap[6]  # the shape this picture had when the step was taken
        self.edits += 1

    def checkpoint(self):
        """Call before a change: what is there now can be returned to."""
        self._undo.append(self._snapshot())
        del self._undo[:-100]
        self._redo.clear()
        self.edits += 1

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(self._snapshot())
            self._restore(self._undo.pop())

    def redo(self):
        if self._redo:
            self._undo.append(self._snapshot())
            self._restore(self._redo.pop())

    def redo_steps(self) -> list:
        """What redo holds now (a drag keeps it to give back if the drag is canceled)."""
        return list(self._redo)

    def rollback(self, redo: Optional[list] = None):
        """Takes back the last change as if it had never been made: for a drag that was canceled. `redo` is what redo held before."""
        if self._undo:
            snap = self._undo.pop()
            if snap[3] >= self.level:  # a redaction is final: a cancel never goes back past it
                self._restore(snap)
            if redo is not None:
                self._redo = [s for s in redo if s[3] >= self.level]  # and Redo never brings back a picture from before it

    def seal(self):
        """Redactions are final once written (every writer calls this first, see store.save and the export functions): every undo
        step that still holds a picture from before the latest redaction is dropped, together with all older ones, so nothing can
        bring the unredacted pixels back, and no later save can put them on the disk again."""
        cut = -1
        for i, snap in enumerate(self._undo):
            if snap[3] < self.level:
                cut = i
        if cut >= 0:
            del self._undo[: cut + 1]
        self._redo = [s for s in self._redo if s[3] >= self.level]  # a state that is ahead of the redaction is not older than it

    def is_sealed(self) -> bool:
        """Whether no undo or redo step holds a picture with fewer redactions than the one in hand."""
        return all(s[3] >= self.level for s in self._undo) and all(s[3] >= self.level for s in self._redo)

    def forget_history(self):
        """Drops what undo remembers: after this a redaction cannot be taken back, even in this session."""
        self._undo.clear()
        self._redo.clear()

    # ---- items ----
    def _text_total(self) -> int:
        return sum(len(i.text) for i in self.items if i.kind == "text")

    def _admit(self, item: Item, extra=()):
        """Checks a new mark against the limits (`extra`: marks being added together with it) and trims its text to fit."""
        if len(self.items) + len(extra) >= MAX_ITEMS:
            raise ValueError("Too many marks on one picture.")
        if item.kind == "blur" and sum(1 for i in (*self.items, *extra) if i.kind == "blur") >= MAX_BLURS:
            raise ValueError(f"Too many blurs on one picture (at most {MAX_BLURS}).")
        if item.kind == "magnify" and sum(1 for i in (*self.items, *extra) if i.kind == "magnify") >= MAX_LENSES:
            raise ValueError(f"Too many magnifying lenses on one picture (at most {MAX_LENSES}).")
        if item.kind == "spotlight" and sum(1 for i in (*self.items, *extra) if i.kind == "spotlight") >= MAX_SPOTLIGHTS:
            raise ValueError(f"Too many spotlights on one picture (at most {MAX_SPOTLIGHTS}).")
        if item.kind == "cursor":
            if cursor_size(item.png) is None:
                raise ValueError("That mouse pointer has no picture.")
            if sum(1 for i in (*self.items, *extra) if i.kind == "cursor") >= MAX_CURSORS:
                raise ValueError(f"Too many mouse pointers on one picture (at most {MAX_CURSORS}).")
            if sum(len(i.png) for i in (*self.items, *extra) if i.kind == "cursor") + len(item.png) > MAX_CURSOR_TOTAL:
                raise ValueError("The mouse pointers on this picture are already as big as they may be together.")
        item.zoom = min(max(item.zoom, MIN_ZOOM), MAX_ZOOM)
        item.text = item.text[:MAX_TEXT]
        if item.kind == "text":
            item.points = item.points[:MAX_TAILS]
            used = self._text_total() + sum(len(i.text) for i in extra if i.kind == "text")
            room = max(0, MAX_TOTAL_TEXT - used)
            if item.text and room == 0:
                raise ValueError(f"There is too much text on this picture already (at most {MAX_TOTAL_TEXT} letters in all).")
            item.text = item.text[:room]
        item.color = _valid_color(item.color)

    def add(self, item: Item) -> Item:
        self._admit(item)
        self.checkpoint()
        self.items.append(item)
        return item

    def remove(self, item_id: str):
        if any(i.id == item_id for i in self.items):
            self.checkpoint()
            self.items = [i for i in self.items if i.id != item_id]

    def replace(self, item: Item):
        for n, old in enumerate(self.items):
            if old.id == item.id:
                if item.kind == "text":  # an edit may not push the picture over the text budget by growing: a shorter or equal text is always fine
                    before = len(old.text) if old.kind == "text" else 0
                    limit = min(max(MAX_TOTAL_TEXT - (self._text_total() - before), before), MAX_TEXT)
                    if len(item.text) > limit:
                        raise ValueError(f"There is too much text on this picture already (at most {MAX_TOTAL_TEXT} letters in all).")
                self.checkpoint()
                self.items[n] = item
                return

    def replace_many(self, new: List[Item]) -> bool:
        """Swaps several marks (matched by id) for changed copies: one undo step. False when none of them is here."""
        pos = {i.id: n for n, i in enumerate(self.items)}
        todo = [(pos[i.id], i) for i in new if i.id in pos]
        if not todo:
            return False
        self.checkpoint()
        for n, i in todo:
            self.items[n] = i
        return True

    def add_many(self, items: List[Item]) -> List[Item]:
        """Several marks at once (a paste, a duplicate): one undo step."""
        if not items:
            return []
        added: List[Item] = []
        for item in items:
            self._admit(item, added)
            added.append(item)
        self.checkpoint()
        self.items.extend(added)
        return added

    def remove_many(self, ids) -> int:
        """Deletes the marks with these ids as one undo step. Returns how many there were."""
        ids = set(ids)
        gone = [i for i in self.items if i.id in ids]
        if gone:
            self.checkpoint()
            self.items = [i for i in self.items if i.id not in ids]
        return len(gone)

    def reorder(self, ids, how: str) -> bool:
        """Moves the chosen marks in the stacking order: "forward" or "backward" by one place, or all the way to the "front" /
        "back". Pins move among the other marks too (a pin can be brought in front of a filled shape); a pin only never passes
        another pin, because the order of the pins among themselves is what numbers them."""
        ids = set(ids)
        if how not in ("forward", "backward", "front", "back") or not any(i.id in ids for i in self.items):
            return False
        new = list(self.items)
        up = how in ("forward", "front")

        def step() -> bool:
            moved = False
            rng = range(len(new) - 2, -1, -1) if up else range(1, len(new))
            for k in rng:
                a, b = (k, k + 1) if up else (k, k - 1)  # new[a] is the one that would move past new[b]
                if new[a].id in ids and new[b].id not in ids and not (new[a].kind == "pin" and new[b].kind == "pin"):
                    new[a], new[b] = new[b], new[a]
                    moved = True
            return moved

        changed = step()
        if how in ("front", "back"):
            while step():
                pass
        if not changed:
            return False
        self.checkpoint()
        self.items = new
        return True

    def pins(self) -> List[Item]:
        """The pins in numbering order: the number is the place in this list, so deleting one renumbers the rest."""
        return [i for i in self.items if i.kind == "pin"]

    def pin_text(self, n: int) -> str:
        """What the n-th pin (counting from 1) is called: its number, or its letter, from the starting value."""
        v = self.pin_start + n - 1
        if self.pin_label != "letter":
            return str(v)
        s = ""
        v = max(v, 1)
        while v > 0:
            v, r = divmod(v - 1, 26)
            s = chr(65 + r) + s
        return s

    def set_numbering(self, label: Optional[str] = None, start: Optional[int] = None) -> bool:
        """How pins are called (numbers or letters, and the first value); one undo step. False when nothing changed."""
        new_label = label if label in PIN_LABELS else self.pin_label
        new_start = min(max(int(start), 1), MAX_PIN_START) if start is not None else self.pin_start
        if (new_label, new_start) == (self.pin_label, self.pin_start):
            return False
        self.checkpoint()
        self.pin_label, self.pin_start = new_label, new_start
        return True

    def pin_number(self, item_id: str) -> int:
        for n, p in enumerate(self.pins(), 1):
            if p.id == item_id:
                return n
        return 0

    # ---- the picture ----
    def size(self):
        return self.base.size()

    def crop(self, rect: QRect) -> int:
        """Keeps only `rect` of the picture. What was outside is gone for good; the marks move with the picture, and a mark that
        lies wholly outside is removed with it (its note would otherwise still be published). Returns how many marks were removed."""
        r = rect.intersected(self.base.rect())
        if r.width() < 1 or r.height() < 1:
            return 0
        self.checkpoint()
        self._new_shape()
        self.base = self.base.copy(r)
        self._move_step_place(lambda x, y: (x - r.x(), y - r.y()), r.size())
        moved = [i.moved(-r.x(), -r.y()) for i in self.items]
        kept = [i for i in moved if _touches(i, r.width(), r.height())]
        removed = len(moved) - len(kept)
        self.items = kept
        return removed

    # ---- whole-picture changes: the marks go with the picture; a redaction stays in the pixels it was made in ----
    def _replace_base(self, new: QImage, fn=None, edits_pixels: bool = False, gone=None):
        """`fn` maps a point of the old picture to the new one (the marks and the place a step's words came from go with it). `edits_pixels`: the
        change rubs out or moves pixels where they are: when the place the step's words came from changed, the words describe something that is
        no longer there and are replaced. `gone(x, y)`: whether a point of the old picture was taken out (a cut strip): it is not moved to the seam, it is
        no longer anywhere."""
        self.checkpoint()
        old = self.base
        self.base = new
        if fn is not None or new.size() != old.size():  # a change of shape (a pixel edit in place is not)
            self._new_shape()
        if fn is not None:
            self.items = [i.mapped(fn) for i in self.items]
            self._move_step_place(fn, new.size(), gone)
        elif edits_pixels and self._step_place_changed(old, new):
            self.remove_step_words()

    def resize(self, width: int, height: int) -> bool:
        """Scales the picture (smoothly) to this size; the marks keep their places on it. False when the size is not allowed."""
        w, h = int(width), int(height)
        if w < 1 or h < 1 or w * h > MAX_PIXELS:
            return False
        if (w, h) == (self.base.width(), self.base.height()):
            return False
        sx, sy = w / self.base.width(), h / self.base.height()
        self._replace_base(self.base.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation), lambda x, y: (x * sx, y * sy))
        return True

    def expand(self, left: int, top: int, right: int, bottom: int, color: str = "") -> bool:
        """Adds room round the picture, filled with `color` ("" for transparent). The marks stay on the picture."""
        l, t, r, b = (max(0, int(v)) for v in (left, top, right, bottom))
        w, h = self.base.width() + l + r, self.base.height() + t + b
        if (l, t, r, b) == (0, 0, 0, 0) or w * h > MAX_PIXELS:
            return False
        out = QImage(w, h, QImage.Format_ARGB32)
        out.fill(QColor(color) if color and QColor(color).isValid() else QColor(0, 0, 0, 0))
        p = QPainter(out)
        try:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawImage(l, t, self.base)
        finally:
            p.end()
        self._replace_base(out, lambda x, y: (x + l, y + t))
        return True

    def rotate(self, degrees: int) -> bool:
        """Turns the picture 90, 180 or 270 degrees clockwise (the marks turn their places with it; text and pins stay upright)."""
        d = int(degrees) % 360
        if d not in (90, 180, 270):
            return False
        w, h = self.base.width(), self.base.height()
        tf = QTransform().rotate(d)
        out = self.base.transformed(tf, Qt.SmoothTransformation)
        fn = {90: lambda x, y: (h - y, x), 180: lambda x, y: (w - x, h - y), 270: lambda x, y: (y, w - x)}[d]
        self._replace_base(out, fn)
        return True

    def flip(self, horizontal: bool) -> bool:
        w, h = self.base.width(), self.base.height()
        out = self.base.flipped(Qt.Horizontal if horizontal else Qt.Vertical)
        self._replace_base(out, (lambda x, y: (w - x, y)) if horizontal else (lambda x, y: (x, h - y)))
        return True

    def _stamp(self):
        """What the document is at this moment, for deciding whether a slow change started earlier may still be put in: the picture, how many redactions it has
        (`level`) and the revision (`edits`, which goes up with every change, undo and redo: a redaction made and then undone is a different revision)."""
        return (self.base.cacheKey(), self.base.width(), self.base.height(), self.level, self.edits)

    def _heavy(self, func, pixels: int, label: str):
        """(func's answer, "") or (None, why not): `func(check, base)` is done off the window's thread when it is big (see heavywork.py). It is handed THE
        PICTURE AS IT IS NOW (taken here, on the window's thread, before anything starts: a worker that starts late never reads a later picture), and its
        answer is used only if the document is exactly as it was when it started: the same picture, the same redaction level and the same revision."""
        import heavywork

        base = self.base
        stamp = self._stamp()
        got, why = heavywork.run(lambda check: func(check, base), pixels, label)
        if got is not None and self._stamp() != stamp:
            return None, "The picture changed meanwhile; run it again."
        return got, why

    HEAVY_EFFECTS = {"simplify": "Simplifying the picture…", "remove_background": "Taking the background out…"}  # (effects that are slow on a big picture, and can stop)

    def effect(self, name: str, **params) -> bool:
        """Applies a picture effect (see effects.py) to the whole picture; one undo step. Marks move with it when it adds room. False when it could not be done
        (or was canceled), with the reason in `fill_note`."""
        import effects

        self.fill_note = ""
        fn = effects.EFFECTS.get(name)
        if fn is None:
            return False
        if name in self.HEAVY_EFFECTS:
            got, why = self._heavy(lambda check, base: fn(base, check=check, **params), self.base.width() * self.base.height(), self.HEAVY_EFFECTS[name])
            if got is None:
                self.fill_note = why
                return False
            new, (dx, dy) = got
        else:
            new, (dx, dy) = fn(self.base, **params)
        if new.isNull() or new.width() * new.height() > MAX_PIXELS:
            self.fill_note = "This picture is too big for that. Crop it first."
            return False
        self._replace_base(new, (lambda x, y: (x + dx, y + dy)) if (dx or dy) else None, edits_pixels=name in PIXEL_EFFECTS)
        return True

    # ---- the pixels themselves (see pixels.py): each is one undo step, the marks stay where they are ----
    def delete_pixels(self, mask: QImage, color: str = "") -> bool:
        """Clears the chosen pixels (to transparent, or to `color`). False when nothing is chosen."""
        import pixels

        self.fill_note = ""  # (a sentence left by the last fill is not about this one)
        if pixels.is_empty(mask) or mask.size() != self.base.size():
            return False
        if color == AROUND:  # taken out, and the place filled from what is round it (see fillin.py)
            return bool(self.fill_from_around(mask))
        self._replace_base(pixels.filled(self.base, mask, color), edits_pixels=True)
        return True

    REDACTION_PAD = 6  # pixels: words this close to a redaction count as touching it (a letter's soft edge and the color band round it are read)

    def touches_redaction(self, rect: QRect) -> bool:
        """Whether `rect` is on, or right next to, a redaction. Two ways to know, because neither is enough alone: the list of redactions made in this session
        (it knows a blacked-out one, but it is not moved when the picture is turned, cropped or resized, and is empty after the capture is opened again), and what
        the pixels are (a solid block of the redaction's black in the picture itself, wherever it has got to: see textedit.has_solid_black)."""
        import textedit

        grown = QRect(rect).adjusted(-self.REDACTION_PAD, -self.REDACTION_PAD, self.REDACTION_PAD, self.REDACTION_PAD)
        return any(lvl <= self.level and r.intersects(grown) for lvl, r in self.redacted) or textedit.has_solid_black(self.base, grown)

    def replace_words(self, rect: QRect, text: str, size: int = 0, bold: bool = False, color: str = "") -> str:
        """Takes the words in `rect` out and draws `text` there (textedit.py), as one undo step. Returns a sentence saying how it went, or "" with the
        reason in `fill_note`. A step capture's words are replaced when the control they came from is the place that was changed."""
        import textedit

        self.fill_note = ""
        if self.touches_redaction(rect):  # the words round a redaction would be taken for letters: the black would be wiped, and a redaction stays as it was made
            self.fill_note = "A redaction is in that line, and a redaction is left exactly as it was made, so the words there are not changed."
            return ""
        got, why = self._heavy(lambda check, base: textedit.replace_text(base, rect, text, size=size, bold=bold, color=color, check=check),
                               self.base.width() * self.base.height() // 8, "Changing the words…")
        if got is None:
            self.fill_note = why
            return ""
        new, how = got
        self.fill_note = how
        if new is None:
            return ""
        self._replace_base(new, edits_pixels=True)
        return how

    def fill_from_around(self, mask: QImage) -> str:
        """Fills the chosen pixels from what is round them (a matching part of the picture when one is found, otherwise the surrounding colors,
        smoothly), as one undo step. Returns a sentence saying how, "" when nothing was done (nothing chosen, or nothing round it to fill from)."""
        import fillin
        import pixels

        if pixels.is_empty(mask) or mask.size() != self.base.size():
            self.fill_note = "Choose the pixels to fill first."
            return ""
        got, why = self._heavy(lambda check, base: fillin.fill_area(base, mask, check), fillin.work_pixels(self.base, mask), "Filling the place…")
        if got is None:
            self.fill_note = why
            return ""
        new, how = got
        self.fill_note = how
        if new is None:
            return ""
        self._replace_base(new, edits_pixels=True)
        return how

    def move_pixels(self, mask: QImage, dx: int, dy: int, behind: str = "") -> bool:
        """Moves the chosen pixels by dx, dy; where they were is left transparent or `behind`."""
        import pixels

        self.fill_note = ""  # (a sentence left by the last fill is not about this move)
        if pixels.is_empty(mask) or mask.size() != self.base.size() or (int(dx), int(dy)) == (0, 0):
            return False
        if behind == AROUND:  # Move and fill: the place it left is filled from what is round it
            import fillin

            got, why = self._heavy(lambda check, base: fillin.move_and_fill(base, mask, int(dx), int(dy), check), fillin.work_pixels(self.base, mask), "Moving it…")
            if got is None:
                self.fill_note = why
                return False
            new, how = got
            self.fill_note = how
            if new is None:
                return False
            self._replace_base(new, edits_pixels=True)
            return True
        self._replace_base(pixels.moved(self.base, mask, int(dx), int(dy), behind), edits_pixels=True)
        return True

    def copy_pixels(self, mask: QImage) -> QImage:
        """The chosen pixels as a picture of their own (transparent elsewhere); null when nothing is chosen. The picture is not changed."""
        import pixels

        if pixels.is_empty(mask) or mask.size() != self.base.size():
            return QImage()
        return pixels.lifted(self.base, mask)[0]

    def flood_fill(self, x: int, y: int, color: str, tolerance: int = 24) -> bool:
        import pixels

        new = pixels.flood_filled(self.base, int(x), int(y), color, tolerance)
        if new is None:
            return False
        self._replace_base(new, edits_pixels=True)
        return True

    def erase(self, points, size: float) -> bool:
        """Rubs out along a stroke with a round brush (transparent where it passed). False when the stroke is empty."""
        import pixels

        if not points:
            return False
        self._replace_base(pixels.erased(self.base, [tuple(p) for p in points], size), edits_pixels=True)
        return True

    def trim_rect(self, tolerance: int = 0) -> QRect:
        """The rectangle left when the border of one solid color (the color of the top left pixel) is taken away."""
        img = self.base.convertToFormat(QImage.Format_ARGB32)
        w, h = img.width(), img.height()
        ref = img.pixelColor(0, 0)
        key = (ref.alpha(), ref.red(), ref.green(), ref.blue())
        if tolerance == 0 and img.bytesPerLine() == 4 * w:
            return self._trim_exact(img, key)

        def same(x, y):
            c = img.pixelColor(x, y)
            if key[0] == 0 and c.alpha() == 0:
                return True
            return abs(c.alpha() - key[0]) <= tolerance and abs(c.red() - key[1]) <= tolerance and abs(c.green() - key[2]) <= tolerance and abs(c.blue() - key[3]) <= tolerance

        def row_same(y, x0, x1):
            return all(same(x, y) for x in range(x0, x1))

        def col_same(x, y0, y1):
            return all(same(x, y) for y in range(y0, y1))

        top, bottom, left, right = 0, h, 0, w
        while top < bottom and row_same(top, left, right):
            top += 1
        while bottom > top and row_same(bottom - 1, left, right):
            bottom -= 1
        while left < right and col_same(left, top, bottom):
            left += 1
        while right > left and col_same(right - 1, top, bottom):
            right -= 1
        return QRect(left, top, right - left, bottom - top)

    @staticmethod
    def _trim_exact(img: QImage, key) -> QRect:
        """trim_rect for an exact color match, on the raw bytes (a whole screen of one color takes a moment, not many seconds)."""
        w, h = img.width(), img.height()
        data = bytes(img.constBits())[:4 * w * h]
        stride = 4 * w
        a, r, g, b = key
        pixel = bytes((b, g, r, a))  # (ARGB32 is B, G, R, A in memory)
        row_same = (lambda y: data[y * stride:(y + 1) * stride][3::4] == bytes(w)) if a == 0 else (lambda y: data[y * stride:(y + 1) * stride] == pixel * w)

        def col_same(x, y0, y1):
            n = y1 - y0
            if n <= 0:
                return True
            if a == 0:
                return data[3 + 4 * x + y0 * stride:3 + 4 * x + y1 * stride:stride] == bytes(n)
            return all(data[c + 4 * x + y0 * stride:c + 4 * x + y1 * stride:stride] == bytes((pixel[c],)) * n for c in range(4))

        top, bottom, left, right = 0, h, 0, w
        while top < bottom and row_same(top):
            top += 1
        while bottom > top and row_same(bottom - 1):
            bottom -= 1
        while left < right and col_same(left, top, bottom):
            left += 1
        while right > left and col_same(right - 1, top, bottom):
            right -= 1
        return QRect(left, top, right - left, bottom - top)

    def cut_strip(self, vertical: bool, start: int, end: int, seam: str = "none") -> int:
        """Takes out the columns (vertical) or rows start..end-1 and joins the two sides, with a seam drawn on the join when asked. The marks
        on the far side move up (or left) with the picture; marks lying wholly inside the strip go with it. Returns how many marks went, or
        -1 when the strip is empty or would leave nothing (nothing is changed)."""
        import effects

        a, b = sorted((int(start), int(end)))
        length = self.base.width() if vertical else self.base.height()
        a, b = max(0, a), min(length, b)
        new = effects.cut_out(self.base, vertical, a, b, seam)
        if new.isNull():
            return -1
        cut = b - a

        ax = 0 if vertical else 1  # the axis the strip is cut along

        def inside(i: "Item") -> bool:
            """Whether a mark is taken out with the strip: by the points that place it (a pin or a text mark: where it stands; a pen stroke:
            all its points; the rest: both corners)."""
            if i.kind in ("pin", "text", "cursor"):
                coords = [(i.x, i.y)[ax]]
            elif i.kind == "pen":
                coords = [p[ax] for p in i.points]
            else:
                coords = [(i.x, i.y)[ax], (i.x2, i.y2)[ax]]
            return bool(coords) and all(a <= c < b for c in coords)

        gone = [i for i in self.items if inside(i)]
        self._replace_base(new, (lambda x, y: ((x if x < a else a if x < b else x - cut), y)) if vertical
                           else (lambda x, y: (x, (y if y < a else a if y < b else y - cut))),
                           gone=lambda x, y: a <= (x if vertical else y) < b)
        ids = {i.id for i in gone}
        self.items = [i for i in self.items if i.id not in ids]
        return len(gone)

    def trim(self, tolerance: int = 0) -> bool:
        """Takes away a border of one solid color. False when there is none (or the whole picture is one color)."""
        r = self.trim_rect(tolerance)
        if r.width() < 1 or r.height() < 1 or r == self.base.rect():
            return False
        self.crop(r)
        return True

    def redact(self, rect: QRect, mode: str = "block", block: int = 14) -> bool:
        """Destroys the pixels inside `rect`: they are replaced in the picture itself (not covered by a mark), so no export,
        copy or saved file can bring them back. Returns whether anything
        was redacted (False when the area is outside the picture). Once the capture is written (that happens at once, from the
        editor) the redaction is final: undo cannot bring the pixels back (see `seal`)."""
        if mode not in REDACT_MODES and mode != "pixelate":  # (an old "pixelate" request is the same black box now)
            raise ValueError("unknown redaction mode")
        r = rect.normalized().intersected(self.base.rect())
        if r.width() < 1 or r.height() < 1:
            return False
        self.checkpoint()
        self.base = redacted(self.base, r, mode, block)
        self.level += 1
        self.redacted = [(lvl, area) for lvl, area in self.redacted if lvl < self.level]  # (one that belonged to a redaction since undone is gone for good)
        self.redacted.append((self.level, QRect(r)))
        self._step_words_after_redact(r)
        return True

    # ---- the words of a recorded step ----
    # A step's sentence ("Click the “Invoice for Jane Doe” list item") comes from what Windows said was under the click, not from the
    # picture, so a redaction would not reach it. The sentence is therefore kept WITH the place it describes (`step["rect"]`, and the click),
    # and this is the one function that takes it away: a redaction that touches that place replaces the words everywhere they went (the
    # title, the pin's note, the step record) with a neutral sentence. Everything else that shows them (the library list and its search,
    # a guide's heading, the saved file) is made from those fields, so it follows when the capture is saved.
    STEP_PAD = 4  # pixels: a redaction this close to the place counts as touching it

    def _move_step_place(self, fn, size, gone=None):
        """The place the step's words came from goes with the picture (it is what a later redaction is compared with). When it is no longer in the
        picture (cropped away, cut out) the words describe nothing the person can see, and they are replaced at once. `fn` maps a point; `gone(x, y)` says a
        point was cut out (a cut maps every point of the strip to its seam, but the click that was in it is not on the seam any more)."""
        st = self.step
        if not st or not st.get("words"):
            return
        rect, click = st.get("rect"), st.get("click")
        frame = QRect(0, 0, size.width(), size.height())
        # the words came from the control's place when there is one (a title bar's words go when the title bar is cropped away, even
        # with the click still in the picture); with no place they came from around the click
        visible = False
        if rect:
            x, y, w, h = (int(v) for v in rect)
            pts = [fn(x, y), fn(x + w, y), fn(x, y + h), fn(x + w, y + h)]
            x0, x1 = round(min(p[0] for p in pts)), round(max(p[0] for p in pts))
            y0, y1 = round(min(p[1] for p in pts)), round(max(p[1] for p in pts))
            st["rect"] = [x0, y0, max(0, x1 - x0), max(0, y1 - y0)]
            visible = x1 > x0 and y1 > y0 and frame.intersects(QRect(x0, y0, x1 - x0, y1 - y0))
        if click:
            cx, cy = fn(int(click[0]), int(click[1]))
            st["click"] = [round(cx), round(cy)]
            if not rect:
                visible = frame.contains(QPoint(round(cx), round(cy))) and not (gone is not None and gone(int(click[0]), int(click[1])))
        if not visible:
            self.remove_step_words()

    def _step_place_changed(self, old: QImage, new: QImage) -> bool:
        """Whether the pixels at the place the step's words came from (or at the click) are not the same any more."""
        st = self.step
        if not st or not st.get("words") or old.size() != new.size():
            return False
        frame = old.rect()
        zone = st.get("rect")
        if zone:
            r = QRect(*[int(v) for v in zone]).adjusted(-self.STEP_PAD, -self.STEP_PAD, self.STEP_PAD, self.STEP_PAD).intersected(frame)
            if r.width() > 0 and r.height() > 0 and old.copy(r) != new.copy(r):
                return True
        click = st.get("click")
        if click:
            r = QRect(int(click[0]) - self.STEP_PAD, int(click[1]) - self.STEP_PAD, 2 * self.STEP_PAD + 1, 2 * self.STEP_PAD + 1).intersected(frame)
            if r.width() > 0 and r.height() > 0 and old.copy(r) != new.copy(r):
                return True
        return False

    def _step_words_after_redact(self, r: QRect):
        st = self.step
        if not st or not st.get("words"):
            return
        zone = st.get("rect")
        touched = False
        if zone:
            touched = r.intersects(QRect(*[int(v) for v in zone]).adjusted(-self.STEP_PAD, -self.STEP_PAD, self.STEP_PAD, self.STEP_PAD))
        click = st.get("click")
        if click and r.adjusted(-self.STEP_PAD, -self.STEP_PAD, self.STEP_PAD, self.STEP_PAD).contains(QPoint(int(click[0]), int(click[1]))):
            touched = True
        if touched:
            self.remove_step_words()

    def remove_step_words(self) -> bool:
        """Replaces the recorded words with "<verb> here (step N)" wherever they went. False when there was nothing to replace."""
        st = self.step
        if not st or not st.get("words"):
            return False
        words = st["words"]
        neutral = f"{st.get('verb') or 'Click'} here (step {int(st.get('n') or 1)})"
        if neutral == words:
            return False
        # a title is read back without its angle brackets (from_dict), so the words are looked for in both spellings
        spellings = {words, words.replace("<", "").replace(">", "")}
        for w in spellings:
            REMOVED_STEP_WORDS.append((w, neutral))  # (a pin copied before the removal is scrubbed when it is pasted: see canvas)
        for w in sorted(spellings, key=len, reverse=True):
            self.title = self.title.replace(w, neutral)[:MAX_TITLE]
            for it in self.items:
                if it.kind == "pin" and w in it.text:
                    it.text = it.text.replace(w, neutral)
        st["words"], st["rect"], st["named"] = neutral, None, False
        self.notice = "Step words removed"
        return True

    def take_notice(self) -> str:
        n, self.notice = self.notice, ""
        return n

    def step_note_is_automatic(self, text: str) -> bool:
        """Whether this pin note is still the sentence the recorder wrote (a note the person wrote or changed is theirs)."""
        return bool(self.step) and bool(self.step.get("words")) and text.strip() == self.step["words"]

    # ---- saving ----
    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "id": self.id,
            "title": self.title,
            "created": self.created,
            "tags": self.tags,
            "source_app": self.source_app,
            **({"join_warning": self.join_warning} if self.join_warning else {}),  # (left out when empty: a capture without it is saved exactly as before)
            "pin_label": self.pin_label,
            "pin_start": self.pin_start,
            "items": [_item_dict(i) for i in self.items],
            **({"step": self.step} if self.step else {}),
        }

    @classmethod
    def from_dict(cls, data: dict, base: QImage) -> "Document":
        """Reads a saved document; anything that is not as expected is left out rather than trusted."""
        d = cls(base)
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            return d
        d.title = str(data.get("title", "")).replace("<", "").replace(">", "")[:MAX_TITLE]
        d.tags = clean_tags(data.get("tags"))
        d.source_app = str(data.get("source_app", ""))[:MAX_APP] if isinstance(data.get("source_app", ""), str) else ""
        d.join_warning = data["join_warning"][:MAX_JOIN_NOTE] if isinstance(data.get("join_warning"), str) else ""  # (captures saved before this existed have none)
        d.pin_label = data.get("pin_label") if data.get("pin_label") in PIN_LABELS else "number"
        try:
            d.pin_start = min(max(int(data.get("pin_start", 1)), 1), MAX_PIN_START)
        except (TypeError, ValueError, OverflowError):
            d.pin_start = 1
        d.id = str(data.get("id", d.id))[:24]
        d.step = _clean_step(data.get("step"))
        try:
            created = float(data.get("created", 0))
            d.created = created if math.isfinite(created) else 0.0
        except (TypeError, ValueError, OverflowError):
            pass
        for raw in (data.get("items") or [])[:MAX_ITEMS]:
            if not isinstance(raw, dict) or raw.get("kind") not in Item.KINDS:
                continue
            try:
                it = Item(
                    kind=raw["kind"],
                    color=_valid_color(raw.get("color", "")),
                    width=min(max(_finite(raw.get("width", 4)), 1.0), 60.0),
                    x=_finite(raw.get("x", 0)),
                    y=_finite(raw.get("y", 0)),
                    x2=_finite(raw.get("x2", 0)),
                    y2=_finite(raw.get("y2", 0)),
                    text=str(raw.get("text", ""))[:MAX_TEXT],
                    size=min(max(_finite(raw.get("size", 22)), 6.0), 400.0),
                    points=[[_finite(a), _finite(b)] for a, b in (raw.get("points") or [])[:MAX_TAILS if raw["kind"] == "text" else 20000]],
                    id=str(raw.get("id", uuid.uuid4().hex[:8]))[:16],
                    opacity=min(max(_finite(raw.get("opacity", 1.0)), 0.1), 1.0),
                    dash=raw.get("dash") if raw.get("dash") in DASHES else "solid",
                    shadow=bool(raw.get("shadow", False)),
                    shadow_dir=clean_shadow_dir(raw.get("shadow_dir")),
                    fill=_valid_color(raw.get("fill", ""), "") if raw.get("fill") else "",
                    start=raw.get("start") if raw.get("start") in END_STYLES else "none",
                    end=raw.get("end") if raw.get("end") in END_STYLES else ("arrow" if raw["kind"] == "arrow" else "none"),
                    font=str(raw.get("font", ""))[:80],
                    bold=bool(raw.get("bold", True)),
                    italic=bool(raw.get("italic", False)),
                    underline=bool(raw.get("underline", False)),
                    outline=_valid_color(raw.get("outline", ""), "") if raw.get("outline") else "",
                    outline_w=min(max(_finite(raw.get("outline_w", 0.0)), 0.0), 20.0),
                    align=raw.get("align") if raw.get("align") in ALIGNS else "left",
                    bg=bool(raw.get("bg", True)),
                    amount=min(max(_finite(raw.get("amount", 10.0)), MIN_BLUR), 40.0),
                    shape=raw.get("shape") if raw.get("shape") in PIN_SHAPES else "circle",
                    zoom=min(max(_finite(raw.get("zoom", 2.5)), MIN_ZOOM), MAX_ZOOM),
                    png=raw.get("png") if raw["kind"] == "cursor" and isinstance(raw.get("png"), str) else "",
                )
                if it.kind == "cursor":  # a pointer without a readable picture is not kept; its point is somewhere inside the picture
                    size = cursor_size(it.png)
                    if size is None:
                        continue
                    it.hot_x = min(max(_finite(raw.get("hot_x", 0.0)), 0.0), float(size[0]))
                    it.hot_y = min(max(_finite(raw.get("hot_y", 0.0)), 0.0), float(size[1]))
            except (TypeError, ValueError, OverflowError):
                continue
            if it.kind == "cursor" and (sum(1 for i in d.items if i.kind == "cursor") >= MAX_CURSORS
                                        or sum(len(i.png) for i in d.items if i.kind == "cursor") + len(it.png) > MAX_CURSOR_TOTAL):
                continue
            if it.kind in LENS_KINDS and sum(1 for i in d.items if i.kind in LENS_KINDS) >= MAX_LENSES + MAX_SPOTLIGHTS:
                continue
            if it.kind == "blur" and sum(1 for i in d.items if i.kind == "blur") >= MAX_BLURS_LOADED:
                continue  # (what an older version let through is kept, up to a bound that still cannot freeze the window)
            if it.kind == "text":
                it.text = it.text[:max(0, MAX_TOTAL_TEXT_LOADED - d._text_total())]
            d.items.append(it)
        return d

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=1)


_SHADOW_DIR = re.compile(r"(-1|0|1),(-1|0|1)")


def clean_shadow_dir(v) -> str:
    """A shadow direction as "dx,dy" (each -1, 0 or 1); anything else is the default, bottom right."""
    return v if isinstance(v, str) and _SHADOW_DIR.fullmatch(v) and v != "0,0" else "1,1"  # ("0,0" is no direction: the middle of the grid is no shadow)


def shadow_step(it: "Item") -> tuple:
    """The direction of a mark's shadow as (dx, dy) steps."""
    dx, dy = clean_shadow_dir(it.shadow_dir).split(",")
    return int(dx), int(dy)


def _item_dict(i: Item) -> dict:
    """A mark as it is saved. Only a mouse pointer has a picture and a point in it: the others are written exactly as they always were."""
    d = asdict(i)
    if d.get("shadow_dir") == "1,1":  # (the default is not written: a file made before this has nothing new in it)
        d.pop("shadow_dir", None)
    if i.kind != "cursor":
        for k in ("png", "hot_x", "hot_y"):
            d.pop(k, None)
    return d


def _clean_step(raw) -> Optional[dict]:
    """A saved step record, checked: only what is expected is kept."""
    if not isinstance(raw, dict) or not isinstance(raw.get("words"), str):
        return None

    def ints(v, n):
        try:
            out = [int(_finite(x)) for x in v]
        except (TypeError, ValueError, OverflowError):
            return None
        return out if len(out) == n else None

    try:
        n = min(max(int(raw.get("n", 1)), 1), 100000)
    except (TypeError, ValueError, OverflowError):
        n = 1
    return {"n": n, "verb": str(raw.get("verb") or "Click")[:20], "words": raw["words"][:MAX_TITLE], "named": bool(raw.get("named")),
            "rect": ints(raw.get("rect"), 4) if raw.get("rect") else None, "click": ints(raw.get("click"), 2) if raw.get("click") else None}


def _touches(item: "Item", w: int, h: int) -> bool:
    """Whether any part of a mark (by its anchor points or box) is inside a picture of w x h."""
    if item.kind == "cursor":  # any part of its picture on the new one
        return item.cursor_rect().intersects(QRect(0, 0, w, h))
    if item.kind in ("pin", "text"):
        pts = [(item.x, item.y)]
    elif item.kind == "pen":
        pts = [(a, b) for a, b in item.points]
    else:  # arrow, line, box, ellipse, rounded, highlight: its two corners and everything between them
        x1, x2 = sorted((item.x, item.x2))
        y1, y2 = sorted((item.y, item.y2))
        return x2 >= 0 and y2 >= 0 and x1 < w and y1 < h
    return any(0 <= a < w and 0 <= b < h for a, b in pts)


def redacted(image: QImage, rect: QRect, mode: str = "block", block: int = 14) -> QImage:
    """A copy of `image` whose pixels inside `rect` are destroyed: solid black. (`mode` and `block` are kept for the callers; a
    pixelate is not a redaction, because averaged squares can be read back, so every mode is the black box.)"""
    out = image.convertToFormat(QImage.Format_ARGB32)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(rect, QColor(0, 0, 0, 255))
    finally:
        p.end()
    return out
