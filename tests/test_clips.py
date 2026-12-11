"""The gate for video and GIF (export.seal_frame, ClipWriter, trim_clip, write_gif), reading a recording back (clips.py) and the stores of
recordings (store.py). Made-up frames only; the real Media Foundation encoder writes real files into a temporary folder."""
import array
import math
import os

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage

import clips
import com
import export
import mf
import store


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))


def solid(w, h, color):
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(color))
    return img


COLORS = ["#e02020", "#20c020", "#2020e0"]  # red, green, blue: one for each second


def tone(frames, start=0, amp=0.4):
    a = array.array("h")
    for i in range(frames):
        v = int(math.sin(2 * math.pi * 440 * (start + i) / 48000) * 32767 * amp)
        a.extend((v, v))
    return a.tobytes()


def make_clip(tmp_path, seconds=3, fps=10, audio=False, hide=(), name="src.mp4", size=(160, 96)):
    path = str(tmp_path / name)
    w = export.ClipWriter(path, size[0], size[1], fps, audio=audio, hide=hide)
    n = seconds * fps
    for i in range(n):
        w.add(solid(size[0], size[1], COLORS[min(i // fps, 2)]), int(i * mf.TICKS / fps), int(mf.TICKS / fps))
    if audio:
        for s in range(seconds * 10):
            w.add_audio(tone(4800, s * 4800), int(s * mf.TICKS / 10), mf.TICKS // 10)
    w.finish()
    return path


def read_all(path):
    out = []
    with mf.VideoReader(path, audio=True) as r:
        info = (r.width, r.height, r.duration, r.has_audio)
        while True:
            got = r.read_video()
            if got is None:
                break
            out.append(got)
        audio = 0
        if r.has_audio:
            r.seek(0)
            while True:
                a = r.read_audio()
                if a is None:
                    break
                audio += len(a[0]) // 4
    return info, out, audio


def rgb(data, w, x, y):
    o = (y * w + x) * 4
    return data[o + 2], data[o + 1], data[o]


def near(c, want, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


# ---- the gate ----
def test_a_sealed_frame_is_made_only_by_seal_frame():
    with pytest.raises(TypeError):
        export.SealedFrame(solid(4, 4, "#000"))
    with pytest.raises(TypeError):
        export.SealedFrame(solid(4, 4, "#000"), object())
    assert isinstance(export.seal_frame(solid(4, 4, "#fff")), export.SealedFrame)


def test_seal_frame_paints_the_hidden_areas_black_in_a_copy_and_clips_them_to_the_picture():
    src = solid(100, 80, "#ffffff")
    out = export.seal_frame(src, [QRect(10, 10, 30, 20), (90, 70, 50, 50), (5, 5, 0, 9)]).image
    assert QColor(out.pixel(20, 15)) == QColor("#000000") and QColor(out.pixel(95, 75)) == QColor("#000000")
    assert QColor(out.pixel(60, 40)) == QColor("#ffffff") and QColor(out.pixel(5, 5)) == QColor("#ffffff")
    assert QColor(src.pixel(20, 15)) == QColor("#ffffff"), "the caller's own picture is never painted on"
    assert len(export.clean_hide([QRect(0, 0, 5, 5)] * 30)) == export.MAX_HIDE_AREAS


def test_the_clip_writer_seals_every_frame_it_is_given(tmp_path):
    path = make_clip(tmp_path, seconds=1, hide=[QRect(0, 0, 80, 96)])
    _i, frames, _a = read_all(path)
    assert near(rgb(frames[3][0], 160, 40, 48), (0, 0, 0)) and near(rgb(frames[3][0], 160, 120, 48), (0xe0, 0x20, 0x20))


@pytest.mark.parametrize("size", [(1454, 806), (1366, 768), (1000, 618), (330, 202)])
def test_a_picture_comes_back_row_for_row_at_sizes_the_decoder_pads(tmp_path, size):
    """The real screens of real PCs (1366 x 768, 1454 x 806 ...) are not whole blocks: Windows' decoder hands the picture back padded (1454 x 806 as
    1456 x 816). The first real recording on a throwaway PC had its black cover smeared across the picture because the rows were read at the
    format's pitch instead of the buffer's: a cover must come back exactly where it was put."""
    w, h = size
    path = str(tmp_path / "pad.mp4")
    cover = QRect(60, 40, 140, 90)
    cw = export.ClipWriter(path, w, h, 10, hide=[cover])
    for i in range(6):
        cw.add(solid(w, h, "#e02020"), int(i * mf.TICKS / 10), int(mf.TICKS / 10))
    cw.finish()
    _i, frames, _a = read_all(path)
    data = frames[3][0]
    assert len(data) == w * h * 4
    black = [(x, y) for y in range(0, h, 3) for x in range(0, w, 3) if not near(rgb(data, w, x, y), (0xe0, 0x20, 0x20), 70)]
    assert black, "the cover is not in the picture"
    xs, ys = [p[0] for p in black], [p[1] for p in black]
    assert cover.left() - 4 <= min(xs) and max(xs) <= cover.right() + 4 and cover.top() - 4 <= min(ys) and max(ys) <= cover.bottom() + 4
    assert near(rgb(data, w, cover.center().x(), cover.center().y()), (0, 0, 0))
    assert near(rgb(data, w, w - 20, h - 20), (0xe0, 0x20, 0x20)) and near(rgb(data, w, 20, h - 20), (0xe0, 0x20, 0x20))


def test_a_writer_refuses_to_write_outside_the_safe_folders_in_test_mode():
    with pytest.raises(OSError):
        export.ClipWriter("C:\\Windows\\Temp\\nope\\x.mp4", 64, 64)
    with pytest.raises(OSError):
        export.write_gif([solid(8, 8, "#fff")], "C:\\Windows\\Temp\\nope.gif")


# ---- trim ----
def test_trim_keeps_exactly_the_chosen_part_and_cuts_the_sound_with_it(tmp_path):
    live = com.live_count()
    src = make_clip(tmp_path, audio=True)
    dst = str(tmp_path / "mid.mp4")
    seen = []
    r = export.trim_clip(src, dst, [(int(1.0 * mf.TICKS), int(2.0 * mf.TICKS))], progress=lambda a, b: seen.append((a, b)))
    assert r["frames"] >= 9
    info, frames, audio = read_all(dst)
    assert 0.9 <= info[2] / mf.TICKS <= 1.2 and info[3] is True
    assert 0.85 <= audio / 48000 <= 1.15, audio
    assert all(near(rgb(f[0], 160, 80, 48), (0x20, 0xc0, 0x20)) for f in frames[1:-1]), "only the green second is left"
    assert seen and seen[-1][1] == mf.TICKS
    assert mf.users() == 0 and com.live_count() == live, com.live_names()


def test_cutting_a_part_out_joins_the_rest_in_order(tmp_path):
    src = make_clip(tmp_path)
    dst = str(tmp_path / "ends.mp4")
    keep = [(0, mf.TICKS), (2 * mf.TICKS, 3 * mf.TICKS)]  # everything but the green middle
    export.trim_clip(src, dst, keep)
    info, frames, _a = read_all(dst)
    assert 1.8 <= info[2] / mf.TICKS <= 2.3
    first, last = rgb(frames[2][0], 160, 80, 48), rgb(frames[-3][0], 160, 80, 48)
    assert near(first, (0xe0, 0x20, 0x20)) and near(last, (0x20, 0x20, 0xe0))
    assert not any(near(rgb(f[0], 160, 80, 48), (0x20, 0xc0, 0x20)) for f in frames[1:-1]), "the green part is gone"


def test_trim_seals_again_and_a_part_too_short_is_refused_and_a_failed_trim_leaves_no_file(tmp_path):
    src = make_clip(tmp_path)
    dst = str(tmp_path / "x.mp4")
    with pytest.raises(ValueError):
        export.trim_clip(src, dst, [(0, 100)])
    assert not os.path.exists(dst)
    export.trim_clip(src, dst, [(0, mf.TICKS)], hide=[QRect(0, 0, 160, 96)])
    _i, frames, _a = read_all(dst)
    assert near(rgb(frames[2][0], 160, 80, 48), (0, 0, 0))

    def boom(done, total):
        raise RuntimeError("canceled")

    dst2 = str(tmp_path / "y.mp4")
    with pytest.raises(RuntimeError):
        export.trim_clip(src, dst2, [(0, mf.TICKS)], progress=boom)
    assert not os.path.exists(dst2) and mf.users() == 0


def test_range_cleaning():
    r = export.clean_ranges([(5_000_000, 9_000_000), (0, 2_000_000), (1_500_000, 3_000_000), (50, 60), (9_000_000, 99_000_000)], 20_000_000)
    assert r == [(0, 3_000_000), (5_000_000, 20_000_000)]


# ---- reading back ----
def test_a_picture_at_a_moment_and_stepping_one_picture_at_a_time(tmp_path):
    src = make_clip(tmp_path)
    img, t = clips.frame_at(src, int(1.5 * mf.TICKS))
    assert near(QColor(img.pixel(80, 48)).getRgb()[:3], (0x20, 0xc0, 0x20)) and abs(t - 1.5 * mf.TICKS) < mf.TICKS / 10
    nxt = clips.step_time(src, t, +1)
    prev = clips.step_time(src, t, -1)
    assert prev < t < nxt and abs((nxt - t) - mf.TICKS / 10) < mf.TICKS / 40
    assert clips.step_time(src, 0, -1) == 0
    first, t0 = clips.frame_at(src, -5)
    assert t0 == 0 and near(QColor(first.pixel(5, 5)).getRgb()[:3], (0xe0, 0x20, 0x20))


def test_frames_for_a_gif_are_taken_evenly_from_the_chosen_stretch(tmp_path):
    src = make_clip(tmp_path)
    got = clips.frames_between(src, mf.TICKS, 2 * mf.TICKS, mf.TICKS // 5)
    assert 4 <= len(got) <= 6
    assert all(near(QColor(f.pixel(80, 48)).getRgb()[:3], (0x20, 0xc0, 0x20)) for f in got[1:])
    assert len(clips.frames_between(src, 0, 3 * mf.TICKS, mf.TICKS // 10, limit=7)) == 7


# ---- GIF ----
def test_a_gif_is_written_sealed_with_the_right_pictures_and_timing(tmp_path):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader

    frames = [solid(120, 80, c) for c in COLORS]
    path = export.write_gif(frames, str(tmp_path / "a.gif"), delays_cs=[10, 20, 30], hide=[QRect(0, 0, 60, 80)], loop=3)
    data = open(path, "rb").read()
    assert data[:6] == b"GIF89a" and data[-1:] == b"\x3b" and b"NETSCAPE2.0" in data
    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QIODevice.ReadOnly)
    rd = QImageReader(buf, b"gif")
    got = []
    while True:
        im = rd.read()
        if im.isNull():
            break
        got.append((im, rd.nextImageDelay()))
    assert len(got) == 3 and [d for _, d in got] == [100, 200, 300]
    assert near(QColor(got[0][0].pixel(30, 40)).getRgb()[:3], (0, 0, 0)), "the hidden area is black in the GIF"
    assert near(QColor(got[1][0].pixel(90, 40)).getRgb()[:3], (0x20, 0xc0, 0x20))
    assert not os.path.exists(path + ".part")


def test_gif_presets_limits_and_fade(tmp_path):
    import gif

    with pytest.raises(gif.GifError):
        export.write_gif([], str(tmp_path / "e.gif"))
    with pytest.raises(gif.GifError):
        gif.encode([solid(8, 8, "#fff")] * (gif.MAX_FRAMES + 1), [5] * (gif.MAX_FRAMES + 1))
    big = export.write_gif([solid(1600, 900, "#336699")] * 2, str(tmp_path / "w.gif"), preset="small")
    head = open(big, "rb").read(10)
    assert int.from_bytes(head[6:8], "little") == 480  # the smallest preset makes it narrow
    faded = export.write_gif([solid(40, 40, "#ffffff")], str(tmp_path / "f.gif"), fade=4)
    assert open(faded, "rb").read().count(b"\x2c") >= 2  # (image separators: the white picture and the fading steps)


# ---- the stores ----
def test_recordings_are_listed_renamed_and_deleted_inside_their_own_folder(tmp_path):
    path = make_clip(tmp_path, seconds=1)
    cid = store.new_clip_id()
    os.makedirs(store.clip_path(cid))
    os.replace(path, store.clip_video(cid))
    assert store.load_clip_meta(cid) is None  # no description yet: not listed
    store.save_clip_meta(cid, {"title": "My demo", "created": 5, "width": 160, "height": 96, "fps": 10, "duration": 1, "frames": 10, "hide": [[1, 2, 3, 4]]})
    got = store.clip_entries()
    assert [e["id"] for e in got] == [cid] and got[0]["title"] == "My demo" and got[0]["hide"] == [[1, 2, 3, 4]]
    assert store.rename_clip(cid, "Renamed") and store.load_clip_meta(cid)["title"] == "Renamed"
    with pytest.raises(ValueError):
        store.clip_path("../../x")
    assert store.delete_clip(cid) and not os.path.exists(store.clip_path(cid)) and not store.delete_clip(cid)


# ----
def _listed_clip(tmp_path, title="x", **meta):
    cid = store.new_clip_id()
    os.makedirs(store.clip_path(cid))
    open(store.clip_video(cid), "wb").write(b"not a real video, only listed")
    full = {"title": title, "created": 5, "width": 160, "height": 96, "fps": 10, "duration": 1, "frames": 10, "hide": []}
    full.update(meta)
    store.save_clip_meta(cid, full)
    return cid


@pytest.mark.parametrize("field,value", [("width", "abc"), ("hide", [["a", 1, 2, 3]]), ("fps", [1]), ("duration", {"x": 1}), ("frames", "9.5x")])
def test_one_damaged_field_leaves_that_recording_out_and_never_stops_the_window_from_opening(tmp_path, field, value):
    good = _listed_clip(tmp_path, "good")
    bad = _listed_clip(tmp_path, "bad")
    path = os.path.join(store.clip_path(bad), "clip.json")
    import json

    d = json.load(open(path))
    d[field] = value
    json.dump(d, open(path, "w"))
    ids = [e["id"] for e in store.clip_entries()]  # (this raised before)
    assert good in ids
    assert bad not in ids or field == "hide"


def test_recordings_past_two_hundred_are_still_listed_and_a_note_is_kept_by_rename(tmp_path):
    first = _listed_clip(tmp_path, "oldest", created=1, note="a note")
    for i in range(205):
        _listed_clip(tmp_path, f"c{i}", created=10 + i)
    ids = [e["id"] for e in store.clip_entries()]
    assert len(ids) == 206 and first in ids, "the oldest can still be reached and deleted"
    assert store.rename_clip(first, "kept") and store.load_clip_meta(first)["note"] == "a note"


def test_what_an_unfinished_recording_left_behind_is_removed_at_the_next_start_and_nothing_else(tmp_path, monkeypatch):
    listed = _listed_clip(tmp_path, "finished")
    orphan = store.new_clip_id()
    os.makedirs(store.clip_path(orphan))
    open(store.clip_video(orphan), "wb").write(b"half a video")
    open(os.path.join(store.clip_path(orphan), "thumb.png"), "wb").write(b"x")
    running = store.new_clip_id()  # a recording being made right now: no clip.json yet, but made after this run began
    os.makedirs(store.clip_path(running))
    open(store.clip_video(running), "wb").write(b"being written")
    older = store._STARTED - 60
    for cid in (orphan,):
        os.utime(store.clip_path(cid), (older, older))
    stray = os.path.join(store.clips_dir(), "not-an-id")  # (not one of ours: never touched)
    os.makedirs(stray)
    os.utime(stray, (older, older))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    import subprocess

    link = os.path.join(store.clips_dir(), store.new_clip_id())
    subprocess.run(["cmd", "/c", "mklink", "/J", link, str(outside)], check=True, capture_output=True)
    os.utime(outside, (older, older))  # (the junction looks old and has no clip.json: only the rule 'never follow a link' protects the folder it points at)
    assert store.sweep_unlisted_clips() == 1
    assert not os.path.exists(store.clip_path(orphan))
    assert os.path.exists(store.clip_video(listed)) and os.path.exists(store.clip_video(running)) and os.path.isdir(stray)
    assert (outside / "keep.txt").read_text() == "keep" and os.path.isdir(link), "a junction is left alone"
    os.rmdir(link)
    held_id = store.new_clip_id()
    os.makedirs(store.clip_path(held_id))
    holder = open(store.clip_video(held_id), "wb")
    os.utime(store.clip_path(held_id), (older, older))
    try:
        assert store.sweep_unlisted_clips() == 0 and os.path.exists(store.clip_video(held_id)), "one that is held is left for the next start, no error"
    finally:
        holder.close()
    os.utime(store.clip_path(held_id), (older, older))
    assert store.sweep_unlisted_clips() == 1


def test_the_gif_dialogs_width_box_does_not_hide_the_widgets_width(tmp_path):
    import recorddialogs

    class Ctl:
        def default_folder(self):
            return str(tmp_path)

    cid = _listed_clip(tmp_path)
    dlg = recorddialogs.GifDialog(Ctl(), cid)
    assert isinstance(dlg.width(), int) and dlg.max_width_box.value() >= 120
    dlg.close()


# ----
def test_a_gif_is_made_from_pictures_that_come_one_at_a_time_each_sealed_at_its_own_size_and_then_shrunk(tmp_path, monkeypatch):
    import gif
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader

    made, alive_when_asked = [], []

    def pictures():
        for i in range(6):
            alive_when_asked.append(len(made))
            made.append(i)
            yield solid(1600, 900, COLORS[i % 3])

    seen = {}
    real = gif.encode

    def spy(frames, delays, **kw):
        seen["sizes"] = {(f.width(), f.height()) for f in frames}
        seen["delays"] = list(delays)
        return real(frames, delays, **kw)

    monkeypatch.setattr(gif, "encode", spy)
    ticks = []
    path = export.write_gif(pictures(), str(tmp_path / "g.gif"), delays_cs=8, hide=[QRect(0, 0, 800, 900)], preset="small", on_frame=ticks.append)
    assert seen["sizes"] == {(480, 270)}, "everything the encoder held was already shrunk to the preset's width"
    assert seen["delays"] == [8] * 6 and ticks == [1, 2, 3, 4, 5, 6]
    ba = QByteArray(open(path, "rb").read())
    buf = QBuffer(ba)
    buf.open(QIODevice.ReadOnly)
    first = QImageReader(buf, b"gif").read()
    assert first.width() == 480 and near(QColor(first.pixel(100, 130)).getRgb()[:3], (0, 0, 0)), "the cover was applied at the picture's own size, before shrinking"
    assert near(QColor(first.pixel(400, 130)).getRgb()[:3], (0xe0, 0x20, 0x20))


def test_a_gif_stops_when_a_progress_callback_raises_while_reading_and_leaves_no_file(tmp_path):
    class Stop(Exception):
        pass

    def on_frame(n):
        if n == 2:
            raise Stop()

    target = str(tmp_path / "s.gif")
    with pytest.raises(Stop):
        export.write_gif((solid(40, 30, "#fff") for _ in range(5)), target, on_frame=on_frame)
    assert not os.path.exists(target) and not os.path.exists(target + ".part")


def test_the_trim_window_opens_one_reader_for_the_whole_time_and_looks_only_where_the_slider_rests(tmp_path, monkeypatch):
    import recorddialogs
    from PySide6.QtTest import QTest

    path = make_clip(tmp_path, seconds=3)
    cid = store.new_clip_id()
    os.makedirs(store.clip_path(cid))
    os.replace(path, store.clip_video(cid))
    store.save_clip_meta(cid, {"title": "t", "created": 1, "width": 160, "height": 96, "fps": 10, "duration": 3 * mf.TICKS, "frames": 30, "hide": []})
    opened = []
    real = mf.VideoReader

    class Counting(real):
        def __init__(self, *a, **k):
            opened.append(a)
            super().__init__(*a, **k)

    monkeypatch.setattr(mf, "VideoReader", Counting)

    class Ctl:
        pass

    looked = []
    real_show = recorddialogs.TrimDialog.show_at
    monkeypatch.setattr(recorddialogs.TrimDialog, "show_at", lambda self, t: (looked.append(t), real_show(self, t))[1])
    dlg = recorddialogs.TrimDialog(Ctl(), cid)
    assert len(opened) == 1 and looked == [0]
    for ms in range(0, 2000, 100):  # a drag across the slider: twenty changes
        dlg.slider.setValue(ms)
    assert looked == [0], "nothing is read while it is still moving"
    QTest.qWait(recorddialogs.SCRUB_SETTLE_MS * 3)
    assert looked == [0, 1900 * 10_000], "one picture, where it came to rest"
    t0 = dlg.t
    dlg.step(1)
    dlg.step(-1)
    assert dlg.t == t0 and len(opened) == 1, "'one picture' uses the reader that is open (it opened two before)"
    dlg.slider.setValue(500)
    dlg.mark_start()  # (a button pressed before the wait ran out looks at the place at once)
    assert 0.4 * mf.TICKS < dlg.start < 0.6 * mf.TICKS
    dlg.close()
    assert dlg.scrub is None

