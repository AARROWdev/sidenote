from conftest import as_static
import safetext
"""Capture what a program prints: a folder that Sidenote watches for PDFs saved from "Microsoft Print to PDF". The drawing of pages is replaced by a
made-up function in most tests; a few draw a made-up PDF (made here with QPdfWriter) through Windows' own PDF reader, which is local work only. No printer is
used, listed or changed."""
import os
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QRect
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QDialog, QMessageBox

import app as appmod
import hotkeys
import pdfrender
import printwatch
import store
from conftest import noise_image

PAGE = noise_image(40, 30, seed=9)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(pdfrender.tempfile, "tempdir", str(temp), raising=False)


def wait_until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    QCoreApplication.processEvents()
    return bool(cond())


def make_pdf(path, pages=1, paint=True):
    w = QPdfWriter(str(path))
    w.setPageSize(QPageSize(QPageSize.A6))
    p = QPainter(w)
    for i in range(pages):
        if i:
            w.newPage()
        if paint:
            p.fillRect(QRect(200, 200, 3000, 3000), QColor("black"))
    p.end()
    return str(path)


class Fake:
    """A made-up page drawer: records what it was asked and gives `pages` pictures."""

    def __init__(self, pages=1, error=None, block=None):
        self.calls, self.pages, self.error, self.block = [], pages, error, block

    def __call__(self, path, max_pages, beat=None, cancel=None):
        self.calls.append((path, max_pages))
        if self.block is not None:
            self.block.wait(10)
        if self.error:
            raise pdfrender.PdfError(self.error)
        return [PAGE.copy() for _ in range(self.pages)]


class Watching:
    def __init__(self, folder, render, **kw):
        self.got, self.said = [], []
        self.w = printwatch.PrintWatcher(lambda: str(folder), render, poll_ms=60000, **kw)
        self.w.captured.connect(lambda name, pages: self.got.append((name, pages)))
        self.w.said.connect(self.said.append)

    def look(self, times=2):
        for _ in range(times):
            self.w.poll()

    def settle(self):
        assert wait_until(lambda: self.w._job is None)


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "watched"
    d.mkdir()
    return d


# ---- the folder ----
def test_the_default_folder_is_in_the_data_folder_and_is_made_when_watching_starts(tmp_path):
    assert printwatch.default_folder() == os.path.join(store.home(), "printed")
    assert not os.path.exists(printwatch.default_folder()), "not made until it is wanted"
    w = Watching(printwatch.default_folder(), Fake())
    assert w.w.start() and os.path.isdir(printwatch.default_folder()) and w.w.timer.isActive()
    w.w.stop()
    assert not w.w.timer.isActive() and not w.w.watching


def test_a_chosen_folder_is_used_only_when_it_is_a_plain_local_path(tmp_path):
    assert printwatch.folder_for({}) == printwatch.default_folder()
    assert printwatch.folder_for({"printed_folder": str(tmp_path / "mine")}) == str(tmp_path / "mine")
    for bad in ("relative\\folder", "\\\\server\\share\\prints", "//server/share", "   "):
        assert printwatch.folder_for({"printed_folder": bad}) == printwatch.default_folder(), bad


def test_a_folder_that_cannot_be_made_is_said_and_nothing_is_watched(tmp_path):
    blocker = tmp_path / "file-not-folder"
    blocker.write_bytes(b"x")
    w = Watching(blocker / "inside", Fake())
    assert not w.w.start() and w.said and "cannot watch" in w.said[0] and not w.w.watching and not w.w.timer.isActive()


# ---- a new PDF becomes pages; the PDF stays ----
def test_a_new_pdf_is_taken_up_when_it_has_stopped_changing_and_is_left_exactly_as_it_was(folder):
    fake = Fake(pages=3)
    w = Watching(folder, fake)
    w.w.start()
    pdf = make_pdf(folder / "Invoice.pdf", 3)
    before = (open(pdf, "rb").read(), os.stat(pdf).st_mtime_ns)
    w.look(1)
    assert fake.calls == [], "the first look only notes it"
    w.look(1)
    w.settle()
    assert [n for n, _ in w.got] == ["Invoice.pdf"] and len(w.got[0][1]) == 3
    assert fake.calls == [(pdf, printwatch.MAX_PAGES)]
    assert (open(pdf, "rb").read(), os.stat(pdf).st_mtime_ns) == before and os.listdir(folder) == ["Invoice.pdf"], "the person's file is untouched"


def test_what_was_already_in_the_folder_is_left_alone(folder):
    make_pdf(folder / "old.pdf")
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    w.look(3)
    assert fake.calls == [] and w.got == []


