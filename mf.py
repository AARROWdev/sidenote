"""Video files through Windows' own Media Foundation (on every Windows 10; offline; no extra package): an MP4 writer (H.264 video, AAC
audio) and a reader that gives the frames and sound back. Everything is called by hand through ctypes over com.py, which counts and
releases every object, so a run (and a failed run) leaves nothing behind.

Qt's own multimedia module is not used: it pulls in the network module, which Sidenote keeps out of the program.

Frames go in and come out as bytes of 32-bit pixels, blue-green-red-unused, the top row first. Times are in 100-nanosecond units
(Media Foundation's own). Sound is 16-bit stereo at 48000 Hz.

This module only encodes and decodes. Nothing may call the writer except export.py (test_writers checks it): every frame it is given
has been through the redaction gate there.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
from ctypes import POINTER, byref, c_int, c_int32, c_int64, c_uint32, c_void_p, wintypes
from typing import Optional, Tuple

import com

MF_VERSION = 0x00020070  # MF_SDK_VERSION << 16 | MF_API_VERSION (Windows 7 and later)
TICKS = 10_000_000  # 100 ns units per second
AUDIO_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_BYTES_PER_FRAME = 4  # 16-bit stereo
FIRST_VIDEO, FIRST_AUDIO, MEDIA_SOURCE = 0xFFFFFFFC, 0xFFFFFFFD, 0xFFFFFFFF
FLAG_END_OF_STREAM = 0x2
IID_2D_BUFFER = "{7DC9D5F9-9ED9-44EC-9BBF-0600BB589FBB}"  # IMF2DBuffer: Lock2D 3 (first row, pitch), Unlock2D 4


class MediaError(OSError):
    """A video or audio file could not be written or read (the message says why in words)."""


def _g(text: str):
    return com.guid(text)


# Media Foundation's own names
MF_MT_MAJOR_TYPE = _g("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
MF_MT_SUBTYPE = _g("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
MF_MT_AVG_BITRATE = _g("20332624-fb0d-4d9e-bd0d-cbf6786c102e")
MF_MT_INTERLACE_MODE = _g("e2724bb8-e676-4806-b4b2-a8d6efb44ccd")
MF_MT_FRAME_SIZE = _g("1652c33d-d6b2-4012-b834-72030849a37d")
MF_MT_FRAME_RATE = _g("c459a2e8-3d2c-4e44-b132-fee5156c7bb0")
MF_MT_PIXEL_ASPECT_RATIO = _g("c6376a1e-8d0a-4027-be45-6d9a0ad39bb6")
MF_MT_DEFAULT_STRIDE = _g("644b4e48-1e02-4516-b0eb-c01ca9d49ac6")
MF_MT_ALL_SAMPLES_INDEPENDENT = _g("c9173739-5e56-461c-b713-46fb995cb95f")
MF_MT_AUDIO_NUM_CHANNELS = _g("37e48bf5-645e-4c5b-89de-ada9e29b696a")
MF_MT_AUDIO_SAMPLES_PER_SECOND = _g("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
MF_MT_AUDIO_BITS_PER_SAMPLE = _g("f2deb57f-40fa-4764-aa33-ed4f2d1ff669")
MF_MT_AUDIO_BLOCK_ALIGNMENT = _g("322de230-9eeb-43bd-ab7a-ff412251541d")
MF_MT_AUDIO_AVG_BYTES_PER_SECOND = _g("1aab75c8-cfef-451c-ab95-ac034b8e1731")
MF_MT_AAC_PAYLOAD_TYPE = _g("bfbabe79-7434-4d1c-94f0-72a3b9e17188")
MF_MT_AAC_AUDIO_PROFILE_LEVEL_INDICATION = _g("7632f0e6-9538-4d61-acda-ea29c8c14456")
MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS = _g("a634a91c-822b-41b9-a494-4de4643612b0")
MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING = _g("fb394f3d-ccf1-42ee-bbb3-f9b845d5681d")
MF_PD_DURATION = _g("6c990d33-bb8e-477a-8598-0d5d96fcd88a")
MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE = _g("c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3")
MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID = _g("8ac3587a-4ae7-42d8-99e0-0a6013eef90f")
MF_DEVSOURCE_ATTRIBUTE_FRIENDLY_NAME = _g("60d0e559-52f8-4fa2-bbce-acdb34a8ec01")
MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK = _g("58f0aad8-22bf-4f8a-bb3d-d2c4978c6e2f")  # the camera's own identity (its device path)
IID_IMFMediaSource = _g("279a808d-aec7-40c8-9c6b-a6b492c78a66")
MFMediaType_Video = _g("73646976-0000-0010-8000-00AA00389B71")
MFMediaType_Audio = _g("73647561-0000-0010-8000-00AA00389B71")
MFVideoFormat_H264 = _g("34363248-0000-0010-8000-00AA00389B71")
MFVideoFormat_RGB32 = _g("00000016-0000-0010-8000-00AA00389B71")
MFAudioFormat_AAC = _g("00001610-0000-0010-8000-00AA00389B71")
MFAudioFormat_PCM = _g("00000001-0000-0010-8000-00AA00389B71")
GUID_NULL = com.GUID()


class _PropVariant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("value", c_int64), ("extra", c_int64)]


VT_I8, VT_UI8 = 20, 21

_lock = threading.Lock()
_users = 0
_dlls: dict = {}


def available() -> bool:
    """Whether this Windows has Media Foundation at all (it has, on every Windows 10; the H.264 encoder may still be missing on an "N" edition)."""
    if sys.platform != "win32":
        return False
    try:
        _load()
        return True
    except OSError:
        return False


def _load():
    if not _dlls:
        plat, rw = ctypes.WinDLL("mfplat"), ctypes.WinDLL("mfreadwrite")
        plat.MFStartup.argtypes = [c_uint32, c_uint32]
        plat.MFStartup.restype = c_int
        plat.MFShutdown.restype = c_int
        plat.MFCreateMediaType.argtypes = [POINTER(c_void_p)]
        plat.MFCreateMediaType.restype = c_int
        plat.MFCreateAttributes.argtypes = [POINTER(c_void_p), c_uint32]
        plat.MFCreateAttributes.restype = c_int
        plat.MFCreateSample.argtypes = [POINTER(c_void_p)]
        plat.MFCreateSample.restype = c_int
        plat.MFCreateMemoryBuffer.argtypes = [c_uint32, POINTER(c_void_p)]
        plat.MFCreateMemoryBuffer.restype = c_int
        rw.MFCreateSinkWriterFromURL.argtypes = [wintypes.LPCWSTR, c_void_p, c_void_p, POINTER(c_void_p)]
        rw.MFCreateSinkWriterFromURL.restype = c_int
        rw.MFCreateSourceReaderFromURL.argtypes = [wintypes.LPCWSTR, c_void_p, POINTER(c_void_p)]
        rw.MFCreateSourceReaderFromURL.restype = c_int
        rw.MFCreateSourceReaderFromMediaSource.argtypes = [c_void_p, c_void_p, POINTER(c_void_p)]
        rw.MFCreateSourceReaderFromMediaSource.restype = c_int
        _dlls["plat"], _dlls["rw"] = plat, rw
    return _dlls["plat"], _dlls["rw"]


def _acquire():
    """Media Foundation started once for the whole program, counted: each writer or reader holds one count until it is closed."""
    global _users
    plat, _rw = _load()
    com.ensure_apartment()
    with _lock:
        if _users == 0:
            com.check(plat.MFStartup(MF_VERSION, 0), "MFStartup")
        _users += 1


def _release():
    global _users
    plat, _rw = _load()
    with _lock:
        _users -= 1
        if _users == 0:
            plat.MFShutdown()


def users() -> int:
    return _users


# ---- the places of the methods in each interface's table (from Windows' own headers; a wrong number calls another method) ----
# IMFAttributes (3..32): GetUINT32 7, GetUINT64 8, SetUINT32 21, SetUINT64 22, SetGUID 24.
# IMFMediaType adds 33..37. IMFSample adds, after the attributes: GetSampleDuration 37, SetSampleTime 36, SetSampleDuration 38,
# ConvertToContiguousBuffer 41, AddBuffer 42. IMFMediaBuffer: Lock 3, Unlock 4, SetCurrentLength 6.
# IMFSinkWriter: AddStream 3, SetInputMediaType 4, BeginWriting 5, WriteSample 6, Finalize 11.
# IMFSourceReader: GetNativeMediaType 5, GetCurrentMediaType 6, SetCurrentMediaType 7, SetCurrentPosition 8, ReadSample 9, GetPresentationAttribute 12.
M_GET_U32, M_GET_U64, M_SET_U32, M_SET_U64, M_SET_GUID = 7, 8, 21, 22, 24
S_GET_DURATION, S_SET_TIME, S_SET_DURATION, S_JOIN, S_ADD_BUFFER = 37, 36, 38, 41, 42


def _set_u32(o: com.Obj, key, v: int):
    o.call_ok(M_SET_U32, [POINTER(com.GUID), c_uint32], byref(key), c_uint32(v & 0xFFFFFFFF), what="SetUINT32")


def _set_u64(o: com.Obj, key, v: int):
    o.call_ok(M_SET_U64, [POINTER(com.GUID), ctypes.c_uint64], byref(key), ctypes.c_uint64(v), what="SetUINT64")


def _set_guid(o: com.Obj, key, v):
    o.call_ok(M_SET_GUID, [POINTER(com.GUID), POINTER(com.GUID)], byref(key), byref(v), what="SetGUID")


def _get_u32(o: com.Obj, key) -> int:
    out = c_uint32()
    o.call_ok(M_GET_U32, [POINTER(com.GUID), POINTER(c_uint32)], byref(key), byref(out), what="GetUINT32")
    return out.value


def _get_u64(o: com.Obj, key) -> int:
    out = ctypes.c_uint64()
    o.call_ok(M_GET_U64, [POINTER(com.GUID), POINTER(ctypes.c_uint64)], byref(key), byref(out), what="GetUINT64")
    return out.value


def _pack(hi: int, lo: int) -> int:
    return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)


def _new_type(name: str) -> com.Obj:
    plat, _rw = _load()
    out = c_void_p()
    com.check(plat.MFCreateMediaType(byref(out)), "MFCreateMediaType")
    return com.Obj(out, name)


def _new_attributes(name: str = "IMFAttributes") -> com.Obj:
    plat, _rw = _load()
    out = c_void_p()
    com.check(plat.MFCreateAttributes(byref(out), 4), "MFCreateAttributes")
    return com.Obj(out, name)


def _video_type(subtype, width: int, height: int, fps: int, bitrate: int = 0, top_down: bool = False) -> com.Obj:
    t = _new_type("IMFMediaType video")
    try:
        _set_guid(t, MF_MT_MAJOR_TYPE, MFMediaType_Video)
        _set_guid(t, MF_MT_SUBTYPE, subtype)
        if bitrate:
            _set_u32(t, MF_MT_AVG_BITRATE, bitrate)
        _set_u32(t, MF_MT_INTERLACE_MODE, 2)  # progressive
        _set_u64(t, MF_MT_FRAME_SIZE, _pack(width, height))
        _set_u64(t, MF_MT_FRAME_RATE, _pack(fps, 1))
        _set_u64(t, MF_MT_PIXEL_ASPECT_RATIO, _pack(1, 1))
        if top_down:
            _set_u32(t, MF_MT_DEFAULT_STRIDE, width * 4)  # a positive stride says the first row in memory is the top one
            _set_u32(t, MF_MT_ALL_SAMPLES_INDEPENDENT, 1)
        return t
    except BaseException:
        t.release()
        raise


def _pcm_type() -> com.Obj:
    t = _new_type("IMFMediaType pcm")
    try:
        _set_guid(t, MF_MT_MAJOR_TYPE, MFMediaType_Audio)
        _set_guid(t, MF_MT_SUBTYPE, MFAudioFormat_PCM)
        _set_u32(t, MF_MT_AUDIO_NUM_CHANNELS, AUDIO_CHANNELS)
        _set_u32(t, MF_MT_AUDIO_SAMPLES_PER_SECOND, AUDIO_RATE)
        _set_u32(t, MF_MT_AUDIO_BITS_PER_SAMPLE, 16)
        _set_u32(t, MF_MT_AUDIO_BLOCK_ALIGNMENT, AUDIO_BYTES_PER_FRAME)
        _set_u32(t, MF_MT_AUDIO_AVG_BYTES_PER_SECOND, AUDIO_RATE * AUDIO_BYTES_PER_FRAME)
        return t
    except BaseException:
        t.release()
        raise


def _aac_type(bytes_per_second: int = 16000) -> com.Obj:
    t = _new_type("IMFMediaType aac")
    try:
        _set_guid(t, MF_MT_MAJOR_TYPE, MFMediaType_Audio)
        _set_guid(t, MF_MT_SUBTYPE, MFAudioFormat_AAC)
        _set_u32(t, MF_MT_AUDIO_NUM_CHANNELS, AUDIO_CHANNELS)
        _set_u32(t, MF_MT_AUDIO_SAMPLES_PER_SECOND, AUDIO_RATE)
        _set_u32(t, MF_MT_AUDIO_BITS_PER_SAMPLE, 16)
        _set_u32(t, MF_MT_AUDIO_AVG_BYTES_PER_SECOND, bytes_per_second)  # 16000 = 128 kbit/s
        _set_u32(t, MF_MT_AUDIO_BLOCK_ALIGNMENT, 1)
        _set_u32(t, MF_MT_AAC_PAYLOAD_TYPE, 0)  # raw AAC, as MP4 holds it
        _set_u32(t, MF_MT_AAC_AUDIO_PROFILE_LEVEL_INDICATION, 0x29)  # AAC-LC level 2
        return t
    except BaseException:
        t.release()
        raise


def even(n: int) -> int:
    """H.264 video has even sides."""
    return max(2, n - (n & 1))


def _sample_from(data: bytes, t: int, dur: int) -> com.Obj:
    """An IMFSample holding a copy of `data`, stamped with its time and length (100 ns units)."""
    plat, _rw = _load()
    with com.Bag() as bag:
        buf_p = c_void_p()
        com.check(plat.MFCreateMemoryBuffer(len(data), byref(buf_p)), "MFCreateMemoryBuffer")
        buf = bag.add(com.Obj(buf_p, "IMFMediaBuffer"))
        pb, mx, cur = c_void_p(), c_uint32(), c_uint32()
        buf.call_ok(3, [POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32)], byref(pb), byref(mx), byref(cur), what="buffer Lock")
        try:
            ctypes.memmove(pb, data, len(data))
        finally:
            buf.call(4, [])  # Unlock
        buf.call_ok(6, [c_uint32], len(data), what="SetCurrentLength")
        sp = c_void_p()
        com.check(plat.MFCreateSample(byref(sp)), "MFCreateSample")
        sample = com.Obj(sp, "IMFSample")
        try:
            sample.call_ok(S_ADD_BUFFER, [c_void_p], buf.ptr, what="AddBuffer")
            sample.call_ok(S_SET_TIME, [c_int64], int(t), what="SetSampleTime")
            sample.call_ok(S_SET_DURATION, [c_int64], max(1, int(dur)), what="SetSampleDuration")
        except BaseException:
            sample.release()
            raise
        return sample


class VideoWriter:
    """An MP4 file being written, frame by frame (and sound, if `audio`). Call `finish()` to close it properly, or `abort()` to throw it
    away; a writer left open is aborted when it is collected."""

    def __init__(self, path: str, width: int, height: int, fps: int = 30, bitrate: int = 4_000_000, audio: bool = False):
        self.path = path
        self.width, self.height, self.fps, self.has_audio = even(width), even(height), max(1, int(fps)), bool(audio)
        self.frames = 0
        self.closed = False
        self._writer: Optional[com.Obj] = None
        self._video = self._audio = 0
        self._counted = False
        _acquire()
        self._counted = True
        try:
            _plat, rw = _load()
            with com.Bag() as bag:
                attrs = bag.add(_new_attributes())
                _set_u32(attrs, MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 0)  # the same encoder everywhere: Windows' own software one
                out = c_void_p()
                com.check(rw.MFCreateSinkWriterFromURL(path, None, attrs.ptr, byref(out)), "create the video file")
                self._writer = com.Obj(out, "IMFSinkWriter")
                try:
                    vout = bag.add(_video_type(MFVideoFormat_H264, self.width, self.height, self.fps, bitrate))
                    idx = c_uint32()
                    self._writer.call_ok(3, [c_void_p, POINTER(c_uint32)], vout.ptr, byref(idx), what="add the video stream (the H.264 encoder)")
                    self._video = idx.value
                    vin = bag.add(_video_type(MFVideoFormat_RGB32, self.width, self.height, self.fps, top_down=True))
                    self._writer.call_ok(4, [c_uint32, c_void_p, c_void_p], self._video, vin.ptr, None, what="set the picture format")
                    if audio:
                        aout = bag.add(_aac_type())
                        self._writer.call_ok(3, [c_void_p, POINTER(c_uint32)], aout.ptr, byref(idx), what="add the sound stream (the AAC encoder)")
                        self._audio = idx.value
                        ain = bag.add(_pcm_type())
                        self._writer.call_ok(4, [c_uint32, c_void_p, c_void_p], self._audio, ain.ptr, None, what="set the sound format")
                    self._writer.call_ok(5, [], what="start writing")
                except BaseException:
                    self._writer.release()
                    self._writer = None
                    raise
        except BaseException as e:
            self._drop_file()
            self._uncount()
            if isinstance(e, com.ComError):
                raise MediaError(f"Windows could not start the video file: {e}. (An 'N' edition of Windows needs the Media Feature Pack for this.)") from e
            raise

    def _uncount(self):
        if self._counted:
            self._counted = False
            _release()

    def _drop_file(self):
        try:
            if os.path.exists(self.path):
                os.remove(self.path)
        except OSError:
            pass

    def write_frame(self, data: bytes, t: int, dur: int):
        """One picture: width*height*4 bytes (blue, green, red, unused; top row first), at time `t` for `dur` (100 ns units)."""
        if self.closed or self._writer is None:
            raise MediaError("the video file is already closed")
        if len(data) != self.width * self.height * 4:
            raise MediaError(f"a frame must be {self.width}x{self.height} (it was {len(data)} bytes)")
        with _sample_from(data, t, dur) as s:
            self._writer.call_ok(6, [c_uint32, c_void_p], self._video, s.ptr, what="write a picture")
        self.frames += 1

    def write_audio(self, pcm: bytes, t: int, dur: int):
        """Sound: 16-bit stereo at 48000 Hz, a whole number of frames of 4 bytes."""
        if self.closed or self._writer is None or not self.has_audio:
            raise MediaError("this video file has no sound track")
        if not pcm or len(pcm) % AUDIO_BYTES_PER_FRAME:
            raise MediaError("sound must be whole 16-bit stereo frames")
        with _sample_from(pcm, t, dur) as s:
            self._writer.call_ok(6, [c_uint32, c_void_p], self._audio, s.ptr, what="write sound")

    def finish(self):
        """Closes the file properly (the encoders are flushed). Raises MediaError when that fails; the writer is let go of either way."""
        if self.closed:
            return
        self.closed = True
        try:
            if self.frames == 0:
                raise MediaError("no pictures were written")
            self._writer.call_ok(11, [], what="finish the video file")  # Finalize
        except BaseException as e:
            self._writer.release()
            self._writer = None
            self._drop_file()
            self._uncount()
            if isinstance(e, com.ComError):
                raise MediaError(str(e)) from e
            raise
        self._writer.release()
        self._writer = None
        self._uncount()

    def abort(self):
        """Throws the file away."""
        if self.closed and self._writer is None:
            return
        self.closed = True
        if self._writer is not None:
            self._writer.release()
            self._writer = None
        self._drop_file()
        self._uncount()

    def __del__(self):
        try:
            if not self.closed:
                self.abort()
        except Exception:
            pass


def _ole():
    o = getattr(_ole, "dll", None)
    if o is None:
        o = _ole.dll = ctypes.WinDLL("ole32")
        o.CoTaskMemFree.argtypes = [c_void_p]
        o.CoTaskMemFree.restype = None
    return o


def _enum_cameras() -> list:
    """The cameras of this computer as IMFActivate objects (the caller releases each one it does not use). Media Foundation must be started."""
    mfdll = getattr(_enum_cameras, "dll", None)
    if mfdll is None:
        mfdll = _enum_cameras.dll = ctypes.WinDLL("mf")
        mfdll.MFEnumDeviceSources.argtypes = [c_void_p, POINTER(POINTER(c_void_p)), POINTER(c_uint32)]
        mfdll.MFEnumDeviceSources.restype = c_int
    with com.Bag() as bag:
        attrs = bag.add(_new_attributes())
        _set_guid(attrs, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID)
        arr, n = POINTER(c_void_p)(), c_uint32()
        com.check(mfdll.MFEnumDeviceSources(attrs.ptr, byref(arr), byref(n)), "list the cameras")
        found = []
        try:
            for i in range(n.value):
                found.append(com.Obj(arr[i], "IMFActivate"))
        finally:
            if arr:
                _ole().CoTaskMemFree(ctypes.cast(arr, c_void_p))
    return found


def _allocated_string(activate: com.Obj, key, default: str) -> str:
    out, n = ctypes.c_wchar_p(), c_uint32()
    hr = activate.call(13, [POINTER(com.GUID), POINTER(ctypes.c_wchar_p), POINTER(c_uint32)], byref(key), byref(out), byref(n))  # GetAllocatedString
    if hr < 0 or not out.value:
        return default
    value = out.value
    _ole().CoTaskMemFree(ctypes.cast(out, c_void_p))
    return value


def _friendly_name(activate: com.Obj) -> str:
    return _allocated_string(activate, MF_DEVSOURCE_ATTRIBUTE_FRIENDLY_NAME, "Camera")


def _symbolic_link(activate: com.Obj) -> str:
    """The camera's own identity (its device path): the same camera has the same one however many others come and go before it in the list."""
    return _allocated_string(activate, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK, "")


