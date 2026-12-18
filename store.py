"""Where Snapjot keeps things on this computer: captures and settings, in one folder under the user's own profile.

Nothing is stored anywhere else and nothing is sent anywhere. A capture is a folder named by its id with the picture
(`base.png`, already redacted if it was redacted), the marks (`doc.json`) and a small preview (`thumb.png`). Files are written
whole or not at all (written beside, then renamed over), and anything unreadable is skipped, never trusted.
"""
from __future__ import annotations

import json
import math
import os
import threading
import re
import shutil
import sys
import time
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

from document import MAX_TITLE, Document, clean_tags
import presets

ID_RE = re.compile(r"[0-9a-f]{12}")
THUMB = 220
MAX_JSON = 8 * 1024 * 1024  # a saved document bigger than this is not ours
MAX_PIXELS = 120_000_000
PICTURE_FILTER = "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp *.ico);;All files (*)"


_LIMIT_LOCK = threading.RLock()


class lifted_allocation_limit:
    """Qt refuses to decode a picture over 256 MB by default, which is about 67 million pixels. Every place that reads a picture the
    program itself may have made (the library, a project file, a backup, a file the person opens) lifts that for the read, after
    checking the size from the header against MAX_PIXELS: one limit everywhere, so a picture that can be made can always be opened,
    restored and moved."""

    def __enter__(self):
        _LIMIT_LOCK.acquire()  # (the limit is one setting for the whole process: reads that lift it take turns)
        self.old = QImageReader.allocationLimit()
        QImageReader.setAllocationLimit(0)

    def __exit__(self, *exc):
        try:
            QImageReader.setAllocationLimit(self.old)
        finally:
            _LIMIT_LOCK.release()
        return False


def plain_picture(img: QImage) -> QImage:
    """The same pixels in a new image with nothing else: a PNG's text chunks (a description, a place) are not carried over. A null
    image comes back when there is not memory for the copy."""
    out = QImage(img.size(), QImage.Format_ARGB32)
    if out.isNull():
        return out
    out.fill(Qt.transparent)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(0, 0, img)
    finally:
        p.end()
    return out


RASTER_FORMATS = ("png", "jpeg", "jpg", "bmp", "gif", "tiff", "webp")  # (never svg or pdf: a vector engine opens links)


def read_picture(path: str):
    """A picture from a file on this computer: (image, note) or (None, why not). The note is "" or a remark for the person (only the
    first picture of an animation is opened). A phone photo's turn is applied; nothing else (no location, no camera data, no text
    chunks) is kept: the pixels are copied into a new image that is stored as a plain PNG. A file on another computer (a network
    path) is never opened: Windows would contact that computer."""
    from PySide6.QtGui import QImageReader

    if is_network(path):
        return None, "Snapjot does not open files on other computers. Copy the picture to this computer first."
    if not os.path.isfile(path):
        return None, "That file could not be found."
    with open(path, "rb") as _f:
        _head = _f.read(4)
    if _head in (b"\x00\x00\x00", b"\x00\x00\x00"):  # ICO and CUR: a file of many sizes; not opened
        return None, "Icon files are not opened. Save the picture as a PNG first."
    r = QImageReader(path)
    fmt = bytes(r.format() or b"").decode("ascii", "replace").lower()  # the format the file really has (not its name)
    if fmt not in RASTER_FORMATS:
        return None, "That file is not a picture Snapjot can open (only PNG, JPEG, BMP, GIF, TIFF and WebP pictures are read)."
    r.setAutoTransform(True)
    size = r.size()
    if size.isValid() and size.width() * size.height() > MAX_PIXELS:
        return None, "That picture is too big for Snapjot."
    if size.isValid():  # (the size was checked above: the same limit as the library's own)
        with lifted_allocation_limit():
            img = r.read()
    else:  # a format whose header does not give the size is read under the normal limit only (it is not lifted for an unchecked size)
        img = r.read()
    if img.isNull():
        why = r.errorString() or "unknown format"
        if "allocation" in why.lower() or "memory" in why.lower():
            return None, "That picture is too big for Snapjot."
        return None, "That file is not a picture Snapjot can open (" + why + ")."
    if img.width() * img.height() > MAX_PIXELS:
        return None, "That picture is too big for Snapjot."
    note = "Only the first picture of the animation was opened." if r.imageCount() > 1 else ""
    plain = plain_picture(img)
    if plain.isNull():
        return None, "That picture is too big for Snapjot."
    return plain, note
MAX_PATH_TEXT = 400
MAX_CUSTOM_COLORS = 8
MAX_PINNED = 20
MAX_TIME = 4_102_444_800.0  # the year 2100: a "created" beyond this is nonsense

# What the Library's two capture buttons offer (the hotkeys and the tray menu offer all of these and more: the repeat key, the presets).
IMAGE_LAUNCH = ("region", "screen", "window", "scroll", "hscroll", "scroll2d", "panorama", "text", "menu", "scanner")
IMAGE_LAUNCH += ("multiarea",)  # several areas in one picture
IMAGE_LAUNCH += ("freehand",)  # the inside of a drawn shape
IMAGE_LAUNCH += ("scheduled", "interval")  #
VIDEO_LAUNCH = ("record", "recordwin", "recordcam", "steps")
ALL_MEMORY = IMAGE_LAUNCH + VIDEO_LAUNCH + ("repeat",)  # what the capture window's Any capture tab can remember (the repeat way is its own)