def test_a_file_that_is_still_being_written_is_waited_for(folder):
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    path = folder / "growing.pdf"
    path.write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    w.look(1)
    path.write_bytes(b"%PDF-1.4\n" + b"x" * 5000)  # more arrived
    w.look(1)
    assert fake.calls == [], "its size changed between two looks"
    os.utime(path, ns=(1, 1))  # (only its time changes: also still changing)
    w.look(1)
    assert fake.calls == []
    w.look(1)
    w.settle()
    assert len(fake.calls) == 1


def test_an_empty_file_and_a_file_another_program_still_holds_are_waited_for(folder, monkeypatch):
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    (folder / "empty.pdf").write_bytes(b"")
    (folder / "held.pdf").write_bytes(b"%PDF-1.4\nbody")
    held = {"on": True}
    monkeypatch.setattr(printwatch.PrintWatcher, "_can_read", staticmethod(lambda p: not (held["on"] and p.endswith("held.pdf"))))
    w.look(4)
    assert fake.calls == [], "nothing was taken up while the file was empty or held"
    held["on"] = False
    w.look(1)
    w.settle()
    assert [os.path.basename(c[0]) for c in fake.calls] == ["held.pdf"]


def test_the_same_file_is_not_taken_up_twice_but_a_new_print_under_the_same_name_is(folder):
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    path = folder / "report.pdf"
    path.write_bytes(b"%PDF-1.4\none")
    w.look(2)
    w.settle()
    w.look(3)
    assert len(w.got) == 1 and len(fake.calls) == 1, "looked at again and again: still once"
    stat = os.stat(path)
    path.write_bytes(b"%PDF-1.4\none")  # the same size, written again
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # ... with the same time: it is the same file
    w.look(3)
    assert len(fake.calls) == 1
    path.write_bytes(b"%PDF-1.4\nsecond print, longer")  # a new print saved over it
    w.look(2)
    w.settle()
    assert len(fake.calls) == 2 and len(w.got) == 2
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))  # the same size, a later time
    w.look(2)
    w.settle()
    assert len(fake.calls) == 3


def test_only_one_file_is_drawn_at_a_time_and_the_next_follows(folder):
    release = threading.Event()
    fake = Fake(block=release)
    w = Watching(folder, fake)
    w.w.start()
    (folder / "a.pdf").write_bytes(b"%PDF-1.4\naaaa")
    (folder / "b.pdf").write_bytes(b"%PDF-1.4\nbbbbbbbb")
    w.look(2)
    assert wait_until(lambda: len(fake.calls) == 1)
    w.look(3)
    assert len(fake.calls) == 1, "the second waits while the first is being drawn"
    release.set()
    w.settle()
    w.look(1)
    w.settle()
    assert sorted(os.path.basename(c[0]) for c in fake.calls) == ["a.pdf", "b.pdf"] and len(w.got) == 2


# ---- what is left alone ----
def test_a_file_over_20_megabytes_is_left_alone_with_a_sentence_and_not_looked_at_again(folder):
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    big = folder / "huge.pdf"
    with open(big, "wb") as f:
        f.write(b"%PDF-1.4\n")
        f.truncate(printwatch.MAX_BYTES + 1)
    w.look(3)
    assert fake.calls == [] and w.said == ["huge.pdf is bigger than 20 MB, so Sidenote left it alone."] and big.exists()
    w.look(3)
    assert len(w.said) == 1, "said once"
    with open(folder / "limit.pdf", "wb") as f:
        f.write(b"%PDF-1.4\n")
        f.truncate(printwatch.MAX_BYTES)  # exactly 20 MB is allowed
    w.look(2)
    w.settle()
    assert [os.path.basename(c[0]) for c in fake.calls] == ["limit.pdf"]


def test_a_pdf_with_more_than_30_pages_is_left_alone_with_a_sentence(folder):
    fake = Fake(error="That PDF has more than 30 pages, so Sidenote left it alone.")
    w = Watching(folder, fake)
    w.w.start()
    make_pdf(folder / "book.pdf")
    w.look(2)
    w.settle()
    assert fake.calls[0][1] == 30 and w.got == [] and w.said == ["book.pdf: That PDF has more than 30 pages, so Sidenote left it alone."]
    w.look(3)
    assert len(fake.calls) == 1, "a file that failed is not tried at every look"


