from conftest import as_static
import safetext
"""Record the camera: a recording whose pictures are the camera's own, with the same Pause (the camera is given back), Stop, sound boxes and
30 minute limit as a screen recording. The camera, sound inputs and the clock are made up and the real encoder writes real files that are read back;
no real camera is opened or even listed, and the screen is never grabbed."""
import os
import threading

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QMessageBox

import app as appmod
import capturewindow
import clips
import hotkeys
import mf
import recorddialogs
import recorder
import store
import webcam
from conftest import noise_image
from test_recorder import Clock, FakeSource, finish_and_wait, frames_of, make, px, run
from test_recording_app import Shield
from test_steps import settle

GREEN = (0x20, 0xA0, 0x40)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    said.clear()
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda parent, title, text, *a, **k: said.append(text), "warning"))
    FakeSource.opened, FakeSource.closed = [], []
    Cam.made = []


said: list = []


def px_of(img, x, y):
    c = QColor(img.pixel(x, y))
    return c.red(), c.green(), c.blue()


def near(c, want, tol=30):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


class Cam:
    """A made-up camera: `size` is what the real one reports, `latest()` its newest picture (None until `delay` pictures were asked for)."""

    made: list = []

    def __init__(self, index=0, size=(160, 120), color="#20a040", dies_after=None, delay=0, red_right=False):
        self.index, self.size, self.color, self.closed, self.error = index, size, color, False, ""
        self.red_right = red_right  # (the right quarter of its picture is red: a picture cut instead of made smaller shows)
        self.asked, self.dies_after, self.delay = 0, dies_after, delay
        Cam.made.append(self)

    @property
    def alive(self):
        return not self.closed and not self.error

    def latest(self):
        self.asked += 1
        if self.dies_after is not None and self.asked > self.dies_after:
            self.error = "the cable was pulled"
            return None
        if self.asked <= self.delay:
            return None
        img = QImage(self.size[0], self.size[1], QImage.Format_RGB32)
        img.fill(QColor(self.color))
        if self.red_right:
            for x in range(self.size[0] * 3 // 4, self.size[0]):
                for y in range(0, self.size[1], 8):
                    for dy in range(8):
                        if y + dy < self.size[1]:
                            img.setPixelColor(x, y + dy, QColor("#c02020"))
        return img

    def close(self):
        self.closed = True
        return True


def no_screen(rect):
    raise AssertionError("the screen must not be looked at when the camera is recorded")


def cam_settings(**kw):
    return recorder.RecordSettings(QRect(), kind="camera", camera=0, camera_name="Desk camera", fps=10, countdown=0, **kw)


def camera_rec(clock, factory=None, settings=None, **kw):
    return make(settings or cam_settings(), clock, grab=no_screen, camera_factory=factory or (lambda i: Cam(i)), **kw)


# ---- the recording itself ----
def test_a_camera_recording_is_a_real_mp4_of_the_cameras_own_pictures_and_the_screen_is_never_looked_at():
    clock = Clock()
    rec = camera_rec(clock)
    rec.begin()
    run(rec, clock, 2.0)
    cid, note = finish_and_wait(rec)
    assert cid and note == "", note
    m = store.load_clip_meta(cid)
    assert (m["width"], m["height"], m["fps"]) == (160, 120, 10) and m["camera"] is True and not m["audio"] and 17 <= m["frames"] <= 22
    info, frames = frames_of(store.clip_video(cid))
    assert info[0:2] == (160, 120) and not info[3] and 1.7 <= info[2] / mf.TICKS <= 2.3
    assert near(px(frames[3][0], 160, 80, 60), GREEN) and near(px(frames[-3][0], 160, 20, 20), GREEN), "every picture is the camera's"
    assert len(Cam.made) == 1 and Cam.made[0].closed and rec.camera is None
    assert store.clip_entries()[0]["id"] == cid


def test_the_size_is_the_cameras_own_made_even_and_kept_within_limits():
    for given, want in (((640, 480), (640, 480)), ((1920, 1080), (1920, 1080)), ((3840, 2160), (1920, 1080)), ((1281, 721), (1280, 720)),
                        ((160, 120), (160, 120)), ((100, 3000), (36, 1080)), ((2560, 1440), (1920, 1080))):
        got = recorder.camera_size(*given)
        assert got == want, (given, got)
        assert got[0] % 2 == 0 and got[1] % 2 == 0 and got[0] <= 1920 and got[1] <= 1080 and got[0] <= 4096 and got[1] <= 2304
    for bad in ((0, 0), (0, 480), (640, 0), (-5, 10)):
        with pytest.raises(OSError, match="did not say how big"):
            recorder.camera_size(*bad)


def test_a_big_camera_picture_is_scaled_to_the_even_size_not_cropped():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, size=(2560, 1440), red_right=True))
    rec.begin()
    run(rec, clock, 0.6)
    cid, _note = finish_and_wait(rec)
    info, frames = frames_of(store.clip_video(cid))
    assert info[0:2] == (1920, 1080) and near(px(frames[2][0], 1920, 5, 5), GREEN) and near(px(frames[2][0], 1920, 1915, 1075), (0xC0, 0x20, 0x20)), "the whole picture, edge to edge"
    assert near(px(frames[2][0], 1920, 1700, 500), (0xC0, 0x20, 0x20)) and near(px(frames[2][0], 1920, 1300, 500), GREEN), "the picture is made smaller, not cut off"


