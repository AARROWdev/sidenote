from conftest import as_static
import safetext
"""changing the words in a picture in place (textedit.py), the Change words tool and its dialog. The text recognition is made up (it answers with
the boxes the test drew); nothing reads a real screen."""
import pytest
from PySide6.QtCore import QPoint, QPointF, QRect
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import QDialog

import imagedialogs
import ocr
import textedit
from document import Document

BG = "#f2efe6"
INK = "#2a3a6a"


def card(text="Hello World 4471", bg=BG, size=18, gradient=False):
    img = QImage(360, 120, QImage.Format_ARGB32)
    img.fill(QColor(bg))
    if gradient:
        for y in range(120):
            for x in range(360):
                img.setPixelColor(x, y, QColor(120 + x // 3, 110 + y // 2, 200))
    p = QPainter(img)
    f = QFont(textedit.DEFAULT_FAMILY)
    f.setPixelSize(size)
    p.setFont(f)
    p.setPen(QColor(INK))
    p.drawText(20, 60, text)
    p.end()
    fm = QFontMetrics(f)
    rect = QRect(20, 60 - fm.ascent(), fm.horizontalAdvance(text), fm.height())
    return img, rect


def made_up_result(rect, text):
    words = [ocr.Word(text=w, rect=rect) for w in text.split()]
    return ocr.Result(lines=[ocr.Line(text=text, words=words)])


def differs(img, rect, color):
    c = QColor(color)
    return sum(1 for y in range(rect.top(), rect.bottom() + 1) for x in range(rect.left(), rect.right() + 1)
               if max(abs(a - b) for a, b in zip(img.pixelColor(x, y).getRgb()[:3], c.getRgb()[:3])) > 12)


def test_the_line_under_a_click_or_the_nearest_one_is_found():
    r1, r2 = QRect(20, 20, 200, 20), QRect(20, 80, 200, 20)
    res = ocr.Result(lines=[ocr.Line("one", [ocr.Word("one", r1)]), ocr.Line("two", [ocr.Word("two", r2)])])
    assert textedit.line_at(res, QPoint(50, 30)).text == "one"
    assert textedit.line_at(res, QPoint(50, 92)).text == "two"
    assert textedit.line_at(res, QPoint(50, 46)).text == "one", "just under a line still means that line"
    assert textedit.line_at(res, QPoint(300, 200)) is None
    assert textedit.line_at(ocr.Result(), QPoint(1, 1)) is None


def test_the_background_and_the_color_of_the_words_are_measured():
    img, rect = card()
    bg, spread = textedit.background_of(img, rect)
    assert bg.name() == BG and spread < 1
    col = textedit.color_of_words(img, rect, bg)
    assert max(abs(a - b) for a, b in zip(col.getRgb()[:3], QColor(INK).getRgb()[:3])) < 40
    busy, rect2 = card(gradient=True)
    assert textedit.background_of(busy, rect2)[1] > 0


def test_shorter_words_leave_a_clean_plain_background_and_the_new_words_are_in_the_old_color():
    img, rect = card("Hello World 4471")
    new, how = textedit.replace_text(img, rect, "Hi", size=textedit.guess_size(rect))
    assert new is not None and "plain background" in how
    old_tail = QRect(rect.left() + 60, rect.top() - 2, rect.width() - 60, rect.height() + 4)
    assert differs(new, old_tail, BG) == 0, "where the old words were (and the new ones are not) the background is exactly itself"
    head = QRect(rect.left(), rect.top(), 24, rect.height())
    assert differs(new, head, BG) > 15, "the new words are drawn from the left of where the old ones began"
    dark = [new.pixelColor(x, y).getRgb()[:3] for x in range(rect.left(), rect.left() + 24) for y in range(rect.top(), rect.bottom())]
    nearest = min(dark, key=lambda c: sum(abs(a - b) for a, b in zip(c, QColor(INK).getRgb()[:3])))
    assert sum(abs(a - b) for a, b in zip(nearest, QColor(INK).getRgb()[:3])) < 60


def test_the_picture_outside_the_words_is_not_touched():
    img, rect = card()
    p = QPainter(img)
    p.fillRect(250, 90, 60, 20, QColor("#ff0000"))
    p.end()
    new, _ = textedit.replace_text(img, rect, "X")
    far = [(x, y) for x in range(0, 360, 5) for y in range(0, 120, 5) if not rect.adjusted(-6, -6, 6, 6).contains(x, y)]
    assert all(new.pixel(x, y) == img.pixel(x, y) for x, y in far)


def test_empty_new_words_just_take_the_old_ones_out_and_a_box_with_no_words_says_so():
    img, rect = card()
    new, how = textedit.replace_text(img, rect, "")
    assert differs(new, rect, BG) == 0
    blank = QImage(200, 60, QImage.Format_ARGB32)
    blank.fill(QColor(BG))
    new2, how2 = textedit.replace_text(blank, QRect(10, 10, 100, 20), "Hi")
    assert "No old words were found" in how2 and differs(new2, QRect(10, 10, 100, 20), BG) > 5


def test_a_busy_background_is_filled_from_round_it_and_the_result_says_so():
    img, rect = card(gradient=True)
    ref, _ = card("", gradient=True)
    new, how = textedit.replace_text(img, rect, "")
    assert "not plain" in how
    worst = max(max(abs(a - b) for a, b in zip(new.pixelColor(x, y).getRgb()[:3], ref.pixelColor(x, y).getRgb()[:3])) for x in range(rect.left(), rect.right(), 4) for y in range(rect.top(), rect.bottom(), 3))
    assert worst < 24, worst


def test_a_slope_is_filled_from_round_it_unless_it_is_so_gentle_that_a_flat_color_is_within_the_limit():
    # (the width of the line depends on the font the machine falls back to, so what is asked is the RESULT: the old words are gone and nothing is out by much)
    for text, must_fill in (("Hello World 4471", True), ("Hi 44", False), ("A", False)):
        img, rect = card(text, gradient=True)
        ref, _ = card("", gradient=True)
        new, how = textedit.replace_text(img, rect, "")
        if must_fill:
            assert "not plain" in how, (text, how)  # a 46-level slope across a whole line: a flat color would be out by over 20 at its ends
        worst = max(max(abs(a - b) for a, b in zip(new.pixelColor(x, y).getRgb()[:3], ref.pixelColor(x, y).getRgb()[:3])) for x in range(rect.left(), rect.right(), 2) for y in range(rect.top(), rect.bottom(), 2))
        assert worst < 14, (text, how, worst)
    img, rect = card()
    assert "plain background" in textedit.replace_text(img, rect, "")[1], "a flat background stays flat"


def test_too_big_or_empty_boxes_and_words_that_run_off_the_picture_are_said():
    img, rect = card()
    assert textedit.replace_text(img, QRect(500, 500, 10, 10), "x")[0] is None
    assert textedit.replace_text(img, QRect(0, 0, 2000, 300), "x")[0] is None
    new, how = textedit.replace_text(img, rect, "A very long line of words that cannot fit on this card at all, not even close")
    assert "past the right edge" in how


def test_the_document_does_it_in_one_undo_step_and_a_steps_words_follow_what_was_changed():
    img, rect = card("Save")
    d = Document(img, "Click the “Save” button")
    d.step = {"n": 2, "verb": "Click", "words": "Click the “Save” button", "named": True, "rect": [rect.x(), rect.y(), rect.width(), rect.height()], "click": [rect.x() + 5, rect.y() + 5]}
    before = d.base.copy()
    assert d.replace_words(rect, "Send")
    assert d.base != before
    assert d.step["words"] == "Click here (step 2)" and "Save" not in d.title, "the control's own words changed, so the sentence made from them goes"
    d.undo()
    assert d.base == before and d.title == "Click the “Save” button"
    assert d.replace_words(QRect(500, 500, 5, 5), "x") == "" and "no words" in d.fill_note.lower()


def test_the_dialog_previews_the_real_change_and_hands_over_what_was_typed(qapp):
    img, rect = card()
    dlg = imagedialogs.ChangeWordsDialog(img, rect, "Hello World 4471")
    assert dlg.values()["text"] == "Hello World 4471" and dlg.size.value() == textedit.guess_size(rect) and "edited" in dlg.note.text()
    dlg.text.setText("Hi")
    dlg.bold.setChecked(True)
    dlg.refresh()
    assert dlg.values() == {"text": "Hi", "size": textedit.guess_size(rect), "bold": True}
    assert dlg.view.pixmap() is not None and not dlg.view.pixmap().isNull()
    dlg.close()


def test_the_change_words_tool_reads_the_picture_offers_the_line_and_applies_the_answer(tmp_path, monkeypatch):
    import app as appmod
    from conftest import noise_image
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    img, rect = card()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "run_async", lambda image, area, handler: handler(made_up_result(rect, "Hello World 4471"), None))
    offered = []

    def answer(self):
        offered.append(self.text.text())
        self.text.setText("Bye")
        return QDialog.Accepted

    monkeypatch.setattr(imagedialogs.ChangeWordsDialog, "exec", answer)
    ctl = appmod.Controller(grab=lambda: (noise_image(100, 80), QRect(0, 0, 100, 80)), use_tray=False, register_keys=False)
    ctl.finish(img)
    ed = ctl.editors[0]
    assert "edit_text" in ed.tool_buttons
    before = ed.canvas.doc.base.copy()
    ed.tool_buttons["edit_text"].click()
    assert ed.canvas.tool == "edit_text"
    ed.canvas.press(QPointF(rect.center().x(), rect.center().y()))
    ed.canvas.release(QPointF(rect.center().x(), rect.center().y()))
    assert offered == ["Hello World 4471"], "the dialog was given the words of the line that was clicked"
    assert ed.canvas.doc.base != before and ed.canvas.tool == "select", "changed, and the tool is put away"
    ed.canvas.doc.undo()
    assert ed.canvas.doc.base == before
    ed.canvas.set_tool("edit_text")
    ed.canvas.press(QPointF(340, 110))  # no words there
    ed.canvas.release(QPointF(340, 110))
    assert offered == ["Hello World 4471"] and "No words were found" in ed.status.currentMessage()
    ed.close()


def test_without_a_recognition_language_the_tool_says_what_to_install(tmp_path, monkeypatch):
    import app as appmod
    from conftest import noise_image
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "information"))
    monkeypatch.setattr(ocr, "available", lambda: False)
    ctl = appmod.Controller(grab=lambda: (noise_image(100, 80), QRect(0, 0, 100, 80)), use_tray=False, register_keys=False)
    ctl.finish(card()[0])
    ed = ctl.editors[0]
    ed.change_words(QPoint(30, 50))
    assert said and "language" in said[0]
    ed.close()


