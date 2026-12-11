"""Sidenote's look: dusk, a soft gradient behind glass panels, in Inter, with twenty presets to choose from (Settings > Look).

A preset is three gradient colors (top-left to bottom-right), a glow color for the far corner and the button (accent) color. Everything else (the glass
panels, the text colors, the selection) is worked out from those, and every pair of text and its background is made to reach a contrast of 4.5 on
every part of the gradient it can sit on. The window and dialog background is the three colors only, so words anywhere on it are safe; the glow is
drawn apart (`paint_glow`), only behind the Library's thumbnails (each name is on a tile), the picture area of the editor and the empty corner of the
capture window, never behind a dialog. Buttons, panels and the status bar are still made for the whole gradient, the glow too (`contrast_report()`
proves it; tests/test_skin.py runs it for every preset and tests/test_look.py reads the pixels of the real windows).

    import skin
    skin.apply(app, 1)                  # the whole application: font, palette and style sheet (call it again to change the preset, live)
    skin.theme(7)                       # preset number 7 as a dict of colors

Inter (SIL Open Font License 1.1, fonts\\Inter-OFL-LICENSE.txt) is loaded from this program's own fonts folder with QFontDatabase.addApplicationFont:
nothing is installed on the PC. The Windows look of the other apps (suite_style.py) is not touched.
"""
from __future__ import annotations

import os

DEFAULT_PRESET = 1
FONT_FAMILY = "Inter"
FONT_FILES = ("Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf")

# name, the three gradient stops, the corner glow, the accent (button) color
PRESETS = [
    ("Soft dusk", ("#1e2a63", "#40367f", "#8a4f8e"), "#e8a088", "#ffb089"),
    ("Midnight to rose", ("#141a45", "#2c2a6e", "#8c3f7a"), "#f0899a", "#ff9bb0"),
    ("Ocean to coral", ("#0b2a5b", "#1b4f8f", "#3f6fae"), "#ff8a6b", "#ff9c7a"),
    ("Indigo to gold", ("#1c1f63", "#35307f", "#5a3f8f"), "#f2c26b", "#ffc861"),
    ("Teal to lilac", ("#0d3d4f", "#2a4f7d", "#6a58a8"), "#c9a3ff", "#8fe6d8"),
    ("Deep sea to tangerine", ("#06223d", "#0d3a5e", "#14507a"), "#ff9a3c", "#ffa24a"),
    ("Aurora", ("#0a2a3f", "#16506a", "#4a4a9a"), "#7fe8b5", "#8ff0c0"),
    ("Periwinkle haze", ("#27327a", "#4a52a8", "#7a78c8"), "#f4c5e0", "#ffc2dc"),
    ("Twilight lagoon", ("#0e2f5a", "#245a8c", "#3d8aa8"), "#ffd1a1", "#ffd0a0"),
    ("Violet hour", ("#241a5c", "#4b2d86", "#8a45a0"), "#ffa8d0", "#ffb0d6"),
    ("Starlit navy", ("#0a1840", "#14286a", "#223c86"), "#ffb48a", "#ffbf99"),
    ("Sunrise harbor", ("#12336b", "#2f5c98", "#6f86b8"), "#ffd6a0", "#ffcf8f"),
    ("Plum mist to peach", ("#2a1c55", "#5a3a82", "#a8588f"), "#ffb39a", "#ffb89e"),
    ("Glacier blush", ("#16365e", "#386292", "#7a8fbf"), "#f7b8c8", "#ffc0cf"),
    ("Cobalt ember", ("#0f2060", "#1f3a94", "#3b5cb8"), "#ff7f5a", "#ff8f66"),
    ("Sea glass", ("#0a3a44", "#176275", "#3a8a8f"), "#f9d79a", "#ffd999"),
    ("Orchid night", ("#1b1450", "#3a2178", "#6d3a9a"), "#ff9fe0", "#f6a5ff"),
    ("Mint dusk", ("#0c3a4a", "#1f5f7a", "#5a8aa0"), "#b8f0c8", "#a8f0c0"),
    ("Rosewater harbor", ("#1d2f6a", "#43457f", "#a05c88"), "#ffc6b8", "#ffc2b0"),
    ("Amber dusk", ("#13234f", "#2c3573", "#7a4a78"), "#ffcf75", "#ffd27a"),
]


