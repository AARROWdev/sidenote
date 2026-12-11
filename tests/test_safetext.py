"""Text from a shared file is never read as HTML: a name with a tag or a network picture stays letters, in a tooltip, a message and a
guide. (Made-up names only; the address is a documentation address.)"""
import os

from PySide6.QtWidgets import QMessageBox

import safetext
from stylegallery import StyleGallery

HOSTILE = "<img src=//203.0.113.7/s/x> <b>bold</b>"


def test_plain_text_has_no_angle_brackets():
    out = safetext.plain(HOSTILE)
    assert "<" not in out and ">" not in out and "203.0.113.7" in out


def test_a_message_box_is_plain_text(qapp, monkeypatch):
    from conftest import REAL_PLAIN_MESSAGE
    monkeypatch.setattr(safetext, "plain_message", REAL_PLAIN_MESSAGE)  # (the real box, with its text format checked)
    seen = {}

    def fake_exec(self):
        seen["format"] = self.textFormat()
        seen["text"] = self.text()
        return QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    safetext.plain_message(None, QMessageBox.Question, "Sidenote", HOSTILE)
    assert seen["format"] == safetext.Qt.PlainText and seen["text"] == HOSTILE


def test_a_style_tooltip_is_not_read_as_html(qapp):
    g = StyleGallery()
    g.set_styles([{"name": HOSTILE, "props": {}}], "box")
    tip = g.buttons[0].toolTip()
    assert "<" not in tip and "//203.0.113.7" in tip


def test_an_exported_guide_does_not_keep_a_tag_from_a_title(qapp, tmp_path):
    import export
    from document import Document
    from conftest import noise_image

    doc = Document(noise_image(120, 80, seed=3))
    out = export.export_guide([doc], str(tmp_path), title=HOSTILE)
    raw = open(out["html"], encoding="utf-8").read()
    assert "<img src=//" not in raw and "src=\"//" not in raw
    assert "file:" not in raw and "\\\\" not in raw
    assert os.path.exists(out["markdown"])
