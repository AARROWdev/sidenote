"""spell checking with Windows' own spell checker (spellcheck.py) and the red underlines under what is typed. The logic is run against a made-up
dictionary; Windows' real checker is used once (where it has a language) for what it really answers: that is local to this computer and shows nothing."""
import sys

import pytest
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit

import spellcheck


class Words:
    """A made-up dictionary: any word not in `known` is wrong, and `fixes` says what it should be."""

    language = "xx-XX"

    def __init__(self, known, fixes=None):
        self.known, self.fixes = {w.lower() for w in known}, fixes or {}
        self.closed = False
        self.checked = []

    def check(self, text):
        self.checked.append(text)
        raw = text.encode("utf-16-le", "surrogatepass")
        out, pos = [], 0
        units = [raw[i:i + 2] for i in range(0, len(raw), 2)]
        i = 0
        while i < len(units):
            if units[i].decode("utf-16-le", "replace").isalpha():
                j = i
                while j < len(units) and units[j].decode("utf-16-le", "replace").isalpha():
                    j += 1
                word = b"".join(units[i:j]).decode("utf-16-le", "replace")
                if word.lower() not in self.known:
                    out.append((i, j - i, "suggest", ""))
                i = j
            else:
                i += 1
        return out

    def suggest(self, word):
        return self.fixes.get(word.lower(), [])

    def close(self):
        self.closed = True


def checker(known="the quick brown fox jumps over lazy dog", fixes=None):
    return spellcheck.Checker(backend=Words(known.split(), fixes or {"teh": ["the", "tea"], "quikc": ["quick"]}))


def test_misspelled_words_are_found_with_their_places_and_the_rest_is_left_alone():
    c = checker()
    issues = c.check("The quikc brown fox jumpd over teh lazy dog")
    assert [(i.word, i.start, i.length) for i in issues] == [("quikc", 4, 5), ("jumpd", 20, 5), ("teh", 31, 3)]
    assert c.check("") == [] and c.check("   \n ") == [] and c.check("The quick brown fox") == []


def test_positions_are_in_utf16_units_so_an_emoji_before_a_word_does_not_shift_it():
    c = checker()
    text = "The \U0001F600 quikc fox"  # (the emoji is two UTF-16 units but one letter of the text)
    (issue,) = c.check(text)
    assert issue.word == "quikc" and issue.start == 7, "counted in UTF-16 units, which is what Windows and Qt use"
    assert spellcheck.utf16_slice(text, issue.start, issue.length) == "quikc"


def test_suggestions_are_few_and_an_ignored_word_is_not_reported_again_without_touching_any_dictionary():
    c = checker()
    assert c.suggest("teh") == ["the", "tea"] and c.suggest("zzz") == []
    c.ignore("quikc")
    assert [i.word for i in c.check("quikc teh")] == ["teh"]
    c2 = checker()
    assert [i.word for i in c2.check("quikc")] == ["quikc"], "ignoring is per checker: nothing is saved"


def test_a_long_text_is_checked_in_its_first_part_and_a_closed_checker_refuses():
    c = checker()
    c.check("the " * (spellcheck.MAX_TEXT))
    assert len(c._backend.checked[-1]) <= spellcheck.MAX_TEXT
    c.close()
    assert c._backend.closed
    with pytest.raises(spellcheck.SpellError):
        c.check("x")
    c.close()  # (twice is fine)


def test_the_language_is_the_persons_when_it_can_be_checked_otherwise_the_nearest_or_the_first():
    have = ["de-DE", "en-GB", "en-US"]
    assert spellcheck.default_language(have, "en-US") == "en-US"
    assert spellcheck.default_language(have, "en-AU") == "en-GB", "the same language, the nearest country that has a dictionary"
    assert spellcheck.default_language(have, "fr-FR") == "de-DE"
    assert spellcheck.default_language([], "fr-FR") == "fr-FR"


# ---- the underlines ----
def test_the_underlines_follow_what_is_typed_and_can_be_switched_off():
    import spellunderline

    c = checker()
    box = QPlainTextEdit()
    hl = spellunderline.attach(box, lambda: c)
    box.setPlainText("The quikc fox" + chr(10) + "teh dog")
    assert hl.wrong_words() == ["quikc", "teh"]
    box.setPlainText("The quick fox")
    assert hl.wrong_words() == []
    hl.set_enabled(False)
    box.setPlainText("teh teh")
    assert hl.wrong_words() == [] and hl.underlined() == []
    hl.set_enabled(True)
    assert hl.wrong_words() == ["teh", "teh"] and hl.underlined() == [(0, 3), (4, 3)]
    box.close()


