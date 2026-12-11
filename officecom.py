"""Putting a picture into the Word, PowerPoint or Excel file that is OPEN right now, with Windows' own automation of the Office the person already runs
(late-bound IDispatch through the one COM layer, com.py: no Office library is needed to build or run this, and nothing is started: only an Office program that
is already open is spoken to).

What goes in is a PNG that `export.save_image` made (so the redactions are final first, the one gate), embedded in the document (not linked); the copy the
program is handed is removed as soon as the call has ended. Nothing here touches the network; it talks to a program on this computer.

  Word        -> at the cursor, in the front document
  PowerPoint  -> on a NEW blank slide at the end of the front presentation (nothing already there is changed)
  Excel       -> on the active sheet, at the active cell

`send_picture(kind, path)` returns a sentence of what was done, or raises OfficeError with a sentence. Tests hand in a made-up opener.
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import POINTER, byref, c_double, c_int16, c_int32, c_int64, c_uint16, c_uint32, c_void_p
from typing import Callable, Dict, Optional

import com

APPS: Dict[str, tuple] = {
    "word": ("Word.Application", "Word"),
    "powerpoint": ("PowerPoint.Application", "PowerPoint"),
    "excel": ("Excel.Application", "Excel"),
}
POINTS_PER_PIXEL = 0.75  # a picture of this many pixels is shown at 96 dpi: 72 points to the inch
PPT_LAYOUT_BLANK = 12
EXCEL_MAX_WIDTH, EXCEL_MAX_HEIGHT = 600.0, 450.0  # points: the biggest a picture is put on a sheet (about what a normal window shows)
WD_COLLAPSE_END = 0  # Word's wdCollapseEnd: a range made empty at its end
IID_IDISPATCH = "{00020400-0000-0000-C000-000000000046}"
IID_NULL = "{00000000-0000-0000-0000-000000000000}"
LOCALE_USER_DEFAULT = 0x0400
DISP_E_EXCEPTION = 0x80020009
DISP_E_PARAMNOTFOUND = 0x80020004
RPC_E_CALL_REJECTED = 0x80010001
RPC_E_SERVERCALL_RETRYLATER = 0x8001010A
DISP_E_UNKNOWNNAME = 0x80020006
MK_E_UNAVAILABLE = 0x800401E3  # the program is not in the table of running programs: it is not open
EXCEL_BUSY_EDITING = 0x800AC472  # Excel: a cell is being edited (or a dialog is open): it answers busy
BUSY = {RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER, EXCEL_BUSY_EDITING}  # "try again when the dialog is closed"
GONE = {0x80010007, 0x80010012, 0x80010108, 0x800706BA, 0x800706BE}  # the program was closed, died or dropped the connection mid-call
DISPATCH_METHOD, DISPATCH_PROPERTYGET, DISPATCH_PROPERTYPUT = 1, 2, 4
DISPID_PROPERTYPUT = -3
VT_EMPTY, VT_NULL, VT_I2, VT_I4, VT_R4, VT_R8, VT_BSTR, VT_DISPATCH, VT_ERROR, VT_BOOL, VT_UNKNOWN, VT_I8 = 0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 13, 20


class OfficeError(Exception):
    """The picture could not be put in; the message is a sentence for the person."""


def explain(code: int, what: str = "", program: str = "The program") -> str:
    """The sentence for a failed call, the same wherever in the conversation it failed (the first look-up of a name, the call itself, or reaching the program):
    busy (a dialog is open: close it), gone (closed or stopped answering), a name it does not know, or the plain code."""
    code &= 0xFFFFFFFF
    if code in BUSY:
        return f"{program} is busy (is a dialog open in it, or a cell being edited?). Close the dialog and try again."
    if code in GONE:
        return f"{program} was closed or stopped answering. Open it again and try again."
    if code == DISP_E_UNKNOWNNAME:
        return f"{program} does not know '{what}' (it may be a version that works differently)."
    return f"{program} did not accept '{what}' (0x{code:08X})." if what else f"{program} did not answer (0x{code:08X})."


class _Missing:
    def __repr__(self):
        return "MISSING"


MISSING = _Missing()  # an argument left out (the program uses its own default)


class _VU(ctypes.Union):
    _fields_ = [("ll", c_int64), ("l", c_int32), ("i", c_int16), ("d", c_double), ("p", c_void_p), ("rec", c_void_p * 2)]


class VARIANT(ctypes.Structure):
    _fields_ = [("vt", c_uint16), ("r1", c_uint16), ("r2", c_uint16), ("r3", c_uint16), ("u", _VU)]


class DISPPARAMS(ctypes.Structure):
    _fields_ = [("rgvarg", POINTER(VARIANT)), ("rgdispidNamedArgs", POINTER(c_int32)), ("cArgs", c_uint32), ("cNamedArgs", c_uint32)]


class EXCEPINFO(ctypes.Structure):
    _fields_ = [("wCode", c_uint16), ("wReserved", c_uint16), ("bstrSource", c_void_p), ("bstrDescription", c_void_p), ("bstrHelpFile", c_void_p),
                ("dwHelpContext", c_uint32), ("pvReserved", c_void_p), ("pfnDeferredFillIn", c_void_p), ("scode", c_int32)]


def _oleaut():
    o = getattr(_oleaut, "dll", None)
    if o is None:
        o = _oleaut.dll = ctypes.WinDLL("oleaut32")
        o.SysAllocString.argtypes = [ctypes.c_wchar_p]
        o.SysAllocString.restype = c_void_p
        o.SysFreeString.argtypes = [c_void_p]
        o.SysFreeString.restype = None
        o.GetActiveObject.argtypes = [POINTER(com.GUID), c_void_p, POINTER(c_void_p)]
        o.GetActiveObject.restype = c_int32
        o.VariantClear.argtypes = [POINTER(VARIANT)]
        o.VariantClear.restype = c_int32
    return o


def _ole32():
    o = getattr(_ole32, "dll", None)
    if o is None:
        o = _ole32.dll = ctypes.WinDLL("ole32")
        o.CLSIDFromProgID.argtypes = [ctypes.c_wchar_p, POINTER(com.GUID)]
        o.CLSIDFromProgID.restype = c_int32
    return o


def _bstr_text(ptr) -> str:
    if not ptr:
        return ""
    try:
        return ctypes.cast(ptr, ctypes.c_wchar_p).value or ""
    finally:
        _oleaut().SysFreeString(ptr)


class Dispatch:
    """One automation object (an IDispatch this program owns one reference to). `get(name, *args)` reads a property or calls a method that returns a value,
    `call(name, *args)` calls a method, `put(name, value)` sets a property. Values are None, bool, int, float, str, MISSING (an argument left out) or another
    Dispatch."""

    def __init__(self, obj: "com.Obj", root: Optional["Dispatch"] = None):
        self._obj = obj
        self._ids: Dict[str, int] = {}
        self._root = root  # the object this one was reached from (None for the one the program was opened as)
        self._kids: list = []  # every object reached through this one: they are all let go with it

    def _id(self, name: str) -> int:
        if name in self._ids:
            return self._ids[name]
        names = (ctypes.c_wchar_p * 1)(name)
        out = c_int32()
        hr = self._obj.call(5, [POINTER(com.GUID), c_void_p, c_uint32, c_uint32, POINTER(c_int32)], byref(com.guid(IID_NULL)), ctypes.addressof(names), 1,
                            LOCALE_USER_DEFAULT, byref(out))
        if hr < 0:
            raise OfficeError(explain(hr, name))
        self._ids[name] = out.value
        return out.value

    def _invoke(self, name: str, flags: int, args: tuple):
        dispid = self._id(name)
        n = len(args)
        arr = (VARIANT * max(1, n))()
        to_free = []
        for k, a in enumerate(reversed(args)):  # the arguments are handed over last first
            v = arr[k]
            if a is MISSING:
                v.vt, v.u.l = VT_ERROR, DISP_E_PARAMNOTFOUND - (1 << 32)
            elif a is None:
                v.vt = VT_EMPTY
            elif isinstance(a, bool):
                v.vt, v.u.i = VT_BOOL, (-1 if a else 0)
            elif isinstance(a, int):
                if -(1 << 31) <= a < (1 << 31):
                    v.vt, v.u.l = VT_I4, a
                else:
                    v.vt, v.u.ll = VT_I8, a
            elif isinstance(a, float):
                v.vt, v.u.d = VT_R8, a
            elif isinstance(a, str):
                b = _oleaut().SysAllocString(a)
                to_free.append(b)
                v.vt, v.u.p = VT_BSTR, b
            elif isinstance(a, Dispatch):
                v.vt, v.u.p = VT_DISPATCH, a._obj.ptr.value
            else:
                raise TypeError("cannot hand over " + type(a).__name__)
        dp = DISPPARAMS()
        named = (c_int32 * 1)(DISPID_PROPERTYPUT)
        dp.rgvarg, dp.cArgs = arr, n
        if flags == DISPATCH_PROPERTYPUT:
            dp.rgdispidNamedArgs, dp.cNamedArgs = named, 1
        result, exc, bad = VARIANT(), EXCEPINFO(), c_uint32()
        try:
            hr = self._obj.call(6, [c_int32, POINTER(com.GUID), c_uint32, c_uint16, POINTER(DISPPARAMS), POINTER(VARIANT), POINTER(EXCEPINFO), POINTER(c_uint32)],
                                dispid, byref(com.guid(IID_NULL)), LOCALE_USER_DEFAULT, flags, byref(dp), byref(result), byref(exc), byref(bad))
        finally:
            for b in to_free:
                _oleaut().SysFreeString(b)
        code = hr & 0xFFFFFFFF
        if code == DISP_E_EXCEPTION:
            scode = exc.scode & 0xFFFFFFFF
            text = _bstr_text(exc.bstrDescription)
            _bstr_text(exc.bstrSource)
            _bstr_text(exc.bstrHelpFile)
            if scode in BUSY or scode in GONE:  # busy, or closed: the same sentence as when the code comes back plainly (Office's own text would not say what to do)
                raise OfficeError(explain(scode, name))
            raise OfficeError(text or "The program refused that.")
        if hr < 0:
            raise OfficeError(explain(code, name))
        return self._value(result)

    def _value(self, v: VARIANT):
        vt = v.vt & 0xFFF
        if vt in (VT_EMPTY, VT_NULL):
            return None
        if vt == VT_I2:
            return int(v.u.i)
        if vt == VT_I4:
            return int(v.u.l)
        if vt == VT_I8:
            return int(v.u.ll)
        if vt == VT_R8:
            return float(v.u.d)
        if vt == VT_R4:
            return float(ctypes.c_float.from_buffer(v.u).value)
        if vt == VT_BOOL:
            return bool(v.u.i)
        if vt == VT_BSTR:
            text = ctypes.cast(v.u.p, ctypes.c_wchar_p).value or "" if v.u.p else ""
            _oleaut().VariantClear(byref(v))
            return text
        if vt == VT_DISPATCH and v.u.p:
            obj = com.Obj(v.u.p, "IDispatch")  # (the reference in the result is this program's now)
            v.vt = VT_EMPTY
            top = self._root or self
            kid = Dispatch(obj, top)
            top._kids.append(kid)
            return kid
        _oleaut().VariantClear(byref(v))
        return None

    def get(self, name: str, *args):
        return self._invoke(name, DISPATCH_PROPERTYGET | DISPATCH_METHOD, args)

    def call(self, name: str, *args):
        return self._invoke(name, DISPATCH_METHOD | DISPATCH_PROPERTYGET, args)

    def put(self, name: str, value):
        self._invoke(name, DISPATCH_PROPERTYPUT, (value,))

    def release(self):
        """Lets this object go, and every object that was reached through it (a chain such as app.get("Selection").get("InlineShapes") needs no cleaning up)."""
        kids, self._kids = self._kids, []
        for k in reversed(kids):
            k._obj.release()
        self._obj.release()

    def __enter__(self) -> "Dispatch":
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def _active(progid: str) -> Optional[Dispatch]:
    """The running program of that name, or None when it is not open (or not installed). Nothing is started. A program that IS open but refuses to be
    reached (busy in a dialog, closing, running with higher rights) is not 'not open': that raises an OfficeError saying so."""
    import store

    if store.in_test_mode() and progid in {p for p, _n in APPS.values()}:  # tests, probes and self tests never look for, or speak to, a real Office (they hand in an opener)
        raise OfficeError("Speaking to Word, PowerPoint or Excel is refused in test mode.")
    if sys.platform != "win32":
        return None
    name = next((n for p, n in APPS.values() if p == progid), "The program")
    com.ensure_apartment()
    clsid = com.GUID()
    if _ole32().CLSIDFromProgID(progid, byref(clsid)) < 0:
        return None
    unk = c_void_p()
    hr = _oleaut().GetActiveObject(byref(clsid), None, byref(unk))
    if hr < 0 or not unk.value:
        if hr >= 0 or (hr & 0xFFFFFFFF) == MK_E_UNAVAILABLE:
            return None  # (not in the table of running programs: it is not open)
        raise OfficeError(_open_but_silent(name, hr))
    base = com.Obj(unk, "IUnknown")
    try:
        disp = base.query(com.guid(IID_IDISPATCH), "IDispatch")
    except com.ComError as e:
        raise OfficeError(_open_but_silent(name, e.hr)) from e
    finally:
        base.release()
    return Dispatch(disp)


def _open_but_silent(name: str, hr: int) -> str:
    code = hr & 0xFFFFFFFF
    if code in BUSY or code in GONE:
        return explain(code, "", name)
    return f"{name} is open but did not answer (0x{code:08X}). Is a dialog open in it, or is it running as administrator?"


def running(opener: Optional[Callable[[str], Optional[object]]] = None) -> Dict[str, bool]:
    """Which of Word, PowerPoint and Excel are open now (nothing is started; each program that answered is let go again). Nothing in the program calls this: a
    program with a dialog open does not answer, so a caller that ever wants it (to switch menu items on) must run it in a worker thread, never on the window's."""
    opener = opener or _active
    out = {}
    for kind, (progid, _name) in APPS.items():
        try:
            app = opener(progid)
        except Exception:
            app = None
        out[kind] = app is not None
        if app is not None and hasattr(app, "release"):
            try:
                app.release()
            except Exception:
                pass
    return out


