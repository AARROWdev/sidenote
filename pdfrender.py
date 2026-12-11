"""The pages of a PDF file as pictures, through Windows' own PDF reader (Windows.Data.Pdf, a part of Windows 10 and 11: nothing is installed, nothing
leaves the computer; Qt's PDF module is not used because it needs Qt's network library, which Sidenote never ships).

The WinRT calls are made by hand through ctypes (com.py), like uia.py. Windows writes each page as a PNG into a file in a private temp folder
made for this one PDF; every page is read into memory and the folder is deleted. The PDF itself is only read, never changed or deleted.
The one function that really reaches Windows is `_render`; tests replace it (and one test renders a made-up PDF for real: this is local work only).
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import time
from ctypes import POINTER, byref, c_float, c_int32, c_uint32, c_void_p
from typing import List

from PySide6.QtGui import QImage

import com

PREFIX = "sidenote-pdf-"
MAX_WIDTH = 2400  # pixels: a page is drawn at twice its size on screen, but not wider than this
MAX_PIXELS = 40_000_000  # and not with more pixels than this (a very tall page: a picture over Qt's 256 MB limit is null)
WAIT_S = 30  # one step (opening the file, drawing a page) that takes longer is given up on

IID_PDF_STATICS = "{433A0B5F-C007-4788-90F2-08143D922599}"
IID_RANDOM_ACCESS_STREAM = "{905A0FE1-BC53-11DF-8C49-001E4FC686DA}"
IID_ASYNC_INFO = "{00000036-0000-0000-C000-000000000046}"
IID_CLOSABLE = "{30D5A829-7FA4-4026-83BB-D75BAE4EA99E}"

UNREADABLE = "That PDF could not be read."
NOT_OPENED = "That PDF could not be opened. It may need a password or be damaged."


class PdfError(Exception):
    """A sentence for the person."""


class PdfTimeout(PdfError):
    """Windows took too long over one step: the whole PDF is given up on (the other pages would only be as slow)."""


class _Size(ctypes.Structure):
    _fields_ = [("w", c_float), ("h", c_float)]


_libs_cache: dict = {}


def _libs():
    if not _libs_cache:
        cb = ctypes.WinDLL("combase")
        sh = ctypes.WinDLL("shcore")
        cb.RoInitialize.argtypes = [c_int32]
        cb.WindowsCreateString.argtypes = [ctypes.c_wchar_p, c_uint32, POINTER(c_void_p)]
        cb.WindowsDeleteString.argtypes = [c_void_p]
        cb.RoGetActivationFactory.argtypes = [c_void_p, POINTER(com.GUID), POINTER(c_void_p)]
        cb.RoActivateInstance.argtypes = [c_void_p, POINTER(c_void_p)]
        sh.CreateRandomAccessStreamOnFile.argtypes = [ctypes.c_wchar_p, c_uint32, POINTER(com.GUID), POINTER(c_void_p)]
        _libs_cache.update(cb=cb, sh=sh)
    return _libs_cache["cb"], _libs_cache["sh"]


def _hstring(text: str):
    cb = _libs()[0]
    h = c_void_p()
    com.check(cb.WindowsCreateString(text, len(text), byref(h)), "WindowsCreateString")
    return h


def _factory(cls: str, iid: str) -> "com.Obj":
    cb = _libs()[0]
    h = _hstring(cls)
    try:
        out = c_void_p()
        com.check(cb.RoGetActivationFactory(h, byref(com.guid(iid)), byref(out)), "RoGetActivationFactory")
        return com.Obj(out, cls)
    finally:
        cb.WindowsDeleteString(h)


def _wait(op: "com.Obj") -> int:
    """Waits for an asynchronous WinRT operation; its status (1 done, 2 stopped, 3 failed). Raises PdfError when it takes too long."""
    with op.query(com.guid(IID_ASYNC_INFO), "IAsyncInfo") as info:
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            st = c_int32()
            info.call_ok(7, [POINTER(c_int32)], byref(st), what="IAsyncInfo status")
            if st.value != 0:
                return st.value
            time.sleep(0.01)
    raise PdfTimeout("Windows took too long to read that PDF.")


def _stream(path: str, writable: bool) -> "com.Obj":
    sh = _libs()[1]
    out = c_void_p()
    com.check(sh.CreateRandomAccessStreamOnFile(path, 1 if writable else 0, byref(com.guid(IID_RANDOM_ACCESS_STREAM)), byref(out)), "stream on file")
    return com.Obj(out, "IRandomAccessStream")


def available() -> bool:
    """Whether this Windows has the PDF reader (Windows 10 and 11 do)."""
    if sys.platform != "win32":
        return False
    try:
        _libs()[0].RoInitialize(1)
        with com.Bag() as bag:
            bag.add(_factory("Windows.Data.Pdf.PdfDocument", IID_PDF_STATICS))
        return True
    except Exception:
        return False


def _draw_pages(pdf_path: str, max_pages: int, work: str, say) -> None:
    """THE call that reaches Windows (it runs in the short-lived child process only, see `child_main`): opens the PDF and has Windows write each page as a
    PNG into `work` (page0.png ...). `say(line)` tells the parent how far it is. Raises PdfError with a sentence."""
    if sys.platform != "win32":
        raise PdfError(UNREADABLE)
    cb = _libs()[0]
    cb.RoInitialize(1)
    with com.Bag() as bag:
        statics = bag.add(_factory("Windows.Data.Pdf.PdfDocument", IID_PDF_STATICS))
        src = bag.add(_stream(pdf_path, False))
        op = c_void_p()
        statics.call_ok(8, [c_void_p, POINTER(c_void_p)], src.ptr, byref(op), what="LoadFromStreamAsync")
        op = bag.add(com.Obj(op, "IAsyncOperation"))
        status = _wait(op)
        doc = c_void_p()
        if status != 1 or op.call(8, [POINTER(c_void_p)], byref(doc)) < 0 or not doc.value:
            raise PdfError(NOT_OPENED)  # (a PDF that needs a password, or is damaged, fails to open)
        doc = bag.add(com.Obj(doc, "IPdfDocument"))
        count = c_uint32()
        doc.call_ok(7, [POINTER(c_uint32)], byref(count), what="PageCount")
        if count.value < 1:
            raise PdfError(UNREADABLE)
        if count.value > max_pages:
            raise PdfError(f"That PDF has more than {max_pages} pages, so Sidenote left it alone.")
        say(f"OPENED {count.value}")
        for i in range(count.value):
            try:
                _page(doc, i, work)
                say(f"PAGE {i} ok")
            except PdfTimeout:
                raise
            except Exception:
                say(f"PAGE {i} bad")  # a page that cannot be drawn is left out and said, the others are kept


def _terminate(code: int) -> None:
    """Ends THIS process at once with `code`, without the clean-up of its DLLs. Only the short-lived child that drew a PDF calls it: Windows draws a page with
    Direct2D, and on a computer with an AMD display driver of that kind that driver crashes while the process exits normally, so the
    child never exits normally. (Sidenote itself never draws a PDF and never ends this way: its clipboard, tray icon and clean-up all run as usual.)"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    if sys.platform != "win32":
        os._exit(code)
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = c_void_p
    k.TerminateProcess.argtypes = [c_void_p, c_uint32]
    k.TerminateProcess(k.GetCurrentProcess(), int(code) & 0xFFFFFFFF)
    os._exit(code)


