import json
import os

import pytest

import store
from conftest import noise_image
from document import Document, Item


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SNAPJOT_DATA", str(tmp_path / "home"))
    return tmp_path / "home"


def make(title="One"):
    d = Document(noise_image(80, 60))
    d.title = title
    d.add(Item("pin", x=5, y=5, text="note"))
    return d


def test_a_capture_is_saved_whole_and_comes_back_the_same():
    d = make()
    folder = store.save(d)
    assert sorted(os.listdir(folder)) == ["base.png", "doc.json", "thumb.png"]
    back = store.load(d.id)
    assert back.title == "One" and back.base == d.base and [i.text for i in back.items] == ["note"]


def test_a_redacted_capture_is_saved_redacted():
    from PySide6.QtCore import QRect

    d = make()
    d.redact(QRect(0, 0, 40, 30))
    store.save(d)
    back = store.load(d.id)
    assert back.base.pixel(5, 5) == 0xFF000000
    assert b"base64" not in open(os.path.join(store.capture_path(d.id), "doc.json"), "rb").read()


def test_the_list_is_newest_first_and_skips_damaged_folders():
    a, b = make("old"), make("new")
    a.created, b.created = 100.0, 200.0
    store.save(a)
    store.save(b)
    os.makedirs(os.path.join(store.captures_dir(), "0123456789ab"))  # empty folder
    bad = os.path.join(store.captures_dir(), "aaaaaaaaaaaa")
    os.makedirs(bad)
    open(os.path.join(bad, "doc.json"), "w").write("{ not json")
    os.makedirs(os.path.join(store.captures_dir(), "not-an-id"))
    assert [e["title"] for e in store.entries()] == ["new", "old"]


def test_loading_something_missing_or_broken_gives_nothing_and_no_error():
    assert store.load("0123456789ab") is None
    d = make()
    store.save(d)
    open(os.path.join(store.capture_path(d.id), "base.png"), "wb").write(b"not a png")
    assert store.load(d.id) is None


def test_an_id_that_is_not_one_of_ours_never_becomes_a_path():
    for bad in ("..", "../x", "..\\x", "a" * 11, "ABCDEF012345", "0123456789ab/..", ""):
        with pytest.raises(ValueError):
            store.capture_path(bad)
        assert store.load(bad) is None


def test_deleting_removes_the_capture_and_only_that():
    a, b = make("a"), make("b")
    store.save(a)
    store.save(b)
    assert store.delete(a.id) and not os.path.exists(store.capture_path(a.id))
    assert os.path.exists(store.capture_path(b.id))
    assert not store.delete(a.id)


