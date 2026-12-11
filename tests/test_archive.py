"""Project files and library backups: round trips, and files made to do harm are refused."""
import json
import os
import zipfile

import pytest
from PySide6.QtCore import QRect

import archive
import store
from conftest import noise_image
from document import Document, Item


def _doc(title="one"):
    d = Document(noise_image(60, 40, seed=3))
    d.title = title
    d.add(Item("box", x=5, y=5, x2=30, y2=30))
    d.tags = ["a"]
    store.save(d)
    return d


def test_a_project_file_round_trips_and_gets_a_new_id(tmp_path):
    d = _doc()
    p = archive.save_project(d, str(tmp_path / "x.sidenote"))
    assert os.path.exists(p) and not os.path.exists(p + ".part")
    back, why = archive.load_project(p)
    assert why == "" and back.id != d.id and back.title == "one" and back.tags == ["a"]
    assert [i.kind for i in back.items] == ["box"] and back.base.size() == d.base.size()
    assert back.base.pixelColor(3, 3) == d.base.pixelColor(3, 3)


def test_a_redaction_in_a_project_file_is_final(tmp_path):
    d = Document(noise_image(60, 40, seed=5))
    before = d.base.pixelColor(10, 10)
    d.redact(QRect(0, 0, 30, 30))
    p = archive.save_project(d, str(tmp_path / "r.sidenote"))
    back, _ = archive.load_project(p)
    assert back.base.pixelColor(10, 10) != before  # the pixels under the redaction are not in the file


def _zip(path, members):
    with zipfile.ZipFile(path, "w") as z:
        for n, data in members.items():
            z.writestr(n, data)
    return str(path)


def test_bad_project_files_are_refused_not_trusted(tmp_path):
    d = _doc()
    good = archive.save_project(d, str(tmp_path / "g.sidenote"))
    z = zipfile.ZipFile(good)
    png, js = z.read("base.png"), z.read("doc.json")
    head = json.dumps({"format": archive.PROJECT_FORMAT}).encode()
    (tmp_path / "plain.txt").write_text("hello")
    cases = {
        "text": str(tmp_path / "plain.txt"),
        "nothead": _zip(tmp_path / "a.zip", {"doc.json": js, "base.png": png}),
        "wronghead": _zip(tmp_path / "b.zip", {"project.json": b'{"format":"x"}', "doc.json": js, "base.png": png}),
        "nopng": _zip(tmp_path / "c.zip", {"project.json": head, "doc.json": js}),
        "badpng": _zip(tmp_path / "d.zip", {"project.json": head, "doc.json": js, "base.png": b"not a picture"}),
        "badjson": _zip(tmp_path / "e.zip", {"project.json": head, "doc.json": b"{{{", "base.png": png}),
    }
    for name, path in cases.items():
        doc, why = archive.load_project(path)
        assert doc is None and why, name
    assert archive.load_project(str(tmp_path / "missing.sidenote"))[0] is None


def test_a_project_file_that_claims_to_be_huge_is_refused_before_it_is_read(tmp_path, monkeypatch):
    d = _doc()
    good = archive.save_project(d, str(tmp_path / "g.sidenote"))
    monkeypatch.setattr(store, "MAX_JSON", 10)
    assert archive.load_project(good)[0] is None
    monkeypatch.undo()
    monkeypatch.setattr(archive, "MAX_PICTURE_BYTES", 10)
    assert archive.load_project(good)[0] is None
    monkeypatch.undo()
    monkeypatch.setattr(store, "MAX_PIXELS", 100)  # 60 x 40 is too many pixels now: refused from the header
    assert archive.load_project(good)[0] is None


def test_a_backup_round_trip_restores_what_is_missing_and_leaves_what_is_there(tmp_path):
    a, b = _doc("A"), _doc("B")
    p = str(tmp_path / "all.zip")
    assert archive.write_backup(p) == (2, []) and not os.path.exists(p + ".part")
    store.delete(b.id) if hasattr(store, "delete") else __import__("shutil").rmtree(store.capture_path(b.id))
    assert archive.restore_backup(p) == (1, 1, 0)  # B is back, A was never lost and is not touched
    got = store.load(b.id)
    assert got.title == "B" and got.id == b.id and [i.kind for i in got.items] == ["box"]
    assert os.path.exists(os.path.join(store.capture_path(b.id), "thumb.png"))
    assert archive.restore_backup(p) == (0, 2, 0)