def test_when_the_words_cannot_be_changed_the_status_says_so_and_not_that_they_changed(tmp_path, monkeypatch):
    import app as appmod
    from conftest import noise_image
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    img, rect = card()
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "run_async", lambda image, area, handler: handler(made_up_result(rect, "Hello World 4471"), None))
    monkeypatch.setattr(imagedialogs.ChangeWordsDialog, "exec", lambda self: QDialog.Accepted)
    monkeypatch.setattr(textedit, "replace_text", lambda *a, **k: (None, "That line is too big to change in one go."))
    ctl = appmod.Controller(grab=lambda: (noise_image(100, 80), QRect(0, 0, 100, 80)), use_tray=False, register_keys=False)
    ctl.finish(img)
    ed = ctl.editors[0]
    before = ed.canvas.doc.base.copy()
    ed.change_words(QPoint(int(rect.center().x()), int(rect.center().y())))
    said = ed.status.currentMessage()
    assert ed.canvas.doc.base == before
    assert "were not changed" in said and "too big" in said and "Words changed" not in said, said
    ed.close()


def test_words_on_or_next_to_a_redaction_are_not_changed_and_the_redaction_is_left_as_it_was_made(tmp_path, monkeypatch):
    import app as appmod
    from conftest import noise_image
    from document import Document
    from PySide6.QtWidgets import QMessageBox

    img, rect = card()
    d = Document(img)
    assert d.redact(QRect(rect.left() + 20, rect.top() - 2, 60, rect.height() + 4))
    black = d.base.copy()
    before_level = d.level
    assert d.touches_redaction(rect) and not d.touches_redaction(QRect(rect.left(), rect.bottom() + 40, 50, 10))
    assert d.replace_words(rect, "Hi") == "" and "redaction" in d.fill_note and d.base == black and d.level == before_level
    # it is the picture's redaction that counts: one that has been taken back by undo no longer does
    d.undo()
    assert not d.touches_redaction(rect)
    assert d.replace_words(rect, "Hi") != ""
    # the tool says so too, without opening its window
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "run_async", lambda image, area, handler: handler(made_up_result(rect, "Hello World 4471"), None))
    opened = []
    monkeypatch.setattr(imagedialogs.ChangeWordsDialog, "exec", lambda self: opened.append(1) or QDialog.Rejected)
    ctl = appmod.Controller(grab=lambda: (noise_image(100, 80), QRect(0, 0, 100, 80)), use_tray=False, register_keys=False)
    ctl.finish(img.copy())
    ed = ctl.editors[0]
    assert ed.canvas.doc.redact(QRect(rect.left() + 20, rect.top() - 2, 60, rect.height() + 4))
    ed.change_words(QPoint(int(rect.center().x()), int(rect.center().y())))
    assert not opened and "redaction" in ed.status.currentMessage()
    ed.close()