def test_a_file_that_is_not_a_pdf_inside_is_left_alone_and_other_names_are_never_touched(folder, tmp_path):
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    (folder / "fake.pdf").write_bytes(b"this is just text, not a document" * 5)
    (folder / "notes.txt").write_bytes(b"%PDF-1.4\n real header, wrong name")
    (folder / "half.pdf.tmp").write_bytes(b"%PDF-1.4\nstill being written under a temporary name")
    (folder / "sub").mkdir()
    (folder / "sub" / "inner.pdf").write_bytes(b"%PDF-1.4\ninside a folder")
    w.look(3)
    assert fake.calls == [] and w.said == ["fake.pdf is not a PDF file, so Sidenote left it alone."]
    assert sorted(os.listdir(folder)) == ["fake.pdf", "half.pdf.tmp", "notes.txt", "sub"], "nothing was moved or deleted"


def test_an_upper_case_name_counts_and_a_link_does_not(folder, tmp_path):
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    (folder / "SCAN.PDF").write_bytes(b"%PDF-1.4\nupper")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4\nsomeone else's file")
    try:
        os.symlink(outside, folder / "link.pdf")
    except (OSError, NotImplementedError):
        pass  # (creating a link needs a privilege on some Windows set-ups: the rest still holds)
    w.look(2)
    w.settle()
    assert [os.path.basename(c[0]) for c in fake.calls] == ["SCAN.PDF"]


def test_a_pdf_that_cannot_be_read_says_why_once(folder):
    fake = Fake(error="That PDF could not be opened. It may need a password or be damaged.")
    w = Watching(folder, fake)
    w.w.start()
    (folder / "locked.pdf").write_bytes(b"%PDF-1.4\nencrypted")
    w.look(2)
    w.settle()
    w.look(3)
    assert w.said == ["locked.pdf: That PDF could not be opened. It may need a password or be damaged."] and len(fake.calls) == 1


def test_a_drawing_that_never_finishes_is_given_up_on_and_the_next_file_goes_on(folder):
    now = [0.0]
    release = threading.Event()
    fake = Fake(block=release)
    w = Watching(folder, fake, clock=lambda: now[0], stuck_s=50)
    w.w.start()
    (folder / "stuck.pdf").write_bytes(b"%PDF-1.4\nstuck")
    w.look(2)
    assert wait_until(lambda: len(fake.calls) == 1)
    now[0] = 49
    w.look(1)
    assert w.said == []
    now[0] = 51
    w.look(1)
    assert wait_until(lambda: w.said) and "did not finish drawing" in w.said[0] and "scanner" not in w.said[0] and w.w._job is None
    release.set()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert w.got == [], "the late answer was thrown away"
    fake.block = None
    (folder / "next.pdf").write_bytes(b"%PDF-1.4\nnext")
    w.look(2)
    w.settle()
    assert [n for n, _ in w.got] == ["next.pdf"]


def test_stopping_cancels_the_work_and_starting_again_takes_up_what_was_being_drawn_but_leaves_the_rest_alone(folder):
    release = threading.Event()
    fake = Fake(block=release)
    w = Watching(folder, fake)
    w.w.start()
    (folder / "a.pdf").write_bytes(b"%PDF-1.4\naaaa")
    w.look(2)
    assert wait_until(lambda: len(fake.calls) == 1)
    w.w.stop()
    assert w.w._job is None and not w.w.timer.isActive()
    w.look(3)
    assert len(fake.calls) == 1, "a stopped watcher looks at nothing"
    release.set()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert w.got == []
    (folder / "old.pdf").write_bytes(b"%PDF-1.4\nold")  # (arrived while it was stopped: that one is "already there")
    w.w.start()
    w.look(3)
    assert [os.path.basename(c[0]) for c in fake.calls] == ["a.pdf", "a.pdf"], "the print that was being drawn when it stopped is not lost; what arrived while stopped is left alone"


# ---- the real PDF reader, on a made-up PDF ----
needs_pdf = pytest.mark.skipif(not pdfrender.available(), reason="this Windows has no PDF reader")


@needs_pdf
def test_windows_draws_every_page_of_a_made_up_pdf_and_leaves_nothing_behind(tmp_path):
    pdf = make_pdf(tmp_path / "three.pdf", 3)
    pages = pdfrender.render(pdf, 30)
    assert len(pages) == 3 and all(p.width() > 400 and p.height() > p.width() for p in pages), "A6 portrait pages, drawn larger than on screen"
    dark = sum(1 for x in range(0, pages[0].width(), 7) for y in range(0, pages[0].height(), 7) if QColor(pages[0].pixel(x, y)).lightness() < 40)
    assert dark > 50, "the black square that was printed is in the picture"
    assert os.listdir(tmp_path / "temp") == [], "the pictures Windows wrote were deleted"
    assert os.path.getsize(pdf) > 0


