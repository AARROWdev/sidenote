from conftest import as_static
import safetext
import os
import shutil

import pytest
from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import export
import store
from conftest import noise_image, same_fraction
from document import Document
from editor import Editor


@pytest.fixture
def ed(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(400, 300, seed=3))
    e = Editor(d, settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    e.show()
    yield e
    e._dirty = False
    e.close()


def place_pin(e, x, y):
    e.choose("pin")
    e.canvas.press(QPointF(x, y))
    e.canvas.release(QPointF(x, y))


def test_placing_a_pin_adds_a_numbered_note_row_and_typing_in_it_sets_the_note(ed):
    place_pin(ed, 50, 60)
    place_pin(ed, 150, 160)
    assert len(ed._rows) == 2
    pins = ed.canvas.doc.pins()
    ed._rows[pins[1].id].text.setPlainText("Second note")
    assert pins[1].text == "Second note"
    assert [r.badge.text() for r in (ed._rows[p.id] for p in pins)] == ["1", "2"]


def test_deleting_a_pin_removes_its_row_and_renumbers_the_rest(ed):
    place_pin(ed, 50, 60)
    place_pin(ed, 150, 160)
    first, second = ed.canvas.doc.pins()
    ed.canvas._select(first.id)
    ed.canvas.delete_selected()
    assert list(ed._rows) == [second.id] and ed._rows[second.id].badge.text() == "1"


def test_typing_a_whole_note_is_one_undo_step(ed):
    place_pin(ed, 50, 60)
    pin = ed.canvas.doc.pins()[0]
    before = len(ed.canvas.doc._undo)
    for ch in "Hello":
        ed._rows[pin.id].text.insertPlainText(ch)
    assert pin.text == "Hello" and len(ed.canvas.doc._undo) == before + 1


def test_undo_and_redo_buttons_follow_the_history(ed):
    assert not ed.act_undo.isEnabled()
    place_pin(ed, 50, 60)
    assert ed.act_undo.isEnabled()
    ed.undo()
    assert ed.canvas.doc.pins() == [] and ed._rows == {} and ed.act_redo.isEnabled()
    ed.redo()
    assert len(ed.canvas.doc.pins()) == 1


def _wait(ms):
    import time

    from PySide6.QtCore import QCoreApplication

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def test_a_redaction_is_final_once_it_is_saved_and_undo_cannot_bring_the_original_back(ed):
    """the autosave used to put the original back after an undo. It is waited for here, and the file on the disk is read."""
    orig = ed.canvas.doc.base.copy()
    area = QRect(40, 40, 100, 80)
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    assert same_fraction(orig, store.load(ed.canvas.doc.id).base, area) < 0.02  # kept at once, not after 1.5 s
    place_pin(ed, 300, 250)  # a later, undoable step
    assert ed.canvas.doc.can_undo()
    ed.undo()  # takes back the pin ...
    assert not ed.canvas.doc.can_undo()  # ... and stops there: the redaction is final
    ed.undo()
    _wait(2200)  # the autosave fires
    assert same_fraction(orig, ed.canvas.doc.base, area) < 0.02
    assert same_fraction(orig, store.load(ed.canvas.doc.id).base, area) < 0.02
    thumb = QImage(os.path.join(store.capture_path(ed.canvas.doc.id), "thumb.png"))
    assert thumb.pixel(thumb.width() * 90 // 400, thumb.height() * 80 // 300) == 0xFF000000  # the preview shows the redaction too


def test_before_the_redaction_reaches_the_disk_undo_still_works(ed, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    orig = ed.canvas.doc.base.copy()
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    assert told and "not yet in it" in told[0]  # the person is told the library still has the original
    assert ed.canvas.doc.can_undo()  # nothing was written, so nothing is final
    ed.undo()
    assert same_fraction(orig, ed.canvas.doc.base, QRect(40, 40, 100, 80)) > 0.99
    ed._dirty = False


def test_the_first_redaction_says_once_that_redactions_are_permanent(ed):
    from PySide6.QtWidgets import QMessageBox

    for w in QApplication.topLevelWidgets():  # a note left open by an earlier test
        if isinstance(w, QMessageBox):
            w.close()
    assert not ed.settings["redaction_note_seen"]
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    boxes = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
    assert len(boxes) == 1 and "permanent once saved" in boxes[0].text()
    assert ed.settings["redaction_note_seen"] is True and store.load_settings()["redaction_note_seen"] is True
    boxes[0].close()
    ed.canvas.press(QPointF(200, 150)); ed.canvas.release(QPointF(260, 200))  # a second redaction
    assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]


def test_copying_or_saving_makes_a_redaction_final_too(ed, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    orig = ed.canvas.doc.base.copy()
    real = store.save
    ed.canvas.doc.redact(QRect(40, 40, 100, 80))  # made, but not yet kept (as if the first save had failed)
    ed.canvas.doc.level = ed.canvas.doc.level
    assert ed.canvas.doc.can_undo()
    ed.copy()
    assert not ed.canvas.doc.can_undo()
    assert same_fraction(orig, store.load(ed.canvas.doc.id).base, QRect(40, 40, 100, 80)) < 0.02


def test_copy_puts_a_picture_with_the_notes_margin_on_the_clipboard(ed):
    place_pin(ed, 50, 60)
    ed.canvas.doc.pins()[0].text = "note"
    ed.copy()
    shown = ed.status.currentMessage()
    img = QGuiApplication.clipboard().image()
    assert not img.isNull() and img.width() > 400 and f"{img.width()} × {img.height()}" in shown
    ed.margin_box.setChecked(False)
    ed.copy()
    img = QGuiApplication.clipboard().image()
    assert not img.isNull() and img.width() == 400


def test_save_png_writes_the_chosen_file(ed, tmp_path, monkeypatch):
    target = tmp_path / "out.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), "")))
    ed.save_png()
    assert QImage(str(target)).width() == 400


def test_canceling_the_save_dialog_writes_nothing(ed, tmp_path, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", "")))
    ed.save_png()
    assert os.listdir(tmp_path) == ["home"] or not any(f.endswith(".png") for f in os.listdir(tmp_path))


def test_export_markdown_writes_picture_and_text(ed, tmp_path, monkeypatch):
    place_pin(ed, 50, 60)
    ed.canvas.doc.pins()[0].text = "Look here"
    out = tmp_path / "md"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(out)))
    ed.export_md()
    names = sorted(os.listdir(out))
    assert len(names) == 2 and any(n.endswith(".md") for n in names) and any(n.endswith(".png") for n in names)
    assert "Look here" in open(out / [n for n in names if n.endswith(".md")][0], encoding="utf-8").read()


def test_closing_keeps_the_capture_in_the_library(ed):
    ed.canvas.doc.title = "Kept"
    place_pin(ed, 20, 20)
    cid = ed.canvas.doc.id
    ed.close()
    assert store.load(cid).title == "Kept"


def test_changing_color_recolors_the_selected_mark(ed):
    place_pin(ed, 20, 20)
    ed.set_color("#30d158")
    assert ed.canvas.doc.pins()[0].color == "#30d158"
    ed.canvas._select("")
    ed.set_color("#2f9bff")
    assert ed.canvas.doc.pins()[0].color == "#30d158" and ed.canvas.color == "#2f9bff"


def test_every_tool_can_be_chosen_and_the_preview_draws(ed):
    for key in ed.tool_buttons:
        ed.choose(key)
        assert ed.canvas.tool == key and ed.tool_buttons[key].isChecked()
    place_pin(ed, 30, 30)
    ed.preview.setChecked(True)
    assert not ed.canvas.grab().isNull()
    ed.preview.setChecked(False)



def test_undo_and_redo_refresh_the_title_and_the_note_boxes(ed):
    place_pin(ed, 50, 60)
    pin = ed.canvas.doc.pins()[0]
    ed._rows[pin.id].text.setPlainText("first")
    ed.title.textEdited.emit("My title")
    ed.title.setText("My title")
    assert ed.canvas.doc.title == "My title"
    ed.undo()  # the title typing was one undo step
    assert ed.canvas.doc.title == "" and ed.title.text() == ""
    ed.redo()
    assert ed.title.text() == "My title"
    ed.undo()
    ed.undo()  # takes back the note text
    row_texts = [r.text.toPlainText() for r in ed._rows.values()]
    pins = ed.canvas.doc.pins()
    assert row_texts == [p.text for p in pins]
    # the next keystroke does not write the stale text back
    if pins:
        ed._rows[pins[0].id].text.setPlainText(ed._rows[pins[0].id].text.toPlainText() + "!")
        assert pins[0].text.endswith("!")


def test_a_pin_note_badge_is_readable_on_light_and_dark_pins(ed):
    place_pin(ed, 50, 60)
    pin = ed.canvas.doc.pins()[0]
    row = ed._rows[pin.id]
    ed.set_color("#000000")
    assert "color:#ffffff" in row.badge.styleSheet()
    ed.set_color("#ffd60a")
    assert "color:#111111" in row.badge.styleSheet()


def test_typing_in_the_title_after_a_redaction_is_a_new_undo_step(ed):
    """the typing marker was kept across a redaction, so later typing folded into the earlier step."""
    ed.title.setText("one")
    ed._title_edited("one")
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    ed._title_edited("one two")
    n = len(ed.canvas.doc._undo)
    ed.canvas.doc.undo()
    assert ed.canvas.doc.title == "one" and len(ed.canvas.doc._undo) == n - 1


def test_a_redaction_replaces_what_the_capture_put_on_the_clipboard(ed):
    """with 'copy every capture' on, the unredacted picture stayed on the clipboard after the redaction."""
    import export

    cb = QGuiApplication.clipboard()
    export.copy_capture(ed.canvas.doc)  # as the controller does after a capture
    area = QRect(40, 40, 100, 80)
    orig = ed.canvas.doc.base.copy()
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    assert same_fraction(orig, cb.image(), area) < 0.02  # pasting now gives the redacted picture


def test_a_redaction_replaces_a_copied_picture_with_its_notes_too(ed):
    cb = QGuiApplication.clipboard()
    place_pin(ed, 300, 250)
    ed.canvas.doc.pins()[0].text = "note"
    ed.copy()
    assert ed.canvas.doc.clip == "picture"
    before = cb.image().width()
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    img = cb.image()
    assert img.width() == before  # still the exported picture with its margin
    assert img.pixelColor(90, 80).name() == "#000000"


def test_nothing_is_put_on_the_clipboard_by_a_redaction_when_the_capture_was_never_copied(ed):
    cb = QGuiApplication.clipboard()
    cb.clear()
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    assert cb.image().isNull()


def test_long_words_in_notes_are_broken_not_cut_in_the_exported_margin(ed):
    """a word wider than the note column was clipped; it now wraps, and the room is reserved for its lines."""
    import render

    place_pin(ed, 100, 100)
    pin = ed.canvas.doc.pins()[0]
    pin.text = "x"
    one = render._measure_notes(ed.canvas.doc, 1.0, 200.0)[0]
    pin.text = "very.long.email.address@subdomain.example-company.com"
    many = render._measure_notes(ed.canvas.doc, 1.0, 200.0)[0]
    assert many > 2 * one - 1  # several lines of room, not one clipped line


def test_typing_in_a_note_after_moving_its_pin_is_a_new_undo_step(ed):
    """one Undo reverted the move and the new text together."""
    place_pin(ed, 100, 100)
    pin = ed.canvas.doc.pins()[0]
    row = ed._rows[pin.id]
    row.text.setPlainText("A")
    ed.canvas.set_tool("select")
    ed.canvas.press(QPointF(pin.x, pin.y)); ed.canvas.move(QPointF(pin.x + 40, pin.y)); ed.canvas.release(QPointF(pin.x + 40, pin.y))
    moved_x = ed.canvas.doc.pins()[0].x
    ed._rows[pin.id].text.setPlainText("AB")
    ed.undo()
    p = ed.canvas.doc.pins()[0]
    assert p.text == "A" and p.x == moved_x  # only the typing was taken back


def test_every_picture_sidenote_copies_asks_windows_for_no_history_cloud_or_monitoring(ed):
    """Win+V history would keep the unredacted copy of 'copy every capture'; the three formats are set by the one clipboard helper."""
    import export

    cb = QGuiApplication.clipboard()
    export.copy_capture(ed.canvas.doc)
    md = cb.mimeData()
    for name in export.CLIPBOARD_NO_HISTORY:
        fmt = 'application/x-qt-windows-mime;value="%s"' % name
        assert md.hasFormat(fmt) and bytes(md.data(fmt)) == bytes(4)  # a DWORD of 0: "no"
    assert md.hasFormat('application/x-qt-windows-mime;value="%s"' % export.CLIPBOARD_NO_MONITOR)
    assert md.hasImage()
    cb.clear()
    ed.copy()  # the picture with its margin goes the same way
    assert cb.mimeData().hasFormat('application/x-qt-windows-mime;value="CanIncludeInClipboardHistory"') and cb.mimeData().hasImage()


def test_a_capture_read_back_after_a_restart_is_not_taken_for_one_the_library_lacks_a_redaction_of(ed):
    """The library's own record is in memory: a fresh read starts from what the disk has."""
    ed.choose("redact")
    ed.canvas.press(QPointF(40, 40)); ed.canvas.release(QPointF(140, 120))
    cid = ed.canvas.doc.id
    assert not store.lacks_redaction(ed.canvas.doc)
    store._written_level.clear()
    store._pictures_saved.clear()  # as after a restart
    back = store.load(cid)
    assert back.level == 0 and not store.lacks_redaction(back)
    back.redact(QRect(0, 0, 10, 10))
    assert store.lacks_redaction(back)  # a new redaction on the re-read capture is not yet on the disk
    store.save(back)
    assert not store.lacks_redaction(back)


def test_the_style_controls_change_the_selected_mark_and_follow_the_selection(ed):
    from document import Item

    ed.canvas.doc.add(Item("box", x=10, y=10, x2=90, y2=90))
    ed.canvas.doc.add(Item("arrow", x=10, y=100, x2=90, y2=100))
    box, arrow = ed.canvas.doc.items
    ed.canvas._select(box.id)
    ed.opacity.setValue(40)
    ed.dash.setCurrentIndex(ed.dash.findData("dot"))
    ed.shadow.cells[(1, 1)].click()  # (the shadow grid: its bottom-right cell is a shadow that falls that way)
    ed.fill.setChecked(True)
    b = ed.canvas.doc.items[0]
    assert (b.opacity, b.dash, b.shadow, bool(b.fill)) == (0.4, "dot", True, True)
    ed.canvas._select(arrow.id)  # the controls show the arrow's own style
    assert ed.opacity.value() == 100 and ed.dash.currentData() == "solid" and ed.shadow.cells[(0, 0)].isChecked()  # (the arrow has no shadow: the grid shows the middle, no shadow)
    assert ed.end_boxes["end"].currentData() == "arrow" and ed.end_boxes["start"].currentData() == "none"
    ed.end_boxes["start"].setCurrentIndex(ed.end_boxes["start"].findData("round"))
    assert ed.canvas.doc.items[1].start == "round"
    ed._dirty = False


def test_every_tool_has_a_button_and_a_unique_key(ed):
    from editor import TOOL_KEYS
    from canvas import TOOLS

    assert {k for k, _l, _h in TOOL_KEYS} == set(TOOLS)
    keys = [h for _k, _l, h in TOOL_KEYS]
    assert len(keys) == len(set(keys))


def test_a_color_can_be_typed_chosen_or_taken_from_the_picture_and_is_remembered(ed, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    ed.hex_box.setText("2F9BFE")  # six digits without the # also work
    ed._hex_entered()
    assert ed.canvas.color == "#2f9bfe" and "#2f9bfe" in ed.settings["custom_colors"]
    ed.hex_box.setText("nonsense")
    ed._hex_entered()
    assert ed.canvas.color == "#2f9bfe" and "color" in ed.status.currentMessage()
    monkeypatch.setattr(QColorDialog, "getColor", staticmethod(lambda *a, **k: QColor("#123456")))
    ed.choose_color()
    assert ed.canvas.color == "#123456" and ed.settings["custom_colors"][-2:] == ["#2f9bfe", "#123456"]
    for i in range(10):  # only the last eight are kept
        ed.use_custom_color(f"#0000{i:02x}")
    assert len(ed.settings["custom_colors"]) == 8 and store.load_settings()["custom_colors"] == ed.settings["custom_colors"]
    assert len(ed.color_popup.mine.buttons) == 8  # eight swatches
    ed.canvas.start_eyedropper()
    assert ed.canvas.eyedropper
    ed.canvas.press(QPointF(10, 10))
    assert not ed.canvas.eyedropper and ed.canvas.color == ed.canvas.doc.base.pixelColor(10, 10).name()
    assert not ed.canvas.doc.items  # the click picked a color; it did not draw anything
    ed.canvas.start_eyedropper()
    assert ed.canvas.cancel() is True and not ed.canvas.eyedropper
    ed._dirty = False


def test_damaged_custom_colors_in_the_settings_file_are_dropped(ed):
    import json
    import os

    os.makedirs(store.home(), exist_ok=True)  # (the ed fixture points SIDENOTE_DATA into the test's own folder)
    with open(os.path.join(store.home(), "settings.json"), "w") as f:
        json.dump({"custom_colors": ["#123456", "red", 5, "#GGGGGG", "#abcdef"] + ["#000001"] * 20}, f)
    got = store.load_settings()["custom_colors"]
    assert got[:2] == ["#123456", "#abcdef"] and len(got) == 8


def test_the_pin_controls_rename_the_notes_and_follow_undo(ed):
    place_pin(ed, 100, 100)
    place_pin(ed, 200, 150)
    ed.pin_label.setCurrentIndex(ed.pin_label.findData("letter"))
    ed.pin_start.setValue(3)
    assert [r.badge.text() for r in ed._rows.values()] == ["C", "D"]
    ed.undo()
    assert ed.pin_start.value() == 1 and [r.badge.text() for r in ed._rows.values()] == ["A", "B"]
    ed.undo()
    assert ed.pin_label.currentData() == "number" and [r.badge.text() for r in ed._rows.values()] == ["1", "2"]
    ed.pin_shape.setCurrentIndex(ed.pin_shape.findData("pointed"))
    place_pin(ed, 50, 50)
    assert ed.canvas.doc.pins()[-1].shape == "pointed"
    ed._dirty = False


def test_copy_takes_the_chosen_marks_or_else_the_picture_and_paste_puts_them_back(ed):
    from document import Item

    cb = QGuiApplication.clipboard()
    cb.clear()
    ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    ed.canvas.select_all()
    ed._copy_either()  # a mark is chosen: the marks are copied, not the picture
    assert cb.image().isNull() and "Copied 1" in ed.status.currentMessage()
    ed.canvas._select("")
    ed._copy_either()  # nothing chosen: the picture
    assert not cb.image().isNull()
    ed._paste_marks()
    assert len(ed.canvas.doc.items) == 2 and "Pasted 1" in ed.status.currentMessage()
    ed._duplicate()
    assert len(ed.canvas.doc.items) == 3
    ed._cut_marks()
    assert len(ed.canvas.doc.items) == 2
    ed.undo()
    assert len(ed.canvas.doc.items) == 3
    ed._dirty = False


# ---- in the editor ----

def test_image_menu_resize_rotate_trim_and_effects_go_through_the_document_and_undo(ed, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    doc = ed.canvas.doc
    w, h = doc.base.width(), doc.base.height()
    ed.turn("r90")
    assert (doc.base.width(), doc.base.height()) == (h, w) and "Undo" in ed.status.currentMessage()
    ed.undo()
    assert doc.base.width() == w
    ed.turn("fh")
    ed.turn("fv")
    ed.undo(); ed.undo()
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (30, True)))
    ed.effect("border", ("Border", "x", 6, 1, 400, "width"))
    assert doc.base.width() == w + 60
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (0, False)))
    before = len(doc._undo)
    ed.effect("brightness", ("B", "x", 0, -100, 100, "amount"))  # canceled: nothing happens
    assert len(doc._undo) == before
    ed.effect("sepia")
    ed.trim()  # the border is gone from a plain picture? (a noise picture has none: says so)
    assert "Trimmed" in ed.status.currentMessage()
    ed._dirty = False