DEFAULT_SETTINGS = {
    "version": 1,
    "hotkeys": {"region": "PrintScreen", "screen": "Ctrl+PrintScreen", "window": "Alt+PrintScreen", "scroll": "Shift+PrintScreen",
                "repeat": "Ctrl+Shift+PrintScreen", "text": "Ctrl+Shift+F7",
                "hscroll": "Alt+Shift+PrintScreen", "panorama": "Ctrl+Shift+F3", "steps": "Ctrl+Shift+F4",
                "multiarea": "Ctrl+Alt+F5",
                "freehand": "Ctrl+Alt+F6",
                "record": "Ctrl+Shift+F1", "recordwin": "Ctrl+Alt+F1", "recordcam": "Ctrl+Alt+F2",
                "menu": "Ctrl+Shift+Insert", "scanner": "Ctrl+Alt+F3",
                "scroll2d": "Ctrl+Alt+F7"},
    "delay_seconds": 0,
    "margin_on_export": True,
    "dark_margin": False,
    "copy_after_capture": False,
    "open_editor_after_capture": True,
    "save_folder": "",
    "pin_color": "#ff3b30",
    "redaction_note_seen": False,
    "custom_colors": [],  # colors the person added (up to 8), after the ready-made ones
    "fixed_capture_size": "",  # "1280x720": a click in the picker takes exactly this size ("" for a dragged area)
    "fixed_capture_position": "",  # "100,200": with an exact size too, the area way takes that rectangle of the desktop at once, with no picker ("" for wherever you click)
    "pinned_captures": [],  # captures kept in the editor strip after their window is closed
    "adjust_area": True,  # a dragged area stays on the screen to be adjusted (handles, a typed size, moved) and is taken with Enter or its button
    "capture_aspect": "",  # "16:9": a dragged area keeps this shape ("" for any shape; Shift in the picker makes it square)
    "last_save_format": ".png",  # the ending of the last picture file saved, offered next time
    "launcher_image_mode": "",  # the last way a picture was started from the capture window (its image ways) ("" until one is used)
    "launcher_video_mode": "",  # the same for its video ways
    "capture_tab": "all",  # the capture window's chosen tab: "all", "image" or "video"
    "capture_all_mode": "",  # the way last used from its Any capture tab
    "capture_effect": "",  # the effect chosen in the capture window ("" for none; a key of presets.EFFECT_CHOICES)
    "capture_cursor": False,  # draw the mouse pointer into screen, area and window captures
    "steps_area": "window",  # step capture pictures the window under each click ("window") or the whole screen ("screen")
    "record_fps": 15,  # screen recording: pictures a second (10, 15, 20 or 30). Sound is never remembered: it is chosen for each recording
    "record_pointer": True,  # draw the mouse pointer into a recording
    "record_countdown": 3,  # seconds of count-down before a recording starts (0, 3 or 5)
    "record_halo": False,  # a soft disc round the pointer in a recording
    "record_ripple": False,  # a ring where a button was pressed
    "record_ink": False,  # a Draw button on the recording bar (marks drawn live are painted into the recording)
    "record_ink_fade": 6,  # seconds a drawn mark stays (0: until cleared)
    "record_camera_corner": "br",  # where the camera's picture goes (the camera itself is chosen for each recording and never remembered)
    "record_camera_size": "medium",
    "theme": 1,  # the look: one of skin.py's twenty dusk presets (1 to 20)
    "watch_printed": False,  # watch the printed folder for PDFs saved from "Microsoft Print to PDF" and make a capture of each page (printwatch.py)
    "printed_folder": "",  # the folder it watches ("" for %LOCALAPPDATA%\Snapjot\printed)
    "spellcheck": True,  # red underlines under misspelled words in text marks, callouts and pin notes (Windows' own dictionary; nothing leaves the computer)
    "presets": [],  # capture presets (see presets.py), up to presets.MAX_PRESETS (60)
}
# (the keys of the menu way have no Alt: an Alt key-down ends an open menu, so a key with Alt closes the very menu it is meant to capture)
DEFAULT_SETTINGS["hotkeys"].update({"scheduled": "Ctrl+Alt+F9", "interval": "Ctrl+Alt+F8"})  #


def parse_aspect(text: str):
    """(w, h) from "16:9" (or "16x9"), or None."""
    m = re.fullmatch(r"\s*(\d{1,3})\s*[:xX/]\s*(\d{1,3})\s*", text or "")
    if not m or int(m.group(1)) < 1 or int(m.group(2)) < 1:
        return None
    return int(m.group(1)), int(m.group(2))


def parse_size(text: str):
    """(width, height) from "1280x720" (also "1280 x 720" or "1280×720"), or None when it is not a sensible size."""
    m = re.fullmatch(r"\s*(\d{1,5})\s*[x×X]\s*(\d{1,5})\s*", text or "")
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    return (w, h) if 1 <= w <= 20000 and 1 <= h <= 20000 else None


def parse_position(text: str):
    """(x, y) from "100,200" (also "100, 200"; a screen to the left of or above the main one has negative numbers), or None."""
    m = re.fullmatch(r"\s*(-?\d{1,6})\s*,\s*(-?\d{1,6})\s*", text or "")
    if not m:
        return None
    x, y = int(m.group(1)), int(m.group(2))
    return (x, y) if abs(x) <= 100000 and abs(y) <= 100000 else None


def fixed_capture_rect(settings: dict):
    """(x, y, width, height) of the rectangle the area way takes at once, or None when it does not have both an exact size and a place."""
    size, place = parse_size(settings.get("fixed_capture_size", "")), parse_position(settings.get("fixed_capture_position", ""))
    return (place[0], place[1], size[0], size[1]) if size and place else None


# Used when a default combination is taken by another program (the person's own choices are never replaced).
# (Not Ctrl+Alt+letter: Windows reports AltGr as Ctrl+Alt, so those would swallow typed characters on many keyboard layouts.)
FALLBACK_HOTKEYS = {"region": "Ctrl+Shift+F9", "screen": "Ctrl+Shift+F10", "window": "Ctrl+Shift+F11", "scroll": "Ctrl+Shift+F12",
                    "repeat": "Ctrl+Shift+F8", "text": "Ctrl+Shift+F6", "hscroll": "Ctrl+Shift+F5", "panorama": "Ctrl+Shift+F2",
                    "steps": "Alt+Shift+F4", "record": "Alt+Shift+F1", "recordwin": "Alt+Shift+F10", "recordcam": "Alt+Shift+F11",
                    "menu": "Ctrl+Shift+Pause", "scanner": "Alt+Shift+F12",
                    "scroll2d": "Alt+Shift+F7",
                    "multiarea": "Alt+Shift+F5",
                    "freehand": "Alt+Shift+F6"}
FALLBACK_HOTKEYS.update({"scheduled": "Alt+Shift+F9", "interval": "Alt+Shift+F8"})  #


def in_test_mode() -> bool:
    """True under pytest, and when SNAPJOT_TEST is set (the probes and self tests set it). In that mode Snapjot never uses a real
    printer, launches another program, or writes a picture outside the temporary folders. (SNAPJOT_DATA alone only says where the
    data lives: a person may set it for a portable copy, and nothing about the program changes.)"""
    return bool("pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SNAPJOT_TEST"))


def in_safe_roots(path: str) -> bool:
    """Whether `path` is inside the temporary folder or the data folder (the only places test mode may write)."""
    import tempfile

    if not path:
        return False
    out = os.path.abspath(path)
    roots = [os.path.abspath(tempfile.gettempdir())]
    for env in DATA_ENVS:
        if os.environ.get(env):
            roots.append(os.path.abspath(os.environ[env]))
    return any(os.path.splitdrive(out)[0].lower() == os.path.splitdrive(r)[0].lower() and os.path.commonpath([out, r]) == r for r in roots)


def refuse_unsafe_write(path: str):
    """In test mode a file is written only inside the temporary or data folders: a test or probe never reaches the person's own."""
    if in_test_mode() and not in_safe_roots(path):
        raise OSError("Writing outside the temporary folder is refused in test mode: " + path)


DATA_ENVS = ("SNAPJOT_DATA", "SIDENOTE_DATA", "SIDENOTE_HOME")  # what overrides the data folder, the first set one wins (the last two: the names from before the rename)
OLD_FOLDER_NAME = "Sidenote"  # the data folder's name before the program was renamed (0.1): moved to the new name at the first start (move_old_folder)


def _real_home() -> str:
    """%LOCALAPPDATA%\\Snapjot. Under pytest it is refused outright (as in home()), so no test can reach, or move, the person's own folders."""
    real = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Snapjot")
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("a test reached the real Snapjot folder (" + real + "): set SNAPJOT_DATA to a temporary folder")
    return real


