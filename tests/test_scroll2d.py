"""Scrolling both ways (GridRun): a made-up large picture shown through a window that moves over it, as in the other scrolling tests. The result is compared
pixel for pixel with the picture itself."""
import time

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

import scrolling
from conftest import noise_image
from scrolling import GridRun

WIN_W, WIN_H = 160, 200
V_UNIT, H_UNIT = 40, 25  # pixels one wheel notch moves the content (a vertical step is 3 notches: 120 of the 200 rows; a sideways notch is a sixth of the width)


class World:
    """A window showing `content` through a viewport; scroll(direction, notches) moves it like a wheel does (clamped at the ends); `fixed_header` rows at the top do not scroll."""

    def __init__(self, content: QImage, header: int = 0, post_works: bool = True, v_unit: int = V_UNIT, h_unit: int = H_UNIT, slow_first: tuple = ()):
        self.content, self.header = content, header
        self.x = self.y = 0
        self.post_works = post_works
        self.slow_first = list(slow_first)  # directions whose first posted turn shows in the picture only one picture later (a window slow to answer)
        self.late = []
        self.v_unit, self.h_unit = v_unit, h_unit
        self.calls = []       # (way, direction, notches)
        self.grabs = 0

    def grab(self) -> QImage:
        self.grabs += 1
        out = QImage(WIN_W, WIN_H, QImage.Format_ARGB32)
        out.fill(0xFFFFFFFF)
        p = QPainter(out)
        if self.header:
            p.fillRect(0, 0, WIN_W, self.header, 0xFF336699)
        body = WIN_H - self.header
        p.drawImage(0, self.header, self.content.copy(self.x, self.y, WIN_W, min(body, self.content.height() - self.y)))
        p.end()
        late, self.late = self.late, []
        for direction, notches in late:  # (the turn that was slow to show: it shows from the next picture on)
            self._move(direction, notches)
        return out

    def _move(self, direction, notches):
        if direction in ("down", "up"):
            top = max(0, self.content.height() - (WIN_H - self.header))
            self.y = max(0, min(top, self.y + (notches if direction == "down" else -notches) * self.v_unit))
        else:
            self.x = max(0, min(max(0, self.content.width() - WIN_W), self.x + (notches if direction == "right" else -notches) * self.h_unit))

    def post(self, direction, notches):
        self.calls.append(("post", direction, notches))
        if direction in self.slow_first:
            self.slow_first.remove(direction)
            self.late.append((direction, notches))
        elif self.post_works:
            self._move(direction, notches)
        return True

    def real(self, direction, notches):
        self.calls.append(("real", direction, notches))
        self._move(direction, notches)
        return True

    def run(self, **kw) -> GridRun:
        return GridRun(self.grab, self.post, self.real, **kw)


def drive(run: GridRun, limit=4000):
    """Steps the run to its end (the screen's timer does this); while a column is being joined in the worker thread a step only looks at whether it is done."""
    n = 0
    while run.step():
        if run._wait is not None:
            time.sleep(0.002)
        else:
            n += 1
        assert n < limit, "the run did not end"
    return n


def expected(content: QImage, header: int = 0) -> QImage:
    if not header:
        return content
    out = QImage(content.width(), content.height() + header, QImage.Format_ARGB32)
    p = QPainter(out)
    p.fillRect(0, 0, out.width(), header, 0xFF336699)
    p.drawImage(0, header, content)
    p.end()
    return out


def test_a_page_wider_and_taller_than_the_window_is_joined_into_the_whole_page():
    content = noise_image(500, 700, seed=11)
    w = World(content)
    run = w.run()
    drive(run)
    out = run.result()
    assert out == content and out.size() == content.size()
    assert run.reason == "end" and run.join_note() == "" and run.joined_columns == 5
    assert len(run.frames) == 5 and run.taken > 5  # one first picture per column kept, every picture counted


def test_the_window_is_scrolled_to_the_top_left_first():
    content = noise_image(500, 700, seed=12)
    w = World(content, v_unit=10, h_unit=10)  # (fifteen notches are 150 pixels: going home takes several turns)
    w.x, w.y = 340, 450  # the person had scrolled it somewhere
    run = w.run()
    drive(run)
    assert run.result() == content
    assert len([c for c in w.calls if c[1] == "up"]) >= 3 and len([c for c in w.calls if c[1] == "left"]) >= 2
    dirs = [c[1] for c in w.calls]
    first_left, first_down = dirs.index("left"), dirs.index("down")
    assert dirs[0] == "up" and set(dirs[:first_left]) == {"up"}, "up first"
    assert set(dirs[first_left:first_down]) == {"left"} and first_down > first_left, "then left, and only then the first column goes down"


