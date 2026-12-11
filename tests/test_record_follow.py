"""A recording whose area follows a window: the recorder asks a made-up 'where is the window now' once a beat, grabs the area there with the
same size, and ends the recording with a plain sentence (keeping what it has) when the window is closed or minimized. A made-up desktop and manual
clock; the real encoder writes real files that are read back. No screen is touched."""
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage

import recorder
import store
from test_recorder import Clock, finish_and_wait, frames_of, make, px, run

RED, BLUE = (0xC0, 0x30, 0x30), (0x30, 0x30, 0xC0)
BOUNDS = QRect(0, 0, 1000, 600)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))


def desktop(log):
    """A desktop that is red left of x=300 and blue right of it; like the real grab it gives only the part that is on the screen."""
    def grab(rect):
        log.append(QRect(rect))
        r = rect.intersected(BOUNDS)
        img = QImage(r.width(), r.height(), QImage.Format_RGB32)
        img.fill(QColor("#c03030") if rect.x() < 300 else QColor("#3030c0"))
        return img
    return grab


def near(c, want, tol=30):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


class Where:
    """A window that can be moved, resized, minimized and closed."""

    def __init__(self, rect):
        self.rect, self.calls, self.raises = (None if rect is None else QRect(rect)), 0, False

    def __call__(self):
        self.calls += 1
        if self.raises:
            raise OSError("Windows would not say")
        return None if self.rect is None else QRect(self.rect)


def start(where, clock, grab=None, **kw):
    log = []
    s = recorder.RecordSettings(QRect(100, 50, 320, 200), fps=10, countdown=0, pointer=False, **kw)
    rec = make(s, clock, grab=grab or desktop(log), follow=where)
    rec.begin()
    return rec, log


def test_the_area_follows_the_window_when_it_is_moved_and_keeps_its_size():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, log = start(where, clock)
    run(rec, clock, 1.0)
    where.rect = QRect(500, 320, 320, 200)  # dragged to the right and down
    run(rec, clock, 1.0)
    cid, note = finish_and_wait(rec)
    assert cid and note == ""
    assert log[0] == QRect(100, 50, 320, 200) and log[-1] == QRect(500, 320, 320, 200)
    assert {(r.width(), r.height()) for r in log} == {(320, 200)}, "the picture never changes size"
    info, frames = frames_of(store.clip_video(cid))
    assert info[0:2] == (320, 200)
    assert near(px(frames[2][0], 320, 160, 100), RED) and near(px(frames[-3][0], 320, 160, 100), BLUE), "the picture is what was where the window was"
    assert store.load_clip_meta(cid)["width"] == 320 and len(frames) >= 18


def test_a_window_that_is_resized_is_still_recorded_at_the_size_it_started_with():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, log = start(where, clock)
    run(rec, clock, 0.5)
    where.rect = QRect(120, 60, 600, 400)  # made bigger: only its place is followed
    run(rec, clock, 0.5)
    cid, _note = finish_and_wait(rec)
    assert log[-1] == QRect(120, 60, 320, 200)
    assert frames_of(store.clip_video(cid))[0][0:2] == (320, 200)


