"""when step words are removed (a redaction covered them), they are removed from the title, the pins and the copies too.
A title is read without its angle brackets, and the words it was built from keep them: the words must still be found."""
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

from document import Document


def test_step_words_with_brackets_are_removed_from_a_title_read_back(qapp):
    img = QImage(120, 80, QImage.Format_ARGB32)
    img.fill(0xffffffff)
    d = Document(img)
    words = "Click “Invoice <4471> for Jane” button"
    d.title = "Sidenote Editor: " + words
    d.step = {"words": words, "verb": "Click", "n": 1, "rect": None, "click": None}
    reread = Document.from_dict(d.to_dict(), img)  # the capture read back from the library
    reread.remove_step_words()
    assert "4471" not in reread.title and "Jane" not in reread.title, reread.title


def test_step_words_are_removed_from_a_pin_with_brackets(qapp):
    from document import Item

    img = QImage(120, 80, QImage.Format_ARGB32)
    img.fill(0xffffffff)
    d = Document(img)
    words = "Click “Invoice <4471>” button"
    d.step = {"words": words, "verb": "Click", "n": 2, "rect": None, "click": None}
    d.add(Item("pin", x=5, y=5, text=words))
    reread = Document.from_dict(d.to_dict(), img)
    reread.remove_step_words()
    assert all("4471" not in it.text for it in reread.items if it.kind == "pin")


def test_a_pin_copied_before_the_step_words_were_removed_does_not_bring_them_back(qapp):
    """The object clipboard holds a copy of the pin: a paste after the words were removed puts the neutral sentence, not the words."""
    from canvas import OBJECT_CLIPBOARD, Canvas
    from document import Item
    from conftest import noise_image

    d = Document(noise_image(200, 120, seed=24))
    words = "Click “Invoice <4471>” button"
    d.step = {"words": words, "verb": "Click", "n": 3, "rect": None, "click": None}
    OBJECT_CLIPBOARD[:] = [Item("pin", x=5, y=5, text=words)]
    d.remove_step_words()
    cv = Canvas(d)
    cv.resize(300, 200)
    cv.show()
    try:
        cv.paste_objects()
        assert not any("4471" in (it.text or "") for it in cv.doc.items), [it.text for it in cv.doc.items]
    finally:
        cv.close()
        OBJECT_CLIPBOARD[:] = []
