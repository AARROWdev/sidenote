"""Reading the words in a picture with the text recognition that is part of Windows (Windows.Media.Ocr).

It runs on the computer, offline: the engine and its language data come with Windows. This file talks to it through ctypes and
combase.dll only: no Python binding package, and so no asyncio, socket or ssl module (the whole program is checked to load none of
them). Nothing here opens a connection. tests/test_ocr.py checks that: it runs recognitions with the network modules refused, confirms none got
loaded, and samples the process's TCP/UDP endpoints every 50 ms while it reads. That is evidence, not a guarantee: a connection shorter
than a sample, or one made by another process on the engine's behalf, would not show.

What comes back: the words with the box each one occupies in the picture, grouped in lines, plus the plain text.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import POINTER, byref, c_int32, c_uint32, c_void_p, c_wchar_p
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

SMALL = 150  # a picture with a side shorter than this gets a margin before it is read
PAD = 30
BAND = 3000  # a tall picture is read in bands of this many rows (the engine refuses more than about 10000 in either direction)
OVERLAP = 120
MAX_SIDE = 9000  # a picture wider than this is scaled down to it before reading (the boxes are scaled back)
TIMEOUT = 90.0


class OcrError(Exception):
    """Text recognition could not run; the message is a sentence for the person."""


@dataclass
class Word:
    text: str
    rect: QRect


@dataclass
class Line:
    text: str
    words: List[Word] = field(default_factory=list)

    @property
    def rect(self) -> QRect:
        r = QRect()
        for w in self.words:
            r = r.united(w.rect)
        return r


@dataclass
class Result:
    lines: List[Line] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(l.text for l in self.lines)

    @property
    def words(self) -> List[Word]:
        return [w for l in self.lines for w in l.words]


def available() -> bool:
    """Whether this computer can read text at all (Windows, and a recognition language installed)."""
    if sys.platform != "win32":
        return False
    try:
        with _Runtime() as rt:
            return rt.engine() is not None
    except Exception:
        return False


def recognize(img: QImage, region: Optional[QRect] = None) -> Result:
    """The words in `img` (or in `region` of it), with their boxes in the picture's own pixels. Raises OcrError with a sentence for
    the person when it cannot."""
    if sys.platform != "win32":
        raise OcrError("Text recognition is part of Windows and is not available here.")
    if img.isNull():
        return Result()
    offset = (0, 0)
    if region is not None:
        region = region.intersected(img.rect())
        if region.width() < 1 or region.height() < 1:
            return Result()
        offset = (region.x(), region.y())
        img = img.copy(region)
    try:
        with _Runtime() as rt:
            engine = rt.engine()
            if engine is None:
                raise OcrError("Windows has no text recognition language installed. Add one in Settings, Time and language, Language "
                               "(the language pack's optional features include text recognition).")
            result = _read_in_bands(rt, engine, img)
    except OcrError:
        raise
    except Exception as e:
        raise OcrError("Windows could not read the text in that picture (" + str(e) + ").") from e
    if offset != (0, 0):
        for w in result.words:
            w.rect.translate(*offset)
    return result


def _padded(img: QImage, pad: int) -> QImage:
    """The picture with `pad` pixels of its own corner color all round."""
    from PySide6.QtGui import QPainter

    out = QImage(img.width() + 2 * pad, img.height() + 2 * pad, QImage.Format_ARGB32)
    out.fill(img.pixelColor(0, 0))
    p = QPainter(out)
    try:
        p.drawImage(pad, pad, img)
    finally:
        p.end()
    return out


# ---- bands -----------------------------------------------------------------------------------------------------
def _read_in_bands(rt: "_Runtime", engine, img: QImage) -> Result:
    scale = 1.0
    if max(img.width(), img.height()) > MAX_SIDE and img.width() > MAX_SIDE:
        scale = MAX_SIDE / img.width()
        img = img.scaledToWidth(MAX_SIDE)
    h = img.height()
    if h <= BAND + OVERLAP:
        bands = [(0, h)]
    else:
        bands, top = [], 0
        while top < h:
            bottom = min(h, top + BAND)
            bands.append((top, bottom))
            if bottom >= h:
                break
            top = bottom - OVERLAP
    out = Result()
    keep_from = 0.0  # words whose middle is above this belong to the band before
    for n, (top, bottom) in enumerate(bands):
        part = img.copy(0, top, img.width(), bottom - top) if len(bands) > 1 else img
        pad = 0
        if min(part.width(), part.height()) < SMALL:  # the engine reads nothing from a tightly cropped strip: room is added round it
            pad = PAD
            part = _padded(part, pad)
        held = rt.mark()
        lines = rt.recognize(engine, part)  # (plain Python lists: nothing of the band's Windows objects is needed after this)
        rt.release_since(held)
        last = n == len(bands) - 1
        limit = bottom if last else bottom - OVERLAP / 2  # the next band owns what is in the overlap's lower half
        for text, words in lines:
            kept = []
            for t, (x, y, w, hh) in words:
                x, y = x - pad, y - pad
                mid = top + y + hh / 2
                if mid < keep_from or mid >= limit:
                    continue
                kept.append(Word(t, QRect(int(x), int(top + y), max(1, int(w + 0.999)), max(1, int(hh + 0.999)))))
            if kept:
                out.lines.append(Line(" ".join(w.text for w in kept), kept))
        keep_from = limit
    if scale != 1.0:
        for w in out.words:
            r = w.rect
            w.rect = QRect(int(r.x() / scale), int(r.y() / scale), max(1, int(r.width() / scale + 0.999)), max(1, int(r.height() / scale + 0.999)))
    return out


# ---- the Windows Runtime, by hand ------------------------------------------------------------------------------
from com import GUID, guid as _guid  # the shared COM layer (com.py)


IID_OCR_ENGINE_STATICS = _guid("5BFFA85A-3384-3540-9940-699120D428A8")
IID_SOFTWARE_BITMAP_STATICS = _guid("DF0385DB-672F-4A9D-806E-C2442F343E86")
IID_BUFFER_FACTORY = _guid("71AF914D-C10F-484B-BC50-14BC623B3A27")
IID_BUFFER_BYTE_ACCESS = _guid("905A0FEF-BC53-11DF-8C49-001E4FC686DA")
IID_ASYNC_INFO = _guid("00000036-0000-0000-C000-000000000046")

BGRA8 = 87  # BitmapPixelFormat.Bgra8
PREMULTIPLIED = 0  # BitmapAlphaMode.Premultiplied


from com import Obj as _Obj, check as _check  # noqa: E402


class _Runtime:
    """Starts the Windows Runtime on this thread for the length of a recognition, and keeps every object it hands out to be released."""

    def __enter__(self):
        self.combase = ctypes.WinDLL("combase")
        self.combase.RoInitialize.argtypes = [c_int32]
        self.combase.RoGetActivationFactory.argtypes = [c_void_p, POINTER(GUID), POINTER(c_void_p)]
        self.combase.WindowsCreateString.argtypes = [c_wchar_p, c_uint32, POINTER(c_void_p)]
        self.combase.WindowsDeleteString.argtypes = [c_void_p]
        self.combase.WindowsGetStringRawBuffer.argtypes = [c_void_p, POINTER(c_uint32)]
        self.combase.WindowsGetStringRawBuffer.restype = ctypes.c_wchar_p
        hr = self.combase.RoInitialize(1)  # multi-threaded; "already started another way" (S_FALSE, RPC_E_CHANGED_MODE) is fine
        self._init_ok = hr >= 0
        self._objs: List[_Obj] = []
        return self

    def __exit__(self, *exc):
        for o in reversed(self._objs):
            try:
                o.release()
            except Exception:
                pass
        self._objs.clear()
        if self._init_ok:
            self.combase.RoUninitialize()
        return False

    def _keep(self, o: _Obj) -> _Obj:
        self._objs.append(o)
        return o

    def mark(self) -> int:
        return len(self._objs)

    def release_since(self, mark: int):
        """Lets go of what was handed out after `mark` (a band's bitmap and results), newest first, so a tall picture does not hold every
        band's copy until the end."""
        while len(self._objs) > mark:
            try:
                self._objs.pop().release()
            except Exception:
                pass

    def _factory(self, name: str, iid: GUID) -> _Obj:
        h = c_void_p()
        _check(self.combase.WindowsCreateString(name, len(name), byref(h)), "WindowsCreateString")
        try:
            out = c_void_p()
            _check(self.combase.RoGetActivationFactory(h, byref(iid), byref(out)), "RoGetActivationFactory " + name)
        finally:
            self.combase.WindowsDeleteString(h)
        return self._keep(_Obj(out))

    def _string(self, h: c_void_p) -> str:
        n = c_uint32()
        s = self.combase.WindowsGetStringRawBuffer(h, byref(n))
        text = s[:n.value] if s else ""
        self.combase.WindowsDeleteString(h)
        return text

    # -- the engine
    def engine(self) -> Optional[_Obj]:
        """The engine for the person's own languages, or None when Windows has none installed (IOcrEngineStatics.TryCreateFromUserProfileLanguages)."""
        statics = self._factory("Windows.Media.Ocr.OcrEngine", IID_OCR_ENGINE_STATICS)
        out = c_void_p()
        _check(statics.call(10, [POINTER(c_void_p)], byref(out)), "TryCreateFromUserProfileLanguages")
        return self._keep(_Obj(out)) if out.value else None

    def _bitmap(self, img: QImage) -> _Obj:
        img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)  # (the same bytes as Bgra8 premultiplied)
        w, h = img.width(), img.height()
        n = w * h * 4
        buffers = self._factory("Windows.Storage.Streams.Buffer", IID_BUFFER_FACTORY)
        buf = c_void_p()
        _check(buffers.call(6, [c_uint32, POINTER(c_void_p)], n, byref(buf)), "Buffer.Create")  # IBufferFactory.Create
        buffer = self._keep(_Obj(buf))
        access = self._keep(buffer.query(IID_BUFFER_BYTE_ACCESS))
        raw = POINTER(ctypes.c_ubyte)()
        _check(access.call(3, [POINTER(POINTER(ctypes.c_ubyte))], byref(raw)), "IBufferByteAccess.Buffer")
        stride = img.bytesPerLine()
        src = bytes(img.constBits())
        if stride == w * 4:
            ctypes.memmove(raw, src, n)
        else:
            for y in range(h):
                ctypes.memmove(ctypes.addressof(raw.contents) + y * w * 4, src[y * stride:y * stride + w * 4], w * 4)
        _check(buffer.call(8, [c_uint32], n), "IBuffer.Length")  # put_Length
        statics = self._factory("Windows.Graphics.Imaging.SoftwareBitmap", IID_SOFTWARE_BITMAP_STATICS)
        out = c_void_p()
        _check(statics.call(9, [c_void_p, c_int32, c_int32, c_int32, POINTER(c_void_p)], buffer.ptr, BGRA8, w, h, byref(out)),
               "SoftwareBitmap.CreateCopyFromBuffer")
        return self._keep(_Obj(out))

    def recognize(self, engine: _Obj, img: QImage):
        """[(line text, [(word text, (x, y, width, height))])] for one picture."""
        bitmap = self._bitmap(img)
        op = c_void_p()
        _check(engine.call(6, [c_void_p, POINTER(c_void_p)], bitmap.ptr, byref(op)), "OcrEngine.RecognizeAsync")
        operation = self._keep(_Obj(op))
        info = self._keep(operation.query(IID_ASYNC_INFO))
        started = time.monotonic()
        status = c_int32(0)
        while True:
            _check(info.call(7, [POINTER(c_int32)], byref(status)), "IAsyncInfo.Status")
            if status.value != 0:
                break
            if time.monotonic() - started > TIMEOUT:
                info.call(9, [])  # Cancel
                raise OcrError("Reading the text took too long and was stopped.")
            time.sleep(0.005)
        if status.value != 1:
            raise OcrError("Windows could not read the text in that picture.")
        res = c_void_p()
        _check(operation.call(8, [POINTER(c_void_p)], byref(res)), "GetResults")  # IAsyncOperation.GetResults
        result = self._keep(_Obj(res))
        lines = result.get_pointer(6)  # IOcrResult.Lines -> IVectorView<OcrLine>
        self._keep(lines)
        out = []
        for i in range(self._size(lines)):
            line = self._at(lines, i)
            text = self._hstring(line, 7)  # IOcrLine.Text
            words = self._keep(line.get_pointer(6))  # IOcrLine.Words
            ws = []
            for j in range(self._size(words)):
                word = self._at(words, j)
                rect = (ctypes.c_float * 4)()
                _check(word.call(6, [POINTER(ctypes.c_float * 4)], byref(rect)), "OcrWord.BoundingRect")
                ws.append((self._hstring(word, 7), (rect[0], rect[1], rect[2], rect[3])))
            out.append((text, ws))
        return out

    def _size(self, vec: _Obj) -> int:
        n = c_uint32()
        _check(vec.call(7, [POINTER(c_uint32)], byref(n)), "IVectorView.Size")
        return min(n.value, 100000)

    def _at(self, vec: _Obj, i: int) -> _Obj:
        out = c_void_p()
        _check(vec.call(6, [c_uint32, POINTER(c_void_p)], i, byref(out)), "IVectorView.GetAt")
        return self._keep(_Obj(out))

    def _hstring(self, obj: _Obj, index: int) -> str:
        h = c_void_p()
        _check(obj.call(index, [POINTER(c_void_p)], byref(h)), f"string property {index}")
        return self._string(h)