@needs_pdf
def test_windows_refuses_too_many_pages_and_a_file_that_is_not_a_pdf(tmp_path):
    pdf = make_pdf(tmp_path / "three.pdf", 3)
    with pytest.raises(pdfrender.PdfError) as e:
        pdfrender.render(pdf, 2)
    assert "more than 2 pages" in str(e.value)
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"%PDF-1.4\nthis is not really a document")
    with pytest.raises(pdfrender.PdfError) as e:
        pdfrender.render(str(junk), 30)
    assert "could not be" in str(e.value)
    assert os.listdir(tmp_path / "temp") == []


@needs_pdf
def test_a_real_pdf_goes_all_the_way_through_the_watcher_on_its_thread(folder, tmp_path):
    w = Watching(folder, None)  # (None: Windows' own PDF reader)
    w.w.start()
    make_pdf(folder / "Two pages.pdf", 2)
    w.look(2)
    assert wait_until(lambda: w.got, 20)
    assert w.got[0][0] == "Two pages.pdf" and len(w.got[0][1]) == 2 and not w.got[0][1][0].isNull() and w.said == []
    assert os.listdir(folder) == ["Two pages.pdf"] and os.listdir(tmp_path / "temp") == []


def test_render_gives_only_sentences(monkeypatch):
    def boom(path, max_pages, beat=None, cancel=None):
        raise OSError("some Windows failure")

    monkeypatch.setattr(pdfrender, "_render", boom)
    with pytest.raises(pdfrender.PdfError) as e:
        pdfrender.render("x.pdf")
    assert str(e.value) == pdfrender.UNREADABLE
    monkeypatch.setattr(pdfrender, "_render", lambda p, m, b=None, c=None: [])
    with pytest.raises(pdfrender.PdfError):
        pdfrender.render("x.pdf")


# ---- the program ----
def make_ctl(monkeypatch, fake=None, **settings):
    ctl = appmod.Controller(grab=lambda: (QImage(8, 8, QImage.Format_ARGB32), None), windows=lambda own=(): [], use_tray=False, register_keys=False)
    ctl._print_render = fake or Fake(pages=1)
    ctl.settings.update(settings)
    ctl.apply_print_watch()
    return ctl


def close_all(ctl):
    for e in list(ctl.editors):
        e._dirty = False
        e.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


def test_it_is_off_by_default_and_makes_no_folder():
    assert store.DEFAULT_SETTINGS["watch_printed"] is False and store.DEFAULT_SETTINGS["printed_folder"] == ""
    ctl = appmod.Controller(grab=lambda: None, windows=lambda own=(): [], use_tray=False, register_keys=False)
    assert ctl.print_watcher is None and not os.path.exists(printwatch.default_folder())


def test_the_settings_are_checked_when_they_are_read(tmp_path):
    store.save_settings(dict(store.DEFAULT_SETTINGS, watch_printed=True, printed_folder="x" * (store.MAX_PATH_TEXT + 1)))
    s = store.load_settings()
    assert s["watch_printed"] is True and s["printed_folder"] == ""
    raw = dict(store.DEFAULT_SETTINGS, watch_printed="yes", printed_folder=5)
    store.save_settings(raw)
    s = store.load_settings()
    assert s["watch_printed"] is False and s["printed_folder"] == ""


def test_a_printed_pdf_becomes_captures_tagged_printed_one_for_each_page(monkeypatch, tmp_path):
    watched = tmp_path / "prints"
    ctl = make_ctl(monkeypatch, Fake(pages=3), watch_printed=True, printed_folder=str(watched), open_editor_after_capture=True)
    assert ctl.print_watcher is not None and watched.is_dir(), "the folder is made when the watching starts"
    make_pdf(watched / "Quarterly Report.pdf", 3)
    ctl.print_watcher.poll()
    ctl.print_watcher.poll()
    assert wait_until(lambda: len(store.entries()) == 3)
    entries = sorted(store.entries(), key=lambda e: e["title"])
    assert [e["title"] for e in entries] == ["Quarterly Report page 1", "Quarterly Report page 2", "Quarterly Report page 3"]
    assert all(e["tags"] == ["printed"] and e["app"] == "Printed" for e in entries)
    assert ctl.editors == [], "a long printout opens no window for each page"
    assert "Kept 3 page(s) of Quarterly Report.pdf" in ctl.last_sent
    assert (watched / "Quarterly Report.pdf").exists()
    ctl.print_watcher.stop()


