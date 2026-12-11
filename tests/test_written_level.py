"""a redaction is recorded as saved only once every file of the capture is written (doc.json and the preview too)."""
import os

import pytest
from PySide6.QtCore import QRect

import store
from conftest import noise_image
from document import Document


def test_a_locked_doc_json_leaves_the_redaction_unsaved(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=7))
    d.id = "0123456789ab"
    store.save(d)
    before = store.written_levels().get(d.id)
    d.redact(QRect(0, 0, 10, 10), "block")
    real = store._atomic_write

    def locked(path, data):
        if str(path).endswith("doc.json"):
            raise PermissionError("the file is locked (OneDrive or antivirus)")
        return real(path, data)

    monkeypatch.setattr(store, "_atomic_write", locked)
    with pytest.raises(PermissionError):
        store.save(d)
    assert store.written_levels().get(d.id) == before != d.level  # the disk does not hold this redaction as saved


def test_an_undo_cannot_save_the_picture_from_before_a_redaction(qapp, tmp_path, monkeypatch):
    """a redaction is kept in the library; an undo or rollback that goes back before it is refused, and the saved file keeps the redaction."""
    from PySide6.QtGui import QColor

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=9))
    d.id = "fedcba987654"
    before = d.base.copy()
    store.save(d)
    d.redact(QRect(0, 0, 10, 10), "block")
    store.save(d)
    saved = store.written_levels()[d.id]
    d.base = before  # the undo: the unredacted picture and the earlier count come back
    d.level = 0
    with pytest.raises(OSError):
        store.save(d)
    assert store.written_levels()[d.id] == saved
    on_disk = store._load_image(d.id) if hasattr(store, "_load_image") else None
    if on_disk is None:
        from PySide6.QtGui import QImage
        on_disk = QImage(os.path.join(store.capture_path(d.id), "base.png"))
    assert on_disk.pixelColor(2, 2) == QColor(0, 0, 0)  # still black where the redaction was


def test_a_failed_save_after_a_redaction_leaves_no_old_preview(qapp, tmp_path, monkeypatch):
    """the picture is replaced before doc.json is written; if doc.json cannot be written, the old preview (of the picture
    before the redaction) must not stay in the library. Expected: no thumb.png is left behind."""
    import os

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=23))
    d.id = "5ca1ab1e0004"
    store.save(d)
    folder = store.capture_path(d.id)
    assert os.path.exists(os.path.join(folder, "thumb.png"))
    d.redact(QRect(0, 0, 30, 30), "block")
    real = store._atomic_write

    def locked(path, data):
        if str(path).endswith("doc.json"):
            raise PermissionError("the file is locked")
        return real(path, data)

    monkeypatch.setattr(store, "_atomic_write", locked)
    with pytest.raises(OSError):
        store.save(d)
    assert not os.path.exists(os.path.join(folder, "thumb.png")), "the preview from before the redaction is still in the library"


def test_a_failed_document_write_leaves_the_old_picture_on_disk(qapp, tmp_path, monkeypatch):
    """when doc.json cannot be written, the picture on disk is put back as it was: the library never holds a new
    picture with the old words (or the reverse). Expected: the picture on disk is still the one before the failed change."""
    import os

    from PySide6.QtGui import QImage

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=26))
    d.id = "5ca1ab1e0006"
    store.save(d)
    folder = store.capture_path(d.id)
    before = QImage(os.path.join(folder, "base.png")).pixelColor(2, 2)
    d.redact(QRect(0, 0, 30, 30), "block")
    real = store._atomic_write

    def locked(path, data):
        if str(path).endswith("doc.json"):
            raise PermissionError("the file is locked")
        return real(path, data)

    monkeypatch.setattr(store, "_atomic_write", locked)
    with pytest.raises(OSError):
        store.save(d)
    after = QImage(os.path.join(folder, "base.png")).pixelColor(2, 2)
    assert after == before, "the picture on disk changed although the document was not written"
