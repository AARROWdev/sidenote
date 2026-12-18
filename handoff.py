"""A second start of Snapjot hands over to the copy that is running, and the running copy's windows group under one taskbar icon.

  * The running copy owns a named Windows event ("SnapjotShowWindow"). A second start that finds the lock held sets that event (and lets the running copy take the
    front, which Windows only allows with the second start's say-so) and ends without a word; the running copy, which looks at the event a few times a second on its
    window thread (a timer: PySide6's own event notifier cannot take a Windows handle), opens and focuses its main window. Nothing leaves the computer: it is a flag between two programs of one person's session, not a connection.
  * Snapjot is two programs to the person, in one process: the capture panel ("Snapjot") and the Editor ("Snapjot Editor"). Each has its own event (a second start of
    either asks the running copy for its own window), its own shortcut, and its own taskbar identity: the process has APP_ID, and the Editor window carries EDITOR_APP_ID
    (set on the window itself), the same the installer gives its shortcuts, so a pinned icon and its running window are one icon.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from typing import Callable, Optional

APP_ID = "Snapjot.Snapjot"  # (also in installer/snapjot.iss, on its shortcuts: a test keeps them equal)
EDITOR_APP_ID = "Snapjot.Editor"  # (the Editor's shortcuts)
EVENT_PREFIX = "SnapjotShowWindow-"
EDITOR_EVENT_PREFIX = "SnapjotShowEditor-"
_EVENT_MODIFY_STATE = 0x0002
_SYNCHRONIZE = 0x00100000
POLL_MS = 250  # how often the running copy looks at its event
_RETRY_S = 2.0  # a copy that has the lock but has not made its event yet (it is starting): asked again for this long


def event_name(folder: Optional[str] = None, editor: bool = False) -> str:
    """The event's name for one data folder (the lock is per folder too): a copy with its own folder, a test or a probe never answers the starts of another's.
    The Editor has an event of its own: a start of the Editor opens the Editor, a start of the panel opens the panel."""
    import hashlib
    import os

    if folder is None:
        import store

        folder = store.home()
    key = os.path.normcase(os.path.abspath(folder))
    return (EDITOR_EVENT_PREFIX if editor else EVENT_PREFIX) + hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:16]


def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.restype = wintypes.HANDLE
    k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenEventW.restype = wintypes.HANDLE
    k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.SetEvent.argtypes = [wintypes.HANDLE]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def set_app_id() -> bool:
    """Gives this process the taskbar identity of its shortcut. Before the first window is made."""
    if sys.platform != "win32":
        return False
    try:
        shell = ctypes.WinDLL("shell32")
        shell.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
        return shell.SetCurrentProcessExplicitAppUserModelID(APP_ID) == 0
    except Exception:
        return False


def current_app_id() -> Optional[str]:
    """The identity this process has now (for a test and the self test)."""
    try:
        shell = ctypes.WinDLL("shell32")
        out = ctypes.c_wchar_p()
        shell.GetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.POINTER(ctypes.c_wchar_p)]
        if shell.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(out)) != 0:
            return None
        return out.value
    except Exception:
        return None


# ---- the identity of one window ----
_PKEY_APP = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"  # System.AppUserModel.*
_PID_RELAUNCH_COMMAND, _PID_RELAUNCH_ICON, _PID_RELAUNCH_NAME, _PID_ID = 2, 3, 4, 5
_IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
_VT_LPWSTR = 31


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort), ("value", ctypes.c_void_p), ("more", ctypes.c_void_p)]


def _guid(text: str) -> _GUID:
    g = _GUID()
    ole = ctypes.WinDLL("ole32")
    ole.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_GUID)]
    if ole.CLSIDFromString(text, ctypes.byref(g)) != 0:
        raise OSError("bad guid " + text)
    return g


def _window_store(hwnd: int):
    """The property store of a window (a pointer to IPropertyStore, to be released), or None."""
    shell = ctypes.WinDLL("shell32")
    shell.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
    iid = _guid(_IID_PROPERTY_STORE)
    out = ctypes.c_void_p()
    if shell.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(out)) != 0 or not out.value:
        return None
    return out


def _method(store, index: int, *argtypes):
    table = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(table[index])


def set_window_properties(hwnd: int, app_id: str, command: str = "", name: str = "", icon: str = "") -> bool:
    """Gives one window its own taskbar identity (the Editor's: the process has another). With `command` (and `name`, `icon`) Windows can make a shortcut
    that starts this window's program again when the person pins the running window (it is told only for a program that has no shortcut of its own). True when set."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        store = _window_store(int(hwnd))
        if store is None:
            return False
        try:
            set_value = _method(store, 6, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT))
            commit = _method(store, 7)
            ok = True
            keep = []
            for pid, text in ((_PID_ID, app_id), (_PID_RELAUNCH_COMMAND, command), (_PID_RELAUNCH_NAME, name), (_PID_RELAUNCH_ICON, icon)):
                if not text:
                    continue
                buf = ctypes.create_unicode_buffer(text)
                keep.append(buf)
                pv = _PROPVARIANT(_VT_LPWSTR, 0, 0, 0, ctypes.cast(buf, ctypes.c_void_p).value, 0)
                key = _PROPERTYKEY(_guid(_PKEY_APP), pid)
                ok = set_value(store, ctypes.byref(key), ctypes.byref(pv)) == 0 and ok
            return commit(store) == 0 and ok
        finally:
            _method(store, 2)(store)  # Release
    except Exception:
        return False


