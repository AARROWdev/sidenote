"""The picture being annotated: showing it, and turning mouse and key actions into changes to the document.

All tool logic is in the `press / move / release` methods, which work in picture coordinates, so it is tested without a
mouse. The widget's own event handlers only translate the screen position and call them.
"""
from __future__ import annotations

import copy
import math
import uuid
from typing import Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPlainTextEdit, QWidget

import skin
import spellcheck
import spellunderline
from document import AROUND, BOX_KINDS, LINE_KINDS, SHAPE_KINDS, Document, Item, _touches
from render import bounds, hit, paint_item, paint_marks, render, text_box, touches, unit

TOOLS = ("select", "pin", "arrow", "line", "box", "ellipse", "rounded", "highlight", "blur", "pen", "text", "callout", "magnify", "spotlight", "redact", "crop", "grab", "sel_rect", "sel_ellipse", "sel_free", "wand", "fill", "eraser", "edit_text")
PIXEL_TOOLS = ("sel_rect", "sel_ellipse", "sel_free", "wand", "fill", "eraser", "edit_text")  # these change the picture's own pixels
SHAPE_TOOLS = ("arrow", "line", "box", "ellipse", "rounded", "highlight", "blur", "magnify", "spotlight")  # drawn by dragging from one corner to the other
STYLE_KEYS = ("opacity", "dash", "shadow", "shadow_dir", "fill", "start", "end", "amount", "shape", "width")  # start and end are the two ends of an arrow or line
TEXT_KEYS = ("font", "size", "bold", "italic", "underline", "outline", "outline_w", "align", "bg")  # the look of text marks
MIN_DRAG = 4.0  # a drag shorter than this (in picture pixels) is a click, not a shape
HANDLE = 7.0
BLUR_NOTE = ("Blur is only for looks: the pixels under it stay in the picture and in the library, and a weak blur can still be read. "
             "Use Redact to remove them for good.")
_ARROWS = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}  # the arrow keys move the chosen marks
OBJECT_CLIPBOARD: list = []  # marks copied or cut with Copy / Cut: a paste puts copies of them on any capture


class _TextEdit(QPlainTextEdit):
    """The box a text mark is typed in: Ctrl+Enter finishes it (as the placeholder says)."""

    finished = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.finished.emit()
            return
        super().keyPressEvent(e)