def home() -> str:
    """The folder Snapjot lives in. SNAPJOT_DATA (or a name from before the rename, SIDENOTE_DATA or SIDENOTE_HOME) overrides it: that is how tests, probes and
    self tests stay out of the real one. Under pytest the real folder is refused outright, so a test that forgot to set the
    override fails instead of writing into the person's captures."""
    env = next((os.environ[e] for e in DATA_ENVS if os.environ.get(e)), "")
    if env:
        if is_network(env):  # the captures and the settings are kept on this computer only
            raise RuntimeError("SNAPJOT_DATA points at another computer; Snapjot keeps its data on this computer.")
        return env
    return _real_home()


def _old_program_running() -> bool:
    """Whether the program from before the rename is running (it holds "SidenoteAppMutex"): its folder is then in use and is not moved."""
    if sys.platform != "win32":
        return False
    import ctypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.restype = ctypes.c_void_p
    k.OpenMutexW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    for name in ("SidenoteAppMutex", "Global\\SidenoteAppMutex"):
        h = k.OpenMutexW(0x00100000, False, name)  # (SYNCHRONIZE: only to see that it is there)
        if h:
            k.CloseHandle(h)
            return True
    return False


def old_program_running() -> bool:
    return _old_program_running()


def _moved_path(value: str, old: str, new: str) -> str:
    """A path inside the old folder, now inside the new one; any other value as it was."""
    if not isinstance(value, str) or not value or not os.path.isabs(value):
        return value
    a, b = os.path.normcase(os.path.normpath(value)), os.path.normcase(os.path.normpath(old))
    if a == b:
        return new
    if a.startswith(b.rstrip("\\/") + os.sep):
        return os.path.join(new, os.path.normpath(value)[len(os.path.normpath(old).rstrip("\\/")) + 1:])
    return value


def _repoint(path: str, old: str, new: str):
    """In one JSON file of the moved folder (the settings, the library's place), every path that pointed into the old folder now points into the new one."""
    if not os.path.isfile(path):
        return

    def walk(v):
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return _moved_path(v, old, new)

    try:
        raw = _read_json(path)
    except (OSError, ValueError):
        return  # (a file that cannot be read is left as it is: the program deals with it as before)
    fixed = walk(raw)
    if fixed != raw:
        try:
            _atomic_write(path, json.dumps(fixed, indent=1).encode("utf-8"))
        except OSError:
            pass  # (a full disk: the next start tries again, see move_old_folder)


MOVE_MUTEX = "SnapjotMoveOldFolder"  # (two starts at once on the first start after the rename: one moves the folder, the other waits for it)
MOVE_WAIT_MS = 60_000


def _is_link(path: str) -> bool:
    """Whether this one path (not a folder above it) is a symbolic link or a junction."""
    return os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


class _MoveLock:
    """A named Windows mutex around the move: a start that finds another start moving waits for it (an abandoned one, a start that was ended, is taken)."""

    def __init__(self, name: str = MOVE_MUTEX, wait_ms: int = MOVE_WAIT_MS):
        self.name, self.wait_ms, self.handle, self.k = name, wait_ms, None, None

    def __enter__(self):
        if sys.platform != "win32":
            return self
        import ctypes

        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateMutexW.restype = ctypes.c_void_p
        self.k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        self.k.WaitForSingleObject.restype = ctypes.c_ulong
        self.k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.k.ReleaseMutex.argtypes = [ctypes.c_void_p]
        self.k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = self.k.CreateMutexW(None, False, self.name)
        if h:
            got = self.k.WaitForSingleObject(h, self.wait_ms)
            if got in (0, 0x80):  # (WAIT_OBJECT_0, WAIT_ABANDONED: ours now)
                self.handle = h
            else:
                self.k.CloseHandle(h)  # (it waited long enough: the checks below still hold, the rename is one step)
        return self

    def __exit__(self, *exc):
        if self.handle:
            self.k.ReleaseMutex(self.handle)
            self.k.CloseHandle(self.handle)
            self.handle = None
        return False


def _finish_move(old: str, new: str):
    """After the rename (or at a later start, if this was cut short): paths in the settings that still point into the old folder point into the new
    one, and the old program's lock and log take the new names. Every step can be done again; none of them can stop a start."""
    for name in ("settings.json", "library_location.json"):
        try:
            _repoint(os.path.join(new, name), old, new)
        except Exception:
            pass
    try:
        if os.path.isfile(os.path.join(new, "sidenote.lock")):  # (the old program's lock: it is not running)
            os.remove(os.path.join(new, "sidenote.lock"))
    except OSError:
        pass
    try:
        if os.path.isfile(os.path.join(new, "sidenote.log")) and not os.path.lexists(os.path.join(new, "snapjot.log")):
            os.replace(os.path.join(new, "sidenote.log"), os.path.join(new, "snapjot.log"))
    except OSError:
        pass


def _default_folders(old: Optional[str], new: Optional[str]):
    if old is not None and new is not None:
        return old, new
    if any(os.environ.get(e) for e in DATA_ENVS):
        return None, None
    new = _real_home()
    return os.path.join(os.path.dirname(new), OLD_FOLDER_NAME), new


def move_old_folder(old: Optional[str] = None, new: Optional[str] = None, old_running: Optional[Callable[[], bool]] = None) -> str:
    """At the first start after the rename, the data folder from before it (%LOCALAPPDATA%\\Sidenote: the captures, settings and presets) becomes
    %LOCALAPPDATA%\\Snapjot, in one rename on the same drive, so nothing is copied and nothing can be half moved. Paths in the settings that pointed into the old
    folder are pointed into the new one (again at a later start while the old folder is gone: a start cut short after the rename is finished by the next;
    never while it is there, as a path into it is then one the person chose). Two starts at once take turns (a named
    mutex), so the second finds the folder moved. Nothing moves when a data folder is set with SNAPJOT_DATA (or an older name), when the new folder is there
    already, when the old one is itself a link or a junction, or when there is no old one; old_folder_notice then says so if captures are left behind.
    "" when there was nothing to do or it was moved; otherwise the sentence to show (and the old folder is left as it was, for the next start to try again)."""
    old, new = _default_folders(old, new)
    if old is None:
        return ""
    old_running = old_running or old_program_running
    with _MoveLock():
        if not os.path.lexists(new) and os.path.isdir(old) and not _is_link(old):
            if old_running():
                return ("Snapjot is the new name of Sidenote. Sidenote is still running, so its captures cannot be moved to Snapjot yet. Quit Sidenote "
                        "(right-click its icon near the clock, Quit), then start Snapjot again.")
            try:
                os.rename(old, new)
            except OSError as e:
                if not (os.path.isdir(new) and not os.path.lexists(old)):  # (another start moved it a moment ago: that is the same as moved)
                    return ("Snapjot is the new name of Sidenote, and it could not move your captures from " + old + " to " + new + " (" + (e.strerror or str(e)) + "). "
                            "Nothing was changed. Close any window or program using that folder, then start Snapjot again.")
        if os.path.isdir(new) and not _is_link(new) and not os.path.lexists(old):  # (only after a move: while the old folder is there, a path into it
            try:                                                                    # is one the person chose, e.g. its library picked as told)
                _finish_move(old, new)
            except Exception:
                pass
    return ""