def test_a_single_printed_page_opens_like_a_capture(monkeypatch, tmp_path):
    watched = tmp_path / "prints"
    ctl = make_ctl(monkeypatch, Fake(pages=1), watch_printed=True, printed_folder=str(watched))
    make_pdf(watched / "Letter.pdf", 1)
    ctl.print_watcher.poll()
    ctl.print_watcher.poll()
    assert wait_until(lambda: ctl.editors)
    doc = ctl.editors[0].canvas.doc
    assert doc.base == PAGE and doc.tags == ["printed"] and doc.source_app == "Printed" and doc.title == "Letter"
    close_all(ctl)
    ctl.print_watcher.stop()


def test_a_file_left_alone_is_told_to_the_person(monkeypatch, tmp_path):
    watched = tmp_path / "prints"
    ctl = make_ctl(monkeypatch, watch_printed=True, printed_folder=str(watched))
    (watched / "notpdf.pdf").write_bytes(b"just words" * 10)
    ctl.print_watcher.poll()
    ctl.print_watcher.poll()
    assert "notpdf.pdf is not a PDF file" in ctl.last_sent and store.entries() == []
    ctl.print_watcher.stop()


def test_turning_it_off_or_choosing_another_folder_moves_the_watching(monkeypatch, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    ctl = make_ctl(monkeypatch, watch_printed=True, printed_folder=str(a))
    first = ctl.print_watcher
    ctl.apply_print_watch()
    assert ctl.print_watcher is first, "nothing changed: the same watcher goes on"
    ctl.settings["printed_folder"] = str(b)
    ctl.apply_print_watch()
    assert ctl.print_watcher is not first and not first.watching and b.is_dir() and ctl.print_watcher.watching
    ctl.settings["watch_printed"] = False
    ctl.apply_print_watch()
    assert ctl.print_watcher is None


def test_the_settings_window_has_the_choice_and_refuses_a_folder_on_another_computer(monkeypatch):
    ctl = make_ctl(monkeypatch)
    dlg = appmod.SettingsDialog(ctl.settings, ctl.hk)
    assert not dlg.printed_box.isChecked() and dlg.printed.placeholderText() == printwatch.default_folder()
    dlg.printed_box.setChecked(True)
    dlg.printed.setText("C:\\Folder\\me\\Prints")
    s = dlg.result_settings()
    assert s["watch_printed"] is True and s["printed_folder"] == "C:\\Folder\\me\\Prints"
    warned = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: warned.append(a[2]), "warning"))
    dlg.printed.setText("\\\\server\\share\\prints")
    dlg.accept()
    assert dlg.result() != QDialog.Accepted and "on this computer" in warned[0]
    dlg.printed.setText("relative\\folder")
    dlg.accept()
    assert len(warned) == 2
    dlg.printed.setText("")
    dlg.accept()
    assert dlg.result() == QDialog.Accepted


def test_the_pdf_is_drawn_by_a_child_process_that_ends_cleanly_and_this_process_never_touches_the_reader(tmp_path, monkeypatch):
    import subprocess
    import sys as _sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf = make_pdf(tmp_path / "child.pdf", 2)
    work = tmp_path / "work"
    work.mkdir()
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "SIDENOTE_TEST": "1"}
    r = subprocess.run([_sys.executable, os.path.join(root, "sidenote.py"), "--render-pdf", pdf, str(work), "30"], capture_output=True, text=True, timeout=120, env=env)
    lines = r.stdout.split()
    assert r.returncode == 0, ("the child's own end is clean, not the driver's crash (139)", r.returncode, r.stderr[-300:])
    assert "DONE" in lines and "OPENED" in lines and sorted(os.listdir(work)) == ["page0.png", "page1.png"]
    bad = subprocess.run([_sys.executable, os.path.join(root, "sidenote.py"), "--render-pdf", str(tmp_path / "nothing.pdf"), str(work), "30"], capture_output=True, text=True, timeout=120, env=env)
    assert bad.returncode == 0 and bad.stdout.startswith("FAIL"), (bad.returncode, bad.stdout)
    import pdfrender as pr

    assert not hasattr(pr, "end_process"), "the program itself is never ended with TerminateProcess"
    monkeypatch.setattr(pr, "_child_command", lambda: [_sys.executable, os.path.join(root, "sidenote.py"), "--render-pdf"])
    assert len(pr.render(pdf, 30)) == 2


