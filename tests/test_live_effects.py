from conftest import as_static
import safetext
"""the halo and ripple round the pointer, marks drawn live, and the camera's picture in a corner of a screen recording. The pictures are
checked as pictures; the recorder runs with a made-up screen, pointer, mouse buttons and camera (nothing real is read, no real camera is opened or
even listed) and the real encoder writes real files that are read back."""
import time

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMessageBox

import export
import liveeffects as fx
import mf
import recorddialogs
import recorder
import recordink
import recordsession
import store
from conftest import noise_image
from test_recorder import Clock, finish_and_wait, frames_of, make, px, run, screen
from test_recording_app import Shield, make_ctl
from test_steps import settle


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


def solid(w, h, color):
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(color))
    return img


def rgb(img, x, y):
    c = QColor(img.pixel(x, y))
    return c.red(), c.green(), c.blue()


def near(c, want, tol=45):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


# ---- the halo and the ripple ----
def test_the_halo_is_a_soft_disc_round_the_pointer_and_nowhere_else():
    img = solid(300, 200, "#102030")
    e = fx.PointerEffects(halo=True)
    e.paint(img, QPoint(1000, 500), 0.0, QPoint(1100, 560))  # the pointer is at (100, 60) of the picture
    assert not near(rgb(img, 100, 60), (0x10, 0x20, 0x30), 20), "no halo at the pointer"
    assert rgb(img, 100, 60)[0] > 0x40 and rgb(img, 100, 60)[1] > 0x40, "the halo is yellow"
    assert near(rgb(img, 250, 180), (0x10, 0x20, 0x30), 2) and near(rgb(img, 100 + fx.HALO_RADIUS + 6, 60), (0x10, 0x20, 0x30), 2)
    other = solid(300, 200, "#102030")
    fx.PointerEffects(halo=True).paint(other, QPoint(0, 0), 0.0, None)  # the pointer cannot be read: nothing is drawn
    assert near(rgb(other, 100, 60), (0x10, 0x20, 0x30), 2)
    off = solid(300, 200, "#102030")
    fx.PointerEffects(halo=False, ripple=False).paint(off, QPoint(0, 0), 0.0, QPoint(100, 60))
    assert near(rgb(off, 100, 60), (0x10, 0x20, 0x30), 2)


def ring_pixels(img, bg, center, r_min, r_max):
    """How many pixels at distances r_min..r_max from the center differ from the background."""
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            d = ((x - center[0]) ** 2 + (y - center[1]) ** 2) ** 0.5
            if r_min <= d <= r_max and not near(rgb(img, x, y), bg, 25):
                n += 1
    return n


def test_a_ripple_spreads_from_the_place_of_a_press_fades_and_ends():
    bg = (0x10, 0x20, 0x30)
    e = fx.PointerEffects(ripple=True)
    e.feed(1.0, QPoint(150, 100), fx.LEFT)  # a press
    young, older = solid(300, 200, "#102030"), solid(300, 200, "#102030")
    e.paint(young, QPoint(0, 0), 1.05, QPoint(150, 100))
    e.paint(older, QPoint(0, 0), 1.45, QPoint(150, 100))
    assert ring_pixels(young, bg, (150, 100), 0, 24) > 20 and ring_pixels(young, bg, (150, 100), 60, 200) == 0
    assert ring_pixels(older, bg, (150, 100), 28, 60) > 20, "the ring grows"
    assert ring_pixels(older, bg, (150, 100), 0, 14) == 0, "and leaves the middle"
    gone = solid(300, 200, "#102030")
    e.paint(gone, QPoint(0, 0), 1.0 + fx.RIPPLE_SECONDS + 0.01, QPoint(150, 100))
    assert ring_pixels(gone, bg, (150, 100), 0, 200) == 0 and not e._ripples


def test_a_held_button_makes_one_ripple_and_each_button_its_own_color():
    e = fx.PointerEffects(ripple=True)
    e.feed(1.0, QPoint(10, 10), fx.LEFT)
    e.feed(1.1, QPoint(10, 10), fx.LEFT)  # still held: no second ring
    e.feed(1.2, QPoint(10, 10), fx.LEFT | fx.RIGHT)  # a second button goes down: a ring for it
    e.feed(1.3, QPoint(10, 10), 0)
    e.feed(1.4, QPoint(10, 10), fx.LEFT)  # let go and pressed again: a new ring
    assert [bit for _t, _p, bit in e._ripples] == [fx.LEFT, fx.RIGHT, fx.LEFT]
    quiet = fx.PointerEffects(ripple=False)
    quiet.feed(1.0, QPoint(10, 10), fx.LEFT)
    assert not quiet._ripples
    nopos = fx.PointerEffects(ripple=True)
    nopos.feed(1.0, None, fx.LEFT)
    assert not nopos._ripples


