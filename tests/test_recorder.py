"""Screen recording with a made-up screen, made-up sound inputs and a manual clock: the real Media Foundation encoder writes a real MP4 that
is read back. No screen, microphone or camera is touched (the real ones are only used by the Sandbox self test)."""
import array
import math
import os

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage, QPainter

import com
import export
import mf
import recorder
import store
import wasapi


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def screen(color="#3070c0"):
    def grab(rect):
        img = QImage(rect.width(), rect.height(), QImage.Format_RGB32)
        img.fill(QColor(color))
        return img
    return grab


class FakeSource:
    """A sound input that gives a 440 Hz tone (louder for the mic): what it was asked for is visible in `opened`/`closed`."""

    opened = []
    closed = []

    def __init__(self, kind, amp=0.3):
        self.kind = kind
        self.amp = amp
        self.n = 0
        FakeSource.opened.append(kind)

    def read(self):
        frames = 2400
        a = array.array("h")
        for i in range(frames):
            v = int(math.sin(2 * math.pi * 440 * (self.n + i) / 48000) * 32767 * self.amp)
            a.extend((v, v))
        self.n += frames
        return a.tobytes()

    def close(self):
        FakeSource.closed.append(self.kind)


@pytest.fixture(autouse=True)
def fresh_fake():
    FakeSource.opened, FakeSource.closed = [], []


def make(settings, clock, grab=None, factory=FakeSource, cursor=lambda: None, **kw):
    """(`kw`: the pointer, mouse buttons, camera factory and ink a test makes up)"""
    return recorder.Recorder(settings, grab_rect=grab or screen(), cursor=cursor, audio_factory=factory, clock=clock, make_timers=False, **kw)


def run(rec, clock, seconds, step=0.1):
    n = int(round(seconds / step))
    import time

    for _ in range(n):
        clock.advance(step)
        rec.tick()
        while rec._writer is not None and rec._writer.q.qsize() > 2:  # (real beats are a tenth of a second apart: the writer keeps up)
            time.sleep(0.002)


def frames_of(path):
    out = []
    with mf.VideoReader(path, audio=True) as r:
        info = (r.width, r.height, r.duration, r.has_audio)
        while True:
            got = r.read_video()
            if got is None:
                break
            out.append(got)
    return info, out


def px(data, w, x, y):
    o = (y * w + x) * 4
    return data[o + 2], data[o + 1], data[o]  # R, G, B


def finish_and_wait(rec):
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.stop()
    assert got, "stop must emit finished"
    return got[0]


def test_a_recording_is_a_real_mp4_with_every_beat_in_it_and_nothing_left_open():
    live = com.live_count()
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 320, 200), fps=10, countdown=0), clock)
    rec.begin()
    assert rec.state == "recording"
    run(rec, clock, 2.0)
    cid, note = finish_and_wait(rec)
    assert cid and note == "" and rec.state == "done"
    m = store.load_clip_meta(cid)
    assert (m["width"], m["height"], m["fps"]) == (320, 200, 10) and not m["audio"] and 18 <= m["frames"] <= 22
    info, frames = frames_of(store.clip_video(cid))
    assert info[0:2] == (320, 200) and not info[3] and 1.8 <= info[2] / mf.TICKS <= 2.3
    assert len(frames) == m["frames"]
    r, g, b = px(frames[3][0], 320, 160, 100)
    assert abs(r - 0x30) < 12 and abs(g - 0x70) < 12 and abs(b - 0xC0) < 12
    assert os.path.exists(os.path.join(store.clip_path(cid), "thumb.png"))
    assert mf.users() == 0 and com.live_count() == live, com.live_names()


