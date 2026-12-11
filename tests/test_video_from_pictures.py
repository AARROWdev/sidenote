"""a video made from kept captures (export.video_from_pictures). The real encoder writes real files and they are read back; the redactions are
checked in the frames themselves."""
import os

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage

import export
import mf
import store
from conftest import noise_image
from document import Document


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))


def solid_doc(color, w=320, h=200, title=""):
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(color))
    d = Document(img)
    d.title = title or color
    store.save(d)
    return d.id


def frames(path):
    out = []
    with mf.VideoReader(path, audio=False) as r:
        info = (r.width, r.height, r.fps, r.duration)
        while True:
            got = r.read_video()
            if got is None:
                break
            out.append(got)
    return info, out


def rgb(frame, w, x, y):
    data = frame[0]
    o = (y * w + x) * 4
    return data[o + 2], data[o + 1], data[o]


def near(a, b, tol=24):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def test_each_capture_is_shown_for_its_time_with_a_fade_into_the_next(tmp_path):
    ids = [solid_doc("#e02020"), solid_doc("#20c020"), solid_doc("#2020e0")]
    dst = str(tmp_path / "v.mp4")
    seen = []
    r = export.video_from_pictures(ids, dst, seconds_each=1.0, fade=0.5, fps=10, progress=lambda d, t: seen.append((d, t)))
    assert (r["frames"], r["fps"]) == (30, 10) and r["duration"] == 30 * (mf.TICKS // 10)
    assert seen[-1] == (30, 30) and [d for d, _t in seen] == list(range(1, 31)), "progress counts every picture"
    (w, h, fps, dur), fr = frames(dst)
    assert (w, h) == (r["width"], r["height"]) and w % 2 == 0 and h % 2 == 0 and len(fr) == 30 and abs(dur - r["duration"]) < mf.TICKS // 5
    cx, cy = w // 2, h // 2
    assert near(rgb(fr[0], w, cx, cy), (0xe0, 0x20, 0x20)), "the first capture is shown first"
    assert near(rgb(fr[4], w, cx, cy), (0xe0, 0x20, 0x20)), "and held"
    mid = rgb(fr[7], w, cx, cy)  # (half way through the fade into the second)
    assert 40 < mid[0] < 210 and 40 < mid[1] < 210, "the fade is a mix of both"
    assert near(rgb(fr[12], w, cx, cy), (0x20, 0xc0, 0x20)), "the second capture is held"
    assert near(rgb(fr[29], w, cx, cy), (0x20, 0x20, 0xe0)), "and the last stays to the end, with no fade after it"


def test_a_redaction_is_final_in_every_picture_of_the_video(tmp_path):
    d = Document(noise_image(320, 200, seed=3))
    area = QRect(60, 40, 120, 80)
    assert d.redact(area, "block")
    store.save(d)
    other = solid_doc("#c0c0c0")
    dst = str(tmp_path / "v.mp4")
    export.video_from_pictures([d.id, other], dst, seconds_each=1.0, fade=0.5, fps=10)
    (w, h, _fps, _dur), fr = frames(dst)
    for k in (0, 3, 6, 8):  # the hold and the start of the fade
        inner = QRect(area).adjusted(6, 6, -6, -6)
        px = [rgb(fr[k], w, x, y) for x in range(inner.left(), inner.right(), 7) for y in range(inner.top(), inner.bottom(), 7)]
        assert all(max(p) <= 140 for p in px), k  # (black, mixed with the gray of the next capture at most: never the picture that was there)
    assert max(rgb(fr[0], w, x, y)[0] for x in range(70, 170, 9) for y in range(50, 110, 9)) < 8, "solid black in the first picture"


def test_a_capture_that_cannot_be_made_final_stops_the_video_and_nothing_is_left(tmp_path, monkeypatch):
    ids = [solid_doc("#e02020"), solid_doc("#20c020")]

    def loader(cid):
        d = store.load(cid)
        if cid == ids[1]:
            d.seal = lambda: None  # (a redaction that will not become final)
            d.is_sealed = lambda: False
        return d

    dst = str(tmp_path / "v.mp4")
    with pytest.raises(OSError, match="could not be made final"):
        export.video_from_pictures(ids, dst, seconds_each=1.0, fade=0.5, fps=10, load=loader)
    assert not os.path.exists(dst)


def test_a_cancel_or_a_missing_capture_or_a_bad_request_leaves_no_file(tmp_path):
    ids = [solid_doc("#e02020"), solid_doc("#20c020")]
    dst = str(tmp_path / "v.mp4")

    class Stop(Exception):
        pass

    def stop_at_five(done, total):
        if done == 5:
            raise Stop()

    with pytest.raises(Stop):
        export.video_from_pictures(ids, dst, seconds_each=1.0, fade=0.5, fps=10, progress=stop_at_five)
    assert not os.path.exists(dst)
    with pytest.raises(OSError, match="could not be read"):
        export.video_from_pictures(ids + ["000000000000"], dst, seconds_each=1.0, fade=0.5, fps=10)
    assert not os.path.exists(dst)
    with pytest.raises(ValueError):
        export.video_from_pictures([], dst)
    with pytest.raises(ValueError, match="at most"):
        export.video_from_pictures(["a"] * (export.MAX_VIDEO_PICTURES + 1), dst)


def test_a_big_capture_is_made_smaller_to_fit_and_a_small_one_is_centerd_on_white_not_stretched(tmp_path):
    big = solid_doc("#e02020", 4000, 2000)
    small = solid_doc("#2020e0", 100, 60)
    dst = str(tmp_path / "v.mp4")
    r = export.video_from_pictures([big, small], dst, seconds_each=1.0, fade=0.0, fps=10)
    assert (r["width"], r["height"]) == (1920, 960), "the first capture sets the shape, within 1920 x 1080"
    (w, h, _fps, _dur), fr = frames(dst)
    last = fr[-1]
    assert near(rgb(last, w, 5, 5), (255, 255, 255), 12), "white round a small capture"
    assert near(rgb(last, w, w // 2, h // 2), (0x20, 0x20, 0xe0), 40)
    assert near(rgb(last, w, w // 2 + 80, h // 2), (255, 255, 255), 12), "100 pixels wide, not stretched to fill"


def test_the_speed_and_the_fade_are_kept_inside_their_limits(tmp_path):
    ids = [solid_doc("#e02020"), solid_doc("#20c020")]
    r = export.video_from_pictures(ids, str(tmp_path / "a.mp4"), seconds_each=0.01, fade=99, fps=7)
    assert r["fps"] == 15 and r["frames"] == 2 * round(0.5 * 15), "at least half a second each, an unknown speed becomes 15"


# ----
@pytest.mark.parametrize("w,h", [(20, 20), (32, 32), (1, 1), (15, 15), (300, 30), (100, 30), (2000, 3), (20000, 40)])
def test_a_tiny_first_capture_makes_a_video_and_does_not_fail_with_advice_about_a_media_pack(tmp_path, w, h):
    first = solid_doc("#e02020", w, h)
    second = solid_doc("#2020e0", 320, 200)
    dst = str(tmp_path / "v.mp4")
    r = export.video_from_pictures([first, second], dst, seconds_each=0.5, fade=0.0, fps=10)
    assert os.path.exists(dst) and r["width"] >= export.VIDEO_MIN_SIDE and r["height"] >= export.VIDEO_MIN_SIDE and r["width"] % 2 == 0 and r["height"] % 2 == 0
    (vw, vh, _fps, _dur), fr = frames(dst)
    assert (vw, vh) == (r["width"], r["height"]) and len(fr) == r["frames"]
    shrink = min(1.0, 1920 / w)
    if min(w * shrink, h * shrink) >= 8:  # (a 1-pixel or 3-pixel-thin capture is smeared into nothing by the video's own compression: only the size is checked for those)
        middle = [rgb(fr[0], vw, vw // 2, y) for y in range(vh // 2 - 6, vh // 2 + 6)]
        assert any(c[0] > 150 and c[1] < 200 for c in middle), "the tiny capture (red) is in the middle of the white picture"
    assert near(rgb(fr[0], vw, 1, 1), (255, 255, 255)) or w > vw - 4, "and white round it"


def test_a_video_longer_than_a_recording_may_be_is_refused_with_a_sentence_before_anything_is_made(tmp_path):
    ids = [solid_doc("#e02020")] * 70
    dst = str(tmp_path / "v.mp4")
    with pytest.raises(ValueError, match=r"would be 35:00 long.*at most 30:00\. Choose fewer pictures"):
        export.video_from_pictures(ids, dst, seconds_each=30.0, fade=0.0, fps=30)  # 35 minutes
    assert not os.path.exists(dst)
    with pytest.raises(ValueError, match=r"would be 30:30 long, and a video from captures can be at most 30:00"):  # 61 x 30 s used to say 'at most 30' for 30.5 minutes
        export.video_from_pictures([solid_doc("#e02020")] * 61, dst, seconds_each=30.0, fade=0.0, fps=10)
    assert export.MAX_VIDEO_SECONDS == 30 * 60


def test_a_drive_that_is_nearly_full_is_refused_before_a_video_is_started(tmp_path, monkeypatch):
    import shutil
    from collections import namedtuple

    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(10**12, 10**12 - 50 * 1024 * 1024, 50 * 1024 * 1024))
    dst = str(tmp_path / "v.mp4")
    with pytest.raises(OSError, match="not enough free space"):
        export.video_from_pictures([solid_doc("#e02020")], dst, seconds_each=1.0, fade=0.0, fps=10)
    assert not os.path.exists(dst)


def test_the_dialog_says_how_long_the_video_will_be_and_takes_no_ok_when_it_would_be_too_long(qapp):
    import imagedialogs
    from PySide6.QtWidgets import QDialogButtonBox

    entries = [(f"{i:012d}", f"Capture {i}") for i in range(10)]
    dlg = imagedialogs.VideoDialog(entries)
    ok = dlg.buttons.button(QDialogButtonBox.Ok)
    assert "0:30 long" in dlg.length.text() and ok.isEnabled()  # 10 pictures x 3 seconds
    dlg.seconds.setValue(10.0)
    assert "1:40 long" in dlg.length.text()
    many = imagedialogs.VideoDialog([(f"{i:012d}", f"C{i}") for i in range(200)])
    many.seconds.setValue(30.0)
    assert "100:00 long" in many.length.text() and "too long" in many.length.text()
    assert not many.buttons.button(QDialogButtonBox.Ok).isEnabled()
    many.seconds.setValue(5.0)
    assert many.buttons.button(QDialogButtonBox.Ok).isEnabled() and "16:40 long" in many.length.text()
    dlg.close()
    many.close()