def test_save_as_picks_the_format_by_the_ending_and_adds_the_last_format_when_there_is_none(ed, tmp_path, monkeypatch):
    for name, magic, expect in (("a.jpg", b"\xff\xd8", "a.jpg"), ("b.pdf", b"%PDF", "b.pdf"), ("c", b"%PDF", "c.pdf")):  # no ending: the last format
        monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, n=name, **k: (str(tmp_path / n), "")))
        ed.save_png()
        assert (tmp_path / expect).read_bytes().startswith(magic)



def test_open_with_and_drag_out_make_a_temp_file_that_is_removed_on_close(ed, monkeypatch):
    seen = []
    monkeypatch.setattr(type(ed), "opener", staticmethod(lambda path, choose: seen.append((path, choose))))
    ed.open_with(False)
    ed.open_with(True)
    assert [c for _p, c in seen] == [False, True] and open(seen[0][0], "rb").read(4) == b"\x89PNG"
    folder = os.path.dirname(seen[0][0])
    path = ed.drag_handle.make_file()
    assert os.path.dirname(path) == folder
    ed._clean_temp()
    assert not os.path.exists(folder)
    ed._dirty = False


def test_putting_the_picture_in_an_office_program_sends_the_finished_gated_picture_and_says_what_happened_or_why_not(ed, monkeypatch):
    import officecom
    from editor import TEMP_PREFIX
    from PySide6.QtGui import QImage as _QImage

    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    ed.canvas.doc.redact(QRect(10, 10, 60, 40))  # (what goes to the other program has the redaction in it, final)
    seen = []

    def sender(kind, path):
        img = _QImage(path)
        seen.append((kind, path, img.pixelColor(30, 30).getRgb()[:3]))
        return "The picture was put in the " + kind + " document."

    monkeypatch.setattr(type(ed), "office_sender", staticmethod(sender))
    ed.send_to_office("word")
    ed.send_to_office("excel")
    assert [k for k, _p, _c in seen] == ["word", "excel"] and all(c == (0, 0, 0) for _k, _p, c in seen), "the redacted area is black in the file that is handed over"
    assert "excel document" in ed.status.currentMessage()
    assert os.path.isfile(seen[0][1]) and os.path.basename(os.path.dirname(seen[0][1])).startswith(TEMP_PREFIX), "in the window's own temporary folder (removed when it closes)"
    monkeypatch.setattr(type(ed), "office_sender", staticmethod(lambda kind, path: (_ for _ in ()).throw(officecom.OfficeError("Word is not open. Open it and try again."))))
    ed.send_to_office("word")
    assert told == ["Word is not open. Open it and try again."]
    monkeypatch.undo()
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "warning"))
    told.clear()
    ed.send_to_office("powerpoint")  # (in test mode the real sender refuses: no real Office is ever spoken to by a test)
    assert told and "refused in test mode" in told[0]
    ed._clean_temp()
    ed._dirty = False


