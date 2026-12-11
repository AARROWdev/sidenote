"""Reads what is really drawn: for every widget with words in a window, the ground each letter sits on (the window drawn again with that widget's words
taken out) against the letter color the widget really has. Used by the tests of the look (tests\\test_look.py)."""
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QAbstractButton, QApplication, QGroupBox, QLabel, QPushButton, QToolButton, QWidget

import skin

WORDS = (QLabel, QAbstractButton, QGroupBox)


def _hex(c):
    return "#%02x%02x%02x" % (c.red(), c.green(), c.blue())


def _words(w) -> str:
    return w.title() if isinstance(w, QGroupBox) else w.text() if hasattr(w, "text") else ""


def _own_colors(w) -> bool:
    """Words with a color pair of their own that a style sheet gives for a state the palette does not show (the accent buttons, the chosen tool, a
    badge with its own colors): their pair is held by the report (`skin.contrast_report`: button text on the accent) and not read from the pixels."""
    name = w.objectName()
    return (name.startswith(("launch", "bbAction")) or name == "primary" or (isinstance(w, (QToolButton, QPushButton)) and w.isCheckable() and w.isChecked())
            or "background" in w.styleSheet())


def _has_icon(w) -> bool:
    return isinstance(w, QAbstractButton) and not w.icon().isNull()


def _set_words(w, text: str):
    """The words of a widget changed without anything else about it (a Note's setText would also change its panel)."""
    if isinstance(w, QGroupBox):
        w.setTitle(text)
    elif isinstance(w, QLabel):
        QLabel.setText(w, text)
    else:
        QAbstractButton.setText(w, text)


def letter_color(w) -> str:
    """The color the widget's letters are drawn in, as the look gave it (its own palette, which a style sheet's `color` sets, for the state it is in)."""
    group = QPalette.Active if w.isEnabled() else QPalette.Disabled
    return _hex(w.palette().color(group, w.foregroundRole()))


def unreadable(win: QWidget, t: dict = None, need: float = 4.5, need_off: float = 3.0, only=None):
    """[(ratio, class, words)] for each widget whose letters sit on a ground they do not reach `need` on (a disabled widget `need_off`: WCAG does not
    ask for more). The ground is what is drawn under the letters: the window drawn again with that widget's words taken out (its size held, so nothing
    moves). `only`: just these widgets. `win` is shown and left shown."""
    app = QApplication.instance()
    win.show()
    app.processEvents()
    img = win.grab().toImage()
    mine = [w for w in win.findChildren(QWidget) if isinstance(w, WORDS) and w.isVisible() and _words(w).strip() and (only is None or w in only)
            and not _own_colors(w)]
    kept = [(w, _words(w), w.minimumSize(), w.maximumSize(), w.size()) for w in mine]
    for w, _text, _mn, _mx, size in kept:
        w.setFixedSize(size)
    sheets = {id(w): w.styleSheet() for w in mine}
    for w in mine:
        if _has_icon(w):  # (a button with a picture keeps its words' room: the picture would move to the middle without them)
            w.setStyleSheet(sheets[id(w)] + chr(10) + "color: transparent;")
        else:
            _set_words(w, "")
    app.processEvents()
    clear = win.grab().toImage()
    for w, text, mn, mx, _size in kept:
        if _has_icon(w):
            w.setStyleSheet(sheets[id(w)])
        else:
            _set_words(w, text)
        w.setMinimumSize(mn)
        w.setMaximumSize(mx)
    app.processEvents()
    dpr = img.devicePixelRatio()
    out = []
    for w in mine:
        fg = letter_color(w)
        r = w.rect()
        tl = w.mapTo(win, r.topLeft())
        worst = 99.0
        for y in range(round(tl.y() * dpr), round((tl.y() + r.height()) * dpr)):
            for x in range(round(tl.x() * dpr), round((tl.x() + r.width()) * dpr)):
                if x >= img.width() or y >= img.height():
                    continue
                if img.pixel(x, y) != clear.pixel(x, y):  # a pixel the letters touch (the soft edge too: the ratio is against the ground, not the pixel)
                    worst = min(worst, skin.ratio(fg, _hex(clear.pixelColor(x, y))))
        if worst < (need if w.isEnabled() else need_off):
            out.append((round(worst, 2), type(w).__name__, _words(w)[:40]))
    return sorted(out)