def test_a_link_in_place_of_a_capture_folder_is_unlinked_not_followed(tmp_path):
    target = tmp_path / "precious"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    os.makedirs(store.captures_dir())
    link = store.capture_path("abcdefabcdef")
    try:
        import subprocess

        r = subprocess.run(["cmd", "/c", "mklink", "/J", link, str(target)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("cannot make a junction here")
    except OSError:
        pytest.skip("cannot make a junction here")
    store.delete("abcdefabcdef")
    assert (target / "keep.txt").exists()


def test_a_saved_file_is_never_left_half_written(monkeypatch):
    d = make()
    store.save(d)
    first = open(os.path.join(store.capture_path(d.id), "doc.json"), "rb").read()
    d.title = "two"
    real_replace = os.replace

    def boom(src, dst):
        if str(dst).endswith("doc.json"):
            raise OSError("disk full")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.save(d)
    assert open(os.path.join(store.capture_path(d.id), "doc.json"), "rb").read() == first


def test_settings_default_and_round_trip():
    assert store.load_settings() == store.DEFAULT_SETTINGS
    s = store.load_settings()
    s["hotkeys"]["region"] = "Ctrl+Alt+R"
    s["delay_seconds"] = 3
    store.save_settings(s)
    assert store.load_settings()["hotkeys"]["region"] == "Ctrl+Alt+R" and store.load_settings()["delay_seconds"] == 3


def test_settings_that_were_edited_wrongly_fall_back_per_item(home):
    os.makedirs(home)
    (home / "settings.json").write_text(json.dumps({
        "hotkeys": {"region": 5, "screen": "Ctrl+Alt+Q", "evil": "x"},
        "delay_seconds": 9999,
        "pin_color": "red; drop",
        "dark_margin": "yes",
        "save_folder": "x" * 1000,
        "unknown": 1,
    }))
    s = store.load_settings()
    assert s["hotkeys"]["region"] == store.DEFAULT_SETTINGS["hotkeys"]["region"]
    assert s["hotkeys"]["screen"] == "Ctrl+Alt+Q" and "evil" not in s["hotkeys"]
    assert s["delay_seconds"] == 30 and s["pin_color"] == "#ff3b30" and s["dark_margin"] is False and s["save_folder"] == "" and "unknown" not in s
    (home / "settings.json").write_text("[1,2")
    assert store.load_settings() == store.DEFAULT_SETTINGS



def write(path, text, mode="w", **kw):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, **kw) as f:
        f.write(text)


def test_files_that_break_the_json_reader_in_odd_ways_are_skipped_not_fatal(home):
    d = make()
    store.save(d)
    bad = home / "captures" / "aaaaaaaaaaaa"
    write(str(bad / "doc.json"), "[" * 30000)  # nested far too deeply: RecursionError
    bad2 = home / "captures" / "bbbbbbbbbbbb"
    write(str(bad2 / "doc.json"), json.dumps({"schema": 1, "created": "9" * 400}))  # OverflowError
    bad3 = home / "captures" / "cccccccccccc"
    write(str(bad3 / "doc.json"), json.dumps({"schema": 1, "items": {"a": 1}, "created": 5}))  # items is not a list
    ids = [e["id"] for e in store.entries()]
    assert d.id in ids and "aaaaaaaaaaaa" not in ids
    assert store.load("aaaaaaaaaaaa") is None
    write(str(home / "settings.json"), "[" * 30000)
    assert store.load_settings() == store.DEFAULT_SETTINGS  # the default, not a crash


def test_a_listed_capture_always_has_a_time_the_library_can_show(home):
    import time

    for n, v in enumerate((float("nan"), 1e300, -1, "x", None, 5e9)):
        write(str(home / "captures" / f"{n:012x}" / "doc.json"), json.dumps({"schema": 1, "created": v}))
    got = store.entries()
    assert len(got) == 6
    for e in got:
        assert 0 <= e["created"] <= store.MAX_TIME
        time.localtime(e["created"])  # must not raise


def test_a_file_with_a_byte_order_mark_is_still_read(home):
    d = make("bom")
    store.save(d)
    p = home / "captures" / d.id / "doc.json"
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    assert store.load(d.id).title == "bom" and store.entries()[0]["title"] == "bom"
    write(str(home / "settings.json"), json.dumps({"delay_seconds": 7}), "w", encoding="utf-8-sig")
    assert store.load_settings()["delay_seconds"] == 7


def test_a_capture_over_the_size_cap_is_not_listed_because_it_cannot_be_opened(home):
    d = make()
    store.save(d)
    write(str(home / "captures" / "dddddddddddd" / "doc.json"), json.dumps({"schema": 1, "created": 5, "items": []}) + " " * (store.MAX_JSON + 10))
    assert [e["id"] for e in store.entries()] == [d.id]


def test_a_picture_over_qts_default_memory_limit_still_loads():
    from PySide6.QtGui import QImage, QImageReader

    old = QImageReader.allocationLimit()
    QImageReader.setAllocationLimit(8)  # Qt's own default is 256 MB; this stands in for it with a small picture
    try:
        img = QImage(2400, 1200, QImage.Format_ARGB32)  # 11 MB
        img.fill(0xFF336699)
        d = Document(img)
        store.save(d)
        back = store.load(d.id)
        assert back is not None and back.base.size() == img.size()
    finally:
        QImageReader.setAllocationLimit(old)


def test_an_autosave_of_marks_alone_does_not_write_the_pictures_again(monkeypatch):
    from PySide6.QtCore import QRect

    d = make()
    store.save(d)
    calls = []
    real = store._save_image
    monkeypatch.setattr(store, "_save_image", lambda img, path: (calls.append(os.path.basename(path)), real(img, path))[1])
    d.title = "renamed"
    store.save(d)
    assert calls == []
    d.redact(QRect(0, 0, 20, 20))
    store.save(d)
    assert sorted(c.replace(".new", "") for c in calls) == ["base.png", "thumb.png"]  # (the picture is written beside the old one first)


def test_when_the_new_preview_cannot_be_written_the_old_one_is_removed(monkeypatch):
    from PySide6.QtCore import QRect

    d = make()
    store.save(d)
    thumb = os.path.join(store.capture_path(d.id), "thumb.png")
    assert os.path.exists(thumb)
    real = store._save_image

    def fail_thumb(img, path):
        if path.endswith("thumb.png"):
            raise OSError("disk full")
        return real(img, path)

    monkeypatch.setattr(store, "_save_image", fail_thumb)
    d.redact(QRect(0, 0, 80, 60))
    with pytest.raises(OSError):
        store.save(d)
    assert not os.path.exists(thumb)  # no preview of the picture as it was before the redaction stays on the disk


def test_a_capture_folder_that_is_a_junction_is_removed_without_touching_its_target(home, tmp_path):
    import subprocess

    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "keep.txt").write_text("precious")
    cid = "eeeeeeeeeeee"
    os.makedirs(home / "captures", exist_ok=True)
    link = home / "captures" / cid
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("a junction could not be made here")
    assert os.path.isjunction(link)
    assert store.delete(cid) is True
    assert not link.exists() and (target / "keep.txt").read_text() == "precious"



