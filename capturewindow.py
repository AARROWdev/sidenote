"""The capture window, in the Bluebird look: the main way to start a capture.

A left rail of three big tabs (Everything, Image, Video), the Selection dropdown with a settings gear, an Effects dropdown, the toggles (open the editor,
copy to the clipboard, show the pointer) and the wait before capturing, ONE big round CAPTURE button with the hotkey printed under it, and a footer with the presets
on the left and the captures on the right. Every way of capturing and every hotkey is the program's own: this window only chooses and starts them (through
Controller.start, like the hotkeys and the tray).
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QToolButton, QVBoxLayout, QWidget

import bluebird_style as bb
import presets
import store
from glowframe import GlowFrame
import safetext

# what a way is called in the lists (the program's own words), and what the window can offer for it
WAY_LABELS = {"region": "Area", "screen": "Whole screen", "window": "A window", "scroll": "Scrolling window", "hscroll": "Scroll sideways",
              "panorama": "As I scroll", "text": "Grab text from the screen", "record": "Record the screen", "recordwin": "Record a window", "recordcam": "Record the camera", "steps": "Record steps as I click",
              "repeat": "The same as last time",
              "multiarea": "Several areas",
              "menu": "A menu", "scanner": "From a scanner or camera…",
              "freehand": "Freehand shape",
              "scroll2d": "Scroll both ways"}
WAY_LABELS.update({"scheduled": "At a set time…", "interval": "Every few seconds…"})  #
# way -> (the toggles that open the editor / copy apply, the setting the pointer toggle is, the setting the wait is, effects)
CAPS = {"region": (True, "capture_cursor", "delay_seconds", True), "screen": (True, "capture_cursor", "delay_seconds", True),
        "window": (True, "capture_cursor", "delay_seconds", True), "scroll": (True, None, "delay_seconds", True),
        "hscroll": (True, None, "delay_seconds", True), "panorama": (True, None, "delay_seconds", True),
        "text": (False, None, "delay_seconds", False), "repeat": (True, "capture_cursor", "delay_seconds", True),
        "record": (False, "record_pointer", "record_countdown", False), "recordwin": (False, "record_pointer", "record_countdown", False), "recordcam": (False, None, "record_countdown", False), "steps": (False, None, None, False),
        "multiarea": (True, None, "delay_seconds", True),
        "menu": (True, None, "delay_seconds", True),
        "freehand": (True, None, "delay_seconds", True),
        "scanner": (True, None, None, False),
        "scroll2d": (True, None, "delay_seconds", True)}
CAPS.update({"scheduled": (True, "capture_cursor", None, True), "interval": (False, "capture_cursor", None, True)})  #
TABS = (("all", "Everything", "all"), ("image", "Image", "image"), ("video", "Video", "video"))
WAITS = {"delay_seconds": (0, 1, 2, 3, 5, 10, 15, 30), "record_countdown": (0, 3, 5)}
# the lists of the three tabs ("The same as last time" is offered here, not in the Library's two buttons)
IMAGE_WAYS = store.IMAGE_LAUNCH + ("repeat",)
VIDEO_WAYS = store.VIDEO_LAUNCH
ALL_WAYS = (IMAGE_WAYS, VIDEO_WAYS)
MEMORY = {"image": "launcher_image_mode", "video": "launcher_video_mode", "all": "capture_all_mode"}


def wait_text(seconds: int) -> str:
    return "Off" if not seconds else f"{seconds} second" + ("" if seconds == 1 else "s")


class CaptureWindow(QWidget):
    def __init__(self, ctl):
        super().__init__(None, Qt.Window)
        self.ctl = ctl
        self.setWindowTitle("Sidenote: capture")
        from app import app_icon  # (the program's own icon)

        self.setWindowIcon(app_icon())
        self._fit_to_screen()
        self._loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QWidget()
        header.setObjectName("bbHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 10, 18, 10)
        title = QLabel(safetext.plain("Sidenote"))
        hl.addWidget(title)
        hl.addStretch(1)
        outer.addWidget(header)
        body = QHBoxLayout()
        body.setSpacing(0)
        rail = QWidget()
        rail.setObjectName("bbRail")
        rail.setFixedWidth(112)
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.tabs = {}
        for key, text, icon in TABS:
            t = bb.RailTab(text, icon)
            t.setObjectName("tab-" + key)
            t.toggled.connect(lambda on, k=key: on and self._tab_chosen(k))
            rl.addWidget(t)
            self.tabs[key] = t
        rl.addStretch(1)
        body.addWidget(rail)
        panel = GlowFrame(radius=64)  # (the glow is in the empty corner under the action block: it ends before the hotkey's words)
        panel.setObjectName("bbPanel")
        pl = QHBoxLayout(panel)
        pl.setContentsMargins(20, 18, 20, 14)
        pl.setSpacing(20)  # (the three columns need 760 px or less: that is what an 800 px screen leaves)
        pl.addLayout(self._choices(), 5)
        pl.addLayout(self._switches(), 4)
        self.action = bb.ActionBlock("CAPTURE")
        self.action.button.clicked.connect(self.capture)
        pl.addWidget(self.action, 3, Qt.AlignVCenter)
        body.addWidget(panel, 1)
        outer.addLayout(body, 1)
        outer.addWidget(self._footer())
        bb.apply(self)
        self.load()
        self._fresh = True  # (the first showEvent need not load again)

    def restyle(self):
        """The look changed (Settings > Look): the colors, the font and the drawn icons are made again for the new palette."""
        bb.apply(self)
        self.gear.setIcon(bb.icon("gear", 26))
        self.presets_button.setIcon(bb.icon("presets", 24))
        self.captures_button.setIcon(bb.icon("editor", 24))
        for w in self.findChildren(QWidget):
            w.update()

    def _fit_to_screen(self):
        """920 x 400 logical px, or what the screen's free area allows (the layout itself needs about 860 x 380)."""
        screen = QGuiApplication.primaryScreen()
        free = screen.availableGeometry() if screen else None
        w, h = (min(920, free.width() - 40), min(400, free.height() - 40)) if free else (920, 400)
        self.setMinimumSize(min(880, w), min(380, h))
        self.resize(w, h)

    # ---- the three columns ----
    def _choices(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(12)
        self.selection = bb.Combo()
        self.selection.setObjectName("selection")
        self.selection.setAccessibleName("Selection")
        self.selection.currentIndexChanged.connect(self._way_chosen)
        self.gear = QToolButton()
        self.gear.setObjectName("bbQuiet")
        self.gear.setIcon(bb.icon("gear", 26))
        self.gear.setIconSize(QSize(26, 26))
        self.gear.setFixedSize(bb.TARGET, bb.TARGET)
        self.gear.setToolTip(safetext.plain("Settings"))
        self.gear.setAccessibleName("Settings")
        self.gear.clicked.connect(self._settings)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.selection, 1)
        row.addWidget(self.gear)
        sel = QWidget()
        sel.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        col.addWidget(bb.field("Selection", sel, buddy=self.selection))
        self.effects = bb.Combo()
        self.effects.setObjectName("effects")
        self.effects.setAccessibleName("Effects")
        self.effects.addItem("None", "")
        for key, (label, _s) in presets.EFFECT_CHOICES.items():
            self.effects.addItem(label, key)
        self.effects.currentIndexChanged.connect(self._effects_chosen)
        col.addWidget(bb.field("Effects", self.effects))
        col.addStretch(1)
        return col

    def _switches(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(10)
        self.toggles = {}
        for key, text, setting in (("editor", "Open in the editor", "open_editor_after_capture"), ("copy", "Copy to clipboard", "copy_after_capture"),
                                   ("cursor", "Show the pointer", None)):
            row = QHBoxLayout()
            lab = QLabel(safetext.plain(text))
            t = bb.Toggle(text)
            t.setObjectName("toggle-" + key)
            t.toggled.connect(lambda on, k=key: self._toggled(k, on))
            row.addWidget(lab, 1)
            row.addWidget(t)
            holder = QWidget()
            holder.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            holder.setMinimumHeight(bb.TARGET)
            col.addWidget(holder)
            self.toggles[key] = t
            setattr(self, "label_" + key, lab)
        row = QVBoxLayout()  # (the name above its button, as the Selection is: beside it there was room for three short lines at the window's narrowest)
        row.setSpacing(4)
        label = QLabel(safetext.plain("Wait before capturing"))
        label.setWordWrap(True)  # (two lines rather than cut when the window is at its narrowest)
        row.addWidget(label)
        self.wait = bb.MenuButton()
        self.wait.setObjectName("bbQuiet")
        self.wait.setPopupMode(QToolButton.InstantPopup)
        self.wait.setMenu(QMenu(self.wait))
        self.wait.setMinimumSize(112, bb.TARGET)  # (wide enough for the longest answer, "10 seconds  ›": the columns do not move when it changes)
        self.wait.setAccessibleName("Wait before capturing")
        self.wait.setStyleSheet("font-weight:700;")
        row.addWidget(self.wait, 0, Qt.AlignLeft)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        col.addWidget(holder)
        col.addStretch(1)
        return col

    def _footer(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("bbFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(14, 6, 14, 6)
        self.presets_button = bb.MenuButton()
        self.presets_button.setObjectName("bbQuiet")
        self.presets_button.setText("Presets")
        self.presets_button.setIcon(bb.icon("presets", 24))
        self.presets_button.setIconSize(QSize(24, 24))
        self.presets_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.presets_button.setPopupMode(QToolButton.InstantPopup)
        self.presets_button.setMinimumHeight(bb.TARGET)
        self.presets_button.setMenu(QMenu(self.presets_button))
        self.presets_button.menu().aboutToShow.connect(self._fill_presets)
        fl.addWidget(self.presets_button)
        fl.addStretch(1)
        self.captures_button = bb.Button("  Open captures")
        self.captures_button.setObjectName("bbQuiet")
        self.captures_button.setIcon(bb.icon("editor", 24))
        self.captures_button.setIconSize(QSize(24, 24))
        self.captures_button.setMinimumHeight(bb.TARGET)
        self.captures_button.clicked.connect(lambda: self.ctl.show_library())
        fl.addWidget(self.captures_button)
        return footer

    # ---- what is chosen ----
    @property
    def tab(self) -> str:
        return next((k for k, t in self.tabs.items() if t.isChecked()), "all")

    def ways(self, tab: Optional[str] = None) -> list:
        tab = tab or self.tab
        return list({"all": IMAGE_WAYS + VIDEO_WAYS, "image": IMAGE_WAYS, "video": VIDEO_WAYS}[tab])

    @property
    def mode(self) -> str:
        return self.selection.currentData() or ""

    def load(self):
        """Everything shown is what the settings hold now (this is also run when the window is shown again)."""
        s = self.ctl.settings
        self._loading = True
        try:
            keep = self.mode if self.selection.count() else ""  # (the way that is chosen stays chosen, whatever made the window load again)
            tab = s.get("capture_tab", "all")
            self.tabs[tab if tab in self.tabs else "all"].setChecked(True)
            self._fill_selection(keep)
            i = self.effects.findData(s.get("capture_effect", ""))
            self.effects.setCurrentIndex(max(i, 0))
        finally:
            self._loading = False
        self._refresh_way()

    def _fill_selection(self, keep: str = ""):
        s = self.ctl.settings
        tab = self.tab
        self.selection.blockSignals(True)
        self.selection.clear()
        if tab == "all":
            for n, group in enumerate(ALL_WAYS):
                if n:
                    self.selection.insertSeparator(self.selection.count())
                for mode in group:
                    self.selection.addItem(WAY_LABELS[mode], mode)
        else:
            for mode in self.ways(tab):
                self.selection.addItem(WAY_LABELS[mode], mode)
        last = keep if keep in self.ways(tab) else s.get(MEMORY[tab], "")
        self.selection.setCurrentIndex(max(self.selection.findData(last), self.selection.findData(self.ways(tab)[0])))
        self.selection.blockSignals(False)

    def _refresh_way(self):
        """The toggles, the wait, the effects and the hotkey for the way that is selected."""
        mode = self.mode
        editor, cursor, wait, effects = CAPS.get(mode, (False, None, None, False))
        s = self.ctl.settings
        if mode == "repeat" and (self.ctl.last_capture or {}).get("mode") in ("multiarea", "freehand", "menu"):
            cursor = None  # (the same as last time is a picture of areas, a shape or menus: it has no pointer)
        self._loading = True
        try:
            self.toggles["editor"].setChecked(bool(s.get("open_editor_after_capture", True)))
            self.toggles["copy"].setChecked(bool(s.get("copy_after_capture", False)))
            self.toggles["cursor"].setChecked(bool(s.get(cursor, False)) if cursor else False)
        finally:
            self._loading = False
        self.toggles["editor"].setEnabled(editor)
        self.toggles["copy"].setEnabled(editor)
        self.toggles["cursor"].setEnabled(cursor is not None)
        self.label_editor.setEnabled(editor)
        self.label_copy.setEnabled(editor)
        self.label_cursor.setEnabled(cursor is not None)
        for k in ("editor", "copy"):
            self.toggles[k].setToolTip(safetext.plain("" if editor else "Not used for this way of capturing."))
        self.toggles["cursor"].setToolTip(safetext.plain("" if cursor else "Not used for this way of capturing."))
        self.effects.setEnabled(effects)
        self.effects.setToolTip(safetext.plain("" if effects else "Effects are for pictures."))
        self._fill_wait(wait)
        held = self.ctl.held(mode) if mode else ""
        self.action.set_hotkey(held or "no hotkey")
        recording = mode in VIDEO_WAYS  # (the Video tab, and a video way chosen on Everything)
        running = recording and self.ctl.record_session is not None  # a recording is going: the button stops it
        self.action.button.setText("STOP" if running else "RECORD" if recording else "CAPTURE")
        self.action.button.setToolTip(safetext.plain("Stop the recording" if running else "Start recording" if recording else "Take it now"))
        self.action.button.setAccessibleName(self.action.button.text().capitalize() + (", " + held if held else ""))
        self.action.button.setEnabled(bool(mode))

    def _fill_wait(self, key: Optional[str]):
        menu = self.wait.menu()
        menu.clear()
        self._wait_key = key
        if key is None:
            self.wait.setText("Not used")
            self.wait.setEnabled(False)
            return
        self.wait.setEnabled(True)
        now = int(self.ctl.settings.get(key, 0))
        self.wait.setText(wait_text(now) + "  ›")
        for n in WAITS[key]:
            a = menu.addAction(wait_text(n))
            a.setCheckable(True)
            a.setChecked(n == now)
            a.triggered.connect(lambda _=False, v=n: self._wait_chosen(v))

    # ---- reactions ----
    def _tab_chosen(self, key: str):
        if self._loading:
            return
        self.ctl.change_setting("capture_tab", key)
        self._fill_selection()
        self._refresh_way()

    def _way_chosen(self, _i):
        if not self._loading:
            self._refresh_way()

    def _effects_chosen(self, _i):
        if not self._loading:
            self.ctl.change_setting("capture_effect", self.effects.currentData() or "")

    def _toggled(self, key: str, on: bool):
        if self._loading:
            return
        setting = {"editor": "open_editor_after_capture", "copy": "copy_after_capture"}.get(key) or CAPS.get(self.mode, (0, None))[1]
        if setting:
            self.ctl.change_setting(setting, bool(on))

    def _wait_chosen(self, seconds: int):
        if self._wait_key:
            self.ctl.change_setting(self._wait_key, int(seconds))
            self._fill_wait(self._wait_key)

    def _settings(self):
        self.ctl.settings_dialog()
        self.load()

    # ---- starting ----
    def _begin(self, mode: str, preset: Optional[dict]) -> bool:
        """The same start as a hotkey (it takes Sidenote's own windows out of the picture itself); a refusal is said, the window stays."""
        if not self.ctl.start(mode, preset, False):
            if self.ctl._busy:  # (a start that failed for another reason has said so itself)
                safetext.plain_message(self, QMessageBox.Information, "Sidenote", "A capture is already running. Finish or stop it first.")
            return False
        return True

    def choices_as_preset(self, mode: str, name: str = "") -> Optional[dict]:
        """The Effects choice (and the wait) as a preset for this way, cleaned like any preset; None when the way has no effects."""
        _e, _c, _w, effects = CAPS.get(mode, (False, None, None, False))
        if not effects:
            return None
        effect = self.effects.currentData()
        return presets.clean({"name": name, "mode": mode, "delay": int(self.ctl.settings.get("delay_seconds", 0)), "effects": [effect] if effect else [],
                              "output": "editor", "hotkey": ""})

    def one_off_preset(self, mode: str) -> Optional[dict]:
        """A one-time preset from the choices, or None when they change nothing (nothing chosen, or the way is not a picture)."""
        p = self.choices_as_preset(mode)
        return p if p and p["effects"] else None

    def capture(self):
        mode = self.mode
        if not mode:
            return
        if mode in VIDEO_WAYS and self.ctl.record_session is not None:  # the button reads STOP: it stops, it does not begin or remember
            self.ctl.record_session.stop()
            return
        if self._begin(mode, self.one_off_preset(mode)):
            self.ctl.remember_launch(mode)
            if self.tab == "all" and mode in store.ALL_MEMORY:
                self.ctl.change_setting("capture_all_mode", mode)

    # ---- presets ----
    def _fill_presets(self):
        menu = self.presets_button.menu()
        menu.clear()
        saved = self.ctl.settings.get("presets", [])
        direct, pages = presets.menu_plan(len(saved))
        for p in saved[:direct]:
            self._add_preset(menu, p)
        if pages:  # (a long list: the first twelve here, the rest under "More presets", in pages of twelve)
            more = menu.addMenu("More presets")
            for title, first, end in pages:
                page = more if len(pages) == 1 else more.addMenu(title)
                for p in saved[first:end]:
                    self._add_preset(page, p)
        if not saved:
            menu.addAction("No presets yet").setEnabled(False)
        menu.addSeparator()
        menu.addAction("Save these choices as a preset…").triggered.connect(self.save_as_preset)
        menu.addAction("Change presets…").triggered.connect(self._settings)

    def _add_preset(self, menu, p: dict):
        held = p.get("hotkey", "")
        a = menu.addAction(p["name"].replace("&", "&&") + ("\t" + held if held else ""))  # (an & in a name is not a keyboard shortcut)
        a.triggered.connect(lambda _=False, pr=p: self._begin(pr["mode"], pr))

    def save_as_preset(self):
        mode = self.mode
        if mode not in dict(presets.MODES):
            safetext.plain_message(self, QMessageBox.Information, "Sidenote", "This way of capturing cannot be kept as a preset.")
            return
        saved = list(self.ctl.settings.get("presets", []))
        if len(saved) >= presets.MAX_PRESETS:
            safetext.plain_message(self, QMessageBox.Information, "Sidenote", f"There are already {presets.MAX_PRESETS} presets. Remove one in Settings first.")
            return
        name, ok = QInputDialog.getText(self, "Sidenote", "Name this preset:", text=WAY_LABELS[mode])
        if not ok:
            return
        name = " ".join(name.split()) or WAY_LABELS[mode]  # (spaces only is no name)
        saved.append(self.choices_as_preset(mode, name) or presets.clean({"name": name, "mode": mode}))
        self.ctl.change_setting("presets", saved)
        if self.ctl.tray is not None:
            self.ctl._make_tray()

    def showEvent(self, e):
        super().showEvent(e)
        if self._fresh:
            self._fresh = False
        else:
            self.load()  # (Settings may have changed a key or a toggle since it was last shown)
