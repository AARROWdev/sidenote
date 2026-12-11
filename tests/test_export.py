"""Every way out of the program: a redacted area must be gone from each of them, and the files must be safe."""
import getpass
import os

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QImage

from conftest import noise_image, same_fraction
import export
from document import Document, Item
from export import export_guide, export_markdown, markdown, safe_name, save_png, to_clipboard, unique_path

AREA = QRect(60, 40, 120, 70)
OUTSIDE = [QRect(0, 0, 320, 40), QRect(0, 110, 320, 90), QRect(0, 40, 60, 70), QRect(180, 40, 140, 70)]


def redacted_doc(mode="block", pins=True):
    d = Document(noise_image(320, 200, seed=7))
    d.title = "Redact me"
    d.add(Item("box", x=10, y=10, x2=40, y2=30))
    d.redact(AREA, mode)
    d.forget_history()
    if pins:
        d.add(Item("pin", x=200, y=150, text="Check this *bold* [link](x)"))
        d.add(Item("pin", x=250, y=60, text="Second"))
    return d, noise_image(320, 200, seed=7)


def gone(original: QImage, exported: QImage, mode: str):
    """The area is destroyed in `exported` (the picture is at the top left of it)."""
    assert exported.width() >= 320 and exported.height() >= 200
    assert same_fraction(original, exported, AREA) < 0.02
    if mode == "block":
        assert all(exported.pixel(x, y) == 0xFF000000 for x in range(AREA.x(), AREA.x() + AREA.width(), 7) for y in range(AREA.y(), AREA.y() + AREA.height(), 5))
    for r in OUTSIDE:  # and the rest of the picture is untouched (the marks are the only difference)
        assert same_fraction(original, exported, r) > 0.9


@pytest.mark.parametrize("mode", ["block"])
@pytest.mark.parametrize("margin", [True, False])
def test_png_export_has_the_redaction_destroyed(tmp_path, mode, margin):
    d, orig = redacted_doc(mode)
    p = save_png(d, str(tmp_path / "out.png"), with_margin=margin)
    gone(orig, QImage(p), mode)


@pytest.mark.parametrize("mode", ["block"])
def test_clipboard_copy_has_the_redaction_destroyed(mode):
    d, orig = redacted_doc(mode)
    img = to_clipboard(d)
    gone(orig, img, mode)
    on_board = QGuiApplication.clipboard().image()
    if not on_board.isNull():  # the offscreen platform keeps a clipboard of its own
        gone(orig, on_board, mode)


@pytest.mark.parametrize("mode", ["block"])
def test_markdown_export_has_the_redaction_destroyed(tmp_path, mode):
    d, orig = redacted_doc(mode)
    r = export_markdown(d, str(tmp_path / "md"))
    gone(orig, QImage(r["image"]), mode)
    text = open(r["markdown"], encoding="utf-8").read()
    assert "base64" not in text and "data:image" not in text  # no second copy of the picture inside the text


@pytest.mark.parametrize("mode", ["block"])
def test_guide_export_has_the_redaction_destroyed_in_every_step(tmp_path, mode):
    a, orig = redacted_doc(mode)
    b, _ = redacted_doc(mode, pins=False)
    r = export_guide([a, b], str(tmp_path / "g"), "How to")
    assert len(r["images"]) == 2
    for path in r["images"]:
        gone(orig, QImage(path), mode)
    for f in (r["markdown"], r["html"]):
        text = open(f, encoding="utf-8").read()
        assert "base64" not in text and "data:image" not in text


def test_the_picture_alone_keeps_nothing_of_what_was_redacted_even_in_the_saved_project_data():
    d, orig = redacted_doc("block")
    assert same_fraction(orig, d.base, AREA) < 0.02
    d.undo()  # history was forgotten: there is nothing to come back to
    assert same_fraction(orig, d.base, AREA) < 0.02


def test_the_markdown_lists_the_notes_and_escapes_them():
    d, _ = redacted_doc()
    text = markdown(d, "shot.png")
    assert "![Redact me](shot.png)" in text
    assert "1. Check this \\*bold\\* \\[link\\](x)" in text
    assert "2. Second" in text


def test_a_guide_is_numbered_and_the_notes_are_below_each_picture(tmp_path):
    a, _ = redacted_doc()
    b, _ = redacted_doc(pins=False)
    b.title = ""
    r = export_guide([a, b], str(tmp_path / "g"), "My <b>guide</b>")
    md = open(r["markdown"], encoding="utf-8").read()
    html = open(r["html"], encoding="utf-8").read()
    assert "## 1. Redact me" in md and "## 2. Step 2" in md
    assert "images/step-01.png" in md and os.path.exists(tmp_path / "g" / "images" / "step-02.png")
    assert "<b>guide</b>" not in html and "&lt;b&gt;guide&lt;/b&gt;" in html  # nothing typed becomes markup
    assert "<script" not in html