def _size_points(path: str) -> tuple:
    from PySide6.QtGui import QImage

    img = QImage(path)
    if img.isNull():
        raise OfficeError("The picture could not be read back to be put in.")
    return img.width() * POINTS_PER_PIXEL, img.height() * POINTS_PER_PIXEL


def send_picture(kind: str, path: str, opener: Optional[Callable[[str], Optional[object]]] = None) -> str:
    """Embeds the picture file at `path` in the open Word / PowerPoint / Excel (see the top of this file). Returns what was done, in a sentence."""
    if kind not in APPS:
        raise OfficeError("That is not a program this can send to.")
    progid, name = APPS[kind]
    app = (opener or _active)(progid)
    if app is None:
        raise OfficeError(f"{name} is not open. Open it (with the document you want the picture in) and try again.")
    try:
        return _SENDERS[kind](app, path, name)
    except OfficeError:
        raise
    except com.ComError as e:
        raise OfficeError(f"{name} did not answer ({e}).") from e
    finally:
        if hasattr(app, "release"):
            try:
                app.release()
            except Exception:
                pass


PRIVATE_PREFIX = "sidenote-open-office-"  # (starts with the editor's temporary-folder prefix: a folder left by a crash is swept at the next start like the others)
_private: set = set()  # the folders of the pictures that programs are being handed now