def test_file_uri_is_percent_encoded():
    from editor import file_uri

    assert file_uri("C:\\Folder\\a b\\é.png") == "file:///C:/Folder/a%20b/%C3%A9.png"


def test_ctrl_c_after_drawing_copies_the_picture_and_says_so(ed):
    from document import Item

    cb = QGuiApplication.clipboard()
    cb.clear()
    ed.canvas.set_tool("box")
    ed.canvas.press(QPointF(20, 20)); ed.canvas.move(QPointF(80, 70)); ed.canvas.release(QPointF(80, 70))
    assert ed.canvas.selected_ids() and not ed.canvas.chosen
    ed._copy_either()
    assert not cb.image().isNull() and "Copied picture" in ed.status.currentMessage()
    cb.clear()
    ed.canvas.select_all()  # chosen on purpose: the marks
    ed._copy_either()
    assert cb.image().isNull() and "Copied 1 mark" in ed.status.currentMessage() and "not the picture" in ed.status.currentMessage()
    ed._dirty = False


def test_the_color_buttons_recolor_every_chosen_mark(ed):
    from document import Item

    ed.canvas.doc.add(Item("box", x=10, y=10, x2=50, y2=50, color="#ff3b30", fill="#ff3b30"))
    ed.canvas.doc.add(Item("ellipse", x=60, y=10, x2=100, y2=50, color="#ff3b30"))
    ed.canvas.select_all()
    ed.set_color("#000080")
    assert [i.color for i in ed.canvas.doc.items] == ["#000080", "#000080"] and ed.canvas.doc.items[0].fill == "#000080"
    ed._dirty = False


