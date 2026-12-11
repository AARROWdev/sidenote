import functools
import os
import random

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from conftest import noise_image
from scrolling import ScrollRun, StitchError, alike_rows, find_shift, measure_static_rows, same_row, static_rows, stitch, _rows

W = 100  # wider than a seam mark (MARK_WIDTH 40 columns) and narrower than 120 (no side margins are cut)


def page(h, seed=1):
    return noise_image(W, h, seed)


def view(content: QImage, offset: int, height: int, header: QImage = None, footer: QImage = None) -> QImage:
    """What a window shows: a header that does not scroll, the content from `offset`, a footer that does not scroll."""
    hh = header.height() if header else 0
    fh = footer.height() if footer else 0
    out = QImage(W, height, QImage.Format_ARGB32)
    out.fill(0xFFFFFFFF)
    from PySide6.QtGui import QPainter

    p = QPainter(out)
    if header:
        p.drawImage(0, 0, header)
    body = height - hh - fh
    p.drawImage(0, hh, content.copy(0, offset, W, min(body, content.height() - offset)))
    if footer:
        p.drawImage(0, height - fh, footer)
    p.end()
    return out


def same(a: QImage, b: QImage) -> bool:
    return a.size() == b.size() and a == b


def frames_for(content, height, step, header=None, footer=None):
    hh = header.height() if header else 0
    fh = footer.height() if footer else 0
    body = height - hh - fh
    out, off = [], 0
    while True:
        out.append(view(content, off, height, header, footer))
        if off + body >= content.height():
            break
        off = min(off + step, content.height() - body)
    return out


@pytest.mark.parametrize("step", [60, 100, 149, 200])
def test_a_long_page_is_joined_exactly(step):
    content = page(1000)
    frames = frames_for(content, 300, step)
    assert same(stitch(frames), content)


def test_a_header_and_a_footer_that_do_not_scroll_appear_once():
    content, header, footer = page(900, 2), page(30, 3), page(20, 4)
    frames = frames_for(content, 300, 120, header, footer)
    out = stitch(frames)
    expected = QImage(W, 30 + 900 + 20, QImage.Format_ARGB32)
    from PySide6.QtGui import QPainter

    p = QPainter(expected)
    p.drawImage(0, 0, header)
    p.drawImage(0, 30, content)
    p.drawImage(0, 930, footer)
    p.end()
    assert same(out, expected)


def test_the_last_step_may_be_shorter_and_a_repeated_last_picture_ends_it():
    content = page(700, 5)
    frames = frames_for(content, 300, 250)
    frames.append(frames[-1].copy())  # the window did not move any more
    assert same(stitch(frames), content)


def test_one_picture_is_returned_as_it_is():
    one = page(300)
    assert same(stitch([one]), one)


def test_a_few_rows_that_change_do_not_stop_the_join():
    content = page(800, 6)
    frames = frames_for(content, 300, 100)
    rnd = random.Random(1)
    for f in frames[1:]:
        y = rnd.randrange(50, 250)
        for x in range(W):
            f.setPixel(x, y, 0xFFFF0000)  # one row blinks (a cursor, a clock) in each picture
    out = stitch(frames)
    assert out.width() == W and abs(out.height() - 800) <= 3


def test_content_that_moved_too_far_is_refused_rather_than_joined_wrongly():
    content = page(2000, 7)
    a, b = view(content, 0, 300), view(content, 290, 300)  # nothing in common
    with pytest.raises(StitchError):
        stitch([a, b])


def test_pictures_of_different_sizes_are_refused():
    with pytest.raises(StitchError):
        stitch([page(300), page(250)])
    with pytest.raises(StitchError):
        stitch([])


def test_static_rows_and_the_shift_are_found():
    content, header, footer = page(900, 8), page(30, 9), page(20, 10)
    a, b = view(content, 0, 300, header, footer), view(content, 100, 300, header, footer)
    ra, rb = _rows(a), _rows(b)
    assert static_rows(ra, rb) == (30, 20)
    assert find_shift(ra, rb, 30, 20) == 100
    assert find_shift(ra, ra, 30, 20) == 0


def test_a_page_that_is_blank_all_the_way_does_not_crash_and_stays_sensible():
    blank = QImage(W, 900, QImage.Format_ARGB32)
    blank.fill(0xFFFFFFFF)
    out = stitch(frames_for(blank, 300, 100))
    assert out.width() == W and out.height() >= 300


def test_the_height_is_limited():
    import scrolling

    old = scrolling.MAX_HEIGHT
    scrolling.MAX_HEIGHT = 500
    try:
        rep = {}
        out = stitch(frames_for(page(1000, 11), 300, 100), rep)  # what fits is kept, and it is said
        assert out.height() <= 500 and rep["capped"] and 1 < rep["used"] < 11
        run = ScrollRun(lambda: None, lambda: None)
        run.frames = frames_for(page(1000, 11), 300, 100)
        assert run.result().height() <= 500 and "largest size" in run.join_error and run.joined == rep["used"]
    finally:
        scrolling.MAX_HEIGHT = old


def test_a_run_grabs_scrolls_and_stops_at_the_end():
    content = page(900, 12)
    state = {"off": 0, "scrolls": 0}
    body = 300

    def grab():
        return view(content, state["off"], body)

    def scroll():
        state["scrolls"] += 1
        state["off"] = min(state["off"] + 130, content.height() - body)

    run = ScrollRun(grab, scroll)
    while run.step():
        pass
    assert run.reason == "end" and state["scrolls"] == len(run.frames)
    assert same(run.result(), content)


def test_a_run_stops_at_the_limit():
    content = page(5000, 13)
    state = {"off": 0}
    run = ScrollRun(lambda: view(content, state["off"], 300), lambda: state.update(off=state["off"] + 100), max_frames=5)
    while run.step():
        pass
    assert run.reason == "limit" and len(run.frames) == 5


@pytest.mark.parametrize("step", [1, 2, 3])
def test_a_scroll_of_only_a_few_rows_is_joined_exactly(step):
    content = page(120, 14)
    assert same(stitch(frames_for(content, 100, step)), content)


def test_a_window_that_ignores_the_first_way_of_scrolling_is_scrolled_the_other_way_once():
    content = page(900, 15)
    state = {"off": 0, "first": 0, "second": 0}

    def first():
        state["first"] += 1  # ignored by this window

    def second():
        state["second"] += 1
        state["off"] = min(state["off"] + 130, content.height() - 300)

    run = ScrollRun(lambda: view(content, state["off"], 300), first, fallback=second)
    while run.step():
        pass
    assert state["first"] == 1 and state["second"] >= 2
    assert same(run.result(), content)


def test_a_page_that_cannot_scroll_ends_after_trying_both_ways_with_one_picture():
    content = page(300, 16)
    tried = []
    run = ScrollRun(lambda: view(content, 0, 300), lambda: tried.append("a"), fallback=lambda: tried.append("b"))
    while run.step():
        pass
    assert tried == ["a", "b"] and len(run.frames) == 1 and run.reason == "end"


def test_with_no_fallback_the_first_unchanged_picture_ends_the_run():
    content = page(300, 17)
    run = ScrollRun(lambda: view(content, 0, 300), lambda: None)
    while run.step():
        pass
    assert len(run.frames) == 1 and run.reason == "end"


def _with_scrollbar(img: QImage, offset: int, content_h: int, bar: int = 14) -> QImage:
    """A scroll bar on the right whose handle moves with the scroll position (so those columns differ in every picture)."""
    from PySide6.QtGui import QPainter

    out = img.copy()
    p = QPainter(out)
    p.fillRect(out.width() - bar, 0, bar, out.height(), 0xFFDDDDDD)
    y = int(offset / content_h * out.height())
    p.fillRect(out.width() - bar, y, bar, 60, 0xFF555555)
    p.end()
    return out


@pytest.mark.parametrize("bar", [14, 17, 21, 26, 34, 38])  # 17 px at 100% ... 225% display scale
def test_a_scroll_bar_whose_handle_moves_does_not_stop_the_join(bar):
    W2 = 400
    content = noise_image(W2, 1500, 18)
    from PySide6.QtGui import QPainter

    frames, off = [], 0
    while True:
        f = QImage(W2, 300, QImage.Format_ARGB32)
        p = QPainter(f)
        p.drawImage(0, 0, content.copy(0, off, W2, min(300, 1500 - off)))
        p.end()
        frames.append(_with_scrollbar(f, off, 1500, bar))
        if off + 300 >= 1500:
            break
        off = min(off + 110, 1200)
    out = stitch(frames)
    assert out.height() == 1500
    left = out.copy(0, 0, W2 - bar, 1500)
    assert left == content.copy(0, 0, W2 - bar, 1500)


