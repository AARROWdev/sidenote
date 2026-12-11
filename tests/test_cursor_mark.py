"""The mouse pointer as a mark of its own: an item kind "cursor" that keeps the pointer's picture (a PNG) and where its point is, is drawn above the
picture by the same code as every other mark (so every export has it), can be moved, nudged, copied and deleted, survives undo, the library and the project
file, and never takes the place of a redaction: a redaction destroys the pixels of the picture itself."""
import base64

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtTest import QTest

import archive
import export
import store
from canvas import Canvas
from conftest import noise_image
from document import MAX_CURSORS, Document, Item, cursor_picture, cursor_size, cursor_to_png
from render import bounds, hit, render, touches

PTR_W, PTR_H = 12, 16
HOT = (3, 2)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))


def _close(ed):
    """Closes an editor and lets it be deleted (a later test counts the editors still alive)."""
    from PySide6.QtCore import QCoreApplication, QEvent

    ed._dirty = False
    ed.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


def pointer_picture() -> QImage:
    """A made-up pointer: a different color in each corner, one half see-through column, and clear everywhere else."""
    img = QImage(PTR_W, PTR_H, QImage.Format_ARGB32)
    img.fill(0)
    for x in range(0, 6):
        for y in range(PTR_H):
            img.setPixelColor(x, y, QColor("#ff00ff"))
    for y in range(PTR_H):
        img.setPixelColor(6, y, QColor(0, 128, 255, 128))
    img.setPixelColor(0, 0, QColor("#ff0000"))
    img.setPixelColor(PTR_W - 1, 0, QColor("#00ff00"))
    img.setPixelColor(0, PTR_H - 1, QColor("#0000ff"))
    img.setPixelColor(PTR_W - 1, PTR_H - 1, QColor("#ffff00"))
    return img


def pointer(x=50.0, y=40.0, hot=HOT, **kw) -> Item:
    return Item("cursor", x=x, y=y, png=cursor_to_png(pointer_picture()), hot_x=hot[0], hot_y=hot[1], **kw)


def composite(base: QImage, x, y, hot=HOT, opacity=1.0) -> QImage:
    """What the picture should look like with the pointer on it, drawn here the plain way."""
    out = base.convertToFormat(QImage.Format_ARGB32)
    p = QPainter(out)
    p.setOpacity(opacity)
    p.drawImage(QPoint(round(x - hot[0]), round(y - hot[1])), pointer_picture())
    p.end()
    return out


def doc_with_pointer(w=120, h=90, seed=2, **kw):
    d = Document(noise_image(w, h, seed=seed))
    d.add(pointer(**kw))
    return d


# ---- the picture kept in the mark ----
def test_the_pointers_picture_is_kept_in_the_mark_as_a_png_and_comes_back_exactly():
    png = cursor_to_png(pointer_picture())
    assert cursor_size(png) == (PTR_W, PTR_H)
    assert base64.b64decode(png)[:8] == b"\x89PNG\r\n\x1a\n"
    assert cursor_picture(png) == pointer_picture()


@pytest.mark.parametrize("bad", ["", "not base64!!", base64.b64encode(b"GIF89a-not-a-png-at-all-and-longer-than-24").decode(), 5, None])
def test_what_is_not_a_png_is_not_a_pointer_picture(bad):
    assert cursor_size(bad) is None


def test_a_png_header_with_a_wrong_signature_is_not_a_pointer_picture():
    raw = bytearray(base64.b64decode(cursor_to_png(pointer_picture())))
    assert cursor_size(base64.b64encode(bytes(raw)).decode()) == (PTR_W, PTR_H)
    raw[1] = ord("X")  # (the rest of the header, and the size in it, are fine)
    assert cursor_size(base64.b64encode(bytes(raw)).decode()) is None


def test_at_most_twenty_pointers():
    from document import MAX_CURSORS as limit

    assert limit == 20


def test_a_pointer_picture_over_512_pixels_is_refused_and_the_size_is_read_from_the_header():
    big = QImage(513, 20, QImage.Format_ARGB32)
    big.fill(0x80FF0000)
    assert cursor_to_png(big) == ""
    from PySide6.QtCore import QBuffer, QIODevice

    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    big.save(buf, "PNG")
    assert cursor_size(base64.b64encode(bytes(buf.data())).decode()) is None, "the header says too wide"
    assert cursor_to_png(QImage()) == ""