def test_a_child_that_says_nothing_for_too_long_is_ended_and_the_pdf_is_given_up_on(tmp_path, monkeypatch):
    import sys as _sys
    import pdfrender as pr

    monkeypatch.setattr(pr, "_child_command", lambda: [_sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(pr, "STEP_S", 1)
    t0 = time.monotonic()
    with pytest.raises(pr.PdfTimeout):
        pr.render(str(tmp_path / "x.pdf"), 30)
    assert time.monotonic() - t0 < 10, "given up within the step limit, not after the child's 60 seconds"


def test_canceling_ends_the_child(tmp_path, monkeypatch):
    import sys as _sys
    import pdfrender as pr

    monkeypatch.setattr(pr, "_child_command", lambda: [_sys.executable, "-c", "import time; time.sleep(60)"])
    stop = threading.Event()
    stop.set()
    with pytest.raises(pr.PdfError):
        pr.render(str(tmp_path / "x.pdf"), 30, cancel=stop)


def test_a_child_that_crashes_without_saying_done_is_a_sentence(tmp_path, monkeypatch):
    import sys as _sys
    import pdfrender as pr

    monkeypatch.setattr(pr, "_child_command", lambda: [_sys.executable, "-c", "import os; os._exit(139)"])
    with pytest.raises(pr.PdfError) as e:
        pr.render(str(tmp_path / "x.pdf"), 30)
    assert str(e.value) == pr.UNREADABLE


def test_a_folder_of_other_files_does_not_hide_a_new_print_and_only_pdfs_count(folder, monkeypatch):
    monkeypatch.setattr(printwatch, "MAX_LOOKED_AT", 5)  # (as if 5 were the most pdfs looked at)
    for i in range(40):
        (folder / f"aaa{i:03d}.txt").write_bytes(b"x")  # (listed before "Invoice.pdf": 40 files that are not PDFs)
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    (folder / "Invoice.pdf").write_bytes(b"%PDF-1.4\nnew")
    w.look(2)
    w.settle()
    assert [os.path.basename(c[0]) for c in fake.calls] == ["Invoice.pdf"]


def test_every_pdf_that_was_there_at_the_start_is_remembered_not_only_the_first_500(folder):
    for i in range(520):
        (folder / f"old{i:04d}.pdf").write_bytes(b"%PDF-1.4\nold")
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    for i in range(100):  # (some are removed later: the ones after them are not "new" for that)
        os.remove(folder / f"old{i:04d}.pdf")
    w.look(3)
    assert fake.calls == [], "no old print was taken for a new one"


def test_a_watch_that_could_not_start_is_started_again_by_the_next_settings_ok(monkeypatch, tmp_path):
    blocker = tmp_path / "blocked"
    blocker.write_bytes(b"x")
    ctl = make_ctl(monkeypatch, watch_printed=True, printed_folder=str(blocker / "inside"))
    assert ctl.print_watcher is not None and not ctl.print_watcher.watching and ctl.last_sent
    blocker.unlink()
    ctl.apply_print_watch()  # (Settings OK, nothing else changed)
    assert ctl.print_watcher.watching
    ctl.print_watcher.stop()


def test_a_folder_that_cannot_be_watched_at_the_start_is_said_in_the_start_up_box_when_there_is_no_tray(tmp_path):
    blocker = tmp_path / "blocked"
    blocker.write_bytes(b"x")
    store.save_settings(dict(store.DEFAULT_SETTINGS, watch_printed=True, printed_folder=str(blocker / "inside")))
    ctl = appmod.Controller(grab=lambda: None, windows=lambda own=(): [], use_tray=False, register_keys=False)
    assert any("cannot watch" in n for n in ctl.notices)
    ctl.print_watcher.stop()


def test_a_single_page_does_not_open_over_another_capture_it_is_only_kept(monkeypatch, tmp_path):
    watched = tmp_path / "prints"
    ctl = make_ctl(monkeypatch, Fake(pages=1), watch_printed=True, printed_folder=str(watched))
    ctl._busy = True
    make_pdf(watched / "Letter.pdf", 1)
    ctl.print_watcher.poll()
    ctl.print_watcher.poll()
    assert wait_until(lambda: len(store.entries()) == 1)
    assert ctl.editors == [] and "Kept 1 page(s) of Letter.pdf" in ctl.last_sent
    ctl.print_watcher.stop()


def test_a_very_tall_page_is_drawn_smaller_and_fails_nothing_else():
    assert pdfrender.page_width(595, 842) == 1190  # an A4 page: twice its size
    assert pdfrender.page_width(5000, 842) == pdfrender.MAX_WIDTH
    tall = pdfrender.page_width(1200, 14400)
    assert 1 <= tall < 2400 and tall * (tall * 14400 / 1200) <= pdfrender.MAX_PIXELS
    assert pdfrender.page_width(612, 21600) * (pdfrender.page_width(612, 21600) * 21600 / 612) <= pdfrender.MAX_PIXELS
    assert pdfrender.page_width(0, 0) >= 1


@needs_pdf
def test_a_real_pdf_with_a_very_tall_page_still_gives_its_other_pages(tmp_path):
    from PySide6.QtCore import QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize

    path = str(tmp_path / "tall.pdf")
    w = QPdfWriter(path)
    w.setResolution(72)
    w.setPageSize(QPageSize(QPageSize.A6))
    p = QPainter(w)
    p.fillRect(QRect(10, 10, 100, 100), QColor("black"))
    w.setPageSize(QPageSize(QSizeF(1200, 14400), QPageSize.Point))
    w.newPage()
    p.fillRect(QRect(10, 10, 100, 100), QColor("black"))
    p.end()
    pages = pdfrender.render(path, 30)
    assert len(pages) == 2 and not pages[0].isNull() and not pages[1].isNull()


def test_a_page_that_cannot_be_drawn_is_left_out_and_said_while_the_others_are_kept(monkeypatch, tmp_path):
    watched = tmp_path / "prints"
    ctl = make_ctl(monkeypatch, lambda path, m, beat=None, cancel=None: [PAGE.copy(), QImage()], watch_printed=True, printed_folder=str(watched))
    make_pdf(watched / "Two.pdf", 2)
    ctl.print_watcher.poll()
    ctl.print_watcher.poll()
    assert wait_until(lambda: len(store.entries()) == 1)
    assert "Kept 1 page(s) of Two.pdf" in ctl.last_sent and "too big" in ctl.last_sent
    ctl.print_watcher.stop()


def test_a_long_pdf_is_not_given_up_on_while_pages_keep_coming(folder):
    now = [0.0]

    def slow(path, max_pages, beat=None, cancel=None):
        for _ in range(5):
            now[0] += 40  # (each page takes 40 of the 50 seconds: 200 in all)
            beat()
        return [PAGE.copy()]

    w = Watching(folder, slow, clock=lambda: now[0], stuck_s=50)
    w.w.start()
    (folder / "long.pdf").write_bytes(b"%PDF-1.4\nlong")
    w.look(2)
    w.settle()
    assert [n for n, _ in w.got] == ["long.pdf"] and w.said == []


def test_a_folder_that_is_a_link_to_a_share_is_not_used(tmp_path, monkeypatch):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    import subprocess
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True, check=True)  # a junction: needs no rights
    assert printwatch.folder_for({"printed_folder": str(link)}) == printwatch.default_folder()  # a link is not used (and is not followed)
    assert printwatch.folder_for({"printed_folder": str(real)}) == str(real)


def test_settings_does_not_refuse_a_network_folder_while_the_box_is_off(monkeypatch):
    dlg = appmod.SettingsDialog(dict(store.DEFAULT_SETTINGS), hotkeys.Hotkeys(lambda n: None))
    dlg.printed.setText('\\' + '\\' + "server" + '\\' + "share")
    warned = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: warned.append(a), "warning"))
    dlg.printed_box.setChecked(False)
    dlg.accept()
    assert warned == [] and dlg.result() == 1
    dlg2 = appmod.SettingsDialog(dict(store.DEFAULT_SETTINGS), hotkeys.Hotkeys(lambda n: None))
    dlg2.printed.setText('\\' + '\\' + "server" + '\\' + "share")
    dlg2.printed_box.setChecked(True)
    dlg2.accept()
    assert len(warned) == 1


