from conftest import as_static
import safetext
"""Screen recording inside the program: the hotkey and buttons, the options window, the recording with its bar, Sidenote's own windows kept out of
the picture, quitting while recording, and the recordings window (play, trim or cut, keep a picture, GIF, rename, delete). The screen, the
sound inputs, the player and the file chooser are made up; the real encoder writes real files into the test's own folder."""
import os
import time

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox, QWidget

import app as appmod
import export
import hotkeys
import mf
import recorddialogs
import recorder
import recordsession
import store
from conftest import noise_image
from test_recorder import FakeSource
from test_steps import settle


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "warning"))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: None, "information"))
    FakeSource.opened, FakeSource.closed = [], []


class Shield:
    """Stands in for hide_from_capture / show_in_capture: remembers which windows were kept out of the picture and given back."""

    def __init__(self):
        self.hidden, self.shown = [], []

    def protect(self, hwnd):
        self.hidden.append(hwnd)
        return True

    def unprotect(self, hwnd):
        self.shown.append(hwnd)
        return True


def make_ctl(tmp_path, shield=None, played=None, save_to=None):
    content = noise_image(2000, 1200, seed=5)
    shield = shield or Shield()
    return appmod.Controller(grab=lambda: (noise_image(800, 600), QRect(0, 0, 800, 600)), use_tray=False, register_keys=False,
                             grab_rect=lambda r: content.copy(r), protect=shield.protect, unprotect=shield.unprotect, cursor=lambda: None,
                             audio_factory=FakeSource, open_path=(played.append if played is not None else (lambda p: None)),
                             ask_save=lambda parent, name: save_to), shield


def options(**kw):
    def ask(region, still):
        return recorder.RecordSettings(region, **{"fps": 10, "countdown": 0, **kw})

    return ask


def record(ctl, seconds=1.2, **kw):
    """Chooses an area and records it for a while, then stops it with the same key that started it. Returns the new clip's id."""
    ctl.ask_record_settings = options(**kw)
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    assert ctl.record_session is not None and ctl._busy
    settle(int(seconds * 1000))
    assert ctl.start("record")  # the second press stops it
    settle(600)
    assert ctl.record_session is None and not ctl._busy
    clips_ = store.clip_entries()
    return clips_[0]["id"] if clips_ else ""


# ---- settings, hotkey, buttons ----
def test_the_record_action_has_a_hotkey_a_fallback_settings_and_buttons(tmp_path):
    assert "record" in dict(appmod.ACTIONS) and store.DEFAULT_SETTINGS["hotkeys"]["record"] and store.FALLBACK_HOTKEYS["record"]
    assert len(set(store.DEFAULT_SETTINGS["hotkeys"].values())) == len(store.DEFAULT_SETTINGS["hotkeys"])
    s = store.DEFAULT_SETTINGS
    assert (s["record_fps"], s["record_pointer"], s["record_countdown"]) == (15, True, 3)
    assert "mic" not in " ".join(s) and "system" not in " ".join(s), "sound is never a remembered setting"
    ctl, _ = make_ctl(tmp_path)
    lib = appmod.Library(ctl)
    texts = [b.text() for b in lib.findChildren(appmod.QPushButton)]
    assert "Recordings…" in texts
    assert "record" in appmod.store.VIDEO_LAUNCH
    lib.close()