# ---- marks drawn live ----
def test_a_pen_mark_is_painted_at_its_points_in_the_chosen_color_then_fades_away():
    ink = fx.Ink(fade=3)
    ink.color = "green"
    ink.begin(QPoint(1010, 510), 10.0)
    ink.extend(QPoint(1060, 510))
    ink.end(QPoint(1110, 510), 10.5)
    from PySide6.QtGui import QPainter

    def paint(now):
        img = solid(300, 200, "#000000")
        p = QPainter(img)
        ink.paint(p, QPoint(1000, 500), now)
        p.end()
        return img

    fresh = paint(11.0)
    assert near(rgb(fresh, 60, 10), (52, 199, 89), 30) and near(rgb(fresh, 150, 150), (0, 0, 0), 2)
    fading = paint(10.5 + 3 - 0.4)
    assert 20 < rgb(fading, 60, 10)[1] < 190, "the last moments of a mark are spent fading"
    assert not ink.marks or paint(10.5 + 3.1) and not ink.marks, "after its time a mark is gone"
    assert near(rgb(paint(20.0), 60, 10), (0, 0, 0), 2)


def test_marks_stay_when_the_fade_is_zero_until_cleared_and_undo_takes_the_last_one():
    ink = fx.Ink(fade=0)
    for i in range(3):
        ink.begin(QPoint(i * 20, 5), 1.0)
        ink.end(QPoint(i * 20 + 10, 5), 1.0)
    ink.expire(10_000.0)
    assert len(ink.marks) == 3
    ink.undo()
    assert len(ink.marks) == 2
    ink.clear()
    assert ink.marks == []


def test_an_arrow_and_a_box_need_a_drag_and_a_highlighter_is_see_through():
    from PySide6.QtGui import QPainter

    ink = fx.Ink(fade=0)
    ink.tool = "arrow"
    ink.begin(QPoint(50, 50), 0)
    ink.end(QPoint(50, 50), 0)  # a click, no drag
    assert ink.marks == []
    ink.tool = "box"
    ink.color = "blue"
    ink.begin(QPoint(20, 20), 0)
    ink.extend(QPoint(80, 70))
    ink.end(QPoint(100, 90), 0)
    assert len(ink.marks) == 1 and ink.marks[0].points == [QPoint(20, 20), QPoint(100, 90)]
    ink.tool = "highlighter"
    ink.color = "yellow"
    ink.begin(QPoint(10, 150), 0)
    ink.end(QPoint(200, 150), 0)
    img = solid(300, 200, "#ffffff")
    p = QPainter(img)
    ink.paint(p, QPoint(0, 0), 0.0)
    p.end()
    assert near(rgb(img, 60, 20), (10, 132, 255), 50), "the box's top edge"
    got = rgb(img, 100, 150)
    assert got[0] > 200 and got[2] < 250 and got[2] > 100, "a highlighter lets the page show through"
    assert near(rgb(img, 60, 50), (255, 255, 255), 2), "a box is an outline, not a block"


# ---- the camera's picture ----
def test_the_camera_picture_goes_in_the_chosen_corner_in_its_own_proportions_and_never_covers_more_than_half():
    for corner, (left, top) in {"tl": (True, True), "tr": (False, True), "bl": (True, False), "br": (False, False)}.items():
        r = fx.pip_rect((1000, 600), (640, 480), corner, "medium")
        assert (r.x() < 500) == left and (r.y() < 300) == top, corner
        assert abs(r.width() / r.height() - 640 / 480) < 0.05 and r.right() < 1000 and r.bottom() < 600
    assert fx.pip_rect((1000, 600), (640, 480), "br", "small").width() < fx.pip_rect((1000, 600), (640, 480), "br", "large").width()
    tall = fx.pip_rect((1000, 100), (640, 480), "br", "large")
    assert tall.height() <= 50, "never more than half the height"
    tiny = fx.pip_rect((40, 30), (640, 480), "br", "large")
    assert tiny.isEmpty(), "a recorded area this small gets no camera picture at all"
    for frame in ((16, 16), (40, 30), (63, 200), (200, 47)):
        assert fx.pip_rect(frame, (640, 480), "br", "large").isEmpty(), frame
    for frame in ((64, 48), (80, 60), (100, 400), (400, 100), (1000, 600)):  # never more than half the frame in EITHER direction
        for cam in ((640, 480), (480, 640), (1920, 1080), (100, 100)):
            r = fx.pip_rect(frame, cam, "br", "large")
            assert r.width() <= frame[0] // 2 and r.height() <= frame[1] // 2 and r.left() >= 0 and r.top() >= 0 and r.right() < frame[0] and r.bottom() < frame[1], (frame, cam, r)
    blank = solid(40, 30, "#000000")
    fx.draw_pip(blank, solid(160, 120, "#20c020"), "br", "large")
    assert near(rgb(blank, 20, 15), (0, 0, 0), 2), "nothing is drawn on a picture too small for it"