def test_a_hidden_area_is_black_in_the_file_and_the_original_is_never_written():
    clock = Clock()
    s = recorder.RecordSettings(QRect(0, 0, 320, 200), fps=10, countdown=0, hide=[QRect(40, 40, 100, 60)])
    rec = make(s, clock)
    rec.begin()
    run(rec, clock, 1.0)
    cid, _ = finish_and_wait(rec)
    _info, frames = frames_of(store.clip_video(cid))
    data = frames[2][0]
    inside, outside = px(data, 320, 90, 70), px(data, 320, 250, 150)
    assert max(inside) < 40, inside  # black (the encoder blurs the edge a little, not the middle)
    assert outside[2] > 150, outside  # the rest is the screen's blue
    assert store.load_clip_meta(cid)["hide"] == [[40, 40, 100, 60]]
    t = QImage(os.path.join(store.clip_path(cid), "thumb.png"))
    assert QColor(t.pixel(int(90 * t.width() / 320), int(70 * t.height() / 200))).value() < 60  # the preview is sealed too


def test_pause_really_stops_everything_and_the_time_paused_is_cut_out():
    grabbed = []
    base = screen()

    def counting(rect):
        grabbed.append(1)
        return base(rect)

    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock, grab=counting)
    rec.begin()
    run(rec, clock, 0.5)
    taken = len(grabbed)
    rec.pause()
    assert rec.state == "paused"
    run(rec, clock, 30.0, step=0.5)  # half a minute paused
    assert len(grabbed) == taken, "nothing may be grabbed while paused"
    rec.resume()
    run(rec, clock, 0.5)
    cid, _ = finish_and_wait(rec)
    info, frames = frames_of(store.clip_video(cid))
    assert 0.9 <= info[2] / mf.TICKS <= 1.4, info  # about a second, not half a minute
    assert 9 <= len(frames) <= 13


def test_sound_is_off_unless_asked_for_and_the_file_then_has_no_sound_track():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock)
    rec.begin()
    run(rec, clock, 0.5)
    assert rec.sources == [] and FakeSource.opened == []
    cid, _ = finish_and_wait(rec)
    assert frames_of(store.clip_video(cid))[0][3] is False
    assert recorder.RecordSettings(QRect(0, 0, 10, 10)).mic is False and recorder.RecordSettings(QRect(0, 0, 10, 10)).system is False


def test_only_the_asked_for_inputs_are_opened_they_are_closed_at_the_end_and_the_sound_is_in_the_file():
    live = com.live_count()
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True), clock)
    rec.begin()
    assert FakeSource.opened == ["mic"] and len(rec.sources) == 1
    run(rec, clock, 1.5)
    cid, _ = finish_and_wait(rec)
    assert FakeSource.closed == ["mic"] and rec.sources == []
    info, _frames = frames_of(store.clip_video(cid))
    assert info[3] is True
    m = store.load_clip_meta(cid)
    assert m["audio"] and m["mic"] and not m["system"]
    with mf.VideoReader(store.clip_video(cid)) as r:
        total = 0
        while True:
            got = r.read_audio()
            if got is None:
                break
            total += len(got[0]) // 4
    assert 1.2 <= total / 48000 <= 1.9, total
    assert mf.users() == 0 and com.live_count() == live, com.live_names()


def test_both_inputs_are_mixed_and_both_are_closed():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True, system=True), clock)
    rec.begin()
    assert FakeSource.opened == ["mic", "system"]
    run(rec, clock, 0.6)
    finish_and_wait(rec)
    assert sorted(FakeSource.closed) == ["mic", "system"]


def test_an_input_that_cannot_be_opened_stops_the_recording_before_it_starts_and_leaves_nothing_behind():
    live = com.live_count()
    opened = []

    def factory(kind):
        if kind == "system":
            raise wasapi.AudioError("There is no sound output on this computer to record.")
        src = FakeSource(kind)
        opened.append(src)
        return src

    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True, system=True), clock, factory=factory)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()  # (the inputs open when the recording really starts, here at once: the failure is told, nothing is kept)
    assert got and got[0][0] == "" and "There is no sound output on this computer to record." in got[0][1] and got[0][1].startswith("The recording could not start:")
    assert rec.fail_note and rec.state == "done"
    assert FakeSource.closed == ["mic"], "the microphone that was opened is closed again"
    assert not os.path.exists(store.clip_path(rec.clip_id))
    assert mf.users() == 0 and com.live_count() == live, com.live_names()