def test_the_camera_is_opened_only_when_the_recording_starts_not_before_the_count_down_ends():
    clock = Clock()
    opened = []

    def factory(i):
        opened.append(i)
        return Cam(i)

    rec = camera_rec(clock, factory=factory, settings=recorder.RecordSettings(QRect(), kind="camera", camera=3, fps=10, countdown=3))
    rec.begin()
    assert rec.state == "countdown" and opened == [] and rec.camera is None and not Cam.made, "not while counting down"
    rec._count()
    rec._count()
    assert opened == []
    rec._count()
    assert rec.state == "recording" and opened == [3]
    run(rec, clock, 0.5)
    finish_and_wait(rec)
    assert Cam.made[0].closed and rec.camera is None


def test_no_sound_is_taken_while_the_camera_is_still_warming_up_so_it_starts_with_the_first_picture():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, delay=12), settings=cam_settings(mic=True))
    rec.begin()
    run(rec, clock, 1.0)
    assert rec._audio_samples == 0 and FakeSource.opened == ["mic"], "opened with the recording, but nothing taken before there is a picture"
    run(rec, clock, 1.0)
    assert rec._audio_samples > 0
    cid, _note = finish_and_wait(rec)
    assert store.load_clip_meta(cid)["audio"]


def test_the_real_camera_is_opened_for_a_camera_recording_with_whole_pictures_as_often_as_the_video_needs_them(monkeypatch):
    calls = []

    def fake_open(index, device_id="", name="", **kw):
        calls.append((index, device_id, name, kw))
        return Cam(index)

    monkeypatch.setattr(webcam, "open_camera", fake_open)
    clock = Clock()
    s = recorder.RecordSettings(QRect(), kind="camera", camera=2, camera_id="id-x", camera_name="Desk camera", fps=20, countdown=0)
    rec = make(s, clock, grab=no_screen, camera_factory=None)
    rec.begin()
    run(rec, clock, 0.3)
    finish_and_wait(rec)
    assert calls == [(2, "id-x", "Desk camera", {"max_width": 1920, "keep_every": 0.05})]
    calls.clear()
    corner = recorder.RecordSettings(QRect(0, 0, 160, 100), camera=2, camera_id="id-x", camera_name="Desk camera", fps=10, countdown=0)
    rec2 = make(corner, clock, camera_factory=None)
    rec2.begin()
    run(rec2, clock, 0.3)
    finish_and_wait(rec2)
    assert calls == [(2, "id-x", "Desk camera", {})], "the small corner picture of a screen recording is kept as before"


def test_a_recording_canceled_during_the_count_down_never_opens_the_camera_and_keeps_nothing():
    clock = Clock()
    rec = camera_rec(clock, settings=recorder.RecordSettings(QRect(), kind="camera", camera=0, fps=10, countdown=5))
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    rec.stop()
    assert got == [("", "Canceled before it started.")] and not Cam.made and store.clip_entries() == []