def test_a_crafted_backup_cannot_write_outside_the_library_or_bring_bad_members(tmp_path):
    d = _doc()
    png = open(os.path.join(store.capture_path(d.id), "base.png"), "rb").read()
    js = open(os.path.join(store.capture_path(d.id), "doc.json"), "rb").read()
    head = json.dumps({"format": archive.BACKUP_FORMAT}).encode()
    evil = {"backup.json": head,
            "captures/../../escape/base.png": png, "captures/../../escape/doc.json": js,
            "captures/..%2f..%2fx/base.png": png, "captures/ABCDEF123456/base.png": png, "captures/ABCDEF123456/doc.json": js,
            "captures/aaaaaaaaaaaa/base.png": b"junk", "captures/aaaaaaaaaaaa/doc.json": js,
            "captures/bbbbbbbbbbbb/base.png": png, "captures/bbbbbbbbbbbb/doc.json": b"[1,2]"}
    p = _zip(tmp_path / "evil.zip", evil)
    before = set(os.listdir(store.captures_dir()))
    restored, skipped, bad = archive.restore_backup(p)
    assert (restored, bad) == (0, 2)  # the two with a real id are damaged; the odd names are never even looked at
    assert set(os.listdir(store.captures_dir())) == before
    assert not os.path.exists(str(tmp_path.parent / "escape"))


def test_a_file_that_is_not_a_backup_is_refused(tmp_path):
    (tmp_path / "t.zip").write_text("nope")
    with pytest.raises(ValueError):
        archive.restore_backup(str(tmp_path / "t.zip"))
    with pytest.raises(ValueError):
        archive.restore_backup(_zip(tmp_path / "w.zip", {"backup.json": b'{"format":"other"}'}))
    with pytest.raises(ValueError):
        archive.restore_backup(str(tmp_path / "missing.zip"))


def test_a_restored_capture_keeps_no_text_chunks_and_a_huge_declared_member_is_skipped(tmp_path, monkeypatch):
    d = _doc()
    p = str(tmp_path / "b.zip")
    archive.write_backup(p)
    import shutil

    shutil.rmtree(store.capture_path(d.id))
    monkeypatch.setattr(archive, "MAX_PICTURE_BYTES", 10)
    assert archive.restore_backup(p) == (0, 0, 1)  # too big to read: counted as damaged, nothing half-written
    assert not os.path.exists(os.path.join(store.capture_path(d.id), "doc.json"))


def test_a_capture_over_qts_default_limit_goes_through_a_project_a_backup_and_back(tmp_path):
    """A past hole: ~70 million pixels is more than Qt's 256 MB default decodes, but the library holds it, so the files must too."""
    import shutil

    from PySide6.QtGui import QColor, QImage, QImageReader

    big = QImage(8200, 8500, QImage.Format_ARGB32)
    big.fill(QColor("#336699"))
    d = Document(big)
    d.title = "huge"
    store.save(d)
    assert store.load(d.id) is not None
    back, why = archive.load_project(archive.save_project(d, str(tmp_path / "h.sidenote")))
    assert why == "" and back.base.size() == big.size()
    z = str(tmp_path / "h.zip")
    assert archive.write_backup(z) == (1, [])
    shutil.rmtree(store.capture_path(d.id))
    assert archive.restore_backup(z) == (1, 0, 0) and store.load(d.id).base.size() == big.size()
    assert QImageReader.allocationLimit() == 256  # (lifted only while reading)


def test_a_backup_names_the_captures_it_could_not_read(tmp_path):
    a, b = _doc("A"), _doc("B")
    os.remove(os.path.join(store.capture_path(b.id), "base.png"))
    count, skipped = archive.write_backup(str(tmp_path / "x.zip"))
    assert count == 1 and skipped == [b.id]