def text_page(h, seed=3):
    """Black 'text' on white, in lines with blank gaps between paragraphs: rows that are the same in many places (unlike noise)."""
    rnd = random.Random(seed)
    img = QImage(W, h, QImage.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    y = 4
    while y < h - 12:
        if rnd.random() < 0.25:
            y += 30  # a gap between paragraphs: blank rows
            continue
        for x in range(2, W - 2):
            if rnd.random() < 0.55:
                for dy in range(7):
                    img.setPixel(x, y + dy, 0xFF000000)
        y += 12
    return img


@pytest.mark.parametrize("seed", range(12))
def test_blank_rows_at_the_foot_of_some_pictures_do_not_lose_or_double_rows(seed):
    """the number of rows that do not scroll is measured once per run, not per pair, so a blank gap that happens to sit at
    the bottom of one picture is not taken for a footer in that pair only."""
    content = text_page(1400, seed)
    height, step = 300, 110
    frames = [content.copy(0, o, W, height) for o in range(0, content.height() - height + 1, step)]
    got = stitch(frames)
    expected_h = height + step * (len(frames) - 1)
    assert same(got, content.copy(0, 0, W, expected_h))


def test_a_real_footer_is_still_kept_once_when_the_text_has_blank_gaps():
    content = text_page(1400, 5)
    footer = QImage(W, 24, QImage.Format_ARGB32)
    footer.fill(0xFF334455)
    frames = frames_for(content, 300, 110, footer=footer)
    got = stitch(frames)
    assert got.height() == content.height() + 24
    assert same(got.copy(0, got.height() - 24, W, 24), footer)


# the right one, a slow window scrolled twice, and a join that fails part way keeps what could be joined ----

def wide_text_page(h, seed=3, w=120):
    rnd = random.Random(seed)
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    y = 4
    while y < h - 12:
        if rnd.random() < 0.2:
            y += 25
            continue
        for x in range(2, w - 2):
            if rnd.random() < 0.55:
                for dy in range(7):
                    img.setPixel(x, y + dy, 0xFF000000)
        y += 12
    return img


def test_a_side_pane_that_does_not_scroll_does_not_stop_the_join():
    from PySide6.QtGui import QPainter

    content = wide_text_page(1300, 8, 120)
    pane = noise_image(40, 300, 99)  # a static pane with content of its own (a sidebar, a list)
    frames = []
    for off in range(0, 1300 - 300 + 1, 110):
        f = QImage(160, 300, QImage.Format_ARGB32)
        p = QPainter(f)
        p.drawImage(0, 0, pane)
        p.drawImage(40, 0, content.copy(0, off, 120, 300))
        p.end()
        frames.append(f)
    got = stitch(frames)
    assert got.height() == 300 + 110 * (len(frames) - 1)
    assert same(got.copy(40, 0, 120, got.height()), content.copy(0, 0, 120, got.height()))


def test_thin_rules_on_a_mostly_blank_page_are_joined_at_the_right_distance():
    rnd = random.Random(4)
    content = QImage(W, 1400, QImage.Format_ARGB32)
    content.fill(0xFFFFFFFF)
    y = 30
    while y < 1400:
        for x in range(W):
            content.setPixel(x, y, 0xFF000000 | rnd.randrange(1 << 24))
        y += rnd.randrange(70, 100)
    frames = [content.copy(0, o, W, 400) for o in range(0, 1000 + 1, 150)]
    assert same(stitch(frames), content.copy(0, 0, W, 400 + 150 * (len(frames) - 1)))


def test_a_blinking_caret_does_not_keep_a_run_going_to_the_limit():
    content = wide_text_page(900, 2, 120)
    state = {"off": 0, "tick": 0}

    def grab():
        state["tick"] += 1
        img = content.copy(0, state["off"], 120, 300)
        if state["tick"] % 2:  # a caret: a few rows differ every other time
            for y in range(40, 42):
                for x in range(10, 14):
                    img.setPixel(x, y, 0xFF123456)
        return img

    def scroll():
        state["off"] = min(state["off"] + 150, 600)

    run = ScrollRun(grab, scroll, max_frames=60)
    while run.step():
        pass
    assert run.reason == "end" and len(run.frames) <= 6
    assert run.result().height() >= 900  # and what was taken is joined


def test_a_window_that_is_slow_to_answer_is_not_scrolled_twice():
    content = wide_text_page(1500, 6, 120)
    state = {"off": 0, "posted": 0, "ticks": 0, "fallback": 0, "late": None}

    def grab():
        state["ticks"] += 1
        if state["late"] is not None and state["ticks"] >= state["late"][0]:
            state["off"] += state["late"][1]
            state["late"] = None
        return content.copy(0, state["off"], 120, 300)

    def scroll():
        state["posted"] += 1
        if state["posted"] == 1:
            state["late"] = (state["ticks"] + 2, 150)  # the first one is answered one grab late
        else:
            state["off"] = min(state["off"] + 150, 1200)

    def fallback():
        state["fallback"] += 1
        state["off"] += 150  # the pointer way works at once

    run = ScrollRun(grab, scroll, fallback=fallback)
    while run.step():
        pass
    assert state["fallback"] == 0
    got = run.result()
    assert same(got, content.copy(0, 0, 120, got.height())) and got.height() >= 1000


def test_a_picture_that_cannot_be_joined_keeps_everything_joined_before_it():
    content = wide_text_page(1000, 5, 120)
    f = [content.copy(0, o, 120, 300) for o in (0, 100, 200)]
    stranger = wide_text_page(300, 77, 120)
    run = ScrollRun(lambda: stranger, lambda: None)
    run.frames = f + [stranger]
    got = run.result()
    assert run.joined == 3 and "too far" in run.join_error
    assert same(got, content.copy(0, 0, 120, 500))


def test_the_result_is_limited_by_pixels_to_what_the_library_can_open_again():
    """a very wide window at the height limit saved fine and then could never be opened."""
    import scrolling
    import store

    assert scrolling.MAX_PIXELS < store.MAX_PIXELS
    old = scrolling.MAX_PIXELS
    scrolling.MAX_PIXELS = 50_000
    try:
        out = stitch(frames_for(page(1000, 11), 300, 100))
        assert out.width() * out.height() <= 50_000 and out.height() < 1000
    finally:
        scrolling.MAX_PIXELS = old


def test_a_sparse_page_that_moved_is_not_taken_for_one_that_did_not():
    """a line of text in view (under 2% of the rows) moving did count as 'the same picture' and ended the run."""
    from PySide6.QtGui import QImage, QPainter

    def sparse(offset):
        img = QImage(300, 400, QImage.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        p = QPainter(img)
        for y in (150,):
            p.fillRect(20, y - offset, 200, 3, 0xFF000000)
        p.end()
        return img

    run = ScrollRun(lambda: sparse(0), lambda: None)
    run.frames.append(sparse(0))
    assert run._same_as_last(sparse(0)) is True
    assert run._same_as_last(sparse(40)) is False  # the lines are not where they were
    blink = sparse(0)
    p = QPainter(blink); p.fillRect(250, 100, 2, 6, 0xFF000000); p.end()
    assert run._same_as_last(blink) is True  # a caret in one small block still counts as unchanged


def test_a_skipped_pointer_turn_is_tried_again_and_does_not_end_the_run():
    """the fallback returns False when it left the pointer alone; that was read as 'the window stopped'."""
    from PySide6.QtGui import QImage

    page_img = page(900, 8)
    state = {"off": 0, "tries": 0}
    frames = []

    def grab():
        return page_img.copy(0, state["off"], 40, 300)

    def posted():  # the window ignores posted messages
        return True

    def pointer():
        state["tries"] += 1
        if state["tries"] <= 3:
            return False  # the person is using the mouse: skipped
        state["off"] = min(state["off"] + 150, 600)
        return True

    run = ScrollRun(grab, posted, fallback=pointer)
    n = 0
    while run.step() and n < 60:
        n += 1
    assert run.reason == "end" and len(run.frames) >= 3  # it scrolled once the person let go, and the run did not end at the skips


# ---- sideways scrolling and a person scrolling by hand ----

def _turn(img, quarters):
    from PySide6.QtGui import QTransform

    return img.transformed(QTransform().rotate(90 * quarters))


def test_a_page_that_scrolled_sideways_is_joined_exactly():
    from scrolling import stitch_horizontal

    content = page(1000, 21)
    wide = _turn(content, 3)  # 1000 wide, 40 high
    frames = [_turn(f, 3) for f in frames_for(content, 300, 120)]
    out = stitch_horizontal(frames)
    assert same(out, wide)
    with pytest.raises(StitchError):
        stitch_horizontal([frames[0], _turn(page(300, 99), 3)])  # not the same content: refused rather than joined wrongly


def test_a_run_told_the_axis_joins_that_way_and_auto_picks_the_way_that_works():
    content = page(900, 22)
    state = {"off": 0}

    def grab(horizontal):
        v = view(content, state["off"], 300)
        return _turn(v, 3) if horizontal else v

    for horizontal in (False, True):
        state["off"] = 0
        run = ScrollRun(lambda h=horizontal: grab(h), lambda: state.__setitem__("off", min(state["off"] + 130, 600)))
        run.axis = "auto"
        while run.step():
            pass
        out = run.result()
        assert same(out, _turn(content, 3) if horizontal else content) and run.joined == len(run.frames) and not run.join_error


def test_following_a_person_who_scrolls_keeps_the_settled_pictures_and_ends_when_they_stop():
    from scrolling import FollowRun

    content = page(1200, 23)
    script = [0, 0, 0, 100, 100, 100, 180, 260, 260, 260, 340, 340] + [340] * 40  # where the window is at each look
    pos = iter(script)
    run = FollowRun(lambda: view(content, next(pos), 300))
    n = 0
    while run.step():
        n += 1
        assert n < 100
    assert run.reason == "end" and len(run.frames) >= 3
    out = run.result()
    assert run.joined == len(run.frames) and not run.join_error
    assert out.width() == W and out.height() == 340 + 300 and same(out, content.copy(0, 0, W, 640))


def test_following_waits_for_the_first_scroll_then_gives_up_and_a_fast_scroll_still_keeps_pictures():
    from scrolling import FollowRun

    content = page(1200, 24)
    run = FollowRun(lambda: view(content, 0, 300))
    steps = 0
    while run.step():
        steps += 1
    assert run.reason == "end" and len(run.frames) == 1 and steps >= FollowRun.WAITING_POLLS - 1
    offs = iter(list(range(0, 600, 40)) + [600] * 40)  # a long scroll that never rests: a picture is kept every few looks
    fast = FollowRun(lambda: view(content, next(offs), 300))
    while fast.step():
        pass
    assert len(fast.frames) >= 4 and same(fast.result(), content.copy(0, 0, W, 900))
    stopped = FollowRun(lambda: view(content, 0, 300))
    stopped.step()
    stopped.stop()
    assert not stopped.step() and stopped.reason == "stopped"


@pytest.mark.parametrize("unpainted", [1, 3, 6])
def test_a_last_picture_taken_while_the_window_was_still_painting_is_replaced_by_the_settled_one(unpainted):
    """At 125% the Sandbox's scrolling check once came out the right size with its last row wrong. The run ends when the next picture is
    (nearly) the same as the last, and used to keep the EARLIER of the two: a final position grabbed while its last rows were still being painted stayed
    half painted. The newest picture of that place is kept now."""
    content = page(900, 12)
    body = 300
    state = {"off": 0, "grabs_at_end": 0}

    def grab():
        img = content.copy(0, state["off"], W, body)
        if state["off"] == content.height() - body:
            state["grabs_at_end"] += 1
            if state["grabs_at_end"] == 1:  # the first picture of the last position: its last rows are not painted yet
                for y in range(body - unpainted, body):
                    for x in range(W):
                        img.setPixel(x, y, 0xFFFFFFFF)
        return img

    def scroll():
        state["off"] = min(state["off"] + 130, content.height() - body)

    run = ScrollRun(grab, scroll)
    while run.step():
        pass
    assert run.reason == "end" and state["grabs_at_end"] == 2
    assert same(run.result(), content), "the settled picture of the last position is in the result"


def test_a_picture_that_is_the_same_again_still_ends_the_run_with_the_same_result():
    content = page(900, 13)
    state = {"off": 0}

    def grab():
        return content.copy(0, state["off"], W, 300)

    def scroll():
        state["off"] = min(state["off"] + 130, 600)

    run = ScrollRun(grab, scroll)
    while run.step():
        pass
    assert run.reason == "end" and len(run.frames) == 6 and same(run.result(), content)


# ---- a footer that is "not quite the same" in one pair of pictures must not break the join of all of them ----
FIXTURE_SCROLL = os.path.join(os.path.dirname(__file__), "fixtures", "scroll_frames.png")


@functools.lru_cache(maxsize=1)
def _content_456() -> QImage:
    return noise_image(500, 3000, 456)


def real_frames_456():
    """The 13 pictures of a scrolling check that failed in Windows Sandbox at 125% (a window 552 x 551: 26 rows of title, 523 of page, 2 of border), with their
    REAL window chrome (the sheet holds each picture's own title, border and scroll bar; the outer border row of picture 11 differs from picture 10's by one
    color level in 31 pixels, which made the old join measure the footer as 0 rows). The page itself is painted here from a seed."""
    sheet = QImage(FIXTURE_SCROLL).convertToFormat(QImage.Format_ARGB32)
    w, h = 552, 551
    content = _content_456()
    frames = []
    for k, top_row in enumerate([0] + [225 * i for i in range(1, 12)] + [2477]):  # the scroll steps of that run: 11 of 225 rows, then the last 2
        f = sheet.copy(0, k * h, w, h)
        p = QPainter(f)
        p.drawImage(2, 26, content.copy(0, top_row, 500, 523))
        p.end()
        frames.append(f)
    return frames, content


def test_the_real_frames_of_the_125_percent_failure_are_joined_exactly():
    frames, content = real_frames_456()
    margin_rows = [_rows(f, 56) for f in frames]
    pairs = [measure_static_rows(a, b) for a, b in zip(margin_rows, margin_rows[1:])]
    assert all(p == (26, 2) for p in pairs), "a border that changes by one level is still a footer: " + str(pairs)
    assert static_rows(margin_rows[10], margin_rows[11]) == (26, 0), "(the exact test does see the jitter: it is only the measuring that forgives it)"
    report = {}
    out = stitch(frames, report)
    assert (out.width(), out.height()) == (552, 3028) and report["used"] == 13
    assert out.copy(2, 26, 500, 3000) == content, "every row of the page, once, in order (it lost 2 rows at every seam and repeated the border)"
    assert out.copy(0, 3026, 552, 2) == frames[-1].copy(0, 549, 552, 2), "and the border once at the end"


def test_a_row_that_differs_by_a_level_or_two_is_the_same_row_and_a_real_change_is_not():
    row = bytes((43, 134, 169, 255)) * 100
    near = bytes((43, 135, 170, 255)) * 100
    far = bytes((43, 140, 169, 255)) * 100
    assert same_row(row, row) and same_row(row, near) and not same_row(row, far)
    assert not same_row(row, row[:-4]) and not same_row(b"", row)
    a, b = [row] * 12, [near] * 12
    assert measure_static_rows(a, b) == (4, 4), "only the 4 outermost rows at each end may differ by a level; further in a difference is content"
    assert static_rows(a, b) == (0, 0), "and the exact test never forgives"


def clocked_footer_frames(changing_pairs, footer_rows=3, height=300):
    """Pictures of a page with a footer of `footer_rows` rows that does not scroll, whose footer text CHANGES (a clock) between the pictures in `changing_pairs`."""
    content = page(1000, 31)
    footer_base = page(footer_rows, 32)
    frames, off, k = [], 0, 0
    body = height - footer_rows
    while True:
        f = footer_base if k not in changing_pairs else page(footer_rows, 100 + k)  # (picture k and k-1 then differ in the footer)
        frames.append(view(content, off, height, None, f))
        if off + body >= content.height():
            break
        off = min(off + 130, content.height() - body)
        k += 1
    return frames, content


def test_a_footer_that_changed_in_one_pair_does_not_decide_for_all_of_them():
    frames, content = clocked_footer_frames(changing_pairs={3})  # pictures 3 and 4 have other footers than their neighbours
    pairs = [static_rows(_rows(a), _rows(b)) for a, b in zip(frames, frames[1:])]
    assert sorted({bt for _t, bt in pairs}) == [0, 3], "(two pairs say no footer, the others say three rows)"
    out = stitch(frames)
    assert out.copy(0, 0, out.width(), 1000) == content, "the page is joined exactly: the footer height most pairs agree on is used"


def test_a_footer_that_changed_in_most_pairs_is_found_by_the_seams_not_left_to_the_majority():
    frames, content = clocked_footer_frames(changing_pairs={1, 2, 3, 4})
    pairs = [static_rows(_rows(a), _rows(b)) for a, b in zip(frames, frames[1:])]
    assert sum(1 for _t, bt in pairs if bt == 0) > sum(1 for _t, bt in pairs if bt == 3), "(most pairs say there is no footer)"
    report = {}
    out = stitch(frames, report)
    assert out.copy(0, 0, out.width(), 1000) == content and "warning" not in report, "the seams showed that 'no footer' repeats the footer, so the other height was tried"


def test_when_no_assumption_makes_the_seams_check_out_the_join_still_comes_back_with_a_warning_and_never_silently():
    content = page(1000, 41)
    height, step, body = 300, 130, 300
    frames, off, k = [], 0, 0
    while True:
        f = view(content, off, height)
        for x in range(W):  # a row near the foot of each picture that is different in every picture (an animated badge): nothing about a footer explains it
            f.setPixelColor(x, height - 4, QColor(10 + 20 * k % 200, 30 + 7 * k, 200 - 9 * k))
        frames.append(f)
        if off + body >= content.height():
            break
        off = min(off + step, content.height() - body)
        k += 1
    report = {}
    out = stitch(frames, report)
    assert out.height() >= 1000 - 20 and "did not line up" in report.get("warning", ""), report
    assert report["used"] == len(frames)


def test_a_scroll_run_keeps_the_warning_for_the_person():
    content = page(900, 51)
    state = {"off": 0, "k": 0}
    body = 300

    def grab():
        f = view(content, state["off"], body)
        for x in range(W):
            f.setPixelColor(x, body - 4, QColor(10 + 20 * state["k"] % 200, 30, 90))
        state["k"] += 1
        return f

    def scroll():
        state["off"] = min(state["off"] + 130, content.height() - body)

    run = ScrollRun(grab, scroll)
    while run.step():
        pass
    run.result()
    assert "did not line up" in run.join_warning and run.join_error == ""


# ---- completeness ranks first; a result shorter than the pictures taken is always said ----
def page_with_blank_gaps(height=1800, gaps=((500, 796), (1200, 1387)), seed=7):
    """Text-like bands (14 rows in 40) with two blank stretches, none of them taller than the 360-row pictures."""
    rnd = random.Random(seed)
    img = QImage(W, height, QImage.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    for y in range(height):
        if y % 40 < 14 and not any(a <= y < b for a, b in gaps):
            for x in range(W):
                img.setPixel(x, y, 0xFF000000 | rnd.randrange(1 << 24))
    return img


def test_a_join_that_stops_early_never_beats_one_that_keeps_every_picture(monkeypatch):
    """The fallback tried the tallest 'footers' right after the first guesses and kept the join with the fewest bad seams, so one that stopped after 3 pictures
    (0 bad seams) beat the complete one (1 bad seam): a plain page with two blank gaps came back as 494 rows of 1800, with no note."""
    import scrolling

    frames = frames_for(page(900, 63), 300, 130)
    n = len(frames)

    def fake_join(frames_, all_rows, top, bottom, alike=True):
        at = scrolling._Attempt(top, bottom)
        at.pieces = [frames_[0]]
        at.used, at.bad_seams = (n, 1) if bottom == 6 else (3, 0)  # the first guess: complete, one seam did not line up. The tall footer: 3 pictures, clean
        return at

    monkeypatch.setattr(scrolling, "_join_with", fake_join)
    monkeypatch.setattr(scrolling, "_assumptions", lambda measured: [(0, 6), (0, 226)])
    report = {}
    stitch(frames, report)
    assert report["used"] == n, "the complete join wins, not the clean short one"
    assert "did not line up" in report["warning"], "and its bad seam is still said"
    # and when two joins keep the same pictures, the one with fewer bad seams wins
    monkeypatch.setattr(scrolling, "_join_with", lambda f, r, top, bottom, alike=True: _attempt_with(scrolling, f, top, bottom, n, 2 if bottom == 6 else 0))
    report = {}
    stitch(frames, report)
    assert "warning" not in report


def _attempt_with(scrolling, frames, top, bottom, used, bad):
    at = scrolling._Attempt(top, bottom)
    at.pieces = [frames[0]]
    at.used, at.bad_seams = used, bad
    return at


def test_a_plain_page_with_blank_gaps_is_joined_complete():
    content = page_with_blank_gaps()
    frames = frames_for(content, 360, 100)
    report = {}
    out = stitch(frames, report)
    assert report["used"] == len(frames), report
    assert out.height() >= 1700, out.height()  # (the old code made 1769 of the 1800: a blank gap can slip a few rows)


def test_a_result_with_fewer_pictures_than_were_taken_always_says_so():
    content = page(900, 61)
    frames = frames_for(content, 300, 130)
    frames.insert(3, frames[2].copy())  # the same picture again in the middle (nothing moved): the join ends there
    run = ScrollRun(lambda: frames[0], lambda: None)
    run.frames = list(frames)
    run.axis = "v"
    out = run.result()
    assert run.joined == 3 and run.joined < len(frames)
    assert "after picture 3" in run.join_error, run.join_error
    assert out.height() < content.height()


def test_the_pictures_used_are_reported_on_every_way_out():
    content = page(900, 62)
    rep = {}
    stitch([view(content, 0, 300)] * 3, rep)
    assert rep["used"] == 3, "(three pictures that are the same: all of them are accounted for by the first)"
    rep = {}
    stitch(frames_for(content, 300, 130), rep)
    assert rep["used"] == len(frames_for(content, 300, 130))


# ---- faint content is content: the tolerance must never end a join or make moving rows count as static ----
def faint_page(kind, level=1, height=1050, stretch=(300, 750), seed=11):
    """Text-like bands on a dark page (0..299 and 750..1049) with a 450-row stretch in the middle that is taller than a 300-row picture: faint grain of `level`
    levels, a slow dark gradient (one level per 120 rows, with a level of grain), or text only `level` levels brighter than the page."""
    rnd = random.Random(seed)
    img = QImage(W, height, QImage.Format_ARGB32)
    img.fill(0xFF1E1E1E)
    for y in range(height):
        inside = stretch[0] <= y < stretch[1]
        if inside and kind == "grain":
            for x in range(W):
                v = 30 + rnd.randrange(level + 1)
                img.setPixel(x, y, 0xFF000000 | v << 16 | v << 8 | v)
        elif inside and kind == "gradient":
            for x in range(W):
                v = 20 + y // 120 + rnd.randrange(2)
                img.setPixel(x, y, 0xFF000000 | v << 16 | v << 8 | v)
        elif inside and kind == "faint text":
            if y % 40 < 14:
                for x in range(W):
                    v = 30 + (level if rnd.random() < 0.5 else 0)
                    img.setPixel(x, y, 0xFF000000 | v << 16 | v << 8 | v)
        elif not inside and y % 40 < 14:
            for x in range(W):
                img.setPixel(x, y, 0xFF000000 | rnd.randrange(1 << 24))
    return img


@pytest.mark.parametrize("kind,level", [("grain", 1), ("grain", 2), ("grain", 3), ("gradient", 1), ("faint text", 3)])
def test_faint_content_taller_than_the_picture_is_joined_exactly_not_taken_for_the_same_picture_again(kind, level):
    """The 3-level tolerance also decided 'the same picture again', so a stretch of faint grain, a slow dark gradient, or text 3 levels above the
    page ended the join there, silently (the old exact test joined all of them exactly)."""
    content = faint_page(kind, level)
    frames = frames_for(content, 300, 100)
    report = {}
    out = stitch(frames, report)
    assert report["used"] == len(frames), (kind, level, report)
    assert out.width() == content.width() and out.height() >= content.height() - 5, (kind, level, out.height())
    assert out.copy(0, 0, content.width(), 280) == content.copy(0, 0, content.width(), 280)
    assert out.copy(0, out.height() - 280, content.width(), 280) == content.copy(0, content.height() - 280, content.width(), 280), "the end of the page is there"


# ---- the seam check reads the same columns the shift search read ----
def test_a_window_with_a_side_pane_that_has_content_joins_exactly_without_a_false_warning():
    """A pane that does not scroll (a sidebar, a list) is at the same screen rows in every picture, so the rows above a seam never matched when the whole
    row was compared: every capture of such a window said 'could not be checked' (now: 'did not line up'), and started the fallback loop."""
    content = page(1000, 71)
    pane = noise_image(12, 300, 72)  # 12 columns of the 40, with a content of their own, not scrolling
    frames = []
    for f in frames_for(content, 300, 100):
        p = QPainter(f)
        p.drawImage(0, 0, pane)
        p.end()
        frames.append(f)
    report = {}
    out = stitch(frames, report)
    assert report["used"] == len(frames), report
    assert out.copy(12, 0, 28, 1000) == content.copy(12, 0, 28, 1000), "the page is exact (the pane's own columns are the first picture's)"


# ----
def test_the_footer_height_most_pairs_agree_on_is_the_first_guess_ties_go_to_the_smaller_and_the_others_follow_taller_first():
    import scrolling

    assert scrolling._most_common([2, 2, 0, 2]) == 2
    assert scrolling._most_common([0, 3, 3, 0]) == 0, "equally common: the smaller (a footer taken for taller than it is would hide moving rows)"
    tries = scrolling._assumptions([(26, 2), (26, 2), (26, 0), (26, 40), (26, 2)])
    assert tries[0] == (26, 2), "what most pairs agree on comes first"
    assert tries[1] == (26, 0), "then the least any pair showed (the older way)"
    assert tries[2:] == [(26, 40)], "then each other height seen, taller first, without repeating one that was tried: " + str(tries)
    many = scrolling._assumptions([(0, b) for b in (1, 2, 3, 4, 5, 6, 7)])
    assert len(many) <= 4 and [t[1] for t in many[2:]] == sorted((t[1] for t in many[2:]), reverse=True)


def test_a_clean_first_guess_is_the_only_one_tried(monkeypatch):
    import scrolling

    frames, content = clocked_footer_frames(changing_pairs={3})  # 4 pairs say 3 footer rows, 2 say none
    seen = []
    real = scrolling._join_with

    def spy(f, rows, top, bottom, alike=True):
        seen.append((top, bottom))
        return real(f, rows, top, bottom)

    monkeypatch.setattr(scrolling, "_join_with", spy)
    out = stitch(frames, {})
    assert seen == [(0, 3)], "the majority said 3 rows and its seams were clean: nothing else was tried (" + str(seen) + ")"
    assert out.copy(0, 0, out.width(), 1000) == content


def test_when_every_guess_fails_the_error_that_got_furthest_is_the_one_raised(monkeypatch):
    import scrolling

    def fail(frames_, rows, top, bottom, alike=True):
        raise StitchError("too far", 1 if bottom == 0 else 9)

    monkeypatch.setattr(scrolling, "_join_with", fail)
    monkeypatch.setattr(scrolling, "_assumptions", lambda measured: [(0, 0), (0, 16)])
    frames = frames_for(page(900, 81), 300, 130)
    with pytest.raises(StitchError) as e:
        stitch(frames)
    assert e.value.index == 9, "(the second guess got to picture 9; the first only to picture 1)"


def test_pictures_kept_when_a_later_one_cannot_be_joined_still_carry_the_warning_about_their_seams():
    content = page(900, 82)
    run = ScrollRun(lambda: None, lambda: None)
    run.frames = frames_for(content, 300, 130)
    calls = []

    def joiner(frames, rep):
        calls.append(len(frames))
        if len(frames) == len(run.frames):
            raise StitchError("the content moved too far", 3)
        rep["warning"] = "2 of the joins between pictures did not line up: x"
        return frames[0]

    out, joined, error, exc, warning = run._join(joiner)
    assert calls == [len(run.frames), 3] and joined == 3 and "moved too far" in error
    assert "did not line up" in warning, "the cut is said, and so are the seams of what is kept"


# ---- one definition of "the same picture again" for the run and the join ----
def chrome_window(content, off, jitter_top=False, jitter_bottom=False, body=252, chrome=24):
    """A window: `chrome` rows of header, `body` rows of the page from `off`, `chrome` rows of footer. The outermost row of the header and of the footer can be
    painted one color level off in 31 pixels (a window's border, repainted)."""
    h = chrome + body + chrome
    f = QImage(W, h, QImage.Format_ARGB32)
    f.fill(0xFF303030)
    p = QPainter(f)
    p.drawImage(0, 0, noise_image(W, chrome, 301))
    p.drawImage(0, chrome, content.copy(0, off, W, body))
    p.drawImage(0, chrome + body, noise_image(W, chrome, 302))
    p.end()
    for jitter, y in ((jitter_top, 0), (jitter_bottom, h - 1)):
        if jitter:
            for x in range(31):
                c = f.pixelColor(x, y)
                f.setPixelColor(x, y, QColor(min(c.red() + 1, 255), c.green(), c.blue()))
    return f


def chrome_frames_with_jitter_at_both_ends_in_the_last_pair():
    """A case: page 620 rows, 300-row window with 24-row header and footer, scrolled 130 rows at a time; in the last two pictures both outermost
    border rows changed, 40+ rows apart, with nothing else changing and the page already at its end."""
    content = noise_image(W, 620, 303)
    offs = [0, 130, 260, 368]  # (the last view ends at row 620)
    frames = [chrome_window(content, o) for o in offs]
    frames.append(chrome_window(content, offs[-1], jitter_top=True, jitter_bottom=True))
    return frames, content


def test_alike_rows_forgives_a_border_that_changed_at_both_ends_but_not_content():
    a = [bytes((k % 251, 7, 9, 255)) * 40 for k in range(300)]
    border = lambda row: bytes((row[0] + 1, row[1], row[2], row[3])) + row[4:]
    both = list(a)
    both[0], both[-1] = border(a[0]), border(a[-1])
    assert alike_rows(a, a) and alike_rows(a, both), "two border rows 299 rows apart, one level each: the same picture"
    caret = list(both)
    caret[150], caret[151] = bytes(160), bytes(160)
    assert alike_rows(a, caret), "and a caret in one small block as well"
    inside = list(a)
    for i in range(100, 112):
        inside[i] = border(a[i])
    assert not alike_rows(a, inside), "rows inside the page that are a level off are content, however faint (a stretch of grain is not 'the same picture')"
    deeper = list(a)
    for i in range(0, 12):
        deeper[i] = border(a[i])
    assert not alike_rows(a, deeper), "the tolerance stops after the outermost 4 rows"
    far = list(a)
    far[5], far[200] = bytes(160), bytes(160)
    assert not alike_rows(a, far), "two blocks that changed are not a caret"
    assert not alike_rows(a, a[:-1]) and not alike_rows([], [])


def test_a_picture_that_is_the_same_again_apart_from_its_border_is_not_reported_as_lost():
    """The join stopped at the pictures that show nothing new, which is right, but said 'could not be joined all the way ... 4 of 5 are in the picture' about a
    picture that was complete and exact."""
    frames, content = chrome_frames_with_jitter_at_both_ends_in_the_last_pair()
    report = {}
    out = stitch(frames, report)
    assert report["used"] == len(frames), report
    assert out.copy(0, 24, W, 620) == content, "the page is there once, in order"
    run = ScrollRun(lambda: None, lambda: None)
    run.frames = frames
    run.result()
    assert run.joined == len(frames) and run.join_error == "" and run.join_warning == ""


def test_the_run_does_not_keep_a_picture_that_only_differs_in_its_border():
    content = noise_image(W, 620, 303)
    grabs = [chrome_window(content, o) for o in (0, 130, 260, 368)]
    grabs += [chrome_window(content, 368, True, True)] * 3  # the page is at its end: every grab after it is the same page with a border painted a level off
    it = iter(grabs)
    state = {"scrolls": 0}
    run = ScrollRun(lambda: next(it), lambda: state.__setitem__("scrolls", state["scrolls"] + 1))
    while run.step():
        pass
    assert run.reason == "end" and len(run.frames) == 4, "the end was seen at the first grab of the end: none of the repeats is kept"
    run.result()
    assert run.joined == 4 and run.join_error == "" and run.join_warning == ""


def test_pictures_after_the_last_joined_one_that_are_new_are_still_reported_as_lost(monkeypatch):
    """The rule that every picture after `used` equals the last joined one must not hide a real loss: a picture that is new after a stop is still said."""
    content = noise_image(W, 900, 304)
    frames = [chrome_window(content, o, body=252) for o in (0, 130, 130, 390, 520)]  # the third is the second again: the join stops there, and the next two are new
    run = ScrollRun(lambda: None, lambda: None)
    run.frames = frames
    run.result()
    assert run.joined == 2 and "after picture 2" in run.join_error and "blank rows longer than the window" in run.join_error
    assert "the join stopped" not in run.join_error and "looked the same" not in run.join_error


def test_a_picture_the_run_calls_the_same_again_is_not_a_join_failure():
    """6 rows changed in one small block (a clock, a caret) is the same picture again for the run (2% of the rows, one block), and now for the join too: it used
    to find the 6 rows a few too many for its own count of the moving part, search for a shift, and fail with 'moved too far' on a complete picture."""
    content = noise_image(W, 620, 303)
    frames = [chrome_window(content, o) for o in (0, 130, 260, 368)]
    last = chrome_window(content, 368)
    for y in range(100, 106):
        for x in range(W):
            last.setPixelColor(x, y, QColor(1, 2, 3))
    frames.append(last)
    margin_rows = [_rows(f, 0) for f in frames]
    assert alike_rows(margin_rows[3], margin_rows[4]), "(the run would have ended on this pair)"
    report = {}
    out = stitch(frames, report)
    assert report["used"] == 5 and out.copy(0, 24, W, 620) == content


# ---- a seam is decided as it is made; no rows are kept for it ----
def test_a_join_of_a_window_with_a_side_pane_keeps_no_rows_for_its_seams():
    """With a pane that does not scroll, every pair's rows are cut to the moving columns; the seam check kept both cut copies of every pair until the join ended
    (and the best attempt stayed alive while the next one ran): 2.5 times the memory (414 MB against 165 MB for 40 pictures of 1200 x 900)."""
    import gc
    import tracemalloc

    from scrolling import _join_with

    w, h, step = 200, 300, 60
    content = noise_image(w, 1500, 5)
    pane = noise_image(30, h, 6)
    frames = []
    for k in range(21):
        f = content.copy(0, k * step, w, h)
        p = QPainter(f)
        p.drawImage(0, 0, pane)
        p.end()
        frames.append(f)
    rows = [_rows(f, 0) for f in frames]
    tracemalloc.start()
    try:
        at = _join_with(frames, rows, 0, 0)
        gc.collect()  # (garbage in cycles that other tests left to be collected is not rows held by the join)
        # only what scrolling.py itself allocated and still holds: a thread another test left running (a camera, a writer) allocates in the background too, which
        # the whole-process figure counted (33 MB in a full run, 0 when the file ran alone)
        snap = tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(True, "*scrolling.py")])
        kept = sum(stat.size for stat in snap.statistics("filename"))
    finally:
        tracemalloc.stop()
    assert at.used == 21 and at.bad_seams == 0, (at.used, at.bad_seams)
    assert kept < 200_000, f"{kept / 1e6:.1f} MB of rows are still held after the join (the cut rows of 20 seams were about 8 MB)"


# ---- a seam is bad when a row differs a lot, not when a caret does ----
def overlay_frames(overlay_wide=16, w=400, body=297, foot=3, step=60, total=1000):
    """A page of noise scrolled `step` rows at a time under a window with a 3-row footer; a 2-row mark `overlay_wide` pixels wide sits at the same place on the
    screen in every picture, 6 rows above the footer (a caret, a floating button)."""
    content = noise_image(w, total, 411)
    footer = noise_image(w, foot, 412)
    frames = []
    for off in list(range(0, total - body, step)) + [total - body]:
        f = QImage(w, body + foot, QImage.Format_ARGB32)
        p = QPainter(f)
        p.drawImage(0, 0, content.copy(0, off, w, body))
        p.drawImage(0, body, footer)
        p.fillRect(150, body - 6, overlay_wide, 2, QColor(255, 255, 255))  # (well inside the page: the picture's side margins are not compared)
        p.end()
        frames.append(f)
    return frames, content, footer


def test_a_small_mark_over_the_page_above_the_footer_does_not_make_every_seam_bad():
    """Exact compare: 10 of 10 exact pictures said 'N of the joins ... did not line up', and on some pages the false bad seams made a taller footer guess win
    that lost content rows."""
    frames, content, footer = overlay_frames(10)  # 10 of the 300 pixels that are compared (the page without its 50-pixel margins): 3%
    report = {}
    out = stitch(frames, report)
    assert report["used"] == len(frames), report
    assert out.height() == 1000 + 3
    assert out.copy(0, 1000, 400, 3) == footer
    wrong = sum(1 for a, b in zip(_rows(out.copy(0, 0, 400, 1000)), _rows(content)) if a != b)
    assert wrong <= 2 * len(frames), f"{wrong} rows differ from the page: only the mark itself (2 rows in each piece)"


def test_a_footer_taken_for_shorter_than_it_is_still_makes_its_seams_bad():
    """The check still does what it is for: rows that differ in most of their pixels (a footer's, repeated at the seam) are not a caret."""
    frames, content, footer = overlay_frames(0)
    from scrolling import _WIDE, _seam_mark_at

    rows = [_rows(f) for f in frames]
    h = frames[0].height()
    # the footer taken for 0 rows: the piece before ends with the footer's 3 rows, the next picture has content above its start
    assert _seam_mark_at(rows[0], rows[1], h, 0, 0, 60, h) == _WIDE
    assert _seam_mark_at(rows[0], rows[1], h, 0, 3, 60, h - 3) is None, "taken for its real height the seam checks out"


# ---- a run that ends on a blank picture says so ----
def blank_stretch_run(gap=(500, 950), height=1800, body=300, step=70):
    """A run over a page with a blank stretch taller than the window (the page goes on after it): the run ends inside the stretch, silently, with more than half
    the page missing."""
    content = QImage(W, height, QImage.Format_ARGB32)
    content.fill(0xFFFFFFFF)
    rnd = random.Random(8)
    for y in range(height):
        if y % 40 < 14 and not gap[0] <= y < gap[1]:
            for x in range(W):
                content.setPixel(x, y, 0xFF000000 | rnd.randrange(1 << 24))
    state = {"off": 0}

    def grab():
        return view(content, state["off"], body)

    def scroll():
        state["off"] = min(state["off"] + step, content.height() - body)

    run = ScrollRun(grab, scroll)
    while run.step():
        pass
    return run, content


def test_a_run_that_ends_inside_a_blank_stretch_says_the_last_picture_is_blank():
    run, content = blank_stretch_run()
    assert run.reason == "end" and (len(run.frames) - 1) * 70 + 300 < 1000, "the run stopped in the stretch (nothing changed for two pictures), well short of the 1800-row page"
    assert run.ended_on_blank(), "...and the last picture is blank all over: it is said, because pixels cannot tell this from the end of the page"


def test_a_run_that_ends_on_content_does_not_say_it():
    content = page(900, 93)
    state = {"off": 0}
    run = ScrollRun(lambda: view(content, state["off"], 300), lambda: state.__setitem__("off", min(state["off"] + 130, 600)))
    while run.step():
        pass
    assert run.reason == "end" and len(run.frames) > 2 and not run.ended_on_blank()
    one = ScrollRun(lambda: QImage(W, 300, QImage.Format_ARGB32), lambda: None)
    one.frames.append(one.grab())
    one.frames[0].fill(0xFFFFFFFF)
    one.reason = "end"
    assert not one.ended_on_blank(), "one blank picture is a window that does not scroll: it has its own note"


# ---- pins for what the tests could not see ----
def test_a_border_that_changes_in_every_picture_is_still_the_footer():
    """stitch must measure the header and footer with measure_static_rows (the border row may be a level off): with the exact count every pair says no footer,
    the footer is repeated at every seam, and the picture comes back with a warning. (The real-frames test passes either way: 11 of its 12 pairs agree.)"""
    content = noise_image(W, 900, 305)
    offs = [0, 130, 260, 390, 520, 648]
    frames = [chrome_window(content, o, jitter_bottom=bool(k % 2)) for k, o in enumerate(offs)]
    exact = [static_rows(_rows(a), _rows(b))[1] for a, b in zip(frames, frames[1:])]
    assert exact == [0] * 5, "(every pair has its last row different: the exact count says no footer)"
    report = {}
    out = stitch(frames, report)
    assert report["used"] == 6, report
    assert out.copy(0, 24, W, 900) == content


def test_a_seam_whose_rows_differ_by_a_level_is_still_bad():
    """The seam compare must stay exact: a footer whose rows differ from the content above the seam by one level (a dark theme) is still a footer taken for shorter
    than it is. (A tolerant compare of the rows, like the header measure, would call it the same and repeat it at every seam.)"""
    from scrolling import _WIDE, _seam_mark_at

    def rows(level):
        return [bytes((level, 20, 30, 255)) * 100 for _ in range(60)]

    plain, faint = rows(40), rows(41)
    assert _seam_mark_at(plain, faint, 60, 0, 0, 20, 60) == _WIDE
    assert _seam_mark_at(plain, rows(40), 60, 0, 0, 20, 60) is None


def test_when_the_first_guess_is_clean_but_short_a_later_complete_one_still_wins(monkeypatch):
    """The loop must stop only at a clean AND complete join: a first guess that is clean because it stopped early (few seams, none bad) must not end the search."""
    import scrolling

    frames = frames_for(page(900, 64), 300, 130)
    n = len(frames)

    def fake_join(frames_, all_rows, top, bottom, alike=True):
        at = scrolling._Attempt(top, bottom)
        at.pieces = [frames_[0]]
        at.used, at.bad_seams = (3, 0) if bottom == 6 else (n, 1)  # the first guess: clean and short. The second: complete, one seam that did not line up
        return at

    monkeypatch.setattr(scrolling, "_join_with", fake_join)
    monkeypatch.setattr(scrolling, "_assumptions", lambda measured: [(0, 6), (0, 226)])
    report = {}
    stitch(frames, report)
    assert report["used"] == n, "the complete join wins over the clean short one"


# ---- a seam may pass with differing rows only for an overlay, never for the thin edge rows of a line of text ----
def _px(v):
    return bytes((v, v, v, 255))


def thin_text_page(w, h, seed, gaps, thin=0.03, dens=0.3):
    """Rows of a page of text: a line is 14 rows in every 40; the first and the last 3 rows of a line are thin (an ascender or a descender: about 3% of the pixels
    are ink), the 8 in the middle are dense; blank rows between lines and in the blank gaps."""
    rnd = random.Random(seed)
    blank = _px(250) * w
    gs = set()
    for a, n in gaps:
        gs.update(range(a, a + n))
    rows = []
    for y in range(h):
        k = y % 40
        if y in gs or k >= 14:
            rows.append(blank)
            continue
        d = thin if (k < 3 or k >= 11) else dens
        rows.append(b"".join(bytes((rnd.randrange(0, 120), rnd.randrange(0, 120), rnd.randrange(0, 120), 255)) if rnd.random() < d else _px(250) for _ in range(w)))
    return rows


def _image_of(rows):
    w = len(rows[0]) // 4
    return QImage(b"".join(rows), w, len(rows), w * 4, QImage.Format_ARGB32).copy()


GAPS_A = [(857, 226), (642, 67), (576, 258)]
GAPS_B = [(752, 182)]
GAPS_C = [(519, 171), (731, 174)]


@pytest.mark.parametrize("w,seed,body,step,gaps", [(120, 0, 300, 130, GAPS_A), (120, 12, 250, 70, GAPS_B), (240, 0, 300, 130, GAPS_A), (240, 27, 250, 130, GAPS_C),
                                                  (480, 12, 250, 70, GAPS_B), (480, 27, 250, 130, GAPS_C)])
def test_the_thin_top_and_bottom_rows_of_a_line_at_a_blank_gap_are_not_lost_at_any_width(w, seed, body, step, gaps):
    """The 5% seam rule called these seams clean (a thin row differs from a blank one in 1 to 5% of its pixels) and the join stopped at its first guess: a
    page of text with a blank gap came back without the top or the bottom rows of some lines, quietly (95 pages in 1,200, against 11 before it)."""
    from collections import Counter

    content = thin_text_page(w, 1200, seed, gaps)
    frames, off = [], 0
    while True:
        frames.append(_image_of(content[off: off + body]))
        if off + body >= len(content):
            break
        off = min(off + step, len(content) - body)
    report = {}
    out = stitch(frames, report)
    have, want = Counter(_rows(out)), Counter(content)
    blank = _px(250) * w
    lost = sum(max(0, want[r] - have[r]) for r in want if r != blank)
    assert lost == 0 or "warning" in report or report.get("used", len(frames)) < len(frames), f"{lost} content rows are missing and nothing says so"


def test_a_seam_mark_is_the_place_of_one_small_block_or_wide_or_nothing():
    from scrolling import _WIDE, _seam_mark

    MARK_ROWS, MARK_WIDTH = 4, 40  # the documented numbers, written out: a block of 40 columns by 4 rows

    def row(*cols, w=200):
        return b"".join(bytes((9, 9, 9, 255)) if c in cols else bytes((0, 0, 0, 255)) for c in range(w))

    same = [row(), row(), row()]
    assert _seam_mark(same, [row(), row(), row()]) is None
    inside = [row(10, 10 + MARK_WIDTH - 1), row(), row()]  # as wide as a mark may be
    assert _seam_mark(same, inside) == (10, 10 + MARK_WIDTH - 1, 3, 3)
    assert _seam_mark(same, [row(10, 10 + MARK_WIDTH), row(), row()]) == _WIDE, "one column wider is content"
    tall = [row(5)] * MARK_ROWS + [row()] * 3
    assert _seam_mark([row()] * (MARK_ROWS + 3), tall)[3] == MARK_ROWS + 3 - (MARK_ROWS - 1), "as tall as a mark may be"
    assert _seam_mark([row()] * (MARK_ROWS + 3), [row(5)] * (MARK_ROWS + 1) + [row()] * 2) == _WIDE, "one row taller is content"
    two = [row(5), row(), row(30), row()]
    assert _seam_mark([row()] * 4, two) != _WIDE, "two small differences in one block are one mark"


def test_a_mark_counts_as_an_overlay_only_when_it_is_repeated_at_the_same_place():
    from scrolling import _WIDE, _bad_seams

    MARK_REPEATS = 3  # (written out on purpose)

    m, other = (10, 20, 3, 2), (90, 99, 3, 3)
    assert _bad_seams([]) == 0 and _bad_seams([None, None]) == 0
    assert _bad_seams([m] * MARK_REPEATS) == 0, "the same mark in every one of enough seams is something over the page"
    assert _bad_seams([m] * (MARK_REPEATS - 1)) == MARK_REPEATS - 1, "...but in fewer it is not shown to be"
    assert _bad_seams([m, other, m, m, None]) == 1, "a mark somewhere else, alone, is content"
    assert _bad_seams([m, m, m, _WIDE, None]) == 1, "and a wide difference (a footer repeated) is bad whatever else is there"
    assert MARK_REPEATS >= 2, "(a mark that is alone cannot be told from the edge of a line of text)"


# ---- the join judges 'the same picture again' on the geometry the run judged it on ----
def bar_page_rows(width, height, bars, seed):
    """A sparse page as rows: blank, with vertical bars 2 pixels wide at the given columns (each column its own noise colors)."""
    rnd = random.Random(seed)
    cols = {}
    for x in bars:
        for dx in range(2):
            cols[x + dx] = [bytes((rnd.randrange(0, 120), rnd.randrange(0, 120), rnd.randrange(0, 120), 255)) for _ in range(height)]
    blank = _px(250)
    return [b"".join(cols[x][y] if x in cols else blank for x in range(width)) for y in range(height)]


def test_a_sideways_run_over_a_sparse_page_is_joined_whole_not_cut_to_its_first_picture():
    """A few columns changing (2% of the window's 300 columns, in one block) is the same picture again for alike_rows, and the join turned the pictures and applied
    it to their ROWS: the run (on the unturned rows) took 8 pictures of a page with four thin bars and the join kept 1, with a note."""
    rows = bar_page_rows(1500, 150, [100, 500, 900, 1300], 3)
    off = {"x": 0}

    def grab():
        return _image_of([r[off["x"] * 4:(off["x"] + 300) * 4] for r in rows])

    def scroll():
        off["x"] = min(off["x"] + 10, 1500 - 300)

    run = ScrollRun(grab, scroll)
    run.axis = "h"
    while run.step():
        pass
    assert len(run.frames) >= 6, len(run.frames)
    out = run.result()
    assert run.joined == len(run.frames) and run.join_error == "" and run.join_warning == "", (run.joined, run.join_error)
    assert out.width() > 300 and out.height() == 150


def test_the_join_of_turned_pictures_stops_on_exactly_the_same_picture_only(monkeypatch):
    import scrolling

    seen = []
    real = scrolling.alike_rows
    monkeypatch.setattr(scrolling, "alike_rows", lambda a, b: (seen.append(1), real(a, b))[1])
    rows = bar_page_rows(1500, 150, [100, 500, 900, 1300], 3)
    sideways = [_image_of([r[x * 4:(x + 300) * 4] for r in rows]) for x in range(0, 60, 10)]
    scrolling.stitch_horizontal(sideways)
    assert seen == [], "alike_rows is the run's test on the pictures as taken: the turned pictures are not judged by it"
    scrolling.stitch(frames_for(page(900, 95), 300, 130))
    assert seen, "...and a vertical join does use it"


def test_pictures_that_are_all_the_same_are_all_accounted_for():
    """A join of n pictures that are the same picture says it used one of n: ScrollRun worded that as a failure ('the pictures after picture 1 did not match')."""
    f = frames_for(page(900, 96), 300, 130)[0]
    report = {}
    out = stitch([f, f.copy(), f.copy()], report)
    assert report["used"] == 3 and out == f
    run = ScrollRun(lambda: None, lambda: None)
    run.frames = [f, f.copy(), f.copy()]
    run.result()
    assert run.joined == 3 and run.join_error == ""


def test_a_thin_new_bar_in_a_sideways_run_is_not_forgiven_by_the_pictures_after_it():
    """The 'every picture after the stop is the last joined one again' rule is the run's test on the pictures as taken. On turned pictures it would read a thin bar
    that entered (2 of 300 columns, one block) as the same picture again and claim every picture is in the result."""
    from scrolling import stitch_horizontal

    rows = bar_page_rows(1500, 150, list(range(20, 1480, 13)), 3)  # (bars every 13 columns: a shift of 100 is plain to see)
    x0 = _image_of([r[0:300 * 4] for r in rows])
    x1 = _image_of([r[100 * 4:400 * 4] for r in rows])

    def with_columns(img, cols):
        out = img.copy()
        for c in cols:
            for y in range(150):
                out.setPixelColor(c, y, QColor(10, 200, 10))
        return out

    x2 = with_columns(x1, [250, 251])
    x3 = with_columns(x2, [260, 261])
    report = {}
    stitch_horizontal([x0, x1, x2, x3], report)
    assert report["used"] == 2, report


# ---- 'ended on a blank picture' is judged on the part that moves ----
def stretch_page(height=1800, gap=(500, 950), seed=8):
    """Text-like bands with a blank stretch taller than a window (the page goes on after it)."""
    content = QImage(W, height, QImage.Format_ARGB32)
    content.fill(0xFFFFFFFF)
    rnd = random.Random(seed)
    for y in range(height):
        if y % 40 < 14 and not gap[0] <= y < gap[1]:
            for x in range(W):
                content.setPixel(x, y, 0xFF000000 | rnd.randrange(1 << 24))
    return content


def run_over(content, frame_of, step=70, body=252):
    state = {"off": 0}
    run = ScrollRun(lambda: frame_of(state["off"]), lambda: state.__setitem__("off", min(state["off"] + step, content.height() - body)))
    while run.step():
        pass
    return run


def with_pane(f, width=30):
    p = QPainter(f)
    p.drawImage(0, 0, noise_image(width, f.height(), 77))
    p.end()
    return f


def with_caret(f):
    p = QPainter(f)
    p.fillRect(60, 120, 3, 2, QColor(0, 0, 0))  # (a caret that does not blink in this picture: a mark in the moving part)
    p.end()
    return f


@pytest.mark.parametrize("name,frame", [
    ("no chrome", lambda c, off: view(c, off, 252)),
    ("header and footer", lambda c, off: chrome_window(c, off)),
    ("header only", lambda c, off: chrome_window(c, off, chrome=24, body=252).copy(0, 0, W, 24 + 252)),
    ("a side pane with content", lambda c, off: with_pane(view(c, off, 252))),
    ("a caret in the moving part", lambda c, off: with_caret(view(c, off, 252))),
    ("header, footer and a border that is a level off now and then", lambda c, off: chrome_window(c, off, jitter_top=(off // 70) % 2 == 1, jitter_bottom=(off // 70) % 3 == 1)),
])
def test_a_run_that_ends_inside_a_blank_stretch_says_so_with_or_without_chrome_a_pane_or_a_caret(name, frame):
    """said it only when the whole last picture was one color: with a header, a footer, a pane or a caret the same run ended in the same stretch, with the same
    loss, and said nothing (4 of 4 pages in each case)."""
    content = stretch_page()
    run = run_over(content, lambda off: frame(content, off))
    assert run.reason == "end" and (len(run.frames) - 1) * 70 + 252 < 1000, (name, len(run.frames))
    assert run.ended_on_blank(), name


def test_ended_on_blank_is_not_said_for_a_run_that_did_not_end_on_a_blank_moving_part():
    content = stretch_page()
    run = run_over(content, lambda off: chrome_window(content, off))
    assert run.ended_on_blank()
    run.reason = "limit"
    assert not run.ended_on_blank(), "a run that stopped for another reason says nothing about blank"
    run.reason = "end"
    run.axis = "h"
    assert not run.ended_on_blank(), "a sideways run is not judged (its note says 'below')"
    run.axis = "v"
    # content in the moving part of the last picture
    run.frames[-1] = chrome_window(content, 0)
    assert not run.ended_on_blank()
    # the first row blank only
    last = chrome_window(content, 0)
    for x in range(W):
        last.setPixelColor(x, 24, QColor(255, 255, 255))
    run.frames[-1] = last
    assert not run.ended_on_blank(), "one blank row is not a blank picture"
    # two colors: a blank white half and a blank gray half is not 'one color all over'
    two = chrome_window(content, 520)
    p = QPainter(two)
    p.fillRect(0, 24, W, 126, QColor(255, 255, 255))
    p.fillRect(0, 150, W, 126, QColor(200, 200, 200))
    p.end()
    run.frames[-1] = two
    assert not run.ended_on_blank()


def test_a_run_the_person_scrolls_does_not_say_the_last_picture_is_blank():
    from scrolling import FollowRun

    content = stretch_page()
    follow = FollowRun(lambda: chrome_window(content, 520))
    follow.frames = [chrome_window(content, 0), chrome_window(content, 520)]
    follow.reason = "end"
    assert not follow.ended_on_blank(), "axis is 'auto' for a run the person scrolls: there is no 'below' to say"


def test_what_stays_is_the_height_most_pairs_agree_on_not_what_one_pair_of_mostly_blank_pictures_says():
    """Two mostly blank pictures that differ in one small band say that nearly everything stays (everything else is blank in both). Judged on that, the lines of
    text in the last picture would be 'header' and 'footer' and the picture 'blank': the other pairs (the content moved all the way) say what really stays."""

    def noise_row(seed):
        rnd = random.Random(seed)
        return b"".join(bytes((rnd.randrange(0, 120), rnd.randrange(0, 120), rnd.randrange(0, 120), 255)) for _ in range(W))

    blank = _px(250) * W

    def pic(lines):
        rows = [blank] * 300
        for y, seed in lines.items():
            rows[y] = noise_row(seed)
        return _image_of(rows)

    p1 = pic({30: 1, 110: 2, 190: 3})
    p2 = pic({70: 2, 150: 3, 230: 4})
    p3 = pic({30: 2, 110: 3, 190: 4, 270: 5})
    a = pic({70: 3, 150: 4, 230: 5, **{100 + k: 10 + k for k in range(8)}})  # (the same lines moved on once more, and a band of 8 rows)
    b = pic({70: 3, 150: 4, 230: 5})
    run = ScrollRun(lambda: None, lambda: None)
    run.frames = [p1, p2, p3, a, b, b.copy()]
    run.reason = "end"
    assert not run.ended_on_blank(), "the last picture has three lines of text on it"


# ---- both sides of every threshold, and the mutations that survived ----
def test_alike_rows_has_its_limits_where_they_are_documented_on_both_sides():
    """at most 2% of the rows (6 of 300), all inside one block of at most MAX_BLINK_SPAN (40) rows; the outermost EDGE_ROWS (4) rows at each end may be up to
    ROW_TOLERANCE (3) levels off."""
    EDGE_ROWS, MAX_BLINK_SPAN, ROW_TOLERANCE = 4, 40, 3  # the documented numbers, written out: changing a threshold must fail here, and be done on purpose

    base = [bytes((k % 251, 7, 9, 255)) * 20 for k in range(300)]

    def changed(*indexes, by=1):
        rows = list(base)
        for i in indexes:
            rows[i] = bytes((rows[i][0] ^ 0x80, 7, 9, 255)) * 20 if by is None else bytes((rows[i][0] + by, 7, 9, 255)) * 20
        return rows

    six = list(range(100, 106))
    assert alike_rows(base, changed(*six, by=None)), "6 of 300 rows is 2%"
    assert not alike_rows(base, changed(*range(100, 107), by=None)), "7 rows is more than 2%"
    assert alike_rows(base, changed(100, 100 + MAX_BLINK_SPAN, by=None)), "two rows 40 apart are one block"
    assert not alike_rows(base, changed(100, 101 + MAX_BLINK_SPAN, by=None)), "41 apart are two"
    six_more = list(range(100, 106))  # (6 rows that really changed: exactly the 2% allowance, so the edge rows must not count for the picture to be the same)
    edge = list(range(EDGE_ROWS))
    both = changed(*edge, by=ROW_TOLERANCE)
    for i in six_more:
        both[i] = bytes((base[i][0] ^ 0x80, 7, 9, 255)) * 20
    assert alike_rows(base, both), "the outermost 4 rows, 3 levels off, do not count"
    worse = changed(*edge, by=ROW_TOLERANCE + 1)
    for i in six_more:
        worse[i] = bytes((base[i][0] ^ 0x80, 7, 9, 255)) * 20
    assert not alike_rows(base, worse), "...4 levels off do: 10 rows is over 2%"
    from scrolling import same_row

    assert same_row(base[0], changed(0, by=ROW_TOLERANCE)[0]) and not same_row(base[0], changed(0, by=ROW_TOLERANCE + 1)[0])
    assert alike_rows(base, changed(*range(EDGE_ROWS + 6), by=1)), "rows 5 to 10 count (6 of them: 2%), the 4 outermost do not"
    assert not alike_rows(base, changed(*range(EDGE_ROWS + 7), by=1)), "...one more row past the edge is over 2%: it is content, however faint"
    assert alike_rows(base, changed(299, 298, 297, 296, by=ROW_TOLERANCE)), "the same at the bottom"


def test_measure_static_rows_forgives_the_edges_by_three_levels_and_no_more():
    EDGE_ROWS, ROW_TOLERANCE = 4, 3  # (written out on purpose, see above)

    a = [bytes((k % 251, 7, 9, 255)) * 20 for k in range(60)]
    b = list(a)
    b[0] = bytes((a[0][0] + ROW_TOLERANCE, 7, 9, 255)) * 20
    assert measure_static_rows(a, b) == (60, 0), "3 levels off in the outermost row: still the same row"
    b[0] = bytes((a[0][0] + ROW_TOLERANCE + 1, 7, 9, 255)) * 20
    assert measure_static_rows(a, b)[0] == 0, "4 levels off: the header starts after it"
    c = list(a)
    c[EDGE_ROWS] = bytes((a[EDGE_ROWS][0] + 1, 7, 9, 255)) * 20
    assert measure_static_rows(a, c)[0] == EDGE_ROWS, "the 5th row is not forgiven"


def test_a_seam_looks_only_at_the_rows_the_piece_before_it_has():
    """prev_len: a piece that adds 3 rows has only 3 rows above the seam of the piece after it (the rows before those are the piece before THAT one)."""
    from scrolling import _seam_mark_at

    def row(v):
        return bytes((v, 1, 2, 255)) * 200

    h = 40
    prev = [row(k) for k in range(h)]
    new = [row(j + 20) for j in range(h)]  # scrolled by s = 20: new[j] is prev[j + 20], and the rows the seam compares are prev[h-8:h] against new[h-20-8:h-20]
    new[h - 20 - 6] = row(200)
    assert _seam_mark_at(prev, new, h, 0, 0, 20, h) is not None, "with the whole moving part behind it the row is seen"
    assert _seam_mark_at(prev, new, h, 0, 0, 20, 3) is None, "a piece that adds 3 rows is compared on 3 rows: the differing row is not among them"


def test_the_pictures_after_a_stop_are_not_forgiven_when_the_stop_picture_itself_is_new():
    """The upgrade checks the picture the join stopped at as well as the ones after it: a stop that find_shift made on a picture that is NOT the same again must
    not be forgiven because a later picture happens to be."""
    frames = frames_for(page(900, 97), 300, 130)
    stop = frames[-1].copy()
    for y in (40, 260):  # two rows changed more than 40 rows apart: not the same picture again for the run, nothing moved for find_shift (2 rows of 300)
        for x in range(W):
            stop.setPixelColor(x, y, QColor(1, 2, 3))
    frames = frames + [stop, frames[-1].copy()]
    report = {}
    stitch(frames, report)
    assert report["used"] == len(frames) - 2, report


def test_the_seam_after_a_short_piece_looks_only_at_the_rows_of_that_piece():
    """End to end: a piece that adds 5 rows is followed by one that adds 100. The seam after it compares 5 rows (the piece), not 8: a mark in the 3 rows above
    them belongs to the seam before, and is counted there once."""
    content = noise_image(W, 600, 98)
    frames = [view(content, off, 300) for off in (0, 100, 105, 205, 300)]
    for x in range(40, 43):  # a small mark in the third picture, 8 rows above its foot: in the rows of the piece before it, not in its own 5-row piece
        frames[2].setPixelColor(x, 292, QColor(255, 255, 255))
    report = {}
    stitch(frames, report)
    assert report["warning"].startswith("1 of the joins"), report


# ---- the mutations that survived, one test each ----
def _noise_row(seed, w=W):
    rnd = random.Random(seed)
    return b"".join(bytes((rnd.randrange(0, 120), rnd.randrange(0, 120), rnd.randrange(0, 120), 255)) for _ in range(w))


def _ended_run(last_body, w=W, bodies=4, hdr=20, ftr=20, body_rows=100, same_rows=None, footer_jitter=None):
    """A run that ended: `bodies` pictures with a header, a footer that stay and a body that changes every time, then the last picture (body = last_body(rows)),
    then the same picture again (the end). same_rows: {picture: n} the first n body rows of that picture are the rows of the one before it (a pair that measures
    a longer header); footer_jitter: {picture: k}: footer row k of that picture differs from the one before (a pair that measures a shorter footer)."""
    header = [_noise_row(1000 + i, w) for i in range(hdr)]
    footer = [_noise_row(2000 + i, w) for i in range(ftr)]
    pics = []
    for p in range(bodies):
        body = [_noise_row(p * 1000 + j, w) for j in range(body_rows)]
        if same_rows and p in same_rows:
            body[: same_rows[p]] = pics[-1][hdr: hdr + same_rows[p]]
        foot = list(footer)
        if footer_jitter and p in footer_jitter:
            foot[footer_jitter[p]] = _noise_row(777 + p, w)
        pics.append(header + body + foot)
    pics.append(header + last_body(body_rows, w) + footer)
    frames = [_image_of(rows) for rows in pics] + [_image_of(pics[-1])]
    run = ScrollRun(lambda: None, lambda: None)
    run.frames = frames
    run.reason = "end"
    return run


def _white(n, w=W):
    return [_px(250) * w] * n


def test_ended_on_blank_baseline_for_the_hand_made_runs_below():
    assert _ended_run(lambda n, w: _white(n, w)).ended_on_blank()


def test_the_header_is_the_height_most_pairs_agree_on_not_the_longest_one_pair_measured():
    """One pair of pictures that happens to share its first 5 body rows measures a header 5 rows too long: the other three pairs say 20. The last picture has content in
    those 5 rows, so it is not blank."""
    content = [_noise_row(31 + k) for k in range(5)]
    run = _ended_run(lambda n, w: content + _white(n - 5, w), same_rows={2: 5})
    assert not run.ended_on_blank()


def test_the_footer_is_the_height_most_pairs_agree_on_not_the_shortest_one_pair_measured():
    """One pair differs in a footer row (a clock in it): it measures a footer 15 rows too short; the footer is the rows the others agree on, and they are not content."""
    run = _ended_run(lambda n, w: _white(n, w), footer_jitter={0: 5})
    assert run.ended_on_blank()


def test_the_pairs_that_are_the_same_picture_again_do_not_vote_for_the_header_and_footer():
    """Two pictures that are the same measure 'everything stays': counted, they would outvote the real pairs and the header and footer would be cut off as nothing."""
    run = _ended_run(lambda n, w: _white(n, w), bodies=2)
    run.frames = run.frames[:2] + [run.frames[1].copy() for _ in range(4)] + run.frames[2:]
    assert run.ended_on_blank(), "the header and footer are 20 rows each, as the two real pairs say"


def test_the_pane_is_found_in_a_picture_with_something_on_it_not_in_the_one_just_before_the_end():
    """The run ended on a picture with content (a page that ends with text): the picture before it is the same picture, and every column of it is 'the same' as the
    last: taken for a pane that does not scroll, the whole picture would be cut away and called blank."""
    body = [_noise_row(900 + j) for j in range(100)]
    run = _ended_run(lambda n, w: body)
    assert not run.ended_on_blank()


def test_a_last_picture_of_stripes_or_a_gradient_is_not_blank():
    """Every row alike but not one color (a vertical-stripe or gradient background): nothing to recognize a place by, and not 'blank'."""
    stripe = bytes(b for x in range(W) for b in ((x * 5) % 200, 40, 40, 255))
    run = _ended_run(lambda n, w: [stripe] * n)
    assert not run.ended_on_blank()


def test_the_blank_test_allows_two_percent_of_odd_rows_and_not_ten():
    some = [_noise_row(500 + k) for k in range(10)]
    assert not _ended_run(lambda n, w: _white(40, w) + some + _white(n - 50, w)).ended_on_blank(), "10 rows of 100 are content"
    assert _ended_run(lambda n, w: _white(40, w) + some[:2] + _white(n - 42, w)).ended_on_blank(), "2 rows of 100 are a mark (a caret, a button)"


def test_ended_on_blank_leaves_out_the_side_margin_where_a_scroll_bar_is():
    """A picture wide enough to have a side margin (a scroll bar that moves, a handle that is not blank) is judged without it."""
    w = 240
    bar = lambda n, w=w: [b"".join([_px(250) * (w - 20)] + [_noise_row(300 + k, 20)]) for k in range(n)]
    assert _ended_run(lambda n, w2: bar(n), w=w).ended_on_blank()


def test_a_shift_of_less_overlap_than_15_percent_is_not_trusted_and_10_percent_is_still_not():
    prev = [_noise_row(4000 + k, 8) for k in range(300)]
    ten = prev[270:] + [_noise_row(5000 + k, 8) for k in range(270)]  # moved 270 rows: 30 rows (10% of 300) overlap
    assert find_shift(prev, ten, 0, 0) == -1
    twenty = prev[240:] + [_noise_row(6000 + k, 8) for k in range(240)]  # 60 rows (20%) overlap
    assert find_shift(prev, twenty, 0, 0) == 240


def test_a_seam_looks_at_8_rows_and_no_more_however_many_the_piece_before_it_has():
    from scrolling import _seam_mark_at

    def row(v):
        return bytes((v, 1, 2, 255)) * 200

    h = 60
    prev = [row(k) for k in range(h)]
    new = list(prev)
    new[h - 12] = row(222)  # 12 rows above the seam of an unshifted piece: outside the 8 rows
    assert _seam_mark_at(prev, new, h, 0, 0, 0, 100) is None
    new[h - 8] = row(223)  # the 8th row above it: inside
    assert _seam_mark_at(prev, new, h, 0, 0, 0, 100) is not None


def test_a_seam_is_as_long_as_the_room_above_the_shift_in_the_picture_the_piece_comes_from():
    """A shift of 35 in a 40-row picture leaves 5 rows above the piece: 5 rows are compared, not 8 (the other 3 would be rows that are not there)."""
    from scrolling import _seam_mark_at

    def row(v):
        return bytes((v, 1, 2, 255)) * 200

    h = 40
    prev = [row(k) for k in range(h)]
    new = [row(100 + k) for k in range(h)]
    for k in range(5):  # the 5 rows above the piece in `new` are the rows the piece before ends with
        new[h - 35 - 5 + k] = prev[h - 5 + k]
    assert _seam_mark_at(prev, new, h, 0, 0, 35, 100) is None
    new[h - 35 - 3] = row(250)  # one of the 5 rows is not the row the piece before ends with
    assert _seam_mark_at(prev, new, h, 0, 0, 35, 100) is not None, "the 5 rows that are there are compared"


def test_the_pane_columns_come_from_a_picture_that_differs_not_from_one_that_is_the_same_with_a_caret():
    """The last picture and the one before it are the same but for a caret: columns 'the same in both' are all but the caret's, which would make everything else a
    'pane' and the page (text on the left) blank. The pane is looked for in a picture that really differs."""
    text = [_noise_row(700 + j, 60) + _px(250) * (W - 60) for j in range(100)]
    run = _ended_run(lambda n, w: text)
    last = run.frames[-1].copy()
    for x in range(80, 83):
        for y in (60, 61):
            last.setPixelColor(x, y, QColor(0, 0, 0))
    run.frames[-1] = last
    assert not run.ended_on_blank()


def _page_with_a_blank_stretch(first_step=170, gap=(245, 499), body=300, height=1200):
    """Frames of a page with a blank stretch in the middle, scrolled by 170 (the first turn `first_step`), the last picture at the end of the page."""
    content = stretch_page(height=height, gap=gap)
    offs = [0, first_step]
    while offs[-1] + 170 < height - body:
        offs.append(offs[-1] + 170)
    offs.append(height - body)
    return [view(content, o, body) for o in offs]


def test_a_pair_in_the_middle_whose_overlap_is_blank_takes_the_step_the_other_pairs_agree_on_not_the_smallest_shift_that_fits():
    """with nothing in the overlap every shift that fits is as good as the next, and the smallest won: the blank stretch was shortened without a word (here by
    95 of 1200 rows). A wheel turn repeats, so the step the pairs with content agree on is the better guess."""
    out = stitch(_page_with_a_blank_stretch(gap=(245, 499)))
    assert out.height() == 1200, out.height()


def test_the_step_is_the_one_most_pairs_with_content_share_not_the_largest_or_the_first():
    """The first turn was shorter (100); the others 170: the guessed pair takes 170, the most common, not 100 (the first) and not 170 by being the largest of two."""
    assert stitch(_page_with_a_blank_stretch(first_step=100, gap=(300, 600))).height() == 1200
    assert stitch(_page_with_a_blank_stretch(first_step=60, gap=(300, 600))).height() == 1200


def test_the_last_pair_of_a_page_keeps_the_smallest_shift_that_fits_it_moves_by_less_than_a_step():
    """the pair that reaches the end of a page that has blank space below the text moved by the rest of the page, not by a whole step: taking the step added up to a
    step of white (here 980 rows for pictures that traveled 570 + 300). The picture is never taller than the pictures' total travel."""
    content = stretch_page(height=1500, gap=(540, 1500))
    frames = [view(content, o, 300) for o in (0, 170, 340, 510, 570)]
    assert stitch(frames).height() <= 570 + 300


def _page_that_ends_in_white(height=1500, gap=(245, 499), text_ends=760):
    content = stretch_page(height=height, gap=gap)
    for y in range(text_ends, height):
        for x in range(W):
            content.setPixel(x, y, 0xFFFFFFFF)
    return content


def test_a_blank_stretch_in_the_middle_gets_the_step_and_the_last_short_pair_of_the_page_does_not():
    """with both in one capture: the middle pair is a guess that takes the step the others agree on, and the last pair (the rest of the page, 60 rows) is a guess that does
    not: the picture is not taller than the pictures' total travel (570 + 300 ... 740 + 300)."""
    frames = [view(_page_that_ends_in_white(), o, 300) for o in (0, 170, 340, 510, 680, 740)]
    assert stitch(frames).height() <= 740 + 300


def test_an_uneven_run_has_no_step_to_prefer_and_keeps_the_smallest_shift_that_fits():
    """case 2: a person who scrolls by hand has a different step each time; 'the most common' of them is the first of several, taking it made the picture taller than
    the pictures' travel."""
    content = stretch_page(height=1200, gap=(300, 600))
    frames = [view(content, o, 300) for o in (0, 100, 260, 420, 590, 760, 900)]
    assert stitch(frames).height() <= 900 + 300


def test_one_row_of_content_in_the_overlap_is_enough_for_the_shift_that_matches_it():
    blank = _px(250) * 8
    prev = [blank] * 60
    prev[40] = _noise_row(9400, 8)
    new = [blank] * 60
    new[25] = _noise_row(9400, 8)  # the same row 15 rows higher: the picture moved by 15
    assert find_shift(prev, new, 0, 0) == 15
    assert find_shift(prev, new, 0, 0, prefer=45) == 15, "45 fits too (nothing but blank in its overlap), but 15 matches a row that has something in it"


def test_the_step_is_only_a_tie_break_a_shift_with_content_in_the_overlap_is_not_overruled():
    content = stretch_page(height=1800, gap=(500, 950))
    frames = [view(content, off, 252) for off in (0, 130, 200, 330, 400)]  # steps 130, 70, 130, 70: no step is "the" step
    out = stitch(frames)
    assert out.height() == 400 + 252, out.height()


def test_find_shift_prefers_the_given_step_only_when_the_overlap_is_blank():
    prev = [_noise_row(9100 + k, 8) for k in range(10)] + [_px(250) * 8] * 190
    new = [_px(250) * 8] * 200
    assert find_shift(prev, new, 0, 0) == 10
    assert find_shift(prev, new, 0, 0, prefer=130) == 130
    assert find_shift(prev, new, 0, 0, prefer=5) == 10, "a step that does not fit (content would be in the overlap) is not used"


def test_a_step_that_fits_a_blank_overlap_does_not_overrule_a_shift_that_matches_content():
    prev = [_px(250) * 8] * 200
    new = [_px(250) * 8] * 200
    prev = prev[:115] + [_noise_row(9300 + k, 8) for k in range(10)] + prev[125:]
    new = new[:75] + [_noise_row(9300 + k, 8) for k in range(10)] + new[85:]
    assert find_shift(prev, new, 0, 0) == 40
    assert find_shift(prev, new, 0, 0, prefer=130) == 40, "130 would fit too (blank against blank), but 40 matches the rows that have something in them"