def test_pause_gives_the_camera_back_and_resume_opens_it_again_and_the_time_paused_is_cut_out():
    clock = Clock()
    rec = camera_rec(clock)
    rec.begin()
    run(rec, clock, 0.5)
    rec.pause()
    assert Cam.made[0].closed and rec.camera is None, "the light goes out while paused"
    asked = Cam.made[0].asked
    run(rec, clock, 20.0, step=0.5)
    assert len(Cam.made) == 1 and Cam.made[0].asked == asked, "nothing is opened or looked at while paused"
    rec.resume()
    assert len(Cam.made) == 2 and not Cam.made[1].closed
    run(rec, clock, 0.5)
    cid, _note = finish_and_wait(rec)
    assert Cam.made[1].closed
    info, frames = frames_of(store.clip_video(cid))
    assert 0.8 <= info[2] / mf.TICKS <= 1.4 and 8 <= len(frames) <= 13


def test_stopping_while_paused_ends_where_pause_was_pressed_and_the_camera_stays_closed():
    clock = Clock()
    rec = camera_rec(clock)
    rec.begin()
    run(rec, clock, 0.6)
    rec.pause()
    clock.advance(3)
    cid, _note = finish_and_wait(rec)
    assert cid and len(Cam.made) == 1 and Cam.made[0].closed
    assert frames_of(store.clip_video(cid))[0][2] / mf.TICKS < 1.0


def test_a_camera_that_will_not_open_stops_it_from_starting_and_leaves_nothing_open_or_kept():
    clock = Clock()

    def broken(i):
        raise mf.MediaError("that camera is not there any more")

    rec = camera_rec(clock, factory=broken, settings=cam_settings(mic=True))
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    assert got and got[0][0] == "" and got[0][1] == "The recording could not start: that camera is not there any more"
    assert FakeSource.closed == ["mic"] and store.clip_entries() == [] and rec.camera is None and rec.state == "done"


def test_a_camera_that_windows_has_not_given_back_is_not_opened_on_top_of():
    clock = Clock()
    held = Cam()
    held.released = False
    webcam.hold(held)
    rec = camera_rec(clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    assert got and got[0][0] == "" and "has not given the camera back yet" in got[0][1] and len(Cam.made) == 1, "only the held one: no second was opened"


def test_no_camera_chosen_is_a_plain_sentence_and_nothing_is_recorded():
    clock = Clock()
    rec = camera_rec(clock, settings=recorder.RecordSettings(QRect(), kind="camera", camera=None, fps=10, countdown=0))
    with pytest.raises(OSError, match="^No camera was chosen.$"):
        rec.begin()
    assert not Cam.made and store.clip_entries() == [] and rec.state == "idle"


def test_a_camera_that_goes_away_ends_the_recording_and_what_there_is_is_kept():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, dies_after=8))
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 2.0)
    assert got and got[0][0] and got[0][1] == "The camera stopped (the cable was pulled), so the recording stopped."
    assert Cam.made[0].closed and rec.state == "done"
    assert 6 <= store.load_clip_meta(got[0][0])["frames"] <= 9


def test_a_camera_that_never_gives_a_picture_ends_after_a_while_and_keeps_nothing():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, delay=10**9))
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, recorder.CAMERA_FIRST_PICTURE_WAIT - 1)
    assert not got, "it waits for the camera to warm up"
    run(rec, clock, 2.0)
    assert got and got[0][0] == "" and "The camera did not give any picture" in got[0][1] and "Nothing was recorded" in got[0][1]
    assert Cam.made[0].closed and store.clip_entries() == []


def test_the_time_starts_with_the_first_picture_not_with_the_cameras_warming_up():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, delay=12))  # (the camera needs a second and a bit to deliver its first picture)
    rec.begin()
    run(rec, clock, 3.0)
    cid, _note = finish_and_wait(rec)
    info, _frames = frames_of(store.clip_video(cid))
    assert 1.5 <= info[2] / mf.TICKS <= 2.2, "about two seconds of pictures, not three"