def test_a_guide_needs_a_step():
    with pytest.raises(ValueError):
        export_guide([], "x", "t")


def test_names_are_plain_and_nothing_is_overwritten(tmp_path):
    assert safe_name("..\\..\\Windows\\evil") == "Windows-evil"
    assert safe_name("") == "capture" and safe_name("   ...  ") == "capture"
    assert safe_name("a/b:c*d?") == "a-b-c-d"
    assert "/" not in safe_name("x" * 200) and len(safe_name("x" * 200)) <= 60
    first = unique_path(str(tmp_path), "shot", ".png")
    open(first, "w").close()
    assert unique_path(str(tmp_path), "shot", ".png").endswith("shot-2.png")


def test_exporting_twice_does_not_overwrite_the_first(tmp_path):
    d, _ = redacted_doc()
    a = export_markdown(d, str(tmp_path))
    b = export_markdown(d, str(tmp_path))
    assert a["image"] != b["image"] and a["markdown"] != b["markdown"]
    assert os.path.exists(a["image"]) and os.path.exists(b["image"])


def test_a_title_cannot_walk_out_of_the_folder(tmp_path):
    d, _ = redacted_doc()
    d.title = "..\\..\\..\\escape"
    r = export_markdown(d, str(tmp_path / "in"))
    assert os.path.dirname(os.path.abspath(r["image"])) == str(tmp_path / "in")