def test_a_checker_that_fails_never_breaks_typing_and_no_checker_means_no_underline():
    import spellunderline

    def broken():
        raise spellcheck.SpellError("no dictionary")

    box = QPlainTextEdit()
    hl = spellunderline.attach(box, broken)
    box.setPlainText("teh teh")
    box.moveCursor(QTextCursor.End)
    box.insertPlainText(" more")
    assert box.toPlainText() == "teh teh more" and hl.wrong_words() == []
    box2 = QPlainTextEdit()
    hl2 = spellunderline.attach(box2, lambda: None)
    box2.setPlainText("teh")
    assert hl2.wrong_words() == []
    box.close()
    box2.close()


def test_the_menu_over_a_wrong_word_offers_its_suggestions_and_ignore_and_takes_the_choice():
    import spellunderline

    c = checker("look at the fox")
    box = QPlainTextEdit()
    box.setPlainText("Look at teh fox")
    hl = spellunderline.attach(box, lambda: c)
    menu = spellunderline.suggestions_menu(box, 9, c)  # (a place inside 'teh')
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts[:2] == ["the", "tea"] and texts[-1] == "Ignore"
    menu.actions()[0].trigger()
    assert box.toPlainText() == "Look at the fox"
    assert spellunderline.suggestions_menu(box, 2, c) is None, "no menu over a word that is fine"
    box.setPlainText("Look at teh fox")
    menu = spellunderline.suggestions_menu(box, 9, c)
    [a for a in menu.actions() if a.text() == "Ignore"][0].trigger()
    assert hl.wrong_words() == [], "ignored: no underline any more, and the text is unchanged"
    assert box.toPlainText() == "Look at teh fox"
    box.close()


# ---- Windows' own checker, for real (local; where Windows has a dictionary) ----
@pytest.mark.skipif(sys.platform != "win32" or not spellcheck.languages(), reason="Windows has no spelling dictionary here")
def test_windows_own_spell_checker_flags_a_misspelling_and_suggests_the_word():
    lang = next((t for t in spellcheck.languages() if t.lower().startswith("en")), None)
    if lang is None:
        pytest.skip("no English dictionary")
    with spellcheck.Checker(lang) as c:
        issues = c.check("This is teh sentence with a mistakke in it.")
        words = [i.word for i in issues]
        assert "teh" in words and "mistakke" in words and "sentence" not in words
        assert "the" in [s.lower() for s in c.suggest("teh")]
        assert [i.start for i in issues if i.word == "teh"] == [8]
    with pytest.raises(spellcheck.SpellError):
        spellcheck.Checker("xx-NOPE")


# ---- in the program ----
@pytest.fixture
def spelling_on(monkeypatch):
    """The program's checker is the made-up dictionary; the switch is put back after."""
    import spellunderline

    c = checker("look at the fox")
    monkeypatch.setattr(spellcheck, "shared", lambda: c)
    old = spellunderline.ENABLED
    spellunderline.ENABLED = True
    yield c
    spellunderline.ENABLED = old


def test_the_box_a_text_mark_is_typed_in_and_a_pin_note_get_the_underlines(spelling_on):
    from PySide6.QtCore import QPointF

    import spellunderline
    from canvas import Canvas
    from document import Document
    from editor import NoteRow
    from PySide6.QtGui import QImage

    img = QImage(200, 100, QImage.Format_RGB32)
    img.fill(0xFFFFFFFF)
    canvas = Canvas(Document(img))
    canvas.resize(300, 200)
    canvas.begin_text(QPointF(20, 20))
    box = canvas._editor
    box.setPlainText("Look at teh fox")
    assert box._spell.wrong_words() == ["teh"]
    canvas.finish_text(commit=False)
    row = NoteRow("p1", 1, "Look at teh fox", "#ff3b30")
    assert row.text._spell.wrong_words() == ["teh"]
    row.close()
    spellunderline.ENABLED = False
    row2 = NoteRow("p2", 2, "Look at teh fox", "#ff3b30")
    assert row2.text._spell.wrong_words() == [], "switched off in the settings: no underlines"
    row2.close()


