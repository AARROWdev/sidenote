"""Scanners and cameras, through Windows Image Acquisition (WIA 2.0: a service of Windows itself; nothing here reaches the network).

Two things are asked of it: the NAMES of the scanners and cameras on this computer, and one picture from one of them. The COM calls are made
by hand through ctypes (com.py; no extra package), like uia.py. The device's own dialog is never used: the resolution and the color choice are
written to the device's item, then Windows hands the picture over (IWiaTransfer) into a file in a folder the caller made for it. The file name
is Sidenote's own, never one the device suggests.

The two functions that really reach Windows are `_list` and `_acquire`; tests replace them (and test the rest against made-up COM objects).
Both are slow and can stall on a device that does not answer: callers run them on a thread of their own (scanjob.py).
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
from ctypes import POINTER, byref, c_int32, c_ubyte, c_uint16, c_uint32, c_ulong, c_ulonglong, c_void_p
from dataclasses import dataclass
from typing import Callable, List, Optional

import com

CLSID_WIA_DEV_MGR2 = "{B6C292BC-7C88-41EE-8B54-8EC92617E599}"
IID_WIA_DEV_MGR2 = "{79C07CF1-CBDD-41EE-8EC3-F00080CADA7A}"
IID_PROPERTY_STORAGE = "{98B5E8A0-29CC-491A-AAC0-E6DB4FDCCEB6}"
IID_TRANSFER = "{C39D6942-2F4E-4D04-92FE-4EF4D3A1DE5A}"
IID_TRANSFER_CALLBACK = "{27D4EAAF-28A6-4CA5-9AAB-E678168B9527}"
IID_UNKNOWN = "{00000000-0000-0000-C000-000000000046}"
CATEGORY_FLATBED = "{FB607B1F-43F3-488B-855B-FB703EC342A6}"
NOT_PICTURES = ("{FC65016D-9202-43DD-91A7-64C2954CFB8B}",  # imprinter
                "{47102CC3-127F-4771-ADFC-991AB8EE1E97}",  # endorser
                "{36E178A0-473F-494B-AF8F-6C3F6D7486FC}",  # barcode reader
                "{8FAA1A6D-9C8A-42CD-98B3-EE9700CBC74F}",  # patch code reader
                "{3B86C1EC-71BC-4645-B4D5-1B19DA2BE978}")  # MICR reader (parts of a feeder that read marks and give no picture)
FORMAT_BMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
FORMAT_PNG = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}"

# method places (counted from IUnknown's three) in each interface, from wia_lh.h
M_ENUM_DEVICE_INFO, M_CREATE_DEVICE = 3, 4  # IWiaDevMgr2
M_NEXT = 3  # IEnumWIA_DEV_INFO and IEnumWiaItem2
M_ENUM_CHILD_ITEMS, M_GET_ITEM_CATEGORY, M_GET_ITEM_TYPE = 5, 7, 8  # IWiaItem2
M_READ_MULTIPLE, M_WRITE_MULTIPLE = 3, 4  # IWiaPropertyStorage
M_DOWNLOAD = 3  # IWiaTransfer

WIA_DEVINFO_ENUM_LOCAL = 0x10
# device properties and item properties (wiadef.h)
P_DEV_ID, P_DEV_DESC, P_DEV_TYPE, P_DEV_NAME = 2, 4, 5, 7
P_DATATYPE, P_FORMAT = 4103, 4106
P_XRES, P_YRES, P_XPOS, P_YPOS, P_XEXTENT, P_YEXTENT, P_MAX_H, P_MAX_V = 6147, 6148, 6149, 6150, 6151, 6152, 6165, 6166
DATA_GRAY, DATA_COLOR = 2, 3
# item types
T_IMAGE, T_FILE, T_FOLDER, T_ROOT, T_DEVICE, T_DELETED, T_DISCONNECTED, T_TRANSFER = 0x1, 0x2, 0x4, 0x8, 0x40, 0x80, 0x100, 0x2000
# device types: the kind is the HIGH word of the device's type (Sti.h GET_STIDEVICE_TYPE), the subtype the low word
KIND_SCANNER, KIND_CAMERA = 1, 2
T_VIDEO, T_AUDIO = 0x10000, 0x20  # (item types a camera may hold that are not pictures)
MSG_END_OF_STREAM = 2
VT_I4, VT_UI4, VT_BSTR, VT_LPWSTR, VT_CLSID = 3, 19, 8, 31, 72
PRSPEC_PROPID = 1
S_FALSE = 1
E_ABORT, E_NOINTERFACE, E_FAIL = -2147467260, -2147467262, -2147467259

MAX_DEVICES = 16
MAX_NAME = 80
MAX_ITEMS = 2000  # the pictures of a camera that are looked through for the newest
MAX_DEPTH = 3  # folders inside folders on a camera
MAX_IMAGE_BYTES = 400 * 1024 * 1024  # what a device may write into the file (a 600 dpi A3 color page is about 140 MB)

NO_DEVICE = "No scanner or camera was found."


class ScanError(Exception):
    """Something a person should be told, in a plain sentence (`str(e)`)."""


class Canceled(ScanError):
    pass


@dataclass(frozen=True)
class Device:
    id: str  # what finds the same device again (never shown)
    name: str  # what the person sees
    kind: str  # "scanner" or "camera"


# What Windows says when a device cannot give a picture (HRESULT -> a sentence).
_WHY = {
    0x80210001: "The scanner reported an error. Try again.",
    0x80210002: "Paper is jammed in the scanner.",
    0x80210003: "There is no paper in the scanner.",
    0x80210004: "The scanner has a paper problem.",
    0x80210005: "The scanner is turned off or not connected.",
    0x80210006: "The scanner is busy. Try again in a moment.",
    0x80210007: "The scanner is still warming up. Try again in a moment.",
    0x80210008: "The scanner needs attention (look at its lights or its screen).",
    0x80210009: "That picture was deleted from the device.",
    0x8021000A: "Sidenote could not talk to the scanner or camera. Check the cable.",
    0x8021000D: "Another program is using the scanner or camera.",
    0x8021000E: "The scanner's driver stopped working.",
    0x80210010: "The cover of the scanner is open.",
    0x80210011: "The lamp of the scanner is off.",
    0x80210015: NO_DEVICE,
    0x80210014: "The scanner fed several pages at once.",
}


def explain(hr: int) -> str:
    """A plain sentence for a failure code."""
    hr &= 0xFFFFFFFF
    return _WHY.get(hr, "The scanner or camera did not give a picture (Windows error 0x%08X)." % hr)


# ---- PROPVARIANT / PROPSPEC (made by hand) ----
class _VarData(ctypes.Union):
    _fields_ = [("l", c_int32), ("ul", c_uint32), ("p", c_void_p), ("raw", c_ubyte * 16)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", c_uint16), ("r1", c_uint16), ("r2", c_uint16), ("r3", c_uint16), ("u", _VarData)]


class _SpecData(ctypes.Union):
    _fields_ = [("propid", c_uint32), ("name", c_void_p)]


class PROPSPEC(ctypes.Structure):
    _fields_ = [("kind", c_uint32), ("u", _SpecData)]


class TransferParams(ctypes.Structure):
    _fields_ = [("message", c_int32), ("percent", c_int32), ("bytes", c_ulonglong), ("hr", c_int32)]


_ole32 = None
_oleaut = None
_shlwapi = None


def _libs():
    """Private copies of the libraries with their argument types set (the shared windll ones would be changed for the whole program)."""
    global _ole32, _oleaut, _shlwapi
    if _ole32 is None:
        o = ctypes.WinDLL("ole32")
        o.CoCreateInstance.argtypes = [POINTER(com.GUID), c_void_p, c_uint32, POINTER(com.GUID), POINTER(c_void_p)]
        o.CoCreateInstance.restype = c_int32
        o.PropVariantClear.argtypes = [POINTER(PROPVARIANT)]
        o.PropVariantClear.restype = c_int32
        a = ctypes.WinDLL("oleaut32")
        a.SysAllocString.argtypes = [ctypes.c_wchar_p]
        a.SysAllocString.restype = c_void_p
        a.SysFreeString.argtypes = [c_void_p]
        a.SysFreeString.restype = None
        s = ctypes.WinDLL("shlwapi")
        s.SHCreateStreamOnFileEx.argtypes = [ctypes.c_wchar_p, c_uint32, c_uint32, c_int32, c_void_p, POINTER(c_void_p)]
        s.SHCreateStreamOnFileEx.restype = c_int32
        _ole32, _oleaut, _shlwapi = o, a, s
    return _ole32, _oleaut, _shlwapi


def _clean_name(text: str) -> str:
    text = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return " ".join(text.split())[:MAX_NAME]


# ---- reading and writing properties ----
def _read(stor: "com.Obj", ids) -> dict:
    """{property id: value} for the ids that could be read (a whole number, or text). Nothing else is read."""
    ole = _libs()[0]
    n = len(ids)
    specs = (PROPSPEC * n)()
    for i, pid in enumerate(ids):
        specs[i].kind, specs[i].u.propid = PRSPEC_PROPID, pid
    vals = (PROPVARIANT * n)()
    got = {}
    hr = stor.call(M_READ_MULTIPLE, [c_ulong, POINTER(PROPSPEC), POINTER(PROPVARIANT)], n, specs, vals)
    try:
        if hr < 0:
            return got
        for i, pid in enumerate(ids):
            v = vals[i]
            if v.vt in (VT_I4, VT_UI4):
                got[pid] = int(v.u.l) if v.vt == VT_I4 else int(v.u.ul)
            elif v.vt in (VT_BSTR, VT_LPWSTR) and v.u.p:
                got[pid] = ctypes.wstring_at(v.u.p)
    finally:
        for i in range(n):
            ole.PropVariantClear(byref(vals[i]))
    return got


def _write_int(stor: "com.Obj", pid: int, value: int) -> int:
    """Writes one whole-number property; returns the HRESULT (a failure is the caller's to judge)."""
    spec = PROPSPEC()
    spec.kind, spec.u.propid = PRSPEC_PROPID, pid
    var = PROPVARIANT()
    var.vt, var.u.l = VT_I4, int(value)
    return stor.call(M_WRITE_MULTIPLE, [c_ulong, POINTER(PROPSPEC), POINTER(PROPVARIANT), c_uint32], 1, byref(spec), byref(var), 2)


def _write_guid(stor: "com.Obj", pid: int, text: str) -> int:
    spec = PROPSPEC()
    spec.kind, spec.u.propid = PRSPEC_PROPID, pid
    g = com.guid(text)  # (owned here: the variant only points at it and is never cleared)
    var = PROPVARIANT()
    var.vt, var.u.p = VT_CLSID, ctypes.cast(byref(g), c_void_p).value
    return stor.call(M_WRITE_MULTIPLE, [c_ulong, POINTER(PROPSPEC), POINTER(PROPVARIANT), c_uint32], 1, byref(spec), byref(var), 2)


def _same_guid(a, b) -> bool:
    return ctypes.string_at(ctypes.addressof(a), 16) == ctypes.string_at(ctypes.addressof(b), 16)


# ---- the object Windows calls back while a picture arrives ----
class _Callback:
    """IWiaTransferCallback, made by hand: Windows asks for a stream to write the picture into (one file, in the caller's folder, with a name this
    program chose) and tells how far it is. `cancel` set: the next progress message answers "stop"."""

    def __init__(self, path: str, cancel: threading.Event, beat: Callable[[], None]):
        self.path, self.cancel, self.beat = path, cancel, beat
        self.refs = 1
        self.streams = 0  # streams handed out (a second page of a feeder is refused: one picture is asked for)
        self.ended = 0  # streams Windows said were complete
        self.bytes = 0
        sig = ctypes.WINFUNCTYPE
        self._fns = (
            sig(c_int32, c_void_p, POINTER(com.GUID), POINTER(c_void_p))(self._query),
            sig(c_uint32, c_void_p)(self._add),
            sig(c_uint32, c_void_p)(self._release),
            sig(c_int32, c_void_p, c_int32, POINTER(TransferParams))(self._progress),
            sig(c_int32, c_void_p, c_int32, c_void_p, c_void_p, POINTER(c_void_p))(self._next_stream),
        )
        self._table = (c_void_p * 5)(*[ctypes.cast(f, c_void_p).value for f in self._fns])
        self._obj = c_void_p(ctypes.addressof(self._table))
        self.ptr = c_void_p(ctypes.addressof(self._obj))
        self._known = (com.guid(IID_UNKNOWN), com.guid(IID_TRANSFER_CALLBACK))
        with _callbacks_lock:
            _callbacks.append(self)  # (alive until Windows has let go of it, whatever the caller does)

    def _query(self, this, iid, out):
        try:
            if any(_same_guid(iid.contents, k) for k in self._known):
                out[0] = self.ptr.value
                self.refs += 1
                return 0
        except Exception:
            pass
        out[0] = None
        return E_NOINTERFACE

    def _add(self, this):
        self.refs += 1
        return self.refs

    def _release(self, this):
        self.refs -= 1
        left = self.refs
        if left <= 0:
            with _callbacks_lock:
                if self in _callbacks:
                    _callbacks.remove(self)
        return max(left, 0)

    def _progress(self, this, flags, params):
        try:
            self.beat()
            if params:
                if params.contents.message == MSG_END_OF_STREAM:
                    self.ended += 1
                self.bytes = max(self.bytes, int(params.contents.bytes))
            if self.cancel.is_set() or self.bytes > MAX_IMAGE_BYTES:
                return S_FALSE
            return 0
        except Exception:
            return E_FAIL

    def _next_stream(self, this, flags, item_name, full_name, out):
        try:
            self.beat()
            if self.cancel.is_set() or self.streams >= 1:
                out[0] = None
                return E_ABORT  # (only the first page is wanted)
            stream = c_void_p()
            # create / write / share like anyone: Windows writes into it, and the file is read after Windows has let go of the stream
            hr = _libs()[2].SHCreateStreamOnFileEx(self.path, 0x1000 | 0x2 | 0x40, 0x80, 1, None, byref(stream))
            if hr < 0 or not stream.value:
                out[0] = None
                return hr if hr < 0 else E_FAIL
            self.streams += 1
            out[0] = stream.value  # (the one reference goes to Windows)
            return 0
        except Exception:
            out[0] = None
            return E_FAIL


_callbacks: list = []
_callbacks_lock = threading.Lock()


# ---- one session with the device manager (one per thread: COM objects belong to the thread that made them) ----
class _Session:
    def __init__(self, mgr: Optional["com.Obj"] = None):
        """(`mgr` is given only by the tests, with a made-up object.)"""
        if mgr is not None:
            self.mgr = mgr
            return
        com.ensure_apartment()
        ole = _libs()[0]
        out = c_void_p()
        # (CLSCTX_LOCAL_SERVER: the WIA service)
        com.check(ole.CoCreateInstance(byref(com.guid(CLSID_WIA_DEV_MGR2)), None, 4, byref(com.guid(IID_WIA_DEV_MGR2)), byref(out)), "CoCreateInstance WIA")
        self.mgr = com.Obj(out, "IWiaDevMgr2")

    def close(self):
        self.mgr.release()

    # ---- the list ----
    def devices(self) -> List[Device]:
        found: List[Device] = []
        with com.Bag() as bag:
            out = c_void_p()
            self.mgr.call_ok(M_ENUM_DEVICE_INFO, [c_int32, POINTER(c_void_p)], WIA_DEVINFO_ENUM_LOCAL, byref(out), what="EnumDeviceInfo")
            if not out.value:
                return found
            enum = bag.add(com.Obj(out, "IEnumWIA_DEV_INFO"))
            while len(found) < MAX_DEVICES:
                item = c_void_p()
                got = c_ulong()
                hr = enum.call(M_NEXT, [c_ulong, POINTER(c_void_p), POINTER(c_ulong)], 1, byref(item), byref(got))
                if hr != 0 or got.value != 1 or not item.value:
                    if hr < 0:
                        raise com.ComError("EnumDeviceInfo.Next", hr)
                    break
                with com.Obj(item, "IWiaPropertyStorage") as stor:
                    props = _read(stor, (P_DEV_ID, P_DEV_NAME, P_DEV_DESC, P_DEV_TYPE))
                dev_id = props.get(P_DEV_ID) or ""
                kind = {KIND_SCANNER: "scanner", KIND_CAMERA: "camera"}.get((int(props.get(P_DEV_TYPE, 0)) >> 16) & 0xFFFF)
                name = _clean_name(props.get(P_DEV_NAME) or props.get(P_DEV_DESC))
                if dev_id and kind and name:  # (a webcam, a video source or a device with no name is not offered)
                    found.append(Device(dev_id, name, kind))
        return found

    # ---- one picture ----
    def acquire(self, device_id: str, dpi: int, color: bool, folder: str, cancel: threading.Event, beat: Callable[[], None]) -> str:
        """One picture from the device into `folder`; the path of the file. Raises ScanError (or Canceled) with a sentence."""
        oleaut = _libs()[1]
        kind = next((d.kind for d in self.devices() if d.id == device_id), "")
        if not kind:
            raise ScanError("That scanner or camera is not there any more.")
        _check(cancel)
        with com.Bag() as bag:
            bstr = oleaut.SysAllocString(device_id)
            root = c_void_p()
            try:
                hr = self.mgr.call(M_CREATE_DEVICE, [c_int32, c_void_p, POINTER(c_void_p)], 0, bstr, byref(root))
            finally:
                oleaut.SysFreeString(bstr)
            if hr < 0 or not root.value:
                raise ScanError(explain(hr) if hr < 0 else NO_DEVICE)
            root_obj = bag.add(com.Obj(root, "IWiaItem2"))
            beat()
            _check(cancel)
            item = self._choose(root_obj, kind, bag)
            if item is None:
                raise ScanError("The device has nothing to scan or no picture on it.")
            stor = bag.add(item.query(com.guid(IID_PROPERTY_STORAGE), "IWiaPropertyStorage"))
            fmt = self._set_up(stor, dpi, color) if kind == "scanner" else "img"  # (a camera's picture is taken as it is: no resolution, no color choice)
            path = os.path.join(folder, "scan." + fmt)
            xfer = bag.add(item.query(com.guid(IID_TRANSFER), "IWiaTransfer"))
            cb = _Callback(path, cancel, beat)
            try:
                hr = xfer.call(M_DOWNLOAD, [c_int32, c_void_p], 0, cb.ptr)
            finally:
                cb._release(None)  # (the reference this function made; Windows has its own until it is done)
            if cancel.is_set():
                raise Canceled("Canceled.")
            if cb.bytes > MAX_IMAGE_BYTES:
                raise ScanError("The picture was larger than Sidenote takes (400 MB), so it was stopped. Choose a lower resolution or the gray choice and try again.")
            if cb.ended < 1:  # (nothing complete arrived)
                raise ScanError(explain(hr) if hr < 0 else "The scanner or camera did not give a picture.")
            if not os.path.isfile(path):
                raise ScanError("The scanner or camera did not give a picture.")
            return path

    def _set_up(self, stor: "com.Obj", dpi: int, color: bool) -> str:
        """The resolution, the color choice and the whole area, and a picture format that is a plain file (PNG, else BMP). Returns the file's ending.
        (Qt reads what a file holds, whatever its ending: "img" is used for a picture of the device's own format.)"""
        for pid in (P_XRES, P_YRES):
            hr = _write_int(stor, pid, dpi)
            if hr < 0:
                raise ScanError(f"This scanner does not take {dpi} dpi. Choose another resolution.")
        if _write_int(stor, P_DATATYPE, DATA_COLOR if color else DATA_GRAY) < 0:
            raise ScanError("This scanner does not do " + ("color." if color else "gray."))
        # (after a new resolution the old area is in the old pixels: the whole bed is asked for again, in pixels of this resolution)
        size = _read(stor, (P_MAX_H, P_MAX_V))
        if size.get(P_MAX_H, 0) > 0 and size.get(P_MAX_V, 0) > 0:
            _write_int(stor, P_XPOS, 0)
            _write_int(stor, P_YPOS, 0)
            _write_int(stor, P_XEXTENT, size[P_MAX_H] * dpi // 1000)
            _write_int(stor, P_YEXTENT, size[P_MAX_V] * dpi // 1000)
        if _write_guid(stor, P_FORMAT, FORMAT_PNG) >= 0:
            return "png"
        if _write_guid(stor, P_FORMAT, FORMAT_BMP) >= 0:
            return "bmp"
        return "bmp"  # (the device's own format: Qt reads what the file holds, not what it is called)

    def _choose(self, root: "com.Obj", kind: str, bag: "com.Bag"):
        """The item to take the picture from, kept in `bag`: of a scanner, its flatbed (else the first part that gives pictures); of a camera, the
        newest picture. Everything else that was looked at is let go of."""
        scan = com.Bag()
        best = [None, 99]  # [object, rank]
        seen = [0]
        flat = com.guid(CATEGORY_FLATBED)
        not_pictures = [com.guid(g) for g in NOT_PICTURES]

        def consider(parent, depth):
            out = c_void_p()
            if parent.call(M_ENUM_CHILD_ITEMS, [c_void_p, POINTER(c_void_p)], None, byref(out)) < 0 or not out.value:
                return False
            enum = scan.add(com.Obj(out, "IEnumWiaItem2"))
            while seen[0] < MAX_ITEMS:
                nxt = c_void_p()
                got = c_ulong()
                hr = enum.call(M_NEXT, [c_ulong, POINTER(c_void_p), POINTER(c_ulong)], 1, byref(nxt), byref(got))
                if hr != 0 or got.value != 1 or not nxt.value:
                    return False
                seen[0] += 1
                obj = com.Obj(nxt, "IWiaItem2")
                keep = False
                try:
                    t = c_int32()
                    if obj.call(M_GET_ITEM_TYPE, [POINTER(c_int32)], byref(t)) < 0:
                        continue
                    t = t.value
                    if t & (T_DELETED | T_DISCONNECTED):
                        continue
                    if t & T_FOLDER:
                        if depth < MAX_DEPTH and consider(obj, depth + 1):
                            return True
                        if not t & T_TRANSFER or kind == "camera":  # (a scanner's feeder is a folder that can also be transferred from: it is a candidate itself; a camera's folder never gives one picture)
                            continue
                    if not t & (T_TRANSFER | T_IMAGE | T_FILE):
                        continue
                    if kind == "camera" and t & (T_VIDEO | T_AUDIO):  # a phone's last item may be a video or a sound: only pictures are taken
                        continue
                    if kind == "camera":  # the newest is the last one listed (WIA does not say so: this is how cameras list them)
                        keep, rank = True, 0
                    else:
                        cat = com.GUID()
                        known = obj.call(M_GET_ITEM_CATEGORY, [POINTER(com.GUID)], byref(cat)) >= 0
                        if known and any(_same_guid(cat, g) for g in not_pictures):
                            continue  # (a barcode reader or an imprinter of a feeder gives no picture)
                        is_flat = known and _same_guid(cat, flat)
                        rank = 0 if is_flat else 1
                        keep = rank < best[1]
                    if keep:
                        if best[0] is not None:
                            best[0].release()
                        best[0], best[1] = obj, rank
                        if kind == "scanner" and rank == 0:
                            return True
                finally:
                    if not keep:
                        obj.release()
            return False

        try:
            consider(root, 0)
        finally:
            scan.release_all()
        return bag.add(best[0])


def _check(cancel: threading.Event):
    if cancel.is_set():
        raise Canceled("Canceled.")


# ---- what the rest of the program calls (tests replace these two) ----
def _list() -> List[Device]:
    """THE call that lists the devices (tests replace it)."""
    if sys.platform != "win32":
        return []
    s = _Session()
    try:
        return s.devices()
    finally:
        s.close()


def _acquire(device_id: str, dpi: int, color: bool, folder: str, cancel: threading.Event, beat: Callable[[], None]) -> str:
    """THE call that takes one picture into `folder` (tests replace it). Returns the file's path."""
    if sys.platform != "win32":
        raise ScanError("Scanners and cameras need Windows.")
    s = _Session()
    try:
        return s.acquire(device_id, dpi, color, folder, cancel, beat)
    finally:
        s.close()


def list_devices() -> List[Device]:
    """The scanners and cameras on this computer (names only; nothing is opened). Raises ScanError with a sentence."""
    try:
        return list(_list())
    except ScanError:
        raise
    except com.ComError as e:
        raise ScanError("Windows could not list the scanners and cameras (" + str(e) + ").") from None
    except OSError as e:
        raise ScanError("Windows could not list the scanners and cameras (" + str(e) + ").") from None


def acquire(device_id: str, dpi: int, color: bool, folder: str, cancel: Optional[threading.Event] = None,
            beat: Optional[Callable[[], None]] = None) -> str:
    """One picture from the device, written as a file into `folder`; the file's path. Raises ScanError (Canceled when stopped) with a sentence."""
    cancel = cancel or threading.Event()
    try:
        return _acquire(device_id, int(dpi), bool(color), folder, cancel, beat or (lambda: None))
    except ScanError:
        raise
    except com.ComError as e:
        raise ScanError(explain(e.hr)) from None
    except OSError as e:
        raise ScanError("The scanner or camera did not give a picture (" + str(e) + ").") from None
