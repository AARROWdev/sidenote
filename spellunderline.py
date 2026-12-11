"""Red wavy underlines under misspelled words in the boxes people type in (text marks, callouts, pin notes), and a right-click menu over a wrong word that offers
Windows' own suggestions and "Ignore". Spell checking never gets in the way of typing: a checker that fails or is missing just means no underlines.

The checker is asked for the text of one paragraph at a time, on the window's own thread (a call to Windows' local checker takes well under a millisecond a word).
Nothing is changed in the text unless the person picks a suggestion.
"""
from __future__ import annotations

import weakref
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QMenu, QPlainTextEdit

import spellcheck

ENABLED = True  # the person's setting ("Underline misspelled words"): the Controller sets it from the settings and when they change (through set_spellcheck)
_live: "weakref.WeakSet" = weakref.WeakSet()  # every highlighter that is alive: a change of the setting reaches the boxes that are open


def set_spellcheck(on: bool) -> None:
    """The one place the setting is changed: the underlines of every open box come or go at once (not at the next key), and a checker that could not be
    started is tried again when the person switches the setting on."""
    global ENABLED
    ENABLED = bool(on)
    if ENABLED:
        spellcheck.forget_failure()
    for hl in list(_live):
        try:
            hl.rehighlight()
        except RuntimeError:  # (its box is already gone)
            pass


def _format() -> QTextCharFormat:
    f = QTextCharFormat()
    f.setUnderlineStyle(QTextCharFormat.SpellCheckUnderline)
    f.setUnderlineColor(QColor("#e53935"))
    return f


class SpellHighlighter(QSyntaxHighlighter):
    """Underlines the misspelled words of a text document as it changes. `get_checker()` gives the checker to use (None for none)."""

    def __init__(self, document, get_checker: Callable[[], Optional["spellcheck.Checker"]]):
        self._get_checker = get_checker
        self._enabled = True
        self._fmt = _format()
        super().__init__(document)
        _live.add(self)

    def enabled(self) -> bool:
        return self._enabled and ENABLED

    def set_enabled(self, on: bool):
        self._enabled = bool(on)
        self.rehighlight()

    def _issues(self, text: str):
        if not self.enabled() or not text.strip():
            return []
        try:
            checker = self._get_checker()
            return checker.check(text) if checker is not None else []
        except Exception:
            return []  # (spell checking must never get in the way of typing)

    def highlightBlock(self, text: str):
        for issue in self._issues(text):
            self.setFormat(issue.start, issue.length, self._fmt)

    def wrong_words(self) -> List[str]:
        """The words that are underlined now, in order (for tests and for a count)."""
        out: List[str] = []
        block = self.document().begin()
        while block.isValid():
            out += [i.word for i in self._issues(block.text())]
            block = block.next()
        return out

    def underlined(self) -> List[Tuple[int, int]]:
        """(start, length) of each underlined word within its paragraph, in order."""
        out: List[Tuple[int, int]] = []
        block = self.document().begin()
        while block.isValid():
            out += [(i.start, i.length) for i in self._issues(block.text())]
            block = block.next()
        return out


def show_menu(menu: QMenu, where) -> None:
    """Shows the menu at a point on the screen and waits for the choice (one place, so a test can stand in for the person)."""
    menu.exec(where)


def attach(edit: QPlainTextEdit, get_checker: Callable[[], Optional["spellcheck.Checker"]]) -> SpellHighlighter:
    """Underlines the box's misspelled words and gives it the suggestions menu on right-click (the usual menu is still there under it)."""
    hl = SpellHighlighter(edit.document(), get_checker)
    edit._spell = hl  # (kept alive with the box)
    edit.setContextMenuPolicy(Qt.CustomContextMenu)

    def menu_at(point):
        std = edit.createStandardContextMenu()
        try:
            checker = get_checker() if hl.enabled() else None
            cur = edit.cursorForPosition(point)
            extra = suggestions_menu(edit, cur.position(), checker) if checker is not None else None
        except Exception:
            extra = None
        if extra is not None:
            first = std.actions()[0] if std.actions() else None
            for a in extra.actions():
                a.setParent(std)
                std.insertAction(first, a)
            std.insertSeparator(first)
            edit._spell_menu = extra
        show_menu(std, edit.viewport().mapToGlobal(point))  # (the point is in the viewport's coordinates: the box's own frame is not part of it)
        std.deleteLater()

    edit.customContextMenuRequested.connect(menu_at)
    return hl


def _word_at(edit: QPlainTextEdit, pos: int, checker) -> Optional[Tuple["spellcheck.Issue", QTextCursor]]:
    block = edit.document().findBlock(pos)
    if not block.isValid():
        return None
    at = pos - block.position()
    for issue in checker.check(block.text()):
        if issue.start <= at <= issue.end:
            cur = QTextCursor(edit.document())
            cur.setPosition(block.position() + issue.start)
            cur.setPosition(block.position() + issue.end, QTextCursor.KeepAnchor)
            return issue, cur
    return None


def suggestions_menu(edit: QPlainTextEdit, pos: int, checker) -> Optional[QMenu]:
    """A menu for the wrong word at document position `pos`: one entry per suggestion (choosing it replaces the word) and Ignore (the word is not underlined
    again). None when there is no wrong word there."""
    if checker is None:
        return None
    found = _word_at(edit, pos, checker)
    if found is None:
        return None
    issue, cursor = found
    menu = QMenu(edit)
    options = [issue.replacement] if issue.action == "replace" and issue.replacement else checker.suggest(issue.word)
    if not options:
        none = QAction("(no suggestions)", menu)
        none.setEnabled(False)
        menu.addAction(none)
    for word in options:
        act = QAction(word, menu)

        def choose(_checked=False, w=word, c=QTextCursor(cursor)):
            c.insertText(w)  # (one undo step in the box)

        act.triggered.connect(choose)
        menu.addAction(act)
    menu.addSeparator()
    ignore = QAction("Ignore", menu)

    def skip(_checked=False, w=issue.word):
        checker.ignore(w)
        hl = getattr(edit, "_spell", None)
        if hl is not None:
            hl.rehighlight()

    ignore.triggered.connect(skip)
    menu.addAction(ignore)
    return menu
