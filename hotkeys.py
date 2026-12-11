"""Global hotkeys for Windows: parsing "Ctrl+Alt+S", asking Windows whether a combination is free, and receiving it.

Nothing here reads the keyboard: Windows is asked to tell us when one chosen combination is pressed (RegisterHotKey), and
nothing else about the keyboard is seen. Whether a combination is free is checked by asking Windows to register it, so a
clash with any other program (including another capture tool's PrintScreen) shows up as a refusal, not as a surprise later.
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from typing import Optional, Tuple

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN, "meta": MOD_WIN}
_NAMED = {
    "printscreen": 0x2C, "prtsc": 0x2C, "prtscn": 0x2C, "pause": 0x13, "space": 0x20, "tab": 0x09, "enter": 0x0D,
    "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "backspace": 0x08, "scrolllock": 0x91,
}
# how each named key is written back (the one spelling per key)
_SHOWN = {0x2C: "PrintScreen", 0x13: "Pause", 0x20: "Space", 0x09: "Tab", 0x0D: "Enter", 0x2D: "Insert", 0x2E: "Delete",
          0x24: "Home", 0x23: "End", 0x21: "PageUp", 0x22: "PageDown", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
          0x08: "Backspace", 0x91: "ScrollLock", 0x03: "Pause"}
# combinations Windows or common programs already use for the same purpose: refused outright
RESERVED = {
    (MOD_WIN | MOD_SHIFT, 0x53): "Win+Shift+S is Windows' own snipping tool.",
    (MOD_CONTROL | MOD_ALT, 0x2E): "Ctrl+Alt+Delete is Windows'.",
    (MOD_ALT, 0x73): "Alt+F4 closes windows.",
    (MOD_ALT, 0x09): "Alt+Tab switches windows.",
    (MOD_CONTROL, 0x43): "Ctrl+C is copy.",
    (MOD_CONTROL, 0x56): "Ctrl+V is paste.",
    (MOD_CONTROL, 0x58): "Ctrl+X is cut.",
}
CAPTURE_TOOL_PROCESSES = ("snagitcapture.exe", "snagit32.exe", "snagiteditor.exe", "snagpriv.exe", "snagit.exe")
CAPTURE_TOOL_FOLDERS = (r"C:\Program Files\TechSmith", r"C:\Program Files (x86)\TechSmith")


class HotkeyError(ValueError):
    pass


def parse(spec: str) -> Tuple[int, int]:
    """"Ctrl+Alt+S" -> (modifiers, virtual-key code). Raises HotkeyError with a plain sentence when it cannot be used."""
    parts = [p.strip() for p in str(spec or "").replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise HotkeyError("Type a combination such as Ctrl+Alt+S.")
    mods = 0
    key = None
    for p in parts:
        low = p.lower()
        if low in _MODS:
            mods |= _MODS[low]
        elif key is not None:
            raise HotkeyError("Only one key besides Ctrl, Alt, Shift and Win.")
        elif low in _NAMED:
            key = _NAMED[low]
        elif len(low) == 1 and (low.isalpha() or low.isdigit()) and low.isascii():
            key = ord(low.upper())
        elif low.startswith("f") and low[1:].isascii() and low[1:].isdecimal() and 1 <= int(low[1:]) <= 24:
            key = 0x70 + int(low[1:]) - 1
        else:
            raise HotkeyError(f"'{p}' is not a key I know.")
    if key is None:
        raise HotkeyError("Add a key, such as S or F9.")
    if key in (0x13, 0x91) and mods & MOD_CONTROL:
        key = 0x03  # with Ctrl held, Pause and ScrollLock both reach Windows as VK_CANCEL (Ctrl+Break): that is what has to be registered (so Ctrl+Pause and Ctrl+ScrollLock are one key)
    if mods in (0, MOD_SHIFT) and not (0x70 <= key <= 0x87 or key in (0x2C, 0x13, 0x91)):
        raise HotkeyError("A letter, number or editing key with nothing but Shift would stop you typing it: add Ctrl or Alt as well.")
    return mods, key


def describe(mods: int, key: int) -> str:
    names = [n for flag, n in ((MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"), (MOD_WIN, "Win")) if mods & flag]
    if key in _SHOWN:
        names.append(_SHOWN[key])
        return "+".join(names)
    if 0x70 <= key <= 0x87:
        names.append(f"F{key - 0x6F}")
    else:
        names.append(chr(key))
    return "+".join(names)


def same(a: str, b: str) -> bool:
    """Whether two spellings are the same combination (Ctrl+Alt+S, alt + control + s ...). Text that cannot be read is compared as text."""
    try:
        return parse(a) == parse(b)
    except ValueError:
        return str(a).strip().lower() == str(b).strip().lower()


def capture_tool_running() -> bool:
    """Whether another capture tool is running right now (it listens for PrintScreen)."""
    return any(n in CAPTURE_TOOL_PROCESSES for n in running_process_names())


def capture_tool_installed() -> bool:
    for base in CAPTURE_TOOL_FOLDERS:
        try:
            if os.path.isdir(base) and any(n.lower().startswith("snagit") for n in os.listdir(base)):
                return True
        except OSError:
            pass
    return False


def running_process_names() -> set:
    if sys.platform != "win32":
        return set()
    TH32CS_SNAPPROCESS = 0x2

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    names = set()
    if not snap or snap == wintypes.HANDLE(-1).value:
        return names
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k32.Process32FirstW(wintypes.HANDLE(snap), ctypes.byref(e))
        while ok:
            names.add(e.szExeFile.lower())
            ok = k32.Process32NextW(wintypes.HANDLE(snap), ctypes.byref(e))
    finally:
        k32.CloseHandle(wintypes.HANDLE(snap))
    return names


def _register(mods: int, key: int, hwnd=None, ident: int = 0x5AFE) -> int:
    """0 when Windows accepted the combination, otherwise the Windows error number."""
    u32 = ctypes.windll.user32
    u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    ctypes.windll.kernel32.SetLastError(0)
    if u32.RegisterHotKey(hwnd, ident, mods | MOD_NOREPEAT, key):
        return 0
    return ctypes.windll.kernel32.GetLastError() or 1


def _unregister(hwnd=None, ident: int = 0x5AFE):
    ctypes.windll.user32.UnregisterHotKey(hwnd, ident)


def check(spec: str, own: Optional[str] = None) -> Tuple[bool, str]:
    """Whether `spec` can be used as a global hotkey: (ok, a sentence for the person). `own` is the combination Sidenote already
    holds for this action (so re-checking the current setting is not reported as a clash with ourselves)."""
    try:
        mods, key = parse(spec)
    except ValueError as e:  # HotkeyError, and anything else a strange text can raise: it is refused, never a crash
        return False, str(e) or "That is not a combination I can use."
    if own and same(spec, own):  # what Sidenote holds already is not a clash with itself, whatever else is running now
        return True, ""
    if (mods, key) in RESERVED:
        return False, RESERVED[(mods, key)]
    bare_printscreen = key == 0x2C and mods == 0
    if sys.platform == "win32":
        err = _register(mods, key, ident=0x5AFF)  # Windows is asked first: it knows who holds the combination
        if err == 0:
            _unregister(ident=0x5AFF)
        elif err == ERROR_HOTKEY_ALREADY_REGISTERED:
            more = " Another capture tool is running and uses PrintScreen: quit it, or pick another combination." if bare_printscreen and capture_tool_running() else ""
            return False, "Another program already uses " + describe(mods, key) + "." + more
        else:
            return False, f"Windows would not take {describe(mods, key)} (error {err})."
    if bare_printscreen:
        if capture_tool_running():
            return False, "Another capture tool is running and uses PrintScreen. Pick another combination, or quit that tool first."
        if capture_tool_installed():
            return True, "Another capture tool is installed and uses PrintScreen when it runs: it would fight with this one."
    return True, ""


def _make_filter():
    from PySide6.QtCore import QAbstractNativeEventFilter

    class _Filter(QAbstractNativeEventFilter):
        def __init__(self, owner):
            super().__init__()
            self.owner = owner

        def nativeEventFilter(self, eventType, message):
            if eventType in (b"windows_generic_MSG", "windows_generic_MSG") and sys.platform == "win32":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam in self.owner.ids:
                    self.owner.pressed(self.owner.ids[msg.wParam])
                    return True, 0
            return False, 0

    return _Filter


class Hotkeys:
    """The combinations Sidenote holds. `on_press(name)` is called with the action's name when its combination is pressed."""

    def __init__(self, on_press):
        self._cb = on_press
        self.ids: dict = {}
        self.specs: dict = {}
        self._next = 0x6000
        self._filter = None

    def pressed(self, name: str):
        try:
            self._cb(name)
        except Exception:  # a failing handler must not stop the next key press
            import traceback
            traceback.print_exc()

    def set(self, name: str, spec: str) -> Tuple[bool, str]:
        """Holds `spec` for the action `name` (replacing what it held). Returns (ok, message); on failure the old one is kept."""
        ok, msg = check(spec, own=self.specs.get(name))
        if not ok:
            return False, msg
        mods, key = parse(spec)
        old_id = next((i for i, n in self.ids.items() if n == name), None)
        if old_id is not None:
            _unregister(None, old_id)
        hid = old_id if old_id is not None else self._next
        if old_id is None:
            self._next += 1
        err = _register(mods, key, None, hid) if sys.platform == "win32" else 0
        if err:
            if old_id is not None and name in self.specs:  # put the old one back
                om, ok_ = parse(self.specs[name])
                _register(om, ok_, None, old_id)
            return False, "Windows would not take " + describe(mods, key) + "."
        self.ids[hid] = name
        self.specs[name] = spec
        if self._filter is None and sys.platform == "win32":
            from PySide6.QtCore import QCoreApplication
            self._filter = _make_filter()(self)
            QCoreApplication.instance().installNativeEventFilter(self._filter)
        return True, msg

    def clear(self):
        if sys.platform == "win32":
            for hid in list(self.ids):
                _unregister(None, hid)
        self.ids.clear()
        self.specs.clear()
        self._next = 0x6000  # (every number is free again: with up to 60 presets, applying the keys again and again must not run out of them)
        if self._filter is not None:
            from PySide6.QtCore import QCoreApplication
            app = QCoreApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._filter)
            self._filter = None