def test_draw_pip_paints_the_camera_into_the_corner_only_and_none_draws_nothing():
    img = solid(400, 300, "#000000")
    fx.draw_pip(img, solid(160, 120, "#20c020"), "br", "medium")
    r = fx.pip_rect((400, 300), (160, 120), "br", "medium")
    assert near(rgb(img, r.center().x(), r.center().y()), (0x20, 0xc0, 0x20), 30) and near(rgb(img, 20, 20), (0, 0, 0), 2)
    blank = solid(400, 300, "#000000")
    fx.draw_pip(blank, None)
    fx.draw_pip(blank, QImage())
    assert near(rgb(blank, r.center().x(), r.center().y()), (0, 0, 0), 2)


# ---- in the recording ----
class FakeCamera:
    made = []

    def __init__(self, index, color="#20c020", dies=False):
        self.index, self.color, self.closed, self.error = index, color, False, ""
        self._alive = True
        self.dies = dies
        FakeCamera.made.append(self)

    @property
    def alive(self):
        return self._alive and not self.closed

    def latest(self):
        if self.dies:
            self._alive, self.error = False, "the cable was pulled"
        return solid(160, 120, self.color)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fresh_cameras():
    FakeCamera.made = []


def rec_settings(**kw):
    return recorder.RecordSettings(QRect(0, 0, 320, 200), fps=10, countdown=0, pointer=False, **kw)


def record_frames(settings, clock, seconds=1.0, **kw):
    r = make(settings, clock, **kw)
    r.begin()
    run(r, clock, seconds)
    cid, note = finish_and_wait(r)
    assert cid, note
    info, frames = frames_of(store.clip_video(cid))
    return r, info, frames, note


def test_a_halo_and_a_ring_are_in_the_video_where_the_pointer_was_and_after_the_click_only():
    clock = Clock()
    presses = []

    def buttons():
        return fx.LEFT if presses and presses[0] - 0.01 <= clock() < presses[0] + 0.09 else 0  # (held for exactly one beat)

    presses.append(clock() + 0.5)
    s = rec_settings(halo=True, ripple=True)
    r, info, frames, _ = record_frames(s, clock, 1.2, pointer=lambda: QPoint(100, 80), buttons=buttons)
    w = info[0]
    first, later = frames[1][0], frames[7][0]
    bg = (0x30, 0x70, 0xc0)
    assert not near(px(first, w, 100, 80), bg, 25), "the halo is there from the start"
    assert near(px(first, w, 100, 80 + 38), bg, 20), "no ring before the click"
    assert any(not near(px(later, w, 100 + dx, 80), bg, 25) for dx in range(18, 46)), "a ring spreads after the click"


def test_a_cover_is_black_over_a_halo_a_mark_and_the_camera():
    clock = Clock()
    hide = [(60, 40, 80, 80), (200, 120, 110, 70)]
    ink = fx.Ink(fade=0)
    ink.color = "red"
    ink.begin(QPoint(70, 60), clock())
    ink.end(QPoint(130, 100), clock())
    s = rec_settings(halo=True, camera=0, camera_corner="br", camera_size="large", hide=hide, ink=True, ink_fade=0)
    r, info, frames, _ = record_frames(s, clock, 0.6, pointer=lambda: QPoint(100, 80), ink=ink, camera_factory=lambda i: FakeCamera(i))
    w = info[0]
    f = frames[3][0]
    assert near(px(f, w, 100, 80), (0, 0, 0), 12), "the halo and the mark under a cover are black"
    assert near(px(f, w, 255, 155), (0, 0, 0), 12), "the camera's picture under a cover is black"
    assert near(px(f, w, 30, 20), (0x30, 0x70, 0xc0), 25)


