from conftest import as_static
import safetext
"""slow work on a big picture runs off the window's thread with a Cancel, and a picture over the limit is refused with a sentence."""
import threading
import time

import pytest
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

import effects
import heavywork
import pixels
from document import AROUND, Document


@pytest.fixture
def window(qapp):
    w = QWidget()
    w.resize(300, 200)
    w.show()
    heavywork.set_window(w)
    yield w
    heavywork.set_window(None)
    w.close()

class _OnMain(QObject):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = None

    @Slot()
    def ask(self):
        self.result = self.fn()


def on_main_thread(fn):
    """Runs fn on the program's thread and gives back what it returns (from a worker thread, it waits for the program's thread to do it)."""
    if threading.current_thread() is threading.main_thread():
        return fn()
    from PySide6.QtCore import QMetaObject
    box = _OnMain(fn)
    box.moveToThread(QApplication.instance().thread())
    QMetaObject.invokeMethod(box, "ask", Qt.BlockingQueuedConnection)
    return box.result



def big(w=1800, h=1200, color="#336699"):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(color))
    return img


def rect_mask(img, rect):
    m = pixels.new_mask(img.size())
    p = QPainter(m)
    p.fillRect(rect, QColor(255, 255, 255))
    p.end()
    return m


def test_small_work_is_done_on_the_spot_and_big_work_on_a_worker_while_the_window_goes_on(window):
    where = {}

    def work(check):
        where["thread"] = threading.current_thread()
        time.sleep(0.25)
        return "done"

    got, why = heavywork.run(work, 100, "small")
    assert (got, why) == ("done", "") and where["thread"] is threading.main_thread()
    ticks = []
    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    got, why = heavywork.run(work, heavywork.SLOW_AFTER, "big")
    timer.stop()
    assert (got, why) == ("done", "")
    assert where["thread"] is not threading.main_thread(), "the work ran on a worker thread"
    assert len(ticks) >= 5, "and the window's own events went on meanwhile (it was not frozen)"
    assert heavywork._current is None and not QApplication.activeModalWidget(), "the progress window is gone"


def test_cancel_stops_the_work_and_gives_back_nothing(window):
    stopped = []

    def work(check):
        for _ in range(200):
            time.sleep(0.02)
            check()
        stopped.append("finished")
        return "done"

    QTimer.singleShot(150, heavywork.cancel_current)
    t = time.time()
    got, why = heavywork.run(work, heavywork.SLOW_AFTER, "big")
    assert got is None and why == heavywork.CANCELLED and time.time() - t < 2.0
    end = time.time() + 3
    while threading.active_count() > 1 and time.time() < end and not stopped:
        QApplication.processEvents()
        time.sleep(0.02)
    assert not stopped, "the worker was told to stop and did not carry on to the end"


def test_running_out_of_memory_and_other_errors_come_back_as_a_sentence_never_a_crash(window):
    def boom(check):
        raise MemoryError()

    def odd(check):
        raise ValueError("odd")

    assert heavywork.run(boom, heavywork.SLOW_AFTER, "x") == (None, heavywork.NOT_ENOUGH_MEMORY)
    assert heavywork.run(boom, 10, "x") == (None, heavywork.NOT_ENOUGH_MEMORY)
    got, why = heavywork.run(odd, heavywork.SLOW_AFTER, "x")
    assert got is None and "odd" in why


def test_simplify_of_a_big_picture_runs_on_a_worker_and_a_cancel_leaves_the_picture_as_it_was(window, monkeypatch):
    img = big()
    d = Document(img)
    seen = []
    real = effects.simplify

    def spy(i, level=3, check=None):
        seen.append(threading.current_thread())
        time.sleep(0.05)
        return real(i, level, check)

    monkeypatch.setitem(effects.EFFECTS, "simplify", spy)
    assert d.effect("simplify", level=3)
    assert seen and seen[0] is not threading.main_thread()
    d.undo()
    before = d.base.copy()

    def slow(i, level=3, check=None):
        for _ in range(100):
            time.sleep(0.02)
            check()
        return real(i, level, check)

    monkeypatch.setitem(effects.EFFECTS, "simplify", slow)
    QTimer.singleShot(150, heavywork.cancel_current)
    assert not d.effect("simplify", level=3)
    assert d.base == before and d.fill_note == heavywork.CANCELLED


