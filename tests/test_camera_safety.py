from conftest import as_static
import safetext
"""The camera is always given back (a read that is stuck inside it is shut down from outside, and the reading thread closes the reader the moment it returns),
the camera's chosen format is made current before the plain picture is asked for, and a camera is found again by its own identity, not by its place in
the list. Made-up readers and lists: no real camera is opened or even listed."""
import threading
import time

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QMessageBox

import export
import mf
import webcam
from test_live_effects import FakeCamera, make, rec_settings, solid
from test_recorder import Clock


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))


class StuckReader:
    """A camera that stops delivering: read_video blocks until `let_go` is set. `abort_camera` (when `obeys`) sets it, like Windows' ShutdownObject does."""

    width, height = 160, 120

    def __init__(self, obeys=True):
        self.let_go = threading.Event()
        self.in_read = threading.Event()
        self.closed = False
        self.aborted = False
        self.obeys = obeys

    def read_video(self):
        self.in_read.set()
        self.let_go.wait(30)
        if self.closed:
            raise AssertionError("closed from under a read")
        raise OSError("the camera was shut down")

    def skip_video(self):
        return self.read_video() is not None

    def abort_camera(self):
        self.aborted = True
        if self.obeys:
            self.let_go.set()

    def close(self):
        self.closed = True


def stuck_camera(obeys=True):
    reader = StuckReader(obeys)
    cam = webcam.Camera(lambda: reader, live=True)
    assert reader.in_read.wait(5), "the reading thread is in its read"
    return cam, reader


def test_a_camera_stuck_in_a_read_is_shut_down_from_outside_and_given_back():
    cam, reader = stuck_camera(obeys=True)
    t0 = time.monotonic()
    assert cam.close(wait=0.2, force=3.0) is True
    assert time.monotonic() - t0 < 3.5
    assert reader.aborted and reader.closed and cam.released and not cam._thread.is_alive()


def test_a_camera_that_does_not_answer_is_given_back_by_its_own_thread_the_moment_the_read_returns():
    cam, reader = stuck_camera(obeys=False)
    t0 = time.monotonic()
    assert cam.close(wait=0.1, force=0.2) is False, "the caller is told it is NOT given back yet"
    assert time.monotonic() - t0 < 2, "and is not frozen while it waits"
    assert not cam.released and not reader.closed
    reader.let_go.set()  # the read finally returns
    for _ in range(100):
        if cam.released:
            break
        time.sleep(0.02)
    assert cam.released and reader.closed, "nothing is left holding the camera"


def test_a_camera_that_went_away_is_closed_by_the_thread_at_once():
    class Gone(StuckReader):
        def read_video(self):
            raise OSError("the cable was pulled")

    reader = Gone()
    cam = webcam.Camera(lambda: reader, live=True)
    for _ in range(100):
        if cam.released:
            break
        time.sleep(0.02)
    assert reader.closed and cam.released and "cable" in cam.error
    assert cam.close() is True


def test_the_bar_does_not_say_off_while_a_stuck_camera_has_not_been_given_back_and_go_on_waits_for_it():
    import recorder

    class Hung(FakeCamera):
        def close(self):
            self.closed = True
            self.released = False
            return False  # it did not answer

    clock = Clock()
    r = make(rec_settings(camera=0), clock, camera_factory=lambda i: Hung(i))
    r.begin()
    bar = recorder.RecordBar(r)
    try:
        bar.show()
        hung = r.camera
        assert "camera ON" in bar.label.text()
        r.pause()
        bar.refresh()
        assert r.camera is None and r.camera_releasing()
        assert "being released" in bar.label.text() and "camera off" not in bar.label.text()
        assert "did not answer" in r.note
        r.resume()  # the camera is still held: it is not opened a second time on top of it
        assert r.camera is None and "could not be opened again" in r.note and len(FakeCamera.made) == 1
        hung.released = True  # the stuck read returned and the camera was closed
        bar.refresh()
        assert not r.camera_releasing() and "being released" not in bar.label.text() and "camera off" in bar.label.text()
    finally:
        r.stop()
        bar.close()