def _clear(pv) -> None:
    """PropVariantClear: frees what a PROPVARIANT from a property store holds."""
    try:
        ole = ctypes.WinDLL("ole32")
        ole.PropVariantClear.argtypes = [ctypes.POINTER(_PROPVARIANT)]
        ole.PropVariantClear(ctypes.byref(pv))
    except Exception:
        pass


def window_app_id(hwnd: int) -> Optional[str]:
    """The identity one window carries (for a test and the self test); None when it has none of its own."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        store = _window_store(int(hwnd))
        if store is None:
            return None
        try:
            get_value = _method(store, 5, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT))
            pv = _PROPVARIANT()
            key = _PROPERTYKEY(_guid(_PKEY_APP), _PID_ID)
            if get_value(store, ctypes.byref(key), ctypes.byref(pv)) < 0 or pv.vt != _VT_LPWSTR or not pv.value:  # (S_FALSE, 1, with a value, is what a window's store answers)
                return None
            try:
                return ctypes.wstring_at(pv.value)
            finally:
                _clear(pv)  # (the string GetValue handed over is the caller's to free)
        finally:
            _method(store, 2)(store)
    except Exception:
        return None


def relaunch_for(argument: str = "") -> tuple:
    """(command, icon) a pinned running window starts again with: the packed program only (a run from source has no program of its own to name)."""
    if not getattr(sys, "frozen", False):
        return "", ""
    exe = sys.executable
    return ('"%s"%s' % (exe, (" " + argument) if argument else ""), exe + ",0")


# ---- files to open: a double-clicked project file ----
OPEN_FOLDER = "open-requests"  # in the data folder: one small file for each file a start was asked to open
OPEN_MAX_AGE_S = 600  # a request older than this (left by a start that ended before it could hand over) is dropped, not opened later. A start whose
# running copy cannot hear it removes its own requests at once (cancel_opens), so this only clears what a crash left: long enough for a busy window
_OPEN_MAX = 50  # at most this many files from one look


def queue_open(paths, folder: Optional[str] = None, now: Optional[float] = None) -> list:
    """Writes one request for each path (made absolute) to the data folder; the running copy, or this one once it has started, opens them (take_opens).
    Returns the requests written (for cancel_opens)."""
    import json
    import os
    import uuid

    if folder is None:
        import store

        folder = store.home()
    where = os.path.join(folder, OPEN_FOLDER)
    written = []
    for p in list(paths)[:_OPEN_MAX]:
        if not isinstance(p, str) or not p:
            continue
        try:
            os.makedirs(where, exist_ok=True)
            name = "%015d-%s.json" % (int((now if now is not None else time.time()) * 1000), uuid.uuid4().hex[:8])  # (padded: the names sort by time)
            tmp = os.path.join(where, name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"path": os.path.abspath(p)}, f)
            os.replace(tmp, os.path.join(where, name))
            written.append(os.path.join(where, name))
        except OSError:
            pass
    return written


def cancel_opens(requests) -> None:
    """Removes requests this start wrote (queue_open) that nobody will take: the running copy could not be asked."""
    import os

    for r in requests or ():
        try:
            os.remove(r)
        except OSError:
            pass


def take_opens(folder: Optional[str] = None, now: Optional[float] = None) -> list:
    """The paths waiting to be opened, oldest first; each request is removed as it is read (an old one is removed unread)."""
    import json
    import os

    if folder is None:
        import store

        folder = store.home()
    where = os.path.join(folder, OPEN_FOLDER)
    try:
        names = sorted(n for n in os.listdir(where) if n.endswith(".json"))
    except OSError:
        return []
    now = time.time() if now is None else now
    out = []
    for name in names:
        full = os.path.join(where, name)
        try:
            made = int(name.split("-", 1)[0]) / 1000.0
        except ValueError:
            made = None  # (not a name queue_open makes: removed unread)
        path = None
        if made is not None and 0 <= now - made <= OPEN_MAX_AGE_S:
            try:
                if os.path.getsize(full) <= 64 * 1024:
                    with open(full, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, dict) and isinstance(raw.get("path"), str) and raw["path"]:
                        path = raw["path"]
            except (OSError, ValueError):
                path = None
        try:
            os.remove(full)
        except OSError:
            continue  # (a request that cannot be removed is not opened: it would open again at every look)
        if path is not None and len(out) < _OPEN_MAX:
            out.append(path)
    return out


class Listener:
    """The running copy's side: makes the event, and calls `on_show` (on the window thread) each time a second start sets it."""

    def __init__(self, name: Optional[str] = None, editor: bool = False):
        self._k = _k32()
        name = name or event_name(editor=editor)
        self._handle = self._k.CreateEventW(None, False, False, name)  # (auto reset: one set is one call)
        self._timer = None
        self._callback: Optional[Callable[[], None]] = None

    @property
    def ok(self) -> bool:
        return bool(self._handle)

    def attach(self, on_show: Callable[[], None]):
        """Starts listening. A start that came before this (while Snapjot was still starting) is answered at once: the event stays set."""
        if not self._handle:
            return
        from PySide6.QtCore import QTimer

        self._callback = on_show
        self._timer = QTimer()
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.look)
        self._timer.start()

    def look(self):
        """One look at the event: set means a second start asked (the event is reset by the look, so each start is one call)."""
        if not self._handle or self._k.WaitForSingleObject(self._handle, 0) != 0:  # (0: WAIT_OBJECT_0, signaled)
            return
        cb = self._callback
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def close(self):
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._handle:
            self._k.CloseHandle(self._handle)
            self._handle = None


def ask_running(pid: int = 0, name: Optional[str] = None, wait_s: float = _RETRY_S, sleep: Callable[[float], None] = time.sleep, editor: bool = False) -> bool:
    """The second start's side: tells the running copy to show its window (the Editor's with `editor`). False when there is none that listens (a copy of an older version, or none at all)."""
    if sys.platform != "win32":
        return False
    name = name or event_name(editor=editor)
    k = _k32()
    end = time.monotonic() + max(0.0, wait_s)
    while True:
        handle = k.OpenEventW(_EVENT_MODIFY_STATE | _SYNCHRONIZE, False, name)
        if handle:
            try:
                try:  # (this start was just made by the person's click, so it may hand the front to the running copy)
                    ctypes.WinDLL("user32").AllowSetForegroundWindow(int(pid) if pid else -1)
                except Exception:
                    pass
                return bool(k.SetEvent(handle))
            finally:
                k.CloseHandle(handle)
        if time.monotonic() >= end:
            return False
        sleep(0.1)