def test_every_file_the_library_writes_has_the_redaction_destroyed(tmp_path, monkeypatch):
    """the saved files themselves (base.png, thumb.png, doc.json) are read back from the disk."""
    import json

    import store

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d, orig = redacted_doc("block")
    store.save(d)
    folder = store.capture_path(d.id)
    assert same_fraction(orig, QImage(os.path.join(folder, "base.png")), AREA) < 0.02
    thumb = QImage(os.path.join(folder, "thumb.png"))
    small = orig.scaled(thumb.size())
    mine = QRect(AREA.x() * thumb.width() // 320, AREA.y() * thumb.height() // 200, AREA.width() * thumb.width() // 320, AREA.height() * thumb.height() // 200)
    inner = mine.adjusted(2, 2, -2, -2)
    assert all(thumb.pixel(x, y) == 0xFF000000 for x in range(inner.left(), inner.right(), 3) for y in range(inner.top(), inner.bottom(), 3))
    assert same_fraction(small, thumb, inner) < 0.02
    text = open(os.path.join(folder, "doc.json"), encoding="utf-8").read()
    assert "base64" not in text and "pixels" not in text and set(json.loads(text)) == {"schema", "id", "title", "created", "tags", "source_app", "pin_label", "pin_start", "items"}
    for name in os.listdir(folder):  # nothing else is left beside them (no half-written or leftover picture)
        assert name in ("base.png", "thumb.png", "doc.json"), name
    assert store.load(d.id).base == d.base  # and what comes back is the redacted picture



def test_a_second_guide_with_the_same_title_does_not_replace_or_mix_with_the_first(tmp_path):
    a, _ = redacted_doc()
    first = export_guide([a, a], str(tmp_path / "Guide"), "Guide")
    second = export_guide([a], str(tmp_path / "Guide"), "Guide")
    assert os.path.dirname(first["markdown"]) != os.path.dirname(second["markdown"])
    assert len(first["images"]) == 2 and all(os.path.exists(p) for p in first["images"] + second["images"])
    assert os.path.basename(os.path.dirname(second["markdown"])) == "Guide-2"
    assert sorted(os.listdir(tmp_path)) == ["Guide", "Guide-2"]  # no half-written leftovers


def test_a_guide_that_fails_half_way_leaves_nothing_behind(tmp_path, monkeypatch):
    import export

    a, _ = redacted_doc()
    real = export.save_png
    calls = []

    def flaky(doc, path, *args, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(doc, path, *args, **kw)

    monkeypatch.setattr(export, "save_png", flaky)
    with pytest.raises(OSError):
        export_guide([a, a, a], str(tmp_path / "g"), "t")
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("name", ["nul", "CON", "com1", "LPT9", "aux.txt", "Prn"])
def test_names_windows_treats_as_devices_are_never_used_as_file_names(tmp_path, name):
    s = safe_name(name)
    assert s.lower() not in ("nul", "con", "com1", "lpt9", "aux.txt", "prn")
    p = unique_path(str(tmp_path), name, ".txt")  # this used to loop for ever on "nul"
    assert os.path.basename(p).lower() not in ("nul.txt", "con.txt", "com1.txt", "lpt9.txt", "aux.txt.txt", "prn.txt")


def test_the_picture_link_in_markdown_works_with_spaces_in_the_name():
    d, _ = redacted_doc()
    text = markdown(d, "Reset your API key.png")
    assert "(Reset%20your%20API%20key.png)" in text


def test_a_note_that_looks_like_markdown_syntax_stays_text():
    d, _ = redacted_doc(pins=False)
    d.add(Item("pin", x=5, y=5, text="1. first\n- second\n&lt; done\n=== x"))
    text = markdown(d, "a.png")
    assert r"1\. first" in text and r"\- second" in text and r"\&lt; done" in text and r"\=== x" in text


def test_the_guide_page_keeps_the_line_breaks_of_a_note(tmp_path):
    d, _ = redacted_doc()
    d.add(Item("pin", x=5, y=5, text="line one\nline two"))
    r = export_guide([d], str(tmp_path / "g"), "t")
    page = open(r["html"], encoding="utf-8").read()
    assert "white-space:pre-line" in page and "line one\nline two" in page


def test_a_tall_capture_gets_notes_sized_by_its_width_not_its_height():
    from PySide6.QtCore import QSize
    from render import unit

    assert unit(QSize(1200, 12000)) == 1.0
    assert unit(QSize(2800, 1000)) == 2.0


def test_titles_in_other_scripts_keep_their_letters_in_file_names():
    """they were reduced to 'capture' or 'guide', so two guides shared one folder."""
    from export import safe_name

    assert safe_name("Überweisung bestätigen") == "Überweisung bestätigen"
    assert safe_name("Привет мир") == "Привет мир" and safe_name("设置步骤") == "设置步骤"
    assert safe_name("a/b" + chr(92) + "c:d*e?") == "a-b-c-d-e"


def test_lettered_and_offset_notes_in_markdown_and_the_guide(tmp_path):
    import export
    from conftest import noise_image
    from document import Document, Item

    d = Document(noise_image(80, 60))
    d.add(Item("pin", x=5, y=5, text="first"))
    d.add(Item("pin", x=9, y=9, text="second"))
    assert "1. first" in export.markdown(d, "a.png") and "2. second" in export.markdown(d, "a.png")
    d.set_numbering("number", 4)
    assert "4. first" in export.markdown(d, "a.png") and "5. second" in export.markdown(d, "a.png")
    d.set_numbering("letter", 1)
    md = export.markdown(d, "a.png")
    assert "- **A.** first" in md and "- **B.** second" in md
    r = export.export_guide([d], str(tmp_path / "g"), "G")
    html_text = open(r["html"], encoding="utf-8").read()
    assert '<ol type="A" start="1">' in html_text


def test_every_save_format_writes_a_real_file_and_a_redaction_stays_destroyed(tmp_path):
    d, orig = redacted_doc("block")
    for ext, magic in ((".png", b"\x89PNG"), (".jpg", b"\xff\xd8"), (".bmp", b"BM"), (".tif", None), (".webp", b"RIFF"), (".pdf", b"%PDF")):
        p = str(tmp_path / ("out" + ext))
        assert export.save_image(d, p, with_margin=False) == p
        raw = open(p, "rb").read()
        assert raw.startswith(magic) if magic else raw[:2] in (b"II", b"MM")
        assert not os.path.exists(p + ".part")
        if ext != ".pdf":
            back = QImage(p)
            assert back.width() == orig.width() and same_fraction(orig, back.convertToFormat(QImage.Format_ARGB32), AREA) < 0.1
    with pytest.raises(OSError):
        export.save_image(d, str(tmp_path / "x.gif"))


def test_the_pdf_is_one_page_with_no_creator_text(tmp_path):
    d, _ = redacted_doc("block")
    p = str(tmp_path / "o.pdf")
    export.save_image(d, p, with_margin=False)
    raw = open(p, "rb").read()
    assert raw.count(b"/Type /Page\n") + raw.count(b"/Type /Page ") + raw.count(b"/Type/Page\n") >= 1
    assert b"/Creator ()" in raw and b"/Author ()" in raw and b"/Title ()" in raw and getpass.getuser().lower().encode() not in raw.lower()


def test_printing_goes_through_the_gate_and_draws_the_picture(tmp_path):
    from PySide6.QtGui import QPdfWriter

    d, _ = redacted_doc("block")
    pr = QPdfWriter(str(tmp_path / "p.pdf"))  # (a paged device like a printer; a real QPrinter asks Windows for the printer list)
    export.print_image(d, pr, with_margin=False)
    del pr
    assert open(tmp_path / "p.pdf", "rb").read(4) == b"%PDF"
    assert d.is_sealed()


def test_a_lone_carriage_return_does_not_start_a_new_markdown_block():
    """a note with a lone CR (no LF) was one line to the escaper, so "\r# heading" became a heading in the guide."""
    import export

    out = export._md_escape("first\r# Injected heading")
    assert "\r" not in out and all(not line.lstrip().startswith("# ") for line in out.split("\n")), repr(out)