def test_marks_drawn_live_are_in_the_video_and_gone_after_they_fade():
    clock = Clock()
    ink = fx.Ink(fade=3)
    s = rec_settings(ink=True, ink_fade=3)
    r = make(s, clock, ink=ink)
    r.begin()
    run(r, clock, 0.4)
    ink.color = "red"
    ink.begin(QPoint(40, 40), clock())
    ink.extend(QPoint(100, 40))
    ink.end(QPoint(160, 40), clock())
    run(r, clock, 0.5)
    run(r, clock, 3.4)
    cid, _note = finish_and_wait(r)
    info, frames = frames_of(store.clip_video(cid))
    w = info[0]
    assert near(px(frames[7][0], w, 100, 40), (255, 59, 48), 40), "the mark is in the picture"
    assert near(px(frames[-1][0], w, 100, 40), (0x30, 0x70, 0xc0), 25), "and gone at the end"
    assert near(px(frames[1][0], w, 100, 40), (0x30, 0x70, 0xc0), 25), "and not there before it was drawn"


def test_the_camera_is_in_the_video_in_its_corner_only_when_asked_for_and_is_given_back():
    clock = Clock()
    opened = []

    def factory(i):
        opened.append(i)
        return FakeCamera(i)

    off = rec_settings()
    assert off.camera is None
    r, info, frames, _ = record_frames(off, clock, 0.5, camera_factory=factory)
    assert opened == [] and not FakeCamera.made, "no camera was opened for a recording that did not ask for one"
    on = rec_settings(camera=2, camera_corner="tl", camera_size="large")
    r, info, frames, _ = record_frames(on, clock, 0.6, camera_factory=factory)
    w = info[0]
    rect = fx.pip_rect((info[0], info[1]), (160, 120), "tl", "large")
    assert opened == [2]
    assert near(px(frames[2][0], w, rect.center().x(), rect.center().y()), (0x20, 0xc0, 0x20), 30)
    assert near(px(frames[2][0], w, w - 30, info[1] - 30), (0x30, 0x70, 0xc0), 25)
    assert FakeCamera.made[0].closed, "the camera is let go when the recording ends"


def test_pause_gives_the_camera_back_and_resume_opens_it_again():
    clock = Clock()
    s = rec_settings(camera=0)
    r = make(s, clock, camera_factory=lambda i: FakeCamera(i))
    r.begin()
    run(r, clock, 0.3)
    r.pause()
    assert FakeCamera.made[0].closed and r.camera is None
    clock.advance(5)
    run(r, clock, 0.2)
    assert len(FakeCamera.made) == 1, "nothing is opened while paused"
    r.resume()
    assert len(FakeCamera.made) == 2 and not FakeCamera.made[1].closed
    run(r, clock, 0.3)
    finish_and_wait(r)
    assert FakeCamera.made[1].closed


def test_a_camera_that_will_not_open_stops_the_recording_from_starting_and_leaves_nothing(tmp_path):
    clock = Clock()

    def broken(i):
        raise mf.MediaError("that camera is not there any more")

    from test_recorder import FakeSource

    FakeSource.opened, FakeSource.closed = [], []
    s = rec_settings(camera=0, mic=True)
    r = make(s, clock, camera_factory=broken)
    got = []
    r.finished.connect(lambda cid, note: got.append((cid, note)))
    r.begin()  # (the camera and the microphone open when the recording really starts: a camera that will not open ends it there, with the reason)
    assert got and got[0][0] == "" and "that camera is not there any more" in got[0][1]
    assert FakeSource.closed == ["mic"], "the microphone opened for it is closed again"
    assert store.clip_entries() == [] and r.camera is None


def test_a_camera_that_goes_away_while_recording_is_noted_and_the_recording_goes_on():
    clock = Clock()
    s = rec_settings(camera=0)
    r = make(s, clock, camera_factory=lambda i: FakeCamera(i, dies=True))
    r.begin()
    run(r, clock, 0.8)
    cid, note = finish_and_wait(r)
    assert cid and "The camera stopped (the cable was pulled)" in note
    assert FakeCamera.made[0].closed