def test_the_setting_is_on_by_default_is_kept_and_switches_the_underlines(tmp_path, monkeypatch):
    import app as appmod
    import hotkeys
    import spellunderline
    import store

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    assert store.load_settings()["spellcheck"] is True
    s = store.load_settings()
    s["spellcheck"] = False
    store.save_settings(s)
    assert store.load_settings()["spellcheck"] is False
    old = spellunderline.ENABLED
    try:
        dlg = appmod.SettingsDialog(store.load_settings(), hotkeys.Hotkeys(lambda n: None))
        assert dlg.spell_box.isChecked() is False
        dlg.spell_box.setChecked(True)
        assert dlg.result_settings()["spellcheck"] is True
        dlg.close()
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QImage

        fake = QImage(100, 80, QImage.Format_ARGB32)
        fake.fill(0xFF336699)
        ctl = appmod.Controller(grab=lambda: (fake, QRect(0, 0, 100, 80)), windows=lambda own=(): [], use_tray=False, register_keys=False)
        assert spellunderline.ENABLED is False, "the controller reads the setting when it starts"
        ctl.settings["spellcheck"] = True
    finally:
        spellunderline.ENABLED = old


# ----
def _applied_underlines(box) -> int:
    n = 0
    block = box.document().begin()
    while block.isValid():
        n += sum(1 for r in block.layout().formats() if r.format.underlineStyle() == QTextCharFormat.SpellCheckUnderline)
        block = block.next()
    return n


def test_switching_the_setting_changes_the_underlines_of_the_boxes_that_are_already_open(spelling_on):
    import spellunderline

    box = QPlainTextEdit()
    spellunderline.attach(box, lambda: spelling_on)
    box.setPlainText("teh quikc fox")
    assert _applied_underlines(box) == 2
    spellunderline.set_spellcheck(False)
    assert _applied_underlines(box) == 0, "off: the underlines go at once, not at the next key"
    spellunderline.set_spellcheck(True)
    assert _applied_underlines(box) == 2, "on: they come back at once"
    box.close()


def test_a_checker_that_could_not_start_is_tried_again_after_a_minute_and_when_the_setting_is_switched_on(monkeypatch):
    import store

    spellcheck.reset_shared()
    monkeypatch.setattr(store, "in_test_mode", lambda: False)
    made = []

    class Flaky:
        closed = False

        def __init__(self, *a, **k):
            made.append(1)
            if len(made) < 3:
                raise spellcheck.SpellError("COM was not ready")

        def close(self):
            pass

    monkeypatch.setattr(spellcheck, "Checker", Flaky)
    assert spellcheck.shared() is None and len(made) == 1
    assert spellcheck.shared() is None and len(made) == 1, "not tried again at once (it would be a COM call for every keystroke)"
    assert spellcheck.RETRY_AFTER == 60.0, "a retry period of a minute is the promise (the README and the setting's text say so)"
    spellcheck._failed_at -= 61  # (not 'the constant + 1': whatever the constant is, a minute and a second has passed)
    assert spellcheck.shared() is None and len(made) == 2, "after a minute it is tried again"
    import spellunderline

    spellunderline.set_spellcheck(True)  # the person switches the setting on: tried again at once
    assert isinstance(spellcheck.shared(), Flaky) and len(made) == 3
    spellcheck.reset_shared()


def test_the_spelling_menu_opens_at_the_point_that_was_clicked(spelling_on, monkeypatch):
    import spellunderline
    from PySide6.QtCore import QPoint

    box = QPlainTextEdit()
    box.show()
    spellunderline.attach(box, lambda: spelling_on)
    box.setPlainText("teh fox")
    where = []
    monkeypatch.setattr(spellunderline, "show_menu", lambda menu, pos: where.append(pos))
    box.customContextMenuRequested.emit(QPoint(10, 10))
    assert where and where[0] == box.viewport().mapToGlobal(QPoint(10, 10)) and box.viewport().mapToGlobal(QPoint(10, 10)) != box.mapToGlobal(QPoint(10, 10))
    box.close()


def test_the_words_chosen_to_ignore_are_forgotten_when_the_last_window_closes(tmp_path, monkeypatch):
    import app as appmod
    from conftest import noise_image
    from PySide6.QtCore import QRect

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    c = checker("look at the fox")
    monkeypatch.setattr(spellcheck, "_shared", c)
    ctl = appmod.Controller(grab=lambda: (noise_image(100, 80), QRect(0, 0, 100, 80)), use_tray=False, register_keys=False)
    ctl.finish(noise_image(100, 80, seed=2))
    ctl.finish(noise_image(100, 80, seed=3))
    a, b = ctl.editors[0], ctl.editors[1]
    c.ignore("Smythzz")
    a._dirty = False
    a.close()
    assert "smythzz" in c._ignored, "another window is still open: the word is still ignored there"
    b._dirty = False
    b.close()
    assert not c._ignored, "the last window closed: nothing of what was ignored is kept"
    monkeypatch.setattr(spellcheck, "_shared", None)