def _captures_in(base: str) -> str:
    """The captures folder of a data folder (its chosen library place, else "captures" in it): what captures_dir gives for that folder."""
    found = os.path.join(base, "captures")
    try:
        raw = _read_json(os.path.join(base, "library_location.json"))
        chosen = raw.get("captures") if isinstance(raw, dict) else None
        if isinstance(chosen, str) and os.path.isabs(chosen) and not is_network(chosen) and not has_link(chosen):  # (a link is not followed)
            found = chosen
    except Exception:
        pass
    return found


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def old_folder_notice(old: Optional[str] = None, new: Optional[str] = None) -> str:
    """When the old data folder is still there with captures in it (it was not moved: a Snapjot folder was there already, or it is a link), the sentence
    that names it and says how to bring them in; "" otherwise. Shown at each start until they are brought in (or the folder is gone)."""
    old, new = _default_folders(old, new)
    if old is None or not os.path.isdir(old):
        return ""
    where = _captures_in(old)
    try:
        left = os.path.isdir(where) and any(os.scandir(where))
    except OSError:
        left = False
    if not left or _same_path(where, _captures_in(new)):  # (both folders keep their captures in one library: nothing to bring in)
        return ""
    why = ("it is a link to another folder" if _is_link(old) else "a Snapjot folder was there already (" + new + ")")
    return ("Snapjot is the new name of Sidenote. Your Sidenote captures were not moved, because " + why + ". They are still in " + where + ". "
            "To bring them in: quit Snapjot (right-click its icon near the clock, Quit), move the folders inside " + where + " into " + _captures_in(new) + ", "
            "then start Snapjot again.")


def default_folder(settings: Dict) -> str:
    """Where pictures are saved by default: the folder chosen in Settings if it exists, otherwise Pictures."""
    f = settings.get("save_folder") or ""
    if f and not is_network(f) and os.path.isdir(f):  # (a share is refused before Windows is asked about it)
        return f
    return os.path.join(os.path.expanduser("~"), "Pictures")


LIBRARY_FOLDER_NAME = "Snapjot library"
OLD_LIBRARY_FOLDER_NAME = "Sidenote library"  # (a library folder made before the rename: choosing it again uses it as it is)
_location_cache: Dict[str, str] = {}  # the data folder -> where its captures are kept


def _location_file() -> str:
    return os.path.join(home(), "library_location.json")


def captures_dir() -> str:
    """Where the captures are kept: the folder chosen with set_library_location, else "captures" in the data folder. A chosen folder
    that is gone (a disconnected drive) is not silently replaced by an empty one: the captures are then simply not found, until it is back."""
    base = home()
    if base not in _location_cache:
        found = os.path.join(base, "captures")
        try:
            raw = _read_json(_location_file())
            chosen = raw.get("captures") if isinstance(raw, dict) else None
            if isinstance(chosen, str) and os.path.isabs(chosen) and not is_network(chosen) and not has_link(chosen):  # (a link is not followed)
                found = chosen
        except Exception:
            pass
        _location_cache[base] = found
    return _location_cache[base]


def is_network(path: str) -> bool:
    """Whether a path is on another computer or in a device namespace that reaches one: a UNC share (two leading separators), a
    mapped drive letter, an extended or NT prefix in front of either, or a device path (GLOBALROOT, the redirector). Nothing of Snapjot's
    own files, and no file it is asked to open, goes over a network. The path is never resolved with realpath (that opens a share)."""
    if not path:
        return False
    bs = chr(92)
    # Windows collapses ".." in these spellings, so "//./C:/../UNC/host/s" is a share once it is spelled in full. The path is checked
    # as written AND as Windows spells it after collapsing (a string-only call, which touches nothing on disk); either one is refused.
    candidates = [str(path).replace("/", bs)]
    full = _full_path_text(str(path))
    if full and full not in candidates:
        candidates.append(full)
    return any(_share_form(c, bs) for c in candidates)