def test_a_page_that_is_only_taller_is_one_column():
    content = noise_image(WIN_W, 650, seed=13)
    w = World(content)
    run = w.run()
    drive(run)
    out = run.result()
    assert out == content and run.reason == "end" and run.joined_columns == 1 and run.join_note() == ""
    assert len(run.frames) == 1


def test_a_page_that_is_only_wider_is_joined_sideways():
    content = noise_image(520, WIN_H, seed=14)
    w = World(content)
    run = w.run()
    drive(run)
    out = run.result()
    assert out == content and run.reason == "end" and run.join_note() == ""
    assert run.joined_columns == len(run.frames) >= 3


def test_a_page_that_fits_the_window_is_one_picture_and_says_nothing_moved():
    content = noise_image(WIN_W, WIN_H, seed=15)
    w = World(content)
    run = w.run()
    drive(run)
    assert run.result() == content and run.reason == "end" and run.taken == 1 and run.joined_columns == 1


def test_a_page_a_little_wider_than_the_window_stops_early_with_two_columns():
    content = noise_image(WIN_W + 30, 450, seed=16)
    w = World(content)
    run = w.run()
    drive(run)
    assert run.result() == content and run.joined_columns == 2 and run.reason == "end"


def test_a_sideways_step_is_most_of_a_page_not_a_notch():
    content = noise_image(900, 260, seed=17)
    w = World(content)
    run = w.run()
    drive(run)
    assert run.result() == content
    rights = [c[2] for c in w.calls if c[1] == "right"]
    assert rights[0] == 1, "the first sideways turn is one notch: that measures how far a notch goes"
    assert max(rights) * H_UNIT >= 0.4 * WIN_W and max(rights) * H_UNIT <= 0.85 * WIN_W
    assert len(run.frames) <= 9  # (steps of one notch would have needed 33 columns)


def test_a_header_that_does_not_scroll_is_in_the_picture_once():
    content = noise_image(500, 600, seed=18)
    w = World(content, header=20)
    run = w.run()
    drive(run)
    out = run.result()
    assert out == expected(content, 20)


def test_stop_in_the_first_column_keeps_what_was_taken():
    content = noise_image(500, 900, seed=19)
    w = World(content)
    run = w.run()
    for _ in range(40):
        run.step()
        if run.taken >= 3:
            break
    run.stop()
    out = run.result()
    assert run.reason == "stopped" and out.width() == WIN_W and WIN_H < out.height() < 900
    assert out == content.copy(0, 0, WIN_W, out.height())


def test_stop_in_a_later_column_leaves_that_column_out_and_says_so():
    content = noise_image(500, 700, seed=20)
    w = World(content)
    run = w.run()
    while run.step():
        if len(run.frames) == 3 and run.taken > 0 and run._col is not None and len(run._col.frames) >= 2:
            break
    run.stop()
    out = run.result()
    assert run.reason == "stopped" and len(run.frames) == 3
    assert out == content.copy(0, 0, out.width(), 700) and WIN_W < out.width() < 500
    assert any("not finished" in n for n in run.extra_notes())
    assert out.width() <= 2 * 100 + WIN_W  # (two finished columns, not three)


def test_stop_while_going_home_has_nothing_to_keep():
    content = noise_image(500, 700, seed=21)
    w = World(content)
    w.y = 400
    run = w.run()
    run.step(); run.step()
    run.stop()
    assert run.frames == [] and run.taken == 0


def test_the_column_limit_stops_it_and_says_what_was_kept():
    content = noise_image(900, 260, seed=22)
    w = World(content)
    run = w.run(max_columns=3)
    drive(run)
    out = run.result()
    assert run.reason == "limit" and "3 columns" in run.limit_note()
    assert len(run.frames) == 3 and out.height() == 260
    assert out == content.copy(0, 0, out.width(), 260) and WIN_W < out.width() < 900


def test_there_are_at_most_twelve_columns_by_default():
    assert scrolling.MAX_COLUMNS == 12
    content = noise_image(WIN_W + 40 * 80, 120 + 100, seed=23)  # needs far more than 12 columns of 60 px
    w = World(content, h_unit=10)
    run = w.run()
    drive(run)
    out = run.result()
    assert len(run.frames) == 12 and run.reason == "limit" and "12 columns" in run.limit_note()
    assert out.width() > WIN_W and out == content.copy(0, 0, out.width(), content.height())


