"""The editor: the tools as one row of icons across the top, the picture in the middle, and a panel on the right (the chosen tool's properties, and the capture's title, tags, notes and ways out)."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from typing import Callable, Optional

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QPointF, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QFont, QGuiApplication, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QColorDialog, QDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFontComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QWidgetAction,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSpinBox, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

import archive
import export
import imagedialogs
import officecom
import pixels
import spellcheck
import spellunderline
import stylegallery
import store
import strip
import effectspanel
import styledialogs
import styles
import friendlyicons
from canvas import Canvas
from document import AROUND, DEFAULT_COLORS, MAX_TEXT, MAX_TITLE, MIN_BLUR, Document
from render import _contrast
from safetext import plain
import safetext
from colorpopup import ColorPopup

def file_uri(path: str) -> str:
    """file:///C:/folder/name.png for a local path (letters, digits and a few signs as they are, the rest as %XX)."""
    out = []
    for ch in os.path.abspath(path).replace(os.sep, "/"):
        out.append(ch if ch.isascii() and (ch.isalnum() or ch in "/-_.~:") else "".join("%%%02X" % b for b in ch.encode("utf-8")))
    return "file:///" + "".join(out).lstrip("/")


class DragHandle(QLabel):
    """Drag this out of the window onto a folder, an e-mail or a chat to drop the finished picture there as a file."""

    def __init__(self, make_file: Callable[[], str], parent=None, failed: Optional[Callable[[str], None]] = None, made: Optional[Callable[[], None]] = None):
        super().__init__("Drag the picture out as a file", parent)
        self.make_file = make_file
        self.failed = failed or (lambda _msg: None)
        self.made = made or (lambda: None)  # called when the file is ready and the drag begins (the drag loop blocks until it is dropped)
        self.setAlignment(Qt.AlignCenter)
        self.setToolTip(safetext.plain("Drag this to a folder, a message or another program to drop the picture there"))
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("note")  # (a glass panel from the look: the corner glow can be behind this line)
        self.setMinimumHeight(28)
        self._start = None
        self.started = 0  # how many drags were started (for the tests)

    def mousePressEvent(self, e):
        self._start = e.position().toPoint()

    def mouseMoveEvent(self, e):
        if self._start is None or not (e.buttons() & Qt.LeftButton):
            return
        if (e.position().toPoint() - self._start).manhattanLength() < QApplication.startDragDistance():
            return
        self._start = None
        self.start_drag()

    def start_drag(self):
        try:
            path = self.make_file()
        except Exception as e:  # a full disk or a locked file: said, not swallowed
            self.failed("The picture could not be made ready to drag: " + str(e))
            return
        self.made()
        md = QMimeData()
        md.setData("text/uri-list", QByteArray(file_uri(path).encode("ascii") + b"\r\n"))  # (Windows turns this into a dropped file)
        drag = QDrag(self)
        drag.setMimeData(md)
        self.started += 1
        if store.in_test_mode():  # a drag loop would wait for a mouse that never comes
            return
        drag.exec(Qt.CopyAction)


TEMP_PREFIX = "snapjot-open-"


def sweep_temp(folder: Optional[str] = None, max_age_days: float = 1.0, now: Optional[float] = None, prefix: str = TEMP_PREFIX) -> int:
    """Removes folders left behind in the temporary folder by "open in another program" and drag-out (after a crash, or when a
    program held the picture at close): those older than `max_age_days`. Returns how many were removed."""
    import time

    base = folder or tempfile.gettempdir()
    now = time.time() if now is None else now
    removed = 0
    try:
        names = os.listdir(base)
    except OSError:
        return 0
    for n in names:
        p = os.path.join(base, n)
        try:
            if n.startswith(prefix) and os.path.isdir(p) and not os.path.islink(p) and now - os.path.getmtime(p) > max_age_days * 86400:
                shutil.rmtree(p, ignore_errors=True)
                removed += not os.path.exists(p)
        except OSError:
            continue
    return removed


TOOL_KEYS = [("select", "Select", "V"), ("pin", "Pin", "P"), ("arrow", "Arrow", "A"), ("line", "Line", "L"), ("box", "Box", "B"),
             ("ellipse", "Ellipse", "E"), ("rounded", "Rounded box", "O"), ("highlight", "Highlight", "H"), ("blur", "Blur (look)", "U"), ("pen", "Pen", "D"),
             ("text", "Text", "T"), ("callout", "Callout", "K"), ("magnify", "Magnify lens", "Z"), ("spotlight", "Spotlight", "Y"), ("redact", "Redact", "R"), ("crop", "Crop", "C"), ("grab", "Grab text", "G"),
             ("sel_rect", "Pixels: box", "M"), ("sel_ellipse", "Pixels: oval", "N"),
             ("sel_free", "Pixels: free shape", "F"), ("wand", "Magic wand", "W"), ("fill", "Fill", "J"), ("eraser", "Eraser", "X"), ("edit_text", "Change words", "I")]
# the tools that have a button in the row across the top; every other tool is in the "More" list beside them (all of them keep their key)
MAIN_TOOLS = ("select", "arrow", "text", "callout", "box", "pin", "highlight", "blur", "magnify", "crop", "redact")  # in this order across the row
# the words under each symbol in the row (short: the tool's full name is its tooltip)
ROW_LABELS = {"select": "Move", "arrow": "Arrow", "text": "Text", "callout": "Callout", "box": "Shape", "pin": "Step", "highlight": "Highlight",
              "blur": "Blur", "magnify": "Magnify", "crop": "Crop", "redact": "Redact"}
# the sections of the Properties tab, and which of them each tool (or the chosen mark of that kind) uses. A tool that is not named here shows every
# section, and "Show all properties" shows them all for any tool, so no setting is out of reach.
_LINES = ("styles", "colour", "thickness", "opacity", "line", "shapefx")
TOOL_PROPS = {
    "pin": ("styles", "colour", "pins", "opacity"), "arrow": _LINES + ("ends",), "line": _LINES + ("ends",), "box": _LINES, "ellipse": _LINES, "rounded": _LINES,
    "highlight": ("styles", "colour", "opacity"), "blur": ("styles", "blur", "opacity"), "pen": _LINES, "text": ("styles", "colour", "opacity", "text", "shapefx"),
    "callout": _LINES + ("text",), "magnify": ("styles", "colour", "thickness", "opacity", "shapefx"), "spotlight": ("styles", "colour", "thickness", "opacity"),
    "redact": ("redact",), "crop": (), "grab": (), "sel_rect": ("pixels",), "sel_ellipse": ("pixels",), "sel_free": ("pixels",), "wand": ("pixels",),
    "fill": ("colour", "pixels"), "eraser": ("pixels",), "edit_text": ("colour", "text"),
}
# what the chosen tool's properties do, in a sentence (the "?" of the tool options header says it)
PROPS_HELP = {
    "select": "Move: drag a mark to move it. Its properties change the mark you have chosen.",
    "arrow": "Arrow: drag to draw one. Its properties set the color, the thickness, the dash and the two ends.",
    "text": "Text: click and type. Its properties set the color, the font, the size, bold, italic and the background.",
    "callout": "Callout: a text box with a tail. Its properties set its color, its outline and its text.",
    "box": "Shape: drag to draw a box. Its properties set the color, the thickness, the dash, the fill and the shadow.",
    "pin": "Step: click to put the next number. Its properties set the color, the shape of the pin and where the count starts.",
    "highlight": "Highlight: drag over the words to mark them. Its properties set the color and how see-through it is.",
    "blur": "Blur: drag to blur an area. Its properties set how strong the blur is.",
    "magnify": "Magnify: drag a lens over a detail. Its properties set the color, the thickness and the shadow.",
    "crop": "Crop: drag the edges of the picture. Crop has no properties of its own.",
    "redact": "Redact: drag over something to hide it for good. It has no properties: what is covered is destroyed.",
    "pen": "Pen: draw freehand. Its properties set the color, the thickness, the dash, the shadow and how see-through it is.",
    "line": "Line: drag to draw one. Its properties set the color, the thickness, the dash, the shadow and the two ends.",
    "ellipse": "Ellipse: drag to draw one. Its properties set the color, the thickness, the dash, the fill and the shadow.",
    "rounded": "Rounded box: drag to draw one. Its properties set the color, the thickness, the dash, the fill and the shadow.",
    "spotlight": "Spotlight: drag over what to light; the rest of the picture is dimmed. Its properties set how dark the rest is.",
    "grab": "Grab text: drag over the words to copy them. It has no properties of its own.",
    "sel_rect": "Pixels, box: drag a square over pixels to choose them. Its properties set how the chosen pixels are filled when they are moved or deleted.",
    "sel_ellipse": "Pixels, oval: drag an oval over pixels to choose them. Its properties set how the chosen pixels are filled when they are moved or deleted.",
    "sel_free": "Pixels, free shape: drag round pixels to choose them. Its properties set how the chosen pixels are filled when they are moved or deleted.",
    "wand": "Magic wand: click a color to choose all of it. Its properties set how close a color must be to be chosen.",
    "fill": "Fill: click a flat area to paint it in the color in use. Its properties set the color and how close a color must be to be filled.",
    "eraser": "Eraser: rub out pixels to show the background. Its properties set how the rubbed edge is blended.",
    "edit_text": "Change words: click the words in the picture to change them. Its properties set the color of the new words.",
    "select": "Move: drag a mark to move it. Its properties change the mark you have chosen.",
}
END_LABELS = [("None", "none"), ("Arrowhead", "arrow"), ("Round", "round"), ("T", "tee")]


def _when(created):
    """The local time of a capture, or None when the time is missing or damaged (a stored time that the system cannot show must not break
    the strip: a capture without a time is named without one)."""
    try:
        return time.localtime(created) if created else None
    except (OverflowError, OSError, ValueError):
        return None


def capture_name(title, app, created) -> str:
    """A capture's name in a question about it and in its tile's tooltip: its title, or else when and from what it was taken. Two untitled
    captures stay apart; a capture from another day says its date."""
    t = (title or "").strip()
    if t:
        return t
    bits = ["Capture"]
    prog = os.path.basename(str(app or ""))[:40]
    if prog:
        bits.append("from " + prog)
    when = _when(created)
    if when is not None:
        same_day = when.tm_yday == time.localtime().tm_yday and when.tm_year == time.localtime().tm_year
        bits.append("taken " + time.strftime("%H:%M:%S" if same_day else "%d %b %H:%M:%S", when))
    return " ".join(bits)


def capture_short(title, app, created) -> str:
    """A capture's name for a tile's label (short): its title, or the program and the time it was taken."""
    t = (title or "").strip()
    if t:
        return t[:16]
    prog = os.path.basename(str(app or ""))[:10]
    when = _when(created)
    hm = time.strftime("%H:%M", when) if when is not None else ""
    return " ".join(x for x in ("Capture" if not prog else prog, hm) if x)


