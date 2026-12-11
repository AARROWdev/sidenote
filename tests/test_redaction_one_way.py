"""A redaction is a one-way door. Undo and redo never bring back a picture from before it."""
import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest

from canvas import Canvas
from conftest import noise_image
from document import Document, Item


def P(x, y):
    return QPoint(x, y)


def test_the_undo_and_redo_path_cannot_bring_back_the_unredacted_picture(qapp):
    """The steps, on a canvas: an earlier mark is undone (Ctrl+Z, so Redo holds it); a mark is dragged (the drag keeps the redo
    steps); a redaction is applied while the drag is live (the Find dialog); the drag is canceled (Hide); Escape; Ctrl+Y.
    Expected: the redaction stays and Redo gives back nothing from before it."""
    cv = Canvas(Document(noise_image(400, 300, seed=4)))
    cv.resize(500, 400)
    cv.show()
    try:
        cv.doc.add(Item("box", x=100, y=100, x2=200, y2=200))
        cv.doc.checkpoint()
        cv.doc.add(Item("pin", x=5, y=5, text="x"))
        cv.doc.undo()  # Ctrl+Z: Redo now holds the state with the pin, at level 0
        assert cv.doc.can_redo()
        cv.set_tool("select")
        cv.press(P(100, 150))
        cv.move(P(130, 150))  # a real move: a checkpoint, and the drag keeps the redo steps
        cv.doc.redact(QRect(0, 0, 40, 40), "block")  # the redaction applied while the drag is live
        assert cv.doc.level == 1
        cv.cancel()  # Hide: the drag is canceled
        QTest.keyClick(cv, Qt.Key_Escape)
        assert cv.doc.level == 1, "canceling the drag took the redaction back"
        cv.doc.redo()  # Ctrl+Y
        assert cv.doc.level == 1, "Redo brought back a picture from before the redaction"
        assert cv.doc.base.pixelColor(10, 10).red() == 0, "the redacted pixels are back"
    finally:
        cv.close()


def test_an_export_refuses_a_picture_older_than_what_the_library_holds(qapp, tmp_path, monkeypatch):
    """The gate checked only the sealed state at level 0, so a picture put back before a saved redaction could be
    exported (Save as, Copy, drag-out, Print, Office). Expected: the export is refused and no file is written."""
    import os
    import export
    import store
    from conftest import noise_image

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=12))
    d.id = "5ca1ab1e0001"  # (a unique id: the written levels are a module-level record)
    original = d.base.copy()
    store.save(d)
    d.redact(QRect(0, 0, 30, 30), "block")
    store.save(d)  # the library now holds the redaction (written level 1)
    d.base = original  # what an undo or a canceled step put back: the unredacted picture, at level 0
    d.level = 0
    out = str(tmp_path / "out.png")
    try:
        export.save_png(d, out)
        wrote = True
    except OSError:
        wrote = False
    assert not wrote, "an export wrote a picture older than the saved redaction"
    assert not os.path.exists(out)
    store.forget_written_level(d.id)


def test_a_live_drag_is_dropped_before_the_find_details_dialog_opens(qapp, tmp_path, monkeypatch):
    """The Find dialog could open in the middle of a drag, and the redaction it made then sat on a stale drag.
    Expected: the drag is dropped before the dialog opens, so its redo steps are given back first."""
    import autoredact
    import imagedialogs
    from PySide6.QtCore import QRect
    from editor import Editor
    from document import Document
    import store
    from conftest import noise_image

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    ed = Editor(Document(noise_image(400, 300, seed=6)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    ed.show()
    seen = {}

    def run(self):
        seen["drag_during_dialog"] = ed.canvas._drag
        return imagedialogs.QDialog.Rejected

    monkeypatch.setattr(imagedialogs.FindDetailsDialog, "exec", run)
    monkeypatch.setattr(autoredact, "find", lambda words: [autoredact.Match("email", "", QRect(10, 10, 40, 10))])
    try:
        ed.canvas.doc.add(Item("box", x=100, y=100, x2=200, y2=200))
        ed.canvas.set_tool("select")
        ed.canvas.press(QPoint(100, 150))
        ed.canvas.move(QPoint(130, 150))  # a drag is live
        assert ed.canvas._drag is not None
        ed._details_read(type("R", (), {"words": []})(), "")
        assert seen["drag_during_dialog"] is None, "a live drag was still open when the dialog came up"
    finally:
        ed.close()


def test_every_export_path_refuses_a_picture_older_than_the_saved_redaction(qapp, tmp_path, monkeypatch):
    """Save, Save as in each format, the clipboard, Markdown and the guide all come through the gate: each one refuses."""
    import export
    import store
    from conftest import noise_image

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=13))
    d.id = "5ca1ab1e0002"
    original = d.base.copy()
    store.save(d)
    d.redact(QRect(0, 0, 30, 30), "block")
    store.save(d)
    d.base = original
    d.level = 0
    paths = {
        "png": lambda: export.save_png(d, str(tmp_path / "a.png")),
        "jpg": lambda: export.save_image(d, str(tmp_path / "a.jpg")),
        "bmp": lambda: export.save_image(d, str(tmp_path / "a.bmp")),
        "clipboard": lambda: export.to_clipboard(d),
        "copy_capture": lambda: export.copy_capture(d),
        "markdown": lambda: export.export_markdown(d, str(tmp_path), "m"),
        "guide": lambda: export.export_guide([d], str(tmp_path), "guide"),
    }
    try:
        for name, write in paths.items():
            with pytest.raises(OSError):
                write()
    finally:
        store.forget_written_level(d.id)