def test_a_picture_that_changes_while_a_change_is_being_made_is_not_overwritten(window, monkeypatch):
    img = big()
    d = Document(img)
    real = effects.simplify

    def slow(i, level=3, check=None):
        time.sleep(0.3)
        return real(i, level, check)

    monkeypatch.setitem(effects.EFFECTS, "simplify", slow)

    def meanwhile():
        d.base = big(1800, 1200, "#cc2222")  # somebody else changes the picture

    QTimer.singleShot(100, meanwhile)
    assert not d.effect("simplify", level=3)
    assert d.fill_note == "The picture changed meanwhile; run it again." and d.base.pixel(5, 5) == QColor("#cc2222").rgb()


def test_a_big_fill_and_a_move_and_fill_run_on_a_worker_and_still_give_the_same_picture(window, monkeypatch):
    import fillin

    img = big(4000, 3200)  # 12.8 million pixels
    p = QPainter(img)
    p.fillRect(2000, 1500, 60, 40, QColor("#ffcc00"))
    p.end()
    threads = []
    real = fillin.fill_area

    def spy(i, m, check=None):
        threads.append(threading.current_thread())
        return real(i, m, check)

    monkeypatch.setattr(fillin, "fill_area", spy)
    d = Document(img)
    assert d.fill_from_around(rect_mask(img, QRect(1995, 1495, 70, 50)))
    assert threads and threads[0] is not threading.main_thread()
    assert d.base.pixel(2020, 1520) == QColor("#336699").rgb() and d.base.pixel(5, 5) == QColor("#336699").rgb()
    d.undo()
    threads.clear()
    assert d.move_pixels(rect_mask(img, QRect(1995, 1495, 70, 50)), 300, 0, AROUND)
    assert threads and threads[0] is not threading.main_thread()
    assert d.base.pixel(2320, 1520) == QColor("#ffcc00").rgb() and d.base.pixel(2020, 1520) == QColor("#336699").rgb()


def test_words_changed_in_a_big_picture_go_through_the_same_gate(window, monkeypatch):
    import textedit

    img = big(4000, 3200, "#ffffff")
    threads = []
    real = textedit.replace_text

    def spy(*a, **k):
        threads.append(threading.current_thread())
        return real(*a, **k)

    monkeypatch.setattr(textedit, "replace_text", spy)
    d = Document(img)
    assert d.replace_words(QRect(100, 100, 160, 30), "Hello", size=24)
    assert threads and threads[0] is not threading.main_thread()