def test_bad_recording_settings_are_replaced_by_the_defaults(tmp_path):
    import json

    os.makedirs(store.home(), exist_ok=True)
    with open(os.path.join(store.home(), "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "record_fps": 99, "record_countdown": "x", "record_pointer": False}, f)
    s = store.load_settings()
    assert s["record_fps"] == 15 and s["record_countdown"] == 3 and s["record_pointer"] is False


# ---- the area ----
def test_an_area_is_kept_to_one_screen_with_its_part_of_the_picture_and_too_small_or_too_big_is_refused(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    still = noise_image(300, 200)
    area, part = ctl._record_area(QRect(100, 100, 300, 200), still)
    assert area == QRect(100, 100, 300, 200) and part.size() == still.size()
    area, part = ctl._record_area(QRect(500, 500, 400, 400), noise_image(400, 400))  # hangs over the edge of the 800 x 800 screen (its middle is on it)
    assert area == QRect(500, 500, 300, 300) and part.size().width() == 300 and part.size().height() == 300
    for bad in (QRect(100, 100, 8, 8), QRect(5000, 5000, 300, 200)):
        with pytest.raises(ValueError):
            ctl._record_area(bad, noise_image(max(1, bad.width()), max(1, bad.height())))
    ctl.MAX_RECORD = (200, 100)
    with pytest.raises(ValueError, match="too big"):
        ctl._record_area(QRect(0, 0, 300, 200), noise_image(300, 200))


def test_choosing_the_area_with_the_picker_leads_to_the_options(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    got = []
    ctl.ask_record_settings = lambda region, still: got.append((region, still.size())) or None  # (the person cancels the options)
    assert ctl.start("record")
    settle(400)
    assert ctl.pickers
    ctl.pickers[0].picked.emit(QRect(50, 60, 200, 120))
    settle(100)
    assert got == [(QRect(50, 60, 200, 120), QRect(0, 0, 200, 120).size())] and not ctl._busy and ctl.record_session is None and not ctl.pickers


# ---- recording ----
def test_a_recording_runs_with_its_bar_ends_with_the_same_key_and_opens_the_recordings_window(tmp_path):
    ctl, shield = make_ctl(tmp_path)
    ctl.ask_record_settings = options(title="My demo")
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    session = ctl.record_session
    assert session.bar.isVisible() and session.bar_hidden and int(session.bar.winId()) in shield.hidden, "the bar is out of the picture before anything is grabbed"
    assert not ctl.start("region"), "busy: nothing else starts meanwhile"
    settle(1200)
    assert session.rec.state == "recording" and "RECORDING" in session.bar.label.text()
    ctl.start("record")
    settle(600)
    clip = store.clip_entries()[0]
    assert clip["title"] == "My demo" and (clip["width"], clip["height"]) == (320, 200) and not clip["audio"] and clip["frames"] >= 8
    dlg = ctl.recordings_dialog
    assert dlg is not None and dlg.isVisible() and dlg.list.count() == 1 and dlg.current() == clip["id"]
    assert not session.bar.isVisible() and not ctl._busy
    dlg.close()
    settle(100)
    assert ctl.recordings_dialog is None


def test_sidenotes_own_windows_are_kept_out_of_the_recording_and_given_back_after(tmp_path):
    ctl, shield = make_ctl(tmp_path)
    before = QWidget()
    before.show()  # open when the recording starts
    ctl.ask_record_settings = options()
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    assert int(before.winId()) in shield.hidden
    late = QWidget()
    late.show()  # shown while recording
    settle(50)
    assert int(late.winId()) in shield.hidden, "a window shown during the recording is shielded as it is shown"
    settle(400)
    ctl.start("record")
    settle(600)
    assert int(before.winId()) in shield.shown and int(late.winId()) in shield.shown
    before.close()
    late.close()
    if ctl.recordings_dialog:
        ctl.recordings_dialog.close()


def test_a_bar_windows_will_not_hide_says_so(tmp_path):
    class Refuses(Shield):
        def protect(self, hwnd):
            return False

    ctl, _ = make_ctl(tmp_path, shield=Refuses())
    ctl.ask_record_settings = options()
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    assert not ctl.record_session.bar_hidden and "may show in the recording" in ctl.record_session.bar.label.text()
    ctl.start("record")
    settle(500)
    if ctl.recordings_dialog:
        ctl.recordings_dialog.close()


def test_sound_is_only_opened_when_ticked_for_this_recording_and_is_closed_at_the_end(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    cid = record(ctl, mic=True)
    assert FakeSource.opened == ["mic"] and FakeSource.closed == ["mic"]
    assert store.load_clip_meta(cid)["audio"] is True
    ctl.recordings_dialog and ctl.recordings_dialog.close()
    FakeSource.opened, FakeSource.closed = [], []
    record(ctl)
    assert FakeSource.opened == []


def test_a_recording_that_cannot_start_says_why_and_leaves_nothing_running(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: said.append(a[2]), "warning"))
    import wasapi

    def factory(kind):
        raise wasapi.AudioError("There is no microphone on this computer.")

    ctl, shield = make_ctl(tmp_path)
    ctl._audio_factory = factory
    ctl.ask_record_settings = options(mic=True)
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    assert said and "no microphone" in said[0] and ctl.record_session is None and not ctl._busy and not store.clip_entries()
    assert int(shield.shown.__len__()) >= 0


def test_quitting_while_recording_stops_and_keeps_the_recording_first(tmp_path, monkeypatch):
    ctl, _ = make_ctl(tmp_path)
    quits = []
    monkeypatch.setattr(appmod.QGuiApplication, "quit", staticmethod(lambda: quits.append(1)))
    ctl.ask_record_settings = options()
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    settle(900)
    ctl.quit()
    settle(800)
    assert quits == [1] and len(store.clip_entries()) == 1 and ctl.recordings_dialog is None


def test_the_settings_chosen_are_remembered_but_never_the_sound(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    record(ctl, fps=20, countdown=5, pointer=False, mic=True, system=True)
    saved = store.load_settings()
    assert (saved["record_fps"], saved["record_countdown"], saved["record_pointer"]) == (20, 5, False)
    assert not any("mic" in k or "system" in k for k in saved)
    ctl.recordings_dialog and ctl.recordings_dialog.close()


# ---- the options window ----
def test_the_options_window_starts_with_sound_off_every_time_and_covers_what_is_dragged(tmp_path):
    still = noise_image(320, 200)
    dlg = recorddialogs.RecordDialog(QRect(10, 10, 320, 200), still, {"record_fps": 20, "record_countdown": 5, "record_pointer": False,
                                                                      "mic": True, "system": True, "record_mic": True})
    assert not dlg.mic.isChecked() and not dlg.system.isChecked()
    s = dlg.result_settings()
    assert (s.fps, s.countdown, s.pointer, s.mic, s.system) == (20, 5, False, False, False)
    ed = dlg.areas
    QTest.mousePress(ed, Qt.LeftButton, Qt.NoModifier, QPoint(20, 20))
    QTest.mouseMove(ed, QPoint(80, 60))
    QTest.mouseRelease(ed, Qt.LeftButton, Qt.NoModifier, QPoint(80, 60))
    assert len(ed.rects) == 1 and ed.rects[0].width() >= 55
    assert dlg.result_settings().hide[0] == ed.rects[0]
    QTest.mouseClick(ed, Qt.RightButton, Qt.NoModifier, QPoint(50, 40))
    assert ed.rects == [], "a right-click on a cover takes it off"
    for i in range(14):
        QTest.mousePress(ed, Qt.LeftButton, Qt.NoModifier, QPoint(5 + i * 20, 5))
        QTest.mouseRelease(ed, Qt.LeftButton, Qt.NoModifier, QPoint(15 + i * 20, 90))
    assert len(ed.rects) == export.MAX_HIDE_AREAS
    dlg.close()


# ---- the recordings window ----
def clip_of(ctl, **kw):
    cid = record(ctl, **kw)
    if ctl.recordings_dialog:
        ctl.recordings_dialog.close()
        settle(50)
    return cid


def test_play_opens_the_file_and_delete_asks_first_then_removes_the_folder(tmp_path, monkeypatch):
    played = []
    ctl, _ = make_ctl(tmp_path, played=played)
    cid = clip_of(ctl)
    dlg = appmod.recorddialogs.RecordingsDialog(ctl)
    dlg.refresh(cid)
    dlg.play()
    assert played == [store.clip_video(cid)] and "player" in dlg.msg.text()
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.No, "question"))
    dlg.delete()
    assert os.path.exists(store.clip_path(cid))
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    dlg.delete()
    assert not os.path.exists(store.clip_path(cid)) and dlg.list.count() == 0
    dlg.play()
    assert "Pick a recording first" in dlg.msg.text()
    dlg.close()


def test_rename_changes_the_name_in_the_list(tmp_path, monkeypatch):
    ctl, _ = make_ctl(tmp_path)
    cid = clip_of(ctl, title="Old name")
    dlg = appmod.recorddialogs.RecordingsDialog(ctl)
    dlg.refresh(cid)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("New name", True)))
    dlg.rename()
    assert store.load_clip_meta(cid)["title"] == "New name" and "New name" in dlg.list.item(0).text()
    dlg.close()


def test_canceling_a_trim_whose_new_folder_cannot_be_removed_still_says_canceled(tmp_path, monkeypatch):
    # delete_clip raises OSError by design when a folder is held (a player has the file open); the Cancel branch must not let that out of the slot
    ctl, _ = make_ctl(tmp_path)
    src = store.new_clip_id()
    os.makedirs(store.clip_path(src), exist_ok=True)
    open(store.clip_video(src), "wb").write(b"not a real video: the encoder is made up in this test")
    store.save_clip_meta(src, {"title": "Source", "created": 1.0, "width": 320, "height": 200, "fps": 10, "duration": mf.TICKS, "frames": 10, "hide": []})

    def canceled(*a, **k):
        raise appmod._Canceled()

    def held(cid):
        raise PermissionError("the folder is held by a player")

    monkeypatch.setattr(export, "trim_clip", canceled)
    monkeypatch.setattr(store, "delete_clip", held)
    assert ctl.clip_trim(src, [(0, mf.TICKS // 2)]) == ("", "Canceled: nothing was made.")
    monkeypatch.setattr(export, "trim_clip", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    new, why = ctl.clip_trim(src, [(0, mf.TICKS // 2)])
    assert new == "" and "disk full" in why


def test_trim_makes_a_new_recording_and_leaves_the_original_alone(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    cid = clip_of(ctl, seconds=2.0) if False else None
    ctl.ask_record_settings = options(title="Source")
    ctl._record_options(noise_image(320, 200), QRect(100, 100, 320, 200))
    settle(2200)
    ctl.start("record")
    settle(700)
    cid = store.clip_entries()[0]["id"]
    ctl.recordings_dialog and ctl.recordings_dialog.close()
    before = os.path.getsize(store.clip_video(cid))
    dlg = recorddialogs.TrimDialog(ctl, cid)
    dur = store.load_clip_meta(cid)["duration"]
    assert dur >= 1.8 * mf.TICKS
    dlg.slider.setValue(int(0.5 * 1000))
    dlg.mark_start()
    dlg.slider.setValue(int(1.5 * 1000))
    dlg.mark_end()
    assert 0.4 * mf.TICKS < dlg.start < 0.7 * mf.TICKS and dlg.end > 1.3 * mf.TICKS
    dlg.keep_r.setChecked(True)
    dlg.save()
    assert dlg.made and "new recording" in dlg.msg.text()
    new = store.load_clip_meta(dlg.made)
    assert new["title"] == "Source (trimmed)" and 0.8 * mf.TICKS <= new["duration"] <= 1.4 * mf.TICKS
    assert os.path.getsize(store.clip_video(cid)) == before and len(store.clip_entries()) == 2
    dlg2 = recorddialogs.TrimDialog(ctl, cid)
    dlg2.slider.setValue(500)
    dlg2.mark_start()
    dlg2.slider.setValue(1200)
    dlg2.mark_end()
    dlg2.cut_r.setChecked(True)
    dlg2.save()
    cut = store.load_clip_meta(dlg2.made)
    assert dur - 1.0 * mf.TICKS <= cut["duration"] + 0.5 * mf.TICKS and cut["duration"] < dur - 0.4 * mf.TICKS
    for d in (dlg, dlg2):
        d.close()


def test_stepping_one_picture_and_keeping_it_as_a_capture(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    cid = clip_of(ctl)
    dlg = recorddialogs.TrimDialog(ctl, cid)
    t0 = dlg.t
    dlg.step(1)
    assert dlg.t > t0
    dlg.step(-1)
    assert dlg.t == t0
    assert not ctl.editors
    dlg.keep_picture()
    assert len(ctl.editors) == 1 and "capture now" in dlg.msg.text()
    assert ctl.editors[0].canvas.doc.base.width() == 320
    for e in list(ctl.editors):
        e.close()
    dlg.close()


def test_a_gif_is_made_from_a_stretch_and_a_canceled_file_chooser_makes_nothing(tmp_path):
    out = str(tmp_path / "demo.gif")
    ctl, _ = make_ctl(tmp_path, save_to=out)
    cid = clip_of(ctl, seconds=1.6)
    dlg = recorddialogs.GifDialog(ctl, cid)
    s = dlg.settings()
    assert dlg.go.isEnabled() and s["preset"] == "screen" and s["fps"] == 10 and s["loop"] == 0 and s["fade"] == 0
    dlg.fade.setChecked(True)
    dlg.loop.setCurrentIndex(1)
    dlg.end.setValue(12)
    dlg.make()
    assert os.path.exists(out) and open(out, "rb").read(6) == b"GIF89a" and "Saved" in dlg.message and "KB" in dlg.message
    os.remove(out)
    ctl._ask_save = lambda parent, name: ""
    dlg2 = recorddialogs.GifDialog(ctl, cid)
    dlg2.make()
    assert dlg2.message == "" and not os.path.exists(out)
    dlg.close()
    dlg2.close()


def test_a_gif_that_would_have_too_many_pictures_cannot_be_started(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    cid = clip_of(ctl)
    dlg = recorddialogs.GifDialog(ctl, cid)
    dlg.end.setMaximum(100000)
    dlg.start.setMaximum(100000)
    dlg.fps.setValue(25)
    dlg.end.setValue(5000)
    assert not dlg.go.isEnabled() and "limit" in dlg.count.text()
    dlg.close()


def test_a_recording_whose_video_a_program_holds_stays_listed_says_so_and_goes_when_the_program_lets_go(tmp_path, monkeypatch):
    """Delete used to remove clip.json first, fail on the video the player held and leave clip.mp4 and thumb.png unlisted for good."""
    ctl, _ = make_ctl(tmp_path)
    cid = clip_of(ctl, title="Held one")
    monkeypatch.setattr(safetext, "plain_message", as_static(lambda *a, **k: QMessageBox.Yes, "question"))
    dlg = appmod.recorddialogs.RecordingsDialog(ctl)
    dlg.refresh(cid)
    holder = open(store.clip_video(cid), "rb")  # (a plain handle has the share mode a video player has: the file cannot be deleted)
    try:
        dlg.delete()
        folder = store.clip_path(cid)
        assert os.path.exists(store.clip_video(cid)) and os.path.exists(os.path.join(folder, "clip.json")), "nothing was half-removed"
        assert [e["id"] for e in store.clip_entries()] == [cid], "still listed"
        assert dlg.list.count() == 1 and "could not delete, close the player" in dlg.list.item(0).text()
        assert "could not be deleted" in dlg.msg.text() and "video player" in dlg.msg.text() and dlg.retry.isActive()
        assert ctl.delete_problem
        dlg.retry_deletes()  # still held: still listed, still marked
        assert os.path.exists(store.clip_video(cid)) and dlg.retry.isActive() and cid in dlg.held
    finally:
        holder.close()
    dlg.retry_deletes()  # the player let go
    assert not os.path.exists(store.clip_path(cid)) and dlg.list.count() == 0 and not dlg.retry.isActive() and not dlg.held
    assert "Deleted" in dlg.msg.text()
    dlg.close()


def test_deleting_a_recording_removes_the_video_first_and_the_listing_last_and_never_follows_a_junction(tmp_path):
    ctl, _ = make_ctl(tmp_path)
    cid = clip_of(ctl)
    folder = store.clip_path(cid)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    import subprocess

    subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(folder, "link"), str(outside)], check=True, capture_output=True)
    seen = []
    real_remove = os.remove
    import store as st

    def spy(path):
        seen.append(os.path.basename(path))
        return real_remove(path)

    import pytest as _pt

    with _pt.MonkeyPatch.context() as mp:
        mp.setattr(os, "remove", spy)
        assert store.delete_clip(cid)
    assert seen[0] == "clip.mp4" and seen[-1] == "clip.json"
    assert not os.path.exists(folder) and (outside / "keep.txt").read_text() == "keep", "a junction inside the folder is removed itself, never what it points at"


def test_a_capture_that_cannot_be_deleted_is_still_listed_with_its_listing_file(tmp_path):
    from conftest import noise_image
    from document import Document

    doc = Document(noise_image(40, 30), "held")
    store.save(doc)
    folder = store.capture_path(doc.id)
    pics = [n for n in os.listdir(folder) if n != "doc.json"]
    assert pics
    holder = open(os.path.join(folder, pics[0]), "rb")
    try:
        with pytest.raises(OSError):
            store.delete(doc.id)
        assert os.path.exists(os.path.join(folder, "doc.json")), "the listing file goes last: the capture is still listed"
        assert doc.id in store.entries_by_id()
    finally:
        holder.close()
    assert store.delete(doc.id) and not os.path.exists(folder)


# ---- windows that are not Qt's, and old Windows ----
def _session(shield, windows, protect=None):
    import recordsession

    s = recorder.RecordSettings(QRect(100, 100, 320, 200), fps=10, countdown=0, pointer=False)
    return recordsession.RecordSession(s, protect or shield.protect, shield.unprotect, lambda r: noise_image(r.width(), r.height()), lambda: None, None,
                                       clock=lambda: 0.0, make_timers=False, own_windows=lambda: list(windows))


def test_a_window_that_is_not_qts_such_as_a_file_dialog_is_kept_out_of_the_picture_and_given_back():
    shield = Shield()
    native = []  # (the handles of the program's real windows: a Windows file dialog shows up here and nowhere in Qt)
    sess = _session(shield, native)
    assert sess.start() == ""
    try:
        assert 0x7001 not in shield.hidden
        native.append(0x7001)  # the person opened "Save as" from the Library; Windows' dialog is not a Qt widget
        sess.shield_all()  # (the guard's next beat)
        assert 0x7001 in shield.hidden, "kept out of the picture on the next beat"
        before = len(shield.hidden)
        sess.shield_all()
        assert len(shield.hidden) == before, "asked only once"
    finally:
        sess.rec.stop()
        settle(300)
    assert 0x7001 in shield.shown, "given back when the recording ends"


def test_while_recording_qt_draws_its_own_file_dialogs_and_the_setting_is_given_back():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    app.setAttribute(Qt.AA_DontUseNativeDialogs, False)
    shield = Shield()
    sess = _session(shield, [])
    assert sess.start() == ""
    assert app.testAttribute(Qt.AA_DontUseNativeDialogs), "a file dialog opened now is a window the shield can see"
    sess.rec.stop()
    settle(300)
    assert not app.testAttribute(Qt.AA_DontUseNativeDialogs), "back as it was"


def test_windows_that_windows_will_not_hide_are_said_once_on_the_bar():
    shield = Shield()
    refuse = lambda hwnd: (shield.hidden.append(hwnd), hwnd == int(sess.bar.winId()))[1]  # only the bar can be hidden (an old Windows)
    native = [0x7002]
    sess = _session(shield, native, protect=refuse)
    assert sess.start() == ""
    try:
        sess.shield_all()
        sess.shield_all()
        assert sess.bar.note.count("may show in the recording") == 1 and "not be kept out of the picture" in sess.bar.note
    finally:
        sess.rec.stop()
        settle(300)


def test_the_real_walk_of_the_programs_windows_is_refused_to_tests_and_a_made_up_protection_never_reaches_it():
    import capture
    import recordsession

    shield = Shield()
    s = recorder.RecordSettings(QRect(100, 100, 320, 200), fps=10, countdown=0)
    sess = recordsession.RecordSession(s, shield.protect, shield.unprotect, lambda r: noise_image(r.width(), r.height()), lambda: None, None,
                                       clock=lambda: 0.0, make_timers=False)
    assert sess._own_windows() == []
    with pytest.raises(Exception):
        capture.own_windows()  # (conftest refuses the real user32 in every test)
    sess.bar.close()


def test_a_bar_whose_native_window_is_made_again_is_kept_out_of_the_picture_again():
    shield = Shield()
    sess = _session(shield, [])
    assert sess.start() == ""
    try:
        first = int(sess.bar.winId())
        assert first in shield.hidden
        sess.bar.winId = lambda: first + 4096  # (Qt gave the bar a new native window)
        sess.shield_all()
        assert first + 4096 in shield.hidden and sess._bar_handle == first + 4096
    finally:
        del sess.bar.winId
        sess.rec.stop()
        settle(300)


def test_the_self_test_backdrop_refuses_to_run_outside_the_sandbox(capsys):
    import selftest

    assert selftest.backdrop() == 2 and "Sandbox" in capsys.readouterr().out


def test_the_gif_progress_box_is_open_before_the_first_picture_is_read_and_a_lack_of_memory_is_said_plainly(tmp_path, monkeypatch):
    out = str(tmp_path / "m.gif")
    ctl, _ = make_ctl(tmp_path, save_to=out)
    cid = clip_of(ctl, seconds=1.6)
    order = []
    real_progress = ctl._progress
    monkeypatch.setattr(ctl, "_progress", lambda parent, text: (order.append("box"), real_progress(parent, text))[1])
    real_iter = appmod.clips.iter_frames_between

    def watching(*a, **k):
        order.append("read")
        yield from real_iter(*a, **k)

    monkeypatch.setattr(appmod.clips, "iter_frames_between", watching)
    dlg = appmod.recorddialogs.GifDialog(ctl, cid)
    dlg.end.setValue(10)
    dlg.make()
    assert order[:2] == ["box", "read"] and "Saved" in dlg.message
    os.remove(out)

    def boom(*a, **k):
        raise MemoryError()

    monkeypatch.setattr(appmod.export, "write_gif", boom)
    dlg.make()
    assert "more memory" in dlg.message and "shorter stretch" in dlg.message and not os.path.exists(out)
    dlg.close()