def test_a_camera_that_cannot_be_opened_again_after_a_pause_is_noted():
    clock = Clock()
    calls = []

    def factory(i):
        calls.append(i)
        if len(calls) > 1:
            raise mf.MediaError("busy")
        return FakeCamera(i)

    r = make(rec_settings(camera=0), clock, camera_factory=factory)
    r.begin()
    run(r, clock, 0.3)
    r.pause()
    r.resume()
    run(r, clock, 0.3)
    cid, note = finish_and_wait(r)
    assert cid and "could not be opened again (busy)" in note


def test_the_bar_says_when_the_camera_is_on_and_has_a_draw_button_only_when_drawing_was_asked_for(tmp_path):
    clock = Clock()
    r = make(rec_settings(camera=0, ink=True), clock, camera_factory=lambda i: FakeCamera(i))
    r.begin()
    bar = recorder.RecordBar(r)
    bar.show()
    assert "camera ON" in bar.label.text() and bar.draw.isVisible()
    r.pause()
    bar.refresh()
    assert "camera off" in bar.label.text(), "while paused the camera is not on, and the bar does not say it is"
    r.resume()
    r.stop()
    bar.close()
    plain = make(rec_settings(), clock)
    plain.begin()
    b2 = recorder.RecordBar(plain)
    b2.show()
    assert "camera" not in b2.label.text() and not b2.draw.isVisible()
    plain.stop()
    b2.close()


def test_the_settings_keep_what_is_cosmetic_and_never_the_camera():
    s = rec_settings(halo=True, ripple=True, camera=1, ink=True, ink_fade=10)
    assert (s.halo, s.ripple, s.ink, s.ink_fade, s.camera) == (True, True, True, 10, 1)
    assert rec_settings().camera is None
    assert rec_settings(camera=True).camera is None and rec_settings(camera=-1).camera is None
    assert rec_settings(camera_corner="top").camera_corner == "br" and rec_settings(camera_size="huge").camera_size == "medium"
    assert rec_settings(ink_fade=7).ink_fade == 6.0
    d = store.DEFAULT_SETTINGS
    assert (d["record_halo"], d["record_ripple"], d["record_ink"], d["record_ink_fade"]) == (False, False, False, 6)
    assert not [k for k in d if "camera" in k and k not in ("record_camera_corner", "record_camera_size")], "the camera itself is never a setting"


# ---- the drawing window and the dialog ----
def make_session(region=QRect(100, 100, 320, 200), **kw):
    shield = Shield()
    clock = Clock()
    s = recorder.RecordSettings(region, fps=10, countdown=0, pointer=False, ink=True, ink_fade=0, **kw)
    sess = recordsession.RecordSession(s, shield.protect, shield.unprotect, lambda r: noise_image(r.width(), r.height()), lambda: None, None, clock=clock,
                                       make_timers=False, pointer=lambda: None, buttons=lambda: 0)
    return sess, shield, clock


def test_draw_mode_keeps_its_windows_out_of_the_picture_takes_marks_and_clears_them_when_it_ends():
    sess, shield, clock = make_session()
    assert sess.start() == ""
    try:
        sess.bar.draw.setChecked(True)
        assert sess.drawing and sess.overlay is not None and sess.palette is not None
        for w in (sess.overlay, sess.palette):
            assert int(w.winId()) in shield.hidden, "kept out of the picture"
        sess.palette.pick_tool("pen")
        sess.palette.pick_color("blue")
        assert sess.rec.ink.tool == "pen" and sess.rec.ink.color == "blue"
        QTest.mousePress(sess.overlay, Qt.LeftButton, Qt.NoModifier, QPoint(20, 30))
        QTest.mouseMove(sess.overlay, QPoint(60, 30))
        QTest.mouseRelease(sess.overlay, Qt.LeftButton, Qt.NoModifier, QPoint(120, 30))
        marks = sess.rec.ink.marks
        assert len(marks) == 1 and marks[0].color == "blue" and marks[0].points[0] == QPoint(100 + 20, 100 + 30), "the marks are in screen pixels"
        QTest.keyClick(sess.overlay, Qt.Key_Escape)
        assert not sess.drawing and not sess.bar.draw.isChecked() and sess.rec.ink.marks == [], "ending draw mode clears the marks"
    finally:
        sess.rec.stop()
        settle(300)