def names() -> list[str]:
    return [p[0] for p in PRESETS]


def clean(n) -> int:
    """A preset number from whatever a settings file holds: 1 to 20, else the default."""
    return n if type(n) is int and 1 <= n <= len(PRESETS) else DEFAULT_PRESET


# ---- colors ---------------------------------------------------------------------------------------------------
def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c * 255))) for c in rgb)


def mix(a: str, b: str, k: float) -> str:
    """`a` moved toward `b` by k (0 to 1); hex in, hex out."""
    x, y = _rgb(a), _rgb(b)
    return _hex(tuple(x[i] + (y[i] - x[i]) * k for i in range(3)))


def _lum(rgb) -> float:
    def f(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (f(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(fg: str, bg: str) -> float:
    """WCAG contrast of two hex colors."""
    a, b = sorted((_lum(_rgb(fg)), _lum(_rgb(bg))), reverse=True)
    return (a + 0.05) / (b + 0.05)


def blend(rgba: str, under: str) -> str:
    """'rgba(r,g,b,a)' over a hex color, as hex."""
    r, g, b, a = [float(x) for x in rgba[rgba.index("(") + 1:-1].split(",")]
    u = _rgb(under)
    return _hex(tuple((c / 255) * a + u[i] * (1 - a) for i, c in enumerate((r, g, b))))


def _until(color: str, toward: str, backdrops, need: float) -> str:
    """`color` moved toward `toward` in small steps until it reaches `need` against every backdrop."""
    for step in range(21):
        c = mix(color, toward, step * 0.05)
        if all(ratio(c, b) >= need for b in backdrops):
            return c
    return toward


GLASS = "rgba(255,255,255,0.11)"
GLASS_HI = "rgba(255,255,255,0.20)"


def spots(stops, corner: str) -> list[str]:
    """Every color of the window's gradient: the stops, the corner glow and the steps between the last stop and the glow (the window runs from the
    third stop at 88% into the glow at 100%, and the glow is the lightest part)."""
    a, b, c = stops
    return [a, b, c, corner] + [mix(c, corner, k) for k in (0.25, 0.5, 0.75)]


def _build(a: str, b: str, c: str, corner: str, acc: str, name: str) -> dict:
    tint = mix(a, "#000000", 0.55)
    tr, tg, tb = (round(v * 255) for v in _rgb(tint))
    base = f"rgba({tr},{tg},{tb},0.42)"
    stops = (a, b, c)
    where = spots(stops, corner)
    bar_alpha = 0.55  # the status bar sits over the glow in the corner: darker the brighter that is (its white and accent words need 4.6)
    while bar_alpha < 0.92 and any(min(ratio("#ffffff", blend(f"rgba({tr},{tg},{tb},{bar_alpha})", w)), ratio(acc, blend(f"rgba({tr},{tg},{tb},{bar_alpha})", w))) < 4.6
                                   for w in where):
        bar_alpha += 0.05
    bar = f"rgba({tr},{tg},{tb},{bar_alpha:.2f})"
    glass = GLASS
    on_list = [blend(base, s) for s in stops]
    # words that sit on the bare window sit on the three stops (the corner glow is the one part left to the panels, the buttons and the bar below)
    every = on_list + [blend(glass, s) for s in stops] + [blend(bar, s) for s in stops + (corner,)]
    text = _until("#f7f4ff", "#ffffff", every, 4.5)
    muted = _until("#cfcaf0", "#ffffff", every, 4.5)
    # the glass panel (a tinted pane for the words that can land on the glow: dialog rows at the bottom right, the editor's side panel): the tint is
    # raised until words on it reach 4.5 over the whole gradient, the glow included
    good, bad = _until("#8ff0c0", "#ffffff", on_list + [a, b, c], 4.5), _until("#ffb3b3", "#ffffff", on_list + [a, b, c], 4.5)  # (the notes of a dialog sit on the window too, to its last color)
    pane_alpha = 0.42
    while pane_alpha < 0.95 and not all(ratio(c, blend(f"rgba({tr},{tg},{tb},{pane_alpha:.2f})", w)) >= 4.5 for w in where for c in (text, muted, good, bad)):
        pane_alpha += 0.04
    pane = f"rgba({tr},{tg},{tb},{min(pane_alpha, 0.95):.2f})"
    # a button's face is solid (nothing of the gradient shows through), made from the middle stop: its words are measured on the face alone
    faces = []
    for k in (0.16, 0.08, 0.26):  # (the top, the bottom and the pointer-on shades: each darkened if the words would not reach 4.5 on it)
        f = mix(b, "#ffffff", k)
        for _ in range(30):
            if ratio(text, f) >= 4.5:
                break
            f = mix(f, "#000000", 0.05)
        faces.append(f)
    # a disabled button is a solid face too (darker, so it reads as switched off): its words, the placeholder color, are held to 3.0 (the least WCAG
    # asks of words that are not in use), where a see-through face over the glow left them at 1.1
    off = mix(b, "#000000", 0.35)
    placeholder = _until("#a9a4d6", "#ffffff", on_list, 4.5)
    for _ in range(30):
        if ratio(placeholder, off) >= 3.0:
            break
        off = mix(off, "#000000", 0.05)
    ar, ag, ab = (round(v * 255) for v in _rgb(acc))
    alpha = 0.30
    while alpha > 0.08:
        sel = f"rgba({ar},{ag},{ab},{alpha:.2f})"
        if all(ratio("#ffffff", blend(sel, lb)) >= 4.5 for lb in on_list):
            break
        alpha -= 0.04
    # the Library's thumbnails: the list itself is only a light wash (the glow is drawn behind it, glowframe.py); each thumbnail with its name sits on a
    # tile of its own: the panel (words readable over the whole gradient), a solid face under the pointer, a solid chosen one
    thumbs = f"rgba({tr},{tg},{tb},0.22)"
    tile_sel = mix(mix(b, "#000000", 0.25), acc, 0.30)
    for _ in range(30):
        if ratio("#ffffff", tile_sel) >= 4.5:
            break
        tile_sel = mix(tile_sel, "#000000", 0.05)
    return dict(
        name=name, bg=(a, b, c), corner=corner, glass=glass, glass_hi=GLASS_HI, line="rgba(255,255,255,0.24)", pane=pane, thumbs=thumbs, tile_sel=tile_sel,
        face=faces[0], face_low=faces[1], face_hot=faces[2], face_off=off,
        base=base, base_solid=mix(b, "#000000", 0.45), alt="rgba(255,255,255,0.05)", bar=bar,
        text=text, muted=muted, placeholder=placeholder, heading=_until("#ffffff", "#ffffff", list(stops), 4.5),
        accent=acc, accent_hi=mix(acc, "#ffffff", 0.22), accent_text="#1a1226" if ratio("#1a1226", acc) >= 4.5 else "#ffffff",
        sel=sel, sel_solid=mix(mix(b, "#000000", 0.25), acc, 0.30), sel_text="#ffffff",
        good=good, bad=bad,
        radius=14, radius_small=10, pill=16)


_cache: dict = {}


def theme(n=DEFAULT_PRESET) -> dict:
    """Preset `n` (1 to 20) as a dict of colors. The gradient is the designed one: nine presets have always had their lightest stops darkened a little
    here, until every pair of words reaches 4.5 on the three colors (tests/test_skin.py pins the result, so nothing darkens it further to make a test
    pass); the glow and the button color are as chosen. Words that can meet the glow are on a panel, a button face or the status bar, made dark enough
    for it (see `contrast_report`)."""
    n = clean(n)
    if n in _cache:
        return _cache[n]
    name, (a, b, c), corner, acc = PRESETS[n - 1]
    stops = [a, b, c]
    for step in range(40):
        t = _build(stops[0], stops[1], stops[2], corner, acc, name)
        if all(got >= need for _k, _w, got, need in contrast_report([t])):
            break
        stops[2] = mix(stops[2], "#000000", 0.04)
        if step > 10:
            stops[1] = mix(stops[1], "#000000", 0.03)
    t["number"] = n
    t["designed"] = (a, b, c, corner)
    _cache[n] = t
    return t


def contrast_report(themes=None):
    """[(theme name, pair, worst ratio, needed)]: every text pair, measured over every part of the gradient it can sit on, the worst kept. Words on the
    bare window are measured on its three stops; words on a panel, a button face (alone: it is solid) or the status bar over the whole gradient, the
    corner glow too. Every one needs 4.5."""
    rows = []
    for t in (themes if themes is not None else [theme(i) for i in range(1, len(PRESETS) + 1)]):
        name, stops = t["name"], list(t["bg"])
        where = spots(stops, t["corner"])
        on_list = [blend(t["base"], s) for s in stops]
        on_pane = [blend(t["glass"], s) for s in stops]
        on_bar = [blend(t["bar"], s) for s in where]
        on_panel = [blend(t["pane"], s) for s in where]
        sel = [blend(t["sel"], lb) for lb in on_list]

        def worst(fg, backs):
            return min(ratio(fg, b) for b in backs)

        rows += [(name, "text on a list or field", worst(t["text"], on_list), 4.5),
                 (name, "muted text on a list or field", worst(t["muted"], on_list), 4.5),
                 (name, "text on a side pane", worst(t["text"], on_pane), 4.5),
                 (name, "muted text on a side pane", worst(t["muted"], on_pane), 4.5),
                 (name, "text and muted text on the status bar", min(worst(t["text"], on_bar), worst(t["muted"], on_bar)), 4.5),
                 (name, "button color on the status bar", worst(t["accent"], on_bar), 4.5),
                 (name, "text and muted text on a panel (the glow too)", min(worst(t["text"], on_panel), worst(t["muted"], on_panel)), 4.5),
                 (name, "good and bad on a panel (the glow too)", min(worst(t["good"], on_panel), worst(t["bad"], on_panel)), 4.5),
                 (name, "text on a button face", worst(t["text"], [t["face"], t["face_low"]]), 4.5),
                 (name, "text on a button face with the pointer on it", ratio(t["text"], t["face_hot"]), 4.5),
                 (name, "words of a disabled button on its face (3.0: not in use)", ratio(t["placeholder"], t["face_off"]), 3.0),
                 (name, "selected text on a chosen thumbnail", ratio(t["sel_text"], t["tile_sel"]), 4.5),
                 (name, "placeholder on a field", worst(t["placeholder"], on_list), 4.5),
                 (name, "heading on the window", worst(t["heading"], stops), 4.5),
                 (name, "text on the window", worst(t["text"], stops), 4.5),
                 (name, "muted text on the window", worst(t["muted"], stops), 4.5),
                 (name, "button text on the accent", ratio(t["accent_text"], t["accent"]), 4.5),
                 (name, "button text on the hovered accent", ratio(t["accent_text"], t["accent_hi"]), 4.5),
                 (name, "selected text on the selection", worst(t["sel_text"], sel), 4.5),
                 (name, "good (green) on a list", worst(t["good"], on_list), 4.5),
                 (name, "bad (red) on a list", worst(t["bad"], on_list), 4.5),
                 (name, "good (green) on the window", worst(t["good"], stops), 4.5),
                 (name, "bad (red) on the window", worst(t["bad"], stops), 4.5)]
    return rows


# ---- Qt ---------------------------------------------------------------------------------------------------------
def gradient(t: dict) -> str:
    """The background of every window and dialog: the three colors of the preset, top left to bottom right, and no glow. Words can sit anywhere on it
    (the glow is drawn only where none can: `paint_glow`)."""
    a, b, c = t["bg"]
    return f"qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {a}, stop:0.55 {b}, stop:1 {c})"


_current: dict | None = None  # the look in use (apply sets it): what paint_glow draws when no theme is given


def current() -> dict | None:
    return _current


def reset():
    """No look in use (the standard Bluebird palette is back): nothing is drawn by `paint_glow` until `apply` is called again."""
    global _current
    _current = None


def paint_glow(p, rect, t: dict | None = None, radius: float | None = None, round_by: float = 0.0, strength: float = 1.0):
    """The preset's glow in the bottom right corner of `rect` (a QRect or QRectF): a round patch of the glow color that fades out. It is drawn only
    behind areas that hold no words (the Library's thumbnails, whose names are on tiles; the picture area of the editor; the empty corner of the capture
    window); never behind a dialog. `radius` is its reach in pixels (the default: a third of the diagonal), `round_by` the radius of the rounded corners of the area."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QPainterPath, QRadialGradient
    t = t or _current
    if t is None:
        return
    r = QRectF(rect)
    reach = radius if radius is not None else 0.33 * (r.width() ** 2 + r.height() ** 2) ** 0.5
    g = QRadialGradient(r.bottomRight(), reach)
    for pos, k in ((0.0, 1.0), (0.35, 0.62), (0.7, 0.2), (1.0, 0.0)):
        c = QColor(t["corner"])
        c.setAlphaF(k * strength)
        g.setColorAt(pos, c)
    patch = r.intersected(QRectF(r.right() - reach, r.bottom() - reach, reach, reach))  # (all that the glow reaches: not the whole area, at every repaint)
    p.save()
    if round_by > 0:
        p.setRenderHint(p.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(r, round_by, round_by)
        p.setClipPath(path, Qt.ClipOperation.IntersectClip)
    p.fillRect(patch, g)
    p.restore()


def stylesheet(t: dict) -> str:
    r, rs, pill = t["radius"], t["radius_small"], t["pill"]
    glass, hi, line = t["glass"], t["glass_hi"], t["line"]
    text, muted, acc = t["text"], t["muted"], t["accent"]
    top, bot, hot = t["face"], t["face_low"], t["face_hot"]  # a button's face is solid: its words never sit on the gradient
    return f"""
        QMainWindow, QDialog {{ background:{gradient(t)}; }}
        QWidget {{ color:{text}; }}
        QLabel {{ background:transparent; }}
        QLabel#heading {{ color:{t['heading']}; font-size:20px; font-weight:700; }}
        QLabel#muted {{ color:{muted}; }}
        QLabel#closed {{ color:{muted}; font-style:italic; }}
        QLabel#problem {{ color:{t['bad']}; }}
        QLabel#okay {{ color:{t['good']}; }}
        QLabel#crumb {{ color:{muted}; }}
        QLabel#note {{ background:{t['pane']}; border-radius:{rs}px; padding:3px 8px; }}
        QLabel#note[bad="true"] {{ color:{t['bad']}; }}
        QLabel#note[empty="true"] {{ background:transparent; padding:0; }}
        QLabel#now {{ color:{acc}; font-weight:600; }}
        QWidget#bar {{ background:{t['bar']}; border-top:1px solid {line}; }}
        QWidget#detail {{ background:{glass}; border-left:1px solid {line}; }}
        QStatusBar {{ background:{t['bar']}; color:{muted}; border-top:1px solid {line}; }}
        QStatusBar QLabel {{ color:{muted}; }}
        QMenuBar {{ background:transparent; color:{text}; }}
        QMenuBar::item {{ background:transparent; padding:4px 10px; border-radius:{rs}px; }}
        QMenuBar::item:selected {{ background:{hi}; }}
        QMenu {{ background:{t['base_solid']}; color:{text}; border:1px solid {line}; border-radius:{rs}px; padding:4px; }}
        QMenu::item {{ padding:5px 22px 5px 12px; border-radius:{rs - 3}px; }}
        QMenu::item:selected {{ background:{t['sel_solid']}; color:{t['sel_text']}; }}
        QMenu::separator {{ height:1px; background:{line}; margin:4px 8px; }}
        QToolTip {{ background:{t['base_solid']}; color:{text}; border:1px solid {line}; border-radius:{rs - 3}px; padding:4px 6px; }}

        QPushButton, QToolButton {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {top}, stop:1 {bot});
            color:{text}; border:1px solid {line}; border-radius:{pill}px; padding:3px 8px; }}
        QToolButton[popupMode="1"] {{ padding-right:26px; }}
        QToolButton::menu-button {{ border:0; border-left:1px solid {line}; width:14px; background:transparent;
            border-top-right-radius:{pill}px; border-bottom-right-radius:{pill}px; }}
        QPushButton:hover, QToolButton:hover {{ background:{hot}; border-color:{acc}; }}
        QPushButton:pressed, QToolButton:pressed {{ background:{bot}; }}
        QPushButton:disabled, QToolButton:disabled {{ color:{t['placeholder']}; border-color:transparent; background:{t['face_off']}; }}
        QPushButton:focus, QToolButton:focus {{ border:1px solid {acc}; }}
        QPushButton#chip:checked, QToolButton:checked {{ background:{acc}; color:{t['accent_text']}; border-color:{acc}; font-weight:600; }}
        QPushButton#primary {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {t['accent_hi']}, stop:1 {acc});
            color:{t['accent_text']}; font-weight:700; border:0; border-radius:{pill}px; padding:5px 18px; }}
        QPushButton#primary:hover {{ background:{t['accent_hi']}; }}
        QPushButton#primary:disabled {{ background:{t['face_off']}; color:{t['placeholder']}; }}
        QPushButton#joinwarn {{ color:{acc}; font-weight:600; padding:0 8px; border-color:transparent; background:transparent; }}
        QToolButton#launch-image, QToolButton#launch-video {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {t['accent_hi']}, stop:1 {acc});
            color:{t['accent_text']}; border:0; }}
        QToolButton#launch-image:hover, QToolButton#launch-video:hover {{ background:{t['accent_hi']}; }}
        QToolButton#launch-image::menu-button, QToolButton#launch-video::menu-button {{ border-left:1px solid rgba(0,0,0,0.28); }}

        QLineEdit, QComboBox, QTextEdit, QPlainTextEdit {{ background:{t['base']}; color:{text};
            border:1px solid {line}; border-radius:{rs}px; padding:4px 8px; selection-background-color:{t['sel_solid']};
            selection-color:{t['sel_text']}; }}
        QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{ border:1px solid {acc}; }}
        QComboBox::drop-down {{ border:0; width:22px; }}
        QComboBox QAbstractItemView {{ background:{t['base_solid']}; color:{text}; border:1px solid {line};
            selection-background-color:{t['sel_solid']}; selection-color:{t['sel_text']}; }}

        QListWidget, QListView, QTreeView, QTableView, QTableWidget {{ background:{t['base']}; alternate-background-color:{t['alt']};
            color:{text}; border:1px solid {line}; border-radius:{r}px; outline:0; }}
        QListWidget#rail {{ border:0; background:transparent; }}
        QListWidget#thumbs {{ background:{t['thumbs']}; }}
        QListWidget#thumbs::item {{ background:{t['pane']}; border-radius:{rs}px; }}
        QListWidget#thumbs::item:hover {{ background:{hot}; }}
        QListWidget#thumbs::item:selected {{ background:{t['tile_sel']}; color:{t['sel_text']}; }}
        QListWidget::item, QListView::item {{ border-radius:{rs}px; }}
        QListWidget::item:hover, QListView::item:hover {{ background:{hi}; }}
        QListWidget::item:selected, QListView::item:selected, QTreeView::item:selected {{ background:{t['sel']}; color:{t['sel_text']}; }}
        QHeaderView::section {{ background:{glass}; color:{muted}; border:0; border-right:1px solid {line}; padding:4px 6px; }}
        QListView::indicator, QCheckBox::indicator {{ width:14px; height:14px; border:1px solid {muted}; border-radius:4px; background:{t['base']}; }}
        QListView::indicator:checked, QCheckBox::indicator:checked {{ background:{acc}; border-color:{acc}; }}
        QRadioButton::indicator {{ width:14px; height:14px; border:1px solid {muted}; border-radius:8px; background:{t['base']}; }}
        QRadioButton::indicator:checked {{ background:{acc}; border-color:{acc}; }}

        QFrame#banner {{ background:{t['sel']}; border:1px solid {acc}; border-radius:{r}px; }}
        QGroupBox {{ border:1px solid {line}; border-radius:{r}px; margin-top:10px; padding-top:8px; }}
        QGroupBox::title {{ subcontrol-origin:margin; left:12px; padding:0 4px; color:{t['heading']}; }}
        QTabWidget::pane {{ border:0; }}
        QTabBar::tab {{ background:{glass}; color:{muted}; padding:6px 14px; border:0; margin-right:3px;
            border-top-left-radius:{rs}px; border-top-right-radius:{rs}px; }}
        QTabBar::tab:selected {{ background:{t['sel']}; color:{t['sel_text']}; }}
        QSplitter::handle {{ background:transparent; }}
        QScrollBar:vertical {{ background:transparent; width:12px; margin:2px; }}
        QScrollBar::handle:vertical {{ background:{hi}; border-radius:5px; min-height:30px; }}
        QScrollBar:horizontal {{ background:transparent; height:12px; margin:2px; }}
        QScrollBar::handle:horizontal {{ background:{hi}; border-radius:5px; min-width:30px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
        QSlider::groove:horizontal {{ height:5px; background:{line}; border-radius:2px; }}
        QSlider::sub-page:horizontal {{ background:{acc}; border-radius:2px; }}
        QSlider::handle:horizontal {{ background:{t['accent_hi']}; width:14px; margin:-5px 0; border-radius:7px; }}
        QProgressBar {{ background:{t['base']}; border:1px solid {line}; border-radius:{rs - 2}px; color:{text}; text-align:center; font-size:11px; }}
        QProgressBar::chunk {{ background:{acc}; border-radius:{rs - 3}px; }}
    """


def _qcolor(v: str):
    from PySide6.QtGui import QColor
    if v.startswith("rgba"):
        a = [float(x) for x in v[v.index("(") + 1:-1].split(",")]
        return QColor(int(a[0]), int(a[1]), int(a[2]), int(a[3] * 255))
    return QColor(v)


def palette(t: dict):
    from PySide6.QtGui import QPalette
    p = QPalette()
    for role, key in ((QPalette.Window, "base_solid"), (QPalette.Base, "base_solid"), (QPalette.AlternateBase, "base_solid"),
                      (QPalette.Button, "base_solid"), (QPalette.ToolTipBase, "base_solid"), (QPalette.Highlight, "sel_solid")):
        p.setColor(role, _qcolor(t[key]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText, QPalette.ToolTipText):
        p.setColor(role, _qcolor(t["text"]))
    p.setColor(QPalette.HighlightedText, _qcolor(t["sel_text"]))
    p.setColor(QPalette.PlaceholderText, _qcolor(t["placeholder"]))
    return p


def fonts_folder() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


_fonts_loaded = False
_fusion_for = None  # the application Fusion was set on (setting it again replaces the style object the style sheet still uses: a crash)


def load_fonts() -> list[str]:
    """Inter from this program's own files (nothing is installed on the PC). The family names that loaded; once only."""
    global _fonts_loaded
    from PySide6.QtGui import QFontDatabase
    families: list[str] = []
    for f in FONT_FILES:
        i = QFontDatabase.addApplicationFont(os.path.join(fonts_folder(), f))
        if i >= 0:
            families += [x for x in QFontDatabase.applicationFontFamilies(i) if x not in families]
    _fonts_loaded = True
    return families


def apply(app, n=DEFAULT_PRESET, extra: str = "") -> dict:
    """Font, palette and style sheet of the whole application for preset `n`. Safe to call again with another preset: the window colors change live."""
    global _fusion_for, _current
    from PySide6.QtGui import QFont, QFontDatabase
    t = theme(n)
    if not _fonts_loaded:
        load_fonts()
    if app.font().family() != FONT_FAMILY and FONT_FAMILY in QFontDatabase.families():
        app.setFont(QFont(FONT_FAMILY, 9))
    if _fusion_for is not app:
        app.setStyle("Fusion")
        _fusion_for = app
    app.setPalette(palette(t))
    app.setStyleSheet(stylesheet(t) + extra)
    _current = t
    return t


def swatch(n: int, width: int = 96, height: int = 22, ratio_: float = 1.0):
    """A QPixmap of preset `n`'s gradient with its button color as a dot: for the picker in Settings."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen, QPixmap
    t = theme(n)
    pm = QPixmap(round(width * ratio_), round(height * ratio_))
    pm.setDevicePixelRatio(ratio_)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(QPointF(0, 0), QPointF(width, height * 2))
    a, b, c = t["bg"]
    for pos, col in ((0.0, a), (0.55, b), (0.88, c), (1.0, t["corner"])):
        g.setColorAt(pos, QColor(col))
    p.setBrush(QBrush(g))
    p.setPen(QPen(QColor(255, 255, 255, 90), 1))
    p.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 6, 6)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(t["accent"]))
    d = height * 0.5
    p.drawEllipse(QRectF(width - d - 7, (height - d) / 2, d, d))
    p.end()
    return pm
