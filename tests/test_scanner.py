from conftest import as_static
import safetext
"""The scanner and camera way: the temp file is read and deleted at once, the job on its thread can always be stopped, the window offers only what
is valid, and a picture becomes a capture tagged "scanner" from the program "Scanner". The calls that reach Windows (wia._list, wia._acquire) are
replaced; no real scanner or camera is touched."""
import os
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

import app as appmod
import hotkeys
import scandialog
import scanjob
import scanner
import store
import wia
from conftest import noise_image


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(scanner.tempfile, "gettempdir", lambda: str(temp))
    monkeypatch.setattr(scanner.tempfile, "tempdir", str(temp), raising=False)


PICTURE = noise_image(64, 48, seed=3)
DEVICES = [wia.Device("{scan}", "Fake Scan 3000", "scanner"), wia.Device("{cam}", "Pocket Camera", "camera")]


def temp_folders(tmp_path):
    return sorted(os.listdir(tmp_path / "temp"))


def writes_png(calls=None, image=PICTURE):
    """A made-up wia._acquire: writes a real PNG into the folder it is given, like Windows would, and says what it was asked."""

    def acquire(device_id, dpi, color, folder, cancel, beat):
        if calls is not None:
            calls.append((device_id, dpi, color, folder))
        path = os.path.join(folder, "scan.png")
        assert image.save(path, "PNG")
        return path

    return acquire


def wait_until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    QCoreApplication.processEvents()
    return bool(cond())


def close_all(ctl):
    for e in list(ctl.editors):
        e._dirty = False
        e.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


