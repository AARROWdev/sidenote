"""Screen recording: a region of the screen to an MP4 file (and sound, if asked for THIS recording).

The parts, each small and testable with made-up input:
  * `Recorder` runs one recording: a countdown, then a frame every 1/fps second (the screen is grabbed on the screen's own thread), a
    sound block every 50 ms, a true Pause (nothing is grabbed, written or kept while paused; the time paused is cut out of the file), and
    Stop. Frames and sound go to one writer thread; the file is written through export.ClipWriter, which seals every frame.
  * What is recorded is shown at all times: `RecordBar` (a red dot, the time, what is being recorded, Pause, Stop) stays on top, kept out of
    the picture. Sidenote's own windows are kept out of the picture too.
  * Sound is OFF unless ticked for this one recording; a source is opened when it starts and closed when it ends. Nothing listens at any
    other time.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QCoreApplication, QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

import capture
import export
import liveeffects
import store
import safetext

TICKS = 10_000_000
FPS_CHOICES = (10, 15, 20, 30)
COUNTDOWN_CHOICES = (0, 3, 5)
MAX_SECONDS = 30 * 60  # a recording that is forgotten ends by itself, and so does one that is left paused (counted on the wall clock)
MIN_FREE_TO_START = 300 * 1024 * 1024  # a recording does not start on a drive with less free space than this ...
MIN_FREE_TO_GO_ON = 100 * 1024 * 1024  # ... and one that finds less than this stops, keeping what it has
FREE_CHECK_EVERY = 5.0  # seconds
SAVE_WAIT_LIMIT = 600.0  # the longest stop() waits for the file to be finished (the window keeps repainting meanwhile)
AUDIO_EVERY_MS = 50
QUEUE_FRAMES = 8
CAMERA_MAX = (1920, 1080)  # the biggest picture of a recording of the camera (a bigger camera picture is made smaller, keeping its shape)
CAMERA_FIRST_PICTURE_WAIT = 10.0  # seconds a camera has to give its first picture before the recording ends


def camera_size(width: int, height: int) -> Tuple[int, int]:
    """The size a camera's pictures are recorded at: its own, made smaller (keeping its shape) to fit CAMERA_MAX, with an even width and height as the
    encoder needs. Raises OSError with a sentence when the camera does not say."""
    if width < 1 or height < 1:
        raise OSError("The camera did not say how big its pictures are.")
    scale = min(1.0, CAMERA_MAX[0] / width, CAMERA_MAX[1] / height)
    w, h = max(2, round(width * scale)), max(2, round(height * scale))
    return w - w % 2, h - h % 2


class RecordSettings:
    """What one recording is: the area (physical pixels of the desktop), speed, pointer, areas to hide (inside the area, from its top left),
    sound (each OFF unless asked for), countdown and title."""

    def __init__(self, region: QRect, fps: int = 15, pointer: bool = True, hide=(), mic: bool = False, system: bool = False, countdown: int = 3,
                 title: str = "", halo: bool = False, ripple: bool = False, camera: Optional[int] = None, camera_corner: str = "br",
                 camera_size: str = "medium", ink: bool = False, ink_fade: float = 6.0, camera_id: str = "", camera_name: str = "", kind: str = "screen"):
        self.kind = kind if kind in ("screen", "camera") else "screen"  # "camera": the pictures ARE the camera's (no screen: nothing to point at, cover or draw on)
        if self.kind == "camera":
            pointer, hide, halo, ripple, ink = False, (), False, False, False
        self.halo, self.ripple = bool(halo), bool(ripple)  # a disc round the pointer, a ring where a button was pressed
        self.camera = camera if isinstance(camera, int) and not isinstance(camera, bool) and camera >= 0 else None  # the number of the camera, OFF unless chosen now
        self.camera_id = str(camera_id or "") if self.camera is not None else ""  # the camera's own identity: it is found again by this, wherever it is in the list
        self.camera_name = str(camera_name or "")[:120] if self.camera is not None else ""
        self.camera_corner = camera_corner if camera_corner in liveeffects.PIP_CORNERS else "br"
        self.camera_size = camera_size if camera_size in liveeffects.PIP_SIZES else "medium"
        self.ink = bool(ink)  # marks can be drawn with the pen while recording
        self.ink_fade = ink_fade if ink_fade in liveeffects.INK_FADE_CHOICES else 6.0
        self.region = QRect(region)
        self.fps = fps if fps in FPS_CHOICES else 15
        self.pointer = bool(pointer)
        self.hide = export.clean_hide(hide)
        self.mic, self.system = bool(mic), bool(system)
        self.countdown = countdown if countdown in COUNTDOWN_CHOICES else 3
        self.title = title


class _Writer(threading.Thread):
    """Writes frames and sound to the file, off the screen's thread. Holds one frame back so each is written with the time it was on screen."""

    def __init__(self, clip: "export.ClipWriter", fps: int):
        super().__init__(daemon=True, name="sidenote-recorder")
        self.clip = clip
        self.fps = fps
        self.q: "queue.Queue" = queue.Queue(maxsize=QUEUE_FRAMES * 4)
        self.error: Optional[BaseException] = None  # the first thing that went wrong on the way (the recorder looks at it every beat)
        self.finished_ok = False  # the file was closed properly
        self.frames = 0
        self.start()

    def run(self):
        held = None  # (image, time)
        while True:
            item = self.q.get()
            kind = item[0]
            if kind == "quit":  # nothing to keep: the caller throws the file away
                return
            if kind == "end":  # with the time the recording ended: the last picture is written, then the file is closed, here, by the one thread that writes it
                try:
                    if held is not None and self.error is None:
                        self.clip.add(held[0], held[1], max(TICKS // self.fps, item[1] - held[1]))
                        self.frames += 1
                except BaseException as e:
                    self.error = self.error or e
                try:
                    self.clip.finish()  # (also after an error: what was written is closed properly when Windows can still do that)
                    self.finished_ok = True
                except BaseException as e:
                    self.error = self.error or e
                return
            if self.error is not None:
                continue
            try:
                if kind == "f":
                    _k, img, t = item
                    if held is not None:
                        self.clip.add(held[0], held[1], max(1, t - held[1]))
                        self.frames += 1
                    held = (img, t)
                elif kind == "a":
                    _k, pcm, t, dur = item
                    self.clip.add_audio(pcm, t, dur)
            except BaseException as e:
                self.error = e


class Recorder(QObject):
    """One recording. `finished(clip_id, note)` is emitted when it is over and the file is closed ("" as the id when nothing was kept)."""

    finished = Signal(str, str)
    state_changed = Signal(str)  # countdown, recording, paused, stopping, done
    ticked = Signal(float)  # seconds recorded so far

    def __init__(self, settings: RecordSettings, grab_rect: Callable = capture.grab_rect, cursor: Callable = capture.cursor_image,
                 audio_factory: Optional[Callable] = None, clock: Callable[[], float] = time.monotonic, make_timers: bool = True,
                 pointer: Callable = capture.pointer_position, buttons: Optional[Callable] = None, camera_factory: Optional[Callable] = None,
                 ink: Optional["liveeffects.Ink"] = None, disk_free: Callable = store.free_bytes,
                 follow: Optional[Callable[[], Optional[QRect]]] = None):
        super().__init__()
        self.s = settings
        # `follow` (a recording of one window): asked once a beat where the recorded area is now. It gives a rectangle (only its top left is used: the
        # picture keeps its size), None when the window is gone, or an empty rectangle when it is minimized; either of those ends the recording.
        self.follow = follow
        self.region = QRect(settings.region)  # where the area is now (it moves with the window when `follow` is given)
        self._off_noted = False
        self._pictures_started = False  # (a recording of the camera: its time starts with the first picture, not with the camera warming up)
        self._camera_opened = 0.0  # when the camera was last opened (a pause gives it back; Go on opens it again)
        self._grab_noted = False
        self._disk_free = disk_free
        self._last_free_check = 0.0
        self.lost: List[str] = []  # the sound inputs that dropped out on the way ("mic", "system")
        self._grab, self._cursor = grab_rect, cursor
        self._pointer, self._buttons = pointer, buttons
        self._audio_factory = audio_factory
        self._camera_factory = camera_factory  # (None: the real camera, opened only for a recording that asked for it)
        self.camera = None  # the open camera (webcam.Camera or a made-up one)
        self.effects = liveeffects.PointerEffects(settings.halo, settings.ripple)
        self.ink = ink if ink is not None else (liveeffects.Ink(settings.ink_fade) if settings.ink else None)
        self._clock = clock
        self.state = "idle"
        self.clip_id = ""
        self.sources: List = []  # the open sound inputs
        self.note = ""
        self.fail_note = ""  # why a recording that was being started could not be
        self.dropped = 0
        self.frames_taken = 0
        self._t0 = 0.0
        self._paused_total = 0.0
        self._pause_at = 0.0
        self._audio_samples = 0  # sound written so far, in frames of 48000 Hz
        self._last_audio = 0.0
        self._writer: Optional[_Writer] = None
        self._clip: Optional["export.ClipWriter"] = None
        self._remaining = 0
        self._size = (0, 0)
        self.timer = QTimer(self) if make_timers else None
        if self.timer is not None:
            self.timer.setTimerType(Qt.PreciseTimer)
            self.timer.timeout.connect(self.tick)
        self._countdown_timer = QTimer(self) if make_timers else None
        if self._countdown_timer is not None:
            self._countdown_timer.setInterval(1000)
            self._countdown_timer.timeout.connect(self._count)

    # ---- time ----
    def elapsed(self) -> float:
        """Seconds recorded: the time since the start, less the time paused. (A camera recording has none until its first picture: its time starts there.)"""
        if self.s.kind == "camera" and not self._pictures_started:
            return 0.0
        if self.state == "paused":
            return self._pause_at - self._t0 - self._paused_total
        return self._clock() - self._t0 - self._paused_total

    @property
    def remaining(self) -> int:
        return self._remaining

    # ---- starting ----
    def begin(self):
        """Opens the file and the sound inputs now (so a failure is known before anything starts), then counts down and records."""
        if self.state != "idle":
            return
        if self.s.kind == "camera" and self.s.camera is None:
            raise OSError("No camera was chosen.")
        if self._disk_free() < MIN_FREE_TO_START:
            raise OSError("There is not enough free space on the drive the recordings go to (at least 300 MB are needed). Free some space first.")
        self.clip_id = store.new_clip_id()
        if self.s.kind == "screen":  # (a recording of the camera opens its file when the camera is open: that is when the size of its pictures is known)
            r = self.s.region
            self._open_file(max(2, r.width()), max(2, r.height()))
        self._remaining = self.s.countdown
        if self._remaining > 0:
            self._set("countdown")
            if self._countdown_timer is not None:
                self._countdown_timer.start()
        else:
            self._go()

    def _open_file(self, w: int, h: int):
        """Opens the video file and the thread that writes it (only the file: the microphone, the computer's sound and the camera are opened when the
        recording really starts)."""
        folder = store.clip_path(self.clip_id)
        try:
            self._clip = export.ClipWriter(store.clip_video(self.clip_id), w, h, self.s.fps, audio=bool(self.s.mic or self.s.system), hide=self.s.hide, clip_id=self.clip_id)
            self._size = (self._clip.width, self._clip.height)
        except BaseException:
            if self._clip is not None:
                try:
                    self._clip.abort()  # (the file was opened before the sound: it is closed again, and its encoder released)
                except Exception:
                    pass
            self._cleanup(folder)
            raise
        self._writer = _Writer(self._clip, self.s.fps)

    def _open_sound(self):
        if not (self.s.mic or self.s.system):
            return
        factory = self._audio_factory
        if factory is None:
            import wasapi

            factory = wasapi.AudioSource
        try:
            if self.s.mic:
                self.sources.append(factory("mic"))
            if self.s.system:
                self.sources.append(factory("system"))
        except BaseException:
            self._close_sound()
            raise

    def camera_releasing(self) -> bool:
        """Whether a camera that did not answer when it was stopped (by this recording or an earlier one) is still not given back: the bar says so instead of
        'camera off', and no camera is opened on top of it."""
        import webcam

        return bool(webcam.unreleased())

    def _open_camera(self):
        if self.s.camera is None:
            return
        if self.camera_releasing():
            raise OSError("Windows has not given the camera back yet")
        factory = self._camera_factory
        if factory is None:
            import webcam

            big = {"max_width": CAMERA_MAX[0], "keep_every": 1.0 / self.s.fps} if self.s.kind == "camera" else {}  # (the whole picture, as often as the video needs)
            factory = lambda i: webcam.open_camera(i, self.s.camera_id, self.s.camera_name, **big)
        self.camera = factory(self.s.camera)
        self._camera_opened = self._clock()  # (the wait for a picture is counted from here, every time the camera is opened: after a pause too)

    def _close_camera(self):
        cam, self.camera = self.camera, None
        if cam is not None:
            try:
                done = cam.close()
            except Exception:
                done = True
            if done is False:  # it is stuck in a read and was shut down from outside; it is not 'off' until it says so
                import webcam

                webcam.hold(cam)
                self.note = (self.note + " " if self.note else "") + "The camera did not answer when it was asked to stop; it is given back as soon as it does."

    def _close_sound(self):
        while self.sources:
            try:
                self.sources.pop().close()
            except Exception:
                pass

    def _count(self):
        self._remaining -= 1
        if self._remaining <= 0:
            if self._countdown_timer is not None:
                self._countdown_timer.stop()
            self._go()
        else:
            self.state_changed.emit("countdown")

    def _go(self):
        try:  # nothing listens or looks before this moment: the inputs open now, after any count-down
            self._open_sound()
            self._open_camera()
            if self.s.kind == "camera":
                size = getattr(self.camera, "size", None) or (0, 0)
                self._open_file(*camera_size(*size))
        except BaseException as e:
            self._close_sound()
            self._close_camera()
            self.fail_note = str(e) or type(e).__name__
            self._abandon(f"The recording could not start: {self.fail_note}")
            return
        self._t0 = self._clock()
        self._last_audio = self._t0
        self._set("recording")
        if self.timer is not None:
            self.timer.setInterval(max(5, int(1000 / self.s.fps)))
            self.timer.start()
        self.tick()  # the first picture is the screen as it is at the start

    def _set(self, state: str):
        self.state = state
        self.state_changed.emit(state)

    # ---- one beat ----
    def tick(self):
        """A frame (when recording) and the sound that has come in. Called by the timer; tests call it themselves."""
        if self.state not in ("recording", "paused"):
            return
        now = self._clock()
        if self._writer is not None and self._writer.error is not None:  # the file cannot be written (the disk is full ...): said at once, what there is is kept
            self.note = (self.note + " " if self.note else "") + f"The recording stopped because the file could not be written ({self._writer.error}). What was recorded before is kept when Windows can still close the file."
            self.stop()
            return
        if now - self._last_free_check >= FREE_CHECK_EVERY:
            self._last_free_check = now
            if self._disk_free() < MIN_FREE_TO_GO_ON:
                self.note = (self.note + " " if self.note else "") + "The recording stopped because the drive is nearly full."
                self.stop()
                return
        if self.state == "paused" and now - self._pause_at >= MAX_SECONDS:
            self.note = (self.note + " " if self.note else "") + f"The recording ended: it was paused for {MAX_SECONDS // 60} minutes."
            self.stop()
            return
        self._take_sound(now)
        if self.state == "recording":
            self._take_frame(now)
            if self.state != "recording":  # (a picture can end the recording: the window is gone)
                return
            self.ticked.emit(self.elapsed())
            if self.elapsed() >= MAX_SECONDS:
                self.note = f"The recording stopped by itself after {MAX_SECONDS // 60} minutes."
                self.stop()

    def _follow_area(self) -> bool:
        """Moves the recorded area to where the window is now (the same size). False, with the recording ended and a sentence said, when the window is
        closed or minimized."""
        if self.follow is None:
            return True
        try:
            got = self.follow()
        except Exception:
            got = None
        if got is None or got.isNull():
            self.note = (self.note + " " if self.note else "") + ("The window was closed, so the recording stopped." if got is None else "The window was minimized, so the recording stopped.")
            self.stop()
            return False
        self.region = QRect(got.topLeft(), self.region.size())
        return True

    def _take_frame(self, now: float):
        img = self._camera_picture(now) if self.s.kind == "camera" else self._screen_picture(now)
        if img is None:
            return
        t = int((now - self._t0 - self._paused_total) * TICKS)
        if self._writer.q.qsize() >= QUEUE_FRAMES:  # the disk is behind: this picture is dropped rather than held
            self.dropped += 1
            return
        self._writer.q.put(("f", img, t))
        self.frames_taken += 1

    def _screen_picture(self, now: float) -> Optional[QImage]:
        """The area as it is now (where the window is, when one is followed), with the pointer and the effects drawn on it; None when there is none to take."""
        if not self._follow_area():
            return None
        try:
            img = self._grab(self.region).convertToFormat(QImage.Format_RGB32)
        except Exception as e:  # the screen went away, or a window moved off it: the recording goes on with the next beat
            if self.follow is not None:  # (a window whose middle is off every screen is the same as one that hangs over an edge)
                self._note_window_off()
            elif not self._grab_noted:
                self._grab_noted = True
                self.note = (self.note + " " if self.note else "") + f"A picture of the screen could not be taken ({e}); the recording went on."
            return None
        if self.follow is not None and img.size() != self.region.size():  # a window that hangs over the edge of its screen: no stretched picture, the last whole one stays
            self._note_window_off()
            return None
        self._add_effects(img, now)
        return img

    def _note_window_off(self):
        if not self._off_noted:
            self._off_noted = True
            self.note = (self.note + " " if self.note else "") + "The window was partly off its screen for a while, so the picture stayed as it was until it was back."

    def _camera_picture(self, now: float) -> Optional[QImage]:
        """The camera's newest picture at the size of the video; None when it has none yet. A camera that has gone away, or that gives no picture at
        all, ends the recording (with a sentence), keeping what there is."""
        cam = self.camera
        if cam is None:  # (paused: the camera is given back)
            return None
        if not getattr(cam, "alive", True):
            self.note = (self.note + " " if self.note else "") + f"The camera stopped ({getattr(cam, 'error', '') or 'no reason given'}), so the recording stopped."
            self.stop()
            return None
        pic = cam.latest()
        if pic is None:
            if now - self._camera_opened >= CAMERA_FIRST_PICTURE_WAIT:  # (from when it was opened: not from the start, which a pause is part of; and again after Go on)
                self.note = (self.note + " " if self.note else "") + "The camera did not give any picture, so the recording stopped."
                self.stop()
            return None
        if not self._pictures_started:  # the time starts with the first picture (a pause before it is no part of the recording)
            self._pictures_started = True
            self._t0 = self._last_audio = now
            self._paused_total = 0.0
        img = pic.convertToFormat(QImage.Format_RGB32)
        if (img.width(), img.height()) != self._size:
            img = img.scaled(self._size[0], self._size[1], Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return img

    def _add_effects(self, img: QImage, now: float):
        """Everything drawn over the screen, in this order: the ring of a click and the halo, the marks drawn live, the pointer, the camera's
        picture. (The covers are painted over all of it afterwards, by the writer's gate.)"""
        origin = self.region.topLeft()
        t = now - self._t0 - self._paused_total
        if self.s.halo or self.s.ripple:
            try:
                pos = self._pointer()
                buttons = (self._buttons or liveeffects.mouse_buttons)()
            except Exception:
                pos, buttons = None, 0
            self.effects.feed(t, pos, buttons)
            self.effects.paint(img, origin, t, pos)
        if self.ink is not None and self.ink.marks:
            p = QPainter(img)
            self.ink.paint(p, origin, now)
            p.end()
        if self.s.pointer:
            self._draw_pointer(img)
        self._draw_camera(img)

    def _draw_pointer(self, img: QImage):
        try:
            got = self._cursor()
        except Exception:
            return
        if got is None:
            return
        cur, pos = got
        p = QPainter(img)
        p.drawImage(pos - self.region.topLeft(), cur)
        p.end()

    def _draw_camera(self, img: QImage):
        cam = self.camera
        if cam is None:
            return
        if not getattr(cam, "alive", True):  # the camera went away: its picture is dropped, the recording goes on
            self.note = (self.note + " " if self.note else "") + f"The camera stopped ({getattr(cam, 'error', '') or 'no reason given'}); the recording went on without its picture."
            self._close_camera()
            return
        pic = cam.latest()
        if pic is not None:
            liveeffects.draw_pip(img, pic, self.s.camera_corner, self.s.camera_size)

    def _take_sound(self, now: float):
        if not self.sources or now - self._last_audio < AUDIO_EVERY_MS / 1000 or (self.s.kind == "camera" and not self._pictures_started):
            return
        self._last_audio = now
        import wasapi

        blocks = []
        for src in list(self.sources):  # (a copy: one that dropped out is taken from the list, and the others are still read on this beat)
            try:
                blocks.append(src.read())
            except Exception as e:
                self.note = f"The sound stopped ({e}); the recording went on without it."
                self.lost.append(getattr(src, "kind", "sound"))
                self.sources.remove(src)
                try:
                    src.close()
                except Exception:
                    pass
        if self.state == "paused":
            return  # (what came in while paused is read and let go, so nothing old is there on resume)
        pcm = b""
        for b in blocks:
            pcm = wasapi.mix(pcm, b) if pcm else b
        elapsed_frames = int((now - self._t0 - self._paused_total) * wasapi.RATE)
        want = elapsed_frames - self._audio_samples  # the sound runs on the clock: silence fills what a source did not deliver
        have = len(pcm) // 4
        if have < want:
            pcm += wasapi.silence(want - have)
        elif have > want + wasapi.RATE // 10:  # far ahead of the clock: the oldest is dropped, the newest kept (a source's clock runs fast)
            pcm = pcm[len(pcm) - max(0, want) * 4:]
        if pcm and not self._writer.q.full():
            n = len(pcm) // 4
            t = int(self._audio_samples * TICKS / wasapi.RATE)
            self._writer.q.put(("a", pcm[: n * 4], t, int(n * TICKS / wasapi.RATE)))
            self._audio_samples += n

    # ---- pause and stop ----
    def pause(self):
        if self.state != "recording":
            return
        self._pause_at = self._clock()
        self._close_sound()  # (the microphone, the computer's sound and the camera are given back while paused: Windows' lights go out; they open again on resume)
        self._close_camera()
        self._set("paused")  # (nothing is grabbed or listened to from here)

    def resume(self):
        if self.state != "paused":
            return
        self._paused_total += self._clock() - self._pause_at
        try:
            self._open_sound()
            back = {getattr(s, "kind", None) for s in self.sources}
            self.lost = [k for k in self.lost if k not in back]  # (an input that dropped out and was opened again by Go on is no longer lost)
        except Exception as e:
            self.note = (self.note + " " if self.note else "") + f"The sound could not be opened again ({e}); the recording went on without it."
            self.lost += [k for k, on in (("mic", self.s.mic), ("system", self.s.system)) if on and k not in self.lost]
        self._last_audio = self._clock()
        if self.s.camera is not None:
            try:
                self._open_camera()
            except Exception as e:
                if self.s.kind == "camera":  # the camera IS the recording: without it there is nothing to go on with
                    self.note = (self.note + " " if self.note else "") + f"The camera could not be opened again ({e}), so the recording stopped."
                    self._set("recording")
                    self.stop()
                    return
                self.note = (self.note + " " if self.note else "") + f"The camera could not be opened again ({e}); the recording went on without its picture."
        self._set("recording")

    def toggle_pause(self):
        self.resume() if self.state == "paused" else self.pause()

    def stop(self):
        """Ends the recording: no more pictures or sound are taken, the file is closed, the description is saved. Emits `finished`."""
        if self.state in ("done", "stopping", "idle"):
            return
        was = self.state
        if self._countdown_timer is not None:
            self._countdown_timer.stop()
        if self.timer is not None:
            self.timer.stop()
        if was == "countdown":
            self._abandon("Canceled before it started.")
            return
        end_t = int(self.elapsed() * TICKS)  # (taken before the state changes: a recording stopped while paused ends where Pause was pressed)
        self._set("stopping")
        QCoreApplication.processEvents()  # (the window shows 'stopping' before anything that can wait is done)
        self._close_sound()  # every input is closed before the file is: nothing is listening from here on
        self._close_camera()
        w = self._writer
        w.q.put(("end", end_t))
        deadline = time.monotonic() + SAVE_WAIT_LIMIT
        while w.is_alive() and time.monotonic() < deadline:  # (the window keeps repainting while the file is being finished)
            w.join(0.05)
            QCoreApplication.processEvents()
        folder = store.clip_path(self.clip_id)
        note = self.note
        if w.is_alive():  # the disk did not answer: the file is left to the thread that has it (nothing else touches it)
            self._set("done")
            self.finished.emit("", "The recording could not be saved: the drive did not answer in time. The unfinished file is removed the next time Sidenote starts.")
            return
        try:
            if w.frames == 0:
                raise OSError("Nothing was recorded.")
            if not w.finished_ok:
                raise w.error or OSError("The recording could not be saved.")
            store.save_clip_meta(self.clip_id, {"title": self.s.title or time.strftime("Recording %Y-%m-%d %H:%M"), "created": time.time(),
                                                "width": self._size[0], "height": self._size[1], "fps": self.s.fps, "duration": end_t,
                                                "frames": w.frames, "hide": [[r.x(), r.y(), r.width(), r.height()] for r in self.s.hide],
                                                "audio": bool(self.s.mic or self.s.system), "mic": self.s.mic, "system": self.s.system,
                                                "camera": self.s.camera is not None})
            if self.dropped:
                note = (note + " " if note else "") + f"{self.dropped} picture(s) were skipped because the disk was behind."
            self._set("done")
            self.finished.emit(self.clip_id, note)
        except BaseException as e:
            try:
                self._clip.abort()
            except Exception:
                pass
            self._cleanup(folder)
            self._set("done")
            self.finished.emit("", (note + " " if note else "") + (str(e) or type(e).__name__))

    def _abandon(self, why: str):
        self._close_sound()
        self._close_camera()
        try:
            self._writer.q.put(("quit",))
            self._writer.join(timeout=10)
        except Exception:
            pass
        try:
            self._clip.abort()
        except Exception:
            pass
        self._cleanup(store.clip_path(self.clip_id))
        self._set("done")
        self.finished.emit("", why)

    def _cleanup(self, folder: str):
        try:
            store.delete_clip(self.clip_id)
        except Exception:
            pass


class RecordBar(QWidget):
    """The indicator: always on top, out of the picture, never absent while a recording runs. A red dot that blinks, the time, what is being
    recorded (sound included), Pause and Stop."""

    draw_toggled = Signal(bool)  # the Draw button: marks can be drawn on the screen now / not any more

    def __init__(self, recorder: Recorder):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.rec = recorder
        self.setStyleSheet("QWidget{background:#1f242c;color:#e6e8ec;} QPushButton{padding:4px 12px;}")
        lay = QHBoxLayout(self)
        self.dot = QLabel(safetext.plain("●"))
        self.label = QLabel(safetext.plain(""))
        self.label.setTextFormat(Qt.PlainText)  # (the camera's name comes from the computer: it is words, never a tag)
        self.pause = QPushButton("Pause")
        self.stop = QPushButton("Stop")
        self.draw = QPushButton("Draw")
        self.draw.setCheckable(True)
        self.draw.toggled.connect(self.draw_toggled.emit)
        self.pause.clicked.connect(recorder.toggle_pause)
        self.stop.clicked.connect(recorder.stop)
        for w in (self.dot, self.label, self.draw, self.pause, self.stop):
            lay.addWidget(w)
        self.draw.setVisible(bool(recorder.s.ink))
        self.note = ""
        self._blink = False
        recorder.state_changed.connect(lambda _s: self.refresh())
        recorder.ticked.connect(lambda _t: self.refresh())
        self.beat = QTimer(self)
        self.beat.setInterval(500)
        self.beat.timeout.connect(self._blinked)
        self.beat.start()
        self.refresh()

    def _what(self) -> str:
        """What is on, from what is really open: a source that dropped out says LOST, one not open yet (the count-down) or given back (paused) says so."""
        r = self.rec
        bits = []
        for kind, asked, name in (("mic", r.s.mic, "microphone"), ("system", r.s.system, "computer sound")):
            if not asked:
                continue
            if kind in r.lost:
                bits.append(f"{name} LOST")
            elif any(getattr(s, "kind", None) == kind for s in r.sources):
                bits.append(f"{name} ON")
            elif r.state == "countdown":
                bits.append(f"{name} starts with the recording")
            else:
                bits.append(f"{name} off")
        text = (" · " + ", ".join(bits)) if bits else " · no sound"
        if r.s.camera is not None:
            if r.camera is not None:
                text += " · camera ON" + (f" ({r.s.camera_name})" if r.s.camera_name else "")
            elif r.state == "countdown":
                text += " · camera starts with the recording"
            elif r.camera_releasing():
                text += " · camera being released…"
            else:
                text += " · camera off"
        return text

    def refresh(self):
        s = self.rec.state
        if s == "countdown":
            self.label.setText(safetext.plain(f"Recording starts in {self.rec.remaining}…" + self._what()))
            self.pause.setEnabled(False)
        else:
            secs = int(self.rec.elapsed()) if s in ("recording", "paused") else 0
            word = {"recording": "RECORDING", "paused": "PAUSED", "stopping": "saving…", "done": "done"}.get(s, s)
            self.label.setText(safetext.plain(f"{word} {secs // 60}:{secs % 60:02d}" + self._what() + self.note))
            self.pause.setEnabled(s in ("recording", "paused"))
            self.pause.setText("Go on" if s == "paused" else "Pause")
            self.draw.setEnabled(s == "recording")
        color = "#ffb020" if s == "paused" else "#ff3b30"
        self.dot.setStyleSheet(f"color:{color if (self._blink or s != 'recording') else '#5a1a16'};font-size:16px;")

    def _blinked(self):
        self._blink = not self._blink
        self.refresh()

    def place_near(self, area: QRect):
        for r, ratio in capture.screens_logical():
            if capture.physical_rect(r, ratio).contains(area.center()):
                self.adjustSize()
                self.move(r.x() + (r.width() - self.width()) // 2, r.y() + 8)
                return
        self.adjustSize()