MEASURE_WORDS = r'''
import ctypes, os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, ROOT)
from ctypes import wintypes
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication
app = QApplication([])
import imagedialogs, textedit

class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
def peak():
    pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
    k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = wintypes.HANDLE
    ps = ctypes.WinDLL("psapi"); ps.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    ps.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PeakWorkingSetSize

W, H = 7000, 5500
img = QImage(W, H, QImage.Format_ARGB32)
img.fill(QColor("#ffffff"))
p = QPainter(img); f = QFont("Arial"); f.setPixelSize(24); p.setFont(f); p.setPen(QColor("#202020")); p.drawText(3000, 2700, "Total due 4471"); p.end()
rect = QRect(2995, 2675, 180, 32)
base = peak()
t = time.time()
dlg = imagedialogs.ChangeWordsDialog(img, rect, "Total due 4471")
dlg.text.setText("Total due 9")
dlg.refresh()
preview = time.time() - t
t = time.time()
new, how = textedit.replace_text(img, rect, "Total due 9", size=24)
job = time.time() - t
extra = (peak() - base) // (1024 * 1024)
same_outside = new.pixel(10, 10) == img.pixel(10, 10) and new.pixel(W - 5, H - 5) == img.pixel(W - 5, H - 5)
changed = new.copy(rect) != img.copy(rect)
print(round(preview, 2), round(job, 2), extra, same_outside, changed)
'''