def test_the_size_limit_stops_it_and_says_so(monkeypatch):
    monkeypatch.setattr(scrolling, "MAX_PIXELS", 3 * WIN_W * 260)  # room for about two and a half windows of this page
    content = noise_image(900, 260, seed=24)
    w = World(content)
    run = w.run()
    drive(run)
    out = run.result()
    assert run.reason == "limit" and "largest size" in run.limit_note()
    assert out.width() * out.height() <= 3 * WIN_W * 260
    assert out == content.copy(0, 0, out.width(), 260)


def test_a_window_that_ignores_posted_wheel_messages_is_scrolled_with_the_pointer_way():
    content = noise_image(420, 600, seed=25)
    w = World(content, post_works=False)
    run = w.run()
    drive(run)
    assert run.result() == content and run.reason == "end"
    assert run._fell_back
    real_calls = [c for c in w.calls if c[0] == "real"]
    assert {c[1] for c in real_calls} >= {"down", "right", "up"}
    first_real = {d: next(i for i, c in enumerate(w.calls) if c[0] == "real" and c[1] == d) for d in ("down", "right")}
    for d in ("down", "right"):  # once the pointer way is the one that works, the posted messages are not tried again before every turn
        assert not any(c[0] == "post" and c[1] == d for c in w.calls[first_real[d] + 1:])
    assert not any(c[0] == "post" and c[1] == "up" for c in w.calls[first_real["down"] + 1:]), "(and going back up uses what was learned going down)"


def test_the_pointer_way_is_not_tried_again_at_the_edges_once_posted_messages_work():
    content = noise_image(420, 600, seed=26)
    w = World(content)
    run = w.run()
    drive(run)
    assert run.result() == content
    # a window already at the top left is "already home": going home never moves the real pointer for it
    assert [c for c in w.calls if c[0] == "real"] == []


def test_a_window_slow_to_answer_gets_one_more_turn_of_waiting_before_the_pointer_way():
    content = noise_image(420, 600, seed=36)
    w = World(content, slow_first=("down", "right"))
    run = w.run()
    drive(run)
    assert run.result() == content
    assert [c[1] for c in w.calls if c[0] == "real"] == [], "(a window slow to answer gets one more turn of waiting, and the pointer is not moved for it)"


def test_going_home_gives_up_after_a_number_of_turns_and_says_so(monkeypatch):
    monkeypatch.setattr(scrolling, "HOME_TURNS", 2)
    content = noise_image(420, 900, seed=37)
    w = World(content, v_unit=2, h_unit=2)
    w.x, w.y = 200, 600
    run = w.run()
    drive(run)
    assert run.result().height() <= 900
    assert any("all the way up" in n for n in run.extra_notes()) and any("all the way left" in n for n in run.extra_notes())


def test_when_one_notch_cannot_be_measured_the_step_is_three_notches(monkeypatch):
    monkeypatch.setattr(scrolling, "sideways_step", lambda a, b: (0, 0))
    content = noise_image(500, WIN_H, seed=38)
    w = World(content)
    run = w.run()
    drive(run)
    rights = [c[2] for c in w.calls if c[1] == "right"]
    assert rights[:3] == [1, 2, 3] and set(rights[2:]) == {3}
    assert run.result() == content


def test_a_page_that_does_not_scroll_down_does_not_move_the_pointer_again_in_every_column():
    content = noise_image(520, WIN_H, seed=39)  # only wider: no turn down ever moves it
    w = World(content)
    run = w.run()
    drive(run)
    assert run.result() == content and len(run.frames) >= 3
    assert len([c for c in w.calls if c[0] == "real" and c[1] == "down"]) == 1, "the pointer way down is tried once, in the first column"


def test_a_stop_while_the_last_column_is_being_joined_keeps_its_own_reason():
    content = noise_image(900, 260, seed=40)
    w = World(content)
    run = w.run(max_columns=1)
    while run._wait is None:
        assert run.step()
    run.stop()  # (the column is being joined, and the one-column limit is reached by the time it is)
    out = run.result()
    assert run.reason == "stopped" and out.width() == WIN_W and out == content.copy(0, 0, WIN_W, 260)