def test_the_pin_start_box_changes_on_enter_not_on_every_key(ed):
    assert ed.pin_start.keyboardTracking() is False
    assert ed.blur_amount.minimum() >= 6


def test_save_as_remembers_the_last_format_and_offers_it_next_time(ed, tmp_path, monkeypatch):
    offered = []

    def pick(*a, **k):
        offered.append(a[2])
        return (str(tmp_path / "x.webp"), "")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(pick))
    ed.save_png()
    assert offered[-1].endswith(".png") and ed.settings["last_save_format"] == ".webp"
    assert store.load_settings()["last_save_format"] == ".webp"
    ed.save_png()
    assert offered[-1].endswith(".webp")
    ed._dirty = False


# ---- styles, favorites, themes ----

def test_saving_a_style_applies_it_later_and_restyles_the_chosen_mark(ed, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    ed.choose("box")
    ed.canvas.color = "#00aa00"
    ed.canvas.style["opacity"] = 0.5
    ed.canvas.style["dash"] = "dash"
    ed.canvas.pen_width = 9.0
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Green dashed", True)))
    ed.save_style()
    assert "Green dashed" in [ed.style_box.itemText(i) for i in range(ed.style_box.count())]
    ed.canvas.color, ed.canvas.pen_width = "#ff0000", 2.0
    ed.canvas.style["opacity"], ed.canvas.style["dash"] = 1.0, "solid"
    ed.style_box.setCurrentIndex(ed.style_box.findText("Green dashed"))
    ed._style_picked()
    assert (ed.canvas.color, ed.canvas.pen_width, ed.canvas.style["opacity"], ed.canvas.style["dash"]) == ("#00aa00", 9.0, 0.5, "dash")
    assert ed.thick.value() == 9
    from document import Item

    box = ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60, color="#123456", width=3))
    ed.choose("select")
    ed.canvas._select(box.id, chosen=True)
    ed.style_box.setCurrentIndex(ed.style_box.findText("Green dashed"))
    ed._style_picked()  # with a box chosen the gallery is the box's, and applying it restyles that box
    got = ed.canvas.item(box.id)
    assert (got.color, got.width, got.opacity, got.dash) == ("#00aa00", 9.0, 0.5, "dash")
    ed._dirty = False


def test_a_favorite_switches_tool_and_style_and_a_theme_changes_the_palette(ed, monkeypatch):
    import styles
    from PySide6.QtWidgets import QInputDialog

    store.save_styles(styles.empty_library())  # (no starter theme here: the names in the list are only the ones this test saves)

    ed.choose("arrow")
    ed.canvas.color = "#0000ee"
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Blue arrow", True)))
    ed.save_style()
    ed.style_box.setCurrentIndex(ed.style_box.findText("Blue arrow"))
    ed.star_style()
    ed.choose("text")
    ed.canvas.color = "#ffffff"
    assert ed.fav_box.count() == 2
    ed.fav_box.setCurrentIndex(1)
    ed._favorite_picked()
    assert ed.canvas.tool == "arrow" and ed.canvas.color == "#0000ee"
    ed.style_box.setCurrentIndex(ed.style_box.findText("\u2605 Blue arrow"))
    ed.delete_style()
    assert "Blue arrow" not in " ".join(ed.style_box.itemText(i) for i in range(ed.style_box.count()))
    lib = store.load_styles()
    styles.add_theme(lib, styles.make_theme("Sea", ["#001122", "#334455", "#667788", "#99aabb"]))
    lib["active"] = "Sea"
    store.save_styles(lib)
    ed._fill_palette()
    assert len(ed.palette_buttons) == 4
    ed.choose("box")
    assert any(ed.style_box.itemText(i) == "Box 1" for i in range(ed.style_box.count()))  # the theme's styles are in the gallery
    ed._dirty = False


def test_the_chosen_marks_get_a_width_from_set_style(ed):
    from document import Item

    ed.canvas.doc.add(Item("line", x=0, y=0, x2=50, y2=50, width=2))
    ed.canvas.doc.add(Item("pin", x=5, y=5))
    ed.canvas.select_all()
    ed.canvas.set_style("width", 11.0)
    assert ed.canvas.doc.items[0].width == 11.0 and ed.canvas.doc.items[1].width != 11.0 and ed.canvas.pen_width == 11.0
    ed._dirty = False


def test_open_with_never_launches_anything_in_test_mode(ed):
    from editor import Editor

    with pytest.raises(OSError, match="refused in test mode"):
        Editor.opener("C:/Windows/notepad.exe", False)
    assert ed.drag_handle.started == 0
    ed.drag_handle.start_drag()  # builds the drag but does not run its loop
    assert ed.drag_handle.started == 1
    ed._dirty = False


# ---- the files handed to other programs ----

def test_old_leftover_folders_are_swept_and_only_ours(tmp_path):
    import time

    from editor import TEMP_PREFIX, sweep_temp

    old, new, other = tmp_path / (TEMP_PREFIX + "old"), tmp_path / (TEMP_PREFIX + "new"), tmp_path / "someone-elses"
    for d in (old, new, other):
        d.mkdir()
        (d / "a.png").write_bytes(b"x")
    long_ago = time.time() - 3 * 86400
    os.utime(old, (long_ago, long_ago))
    os.utime(other, (long_ago, long_ago))
    assert sweep_temp(str(tmp_path)) == 1
    assert not old.exists() and new.exists() and other.exists()  # a recent one (a program may be using it) and a stranger's stay
    assert sweep_temp(str(tmp_path / "missing")) == 0


