"""The Sidenote Editor window: one window that is either the grid of all captures (the Library page) or one capture being edited.

Every capture that is opened becomes a page of this window (editor.Editor, as it always was); only one page is shown at a time. The "Library"
button at the top left of an editor page goes back to the grid, and a capture chosen in the grid (or in the strip along the bottom) comes up in
the same window. A page that is left is saved first (the same save as when its window used to be closed), and if it cannot be saved the window stays
where it is, so a switch can never cost edits.
"""
from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QMainWindow, QPushButton, QStackedWidget, QWidget
import safetext

TITLE = "Sidenote Editor"
LIBRARY_BUTTON = "Library"


class EditorShell(QMainWindow):
    """The pages: the library grid (`library`) and one editor for each open capture."""

    page_changed = Signal()

    def __init__(self, icon=None):
        super().__init__()
        self.setWindowTitle(TITLE)
        if icon is not None:
            self.setWindowIcon(icon)
        self.resize(1240, 800)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.library: Optional[QWidget] = None
        self._editors: List[QWidget] = []
        self._buttons = {}
        self._closing = False
        self.stack.currentChanged.connect(lambda _i: self._retitle())
        self.setAcceptDrops(True)  # (pictures and project files dropped anywhere on the window are opened, as they were on the Library window)

    def dragEnterEvent(self, e):
        if self.library is not None and (e.mimeData().hasUrls() or e.mimeData().hasImage()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if self.library is not None:
            self.library.dropEvent(e)

    # ---- the pages ----
    def set_library(self, page: QWidget):
        """The grid of captures: always the first page."""
        self.library = page
        page.setWindowFlags(Qt.Widget)
        self.stack.insertWidget(0, page)
        self.stack.setCurrentWidget(page)

    def editors(self) -> List[QWidget]:
        return list(self._editors)

    def current_editor(self) -> Optional[QWidget]:
        w = self.stack.currentWidget()
        return w if w in self._editors else None

    def showing_library(self) -> bool:
        return self.library is not None and self.stack.currentWidget() is self.library

    def add_editor(self, ed: QWidget, on_library: Optional[Callable] = None, show: bool = True):
        """An editor becomes a page, and is the one shown unless `show` is False (the capture that is shown could not be kept: it stays shown, with its
        edits, and the new one waits in the strip). `on_library` is what its Library button does (default: show the grid)."""
        ed.setWindowFlags(Qt.Widget)
        ed.menuBar().setCornerWidget(self._library_button(ed, on_library), Qt.TopLeftCorner)
        self._editors.append(ed)
        self.stack.addWidget(ed)
        canvas = getattr(ed, "canvas", None)
        if canvas is not None and hasattr(canvas, "changed"):
            canvas.changed.connect(self._retitle)  # the title follows the words: a redaction can remove them while the page stays
        ed.closed.connect(self._editor_closed)
        if show:
            self.show_editor(ed, save_current=False)
        else:
            import heavywork

            heavywork.set_window(self.current_editor())  # (the new editor made itself the window a slow change's Cancel box belongs to: the shown one is)
            self.page_changed.emit()

    def _library_button(self, ed, on_library) -> QPushButton:
        b = QPushButton(LIBRARY_BUTTON)
        b.setObjectName("libraryButton")
        b.setToolTip(safetext.plain("All the captures: choose one to edit"))
        b.setFlat(True)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _=False: (on_library or self.show_library_page)())
        self._buttons[ed] = b
        return b

    def _editor_closed(self, ed):
        if ed in self._editors:
            self._editors.remove(ed)
        self._buttons.pop(ed, None)
        was_shown = self.stack.currentWidget() is ed
        self.stack.removeWidget(ed)
        if was_shown and self.library is not None:  # the capture that was being edited is closed: back to the grid (not to another capture)
            self.stack.setCurrentWidget(self.library)
        self._retitle()
        self.page_changed.emit()

    def leave_current(self) -> bool:
        """Keeps what the shown capture holds before another page is shown. False (and the page stays) when it could not be kept."""
        ed = self.current_editor()
        if ed is None:
            return True
        ed.canvas.finish_text()
        if (ed._dirty or _lacks_redaction(ed)) and not ed.save_library():
            ed.status.showMessage("This capture could not be kept (" + str(ed.save_error) + "), so it is still open here.", 12000)
            return False
        return True

    def show_editor(self, ed: QWidget, save_current: bool = True) -> bool:
        if ed is self.stack.currentWidget():
            return True
        if save_current and not self.leave_current():
            return False
        self.stack.setCurrentWidget(ed)
        ed.waiting = False
        import heavywork

        heavywork.set_window(ed)  # (a slow change's Cancel window belongs to the capture that is shown)
        self.page_changed.emit()
        return True

    def show_library_page(self) -> bool:
        if self.library is None:
            return False
        if self.stack.currentWidget() is self.library:
            return True
        if not self.leave_current():
            return False
        self.stack.setCurrentWidget(self.library)
        self.page_changed.emit()
        return True

    def _retitle(self):
        ed = self.current_editor()
        name = (ed.canvas.doc.title or "").strip() if ed is not None else ""
        self.setWindowTitle(TITLE + (": " + name if name else ""))

    def retitle(self):
        self._retitle()

    # ---- closing ----
    def closeEvent(self, e):
        """Closing the window closes every open capture (each one is kept as it always was, and may ask), then the window goes; one that wants
        to stay open keeps the window."""
        if self._closing:
            e.ignore()
            return
        self._closing = True
        try:
            for ed in list(self._editors):
                if not ed._closing:
                    ed.close()
            if self._editors:
                e.ignore()
                return
        finally:
            self._closing = False
        if self.library is not None:
            self.stack.setCurrentWidget(self.library)
        super().closeEvent(e)


def _lacks_redaction(ed) -> bool:
    import store

    return bool(store.lacks_redaction(ed.canvas.doc))