def test_the_countdown_comes_first_and_stopping_in_it_keeps_nothing():
    clock = Clock()
    grabbed = []
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=3), clock, grab=lambda r: grabbed.append(1) or screen()(r))
    states = []
    rec.state_changed.connect(states.append)
    rec.begin()
    assert rec.state == "countdown" and rec.remaining == 3 and not grabbed
    rec.tick()
    assert not grabbed
    rec._count()
    rec._count()
    assert rec.state == "countdown" and rec.remaining == 1
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.stop()
    assert got == [("", "Canceled before it started.")] and not grabbed
    assert not os.path.exists(store.clip_path(rec.clip_id))
    clock2 = Clock()
    rec2 = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=3), clock2)
    rec2.begin()
    rec2._count(); rec2._count(); rec2._count()
    assert rec2.state == "recording"
    run(rec2, clock2, 0.3)
    assert finish_and_wait(rec2)[0]


def test_a_screen_that_cannot_be_grabbed_for_a_moment_does_not_end_the_recording():
    n = {"i": 0}
    base = screen()

    def flaky(rect):
        n["i"] += 1
        if n["i"] == 4:
            raise ValueError("That area is not on any screen.")
        return base(rect)

    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock, grab=flaky)
    rec.begin()
    run(rec, clock, 1.0)
    cid, note = finish_and_wait(rec)
    assert cid and "could not be taken" in note


def test_nothing_recorded_is_not_kept():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock, grab=lambda r: (_ for _ in ()).throw(ValueError("no screen")))
    rec.begin()
    run(rec, clock, 0.5)
    cid, note = finish_and_wait(rec)
    assert cid == "" and "Nothing was recorded" in note
    assert not os.path.exists(store.clip_path(rec.clip_id))


def test_the_pointer_is_drawn_into_the_picture_where_it_is():
    clock = Clock()
    cur = QImage(10, 10, QImage.Format_ARGB32)
    cur.fill(QColor(255, 0, 0))
    rec = make(recorder.RecordSettings(QRect(100, 50, 160, 100), fps=10, countdown=0, pointer=True), clock, cursor=lambda: (cur, QPoint(150, 100)))
    rec.begin()
    run(rec, clock, 0.6)
    cid, _ = finish_and_wait(rec)
    _i, frames = frames_of(store.clip_video(cid))
    r, g, b = px(frames[2][0], 160, 55, 55)  # (150, 100) on the desktop is (50, 50) in the picture: its middle is at 55
    assert r > 180 and g < 90 and b < 90, (r, g, b)
    clock2 = Clock()
    rec2 = make(recorder.RecordSettings(QRect(100, 50, 160, 100), fps=10, countdown=0, pointer=False), clock2, cursor=lambda: (cur, QPoint(150, 100)))
    rec2.begin()
    run(rec2, clock2, 0.6)
    cid2, _ = finish_and_wait(rec2)
    r, g, b = px(frames_of(store.clip_video(cid2))[1][2][0], 160, 55, 55)
    assert b > 150 and r < 90


def test_a_recording_stops_by_itself_at_the_limit(monkeypatch):
    monkeypatch.setattr(recorder, "MAX_SECONDS", 1)
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 1.5)
    assert got and got[0][0] and "stopped by itself" in got[0][1] and rec.state == "done"