def test_a_redaction_removes_the_files_already_handed_out(ed):
    from PySide6.QtCore import QRect

    path = ed.drag_handle.make_file()
    assert os.path.exists(path)
    ed.canvas.doc.redact(QRect(0, 0, 50, 50))
    ed.canvas.changed.emit()
    assert not os.path.exists(path) and ed._temp_dir is None  # the old pixels are not left in the temporary folder
    again = ed.drag_handle.make_file()
    assert os.path.exists(again)
    ed._clean_temp()
    ed._dirty = False


def test_drag_out_finishes_a_typed_note_first_and_says_when_it_fails(ed, monkeypatch):
    calls = []
    monkeypatch.setattr(ed, "_before_export", lambda: calls.append(1) or "")
    ed.drag_handle.make_file()
    assert calls == [1]
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(export, "save_image", boom)
    ed.drag_handle.start_drag()
    assert "disk full" in ed.status.currentMessage() and ed.drag_handle.started == 0
    ed._clean_temp()
    ed._dirty = False


def test_every_open_gets_a_new_file_name_and_the_message_says_the_file_goes(ed, monkeypatch):
    seen = []
    monkeypatch.setattr(type(ed), "opener", staticmethod(lambda path, choose: seen.append(path)))
    ed.open_with(False)
    ed.open_with(False)
    assert seen[0] != seen[1] and os.path.exists(seen[0]) and os.path.exists(seen[1])  # a program may still hold the first
    assert "deleted when this window closes" in ed.status.currentMessage()
    ed._clean_temp()
    ed._dirty = False



def test_the_type_chosen_in_the_dialog_gives_the_ending(ed, tmp_path, monkeypatch):
    assert export.ending_for_filter("JPEG (*.jpg *.jpeg)") == ".jpg" and export.ending_for_filter("TIFF (*.tif *.tiff)") == ".tif"
    assert export.ending_for_filter("PDF document (*.pdf)") == ".pdf" and export.ending_for_filter("Pictures (*.png *.jpg)", ".webp") == ".webp"
    assert export.ending_for_filter("", ".bmp") == ".bmp"
    for typed, chosen, expect in (("shot", "JPEG (*.jpg *.jpeg)", "shot.jpg"), ("report 3.5", "PDF document (*.pdf)", "report 3.5.pdf"),
                                  ("keep.webp", "JPEG (*.jpg *.jpeg)", "keep.webp"), ("plain", "", "plain.png")):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, t=typed, c=chosen, **k: (str(tmp_path / t), c)))
        ed.settings["last_save_format"] = ".png"
        ed.save_png()
        assert (tmp_path / expect).exists(), expect
    ed._dirty = False


def test_restyling_a_mark_ends_the_choice_so_ctrl_c_copies_the_picture(ed):
    from document import Item

    box = ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    ed.canvas._select(box.id, chosen=True)
    assert ed.canvas.chosen
    ed.canvas.set_style("opacity", 0.5)
    assert not ed.canvas.chosen
    ed._dirty = False


def test_save_project_from_the_editor_menu(ed, tmp_path, monkeypatch):
    path = str(tmp_path / "out")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (path, "")))
    ed.save_project()
    assert os.path.exists(path + ".sidenote")
    ed._dirty = False


def test_a_title_with_markup_is_shown_as_letters_in_the_strip():
    import strip
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel

    title = "<img src=//host/share/a.png><b>x</b>"
    tile = strip.Tile({"id": "abcdef012345", "title": title, "open": True, "pinned": False, "thumb": None}, False)
    labels = [w for w in tile.findChildren(QLabel)]
    assert labels and all(w.textFormat() == Qt.PlainText for w in labels)
    assert "<" not in tile.toolTip().replace("&lt;", "")


def test_a_file_a_program_holds_open_is_overwritten_with_the_redacted_picture_and_the_person_told(ed, monkeypatch):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage

    path = ed.drag_handle.make_file()
    before = QImage(path).pixelColor(5, 5)
    real = shutil.rmtree
    monkeypatch.setattr(shutil, "rmtree", lambda p, **k: None)  # a program holds the folder: it cannot be removed
    ed.canvas.doc.redact(QRect(0, 0, 40, 40))
    ed.canvas.changed.emit()
    after = QImage(path).pixelColor(5, 5)
    assert after != before and after.red() == after.green() == after.blue() == 0  # what the other program sees is the redacted picture
    monkeypatch.setattr(shutil, "rmtree", real)
    ed._clean_temp()
    assert not os.path.exists(path)
    ed._dirty = False


def test_when_even_overwriting_is_refused_the_status_line_says_which_file(ed, monkeypatch):
    from PySide6.QtCore import QRect

    path = ed.drag_handle.make_file()
    monkeypatch.setattr(shutil, "rmtree", lambda p, **k: None)
    monkeypatch.setattr(export, "save_image", lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    ed.canvas.doc.redact(QRect(0, 0, 40, 40))
    ed.canvas.changed.emit()
    assert "still has the picture from before" in ed.status.currentMessage() and path in ed.status.currentMessage()
    monkeypatch.undo()
    ed._clean_temp()
    ed._dirty = False


# ---- grab text ----

def _ed_with_text(ed):
    from test_ocr import text_image

    ed.canvas.doc.base = text_image(["Invoice 4821 total due", "pay to jane.doe@example.com"])
    ed.canvas.picture_changed()
    return ed


def test_the_grab_text_tool_reads_a_dragged_area_and_the_menu_reads_the_whole_picture(ed, monkeypatch):
    import ocr

    if not ocr.available():
        pytest.skip("no Windows text recognition language")
    import imagedialogs

    shown = []
    monkeypatch.setattr(imagedialogs.TextDialog, "exec", lambda self: shown.append(self.edit.toPlainText()))
    _ed_with_text(ed)
    ed.read_text(None)
    from PySide6.QtTest import QTest

    end = __import__("time").time() + 20
    while not shown and __import__("time").time() < end:
        QTest.qWait(50)
    assert shown and "Invoice 4821" in shown[0] and "jane.doe@example.com" in shown[0]
    shown.clear()
    ed.canvas.set_tool("grab")
    ed.canvas.press(QPointF(5, 5)); ed.canvas.move(QPointF(400, 70)); ed.canvas.release(QPointF(400, 70))  # the first line only
    end = __import__("time").time() + 20
    while not shown and __import__("time").time() < end:
        QTest.qWait(50)
    assert shown and "Invoice" in shown[0] and "jane.doe" not in shown[0]
    assert ed.canvas.doc.level == 0 and not ed.canvas.doc.items  # reading changes nothing in the picture
    ed._dirty = False


# ---- find private details ----

def _wait_for(cond, seconds=20):
    from PySide6.QtTest import QTest

    end = __import__("time").time() + seconds
    while not cond() and __import__("time").time() < end:
        QTest.qWait(50)


def test_find_details_lists_them_and_redacts_only_what_was_ticked_and_confirmed(ed, monkeypatch):
    import imagedialogs
    import ocr
    from test_ocr import text_image

    if not ocr.available():
        pytest.skip("no Windows text recognition language")
    ed.canvas.doc.base = text_image(["Contact jane.doe@example.com", "Visit https://example.org/home", "Card 4539 1488 0343 6467"])
    ed.canvas.picture_changed()
    before = ed.canvas.doc.base.copy()
    seen = {}

    def run(self):
        seen["kinds"] = sorted({m.kind for m in self.matches})
        seen["boxes"] = list(ed.canvas.suggestions)  # the orange boxes are on the picture while the person decides
        seen["level_during"] = ed.canvas.doc.level
        # untick the web address, keep the rest
        i = next(n for n, m in enumerate(self.matches) if m.kind == "url")
        self.items[i].setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Unchecked)
        return imagedialogs.QDialog.Accepted

    monkeypatch.setattr(imagedialogs.FindDetailsDialog, "exec", run)
    ed.find_details()
    _wait_for(lambda: ed.last_matches)
    assert seen["kinds"] == ["card", "email", "url"] and len(seen["boxes"]) == 3 and seen["level_during"] == 0  # nothing hidden while deciding
    doc = ed.canvas.doc
    assert doc.level == 2 and ed.canvas.suggestions == []  # the two ticked ones, through the normal redact
    url = next(m for m in ed.last_matches if m.kind == "url").rect
    mail = next(m for m in ed.last_matches if m.kind == "email").rect
    assert doc.base.copy(url) == before.copy(url)  # the unticked one is untouched
    assert doc.base.copy(mail) != before.copy(mail) and doc.base.pixelColor(mail.center()).red() == 0
    assert not store.lacks_redaction(doc)  # and kept in the library at once (the gate)
    ed._dirty = False