def _stdout():
    """The pipe the parent gave this process as its standard output. The packed program has no console, so Python's sys.stdout is None there: the handle Windows
    gave it is wrapped by hand."""
    if sys.stdout is not None:
        return sys.stdout
    import msvcrt

    k = ctypes.WinDLL("kernel32")
    k.GetStdHandle.restype = c_void_p
    handle = k.GetStdHandle(-11)
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_WRONLY), "w", buffering=1, encoding="ascii", errors="replace")


class _ReaderGone(Exception):
    """The parent has gone (Sidenote ended while this was drawing): nothing more is drawn."""


def child_main(args: List[str]) -> int:
    """The child process: `sidenote --render-pdf PDF FOLDER MAXPAGES`. Writes one line to stdout for each step and ends with DONE or FAIL <sentence>.
    It always ends by `_terminate`, whatever happens (also when the parent is gone and the pipe is broken): a normal exit after Direct2D drew is what crashes."""
    try:
        out = _stdout()
    except Exception:
        out = None

    def say(line: str):
        if out is None:
            return
        try:
            out.write(line + "\n")
            out.flush()
        except (OSError, ValueError):
            raise _ReaderGone() from None

    def tell(line: str):
        try:
            say(line)
        except _ReaderGone:
            pass

    try:
        pdf, work, most = args[0], args[1], int(args[2])
        _draw_pages(pdf, most, work, say)
        say("DONE")
    except _ReaderGone:
        pass
    except PdfTimeout as e:
        tell("TIMEOUT " + str(e))
    except PdfError as e:
        tell("FAIL " + str(e))
    except BaseException:
        tell("FAIL " + UNREADABLE)
    finally:
        _terminate(0)
    return 0