def test_simplify_over_twenty_five_million_pixels_is_refused_with_a_sentence_before_any_window_opens(tmp_path, monkeypatch):
    import store
    from editor import Editor
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "information"))
    img = QImage(6000, 4200, QImage.Format_Grayscale8)  # 25.2 million pixels, one byte each: a cheap picture to make
    new, off = effects.simplify(img, 3)
    assert new.isNull()
    ed = Editor(Document(img), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    ed.simplify()
    assert said and "too big" in said[0] and "25 million" in said[0]
    ed._dirty = False
    ed.close()


def test_the_progress_window_shows_a_cancel_button_that_really_cancels(window):
    from PySide6.QtWidgets import QProgressDialog, QPushButton

    seen = {}

    def press():
        shown = [w for w in QApplication.topLevelWidgets() if isinstance(w, QProgressDialog) and w.isVisible()]
        dlg = shown[0] if shown else None
        seen["dialog"] = dlg is not None and dlg.windowModality() != 0
        seen["label"] = dlg.labelText() if dlg else ""
        if dlg is None:
            return
        btn = [b for b in dlg.findChildren(QPushButton) if b.text() == "Cancel"][0]
        btn.click()

    def work(check):
        for _ in range(200):
            time.sleep(0.02)
            check()
        return "done"

    QTimer.singleShot(400, press)
    got, why = heavywork.run(work, heavywork.SLOW_AFTER, "Simplifying the picture…")
    assert got is None and why == heavywork.CANCELLED
    assert seen == {"dialog": True, "label": "Simplifying the picture…"}


def test_a_redaction_made_and_then_undone_while_the_worker_is_late_never_lets_a_result_land(window, monkeypatch):
    """the worker started late (a busy pool), the person redacts and then Undoes: the picture object and its cacheKey are the same again, but the work was
    done on the redacted picture. The worker is now handed the picture taken before it starts, and the result lands only if the redaction level and the
    revision are exactly what they were: here they are not, so it is dropped, with the sentence."""
    img = big(2000, 1000)
    p = QPainter(img)
    p.fillRect(900, 400, 200, 100, QColor("#ff00ff"))
    p.end()
    d = Document(img)
    original = d.base.copy()
    seen = {}
    real = effects.simplify

    def late(i, level=3, check=None):
        seen["pixel"] = i.pixelColor(950, 450).name()  # what the worker was handed: the original (magenta) or the redacted (black) picture
        d.redact(QRect(850, 350, 300, 200))  # the person redacts ...
        d.undo()  # ... and undoes it, while the worker is working
        return real(i, level, check)

    monkeypatch.setitem(effects.EFFECTS, "simplify", late)
    assert not d.effect("simplify", level=3)
    assert seen["pixel"] == "#ff00ff", "the worker worked on the picture as it was when the change was asked for"
    assert d.fill_note == "The picture changed meanwhile; run it again."
    assert d.level == 0 and d.base == original, "nothing landed, and the document is as it was"


def test_a_result_lands_when_nothing_changed_meanwhile_and_the_level_and_revision_are_the_same(window):
    d = Document(big(2000, 1000))
    assert d.effect("simplify", level=3)
    assert d.level == 0 and d.can_undo()


# ---- Cancel stops a fill, a Move and fill and a word change at their next stage, not at the end ----
class Stop(Exception):
    pass


def _counting_check(after):
    calls = []

    def check():
        calls.append(1)
        if len(calls) > after:
            raise heavywork.Canceled()

    return check, calls


def _textured(w=500, h=400):
    """A picture with something everywhere (random pixels): no plain ring, so the fill does its whole work."""
    import os

    return QImage(os.urandom(w * h * 4), w, h, w * 4, QImage.Format_RGB32).copy().convertToFormat(QImage.Format_ARGB32)


@pytest.mark.parametrize("after", [0, 2, 5])
def test_a_smooth_fill_listens_for_cancel_between_its_stages(after):
    import fillin

    img = _textured()
    mask = rect_mask(img, QRect(150, 120, 120, 90))
    check, calls = _counting_check(after)
    with pytest.raises(heavywork.Canceled):
        fillin.fill_area(img, mask, check)
    assert len(calls) == after + 1, "it stopped at the first check that said Cancel, and did no more work after it"
    ok, calls = _counting_check(10_000)
    out, how = fillin.fill_area(img, mask, ok)
    assert out is not None and len(calls) > 5, "(and it does check often when nobody cancels)"


def test_move_and_fill_and_a_word_change_listen_for_cancel_too():
    import fillin
    import textedit

    img = _textured()
    mask = rect_mask(img, QRect(150, 120, 60, 40))
    check, calls = _counting_check(1)
    with pytest.raises(heavywork.Canceled):
        fillin.move_and_fill(img, mask, 80, 0, check)
    white = QImage(600, 200, QImage.Format_ARGB32)
    white.fill(QColor("#ffffff"))
    p = QPainter(white)
    p.setPen(QColor("#222222"))
    p.drawText(40, 100, "Hello World 4471")
    p.end()
    check, calls = _counting_check(0)
    with pytest.raises(heavywork.Canceled):
        textedit.replace_text(white, QRect(30, 80, 190, 30), "Goodbye", check=check)
    assert calls == [1]


def test_canceling_a_fill_in_a_document_leaves_it_alone_and_the_worker_stops_within_a_stage(window, monkeypatch):
    import fillin

    img = _textured(4000, 3200)  # 12.8 million pixels: goes to a worker
    d = Document(img)
    before = d.base.copy()
    ended = []
    real = fillin._pyramid_fill

    def slow(color, weight, check=None):
        for _ in range(100):
            time.sleep(0.03)
            check()  # (what the real stages do between levels)
        ended.append("end")
        return real(color, weight, check)

    monkeypatch.setattr(fillin, "_pyramid_fill", slow)
    QTimer.singleShot(150, heavywork.cancel_current)
    t = time.time()
    assert not d.fill_from_around(rect_mask(img, QRect(1900, 1500, 300, 200)))
    assert time.time() - t < 2.0 and d.base == before and d.fill_note == heavywork.CANCELLED
    end = time.time() + 3
    while heavywork._unfinished and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.02)
    assert not ended, "the worker stopped at its next stage instead of running to the end"


# ---- the right window, and one run at a time ----
def test_a_second_run_while_one_is_going_is_refused_and_the_first_can_still_be_canceled(window):
    answers = []

    def work(check):
        for _ in range(100):
            time.sleep(0.02)
            check()
        return "done"

    def second():
        answers.append(heavywork.run(lambda c: "second", heavywork.SLOW_AFTER, "again"))  # (the person clicked again while the first one runs)
        answers.append(heavywork.run(lambda c: "small", 10, "small"))
        answers.append(heavywork.cancel_current())  # still reaches the FIRST one

    QTimer.singleShot(10, second)
    got, why = heavywork.run(work, heavywork.SLOW_AFTER, "first")
    assert answers == [(None, heavywork.STILL_BUSY), (None, heavywork.STILL_BUSY), True]
    assert got is None and why == heavywork.CANCELLED