def test_the_bar_shows_what_is_recorded_all_the_time_and_has_pause_and_stop():
    from PySide6.QtWidgets import QApplication  # (the application exists: conftest makes it)

    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=3, mic=True), clock)
    bar = recorder.RecordBar(rec)
    rec.begin()
    bar.refresh()
    assert "starts in 3" in bar.label.text() and "microphone starts with the recording" in bar.label.text() and not bar.pause.isEnabled()
    for _ in range(3):
        rec._count()
    run(rec, clock, 1.2)
    bar.refresh()
    assert bar.label.text().startswith("RECORDING 0:01") and "microphone ON" in bar.label.text() and bar.pause.isEnabled()
    bar.pause.click()
    assert rec.state == "paused" and bar.label.text().startswith("PAUSED") and bar.pause.text() == "Go on"
    bar.pause.click()
    assert rec.state == "recording"
    bar.stop.click()
    assert rec.state == "done"
    bar.beat.stop()
    bar.close()
    plain = recorder.RecordBar(make(recorder.RecordSettings(QRect(0, 0, 10, 10)), clock))
    assert "no sound" in plain.label.text()
    plain.beat.stop()
    plain.close()


def test_no_test_can_open_a_real_sound_device():
    with pytest.raises(RuntimeError, match="real sound device"):
        wasapi.AudioSource("mic")
    clock = Clock()
    rec = recorder.Recorder(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True), grab_rect=screen(), clock=clock, make_timers=False)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()  # (no factory given: the real one is reached when the recording starts, and refused)
    assert got and got[0][0] == "" and "real sound device" in got[0][1]
    assert not os.path.exists(store.clip_path(rec.clip_id)) and mf.users() == 0


# ----
def test_stopping_while_paused_ends_the_file_where_pause_was_pressed():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock)
    rec.begin()
    run(rec, clock, 2.0)
    rec.pause()
    clock.advance(1500)  # twenty-five minutes of thinking about it
    rec.tick()
    cid, note = finish_and_wait(rec)
    assert cid, note
    info, frames = frames_of(store.clip_video(cid))
    assert 1.9 < info[2] / mf.TICKS < 2.3, f"the pause is not in the file ({info[2] / mf.TICKS} s)"
    assert store.load_clip_meta(cid)["duration"] < 2.3 * mf.TICKS


def test_the_microphone_and_the_computers_sound_open_only_when_the_recording_really_starts():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=3, mic=True, system=True), clock)
    rec.begin()
    assert rec.state == "countdown" and FakeSource.opened == [], "nothing is open during the count-down"
    bar = recorder.RecordBar(rec)
    assert "microphone starts with the recording" in bar.label.text()
    rec._count()
    rec._count()
    rec._count()
    assert rec.state == "recording" and sorted(FakeSource.opened) == ["mic", "system"]
    assert "microphone ON" in bar.label.text() or (bar.refresh() or "microphone ON" in bar.label.text())
    finish_and_wait(rec)
    bar.close()


def test_pause_gives_the_inputs_back_and_resume_opens_them_again_and_the_sound_goes_on():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True, system=True), clock)
    rec.begin()
    run(rec, clock, 0.5)
    assert FakeSource.closed == []
    rec.pause()
    assert sorted(FakeSource.closed) == ["mic", "system"] and rec.sources == [], "the inputs are closed while paused (Windows' in-use light goes out)"
    reads_before = len(FakeSource.opened)
    clock.advance(10)
    rec.tick()
    assert len(FakeSource.opened) == reads_before, "nothing is opened while paused"
    rec.resume()
    assert len(FakeSource.opened) == reads_before + 2 and len(rec.sources) == 2
    run(rec, clock, 0.5)
    cid, note = finish_and_wait(rec)
    info, frames = frames_of(store.clip_video(cid))
    assert info[3] and sorted(FakeSource.closed) == ["mic", "mic", "system", "system"]


def test_a_paused_recording_that_is_forgotten_ends_by_itself_and_keeps_what_it_has():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 1.0)
    rec.pause()
    clock.advance(recorder.MAX_SECONDS + 1)
    rec.tick()
    assert got and got[0][0] and "paused for 30 minutes" in got[0][1]