def test_a_window_that_is_closed_ends_the_recording_with_a_sentence_and_what_was_recorded_is_kept():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, log = start(where, clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    run(rec, clock, 0.8)
    taken, asked = len(log), where.calls
    where.rect = None  # closed
    run(rec, clock, 2.0)
    assert rec.state == "done" and len(got) == 1, "it stopped by itself, once"
    cid, note = got[0]
    assert cid and note == "The window was closed, so the recording stopped."
    assert len(log) == taken, "nothing is grabbed once the window is gone"
    assert where.calls == asked + 1, "and the window is not asked about again"
    info, frames = frames_of(store.clip_video(cid))
    assert len(frames) >= 7 and info[2] / 10_000_000 < 1.3, "what was recorded before is kept, and nothing after the window was gone"


def test_a_window_that_is_minimized_ends_the_recording_with_its_own_sentence():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, _log = start(where, clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    run(rec, clock, 0.6)
    where.rect = QRect()  # (an empty rectangle: minimized)
    run(rec, clock, 0.3)
    assert got and got[0][0] and got[0][1] == "The window was minimized, so the recording stopped."


def test_a_window_that_cannot_be_asked_about_counts_as_gone():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, _log = start(where, clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    run(rec, clock, 0.5)
    where.raises = True
    run(rec, clock, 0.3)
    assert got and got[0][0] and "closed" in got[0][1]


def test_a_window_gone_before_the_first_picture_keeps_nothing_and_says_so():
    clock, where = Clock(), Where(None)
    log = []
    rec = make(recorder.RecordSettings(QRect(100, 50, 320, 200), fps=10, countdown=0, pointer=False), clock, grab=desktop(log), follow=where)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()  # (the first beat is taken at once)
    assert rec.state == "done"
    assert got and got[0][0] == "" and "closed" in got[0][1] and "Nothing was recorded" in got[0][1]
    assert log == [] and store.clip_entries() == []


def test_a_window_hanging_over_the_edge_does_not_stretch_the_picture_and_the_last_whole_one_stays():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, log = start(where, clock)
    run(rec, clock, 0.5)
    where.rect = QRect(800, 50, 320, 200)  # 120 pixels of it are off the right edge of the screen
    run(rec, clock, 0.5)
    where.rect = QRect(600, 50, 320, 200)  # back on the screen
    run(rec, clock, 0.5)
    cid, note = finish_and_wait(rec)
    assert cid and "partly off its screen" in note
    info, frames = frames_of(store.clip_video(cid))
    assert info[0:2] == (320, 200)
    assert near(px(frames[2][0], 320, 160, 100), RED)
    assert near(px(frames[8][0], 320, 160, 100), RED) and near(px(frames[8][0], 320, 300, 20), RED), "no stretched blue picture in between"
    assert near(px(frames[-2][0], 320, 160, 100), BLUE), "and it goes on when the window is back"


def test_nothing_is_asked_or_grabbed_while_paused_and_the_window_is_found_again_on_resume():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    rec, log = start(where, clock)
    run(rec, clock, 0.5)
    rec.pause()
    asked, taken = where.calls, len(log)
    where.rect = QRect(500, 320, 320, 200)
    run(rec, clock, 5.0, step=0.5)
    assert where.calls == asked and len(log) == taken
    rec.resume()
    run(rec, clock, 0.5)
    assert log[-1] == QRect(500, 320, 320, 200)
    cid, _note = finish_and_wait(rec)
    assert cid


def test_the_pointer_and_the_covers_are_placed_from_the_window_not_from_the_screen():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    cur = QImage(12, 12, QImage.Format_ARGB32)
    cur.fill(QColor("#00ff00"))
    log = []
    s = recorder.RecordSettings(QRect(100, 50, 320, 200), fps=10, countdown=0, pointer=True, hide=[QRect(0, 0, 60, 40)])
    rec = make(s, clock, grab=desktop(log), follow=where, cursor=lambda: (cur, QPoint(500 + 100, 320 + 80)))
    rec.begin()
    run(rec, clock, 0.4)
    where.rect = QRect(500, 320, 320, 200)  # the pointer is 100 right and 80 down inside the window's new place
    run(rec, clock, 0.4)
    cid, _note = finish_and_wait(rec)
    _info, frames = frames_of(store.clip_video(cid))
    last = frames[-1][0]
    assert near(px(last, 320, 105, 85), (0, 255, 0), 40), "the pointer is drawn where it is inside the window"
    assert max(px(last, 320, 20, 15)) < 40, "the cover is on the same part of the window wherever it is"
    assert not near(px(frames[1][0], 320, 105, 85), (0, 255, 0), 40), "and was not there before the window moved under it"


def test_a_recording_without_a_window_to_follow_is_the_same_as_before():
    clock = Clock()
    log = []
    s = recorder.RecordSettings(QRect(100, 50, 320, 200), fps=10, countdown=0, pointer=False)
    rec = make(s, clock, grab=desktop(log))
    assert rec.follow is None
    rec.begin()
    run(rec, clock, 0.5)
    cid, note = finish_and_wait(rec)
    assert cid and note == "" and set(map(tuple, ((r.x(), r.y()) for r in log))) == {(100, 50)}


def test_the_halo_follows_the_pointer_inside_the_moved_window():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))
    log = []
    s = recorder.RecordSettings(QRect(100, 50, 320, 200), fps=10, countdown=0, pointer=False, halo=True)
    rec = make(s, clock, grab=desktop(log), follow=where, pointer=lambda: QPoint(600, 400), buttons=lambda: 0)  # the pointer stays at one place on the desktop
    rec.begin()
    run(rec, clock, 0.4)
    where.rect = QRect(500, 320, 320, 200)  # now it is 100 right and 80 down inside the window
    run(rec, clock, 0.4)
    cid, _note = finish_and_wait(rec)
    _info, frames = frames_of(store.clip_video(cid))
    assert not near(px(frames[-1][0], 320, 100, 80), BLUE, 40), "the yellow disc is where the pointer is inside the window now"
    assert near(px(frames[1][0], 320, 100, 80), RED), "and it was not there while the pointer was outside the window"


def test_a_window_whose_middle_is_off_every_screen_is_the_partly_off_case_and_no_earlier_note_is_lost():
    clock, where = Clock(), Where(QRect(100, 50, 320, 200))

    def grab(rect):
        if rect.x() > 400:
            raise ValueError("That area is not on any screen.")
        return desktop([])(rect)

    rec, _log = start(where, clock, grab=grab)
    rec.note = "An earlier sentence."
    run(rec, clock, 0.5)
    where.rect = QRect(900, 50, 320, 200)
    run(rec, clock, 0.5)
    where.rect = QRect(950, 50, 320, 200)
    run(rec, clock, 0.5)
    assert rec.note.startswith("An earlier sentence.") and rec.note.count("partly off its screen") == 1 and "could not be taken" not in rec.note
    finish_and_wait(rec)
