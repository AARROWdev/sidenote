"""`Sidenote.exe --selftest <result.json>`: the real program on a real screen, checking what unit tests cannot: the real pixels of a
screen grab, the real window list, a real hotkey press and the exports of a real capture.

It draws its own window and presses keys (that goes to whoever is at the keyboard), so it runs only inside Windows Sandbox and
refuses everywhere else. `smoke` is the harmless part (no key is pressed): it can run anywhere, also on a hidden desktop.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import traceback

from PySide6.QtCore import QPoint, Qt

from document import Item


def take_area(pk, first: QPoint, last: QPoint):
    """Drags an area on a picker as a person does and takes it. With adjusting on (the default) the area waits on the screen for Enter;
    with it off it was taken at the release: both leave the capture made."""
    pk.model.press(first)
    pk.model.release(last)
    pk._finish()
    if pk.model.editing:
        pk.key(Qt.Key_Return)


def _sandbox() -> bool:
    """Whether this really is the Sandbox's own account (asked of Windows: an environment variable can be set by anyone)."""
    try:
        buf = ctypes.create_unicode_buffer(257)
        size = ctypes.c_ulong(257)
        ctypes.windll.advapi32.GetUserNameW(buf, ctypes.byref(size))
        return buf.value.lower() == "wdagutilityaccount"
    except Exception:
        return False