def test_a_column_that_cannot_be_joined_at_all_is_its_first_picture_and_the_note_says_so(monkeypatch):
    content = noise_image(380, 500, seed=41)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames
    seen = {"n": 0}

    def join(joiner, frames):
        if joiner is scrolling.stitch:
            seen["n"] += 1
            if seen["n"] == 2:
                return None, 0, "", scrolling.StitchError("The content moved too far."), ""
        return real(joiner, frames)

    monkeypatch.setattr(scrolling, "join_frames", join)
    drive(run)
    out = run.result()
    note = run.join_note()
    assert "Column 2 could not be joined" in note and "only its first picture is in the result" in note
    assert out.height() == 500, "(a column that failed does not cut the others: they are put where the first 200 rows say they go)"
    assert out.copy(0, 0, WIN_W, 500) == content.copy(0, 0, WIN_W, 500) and "could not be matched below row 200" in note and "cut to the shortest" not in note


@pytest.mark.parametrize("direction", ["up", "right"])  # (going home never uses the pointer way: only the turns after the first column can be left alone by it)
def test_a_turn_the_pointer_way_leaves_alone_is_tried_again_in_every_direction(direction):
    content = noise_image(420, 400, seed=42)
    w = World(content, post_works=False)
    skipped = {"n": 0}

    def real(d, notches):
        if d == direction and skipped["n"] < 2:
            skipped["n"] += 1
            return False
        return World.real(w, d, notches)

    run = GridRun(w.grab, w.post, real)
    drive(run)
    assert run.result() == content and skipped["n"] == 2


def test_no_pointer_way_means_no_pointer_calls():
    content = noise_image(420, 600, seed=27)
    w = World(content)
    run = GridRun(w.grab, w.post, None)
    drive(run)
    assert run.result() == content and not any(c[0] == "real" for c in w.calls)


def test_a_turn_the_pointer_way_leaves_alone_is_tried_again():
    content = noise_image(420, 400, seed=28)
    w = World(content, post_works=False)
    skipped = {"n": 0}

    def real(direction, notches):
        if direction == "down" and skipped["n"] < 2:
            skipped["n"] += 1
            return False
        return World.real(w, direction, notches)

    run = GridRun(w.grab, w.post, real)
    drive(run)
    assert run.result() == content and skipped["n"] == 2


def test_columns_that_cannot_be_joined_say_so_and_keep_the_first_column():
    content = noise_image(900, 260, seed=29)
    w = World(content, h_unit=140)  # one notch is nearly a whole window: two pictures share too little to be joined
    run = w.run()
    drive(run)
    out = run.result()
    note = run.join_note()
    assert note and ("could not be joined" in note or "columns" in note)
    assert out.width() >= WIN_W and out.height() == 260
    assert out.copy(0, 0, WIN_W, 260) == content.copy(0, 0, WIN_W, 260)


def test_a_column_that_could_not_be_checked_is_reported_in_the_join_note(monkeypatch):
    content = noise_image(380, 500, seed=30)
    w = World(content)
    run = w.run()
    real_join = scrolling.join_frames

    def join(joiner, frames):
        got = real_join(joiner, frames)
        if joiner is scrolling.stitch:
            img, n, msg, err, warn = got
            return img, n, msg, err, "2 of the joins between pictures did not line up."
        return got

    monkeypatch.setattr(scrolling, "join_frames", join)
    drive(run)
    out = run.result()
    assert out == content  # (the pictures are right; the warning is what was claimed)
    note = run.join_note()
    assert "Columns 1, 2" in note and "did not line up" in note


def test_columns_of_different_heights_are_cut_to_the_shortest_and_it_is_said():
    content = noise_image(380, 500, seed=31)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames
    seen = {"n": 0}

    def join(joiner, frames):
        got = real(joiner, frames)
        if joiner is scrolling.stitch:
            seen["n"] += 1
            if seen["n"] == 2:
                img, n, msg, err, warn = got
                return img.copy(0, 0, img.width(), img.height() - 30), n, msg, err, warn
        return got

    scrolling.join_frames = join
    try:
        drive(run)
        out = run.result()
    finally:
        scrolling.join_frames = real
    assert out.height() == 500 and out.copy(0, 0, out.width(), 470) == content.copy(0, 0, out.width(), 470)
    assert "Column 2 is shorter than the others (the picture is 500 rows tall)" in run.join_note() and "cut to the shortest" not in run.join_note()