def test_a_canceled_run_that_has_not_stopped_yet_holds_the_next_one_back_until_it_has():
    release = threading.Event()
    started = threading.Event()
    w = QWidget()
    w.show()
    heavywork.set_window(w)

    def work(check):
        started.set()
        release.wait(5)  # (a stage that takes a while: Cancel is seen at the next check)
        check()
        return "x"

    try:
        QTimer.singleShot(100, heavywork.cancel_current)
        assert heavywork.run(work, heavywork.SLOW_AFTER, "first") == (None, heavywork.CANCELLED)
        assert started.is_set() and heavywork._unfinished
        assert heavywork.run(lambda c: "next", heavywork.SLOW_AFTER, "next") == (None, heavywork.STILL_BUSY), "not beside the one that is still stopping"
        release.set()
        end = time.time() + 3
        while heavywork._unfinished and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.02)
        assert heavywork.run(lambda c: "next", 10, "next") == ("next", "")
    finally:
        release.set()
        heavywork.set_window(None)
        w.close()


def test_the_progress_window_belongs_to_the_editor_in_use_not_the_newest_one_ever_made(tmp_path, monkeypatch):
    import store
    from editor import Editor
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QProgressDialog

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    cfg = dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path))
    a = Editor(Document(big(200, 150)), settings=cfg)
    b = Editor(Document(big(200, 150)), settings=cfg)  # the newest
    a.show()
    b.show()
    assert heavywork._window is b
    monkeypatch.setattr(a, "isActiveWindow", lambda: True)  # the person is using A
    QApplication.sendEvent(a, QEvent(QEvent.ActivationChange))
    assert heavywork._window is a
    seen = {}

    def look():
        shown = [d for d in QApplication.topLevelWidgets() if isinstance(d, QProgressDialog) and d.isVisible()]
        seen["parent"] = shown[0].parentWidget() if shown else None
        heavywork.cancel_current()

    QTimer.singleShot(300, look)
    heavywork.run(lambda check: [time.sleep(0.02) or check() for _ in range(100)], heavywork.SLOW_AFTER, "work")
    assert seen["parent"] is a, "A's picture is being worked on: A is the window that waits"
    a._dirty = b._dirty = False
    a._discarded = b._discarded = True
    a.close()
    assert heavywork._window is None or heavywork._window is not a, "a closed editor is not kept as the window to wait with"
    b.close()
    assert heavywork._window is None


def test_a_window_that_was_closed_and_deleted_is_never_used_for_the_progress_window(qapp):
    import shiboken6

    w = QWidget()
    w.show()
    heavywork.set_window(w)
    w.close()
    w.deleteLater()
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, 0)
    assert heavywork.run(lambda c: "done", heavywork.SLOW_AFTER, "x") == ("done", ""), "it ran, on the spot, without touching the dead window"
    heavywork.set_window(None)


def test_an_error_on_a_small_picture_gives_the_same_sentence_as_on_a_big_one(window, monkeypatch):
    """the on-the-spot path let a ValueError escape into the Qt slot; only the worker path caught it."""
    import fillin

    def boom(i, m, check=None):
        raise ValueError("odd")

    monkeypatch.setattr(fillin, "fill_area", boom)
    d = Document(big(400, 300))
    assert not d.fill_from_around(rect_mask(d.base, QRect(100, 100, 30, 30)))
    assert d.fill_note == "It could not be done: odd"
    small = heavywork.run(lambda c: 1 / 0, 10, "x")
    assert small[0] is None and "division by zero" in small[1]


def test_the_progress_window_is_up_before_the_work_of_a_very_big_picture_starts_and_not_for_a_smaller_one(window):
    """the window was shown by a timer callback that the worker's long Qt calls could hold up for a second or more."""
    from PySide6.QtWidgets import QProgressDialog

    def visible():
        # (widgets are read on the program's own thread: the work runs on a worker thread, and Qt widgets are not safe to read from it)
        return on_main_thread(lambda: [w for w in QApplication.topLevelWidgets() if isinstance(w, QProgressDialog) and w.isVisible()])

    seen = {}

    def work(check):
        seen.setdefault("at_start", len(visible()))
        return "done"

    heavywork.run(work, heavywork.SHOW_AT_ONCE, "big")
    assert seen["at_start"] == 1, "already on screen when the worker began"
    seen.clear()
    heavywork.run(work, heavywork.SLOW_AFTER, "medium")
    assert seen["at_start"] == 0, "a medium job that may be over in a moment does not flash a window"
    assert heavywork.SHOW_AT_ONCE > heavywork.SLOW_AFTER
