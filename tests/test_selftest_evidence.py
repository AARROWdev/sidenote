"""The evidence a failing Sandbox check keeps is named per run, and the repeat tool refuses bad arguments with its usage line."""
import json
import os

import pytest
from PySide6.QtGui import QImage, QPainter

import capture
import selftest
from conftest import noise_image
from scrolling import _rows


def _failing_pieces(frames_n, seed):
    """A made-up failing scrolling check: content, a result whose last row is wrong, the frames of the run."""
    w, h = 60, 400
    content = noise_image(w, h, seed)
    res = QImage(w + 20, h + 28, QImage.Format_ARGB32)
    res.fill(0xFF808080)
    p = QPainter(res)
    p.drawImage(10, 26, content)
    p.end()
    for x in range(w):
        res.setPixel(10 + x, 26 + h - 1, 0xFFFFFFFF)
    rows, crows = _rows(res), _rows(content)
    offsets = []
    for i in (0, 30, 150, h - 1):
        hit = [j for j, r in enumerate(rows) if crows[i] in r]
        offsets.append(hit[0] - i if hit else None)
    frames = [noise_image(40, 50, seed + 100 + k) for k in range(frames_n)]
    return res, rows, crows, offsets, h, frames


def test_two_failing_runs_in_one_evidence_folder_keep_their_own_files(tmp_path, monkeypatch):
    monkeypatch.setattr(capture, "grab_rect", lambda rect: noise_image(80, 120, 5))
    for name, n, seed in (("run-01.json", 13, 1), ("run-02.json", 5, 2)):
        res, rows, crows, offsets, h, frames = _failing_pieces(n, seed)
        out = selftest._scroll_failure(res, rows, crows, offsets, h, str(tmp_path / name), None, frames)
        assert out["frames_saved"] == n and "diagnostic_error" not in out and "frames_error" not in out and "fixture_error" not in out, out
    files = sorted(os.listdir(tmp_path))
    assert [f for f in files if f.startswith("scroll-run-01-frame-")] == ["scroll-run-01-frame-%02d.png" % k for k in range(13)], "run 1 kept all its 13 pictures"
    assert [f for f in files if f.startswith("scroll-run-02-frame-")] == ["scroll-run-02-frame-%02d.png" % k for k in range(5)], "and run 2 its 5, not over run 1's"
    for tag in ("run-01", "run-02"):
        assert "scroll-%s-failure.png" % tag in files and "scroll-%s-fixture-now.png" % tag in files
    assert not [f for f in files if f in ("scroll-frame-00.png", "scroll-failure-000000.png")], "no shared names are left"


def test_the_repeat_tool_refuses_a_bad_scale_or_count_with_its_usage_line_not_a_traceback(tmp_path, monkeypatch):
    import sandbox_selftest

    fake = tmp_path / "dist"
    fake.mkdir()
    (fake / "Sidenote.exe").write_bytes(b"")
    monkeypatch.setattr(sandbox_selftest, "DIST", fake)
    monkeypatch.setattr(sandbox_selftest, "run_in_sandbox", lambda *a, **k: pytest.fail("a Sandbox was started"))
    for args in (["repeat", "1.25", "abc"], ["repeat", ".", "3"], ["repeat", "1.2.3", "3"], ["repeat", "0.5", "3"], ["repeat", "9", "3"], ["repeat", "1.25", "0"], ["repeat", "1.25", "101"], ["repeat", "x", "3"]):
        with pytest.raises(SystemExit) as e:
            sandbox_selftest.main(["sandbox_selftest.py", *args])
        assert "usage: sandbox_selftest.py repeat" in str(e.value), (args, str(e.value))


def test_the_evidence_says_what_the_join_measured_and_what_the_exact_count_was(tmp_path, monkeypatch):
    """the file made to explain a failure listed the exact static rows as what the join measured: on the real 125% failure it would have said (26, 0)
    for the jittered pair where the join used (26, 2)."""
    from PySide6.QtGui import QColor

    monkeypatch.setattr(capture, "grab_rect", lambda rect: noise_image(80, 120, 5))
    res, rows, crows, offsets, h, _ = _failing_pieces(2, 3)
    first = noise_image(60, 40, 7)
    second = noise_image(60, 40, 7)
    for x in range(31):  # the last row is one level off in 31 pixels: a window's border, repainted
        c = second.pixelColor(x, 39)
        second.setPixelColor(x, 39, QColor(min(c.red() + 1, 255), c.green(), c.blue()))
    out = selftest._scroll_failure(res, rows, crows, offsets, h, str(tmp_path / "run-01.json"), None, [first, second])
    assert out["static_rows_top_bottom_per_pair"] == [[39, 1]], "what the join measures with: the border row counts"
    assert out["static_rows_exact_per_pair"] == [[39, 0]], "and the exact count, which sees it differ"