def test_one_input_dropping_out_does_not_skip_the_other_and_the_bar_says_so():
    clock = Clock()

    class Dies(FakeSource):
        def read(self):
            raise OSError("the microphone was unplugged")

    reads = []

    class Counts(FakeSource):
        def read(self):
            reads.append(self.kind)
            return super().read()

    def factory(kind):
        return Dies(kind) if kind == "mic" else Counts(kind)

    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True, system=True), clock, factory=factory)
    rec.begin()
    bar = recorder.RecordBar(rec)
    run(rec, clock, 0.2)
    assert "system" in reads, "the computer's sound is still read on the beat the microphone failed"
    bar.refresh()
    assert "microphone LOST" in bar.label.text() and "computer sound ON" in bar.label.text()
    finish_and_wait(rec)
    bar.close()


def test_a_microphone_that_dropped_out_and_was_opened_again_by_go_on_is_no_longer_called_lost():
    clock = Clock()
    made = []

    class Drops(FakeSource):
        def read(self):
            if self.dead:
                raise OSError("the microphone was unplugged")
            return super().read()

        def __init__(self, kind):
            super().__init__(kind)
            self.dead = len(made) == 0  # the first microphone is unplugged; the one opened again works
            made.append(self)

    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0, mic=True), clock, factory=Drops)
    rec.begin()
    bar = recorder.RecordBar(rec)
    try:
        run(rec, clock, 0.3)
        bar.refresh()
        assert rec.lost == ["mic"] and "microphone LOST" in bar.label.text()
        rec.pause()
        rec.resume()
        run(rec, clock, 0.3)
        bar.refresh()
        assert len(made) == 2 and rec.lost == [], "the microphone that Go on opened is working, so it is not lost"
        assert "microphone ON" in bar.label.text() and "LOST" not in bar.label.text()
    finally:
        finish_and_wait(rec)
        bar.close()


def test_a_write_error_is_seen_at_once_and_the_recording_is_stopped_with_the_reason_and_not_kept_when_the_file_cannot_be_closed():
    clock = Clock()
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 0.5)
    calls = []
    real_add = rec._clip.add

    def broken(img, t, dur):
        calls.append(t)
        raise OSError(28, "There is not enough space on the disk")

    rec._clip.add = broken
    for _ in range(20):
        clock.advance(0.1)
        rec.tick()
        import time as _t
        _t.sleep(0.02)
        if got:
            break
    assert got, "the recorder noticed the error within a few beats and stopped (it did not go on recording for the rest of the half hour)"
    assert "could not be written" in got[0][1] and "not enough space" in got[0][1]


def test_a_failing_preview_picture_never_costs_the_recording(monkeypatch):
    clock = Clock()

    def deny(cid, img):
        raise OSError(32, "The process cannot access the file thumb.png")

    monkeypatch.setattr(store, "write_clip_thumb", deny)
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock)
    rec.begin()
    run(rec, clock, 0.8)
    cid, note = finish_and_wait(rec)
    assert cid, note
    info, frames = frames_of(store.clip_video(cid))
    assert len(frames) >= 6


def test_a_nearly_full_drive_stops_the_recording_that_is_going_on_and_refuses_a_new_one():
    clock = Clock()
    free = [10**12]
    rec = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), clock, disk_free=lambda: free[0])
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 1.0)
    free[0] = 10 * 1024 * 1024
    run(rec, clock, 6.0)
    assert got and got[0][0] and "nearly full" in got[0][1], "what was recorded is kept"
    free[0] = 100 * 1024 * 1024
    again = make(recorder.RecordSettings(QRect(0, 0, 160, 100), fps=10, countdown=0), Clock(), disk_free=lambda: free[0])
    with pytest.raises(OSError, match="not enough free space"):
        again.begin()
    assert store.clip_entries() == [] or len(store.clip_entries()) == 1

