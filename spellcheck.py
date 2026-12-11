"""Spell checking with Windows' own spell checker (the ISpellChecker objects Windows 8 and later has: the dictionaries installed on this computer, nothing
sent anywhere), reached through the one COM layer (com.py), like the text recognition (ocr.py) and the sound (wasapi.py).

`Checker(language)` finds the misspelled words of a text and suggests corrections. The words go to Windows' checker inside this process; the no-network test
(tests/test_no_network.py) watches that no network module is loaded and no connection is made while it is used. Where Windows has no dictionary for the
language, `available()` says so and the program simply shows no underlines.

Positions are in UTF-16 units, which is what Windows answers in and what Qt's text documents use, so an underline lands on the right letters even after an emoji.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import POINTER, c_int32, c_uint32, c_void_p, c_wchar_p
from dataclasses import dataclass, field
from typing import List, Optional

import com

CLSID_SPELL_CHECKER_FACTORY = "{7AB36653-1796-484B-BDFA-E74F1DB7C1DC}"
IID_SPELL_CHECKER_FACTORY = "{8E018A9D-2415-4677-BF08-794EA61F94BB}"
CLSCTX_INPROC_SERVER = 1
ACTIONS = {0: "none", 1: "suggest", 2: "replace", 3: "delete"}  # CORRECTIVE_ACTION of Windows' spell checker
MAX_TEXT = 20_000  # a longer text is checked in its first part only
MAX_ISSUES = 500
MAX_SUGGESTIONS = 8


class SpellError(Exception):
    """Spell checking could not run; the message is a sentence for the person."""


@dataclass
class Issue:
    start: int  # UTF-16 units from the start of the text
    length: int
    word: str
    action: str = "suggest"  # what Windows says to do: "suggest", "replace" (with `replacement`), "delete", "none"
    replacement: str = ""
    suggestions: List[str] = field(default_factory=list)

    @property
    def end(self) -> int:
        return self.start + self.length


def utf16_slice(text: str, start: int, length: int) -> str:
    """`length` UTF-16 units of `text` from UTF-16 unit `start` (what Windows' positions mean)."""
    raw = text.encode("utf-16-le", "surrogatepass")
    return raw[start * 2:(start + length) * 2].decode("utf-16-le", "replace")


class Checker:
    """One language's spell checker over a backend (Windows' by default; a test hands in its own). `check(text)` gives the misspellings, `suggest(word)` the
    corrections, `ignore(word)` stops a word being reported for as long as this checker lives. `close()` gives Windows' objects back."""

    def __init__(self, language: str = "", backend=None):
        self.closed = False
        self._ignored: set = set()
        if backend is None:
            if sys.platform != "win32":
                raise SpellError("Spell checking is part of Windows and is not available here.")
            language = language or default_language()
            try:
                backend = _WindowsBackend(language)
            except SpellError:
                raise
            except Exception as e:
                raise SpellError("Windows could not start its spell checker (" + str(e) + ").") from e
        self.language = language or getattr(backend, "language", "")
        self._backend = backend

    def check(self, text: str) -> List[Issue]:
        if self.closed:
            raise SpellError("The spell checker is closed.")
        text = (text or "")[:MAX_TEXT]
        if not text.strip():
            return []
        found = self._backend.check(text)
        out: List[Issue] = []
        for start, length, action, replacement in found[:MAX_ISSUES]:
            word = utf16_slice(text, start, length)
            if word.lower() in self._ignored or word in self._ignored:
                continue
            out.append(Issue(start, length, word, action, replacement))
        return out

    def suggest(self, word: str) -> List[str]:
        if self.closed:
            raise SpellError("The spell checker is closed.")
        return list(self._backend.suggest(word))[:MAX_SUGGESTIONS]

    def ignore(self, word: str):
        """The word is not reported again by this checker (nothing is written to any dictionary)."""
        if word:
            self._ignored.add(word)
            self._ignored.add(word.lower())

    def forget_ignored(self):
        self._ignored.clear()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self._backend.close()
            except Exception:
                pass

    def __enter__(self) -> "Checker":
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _ole():
    o = getattr(_ole, "dll", None)
    if o is None:
        o = _ole.dll = ctypes.WinDLL("ole32")
        o.CoCreateInstance.argtypes = [POINTER(com.GUID), c_void_p, c_uint32, POINTER(com.GUID), POINTER(c_void_p)]
        o.CoCreateInstance.restype = c_int32
        o.CoTaskMemFree.argtypes = [c_void_p]
        o.CoTaskMemFree.restype = None
    return o


def _free_string(ptr) -> str:
    """A string Windows allocated (CoTaskMemAlloc): read, then given back."""
    if not ptr:
        return ""
    try:
        return ctypes.cast(ptr, c_wchar_p).value or ""
    finally:
        _ole().CoTaskMemFree(ptr)


def _strings(enum: "com.Obj", limit: int) -> List[str]:
    """Everything an IEnumString gives (up to `limit`)."""
    out: List[str] = []
    while len(out) < limit:
        item, got = c_void_p(), c_uint32()
        hr = enum.call(3, [c_uint32, POINTER(c_void_p), POINTER(c_uint32)], 1, ctypes.byref(item), ctypes.byref(got))
        if hr != 0 or got.value != 1:
            break
        out.append(_free_string(item.value))
    return out


def _factory() -> "com.Obj":
    out = c_void_p()
    com.check(_ole().CoCreateInstance(ctypes.byref(com.guid(CLSID_SPELL_CHECKER_FACTORY)), None, CLSCTX_INPROC_SERVER,
                                      ctypes.byref(com.guid(IID_SPELL_CHECKER_FACTORY)), ctypes.byref(out)), "start Windows' spell checker")
    return com.Obj(out, "ISpellCheckerFactory")


class _WindowsBackend:
    """ISpellChecker of Windows: `check` -> [(start, length, action, replacement)], `suggest` -> [word], `close`."""

    def __init__(self, language: str):
        self.language = language
        com.ensure_apartment()
        with com.Bag() as bag:
            factory = bag.add(_factory())
            supported = c_int32()
            com.check(factory.call(4, [c_wchar_p, POINTER(c_int32)], language, ctypes.byref(supported)), "ask which languages can be checked")
            if not supported.value:
                raise SpellError(f"Windows has no spelling dictionary for {language}. Add the language in Settings, Time and language, Language and region.")
            one = c_void_p()
            com.check(factory.call(5, [c_wchar_p, POINTER(c_void_p)], language, ctypes.byref(one)), "open the spell checker")
            self._obj: Optional[com.Obj] = com.Obj(one, "ISpellChecker")

    def check(self, text: str):
        out = []
        with com.Bag() as bag:
            errs = c_void_p()
            com.check(self._obj.call(4, [c_wchar_p, POINTER(c_void_p)], text, ctypes.byref(errs)), "check the spelling")
            enum = bag.add(com.Obj(errs, "IEnumSpellingError"))
            while len(out) < MAX_ISSUES:
                one = c_void_p()
                hr = enum.call(3, [POINTER(c_void_p)], ctypes.byref(one))
                if hr != 0 or not one.value:
                    break
                with com.Obj(one, "ISpellingError") as err:
                    start, length, action, repl = c_uint32(), c_uint32(), c_uint32(), c_void_p()
                    err.call_ok(3, [POINTER(c_uint32)], ctypes.byref(start), what="read an error")
                    err.call_ok(4, [POINTER(c_uint32)], ctypes.byref(length), what="read an error")
                    err.call_ok(5, [POINTER(c_uint32)], ctypes.byref(action), what="read an error")
                    err.call(6, [POINTER(c_void_p)], ctypes.byref(repl))
                    replacement = _free_string(repl.value) if repl.value else ""
                out.append((start.value, length.value, ACTIONS.get(action.value, "suggest"), replacement))
        return out

    def suggest(self, word: str):
        with com.Bag() as bag:
            e = c_void_p()
            com.check(self._obj.call(5, [c_wchar_p, POINTER(c_void_p)], word, ctypes.byref(e)), "ask for suggestions")
            return _strings(bag.add(com.Obj(e, "IEnumString")), MAX_SUGGESTIONS)

    def close(self):
        if self._obj is not None:
            self._obj.release()
            self._obj = None


def languages() -> List[str]:
    """The languages Windows can check, as tags ("en-US"); empty when it has none or this is not Windows."""
    if sys.platform != "win32":
        return []
    try:
        com.ensure_apartment()
        with com.Bag() as bag:
            factory = bag.add(_factory())
            e = c_void_p()
            if factory.call(3, [POINTER(c_void_p)], ctypes.byref(e)) < 0 or not e.value:
                return []
            return _strings(bag.add(com.Obj(e, "IEnumString")), 200)
    except Exception:
        return []


def default_language(have: Optional[List[str]] = None, system_tag: str = "") -> str:
    """The language to check in: the one the person's Windows is set to when it can be checked, otherwise the first one that can."""
    have = languages() if have is None else have
    tag = system_tag
    if not tag:
        try:
            from PySide6.QtCore import QLocale

            tag = QLocale.system().bcp47Name()
        except Exception:
            tag = ""
    for t in have:
        if t.lower() == tag.lower():
            return t
    base = tag.lower().split("-")[0]
    for t in have:
        if base and t.lower().split("-")[0] == base:
            return t
    return have[0] if have else (tag or "en-US")


def available() -> bool:
    return bool(languages())


_shared: Optional[Checker] = None
_failed_at: Optional[float] = None  # when the checker last failed to start (monotonic seconds)
RETRY_AFTER = 60.0  # a checker that could not be started is tried again after this long (COM not ready the first time, a language added in Windows Settings since)


def shared() -> Optional[Checker]:
    """The one checker the program uses for what is typed (made on first use, in the person's language); None where Windows has no dictionary (tried again
    a minute after a failure, and when the setting is switched on: see forget_failure)."""
    global _shared, _failed_at
    import time

    if _shared is None and (_failed_at is None or time.monotonic() - _failed_at >= RETRY_AFTER):
        try:
            import store

            if store.in_test_mode():  # (tests make the checkers they want themselves, and let go of them: no real one is kept alive for the whole run)
                return None
            _shared = Checker()
            _failed_at = None
        except Exception:
            _failed_at = time.monotonic()
    return _shared


def forget_failure():
    """The next call of shared() tries again whatever the last one did."""
    global _failed_at
    _failed_at = None


def forget_ignored():
    """The words the person chose to Ignore are forgotten (they were kept in memory only, for as long as a window of the program was open)."""
    if _shared is not None:
        _shared.forget_ignored()


def reset_shared():
    """For tests: let go of the shared checker and forget a failure."""
    global _shared, _failed_at
    if _shared is not None:
        _shared.close()
    _shared, _failed_at = None, None