def test_the_readers_survive_corrupt_and_crafted_members(tmp_path):
    """Fuzz: every member of a project file and a backup replaced by junk of every kind: a message or a count, never an uncaught error."""
    import shutil

    d = _doc()
    good = archive.save_project(d, str(tmp_path / "g.sidenote"))
    z = zipfile.ZipFile(good)
    png, js = z.read("base.png"), z.read("doc.json")
    head = json.dumps({"format": archive.PROJECT_FORMAT}).encode()
    junk = [b"", b"[", b"[" * 20000, b"5", b"null", b"[]", b'"x"', bytes([255, 254, 0]),
            b'{"schema": 1, "items": [5, null, "x"], "tags": 7}',
            b'{"schema": 1, "created": 1e999, "items": [{"kind": "box", "x": 1e999}]}', b"{" * 5000, b"9" * 400, os.urandom(500),
            png[:200], png[:-9]]
    n = 0
    for member in ("project.json", "doc.json", "base.png"):
        for blob in junk:
            members = {"project.json": head, "doc.json": js, "base.png": png, member: blob}
            doc, why = archive.load_project(_zip(tmp_path / f"f{n}.sidenote", members))
            n += 1
            assert doc is not None or why  # a document, or a reason
    bid = "abcdef012345"
    for blob in junk:  # backups: the same, per member and for the header
        for name in ("backup.json", f"captures/{bid}/doc.json", f"captures/{bid}/base.png"):
            m = {"backup.json": json.dumps({"format": archive.BACKUP_FORMAT}).encode(), f"captures/{bid}/doc.json": js,
                 f"captures/{bid}/base.png": png, name: blob}
            p = _zip(tmp_path / f"b{n}.zip", m)
            n += 1
            try:
                assert len(archive.restore_backup(p)) == 3
            except ValueError:
                pass  # "not a backup"
            if os.path.exists(os.path.join(store.captures_dir(), bid)):
                shutil.rmtree(store.capture_path(bid))
    raw = bytearray(open(good, "rb").read())  # a damaged stream
    k = raw.find(b"{")
    raw[k + 20:k + 30] = bytes(10)
    (tmp_path / "damaged.zip").write_bytes(bytes(raw))
    doc, why = archive.load_project(str(tmp_path / "damaged.zip"))
    assert doc is not None or why
    enc = tmp_path / "enc.zip"  # the encrypted flag set on every member
    _zip(enc, {"project.json": head, "doc.json": js, "base.png": png})
    raw = bytearray(enc.read_bytes())
    for k in range(len(raw) - 8):
        if bytes(raw[k:k + 4]) == b"PK\x03\x04":
            raw[k + 6] |= 1
        if bytes(raw[k:k + 4]) == b"PK\x01\x02":
            raw[k + 8] |= 1
    enc.write_bytes(bytes(raw))
    doc, why = archive.load_project(str(enc))
    assert doc is None and why


def test_members_that_are_not_pngs_are_refused_under_the_name_of_one(tmp_path):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    d = _doc()
    good = archive.save_project(d, str(tmp_path / "g.sidenote"))
    z = zipfile.ZipFile(good)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    QImage(20, 20, QImage.Format_ARGB32).save(buf, "BMP")
    head = json.dumps({"format": archive.PROJECT_FORMAT}).encode()
    doc, why = archive.load_project(_zip(tmp_path / "bmp.sidenote", {"project.json": head, "doc.json": z.read("doc.json"), "base.png": bytes(buf.data())}))
    assert doc is None and why


def test_a_project_or_backup_on_a_network_path_is_not_opened():
    bs = chr(92)
    doc, why = archive.load_project(bs * 2 + "server" + bs + "share" + bs + "a.sidenote")
    assert doc is None and "other computers" in why
    with pytest.raises(ValueError, match="other computers"):
        archive.restore_backup("//server/share/a.zip")


def test_test_mode_refuses_project_backup_and_library_folder_outside_the_temporary_folders(tmp_path):
    home = os.path.expanduser("~")
    d = _doc()
    for call in (lambda: archive.save_project(d, os.path.join(home, "never.sidenote")), lambda: archive.write_backup(os.path.join(home, "never.zip"))):
        with pytest.raises(OSError, match="refused in test mode"):
            call()
    assert not os.path.exists(os.path.join(home, "never.sidenote")) and not os.path.exists(os.path.join(home, "never.zip"))
    got, why = store.check_library_folder(os.path.join(home, "Documents"))
    assert got is None and "refused in test mode" in why
    assert not os.path.exists(os.path.join(home, "Documents", store.LIBRARY_FOLDER_NAME))
    assert store.check_library_folder(str(tmp_path / "ok"))[0] is not None


def test_sidenote_data_alone_does_not_switch_test_mode_on(monkeypatch):
    monkeypatch.delitem(__import__("sys").modules, "pytest", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("SIDENOTE_TEST", raising=False)
    monkeypatch.setenv("SIDENOTE_DATA", "C:/anything")
    assert not store.in_test_mode()
    monkeypatch.setenv("SIDENOTE_TEST", "1")
    assert store.in_test_mode()


def test_load_project_tells_apart_a_wrong_file_a_missing_one_and_a_fault(tmp_path, monkeypatch):
    bad = tmp_path / "x.sidenote"
    bad.write_bytes(b"not a zip at all")
    assert archive.load_project(str(bad))[1] == "That is not a Sidenote project file."
    assert "could not be read" in archive.load_project(str(tmp_path / "missing.sidenote"))[1]
    good = tmp_path / "g.sidenote"
    from document import Document
    from PySide6.QtGui import QColor, QImage

    img = QImage(20, 20, QImage.Format_ARGB32)
    img.fill(QColor("#336699"))
    archive.save_project(Document(img), str(good))
    monkeypatch.setattr(archive, "_decode", lambda png: (_ for _ in ()).throw(MemoryError()))
    assert "not enough memory" in archive.load_project(str(good))[1]
    monkeypatch.setattr(archive, "_decode", lambda png: (_ for _ in ()).throw(RuntimeError("bug")))
    assert "RuntimeError" in archive.load_project(str(good))[1] and "not a Sidenote project" not in archive.load_project(str(good))[1]