def test_nothing_can_be_scrolled_and_nothing_is_lost():
    content = noise_image(WIN_W, WIN_H, seed=32)
    w = World(content, post_works=False)
    run = w.run()
    drive(run)
    assert run.result() == content and run.taken == 1 and run.reason == "end" and run.joined_columns == 1
    assert {c[1] for c in w.calls if c[0] == "real"} == {"down", "right"}, "going down and sideways were tried with the pointer too before it gave up (going home never is)"
    assert run._way == {"v": None, "h": None}, "nothing is known about this window's scrolling"


def test_the_run_is_over_when_a_picture_cannot_be_taken():
    content = noise_image(500, 700, seed=33)
    w = World(content)
    run = w.run()
    seen = {"n": 0}

    def grab():
        seen["n"] += 1
        if seen["n"] > 12:
            raise OSError("the window closed")
        return w.grab()

    run.grab = grab
    with pytest.raises(OSError):
        drive(run)
    out = run.result()  # (what was taken is kept: the app marks the run done and goes on to join)
    assert out.width() == WIN_W


def test_sideways_step_measures_a_pane_that_stays_out_of_the_width():
    content = noise_image(500, 160, seed=34)
    a = content.copy(0, 0, WIN_W, 160)
    b = content.copy(25, 0, WIN_W, 160)
    s, wide = scrolling.sideways_step(a, b)
    assert s == 25 and wide == WIN_W
    pane = noise_image(40, 160, seed=35)
    pa, pb = QImage(a), QImage(b)
    for img in (pa, pb):
        p = QPainter(img)
        p.drawImage(0, 0, pane)
        p.end()
    s2, wide2 = scrolling.sideways_step(pa, pb)
    assert s2 == 25 and wide2 == WIN_W - 40
    assert scrolling.sideways_step(a, a) == (0, 0)
    band = noise_image(WIN_W, 60, seed=36)  # a header that does not scroll is left out of the matching (taller than the margin that is never looked at)
    ha, hb = QImage(a), QImage(b)
    for img in (ha, hb):
        p = QPainter(img)
        p.drawImage(0, 0, band)
        p.end()
    assert scrolling.sideways_step(ha, hb) == (25, WIN_W)


def test_one_short_column_does_not_cut_the_others_and_is_filled_with_white_below():
    content = noise_image(500, 900, seed=51)
    p = QPainter(content)
    p.fillRect(160, 200, 340, 700, 0xFFFFFFFF)  # a wide header over a narrower body: the columns to the right have nothing below row 200
    p.end()
    w = World(content)
    run = w.run()
    drive(run)
    out = run.result()
    assert out.size() == content.size() and out == content, "every column is in the picture and all 900 rows of the first one"
    assert run.joined_columns == len(run.frames) >= 4 and run.reason == "end"
    note = run.join_note()
    assert "shorter than the others (the picture is 900 rows tall)" in note and "white" in note and ".." not in note, "and the person is told which columns ended early"


def test_going_home_does_not_move_the_real_pointer_for_a_window_that_is_already_at_the_top_left():
    content = noise_image(500, 700, seed=53)
    w = World(content)
    run = w.run()
    drive(run)
    assert run.result() == content
    assert [c for c in w.calls if c[0] == "real"] == []
    first_down = next(i for i, c in enumerate(w.calls) if c[1] == "down")
    assert first_down <= 4, "and it does not wait through extra turns to find out"


class AnimatedWorld(World):
    """A window that animates its sideways scrolling: half of a turn shows in the next picture, the rest in the one after."""

    def __init__(self, *a, share=0.5, **kw):
        super().__init__(*a, **kw)
        self.share = share
        self.pending = []

    def _slide(self, px):
        self.x = max(0, min(max(0, self.content.width() - WIN_W), self.x + px))

    def post(self, direction, notches):
        self.calls.append(("post", direction, notches))
        if direction in ("left", "right"):
            px = notches * self.h_unit * (1 if direction == "right" else -1)
            now = round(px * self.share)
            self._slide(now)
            self.pending.append(px - now)
        else:
            self._move(direction, notches)
        return True

    def grab(self):
        img = super().grab()
        for i, px in enumerate(self.pending):
            self._slide(px)
        self.pending = []
        return img


