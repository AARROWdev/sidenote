"""The window where capture presets are made and changed."""
from __future__ import annotations

import copy
import os
from typing import List

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

import hotkeys
import presets
import store
from notelabel import Note
from safetext import plain_message
import safetext


MAX_SHOWN_PROBLEMS = 6  # (with sixty presets there can be sixty problems: the note shows the first few and says how many more)


class PresetsDialog(QDialog):
    """A list of presets on the left, the chosen one's settings on the right. `taken` are the hotkeys the other actions already use."""

    def __init__(self, items: List[dict], taken: List[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Capture presets")
        self.resize(640, 420)
        self.items = [copy.deepcopy(p) for p in presets.clean_list(items)]
        self.taken = list(taken)
        self._loading = False
        # the file dialogs and questions (tests give their own)
        self.ask_save = lambda suggested: QFileDialog.getSaveFileName(self, "Export presets", suggested, presets.FILE_FILTER)[0]
        self.ask_open = lambda: QFileDialog.getOpenFileName(self, "Import presets", "", presets.FILE_FILTER + ";;All files (*)")[0]
        self.confirm = lambda text: plain_message(self, QMessageBox.Question, "Sidenote", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes
        self.tell = lambda text: plain_message(self, QMessageBox.Information, "Sidenote", text)
        outer = QVBoxLayout(self)
        outer.addWidget(QLabel(safetext.plain("A preset takes a picture its own way and sends it where you say, with one key press.")))
        row = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(180)
        self.list.currentRowChanged.connect(self._show)
        left.addWidget(self.list, 1)
        self.add_btn = QPushButton("Add")
        self.add_btn.clicked.connect(self.add)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self.remove)
        left.addWidget(self.add_btn)
        left.addWidget(self.remove_btn)
        self.export_all_btn = QPushButton("Export all…")
        self.export_all_btn.clicked.connect(lambda _=False: self.export_presets())
        self.export_one_btn = QPushButton("Export this one…")
        self.export_one_btn.clicked.connect(lambda _=False: self.export_presets(True))
        self.import_btn = QPushButton("Import…")
        self.import_btn.clicked.connect(lambda _=False: self.import_presets())
        for b in (self.export_all_btn, self.export_one_btn, self.import_btn):
            left.addWidget(b)
        row.addLayout(left)
        right = QWidget()
        form = QFormLayout(right)
        self.name = QLineEdit()
        self.name.setMaxLength(presets.MAX_NAME)
        self.mode = QComboBox()
        for key, label in presets.MODES:
            self.mode.addItem(label, key)
        self.delay = QSpinBox()
        self.delay.setRange(0, 30)
        self.delay.setSuffix(" seconds")
        self.output = QComboBox()
        for key, label in presets.OUTPUTS:
            self.output.addItem(label, key)
        self.hotkey = QLineEdit()
        self.hotkey.setPlaceholderText("for example Ctrl+Shift+1")
        self.hotkey.setMaxLength(40)
        self.note = Note("")  # (a glass panel from the look, a color for a problem: the glow can be behind it at the bottom of the window)
        form.addRow("Name", self.name)
        form.addRow("Take", self.mode)
        form.addRow("Wait before capturing", self.delay)
        self.effects = {}
        for key, (label, _p) in presets.EFFECT_CHOICES.items():
            box = QCheckBox(label)
            self.effects[key] = box
            form.addRow(box)
        form.addRow("Then", self.output)
        form.addRow("Hotkey", self.hotkey)
        form.addRow(self.note)
        row.addWidget(right, 1)
        outer.addLayout(row, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)
        for w in (self.name, self.hotkey):
            w.textChanged.connect(lambda _t: self._edited())
        for w in (self.mode, self.output):
            w.currentIndexChanged.connect(lambda _i: self._edited())
        self.delay.valueChanged.connect(lambda _v: self._edited())
        for b in self.effects.values():
            b.toggled.connect(lambda _c: self._edited())
        self._refill(0)

    # ---- the list ----
    def _refill(self, select: int):
        self._loading = True
        self.list.clear()
        for p in self.items:
            self.list.addItem(p["name"] + ("  [" + p["hotkey"] + "]" if p["hotkey"] else ""))
        self._loading = False
        if self.items:
            self.list.setCurrentRow(min(max(select, 0), len(self.items) - 1))
        self._show(self.list.currentRow())
        self.add_btn.setEnabled(len(self.items) < presets.MAX_PRESETS)
        self.export_all_btn.setEnabled(bool(self.items))

    def add(self):
        if len(self.items) < presets.MAX_PRESETS:
            self.items.append(presets.blank(len(self.items) + 1))
            self._refill(len(self.items) - 1)

    def remove(self):
        n = self.list.currentRow()
        if 0 <= n < len(self.items):
            del self.items[n]
            self._refill(n)

    def _show(self, n: int):
        on = 0 <= n < len(self.items)
        for w in (self.name, self.mode, self.delay, self.output, self.hotkey, *self.effects.values()):
            w.setEnabled(on)
        self.remove_btn.setEnabled(on)
        self.export_one_btn.setEnabled(on)
        if not on:
            self.note.say("There are no presets yet. Press Add.")
            return
        p = self.items[n]
        self._loading = True
        self.name.setText(p["name"])
        self.mode.setCurrentIndex(self.mode.findData(p["mode"]))
        self.delay.setValue(p["delay"])
        self.output.setCurrentIndex(self.output.findData(p["output"]))
        self.hotkey.setText(p["hotkey"])
        for key, box in self.effects.items():
            box.setChecked(key in p["effects"])
        self._loading = False
        self._check()

    def _edited(self):
        n = self.list.currentRow()
        if self._loading or not (0 <= n < len(self.items)):
            return
        p = self.items[n]
        p["name"] = " ".join(self.name.text().split()) or "Preset"
        p["mode"] = self.mode.currentData()
        p["delay"] = self.delay.value()
        p["output"] = self.output.currentData()
        p["hotkey"] = self.hotkey.text().strip()
        p["effects"] = [k for k, b in self.effects.items() if b.isChecked()]
        item = self.list.item(n)
        if item is not None:
            item.setText(p["name"] + ("  [" + p["hotkey"] + "]" if p["hotkey"] else ""))
        self._check()

    # ---- preset files ----
    def export_presets(self, selected_only: bool = False) -> bool:
        """The presets (all, or the one chosen) written to a .sidepresets file the person names. True when a file was written."""
        n = self.list.currentRow()
        items = [self.items[n]] if selected_only and 0 <= n < len(self.items) else self.items
        if not items:
            self.tell("There are no presets to export.")
            return False
        stem = "".join("-" if (c in '/\\:*?"<>|' or ord(c) < 32) else c for c in (items[0]["name"] if selected_only else "Sidenote presets")).strip(" .") or "Sidenote presets"
        suggested = stem + presets.FILE_EXT  # (a name may hold characters a file name cannot)
        path = self.ask_save(suggested)
        if not path:
            return False
        if not path.lower().endswith(presets.FILE_EXT):
            path += presets.FILE_EXT
            if os.path.exists(path) and not self.confirm(f"{os.path.basename(path)} already exists. Replace it?"):  # (the dialog asked about the name without the ending)
                return False
        temp = path + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8", newline="\n") as f:
                f.write(presets.export_text(items))
            os.replace(temp, path)
        except OSError as e:
            try:
                os.remove(temp)
            except OSError:
                pass
            self.tell(f"The presets could not be saved: {e}")
            return False
        self.note.say(f"{len(items)} preset(s) saved in {path}.")
        return True

    def import_presets(self) -> bool:
        """Presets read from a .sidepresets file are added after the ones here (the file is not trusted: see presets.read_file and presets.merge). The person
        is told what will be added first. True when some were added (they are kept when this window is accepted, like any other change)."""
        path = self.ask_open()
        if not path:
            return False
        if store.is_network(path):  # a preset file on another computer is not read (nothing of Sidenote goes over a network)
            self.tell("Choose a preset file on this computer: Sidenote does not read one from a network share.")
            return False
        try:
            with open(path, "rb") as f:  # (at most one byte more than the limit is read, however big the file is)
                got = presets.read_file(f.read(presets.MAX_FILE_BYTES + 1))
        except presets.FileError as e:
            self.tell(str(e))
            return False
        except OSError as e:
            self.tell(f"That file could not be read: {e}")
            return False
        result = presets.merge(self.items, got["presets"], self.taken)
        text = presets.describe_merge(result, got["skipped"], got["fixed"])
        if not result["added"]:
            self.tell(text or "There are no presets in that file.")
            return False
        if not self.confirm(text + "\n\nAdd them?"):
            return False
        first = len(self.items)
        self.items.extend(result["added"])
        self._refill(first)
        return True

    # ---- checking ----
    def problems(self) -> List[str]:
        """What is wrong with the presets as they stand (empty when they can be kept)."""
        bad = []
        seen = list(self.taken)
        for p in self.items:
            spec = p["hotkey"]
            if not spec:
                continue
            try:
                hotkeys.parse(spec)
            except hotkeys.HotkeyError as e:
                bad.append(f"{p['name']}: {e}")
                continue
            if any(hotkeys.same(spec, s) for s in seen if s):
                bad.append(f"{p['name']}: {spec} is already used by another action or preset.")
            seen.append(spec)
        return bad

    def _check(self):
        bad = self.problems()
        shown = bad[:MAX_SHOWN_PROBLEMS] + ([f"…and {len(bad) - MAX_SHOWN_PROBLEMS} more."] if len(bad) > MAX_SHOWN_PROBLEMS else [])
        self.note.say("\n".join(shown), True)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not bad)

    def result_presets(self) -> List[dict]:
        return presets.clean_list(self.items)