def test_a_camera_that_cannot_be_opened_again_after_a_pause_ends_the_recording_and_keeps_what_there_is():
    clock = Clock()
    made = []

    def factory(i):
        made.append(i)
        if len(made) > 1:
            raise mf.MediaError("busy")
        return Cam(i)

    rec = camera_rec(clock, factory=factory)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 0.6)
    rec.pause()
    clock.advance(2)
    rec.resume()
    assert got and got[0][0] and got[0][1] == "The camera could not be opened again (busy), so the recording stopped."
    assert rec.state == "done" and rec.camera is None and Cam.made[0].closed
    assert frames_of(store.clip_video(got[0][0]))[0][2] / mf.TICKS < 1.0


def test_sound_is_off_unless_ticked_for_this_recording_then_opened_at_the_start_and_closed_at_the_end():
    clock = Clock()
    rec = camera_rec(clock)
    rec.begin()
    run(rec, clock, 0.4)
    cid, _note = finish_and_wait(rec)
    assert FakeSource.opened == [] and not store.load_clip_meta(cid)["audio"]
    assert recorder.RecordSettings(QRect(), kind="camera", camera=0).mic is False and recorder.RecordSettings(QRect(), kind="camera", camera=0).system is False
    rec2 = camera_rec(clock, settings=cam_settings(mic=True))
    rec2.begin()
    assert FakeSource.opened == ["mic"]
    run(rec2, clock, 1.0)
    cid2, _note = finish_and_wait(rec2)
    assert FakeSource.closed == ["mic"] and frames_of(store.clip_video(cid2))[0][3] is True and store.load_clip_meta(cid2)["audio"]


def test_the_thirty_minute_limit_ends_a_camera_recording_too(monkeypatch):
    monkeypatch.setattr(recorder, "MAX_SECONDS", 1)
    clock = Clock()
    rec = camera_rec(clock)
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 1.6)
    assert got and got[0][0] and got[0][1].startswith("The recording stopped by itself after")
    assert Cam.made[0].closed


def test_a_camera_recording_has_no_covers_pointer_halo_or_drawing_whatever_was_asked():
    s = recorder.RecordSettings(QRect(10, 10, 100, 100), kind="camera", camera=0, hide=[QRect(0, 0, 50, 50)], pointer=True, halo=True, ripple=True, ink=True)
    assert s.hide == [] and not (s.pointer or s.halo or s.ripple or s.ink)
    screen = recorder.RecordSettings(QRect(10, 10, 100, 100), camera=0)
    assert screen.kind == "screen" and recorder.RecordSettings(QRect(0, 0, 9, 9), kind="nonsense").kind == "screen"


def test_the_bar_says_camera_on_for_as_long_as_it_is_on_and_off_while_paused():
    clock = Clock()
    rec = camera_rec(clock)
    bar = recorder.RecordBar(rec)
    rec.begin()
    assert "camera ON (Desk camera)" in bar._what()
    rec.pause()
    assert "camera off" in bar._what() and "camera ON" not in bar._what()
    rec.resume()
    assert "camera ON" in bar._what()
    finish_and_wait(rec)
    assert "camera ON" not in bar._what()
    bar.beat.stop()
    bar.close()
    bar.deleteLater()


# ---- the camera object ----
class Reader:
    """A made-up camera reader: pictures of one size, as fast as they are asked for."""

    def __init__(self, w, h):
        self.width, self.height = w, h
        self.n = 0
        self.closed = False

    def read_video(self):
        self.n += 1
        return bytes(self.width * self.height * 4), self.n * 1000, 1000

    def skip_video(self):
        self.n += 1
        return True

    def close(self):
        self.closed = True