def test_the_overlay_is_scaled_to_the_screen_pixels_of_the_area():
    from PySide6.QtGui import QPainter

    ink = fx.Ink(fade=0)
    ov = recordink.InkOverlay(ink, QRect(10, 20, 200, 100))
    ov.ratio = 2.0  # (a screen at 200%: one window unit is two screen pixels)
    ov.show()
    QTest.mousePress(ov, Qt.LeftButton, Qt.NoModifier, QPoint(10, 10))
    QTest.mouseRelease(ov, Qt.LeftButton, Qt.NoModifier, QPoint(30, 10))
    assert ink.marks[0].points[0] == QPoint(10 + 20, 20 + 20)
    ov.close()


def test_palette_buttons_choose_the_tool_and_color_and_clear_and_undo():
    ink = fx.Ink(fade=0)
    ov = recordink.InkOverlay(ink, QRect(0, 0, 100, 100))
    pal = recordink.InkPalette(ink, ov)
    pal.tools["arrow"].click()
    pal.colors["yellow"].click()
    assert (ink.tool, ink.color) == ("arrow", "yellow") and pal.tools["arrow"].isChecked() and not pal.tools["pen"].isChecked()
    ink.tool = "pen"
    ink.begin(QPoint(1, 1), 0)
    ink.end(QPoint(9, 9), 0)
    ink.begin(QPoint(1, 5), 0)
    ink.end(QPoint(9, 5), 0)
    done = []
    pal.stopped.connect(lambda: done.append(1))
    [b for b in pal.findChildren(type(pal.tools["pen"])) if b.text() == "Undo"][0].click()
    assert len(ink.marks) == 1
    [b for b in pal.findChildren(type(pal.tools["pen"])) if b.text() == "Clear"][0].click()
    assert ink.marks == []
    [b for b in pal.findChildren(type(pal.tools["pen"])) if b.text() == "Done"][0].click()
    assert done == [1]
    ov.close()
    pal.close()


def test_the_options_window_offers_the_effects_and_the_camera_off_every_time(tmp_path):
    still = noise_image(320, 200)
    d = recorddialogs.RecordDialog(QRect(0, 0, 320, 200), still, {"record_halo": True, "record_ripple": True, "record_ink": True, "record_ink_fade": 10,
                                                                  "record_camera_corner": "tl", "record_camera_size": "large", "camera": 1},
                                   cameras=["Front camera", "USB camera"])
    s = d.result_settings()
    assert (s.halo, s.ripple, s.ink, s.ink_fade, s.camera_corner, s.camera_size) == (True, True, True, 10, "tl", "large")
    assert s.camera is None, "the camera starts off whatever was remembered"
    d.camera.setCurrentIndex(2)
    assert d.result_settings().camera == 1
    none = recorddialogs.RecordDialog(QRect(0, 0, 320, 200), still, {}, cameras=[])
    assert not none.camera.isEnabled() and "none was found" in none.camera.itemText(0) and none.result_settings().camera is None
    d.close()
    none.close()


def test_the_controller_remembers_the_effects_but_not_the_camera_and_opens_the_one_chosen(tmp_path):
    ctl, shield = make_ctl(tmp_path)
    made = []
    ctl._camera_factory = lambda i: (made.append(i), FakeCamera(i))[1]
    ctl._pointer = lambda: QPoint(150, 120)
    ctl._buttons = lambda: 0
    ctl.ask_record_settings = lambda region, still: recorder.RecordSettings(region, fps=10, countdown=0, halo=True, ripple=True, ink=True, ink_fade=3,
                                                                          camera=0, camera_corner="bl", camera_size="small")
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    assert ctl.record_session is not None and made == [0]
    sess = ctl.record_session
    assert sess.bar.draw.isVisible() and "camera ON" in sess.bar.label.text()
    settle(700)
    assert ctl.start("record")
    settle(600)
    saved = store.load_settings()
    assert (saved["record_halo"], saved["record_ripple"], saved["record_ink"], saved["record_ink_fade"]) == (True, True, True, 3)
    assert (saved["record_camera_corner"], saved["record_camera_size"]) == ("bl", "small")
    assert not [k for k in saved if k == "record_camera"], "the camera is not remembered"
    assert FakeCamera.made[0].closed
    meta = store.load_clip_meta(store.clip_entries()[0]["id"])
    assert meta["camera"] is True


