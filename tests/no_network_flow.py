"""Run by test_no_network.py in a fresh interpreter: every way to reach the network is made unimportable, then the whole program
is used (capture, edit, redact, every export, the library, the guide, settings, hotkeys). Prints OK and the modules loaded."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import network_modules

BLOCKED = list(network_modules.PYTHON) + ["PySide6." + q for q in network_modules.QT]  # a blocked package blocks its submodules too
for name in BLOCKED:
    sys.modules[name] = None  # importing it now raises ImportError

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["SIDENOTE_DATA"] = tempfile.mkdtemp(prefix="sidenote-nonet-")
import atexit
import shutil

atexit.register(shutil.rmtree, os.environ["SIDENOTE_DATA"], True)  # (nothing is left in %TEMP%)
os.environ["SIDENOTE_TEST"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import app as appmod
import export
import hotkeys
import store

qa = QApplication([])
img = QImage(400, 300, QImage.Format_ARGB32)
img.fill(0xFF336699)
ctl = appmod.Controller(grab=lambda: (img, QRect(0, 0, 400, 300)), windows=lambda own=(): [], use_tray=False, register_keys=False)
ctl.start("screen")
QTest.qWait(400)
ed = ctl.editors[0]
ed.choose("pin")
ed.canvas.press(QPointF(50, 50)); ed.canvas.release(QPointF(50, 50))
ed.canvas.doc.pins()[0].text = "note"
ed.choose("redact")
ed.canvas.press(QPointF(100, 100)); ed.canvas.release(QPointF(200, 180))
ed.copy()
out = tempfile.mkdtemp(prefix="sidenote-nonet-out-")
atexit.register(shutil.rmtree, out, True)
export.save_png(ed.canvas.doc, os.path.join(out, "a.png"))
export.export_markdown(ed.canvas.doc, os.path.join(out, "md"))
export.export_guide([ed.canvas.doc], os.path.join(out, "g"), "Guide")
ed.save_library()
lib = appmod.Library(ctl)
dlg = appmod.SettingsDialog(store.load_settings(), hotkeys.Hotkeys(lambda n: None))
assert hotkeys.check("Ctrl+Alt+Shift+F22")[0]
import officecom
import spellcheck

try:  # Windows' own spell checker (where it has a dictionary): it answers inside this process, and nothing may be loaded that can reach the network
    with spellcheck.Checker() as sc:
        sc.suggest("mistakke") if sc.check("This sentence has a mistakke in it.") else None
except spellcheck.SpellError:
    pass
assert officecom.running(lambda progid: None) == {"word": False, "powerpoint": False, "excel": False}  # (asking which Office programs are open; none is looked for for real)
ed._dirty = False
ed.close()

loaded = sorted(m for m in sys.modules if sys.modules[m] is not None and (m.split(".")[0] in ("socket", "ssl", "http", "urllib") or "Network" in m))
assert not loaded, loaded
print("OK", len([m for m in sys.modules if m.startswith("PySide6")]))
QApplication.clipboard().clear()  # the offscreen clipboard crashes at exit while it holds a mime data
