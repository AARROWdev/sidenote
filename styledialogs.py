"""The themes window: palettes of 4 to 8 colors, the styles made from them, and theme files to share."""
from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

import store
import styles
from safetext import plain
import safetext


class ThemeDialog(QDialog):
    """Make a theme from a palette, choose which one is in use, delete, export and import. Every change is kept at once."""

    def __init__(self, parent=None, ask_color: Optional[Callable[[str], str]] = None):
        super().__init__(parent)
        self.setWindowTitle("Themes")
        self.ask_color = ask_color or self._dialog_color
        self.colors: List[str] = ["#d9480f", "#1971c2", "#2f9e44", "#f08c00"]
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(safetext.plain("A theme is a palette of 4 to 8 colors. Sidenote makes a set of styles for every tool from it, and shows\nthe colors in the editor while the theme is in use.")))
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self.use())
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, slot in (("Use", self.use), ("Stop using themes", self.stop), ("Delete", self.delete), ("Export…", self.export), ("Import…", self.import_file)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(QLabel(safetext.plain("New theme from colors (click a color to change it):")))
        self.swatches = QWidget()
        self.sw_lay = QHBoxLayout(self.swatches)
        self.sw_lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.swatches)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of the theme")
        self.name.setMaxLength(styles.MAX_NAME)
        lay.addWidget(self.name)
        row2 = QHBoxLayout()
        for text, slot in (("Add a color", self.add_color), ("Take a color away", self.drop_color), ("Make the theme", self.make)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=slot: s())
            row2.addWidget(b)
        lay.addLayout(row2)
        self.info = QLabel(safetext.plain(""))
        lay.addWidget(self.info)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close)
        self.buttons: List[QPushButton] = []
        self._swatches()
        self.reload()

    # ---- the palette being built ----
    def _swatches(self):
        for b in self.buttons:
            b.deleteLater()
        self.buttons = []
        for i, c in enumerate(self.colors):
            b = QPushButton()
            b.setFixedSize(34, 26)
            b.setStyleSheet(f"background:{c};border:1px solid #555;border-radius:3px;")
            b.clicked.connect(lambda _=False, n=i: self.change_color(n))
            self.sw_lay.addWidget(b)
            self.buttons.append(b)

    def _dialog_color(self, current: str) -> str:
        c = QColorDialog.getColor(QColor(current), self, "Theme color")
        return c.name() if c.isValid() else ""

    def change_color(self, n: int):
        c = self.ask_color(self.colors[n])
        if c:
            self.colors[n] = c.lower()
            self._swatches()

    def add_color(self):
        if len(self.colors) < styles.MAX_COLORS:
            self.colors.append("#868e96")
            self._swatches()

    def drop_color(self):
        if len(self.colors) > styles.MIN_COLORS:
            self.colors.pop()
            self._swatches()

    def make(self):
        t = styles.make_theme(self.name.text(), self.colors)
        if t is None:
            self.info.setText("Give the theme a name (4 to 8 different colors are needed).")
            return
        lib = store.load_styles()
        if not styles.add_theme(lib, t):
            self.info.setText(f"There can be at most {styles.MAX_THEMES} themes: delete one first.")
            return
        lib["active"] = t["name"]
        store.save_styles(lib)
        self.info.setText(f"Theme “{t['name']}” made and in use.")
        self.reload()

    # ---- the saved themes ----
    def reload(self):
        lib = store.load_styles()
        self.list.clear()
        for t in lib["themes"]:
            it = QListWidgetItem(t["name"] + ("   (in use)" if t["name"] == lib["active"] else "") + "    " + " ".join(t["colors"]))
            it.setData(256, t["name"])
            self.list.addItem(it)

    def _chosen(self) -> str:
        it = self.list.currentItem()
        return it.data(256) if it else ""

    def use(self):
        name = self._chosen()
        if name:
            lib = store.load_styles()
            lib["active"] = name
            store.save_styles(lib)
            self.reload()

    def stop(self):
        lib = store.load_styles()
        lib["active"] = ""
        store.save_styles(lib)
        self.reload()

    def delete(self):
        name = self._chosen()
        if name:
            lib = store.load_styles()
            styles.remove_theme(lib, name)
            store.save_styles(lib)
            self.reload()

    def export(self):
        name = self._chosen()
        t = next((t for t in store.load_styles()["themes"] if t["name"] == name), None)
        if t is None:
            self.info.setText("Choose a theme to export.")
            return
        import export as _export
        path, _ = QFileDialog.getSaveFileName(self, "Export theme", _export.safe_name(name) + ".sidenote-theme.json", "Theme (*.json)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:  # (colors and style numbers only: no picture is involved)
                    f.write(styles.export_theme(t))
                self.info.setText("Exported " + path)
            except OSError as e:
                safetext.plain_message(self, QMessageBox.Warning, "Sidenote", str(e))

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import theme", "", "Theme (*.json)")
        if not path:
            return
        if store.is_network(path):
            self.info.setText("Sidenote does not open files on other computers. Copy the file to this computer first.")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read(styles.MAX_FILE + 1)
        except (OSError, UnicodeDecodeError) as e:
            self.info.setText("That file could not be read: " + str(e))
            return
        try:
            t, why = styles.import_theme(text)
        except Exception as e:  # whatever a file provokes: a message, never an uncaught error
            t, why = None, "That is not a theme file."
        if t is None:
            self.info.setText(why)
            return
        lib = store.load_styles()
        if not styles.add_theme(lib, t):
            self.info.setText(f"There can be at most {styles.MAX_THEMES} themes: delete one first.")
            return
        store.save_styles(lib)
        self.info.setText(plain(f"Imported “{t['name']}”."))
        self.reload()