def _forget_if_gone(folder: str) -> bool:
    """A copy's folder is forgotten only once it is really gone: one that could not be removed (a program has it open) stays on the list,
    so the next redaction or quit tries again. Returns whether it is gone."""
    if os.path.exists(folder):
        return False
    _private.discard(folder)
    return True


def wipe_private_copies() -> int:
    """Removes every picture a program is being handed (called when a redaction is made, and when Sidenote quits: a picture from before a redaction must
    not be left for a slow program to read). A program that already has the file open keeps it; one that has not read it yet finds nothing. Returns how
    many folders are gone."""
    import shutil

    gone = 0
    for folder in list(_private):
        shutil.rmtree(folder, ignore_errors=True)
        if _forget_if_gone(folder):
            gone += 1
    return gone


import atexit  # noqa: E402

atexit.register(wipe_private_copies)

_sending_name = ""  # the program the outstanding send is for (its name is in the message when it has not answered)
_worker = None  # the thread of the send that is still outstanding (one at a time: a second picture is never sent while the first has not been answered)


def pending() -> bool:
    """Whether an earlier send has still not come back (a program with a dialog open does not answer, and its thread waits)."""
    return _worker is not None and _worker.is_alive()


def send_in_background(kind: str, path: str, timeout: float = 30.0, pump: Optional[Callable[[], None]] = None) -> str:
    """send_picture on another thread (a program with a dialog open does not answer, and the window must not freeze with it); `pump` is called while waiting
    (the window keeps repainting). Raises OfficeError when the program has not answered in `timeout` seconds. Only one send is outstanding at a time. The
    program is handed a copy of the picture in a folder of the worker's own, under a plain name (not the capture's title, which would travel inside the
    document), and the copy is removed when the worker ends: closing the window that made the picture cannot take it away from the program."""
    global _worker, _sending_name
    import shutil
    import tempfile
    import threading
    import time

    if kind not in APPS:
        raise OfficeError("That is not a program this can send to.")
    name = APPS[kind][1]
    if pending():
        raise OfficeError(f"{_sending_name or name} has not answered the earlier picture yet. Close any dialog that is open in it, give it a moment, and try again.")
    _sending_name = name
    folder = tempfile.mkdtemp(prefix=PRIVATE_PREFIX)
    _private.add(folder)
    mine = os.path.join(folder, "picture.png")
    try:
        shutil.copyfile(path, mine)  # (the file the editor made through the gate: the same bytes, nothing is added)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        _private.discard(folder)
        raise
    box: dict = {}

    def work():
        try:
            com.ensure_apartment()
            box["said"] = send_picture(kind, mine)
        except BaseException as e:
            box["error"] = e
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            _forget_if_gone(folder)  # (kept on the list while it is still there: a later redaction or quit removes it)

    t = _worker = threading.Thread(target=work, daemon=True, name="sidenote-office")
    t.start()
    if pump is None:
        try:
            from PySide6.QtCore import QCoreApplication

            pump = QCoreApplication.processEvents
        except Exception:
            pump = None
    end = time.monotonic() + timeout
    while t.is_alive() and time.monotonic() < end:
        if pump is not None:
            pump()
        t.join(0.05)
    if t.is_alive():
        raise OfficeError(f"{name} did not answer in {int(timeout)} seconds (is a dialog open in it?). The picture may still appear when it does.")
    if "error" in box:
        e = box["error"]
        raise e if isinstance(e, OfficeError) else OfficeError(str(e) or type(e).__name__)
    return box["said"]