def _full_path_text(path: str) -> str:
    """Windows' own spelling of a path with ".." collapsed (GetFullPathNameW works on the text only). "" when it cannot say."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32")
        k.GetFullPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.LPWSTR)]
        k.GetFullPathNameW.restype = wintypes.DWORD
        buf = ctypes.create_unicode_buffer(32768)
        n = k.GetFullPathNameW(path, 32768, buf, None)
        return buf.value if 0 < n < 32768 else ""
    except Exception:
        return ""


def _share_form(text: str, bs: str) -> bool:
    core = text.upper()
    for pre in (bs * 2 + "?" + bs, bs + "??" + bs, bs * 2 + "." + bs):
        if core.startswith(pre):
            core = core[len(pre):]
            break
    if core.startswith("UNC" + bs) or core.startswith(bs * 2):
        return True
    if core.startswith(("GLOBALROOT", "GLOBAL" + bs, "DEVICE" + bs, "MUP" + bs)) or "MUP" + bs in core[:12]:
        return True
    if core[1:2] == ":" and sys.platform == "win32":
        try:
            import ctypes

            return ctypes.WinDLL("kernel32").GetDriveTypeW(core[:2] + bs) == 4  # DRIVE_REMOTE: a mapped share
        except Exception:
            return True  # (a drive that cannot be asked about is refused, not guessed)
    if core[1:2] != ":":
        return sys.platform == "win32"  # a relative or unknown form on Windows is not trusted as local
    return False

def has_link(path: str) -> bool:
    """Whether the path, or any folder above it, is a symbolic link or a junction. Each part is looked at with lstat, so the link is
    never followed (following it could open another computer's share)."""
    if not path:
        return False
    cur = os.path.abspath(path)
    while True:
        if os.path.islink(cur) or (hasattr(os.path, "isjunction") and os.path.isjunction(cur)):
            return True
        parent = os.path.dirname(cur)
        if parent == cur:
            return False
        cur = parent


_protected_homes: set = set()  # (the folders made private in this run: the check is not repeated for each window)


def protect_home() -> bool:
    """Makes the data folder private to this account (its captures, recordings, settings and library location). Called when Snapjot
    starts. Returns whether Windows confirmed it; a folder that does not exist yet is made when it is first written."""
    folder = home()
    if folder in _protected_homes or not os.path.isdir(folder):
        return False
    _protected_homes.add(folder)
    return restrict_to_this_user(folder)


def captures_in(folder: str) -> List[str]:
    """The ids of the captures in a folder (what looks like a capture: a 12 letter folder with a doc.json)."""
    try:
        return sorted(n for n in os.listdir(folder) if ID_RE.fullmatch(n) and os.path.isfile(os.path.join(folder, n, "doc.json")))
    except OSError:
        return []


def written_levels() -> Dict[str, int]:
    return dict(_written_level)


def forget_written_level(cid: str):
    """A capture that is read from its own file (a restore) starts counting its redactions from that file."""
    _written_level.pop(cid, None)


def restore_written_levels(levels: Dict[str, int]):
    """After captures were copied to a new place, an open window still knows how many of its redactions the library holds."""
    _written_level.update(levels)


def library_is_default() -> bool:
    return os.path.normcase(captures_dir()) == os.path.normcase(os.path.join(home(), "captures"))


def overlaps(a: str, b: str) -> bool:
    """Whether one folder is the other or sits inside it (a library moved into itself is deleted by its own move)."""
    try:
        pa, pb = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
        return os.path.commonpath([pa, pb]) in (pa, pb)
    except ValueError:  # (different drives: nothing can be inside the other)
        return False


def _this_account_sid() -> str:
    """The security identifier (SID) of the signed-in account, from Windows' own whoami ("" when it cannot be read)."""
    import csv
    import io
    import subprocess

    try:
        r = subprocess.run([_system32("whoami.exe"), "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    if r.returncode != 0:
        return ""
    row = next(csv.reader(io.StringIO(r.stdout)), [])
    sid = row[1] if len(row) > 1 else ""
    return sid if sid.upper().startswith("S-1-") else ""


def _system32(name: str) -> str:
    """A program of Windows itself, by its full path (never one found on the search path)."""
    root = ""
    if sys.platform == "win32":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(260)
            if ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 260):  # Windows says where its own folder is, not the environment
                root = buf.value
        except Exception:
            root = ""
    if not root:
        root = "C:" + chr(92) + "Windows" + chr(92) + "System32"
    return os.path.join(root, name)


def restrict_to_this_user(folder: str) -> bool:
    """Gives the folder to this account only, by its SID (not by name): every other entry and the inherited ones are removed. Returns
    whether Windows confirmed it; a folder that could not be restricted is not used as a library (the caller says so)."""
    import subprocess

    if sys.platform != "win32" or not os.path.isdir(folder):
        return False
    sid = _this_account_sid()
    if not sid:
        return False
    icacls = _system32("icacls.exe")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run([icacls, folder, "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"], capture_output=True, timeout=20,
                           creationflags=flags)
        if r.returncode != 0:
            return False
        # the explicit entries of other accounts (an Everyone or a Users grant) are removed too, and the result is read back
        for name in _other_principals(folder, sid, icacls, flags):
            for mode in ("/remove:g", "/remove:d"):
                subprocess.run([icacls, folder, mode, name], capture_output=True, timeout=20, creationflags=flags)
        left = _other_principals(folder, sid, icacls, flags)
        return r.returncode == 0 and not left
    except (OSError, subprocess.SubprocessError):
        return False


def _other_principals(folder: str, sid: str, icacls: str, flags: int) -> List[str]:
    """The accounts named in the folder's ACL other than this one, as icacls prints them (a SID where it has no name)."""
    import getpass
    import subprocess

    me = getpass.getuser().lower()
    out = subprocess.run([icacls, folder], capture_output=True, text=True, timeout=20, creationflags=flags).stdout
    names = []
    for line in out.splitlines():
        if folder in line:
            line = line.split(folder, 1)[1]  # the first line carries the folder: what follows it is its first entry
        m = re.match(r"^\s*(?:[^:\\]*\\)?(\*?S-1-[\d-]+|[^\s:()*]+(?: [^\s:()]+)*):\(", line)
        if not m:
            continue
        name = m.group(1)
        if name.lstrip("*").upper() == sid.upper():
            continue
        if name.split("\\")[-1].lower() == me:  # (icacls prints this account by its name, not its SID)
            continue
        if name not in names:
            names.append(name)
    return names


def library_target(parent: str) -> str:
    """The folder the library would be in for this chosen folder (no change is made to anything)."""
    return parent if os.path.basename(os.path.normpath(parent)) in (LIBRARY_FOLDER_NAME, OLD_LIBRARY_FOLDER_NAME) else os.path.join(parent, LIBRARY_FOLDER_NAME)


def _owner_sid(path: str) -> str:
    """The SID of the account that owns a folder (Windows says it; nothing is changed). "" when it cannot be read."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        adv = ctypes.WinDLL("advapi32")
        k32 = ctypes.WinDLL("kernel32")
        adv.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                              ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        adv.GetNamedSecurityInfoW.restype = wintypes.DWORD
        adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
        adv.ConvertSidToStringSidW.restype = wintypes.BOOL
        k32.LocalFree.argtypes = [ctypes.c_void_p]
        owner, sd = ctypes.c_void_p(), ctypes.c_void_p()
        rc = adv.GetNamedSecurityInfoW(path, 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(sd))  # SE_FILE_OBJECT, OWNER
        if rc != 0 or not owner.value:
            return ""
        text = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(owner, ctypes.byref(text)):
            return ""
        value = text.value or ""
        k32.LocalFree(text)
        if sd.value:
            k32.LocalFree(sd)
        return value
    except Exception:
        return ""


def check_library_folder(parent: str):
    """The captures folder a chosen folder would give: (path, "") or (None, why not). A folder on another computer is refused (nothing
    of Snapjot goes over a network), and the folder must be one the program can write in."""
    if not parent or not os.path.isabs(parent):
        return None, "Choose a folder on this computer."
    if is_network(parent):
        return None, "Snapjot keeps its library on this computer, not on a network share."
    if has_link(parent):
        return None, "That folder is a link (a junction or a symbolic link), so Snapjot does not use it as the library."
    try:
        refuse_unsafe_write(parent)
    except OSError as e:
        return None, str(e)
    target = library_target(parent)
    if has_link(target):
        return None, "The library folder would be a link (a junction or a symbolic link), so Snapjot does not use it."
    try:
        os.makedirs(target, exist_ok=True)
        probe = os.path.join(target, ".write-test")
        with open(probe, "w") as f:  # (an empty marker, no picture: removed at once)
            f.write("")
        os.remove(probe)
    except OSError as e:
        return None, "Snapjot cannot write in that folder (" + str(e) + ")."
    owner, mine = _owner_sid(target), _this_account_sid()
    if owner and mine and owner.upper() != mine.upper():  # a folder another account owns can be changed by that account: not used
        return None, "That folder belongs to another account, so Snapjot does not use it as the library."
    if not restrict_to_this_user(target):  # (after the checks: a library on a shared drive is this account's own folder, or it is not used)
        return None, "Snapjot could not make that folder private to this account (Windows did not confirm the permissions), so it was not used."
    return target, ""


def set_library_location(target: Optional[str]):
    """Keeps the library in `target` (a folder from check_library_folder), or back in the data folder when None. Nothing is moved here:
    see archive.write_backup / restore_backup, which the program uses to bring the captures along."""
    if target is None:
        try:
            os.remove(_location_file())
        except FileNotFoundError:
            pass
        _location_cache.pop(home(), None)
    else:
        _atomic_write(_location_file(), json.dumps({"captures": target}).encode("utf-8"))
        _location_cache[home()] = target
    _pictures_saved.clear()  # (not _written_level: an open window's redactions are still in the library, now in the new place)
    _entry_cache.clear()


def _atomic_write(path: str, data: bytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _save_image(img: QImage, path: str):
    """Writes a PNG beside the target, makes sure it is on the disk, then renames it over the target."""
    tmp = path + ".tmp"
    if not img.save(tmp, "PNG"):
        raise OSError("The picture could not be saved.")
    with open(tmp, "rb+") as f:
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as f:  # a file saved by a program that adds a byte-order mark is still read
        return json.load(f)


def _clean_time(v) -> float:
    try:
        t = float(v or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return t if math.isfinite(t) and 0 <= t <= MAX_TIME else 0.0


_pictures_saved: Dict[str, int] = {}  # capture id -> cache key of the picture last written, so an autosave of marks alone does not re-encode it


_written_level: Dict[str, int] = {}  # capture id -> how many redactions the picture in the library has


_holds: Dict[str, int] = {}  # capture id -> how many jobs (an export, Combine, a guide) are reading it now


class holding:
    """`with store.holding(ids):` around a job that reads these captures: while it runs, Discard may not delete them."""

    def __init__(self, ids):
        self.ids = list(ids)

    def __enter__(self):
        for i in self.ids:
            _holds[i] = _holds.get(i, 0) + 1
        return self

    def __exit__(self, *exc):
        for i in self.ids:
            if _holds.get(i, 0) <= 1:
                _holds.pop(i, None)
            else:
                _holds[i] -= 1


def is_held(cid: str) -> bool:
    return _holds.get(cid, 0) > 0


def discard_copy(doc: Document) -> str:
    """The ONE place that decides what Discard does to the library. Returns "kept" (the library copy already has every redaction: nothing
    to remove, only marks or a title are lost), "removed" (it held the picture from before a redaction made in memory, and has been
    deleted so that picture is not left behind) or "busy" (a job is reading it right now: nothing was done). Raises OSError/ValueError
    when the copy could not be removed."""
    if not lacks_redaction(doc):
        return "kept"
    if is_held(doc.id):
        return "busy"
    delete(doc.id)
    return "removed"


def lacks_redaction(doc: Document) -> bool:
    """Whether the library still holds this capture's picture from before a redaction made in memory (it is not safe to leave so)."""
    return doc.level > _written_level.get(doc.id, 0)


def capture_path(cid: str) -> str:
    if not ID_RE.fullmatch(str(cid)):
        raise ValueError("not a capture id")
    return os.path.join(captures_dir(), cid)


def _drop_preview_quiet(path: str):
    _drop_preview(path)


def _drop_preview(path: str):
    try:
        os.remove(path)
    except OSError:
        pass


def save(doc: Document, thumb: bool = True) -> str:
    """Writes the capture (picture, marks, preview). Returns its folder. This is the ONE place a capture's pixels reach the library:
    it seals the document first (a redaction is final once it is written: see Document.seal) and refuses anything unsealed."""
    doc.seal()
    if not doc.is_sealed():
        raise OSError("The picture's redactions could not be made final, so it was not written.")
    if doc.level < _written_level.get(doc.id, 0):  # an undo (or a rollback) went back before a redaction the library holds: never written
        raise OSError("The picture is from before a redaction that is already saved, so it was not written. Redactions cannot be undone.")
    folder = capture_path(doc.id)
    root = os.path.dirname(folder)
    if not library_is_default() and not os.path.isdir(root):  # a chosen library that has gone is not recreated (with inherited permissions)
        raise OSError("The library folder is missing (a disconnected drive, or a folder that was removed), so nothing was written.")
    os.makedirs(folder, exist_ok=True)
    if not doc.created:
        doc.created = time.time()
    base_png = os.path.join(folder, "base.png")
    thumb_png = os.path.join(folder, "thumb.png")
    saved_level = None
    key = doc.base.cacheKey()
    changed = _pictures_saved.get(doc.id) != key or not os.path.exists(base_png)
    backup = base_png + ".old"
    had_old = False
    if changed:
        _pictures_saved.pop(doc.id, None)
        _drop_preview(thumb_png)  # the old preview shows the picture as it was before this change: it goes before the picture is replaced
        staged = base_png + ".new"
        try:
            _save_image(doc.base, staged)  # the new picture is written beside the old one first: a failure here changes nothing
        except Exception:
            _drop_preview_quiet(staged)
            raise
        had_old = os.path.exists(base_png)
        if had_old:
            os.replace(base_png, backup)  # (kept until the document is written: put back if that fails)
        os.replace(staged, base_png)
        saved_level = doc.level  # (the disk holds this picture: recorded only once every file below is written)
    try:
        _atomic_write(os.path.join(folder, "doc.json"), doc.dumps().encode("utf-8"))
    except Exception:
        if changed:
            # the picture and the words must agree on disk: the old picture is put back with the old words, and the old preview stays gone
            if had_old:
                try:
                    os.replace(backup, base_png)
                except OSError:
                    pass
            _drop_preview(thumb_png)
        raise
    if changed and had_old:
        _drop_preview_quiet(backup)
    if thumb and (changed or not os.path.exists(thumb_png)):
        t = doc.base.scaled(THUMB, THUMB, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        try:
            _save_image(t, thumb_png)
        except Exception:  # whatever went wrong (not only the disk)
            # the old preview is of the picture as it was before this change (it may show what was redacted): it must not stay
            try:
                os.remove(thumb_png)
            except OSError:
                pass
            raise OSError("The preview could not be saved, and the old one was removed.")
    if saved_level is not None:
        _written_level[doc.id] = saved_level  # the disk holds this redaction count only now: doc.json and the preview are written too
    _pictures_saved[doc.id] = key
    return folder


def load(cid: str, track: bool = False) -> Optional[Document]:
    """The capture with this id, or None when it is missing or damaged. A read leaves the record of what the disk holds alone (so a
    capture that is open with a kept redaction is never thought to have lost it, whoever reads it: an export, a guide, Combine ...).
    Only a window that is opening the capture passes `track=True`: it starts counting redactions from the picture it was given."""
    try:
        folder = capture_path(cid)
        png = os.path.join(folder, "base.png")
        js = os.path.join(folder, "doc.json")
        if os.path.getsize(js) > MAX_JSON:
            return None
        r = QImageReader(png)
        size = r.size()
        if not size.isValid() or size.width() * size.height() > MAX_PIXELS:
            return None
        with lifted_allocation_limit():  # a long scrolling capture is bigger than Qt's default limit; this one is MAX_PIXELS, checked above
            img = r.read()
        if img.isNull():
            return None
        d = Document.from_dict(_read_json(js), img)
        d.id = cid
        level = _written_level.get(cid, 0)  # the picture on disk has the redactions the library records for it (a read never lowers that)
        d.level = level
        if track:
            _written_level[cid] = level  # a window that opens it counts from the picture it was given
        return d
    except Exception:  # whatever is wrong with this folder (even a file nested too deeply to read), it is not loadable; the others still are
        return None


_entry_cache: Dict[str, tuple] = {}  # doc.json path -> (modified, size, entry): a file that did not change is not read again


def any_capture() -> bool:
    """Whether the library holds at least one capture (without reading any of them)."""
    try:
        return any(ID_RE.fullmatch(n) and os.path.exists(os.path.join(captures_dir(), n, "doc.json")) for n in os.listdir(captures_dir()))
    except OSError:
        return False


def entries() -> List[dict]:
    """The saved captures, newest first: {id, title, created, thumb, items}. Damaged folders are left out."""
    out = []
    base = captures_dir()
    try:
        names = os.listdir(base)
    except OSError:
        return out
    for n in names:
        if not ID_RE.fullmatch(n):
            continue
        try:
            js = os.path.join(base, n, "doc.json")
            st = os.stat(js)
            if st.st_size > MAX_JSON:  # load() would refuse it, so it is not listed
                continue
            thumb = os.path.join(base, n, "thumb.png")
            cached = _entry_cache.get(js)
            if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                out.append(dict(cached[2], thumb=thumb if os.path.exists(thumb) else ""))
                continue
            data = _read_json(js)
            if not isinstance(data, dict) or data.get("schema") != 1:
                continue
            items = data.get("items")
            entry = {
                "id": n,
                "title": str(data.get("title", ""))[:MAX_TITLE],
                "created": _clean_time(data.get("created", 0)),
                "thumb": thumb if os.path.exists(thumb) else "",
                "items": len(items) if isinstance(items, list) else 0,
                "tags": clean_tags(data.get("tags")),
                "app": str(data.get("source_app", ""))[:120] if isinstance(data.get("source_app", ""), str) else "",
                "join": data["join_warning"][:600] if isinstance(data.get("join_warning"), str) else "",  # why its join is not fully trusted ("" when it is)
                "text": _searchable_text(items, data),
            }
            _entry_cache[js] = (st.st_mtime_ns, st.st_size, entry)
            out.append(entry)
        except Exception:  # one bad file must not hide the rest or stop start-up
            continue
    out.sort(key=lambda e: e["created"], reverse=True)
    return out


def entries_by_id() -> Dict[str, dict]:
    return {e["id"]: e for e in entries()}


def _searchable_text(items, data) -> str:
    """The words in a capture's notes and text marks (for searching), lower-cased and bounded."""
    parts = [str(data.get("title", ""))]
    if isinstance(items, list):
        for it in items[:2000]:
            if isinstance(it, dict) and it.get("kind") in ("pin", "text") and isinstance(it.get("text"), str):
                parts.append(it["text"])
    return " ".join(parts)[:20000].lower()


def update_meta(cid: str, tags=None, title=None) -> bool:
    """Changes the tags (and/or title) of a saved capture by rewriting its doc.json only: no picture is touched. False when the
    capture is missing or damaged."""
    try:
        js = os.path.join(capture_path(cid), "doc.json")
        if os.path.getsize(js) > MAX_JSON:
            return False
        data = _read_json(js)
        if not isinstance(data, dict) or data.get("schema") != 1:
            return False
        if tags is not None:
            data["tags"] = clean_tags(tags)
        if title is not None:
            data["title"] = str(title)[:MAX_TITLE]
        _atomic_write(js, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        _entry_cache.pop(js, None)
        return True
    except Exception:
        return False


MAX_STYLES_FILE = 400_000


def load_styles() -> dict:
    """The saved styles, favorites and themes (styles.json): always a complete, checked structure, empty when missing or damaged."""
    import styles

    try:
        p = os.path.join(home(), "styles.json")
        if not os.path.exists(p):  # the first run: nothing saved yet, so the starter theme is in use
            return styles.starter_library()
        if os.path.getsize(p) > MAX_STYLES_FILE:
            return styles.empty_library()
        raw = _read_json(p)
        lib = styles.clean_library(raw)
        if styles.has_legacy_ids(raw):  # a file from before ids: its stars are carried over, once, and the file is written with the ids
            styles.migrate_favorite_ids(lib)
            try:
                save_styles(lib)
            except OSError:
                pass  # (the ids are the same on every read, so the migration simply runs again next time)
        return lib
    except Exception:
        return styles.empty_library()


def save_styles(lib: dict):
    import styles

    os.makedirs(home(), exist_ok=True)
    _atomic_write(os.path.join(home(), "styles.json"), json.dumps(styles.clean_library(lib), ensure_ascii=False, indent=1).encode("utf-8"))


def remove_folder(folder: str, first=(), last: str = ""):
    """Removes a folder and everything in it, never following a link or junction (the link itself is removed, not what it points at). The files
    named in `first` go before anything else (the big one a player may hold: when it cannot be removed, nothing else has been touched yet) and the
    file named `last` (the one that LISTS the folder) goes after everything else: whatever stops the removal (a program that has a file open),
    the entry is still listed and still whole enough to be tried again, never an unlisted leftover. Raises OSError for the first thing that
    cannot be removed."""
    def one(path: str):
        if os.path.islink(path):
            os.unlink(path)
        elif os.path.isjunction(path):
            os.rmdir(path)
        elif os.path.isdir(path):
            for name in sorted(os.listdir(path)):
                one(os.path.join(path, name))
            os.rmdir(path)
        else:
            os.remove(path)

    for name in first:
        p = os.path.join(folder, name)
        if os.path.lexists(p):
            one(p)
    for name in sorted(os.listdir(folder)):
        if name != last:
            one(os.path.join(folder, name))
    if last and os.path.lexists(os.path.join(folder, last)):
        os.remove(os.path.join(folder, last))
    os.rmdir(folder)


def delete(cid: str) -> bool:
    """Removes a capture and everything in its folder. Only a folder directly inside the captures folder is ever removed. When something cannot
    be removed (a program has a file open) OSError is raised and the capture is still listed: its listing file (doc.json) goes last."""
    folder = capture_path(cid)
    _pictures_saved.pop(cid, None)
    _written_level.pop(cid, None)
    _entry_cache.pop(os.path.join(folder, "doc.json"), None)
    if os.path.islink(folder):
        os.unlink(folder)
        return True
    if os.path.isjunction(folder):  # a junction is not a link to Python on Windows: remove the junction itself, never what it points at
        os.rmdir(folder)
        return True
    if not os.path.isdir(folder):
        return False
    if has_link(folder) or os.path.dirname(os.path.normcase(os.path.abspath(folder))) != os.path.normcase(os.path.abspath(captures_dir())):
        return False
    remove_folder(folder, last="doc.json")
    return True


# ---- recordings (video files) --------------------------------------------------------------------------------------------------
# One folder each under <data folder>\recordings: clip.mp4 (written only by export.ClipWriter, which seals every frame), thumb.png (the first
# sealed frame) and clip.json (title, size, length, the areas that were hidden). They are not part of the captures folder, so moving the
# library or a backup does not carry big video files along.
_STARTED = time.time()  # (about when this program started: what an earlier run left behind is older than this)


def sweep_unlisted_clips() -> int:
    """Removes what a recording that never finished left behind (a power cut, a log-off, a kill): a folder under the recordings folder with no
    clip.json that is older than this run holds only an unplayable video and a preview, and nothing lists it. Never follows a link. Returns how
    many folders were removed; one that cannot be removed (something has it open) is left for the next start."""
    gone = 0
    try:
        names = os.listdir(clips_dir())
    except OSError:
        return 0
    for n in names:
        if not ID_RE.fullmatch(n):
            continue
        folder = os.path.join(clips_dir(), n)
        try:
            if os.path.islink(folder) or os.path.isjunction(folder) or not os.path.isdir(folder):
                continue
            if os.path.exists(os.path.join(folder, "clip.json")) or os.path.getmtime(folder) >= _STARTED:
                continue
            remove_folder(folder, first=("clip.mp4",), last="clip.json")
            gone += 1
        except OSError:
            continue
    return gone


def clips_dir() -> str:
    return os.path.join(home(), "recordings")


def clip_path(cid: str) -> str:
    if not ID_RE.fullmatch(str(cid)):
        raise ValueError("not a recording id")
    return os.path.join(clips_dir(), cid)


def clip_video(cid: str) -> str:
    return os.path.join(clip_path(cid), "clip.mp4")


def new_clip_id() -> str:
    import uuid

    return uuid.uuid4().hex[:12]


def write_clip_thumb(cid: str, img: QImage):
    """The preview of a recording: its first frame, which has already been through export.seal_frame (only ClipWriter calls this)."""
    t = img.scaled(THUMB, THUMB, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _save_image(t, os.path.join(clip_path(cid), "thumb.png"))


def save_clip_meta(cid: str, meta: dict):
    keep = {k: meta.get(k) for k in ("title", "created", "width", "height", "fps", "duration", "frames", "hide", "audio", "mic", "system", "camera", "note")}
    keep["title"] = str(keep.get("title") or "")[:MAX_TITLE]
    _atomic_write(os.path.join(clip_path(cid), "clip.json"), json.dumps(keep, indent=1).encode("utf-8"))


def load_clip_meta(cid: str) -> Optional[dict]:
    try:
        js = os.path.join(clip_path(cid), "clip.json")
        if os.path.getsize(js) > 100_000 or not os.path.isfile(clip_video(cid)):
            return None
        d = _read_json(js)
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    thumb = os.path.join(clip_path(cid), "thumb.png")
    try:  # (every conversion inside the try: one damaged field leaves THAT recording out of the list, never the whole window)
        hide = []
        for r in (d.get("hide") or []):
            if isinstance(r, (list, tuple)) and len(r) == 4:
                try:
                    hide.append([int(v) for v in r])
                except (TypeError, ValueError):
                    continue
        return {"id": cid, "title": str(d.get("title", ""))[:MAX_TITLE], "created": _clean_time(d.get("created", 0)),
                "width": int(d.get("width") or 0), "height": int(d.get("height") or 0), "fps": int(d.get("fps") or 0),
                "duration": int(d.get("duration") or 0), "frames": int(d.get("frames") or 0), "hide": hide[:10],
                "audio": bool(d.get("audio")), "mic": bool(d.get("mic")), "system": bool(d.get("system")), "camera": bool(d.get("camera")),
                "note": str(d.get("note") or "")[:500],
                "thumb": thumb if os.path.exists(thumb) else "", "video": clip_video(cid)}
    except (TypeError, ValueError, OverflowError):
        return None


def free_bytes(path: str = "") -> int:
    """Free space on the drive the recordings go to (a very large number when it cannot be asked)."""
    try:
        folder = path or home()
        os.makedirs(folder, exist_ok=True)
        return shutil.disk_usage(folder).free
    except Exception:
        return 1 << 60


def clip_entries() -> List[dict]:
    """The saved recordings, newest first. A folder without its video or its description is left out."""
    out = []
    try:
        names = os.listdir(clips_dir())
    except OSError:
        return out
    for n in names:
        if ID_RE.fullmatch(n):
            m = load_clip_meta(n)
            if m:
                out.append(m)
    out.sort(key=lambda e: e["created"], reverse=True)
    return out  # (all of them: a recording past some number must never be out of reach of the window that deletes them)


def rename_clip(cid: str, title: str) -> bool:
    m = load_clip_meta(cid)
    if not m:
        return False
    m["title"] = title
    save_clip_meta(cid, m)
    return True


def delete_clip(cid: str) -> bool:
    """Removes a recording and everything in its folder (only a folder directly inside the recordings folder is ever removed). The video goes
    first and clip.json (which lists it) last: when a player holds the video OSError is raised with nothing else touched and the recording is
    still listed, to be tried again."""
    folder = clip_path(cid)
    if os.path.islink(folder):
        os.unlink(folder)
        return True
    if os.path.isjunction(folder):
        os.rmdir(folder)
        return True
    if not os.path.isdir(folder) or has_link(folder) or os.path.dirname(os.path.normcase(os.path.abspath(folder))) != os.path.normcase(os.path.abspath(clips_dir())):
        return False
    remove_folder(folder, first=("clip.mp4",), last="clip.json")
    return True


def load_settings() -> Dict:
    """The settings, with anything missing or wrong replaced by the default."""
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        p = os.path.join(home(), "settings.json")
        if os.path.getsize(p) > 100_000:
            return s
        raw = _read_json(p)
    except Exception:
        return s
    if not isinstance(raw, dict):
        return s
    for key, default in DEFAULT_SETTINGS.items():
        if key == "hotkeys":
            hk = raw.get("hotkeys")
            if isinstance(hk, dict):
                for name in default:
                    v = hk.get(name)
                    if isinstance(v, str) and 0 < len(v) <= 40:
                        s["hotkeys"][name] = v
        elif key in raw and type(raw[key]) is type(default):
            v = raw[key]
            if key == "delay_seconds":
                v = min(max(v, 0), 30)
            if key == "theme":
                import skin

                v = skin.clean(v)
            if key == "pin_color" and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                continue
            if key in ("save_folder", "printed_folder") and len(v) > MAX_PATH_TEXT:
                continue
            if key == "fixed_capture_size" and v and parse_size(v) is None:
                continue
            if key == "fixed_capture_position" and v and parse_position(v) is None:
                continue
            if key == "capture_aspect" and v and parse_aspect(v) is None:
                continue
            if key == "steps_area" and v not in ("window", "screen"):
                continue
            if key == "launcher_image_mode" and v not in IMAGE_LAUNCH + ("",):
                continue
            if key == "launcher_video_mode" and v not in VIDEO_LAUNCH + ("",):
                continue
            if key == "capture_tab" and v not in ("all", "image", "video"):
                continue
            if key == "capture_all_mode" and v not in ALL_MEMORY + ("",):
                continue
            if key == "capture_effect" and v and v not in presets.EFFECT_CHOICES:
                continue
            if key == "record_fps" and (isinstance(v, bool) or v not in (10, 15, 20, 30)):
                continue
            if key == "record_countdown" and (isinstance(v, bool) or v not in (0, 3, 5)):
                continue
            if key == "record_ink_fade" and (isinstance(v, bool) or v not in (0, 3, 6, 10)):
                continue
            if key == "record_camera_corner" and v not in ("tl", "tr", "bl", "br"):
                continue
            if key == "record_camera_size" and v not in ("small", "medium", "large"):
                continue
            if key == "presets":
                v = presets.clean_list(v)
            if key == "pinned_captures":
                v = [c for c in v if isinstance(c, str) and ID_RE.fullmatch(c)][:MAX_PINNED]
            if key == "last_save_format" and v not in (".png", ".jpg", ".bmp", ".tif", ".webp", ".pdf"):
                continue
            if key == "custom_colors":
                v = [c for c in v if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)][:MAX_CUSTOM_COLORS]
            s[key] = v
    return s


def save_settings(s: Dict):
    _atomic_write(os.path.join(home(), "settings.json"), json.dumps(s, indent=1).encode("utf-8"))