def test_closing_the_find_dialog_hides_nothing(ed, monkeypatch):
    import imagedialogs
    import ocr
    from test_ocr import text_image

    if not ocr.available():
        pytest.skip("no Windows text recognition language")
    ed.canvas.doc.base = text_image(["mail jane.doe@example.com"])
    ed.canvas.picture_changed()
    before = ed.canvas.doc.base.copy()
    monkeypatch.setattr(imagedialogs.FindDetailsDialog, "exec", lambda self: imagedialogs.QDialog.Rejected)
    ed.find_details()
    _wait_for(lambda: ed.last_matches)
    assert ed.canvas.doc.level == 0 and ed.canvas.doc.base == before and ed.canvas.suggestions == []
    ed._dirty = False


def test_nothing_found_says_so_and_the_dialog_unticking_everything_disables_the_button(ed, monkeypatch):
    import imagedialogs
    import ocr
    from PySide6.QtCore import QRect
    from test_ocr import text_image

    if not ocr.available():
        pytest.skip("no Windows text recognition language")
    told = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: told.append(a[2]), "information"))
    ed.canvas.doc.base = text_image(["nothing private here"])
    ed.canvas.picture_changed()
    ed.find_details()
    _wait_for(lambda: told)
    assert told and "Look over the whole picture yourself" in told[0] and ed.canvas.doc.level == 0
    import autoredact

    m = [autoredact.Match("email", "a@b.co", QRect(0, 0, 10, 10))]
    d = imagedialogs.FindDetailsDialog(m, lambda boxes: None)
    assert d.go.isEnabled() and "1" in d.go.text()
    d.items[0].setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Unchecked)
    assert not d.go.isEnabled() and d.checked_rects() == []
    ed._dirty = False


# ---- pixels in the editor ----

def test_ctrl_c_with_chosen_pixels_copies_those_pixels_through_the_gate_and_a_later_redaction_clears_them(ed):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication

    ed.canvas.set_tool("sel_rect")
    ed.canvas.press(QPointF(30, 30)); ed.canvas.move(QPointF(130, 110)); ed.canvas.release(QPointF(130, 110))
    assert ed.canvas.selection is not None
    ed._copy_either()
    img = QApplication.clipboard().image()
    assert abs(img.width() - 100) <= 1 and abs(img.height() - 80) <= 1  # just those pixels, not the whole picture
    assert ed.canvas.doc.clip == "selection"
    ed.canvas.doc.redact(QRect(40, 40, 50, 50))
    ed.canvas.changed.emit()
    assert QApplication.clipboard().image().isNull() and ed.canvas.doc.clip == ""  # what was copied may have held the hidden pixels
    ed._dirty = False


def test_cut_and_fill_and_invert_and_undo_drops_the_choice(ed):
    ed.canvas.set_tool("sel_rect")
    ed.canvas.press(QPointF(30, 30)); ed.canvas.move(QPointF(130, 110)); ed.canvas.release(QPointF(130, 110))
    ed.canvas.color = "#00ff00"
    ed._fill_pixels()
    assert ed.canvas.doc.base.pixelColor(60, 60).name() == "#00ff00"
    ed._cut_pixels()
    assert ed.canvas.doc.base.pixelColor(60, 60).alpha() == 0
    ed.undo()
    assert ed.canvas.selection is None  # the choice belonged to the picture as it was
    ed._dirty = False


def test_the_pixel_tools_are_in_the_toolbox_and_choosing_one_works(ed):
    for key in ("sel_rect", "sel_ellipse", "sel_free", "wand", "fill", "eraser", "callout", "grab"):
        ed.choose(key)
        assert ed.canvas.tool == key and ed.tool_buttons[key].isChecked()
    ed.tolerance.setValue(50)
    assert ed.canvas.wand_tolerance == 127
    ed._dirty = False


def test_the_cut_out_dialog_checks_the_strip_and_the_editor_applies_it(ed, monkeypatch):
    import imagedialogs

    d = imagedialogs.CutOutDialog(300, 200)
    assert d.buttons.button(imagedialogs.QDialogButtonBox.Ok).isEnabled()
    d.first.setValue(50)
    d.last.setValue(50)
    assert not d.buttons.button(imagedialogs.QDialogButtonBox.Ok).isEnabled() and "not empty" in d.note.text()
    d.direction.setCurrentIndex(1)
    assert d.last.maximum() == 300
    monkeypatch.setattr(imagedialogs.CutOutDialog, "exec", lambda self: 1)
    monkeypatch.setattr(imagedialogs.CutOutDialog, "values", lambda self: (False, 20, 80, "wave"))
    h = ed.canvas.doc.base.height()
    ed.cut_out()
    assert ed.canvas.doc.base.height() == h - 60
    ed._dirty = False


def _accept_when_it_opens():
    """Presses OK on whatever modal dialog opens next (the real exec loop runs: nothing is stubbed)."""
    from PySide6.QtCore import QTimer

    def press():
        w = QApplication.activeModalWidget()
        if w is None:
            QTimer.singleShot(30, press)
        else:
            w.accept()

    QTimer.singleShot(30, press)


def test_the_picture_dialogs_really_close_with_ok_and_apply_their_answer(ed):
    """Regression: these used `dlg.Accepted`, which PySide6 does not have, so pressing OK raised instead of applying. Tests had replaced exec()."""
    doc = ed.canvas.doc
    w, h = doc.base.width(), doc.base.height()
    _accept_when_it_opens()
    ed.resize_picture()  # the dialog opens at the picture's own size: OK changes nothing and must not raise
    assert (doc.base.width(), doc.base.height()) == (w, h)
    _accept_when_it_opens()
    ed.cut_out()
    assert doc.base.height() < h  # the default strip (the middle third) was taken out
    h2 = doc.base.height()
    from imagedialogs import CanvasDialog

    _accept_when_it_opens()
    ed.canvas_size()
    assert doc.base.height() == h2  # no room asked for: nothing to change
    ed._dirty = False