def line_picture(dash: str, color: str = "#1B3A6B") -> QPixmap:
    """The picture of a line style (solid, dashed, dotted) for the drop-down: drawn here, not read from a file."""
    from PySide6.QtCore import QPointF

    pm = QPixmap(64, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = stylegallery.dash_pen(QColor(color), 3, dash, join=Qt.MiterJoin)  # (the same dash patterns as the gallery's pictures)
    p.setPen(pen)
    p.drawLine(QPointF(4, 8), QPointF(60, 8))
    p.end()
    return pm


def end_picture(end: str, color: str = "#1B3A6B") -> QPixmap:
    """The picture of a line's end (none, arrowhead, round, tee) for the drop-down: drawn here, not read from a file."""
    from PySide6.QtCore import QPointF

    pm = QPixmap(64, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    ink = QColor(color)
    p.setPen(QPen(ink, 3, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(8, 8), QPointF(54, 8))
    p.setBrush(ink)
    p.setPen(Qt.NoPen)
    if end == "arrow":
        p.drawPolygon([QPointF(60, 8), QPointF(50, 3), QPointF(50, 13)])
    elif end == "round":
        p.drawEllipse(QPointF(54, 8), 4.5, 4.5)
    elif end == "tee":
        p.setPen(QPen(ink, 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(56, 2), QPointF(56, 14))
    p.end()
    return pm


class NoteRow(QFrame):
    """One pin's number and its note."""

    edited = Signal(str, str)  # pin id, new text
    chosen = Signal(str)

    def __init__(self, pin_id: str, number, text: str, color: str):
        super().__init__()
        self.pin_id = pin_id
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.badge = QLabel(safetext.plain(str(number)))
        self.badge.setFixedSize(26, 26)
        self.badge.setAlignment(Qt.AlignCenter)
        self.set_color(color)
        self.text = QPlainTextEdit(text)
        spellunderline.attach(self.text, spellcheck.shared)
        self.text.setPlaceholderText("What should the reader notice here?")
        self.text.setFixedHeight(54)
        self.text.textChanged.connect(lambda: self.edited.emit(self.pin_id, self.text.toPlainText()))
        lay.addWidget(self.badge, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)

    def set_color(self, color: str):
        ink = _contrast(QColor(color)).name()  # dark on a light pin, white on a dark one (black pins are common)
        self.badge.setStyleSheet(f"background:{color};color:{ink};border-radius:13px;font-weight:700;")

    def set_text(self, text: str):
        """Shows `text` without it counting as an edit made by the person."""
        if self.text.toPlainText() != text:
            self.text.blockSignals(True)
            self.text.setPlainText(text)
            self.text.blockSignals(False)

    def mousePressEvent(self, e):
        self.chosen.emit(self.pin_id)


def _chevron_icon(color: str) -> QIcon:
    """The drop-down mark of the color tile: a chevron drawn with a pen (no font glyph, so it cannot render as a block)."""
    pm = QPixmap(QSize(12, 8))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor(color), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(1.5, 2.0), QPointF(6.0, 6.5), QPointF(10.5, 2.0)])
    p.end()
    return QIcon(pm)


class Editor(QMainWindow):
    closed = Signal(object)
    keep_changed = Signal(object)  # this capture went from kept to not kept in the library (or back): the strip marks it, and says so when it is not the one shown
    add_to_guide = Signal(object)

    def __init__(self, doc: Document, settings: Optional[dict] = None, on_saved: Optional[Callable] = None, on_office_result: Optional[Callable] = None):
        super().__init__()
        import heavywork

        heavywork.set_window(self)  # (slow changes show their Cancel window over the newest editor, unless another window is the one in use)
        self.settings = settings or store.load_settings()
        self.on_saved = on_saved
        self.on_office_result = on_office_result  # (sentence, failed): told when the window is gone before the program answered, so the answer is not lost
        self.canvas = Canvas(doc)
        self.canvas.color = self.settings.get("pin_color", "#ff3b30")
        self.canvas.dark_margin = bool(self.settings.get("dark_margin"))
        self._rows: dict = {}
        self._typing: Optional[str] = None
        self._dirty = False
        self._discarded = False
        self._temp_dir = None  # a folder of files made for "open in another program" and drag-out, removed on close
        self._temp_n = 0  # a new file name every time, so a second open never meets the first one still held by a program
        self._temp_warn = ""
        self._stuck_temp = None  # a folder a program still held open after a redaction: removed again when this window closes
        self._sending = False  # a picture is being handed to Word, PowerPoint or Excel and its answer is being waited for
        self._closed = False  # the window has been closed (what is still running for it must not touch it afterwards)
        self._temp_level = 0  # the redactions the files in it were made with
        self._office_level = 0  # the redactions this window has seen (a new one wipes the pictures handed to other programs)
        self._closing = False  # inside closeEvent (a box may be open there): the program does not quit meanwhile
        self.save_error = ""
        self._back_to = None  # the page shown before this capture's unsaved-changes question (see ask_unsaved)
        self.unkept = ""  # why the last save failed ("" while the capture is kept as it is)
        self.waiting = False  # opened while the shown capture could not be kept: not shown yet (the strip marks it)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowTitle("Snapjot")
        self.resize(1240, 800)

        # tools: one row of icons across the top (the less used ones are under "More"), the chosen tool's properties in the panel on the right
        self.tool_row = QWidget()
        self.tool_row.setObjectName("toolRow")
        # flat, with no boxes; the chosen tool is the one on a pale tab, and a tool under the pointer lights up a little
        trl = QHBoxLayout(self.tool_row)
        trl.setContentsMargins(8, 4, 8, 4)
        trl.setSpacing(2)
        self.group = QButtonGroup(self)
        self.tool_buttons = {}
        self.more_actions = {}
        more_menu = QMenu(self)
        for key, label, hot in TOOL_KEYS:
            b = QToolButton(self.tool_row)
            b.setText(label)
            b.setCheckable(True)
            b.setAutoRaise(True)
            b.setIconSize(QSize(28, 28))
            if key in MAIN_TOOLS:  # a symbol with its word under it: the row reads at a glance
                b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                b.setText(ROW_LABELS[key])
                b.setFixedSize(76, 58)  # (wide enough for "Highlight" in the row)
            else:
                b.setToolButtonStyle(Qt.ToolButtonIconOnly)
                b.setFixedSize(38, 36)
            b.setAccessibleName(label)
            b.setToolTip(safetext.plain(f"{label} — press {hot}"))
            b.clicked.connect(lambda _=False, k=key: self.choose(k))
            self.group.addButton(b)
            self.tool_buttons[key] = b
            if key in MAIN_TOOLS:
                pass  # (added in MAIN_TOOLS' order, below)
            else:  # (the button stays, hidden, so the tool is chosen the same way; the list below is how a person reaches it)
                b.hide()
                a = more_menu.addAction(f"{label}	{hot}")
                a.setCheckable(True)
                a.triggered.connect(lambda _=False, k=key: self.choose(k))
                self.more_actions[key] = a
            act = QAction(self)
            act.setShortcut(QKeySequence(hot))
            act.triggered.connect(lambda _=False, k=key: self.choose(k))
            self.addAction(act)
        for key in MAIN_TOOLS:
            trl.addWidget(self.tool_buttons[key])
        self.more_button = QToolButton(self.tool_row)
        self.more_button.setText("More")
        self.more_button.setCheckable(True)
        self.more_button.setAutoRaise(True)
        self.more_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.more_button.setIconSize(QSize(26, 26))
        self.more_button.setFixedHeight(36)
        self.more_button.setPopupMode(QToolButton.InstantPopup)
        self.more_button.setMenu(more_menu)
        self.more_button.setToolTip(safetext.plain("More tools: rounded box, spotlight, pixel selections, magic wand, fill, eraser, grab text, change words"))
        trl.addWidget(self.more_button)
        trl.addStretch(1)
        self.top_buttons = {}
        for key, text, slot in (("copy", "Copy", lambda: self.copy()), ("save", "Save as…", lambda: self.save_png())):
            b = QPushButton(text)
            b.setToolTip(safetext.plain({"copy": "Copy the picture to the clipboard", "save": "Save the picture as a file"}[key]))
            b.clicked.connect(lambda _=False, s=slot: s())
            trl.addWidget(b)
            self.top_buttons[key] = b
        self.set_tool_icons()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(8, 8, 8, 8)
        self.prop_col = ll
        self.prop_sections = {}
        self.show_all_props = QCheckBox("Show all properties")
        self.show_all_props.setToolTip(safetext.plain("Every property, whatever the tool: by default only the ones the chosen tool uses are shown"))
        self.show_all_props.toggled.connect(lambda _on: self._show_style())
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(4)
        self.props_title = QLabel(safetext.plain("Tool options"))
        self.props_title.setAlignment(Qt.AlignCenter)
        self.props_title.setStyleSheet("font-weight:700;padding:4px;border-radius:4px;background:rgba(127,127,127,0.18);")
        hl.addWidget(self.props_title, 1)
        self.props_help = QToolButton()
        self.props_help.setText("?")
        self.props_help.setToolTip(safetext.plain("What the chosen tool's properties do"))
        self.props_help.setAutoRaise(True)
        self.props_help.clicked.connect(lambda: self._show_props_help())
        hl.addWidget(self.props_help)
        qs = QLabel(safetext.plain("Styles"))  # the band of the gallery, first
        qs.setAlignment(Qt.AlignCenter)
        qs.setStyleSheet("font-weight:700;padding:4px;border-radius:4px;background:rgba(127,127,127,0.18);")
        ll.addWidget(qs)
        ll = self._section("styles")
        ll.addWidget(QLabel(safetext.plain("Styles")))
        self.style_box = QComboBox()
        self.style_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)  # (the panel keeps its width whatever the names are)
        self.style_box.setMinimumContentsLength(10)
        self.style_box.setToolTip(safetext.plain("Saved looks for this tool. Pick one to use it (it also restyles the chosen marks)."))
        self.style_box.activated.connect(lambda _i: self._style_picked())
        self.style_box.currentIndexChanged.connect(self._list_changed)  # (a choice in the list is the chosen style, as a gallery click is)
        self.style_box.hide()  # (the list the gallery picks from: a click selects its entry and applies it the same way)
        ll.addWidget(self.style_box)
        trow = QWidget()
        tl = QHBoxLayout(trow)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(4)
        tl.addWidget(QLabel(safetext.plain("Theme:")))
        self.theme_box = QComboBox()
        self.theme_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)  # (the box does not grow to its longest name: the panel keeps its width)
        self.theme_box.setMinimumContentsLength(10)
        self.theme_box.setToolTip(safetext.plain("A theme gives this tool its own ready-made looks, in its colors (none: only your own looks)"))
        self.theme_box.activated.connect(lambda _i: self._theme_picked())
        tl.addWidget(self.theme_box, 1)
        manage = QToolButton()  # the themes themselves (their colors and their looks) are behind this, out of the way
        manage.setText("Manage…")
        manage.setToolTip(safetext.plain("Make, change, export or import themes"))
        manage.clicked.connect(lambda: self.themes())
        tl.addWidget(manage)
        ll.addWidget(trow)
        self.style_gallery = stylegallery.StyleGallery()
        self.style_gallery.setToolTip(safetext.plain("Saved looks for this tool: click one to use it (it also restyles the chosen marks)."))
        self.style_gallery.chosen.connect(self._gallery_picked)
        ll.addWidget(self.style_gallery)
        srow = QWidget()
        sl = QHBoxLayout(srow)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(3)
        self.style_buttons = {}
        # the two everyday actions are symbols (save a look as a new style, star the chosen one); moving and deleting are in the
        # right-click menu of a picture, so the row is not five identical text buttons
        for key, icon_key, tip, slot in (("save", "create", "Save the current look as a style", self.save_style),
                                         ("star", "star", "Star the chosen style: a favorite is offered for every tool", self.star_style)):
            b = QToolButton()
            b.setIcon(friendlyicons.icon(icon_key, 18))
            b.setIconSize(QSize(18, 18))
            b.setAutoRaise(True)
            b.setToolTip(safetext.plain(tip))
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _=False, s=slot: s())
            sl.addWidget(b)
            self.style_buttons[key] = b
        sl.addStretch(1)
        ll.addWidget(srow)
        self.fav_box = QComboBox()
        self.fav_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fav_box.setMinimumContentsLength(10)
        self.fav_box.setToolTip(safetext.plain("Favorites: pick one to switch to its tool with that style"))
        self.fav_box.activated.connect(lambda _i: self._favorite_picked())
        ll.addWidget(self.fav_box)
        self.style_gallery.menu_requested.connect(self._style_menu)
        self.prop_col.addWidget(head)  # the tool options band comes after the gallery, above the color
        self.prop_col.addWidget(self.show_all_props)
        ll = self._section("colour")
        ll.addWidget(QLabel(safetext.plain("Color")))
        self.color_tile = QToolButton()  # the color in use, large: its drop-down holds the presets, the eyedropper, the chooser and the hex entry
        self.color_tile.setObjectName("colorTile")  # (the color's style rule is for this one tile only: a menu under it keeps its own look)
        self.color_tile.setFixedSize(52, 46)  # (the size of a color swatch)
        self.color_tile.setToolTip(safetext.plain("The color in use: click for the presets, the eyedropper, any color, or a #RRGGBB value"))
        ll.addWidget(self.color_tile)
        # the color drop-down is a popup (not a menu), so that Tab and the arrow keys reach its swatches: presets, the person's own colors,
        # the eyedropper, a chooser, and a #RRGGBB entry
        self.color_popup = ColorPopup(take=self._color_picked, eyedropper=self._eyedropper, chooser=self.choose_color,
                                        hex_entered=self._hex_entered)
        self.hex_box = self.color_popup.hex_box
        self.palette_buttons = []
        self.color_more = self.color_tile  # (the one control: its drop-down is the color's)
        self.color_tile.clicked.connect(self._open_color_popup)
        self._fill_palette()
        self._show_custom()
        ll = self._section("thickness")
        ll.addWidget(QLabel(safetext.plain("Thickness")))
        self.thick = QSlider(Qt.Horizontal)
        self.thick.setRange(1, 24)
        self.thick.setValue(int(self.canvas.pen_width))
        self.thick.valueChanged.connect(lambda v: self.canvas.set_style("width", float(v)))
        row, self.thick_box = self._slider_with_box(self.thick, 1, 24)
        ll.addWidget(row)
        ll = self._section("opacity")
        ll.addWidget(QLabel(safetext.plain("Opacity")))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.setValue(100)
        self.opacity.valueChanged.connect(lambda v: self.canvas.set_style("opacity", v / 100.0))
        row, self.opacity_box = self._slider_with_box(self.opacity, 10, 100, "%")
        ll.addWidget(row)
        ll = self._section("blur")
        ll.addWidget(QLabel(safetext.plain("Blur strength")))
        self.blur_amount = QSlider(Qt.Horizontal)
        self.blur_amount.setRange(int(MIN_BLUR), 40)
        self.blur_amount.setValue(12)
        self.blur_amount.setToolTip(safetext.plain("Blur only changes how the picture looks: the pixels stay, and a weak blur can be read. Use Redact to hide something."))
        self._blur_row, self.blur_box = self._slider_with_box(self.blur_amount, int(MIN_BLUR), 40)
        ll.addWidget(self._blur_row)
        note = QLabel(safetext.plain("Blur is for looks. To hide something, use Redact."))
        note.setWordWrap(True)
        note.setStyleSheet("font-size:11px;")
        self.blur_amount.valueChanged.connect(lambda v: self.canvas.set_style("amount", float(v)))
        ll.addWidget(self._blur_row)  # (the slider and its number box, together: the slider is not added on its own)
        ll.addWidget(note)
        # the line's three pictures in one row: how it starts, how it is drawn, how it ends (the two ends only for arrows and lines)
        ll = self._section("line")
        ll.addWidget(QLabel(safetext.plain("Line")))
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        self.end_boxes = {}
        self.end_wraps = {}
        start_wrap = QWidget()
        sw = QHBoxLayout(start_wrap)
        sw.setContentsMargins(0, 0, 0, 0)
        self.dash = QComboBox()
        self.dash.setIconSize(QSize(40, 12))
        self.dash.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)  # (the three pictures share one row: none may push the panel wider)
        self.dash.setMinimumContentsLength(1)
        self.dash.setToolTip(safetext.plain("Line: solid, dashed or dotted"))
        for label, key in (("Solid", "solid"), ("Dashed", "dash"), ("Dotted", "dot")):
            self.dash.addItem(QIcon(line_picture(key)), "", key)
            self.dash.setItemData(self.dash.count() - 1, label, Qt.ToolTipRole)
        self.dash.currentIndexChanged.connect(lambda _i: self.canvas.set_style("dash", self.dash.currentData()))
        for which, label in (("start", "How the line starts"), ("end", "How the line ends")):
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 0)
            cb = QComboBox()
            cb.setIconSize(QSize(40, 12))
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(1)
            cb.setToolTip(safetext.plain(label))
            for text, key in END_LABELS:
                cb.addItem(QIcon(end_picture(key)), "", key)
                cb.setItemData(cb.count() - 1, text, Qt.ToolTipRole)
            cb.currentIndexChanged.connect(lambda _i, w=which, c=cb: self.canvas.set_style(w, c.currentData()))
            wl.addWidget(cb)
            self.end_boxes[which] = cb
            self.end_wraps[which] = wrap
        rl.addWidget(self.end_wraps["start"], 1)
        rl.addWidget(self.dash, 1)
        rl.addWidget(self.end_wraps["end"], 1)
        ll.addWidget(row)
        ll = self._section("shapefx")
        ll = self._section("shapefx")
        ll2 = QHBoxLayout()  # the shadow: a 3 x 3 grid, the middle cell is no shadow, the others say where it falls
        self.shadow = stylegallery.ShadowGrid()
        self.shadow.chosen.connect(self._shadow_picked)
        ll.addWidget(QLabel(safetext.plain("Shadow")))
        ll.addWidget(self.shadow)
        self.fill = QCheckBox("Fill shapes")
        self.fill.toggled.connect(lambda on: self.canvas.set_style("fill", bool(on)))
        ll.addWidget(self.fill)
        ll = self._section("pins")
        ll.addWidget(QLabel(safetext.plain("Pins")))
        self.pin_shape = QComboBox()
        for label, key in (("Circle", "circle"), ("Square", "square"), ("Pointed", "pointed")):
            self.pin_shape.addItem(label, key)
        self.pin_shape.currentIndexChanged.connect(lambda _i: self.canvas.set_style("shape", self.pin_shape.currentData()))
        ll.addWidget(self.pin_shape)
        self.pin_label = QComboBox()
        self.pin_label.addItem("Numbers 1, 2, 3", "number")
        self.pin_label.addItem("Letters A, B, C", "letter")
        self.pin_label.currentIndexChanged.connect(lambda _i: self._numbering_changed())
        ll.addWidget(self.pin_label)
        self.pin_start = QSpinBox()
        self.pin_start.setRange(1, 999)
        self.pin_start.setPrefix("start at ")
        self.pin_start.setKeyboardTracking(False)  # typing 120 is one change, not 1, 12, 120
        self.pin_start.valueChanged.connect(lambda _v: self._numbering_changed())
        ll.addWidget(self.pin_start)
        ll = self._section("text")
        ll.addWidget(QLabel(safetext.plain("Text")))
        self.font_box = QFontComboBox()
        self.font_box.setMaximumWidth(140)
        self.font_box.currentFontChanged.connect(lambda f: self.canvas.set_style("font", f.family()))
        ll.addWidget(self.font_box)
        self.text_size = QSpinBox()
        self.text_size.setRange(6, 200)
        self.text_size.setSuffix(" px")
        self.text_size.setValue(22)
        self.text_size.valueChanged.connect(lambda v: self.canvas.set_style("size", float(v)))
        ll.addWidget(self.text_size)
        biu = QWidget()
        bl = QHBoxLayout(biu)
        bl.setContentsMargins(0, 0, 0, 0)
        self.biu = {}
        for key, label in (("bold", "B"), ("italic", "I"), ("underline", "U")):
            b = QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setToolTip(safetext.plain(key.capitalize()))
            f = b.font()
            f.setBold(key == "bold")
            f.setItalic(key == "italic")
            f.setUnderline(key == "underline")
            b.setFont(f)
            b.toggled.connect(lambda on, k=key: self.canvas.set_style(k, bool(on)))
            bl.addWidget(b)
            self.biu[key] = b
        self.biu["bold"].setChecked(True)
        ll.addWidget(biu)
        self.align = QComboBox()
        for label, key in (("Left", "left"), ("Center", "center"), ("Right", "right")):
            self.align.addItem(label, key)
        self.align.currentIndexChanged.connect(lambda _i: self.canvas.set_style("align", self.align.currentData()))
        ll.addWidget(self.align)
        self.text_bg = QCheckBox("Box behind text")
        self.text_bg.setChecked(True)
        self.text_bg.toggled.connect(lambda on: self.canvas.set_style("bg", bool(on)))
        ll.addWidget(self.text_bg)
        self.text_outline = QCheckBox("Outline")
        self.text_outline.toggled.connect(lambda on: self._outline_changed())
        ll.addWidget(self.text_outline)
        self.outline_w = QSpinBox()
        self.outline_w.setRange(1, 12)
        self.outline_w.setValue(2)
        self.outline_w.setSuffix(" px")
        self.outline_w.valueChanged.connect(lambda v: self._outline_changed())
        ll.addWidget(self.outline_w)
        ll = self._section("redact")
        ll.addWidget(QLabel(safetext.plain("Redact style")))
        # (a redaction is always the solid black box: a pixelate can be read back, so it is not offered here)
        ll = self._section("pixels")
        ll.addWidget(QLabel(safetext.plain("Pixel tools")))
        self.tolerance = QSpinBox()
        self.tolerance.setRange(0, 100)
        self.tolerance.setValue(10)
        self.tolerance.setSuffix(" % alike")
        self.tolerance.setToolTip(safetext.plain("How different a pixel may be from the one clicked and still be taken by the magic wand or the fill"))
        self.tolerance.valueChanged.connect(lambda v: setattr(self.canvas, "wand_tolerance", round(v * 2.55)))
        ll.addWidget(self.tolerance)
        self.eraser = QSpinBox()
        self.eraser.setRange(1, 400)
        self.eraser.setValue(16)
        self.eraser.setSuffix(" px eraser")
        self.eraser.valueChanged.connect(lambda v: setattr(self.canvas, "eraser_size", v))
        ll.addWidget(self.eraser)
        self.lens = QDoubleSpinBox()
        self.lens.setRange(1.2, 8.0)
        self.lens.setSingleStep(0.5)
        self.lens.setValue(2.5)
        self.lens.setPrefix("Lens ×")
        self.lens.setToolTip(safetext.plain("How much a magnifying lens enlarges what is under it (changes the chosen lens too)"))
        self.lens.valueChanged.connect(lambda v: self.canvas.set_lens_zoom(v))
        ll.addWidget(self.lens)
        self.behind = QComboBox()
        self.behind.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)  # (the panel keeps its width: a long choice is shortened, not the panel widened)
        self.behind.setMinimumContentsLength(8)
        self.behind.addItem("Moved pixels leave: clear", "")
        self.behind.addItem("Moved pixels leave: the color", "colour")
        self.behind.addItem("Moved pixels leave: filled from around (move and fill)", AROUND)
        self.behind.currentIndexChanged.connect(lambda _i: setattr(self.canvas, "pixel_behind", self.behind.currentData()))
        ll.addWidget(self.behind)
        ll = self._section("preview")
        self.preview = QCheckBox("Preview export")
        self.preview.toggled.connect(self.set_preview)
        ll.addWidget(self.preview)
        self.prop_col.addStretch(1)
        left_scroll = QScrollArea()  # the tools and styles are more than a short window shows
        left_scroll.setWidget(left)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        # right: title, notes, ways out
        right = QWidget()
        rl2 = QVBoxLayout(right)
        rl2.setContentsMargins(8, 8, 8, 8)
        rl2.addWidget(QLabel(safetext.plain("Title")))
        self.title = QLineEdit(doc.title)
        self.title.setPlaceholderText("Optional: names this step in a guide")
        self.title.textEdited.connect(self._title_edited)
        rl2.addWidget(self.title)
        rl2.addWidget(QLabel(safetext.plain("Tags (separated by commas)")))
        self.tag_box = QLineEdit(", ".join(doc.tags))
        self.tag_box.setPlaceholderText("Optional: to find it again in the library")
        self.tag_box.editingFinished.connect(self._tags_edited)
        rl2.addWidget(self.tag_box)
        notes_label = QLabel(safetext.plain("Notes (each matches the pin with the same number or letter)"))
        notes_label.setWordWrap(True)  # (it is longer than the panel in a wider type: it takes a second line, it is not cut)
        rl2.addWidget(notes_label)
        self.notes_area = QScrollArea()
        self.notes_area.setWidgetResizable(True)
        self.notes_host = QWidget()
        self.notes_lay = QVBoxLayout(self.notes_host)
        self.notes_lay.setContentsMargins(0, 0, 0, 0)
        self.notes_lay.addStretch(1)
        self.notes_area.setWidget(self.notes_host)
        rl2.addWidget(self.notes_area, 1)
        self.margin_box = QCheckBox("Put the notes in a margin beside the picture")
        self.margin_box.setChecked(bool(self.settings.get("margin_on_export", True)))
        self.margin_box.toggled.connect(lambda _on: self.set_preview(self.preview.isChecked()))
        rl2.addWidget(self.margin_box)
        for text, slot, name in (("Copy picture", self.copy, "primary"), ("Save as…", self.save_png, ""),
                                 ("Export Markdown…", self.export_md, ""), ("Add to guide", self.to_guide, "")):
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.clicked.connect(slot)
            rl2.addWidget(b)
        self.drag_handle = DragHandle(self._temp_file, failed=lambda m: self.status.showMessage(m, 8000), made=self._said_on_drag)
        rl2.addWidget(self.drag_handle)

        self.side = QTabWidget()  # the panel on the right: the chosen tool's properties, and the capture's title, tags, notes and ways out
        self.side.setFixedWidth(320)
        self.side.addTab(left_scroll, "Properties")
        self.side.addTab(right, "Info")
        self.info_tab = right
        self.effects_panel = effectspanel.EffectsPanel()  # the picture's effects, grouped, each with its setting
        self.effects_panel.applied.connect(self._effect_applied)
        self.side.addTab(self.effects_panel, "Effects")
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.tool_row)
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        outer.addLayout(h, 1)
        middle = QWidget()
        ml = QVBoxLayout(middle)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        ml.addWidget(self.canvas, 1)
        self.strip = strip.StripBar()
        self.footer = QWidget()
        self.footer.setObjectName("editorFooter")
        fl = QHBoxLayout(self.footer)
        fl.setContentsMargins(0, 0, 6, 0)
        fl.setSpacing(6)
        left = QWidget()  # Recent (the strip) and Tags
        ll2 = QHBoxLayout(left)
        ll2.setContentsMargins(4, 0, 4, 0)
        ll2.setSpacing(2)
        self.recent_toggle = QToolButton()
        self.recent_toggle.setText("Recent")  # (the footer's words are flat, as the tool row's: see _style_footer)
        self.recent_toggle.setCheckable(True)
        self.recent_toggle.setChecked(True)
        self.recent_toggle.setToolTip(safetext.plain("Show or hide the strip of recent and open captures"))
        self.recent_toggle.toggled.connect(lambda on: self.strip.set_hidden_by_person(not on))
        self.strip.has_more.connect(self._recent_has_something)
        ll2.addWidget(self.recent_toggle)
        tag_btn = QToolButton()
        tag_btn.setText("Tags")
        tag_btn.setToolTip(safetext.plain("Tags of this capture: opens the Info tab of the panel, where they are typed"))
        tag_btn.clicked.connect(lambda: self.open_tags())  # (it opens the tag box itself)
        ll2.addWidget(tag_btn)
        fl.addWidget(left)
        fl.addWidget(self.strip, 1)
        view = QWidget()
        vl = QVBoxLayout(view)
        vl.setContentsMargins(0, 2, 0, 2)
        vl.setSpacing(4)
        self.size_label = QLabel()
        self.size_label.setObjectName("imageSize")
        self.size_label.setToolTip(safetext.plain("The size of the picture, in pixels"))
        self.size_label.setAlignment(Qt.AlignCenter)
        zr = QHBoxLayout()
        zr.setSpacing(2)
        self.zoom_menu_button = QToolButton()  # the zoom as a menu (the buttons below stay too)
        self.zoom_menu_button.setPopupMode(QToolButton.InstantPopup)
        self.zoom_menu_button.setToolTip(safetext.plain("Zoom: the picture size on the screen"))
        zmenu = QMenu(self.zoom_menu_button)
        for text, slot in (("Zoom in", lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25)), ("Zoom out", lambda: self.canvas.set_zoom(self.canvas.zoom / 1.25)),
                           ("Fit to window", lambda: self.canvas.fit()), ("Actual size (100%)", lambda: self.canvas.set_zoom(1.0))):
            zmenu.addAction(text, slot)
        self.zoom_menu_button.setMenu(zmenu)
        self.zoom_buttons = {}
        for key, text, tip, slot in (("out", "−", "Zoom out", lambda: self.canvas.set_zoom(self.canvas.zoom / 1.25)),
                                     ("in", "+", "Zoom in", lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25)),
                                     ("fit", "Fit", "Fit the picture to the window", lambda: self.canvas.fit()),
                                     ("actual", "100%", "Actual size", lambda: self.canvas.set_zoom(1.0))):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(safetext.plain(tip))
            b.clicked.connect(lambda _=False, s=slot: s())
            self.zoom_buttons[key] = b
        zr.addWidget(self.zoom_menu_button)
        zr.addWidget(self.size_label)  # (the picture's size beside the zoom, on one line)
        for w in (self.zoom_menu_button, self.zoom_buttons["out"], self.zoom_buttons["in"], self.zoom_buttons["fit"], self.zoom_buttons["actual"]):  # (the menu button shows the percentage: one figure, not two)
            zr.addWidget(w)
        vl.addLayout(zr)
        fl.addWidget(view)
        right = QWidget()  # Properties: the panel on the right, shown or hidden here
        rl2 = QHBoxLayout(right)
        rl2.setContentsMargins(0, 0, 0, 0)
        rl2.setSpacing(2)
        self.props_toggle = QToolButton()
        self.props_toggle.setText("Properties")
        self.props_toggle.setCheckable(True)
        self.props_toggle.setChecked(True)
        self.props_toggle.setToolTip(safetext.plain("Show or hide the properties panel on the right"))
        self.props_toggle.toggled.connect(lambda on: self.side.setVisible(on))
        rl2.addWidget(self.props_toggle)
        self.effects_toggle = QToolButton()  # Effects: opens the Effects tab of the panel on the right
        self.effects_toggle.setText("Effects")
        self.effects_toggle.setToolTip(safetext.plain("Effects for the picture: border, edges, shadow, filters and color"))
        self.effects_toggle.clicked.connect(lambda: self._show_effects_tab())
        rl2.addWidget(self.effects_toggle)
        fl.addWidget(right)
        ml.addWidget(self.footer)
        self.canvas.zoom_changed.connect(lambda _z: self._show_view())
        h.addWidget(middle, 1)
        h.addWidget(self.side)
        self.setCentralWidget(central)
        import skin

        self._refresh_line_pictures(skin.theme(self.settings.get("theme", 1))["text"])
        self._style_footer()
        self.status = self.statusBar()
        self.join_badge = QPushButton("Join not fully checked")  # a scrolling capture whose join was cut short or did not line up: always there, with the note a click away
        self.join_badge.setFlat(True)
        self.join_badge.setCursor(Qt.PointingHandCursor)
        self.join_badge.setObjectName("joinwarn")  # (its color and weight come from the look)
        self.join_badge.clicked.connect(lambda: safetext.plain_message(self, QMessageBox.Information, "Snapjot", self.canvas.doc.join_warning))
        self.status.addPermanentWidget(self.join_badge)
        self._show_join_badge()

        self._actions()
        self.canvas.changed.connect(self._changed)
        self.canvas.pin_added.connect(self._focus_note)
        self.canvas.selection_changed.connect(self._highlight_row)
        self.canvas.selection_changed.connect(self._show_style)
        self.canvas.color_picked.connect(self.use_custom_color)
        self.canvas.message.connect(lambda m: self.status.showMessage(m, 6000))
        self.canvas.grab_text.connect(self.read_text)
        self.canvas.edit_words_at.connect(self.change_words)
        self.last_text = ""  # the words last read (dropped when a redaction is made: they may be the words that were hidden)
        self._text_level = 0
        self._reading = False  # a text reading is under way (only one at a time)
        self._text_area = None
        self.last_matches = []  # where details were found (their words are not kept)
        self.autosave = QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.setInterval(1500)
        self.autosave.timeout.connect(self.save_library)
        self.choose("select")
        self._show_view()
        self._rebuild_notes()

    # ---- menus and actions ----
    def _actions(self):
        m = self.menuBar().addMenu("&Edit")
        self.act_undo = self._act(m, "Undo", QKeySequence.Undo, self.undo)
        self.act_redo = self._act(m, "Redo", QKeySequence.Redo, self.redo)
        self._act(m, "Delete selected", QKeySequence.Delete, self.canvas.delete_selected)
        m.addSeparator()
        self._act(m, "Select all", QKeySequence.SelectAll, self.canvas.select_all)
        self._act(m, "Duplicate", QKeySequence("Ctrl+D"), self._duplicate)
        self._act(m, "Round or square: the chosen lens or spotlight", QKeySequence(), self.canvas.toggle_lens_shape)
        self._act(m, "Copy the chosen pixels", QKeySequence(), self._copy_pixels)
        self._act(m, "Cut the chosen pixels", QKeySequence(), self._cut_pixels)
        self._act(m, "Fill the chosen pixels with the color", QKeySequence(), self._fill_pixels)
        self._act(m, "Take out the chosen pixels, filled from what is round them", QKeySequence(), self._fill_around)
        self._act(m, "Invert the chosen pixels", QKeySequence(), self.canvas.invert_selection)
        self._act(m, "Let go of the chosen pixels", QKeySequence(), lambda: self.canvas.set_selection(None))
        self._act(m, "Add a tail to the chosen text or callout", QKeySequence(), self.canvas.add_tail)
        self._act(m, "Take the last tail off the chosen callout", QKeySequence(), self.canvas.remove_tail)
        self._act(m, "Copy marks", QKeySequence("Ctrl+Shift+C"), self._copy_marks)
        self._act(m, "Cut marks", QKeySequence.Cut, self._cut_marks)
        self._act(m, "Paste marks", QKeySequence.Paste, self._paste_marks)
        m.addSeparator()
        for text, key, how in (("Bring forward", "Ctrl+]", "forward"), ("Send backward", "Ctrl+[", "backward"),
                               ("Bring to front", "Ctrl+Shift+]", "front"), ("Send to back", "Ctrl+Shift+[", "back")):
            self._act(m, text, QKeySequence(key), lambda how=how: self.canvas.arrange(how))
        f = self.menuBar().addMenu("&File")
        self._act(f, "Copy (the picture, or the chosen marks)", QKeySequence.Copy, self._copy_either)
        self._act(f, "Save as… (PNG, JPEG, BMP, TIFF, WebP, PDF)", QKeySequence.Save, self.save_png)
        self._act(f, "Export Markdown…", QKeySequence("Ctrl+M"), self.export_md)
        self._act(f, "Save a project file… (the picture and its marks, to edit later)", QKeySequence(), self.save_project)
        f.addSeparator()
        self._act(f, "Print…", QKeySequence.Print, self.print_picture)
        self._office_actions = []  # (switched off while a picture is being handed to one of them)
        for kind, label in (("word", "Word"), ("powerpoint", "PowerPoint"), ("excel", "Excel")):
            self._office_actions.append(self._act(f, f"Put the picture in the open {label} document", QKeySequence(), lambda _=False, k=kind: self.send_to_office(k)))
        self._act(f, "Open the picture in another program", QKeySequence("Ctrl+Shift+O"), lambda: self.open_with(False))
        self._act(f, "Open with…", QKeySequence(), lambda: self.open_with(True))
        im = self.menuBar().addMenu("&Image")
        self._act(im, "Resize picture…", QKeySequence("Ctrl+R"), self.resize_picture)
        self._act(im, "Canvas size…", QKeySequence("Ctrl+Shift+R"), self.canvas_size)
        self._act(im, "Cut out a strip…", QKeySequence(), self.cut_out)
        self._act(im, "Simplify…", QKeySequence(), self.simplify)
        self._act(im, "Remove the background…", QKeySequence(), self.remove_background)
        im.addSeparator()
        for text, how in (("Rotate right", "r90"), ("Rotate left", "r270"), ("Rotate 180°", "r180"), ("Flip horizontally", "fh"), ("Flip vertically", "fv")):
            self._act(im, text, QKeySequence(), lambda how=how: self.turn(how))
        self._act(im, "Trim the border", QKeySequence(), self.trim)
        self._act(im, "Copy the text in the picture…", QKeySequence("Ctrl+Shift+T"), lambda: self.read_text(None))
        self._act(im, "Find private details to hide…", QKeySequence("Ctrl+Shift+F"), self.find_details)
        ef = im.addMenu("Effects")
        for text, name, ask in (("Grayscale", "grayscale", None), ("Sepia", "sepia", None), ("Invert colors", "invert", None),
                                ("Brightness…", "brightness", ("Brightness", "-100 darker … 100 lighter", 0, -100, 100, "amount")),
                                ("Contrast…", "contrast", ("Contrast", "-100 flatter … 100 stronger", 0, -100, 100, "amount")),
                                ("Saturation…", "saturation", ("Saturation", "-100 gray … 100 vivid", 0, -100, 100, "amount")),
                                ("Soften…", "soften", ("Soften", "How much (2 to 40)", 4, 2, 40, "amount")),
                                ("Sharpen…", "sharpen", ("Sharpen", "How much (1 to 100)", 50, 1, 100, "amount")),
                                ("Border…", "border", ("Border", "Width in pixels", 6, 1, 400, "width")),
                                ("Shadow…", "shadow", ("Shadow", "How big, in pixels", 16, 2, 100, "size")),
                                ("Round corners…", "round_corners", ("Round corners", "Radius in pixels", 24, 1, 2000, "radius")),
                                ("Fade the edges…", "fade_edges", ("Fade edges", "How far in, in pixels", 24, 1, 2000, "size")),
                                ("Torn edge…", "torn_edge", ("Torn edge", "Depth in pixels", 14, 2, 400, "size")),
                                ("Saw edge…", "saw_edge", ("Saw edge", "Depth in pixels", 12, 2, 400, "size")),
                                ("Wave edge…", "wave_edge", ("Wave edge", "Depth in pixels", 10, 2, 400, "size"))):
            self._act(ef, text, QKeySequence(), lambda name=name, ask=ask: self.effect(name, ask))
        self._act(ef, "Perspective...", QKeySequence(), self.tilt)
        self._act(ef, "Page curl...", QKeySequence(), lambda: self.effect("page_curl", ("Page curl", "How big the turned corner is, in pixels", 60, 8, 600, "size")))
        self._act(ef, "Watermark...", QKeySequence(), self.put_watermark)
        self._act(ef, "Add capture information...", QKeySequence(), self.put_caption)
        self._act(ef, "Replace a color...", QKeySequence(), self.swap_color)
        mb = self.menuBar()  # (the order of the bar: File, Edit, Image, View, )
        mb.removeAction(f.menuAction())
        mb.insertMenu(m.menuAction(), f)
        v = self.menuBar().addMenu("&View")
        self._act(v, "Fit to window", QKeySequence("Ctrl+0"), self.canvas.fit)
        self._act(v, "Actual size", QKeySequence("Ctrl+1"), lambda: self.canvas.set_zoom(1.0))
        self._act(v, "Zoom in", QKeySequence("Ctrl+="), lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25))
        self._act(v, "Zoom out", QKeySequence("Ctrl+-"), lambda: self.canvas.set_zoom(self.canvas.zoom / 1.25))
        self._sync_undo()

    def _act(self, menu, text, seq, slot):
        a = QAction(text, self)
        a.setShortcut(seq)
        a.triggered.connect(lambda _=False: slot())
        menu.addAction(a)
        self.addAction(a)
        return a

    def _sync_undo(self):
        self.act_undo.setEnabled(self.canvas.doc.can_undo())
        self.act_redo.setEnabled(self.canvas.doc.can_redo())

    # ---- state ----
    def _slider_with_box(self, slider: QSlider, lo: int, hi: int, suffix: str = "") -> tuple:
        """A slider with a number box beside it, the two kept the same: typing a number moves the slider, and the slider shows its number."""
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        box = QSpinBox()
        box.setRange(lo, hi)
        box.setKeyboardTracking(False)  # (a number typed in is applied when it is finished: "12" is 12, not 1 and then 12)
        box.setSuffix(suffix)
        box.setFixedWidth(64)
        box.setValue(slider.value())
        box.valueChanged.connect(slider.setValue)
        slider.valueChanged.connect(box.setValue)
        slider.number_box = box  # (so that a value shown without signals, as the panel shows a mark's, can update the box too)
        h.addWidget(slider, 1)
        h.addWidget(box)
        return row, box

    def _section(self, name: str) -> QVBoxLayout:
        """A group of controls of the Properties tab that can be shown or hidden as a whole (the layout to add them to)."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.prop_col.addWidget(w)
        self.prop_sections[name] = w
        return lay

    def _show_props_for(self, kind: str):
        """Only the sections the chosen tool (or the chosen mark's kind) uses; all of them when the tool has no list, or "Show all properties" is on."""
        want = TOOL_PROPS.get(kind)
        every = self.show_all_props.isChecked() or want is None
        for name, w in self.prop_sections.items():
            w.setVisible(every or name == "preview" or name in want)
        for wrap in self.end_wraps.values():  # (the two ends of a line are in the line's row: shown with the tools that have ends)
            wrap.setVisible(every or "ends" in want)

    def set_tool_icons(self, color: str = ""):
        """The tool buttons' pictures, in the text color of the look in use (made again when the look changes)."""
        import skin

        for key, b in self.tool_buttons.items():
            b.setIcon(friendlyicons.icon(key, 28))
        self.more_button.setIcon(friendlyicons.icon("more", 26))
        ink = color or skin.theme(self.settings.get("theme", 1))["text"]
        flat = ("QToolButton{border:none;background:transparent;border-radius:8px;padding:2px 6px;color:" + ink + ";}"
                "QToolButton:hover{background:rgba(127,127,127,0.14);}"
                "QToolButton:checked{background:rgba(127,127,127,0.26);}")
        self.footer_flat = flat
        self.tool_row.setStyleSheet("QToolButton{border:none;background:transparent;border-radius:8px;padding:2px;color:" + ink + ";}"
                                    "QToolButton:hover{background:rgba(127,127,127,0.14);}"
                                    "QToolButton:checked{background:rgba(127,127,127,0.26);}")  # (flat; the words take the look's text color)
        if hasattr(self, "dash"):  # (made in the properties, after the row: the first look is set once they exist)
            self._refresh_line_pictures(color or skin.theme(self.settings.get("theme", 1))["text"])

    def _refresh_line_pictures(self, ink: str):
        """The pictures of the line styles and ends are drawn in the look's text color, as the words are."""
        for i, key in enumerate(("solid", "dash", "dot")):
            self.dash.setItemIcon(i, QIcon(line_picture(key, ink)))
        for cb in self.end_boxes.values():
            for i, (_text, key) in enumerate(END_LABELS):
                cb.setItemIcon(i, QIcon(end_picture(key, ink)))

    def choose(self, tool: str):
        self.canvas.set_tool(tool)
        self.tool_buttons[tool].setChecked(True)
        for key, a in self.more_actions.items():
            a.setChecked(key == tool)
        self.more_button.setChecked(tool in self.more_actions)
        self.more_button.setText(dict((k, label) for k, label, _h in TOOL_KEYS)[tool] if tool in self.more_actions else "More")
        self._show_style()
        self.canvas.setFocus()

    # ---- styles, favorites and themes ----
    def _fill_palette(self):
        """The ready-made colors: the active theme's, or the standard ones (they are the presets of the color drop-down)."""
        self.styles = store.load_styles()
        self.color_popup.set_presets(list(styles.active_colors(self.styles) or DEFAULT_COLORS))
        self.palette_buttons = self.color_popup.presets.buttons
    def gallery_tool(self) -> str:
        """The tool whose styles the gallery shows: the chosen mark's, or else the tool in hand ("" when it has no styles)."""
        sel = self.canvas.item(self.canvas.selected) if len(self.canvas.selected_ids()) == 1 else None
        t = sel.kind if sel is not None else self.canvas.tool
        t = "text" if t == "callout" else t  # a callout is a text mark with a tail, and has the text styles
        return t if t in styles.STYLE_TOOLS else ""

    def _refresh_styles(self):
        self.styles = store.load_styles()
        self._fill_themes()
        tool = self.gallery_tool()
        listed = styles.styles_for(self.styles, tool) if tool else []  # (the list and the gallery share these entries)
        starred = [styles.is_favorite(self.styles, s) for s in listed]
        if getattr(self, "_current_id", None) not in {s["id"] for s in listed}:
            self._current_id = None  # (the choice belonged to another tool, or the style is gone)
        self.style_box.blockSignals(True)
        self.style_box.clear()
        row = 0
        if tool:
            self.style_box.addItem("Styles for this tool…", None)
            for n, (s, star) in enumerate(zip(listed, starred)):
                self.style_box.addItem(("★ " if star else "") + s["name"], s)
                if s["id"] == getattr(self, "_current_id", None):
                    row = n + 1
        else:
            self.style_box.addItem("(this tool has no styles)", None)
        self.style_box.setCurrentIndex(row)
        self.style_box.blockSignals(False)
        in_use = next((n for n, s in enumerate(listed) if s["id"] == getattr(self, "_current_id", None)), None)
        self.style_gallery.set_styles(listed, tool, starred, current=in_use, ratio=self.devicePixelRatioF())
        self.fav_box.blockSignals(True)
        self.fav_box.clear()
        self.fav_box.addItem("Favorites…", None)
        for f in self.styles["favorites"]:
            self.fav_box.addItem(f"{f['name']}  ({f['tool']})", f)
        self.fav_box.blockSignals(False)
        for b in self.style_buttons.values():
            b.setEnabled(bool(tool))

    def _fill_themes(self):
        """The Theme box lists "No theme" and the saved themes, and shows the one in use."""
        self.theme_box.blockSignals(True)
        self.theme_box.clear()
        self.theme_box.addItem("No theme", "")
        for t in self.styles["themes"]:
            self.theme_box.addItem(t["name"], t["name"])
        self.theme_box.setCurrentIndex(max(0, self.theme_box.findData(self.styles.get("active", ""))))
        self.theme_box.blockSignals(False)

    def _theme_picked(self):
        """A theme was chosen: it is the one in use from now on (the gallery shows its looks after the person's own)."""
        name = self.theme_box.currentData() or ""
        if name == self.styles.get("active", ""):
            return
        before = self.styles.get("active", "")
        self.styles["active"] = name
        try:
            store.save_styles(self.styles)
        except OSError:
            self.styles["active"] = before  # (the choice is not kept, so it is not shown as kept)
            self._fill_themes()
            self.status.showMessage("The theme could not be saved, so it stays as it was.", 8000)
            return
        self._refresh_styles()

    def _shadow_picked(self, dx: int, dy: int):
        """A cell of the shadow grid: the middle is no shadow; another cell is a shadow that falls that way. One click is one undo step."""
        if (dx, dy) == (0, 0):
            self.canvas.apply_props({"shadow": False})
        else:
            self.canvas.apply_props({"shadow": True, "shadow_dir": f"{dx},{dy}"})

    def _choose_style(self, sid: str):
        """The one style that is chosen, whether it was picked in the gallery or in the list: the list and the gallery show it, and the
        star, the arrows and Delete act on it (by its id, read again from the library each time)."""
        self._current_id = sid
        self.style_box.blockSignals(True)
        self.style_box.setCurrentIndex(next((n for n in range(self.style_box.count())
                                             if (self.style_box.itemData(n) or {}).get("id") == sid), 0))
        self.style_box.blockSignals(False)
        for b, s in zip(self.style_gallery.buttons, self.style_gallery.styles):
            b.setChecked(s["id"] == sid)

    def _list_changed(self, index: int):
        d = self.style_box.itemData(index)
        if d:
            self._choose_style(d["id"])

    def _style_menu(self, style, pos):
        """The right-click menu of a picture: the chosen style is starred, moved, or deleted (the person's own ones)."""
        self._choose_style(style["id"])
        self._build_style_menu().exec(pos)

    def _build_style_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Star it", self.star_style)
        menu.addAction("Move up", lambda: self.move_style(-1))
        menu.addAction("Move down", lambda: self.move_style(1))
        menu.addSeparator()
        menu.addAction("Delete", self.delete_style)
        return menu

    def _gallery_picked(self, style):
        """A picture in the gallery was clicked: that style is the chosen one, and it is applied."""
        self._choose_style(style["id"])
        self._style_picked()

    def _style_picked(self):
        s = self.style_box.currentData()
        if s:
            self._current_id = s["id"]
            self.canvas.apply_props(s["props"])
            self._show_style()

    def _favorite_picked(self):
        s = self.fav_box.currentData()
        if s:
            self.choose(s["tool"])
            self._current_id = s.get("id")
            self.canvas.apply_props(s["props"])
            self._show_style()

    def ask_name(self, title: str, default: str = "") -> Optional[str]:
        name, ok = QInputDialog.getText(self, title, "Name:", text=default)
        return " ".join(name.split())[:styles.MAX_NAME] if ok and name.strip() else None

    def save_style(self):
        tool = self.gallery_tool()
        if not tool:
            return
        name = self.ask_name("Save style")
        if name is None:
            return
        sel = self.canvas.item(self.canvas.selected) if len(self.canvas.selected_ids()) == 1 else None
        props = self._props_of(sel) if sel is not None else self.canvas.current_props(tool)
        lib = store.load_styles()
        if not styles.add_style(lib, {"name": name, "tool": tool, "props": props}):
            self.status.showMessage(f"A tool can have at most {styles.MAX_PER_TOOL} saved styles: delete one first.", 6000)
            return
        store.save_styles(lib)
        self._refresh_styles()
        self.style_box.setCurrentIndex(max(0, self.style_box.findText(name)))
        self.status.showMessage(f"Saved the style “{name}”.", 4000)

    def _props_of(self, it) -> dict:
        """The properties of a mark, as a style holds them."""
        out = {}
        for k in styles.TOOL_KEYS.get(it.kind, ()):
            v = getattr(it, k, None)
            if k == "fill":
                v = bool(it.fill)
            elif k == "outline" and v:
                v = "auto"
            out[k] = v
        return out

    def _chosen_style_now(self):
        """The chosen style as the library holds it now (None when nothing is chosen, or it is not in the library any more)."""
        sid = getattr(self, "_current_id", None)
        if not sid:
            return None, None
        lib = store.load_styles()
        return lib, styles.find_style(lib, self.gallery_tool(), sid)

    def star_style(self):
        lib, s = self._chosen_style_now()
        if s is None:
            self.status.showMessage("Pick a style first, then star it.", 5000)
            return
        now = styles.toggle_favorite(lib, s)
        store.save_styles(lib)
        self._refresh_styles()
        self.status.showMessage("Added to the favorites." if now else "Taken off the favorites.", 4000)

    def move_style(self, delta: int):
        lib, s = self._chosen_style_now()
        if s is None:
            self.status.showMessage("Pick a style first, then move it.", 5000)
            return
        if styles.move_style_by_id(lib, self.gallery_tool(), s["id"], delta):
            store.save_styles(lib)
            self._refresh_styles()
        else:
            self.status.showMessage("That style is not in your own list (it belongs to a theme, or it cannot move that way): not moved.", 6000)

    def delete_style(self):
        lib, s = self._chosen_style_now()
        if s is None:
            self.status.showMessage("Pick a style first, then delete it.", 5000)
            return
        if styles.remove_style_by_id(lib, self.gallery_tool(), s["id"]):
            store.save_styles(lib)
            self._current_id = None
            self._refresh_styles()
            self.status.showMessage("Deleted.", 4000)
        else:
            self.status.showMessage("That style is not in your own list (it belongs to a theme, or it is gone): nothing was deleted.", 6000)

    def themes(self):
        styledialogs.ThemeDialog(self).exec()
        self._fill_palette()
        self._refresh_styles()

    def _eyedropper(self):
        self.canvas.start_eyedropper()
        self.canvas.setFocus()  # so that Esc reaches the picture and cancels it

    def set_color(self, c: str):
        """The color for new marks and for every chosen mark (a filled shape stays filled, in the new color)."""
        self.canvas.set_style("color", c)
        self._show_color_tile()

    def _numbering_changed(self):
        if self.canvas.doc.set_numbering(self.pin_label.currentData(), self.pin_start.value()):
            self._changed()  # the notes and the picture are redrawn with the new names

    def _outline_changed(self):
        on = self.text_outline.isChecked()
        self.canvas.set_style("outline_w", float(self.outline_w.value()) if on else 0.0)
        self.canvas.set_style("outline", "auto" if on else "")

    # ---- the picture as a whole: size, turns, effects ----
    def _picture_changed(self, ok: bool, what: str):
        if not ok:
            self.status.showMessage(what + ": nothing to change.", 5000)
            return
        self.canvas.picture_changed()
        self._show_title()
        self.status.showMessage(what + " (Undo brings the picture back).", 6000)

    def resize_picture(self):
        doc = self.canvas.doc
        dlg = imagedialogs.ResizeDialog(doc.base.width(), doc.base.height(), self)
        if dlg.exec() == QDialog.Accepted:
            w, h = dlg.pixel_size()
            self._picture_changed(doc.resize(w, h), f"Resized to {w} x {h}")

    def cut_out(self):
        doc = self.canvas.doc
        dlg = imagedialogs.CutOutDialog(doc.base.width(), doc.base.height(), self)
        if dlg.exec() == QDialog.Accepted:
            vertical, a, b, seam = dlg.values()
            gone = doc.cut_strip(vertical, a, b, seam)
            self._picture_changed(gone >= 0, "Cut out a strip" + (f" ({gone} mark(s) inside it went too)" if gone > 0 else ""))

    def canvas_size(self):
        dlg = imagedialogs.CanvasDialog(self)
        if dlg.exec() == QDialog.Accepted:
            l, t, r, b, color = dlg.values()
            self._picture_changed(self.canvas.doc.expand(l, t, r, b, color), "Canvas size changed")

    @staticmethod
    def _ask(dlg, *, wants_values: bool = True):
        """Shows `dlg` and returns what it was answered with (its values() when accepted, else None). The dialog is taken apart and deleted at once: one that
        holds the picture, or the words read from it, is not left behind as a hidden child of this window for as long as the window lives."""
        try:
            accepted = dlg.exec() == QDialog.Accepted
            return (dlg.values() if wants_values else True) if accepted else None
        finally:
            dlg.hide()
            dlg.setParent(None)
            dlg.deleteLater()

    def simplify(self):
        import effects

        base = self.canvas.doc.base
        if base.width() * base.height() > effects.MAX_SIMPLIFY_PIXELS:
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "This picture is too big to simplify (over 25 million pixels). Crop it first.")
            return
        v = self._ask(imagedialogs.SimplifyDialog(base, self))
        del base  # (the dialog is gone: this window does not hold on to the picture either)
        if v is not None:
            self._effect_done(self.canvas.doc.effect("simplify", **v), "Simplified")

    def _effect_done(self, ok: bool, what: str):
        """After a slow change: the usual message when it worked; when it did not (canceled, too big, the picture changed meanwhile) the reason."""
        if ok:
            self._picture_changed(True, what)
        else:
            self.status.showMessage(self.canvas.doc.fill_note or (what + ": nothing to change."), 8000)

    def remove_background(self):
        import pixels

        doc = self.canvas.doc
        if doc.base.width() * doc.base.height() > pixels.MAX_WAND_PIXELS:
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "This picture is too big for the background to be taken out (over 40 million pixels). Crop it first.")
            return
        v = self._ask(imagedialogs.BackgroundDialog(doc.base, self))
        if v is not None:
            self._effect_done(doc.effect("remove_background", **v), "Background removed")

    def turn(self, how: str):
        doc = self.canvas.doc
        ok = {"r90": lambda: doc.rotate(90), "r180": lambda: doc.rotate(180), "r270": lambda: doc.rotate(270),
              "fh": lambda: doc.flip(True), "fv": lambda: doc.flip(False)}[how]()
        self._picture_changed(ok, "Turned")

    def find_details(self):
        """Looks for emails, phone, card and ID numbers, IP and web addresses in the picture (Windows' offline text recognition) and lists
        them: nothing is hidden until the person ticks and confirms, and then it is the normal Redact."""
        import ocr

        if not ocr.available():
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "This computer has no text recognition language installed. Add one in Windows Settings, "
                                    "Time and language, Language and region.")
            return
        self._read_text_of_picture(None, self._details_read, "Looking for private details…")

    def _read_text_of_picture(self, area, handler, message: str):
        """Starts a text reading of the picture as it is now. The result is used only if the picture is still the one that was read (a crop,
        a turn, an undo ... in the meantime would put its boxes in the wrong places), and only while this window is still there. One
        reading at a time."""
        import ocr
        import shiboken6

        if self._reading:
            self.status.showMessage("Still reading the picture: wait for that to finish.", 4000)
            return
        self._reading = True
        doc = self.canvas.doc
        stamp = (doc.base.cacheKey(), doc.base.width(), doc.base.height())
        self.status.showMessage(message)

        def back(result, err):
            if not shiboken6.isValid(self):  # the window was closed meanwhile
                return
            self._reading = False
            if self.canvas.doc is not doc or (doc.base.cacheKey(), doc.base.width(), doc.base.height()) != stamp:
                self.status.showMessage("The picture changed while it was being read, so the result was thrown away. Read it again.", 8000)
                return
            handler(result, err)

        ocr.run_async(doc.base, area, back)

    def _details_read(self, result, err):
        import autoredact

        if err:
            self.status.showMessage(err, 8000)
            safetext.plain_message(self, QMessageBox.Warning, "Snapjot", err)
            return
        import dataclasses

        matches = autoredact.find(result.words)
        self.last_matches = [dataclasses.replace(m, text="") for m in matches]  # the boxes and kinds only: never the private words
        if not matches:
            self.status.showMessage("No emails, numbers or addresses were found.", 6000)
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "No emails, phone, card or ID numbers, or IP or web addresses were found.\n\n" + autoredact.LIMITS)
            return
        self.status.showMessage(f"Found {len(matches)} possible details.", 4000)
        self.canvas.cancel()  # a drag in progress is dropped first: while the dialog is up, no stale drag can redact or keep redo steps
        dlg = imagedialogs.FindDetailsDialog(matches, self.canvas.set_suggestions, self)
        accepted = dlg.exec() == QDialog.Accepted
        rects = dlg.checked_rects() if accepted else []
        self.canvas.set_suggestions([])
        if rects:
            self.canvas.redact_areas(rects)

    def change_words(self, pt):
        """The Change words tool was clicked: the words in the picture are read (Windows' offline text recognition), the line under the click is offered
        for editing, and what is typed replaces it in the picture."""
        import ocr

        if not ocr.available():
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "This computer has no text recognition language installed. Add one in Windows Settings, "
                                    "Time and language, Language and region.")
            return
        self._words_at = QPoint(pt)
        self._read_text_of_picture(None, self._words_read, "Looking for the words you clicked…")

    def _words_read(self, result, err):
        import textedit

        if err:
            self.status.showMessage(err, 8000)
            safetext.plain_message(self, QMessageBox.Warning, "Snapjot", err)
            return
        line = textedit.line_at(result, self._words_at)
        if line is None:
            self.status.showMessage("No words were found there. Click right on the words you want to change.", 6000)
            return
        doc = self.canvas.doc
        if doc.touches_redaction(line.rect):
            self.status.showMessage("A redaction is in that line, and a redaction is left exactly as it was made, so the words there are not changed.", 8000)
            return
        v = self._ask(imagedialogs.ChangeWordsDialog(doc.base, line.rect, line.text, self))
        if v is not None:
            how = doc.replace_words(line.rect, v["text"], size=v["size"], bold=v["bold"])
            if how:
                self._picture_changed(True, "Words changed. " + how)
                self.tool_buttons["select"].click()
            else:  # (it did not work: say why, not that the words changed)
                self.status.showMessage("The words were not changed. " + (doc.fill_note or "Nothing was done."), 8000)

    def read_text(self, area):
        """Reads the words in the picture (or in `area` of it) with Windows' own offline text recognition and offers them to copy."""
        import ocr

        if not ocr.available():
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "This computer has no text recognition language installed. Add one in Windows Settings, "
                                    "Time and language, Language and region.")
            return
        mine = QRect(area) if area is not None else None  # (this reading's own area: a second reading does not change it)
        self._read_text_of_picture(area, lambda result, err: self._text_read(result, err, mine), "Reading the text…")

    def _text_read(self, result, err, area=None):
        if err:
            self.status.showMessage(err, 8000)
            safetext.plain_message(self, QMessageBox.Warning, "Snapjot", err)
            return
        text = result.text.strip()
        if not text:
            self.status.showMessage("No text was found in that picture.", 6000)
            return
        self.status.showMessage(f"Found {len(result.words)} words.", 4000)
        self.last_text, self._text_level = text, self.canvas.doc.level
        self._ask(imagedialogs.TextDialog(text, self, self.canvas.doc, area), wants_values=False)

    def trim(self):
        self._picture_changed(self.canvas.doc.trim(), "Trimmed")

    def ask_number(self, title: str, label: str, value: int, low: int, high: int) -> Optional[int]:
        v, ok = QInputDialog.getInt(self, title, label, value, low, high)
        return v if ok else None

    def ask_text(self, title: str, label: str, value: str = "", multiline: bool = False) -> Optional[str]:
        if multiline:
            v, ok = QInputDialog.getMultiLineText(self, title, label, value)
        else:
            v, ok = QInputDialog.getText(self, title, label, QLineEdit.Normal, value)
        return v if ok else None

    def ask_choice(self, title: str, label: str, items, current: int = 0) -> Optional[str]:
        v, ok = QInputDialog.getItem(self, title, label, list(items), current, False)
        return v if ok else None

    def tilt(self):
        sides = {"The top edge farther away": "top", "The bottom edge farther away": "bottom", "The left edge farther away": "left",
                 "The right edge farther away": "right"}
        side = self.ask_choice("Perspective", "Tip the picture so", sides)
        amount = self.ask_number("Perspective", "How much (5 to 45)", 25, 5, 45) if side else None
        if amount is not None:
            self._picture_changed(self.canvas.doc.effect("perspective", amount=amount, side=sides[side]), "Perspective")

    def put_watermark(self):
        text = self.ask_text("Watermark", "The words to lay over the picture", "DRAFT")
        if not text or not text.strip():
            return
        places = {"Tiled across the picture": "tiled", "In the middle": "centre", "In the bottom right corner": "corner"}
        place = self.ask_choice("Watermark", "Where", places)
        strength = self.ask_number("Watermark", "How strong (5 to 90 percent)", 25, 5, 90) if place else None
        if strength is not None:
            self._picture_changed(self.canvas.doc.effect("watermark", text=text, place=places[place], opacity=strength),
                                  "Watermark (it is part of the picture now: Undo takes it off)")

    def _show_join_badge(self):
        note = self.canvas.doc.join_warning
        self.join_badge.setVisible(bool(note))
        self.join_badge.setToolTip(safetext.plain(plain(note)))
        self.join_badge.setAccessibleDescription(note)

    def info_lines(self) -> list:
        """What is known about this capture, as lines for the caption (the person can change them first)."""
        import time as _time

        doc = self.canvas.doc
        out = [doc.title] if doc.title else []
        if doc.source_app:
            out.append(f"From {doc.source_app}")
        when = _when(doc.created)
        if when is not None:
            out.append(_time.strftime("Captured %d %B %Y, %H:%M", when))
        out.append(f"{doc.base.width()} x {doc.base.height()} pixels")
        return out

    def put_caption(self):
        text = self.ask_text("Capture information", "These lines go in a strip under the picture (one per line, up to six)",
                             "\n".join(self.info_lines()), True)
        if text is None:
            return
        lines = [l for l in text.splitlines() if l.strip()][:6]
        self._picture_changed(self.canvas.doc.effect("caption", lines=lines), "Information strip added")

    def swap_color(self):
        old = QColorDialog.getColor(QColor("#ff0000"), self, "The color to replace")
        if not old.isValid():
            return
        new = QColorDialog.getColor(QColor(self.canvas.color), self, "Replace it with")
        if not new.isValid():
            return
        alike = self.ask_number("Replace color", "How alike (0 exact ... 100 very loose, percent)", 10, 0, 100)
        if alike is not None:
            self._picture_changed(self.canvas.doc.effect("replace_colour", old=old.name(), new=new.name(), tolerance=round(alike * 2.55)),
                                  "Color replaced")

    def _show_effects_tab(self):
        self.props_toggle.setChecked(True)
        self.side.setVisible(True)
        self.side.setCurrentWidget(self.effects_panel)

    def _effect_applied(self, name: str, param: str, value: int):
        """Apply on the Effects tab: the same effect as the Image menu makes, with the setting the panel shows (none for those without one).
        Perspective and Watermark have their own settings: their rows open those."""
        if name == "perspective":
            return self.tilt()
        if name == "watermark":
            return self.put_watermark()
        params = {param: value} if param else {}
        self._picture_changed(self.canvas.doc.effect(name, **params), name.replace("_", " ").capitalize())

    def effect(self, name: str, ask=None):
        params = {}
        if ask:
            v = self.ask_number(*ask[:5])
            if v is None:
                return
            params = {ask[5]: v}
        self._picture_changed(self.canvas.doc.effect(name, **params), name.replace("_", " ").capitalize())

    # ---- print, open elsewhere, drag out ----
    def print_picture(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        warn = self._before_export()
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintDialog(printer, self)
        if dlg.exec() == QPrintDialog.Accepted:
            margin, dark = self._opts()
            try:
                export.print_image(self.canvas.doc, printer, margin, dark)
                self.status.showMessage("Sent to the printer." + warn, 6000)
            except OSError as e:
                safetext.plain_message(self, QMessageBox.Warning, "Snapjot", str(e))

    def _temp_file(self) -> str:
        """The finished picture as a file in a folder of its own (removed when this window closes)."""
        warn = self._before_export()  # a note still being typed is in it; the library copy is redacted before the picture leaves
        if self._temp_dir is None:
            self._temp_dir = tempfile.mkdtemp(prefix=TEMP_PREFIX)
        margin, dark = self._opts()
        self._temp_n += 1
        name = export.safe_name(self.canvas.doc.title, "capture") + ("" if self._temp_n == 1 else f"-{self._temp_n}") + ".png"
        path = export.save_image(self.canvas.doc, os.path.join(self._temp_dir, name), margin, dark)
        self._temp_level = self.canvas.doc.level
        self._temp_warn = warn
        return path

    def _said_on_drag(self):
        """The picture that is dragged out is the one with the unverified join: the note is said again while it is carried."""
        if self._temp_warn:
            self.status.showMessage("Dragging the picture out." + self._temp_warn, 10000)

    def open_with(self, choose: bool):
        try:
            path = self._temp_file()
            self.opener(path, choose)
            self.status.showMessage("Opened the picture in another program: changes made there are not brought back, and the file is "
                                    "deleted when this window closes." + self._temp_warn, 10000)
        except OSError as e:
            safetext.plain_message(self, QMessageBox.Warning, "Snapjot", str(e))

    def send_to_office(self, kind: str):
        """The finished picture (gated like any export) embedded in the Word, PowerPoint or Excel document that is open now. While the program is being waited
        for (up to 30 seconds, the window repainting) the three menu items are off and a second send is refused; if the window is closed meanwhile nothing is
        touched afterwards."""
        import shiboken6

        if self._sending:
            self.status.showMessage("Still waiting for the program to take the first picture.", 5000)
            return
        self._sending = True
        told = self.on_office_result  # (taken now: the window may be destroyed by the time the program answers)
        for a in self._office_actions:
            a.setEnabled(False)
        shown, failed = "", False
        try:
            path = self._temp_file()
            shown = self.office_sender(kind, path) + self._temp_warn
        except (OSError, officecom.OfficeError) as e:
            shown, failed = str(e), True
        finally:
            if shiboken6.isValid(self):
                self._sending = False
                if not self._closed:
                    for a in self._office_actions:
                        a.setEnabled(True)
        if self._closed or not shiboken6.isValid(self):  # (the window was closed while the program was being waited for: the answer goes to the tray instead)
            if told is not None:
                told(shown, failed)
            return
        if failed:
            safetext.plain_message(self, QMessageBox.Warning, "Snapjot", shown)
        else:
            self.status.showMessage(shown, 10000)

    @staticmethod
    def office_sender(kind: str, path: str) -> str:
        if store.in_test_mode():  # tests, probes and self tests never speak to a real Office (they stub this)
            raise OSError("Speaking to other programs is refused in test mode.")
        return officecom.send_in_background(kind, path)

    @staticmethod
    def opener(path: str, choose: bool):
        if store.in_test_mode():  # tests, probes and self tests never launch another program (they stub this)
            raise OSError("Launching other programs is refused in test mode.")
        os.startfile(path, "openas") if choose else os.startfile(path)

    def _copy_either(self):
        """Ctrl+C: the marks the person chose (a click, Shift-click, a band or Select all), otherwise the picture. A mark that was
        only just drawn is selected but not chosen, so Ctrl+C right after drawing copies the finished picture, as it always did."""
        if self.canvas.chosen and self.canvas.selected_ids():
            self._copy_marks()
        elif self.canvas.selection is not None:  # pixels were chosen (a box, the wand ...) and no mark: those pixels
            self._copy_pixels()
        else:
            self.copy()

    def _copy_pixels(self):
        part = self.canvas.selected_pixels()
        if part.isNull():
            self.status.showMessage("Choose some pixels first (the pixel tools on the left).", 5000)
            return False
        warn = self._before_export()
        export.copy_selection(self.canvas.doc, part)
        blurred = [i for i in self.canvas.doc.items if i.kind == "blur" and i.rect().intersects(pixels.bounds(self.canvas.selection))]
        note = " A blur mark lies over part of it: the pixels copied are the sharp ones under the blur (use Redact to remove them)." if blurred else ""
        self.status.showMessage(f"Copied the chosen pixels ({part.width()} x {part.height()})." + note + warn, 9000 if note or warn else 6000)
        return True

    def _cut_pixels(self):
        if self._copy_pixels():
            self.canvas.delete_pixels()

    def _fill_pixels(self):
        if not self.canvas.fill_selection():
            self.status.showMessage("Choose some pixels first.", 5000)

    def _fill_around(self):
        if self.canvas.selection is None:
            self.status.showMessage("Choose some pixels first (the selection tools or the magic wand).", 5000)
            return
        self.canvas.fill_around()

    def _copy_marks(self):
        n = self.canvas.copy_objects()
        self.status.showMessage(f"Copied {n} mark{'s' if n != 1 else ''} (not the picture). Paste puts them on this or another capture." if n
                                else "Choose a mark first.", 6000)

    def _cut_marks(self):
        n = self.canvas.cut_objects()
        self.status.showMessage(f"Cut {n} mark(s)." if n else "Choose a mark first.", 5000)

    def _paste_marks(self):
        n = self.canvas.paste_objects()
        self.status.showMessage(f"Pasted {n} mark(s)." if n else "No marks have been copied.", 5000)

    def _duplicate(self):
        n = self.canvas.duplicate()
        self.status.showMessage(f"Duplicated {n} mark(s)." if n else "Choose a mark first.", 5000)

    def _show_custom(self):
        """The colors the person kept: in the color drop-down, under a heading that shows only when there are some."""
        self.color_popup.set_mine(list(self.settings.get("custom_colors", []))[:store.MAX_CUSTOM_COLORS])

    def _open_color_popup(self):
        self.color_popup.show_below(self.color_tile.mapToGlobal(QPoint(0, self.color_tile.height())))
    def _color_picked(self, color: str):
        """A swatch in the color drop-down was clicked: the color is taken and the drop-down closes (a click inside a menu's widget does not close it)."""
        self.set_color(color)

    def use_custom_color(self, color: str):
        """Takes a color for drawing and keeps it among the person's own colors (the last 8 are remembered)."""
        c = QColor(color)
        if not c.isValid():
            return
        name = c.name()
        mine = [x for x in self.settings.get("custom_colors", []) if x != name]
        if name not in DEFAULT_COLORS:
            mine.append(name)
        self.settings["custom_colors"] = mine[-store.MAX_CUSTOM_COLORS:]
        try:
            store.save_settings(self.settings)
        except OSError:
            pass
        self._show_custom()
        self.color_popup.hex_box.setText(name)
        self.set_color(name)

    def _hex_entered(self):
        text = self.color_popup.hex_box.text().strip()
        if re.fullmatch(r"#?[0-9a-fA-F]{6}", text):
            self.use_custom_color(text if text.startswith("#") else "#" + text)
            self.color_popup.hide()  # (a hex entered in the drop-down closes it, as a swatch does)
        else:
            msg = "A color is six digits or letters 0-9, A-F, like #2F9BFF."
            self.status.showMessage(msg, 5000)
            self.color_popup.hex_note.setText(safetext.plain(msg))  # (the popup is open: the status bar is out of sight)
            self.color_popup.hex_note.show()
    def _style_footer(self):
        """The footer's words are flat like the tool row's: no loud fill, the look's color, a pale tab when on."""
        flat = getattr(self, "footer_flat", "")
        for b in (self.recent_toggle, self.props_toggle, self.effects_toggle):
            b.setStyleSheet(flat)

    def _recent_has_something(self, ok: bool):
        """The Recent button is only for a strip with something in it: with one capture open it is off, and says why."""
        self.recent_toggle.setEnabled(ok)
        self.recent_toggle.setToolTip(safetext.plain("Show or hide the strip of recent and open captures" if ok else "Nothing else to show here yet: open or take another capture"))

    def _show_props_help(self):
        """The "?" of the properties: one sentence on what the chosen tool's properties do, in the status bar."""
        tool = self.canvas.tool
        text = PROPS_HELP.get(tool, "Choose a tool to see what its properties do.")
        self.status.showMessage(text, 9000)

    def _show_color_tile(self):
        c = QColor(self.canvas.color)
        ink = _contrast(c).name()  # (the same rule as the pins: the letters show on the color, yellow and cyan included)
        self.color_tile.setStyleSheet(f"QToolButton#colorTile{{background:{c.name()};border:2px solid rgba(127,127,127,0.6);border-radius:8px;color:{ink};}}"
                                       "QToolButton#colorTile::menu-indicator{image:none;width:0px;}")  # (the selector keeps the color to this tile: the drop-down under it is not painted in it)
        self.color_tile.setText("")
        self.color_tile.setIcon(_chevron_icon(ink))  # (the drop-down mark: a chevron drawn here, in the swatch's contrast color)
        self.color_tile.setIconSize(QSize(12, 8))
        self.color_tile.setToolTip(safetext.plain(f"The color in use, {c.name().upper()}: click for the presets, the eyedropper, any color, or a #RRGGBB value"))

    def choose_color(self):
        c = QColorDialog.getColor(QColor(self.canvas.color), self, "Choose a color")
        if c.isValid():
            self.use_custom_color(c.name())

    def _show_style(self, item_id: str = ""):
        """The style controls show the selected mark's style (or what new marks will get)."""
        self._refresh_styles()
        self._show_color_tile()
        self.thick.blockSignals(True)
        self.thick.setValue(int(self.canvas.pen_width))
        self.thick.blockSignals(False)
        it = self.canvas.item(item_id or self.canvas.selected)
        s = self.canvas.style
        text_widgets = (self.font_box, self.text_size, self.align, self.text_bg, self.text_outline, self.outline_w, *self.biu.values())
        pin_widgets = (self.pin_shape, self.pin_label, self.pin_start)
        for w in (self.opacity, self.blur_amount, self.dash, self.shadow, self.fill, *self.end_boxes.values(), *text_widgets, *pin_widgets):
            w.blockSignals(True)
        try:
            self.pin_shape.setCurrentIndex(max(0, self.pin_shape.findData(it.shape if it is not None and it.kind == "pin" else s["shape"])))
            self.pin_label.setCurrentIndex(max(0, self.pin_label.findData(self.canvas.doc.pin_label)))
            self.pin_start.setValue(self.canvas.doc.pin_start)
            t = it if it is not None and it.kind == "text" else None
            ts = self.canvas.text_style
            src = (lambda k: getattr(t, k)) if t else (lambda k: ts[k])
            if src("font"):
                self.font_box.setCurrentFont(QFont(src("font")))
            self.text_size.setValue(round(src("size")))
            for k, b in self.biu.items():
                b.setChecked(bool(src(k)))
            self.align.setCurrentIndex(max(0, self.align.findData(src("align"))))
            self.text_bg.setChecked(bool(src("bg")))
            self.text_outline.setChecked(bool(src("outline")))
            if src("outline_w"):
                self.outline_w.setValue(round(src("outline_w")))
            self.opacity.setValue(round((it.opacity if it else s["opacity"]) * 100))
            self.blur_amount.setValue(round(it.amount if it is not None and it.kind == "blur" else s["amount"]))
            self.dash.setCurrentIndex(max(0, self.dash.findData(it.dash if it else s["dash"])))
            self.shadow.set_value(it.shadow if it else s["shadow"], it.shadow_dir if it else s.get("shadow_dir", "1,1"))
            self.fill.setChecked(bool(it.fill) if it else s["fill"])
            kind = it.kind if it is not None and it.kind in ("arrow", "line") else (self.canvas.tool if self.canvas.tool in ("arrow", "line") else "arrow")
            ends = (it.start, it.end) if it is not None and it.kind in ("arrow", "line") else self.canvas.ends[kind]
            for which, v in zip(("start", "end"), ends):
                self.end_boxes[which].setCurrentIndex(max(0, self.end_boxes[which].findData(v)))
        finally:
            for w in (self.opacity, self.blur_amount, self.dash, self.shadow, self.fill, *self.end_boxes.values(), *text_widgets, *pin_widgets):
                w.blockSignals(False)
        kind = ("callout" if it.kind == "text" and it.points else it.kind) if it is not None else self.canvas.tool  # (a callout is a text mark with a tail)
        self._show_props_for("" if kind == "select" else kind)
        for slider in (self.thick, self.opacity, self.blur_amount):  # (their number boxes follow the value shown: their signals were blocked above)
            self._sync_box(slider)

    def _sync_box(self, slider: QSlider):
        box = getattr(slider, "number_box", None)
        if box is not None and box.value() != slider.value():
            box.blockSignals(True)
            box.setValue(slider.value())
            box.blockSignals(False)

    def set_preview(self, on: bool):
        self.canvas.preview_export = on
        self.canvas.preview_margin = self.margin_box.isChecked()
        self.canvas.dark_margin = bool(self.settings.get("dark_margin"))
        self.canvas.update()

    def to_guide(self):
        self.canvas.finish_text()  # a note still being typed is part of what goes into the guide
        self.add_to_guide.emit(self.canvas.doc)

    def undo(self):
        if self.canvas.cancel():  # Ctrl+Z during a drag only puts the dragged mark back: it is not a second undo
            return
        self.canvas.doc.undo()
        self._after_history()

    def redo(self):
        self.canvas.doc.redo()
        self._after_history()

    def _after_history(self):
        self.canvas.set_selection(None)  # (the chosen pixels belonged to the picture as it was before this step)
        self.canvas._select("")
        self._typing = None
        self._show_title()
        self.canvas.update()
        self._changed()
        self._show_style()  # (numbering is part of what undo brings back)

    def show_tags(self):
        """Refreshes the tag box from the capture (the Library's bulk Tags calls it for every open window: it does not open the panel)."""
        text = ", ".join(self.canvas.doc.tags)
        if self.tag_box.text() != text and not self.tag_box.hasFocus():
            self.tag_box.setText(text)

    def open_tags(self):
        """The footer's Tags: the panel is shown on its Info tab, where the tags are typed, and the tag box is ready for typing."""
        self.show_tags()
        self.props_toggle.setChecked(True)
        self.side.setVisible(True)
        self.side.setCurrentWidget(self.info_tab)
        self.tag_box.setFocus()

    def _tags_edited(self):
        from document import clean_tags

        tags = clean_tags(self.tag_box.text())
        if tags != self.canvas.doc.tags:
            self.canvas.doc.tags = tags
            self._mark_dirty()
        self.tag_box.setText(", ".join(tags))

    def _show_title(self):
        if self.title.text() != self.canvas.doc.title:
            self.title.blockSignals(True)
            self.title.setText(self.canvas.doc.title)
            self.title.blockSignals(False)

    def _title_edited(self, text: str):
        if self._typing != "<title>":  # one undo step for a run of typing in the title
            self.canvas.doc.checkpoint()
            self._typing = "<title>"
        self.canvas.doc.title = text[:MAX_TITLE]
        self._mark_dirty()

    def _show_view(self):
        """The picture's size in pixels and how large it is shown (along the bottom, beside the strip of captures)."""
        base = self.canvas.doc.base
        self.size_label.setText(safetext.plain(f"{base.width()} × {base.height()} px"))
        self.zoom_menu_button.setText(f"{round(self.canvas.zoom * 100)}%")  # (the menu's own arrow is drawn by the style: no glyph the font may lack)

    def _changed(self):
        self._show_view()
        self._show_title()  # (a change may have rewritten the title: the box must not keep the old words, or type them back)
        self._typing = None  # whatever changed, typing that follows is a new undo step
        self._rebuild_notes()
        self._sync_undo()
        self._mark_dirty()
        self.canvas.update()
        doc = self.canvas.doc
        if True:  # (what is on the clipboard is checked against the redactions; it changes only if one was made from its capture)
            try:
                said = export.refresh_clipboard(doc, *self._opts())
                if said:
                    self.status.showMessage(said, 8000)
            except Exception as e:
                self.status.showMessage(f"The clipboard could not be updated: {e}", 8000)
        if doc.level > self._text_level:
            self.last_text = ""
        if doc.level > self._office_level:  # a redaction was made in this window: the pictures handed to other programs (from any window) are removed
            self._office_level = doc.level
            officecom.wipe_private_copies()
        if self._temp_dir and doc.level > self._temp_level:  # a redaction was made: the files handed out show the picture from before it
            self._clean_temp(redacted=True)
        if store.lacks_redaction(doc):  # a redaction is kept at once, so the original is not left in the library a moment longer
            self.autosave.stop()
            if not self.save_library():
                self.autosave.start()  # and tried again
                safetext.plain_message(self, QMessageBox.Warning, "Snapjot", f"The change to the picture of \u201c{plain(self._name_for_boxes())}\u201d could not be kept in the library, so the library still "
                                    "holds the picture as it was before it (a redaction is not yet in it):\n\n" + self.save_error)

    def _mark_dirty(self):
        self._dirty = True
        self.autosave.start()

    def save_library(self) -> bool:
        """Keeps the capture in the library (pictures with redactions in them are saved as redacted). False when it could not."""
        if self._discarded:
            self.save_error = "The capture was deleted from the library."
            return False
        doc = self.canvas.doc
        try:
            store.save(doc)  # the one way into the library: it seals redactions (undo stops at them) before it writes
        except Exception as e:  # not only the disk: any fault is a failed save, said and tried again
            self.status.showMessage(f"Could not keep this in the library: {e}", 8000)
            self.save_error = str(e)
            self._set_unkept(self.save_error)
            self._sync_undo()
            if not self._closing:
                self.autosave.start()
            return False
        self._dirty = False
        self._set_unkept("")
        self._sync_undo()
        if doc.level and not self._closing:
            self._tell_redactions_are_final()
        if self.on_saved:
            self.on_saved(doc)
        return True

    def _set_unkept(self, why: str):
        """Remembers whether the last save worked; tells the caller only when that changes (the autosave tries again every 1.5 s)."""
        was = bool(self.unkept)
        self.unkept = why
        if was != bool(why) and not self._closed:
            self.keep_changed.emit(self)

    def _name_for_boxes(self) -> str:
        """The capture's name in a question about it and in its tile's tooltip (see capture_name)."""
        doc = self.canvas.doc
        return capture_name(doc.title, doc.source_app, doc.created)

    def _short_name(self) -> str:
        """The name for a tile's label (see capture_short)."""
        doc = self.canvas.doc
        return capture_short(doc.title, doc.source_app, doc.created)

    def _tell_redactions_are_final(self):
        """Said once, in plain words, the first time a redaction is kept (not a box that waits: nothing blocks)."""
        if self.settings.get("redaction_note_seen"):
            return
        self.settings["redaction_note_seen"] = True
        try:
            store.save_settings(self.settings)
        except OSError:
            pass
        box = QMessageBox(QMessageBox.Information, "Snapjot", "Redactions are permanent once saved.\n\nSnapjot saves a redaction at once, "
                          "so it cannot be undone after that: the covered pixels are gone from the picture for good.", QMessageBox.Ok, self)
        box.setAttribute(Qt.WA_DeleteOnClose, True)
        box.setWindowModality(Qt.NonModal)
        box.show()  # an ordinary window: it holds nothing up and does not block a capture

    def discard(self):
        """Closes this window without keeping anything (the capture was deleted from the library)."""
        self._discarded = True
        self.autosave.stop()
        self.close()

    # ---- notes ----
    def _rebuild_notes(self):
        pins = self.canvas.doc.pins()
        keep = {p.id for p in pins}
        focused = next((pid for pid, r in self._rows.items() if r.text.hasFocus()), None)
        for pid in [k for k in self._rows if k not in keep]:
            r = self._rows.pop(pid)
            self.notes_lay.removeWidget(r)
            r.deleteLater()
        for n, pin in enumerate(pins, 1):
            r = self._rows.get(pin.id)
            if r is None:
                r = NoteRow(pin.id, self.canvas.doc.pin_text(n), pin.text, pin.color)
                r.edited.connect(self._note_edited)
                r.chosen.connect(lambda pid: self.canvas._select(pid, chosen=True))
                self._rows[pin.id] = r
            r.badge.setText(safetext.plain(self.canvas.doc.pin_text(n)))
            r.set_color(pin.color)
            r.set_text(pin.text)  # after an undo or redo the boxes show the notes as they now are
            self.notes_lay.removeWidget(r)
            self.notes_lay.insertWidget(n - 1, r)
        if focused in self._rows:
            self._rows[focused].text.setFocus()

    def _note_edited(self, pin_id: str, text: str):
        it = self.canvas.item(pin_id)
        if it and it.text != text:
            if self._typing != pin_id:
                self.canvas.doc.checkpoint()
                self._typing = pin_id
            it.text = text[:MAX_TEXT]
            self._mark_dirty()
            self.canvas.update()

    def _focus_note(self, pin_id: str):
        self._typing = None
        def show_it():
            row = self._rows.get(pin_id)
            if row:
                row.text.setFocus()
                self.notes_host.adjustSize()  # the new row has its place only once the layout has run
                self.notes_lay.activate()
                self.notes_area.ensureWidgetVisible(row)  # the note being typed in is in view

        QTimer.singleShot(0, show_it)

    def _highlight_row(self, item_id: str):
        self._typing = None
        for pid, r in self._rows.items():
            r.setStyleSheet("NoteRow{background:#24405e;border-radius:6px;}" if pid == item_id else "")

    # ---- ways out ----
    def _opts(self):
        return self.margin_box.isChecked(), bool(self.settings.get("dark_margin"))

    def _before_export(self) -> str:
        """Anything written out holds the redacted picture, so the capture is kept first (which makes a redaction final). Returns
        "" when that worked and the capture has no join note, otherwise the sentences (each with its stop, a space before each) to add to what the person is told."""
        self.canvas.finish_text()
        said = ""
        if (self._dirty or store.lacks_redaction(self.canvas.doc)) and not self.save_library():
            err = str(self.save_error).rstrip()
            said = f" It could not be kept in the library: {err}" + ("" if err.endswith((".", "!", "?")) else ".")
        if self.canvas.doc.join_warning:  # the note of a scrolling capture is said again when the picture leaves (copy, save, print, drag): that is the moment it matters
            said += " The join was not fully checked: click the orange badge for details."
        return said

    def copy(self):
        warn = self._before_export()
        margin, dark = self._opts()
        img = export.to_clipboard(self.canvas.doc, margin, dark)
        self.status.showMessage(f"Copied picture ({img.width()} × {img.height()})." + warn, 8000 if warn else 5000)

    def default_folder(self) -> str:
        return store.default_folder(self.settings)

    def save_png(self):
        warn = self._before_export()
        name = export.safe_name(self.canvas.doc.title, "capture")
        last = self.settings.get("last_save_format", ".png")
        if last not in export.FORMAT_ENDINGS:
            last = ".png"
        path, chosen = QFileDialog.getSaveFileName(self, "Save picture", os.path.join(self.default_folder(), name + last), export.SAVE_FILTER)
        if path:
            if os.path.splitext(path)[1].lower() not in export.IMAGE_FORMATS:  # no ending, or a dot that is not one ("report 3.5")
                path += export.ending_for_filter(chosen, last)  # the type picked in the dialog, else the last one used
            margin, dark = self._opts()
            try:
                export.save_image(self.canvas.doc, path, margin, dark)
                ending = os.path.splitext(path)[1].lower().replace(".jpeg", ".jpg").replace(".tiff", ".tif")
                if ending in export.FORMAT_ENDINGS and self.settings.get("last_save_format") != ending:
                    self.settings["last_save_format"] = ending  # offered first next time
                    try:
                        store.save_settings(self.settings)
                    except OSError:
                        pass
                self.status.showMessage("Saved " + path + warn, 8000 if warn else 6000)
            except OSError as e:
                safetext.plain_message(self, QMessageBox.Warning, "Snapjot", str(e))

    def save_project(self):
        warn = self._before_export()
        name = export.safe_name(self.canvas.doc.title, "capture")
        path, _ = QFileDialog.getSaveFileName(self, "Save a project file", os.path.join(self.default_folder(), name + archive.PROJECT_EXT),
                                              "Snapjot project (*" + archive.PROJECT_EXT + ")")
        if path:
            if not archive.is_project_file(path):  # (a name typed with the old ending, .sidenote, is kept: it opens as a project all the same)
                path += archive.PROJECT_EXT
            try:
                archive.save_project(self.canvas.doc, path)
                self.status.showMessage("Saved the project " + path + ". It holds the whole picture with its notes, tags, the program name and "
                                        "any blur marks (a blur does not hide anything: redact, then save)." + warn, 12000)
            except OSError as e:
                safetext.plain_message(self, QMessageBox.Warning, "Snapjot", str(e))

    def export_md(self):
        warn = self._before_export()
        folder = QFileDialog.getExistingDirectory(self, "Export Markdown to this folder", self.default_folder())
        if folder:
            try:
                r = export.export_markdown(self.canvas.doc, folder)
                self.status.showMessage("Wrote " + r["markdown"] + warn, 8000 if warn else 6000)
            except OSError as e:
                safetext.plain_message(self, QMessageBox.Warning, "Snapjot", str(e))

    def ask_unsaved(self, error: str) -> str:
        """The capture could not be kept as the person left it: "retry", "stay" or "leave" (asked, so tests can answer)."""
        shell = self.window()
        in_shell = shell is not self and hasattr(shell, "show_editor")
        before = shell.current_editor() if in_shell else None
        if in_shell:
            shell.show_editor(self, save_current=False)  # the question sits over the capture it is about
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Snapjot")
        box.setText(plain(f"Your changes to \u201c{self._name_for_boxes()}\u201d could not be kept in the library:\n\n" + error))
        retry = box.addButton("Try again", QMessageBox.AcceptRole)
        stay = box.addButton("Keep editing", QMessageBox.RejectRole)
        leave = box.addButton("Close without keeping", QMessageBox.DestructiveRole)
        box.exec()
        clicked = box.clickedButton()
        choice = "retry" if clicked is retry else "leave" if clicked is leave else "stay"
        # the page the person was on: shown again once this capture has closed (not before: a refused close or "Keep editing" leaves it in view)
        self._back_to = before if in_shell and choice != "stay" else None
        return choice

    def event(self, e):
        if e.type() == QEvent.ActivationChange and self.isActiveWindow():
            import heavywork

            heavywork.set_window(self)  # the window in use is the one a slow change's Cancel window belongs to
        return super().event(e)

    def closeEvent(self, e):
        if self._closing:  # a second close (or quit) while the question is open: that question is the answer
            e.ignore()
            return
        self._closing = True
        self.canvas.finish_text()
        if (self._dirty or store.lacks_redaction(self.canvas.doc)) and not self._discarded:
            ok = self.save_library()
            while not ok:
                choice = self.ask_unsaved(self.save_error)
                if choice == "retry":
                    ok = self.save_library()
                elif choice == "stay":
                    self._closing = False
                    self._back_to = None
                    self.autosave.start()
                    e.ignore()  # the window stays, with everything in it
                    return
                else:
                    if not self._remove_unsafe_copy():
                        self._closing = False
                        self._back_to = None
                        e.ignore()  # the original is still in the library: Snapjot does not close as if it were safe
                        return
                    break
        self.autosave.stop()
        self.canvas.doc.forget_history()  # the picture as it was before a redaction must not outlive the window
        self._clean_temp()
        self._closed = True
        import heavywork

        heavywork.clear_window(self)
        self.closed.emit(self)
        back, self._back_to = self._back_to, None
        shell = self.window()
        if back is not None and back is not self and not back._closed and back in getattr(shell, "_editors", []) and hasattr(shell, "show_editor"):
            shell.show_editor(back, save_current=False)  # the person goes back to the page they were on, now that this capture is closed
        super().closeEvent(e)

    def _clean_temp(self, redacted: bool = False):
        """Removes the files made for other programs. One a program still holds open cannot go; after a redaction such a file is
        overwritten with the redacted picture (the program that has it sees that), and when even that is refused the person is told
        which file still shows the picture from before. Otherwise it is left for the sweep at the next start (sweep_temp)."""
        if redacted:
            officecom.wipe_private_copies()  # (a picture a program is still being handed is from before the redaction)
        if self._stuck_temp:
            shutil.rmtree(self._stuck_temp, ignore_errors=True)
            self._stuck_temp = self._stuck_temp if os.path.isdir(self._stuck_temp) else None
        if self._temp_dir:
            folder = self._temp_dir
            shutil.rmtree(folder, ignore_errors=True)
            if os.path.isdir(folder):
                self._stuck_temp = folder  # still there: removed again when this window closes
            if redacted and os.path.isdir(folder):
                stuck = []
                for name in os.listdir(folder):
                    path = os.path.join(folder, name)
                    try:
                        export.save_image(self.canvas.doc, path, *self._opts())
                    except Exception:
                        stuck.append(path)
                if stuck:
                    self.status.showMessage("A program still has the picture from before the redaction open: " + ", ".join(stuck)
                                            + ". Close it there; the file is deleted when this window closes or at the next start.", 20000)
            self._temp_dir = None
            self._temp_n = 0

    def _remove_unsafe_copy(self) -> bool:
        """Leaving without keeping: if the library still holds the picture as it was before a redaction made here, that copy is
        removed. True when nothing unredacted is left in the library; False (with a message) when it could not be removed."""
        doc = self.canvas.doc
        try:
            what = store.discard_copy(doc)  # (the one place that decides)
        except (OSError, ValueError) as e:
            safetext.plain_message(self, QMessageBox.Warning, "Snapjot", "The original picture is still in the library: it could not be removed "
                                f"({e}). This window stays open so that nothing is lost. Close whatever is holding the file "
                                "(a virus scanner, say) and try again.")
            return False
        if what == "busy":
            safetext.plain_message(self, QMessageBox.Information, "Snapjot", "The capture is being read by an export, a guide or Combine right now. Try again in a moment.")
            return False
        if what == "kept":
            return True  # the library copy has every redaction there is; only marks or the title were lost
        if self.on_saved:
            self.on_saved(doc)
        return True