def _need(obj, sentence: str):
    """The object that was read, or an OfficeError with `sentence` when the program gave back nothing (no selection, no active sheet ...)."""
    if obj is None:
        raise OfficeError(sentence)
    return obj


def _count(obj, what: str) -> int:
    try:
        return int(obj.get(what) or 0)
    except OfficeError:
        return 0


def _fit_to_text_width(sel, shape) -> None:
    """Word's object model does not shrink a picture to the page (the Insert command does): one wider than the text is made as wide as the text, in proportion.
    Best effort: the picture is already in, and a program that will not say its page size leaves it as it is."""
    if shape is None:
        return
    try:
        page = sel.get("PageSetup")
        room = float(page.get("PageWidth")) - float(page.get("LeftMargin")) - float(page.get("RightMargin"))
        if room >= 36 and float(shape.get("Width")) > room:
            shape.put("LockAspectRatio", True)
            shape.put("Width", room)
    except (OfficeError, TypeError, ValueError, AttributeError):
        return


def _neutral_alt(shape) -> None:
    """The picture's alternative text is a plain sentence: Office may otherwise fill it in with the picture's file path, which holds
    the Windows account name. Best effort: a program that refuses the property keeps the picture all the same."""
    try:
        shape.put("AlternativeText", "Picture from Sidenote")
    except Exception:
        pass