def choose_camera(devices, index: int, device_id: str = "", name: str = "") -> int:
    """Which of `devices` ((name, id) pairs, in the list Windows gives NOW) is meant. A camera chosen by its identity is found again wherever it now is
    in the list, and refused when it is not there at all. A camera whose identity could not be read (the driver gave none) is found by its NAME: the one
    at the place if that is its name, otherwise the only one with that name, and refused when the name is not there or is not one camera's. Only a request
    with neither goes by its place in the list."""
    if device_id:
        for i, (_name, ident) in enumerate(devices):
            if ident == device_id:
                return i
        raise MediaError("that camera is not there any more")
    if name:
        if 0 <= index < len(devices) and devices[index][0] == name:
            return index
        same = [i for i, (n, _ident) in enumerate(devices) if n == name]
        if len(same) == 1:
            return same[0]
        raise MediaError("that camera is not there any more" if not same else "there are several cameras with that name: choose again")
    if not 0 <= index < len(devices):
        raise MediaError("that camera is not there any more")
    return index

def list_camera_devices() -> list:
    """The cameras on this computer as (name, identity) pairs, in the order Windows lists them now. Empty when there is none, or when Windows will not
    say: never an error. Only asks which cameras exist; nothing is opened."""
    if sys.platform != "win32":
        return []
    try:
        _acquire()
    except Exception:
        return []
    try:
        activates = _enum_cameras()
        try:
            return [(_friendly_name(a), _symbolic_link(a)) for a in activates]
        finally:
            for a in activates:
                a.release()
    except Exception:
        return []
    finally:
        _release()


