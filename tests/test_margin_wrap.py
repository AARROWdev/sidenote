"""The margin notes of an export break only between words: a word is never split across two lines (Qt broke "hidden" as "hidd|en")."""
from PySide6.QtGui import QTextLayout, QTextOption

import render


def _lines(text, font, width):
    lay = QTextLayout(text, font)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WordWrap)
    lay.setTextOption(opt)
    lay.beginLayout()
    out = []
    while True:
        ln = lay.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(width)
        out.append((ln.textStart(), ln.textStart() + ln.textLength()))
    lay.endLayout()
    return out


def test_the_margin_notes_wrap_only_between_words(qapp):
    assert not (render.NOTE_WRAP & render.Qt.TextWrapAnywhere)  # the notes do not use the break-anywhere flag
    u = 1.0
    font = render._font(render.NOTE_PX * u)
    width = render.MARGIN_W * u - 3 * render.PAD * u - render.PIN_R * 1.6 * u  # the width the notes are measured and drawn at
    texts = [
        "Your key is shown here. It is hidden in this picture, so it is safe to share.",
        "Keep this on \u201cThis computer only\u201d unless something else needs it.",
        "Press Reset key if the old one leaked. The old key stops working at once.",
    ]
    for t in texts:
        spans = _lines(t, font, width)
        assert len(spans) >= 2, t
        for i, (start, end) in enumerate(spans):
            if i > 0:
                assert t[start - 1] == " ", (t, t[start:end])  # a line starts at a word
            if i < len(spans) - 1:
                assert t[end - 1] == " ", (t, t[start:end])  # and ends at one, unless it is the last line