def test_a_camera_keeps_its_own_size_up_to_the_width_it_is_asked_for_and_says_what_size_that_is():
    small = webcam.Camera(lambda: Reader(1280, 720), live=True)  # (a recording's corner picture: kept small)
    assert small.size == (640, 360)
    big = webcam.Camera(lambda: Reader(1280, 720), live=True, max_width=1920)
    assert big.size == (1280, 720)
    for cam in (small, big):
        for _ in range(100):
            if cam.latest() is not None:
                break
            threading.Event().wait(0.02)
    assert small.latest().size().width() == 640 and big.latest().size().width() == 1280
    assert webcam.Camera(lambda: Reader(3840, 2160), live=True, max_width=1920).size == (1920, 1080)
    for cam in (small, big):
        assert cam.close() is True and cam.released


def test_a_camera_can_be_asked_to_keep_a_picture_more_often_than_the_corner_picture_needs():
    def kept(every):
        cam = webcam.Camera(lambda: Reader(64, 48), live=True, keep_every=every)
        threading.Event().wait(0.5)
        cam.close()
        return cam.frames

    assert kept(0.0) > 4 * max(1, kept(webcam.KEEP_EVERY)), "the corner picture's twelve a second are far fewer than every picture"
    assert webcam.KEEP_EVERY == 0.08


# ---- in the program ----
def test_the_way_has_a_hotkey_a_fallback_and_is_in_every_list():
    s = store.DEFAULT_SETTINGS
    assert s["hotkeys"]["recordcam"] == "Ctrl+Alt+F2" and store.FALLBACK_HOTKEYS["recordcam"] == "Alt+Shift+F11"
    assert len(set(s["hotkeys"].values())) == len(s["hotkeys"])
    for spec in list(s["hotkeys"].values()) + list(store.FALLBACK_HOTKEYS.values()):
        hotkeys.parse(spec)
    assert not set(store.FALLBACK_HOTKEYS.values()) & set(s["hotkeys"].values())
    assert dict(appmod.ACTIONS)["recordcam"] == "Record the camera" and capturewindow.WAY_LABELS["recordcam"] == "Record the camera"
    assert "recordcam" in appmod.RECORD_MODES and "recordcam" in store.VIDEO_LAUNCH and "recordcam" in store.ALL_MEMORY
    pointer, wait = capturewindow.CAPS["recordcam"][1], capturewindow.CAPS["recordcam"][2]
    assert pointer is None and wait == "record_countdown", "no pointer to show: there is no screen"
    assert set(capturewindow.IMAGE_WAYS + capturewindow.VIDEO_WAYS) == set(dict(appmod.ACTIONS))


def test_the_settings_keep_the_way_and_replace_a_bad_value():
    import json
    import os

    os.makedirs(store.home(), exist_ok=True)
    path = os.path.join(store.home(), "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "launcher_video_mode": "recordcam", "capture_all_mode": "recordcam", "hotkeys": {"recordcam": "Ctrl+Alt+F5"}}, f)
    s = store.load_settings()
    assert s["launcher_video_mode"] == "recordcam" and s["capture_all_mode"] == "recordcam" and s["hotkeys"]["recordcam"] == "Ctrl+Alt+F5"
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "launcher_video_mode": "camera", "capture_all_mode": "x", "hotkeys": {"recordcam": ""}}, f)
    s = store.load_settings()
    assert s["launcher_video_mode"] == "" and s["capture_all_mode"] == "" and s["hotkeys"]["recordcam"] == "Ctrl+Alt+F2"


class World:
    def __init__(self, cameras=(("Desk camera", "id-a"), ("Back camera", "id-b"))):
        self.shield = Shield()
        self.opened = []
        self.cameras = list(cameras)

        def factory(i):
            self.opened.append(i)
            return Cam(i)

        self.ctl = appmod.Controller(grab=lambda: (noise_image(800, 600, seed=3), QRect(0, 0, 800, 600)), windows=lambda own=(): [], use_tray=False,
                                     register_keys=False, grab_rect=no_screen, protect=self.shield.protect, unprotect=self.shield.unprotect,
                                     cursor=lambda: None, audio_factory=FakeSource, camera_factory=factory, cameras=lambda: list(self.cameras))

    def options(self, **kw):
        asked = []

        def ask(cameras):
            asked.append(list(cameras))
            return recorder.RecordSettings(QRect(0, 0, 800, 800), **{"kind": "camera", "camera": 1, "camera_id": "id-b", "camera_name": "Back camera",
                                                                     "fps": 10, "countdown": 0, **kw})

        self.ctl.ask_camera_settings = ask
        return asked