@needs_pdf
def test_the_real_reader_calls_the_beat_before_each_page(tmp_path):
    beats = []
    pages = pdfrender.render(make_pdf(tmp_path / "three.pdf", 3), 30, beat=lambda: beats.append(1))
    assert len(pages) == 3 and len(beats) >= 3


def test_a_folder_near_the_limit_does_not_take_old_pdfs_for_new_prints_after_many_reprints(folder, monkeypatch):
    monkeypatch.setattr(printwatch, "MAX_LOOKED_AT", 12)
    monkeypatch.setattr(printwatch, "MAX_REMEMBERED", 24)
    for i in range(9):
        (folder / f"old{i}.pdf").write_bytes(b"%PDF-1.4\nold" + bytes([i]))
    fake = Fake()
    w = Watching(folder, fake)
    w.w.start()
    for n in range(40):  # (the same name printed again and again: each print is a new key, and the old ones are dead)
        (folder / "Same.pdf").write_bytes(b"%PDF-1.4\nprint " + str(n).encode() * (n + 1))
        w.look(2)
        w.settle()
    names = [os.path.basename(c[0]) for c in fake.calls]
    assert names == ["Same.pdf"] * 40, "every print once, and no old PDF taken for a new one"


def test_the_walk_over_other_files_is_short_because_it_runs_on_the_window_thread():
    assert printwatch.MAX_WALKED <= 20000 and printwatch.MAX_REMEMBERED >= 2 * printwatch.MAX_LOOKED_AT