def test_the_list_does_not_read_a_capture_again_until_it_changes(monkeypatch):
    d = make("first")
    store.save(d)
    assert store.entries()[0]["title"] == "first"
    reads = []
    real = store._read_json
    monkeypatch.setattr(store, "_read_json", lambda p: (reads.append(p), real(p))[1])
    assert store.entries()[0]["title"] == "first" and reads == []
    d.title = "second title"
    store.save(d)
    assert store.entries()[0]["title"] == "second title" and len(reads) == 1


def test_whether_there_are_captures_is_known_without_reading_any(monkeypatch):
    assert store.any_capture() is False
    store.save(make())
    monkeypatch.setattr(store, "_read_json", lambda p: (_ for _ in ()).throw(AssertionError("read")))
    assert store.any_capture() is True


def test_an_id_with_a_trailing_newline_is_not_an_id():
    import store

    with pytest.raises(ValueError):
        store.capture_path("0123456789ab\n")


def test_the_data_folder_can_be_overridden_and_the_real_one_is_refused_under_pytest(monkeypatch, tmp_path):
    monkeypatch.setenv("SNAPJOT_DATA", str(tmp_path / "a"))
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "b"))
    monkeypatch.setenv("SIDENOTE_HOME", str(tmp_path / "c"))
    assert store.home() == str(tmp_path / "a")  # the new name wins
    monkeypatch.delenv("SNAPJOT_DATA")
    assert store.home() == str(tmp_path / "b")  # the names from before the rename still work
    monkeypatch.delenv("SIDENOTE_DATA")
    assert store.home() == str(tmp_path / "c")
    monkeypatch.delenv("SIDENOTE_HOME")
    with pytest.raises(RuntimeError, match="real Snapjot folder"):
        store.home()
    with pytest.raises(RuntimeError):
        store.save(__import__("document").Document(__import__("conftest").noise_image(8, 8)))  # nothing is written anywhere


def test_exact_size_setting_is_checked():
    assert store.parse_size("1280x720") == (1280, 720) and store.parse_size(" 640 X 480 ") == (640, 480) and store.parse_size("800×600") == (800, 600)
    for bad in ("", "0x5", "abc", "1280", "99999x10", "10x20x30", "-5x5"):
        assert store.parse_size(bad) is None
    store.save_settings({**store.DEFAULT_SETTINGS, "fixed_capture_size": "banana"})
    assert store.load_settings()["fixed_capture_size"] == ""
    store.save_settings({**store.DEFAULT_SETTINGS, "fixed_capture_size": "100x50", "capture_cursor": True})
    s = store.load_settings()
    assert s["fixed_capture_size"] == "100x50" and s["capture_cursor"] is True and "repeat" in s["hotkeys"]


def test_aspect_and_last_format_settings_are_checked():
    assert store.parse_aspect("16:9") == (16, 9) and store.parse_aspect(" 4 x 3 ") == (4, 3) and store.parse_aspect("0:5") is None and store.parse_aspect("x") is None
    store.save_settings({**store.DEFAULT_SETTINGS, "capture_aspect": "nonsense", "last_save_format": ".exe"})
    s = store.load_settings()
    assert s["capture_aspect"] == "" and s["last_save_format"] == ".png"
    store.save_settings({**store.DEFAULT_SETTINGS, "capture_aspect": "3:2", "last_save_format": ".webp"})
    s = store.load_settings()
    assert s["capture_aspect"] == "3:2" and s["last_save_format"] == ".webp"


def test_a_vector_or_pdf_file_named_as_a_picture_is_refused(tmp_path):
    """the picture reader decided the format by content, so an SVG (whose image links are opened by the vector engine)
    or a PDF named .png was rendered. Expected: only the raster formats are read, by the format the file really has."""
    svg = tmp_path / "x.png"
    svg.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20" fill="red"/></svg>')
    img, why = store.read_picture(str(svg))
    assert img is None, "an SVG named .png was read as a picture"