def test_the_chosen_format_is_made_current_before_the_plain_picture_is_asked_for(tmp_path):
    path = str(tmp_path / "wide.mp4")
    cw = export.ClipWriter(path, 800, 450, 10)
    img = solid(800, 450, "#2020e0")
    for i in range(5):
        cw.add(img, int(i * mf.TICKS / 10), int(mf.TICKS / 10))
    cw.finish()
    r = mf.VideoReader(path, audio=False)
    try:
        from com import Bag

        with Bag() as bag:
            native = bag.add(r._native_best(mf.FIRST_VIDEO))
            assert r._use_native(native) is True, "Windows accepts the reader's own format as the current one"
            want = bag.add(r._rgb_from(native))
            r._reader.call_ok(7, [mf.c_uint32, mf.c_void_p, mf.c_void_p], mf.FIRST_VIDEO, None, want.ptr, what="ask for plain pictures")
        got = r.read_video()
        assert got is not None and (r.width, r.height) == (800, 450)
    finally:
        r.close()


def test_the_bar_names_the_camera_that_is_on():
    import recorder

    clock = Clock()
    r = make(rec_settings(camera=0, camera_id="usb#a", camera_name="Integrated Webcam"), clock, camera_factory=lambda i: FakeCamera(i))
    r.begin()
    bar = recorder.RecordBar(r)
    try:
        bar.show()
        assert "camera ON (Integrated Webcam)" in bar.label.text()
        assert r.s.camera_id == "usb#a"
    finally:
        r.stop()
        bar.close()


def test_the_real_camera_opener_is_asked_for_the_camera_by_identity(monkeypatch):
    asked = []
    monkeypatch.setattr(webcam, "open_camera", lambda index, device_id="", name="": (asked.append((index, device_id)), FakeCamera(index))[1])
    clock = Clock()
    r = make(rec_settings(camera=1, camera_id="usb#b", camera_name="Desk"), clock)  # (no made-up opener: the real one is used)
    r.begin()
    try:
        assert asked == [(1, "usb#b")]
    finally:
        r.stop()


def test_the_dialog_hands_the_camera_its_identity_and_name():
    import recorddialogs

    dlg = recorddialogs.RecordDialog(QRect(0, 0, 400, 300), solid(400, 300, "#808080"), {}, cameras=[("Integrated Webcam", "usb#a"), ("Desk Camera", "usb#b")])
    try:
        dlg.camera.setCurrentIndex(2)
        chosen = dlg.result_settings()
        assert (chosen.camera, chosen.camera_id, chosen.camera_name) == (1, "usb#b", "Desk Camera")
        dlg.camera.setCurrentIndex(0)
        none = dlg.result_settings()
        assert none.camera is None and none.camera_id == "" and none.camera_name == ""
    finally:
        dlg.close()


def test_a_camera_is_found_again_by_its_identity_wherever_it_is_in_the_list_now_and_refused_when_it_is_gone():
    before = [("Integrated Webcam", "usb#vid_0c45&pid_6a10#a"), ("Desk Camera", "usb#vid_046d&pid_0825#b")]
    assert mf.choose_camera(before, 0, "usb#vid_0c45&pid_6a10#a") == 0
    after = [("OBS Virtual Camera", "root#obs#1")] + before  # a virtual camera appeared in front of it
    assert mf.choose_camera(after, 0, "usb#vid_0c45&pid_6a10#a") == 1, "it is the same camera, now second in the list"
    assert after[mf.choose_camera(after, 0, "usb#vid_046d&pid_0825#b")][0] == "Desk Camera"
    with pytest.raises(mf.MediaError, match="not there any more"):
        mf.choose_camera(after[:1], 0, "usb#vid_0c45&pid_6a10#a")
    assert mf.choose_camera(before, 1) == 1, "with no identity (a made-up list) the place is what is asked"
    with pytest.raises(mf.MediaError):
        mf.choose_camera(before, 5)