def backdrop() -> int:
    """A full-screen red window that belongs to THIS process, run as a second copy of the program by the recording check: Sidenote keeps its own
    windows out of a recording, so only another program's window can stand for the screen being recorded. Closes itself after a minute."""
    if not _sandbox():  # (a full-screen, always-on-top red window must never appear on a real desktop)
        print("Refused: this only runs in the Windows Sandbox.")
        return 2
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QWidget

    qa = QApplication.instance() or QApplication([])
    w = QWidget(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
    w.setStyleSheet("background:#e02020;")
    w.setGeometry(qa.primaryScreen().geometry())
    w.show()
    QTimer.singleShot(60000, qa.quit)
    return qa.exec()


def smoke(result_path: str) -> int:
    """Starts the real program's parts without pressing any key or showing anything: every module loads (also in the packed
    program), a picture is annotated, redacted and exported, and the files are read back. Writes JSON; 0 when all is well."""
    import tempfile

    os.environ["SIDENOTE_DATA"] = tempfile.mkdtemp(prefix="sidenote-smoke-")
    os.environ["SIDENOTE_TEST"] = "1"
    out = {"ok": False}
    try:
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication

        import app as appmod
        import capture
        import export
        import network_modules as nm
        import store
        from document import Document, Item

        qa = QApplication.instance() or QApplication([])
        img = QImage(300, 200, QImage.Format_ARGB32)
        img.fill(0xFF336699)
        d = Document(img)
        d.add(Item("pin", x=40, y=40, text="smoke"))
        d.redact(QRect(0, 0, 100, 100))
        folder = tempfile.mkdtemp(prefix="sidenote-smoke-out-")
        png = export.save_png(d, os.path.join(folder, "a.png"))
        back = QImage(png)
        for ext in (".jpg", ".bmp", ".tif", ".webp"):  # the image plugins are really in the packed program
            other = export.save_image(d, os.path.join(folder, "b" + ext), with_margin=False)
            if QImage(other).isNull():
                raise RuntimeError("a " + ext + " picture could not be read back")
        if open(export.save_image(d, os.path.join(folder, "b.pdf"), with_margin=False), "rb").read(4) != b"%PDF":
            raise RuntimeError("the PDF is not a PDF")
        store.save(d)
        ctl = appmod.Controller(grab=lambda: (img, QRect(0, 0, 300, 200)), use_tray=False, register_keys=False)
        import sidenote

        out.update(version=sidenote.VERSION, ok=back.width() > 300 and back.pixel(10, 10) == 0xFF000000 and store.load(d.id) is not None,
                   size=[back.width(), back.height()], screens=len(qa.screens()), icon=not appmod.app_icon().isNull(),
                   network_modules=sorted(m for m in sys.modules if m.split(".")[0] in nm.LOADED_PROBE or "QtNetwork" in m))
        out["ok"] = out["ok"] and not out["network_modules"]
    except Exception:
        out["error"] = traceback.format_exc()
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(out, f)
    return 0 if out["ok"] else 1


def _scroll_failure(res, rows, crows, offsets, ch, result_path, rect, frames=()) -> dict:
    """What the scrolling check found when it failed : the whole result is kept next to the result file, and the last rows of the content are
    looked up one by one (where each one is in the result, and for a row that is not there, which pixels differ from what should be in its place)."""
    from scrolling import _rows

    folder = os.path.dirname(os.path.abspath(result_path))
    tag = os.path.splitext(os.path.basename(result_path))[0]  # (the run's own name, e.g. run-07 or selftest-1.25: every file below carries it, so one failing run never overwrites another's)
    out = {}
    try:
        path = os.path.join(folder, "scroll-%s-failure.png" % tag)
        res.save(path)
        out["result_saved_as"] = path
        base = next((o for o in offsets if o is not None), None)
        out["last_rows_found_at_offset"] = {}
        for k in range(12):
            i = ch - 1 - k
            hit = [j for j, r in enumerate(rows) if crows[i] in r]
            out["last_rows_found_at_offset"][str(i)] = (hit[0] - i) if hit else None
        if base is not None:
            x0 = None
            for j in range(base + 5, base + 40):
                x0 = rows[j].find(crows[j - base]) if 0 <= j - base < len(crows) else -1
                if x0 is not None and x0 >= 0:
                    break
            out["content_starts_at_byte"] = x0
            where = base + ch - 1
            if x0 is not None and x0 >= 0 and where < len(rows):
                got, want = rows[where][x0: x0 + len(crows[ch - 1])], crows[ch - 1]
                bad = [k for k in range(0, min(len(got), len(want)), 4) if got[k: k + 4] != want[k: k + 4]]
                out["last_row_differs_in_pixels"] = len(bad)
                out["last_row_first_differences"] = [[k // 4, list(got[k: k + 4]), list(want[k: k + 4])] for k in bad[:4]]
                out["rows_after_the_last_content_row"] = [list(rows[where + d][x0: x0 + 8]) for d in (1, 2) if where + d < len(rows)]
                out["row_before_matches"] = rows[where - 1][x0: x0 + len(want)] == crows[ch - 2]
    except Exception as e:  # (a diagnostic must never turn a failure into a crash)
        out["diagnostic_error"] = repr(e)
    try:  # every picture the run took, and what the join measured in them (static rows at the top and the bottom of each pair)
        from scrolling import measure_static_rows, side_margin, static_rows

        stat = []
        exact = []
        for n, f in enumerate(frames):
            f.save(os.path.join(folder, "scroll-%s-frame-%02d.png" % (tag, n)))
        for a, b in zip(frames, frames[1:]):
            m = side_margin(a.width())
            ra, rb = _rows(a, m), _rows(b, m)
            stat.append(list(measure_static_rows(ra, rb)))  # what the join measures with (the border rows may differ by a level)
            exact.append(list(static_rows(ra, rb)))  # and the exact count, for the pair where they differ
        out["frames_saved"] = len(frames)
        out["static_rows_top_bottom_per_pair"] = stat
        out["static_rows_exact_per_pair"] = exact
    except Exception as e:
        out["frames_error"] = repr(e)
    try:  # the fixture window itself, grabbed directly now: did IT paint its last row (a fixture problem if not), or did Sidenote stitch wrong?
        import capture

        now = capture.grab_rect(rect)
        now.save(os.path.join(folder, "scroll-%s-fixture-now.png" % tag))
        grows = _rows(now)
        found = {}
        for k in range(12):
            i = ch - 1 - k
            hit = [j for j, r in enumerate(grows) if crows[i] in r]
            found[str(i)] = hit[0] if hit else None
        out["fixture_now"] = {"size": [now.width(), now.height()], "last_content_row_at_grab_row": found[str(ch - 1)], "last_12_content_rows_at_grab_row": found}
    except Exception as e:
        out["fixture_error"] = repr(e)
    return out


def run(result_path: str) -> int:
    if not _sandbox():
        print("The self test draws windows and presses keys: it runs only inside Windows Sandbox.")
        return 2
    results = {}
    os.environ["SIDENOTE_DATA"] = tempfile.mkdtemp(prefix="sidenote-selftest-")
    os.environ["SIDENOTE_TEST"] = "1"
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import QApplication, QWidget

    import app as appmod
    import capture
    import export
    import network_modules as nm
    import hotkeys
    from scrolling import _rows

    qa = QApplication.instance() or QApplication([])

    class QTest:  # QtTest is not packed into the program
        @staticmethod
        def qWait(ms):
            from PySide6.QtCore import QEventLoop, QTimer

            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        _held = [False]

        @staticmethod
        def _send(widget, kind, pos, button, modifiers):
            from PySide6.QtCore import QEvent, QPointF, Qt as _Qt
            from PySide6.QtGui import QMouseEvent

            buttons = _Qt.LeftButton if QTest._held[0] else _Qt.NoButton
            kinds = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}
            ev = QMouseEvent(kinds[kind], QPointF(pos), QPointF(widget.mapToGlobal(pos)), button, buttons, modifiers)
            QApplication.sendEvent(widget, ev)

        @staticmethod
        def mousePress(widget, button, modifiers, pos):  # (what the real QtTest does: events for one widget, the real pointer stays where it is)
            QTest._held[0] = True
            QTest._send(widget, "press", pos, button, modifiers)

        @staticmethod
        def mouseMove(widget, pos):
            from PySide6.QtCore import Qt as _Qt

            QTest._send(widget, "move", pos, _Qt.NoButton, _Qt.NoModifier)

        @staticmethod
        def mouseRelease(widget, button, modifiers, pos):
            QTest._held[0] = False
            QTest._send(widget, "release", pos, button, modifiers)
    from probes import COLORS as COL, Swatch, quarter_colors

    def check(name, fn):
        try:
            ok, detail = fn()
            results[name] = {"ok": bool(ok), "detail": detail}
        except Exception:
            results[name] = {"ok": False, "detail": traceback.format_exc()}

    sw = Swatch()
    sw.setWindowTitle("Sidenote selftest swatch")
    sw.setGeometry(20, 20, 400, 300)  # inside the smallest screen this is run on (a 2x screen is about 730 x 400 logical pixels)
    sw.show()
    sw.raise_()
    sw.activateWindow()
    QTest.qWait(1200)

    def quarters(img: QImage, origin):
        return quarter_colors(img, origin, sw)

    def real_grab():
        img, box = capture.grab_desktop()
        got = quarters(img, (box.x(), box.y()))
        return got == COL, {"colors": got, "size": [img.width(), img.height()]}

    check("real screen grab shows the window's colors", real_grab)

    def real_windows():
        mine = [w for w in capture.list_windows() if "selftest swatch" in w.title]
        return len(mine) == 1, [[w.rect.x(), w.rect.y(), w.rect.width(), w.rect.height()] for w in mine]

    check("real window list offers the window", real_windows)

    ctl = appmod.Controller(use_tray=False, register_keys=False)

    def screen_flow():
        ctl.start("screen")
        QTest.qWait(1200)
        ed = ctl.editors[-1]
        d = ed.canvas.doc
        ok = d.base.width() > 400
        res = {"size": [d.base.width(), d.base.height()]}
        ed._dirty = False
        ed.close()
        return ok, res

    check("whole-screen capture opens the editor", screen_flow)

    def window_flow():
        ctl.start("window")
        QTest.qWait(1200)
        pk = ctl.pickers[0]
        mine = [w for w in pk.model.windows if "selftest swatch" in w.title]
        if not mine:
            pk.model.cancel()
            pk._finish()
            return False, "the window was not offered"
        c = mine[0].rect.center()
        pk.model.press(c)
        pk.model.release(c)
        pk._finish()
        ed = ctl.editors[-1]
        d = ed.canvas.doc
        ratio = sw.devicePixelRatioF()
        cw, ch = round(400 * ratio), round(300 * ratio)  # the swatch's own area in physical pixels
        border = max(0, (d.base.width() - cw) // 2)  # the window's frame at the sides and the foot; the title bar is above
        x0, y0 = border, d.base.height() - border - ch
        got = [QColor(d.base.pixel(x0 + cw // 4 + (i % 2) * cw // 2, y0 + ch // 4 + (i // 2) * ch // 2)).name() for i in range(4)]
        results["_window_doc"] = [d.base.width(), d.base.height()]
        ed._dirty = False
        ed.close()
        return (d.base.width() >= cw and d.base.height() >= ch and got == COL), {"size": [d.base.width(), d.base.height()], "colors": got, "expected": COL}

    check("window capture keeps just that window", window_flow)

    def redact_and_export():
        sw.raise_()
        sw.activateWindow()
        QTest.qWait(800)
        ctl.start("region")
        QTest.qWait(1200)
        pk = ctl.pickers[0]
        r = sw.geometry()
        ratio = sw.devicePixelRatioF()
        take_area(pk, QPoint(round(r.x() * ratio), round(r.y() * ratio)), QPoint(round((r.x() + 400) * ratio) - 1, round((r.y() + 300) * ratio) - 1))
        ed = ctl.editors[-1]
        d = ed.canvas.doc
        w, h = d.base.width(), d.base.height()  # 400 x 300 at 100%, more at a larger display scale
        qx, qy = w // 4, h // 4
        before = [QColor(d.base.pixel(x, y)).name() for x, y in ((qx, qy), (3 * qx, qy), (qx, 3 * qy), (3 * qx, 3 * qy))]
        d.redact(QRect(0, 0, w // 2, h // 2))
        d.forget_history()
        d.add(Item("pin", x=300, y=200, text="check this"))
        out = tempfile.mkdtemp(prefix="sidenote-selftest-out-")
        png = export.save_png(d, os.path.join(out, "a.png"))
        md = export.export_markdown(d, os.path.join(out, "md"))
        gd = export.export_guide([d], os.path.join(out, "guide"), "Guide")
        files = [png, md["image"], gd["images"][0]]
        gone = []
        for f in files:
            img = QImage(f)
            gone.append(QColor(img.pixel(qx, qy)).name() == "#000000")
        ed._dirty = False
        ed.close()
        return before == COL and all(gone), {"before": before, "redacted_black_in_every_file": gone}

    check("a real capture, redacted, is black in every export", redact_and_export)

    def scrolling():
        import random

        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QLabel, QScrollArea

        rnd = random.Random(5)
        ratio = qa.primaryScreen().devicePixelRatio()
        cw, ch = round(400 * ratio), round(2400 * ratio)  # the picture is made in device pixels, so it is drawn 1:1 at any display scale
        content = QImage(cw, ch, QImage.Format_ARGB32)
        data = bytearray()
        for _ in range(cw * ch):
            data += bytes((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256), 255))
        content.bits()[: len(data)] = bytes(data)
        pix = QPixmap.fromImage(content)
        pix.setDevicePixelRatio(ratio)
        label = QLabel()
        label.setPixmap(pix)
        area = QScrollArea()
        area.setWindowTitle("Sidenote selftest scroller")
        area.setWidget(label)
        area.setGeometry(20, 20, 440, min(420, qa.primaryScreen().geometry().height() - 90))
        area.show()
        QTest.qWait(1200)
        sw.hide()  # keep the first swatch out of the way
        import scrolling as _scrolling

        kept_frames = []
        _real_result = _scrolling.ScrollRun.result

        def _keep_frames(self):  # (to be saved with the failure: the pictures the run took, to join them again at a desk)
            kept_frames[:] = list(self.frames)
            return _real_result(self)

        _scrolling.ScrollRun.result = _keep_frames
        try:  # (undone on every way out, an early return or a fault included)
            ctl.start("scroll")
            QTest.qWait(1200)
            pk = ctl.pickers[0]
            mine = [w for w in pk.model.windows if "selftest scroller" in w.title]
            if not mine:
                pk.model.cancel()
                pk._finish()
                return False, "the scrolling window was not offered"
            c = mine[0].rect.center()
            pk.model.press(c)
            pk.model.release(c)
            pk._finish()
            n = len(ctl.editors)
            for _ in range(120):
                QTest.qWait(500)
                if len(ctl.editors) > n:
                    break
        finally:
            _scrolling.ScrollRun.result = _real_result
        if len(ctl.editors) <= n:
            return False, "no capture came out"
        ed = ctl.editors[-1]
        res = ed.canvas.doc.base
        rows = _rows(res)
        crows = _rows(content)
        offsets = []
        for i in (0, round(300 * ratio), round(1200 * ratio), ch - 1):
            hit = [j for j, r in enumerate(rows) if crows[i] in r]
            offsets.append(hit[0] - i if hit else None)
        ed._dirty = False
        ed.close()
        ok = None not in offsets and len(set(offsets)) == 1 and ch <= res.height() <= ch + round(120 * ratio)
        extra = {}
        if not ok:
            QTest.qWait(1000)  # (a second after the run: the fixture window is still at its last scroll position)
            extra = _scroll_failure(res, rows, crows, offsets, ch, result_path, mine[0].rect, kept_frames)
        area.close()
        return ok, {**extra, "result": [res.width(), res.height()], "offsets_of_sample_rows": offsets, "run": ctl.last_scroll,
                    "scrolled_to": area.verticalScrollBar().value(), "scroll_max": area.verticalScrollBar().maximum(),
                    "window": [mine[0].rect.x(), mine[0].rect.y(), mine[0].rect.width(), mine[0].rect.height()],
                    "screens": [[s.geometry().width(), s.geometry().height(), s.devicePixelRatio()] for s in qa.screens()]}

    check("a scrolling window is joined into one exact picture", scrolling)

    def real_hotkey():
        seen = []
        h = hotkeys.Hotkeys(seen.append)
        ok, msg = h.set("region", "Ctrl+Alt+Shift+F22")
        if not ok:
            return False, msg
        u = ctypes.windll.user32
        VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "f22": 0x85}
        for k in ("ctrl", "alt", "shift", "f22"):
            u.keybd_event(VK[k], 0, 0, 0)
        for k in ("f22", "shift", "alt", "ctrl"):
            u.keybd_event(VK[k], 0, 2, 0)
        QTest.qWait(800)
        h.clear()
        return seen == ["region"], {"seen": seen}

    check("a real key press reaches the program", real_hotkey)

    def clipboard_history():
        """What Windows itself says about the clipboard after Sidenote copies a picture: the three formats are there and ask for
        no history, no cloud copy and no monitoring (read back with the Win32 clipboard calls, not through Qt)."""
        import export
        from document import Document

        d = Document(QImage(40, 30, QImage.Format_ARGB32))
        export.copy_capture(d)
        QTest.qWait(300)
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        u.RegisterClipboardFormatW.restype = ctypes.c_uint
        u.GetClipboardData.restype = ctypes.c_void_p
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalLock.argtypes = [ctypes.c_void_p]
        k.GlobalUnlock.argtypes = [ctypes.c_void_p]
        ids = {n: u.RegisterClipboardFormatW(n) for n in (*export.CLIPBOARD_NO_HISTORY, export.CLIPBOARD_NO_MONITOR)}
        got = {}
        for _ in range(20):  # the clipboard may be busy for a moment
            if u.OpenClipboard(None):
                break
            QTest.qWait(100)
        else:
            return False, "the clipboard could not be opened"
        try:
            listed, f = [], 0
            while True:
                f = u.EnumClipboardFormats(f)
                if not f:
                    break
                listed.append(f)
            for n, i in ids.items():
                h = u.GetClipboardData(i) if i in listed else None
                if h:
                    p = k.GlobalLock(h)
                    got[n] = ctypes.c_uint.from_address(p).value if p else None
                    k.GlobalUnlock(h)
                else:
                    got[n] = "missing"
        finally:
            u.CloseClipboard()
        ok = (all(got.get(n) == 0 for n in export.CLIPBOARD_NO_HISTORY) and got.get(export.CLIPBOARD_NO_MONITOR) not in ("missing", None))
        return ok, {"formats": got}

    check("the clipboard copy is kept out of Windows clipboard history and the cloud", clipboard_history)

    def pointer_picture():
        """The pointer reader runs on real Windows: it gives a picture with some pixels in it, or None when no pointer is showing."""
        got = capture.cursor_image()
        if got is None:
            return True, "no pointer showing"
        img, pos = got
        seen = any(img.pixelColor(x, y).alpha() for x in range(img.width()) for y in range(img.height()))
        return (not img.isNull() and seen), {"size": [img.width(), img.height()], "at": [pos.x(), pos.y()]}

    check("the mouse pointer can be read as a picture", pointer_picture)

    def picture_formats():
        """Every format the program saves is written and read back by the packed program (the image plugins are really in it)."""
        from document import Document
        import export as ex

        folder = tempfile.mkdtemp(prefix="sidenote-formats-")
        base = QImage(60, 40, QImage.Format_ARGB32)
        base.fill(QColor("#336699"))
        d = Document(base)
        out = {}
        for ext in (".png", ".jpg", ".bmp", ".tif", ".webp", ".pdf"):
            path = os.path.join(folder, "f" + ext)
            ex.save_image(d, path, with_margin=False)
            if ext == ".pdf":
                out[ext] = open(path, "rb").read(4) == b"%PDF"
            else:
                back = QImage(path)
                out[ext] = (not back.isNull()) and back.width() == 60 and abs(back.pixelColor(5, 5).blue() - 0x99) < 12
        return all(out.values()), out

    check("every picture format can be saved and read back", picture_formats)

    def text_and_private_details():
        """The packed program reads real words with Windows' own recognition (ocr.py is in it) and finds a card number and an email in them.
        (It does not test the network: tests/test_ocr.py does that, as evidence.) Where Windows has no recognition language installed this
        says so and passes, which is not a test of anything."""
        import ocr
        import autoredact
        from PySide6.QtGui import QFont, QPainter

        if not ocr.available():
            return True, "no recognition language is installed here: not tested"
        img = QImage(900, 200, QImage.Format_ARGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        f = QFont("Arial")
        f.setPixelSize(36)
        p.setFont(f)
        p.setPen(QColor("black"))
        p.drawText(20, 70, "Card 4539 1488 0343 6467")
        p.drawText(20, 140, "mail person@example.com")
        p.end()
        res = ocr.recognize(img)
        words = [w.text for w in res.words]
        found = autoredact.find(res.words)
        kinds = sorted({m.kind for m in found})
        return ("card" in kinds and "email" in kinds), {"words": words, "kinds": kinds}

    check("the picture's words are read on this computer and private details are found", text_and_private_details)

    def windows_spell_checker():
        """Windows' own spell checker (nothing leaves the computer) underlines a misspelling and offers the word; where this Windows has no
        dictionary at all, that is said and the check passes (the program then simply shows no underlines)."""
        import spellcheck

        have = spellcheck.languages()
        if not have:
            return True, {"note": "this Windows has no spelling dictionary: the program shows no underlines"}
        lang = next((t for t in have if t.lower().startswith("en")), have[0])
        with spellcheck.Checker(lang) as c:
            text = "This is teh sentence with a mistakke in it."
            issues = c.check(text)
            words = [i.word for i in issues]
            good = c.check("This sentence is fine.")
            sugg = c.suggest("teh")
        if lang.lower().startswith("en"):
            ok = "teh" in words and "mistakke" in words and "sentence" not in words and not good and any(s.lower() == "the" for s in sugg)
        else:
            ok = True  # (the words of this check are English: for another language it is only shown that the checker started and answered)
        return ok, {"language": lang, "languages": have[:6], "found": words, "suggest_teh": sugg}

    check("spell checking: Windows' own dictionary underlines a misspelling and offers the word", windows_spell_checker)

    def change_words_for_real():
        """Windows' own recognition finds the line, the words are changed in place, and reading the result again gives the NEW words
        (and not the old). Where Windows has no recognition language this says so and passes, which is not a test of anything. Also a content-aware fill
        over a drawn object, a Move and fill and the background taken out, which need nothing from Windows."""
        import fillin
        import ocr
        import pixels
        import textedit
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFont, QPainter

        out = {}
        flat = QImage(300, 200, QImage.Format_ARGB32)
        flat.fill(QColor("#336699"))
        p = QPainter(flat)
        p.fillRect(100, 80, 60, 30, QColor("#ff0000"))
        p.end()
        filled, how = fillin.fill_area(flat, pixels.rect_mask(flat.size(), QRect(100, 80, 60, 30)))
        c = QColor(filled.pixel(130, 95)).getRgb()[:3]
        moved, how2 = fillin.move_and_fill(flat, pixels.rect_mask(flat.size(), QRect(100, 80, 60, 30)), 80, 40)
        out["fill"] = [list(c), how]
        ok = all(abs(a - b) <= 3 for a, b in zip(c, (0x33, 0x66, 0x99))) and QColor(moved.pixel(200, 140)).getRgb()[:3] == (255, 0, 0)
        import effects

        white = QImage(300, 200, QImage.Format_ARGB32)
        white.fill(QColor("white"))
        p = QPainter(white)
        p.setBrush(QColor("#cc2222"))
        p.setPen(QColor("#cc2222"))
        p.drawEllipse(80, 40, 140, 120)
        p.end()
        cut, _ = effects.remove_background(white, 30)
        ok = ok and cut.pixelColor(4, 4).alpha() == 0 and cut.pixelColor(150, 100).alpha() == 255
        if not ocr.available():
            out["words"] = "no recognition language is installed here: the words part was not tested"
            return ok, out
        img = QImage(700, 120, QImage.Format_ARGB32)
        img.fill(QColor("#f2efe6"))
        p = QPainter(img)
        f = QFont("Arial")
        f.setPixelSize(40)
        p.setFont(f)
        p.setPen(QColor("#2a3a6a"))
        p.drawText(20, 70, "Invoice for Jane Doe")
        p.end()
        res = ocr.recognize(img)
        line = textedit.line_at(res, QPoint(100, 55))
        if line is None:
            return False, {"note": "the words were not found", "read": [w.text for w in res.words]}
        new, how3 = textedit.replace_text(img, line.rect, "Paid in full", size=textedit.guess_size(line.rect))
        again = [w.text.lower() for w in ocr.recognize(new).words]
        out["words"] = {"was": line.text, "now": again, "how": how3}
        return ok and "paid" in again and "jane" not in again and "doe" not in again, out

    check("a fill from what is round it, Move and fill, the background taken out, and words changed in place and read back as the new words", change_words_for_real)

    def step_capture():
        """The real thing end to end, on a throwaway machine: the real mouse hook hears real clicks (sent with the system's own input
        call), Windows' own UI Automation names the button, the window under the click is pictured, and each click is kept in the
        library as a numbered capture titled with its sentence."""
        import store
        import stepsession
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QPushButton, QVBoxLayout

        win = QWidget()
        win.setWindowTitle("Sidenote steps window")
        lay = QVBoxLayout(win)
        btn = QPushButton("Save")
        btn.setAccessibleName("Save")
        lay.addWidget(btn)
        win.setGeometry(60, 60, 300, 200)
        win.show()
        win.raise_()
        win.activateWindow()
        QTest.qWait(1000)
        rect = stepsession.widget_rect(win)
        ratio = rect.width() / max(1, win.frameGeometry().width())
        c = btn.mapTo(win, btn.rect().center())
        fx = win.mapToGlobal(QPoint(0, 0))
        px = rect.x() + round((fx.x() - win.frameGeometry().x() + c.x()) * ratio)
        py = rect.y() + round((fx.y() - win.frameGeometry().y() + c.y()) * ratio)
        got = {}
        sess = stepsession.StepSession({"pin_color": "#ff3b30", "steps_area": "window"}, capture.list_windows, capture.grab_rect,
                                       capture.app_name, capture.hide_from_capture, lambda: [])
        sess.finished.connect(lambda ids, note: got.update(ids=ids, note=note))
        if not sess.start(QPoint(px, py)):
            return False, "the real mouse hook could not be installed"
        u = ctypes.windll.user32
        u.SetCursorPos(px, py)
        QTest.qWait(300)
        u.mouse_event(0x0002, 0, 0, 0, 0)  # left down
        u.mouse_event(0x0004, 0, 0, 0, 0)  # left up
        QTest.qWait(1300)
        sess.stop()
        QTest.qWait(2500)
        win.close()
        if not got.get("ids"):
            return False, {"note": got.get("note"), "steps": len(sess.recorder.steps), "point": [px, py]}
        doc = store.load(got["ids"][0])
        title = doc.title if doc else ""
        pins = doc.pins() if doc else []
        zone = (doc.step or {}).get("rect") if doc else None  # where Windows said the button is
        events = sess.hook.events  # every mouse message the hook on its own thread heard
        after = ""
        if doc and zone:  # redacting the button takes the words away (the real place, from the real UI Automation)
            doc.redact(QRect(*zone))
            after = doc.title
        ok = bool(doc) and "Save" in title and len(pins) == 1 and doc.base.width() >= 200 and bool(zone) and events > 0 and after == "Click here (step 1)"
        return ok, {
            "title": title, "pin": [pins[0].x, pins[0].y] if pins else None, "size": [doc.base.width(), doc.base.height()] if doc else None,
            "app": doc.source_app if doc else "", "tags": doc.tags if doc else None, "click": [px, py], "words_rect": zone, "hook_events": events,
            "after_redaction": after}

    check("step capture: real clicks are heard, the button is named by Windows and each click is kept", step_capture)

    def red_backdrop():
        """Shows a full-screen red window of ANOTHER process and waits until the screen shows it (a window of the recording process is kept out of a
        recording on purpose, so it could not stand for the screen): a second copy of this program. Returns (a function that ends it, the screen's
        rectangle in screen pixels, the screen's geometry). Raises RuntimeError when it never came up. (A first try used a PowerShell form: starting
        .NET in a fresh Sandbox keeps the machine busy for minutes and the next display scale's timing-sensitive scrolling check failed behind it.)"""
        import subprocess

        from PySide6.QtCore import QRect
        from PySide6.QtGui import QColor, QGuiApplication

        screen = QGuiApplication.primaryScreen()
        g = screen.geometry()
        phys = capture.physical_rect(g, screen.devicePixelRatio())
        cmd = [sys.executable, "--selftest-backdrop"] if getattr(sys, "frozen", False) else [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "sidenote.py"), "--selftest-backdrop"]
        foreign = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)

        def stop():
            try:
                foreign.kill()
            except OSError:
                pass

        for _ in range(40):  # up to ~16 s for the window to come up
            QTest.qWait(400)
            shot = capture.grab_rect(QRect(phys.center().x() - 4, phys.center().y() - 4, 8, 8))
            if shot is not None and not shot.isNull():
                c = QColor(shot.pixel(2, 2))
                if abs(c.red() - 224) < 40 and c.green() < 80 and c.blue() < 80:
                    return stop, phys, g
        stop()
        raise RuntimeError("the red window of the second program never came up")

    def record_screen():
        """The real thing end to end, on a throwaway machine: the real screen is recorded to a real MP4 by Windows' own encoder, an area chosen to be
        hidden is black in the file, and neither the recording's own bar nor a window of Sidenote's opened DURING the recording is in the picture.
        Sound is probed only to see whether a device exists (nothing is recorded from it)."""
        import clips
        import recordsession
        import recorder
        import stepsession
        import store
        import wasapi
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtGui import QColor, QGuiApplication

        try:
            stop_foreign, phys, g = red_backdrop()
        except RuntimeError as e:
            return False, {"note": str(e)}
        try:
            area = QRect(phys)  # (a recording's area is in screen pixels, not in the scaled units Qt's windows use)
            hide = [(60, 60, 140, 90)]
            settings = recorder.RecordSettings(QRect(area), fps=10, countdown=0, hide=hide, title="selftest recording")
            session = recordsession.RecordSession(settings)
            why = session.start()
            if why:
                stop_foreign()
                return False, {"could not start": why}
            blue = QWidget(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            blue.setStyleSheet("background:#2020e0;")
            blue.setGeometry(g.x() + g.width() // 3, g.y() + g.height() // 2, 260, 160)
            got = {}
            session.finished.connect(lambda cid, note: got.update(cid=cid, note=note))
            QTest.qWait(700)
            blue.show()  # a window of Sidenote's that opens while it records
            QTest.qWait(2200)
            bar_rect = stepsession.widget_rect(session.bar)
            blue_rect = stepsession.widget_rect(blue)
            session.stop()
            QTest.qWait(2500)
            blue.close()
            stop_foreign()
            if not got.get("cid"):
                return False, {"note": got.get("note")}
            video = store.clip_video(got["cid"])
            img, _t = clips.frame_at(video, 1_500_000)  # 0.15 s in
            late, _t2 = clips.frame_at(video, 20_000_000)  # about 2 s in: the blue window has been open for a while

            def col(im, x, y):
                c = QColor(im.pixel(max(0, min(im.width() - 1, x)), max(0, min(im.height() - 1, y))))
                return [c.red(), c.green(), c.blue()]

            def is_(c, want, tol=60):
                return all(abs(a - b) <= tol for a, b in zip(c, want))

            ox, oy = area.x(), area.y()
            probes = {
                "plain": col(late, late.width() - 30, 30),
                "hidden": col(late, 60 + 70, 60 + 45),
                "bar": col(late, bar_rect.center().x() - ox, bar_rect.center().y() - oy),
                "own window": col(late, blue_rect.center().x() - ox, blue_rect.center().y() - oy),
            }
            meta = store.load_clip_meta(got["cid"]) or {}
            audio = {}
            for kind in ("system", "mic"):
                try:
                    wasapi.AudioSource(kind).close()
                    audio[kind] = "device present"
                except Exception as e:  # (no device in the sandbox is fine)
                    audio[kind] = str(e)[:80]
            ok = (is_(probes["plain"], (0xe0, 0x20, 0x20)) and is_(probes["hidden"], (0, 0, 0)) and is_(probes["bar"], (0xe0, 0x20, 0x20))
                  and is_(probes["own window"], (0xe0, 0x20, 0x20)) and meta.get("frames", 0) >= 10 and session.bar_hidden)
            return ok, {"probes": probes, "frames": meta.get("frames"), "size": [meta.get("width"), meta.get("height")], "bar_hidden": session.bar_hidden,
                        "audio": audio, "note": got.get("note"), "area": [area.x(), area.y(), area.width(), area.height()]}
        finally:
            stop_foreign()  # (whichever way this ends, the second program's window does not stay on the screen)

    check("screen recording: the real screen to a real MP4, a hidden area black, the bar and Sidenote's own windows kept out", record_screen)

    def native_window_hidden():
        """for real: a window that is not Qt's (a Windows message box stands in for a file dialog: both are made by Windows, in this process)
        is found among the program's windows, kept out of captures by the same call the recording uses, and given back."""
        import ctypes
        import threading
        from ctypes import wintypes

        u = ctypes.WinDLL("user32")
        u.GetClassNameW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
        u.PostMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
        u.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        before = set(capture.own_windows(1, 1))
        threading.Thread(target=lambda: u.MessageBoxW(None, "Sidenote's self test: this box closes itself.", "Sidenote self test", 0), daemon=True).start()
        handle = 0
        for _ in range(40):
            QTest.qWait(250)
            for h in capture.own_windows(1, 1):
                if h not in before:
                    buf = ctypes.create_unicode_buffer(64)
                    u.GetClassNameW(h, buf, 64)
                    if buf.value == "#32770":  # (the class of Windows' own dialogs)
                        handle = h
            if handle:
                break
        if not handle:
            return False, {"note": "the message box was never found among the program's windows"}
        try:
            hidden = capture.hide_from_capture(handle)
            affinity = wintypes.DWORD()
            u.GetWindowDisplayAffinity(handle, ctypes.byref(affinity))
            given_back = capture.show_in_capture(handle)
            after = wintypes.DWORD()
            u.GetWindowDisplayAffinity(handle, ctypes.byref(after))
        finally:
            u.PostMessageW(handle, 0x0010, 0, 0)  # WM_CLOSE
        return (hidden and affinity.value in (0x11, 0x01) and given_back and after.value == 0), {"affinity": affinity.value, "after": after.value, "handle": handle}

    check("a window that is not Qt's (a Windows dialog) is found, kept out of captures and given back", native_window_hidden)

    def record_effects():
        """a real click (the system's own input call) makes a ring in the video, the pointer has its halo, a mark drawn in draw mode
        is in the picture while the drawing windows are not, and a camera picture (a video file standing in for one: the Sandbox has no camera, and
        nothing here may touch a real one) is in its corner. The cameras of the computer are only listed."""
        import shutil
        import tempfile

        import clips
        import export
        import liveeffects
        import mf
        import recordsession
        import recorder
        import stepsession
        import store
        import webcam
        from PySide6.QtCore import QPoint, QRect, Qt
        from PySide6.QtGui import QColor, QImage

        listed = webcam.cameras()  # (only asks which exist: no exception, whatever the answer)
        cam_dir = tempfile.mkdtemp(prefix="sidenote-cam-")  # (removed when the check ends, whatever it does)
        stand_in = os.path.join(cam_dir, "camera.mp4")
        try:  # (from the line after mkdtemp: whatever goes wrong before the main try, the folder goes too)
            cw = export.ClipWriter(stand_in, 160, 120, 10)
            blue = QImage(160, 120, QImage.Format_RGB32)
            blue.fill(QColor("#2020e0"))
            for i in range(10):
                cw.add(blue, int(i * mf.TICKS / 10), int(mf.TICKS / 10))
            cw.finish()
            stop_foreign, phys, g = red_backdrop()
        except BaseException as e:
            shutil.rmtree(cam_dir, ignore_errors=True)
            if isinstance(e, RuntimeError):
                return False, {"note": str(e)}
            raise
        try:
            area = QRect(phys)
            settings = recorder.RecordSettings(QRect(area), fps=10, countdown=0, pointer=False, halo=True, ripple=True, ink=True, ink_fade=0, camera=0,
                                               camera_corner="tl", camera_size="large", title="selftest effects")
            session = recordsession.RecordSession(settings, camera_factory=lambda i: webcam.open_file(stand_in))
            why = session.start()
            if why:
                return False, {"could not start": why}
            got = {}
            session.finished.connect(lambda cid, note: got.update(cid=cid, note=note))
            spot = QPoint(area.x() + area.width() // 2, area.y() + area.height() // 3)  # where the pointer will be, in screen pixels
            u = ctypes.windll.user32
            u.SetCursorPos(spot.x(), spot.y())
            QTest.qWait(1000)
            t_click = session.rec.elapsed()
            u.mouse_event(0x0002, 0, 0, 0, 0)  # left down
            QTest.qWait(150)  # (held as long as a person holds a click: the button state is read between pictures)
            u.mouse_event(0x0004, 0, 0, 0, 0)  # left up
            QTest.qWait(1300)
            t_tap = session.rec.elapsed()
            u.mouse_event(0x0002, 0, 0, 0, 0)  # a tap with no time at all between down and up: told, not required
            u.mouse_event(0x0004, 0, 0, 0, 0)
            QTest.qWait(500)
            session.bar.draw.setChecked(True)  # draw mode: the overlay takes the pen (Qt's own mouse events stand in for the pen: the real pointer stays where it is)
            QTest.qWait(500)
            ov = session.overlay
            palette_rect = stepsession.widget_rect(session.palette) if session.palette is not None else QRect()
            session.palette.pick_color("green") if session.palette is not None else None
            y_line = round(area.height() * 0.75 / ov.ratio)
            x0, x1 = round(area.width() * 0.25 / ov.ratio), round(area.width() * 0.6 / ov.ratio)
            QTest.mousePress(ov, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y_line))
            for x in range(x0, x1, 12):
                QTest.mouseMove(ov, QPoint(x, y_line))
                QTest.qWait(30)
            QTest.mouseRelease(ov, Qt.LeftButton, Qt.NoModifier, QPoint(x1, y_line))
            QTest.qWait(1200)
            t_ink = session.rec.elapsed()
            ov_rect = stepsession.widget_rect(ov)
            session.stop()
            QTest.qWait(2500)
            if not got.get("cid"):
                return False, {"note": got.get("note")}
            video = store.clip_video(got["cid"])
            meta = store.load_clip_meta(got["cid"]) or {}

            def at(seconds):
                return clips.frame_at(video, int(max(0.0, seconds) * mf.TICKS))[0]

            def col(im, x, y):
                c = QColor(im.pixel(max(0, min(im.width() - 1, x)), max(0, min(im.height() - 1, y))))
                return [c.red(), c.green(), c.blue()]

            ox, oy = area.x(), area.y()
            cx, cy = spot.x() - ox, spot.y() - oy
            before, late = at(t_click - 0.3), at(t_ink - 0.2)

            def ringish(c):  # (the left button's ring is blue; over the red backdrop it is a purple-blue, fainter as it spreads and fades)
                return c[2] > 70 and c[0] < 190

            def ring_in(frame):
                return any(ringish(col(frame, cx + side * dx, cy)) for dx in range(6, 54, 2) for side in (1, -1))

            # a beat that takes long (a slow machine, a larger scale) puts the ring's first picture later: look at several moments after the press
            ring_ok = any(ring_in(at(t_click + dt)) for dt in (0.1, 0.2, 0.3, 0.4))
            tap_ring_seen = any(ring_in(at(t_tap + dt)) for dt in (0.1, 0.2, 0.3, 0.4))  # (an instant tap: needs the system to say a button was pressed since it was last asked)
            halo = col(before, cx, cy)
            no_ring_before = not ring_in(before)
            mark = col(late, round((x0 + x1) / 2 * ov.ratio), round(y_line * ov.ratio))
            pip = liveeffects.pip_rect((late.width(), late.height()), (160, 120), "tl", "large")
            pip_c = col(late, pip.center().x(), pip.center().y())
            ov_c = col(late, ov_rect.center().x() - ox, ov_rect.top() - oy + 12 + 40)
            pal_c = col(late, palette_rect.center().x() - ox, palette_rect.center().y() - oy)

            def is_(c, want, tol=60):
                return all(abs(a - b) <= tol for a, b in zip(c, want))

            ok = (halo[0] > 200 and halo[1] > 62 and halo[2] < 70 and ring_ok and no_ring_before and is_(mark, (52, 199, 89), 70) and is_(pip_c, (0x20, 0x20, 0xe0), 60)
                  and is_(ov_c, (0xe0, 0x20, 0x20)) and is_(pal_c, (0xe0, 0x20, 0x20)) and meta.get("camera") is True and meta.get("frames", 0) >= 20)
            return ok, {"halo": halo, "ring_seen": ring_ok, "instant_tap_ring_seen": tap_ring_seen, "no_ring_before_click": no_ring_before, "mark": mark, "pip": pip_c, "overlay_area": ov_c, "palette": pal_c,
                        "frames": meta.get("frames"), "cameras_listed": listed, "note": got.get("note"), "spot": [cx, cy]}
        finally:
            stop_foreign()
            shutil.rmtree(cam_dir, ignore_errors=True)

    check("recording effects: a real click makes a ring, the pointer has a halo, a drawn mark and a camera picture are in the video, the drawing windows are not", record_effects)

    def record_dialog_not_under_the_picker():
        """The options of a recording are asked while the frozen, always-on-top picture of the picker is already gone (it used to be closed only after the dialog)."""
        import picker as pickermod
        from PySide6.QtCore import QPoint

        seen = {}

        def ask(region, still, heading="", window=False):
            seen["overlays"] = [o for o in qa.topLevelWidgets() if isinstance(o, pickermod._Overlay) and o.isVisible()]
            return None  # (the person cancels)

        ctl.ask_record_settings = ask
        try:
            ctl.start("record")
            QTest.qWait(1200)
            pk = ctl.pickers[0]
            g = pk.overlays[0].geometry()
            take_area(pk, QPoint(g.width() // 4, g.height() // 4), QPoint(g.width() // 2, g.height() // 2))
            QTest.qWait(600)
        finally:
            del ctl.ask_record_settings
            for p in list(ctl.pickers):
                p.close()
            ctl._busy = False
        return "overlays" in seen and not seen["overlays"], {"picker windows still shown when the options were asked": len(seen.get("overlays", [])) if "overlays" in seen else "the options were never asked"}

    check("the options of a recording are not hidden under the picker's frozen picture", record_dialog_not_under_the_picker)

    def editor_identity():
        """Sidenote Editor is its own app to Windows: its real window carries its own taskbar identity (the capture window does not take it), and a start opens it."""
        import handoff

        ctl.show_library()
        QTest.qWait(300)
        shell = ctl.shell
        editor_id = handoff.window_app_id(int(shell.winId()))
        title = shell.windowTitle()
        ctl.show_capture_window()
        QTest.qWait(200)
        panel_id = handoff.window_app_id(int(ctl.capture_window.winId()))
        shell.close()
        ctl.capture_window.close()
        return (editor_id == handoff.EDITOR_APP_ID and panel_id != handoff.EDITOR_APP_ID and title == "Sidenote Editor",
                {"the Editor window's identity": editor_id, "its title": title, "the capture window's own identity (none: it has the program's)": panel_id})

    check("Sidenote Editor is its own app to Windows: its window has its own taskbar identity", editor_identity)

    results["_screens"] = [[s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height(), s.devicePixelRatio()] for s in qa.screens()]
    try:
        results["_system_dpi"] = ctypes.windll.user32.GetDpiForSystem()
    except Exception:
        results["_system_dpi"] = 0
    results["_all_ok"] = all(v["ok"] for k, v in results.items() if not k.startswith("_"))
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    return 0 if results["_all_ok"] else 1