def list_cameras() -> list:
    """The names of the cameras on this computer (see list_camera_devices)."""
    return [name for name, _ident in list_camera_devices()]


class VideoReader:
    """An MP4 (or other video Windows can play) being read: `read_video()` gives the next picture, `read_audio()` the next sound, `seek`
    jumps (to a moment at or just before the one asked for; use the times that come back)."""

    def __init__(self, path: str = "", audio: bool = True, device: Optional[int] = None, device_id: str = "", device_name: str = ""):
        """`device`: the number of a camera in list_cameras() to read live pictures from instead of a file."""
        self.path = path
        self.live = device is not None
        self._activate: Optional[com.Obj] = None
        self._camera_lock = threading.Lock()  # (the camera is shut down from another thread while a read is stuck, and given back by the reading thread)
        self._source: Optional[com.Obj] = None
        self.closed = False
        self._counted = False
        self._reader: Optional[com.Obj] = None
        self.width = self.height = 0
        self.fps = 0.0
        self.duration = 0  # 100 ns units
        self.has_audio = False
        self._flip = False
        self._stride = 0  # the pitch (bytes from one row to the next) the format names, 0 when it does not say
        self._ended = {FIRST_VIDEO: False, FIRST_AUDIO: False}
        if device is None and not os.path.isfile(path):
            raise MediaError("that video file is not there")
        _acquire()
        self._counted = True
        try:
            _plat, rw = _load()
            with com.Bag() as bag:
                attrs = bag.add(_new_attributes())
                _set_u32(attrs, MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, 1)  # lets the reader turn the video into plain RGB for us
                out = c_void_p()
                if device is None:
                    com.check(rw.MFCreateSourceReaderFromURL(path, attrs.ptr, byref(out)), "open the video file")
                else:
                    self._open_camera(device, device_id, device_name)
                    com.check(rw.MFCreateSourceReaderFromMediaSource(self._source.ptr, attrs.ptr, byref(out)), "open the camera")
                self._reader = com.Obj(out, "IMFSourceReader")
                try:
                    native = bag.add(self._native_best(FIRST_VIDEO) if self.live else self._native(FIRST_VIDEO))
                    try:
                        num = _get_u64(native, MF_MT_FRAME_RATE)
                        self.fps = (num >> 32) / max(1, num & 0xFFFFFFFF)
                    except com.ComError:
                        self.fps = 0.0
                    if self.live:
                        self._use_native(native)
                    want_t = bag.add(self._rgb_from(native))  # (the file's own size and rate: only the pixel format is asked for)
                    self._reader.call_ok(7, [c_uint32, c_void_p, c_void_p], FIRST_VIDEO, None, want_t.ptr, what="ask for plain pictures")
                    cur = bag.add(self._current(FIRST_VIDEO))
                    size = _get_u64(cur, MF_MT_FRAME_SIZE)
                    self.width, self.height = size >> 32, size & 0xFFFFFFFF
                    try:
                        stride = _get_u32(cur, MF_MT_DEFAULT_STRIDE)
                        self._flip = stride >= 0x80000000  # a negative stride: the bottom row comes first in memory
                        self._stride = abs(stride - (1 << 32)) if stride >= 0x80000000 else stride
                    except com.ComError:
                        self._flip = False
                        self._stride = 0
                    pv = _PropVariant()
                    hr = self._reader.call(12, [c_uint32, POINTER(com.GUID), POINTER(_PropVariant)], MEDIA_SOURCE, byref(MF_PD_DURATION), byref(pv))
                    self.duration = int(pv.value) if hr >= 0 else 0
                    if audio:
                        self.has_audio = self._enable_audio(bag)
                except BaseException:
                    self._reader.release()
                    self._reader = None
                    raise
        except BaseException as e:
            self._drop_camera()
            self._uncount()
            if isinstance(e, com.ComError):
                raise MediaError(f"Windows could not open that {'camera' if self.live else 'video'}: {e}") from e
            raise

    # -- a camera
    def _open_camera(self, index: int, device_id: str = "", device_name: str = ""):
        activates = _enum_cameras()
        try:
            index = choose_camera([(_friendly_name(a), _symbolic_link(a)) for a in activates], index, device_id, device_name)
            self._activate = activates[index]
            activates[index] = None
            out = c_void_p()
            self._activate.call_ok(33, [POINTER(com.GUID), POINTER(c_void_p)], byref(IID_IMFMediaSource), byref(out), what="start the camera")  # ActivateObject
            self._source = com.Obj(out, "IMFMediaSource")
        finally:
            for a in activates:
                if a is not None:
                    a.release()

    def abort_camera(self):
        """Shuts the camera's source down from ANOTHER thread: a read that is stuck inside it returns with an error, so the thread that is in it can
        end and give the camera back. (Best effort: it never raises.)"""
        with self._camera_lock:
            act = self._activate
            if act is not None:
                try:
                    act.call(34, [])  # ShutdownObject
                except Exception:
                    pass

    def _use_native(self, native: com.Obj) -> bool:
        """For a camera: the format that was chosen is made the stream's CURRENT one first. Only then is the plain RGB32 of that same size asked for: a
        reader with video processing refuses RGB32 of any other size than the stream's current type (MF_E_INVALIDMEDIATYPE), so a camera whose first
        listed format is not the one chosen could not be opened. Returns whether Windows accepted it (when it did not, the plain picture is tried anyway)."""
        return self._reader.call(7, [c_uint32, c_void_p, c_void_p], FIRST_VIDEO, None, native.ptr) >= 0

    def _drop_camera(self):
        with self._camera_lock:
            if self._source is not None:
                self._source.release()
                self._source = None
            if self._activate is not None:
                try:
                    self._activate.call(34, [])  # ShutdownObject: lets the camera go (its light goes out)
                except Exception:
                    pass
                self._activate.release()
                self._activate = None

    def _native_best(self, stream: int) -> com.Obj:
        """The camera's own format nearest to 640 pixels wide (at least 320 when there is one): the picture is shown small, so a big one only costs time."""
        best, best_score = None, None
        for i in range(40):
            out = c_void_p()
            hr = self._reader.call(5, [c_uint32, c_uint32, POINTER(c_void_p)], stream, i, byref(out))
            if hr < 0 or not out.value:
                break
            t = com.Obj(out, "IMFMediaType native")
            try:
                w = _get_u64(t, MF_MT_FRAME_SIZE) >> 32
            except com.ComError:
                t.release()
                continue
            score = abs(w - 640) + (100000 if w < 320 else 0)
            if best is None or score < best_score:
                if best is not None:
                    best.release()
                best, best_score = t, score
            else:
                t.release()
        if best is None:
            return self._native(stream)
        return best

    # -- opening helpers
    def _native(self, stream: int) -> com.Obj:
        out = c_void_p()
        self._reader.call_ok(5, [c_uint32, c_uint32, POINTER(c_void_p)], stream, 0, byref(out), what="read the video's format")
        return com.Obj(out, "IMFMediaType native")

    def _current(self, stream: int) -> com.Obj:
        out = c_void_p()
        self._reader.call_ok(6, [c_uint32, POINTER(c_void_p)], stream, byref(out), what="read the current format")
        return com.Obj(out, "IMFMediaType current")

    def _rgb_from(self, native: com.Obj) -> com.Obj:
        size = _get_u64(native, MF_MT_FRAME_SIZE)
        try:
            rate = _get_u64(native, MF_MT_FRAME_RATE)
        except com.ComError:
            rate = _pack(30, 1)
        t = _new_type("IMFMediaType rgb")
        try:
            _set_guid(t, MF_MT_MAJOR_TYPE, MFMediaType_Video)
            _set_guid(t, MF_MT_SUBTYPE, MFVideoFormat_RGB32)
            _set_u32(t, MF_MT_INTERLACE_MODE, 2)
            _set_u64(t, MF_MT_FRAME_SIZE, size)
            _set_u64(t, MF_MT_FRAME_RATE, rate)
            _set_u64(t, MF_MT_PIXEL_ASPECT_RATIO, _pack(1, 1))
            return t
        except BaseException:
            t.release()
            raise

    def _enable_audio(self, bag: com.Bag) -> bool:
        try:
            bag.add(self._native(FIRST_AUDIO))
        except com.ComError:
            return False  # no sound track
        want = bag.add(_pcm_type())
        try:
            self._reader.call_ok(7, [c_uint32, c_void_p, c_void_p], FIRST_AUDIO, None, want.ptr, what="ask for plain sound")
        except com.ComError:
            return False
        return True

    # -- reading
    def seek(self, t: int):
        """Jumps to `t` (100 ns units); the next pictures start at or just before it."""
        pv = _PropVariant()
        pv.vt, pv.value = VT_I8, int(t)
        self._reader.call_ok(8, [POINTER(com.GUID), POINTER(_PropVariant)], byref(GUID_NULL), byref(pv), what="jump in the video")
        self._ended = {FIRST_VIDEO: False, FIRST_AUDIO: False}

    def _read(self, stream: int, keep: bool = True):
        """(bytes, time, duration) of the next sample of a stream, or None at its end. `keep=False` takes the sample and lets its pixels be (b"")."""
        if self._ended[stream]:
            return None
        while True:
            actual, flags, ts = c_uint32(), c_uint32(), c_int64()
            sp = c_void_p()
            self._reader.call_ok(9, [c_uint32, c_uint32, POINTER(c_uint32), POINTER(c_uint32), POINTER(c_int64), POINTER(c_void_p)],
                                 stream, 0, byref(actual), byref(flags), byref(ts), byref(sp), what="read from the video")
            sample = com.take(sp, "IMFSample")
            with com.Bag() as bag:
                bag.add(sample)
                if flags.value & FLAG_END_OF_STREAM:
                    self._ended[stream] = True
                    return None
                if sample is None:
                    continue  # a gap in the stream: ask again
                dur = c_int64()
                if sample.call(S_GET_DURATION, [POINTER(c_int64)], byref(dur)) < 0:
                    dur = c_int64(0)
                bp = c_void_p()
                sample.call_ok(S_JOIN, [POINTER(c_void_p)], byref(bp), what="join the sample")
                buf = bag.add(com.Obj(bp, "IMFMediaBuffer"))
                if not keep:
                    return b"", int(ts.value), int(dur.value)
                if stream == FIRST_VIDEO:
                    return self._picture(buf), int(ts.value), int(dur.value)
                pb, mx, cur = c_void_p(), c_uint32(), c_uint32()
                buf.call_ok(3, [POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32)], byref(pb), byref(mx), byref(cur), what="buffer Lock")
                try:
                    data = ctypes.string_at(pb, cur.value)
                finally:
                    buf.call(4, [])
                return data, int(ts.value), int(dur.value)

    def _pitch_for(self, n: int) -> int:
        """The bytes from one row to the next in a buffer of n bytes. The format's own stride (`width * 4`) is not the buffer's when the decoder
        pads the picture to whole blocks (1454 x 806 arrives as 1456 x 816, 1366 x 768 as 1376 x 768), so the pitch is read off the buffer's length:
        the one that makes the rows fit a height the decoder is known to round to."""
        w4, h = self.width * 4, self.height
        if n == w4 * h:
            return w4
        for block in (1, 16, 32, 8, 64, 4, 2):
            rows = -(-h // block) * block
            if n % rows == 0 and n // rows >= w4 and (n // rows) % 4 == 0:
                return n // rows
        return self._stride if self._stride >= w4 else w4

    def _picture(self, buf: "com.Obj") -> bytes:
        """The rows of a picture, `width * 4` bytes each, top row first. The decoder's buffer is wider and taller than the picture when the size is not
        a multiple of 16 (1454 x 806 comes as 1456 x 816), so the rows are read where the buffer says they are (IMF2DBuffer: first row and pitch,
        which is negative for a bottom-up buffer); without that interface the pitch is worked out from the format and the buffer's length."""
        w4, h = self.width * 4, self.height
        b2 = None
        try:
            b2 = buf.query(com.guid(IID_2D_BUFFER), "IMF2DBuffer")
        except com.ComError:
            pass
        if b2 is not None:
            try:
                scan0, pitch = c_void_p(), c_int32()
                if b2.call(3, [POINTER(c_void_p), POINTER(c_int32)], byref(scan0), byref(pitch)) >= 0 and scan0.value:
                    try:
                        base, step = scan0.value, pitch.value
                        return b"".join(ctypes.string_at(base + y * step, w4) for y in range(h))
                    finally:
                        b2.call(4, [])
            finally:
                b2.release()
        pb, mx, cur = c_void_p(), c_uint32(), c_uint32()
        buf.call_ok(3, [POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32)], byref(pb), byref(mx), byref(cur), what="buffer Lock")
        try:
            data = ctypes.string_at(pb, cur.value)
        finally:
            buf.call(4, [])
        pitch = self._pitch_for(len(data))
        if len(data) < pitch * (h - 1) + w4:
            raise MediaError("Windows gave a picture of the wrong size")
        rows = [data[i * pitch:i * pitch + w4] for i in range(h)]
        return b"".join(reversed(rows)) if self._flip else b"".join(rows)

    def read_video(self) -> Optional[Tuple[bytes, int, int]]:
        got = self._read(FIRST_VIDEO)
        if got is None:
            return None
        return got

    def skip_video(self) -> bool:
        """Takes the next picture and drops it unread (keeps a live camera moving without paying for the pictures nobody wants). False at the end."""
        return self._read(FIRST_VIDEO, keep=False) is not None

    def read_audio(self) -> Optional[Tuple[bytes, int, int]]:
        if not self.has_audio:
            return None
        return self._read(FIRST_AUDIO)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self._reader is not None:
            self._reader.release()
            self._reader = None
        self._drop_camera()
        self._uncount()

    def _uncount(self):
        if self._counted:
            self._counted = False
            _release()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