def test_a_camera_whose_driver_gave_no_identity_is_found_by_its_name_and_refused_when_the_name_is_not_there_or_is_not_one_camera():
    before = [("Integrated Webcam", ""), ("Desk Camera", "")]
    assert mf.choose_camera(before, 1, "", "Desk Camera") == 1
    after = [("OBS Virtual Camera", "")] + before  # another one appeared in front of it: place 1 is now a different camera
    assert mf.choose_camera(after, 1, "", "Desk Camera") == 2, "found by its name, not by its place"
    assert mf.choose_camera(after, 0, "", "Integrated Webcam") == 1
    with pytest.raises(mf.MediaError, match="not there any more"):
        mf.choose_camera(after[:1], 1, "", "Desk Camera")
    twins = [("USB Camera", ""), ("USB Camera", "")]
    assert mf.choose_camera(twins, 1, "", "USB Camera") == 1, "two with one name: the place settles it when it still has that name"
    with pytest.raises(mf.MediaError, match="several"):
        mf.choose_camera([("Other", "")] + twins, 0, "", "USB Camera")
    assert mf.choose_camera(before, 1) == 1, "with neither identity nor name the place is what is asked"


def test_the_recorder_hands_the_cameras_name_on_when_it_has_no_identity(monkeypatch):
    import webcam

    got = []
    monkeypatch.setattr(webcam, "open_camera", lambda i, ident="", name="": got.append((i, ident, name)) or FakeCamera(i))
    r = make(rec_settings(camera=1, camera_id="", camera_name="Desk Camera"), Clock())
    r._camera_factory = None
    r.begin()
    try:
        assert got == [(1, "", "Desk Camera")]
    finally:
        r.stop()


def test_close_is_bounded_even_when_the_drivers_shut_down_itself_hangs():
    class Hangs(StuckReader):
        def abort_camera(self):
            self.aborted = True
            time.sleep(6)  # ShutdownObject waiting on a hung pipeline

    reader = Hangs()
    cam = webcam.Camera(lambda: reader, live=True)
    assert reader.in_read.wait(5)
    t0 = time.monotonic()
    assert cam.close(wait=0.2, force=0.5) is False
    assert time.monotonic() - t0 < 1.5, "the caller (the window's thread) was held for the bounds, not for the driver"
    assert reader.aborted
    reader.let_go.set()
    for _ in range(100):
        if cam.released:
            break
        time.sleep(0.02)
    assert cam.released


def test_stop_lets_the_window_repaint_before_it_waits_for_the_camera(qapp):
    from PySide6.QtCore import QTimer

    seen = []
    painted = []

    class Slow(FakeCamera):
        def close(self):
            seen.append((r.state, bool(painted)))
            return True

    r = make(rec_settings(camera=0), Clock(), camera_factory=lambda i: Slow(i))
    r.begin()
    QTimer.singleShot(0, lambda: painted.append(1))  # (what the window would do to show 'stopping')
    r.stop()
    assert seen == [("stopping", True)], "the window's events were handled before the camera was waited for"


def test_a_camera_still_held_after_a_recording_is_stopped_blocks_the_next_recording_until_it_is_given_back():
    class Hung(FakeCamera):
        def close(self):
            self.closed = True
            self.released = False
            return False

    clock = Clock()
    first = make(rec_settings(camera=0), clock, camera_factory=lambda i: Hung(i))
    first.begin()
    hung = first.camera
    first.stop()
    assert webcam.unreleased() == [hung] and first.camera_releasing()
    made = len(FakeCamera.made)
    second = make(rec_settings(camera=0), clock, camera_factory=lambda i: Hung(i))
    assert second.camera_releasing(), "a new recording knows about the camera the old one could not give back"
    with pytest.raises(OSError, match="has not given the camera back"):
        second._open_camera()
    assert len(FakeCamera.made) == made, "and no second camera was opened on top of the stuck one"
    hung.released = True
    assert not second.camera_releasing() and webcam.unreleased() == []
    second._open_camera()
    assert len(FakeCamera.made) == made + 1
    second.camera = None


def test_a_real_camera_object_that_cannot_be_stopped_registers_itself_and_leaves_the_list_when_released():
    cam, reader = stuck_camera(obeys=False)
    assert cam.close(wait=0.1, force=0.1) is False
    assert webcam.unreleased() == [cam]
    reader.let_go.set()
    for _ in range(100):
        if cam.released:
            break
        time.sleep(0.02)
    assert webcam.unreleased() == []