def test_the_ways_lists_show_it_in_the_capture_window_and_the_tray_menu():
    w = World()
    w.ctl.show_capture_window("video")
    win = w.ctl.capture_window
    assert "recordcam" in [win.selection.itemData(i) for i in range(win.selection.count())]
    win.selection.setCurrentIndex(win.selection.findData("recordcam"))
    assert win.action.button.text() == "RECORD" and win.action.hotkey.text() == w.ctl.held("recordcam") and not win.toggles["cursor"].isEnabled()
    win.tabs["all"].setChecked(True)
    assert "recordcam" in [win.selection.itemData(i) for i in range(win.selection.count())]
    assert "Record the camera" in [label for _name, label in w.ctl.all_actions()], "the tray menu is made from these"
    win.close()


def test_the_hotkey_falls_back_when_another_program_holds_it(monkeypatch):
    def register(mods, key, hwnd=None, ident=0x5AFE):
        return 1409 if (mods, key) == hotkeys.parse("Ctrl+Alt+F2") else 0

    monkeypatch.setattr(hotkeys, "_register", register)
    ctl = appmod.Controller(grab=lambda: (noise_image(80, 60), QRect(0, 0, 80, 60)), windows=lambda own=(): [], use_tray=False, register_keys=True)
    assert ctl.held("recordcam") == "Alt+Shift+F11" and any("Record the camera" in n and "Alt+Shift+F11" in n for n in ctl.notices)


def test_the_options_of_a_camera_recording_have_a_camera_smoothness_count_down_and_sound_that_starts_off():
    dlg = recorddialogs.CameraRecordDialog(store.DEFAULT_SETTINGS, [("Desk camera", "id-a"), ("Back camera", "id-b")], QRect(0, 0, 800, 800))
    assert dlg.windowTitle() == "Record the camera"
    assert [dlg.camera.itemText(i) for i in range(dlg.camera.count())] == ["Desk camera", "Back camera"] and dlg.go.isEnabled()
    assert not dlg.mic.isChecked() and not dlg.system.isChecked(), "sound is off every time"
    assert not hasattr(dlg, "areas") and not hasattr(dlg, "halo") and not hasattr(dlg, "ink") and not hasattr(dlg, "pointer"), "no screen: no covers, pointer, halo or drawing"
    dlg.camera.setCurrentIndex(1)
    dlg.fps.setCurrentIndex(dlg.fps.findData(30))
    dlg.countdown.setCurrentIndex(dlg.countdown.findData(5))
    dlg.mic.setChecked(True)
    dlg.title.setText("  Me talking ")
    s = dlg.result_settings()
    assert (s.kind, s.camera, s.camera_id, s.camera_name, s.fps, s.countdown, s.mic, s.system, s.title) == ("camera", 1, "id-b", "Back camera", 30, 5, True, False, "Me talking")
    assert not s.hide and not s.pointer and not s.halo and not s.ink
    none = recorddialogs.CameraRecordDialog(store.DEFAULT_SETTINGS, [], QRect(0, 0, 800, 800))
    assert not none.go.isEnabled() and "No camera" in none.camera.itemText(0)
    dlg.close()
    none.close()


def test_a_recording_of_the_camera_runs_with_its_bar_ends_with_the_same_key_and_opens_the_recordings_window():
    w = World()
    asked = w.options(title="Me")
    w.ctl.settings["record_halo"], w.ctl.settings["record_pointer"] = True, False
    assert w.ctl.start("recordcam") and w.ctl._busy
    assert w.opened == [] and not w.ctl.record_session, "nothing is opened before the options are answered"
    settle(150)
    assert asked == [[("Desk camera", "id-a"), ("Back camera", "id-b")]]
    s = w.ctl.record_session
    assert s is not None and w.ctl._busy and s.bar.isVisible() and int(s.bar.winId()) in w.shield.hidden
    assert w.opened == [1] and "camera ON (Back camera)" in s.bar.label.text(), "the bar says it, and the camera chosen is the one opened"
    settle(700)
    assert w.ctl.start("recordcam"), "the second press stops it"
    settle(700)
    assert w.ctl.record_session is None and not w.ctl._busy and Cam.made[0].closed
    m = store.clip_entries()[0]
    assert (m["width"], m["height"], m["title"]) == (160, 120, "Me") and not m["audio"]
    assert w.ctl.recordings_dialog is not None and w.ctl.recordings_dialog.current() == m["id"]
    assert w.ctl.settings["record_halo"] is True and w.ctl.settings["record_pointer"] is False, "a camera recording does not change what the screen recording remembers"
    assert w.ctl.settings["record_fps"] == 10
    w.ctl.recordings_dialog.close()