# ---- the camera reader (a video file stands in: no real camera is opened or listed) ----
def make_camera_file(tmp_path, color="#2020e0", frames=10):
    path = str(tmp_path / "camera.mp4")
    cw = export.ClipWriter(path, 160, 120, 10)
    img = solid(160, 120, color)
    for i in range(frames):
        cw.add(img, int(i * mf.TICKS / 10), int(mf.TICKS / 10))
    cw.finish()
    return path


def test_a_file_standing_in_for_a_camera_gives_its_latest_small_picture_loops_and_is_given_back(tmp_path):
    import webcam

    cam = webcam.open_file(make_camera_file(tmp_path))
    try:
        for _ in range(100):
            if cam.latest() is not None:
                break
            time.sleep(0.05)
        pic = cam.latest()
        assert pic is not None and (pic.width(), pic.height()) == (160, 120) and near(rgb(pic, 80, 60), (0x20, 0x20, 0xe0), 30)
        time.sleep(1.6)  # (the file is one second long: it goes round again)
        assert cam.alive and cam.frames > 10
        pic.fill(QColor("#000000"))
        assert near(rgb(cam.latest(), 80, 60), (0x20, 0x20, 0xe0), 30), "what a caller does to a picture does not reach the camera's own"
    finally:
        cam.close()
    assert not cam._thread.is_alive()


def test_asking_which_cameras_exist_never_fails_and_opening_one_in_a_test_is_refused_and_leaves_nothing():
    import webcam

    assert webcam.cameras() == []  # (the listing is refused in tests, which is answered as 'none')
    users = mf.users()
    with pytest.raises(RuntimeError):
        webcam.open_camera(0)
    assert mf.users() == users, "a camera that would not open still let Media Foundation go"


def test_a_big_camera_picture_is_kept_small(tmp_path):
    import webcam

    path = str(tmp_path / "big.mp4")
    cw = export.ClipWriter(path, 1280, 720, 10)
    img = solid(1280, 720, "#20c020")
    for i in range(4):
        cw.add(img, int(i * mf.TICKS / 10), int(mf.TICKS / 10))
    cw.finish()
    cam = webcam.open_file(path)
    try:
        for _ in range(100):
            if cam.latest() is not None:
                break
            time.sleep(0.05)
        assert cam.latest().width() == webcam.MAX_WIDTH
    finally:
        cam.close()


def test_the_bar_is_raised_above_the_drawing_windows_so_that_a_recorded_area_over_it_cannot_make_pause_and_stop_draw():
    sess, shield, clock = make_session()
    assert sess.start() == ""
    try:
        raised = []
        real = sess.bar.raise_
        sess.bar.raise_ = lambda: (raised.append(1), real())
        sess.bar.draw.setChecked(True)
        assert sess.drawing and raised, "the bar is raised after the overlay and the palette were"
    finally:
        sess.rec.stop()
        settle(300)


def test_the_pen_is_put_away_the_instant_stop_is_pressed_not_when_the_file_has_been_saved():
    sess, shield, clock = make_session()
    assert sess.start() == ""
    sess.bar.draw.setChecked(True)
    handles = [int(sess.overlay.winId()), int(sess.palette.winId())]
    assert sess.drawing
    seen = []
    sess.rec.state_changed.connect(lambda state: seen.append((state, sess.drawing, sess.overlay is None, sess.palette is None)))
    sess.rec.ink.begin(QPoint(150, 150), clock())
    sess.rec.ink.end(QPoint(200, 150), clock())
    clock.advance(0.2)
    sess.rec.tick()
    sess.rec.stop()
    settle(300)
    assert ("stopping", False, True, True) in seen, "by the time the save begins nothing is left over the area that could take a click: " + str(seen)
    assert [s for s in seen if s[0] == "done"] and not sess.drawing
    for h in handles:
        assert h in shield.shown


def test_stopping_the_recording_while_drawing_closes_the_drawing_windows_and_gives_them_back_to_screen_captures():
    sess, shield, clock = make_session()
    assert sess.start() == ""
    sess.bar.draw.setChecked(True)
    handles = [int(sess.overlay.winId()), int(sess.palette.winId())]
    sess.rec.ink.begin(QPoint(150, 150), clock())
    sess.rec.ink.end(QPoint(200, 150), clock())
    clock.advance(0.2)
    sess.rec.tick()
    sess.rec.stop()
    settle(300)
    assert sess.overlay is None and sess.palette is None and sess.rec.ink.marks == []
    for h in handles:
        assert h in shield.shown, "a window that was kept out of the picture is given back when the recording is over"