def test_a_document_refuses_a_pointer_without_a_picture_and_more_than_twenty():
    d = Document(noise_image(50, 50))
    with pytest.raises(ValueError):
        d.add(Item("cursor", x=5, y=5))
    for _ in range(MAX_CURSORS):
        d.add(pointer())
    with pytest.raises(ValueError, match="Too many mouse pointers"):
        d.add(pointer())
    assert sum(1 for i in d.items if i.kind == "cursor") == MAX_CURSORS


# ---- drawing, with real pixels ----
def test_the_pointer_is_drawn_where_its_point_is_with_its_own_pixels_above_the_picture():
    d = doc_with_pointer()
    out = render(d, with_margin=False)
    assert out == composite(d.base, 50, 40)
    r = d.items[0].cursor_rect()
    assert r == QRect(47, 38, PTR_W, PTR_H)
    assert out.pixelColor(47, 38).name() == "#ff0000" and out.pixelColor(58, 38).name() == "#00ff00"
    assert out.pixelColor(47, 53).name() == "#0000ff" and out.pixelColor(58, 53).name() == "#ffff00"
    assert out.pixelColor(80, 80) == d.base.pixelColor(80, 80), "nothing outside the pointer's own pixels changes"
    assert out.pixelColor(60, 45) == d.base.pixelColor(60, 45), "the clear part of the pointer's picture lets the picture through"
    assert d.base == noise_image(120, 90, seed=2), "the picture itself has no pointer in it"


def test_the_see_through_part_of_the_pointer_is_blended_with_what_is_under_it():
    d = Document(QImage(60, 40, QImage.Format_ARGB32))
    d.base.fill(0xFFFFFFFF)
    d.add(pointer(20, 10))
    px = render(d, False).pixelColor(20 - HOT[0] + 6, 10 - HOT[1] + 5)
    assert 120 <= px.red() <= 135 and px.blue() == 255 and 190 <= px.green() <= 195, "half see-through blue over white"


def test_a_pointer_has_no_drop_shadow_even_when_the_mark_says_so():
    a, b = doc_with_pointer(), doc_with_pointer(shadow=True)
    assert render(a, False) == render(b, False)


def test_the_pointers_opacity_is_the_marks_opacity():
    d = Document(QImage(60, 40, QImage.Format_ARGB32))
    d.base.fill(0xFF000000)
    d.add(pointer(20, 10, opacity=0.5))
    got = render(d, False).pixelColor(20 - HOT[0] + 1, 10 - HOT[1] + 1)  # a magenta pixel
    assert abs(got.red() - 128) <= 2 and got.green() == 0 and abs(got.blue() - 128) <= 2


def test_a_pointer_runs_off_the_picture_without_a_trace_outside_it():
    d = Document(noise_image(40, 30))
    d.add(pointer(36, 28))
    out = render(d, False)
    assert out.size() == d.base.size() and out == composite(d.base, 36, 28)


def test_marks_above_the_pointer_cover_it_and_it_covers_the_marks_below_it_in_stacking_order():
    d = Document(QImage(80, 60, QImage.Format_ARGB32))
    d.base.fill(0xFFFFFFFF)
    d.add(Item("highlight", x=10, y=10, x2=70, y2=50, color="#ffd60a"))   # below
    cur = d.add(pointer(40, 30))
    d.add(Item("box", x=20, y=20, x2=60, y2=45, color="#ff0000", width=4, fill="#00ff00"))  # above: a filled box over the pointer's middle
    out = render(d, False)
    assert out.pixelColor(40, 30).name() == "#00ff00", "a mark above the pointer covers it"
    r = cur.cursor_rect()
    assert all(out.pixelColor(x, y).name() == "#00ff00" for x in range(r.x() + 2, r.right() - 1) for y in range(r.y() + 2, r.bottom() - 1)), "the box hides all of it"
    assert d.reorder([cur.id], "front")
    assert render(d, False).pixelColor(40 - HOT[0] + 1, 30 - HOT[1] + 1).name() == "#ff00ff", "brought to the front it is whole again"
    assert d.items[-1].kind == "cursor"


