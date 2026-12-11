"""Runs INSIDE a hidden Windows desktop (see hidden.py): the real screen grab, the real window list and the real hotkey path, on a
desktop nobody can see. Writes its results as JSON to the file named in argv[1]."""
import json
import os
import sys
import tempfile
import traceback

os.environ.pop("QT_QPA_PLATFORM", None)  # the real windows platform: this is the point of this probe
os.environ["SIDENOTE_DATA"] = tempfile.mkdtemp(prefix="sidenote-live-")
import atexit
import shutil

atexit.register(shutil.rmtree, os.environ["SIDENOTE_DATA"], True)  # (nothing is left in %TEMP%)
os.environ["SIDENOTE_TEST"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

out = {"steps": {}}


def step(name, fn):
    try:
        out["steps"][name] = fn()
    except Exception:
        out["steps"][name] = {"error": traceback.format_exc()}


def main():
    import ctypes
    from ctypes import wintypes

    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QColor, QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    import app as appmod
    import capture
    import hotkeys
    from probes import COLORS, Swatch, quarter_colors

    qa = QApplication([])
    out["platform"] = qa.platformName()
    out["screens"] = [[s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height(), s.devicePixelRatio()] for s in qa.screens()]

    sw = Swatch()
    sw.setWindowTitle("Sidenote live probe window")
    sw.setGeometry(60, 40, 400, 300)
    sw.show()
    QTest.qWait(600)
    out["swatch"] = [sw.x(), sw.y(), sw.width(), sw.height()]

    def grab():
        img, box = capture.grab_desktop()
        found = quarter_colors(img, (box.x(), box.y()), sw)  # the colors at the middle of each quarter, as found in the real grab
        return {"size": [img.width(), img.height()], "origin": [box.x(), box.y()], "colors": found, "expected": COLORS}

    step("grab", grab)

    def windows():
        own = set()
        ws = capture.list_windows(own)
        mine = [w for w in ws if "live probe" in w.title]
        return {"count": len(ws), "mine": [[w.rect.x(), w.rect.y(), w.rect.width(), w.rect.height()] for w in mine]}

    step("windows", windows)

    def flow_screen():
        ctl = appmod.Controller(use_tray=False, register_keys=False)
        ctl.start("screen")
        QTest.qWait(700)
        ed = ctl.editors[0]
        d = ed.canvas.doc
        res = {"size": [d.base.width(), d.base.height()], "colors": [QColor(d.base.pixel(*pt)).name() for pt in ((100 + 100, 40 + 75), (60 + 300, 40 + 75))]}
        ed._dirty = False
        ed.close()
        return res

    step("flow_screen", flow_screen)

    def flow_window():
        ctl = appmod.Controller(use_tray=False, register_keys=False)
        ctl.start("window")
        QTest.qWait(700)
        pk = ctl.pickers[0]
        mine = [w for w in pk.model.windows if "live probe" in w.title]
        res = {"offered": len(pk.model.windows), "mine": len(mine)}
        if mine:
            c = mine[0].rect.center()
            pk.model.press(c)
            pk.model.release(c)
            pk._finish()
            ed = ctl.editors[0]
            res["size"] = [ed.canvas.doc.base.width(), ed.canvas.doc.base.height()]
            ed._dirty = False
            ed.close()
        else:
            pk.model.cancel()
            pk._finish()
        return res

    step("flow_window", flow_window)

    def hotkey():
        seen = []
        h = hotkeys.Hotkeys(seen.append)
        ok, msg = h.set("region", "Ctrl+Alt+Shift+F22")
        if not ok:
            return {"ok": False, "msg": msg}
        hid = next(iter(h.ids))
        # Windows posts WM_HOTKEY to the thread when the combination is pressed; posting it ourselves is the same message
        ctypes.windll.user32.PostThreadMessageW(ctypes.windll.kernel32.GetCurrentThreadId(), hotkeys.WM_HOTKEY, hid, 0)
        QTest.qWait(300)
        h.clear()
        return {"ok": True, "seen": seen}

    step("hotkey", hotkey)
    sw.close()


try:
    main()
except Exception:
    out["fatal"] = traceback.format_exc()
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(out, f)