# ---- off the screen's thread --------------------------------------------------------------------------------------
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal  # noqa: E402

_running: set = set()  # the Python side of a running job is kept here until it reports (the pool does not keep it)


class _Reply(QObject):
    done = Signal(object, str)  # the Result (or None), and "" or why it could not be read


class _Job(QRunnable):
    def __init__(self, img: QImage, region: Optional[QRect], reply: _Reply):
        super().__init__()
        self.img, self.region, self.reply = img, region, reply

    def run(self):
        try:
            result, err = recognize(self.img, self.region), ""
        except OcrError as e:
            result, err = None, str(e)
        except BaseException as e:  # nothing may leave the worker without telling the person
            result, err = None, "Text recognition failed: " + str(e)
        self.reply.done.emit(result, err)


def run_async(img: QImage, region: Optional[QRect], handler) -> None:
    """Reads the text on a worker thread and calls `handler(result, error)` back on the thread this was called from (the window's)."""
    reply = _Reply()
    job = _Job(img.copy(), QRect(region) if region is not None else None, reply)  # (a copy: the picture may change while it is read)
    keep = (reply, job)
    _running.add(keep)

    def relay(result, err):
        _running.discard(keep)
        handler(result, err)

    reply.done.connect(relay, Qt.QueuedConnection)
    QThreadPool.globalInstance().start(job)