STEP_S = WAIT_S + 15  # the child must say something in this long (one step takes at most WAIT_S) or it is ended
CREATE_NO_WINDOW = 0x08000000


_job = [None]


def _kill_with_us(proc) -> None:
    """Puts the helper in a Windows job that kills what is in it when this process ends in any way (quit, crash, Task Manager, sign-out), so an unfinished helper never
    outlives Sidenote (it would crash alone, and in the packed program show an error box)."""
    if sys.platform != "win32":
        return
    try:
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)

        class _Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class _Counters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

        class _Extended(ctypes.Structure):
            _fields_ = [("Basic", _Basic), ("Io", _Counters), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        if _job[0] is None:
            k.CreateJobObjectW.restype = wintypes.HANDLE
            handle = k.CreateJobObjectW(None, None)
            info = _Extended()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            if not handle or not k.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _job[0] = handle  # (kept open for the life of the process: it is closed by Windows when the process ends, and that kills the helper)
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.AssignProcessToJobObject(_job[0], int(proc._handle))
    except Exception:
        pass


def _child_command() -> List[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--render-pdf"]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "sidenote.py"), "--render-pdf"]


def _render(pdf_path: str, max_pages: int, beat=None, cancel=None) -> List[QImage]:
    """THE call that reads a PDF (tests replace it): the pages as pictures, in order (a null picture for a page that could not be drawn). Windows draws the
    pages in a short-lived child process of this program, which writes PNG files and ends; this process never touches the PDF reader, so it exits normally.
    Raises PdfError with a sentence."""
    import queue
    import subprocess
    import threading

    work = tempfile.mkdtemp(prefix=PREFIX)
    proc = None
    try:
        flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(_child_command() + [pdf_path, work, str(int(max_pages))], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                creationflags=flags, text=True, encoding="ascii", errors="replace")
        _kill_with_us(proc)
        lines: "queue.Queue" = queue.Queue()

        def read():
            try:
                for line in proc.stdout:
                    lines.put(line.rstrip("\r\n"))
            finally:
                lines.put(None)

        threading.Thread(target=read, daemon=True, name="sidenote-pdf-read").start()
        count, marks, final, last = 0, {}, "", time.monotonic()
        while True:
            if cancel is not None and cancel.is_set():
                raise PdfError("Canceled.")
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                if time.monotonic() - last > STEP_S:
                    raise PdfTimeout("Windows took too long to read that PDF.")
                continue
            if line is None:
                break
            last = time.monotonic()
            if beat is not None:
                beat()  # (the job is alive: a long PDF is given up on only when ONE page takes too long)
            word = line.split(" ", 1)
            if word[0] == "OPENED":
                count = int(word[1])
            elif word[0] == "PAGE":
                i, ok = word[1].split(" ")
                marks[int(i)] = ok == "ok"
            elif word[0] in ("DONE", "FAIL", "TIMEOUT"):
                final = line
        if final.startswith("TIMEOUT"):
            raise PdfTimeout(final.split(" ", 1)[1] if " " in final else "Windows took too long to read that PDF.")
        if final.startswith("FAIL"):
            raise PdfError(final.split(" ", 1)[1] if " " in final else UNREADABLE)
        if final != "DONE" or count < 1:
            raise PdfError(UNREADABLE)  # (the child ended without saying DONE: it crashed)
        pages = []
        for i in range(count):
            img = QImage(os.path.join(work, f"page{i}.png")) if marks.get(i) else QImage()
            pages.append(img.convertToFormat(QImage.Format_ARGB32) if not img.isNull() else QImage())
        if all(p.isNull() for p in pages):
            raise PdfError(UNREADABLE)
        return pages
    finally:
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(5)
            except Exception:
                pass
            try:
                proc.stdout.close()
            except Exception:
                pass
        _remove(work)


def page_width(w: float, h: float) -> int:
    """The width in pixels a page of w x h points is drawn at: twice its size, but not wider than MAX_WIDTH and not with more than MAX_PIXELS in all."""
    w, h = max(float(w), 1.0), max(float(h), 1.0)
    return max(1, int(min(MAX_WIDTH, w * 2, (MAX_PIXELS * w / h) ** 0.5)))


def _page(doc: "com.Obj", index: int, work: str) -> str:
    cb = _libs()[0]
    with com.Bag() as bag:
        page = c_void_p()
        doc.call_ok(6, [c_uint32, POINTER(c_void_p)], index, byref(page), what="GetPage")
        page = bag.add(com.Obj(page, "IPdfPage"))
        size = _Size()
        page.call_ok(10, [POINTER(_Size)], byref(size), what="page size")
        width = page_width(size.w, size.h)
        h = _hstring("Windows.Data.Pdf.PdfPageRenderOptions")
        try:
            raw = c_void_p()
            com.check(cb.RoActivateInstance(h, byref(raw)), "RoActivateInstance")
        finally:
            cb.WindowsDeleteString(h)
        options = bag.add(com.Obj(raw, "IPdfPageRenderOptions"))
        options.call_ok(9, [c_uint32], width, what="DestinationWidth")
        out_path = os.path.join(work, f"page{index}.png")
        open(out_path, "wb").close()
        dst = _stream(out_path, True)
        try:
            act = c_void_p()
            page.call_ok(7, [c_void_p, c_void_p, POINTER(c_void_p)], dst.ptr, options.ptr, byref(act), what="RenderWithOptionsToStreamAsync")
            act = bag.add(com.Obj(act, "IAsyncAction"))
            if _wait(act) != 1:
                raise PdfError(UNREADABLE)
            act.call_ok(8, [], what="GetResults")
            with dst.query(com.guid(IID_CLOSABLE), "IClosable") as closable:
                closable.call_ok(6, [], what="Close")  # (the file is complete and let go of)
        finally:
            dst.release()
        if not os.path.isfile(out_path) or os.path.getsize(out_path) < 8:
            raise PdfError(UNREADABLE)
        return out_path


def _remove(folder: str):
    import shutil

    for _ in range(10):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return
        time.sleep(0.05)


def render(pdf_path: str, max_pages: int = 30, beat=None, cancel=None) -> List[QImage]:
    """The pages of the PDF as pictures (a null picture for a page that could not be drawn). `beat()` is called before each page. Raises PdfError with a sentence (never anything else)."""
    try:
        got = _render(pdf_path, max_pages, beat, cancel)
    except PdfError:
        raise
    except Exception:
        raise PdfError(UNREADABLE) from None
    if not got:
        raise PdfError(UNREADABLE)
    return got