def test_a_pointer_is_not_a_pin_so_it_adds_no_margin_and_no_number():
    d = doc_with_pointer()
    assert d.pins() == [] and render(d, with_margin=True).size() == d.base.size()
    d.add(Item("pin", x=20, y=20, text="note"))
    assert render(d, True).width() > d.base.width() and d.pin_number(d.items[-1].id) == 1


# ---- every way out draws it ----
def _has_pointer(img: QImage, base: QImage, x=50, y=40):
    assert img.pixelColor(x - HOT[0], y - HOT[1]).name() == "#ff0000" and img.pixelColor(x - HOT[0] + 11, y - HOT[1]).name() == "#00ff00"
    assert img.copy(0, 0, base.width(), base.height()) == composite(base, x, y)


def test_png_export_has_the_pointer(tmp_path):
    d = doc_with_pointer()
    p = export.save_png(d, str(tmp_path / "a.png"), with_margin=False)
    _has_pointer(QImage(p), d.base)
    p2 = export.save_image(d, str(tmp_path / "a.jpg"), False, False)
    assert abs(QImage(p2).pixelColor(48, 40).red() - 255) < 40, "a jpeg too (it is drawn before the file is written)"


def test_copy_to_the_clipboard_has_the_pointer():
    d = doc_with_pointer()
    _has_pointer(export.to_clipboard(d, False), d.base)
    on_board = QGuiApplication.clipboard().image()
    if not on_board.isNull():
        _has_pointer(on_board.convertToFormat(QImage.Format_ARGB32), d.base)


def test_the_plain_copy_of_a_new_capture_has_the_pointer_but_no_other_mark():
    d = doc_with_pointer()
    d.add(Item("box", x=5, y=5, x2=30, y2=30, color="#ff0000", width=6, fill="#00ff00"))
    export.copy_capture(d)
    on_board = QGuiApplication.clipboard().image()
    if on_board.isNull():
        pytest.skip("this platform's clipboard keeps no picture")
    _has_pointer(on_board.convertToFormat(QImage.Format_ARGB32), d.base)
    assert on_board.convertToFormat(QImage.Format_ARGB32).pixelColor(10, 10) == d.base.pixelColor(10, 10), "the box is not in the plain copy"
    plain = Document(noise_image(120, 90, seed=2))  # a capture without a pointer is copied exactly as it always was
    export.copy_capture(plain)
    assert QGuiApplication.clipboard().image().convertToFormat(QImage.Format_ARGB32) == plain.base


def test_markdown_export_has_the_pointer(tmp_path):
    d = doc_with_pointer()
    r = export.export_markdown(d, str(tmp_path / "md"))
    _has_pointer(QImage(r["image"]), d.base)


def test_a_guide_has_the_pointer_in_its_picture(tmp_path):
    d = doc_with_pointer()
    r = export.export_guide([d, doc_with_pointer(seed=3)], str(tmp_path / "g"), "How to")
    _has_pointer(QImage(r["images"][0]), d.base)
    assert QImage(r["images"][1]).pixelColor(47, 38).name() == "#ff0000"