# ---- the work: read at once, delete at once ----
def test_a_scan_is_read_into_memory_and_the_file_and_its_folder_are_gone(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(wia, "_acquire", writes_png(calls))
    seen = []
    real_read = store.read_picture

    def read(path):
        seen.append(os.path.exists(path))
        return real_read(path)

    monkeypatch.setattr(store, "read_picture", read)
    img = scanner.take("{scan}", 200, False, threading.Event(), lambda: None)
    assert img == PICTURE and not img.isNull()
    assert seen == [True], "the file existed when it was read"
    assert calls and calls[0][:3] == ("{scan}", 200, False)
    assert not os.path.exists(calls[0][3]) and temp_folders(tmp_path) == [], "nothing is left in the temp folder"


def test_the_file_is_deleted_before_the_folder_even_when_the_folder_cannot_be_removed(monkeypatch, tmp_path):
    monkeypatch.setattr(wia, "_acquire", writes_png())
    monkeypatch.setattr(scanner, "remove_folder", lambda folder: None)
    scanner.take("{scan}", 100, True, threading.Event(), lambda: None)
    (folder,) = temp_folders(tmp_path)
    assert os.listdir(tmp_path / "temp" / folder) == [], "the picture itself was deleted at once"


def test_the_folder_is_private_and_made_for_this_one_picture(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(wia, "_acquire", writes_png(calls))
    scanner.take("{scan}", 100, True, threading.Event(), lambda: None)
    scanner.take("{scan}", 100, True, threading.Event(), lambda: None)
    assert calls[0][3] != calls[1][3] and all(os.path.basename(c[3]).startswith(scanner.PREFIX) for c in calls)
    assert os.path.dirname(calls[0][3]) == str(tmp_path / "temp")


@pytest.mark.parametrize("failure", ["error", "cancel", "garbage", "outside", "missing"])
def test_every_way_a_scan_can_fail_leaves_nothing_behind_and_says_why(monkeypatch, tmp_path, failure):
    outside = tmp_path / "elsewhere.png"
    PICTURE.save(str(outside), "PNG")

    def acquire(device_id, dpi, color, folder, cancel, beat):
        if failure == "error":
            raise wia.ScanError("There is no paper in the scanner.")
        if failure == "cancel":
            raise wia.Canceled("Canceled.")
        if failure == "outside":
            return str(outside)
        path = os.path.join(folder, "scan.png")
        if failure == "garbage":
            open(path, "wb").write(b"this is not a picture" * 20)
        return path

    monkeypatch.setattr(wia, "_acquire", acquire)
    with pytest.raises(wia.ScanError) as e:
        scanner.take("{scan}", 300, True, threading.Event(), lambda: None)
    assert temp_folders(tmp_path) == []
    if failure == "error":
        assert "no paper" in str(e.value)
    if failure == "cancel":
        assert isinstance(e.value, wia.Canceled)
    if failure == "garbage":
        assert "could not be read" in str(e.value)
    assert outside.exists(), "a file outside the folder made for it is never read or deleted"


def test_a_picture_too_big_for_the_library_is_refused_and_deleted(monkeypatch, tmp_path):
    monkeypatch.setattr(wia, "_acquire", writes_png())
    monkeypatch.setattr(store, "MAX_PIXELS", 100)
    with pytest.raises(wia.ScanError) as e:
        scanner.take("{scan}", 300, True, threading.Event(), lambda: None)
    assert "too big" in str(e.value) and temp_folders(tmp_path) == []


def test_a_choice_that_is_not_one_of_the_offered_is_never_asked_of_the_device(monkeypatch):
    monkeypatch.setattr(wia, "_acquire", lambda *a: pytest.fail("the device was asked"))
    for bad in (("", 300, True), ("{x}", 301, True), ("{x}", 300, "yes"), (None, 300, True), ("{x}", "300", True), ("{x}", 99999, False)):
        assert not scanner.valid_choice(*bad), bad
        with pytest.raises(wia.ScanError):
            scanner.scan_work(*bad)(threading.Event(), lambda: None)
    assert scanner.valid_choice("{x}", 600, False) and scanner.valid_choice("{x}", 100, True)


def test_a_file_windows_still_holds_is_tried_again_and_then_swept_when_old(monkeypatch, tmp_path):
    held = {"n": 0}
    real = os.remove

    def remove(path):
        held["n"] += 1
        if held["n"] < 3:
            raise PermissionError("in use")
        return real(path)

    monkeypatch.setattr(scanner.os, "remove", remove)
    f = tmp_path / "x.bin"
    f.write_bytes(b"1")
    assert scanner.remove_file(str(f)) and not f.exists() and held["n"] == 3
    monkeypatch.setattr(scanner.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError("never")))
    g = tmp_path / "y.bin"
    g.write_bytes(b"1")
    assert not scanner.remove_file(str(g)) and g.exists()
    # old folders of this program are swept, newer ones and other people's are not
    temp = tmp_path / "temp"
    old, new, other = temp / (scanner.PREFIX + "old"), temp / (scanner.PREFIX + "new"), temp / "someone-elses"
    for d in (old, new, other):
        d.mkdir()
        (d / "f").write_bytes(b"1")
    ancient = time.time() - scanner.OLD_AFTER_S - 100
    os.utime(old, (ancient, ancient))
    os.utime(other, (ancient, ancient))
    scanner.sweep()
    assert not old.exists() and new.exists() and other.exists()


# ---- the job on its thread ----
def test_a_job_answers_once_with_the_work_or_its_sentence():
    got = []
    job = scanjob.Job(lambda cancel, beat: 42)
    job.done.connect(lambda ok, v, why: got.append((ok, v, why)))
    job.start()
    assert wait_until(lambda: got) and got == [(True, 42, "")]

    def bad(cancel, beat):
        raise wia.ScanError("The scanner is busy. Try again in a moment.")

    got.clear()
    job = scanjob.Job(bad)
    job.done.connect(lambda ok, v, why: got.append((ok, v, why)))
    job.start()
    assert wait_until(lambda: got) and got == [(False, None, "The scanner is busy. Try again in a moment.")]

    def broken(cancel, beat):
        raise RuntimeError("")

    got.clear()
    job = scanjob.Job(broken)
    job.done.connect(lambda ok, v, why: got.append((ok, v, why)))
    job.start()
    assert wait_until(lambda: got) and got[0][0] is False and got[0][2], "an unexpected failure is still a sentence"


def test_cancel_answers_at_once_even_when_the_device_does_not_and_the_late_answer_is_thrown_away():
    release = threading.Event()
    seen = []

    def stuck(cancel, beat):
        seen.append(cancel)
        release.wait(10)
        return "late picture"

    got = []
    job = scanjob.Job(stuck)
    job.done.connect(lambda ok, v, why: got.append((ok, v, why)))
    job.start()
    assert wait_until(lambda: seen)
    job.cancel()
    assert got == [(False, None, scanjob.CANCELLED)], "the answer came at once, with the thread still stuck"
    assert seen[0].is_set(), "the work was told to stop"
    release.set()
    time.sleep(0.2)
    QCoreApplication.processEvents()
    assert got == [(False, None, scanjob.CANCELLED)], "the late answer was thrown away"
    assert not job.running


def test_a_silent_job_is_given_up_on_and_a_job_that_calls_beat_is_not():
    now = [0.0]
    release = threading.Event()
    beat_of = []

    def stuck(cancel, beat):
        beat_of.append(beat)
        release.wait(10)

    got = []
    job = scanjob.Job(stuck, stuck_s=10, clock=lambda: now[0])
    job.done.connect(lambda ok, v, why: got.append((ok, v, why)))
    job.start()
    assert wait_until(lambda: beat_of)
    now[0] = 9
    assert not job.check() and got == []
    beat_of[0]()  # the device did something at 9 s
    now[0] = 18
    assert not job.check(), "9 seconds since the last sign of life"
    now[0] = 25
    assert job.check() and got == [(False, None, scanjob.DID_NOT_ANSWER)] and job.given_up
    assert not job.check(), "it is given up on once"
    release.set()


def test_a_job_that_was_stopped_while_working_reports_canceled_not_a_failure():
    started, go = threading.Event(), threading.Event()

    def work(cancel, beat):
        started.set()
        go.wait(5)
        raise wia.ScanError("some other failure after the stop")

    got = []
    job = scanjob.Job(work)
    job.done.connect(lambda ok, v, why: got.append((ok, v, why)))
    job.start()
    assert started.wait(5)
    job.cancel()
    go.set()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert got == [(False, None, scanjob.CANCELLED)]


# ---- the window ----
def make_dialog(devices=None, scans=None, **kw):
    """A window whose list and picture come from made-up functions (the real ones are never reached)."""
    got = {"list": 0, "scan": []}

    def list_work(cancel, beat):
        got["list"] += 1
        if isinstance(devices, Exception):
            raise devices
        return list(DEVICES if devices is None else devices)

    def scan_work(device_id, dpi, color):
        def work(cancel, beat):
            got["scan"].append((device_id, dpi, color))
            return scans(cancel, beat) if scans else PICTURE.copy()

        return work

    d = scandialog.ScannerDialog(list_work=list_work, scan_work=scan_work, **kw)
    d.seen = got
    return d


def shown(d):
    d.show()
    assert wait_until(lambda: d.state in ("ready", "idle"))
    return d


def test_no_scanner_is_a_plain_sentence_and_nothing_can_be_scanned():
    d = shown(make_dialog(devices=[]))
    assert d.msg.text() == "No scanner or camera was found." and d.state == "idle"
    assert not d.scan_button.isEnabled() and d.again_button.isEnabled() and d.cancel_button.text() == "Close"
    assert d.choice() is None
    d.scan()  # (nothing happens)
    assert d.seen["scan"] == []
    d.close()


def test_a_list_that_fails_says_why_and_can_be_tried_again():
    d = shown(make_dialog(devices=wia.ScanError("Windows could not list the scanners and cameras (x).")))
    assert "could not list" in d.msg.text() and d.state == "idle" and d.again_button.isEnabled()
    d.close()


def test_devices_are_listed_by_name_and_kind_with_the_choices_of_a_scanner():
    d = shown(make_dialog())
    assert [d.device.itemText(i) for i in range(d.device.count())] == ["Fake Scan 3000 (scanner)", "Pocket Camera (camera)"]
    assert [d.resolution.itemData(i) for i in range(d.resolution.count())] == [100, 200, 300, 600] and d.resolution.currentData() == 300
    assert [d.color.itemText(i) for i in range(d.color.count())] == ["Color", "Gray"]
    assert d.scan_button.isEnabled() and d.scan_button.text() == "Scan" and d.resolution.isEnabled() and d.color.isEnabled()
    assert d.choice() == ("{scan}", 300, True)
    d.resolution.setCurrentIndex(d.resolution.findData(600))
    d.color.setCurrentIndex(1)
    assert d.choice() == ("{scan}", 600, False)
    d.close()


def test_a_camera_is_asked_for_neither_a_resolution_nor_a_color():
    d = shown(make_dialog())
    d.resolution.setCurrentIndex(d.resolution.findData(600))
    d.color.setCurrentIndex(1)
    d.device.setCurrentIndex(1)
    assert d.choice() == ("{cam}", scanner.DEFAULT_DPI, True)
    assert not d.resolution.isEnabled() and not d.color.isEnabled() and d.scan_button.text() == "Get the newest picture"
    d.device.setCurrentIndex(0)
    assert d.resolution.isEnabled() and d.scan_button.text() == "Scan"
    d.close()


def test_scan_gives_the_picture_and_closes_the_window():
    d = shown(make_dialog())
    d.resolution.setCurrentIndex(d.resolution.findData(200))
    d.scan_button.click()
    assert d.state == "scanning" and not d.scan_button.isEnabled() and d.cancel_button.text() == "Cancel"
    assert wait_until(lambda: d.image is not None)
    assert d.image == PICTURE and d.result() == QDialog.Accepted and d.seen["scan"] == [("{scan}", 200, True)]


def test_the_watch_runs_only_while_a_device_is_being_asked_and_nothing_can_be_chosen_meanwhile():
    release = threading.Event()
    inside = threading.Event()

    def slow(cancel, beat):
        inside.set()
        release.wait(10)
        return PICTURE.copy()

    d = shown(make_dialog(scans=slow))
    assert not d.timer.isActive()
    d.scan_button.click()
    assert inside.wait(5) and d.timer.isActive() and d.choice() is None, "no second scan can be asked for while one runs"
    release.set()
    assert wait_until(lambda: d.image is not None) and not d.timer.isActive()


def test_an_empty_picture_from_the_device_is_a_failure_not_a_capture():
    d = shown(make_dialog(scans=lambda cancel, beat: QImage()))
    d.scan_button.click()
    assert wait_until(lambda: d.state == "ready")
    assert d.image is None and d.isVisible() and "did not give a picture" in d.msg.text()
    d.close()


def test_a_failed_scan_says_why_and_the_window_stays_for_another_try():
    def fail(cancel, beat):
        raise wia.ScanError("There is no paper in the scanner.")

    d = shown(make_dialog(scans=fail))
    d.scan_button.click()
    assert wait_until(lambda: d.state == "ready")
    assert d.msg.text() == "There is no paper in the scanner." and d.image is None and d.isVisible() and d.scan_button.isEnabled()
    d.close()


def test_cancel_while_scanning_stops_at_once_with_a_stuck_device_and_the_window_stays():
    release = threading.Event()
    inside = threading.Event()

    def stuck(cancel, beat):
        inside.set()
        release.wait(10)
        return PICTURE.copy()

    d = shown(make_dialog(scans=stuck))
    d.scan_button.click()
    assert inside.wait(5)
    d.cancel_button.click()
    assert d.state == "ready" and d.msg.text() == "Canceled." and d.image is None and d.isVisible()
    release.set()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert d.image is None, "the late picture was thrown away"
    d.close()


def test_closing_the_window_while_scanning_stops_the_device_work_and_gives_no_picture():
    release = threading.Event()
    cancels = []

    def stuck(cancel, beat):
        cancels.append(cancel)
        release.wait(10)
        return PICTURE.copy()

    d = shown(make_dialog(scans=stuck))
    d.scan_button.click()
    assert wait_until(lambda: cancels)
    d.reject()
    assert cancels[0].is_set() and d.image is None and d.result() == QDialog.Rejected
    release.set()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert d.image is None


def test_a_scan_that_shows_no_sign_of_life_is_given_up_on_with_a_sentence():
    now = [0.0]
    release = threading.Event()
    inside = threading.Event()

    def stuck(cancel, beat):
        inside.set()
        release.wait(10)

    d = shown(make_dialog(scans=stuck, clock=lambda: now[0], scan_stuck_s=30))
    d.scan_button.click()
    assert inside.wait(5)
    now[0] = 31
    d.timer.timeout.emit()
    assert d.state == "ready" and "did not answer" in d.msg.text() and d.image is None
    assert not d.scan_button.isEnabled() and "Wait about half a minute" in d.msg.text(), "the stuck thread still holds the device: not offered again at once"
    d._cool.timeout.emit()
    assert d.scan_button.isEnabled(), "offered again after the wait"
    release.set()
    d.close()


def test_the_window_says_it_has_looked_only_when_the_list_has_come_back():
    d = make_dialog()
    assert d.looked is False
    d.show()
    assert wait_until(lambda: d.looked) and d.state == "ready"
    d.close()


def test_a_list_that_never_comes_back_is_given_up_on():
    now = [0.0]
    release = threading.Event()
    inside = threading.Event()

    def list_work(cancel, beat):
        inside.set()
        release.wait(10)

    d = scandialog.ScannerDialog(list_work=list_work, clock=lambda: now[0], look_stuck_s=5)
    d.show()
    assert wait_until(inside.is_set) and d.state == "looking" and not d.scan_button.isEnabled() and d.cancel_button.text() == "Cancel"
    now[0] = 6
    d.timer.timeout.emit()
    assert d.state == "idle" and "did not answer" in d.msg.text()
    release.set()
    d.close()


def test_cancel_while_looking_stops_the_search_and_close_closes():
    release = threading.Event()
    inside = threading.Event()

    def list_work(cancel, beat):
        inside.set()
        release.wait(10)

    d = scandialog.ScannerDialog(list_work=list_work)
    d.show()
    assert wait_until(inside.is_set)
    d.cancel_button.click()
    assert d.state == "idle" and d.msg.text() == "Canceled." and d.isVisible()
    assert d.cancel_button.text() == "Close"
    d.cancel_button.click()
    assert not d.isVisible() and d.result() == QDialog.Rejected
    release.set()


def test_look_again_asks_for_the_list_again():
    d = shown(make_dialog(devices=[]))
    d.again_button.click()
    assert wait_until(lambda: d.seen["list"] == 2)
    d.close()


# ---- the controller ----
def make_ctl(monkeypatch):
    return appmod.Controller(grab=lambda: (QImage(8, 8, QImage.Format_ARGB32), None), windows=lambda own=(): [], use_tray=False, register_keys=False)


DEADLINE_S = 20  # a scanner window that has not been ready in this long is closed by the test driver


def drive_dialog(monkeypatch, then, seen=None):
    """Whenever a scanner window is open, `then(dialog)` is called once it has listed its devices (the real event loop runs the window)."""
    done = {"n": 0}
    timer = QTimer()
    timer.setInterval(10)
    started = time.monotonic()

    def tick():
        dlg = next((w for w in QApplication.topLevelWidgets() if isinstance(w, scandialog.ScannerDialog) and w.isVisible()), None)  # (the offscreen platform has no 'active modal widget')
        if dlg is not None and time.monotonic() - started > DEADLINE_S and not done["n"]:  # a window that never got ready is closed: the test fails, it does not hang the run
            done["n"] = 1
            dlg.reject()
            return
        if dlg is not None and dlg.looked and (dlg.state == "ready" or dlg.state == "idle") and not done["n"]:  # (idle after the look: it found nothing, or said why)
            done["n"] = 1
            if seen is not None:
                seen.append(dlg)
            then(dlg)

    timer.timeout.connect(tick)
    timer.start()
    return timer


def test_the_way_is_in_the_tables_with_its_hotkeys():
    assert "scanner" in store.IMAGE_LAUNCH and "scanner" in dict(appmod.ACTIONS)
    assert store.DEFAULT_SETTINGS["hotkeys"]["scanner"] == "Ctrl+Alt+F3" and store.FALLBACK_HOTKEYS["scanner"] == "Alt+Shift+F12"
    others = [v for k, v in store.DEFAULT_SETTINGS["hotkeys"].items() if k != "scanner"] + [v for k, v in store.FALLBACK_HOTKEYS.items() if k != "scanner"]
    assert "Ctrl+Alt+F3" not in others and "Alt+Shift+F12" not in others
    import capturewindow as cw

    assert cw.WAY_LABELS["scanner"] == "From a scanner or camera…" and cw.CAPS["scanner"][2] is None, "no wait: a dialog comes first"
    assert "scanner" in cw.IMAGE_WAYS
    from presets import MODES

    assert "scanner" not in dict(MODES), "a scan needs its window, so it is not a preset"


def test_a_scan_becomes_a_capture_tagged_scanner_from_the_program_scanner(monkeypatch):
    monkeypatch.setattr(wia, "_list", lambda: list(DEVICES))
    calls = []
    monkeypatch.setattr(wia, "_acquire", writes_png(calls))
    ctl = make_ctl(monkeypatch)
    seen = []
    t = drive_dialog(monkeypatch, lambda dlg: dlg.scan_button.click(), seen)
    assert ctl.start("scanner") is True and ctl._busy
    assert not ctl.start("scanner"), "one at a time"
    assert wait_until(lambda: ctl.editors, 8)
    t.stop()
    assert not ctl._busy and calls[0][:3] == ("{scan}", 300, True)
    doc = ctl.editors[0].canvas.doc
    assert doc.base == PICTURE and doc.tags == ["scanner"] and doc.source_app == "Scanner"
    kept = store.load(doc.id)
    assert kept is not None and kept.tags == ["scanner"] and kept.source_app == "Scanner"
    close_all(ctl)


def test_a_scan_honors_copy_after_capture_and_the_editor_setting(monkeypatch):
    import export

    copied = []
    monkeypatch.setattr(export, "copy_capture", lambda doc: copied.append(doc.id))
    ctl = make_ctl(monkeypatch)
    ctl.settings["copy_after_capture"] = True
    ctl.settings["open_editor_after_capture"] = False
    ed = ctl.keep_scan(PICTURE.copy())
    assert ed is None and ctl.editors == [] and len(copied) == 1
    (entry,) = [e for e in store.entries() if "scanner" in e["tags"]]
    assert entry["app"] == "Scanner"


def test_no_scanner_keeps_nothing_and_the_next_capture_can_start(monkeypatch):
    monkeypatch.setattr(wia, "_list", lambda: [])
    ctl = make_ctl(monkeypatch)
    seen = []
    t = drive_dialog(monkeypatch, lambda dlg: (seen.append(dlg.msg.text()), dlg.cancel_button.click()))
    ctl.start("scanner")
    assert wait_until(lambda: not ctl._busy, 8)
    t.stop()
    assert seen == ["No scanner or camera was found."] and ctl.editors == [] and store.entries() == []


def test_a_failed_scan_keeps_nothing_and_leaves_no_file(monkeypatch, tmp_path):
    monkeypatch.setattr(wia, "_list", lambda: list(DEVICES))

    def acquire(device_id, dpi, color, folder, cancel, beat):
        raise wia.ScanError("The scanner is turned off or not connected.")

    monkeypatch.setattr(wia, "_acquire", acquire)
    ctl = make_ctl(monkeypatch)
    said = []

    def press(dlg):
        dlg.scan_button.click()
        QTimer.singleShot(0, lambda: wait_then_close(dlg))

    def wait_then_close(dlg):
        if dlg.state == "scanning":
            QTimer.singleShot(20, lambda: wait_then_close(dlg))
            return
        said.append(dlg.msg.text())
        dlg.cancel_button.click()

    t = drive_dialog(monkeypatch, press)
    ctl.start("scanner")
    assert wait_until(lambda: not ctl._busy, 8)
    t.stop()
    assert said == ["The scanner is turned off or not connected."] and ctl.editors == [] and store.entries() == [] and temp_folders(tmp_path) == []


def test_a_window_that_cannot_open_does_not_leave_the_controller_busy(monkeypatch):
    ctl = make_ctl(monkeypatch)
    warned = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: warned.append(a[2]), "warning"))

    def broken():
        raise RuntimeError("no window")

    monkeypatch.setattr(ctl, "ask_scanner", broken)
    ctl.start("scanner")
    assert wait_until(lambda: not ctl._busy)
    assert warned and "no window" in warned[0]


def test_a_picture_too_big_for_the_library_is_not_kept(monkeypatch):
    ctl = make_ctl(monkeypatch)
    warned = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: warned.append(a[2]), "warning"))
    monkeypatch.setattr(store, "MAX_PIXELS", 10)
    assert ctl.keep_scan(PICTURE.copy()) is None and "too big" in warned[0] and store.entries() == []
    assert ctl.keep_scan(QImage()) is None


def test_the_capture_window_offers_the_way_with_its_hotkey_and_starts_it(monkeypatch):
    import capturewindow as cw
    from test_capturewindow import window

    ctl, win, starts = window(monkeypatch)
    win.tabs["image"].setChecked(True)
    i = win.selection.findData("scanner")
    assert i >= 0 and win.selection.itemText(i) == "From a scanner or camera…"
    win.selection.setCurrentIndex(i)
    assert win.mode == "scanner" and win.action.button.text() == "CAPTURE"
    assert not win.wait.isEnabled() and win.wait.text() == "Not used" and not win.effects.isEnabled()
    assert win.one_off_preset("scanner") is None
    win.action.button.click()
    assert starts == [("scanner", None)]
    assert ctl.settings["launcher_image_mode"] == "scanner"
    win.close()
