"""Sound from this computer through Windows' own audio system (WASAPI), by hand through ctypes over com.py (no extra package, nothing
networked): the default microphone, or the sound the computer is playing ("loopback"). It gives 16-bit stereo at 48000 Hz, the form the
video writer takes.

A source is opened only for the length of one recording and closed (stopped, its objects released) when it ends: nothing here stays
listening. A microphone is only ever opened because the person ticked it for THAT recording (recorder.py); Windows may also ask the
person's permission, and says no if it was refused (`AudioError` says so in words).

The conversion and the mixing are plain functions on bytes, tested with made-up sound; only `AudioSource` reaches a device.
"""
from __future__ import annotations

import array
import ctypes
import sys
from ctypes import POINTER, byref, c_int32, c_uint32, c_uint64, c_void_p
from typing import List, Optional, Tuple

import com

RATE = 48000
E_NOTFOUND = 0x80070490
E_ACCESSDENIED = 0x80070005
AUDCLNT_E_DEVICE_IN_USE = 0x8889000A
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
KINDS = ("mic", "system")

CLSID_MM_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_MM_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_AUDIO_CLIENT = "{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}"
IID_CAPTURE_CLIENT = "{C8ADBD64-E71E-48a0-A4DE-185C395CD317}"


class AudioError(OSError):
    """Sound could not be started or read (the message says why in words)."""


