"""Text recognition with Windows' own offline engine: it reads, it finds the right boxes, it never touches the network."""
import os
import subprocess
import sys
import time

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter

import ocr

pytestmark = pytest.mark.skipif(not ocr.available(), reason="this computer has no Windows text recognition language")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def text_image(lines, width=760, size=24, step=60, top=45):
    """A white picture with each (x, y-offset-from-top-of-line-n, text) drawn in a real font (the offscreen platform has none of its own)."""
    fid = QFontDatabase.addApplicationFont("C:/Windows/Fonts/arial.ttf")
    family = QFontDatabase.applicationFontFamilies(fid)[0]
    img = QImage(width, top + step * len(lines) + 40, QImage.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(QColor("black"))
    p.setFont(QFont(family, size))
    for n, t in enumerate(lines):
        p.drawText(10, top + step * n, t)
    p.end()
    return img


def test_it_reads_the_words_and_where_they_are():
    img = text_image(["Contact: jane.doe@example.com", "Call +44 20 7946 0958 now"])
    r = ocr.recognize(img)
    assert "jane.doe@example.com" in r.text and "7946" in r.text and len(r.lines) == 2
    email = next(w for w in r.words if "@" in w.text)
    assert email.rect.y() < 40 and email.rect.x() > 100 and email.rect.width() > 250  # on the first line, after "Contact:"
    assert all(img.rect().contains(w.rect) or img.rect().intersects(w.rect) for w in r.words)


def test_a_region_reads_only_that_part_and_the_boxes_are_in_the_whole_pictures_pixels():
    img = text_image(["first line here", "second line here", "third line here"])
    whole = ocr.recognize(img)
    second = next(l for l in whole.lines if "second" in l.text).rect
    only = ocr.recognize(img, second.adjusted(-5, -5, 5, 5))
    assert only.text == "second line here"
    again = only.words[0].rect
    ref = next(w for w in whole.words if w.text == "second").rect
    assert abs(again.x() - ref.x()) <= 3 and abs(again.y() - ref.y()) <= 3  # the same place in the whole picture
    assert ocr.recognize(img, QRect(-50, -50, 5, 5)).text == "" and ocr.recognize(QImage()).text == ""


def test_a_tall_picture_is_read_in_bands_without_losing_or_doubling_a_line(monkeypatch):
    monkeypatch.setattr(ocr, "BAND", 300)
    monkeypatch.setattr(ocr, "OVERLAP", 60)
    lines = [f"line number {n} of the page" for n in range(14)]
    img = text_image(lines, step=62)
    r = ocr.recognize(img)
    got = [l.text for l in r.lines]
    assert got == lines, got
    ys = [l.rect.y() for l in r.lines]
    assert ys == sorted(ys) and all(abs((ys[i + 1] - ys[i]) - 62) <= 4 for i in range(len(ys) - 1))  # boxes are in whole-picture pixels


def test_a_picture_with_no_text_gives_an_empty_result():
    img = QImage(300, 200, QImage.Format_ARGB32)
    img.fill(QColor("#336699"))
    assert ocr.recognize(img).text == ""


def test_the_job_calls_back_on_the_window_thread_with_the_result(qapp):
    got = []
    ocr.run_async(text_image(["hello world"]), None, lambda r, e: got.append((r, e)))
    end = time.time() + 20
    while not got and time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)
    assert got and got[0][1] == "" and "hello world" in got[0][0].text


NO_NETWORK_SCRIPT = r'''
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
class Block:  # every module that could open a connection is refused, in this process, before anything is imported
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("socket", "_socket", "ssl", "_ssl", "asyncio", "http", "urllib", "selectors", "ftplib", "smtplib"):
            raise ImportError("blocked: " + name)
sys.meta_path.insert(0, Block())
for n in ("socket", "_socket", "ssl", "_ssl", "asyncio", "http", "urllib", "selectors"):
    sys.modules.pop(n, None)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter
app = QGuiApplication([])
fid = QFontDatabase.addApplicationFont("C:/Windows/Fonts/arial.ttf")
fam = QFontDatabase.applicationFontFamilies(fid)[0]
img = QImage(500, 90, QImage.Format_ARGB32); img.fill(QColor("white"))
p = QPainter(img); p.setPen(QColor("black")); p.setFont(QFont(fam, 24)); p.drawText(10, 55, "offline reading works"); p.end()
import ocr
loops = int(sys.argv[2])
for _ in range(loops):
    r = ocr.recognize(img)
    assert "offline" in r.text, r.text
print("OK", sorted(m for m in sys.modules if m.split(".")[0] in ("socket", "_socket", "ssl", "_ssl", "asyncio", "http", "urllib", "selectors")))
'''


def _connections(pid: int):
    """Every TCP and UDP endpoint netstat shows for this process."""
    out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=30).stdout
    return [l.strip() for l in out.splitlines() if l.split() and l.split()[-1] == str(pid) and l.split()[0] in ("TCP", "UDP")]


def test_reading_works_with_every_network_module_refused_and_opens_no_connection(tmp_path):
    """The evidence asked for (not a guarantee): the recognition runs in a process where socket, ssl, asyncio, http, urllib and selectors cannot
    be imported, none got loaded, and in the samples taken every 50 ms while it reads (many times over) the process has no TCP or UDP endpoint."""
    script = tmp_path / "probe.py"
    script.write_text(NO_NETWORK_SCRIPT, encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-I", str(script), ROOT, "25"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            cwd=str(tmp_path))
    seen = []
    while proc.poll() is None:
        seen += _connections(proc.pid)
        time.sleep(0.05)
    out, err = proc.communicate()
    assert proc.returncode == 0, err
    assert out.startswith("OK []"), out  # no network module was loaded in the process
    assert seen == [], seen  # and no connection was seen open in any sample
    assert "winrt" not in ocr.__doc__.lower() or "no Python binding" in ocr.__doc__


def test_reading_leaves_no_com_object_alive_on_any_way_out(monkeypatch):
    """The live-object count is the same after a read, a read of a picture with no text, a failure part way and the availability check."""
    import com

    live = com.live_count()
    ocr.available()
    res = ocr.recognize(text_image(["Hello there"]))
    assert "Hello" in res.text
    ocr.recognize(text_image([" "]))
    assert com.live_count() == live, com.live_names()
    real = ocr._Obj.call

    def failing(self, index, argtypes, *args):
        raise OSError("made-up failure")

    monkeypatch.setattr(ocr._Obj, "call", failing)
    try:
        ocr.recognize(text_image(["Hello there"]))
    except Exception:
        pass
    monkeypatch.setattr(ocr._Obj, "call", real)
    assert com.live_count() == live, com.live_names()