def _in_word(app, path: str, name: str) -> str:
    if _count(app.get("Documents"), "Count") < 1:
        raise OfficeError("Word has no document open to put the picture in. (A document that is open in Protected View, or is still opening, does not count: "
                          "click Enable Editing in it first.)")
    sel = _need(app.get("Selection"), "Word has no place to put the picture (no cursor in a document you can see). Click in the document and try again.")
    where = _need(sel.get("Range"), "Word has no place to put the picture (no cursor in a document you can see). Click in the document and try again.")  # (a copy of the selection's range: the person's selection itself is not moved)
    where.call("Collapse", WD_COLLAPSE_END)  # (a picture put in a range REPLACES what the range holds: it goes in after the selected text, which stays)
    shapes = sel.get("InlineShapes")
    shape = shapes.call("AddPicture", path, False, True, where)  # (not linked: the picture is kept inside the document)
    _neutral_alt(shape)
    _fit_to_text_width(sel, shape)
    return "The picture was put in the Word document, at the cursor (after any text that was selected)."


def _in_powerpoint(app, path: str, name: str) -> str:
    if _count(app.get("Presentations"), "Count") < 1:
        raise OfficeError("PowerPoint has no presentation open to put the picture in. (One that is open in Protected View, or is still opening, does not count: "
                          "click Enable Editing in it first.)")
    pres = _need(app.get("ActivePresentation"), "PowerPoint has no presentation you can see to put the picture in.")
    setup = _need(pres.get("PageSetup"), "PowerPoint did not say how big its slides are.")
    try:
        sw, sh = float(setup.get("SlideWidth")), float(setup.get("SlideHeight"))
    except (TypeError, ValueError) as e:
        raise OfficeError("PowerPoint did not say how big its slides are.") from e
    w, h = _size_points(path)
    scale = min(1.0, (sw * 0.9) / w, (sh * 0.9) / h)
    w, h = w * scale, h * scale
    slides = pres.get("Slides")
    slide = slides.call("Add", _count(slides, "Count") + 1, PPT_LAYOUT_BLANK)  # (a new blank slide at the end: nothing already there is touched)
    try:
        _neutral_alt(slide.get("Shapes").call("AddPicture", path, False, True, (sw - w) / 2, (sh - h) / 2, w, h))
    except OfficeError as e:  # (this module never deletes anything: the empty slide it made is left, and the person is told)
        raise OfficeError(f"{e} A blank slide was already added at the end of the presentation: Undo (Ctrl+Z) in PowerPoint takes it away.") from e
    return "The picture was put on a new slide at the end of the PowerPoint presentation."


def _in_excel(app, path: str, name: str) -> str:
    if _count(app.get("Workbooks"), "Count") < 1:
        raise OfficeError("Excel has no workbook open to put the picture in. (One that is open in Protected View, or is still opening, does not count: "
                          "click Enable Editing in it first.)")
    sheet = _need(app.get("ActiveSheet"), "Excel has no open workbook you can see to put the picture in (only a hidden one is open).")
    cell = app.get("ActiveCell")
    left, top = (float(cell.get("Left")), float(cell.get("Top"))) if cell is not None else (0.0, 0.0)  # (no active cell: the top left corner of the sheet)
    w, h = _size_points(path)
    scale = min(1.0, EXCEL_MAX_WIDTH / w, EXCEL_MAX_HEIGHT / h)  # (a big capture is made to fit a normal window, in proportion, as PowerPoint's is made to fit its slide)
    _neutral_alt(sheet.get("Shapes").call("AddPicture", path, False, True, left, top, w * scale, h * scale))
    return "The picture was put on the Excel sheet, at the chosen cell."


_SENDERS = {"word": _in_word, "powerpoint": _in_powerpoint, "excel": _in_excel}