class Canvas(QWidget):
    changed = Signal()  # the document was changed (redraw lists, enable undo ...)
    zoom_changed = Signal(float)  # the picture is shown larger or smaller (by the person, or because the window is a different size and it is fitted)
    pin_added = Signal(str)  # the id of a pin just placed: the note panel should take the typing
    selection_changed = Signal(str)  # the id of the selected mark ("" for none)
    message = Signal(str)
    grab_text = Signal(QRect)  # an area was dragged with the Grab text tool: its words are to be read
    color_picked = Signal(str)  # a color taken from the picture with the eyedropper
    edit_words_at = Signal(QPoint)  # the Change words tool was clicked on the picture: the words there are to be read and offered for change

    def __init__(self, doc: Document, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.tool = "select"
        self.color = "#ff3b30"
        self.pen_width = 4.0
        # what a new mark gets (and what the style controls show when nothing is selected); `fill` is on or off here, the color is the mark's own
        self.style = {"opacity": 1.0, "dash": "solid", "shadow": False, "shadow_dir": "1,1", "fill": False, "amount": 12.0, "shape": "circle"}
        self.text_style = {"font": "", "size": 22.0, "bold": True, "italic": False, "underline": False, "outline": "", "outline_w": 0.0,
                           "align": "left", "bg": True}  # what a new text mark gets
        self.ends = {"arrow": ["none", "arrow"], "line": ["none", "none"]}  # the (start, end) styles a new arrow or line gets
        self._pastes = 0  # how many times the object clipboard was pasted here: each paste lands a step further
        self.eyedropper = False  # the next click takes a color from the picture instead of drawing
        self._shift = False  # Shift is held: shapes are square or round, lines are straight up, across or at 45 degrees
        self._style_edit = None  # (selection, undo depth) of the last style change, so a slider drag is one undo step
        self._nudged = None  # (the chosen marks, the revision after the last arrow-key move): a run of nudges is one undo step
        self._fold = False  # a whole style is being applied: its properties are one undo step
        self.redact_mode = "block"
        self.selection: Optional[QImage] = None  # the chosen pixels (a mask, see pixels.py), or None
        self._sel_overlay: Optional[QImage] = None
        self.pixel_behind = ""  # what moved or deleted pixels leave behind: "" (clear), "colour" (the current color) or AROUND (filled from what is round it)
        self.wand_tolerance = 24
        self.lens_zoom = 2.5  # how much a new magnifying lens enlarges
        self.eraser_size = 16
        self.suggestions: list = []  # [(QRect, ticked)]: details found by the automatic search, drawn until the person decides
        self.selected = ""
        self.multi: list = []  # ids chosen as well as `selected` (Shift-click, a band, Select all)
        self.chosen = False  # the person chose the marks (a click, Shift-click, a band, Select all): a mark just drawn is selected but not "chosen"
        self.preview_export = False  # show the exported picture (with its margin) instead of the working one
        self.preview_margin = True  # ... with or without the margin, as the export will be made
        self.dark_margin = False
        self.zoom = 1.0
        self._fit = True
        self._off = QPointF(0, 0)
        self._drag: Optional[dict] = None
        self._temp: Optional[Item] = None
        self._band: Optional[QRectF] = None
        self._crop: Optional[QRect] = None
        self._editor: Optional[QPlainTextEdit] = None
        self._editing: dict = {}
        self._pan: Optional[QPointF] = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 240)

    # ---- document ----
    def set_document(self, doc: Document):
        self.finish_text()
        self.doc = doc
        self.selected = ""
        self.multi = []
        self._crop = None
        self._fit = True
        self.update()
        self.changed.emit()

    def picture_changed(self):
        """The picture itself was changed (a new size, a turn, an effect): fit it to the window again."""
        self.finish_text()
        self._select("")
        self._crop = None
        self.selection, self._sel_overlay = None, None  # (the chosen pixels belonged to the picture as it was)
        self._fit = True
        self.update()
        self.changed.emit()

    def u(self) -> float:
        return unit(self.doc.base.size())

    def set_tool(self, tool: str):
        if tool not in TOOLS:
            raise ValueError(tool)
        self.finish_text()
        self.stop_eyedropper()  # (choosing a tool is a change of mind: the next click draws)
        if tool != "crop":
            self._crop = None
        self.tool = tool
        if tool != "select":
            self._select("")
        self.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.update()

    def _select(self, item_id: str, chosen: bool = False):
        self.multi = []
        self.chosen = chosen and bool(item_id)
        self._pastes = 0
        if item_id != self.selected:
            self.selected = item_id
            self.selection_changed.emit(item_id)
        self.update()

    def selected_ids(self) -> list:
        """Every chosen mark, in the picture's stacking order."""
        ids = {self.selected, *self.multi} - {""}
        return [i.id for i in self.doc.items if i.id in ids]

    def _select_many(self, ids, chosen: bool = True):
        ids = [i for i in ids if self.item(i)]
        self.chosen = chosen and bool(ids)
        self.multi = ids[1:]
        first = ids[0] if ids else ""
        changed = first != self.selected
        self.selected = first
        if changed:
            self.selection_changed.emit(first)
        self.update()

    def select_all(self):
        self._select_many([i.id for i in self.doc.items])

    def duplicate(self) -> int:
        """Copies of the chosen marks, a little down and to the right; the copies become the choice."""
        return self._paste_items([self.item(i) for i in self.selected_ids()], 14.0 * self.u())

    def copy_objects(self) -> int:
        """The selected marks onto the program's own object clipboard (they can be pasted into this or another capture)."""
        items = [copy.deepcopy(self.item(i)) for i in self.selected_ids()]
        OBJECT_CLIPBOARD[:] = items
        self._pastes = 0  # the first paste lands a step beside the originals, the next a step further
        return len(items)

    def cut_objects(self) -> int:
        n = self.copy_objects()
        if n:
            self.delete_selected()
            self._pastes = -1  # what was cut comes back exactly where it was
        return n

    def paste_objects(self) -> int:
        from document import REMOVED_STEP_WORDS

        for it in OBJECT_CLIPBOARD:  # a pin copied before its step words were removed does not bring them back
            for w, neutral in REMOVED_STEP_WORDS:
                if getattr(it, "text", "") and w in it.text:
                    it.text = it.text.replace(w, neutral)
        self._pastes += 1
        return self._paste_items(OBJECT_CLIPBOARD, 14.0 * self.u() * self._pastes, keep_count=True)

    def _paste_items(self, items, offset: float, keep_count: bool = False) -> int:
        news = []
        for it in items:
            if it is None:
                continue
            c = it.moved(offset, offset)
            c.id = uuid.uuid4().hex[:8]
            news.append(c)
        if not news:
            return 0
        try:
            self.doc.add_many(news)
        except ValueError as e:
            self.message.emit(str(e))
            return 0
        pastes = self._pastes
        self._select_many([c.id for c in news], chosen=False)  # (not "chosen": Ctrl+C right after still copies the picture)
        if keep_count:
            self._pastes = pastes
        self.changed.emit()
        if any(c.kind == "blur" for c in news):
            self.message.emit(BLUR_NOTE)
        if any(c.kind == "pin" and c.text for c in news):
            self.message.emit("The pins were copied with their notes.")
        return len(news)

    def arrange(self, how: str) -> bool:
        ids = self.selected_ids()
        moved = self.doc.reorder(ids, how)
        if moved:
            self.changed.emit()
        elif any(self.item(i).kind == "pin" for i in ids) and not any(self.item(i).kind != "pin" for i in ids):
            self.message.emit("Pins keep their order: it gives them their numbers.")
        return moved

    def _add(self, it: Item) -> Optional[Item]:
        """Puts a new mark on the picture; when a limit refuses it (too many marks, blurs or letters) the person is told."""
        try:
            return self.doc.add(it)
        except ValueError as e:
            self.message.emit(str(e))
            return None

    def _new_item(self, kind: str, **kw) -> Item:
        """A new mark in the current color, thickness and style."""
        s = self.style
        it = Item(kind, color=self.color, width=self.pen_width, opacity=s["opacity"], dash=s["dash"], shadow=s["shadow"], shadow_dir=s["shadow_dir"],
                  amount=s["amount"], shape=s["shape"] if kind == "pin" else "circle", **kw)
        if kind == "magnify":
            it.zoom = self.lens_zoom
        if kind == "spotlight":
            it.opacity = min(it.opacity, 0.7)  # a spotlight at full strength would black the rest of the picture out
        if kind in SHAPE_KINDS and s["fill"]:
            it.fill = self.color
        if kind in LINE_KINDS:
            it.start, it.end = self.ends[kind]
        if kind == "text":
            for k, v in self.text_style.items():
                setattr(it, k, v)
            if it.outline == "auto":
                it.outline = "#ffffff" if QColor(it.color).lightness() < 128 else "#111111"
        return it

    def _constrained(self, it: Item, pt: QPointF):
        """Where the far corner goes: with Shift a shape is square or round, and a line runs straight or at 45 degrees."""
        if not self._shift:
            return pt.x(), pt.y()
        dx, dy = pt.x() - it.x, pt.y() - it.y
        if it.kind in BOX_KINDS:
            s = max(abs(dx), abs(dy))
            return it.x + math.copysign(s, dx or 1.0), it.y + math.copysign(s, dy or 1.0)
        if it.kind in LINE_KINDS:
            ang = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
            d = math.hypot(dx, dy)
            return it.x + d * math.cos(ang), it.y + d * math.sin(ang)
        return pt.x(), pt.y()

    def _restyled(self, it: Item, key: str, value) -> Optional[Item]:
        """A copy of `it` with one style property changed, or None when that property means nothing for this mark."""
        new = copy.deepcopy(it)
        if it.kind == "cursor" and key != "opacity":
            return None  # a mouse pointer is its own picture: only how solid it is can change
        if key in TEXT_KEYS:
            if it.kind != "text":
                return None
            setattr(new, key, value)
            if key == "outline" and value == "auto":  # an outline in whichever of black and white shows against the letters
                new.outline = "#ffffff" if QColor(new.color).lightness() < 128 else "#111111"
        elif key == "fill":
            if it.kind not in SHAPE_KINDS:
                return None
            new.fill = new.color if value else ""
        elif key in ("start", "end"):
            if it.kind not in LINE_KINDS:
                return None
            setattr(new, key, value)
        elif key == "color":
            new.color = value
            if it.fill:  # a filled shape keeps being filled, in the new color
                new.fill = value
            if it.kind == "text" and it.outline:
                new.outline = "#ffffff" if QColor(value).lightness() < 128 else "#111111"
        elif key == "opacity" and it.kind == "blur":
            return None  # a blur is always whole: a half-hidden blur would show what is under it
        elif key == "width" and it.kind not in LINE_KINDS + SHAPE_KINDS + ("pen",):
            return None
        else:
            setattr(new, key, value)
        return None if new == it else new

    def current_props(self, tool: str) -> dict:
        """What new marks of `tool` get now, as the properties a saved style holds."""
        import styles

        out = {}
        for k in styles.TOOL_KEYS.get(tool, ()):
            if k == "color":
                out[k] = QColor(self.color).name()
            elif k == "width":
                out[k] = float(self.pen_width)
            elif k in ("start", "end"):
                out[k] = self.ends[tool][0 if k == "start" else 1]
            elif k == "fill":
                out[k] = bool(self.style["fill"])
            elif k in TEXT_KEYS:
                out[k] = self.text_style[k]
            else:
                out[k] = self.style[k]
        return out

    def apply_props(self, props: dict):
        """Gives new marks (and the chosen marks that have them) the properties of a saved style."""
        self._style_edit = None  # (a style is one step to undo, however many properties it sets)
        if props.get("shadow") and "shadow_dir" not in props:  # a shadow with no direction saved falls bottom right (not where the grid was last set)
            props = {**props, "shadow_dir": "1,1"}
        self._fold = True
        try:
            for k, v in props.items():
                if k in STYLE_KEYS + TEXT_KEYS + ("color",):
                    self.set_style(k, v)
        finally:
            self._fold = False

    def set_style(self, key: str, value):
        """Changes one style property: for new marks, and for every chosen mark (one undo step for a run of changes)."""
        if key not in STYLE_KEYS + TEXT_KEYS + ("color",):
            raise ValueError(key)
        ids = self.selected_ids()
        sel = [self.item(i) for i in ids]
        if key in TEXT_KEYS:
            self.text_style[key] = value
        elif key in ("start", "end"):
            kind = sel[0].kind if len(sel) == 1 and sel[0].kind in LINE_KINDS else (self.tool if self.tool in LINE_KINDS else "arrow")
            self.ends[kind][0 if key == "start" else 1] = value
        elif key == "color":
            self.color = value
        elif key == "width":
            self.pen_width = float(value)
        else:
            self.style[key] = value
        news = [n for n in (self._restyled(it, key, value) for it in sel) if n is not None]
        if not news:
            return
        self.chosen = False  # restyling is not choosing: Ctrl+C after it copies the picture again
        run = (tuple(ids), "*" if self._fold else key, self.doc.edits)
        if self._style_edit == run and self.doc.can_undo():  # the same run: the marks change, undo keeps its single step
            by_id = {n.id: n for n in news}
            self.doc.items = [by_id.get(i.id, i) for i in self.doc.items]
        else:
            self.doc.replace_many(news)  # a new run of changes: one checkpoint for it
            self._style_edit = (tuple(ids), run[1], self.doc.edits)  # (the step just made is part of the run)
        self.changed.emit()
        self.update()

    def _min_drag(self) -> float:
        """MIN_DRAG is in screen pixels (the person's hand), so on a picture shown smaller than life it is more picture pixels."""
        return max(1.0, MIN_DRAG / max(self.zoom, 0.05))

    def item(self, item_id: str) -> Optional[Item]:
        return next((i for i in self.doc.items if i.id == item_id), None)

    # ---- the tools (picture coordinates) ----
    def stop_eyedropper(self) -> bool:
        was, self.eyedropper = self.eyedropper, False
        if was:
            self.setCursor(Qt.ArrowCursor if self.tool == "select" else Qt.CrossCursor)
        return was

    def start_eyedropper(self):
        self.finish_text()
        self.eyedropper = True
        self.setCursor(Qt.CrossCursor)
        self.message.emit("Click the picture to take a color from it (Esc to cancel).")

    def press(self, pt: QPointF):
        if not self.finish_text():
            return
        if self.eyedropper:  # the color of the picture itself, under any marks
            self.stop_eyedropper()
            x, y = int(pt.x()), int(pt.y())
            if 0 <= x < self.doc.base.width() and 0 <= y < self.doc.base.height():
                self.color_picked.emit(self.doc.base.pixelColor(x, y).name())
            return
        t, u = self.tool, self.u()
        if t == "select":
            ids = self.selected_ids()
            h = self._handle_at(pt) if len(ids) == 1 else ""
            if h:
                grabbed = self.item(self.selected)
                orig = None
                if grabbed is not None and grabbed.kind not in LINE_KINDS:  # the corner that stays put, as it was when the drag began
                    orig = (*sorted((grabbed.x, grabbed.x2)), *sorted((grabbed.y, grabbed.y2)))
                self._drag = {"mode": "handle", "which": h, "id": self.selected, "moved": False, "orig": orig}
                return
            under = next((self.item(i) for i in ids if hit(self.item(i), pt, u)), None)  # what is chosen is picked first
            if under is None:
                under = next((it for it in reversed(self.doc.items) if hit(it, pt, u)), None)
            if under is not None and self._shift:  # Shift-click adds a mark to the choice, or takes it out
                chosen = [i for i in ids if i != under.id] if under.id in ids else ids + [under.id]
                self._select_many(chosen)
                return
            if under is not None:
                if under.id not in ids:
                    self._select(under.id, chosen=True)
                    ids = [under.id]
                self.chosen = True  # a click on a mark is a choice
                self._drag = {"mode": "move", "last": pt, "ids": ids, "moved": False}
                return
            base = ids if self._shift else []  # Shift on empty ground keeps the choice and adds what the band reaches
            if not self._shift:
                self._select("")
            self._drag = {"mode": "marquee", "start": pt, "base": base}
            self._band = QRectF(pt, pt)
        elif t == "pin":
            it = self._add(self._new_item("pin", x=pt.x(), y=pt.y()))
            if it is None:
                return
            self._select(it.id)
            self.pin_added.emit(it.id)
            self.changed.emit()
        elif t in SHAPE_TOOLS:
            self._drag = {"mode": "shape", "start": pt}
            self._temp = self._new_item(t, x=pt.x(), y=pt.y(), x2=pt.x(), y2=pt.y())
        elif t == "pen":
            self._drag = {"mode": "pen"}
            self._temp = self._new_item("pen", points=[[pt.x(), pt.y()]])
        elif t == "text":
            self.begin_text(pt)
        elif t == "callout":  # press where the words go, drag to where the tail points
            self._drag = {"mode": "callout", "start": pt}
            self._temp = self._new_item("line", x=pt.x(), y=pt.y(), x2=pt.x(), y2=pt.y())
            self._temp.end = "none"
        elif t in ("redact", "crop", "grab"):
            self._drag = {"mode": "band", "start": pt}
            self._band = QRectF(pt, pt)
        elif t in ("sel_rect", "sel_ellipse", "sel_free"):
            if self._inside_selection(pt):  # carry the chosen pixels
                import pixels

                part, where = pixels.lifted(self.doc.base, self.selection)
                self._drag = {"mode": "pxmove", "start": pt, "part": part, "where": where, "d": (0, 0)}
            else:
                self._drag = {"mode": "pxsel", "start": pt, "points": [(pt.x(), pt.y())], "add": self._shift and self.selection is not None}
                self._band = QRectF(pt, pt)
        elif t == "wand":
            self.pick_by_color(pt)
        elif t == "edit_text":
            self.edit_words_at.emit(QPoint(int(pt.x()), int(pt.y())))
        elif t == "fill":
            if self.doc.flood_fill(int(pt.x()), int(pt.y()), self.color, self.wand_tolerance):
                self.selection, self._sel_overlay = None, None
                self.changed.emit()
            else:
                self.message.emit("Nothing to fill there.")
        elif t == "eraser":
            self._drag = {"mode": "erase", "points": [(pt.x(), pt.y())]}
        self.update()

    def move(self, pt: QPointF):
        d = self._drag
        if not d:
            return
        if d["mode"] == "pxmove":
            d["d"] = (round(pt.x() - d["start"].x()), round(pt.y() - d["start"].y()))
        elif d["mode"] == "pxsel":
            d["points"].append((pt.x(), pt.y()))
            self._band = QRectF(d["start"], pt).normalized()
        elif d["mode"] == "erase":
            d["points"].append((pt.x(), pt.y()))
        elif d["mode"] == "callout" and self._temp:
            self._temp.x2, self._temp.y2 = pt.x(), pt.y()
        elif d["mode"] == "shape" and self._temp:
            self._temp.x2, self._temp.y2 = self._constrained(self._temp, pt)
        elif d["mode"] == "pen" and self._temp:
            last = self._temp.points[-1]
            if abs(pt.x() - last[0]) + abs(pt.y() - last[1]) >= 1.5:
                self._temp.points.append([pt.x(), pt.y()])
        elif d["mode"] in ("band", "marquee"):
            self._band = QRectF(d["start"], pt).normalized()
        elif d["mode"] == "move":
            its = [self.item(i) for i in d["ids"]]
            its = [i for i in its if i]
            if its:
                dx, dy = pt.x() - d["last"].x(), pt.y() - d["last"].y()
                if not d["moved"] and abs(dx) + abs(dy) > 0:
                    d["redo"] = self.doc.redo_steps()  # a canceled drag gives these back
                    self.doc.checkpoint()  # only a real movement is a change (a click that moves nothing leaves undo and redo alone)
                for it in its:
                    moved = it.moved(dx, dy)
                    it.x, it.y, it.x2, it.y2, it.points = moved.x, moved.y, moved.x2, moved.y2, moved.points
                d["last"] = pt
                d["moved"] = d["moved"] or abs(dx) + abs(dy) > 0
        elif d["mode"] == "handle":
            it = self.item(d["id"])
            if it:
                if not d["moved"]:
                    d["redo"] = self.doc.redo_steps()
                    self.doc.checkpoint()
                    d["moved"] = True
                self._drag_handle(it, d["which"], pt, d.get("orig"))
        self.update()

    def release(self, pt: QPointF):
        d, self._drag = self._drag, None
        if not d:
            return
        if d["mode"] == "shape" and self._temp:
            it, self._temp = self._temp, None
            it.x2, it.y2 = self._constrained(it, pt)
            if abs(it.x2 - it.x) + abs(it.y2 - it.y) >= self._min_drag():
                if self._add(it) is None:
                    self.update()
                    return
                self._select(it.id)
                self.changed.emit()
                if it.kind == "blur":
                    self.message.emit(BLUR_NOTE)
        elif d["mode"] == "pen" and self._temp:
            it, self._temp = self._temp, None
            if len(it.points) >= 2 and self._add(it) is not None:
                self.changed.emit()
        elif d["mode"] == "marquee":
            r = QRectF(d["start"], pt).normalized()
            self._band = None
            u = self.u()
            if r.width() >= self._min_drag() or r.height() >= self._min_drag():
                inside = [i.id for i in self.doc.items if touches(i, r, u)]
                self._select_many(list(dict.fromkeys(d["base"] + inside)))
            elif d["base"]:  # a Shift-click on nothing: the choice stays as it was
                self._select_many(d["base"])
        elif d["mode"] == "pxmove":
            dx, dy = d["d"]
            if (dx, dy) != (0, 0) and self.doc.move_pixels(self.selection, dx, dy, self._behind()):
                import pixels

                self.set_selection(pixels.translated(self.selection, dx, dy))
                self.changed.emit()
                if self._behind() == AROUND:
                    self.message.emit(self.doc.fill_note)
            elif (dx, dy) != (0, 0) and self._behind() == AROUND and self.doc.fill_note:
                self.message.emit(self.doc.fill_note)
        elif d["mode"] == "pxsel":
            self._band = None
            self._finish_selection(d, pt)
        elif d["mode"] == "erase":
            pts = d["points"] + [(pt.x(), pt.y())]
            if self.doc.erase(pts, self.eraser_size):
                self.changed.emit()
        elif d["mode"] == "callout":
            self._temp = None
            start = d["start"]
            far = abs(pt.x() - start.x()) + abs(pt.y() - start.y()) >= self._min_drag() * 2
            tail = QPointF(pt) if far else QPointF(start.x() + 40, start.y() + 70)  # a click: a tail below and to the right, to be dragged
            self.begin_text(start, tail=tail)
        elif d["mode"] == "band":
            r = QRectF(d["start"], pt).normalized().toAlignedRect()  # the release position counts even if no move was seen
            self._band = None
            if r.width() >= self._min_drag() and r.height() >= self._min_drag():
                if self.tool == "redact":
                    if self.doc.redact(r, self.redact_mode):
                        self.message.emit("Redacted: those pixels are gone from the picture. Once saved (that happens at once) a redaction is permanent."
                                          + (" " + self.doc.take_notice() + "." if self.doc.notice else ""))
                        self.changed.emit()
                    else:
                        self.message.emit("Nothing was redacted: that area is outside the picture.")
                elif self.tool == "grab":
                    area = r.intersected(self.doc.base.rect())
                    if area.width() >= 1 and area.height() >= 1:
                        self.grab_text.emit(area)
                elif self.tool == "crop":
                    self._crop = r.intersected(self.doc.base.rect())
                    self.message.emit("Press Enter to crop, Esc to cancel.")
        elif d["mode"] in ("move", "handle"):
            if d["moved"]:
                self.changed.emit()
        self.update()

    def add_tail(self) -> bool:
        """Gives the chosen text mark one more tail (a callout), pointing below it; drag its handle to where it should point."""
        from document import MAX_TAILS

        it = self.item(self.selected) if len(self.selected_ids()) == 1 else None
        if it is None or it.kind != "text" or len(it.points) >= MAX_TAILS:
            return False
        new = copy.deepcopy(it)
        box = text_box(it, self.u())
        new.points.append([box.center().x() + 40 * len(new.points), box.bottom() + 50])
        self.doc.replace(new)
        self.changed.emit()
        self.update()
        return True

    def remove_tail(self) -> bool:
        it = self.item(self.selected) if len(self.selected_ids()) == 1 else None
        if it is None or it.kind != "text" or not it.points:
            return False
        new = copy.deepcopy(it)
        new.points.pop()
        self.doc.replace(new)
        self.changed.emit()
        self.update()
        return True

    # ---- choosing and changing pixels ----
    def _inside_selection(self, pt: QPointF) -> bool:
        m = self.selection
        x, y = int(pt.x()), int(pt.y())
        return m is not None and 0 <= x < m.width() and 0 <= y < m.height() and m.pixelColor(x, y).alpha() == 255

    def set_selection(self, mask: Optional[QImage]):
        import pixels

        self.selection = None if pixels.is_empty(mask) else mask
        self._sel_overlay = None
        self.update()

    def _behind(self) -> str:
        if self.pixel_behind == AROUND:
            return AROUND
        return self.color if self.pixel_behind == "colour" else ""

    def _union(self, a: Optional[QImage], b: QImage) -> QImage:
        if a is None:
            return b
        out = a.copy()
        p = QPainter(out)
        try:
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.drawImage(0, 0, b)
        finally:
            p.end()
        return out

    def _finish_selection(self, d, pt: QPointF):
        import pixels

        size = self.doc.base.size()
        start = d["start"]
        r = QRectF(start, pt).normalized().toAlignedRect()
        if self.tool == "sel_free":
            mask = pixels.free_mask(size, d["points"] + [(pt.x(), pt.y())])
        elif r.width() < 2 or r.height() < 2:
            self.set_selection(None)  # a click on nothing: the choice is dropped
            return
        elif self.tool == "sel_ellipse":
            mask = pixels.ellipse_mask(size, r)
        else:
            mask = pixels.rect_mask(size, r)
        self.set_selection(self._union(self.selection, mask) if d.get("add") else mask)

    def pick_by_color(self, pt: QPointF, contiguous: bool = True):
        """The magic wand: the pixels like the one clicked (joined to it, or every one in the picture), within the tolerance."""
        import pixels

        mask = pixels.wand_mask(self.doc.base, int(pt.x()), int(pt.y()), self.wand_tolerance, contiguous)
        if mask is None:
            self.message.emit("The magic wand could not read there (outside the picture, or the picture is too big for it).")
            return
        self.set_selection(self._union(self.selection, mask) if self._shift and self.selection is not None else mask)

    def invert_selection(self):
        import pixels

        if self.selection is not None:
            self.set_selection(pixels.invert(self.selection))

    def delete_pixels(self) -> bool:
        if self.selection is None:
            return False
        ok = self.doc.delete_pixels(self.selection, self._behind())
        if ok:
            self.changed.emit()
        if self._behind() == AROUND and self.doc.fill_note:
            self.message.emit(self.doc.fill_note)
        self.update()
        return ok

    def fill_around(self) -> bool:
        """Takes the chosen pixels out and fills the place from what is round it (whatever the 'moved pixels leave' choice is)."""
        if self.selection is None:
            return False
        how = self.doc.fill_from_around(self.selection)
        if how:
            self.changed.emit()
        self.message.emit(how or self.doc.fill_note)
        self.update()
        return bool(how)

    def fill_selection(self) -> bool:
        if self.selection is None:
            return False
        ok = self.doc.delete_pixels(self.selection, self.color)
        if ok:
            self.changed.emit()
        self.update()
        return ok

    def selected_pixels(self) -> QImage:
        return self.doc.copy_pixels(self.selection) if self.selection is not None else QImage()

    def set_lens_zoom(self, zoom: float):
        """The zoom for new lenses, and for the chosen ones."""
        from document import MAX_ZOOM, MIN_ZOOM

        self.lens_zoom = min(max(float(zoom), MIN_ZOOM), MAX_ZOOM)
        chosen = [copy.deepcopy(i) for i in self.doc.items if i.id in self.selected_ids() and i.kind == "magnify"]
        for c in chosen:
            c.zoom = self.lens_zoom
        if chosen and self.doc.replace_many(chosen):
            self.changed.emit()
            self.update()

    def toggle_lens_shape(self) -> bool:
        """Round or square, for the chosen lenses and spotlights."""
        chosen = [copy.deepcopy(i) for i in self.doc.items if i.id in self.selected_ids() and i.kind in ("magnify", "spotlight")]
        for c in chosen:
            c.shape = "square" if c.shape == "circle" else "circle"
        if chosen and self.doc.replace_many(chosen):
            self.changed.emit()
            self.update()
            return True
        return False

    def set_suggestions(self, boxes):
        self.suggestions = [(QRect(b), bool(t)) for b, t in boxes]
        self.update()

    def redact_areas(self, rects) -> int:
        """Redacts each of these areas for real (the same Redact as the tool: the pixels are destroyed, and it is kept at once). Returns how many."""
        n = 0
        for r in rects:
            if self.doc.redact(QRect(r), self.redact_mode):
                n += 1
        if n:
            self.message.emit(f"Redacted {n} area(s): those pixels are gone from the picture. Once saved (that happens at once) a redaction is permanent."
                              + (" " + self.doc.take_notice() + "." if self.doc.notice else ""))
            self.changed.emit()
        self.update()
        return n

    def apply_crop(self) -> bool:
        if not self._crop:
            return False
        removed = self.doc.crop(self._crop)
        self._crop = None
        self._fit = True
        if removed:
            self.message.emit(f"Cropped. {removed} mark(s) that were outside the new picture were removed with it (Undo brings them back).")
        self.changed.emit()
        self.update()
        return True

    def cancel(self) -> bool:
        """Esc: drops what is in progress (a drag that moved something is put back where it was). True when there was something in progress."""
        self.finish_text(commit=False)
        was_picking = self.stop_eyedropper()
        d = self._drag
        rolled = bool(d and d["mode"] in ("move", "handle") and d["moved"])
        if rolled:
            self.doc.rollback(d.get("redo"))
            self.changed.emit()
        busy = bool(d or self._temp is not None or self._band is not None or self._crop is not None)  # a new shape, stroke or area too
        self._drag = self._temp = self._band = self._crop = None
        self.update()
        return rolled or busy or was_picking

    def delete_selected(self):
        ids = self.selected_ids()
        if not ids and self.selection is not None:  # no mark is chosen but pixels are: Delete clears them
            self.delete_pixels()
            return
        if ids:
            self.doc.remove_many(ids)
            self._select("")
            self.changed.emit()

    def nudge(self, dx: float, dy: float) -> bool:
        """Moves the chosen marks by dx, dy picture pixels (the arrow keys; Shift for ten). A run of nudges of the same marks is one step to undo.
        False when no mark is chosen (the key is then left to the window round the picture)."""
        its = [self.item(i) for i in self.selected_ids()]
        its = [i for i in its if i]
        if not its or self._drag:
            return False
        ids = tuple(i.id for i in its)
        w, h = self.doc.base.width(), self.doc.base.height()
        moves = [(it, it.moved(dx, dy)) for it in its]
        if any(_touches(it, w, h) and not _touches(moved, w, h) for it, moved in moves):  # the group stops at the edge of the picture when one mark would leave it: the marks keep their places among themselves
            return True
        if self._nudged != (ids, self.doc.edits):
            self.doc.checkpoint()
        for it, moved in moves:
            it.x, it.y, it.x2, it.y2, it.points = moved.x, moved.y, moved.x2, moved.y2, moved.points
        self._nudged = (ids, self.doc.edits)
        self.changed.emit()
        self.update()
        return True

    # ---- handles for arrows and boxes ----
    def _handles(self, it: Item):
        if it.kind in LINE_KINDS:
            return {"a": QPointF(it.x, it.y), "b": QPointF(it.x2, it.y2)}
        if it.kind in BOX_KINDS:
            x1, x2 = sorted((it.x, it.x2))
            y1, y2 = sorted((it.y, it.y2))
            return {"nw": QPointF(x1, y1), "ne": QPointF(x2, y1), "sw": QPointF(x1, y2), "se": QPointF(x2, y2)}
        if it.kind == "text" and it.points:  # a callout: a handle on the tip of each tail
            return {f"t{n}": QPointF(px, py) for n, (px, py) in enumerate(it.points)}
        return {}

    def _handle_at(self, pt: QPointF) -> str:
        it = self.item(self.selected)
        if not it:
            return ""
        r = HANDLE * self.u() / max(self.zoom, 0.1) * 1.4
        for name, p in self._handles(it).items():
            if abs(p.x() - pt.x()) <= r and abs(p.y() - pt.y()) <= r:
                return name
        return ""

    def _drag_handle(self, it: Item, which: str, pt: QPointF, orig=None):
        if which.startswith("t") and which[1:].isdigit():  # the tip of a callout's tail
            n = int(which[1:])
            if n < len(it.points):
                it.points[n] = [pt.x(), pt.y()]
            return
        if it.kind in LINE_KINDS:
            if which == "a":
                it.x, it.y = pt.x(), pt.y()
            else:
                it.x2, it.y2 = pt.x(), pt.y()
            return
        x1, x2, y1, y2 = orig or (*sorted((it.x, it.x2)), *sorted((it.y, it.y2)))
        # the opposite corner is where it was when the drag began, so dragging past it turns the shape over instead of collapsing it
        px, py = pt.x(), pt.y()
        it.x, it.x2 = (x2, px) if "w" in which else (x1, px)
        it.y, it.y2 = (y2, py) if "n" in which else (y1, py)

    # ---- text marks ----
    def begin_text(self, pt: QPointF, existing: Optional[Item] = None, tail: Optional[QPointF] = None):
        if not self.finish_text():
            return  # the box before this one could not be kept and is still open
        ed = _TextEdit(self)
        spellunderline.attach(ed, spellcheck.shared)  # (red underlines and suggestions; no checker, no underlines)
        ed.finished.connect(self.finish_text)
        ed.setPlaceholderText("Type, then click away (Ctrl+Enter to finish)")
        ed.setStyleSheet("QPlainTextEdit{background:#fffbe6;color:#111;border:2px solid #2f9bff;font-size:15px;}")
        p = self.to_view(pt)
        w, h = min(260, max(120, self.width() - 8)), min(90, max(60, self.height() - 8))
        x = min(max(0, int(p.x())), max(0, self.width() - w))  # inside the canvas, whatever part of the picture was clicked
        y = min(max(0, int(p.y())), max(0, self.height() - h))
        ed.setGeometry(x, y, w, h)
        if existing:
            ed.setPlainText(existing.text)
        ed.show()
        ed.setFocus()
        self._editor = ed
        self._editing = {"pt": pt, "item": existing.id if existing else "", "tail": tail}

    def finish_text(self, commit: bool = True) -> bool:
        """Puts the typed text on the picture (or drops it, with commit=False). When the picture will not take it (too much text on it already)
        the box stays open with what was typed, and the person is told; False then, True otherwise."""
        ed = self._editor
        if ed is None:
            return True
        text = ed.toPlainText().strip()
        info = self._editing
        if commit and text:
            if info["item"] and self.item(info["item"]):
                it = copy.deepcopy(self.item(info["item"]))
                it.text = text
                try:
                    self.doc.replace(it)
                except ValueError as e:
                    self.message.emit(str(e) + " What you typed is still in the box: shorten it, or press Esc to leave it as it was.")
                    self.update()
                    return False
            else:
                pt = info["pt"]
                tail = info.get("tail")
                extra = {"points": [[tail.x(), tail.y()]]} if tail is not None else {}
                if self._add(self._new_item("text", text=text, x=pt.x(), y=pt.y(), **extra)) is None:
                    self.update()
                    return False
        self._editor = None
        ed.hide()
        ed.deleteLater()
        if commit and text:
            self.changed.emit()
        self.update()
        return True

    # ---- view ----
    def _fit_zoom(self) -> float:
        iw, ih = self.doc.base.width(), self.doc.base.height()
        return min(max(self.width() - 24, 50) / iw, max(self.height() - 24, 50) / ih, 1.0)

    def _layout(self):
        if self._fit:
            was, self.zoom = self.zoom, self._fit_zoom()
            if abs(was - self.zoom) > 1e-9:
                self.zoom_changed.emit(self.zoom)
        iw, ih = self.doc.base.width() * self.zoom, self.doc.base.height() * self.zoom
        if self._fit:
            self._off = QPointF((self.width() - iw) / 2, (self.height() - ih) / 2)

    def to_img(self, p) -> QPointF:
        self._layout()
        return QPointF((p.x() - self._off.x()) / self.zoom, (p.y() - self._off.y()) / self.zoom)

    def to_view(self, p) -> QPointF:
        self._layout()
        return QPointF(p.x() * self.zoom + self._off.x(), p.y() * self.zoom + self._off.y())

    def set_zoom(self, z: float, around: Optional[QPointF] = None):
        self._layout()
        z = min(max(z, 0.05), 8.0)
        c = around if around is not None else QPointF(self.width() / 2, self.height() / 2)
        img = self.to_img(c)
        self._fit = False
        was, self.zoom = self.zoom, z
        self._off = QPointF(c.x() - img.x() * z, c.y() - img.y() * z)
        self.update()
        if abs(was - z) > 1e-9:
            self.zoom_changed.emit(z)

    def fit(self):
        self._fit = True
        self.update()

    # ---- painting ----
    def paintEvent(self, _):
        self._layout()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d1014"))
        out = None
        if self.preview_export:
            out = render(self.doc, self.preview_margin, self.dark_margin)
            z = min(max(self.width() - 24, 50) / out.width(), max(self.height() - 24, 50) / out.height(), 1.0)
            pic = QRectF((self.width() - out.width() * z) / 2, (self.height() - out.height() * z) / 2, out.width() * z, out.height() * z)
        else:
            pic = QRectF(self._off.x(), self._off.y(), self.doc.base.width() * self.zoom, self.doc.base.height() * self.zoom)
        around = QPainterPath()  # (the glow is in the dark around the picture, not under it: a see-through picture shows the dark it always had)
        around.addRect(QRectF(self.rect()))
        hole = QPainterPath()
        hole.addRect(pic)
        p.save()
        p.setClipPath(around.subtracted(hole))
        skin.paint_glow(p, self.rect(), strength=0.8)  # (the look's glow in the corner of the picture area; none outside Sidenote's look)
        p.restore()
        if out is not None:
            p.drawImage(pic, out)
            p.end()
            return
        p.translate(self._off)
        p.scale(self.zoom, self.zoom)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1.0)
        p.drawImage(0, 0, self.doc.base)
        dragged = ()
        if self._drag and self._drag.get("mode") in ("move", "handle") and self._drag.get("moved"):
            dragged = self._drag.get("ids") or [self._drag.get("id")]  # (a blur being dragged is only outlined until it is let go)
        paint_marks(p, self.doc, draft_ids=dragged)
        if self._temp:
            paint_item(p, self._temp, 0, self.u())
        p.setRenderHint(QPainter.Antialiasing, False)
        pen_w = 1.5 / self.zoom
        sel_ids = self.selected_ids()
        for sid in sel_ids:
            it = self.item(sid)
            p.setPen(QPen(QColor("#2f9bff"), pen_w, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(bounds(it, self.u()))
            if len(sel_ids) == 1:
                r = HANDLE * self.u() / self.zoom * 0.6
                p.setPen(QPen(QColor("#ffffff"), pen_w))
                p.setBrush(QColor("#2f9bff"))
                for pt in self._handles(it).values():
                    p.drawRect(QRectF(pt.x() - r, pt.y() - r, 2 * r, 2 * r))
        if self.selection is not None and self.selection.size() == self.doc.base.size():
            if self._sel_overlay is None:
                import pixels

                tint = QImage(self.selection.size(), QImage.Format_ARGB32)
                tint.fill(QColor(47, 155, 255, 80))
                q = QPainter(tint)
                q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                q.drawImage(0, 0, self.selection)
                q.end()
                self._sel_overlay = tint
                self._sel_box = pixels.bounds(self.selection)
            p.drawImage(0, 0, self._sel_overlay)
            p.setPen(QPen(QColor("#2f9bff"), pen_w, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(self._sel_box))
        d = self._drag
        if d and d.get("mode") == "pxmove" and d["part"] is not None and not d["part"].isNull():  # the carried pixels, where they will land
            dx, dy = d["d"]
            p.setOpacity(0.85)
            p.drawImage(d["where"].x() + dx, d["where"].y() + dy, d["part"])
            p.setOpacity(1.0)
            p.setPen(QPen(QColor("#2f9bff"), pen_w, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(d["where"].translated(dx, dy)))
        elif d and d.get("mode") == "erase" and len(d["points"]) >= 1:  # the brush as it goes
            p.setPen(QPen(QColor(255, 255, 255, 170), max(1.0, self.eraser_size), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            for a, b in zip(d["points"], d["points"][1:] or d["points"]):
                p.drawLine(QPointF(*a), QPointF(*b))
        if self._band:
            marquee = self._drag is not None and self._drag.get("mode") == "marquee"
            col = QColor("#000000") if self.tool == "redact" else QColor("#2f9bff")
            fill = QColor(col)
            fill.setAlpha(110 if self.tool == "redact" else 40)
            p.setPen(QPen(QColor("#2f9bff") if self.tool == "crop" or marquee else QColor("#ff3b30"), pen_w, Qt.DashLine))
            p.setBrush(fill)
            p.drawRect(self._band)
        for box, ticked in self.suggestions:  # what the automatic search found: shown, never acted on without the person's say
            p.setPen(QPen(QColor("#ff9f0a"), pen_w * (1.6 if ticked else 1), Qt.DashLine))
            p.setBrush(QColor(255, 159, 10, 70 if ticked else 0))
            p.drawRect(QRectF(box))
        if self._crop:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            full = QRectF(self.doc.base.rect())
            c = QRectF(self._crop)
            p.drawRect(QRectF(0, 0, full.width(), c.top()))
            p.drawRect(QRectF(0, c.bottom() + 1, full.width(), full.height() - c.bottom() - 1))
            p.drawRect(QRectF(0, c.top(), c.left(), c.height()))
            p.drawRect(QRectF(c.right() + 1, c.top(), full.width() - c.right() - 1, c.height()))
            p.setPen(QPen(QColor("#2f9bff"), pen_w, Qt.SolidLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(c)
        p.end()

    # ---- Qt events ----
    def mousePressEvent(self, e):
        self._shift = bool(e.modifiers() & Qt.ShiftModifier)
        if self.preview_export:
            return
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and e.modifiers() & Qt.AltModifier):
            self._pan = e.position()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() == Qt.LeftButton:
            self.press(self.to_img(e.position()))

    def mouseMoveEvent(self, e):
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self._fit = False
            self._off = self._off + d
            self.update()
            return
        self._shift = bool(e.modifiers() & Qt.ShiftModifier)
        self.move(self.to_img(e.position()))

    def mouseReleaseEvent(self, e):
        self._shift = bool(e.modifiers() & Qt.ShiftModifier)
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.ArrowCursor if self.tool == "select" else Qt.CrossCursor)
            return
        if e.button() == Qt.LeftButton:
            self.release(self.to_img(e.position()))

    def mouseDoubleClickEvent(self, e):
        it = None
        pt = self.to_img(e.position())
        for cand in reversed(self.doc.items):
            if cand.kind == "text" and hit(cand, pt, self.u()):
                it = cand
                break
        if it:
            self.begin_text(QPointF(it.x, it.y), existing=it)
        else:
            self.mousePressEvent(e)  # the second press of a quick pair is still a press (Qt delivers it as a double click)

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if dy == 0:  # a sideways scroll or an empty event is not a zoom
            return
        f = 1.15 if dy > 0 else 1 / 1.15
        self.set_zoom(self.zoom * f, e.position())

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
        elif k == Qt.Key_Escape:
            if not self.cancel():
                self.set_selection(None)  # nothing in progress: Esc lets go of the chosen pixels
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_crop()
        elif k in _ARROWS and self.nudge(*(d * (10 if e.modifiers() & Qt.ShiftModifier else 1) for d in _ARROWS[k])):
            pass
        else:
            super().keyPressEvent(e)