def test_a_window_that_animates_a_sideways_turn_is_measured_when_it_has_stopped():
    content = noise_image(900, WIN_H, seed=54)
    w = AnimatedWorld(content, share=0.5)
    run = w.run()
    drive(run)
    out = run.result()
    assert out == content and run.joined_columns == len(run.frames) and run.join_note() == ""
    probe = next(c for c in w.calls if c[1] == "right")
    assert probe[2] == 1
    notches = [c[2] for c in w.calls if c[1] == "right" and c[2] > 1]
    assert [c for c in w.calls if c[1] == "left"] == [("post", "left", 15)], "(going home, and no step back: the first measurement was right)"
    assert notches and max(notches) <= 4, "the step is the real one (about 4 notches), not one that was measured while the window was still moving"


def test_a_step_that_overshot_is_taken_back_until_the_columns_overlap(monkeypatch):
    content = noise_image(520, WIN_H, seed=55)
    w = World(content)
    run = w.run()
    real = scrolling.sideways_step
    calls = {"n": 0}

    def step(a, b):
        calls["n"] += 1
        return (5, 160) if calls["n"] == 1 else real(a, b)  # the one-notch measurement says 5 pixels: the step is then far too long

    monkeypatch.setattr(scrolling, "sideways_step", step)
    drive(run)
    out = run.result()
    assert out == content and run.join_note() == ""
    assert len([c for c in w.calls if c[1] == "left"]) >= 2, "the window went back toward the last column (after going home)"


def test_the_sideways_step_has_a_cap(monkeypatch):
    monkeypatch.setattr(scrolling, "sideways_step", lambda a, b: (1, 160) if a.size() == b.size() else (0, 0))
    content = noise_image(900, WIN_H, seed=56)
    w = World(content, h_unit=1)
    run = w.run()
    drive(run)
    assert max(c[2] for c in w.calls if c[1] == "right") <= scrolling.MAX_NOTCHES


def test_the_limit_note_is_only_given_when_the_page_really_goes_on():
    content = noise_image(240, WIN_H, seed=57)  # two columns
    run = World(content).run(max_columns=2)
    drive(run)
    assert run.reason == "end" and run.limit_note() == f"Stopped after {scrolling.MAX_FRAMES} pictures." and run._limit_text == ""
    wide = noise_image(700, WIN_H, seed=58)
    run = World(wide).run(max_columns=2)
    drive(run)
    assert run.reason == "limit" and "the page goes on to the right" in run.limit_note() and "may" not in run.limit_note()


def test_the_notes_of_many_columns_are_short_and_read_as_sentences(monkeypatch):
    content = noise_image(700, 500, seed=59)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames
    seen = {"n": 0}

    def join(joiner, frames):
        if joiner is scrolling.stitch:
            seen["n"] += 1
            if seen["n"] >= 2:
                return None, 0, "", scrolling.StitchError("The content moved too far."), ""
        return real(joiner, frames)

    monkeypatch.setattr(scrolling, "join_frames", join)
    drive(run)
    run.result()
    note = run.join_note()
    assert note.count("could not be joined (") == 1 and "Columns 2," in note, "one sentence for all the columns that failed alike"
    assert ".." not in note and ": The " not in note and "(The " not in note
    assert len(note) < 600


def test_a_summary_cut_for_the_library_stops_at_a_sentence():
    import app as appmod

    text = "One two three. " * 60
    cut = appmod._cut_sentences(text, 100)
    assert len(cut) <= 100 and cut.endswith("three.") and appmod._cut_sentences("short", 100) == "short"
    nodots = "word " * 100
    assert appmod._cut_sentences(nodots, 50).endswith("…") and " " not in appmod._cut_sentences(nodots, 50)[-3:]


@pytest.mark.parametrize("slow", [("up",), ("left",), ("up", "left")])
def test_a_window_slow_to_answer_is_still_taken_home_before_the_columns_begin(slow):
    content = noise_image(900, 1100, seed=61)
    w = World(content, slow_first=slow)
    w.x, w.y = 700, 800  # the person had scrolled it away
    run = w.run()
    drive(run)
    assert run.result() == content and not any(c[0] == "real" for c in w.calls)


def test_a_one_notch_step_that_cannot_be_checked_is_not_taken_back_and_no_column_is_repeated(monkeypatch):
    content = noise_image(520, WIN_H, seed=62)
    w = World(content, h_unit=100)  # one notch is 100 pixels: the step is one notch
    run = w.run()
    real = scrolling.sideways_step
    calls = {"n": 0}

    def step(a, b):
        calls["n"] += 1
        return (100, 160) if calls["n"] == 1 else (0, 0)  # (every later check cannot tell)

    monkeypatch.setattr(scrolling, "sideways_step", step)
    drive(run)
    assert run.result() == content and run.joined_columns == len(run.frames) <= 7
    assert [c for c in w.calls if c[1] == "left"] == [("post", "left", 15)], "only going home: never a step back at one notch"