def test_perspective_watermark_caption_and_color_replacement_from_the_menu(ed, monkeypatch):
    from PySide6.QtGui import QColor

    doc = ed.canvas.doc
    h = doc.base.height()
    monkeypatch.setattr(ed, "ask_choice", lambda title, label, items, current=0: list(items)[0])
    monkeypatch.setattr(ed, "ask_number", lambda title, label, value, low, high: value)
    ed.tilt()
    assert doc.base.pixelColor(1, 1).alpha() == 0  # a far edge with empty corners
    doc.undo()
    monkeypatch.setattr(ed, "ask_text", lambda title, label, value="", multiline=False: "A line\nAnother" if multiline else "DRAFT")
    ed.put_watermark()
    assert doc.can_undo()
    doc.undo()
    ed.put_caption()
    assert doc.base.height() > h
    doc.undo()
    doc.title = "My capture"
    doc.source_app = "chrome"
    assert ed.info_lines()[0] == "My capture" and any("chrome" in l for l in ed.info_lines())
    seq = iter([QColor("#112233"), QColor("#00ff00")])
    monkeypatch.setattr("editor.QColorDialog.getColor", lambda *a, **k: next(seq))
    ed.swap_color()  # (nothing in the picture is that color: nothing changes, and it must not fail)
    ed.effect("page_curl", None)
    ed._dirty = False


def test_words_copied_from_a_picture_are_cleared_when_a_redaction_covers_where_they_came_from(ed):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication

    import export

    doc = ed.canvas.doc
    export.copy_text("jane.doe@example.com", doc, QRect(10, 10, 100, 30))
    assert doc.clip == "text" and QApplication.clipboard().text() == "jane.doe@example.com"
    assert QApplication.clipboard().mimeData().hasFormat('application/x-qt-windows-mime;value="CanIncludeInClipboardHistory"')  # kept out of the history
    doc.redact(QRect(200, 100, 20, 20))  # somewhere else: the words are still good
    ed.canvas.changed.emit()
    assert QApplication.clipboard().text() == "jane.doe@example.com"
    doc.redact(QRect(50, 15, 30, 10))  # over where they were read
    ed.canvas.changed.emit()
    assert QApplication.clipboard().text() == "" and doc.clip == ""
    assert "cleared" in ed.status.currentMessage() and "words" in ed.status.currentMessage()
    ed._dirty = False


def test_whole_picture_text_goes_on_any_redaction_and_last_text_is_dropped(ed):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication

    import export

    doc = ed.canvas.doc
    ed.last_text, ed._text_level = "secret words", doc.level
    export.copy_text("secret words", doc, None)
    doc.redact(QRect(0, 0, 5, 5))
    ed.canvas.changed.emit()
    assert QApplication.clipboard().text() == "" and ed.last_text == ""
    ed._dirty = False


def test_a_redaction_never_clears_what_the_person_copied_since(ed):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    import export

    doc = ed.canvas.doc
    export.copy_selection(doc, doc.base.copy(0, 0, 20, 20))
    QGuiApplication.clipboard().setText("my own text")  # copied elsewhere afterwards
    doc.redact(QRect(0, 0, 10, 10))
    ed.canvas.changed.emit()
    assert QApplication.clipboard().text() == "my own text"
    export.to_clipboard(doc)
    QGuiApplication.clipboard().setText("again mine")
    doc.redact(QRect(20, 20, 10, 10))
    ed.canvas.changed.emit()
    assert QApplication.clipboard().text() == "again mine"  # a picture is not put back over it either
    ed._dirty = False


def test_a_reading_of_a_picture_that_changed_meanwhile_is_thrown_away_and_only_one_runs_at_a_time(ed, monkeypatch):
    import ocr
    from PySide6.QtCore import QRect

    kept = []

    def fake_run(img, area, handler):
        kept.append(handler)

    monkeypatch.setattr(ocr, "run_async", fake_run)
    monkeypatch.setattr(ocr, "available", lambda: True)
    ed.find_details()
    ed.find_details()  # a second one while the first is running
    ed.read_text(None)
    assert len(kept) == 1
    ed.canvas.doc.crop(QRect(0, 0, 100, 100))  # the picture changes while it is being read
    told = []
    monkeypatch.setattr(ed, "_details_read", lambda r, e: told.append(r))
    kept[0](ocr.Result(), "")
    assert told == [] and "thrown away" in ed.status.currentMessage()
    assert not ed._reading  # and a new reading may start
    ed._dirty = False


def test_copying_pixels_under_a_blur_mark_says_they_are_the_sharp_ones(ed):
    from document import Item

    ed.canvas.doc.add(Item("blur", x=20, y=20, x2=120, y2=100))
    ed.canvas.set_tool("sel_rect")
    ed.canvas.press(QPointF(30, 30)); ed.canvas.move(QPointF(100, 90)); ed.canvas.release(QPointF(100, 90))
    ed._copy_pixels()
    assert "sharp" in ed.status.currentMessage()
    ed.canvas.set_selection(None)
    ed.canvas.press(QPointF(200, 150)); ed.canvas.move(QPointF(260, 200)); ed.canvas.release(QPointF(260, 200))
    ed._copy_pixels()
    assert "sharp" not in ed.status.currentMessage()
    ed._dirty = False


# ---- a dialog that held the picture or the words is not left behind ----
def _dialogs_left(ed):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QDialog

    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()
    return [d for d in ed.findChildren(QDialog)] + [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]


def test_the_simplify_background_and_change_words_and_text_dialogs_are_deleted_when_they_close(ed, monkeypatch):
    import imagedialogs
    import ocr
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QDialog

    accepted = {"n": 0}

    def accept(self):
        accepted["n"] += 1
        return QDialog.Accepted

    for cls in (imagedialogs.SimplifyDialog, imagedialogs.BackgroundDialog, imagedialogs.ChangeWordsDialog):
        monkeypatch.setattr(cls, "exec", accept)
    monkeypatch.setattr(imagedialogs.TextDialog, "exec", lambda self: QDialog.Rejected)
    ed.simplify()
    assert not _dialogs_left(ed), "Simplify's window (and the picture it kept) is gone"
    ed.remove_background()
    assert not _dialogs_left(ed)
    made = imagedialogs.ChangeWordsDialog(ed.canvas.doc.base, QRect(10, 10, 80, 20), "private words 4471", ed)
    assert any(isinstance(c, imagedialogs.ChangeWordsDialog) for c in ed.findChildren(QDialog)), "(it is a child while it is open)"
    made.close()
    made.setParent(None)
    made.deleteLater()
    assert accepted["n"] == 2 and not _dialogs_left(ed)
    # the dialog of the words read: opened by the real route, closed, and gone
    opened = []
    orig = imagedialogs.TextDialog.__init__

    def spy(self, *a, **k):
        opened.append(self)
        orig(self, *a, **k)

    monkeypatch.setattr(imagedialogs.TextDialog, "__init__", spy)
    if ocr.available():
        _ed_with_text(ed)
        ed.read_text(None)
        from PySide6.QtTest import QTest

        end = __import__("time").time() + 20
        while not opened and __import__("time").time() < end:
            QTest.qWait(50)
        assert opened
        QTest.qWait(100)
        assert not _dialogs_left(ed), "the window that held the words read from the picture is gone"


# ---- one send at a time, and closing the window while the program is waited for ----
def test_while_a_program_is_being_waited_for_the_office_items_are_off_and_a_second_send_is_refused(ed, monkeypatch):
    calls = []
    during = {}

    def sender(kind, path):
        calls.append(kind)
        during["enabled"] = [a.isEnabled() for a in ed._office_actions]
        ed.send_to_office("excel")  # the person chooses another one while the first is being waited for (the window keeps handling events)
        during["message"] = ed.status.currentMessage()
        return "The picture was put in the " + kind + " document."

    monkeypatch.setattr(type(ed), "office_sender", staticmethod(sender))
    ed.send_to_office("word")
    assert calls == ["word"], "the second one was not sent"
    assert during["enabled"] == [False, False, False] and "Still waiting" in during["message"]
    assert all(a.isEnabled() for a in ed._office_actions), "and the items are back when it is over"
    ed.send_to_office("excel")
    assert calls == ["word", "excel"], "once the first is over, another is fine"
    ed._clean_temp()
    ed._dirty = False