def test_putting_the_picture_in_word_hands_over_a_picture_with_the_pointer(monkeypatch, tmp_path):
    from editor import Editor

    d = doc_with_pointer(150, 120)
    ed = Editor(d, settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    seen = []

    def sender(kind, path):
        seen.append(QImage(path))
        return "done"

    monkeypatch.setattr(type(ed), "office_sender", staticmethod(sender))
    try:
        ed.send_to_office("word")
        assert len(seen) == 1
        _has_pointer(seen[0], d.base)
    finally:
        ed._clean_temp()
        _close(ed)


def test_a_batch_export_draws_the_pointer_too(tmp_path):
    d = doc_with_pointer()
    store.save(d)
    out = tmp_path / "batch"
    written, failed = export.export_batch([d.id], str(out), ".png", with_margin=False)
    assert not failed and len(written) == 1
    _has_pointer(QImage(written[0][1]), d.base)


# ---- redaction: the pointer is a mark above the redaction, never a way round it ----
AREA = QRect(30, 20, 50, 40)


@pytest.mark.parametrize("mode", ["block"])
def test_a_pointer_over_a_redaction_is_just_a_mark_above_it_and_the_pixels_below_stay_destroyed(mode, tmp_path):
    original = noise_image(120, 90, seed=2)
    d = Document(original.copy())
    d.add(pointer(50, 40))
    assert d.redact(AREA, mode)
    assert d.base.copy(AREA) != original.copy(AREA), "the picture's own pixels are gone"
    out = render(d, False)
    r = d.items[0].cursor_rect()
    assert out.pixelColor(r.x(), r.y()).name() == "#ff0000", "the pointer is drawn above the redaction (it is a mark, and is not hidden by it)"
    for x in range(AREA.x(), AREA.x() + AREA.width()):
        for y in range(AREA.y(), AREA.y() + AREA.height()):
            if not r.contains(x, y):
                assert out.pixel(x, y) == d.base.pixel(x, y), "everywhere else in the area it is what the redaction left"
                if mode == "block":
                    assert out.pixel(x, y) == 0xFF000000
    # and moving the pointer away shows only what the redaction left: nothing of the original comes back
    d.replace(d.items[0].moved(200, 0))
    moved = render(d, False)
    assert moved.copy(AREA) == d.base.copy(AREA) and moved.copy(AREA) != original.copy(AREA)
    # the saved capture holds the destroyed picture (not the original) and still the pointer as a mark
    store.save(d)
    back = store.load(d.id)
    assert back.base.copy(AREA) == d.base.copy(AREA) and [i.kind for i in back.items] == ["cursor"]
    p = export.save_png(d, str(tmp_path / "x.png"), False)
    assert QImage(p).copy(AREA) == d.base.copy(AREA)


def test_the_pointer_does_not_hold_back_the_seal_or_the_gate():
    d = Document(noise_image(100, 80, seed=4))
    d.add(pointer(20, 20))
    d.redact(QRect(0, 0, 100, 80))
    d.add(pointer(60, 40))
    assert not d.is_sealed()
    export.to_clipboard(d, False)  # (every way out seals first)
    assert d.is_sealed()
    d.undo()  # takes the second pointer out; the redaction cannot be undone
    assert [i.kind for i in d.items] == ["cursor"] and d.base.pixel(5, 5) == 0xFF000000
    d.undo()
    d.undo()
    assert d.base.pixel(5, 5) == 0xFF000000, "undo cannot go back before the redaction"


# ---- undo and redo ----
def test_adding_deleting_and_moving_a_pointer_can_be_undone_and_redone():
    d = Document(noise_image(100, 80))
    it = d.add(pointer(30, 30))
    assert len(d.items) == 1
    d.undo()
    assert d.items == []
    d.redo()
    assert d.items[0].png == it.png and (d.items[0].x, d.items[0].y, d.items[0].hot_x, d.items[0].hot_y) == (30, 30, 3, 2)
    d.replace(d.items[0].moved(10, 5))
    assert (d.items[0].x, d.items[0].y) == (40, 35)
    d.undo()
    assert (d.items[0].x, d.items[0].y) == (30, 30)
    d.redo()
    assert (d.items[0].x, d.items[0].y) == (40, 35)
    d.remove(d.items[0].id)
    assert d.items == []
    d.undo()
    assert len(d.items) == 1 and d.items[0].png == it.png
    assert render(d, False) == composite(d.base, 40, 35)


# ---- the library and the project file ----
def test_a_pointer_survives_the_library_with_its_picture_and_its_point():
    d = doc_with_pointer()
    store.save(d)
    back = store.load(d.id)
    assert back.items == d.items and back.items[0].png == d.items[0].png
    assert (back.items[0].hot_x, back.items[0].hot_y) == HOT
    assert render(back, False) == render(d, False)
    assert back.base == d.base, "and the picture still has no pointer burned in"


def test_a_pointer_survives_a_project_file(tmp_path):
    d = doc_with_pointer()
    d.add(Item("pin", x=10, y=10, text="note"))
    path = archive.save_project(d, str(tmp_path / "p.sidenote"))
    back, err = archive.load_project(path)
    assert err == "" and back is not None
    assert [i.kind for i in back.items] == ["cursor", "pin"]
    assert back.items[0].png == d.items[0].png and (back.items[0].x, back.items[0].y, back.items[0].hot_x, back.items[0].hot_y) == (50, 40, 3, 2)
    assert render(back, False) == render(d, False)


def test_a_backup_restores_the_pointer_too(tmp_path):
    d = doc_with_pointer()
    store.save(d)
    n, bad = archive.write_backup(str(tmp_path / "b.zip"))
    assert n >= 1 and not bad
    store.delete(d.id)
    assert store.load(d.id) is None
    archive.restore_backup(str(tmp_path / "b.zip"))
    back = store.load(d.id)
    assert back.items[0].png == d.items[0].png and render(back, False) == render(d, False)


def test_a_mark_that_is_not_a_pointer_is_written_exactly_as_it_always_was():
    d = Document(noise_image(50, 50))
    d.add(Item("pin", x=5, y=5, text="x"))
    d.add(Item("box", x=1, y=1, x2=9, y2=9))
    d.add(pointer())
    items = d.to_dict()["items"]
    assert all("png" not in i and "hot_x" not in i for i in items[:2])
    assert items[2]["png"] and items[2]["hot_x"] == 3 and items[2]["hot_y"] == 2


def test_an_older_sidenote_that_does_not_know_the_pointer_drops_it_and_keeps_the_rest(monkeypatch):
    d = Document(noise_image(60, 40))
    d.add(Item("pin", x=5, y=5, text="x"))
    d.add(pointer())
    d.add(Item("box", x=1, y=1, x2=9, y2=9))
    saved = d.to_dict()
    monkeypatch.setattr(Item, "KINDS", tuple(k for k in Item.KINDS if k != "cursor"))  # (what the older program reads)
    older = Document.from_dict(saved, d.base)
    assert [i.kind for i in older.items] == ["pin", "box"]


def test_a_damaged_saved_pointer_is_left_out_not_trusted():
    d = Document(noise_image(60, 40))
    base = d.to_dict()
    ok = {"kind": "cursor", "x": 10, "y": 10, "png": cursor_to_png(pointer_picture()), "hot_x": 3, "hot_y": 2}
    cases = [dict(ok, png=""), dict(ok, png="AAAA"), dict(ok, png=5), dict(ok, x=float("nan")), {k: v for k, v in ok.items() if k != "png"}]
    base["items"] = [ok] + cases
    got = Document.from_dict(base, d.base)
    assert len(got.items) == 1 and got.items[0].png == ok["png"]
    far = Document.from_dict(dict(base, items=[dict(ok, hot_x=500, hot_y=-9)]), d.base)
    assert (far.items[0].hot_x, far.items[0].hot_y) == (PTR_W, 0), "the point is kept inside its own picture"
    many = Document.from_dict(dict(base, items=[ok] * (MAX_CURSORS + 5)), d.base)
    assert len(many.items) == MAX_CURSORS
    other = Document.from_dict(dict(base, items=[dict(ok, kind="pin", text="n")]), d.base)
    assert other.items[0].png == "", "only a pointer carries a picture"


# ---- editing it like any other mark ----
@pytest.fixture
def cv():
    c = Canvas(Document(noise_image(400, 300, seed=6)))
    c.resize(500, 400)
    c.show()
    yield c
    c.close()


def P(x, y):
    return QPointF(x, y)


def test_a_click_on_the_pointer_chooses_it_and_a_drag_moves_it_with_no_tool(cv):
    cv.doc.add(pointer(100, 100))
    it = cv.doc.items[0]
    assert cv.tool == "select"
    cv.press(P(100, 100)); cv.release(P(100, 100))
    assert cv.selected == it.id
    cv.press(P(100, 100)); cv.move(P(130, 120)); cv.release(P(130, 120))
    assert (cv.doc.items[0].x, cv.doc.items[0].y) == (130, 120)
    assert (cv.doc.items[0].hot_x, cv.doc.items[0].hot_y) == HOT and cv.doc.items[0].png == it.png
    assert cv.doc.items[0].cursor_rect() == QRect(127, 118, PTR_W, PTR_H)
    cv.doc.undo()
    assert (cv.doc.items[0].x, cv.doc.items[0].y) == (100, 100), "the whole drag is one step to undo"


def test_a_click_beside_the_pointer_misses_it_and_a_click_a_pixel_off_its_edge_hits_it(cv):
    cv.doc.add(pointer(100, 100))
    it = cv.doc.items[0]
    r = it.cursor_rect()
    assert bounds(it, 1.0) == QRectF(r)
    assert hit(it, P(r.x() + 2, r.y() + 2), 1.0) and hit(it, P(r.x() - 2, r.y() + 2), 1.0)
    assert not hit(it, P(r.x() - 20, r.y()), 1.0) and not hit(it, P(r.right() + 20, r.bottom()), 1.0)
    cv.press(P(300, 250)); cv.release(P(300, 250))
    assert cv.selected == ""


def test_a_band_dragged_over_the_pointer_chooses_it(cv):
    cv.doc.add(pointer(100, 100))
    cv.press(P(80, 80)); cv.move(P(130, 130)); cv.release(P(130, 130))
    assert cv.selected == cv.doc.items[0].id
    assert touches(cv.doc.items[0], QRectF(90, 90, 20, 20), 1.0) and not touches(cv.doc.items[0], QRectF(200, 200, 20, 20), 1.0)


def test_delete_removes_the_pointer_and_undo_brings_it_back(cv):
    cv.doc.add(pointer(100, 100))
    cv._select(cv.doc.items[0].id, chosen=True)
    QTest.keyClick(cv, Qt.Key_Delete)
    assert cv.doc.items == []
    cv.doc.undo()
    assert len(cv.doc.items) == 1


def test_the_arrow_keys_nudge_the_pointer_one_pixel_and_shift_ten_and_a_run_is_one_undo_step(cv):
    cv.doc.add(pointer(100, 100))
    cv._select(cv.doc.items[0].id)
    depth = len(cv.doc._undo)
    for key in (Qt.Key_Right, Qt.Key_Right, Qt.Key_Down):
        QTest.keyClick(cv, key)
    assert (cv.doc.items[0].x, cv.doc.items[0].y) == (102, 101)
    QTest.keyClick(cv, Qt.Key_Left, Qt.ShiftModifier)
    QTest.keyClick(cv, Qt.Key_Up, Qt.ShiftModifier)
    assert (cv.doc.items[0].x, cv.doc.items[0].y) == (92, 91)
    assert len(cv.doc._undo) == depth + 1, "one step for the whole run"
    cv.doc.undo()
    assert (cv.doc.items[0].x, cv.doc.items[0].y) == (100, 100)


def test_the_arrow_keys_do_not_move_a_mark_that_is_being_dragged(cv):
    cv.doc.add(pointer(100, 100))
    cv.press(P(100, 100)); cv.move(P(110, 100))
    assert cv.nudge(5, 0) is False and cv.doc.items[0].x == 110
    cv.release(P(110, 100))


def test_the_arrow_keys_do_nothing_when_nothing_is_chosen_and_after_other_edits_start_a_new_step(cv):
    cv.doc.add(pointer(100, 100))
    cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    box = cv.doc.items[1]
    assert cv.nudge(1, 0) is False
    cv._select(box.id)
    assert cv.nudge(3, 4) and (cv.doc.items[1].x, cv.doc.items[1].x2) == (13, 63)
    cv._select(cv.doc.items[0].id)
    assert cv.nudge(1, 0)
    depth = len(cv.doc._undo)
    cv.doc.add(Item("pin", x=5, y=5))
    assert cv.nudge(1, 0) and len(cv.doc._undo) == depth + 2, "a nudge after another change is a step of its own"


def test_duplicate_copy_and_paste_make_pointers_with_their_picture_and_new_ids(cv):
    cv.doc.add(pointer(100, 100))
    cv._select(cv.doc.items[0].id)
    assert cv.duplicate() == 1
    a, b = cv.doc.items
    assert a.id != b.id and a.png == b.png and (b.hot_x, b.hot_y) == HOT and (b.x, b.y) == (114, 114)
    assert cv.copy_objects() == 1
    other = Canvas(Document(noise_image(200, 150)))
    other.resize(300, 200)
    other.show()
    try:
        assert other.paste_objects() == 1
        assert other.doc.items[0].kind == "cursor" and other.doc.items[0].png == a.png
        assert render(other.doc, False) != other.doc.base
    finally:
        other.close()


def test_pasting_more_pointers_than_allowed_says_so_and_adds_none(cv):
    for _ in range(MAX_CURSORS):
        cv.doc.add(pointer())
    cv._select(cv.doc.items[0].id)
    said = []
    cv.message.connect(said.append)
    assert cv.duplicate() == 0 and len(cv.doc.items) == MAX_CURSORS and said and "Too many mouse pointers" in said[0]


def test_only_how_solid_the_pointer_is_can_be_restyled(cv):
    cv.doc.add(pointer(100, 100))
    cv._select(cv.doc.items[0].id)
    for key, value in (("color", "#00ff00"), ("width", 9.0), ("shadow", True), ("fill", True), ("dash", "dot")):
        cv.set_style(key, value)
    original = pointer()
    it = cv.doc.items[0]
    assert (it.color, it.width, it.shadow, it.fill, it.dash) == (original.color, original.width, original.shadow, original.fill, original.dash)
    cv.set_style("opacity", 0.4)
    assert cv.doc.items[0].opacity == 0.4


def test_the_editor_shows_the_chosen_pointers_opacity_and_it_is_moved_and_removed_there_like_any_mark(tmp_path):
    from editor import Editor

    d = Document(noise_image(300, 200, seed=8))
    d.add(pointer(100, 100, opacity=0.6))
    ed = Editor(d, settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    ed.show()
    try:
        ed.canvas.press(P(100, 100)); ed.canvas.release(P(100, 100))
        assert ed.canvas.selected == d.items[0].id and ed.opacity.value() == 60
        ed.canvas.press(P(100, 100)); ed.canvas.move(P(120, 105)); ed.canvas.release(P(120, 105))
        assert (d.items[0].x, d.items[0].y) == (120, 105)
        ed.canvas.delete_selected()
        assert d.items == []
        ed.undo()
        assert len(ed.canvas.doc.items) == 1
    finally:
        _close(ed)


# ---- the picture changes under it ----
def test_a_crop_keeps_a_pointer_that_is_partly_on_the_new_picture_and_drops_one_that_is_not():
    d = Document(noise_image(200, 100, seed=9))
    d.add(pointer(100, 50))
    d.crop(QRect(100, 0, 100, 100))  # the pointer's point is at the new left edge: its picture is half off
    assert len(d.items) == 1 and (d.items[0].x, d.items[0].y) == (0, 50) and d.items[0].cursor_rect().x() == -3
    d2 = Document(noise_image(200, 100, seed=9))
    d2.add(pointer(100, 50))
    assert d2.crop(QRect(150, 0, 50, 100)) == 1 and d2.items == []
    d3 = Document(noise_image(200, 100, seed=9))
    d3.add(pointer(98, 50))  # its point is just left of the new picture, its picture reaches 9 pixels into it
    assert d3.crop(QRect(100, 0, 100, 100)) == 0 and len(d3.items) == 1 and d3.items[0].x == -2


def test_turning_flipping_and_resizing_move_the_pointers_point_and_keep_its_picture_upright_and_whole():
    d = Document(noise_image(100, 60, seed=10))
    d.add(pointer(20, 10))
    d.rotate(90)
    it = d.items[0]
    assert (it.x, it.y) == (50, 20) and it.cursor_rect().size() == QRect(0, 0, PTR_W, PTR_H).size() and cursor_picture(it.png) == pointer_picture()
    d.flip(True)
    assert d.items[0].x == 10 and d.items[0].y == 20
    d.resize(30, 30)  # the picture is 60 x 100 now: half as wide, 30 % as tall
    assert (d.items[0].x, d.items[0].y) == (5, 6) and d.items[0].cursor_rect().size() == QRect(0, 0, PTR_W, PTR_H).size(), "the pointer is not enlarged or shrunk with the picture"


def test_cutting_out_a_strip_takes_a_pointer_whose_point_is_in_it_and_moves_the_others():
    d = Document(noise_image(100, 60, seed=11))
    d.add(pointer(20, 30))
    d.add(pointer(80, 30))
    assert d.cut_strip(True, 10, 40) == 1
    assert len(d.items) == 1 and d.items[0].x == 50


def big_pointer(seed) -> Item:
    img = noise_image(512, 512, seed=seed)  # (noise does not compress: about 1.2 million characters)
    return Item("cursor", x=50, y=40, png=cursor_to_png(img), hot_x=0, hot_y=0)


def test_all_the_pointers_of_one_picture_together_are_kept_well_under_what_a_saved_document_may_be():
    from document import MAX_CURSOR_TOTAL

    assert MAX_CURSOR_TOTAL * 2 < store.MAX_JSON
    d = Document(noise_image(120, 90, seed=3))
    d.add(big_pointer(1))
    d.add(big_pointer(2))
    with pytest.raises(ValueError, match="as big as they may be"):
        d.add(big_pointer(3))
    assert len([i for i in d.items if i.kind == "cursor"]) == 2
    d.add(pointer())  # a real pointer is small: it still fits beside them
    assert len(d.items) == 3
    assert len(d.dumps()) < store.MAX_JSON


def test_a_saved_document_with_too_many_big_pointers_is_loaded_without_the_ones_over_the_total(tmp_path):
    d = Document(noise_image(120, 90, seed=3))
    d.add(big_pointer(1))
    d.add(big_pointer(2))
    data = d.to_dict()
    data["items"] = data["items"] + [dict(data["items"][0], id="x1"), dict(data["items"][0], id="x2"), dict(data["items"][1], id="x3")]
    back = Document.from_dict(data, d.base)
    assert len([i for i in back.items if i.kind == "cursor"]) == 2


def test_pasted_pointers_are_held_to_the_same_total(cv):
    cv.doc.add(big_pointer(1))
    cv.doc.add(big_pointer(2))
    cv._select(cv.doc.items[0].id)
    before = len(cv.doc.items)
    assert cv.duplicate() == 0 and len(cv.doc.items) == before, "a copy that would pass the total is refused with a sentence, not made"


def test_the_arrow_keys_never_push_a_mark_wholly_off_the_picture(cv):
    cv.doc.add(pointer(100, 100))
    cv.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    for n in (0, 1):
        cv._select(cv.doc.items[n].id)
        for _ in range(60):
            QTest.keyClick(cv, Qt.Key_Left, Qt.ShiftModifier)
        for _ in range(60):
            QTest.keyClick(cv, Qt.Key_Up, Qt.ShiftModifier)
    from document import _touches

    assert all(_touches(i, 400, 300) for i in cv.doc.items), "some of each stays where it can be clicked"
    cv._select(cv.doc.items[0].id)
    QTest.keyClick(cv, Qt.Key_Right, Qt.ShiftModifier)
    assert cv.doc.items[0].x > cv.doc.items[0].cursor_rect().width() * -1 and cv.doc.items[0].x >= -50, "and it can be moved back"


def test_a_mark_that_is_already_wholly_off_the_picture_can_be_moved_back_onto_it(cv):
    cv.doc.add(Item("box", x=-300, y=10, x2=-250, y2=60))
    cv._select(cv.doc.items[0].id)
    QTest.keyClick(cv, Qt.Key_Right, Qt.ShiftModifier)
    assert cv.doc.items[0].x == -290


def test_a_group_of_marks_stops_at_the_edge_together_and_a_nudge_that_moves_nothing_is_no_undo_step(cv):
    cv.doc.add(Item("box", x=2, y=100, x2=40, y2=140))
    cv.doc.add(Item("box", x=200, y=100, x2=240, y2=140))
    cv._select_many([i.id for i in cv.doc.items])
    for _ in range(200):
        cv.nudge(-10, 0)
    a, b = cv.doc.items
    assert b.x - a.x == 198 and a.x2 >= 0, "the one that would leave stopped them both: their places among themselves are kept"
    depth = len(cv.doc._undo)
    assert cv.nudge(-10, 0) is True and len(cv.doc._undo) == depth, "a nudge that moves nothing adds no step to undo"