def test_a_step_back_that_could_not_be_checked_is_for_that_column_only(monkeypatch):
    content = noise_image(900, WIN_H, seed=63)
    w = World(content)
    run = w.run()
    real = scrolling.sideways_step
    calls = {"n": 0}

    def step(a, b):
        calls["n"] += 1
        return real(a, b) if calls["n"] != 2 else (0, 0)  # one check cannot tell

    monkeypatch.setattr(scrolling, "sideways_step", step)
    drive(run)
    rights = [c[2] for c in w.calls if c[1] == "right" and c[2] > 1]
    assert run.result() == content and rights[-1] == max(rights), "the later columns take the measured step again (it grows back, it is not kept short)"


def test_a_failed_column_does_not_cut_the_taller_ones_and_a_few_rows_are_not_a_short_column(monkeypatch):
    content = noise_image(520, 600, seed=64)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames
    seen = {"n": 0}

    def join(joiner, frames):
        got = real(joiner, frames)
        if joiner is scrolling.stitch:
            seen["n"] += 1
            if seen["n"] == 3:  # the third column is 3 rows short: not a short column
                img, n, msg, err, warn = got
                return img.copy(0, 0, img.width(), img.height() - 3), n, msg, err, warn
        return got

    monkeypatch.setattr(scrolling, "join_frames", join)
    drive(run)
    out = run.result()
    assert out.height() == 600 and "shorter" not in run.join_note()


def test_the_warning_of_a_join_ends_with_a_full_stop_and_a_column_that_is_not_in_the_picture_is_not_named(monkeypatch):
    content = noise_image(420, 500, seed=65)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames

    def join(joiner, frames):
        got = real(joiner, frames)
        img, n, msg, err, warn = got
        return img, n, msg, err, "2 of the joins between pictures did not line up: a few rows may be repeated or missing"  # (for the columns' own joins and for the join of the columns)

    monkeypatch.setattr(scrolling, "join_frames", join)
    drive(run)
    run.result()
    note = run.join_note()
    assert "missing." in note and "missing Only" not in note and " ." not in note and note.count("missing.") >= 2 and note.rstrip().endswith("missing.")


def test_a_right_move_that_sees_nothing_after_a_shortened_step_tries_the_measured_step_once_before_the_end():
    w = World(noise_image(600, WIN_H, seed=81))
    run = w.run()
    run._base, run._notches, run._step_px = (3, 150), 1, 50  # (the step was shortened for a column)
    run._state = "right"
    run._move = scrolling._Move(run, "right", 1, False, settle=True)  # (a move that moved nothing: moved stays False)
    assert run._moved("right") is True and run._notches == 3 and run._tried_base and not run.done, "the measured step is tried"
    assert run._move.notches == 2, "only what is missing of it is added: the window is already one notch on from the last column"
    run._move = scrolling._Move(run, "right", 3, False, settle=True)
    run._moved("right")
    assert run.done and run.reason == "end", "and when that sees nothing too, it is the end"


def test_taller_columns_that_do_not_line_up_below_the_shared_rows_are_not_joined_into_a_torn_picture():
    a, b = noise_image(100, 300, seed=82), noise_image(100, 300, seed=83)  # (no overlap at all below row 100: the stripes differ)
    assert scrolling._seams_that_tear([a, b], [(0, 0, 60), (1, 40, 60)], 100) == [0]
    same = a.copy()
    assert scrolling._seams_that_tear([a, same], [(0, 0, 60), (1, 60, 40)], 100) == [], "the same pixels beside each other agree"
    blank = QImage(100, 300, QImage.Format_ARGB32)
    blank.fill(0xFFFFFFFF)
    assert scrolling._seams_that_tear([blank, blank.copy()], [(0, 0, 60), (1, 40, 60)], 100) == [], "blank stripes agree"


