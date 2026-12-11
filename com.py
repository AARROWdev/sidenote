"""The one place Sidenote talks to Windows' COM objects by hand (no Python binding package, so no asyncio, socket or ssl module):
text recognition (ocr.py), UI Automation (uia.py), video and audio (mf.py, wasapi.py).

A COM object is a pointer whose first field points to a table of methods. `Obj` wraps one such pointer and
  * calls a method by its place in the table (`call`, which gives the raw HRESULT; `call_ok`, which raises ComError on a failure),
  * lets go of it exactly once (`release` is safe to repeat; `with Obj(...) as o:` releases on every way out; a forgotten one is
    released when it is collected, as a safety net at run time, and NOTED in `forgotten()`: the tests fail on a note, because a count of live
    objects after a garbage collection cannot see a forgotten release, only an object still referenced),
  * counts every live object (`live_count`), so a test can prove that a whole run, including a failed one, left none behind.
Nothing here reaches the network or any device: what the objects do is up to the module that asks for them.
"""
from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import POINTER, byref, c_int32, c_void_p
from typing import Dict, List

_lock = threading.Lock()
_live: Dict[int, str] = {}  # id of each unreleased Obj -> what it is (for the leak test and for a message)
_forgotten: List[str] = []  # what each object that was released by the garbage collector (nobody released it) was


class ComError(OSError):
    """A COM call that failed; `.hr` is the HRESULT as an unsigned number."""

    def __init__(self, what: str, hr: int):
        self.hr = hr & 0xFFFFFFFF
        super().__init__(f"{what} failed (0x{self.hr:08X})")


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


def guid(text: str) -> GUID:
    """A GUID from "{xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx}" (braces optional)."""
    p = text.strip().strip("{}").split("-")
    if [len(x) for x in p] != [8, 4, 4, 4, 12]:
        raise ValueError("bad GUID " + text)
    try:
        int("".join(p), 16)
    except ValueError:
        raise ValueError("bad GUID " + text) from None
    g = GUID()
    g.a, g.b, g.c = int(p[0], 16), int(p[1], 16), int(p[2], 16)
    tail = bytes.fromhex(p[3] + p[4])
    for i in range(8):
        g.d[i] = tail[i]
    return g


def check(hr: int, what: str):
    """Raises ComError (an OSError) when `hr` is a failure code; a success or "false" code passes."""
    if hr < 0:
        raise ComError(what, hr)


_prototypes: dict = {}


class Obj:
    """One COM interface pointer that this program owns (one reference to give back)."""

    def __init__(self, ptr, name: str = ""):
        self.ptr = c_void_p(ptr.value if hasattr(ptr, "value") else ptr)
        if not self.ptr.value:
            raise OSError("a null interface pointer")
        self.name = name
        with _lock:
            _live[id(self)] = name or "COM object"

    # ---- calling ----
    def call(self, index: int, argtypes, *args) -> int:
        """Calls the method at `index` of the object's table (3 and up are the interface's own; 0-2 are QueryInterface, AddRef, Release).
        Returns the raw HRESULT."""
        if not self.ptr.value:
            raise OSError(f"{self.name or 'COM object'} was already released")
        vtbl = ctypes.cast(self.ptr, POINTER(POINTER(c_void_p)))[0]
        key = tuple(argtypes)
        proto = _prototypes.get(key)
        if proto is None:
            proto = _prototypes[key] = ctypes.WINFUNCTYPE(c_int32, c_void_p, *argtypes)
        return proto(vtbl[index])(self.ptr, *args)

    def call_ok(self, index: int, argtypes, *args, what: str = "") -> int:
        hr = self.call(index, argtypes, *args)
        check(hr, what or f"{self.name or 'COM object'} method {index}")
        return hr

    def query(self, iid: GUID, name: str = "") -> "Obj":
        out = c_void_p()
        self.call_ok(0, [POINTER(GUID), POINTER(c_void_p)], byref(iid), byref(out), what="QueryInterface")
        return Obj(out, name)

    def get_pointer(self, index: int, name: str = "") -> "Obj":
        """For a method whose only argument is an out pointer to another interface."""
        out = c_void_p()
        self.call_ok(index, [POINTER(c_void_p)], byref(out), what=f"method {index}")
        return Obj(out, name)

    # ---- letting go ----
    def release(self):
        if self.ptr and self.ptr.value:
            ptr, self.ptr = self.ptr, c_void_p(0)
            with _lock:
                _live.pop(id(self), None)
            vtbl = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
            ctypes.WINFUNCTYPE(ctypes.c_uint32, c_void_p)(vtbl[2])(ptr)

    @property
    def alive(self) -> bool:
        return bool(self.ptr and self.ptr.value)

    def __enter__(self) -> "Obj":
        return self

    def __exit__(self, *exc):
        self.release()
        return False

    def __del__(self):
        try:
            if self.ptr and self.ptr.value:
                with _lock:
                    _forgotten.append(self.name or "COM object")
            self.release()
        except Exception:
            pass


def take(out: c_void_p, name: str = ""):
    """An Obj from an out pointer a call filled in, or None when it stayed null."""
    return Obj(out, name) if out.value else None


class Bag:
    """A group of objects released together, newest first, on every way out (`with Bag() as bag:`; `bag.add(obj)` keeps it)."""

    def __init__(self):
        self.items: List[Obj] = []

    def add(self, obj):
        if obj is not None:
            self.items.append(obj)
        return obj

    def release_all(self):
        while self.items:
            try:
                self.items.pop().release()
            except Exception:
                pass

    def __enter__(self) -> "Bag":
        return self

    def __exit__(self, *exc):
        self.release_all()
        return False


# ---- bookkeeping for the leak test ----
def live_count() -> int:
    with _lock:
        return len(_live)


def live_names() -> List[str]:
    with _lock:
        return sorted(_live.values())


def forgotten() -> List[str]:
    """The objects nobody released (the garbage collector did): a forgotten release a count of live objects cannot show."""
    with _lock:
        return list(_forgotten)


# ---- starting COM on a thread ----
_local = threading.local()


def ensure_apartment(multithreaded: bool = True):
    """Starts COM on the calling thread once (a thread Qt already started it on answers "already started": that is fine)."""
    if sys.platform != "win32" or getattr(_local, "started", False):
        return
    hr = ctypes.WinDLL("ole32").CoInitializeEx(None, 0 if multithreaded else 2)  # (a private copy of the library: see uia.py)
    if (hr & 0xFFFFFFFF) not in (0, 1, 0x80010106):  # started, was already started, or was started the other way (Qt's own: COM works either way)
        raise ComError("CoInitializeEx", hr)
    _local.started = True  # (left running for the life of the thread: a thread that ends takes it with it)


def free_bstr(ptr):
    if ptr:
        ctypes.windll.oleaut32.SysFreeString(ctypes.c_void_p(ptr))