def test_changing_words_in_a_very_big_picture_costs_the_line_not_the_picture():
    # 38.5 million pixels (154 MB): the window's preview and the change itself, in a process of their own
    import os
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-I", "-c", "ROOT = " + repr(root) + chr(10) + MEASURE_WORDS], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stderr[-800:]
    preview, job, extra, same, changed = r.stdout.strip().split()
    assert same == "True" and changed == "True"
    assert float(preview) < 1.0 and float(job) < 3.0, (preview, job)
    assert int(extra) < 1.5 * 154, f"{extra} MB more than the picture itself"


def test_a_picture_over_sixty_million_pixels_is_refused_for_changing_words_with_a_sentence():
    from PySide6.QtGui import QImage

    big = QImage(8000, 7600, QImage.Format_Grayscale8)  # 60.8 million pixels, one byte each: a cheap picture to make
    new, how = textedit.replace_text(big, QRect(100, 100, 100, 20), "x")
    assert new is None and "too big" in how and "Crop" in how


# ---- the guard knows a redaction by what the pixels are, wherever the picture has got to ----
def _redacted_card():
    img, rect = card()
    d = Document(img)
    assert d.redact(QRect(rect.left() + 20, rect.top() - 2, 60, rect.height() + 4))
    return d, rect


def _black_left(d, area):
    return sum(1 for x in range(area.left(), area.right() + 1) for y in range(area.top(), area.bottom() + 1) if d.base.pixel(x, y) == 0xFF000000)