def test_closing_the_window_while_the_program_is_waited_for_raises_nothing_and_touches_nothing_afterwards(tmp_path, monkeypatch):
    import store
    from editor import Editor

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    warned = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: warned.append(a[2]), "warning"))
    e = Editor(Document(noise_image(120, 80, seed=5)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    e.show()

    def sender(kind, path):
        from PySide6.QtCore import QCoreApplication, QEvent

        e._dirty = False
        e.close()  # the window goes while Office is still being waited for ...
        e.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)  # ... and is really destroyed, as it is in the running program
        raise officecom_error("Word did not answer in 30 seconds (is a dialog open in it?). The picture may still appear when it does.")

    import officecom

    officecom_error = officecom.OfficeError
    monkeypatch.setattr(type(e), "office_sender", staticmethod(sender))
    told = []
    e.on_office_result = lambda said, failed: told.append((said, failed))
    e.send_to_office("word")  # (no RuntimeError: 'already deleted')
    assert warned == [], "nobody is shown a box over a window that is gone"
    assert len(told) == 1 and told[0][1] is True and "did not answer in 30 seconds" in told[0][0], "the answer is not lost: it goes to the tray"


def test_the_program_is_handed_a_private_copy_under_a_plain_name_that_closing_the_window_cannot_take_away(tmp_path, monkeypatch):
    import officecom
    from PySide6.QtGui import QColor, QImage
    import time

    src = tmp_path / "Bank statement for Jane Doe.png"
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(QColor("#336699"))
    assert img.save(str(src), "PNG")
    seen = {}

    def slow_send(kind, path, opener=None):
        seen["name"] = os.path.basename(path)
        time.sleep(0.3)  # Office takes its time ...
        seen["still_there"] = os.path.isfile(path)  # ... and the window's own file was removed meanwhile
        seen["folder"] = os.path.dirname(path)
        return "done"

    monkeypatch.setattr(officecom, "send_picture", slow_send)
    removed = []
    said = officecom.send_in_background("word", str(src), pump=lambda: (os.remove(src) if src.exists() else None, removed.append(1)))
    assert said == "done" and seen["name"] == "picture.png", "a plain name: the capture's title is not carried into the document"
    assert seen["still_there"] and removed
    for _ in range(50):
        if not os.path.exists(seen["folder"]):
            break
        time.sleep(0.02)
    assert not os.path.exists(seen["folder"]), "the copy is removed when the call has ended"


def test_a_second_picture_is_not_sent_while_the_first_has_not_been_answered(tmp_path, monkeypatch):
    import threading

    import officecom
    from PySide6.QtGui import QColor, QImage

    src = tmp_path / "p.png"
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(QColor("#336699"))
    assert img.save(str(src), "PNG")
    release = threading.Event()
    sent = []

    def hangs(kind, path, opener=None):
        sent.append(kind)
        release.wait(10)
        return "done"

    monkeypatch.setattr(officecom, "send_picture", hangs)
    with pytest.raises(officecom.OfficeError, match="did not answer in"):
        officecom.send_in_background("word", str(src), timeout=0.3)
    assert officecom.pending()
    with pytest.raises(officecom.OfficeError, match="has not answered the earlier picture yet"):
        officecom.send_in_background("excel", str(src), timeout=0.3)
    assert sent == ["word"], "the second picture never went"
    release.set()
    for _ in range(100):
        if not officecom.pending():
            break
        __import__("time").sleep(0.02)
    assert not officecom.pending()
    monkeypatch.setattr(officecom, "send_picture", lambda kind, path, opener=None: "ok")
    assert officecom.send_in_background("excel", str(src)) == "ok"


# ---- the picture a program is being handed does not outlive a redaction ----
def test_a_redaction_made_while_the_program_is_still_being_handed_the_picture_removes_it(ed, monkeypatch):
    import threading

    import officecom
    from PySide6.QtCore import QRect as _QRect
    from PySide6.QtCore import QTimer

    seen = {}
    release = threading.Event()

    def slow_word(kind, path, opener=None):
        seen["path"] = path
        release.wait(5)  # Word is busy with a dialog and has not read the file yet
        seen["still_there"] = os.path.isfile(path)
        return "done"

    monkeypatch.setattr(officecom, "send_picture", slow_word)
    monkeypatch.setattr(type(ed), "office_sender", staticmethod(lambda kind, path: officecom.send_in_background(kind, path, timeout=0.8)))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    QTimer.singleShot(300, lambda: ed.canvas.redact_areas([_QRect(50, 50, 200, 120)]))  # the person redacts while Office is waited for
    ed.send_to_office("word")
    folder = os.path.dirname(seen["path"])
    assert os.path.basename(folder).startswith(officecom.PRIVATE_PREFIX)
    assert not os.path.exists(folder), "the picture from before the redaction is gone from the temporary folder"
    release.set()
    for _ in range(100):
        if not officecom.pending():
            break
        __import__("time").sleep(0.02)
    assert seen["still_there"] is False
    ed._clean_temp()
    ed._dirty = False


def test_the_private_folders_are_swept_like_the_others_at_the_next_start_and_wiped_at_exit(tmp_path):
    import officecom
    import editor as editor_mod

    assert officecom.PRIVATE_PREFIX.startswith(editor_mod.TEMP_PREFIX), "sweep_temp knows them"
    old = tmp_path / (officecom.PRIVATE_PREFIX + "abc")
    old.mkdir()
    (old / "picture.png").write_bytes(b"x")
    os.utime(old, (1, 1))
    assert editor_mod.sweep_temp(str(tmp_path)) == 1 and not old.exists()
    import tempfile

    mine = tempfile.mkdtemp(prefix=officecom.PRIVATE_PREFIX)
    officecom._private.add(mine)
    assert officecom.wipe_private_copies() >= 1 and not os.path.exists(mine)


def test_the_words_for_what_a_move_leaves_behind_are_the_one_defined_in_fillin(ed):
    """made one definition of the word, but the canvas and the combo box still spelled it out."""
    import fillin

    data = [ed.behind.itemData(i) for i in range(ed.behind.count())]
    assert fillin.AROUND in data
    ed.behind.setCurrentIndex(data.index(fillin.AROUND))
    assert ed.canvas.pixel_behind == fillin.AROUND and ed.canvas._behind() == fillin.AROUND
    import inspect
    import canvas as canvas_mod
    import editor as editor_mod

    for mod in (canvas_mod, editor_mod):
        assert '"around"' not in inspect.getsource(mod).replace('"around" (', ""), mod.__name__


def test_a_text_reading_keeps_the_area_it_was_started_for(ed, monkeypatch):
    """a second read started while the first is pending must not change the area the first result is shown with."""
    import ocr
    from PySide6.QtCore import QRect

    import imagedialogs

    monkeypatch.setattr(ocr, "available", lambda: True)
    started = []
    monkeypatch.setattr(ed, "_read_text_of_picture", lambda area, handler, message: started.append((area, handler)))
    seen = {}

    class Dialog:
        def __init__(self, text, parent=None, doc=None, area=None):
            seen["area"] = area

    monkeypatch.setattr(imagedialogs, "TextDialog", Dialog)
    monkeypatch.setattr(ed, "_ask", lambda dlg, **k: None)
    ed.read_text(QRect(0, 0, 10, 10))
    ed.read_text(QRect(50, 50, 10, 10))  # a second read while the first is pending
    first_handler = started[0][1]

    class Result:
        text = "hello"
        words = ["hello"]

    first_handler(Result(), "")
    assert seen["area"] == QRect(0, 0, 10, 10), seen["area"]
