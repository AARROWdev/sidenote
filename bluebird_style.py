"""Bluebird: the friendly, big-target look for Sidenote's windows that people use all day (the capture window first).

Built the way suite_style.py is for the Native look: a dict of colors, a stylesheet made from it, and `apply`. The difference is the reach: suite_style.apply
colors the whole application; Bluebird's `apply(window)` styles ONE window and everything inside it, so the Library, the editor and the dialogs keep the look
they have until each is moved over on purpose.

The standard (BLUEBIRD.md has the same in prose):
  colors  blue (main buttons, header), navy (text, the active tab), sky (panels), orange (the ONE big action button only), teal (a toggle that is on),
           gray (borders, a toggle that is off), white (background). Nothing else.
  shape    big targets (at least 44 px high), corners of 8 to 12 px, a left rail of big tabs with an icon above each name, labeled dropdowns, pill
           toggles, one big round orange action button with its hotkey printed under it, a footer for the secondary things.
  wording  plain and friendly: what a thing does, not what it is called inside the program.
The icons are drawn here (no picture files), in navy, from simple shapes.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget
import safetext

BLUE = "#2F7DE1"
NAVY = "#1B3A6B"
SKY = "#E8F1FC"
ORANGE = "#FF7A3D"
TEAL = "#1FB5A5"
GRAY = "#C9D2DE"
WHITE = "#FFFFFF"
NAVY_FADED = "#8D9CB5"  # navy at half strength on white: the words of a control that does not apply (a shade of navy, not an eighth color)
COLORS = dict(blue=BLUE, navy=NAVY, sky=SKY, orange=ORANGE, teal=TEAL, gray=GRAY, white=WHITE)

def _bluebird() -> dict:
    """The seven colors as the Bluebird standard has them (and the shades and surfaces that are made from them)."""
    return dict(blue=BLUE, navy=NAVY, sky=SKY, orange=ORANGE, teal=TEAL, gray=GRAY, white=WHITE, faded=NAVY_FADED, window=WHITE, panel=WHITE, panel_bg=WHITE, footer=SKY,
                on_action=NAVY, blue_hover="#2468C8", blue_pressed="#1D57AB", orange_hover="#FF8B58", orange_pressed="#F26A2A", tab_on=WHITE,
                tab_hover="#F4F8FE", icon_idle="#4B648F", font="Segoe UI", stripe=BLUE)


class _Palette:
    """What the stylesheet and the painted parts read. It is the Bluebird standard until `set_palette` is given another (the dusk look: see
    `palette_from_theme`); a window is restyled with `apply(window)` after a change. Colors are CSS strings: a QColor made from rgba(...) needs `_q`."""

    def __init__(self):
        self.__dict__.update(_bluebird())


P = _Palette()


def set_palette(colors: dict | None = None):
    """Another set of colors for every Bluebird window from now on (None: the standard ones back)."""
    P.__dict__.clear()  # (a look's extras, its gradient, do not stay when the standard comes back)
    P.__dict__.update(_bluebird() if colors is None else colors)


def _q(v: str) -> QColor:
    """A QColor from '#rrggbb' or 'rgba(r,g,b,a)'."""
    if v.startswith("rgba"):
        a = [float(x) for x in v[v.index("(") + 1:-1].split(",")]
        return QColor(int(a[0]), int(a[1]), int(a[2]), round(a[3] * 255))
    return QColor(v)


def palette_from_theme(t: dict) -> dict:
    """The dusk look in Bluebird's parts: the same shapes, sizes and places, the colors of one of skin.py's presets (every pair of letters and ground
    reaches a contrast of 4.5: tests\test_skin.py)."""
    import skin

    panel = t["base_solid"]
    blue = skin.mix(t["bg"][1], "#ffffff", 0.5)
    while skin.ratio("#ffffff", blue) < 4.5:
        blue = skin.mix(blue, "#000000", 0.05)
    return dict(blue=blue, navy=t["text"], sky=t["glass"], orange=t["accent"], teal=t["good"], gray=t["line"], white="#ffffff", faded=t["placeholder"],
                window=panel, panel=panel, panel_bg="transparent", footer=t["pane"], on_action=t["accent_text"], blue_hover=skin.mix(blue, "#000000", 0.12),
                blue_pressed=skin.mix(blue, "#000000", 0.24), orange_hover=t["accent_hi"], orange_pressed=skin.mix(t["accent"], "#000000", 0.12),
                tab_on=t["face_hot"], tab_hover=t["face_low"], icon_idle=skin.mix(t["text"], panel, 0.25), font="Inter", gradient=skin.gradient(t),
                stripe=t["text"])  # (the chosen tab's stripe and the focus ring: the letters' color shows on the tab's face at 4.5; the blue did not, nor does the accent in two looks)


RADIUS = 10  # corners: 8 to 12 px
TARGET = 44  # the least height of anything that is pressed or chosen
FONT_FAMILY = "Segoe UI"


def stylesheet() -> str:
    """The rules for a Bluebird window. Orange appears in ONE rule only (#bbAction); teal in one (the toggle is painted, see Toggle)."""
    return f"""
        QWidget#bbWindow {{ background:{_window_bg()}; color:{P.navy}; font-family:'{P.font}'; font-size:14px; }}
        QWidget#bbWindow QLabel {{ color:{P.navy}; background:transparent; }}
        QWidget#bbWindow QLabel:disabled {{ color:{P.faded}; }}
        QWidget#bbWindow QLabel#bbFieldLabel {{ font-weight:600; }}
        QWidget#bbWindow QLabel#bbHint {{ color:{P.navy}; font-size:13px; }}
        QWidget#bbHeader {{ background:{P.blue}; }}
        QWidget#bbHeader QLabel {{ color:{P.white}; font-size:19px; font-weight:700; }}
        QWidget#bbRail {{ background:{P.sky}; border-right:1px solid {P.gray}; }}
        QWidget#bbPanel {{ background:{P.panel_bg}; }}
        QWidget#bbFooter {{ background:{P.footer}; border-top:1px solid {P.gray}; }}
        QWidget#bbWindow QComboBox {{ background:{P.panel}; color:{P.navy}; border:1px solid {P.gray}; border-radius:{RADIUS}px; padding:6px 12px;
                                      min-height:{TARGET - 14}px; }}
        QWidget#bbWindow QComboBox:hover {{ border-color:{P.blue}; }}
        QWidget#bbWindow QComboBox:focus {{ border:2px solid {P.blue}; padding:5px 11px; }}
        QWidget#bbWindow QComboBox:disabled {{ background:{P.sky}; color:{P.gray}; }}
        QWidget#bbWindow QComboBox::drop-down {{ border:0; width:34px; }}
        QWidget#bbWindow QComboBox::down-arrow {{ image:none; width:0; height:0; }}  /* (the arrow is painted by Combo: no picture file) */
        QWidget#bbWindow QComboBox QAbstractItemView {{ background:{P.panel}; color:{P.navy}; border:1px solid {P.gray}; border-radius:{RADIUS}px;
                                                       selection-background-color:{P.sky}; selection-color:{P.navy}; outline:0; padding:4px; }}
        QWidget#bbWindow QComboBox QAbstractItemView::item {{ min-height:{TARGET - 8}px; padding:2px 10px; border-radius:8px; }}
        QWidget#bbWindow QComboBox QAbstractItemView::item:hover, QWidget#bbWindow QComboBox QAbstractItemView::item:selected {{ background:{P.sky};
                                                                                                                             color:{P.navy}; }}
        QWidget#bbWindow QPushButton {{ background:{P.blue}; color:{P.white}; border:0; border-radius:{RADIUS}px; padding:8px 18px; font-weight:700;
                                        min-height:{TARGET - 16}px; }}
        QWidget#bbWindow QPushButton:hover {{ background:{P.blue_hover}; }}
        QWidget#bbWindow QPushButton:pressed {{ background:{P.blue_pressed}; }}
        QWidget#bbWindow QPushButton:focus {{ border:2px solid {P.navy}; }}
        QWidget#bbWindow QPushButton:disabled {{ background:{P.gray}; color:{P.white}; }}
        QWidget#bbWindow QPushButton#bbQuiet, QWidget#bbWindow QToolButton#bbQuiet {{ background:transparent; color:{P.navy}; border:0; padding:8px 12px;
                                                  font-weight:600; border-radius:{RADIUS}px; }}
        QWidget#bbWindow QPushButton#bbQuiet:hover, QWidget#bbWindow QToolButton#bbQuiet:hover {{ background:{P.panel}; }}
        QWidget#bbWindow QPushButton#bbQuiet:focus, QWidget#bbWindow QToolButton#bbQuiet:focus {{ border:2px solid {P.blue}; }}
        QWidget#bbWindow QToolButton#bbQuiet::menu-indicator {{ image:none; width:0; }}
        QWidget#bbWindow QPushButton#bbAction {{ background:{P.orange}; color:{P.on_action}; border:0; border-radius:60px; font-size:20px; font-weight:800;
                                                 padding:0; min-height:120px; }}
        QWidget#bbWindow QPushButton#bbAction:hover {{ background:{P.orange_hover}; }}
        QWidget#bbWindow QPushButton#bbAction:pressed {{ background:{P.orange_pressed}; }}
        QWidget#bbWindow QPushButton#bbAction:focus {{ border:4px solid {P.navy}; }}
        QWidget#bbWindow QPushButton#bbAction:disabled {{ background:{P.gray}; color:{P.white}; }}
        QWidget#bbWindow QMenu {{ background:{P.panel}; color:{P.navy}; border:1px solid {P.gray}; border-radius:{RADIUS}px; padding:6px; }}
        QWidget#bbWindow QMenu::item {{ padding:10px 22px; border-radius:8px; }}
        QWidget#bbWindow QMenu::item:selected {{ background:{P.sky}; color:{P.navy}; }}
        QWidget#bbWindow QMenu::separator {{ height:1px; background:{P.gray}; margin:6px 10px; }}
        QWidget#bbWindow QToolTip, QToolTip {{ background:{P.navy}; color:{P.panel}; border:0; padding:6px 10px; }}
    """


def _window_bg() -> str:
    return getattr(P, "gradient", None) or P.window


def apply(window: QWidget):
    """Makes this window (and what it holds, including the lists its dropdowns open) Bluebird. Nothing else in the program changes."""
    window.setObjectName("bbWindow")
    window.setStyleSheet(stylesheet())


def font(size: int = 14, weight: int = QFont.Normal) -> QFont:
    f = QFont(P.font)
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


def contrast(fg: str, bg: str) -> float:
    """WCAG contrast ratio of two colors: 4.5 is what ordinary text needs, 3 what large bold text and the shapes of controls need."""

    def lum(c: str) -> float:
        q = QColor(c)
        out = 0.0
        for v, k in ((q.redF(), 0.2126), (q.greenF(), 0.7152), (q.blueF(), 0.0722)):
            out += k * (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
        return out

    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


# ---- icons: drawn, navy by default ----
ICONS = ("all", "image", "video", "gear", "presets", "plus", "editor", "reset")


def icon_pixmap(name: str, size: int = 36, color: str | None = None, ratio: float = 0) -> QPixmap:
    """One of ICONS, `size` logical px across, drawn at `ratio` device pixels per logical pixel (the screen's own when 0) so it is sharp at 150% and 200%."""
    if name not in ICONS:
        raise ValueError("no such icon: " + name)
    color = color or P.navy
    if not ratio:
        screen = QGuiApplication.primaryScreen()
        ratio = screen.devicePixelRatio() if screen else 1.0
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    s = size
    pen = QPen(_q(color), max(2.0, s / 15), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    m = s * 0.14
    if name == "all":  # a target: a ring and a dot
        p.drawEllipse(QRectF(m, m, s - 2 * m, s - 2 * m))
        p.setBrush(_q(color))
        p.drawEllipse(QRectF(s * 0.36, s * 0.36, s * 0.28, s * 0.28))
    elif name == "image":  # a camera
        body = QRectF(m, s * 0.30, s - 2 * m, s * 0.50)
        p.drawRoundedRect(body, s * 0.08, s * 0.08)
        p.drawLine(QPointF(s * 0.34, s * 0.30), QPointF(s * 0.40, s * 0.20))
        p.drawLine(QPointF(s * 0.40, s * 0.20), QPointF(s * 0.60, s * 0.20))
        p.drawLine(QPointF(s * 0.60, s * 0.20), QPointF(s * 0.66, s * 0.30))
        p.drawEllipse(QRectF(s * 0.37, s * 0.39, s * 0.26, s * 0.26))
    elif name == "video":  # a film camera
        p.drawRoundedRect(QRectF(m, s * 0.30, s * 0.56, s * 0.40), s * 0.08, s * 0.08)
        tri = QPainterPath()
        tri.moveTo(s * 0.72, s * 0.45)
        tri.lineTo(s - m, s * 0.32)
        tri.lineTo(s - m, s * 0.68)
        tri.lineTo(s * 0.72, s * 0.55)
        tri.closeSubpath()
        p.drawPath(tri)
    elif name == "gear":
        c = QPointF(s / 2, s / 2)
        r_out, r_in = s * 0.40, s * 0.30
        path = QPainterPath()
        teeth = 8
        import math

        for i in range(teeth * 2):
            ang = math.pi * i / teeth
            r = r_out if i % 2 == 0 else r_in
            pt = QPointF(c.x() + r * math.cos(ang), c.y() + r * math.sin(ang))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(QRectF(s * 0.40, s * 0.40, s * 0.20, s * 0.20))
    elif name == "presets":  # three sliders
        for i, x in enumerate((0.35, 0.65, 0.45)):
            y = s * (0.28 + 0.22 * i)
            p.drawLine(QPointF(m, y), QPointF(s - m, y))
            p.setBrush(_q(color))
            p.drawEllipse(QPointF(s * x, y), s * 0.07, s * 0.07)
            p.setBrush(Qt.NoBrush)
    elif name == "plus":
        p.drawLine(QPointF(s / 2, m + s * 0.06), QPointF(s / 2, s - m - s * 0.06))
        p.drawLine(QPointF(m + s * 0.06, s / 2), QPointF(s - m - s * 0.06, s / 2))
    elif name == "editor":  # a pencil on a page
        p.drawRoundedRect(QRectF(m, m + s * 0.06, s * 0.58, s * 0.68), s * 0.06, s * 0.06)
        p.drawLine(QPointF(s * 0.84, s * 0.20), QPointF(s * 0.46, s * 0.62))
        p.drawLine(QPointF(s * 0.46, s * 0.62), QPointF(s * 0.40, s * 0.78))
        p.drawLine(QPointF(s * 0.40, s * 0.78), QPointF(s * 0.56, s * 0.72))
        p.drawLine(QPointF(s * 0.56, s * 0.72), QPointF(s * 0.92, s * 0.30))
    elif name == "reset":  # a circular arrow
        p.drawArc(QRectF(m, m, s - 2 * m, s - 2 * m), 40 * 16, 280 * 16)
        p.drawLine(QPointF(s * 0.76, s * 0.12), QPointF(s * 0.80, s * 0.30))
        p.drawLine(QPointF(s * 0.80, s * 0.30), QPointF(s * 0.62, s * 0.30))
    p.end()
    return pm


def icon(name: str, size: int = 36, color: str | None = None) -> QIcon:
    return QIcon(icon_pixmap(name, size, color))


# ---- the parts ----
def _enter_presses(e, button) -> bool:
    """Return and Enter press a button, as Space does (a plain window has no default button, so Qt gives them no meaning)."""
    if e.key() in (Qt.Key_Return, Qt.Key_Enter) and button.isEnabled():
        if not e.isAutoRepeat():  # (a held key presses once: a big CAPTURE button must not start again and again)
            button.click()
        e.accept()
        return True
    return False


class Button(QPushButton):
    """A push button that Return and Enter press too."""

    def keyPressEvent(self, e):
        if not _enter_presses(e, self):
            super().keyPressEvent(e)


class MenuButton(QToolButton):
    """A button that opens a list: Space, Return, Down, F4, the Menu key and Shift+F10 open it from the keyboard (the mouse click opens it as usual)."""

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        plain = not mods & (Qt.ControlModifier | Qt.ShiftModifier)
        if (k in (Qt.Key_Down, Qt.Key_F4, Qt.Key_Return, Qt.Key_Enter) and plain) or k == Qt.Key_Menu or (k == Qt.Key_F10 and mods & Qt.ShiftModifier):
            self.showMenu()
            e.accept()
            return
        super().keyPressEvent(e)


class Combo(QComboBox):
    """A dropdown with its navy arrow painted here (a stylesheet can only point at a picture file, and a path with an apostrophe or an accent in it broke the sheet)."""

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(_q(P.navy if self.isEnabled() else P.gray), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cx, cy = self.width() - 19, self.height() / 2
        p.drawPolyline([QPointF(cx - 6, cy - 3), QPointF(cx, cy + 3), QPointF(cx + 6, cy - 3)])


class Toggle(QAbstractButton):
    """A pill switch: teal when on, gray when off, a white knob. A button underneath, so Space flips it and a screen reader can name it."""

    W, H = 54, 30

    def __init__(self, name: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)

    def sizeHint(self) -> QSize:
        return QSize(self.W, self.H)

    def keyPressEvent(self, e):
        if not _enter_presses(e, self):
            super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        on, off = _q(P.teal), _q(P.gray)
        track = QRectF(1, 1, self.W - 2, self.H - 2)
        p.setPen(Qt.NoPen)
        p.setBrush(on if self.isChecked() else off)
        if not self.isEnabled():
            p.setOpacity(0.45)
        p.drawRoundedRect(track, self.H / 2, self.H / 2)
        d = self.H - 8
        x = self.W - 4 - d if self.isChecked() else 4
        p.setBrush(_q(P.white))
        p.drawEllipse(QRectF(x, 4, d, d))
        if self.hasFocus():
            p.setOpacity(1)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(_q(P.blue), 2))
            p.drawRoundedRect(QRectF(0, 0, self.W, self.H).adjusted(1, 1, -1, -1), self.H / 2, self.H / 2)


class RailTab(QAbstractButton):
    """A big tab for the left rail: its icon above its name. The chosen one is white with a blue bar on its left and navy letters."""

    def __init__(self, text: str, icon_name: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self._icon_name = icon_name
        self.setMinimumSize(96, 92)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(text)

    def sizeHint(self) -> QSize:
        return QSize(100, 96)

    def keyPressEvent(self, e):
        """Up and Down move to the next tab and choose it (a rail is one stop: the arrows are how its tabs are reached); Return presses."""
        if e.key() in (Qt.Key_Up, Qt.Key_Down) and self.parent() is not None:
            tabs = [t for t in self.parent().findChildren(RailTab) if t.isEnabled()]
            if self in tabs:
                nxt = tabs[(tabs.index(self) + (1 if e.key() == Qt.Key_Down else -1)) % len(tabs)]
                nxt.setChecked(True)
                nxt.setFocus()
                e.accept()
                return
        if not _enter_presses(e, self):
            super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect())
        if self.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(_q(P.tab_on))
            p.drawRect(r)
            p.setBrush(_q(P.stripe))
            p.drawRect(QRectF(0, 0, 5, r.height()))
        elif self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(_q(P.tab_hover))
            p.drawRect(r)
        pm = icon_pixmap(self._icon_name, 36, P.navy if self.isChecked() else P.icon_idle, self.devicePixelRatioF())
        p.drawPixmap(int(r.center().x() - 18), int(r.top() + 14), pm)
        p.setPen(_q(P.navy))
        p.setFont(font(13, QFont.Bold if self.isChecked() else QFont.DemiBold))
        p.drawText(QRectF(0, r.top() + 56, r.width(), 26), Qt.AlignHCenter | Qt.AlignTop, self.text())
        if self.hasFocus():
            p.setPen(QPen(_q(P.stripe), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(2, 2, -2, -2))


class RoundButton(Button):
    """The round button: 120 px across, however the window is sized."""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setFixedSize(120, 120)
        self.setCursor(Qt.PointingHandCursor)


class ActionBlock(QWidget):
    """THE one big action: a round orange button with its hotkey printed under it. There is one of these in a window, never two."""

    def __init__(self, text: str = "CAPTURE", parent=None):
        super().__init__(parent)
        self.button = RoundButton(text)
        self.button.setObjectName("bbAction")
        self.hotkey = QLabel(safetext.plain(""))
        self.hotkey.setObjectName("bbFieldLabel")
        self.hotkey.setAlignment(Qt.AlignHCenter)
        self.hotkey.setWordWrap(True)  # (a long hotkey, "Ctrl + Alt + Shift + Print Screen", wraps under the button: it does not widen the window)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self.button, 0, Qt.AlignHCenter)
        lay.addWidget(self.hotkey)

    def set_hotkey(self, text: str):
        self.hotkey.setText(text)


def field(label: str, widget: QWidget, buddy: QWidget = None) -> QWidget:
    """A labeled control: the name above it, in navy, the control as wide as the column. `buddy` is what the label's key goes to (the control by default)."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lab = QLabel(safetext.plain(label))
    lab.setObjectName("bbFieldLabel")
    lab.setBuddy(buddy or widget)
    lay.addWidget(lab)
    lay.addWidget(widget)
    return box