def test_the_guard_still_holds_after_the_picture_is_expanded_flipped_cropped_or_reopened():
    d, rect = _redacted_card()
    box = QRect(rect.left() + 20, rect.top() - 2, 60, rect.height() + 4)
    black = _black_left(d, box)
    assert black > 1000
    d.expand(0, 300, 0, 0, "#ffffff")  # the block moves down 300 pixels; the list of rectangles does not
    moved = rect.translated(0, 300)
    assert d.touches_redaction(moved) and d.replace_words(moved, "Hi") == "" and _black_left(d, box.translated(0, 300)) == black
    d.undo()
    d.flip(False)  # flipped upside down
    flipped = QRect(rect.left(), d.base.height() - rect.bottom() - 1, rect.width(), rect.height())
    assert d.touches_redaction(flipped) and d.replace_words(flipped, "Hi") == ""
    d.undo()
    d.crop(QRect(10, 10, 300, 100))
    cropped = rect.translated(-10, -10)
    assert d.touches_redaction(cropped) and d.replace_words(cropped, "Hi") == ""
    d.undo()


def test_the_guard_holds_in_a_capture_that_is_opened_again(tmp_path, monkeypatch):
    import store

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d, rect = _redacted_card()
    box = QRect(rect.left() + 20, rect.top() - 2, 60, rect.height() + 4)
    black = _black_left(d, box)
    store.save(d)
    again = store.load(d.id)
    assert again.redacted == [] and again.level >= 0, "(the list of this session is empty in a later one)"
    assert again.touches_redaction(rect) and again.replace_words(rect, "Hi") == "" and _black_left(again, box) == black


def test_a_redaction_that_was_undone_no_longer_stops_a_change_and_ordinary_black_text_never_does():
    img, rect = card()
    d = Document(img)
    assert d.redact(QRect(rect.left(), rect.top(), 30, rect.height()))
    d.undo()
    assert not d.touches_redaction(rect), "nothing is redacted now"
    assert d.redact(QRect(300, 90, 30, 20))  # redact somewhere else: the undone rectangle must not come back to life
    assert d.redacted and all(r.x() == 300 for _l, r in d.redacted)
    assert not d.touches_redaction(rect) and d.replace_words(rect, "Hi") != ""
    for size in (18, 40, 90, 140):  # heavy pure-black text on white is not taken for a redaction
        from PySide6.QtGui import QFont

        big = QImage(700, 260, QImage.Format_ARGB32)
        big.fill(QColor("#ffffff"))
        p = QPainter(big)
        f = QFont("Arial")
        f.setPixelSize(size)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#000000"))
        p.drawText(10, 200, "HIM lI 4471")
        p.end()
        assert not textedit.has_solid_black(big, big.rect()), size
    solid = QImage(100, 60, QImage.Format_ARGB32)
    solid.fill(QColor("#ffffff"))
    q = QPainter(solid)
    q.fillRect(20, 10, 30, 20, QColor("#000000"))
    q.end()
    assert textedit.has_solid_black(solid, solid.rect()), "a 30 x 20 block of black is"