def test_a_helper_whose_reader_has_gone_ends_by_terminate_and_draws_no_more_pages(tmp_path):
    import subprocess
    import sys as _sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf = make_pdf(tmp_path / "long.pdf", 12)
    work = tmp_path / "work"
    work.mkdir()
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "SIDENOTE_TEST": "1"}
    proc = subprocess.Popen([_sys.executable, os.path.join(root, "sidenote.py"), "--render-pdf", pdf, str(work), "30"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    assert proc.stdout.readline().startswith("OPENED")
    proc.stdout.close()  # (Sidenote has gone: nobody reads the pipe any more)
    code = proc.wait(timeout=60)
    err = proc.stderr.read()
    assert code == 0 and "Traceback" not in err, ("ended by _terminate, not by a failing Python exit", code, err[-300:])
    assert len(os.listdir(work)) < 12, "it stopped drawing when the reader was gone"


def test_a_helper_is_killed_when_the_program_that_started_it_ends_in_any_way(tmp_path):
    import subprocess
    import sys as _sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    host = tmp_path / "host.py"
    host.write_text("import os, subprocess, sys" + chr(10) + "sys.path.insert(0, %r)" % root + chr(10) + "import pdfrender" + chr(10)
                    + "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])" + chr(10)
                    + "pdfrender._kill_with_us(p)" + chr(10) + "print(p.pid, flush=True)" + chr(10) + "os._exit(0)" + chr(10))
    r = subprocess.run([_sys.executable, "-I", str(host)], capture_output=True, text=True, timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    pid = int(r.stdout.split()[0])
    gone = False
    for _ in range(50):
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
        if str(pid) not in out:
            gone = True
            break
        time.sleep(0.2)
    if not gone:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    assert gone, "the helper outlived the program that started it"


def test_pages_a_helper_left_behind_are_swept_at_the_next_start(tmp_path):
    import editor

    old, fresh, other = tmp_path / "sidenote-pdf-old", tmp_path / "sidenote-pdf-fresh", tmp_path / "unrelated"
    for d in (old, fresh, other):
        d.mkdir()
        (d / "page0.png").write_bytes(b"x")
    long_ago = time.time() - 3600
    os.utime(old, (long_ago, long_ago))
    os.utime(other, (long_ago, long_ago))
    assert editor.sweep_temp(str(tmp_path), max_age_days=10 / 1440, prefix=pdfrender.PREFIX) == 1
    assert not old.exists() and fresh.exists() and other.exists(), "only an old sidenote-pdf folder goes"


def test_a_folder_cut_at_the_walk_limit_says_so_and_an_old_pdf_that_comes_into_view_later_is_not_a_new_print(folder, monkeypatch):
    monkeypatch.setattr(printwatch, "MAX_WALKED", 30)
    for i in range(40):
        (folder / f"aaa{i:03d}.txt").write_bytes(b"x")  # (they sort first: the walk is cut before it reaches the PDFs)
    for i in range(3):
        (folder / f"zz_old{i}.pdf").write_bytes(b"%PDF-1.4\nold" + bytes([i]))
    old = time.time() - 86400
    for i in range(3):
        os.utime(folder / f"zz_old{i}.pdf", (old, old))
    fake = Fake()
    w = Watching(folder, fake)
    assert w.w.start() and w.said and "too big to look through" in w.said[0]
    for i in range(40):
        os.remove(folder / f"aaa{i:03d}.txt")  # (the old PDFs come into view)
    w.look(4)
    assert fake.calls == [], "old PDFs are not prints made now"
    (folder / "zz_new.pdf").write_bytes(b"%PDF-1.4\nnew")
    w.look(2)
    w.settle()
    assert [os.path.basename(c[0]) for c in fake.calls] == ["zz_new.pdf"]


def test_every_helper_the_program_starts_is_put_in_the_job_that_ends_it_with_the_program(monkeypatch, tmp_path):
    import sys as _sys
    import pdfrender as pr

    started = []
    monkeypatch.setattr(pr, "_kill_with_us", lambda proc: started.append(proc.pid))
    monkeypatch.setattr(pr, "_child_command", lambda: [_sys.executable, "-c", "print('DONE')", ""])
    try:
        pr.render(str(tmp_path / "x.pdf"), 30)
    except pr.PdfError:
        pass
    assert len(started) == 1