def test_the_screens_recording_key_stops_a_camera_recording_too():
    w = World()
    w.options()
    w.ctl.start("recordcam")
    settle(500)
    assert w.ctl.record_session is not None
    assert w.ctl.start("record")
    settle(700)
    assert w.ctl.record_session is None and len(store.clip_entries()) == 1
    w.ctl.recordings_dialog.close()


def test_a_computer_with_no_camera_says_so_in_a_sentence_and_records_nothing():
    w = World(cameras=())
    asked = w.options()
    assert w.ctl.start("recordcam")
    settle(150)
    assert said == ["No camera was found on this computer, so there is nothing to record."]
    assert asked == [] and not w.ctl._busy and w.ctl.record_session is None and w.opened == [] and store.clip_entries() == []


def test_canceling_the_options_opens_no_camera_and_frees_the_controller():
    w = World()
    w.ctl.ask_camera_settings = lambda cameras: None
    assert w.ctl.start("recordcam")
    settle(150)
    assert w.opened == [] and not w.ctl._busy and w.ctl.record_session is None and said == []


def test_a_camera_that_will_not_open_says_why_and_leaves_nothing(monkeypatch):
    w = World()
    w.options()
    w.ctl._camera_factory = lambda i: (_ for _ in ()).throw(mf.MediaError("that camera is not there any more"))
    w.ctl.start("recordcam")
    settle(200)
    assert said and "The recording could not start: that camera is not there any more" in said[0]
    assert w.ctl.record_session is None and not w.ctl._busy and store.clip_entries() == [] and FakeSource.opened == []


def test_sound_is_opened_only_for_a_camera_recording_that_ticked_it():
    w = World()
    w.options(mic=True, system=True)
    w.ctl.start("recordcam")
    settle(500)
    assert sorted(FakeSource.opened) == ["mic", "system"]
    w.ctl.start("recordcam")
    settle(700)
    assert sorted(FakeSource.closed) == ["mic", "system"]
    assert store.clip_entries()[0]["audio"]
    w.ctl.recordings_dialog.close()
    w2 = World()
    w2.options()
    FakeSource.opened, FakeSource.closed = [], []
    w2.ctl.start("recordcam")
    settle(500)
    w2.ctl.start("recordcam")
    settle(700)
    assert FakeSource.opened == []
    w2.ctl.recordings_dialog.close()


def test_a_camera_recording_can_be_played_trimmed_made_into_a_gif_and_a_picture_kept(tmp_path):
    w = World()
    w.options(fps=10)
    w.ctl.start("recordcam")
    settle(1300)
    w.ctl.start("recordcam")
    settle(700)
    cid = store.clip_entries()[0]["id"]
    played = []
    w.ctl._open_path = played.append
    assert w.ctl.clip_play(cid) == "Opened in your video player." and played == [store.clip_video(cid)]
    new, err = w.ctl.clip_trim(cid, [(0, 5_000_000)], None)
    assert new and not err and store.load_clip_meta(new)["width"] == 160 and store.load_clip_meta(new)["frames"] >= 4
    img, _t = clips.Scrubber(store.clip_video(cid)).frame_at(2_000_000)
    assert img is not None and img.width() == 160 and near(px_of(img, 80, 60), GREEN)
    assert not w.ctl.clip_picture(cid, img, 2_000_000).problem and len(w.ctl.editors) == 1 and w.ctl.editors[0].canvas.doc.base.width() == 160
    path = str(tmp_path / "me.gif")
    w.ctl._ask_save = lambda parent, name: path
    got = w.ctl.clip_gif(cid, {"start": 0, "end": 8_000_000, "fps": 10, "preset": "screen", "max_width": 160, "loop": 0, "fade": 0}, None)
    assert got.startswith("Saved") and os.path.getsize(path) > 100
    w.ctl.recordings_dialog.close()


