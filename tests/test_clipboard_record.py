"""one record of what is on the clipboard, whichever capture made it. A redaction refreshes only a copy made from its own capture."""
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication

import export
from conftest import noise_image
from document import Document


def _doc(seed, name):
    d = Document(noise_image(60, 40, seed=seed))
    d.id = name
    return d


def test_a_redaction_does_not_replace_another_captures_copy(qapp):
    a, b = _doc(1, "capture-a"), _doc(2, "capture-b")
    export.copy_capture(a)
    export.copy_capture(b)  # the clipboard now holds b
    a.redact(QRect(0, 0, 20, 20), "block")
    assert export.refresh_clipboard(a) == ""
    got = QGuiApplication.clipboard().image()
    assert got.pixel(5, 5) == b.base.pixel(5, 5)  # b's picture, not a's redacted one


def test_a_redaction_refreshes_the_copy_made_from_its_own_capture(qapp):
    a = _doc(3, "capture-c")
    export.copy_capture(a)
    a.redact(QRect(0, 0, 20, 20), "block")
    export.refresh_clipboard(a)
    got = QGuiApplication.clipboard().image()
    assert got.pixel(5, 5) == 0xFF000000  # the redacted picture is on the clipboard


def test_words_copied_before_a_crop_are_cleared_by_a_redaction_after_it(qapp):
    """the words were read from a place in the picture; once the picture is cropped, turned or flipped, a redaction clears them."""
    d = _doc(4, "capture-d")
    export.copy_text("jane.doe", d, QRect(30, 20, 20, 10))
    assert QGuiApplication.clipboard().text() == "jane.doe"
    d.crop(QRect(5, 5, 50, 30))  # the picture changes shape
    d.redact(QRect(0, 0, 8, 8), "block")
    said = export.refresh_clipboard(d)
    assert "words" in said and QGuiApplication.clipboard().text() == ""


def test_cropping_off_the_title_bar_replaces_the_step_words_even_with_the_click_still_in_the_picture(qapp):
    """the words came from the control's place (the title bar); once that place is cropped away they are replaced."""
    from document import Document
    from conftest import noise_image

    d = Document(noise_image(200, 120, seed=5))
    d.step = {"words": "Click the Bank statement - Edge", "rect": [0, 0, 120, 20], "click": [150, 60], "verb": "Click"}
    d.crop(QRect(0, 30, 200, 90))  # the title bar (the place of the words) is gone, the click is still in the picture
    assert not d.step or "Bank statement" not in (d.step.get("words") or "")


def test_a_copy_made_before_a_reopen_is_cleared_by_a_redaction_after_it(qapp, tmp_path, monkeypatch):
    """a capture reopened starts at level 0, so a redaction there was not seen as newer than a copy made at level 1, and the
    copied pixels stayed on the clipboard. Expected: the copy is cleared."""
    from PySide6.QtCore import QRect

    import export
    import store
    from conftest import noise_image
    from document import Document

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(100, 80, seed=21))
    d.id = "5ca1ab1e0003"
    store.save(d)
    d.redact(QRect(0, 0, 10, 10), "block")
    store.save(d)
    import pixels
    mask = pixels.new_mask(d.base.size())
    for x in range(40):
        for y in range(40):
            mask.setPixel(x, y, 0xffffffff)
    export.copy_selection(d, d.copy_pixels(mask))
    assert export._CLIP["kind"] == "selection"
    d2 = store.load(d.id)  # the capture reopened
    d2.redact(QRect(0, 0, 40, 40), "block")
    try:
        msg = export.refresh_clipboard(d2)
        assert msg and export._CLIP["kind"] == "", "the pixels copied before the reopen are still on the clipboard"
    finally:
        export._forget()
        store.forget_written_level(d.id)


def test_words_copied_before_an_undone_crop_are_cleared_by_a_later_redaction(qapp):
    """the picture's shape revision is not part of undo, so after a crop is undone the words copied
    from the cropped picture still look like words from the current one. Expected: a redaction after the undo clears them."""
    from PySide6.QtCore import QRect

    import export
    from conftest import noise_image
    from document import Document

    d = Document(noise_image(100, 80, seed=22))
    d.crop(QRect(10, 10, 60, 50))  # the picture changes shape: the words are copied from this shape
    export._put_on_clipboard(d.base.copy(QRect(20, 20, 30, 20)))  # the copy, as a real copy puts it
    export._record(d, "text", QRect(20, 20, 30, 20))
    try:
        d.undo()  # back to the uncropped picture
        d.redact(QRect(0, 0, 5, 5), "block")  # a redaction elsewhere
        msg = export.refresh_clipboard(d)
        assert msg and export._CLIP["kind"] == "", "the words copied from the other shape are still on the clipboard"
    finally:
        export._forget()