def test_a_failed_short_column_with_taller_neighbours_that_tear_cuts_to_the_shortest_and_says_why(monkeypatch):
    content = noise_image(520, 500, seed=84)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames
    seen = {"n": 0}

    def join(joiner, frames):
        got = real(joiner, frames)
        if joiner is scrolling.stitch:
            seen["n"] += 1
            if seen["n"] == 2:
                img, n, msg, err, warn = got
                return img.copy(0, 0, img.width(), 300), n, msg, err, warn  # (the second column is short)
        return got

    monkeypatch.setattr(scrolling, "join_frames", join)
    monkeypatch.setattr(scrolling, "_seams_that_tear", lambda images, places, low: [0])
    drive(run)
    out = run.result()
    note = run.join_note()
    assert "do not line up with each other below row" in note and "cut to the shortest" in note and out.height() == 300


def test_a_shortened_column_is_said_once(monkeypatch):
    content = noise_image(520, 500, seed=85)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames
    seen = {"n": 0}

    def join(joiner, frames):
        got = real(joiner, frames)
        if joiner is scrolling.stitch:
            seen["n"] += 1
            if seen["n"] == 2:
                img, n, msg, err, warn = got
                return img.copy(0, 0, img.width(), 300), n, msg, err, warn  # (the second column is short)
        return got

    monkeypatch.setattr(scrolling, "join_frames", join)
    drive(run)
    run.result()
    note = run.join_note()
    assert "could not be matched below row" in note and note.count("white") == 1, note


def _real_columns(strip=False, slip=False):
    """Six full-height columns of one page (as a run takes them), and the places a REAL join of their first 100 rows gives."""
    from PySide6.QtGui import QColor

    page = noise_image(700, 300, seed=5)
    frames = []
    for x in (0, 100, 200, 300, 400):
        f = page.copy(x, 0, 160, 300)
        if slip and x == 200:  # (below the shared rows the column is a few pixels off)
            low = page.copy(x + 3, 0, 160, 300)
            p = QPainter(f)
            p.drawImage(0, 150, low, 0, 150, 160, 150)
            p.end()
        if strip:  # (a scrollbar that does not scroll, at the window's right edge)
            p = QPainter(f)
            p.fillRect(148, 0, 12, 300, QColor("#444444"))
            p.end()
        frames.append(f)
    got = scrolling.join_frames(scrolling.stitch_horizontal, [f.copy(0, 0, 160, 100) for f in frames])
    assert got[3] is None and got[1] == len(frames), got[1:]
    return frames, scrolling._last_places


def test_the_tear_check_looks_at_the_real_overlap_of_real_joins_and_finds_no_tear_where_there_is_none():
    frames, places = _real_columns()
    assert len(places) == 5 and scrolling._seams_that_tear(frames, places, 100) == []


def test_a_scrollbar_strip_at_the_right_edge_is_not_a_tear():
    frames, places = _real_columns(strip=True)
    assert places[-1][2] == 12 and scrolling._seams_that_tear(frames, places, 100) == [], places


def test_a_column_that_is_a_few_pixels_off_below_the_shared_rows_is_a_tear():
    frames, places = _real_columns(slip=True)
    assert scrolling._seams_that_tear(frames, places, 100) != []


def test_a_stop_while_a_slow_join_runs_waits_for_it_and_keeps_the_whole_picture(monkeypatch):
    import time as _t

    content = noise_image(500, 900, seed=44)
    w = World(content)
    run = w.run()
    real = scrolling.join_frames

    def slow(joiner, frames):
        _t.sleep(0.6)
        return real(joiner, frames)

    monkeypatch.setattr(scrolling, "join_frames", slow)
    for _ in range(2000):
        if run._wait is not None and run._wait[1].__name__ == "<lambda>":  # (a column's join is under way)
            break
        assert run.step()
    else:
        raise AssertionError("no column was joined")
    assert not run._wait[0].done()
    run.stop()
    out = run.result()
    assert run.reason == "stopped" and out.height() == 900 and out.width() >= WIN_W and out.copy(0, 0, WIN_W, 900) == content.copy(0, 0, WIN_W, 900), (out.width(), out.height())


def test_a_job_that_raised_gives_its_own_error_back_and_result_waits_for_a_slow_one():
    import time as _t

    def boom():
        raise ValueError("its own reason")

    job = scrolling._Work(boom, ())
    try:
        job.result()
        assert False, "the error comes back"
    except ValueError as e:
        assert str(e) == "its own reason"
    slow = scrolling._Work(lambda: (_t.sleep(0.4), 7)[1], ())
    assert not slow.done() and slow.result() == 7 and slow.done()