class _WaveFormat(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", ctypes.c_uint16), ("channels", ctypes.c_uint16), ("rate", ctypes.c_uint32), ("bytes_per_sec", ctypes.c_uint32),
                ("block", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("extra", ctypes.c_uint16)]


class _WaveFormatExt(_WaveFormat):
    _pack_ = 1
    _fields_ = [("valid_bits", ctypes.c_uint16), ("mask", ctypes.c_uint32), ("sub", com.GUID)]


# ---- plain conversion and mixing (tested with made-up sound) ----
def _samples(raw: bytes, bits: int, is_float: bool) -> List[float]:
    """The sound in `raw` as numbers from -1 to 1 (one per channel sample)."""
    if is_float and bits == 32:
        a = array.array("f")
        a.frombytes(raw[: len(raw) // 4 * 4])
        return list(a)
    if bits == 16:
        a = array.array("h")
        a.frombytes(raw[: len(raw) // 2 * 2])
        return [v / 32768.0 for v in a]
    if bits == 32:
        a = array.array("i")
        a.frombytes(raw[: len(raw) // 4 * 4])
        return [v / 2147483648.0 for v in a]
    if bits == 24:
        n = len(raw) // 3
        return [int.from_bytes(raw[i * 3:i * 3 + 3], "little", signed=True) / 8388608.0 for i in range(n)]
    raise AudioError(f"Sidenote cannot read {bits}-bit sound from this device.")


def convert(raw: bytes, channels: int, rate: int, bits: int, is_float: bool, carry: Optional[Tuple[float, float]] = None,
            phase: float = 0.0) -> Tuple[bytes, Optional[Tuple[float, float]], float]:
    """Sound as a device gives it -> 16-bit stereo at 48000 Hz. Returns (the new sound, the last frame, where in the next input the next
    output sample falls): pass the last two back in with the next chunk so a chunk boundary leaves no click. Mono is made stereo, extra
    channels beyond the first two are left out, other rates are resampled by straight-line steps."""
    channels = max(1, channels)
    s = _samples(raw, bits, is_float)
    n = len(s) // channels
    if n == 0:
        return b"", carry, phase
    if channels == 1:
        left = right = s[:n]
    else:
        left, right = s[0:n * channels:channels], s[1:n * channels:channels]
    if rate != RATE:
        step = rate / RATE
        l2, r2 = [], []
        if carry is not None:
            left, right = [carry[0]] + list(left), [carry[1]] + list(right)
            pos = phase + 1.0  # (the carried frame is the one before the first of this chunk)
        else:
            pos = phase
        last = len(left) - 1
        while pos < last:
            i = int(pos)
            f = pos - i
            l2.append(left[i] * (1 - f) + left[i + 1] * f)
            r2.append(right[i] * (1 - f) + right[i + 1] * f)
            pos += step
        carry_out = (left[-1], right[-1])
        phase_out = pos - last
        left, right = l2, r2
    else:
        carry_out, phase_out = (left[-1], right[-1]), 0.0
    out = array.array("h", bytes(len(left) * 4))
    out[0::2] = array.array("h", [max(-32768, min(32767, int(v * 32767))) for v in left])
    out[1::2] = array.array("h", [max(-32768, min(32767, int(v * 32767))) for v in right])
    return out.tobytes(), carry_out, phase_out


def silence(frames: int) -> bytes:
    return bytes(max(0, frames) * 4)


def mix(a: bytes, b: bytes) -> bytes:
    """Two 16-bit stereo sounds added (the shorter one is padded with silence), clipped rather than wrapped."""
    n = max(len(a), len(b)) // 4 * 4
    x = array.array("h", a[: n].ljust(n, b"\0"))
    y = array.array("h", b[: n].ljust(n, b"\0"))
    return array.array("h", [max(-32768, min(32767, p + q)) for p, q in zip(x, y)]).tobytes()


# ---- a device ----
def available() -> bool:
    return sys.platform == "win32"


def _ole():
    """The one door to a real sound device (tests replace it with a refusal, so no test can open a microphone or listen to the sound)."""
    return ctypes.WinDLL("ole32")  # (a private copy: the argument types set below are for this module only)


class AudioSource:
    """One input: the default microphone ("mic") or the sound the computer plays ("system"). Open it, `read()` what has come in since
    the last read, and `close()` it; closing stops the stream and releases every object (also if opening failed part way)."""

    def __init__(self, kind: str):
        if kind not in KINDS:
            raise ValueError("kind must be 'mic' or 'system'")
        self.kind = kind
        self.closed = False
        self._client: Optional[com.Obj] = None
        self._capture: Optional[com.Obj] = None
        self._started = False
        self._carry = None
        self._phase = 0.0
        self.channels = self.rate = self.bits = 0
        self.is_float = False
        com.ensure_apartment()
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _open(self):
        ole = _ole()
        ole.CoCreateInstance.argtypes = [POINTER(com.GUID), c_void_p, ctypes.c_uint32, POINTER(com.GUID), POINTER(c_void_p)]
        ole.CoCreateInstance.restype = c_int32
        ole.CoTaskMemFree.argtypes = [c_void_p]
        with com.Bag() as bag:
            out = c_void_p()
            com.check(ole.CoCreateInstance(byref(com.guid(CLSID_MM_ENUMERATOR)), None, 23, byref(com.guid(IID_MM_ENUMERATOR)), byref(out)), "the audio system")
            enum = bag.add(com.Obj(out, "IMMDeviceEnumerator"))
            flow = 1 if self.kind == "mic" else 0  # eCapture / eRender
            dev_p = c_void_p()
            hr = enum.call(4, [c_int32, c_int32, POINTER(c_void_p)], flow, 0, byref(dev_p))
            if hr < 0:
                raise AudioError("There is no microphone on this computer." if self.kind == "mic" else "There is no sound output on this computer to record.")
            dev = bag.add(com.Obj(dev_p, "IMMDevice"))
            cl = c_void_p()
            hr = dev.call(3, [POINTER(com.GUID), c_uint32, c_void_p, POINTER(c_void_p)], byref(com.guid(IID_AUDIO_CLIENT)), 23, None, byref(cl))
            if hr < 0:
                self._why(hr)
            self._client = com.Obj(cl, "IAudioClient")
            fmt_p = c_void_p()
            self._client.call_ok(8, [POINTER(c_void_p)], byref(fmt_p), what="read the sound format")
            try:
                wf = ctypes.cast(fmt_p, POINTER(_WaveFormat)).contents
                self.channels, self.rate, self.bits = wf.channels, wf.rate, wf.bits
                self.is_float = wf.tag == 3
                if wf.tag == 0xFFFE and wf.extra >= 22:
                    self.is_float = ctypes.cast(fmt_p, POINTER(_WaveFormatExt)).contents.sub.a == 3
                flags = AUDCLNT_STREAMFLAGS_LOOPBACK if self.kind == "system" else 0
                hr = self._client.call(3, [c_int32, c_uint32, ctypes.c_int64, ctypes.c_int64, c_void_p, c_void_p], 0, flags, 10_000_000, 0, fmt_p, None)
            finally:
                ole.CoTaskMemFree(fmt_p)
            if hr < 0:
                self._why(hr)
            cap = c_void_p()
            self._client.call_ok(14, [POINTER(com.GUID), POINTER(c_void_p)], byref(com.guid(IID_CAPTURE_CLIENT)), byref(cap), what="open the sound stream")
            self._capture = com.Obj(cap, "IAudioCaptureClient")
            self._client.call_ok(10, [], what="start the sound stream")
            self._started = True

    def _why(self, hr: int):
        code = hr & 0xFFFFFFFF
        if code == E_ACCESSDENIED:
            raise AudioError("Windows is not letting Sidenote use the microphone. Allow it in Settings > Privacy > Microphone, then try again.")
        if code == AUDCLNT_E_DEVICE_IN_USE:
            raise AudioError("Another program is using that sound device exclusively.")
        raise AudioError(f"Windows could not open the sound device (0x{code:08X}).")

    def read(self) -> bytes:
        """The sound that has arrived since the last read, as 16-bit stereo 48000 Hz (empty when none has)."""
        if self.closed or self._capture is None:
            return b""
        chunks = []
        while True:
            n = c_uint32()
            self._capture.call_ok(5, [POINTER(c_uint32)], byref(n), what="ask for sound")
            if n.value == 0:
                break
            data, frames, flags = c_void_p(), c_uint32(), c_uint32()
            self._capture.call_ok(3, [POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), POINTER(c_uint64), POINTER(c_uint64)],
                                  byref(data), byref(frames), byref(flags), None, None, what="read sound")
            try:
                size = frames.value * (self.bits // 8) * self.channels
                if flags.value & AUDCLNT_BUFFERFLAGS_SILENT or not data.value:
                    raw = bytes(size)
                else:
                    raw = ctypes.string_at(data, size)
            finally:
                self._capture.call(4, [c_uint32], frames.value)
            pcm, self._carry, self._phase = convert(raw, self.channels, self.rate, self.bits, self.is_float, self._carry, self._phase)
            chunks.append(pcm)
        return b"".join(chunks)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self._client is not None and self._started:
            self._client.call(11, [])  # Stop
        for o in (self._capture, self._client):
            if o is not None:
                o.release()
        self._capture = self._client = None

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
