"""Hostile inputs: a preset's hotkey is named in its import prompt, and a downloaded PDF is not drawn."""
import printwatch
import presets


def test_an_imported_hotkey_is_named_before_anything_is_added():
    result = {"added": [{"name": "Save it", "hotkey": "Ctrl+S"}], "renamed": [], "dropped": [], "left_out": 0}
    text = presets.describe_merge(result)
    assert "Ctrl+S" in text and "every program" in text


def test_a_file_marked_as_downloaded_is_recognized(tmp_path, monkeypatch):
    f = tmp_path / "from-the-web.pdf"
    f.write_bytes(b"%PDF-1.4")
    assert not printwatch.from_the_internet(str(f))
    real = printwatch.os.path.exists
    monkeypatch.setattr(printwatch.os.path, "exists", lambda p: True if str(p).endswith(":Zone.Identifier") else real(p))
    assert printwatch.from_the_internet(str(f))


def test_a_device_name_with_an_extension_or_a_superscript_is_made_a_file_name():
    """"Con. call notes" and superscript COM¹ are devices to Windows: the device stem gets a suffix, so the name is a file."""
    import export

    for name in ("Con. call notes", "nul", "com1", "COM\u00b9", "lpt\u00b2 report"):
        out = export.safe_name(name)
        stem = out.split(".")[0].upper()
        assert not export._DEVICE.match(out) and stem not in ("CON", "NUL", "COM1", "COM\u00b9", "LPT\u00b2"), (name, out)


def test_a_file_named_like_the_temporary_copy_beside_the_target_is_left_alone(tmp_path):
    """the write goes to a temporary name of its own, so a file that already has the usual ".part" name is never overwritten or deleted."""
    import export

    other = tmp_path / "pic.png.part"
    other.write_bytes(b"keep")
    export._write_atomic(str(tmp_path / "pic.png"), b"new")
    assert other.read_bytes() == b"keep" and (tmp_path / "pic.png").read_bytes() == b"new"


def test_the_picture_size_limit_is_restored_even_when_a_read_fails(qapp):
    """the process-wide limit is lifted only for a checked read, and it is put back when the read fails."""
    from PySide6.QtGui import QImageReader

    import store

    before = QImageReader.allocationLimit()
    try:
        with store.lifted_allocation_limit():
            raise ValueError("a read that failed")
    except ValueError:
        pass
    assert QImageReader.allocationLimit() == before