def test_a_pause_before_the_cameras_first_picture_is_no_part_of_the_recording_and_the_file_is_kept():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, delay=10))  # (a second of warming up)
    rec.begin()
    run(rec, clock, 0.5)
    rec.pause()
    run(rec, clock, 5.0, step=0.5)
    rec.resume()
    run(rec, clock, 3.0)
    assert rec.elapsed() >= 0, "(the bar never shows a time below zero)"
    cid, note = finish_and_wait(rec)
    assert cid, note
    info, frames = frames_of(store.clip_video(cid))
    assert frames and frames[0][1] >= 0
    assert 1.5 <= info[2] / mf.TICKS <= 3.2, "about the time after the camera came back, not minus five seconds"


def test_a_pause_of_ten_seconds_or_more_while_the_camera_warms_up_does_not_end_a_working_camera():
    clock = Clock()
    cams = []
    rec = camera_rec(clock, factory=lambda i: cams.append(Cam(i, delay=3 if len(cams) == 0 else 0)) or cams[-1])
    rec.begin()
    run(rec, clock, 0.2)
    rec.pause()
    run(rec, clock, 11.0, step=0.5)
    rec.resume()
    run(rec, clock, 1.0)
    assert rec.state == "recording" and "did not give any picture" not in rec.note
    cid, _note = finish_and_wait(rec)
    assert cid


def test_a_camera_that_gives_no_picture_after_go_on_ends_the_recording_with_the_sentence_and_keeps_what_there_is():
    clock = Clock()
    cams = []
    rec = camera_rec(clock, factory=lambda i: cams.append(Cam(i, delay=0 if len(cams) == 0 else 10**9)) or cams[-1])
    got = []
    rec.finished.connect(lambda cid, note: got.append((cid, note)))
    rec.begin()
    run(rec, clock, 1.0)
    rec.pause()
    rec.resume()
    run(rec, clock, recorder.CAMERA_FIRST_PICTURE_WAIT - 1)
    assert not got
    run(rec, clock, 2.0)
    assert got and got[0][0] and "did not give any picture" in got[0][1]


def test_the_bar_counts_nothing_until_the_cameras_first_picture():
    clock = Clock()
    rec = camera_rec(clock, factory=lambda i: Cam(i, delay=30))
    rec.begin()
    seen = []
    for _ in range(20):
        run(rec, clock, 0.1)
        seen.append(rec.elapsed())
    assert max(seen[:19]) == 0.0 or rec._pictures_started
    run(rec, clock, 2.0)
    assert rec.elapsed() >= 0
    finish_and_wait(rec)


class PacedReader:
    """A camera that gives `rate` pictures a second (each read or skip waits for the next one)."""

    def __init__(self, rate):
        import time

        self.width, self.height, self.every = 32, 24, 1.0 / rate
        self.n = 0
        self.next = time.monotonic()

    def _wait(self):
        import time

        self.next += self.every
        time.sleep(max(0.0, self.next - time.monotonic()))
        self.n += 1

    def read_video(self):
        self._wait()
        return bytes(32 * 24 * 4), self.n * 1000, 1000

    def skip_video(self):
        self._wait()
        return True

    def close(self):
        pass


@pytest.mark.parametrize("asked", [30, 15, 10])
def test_a_camera_that_gives_thirty_a_second_keeps_the_pictures_a_recording_asks_for(asked):
    cam = webcam.Camera(lambda: PacedReader(30), live=True, keep_every=1.0 / asked)
    threading.Event().wait(2.0)
    cam.close()
    rate = cam.frames / 2.0
    assert 0.8 * asked <= rate <= 1.25 * asked, f"{asked} asked, {rate:.1f} kept"
