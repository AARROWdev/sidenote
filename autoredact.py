"""Finding details in a picture that a person usually does not want to share: emails, phone numbers, card numbers, ID numbers, IP
addresses and web addresses. It works on the words the text recognition found (ocr.py), entirely on this computer.

It only FINDS. Nothing is redacted here: the editor shows every match, the person ticks the ones to hide, and only those go through
the normal Redact (which destroys the pixels and passes the one gate). A detail the reading missed, or split in a way not recognized,
is not found, so the dialog says that a person still has to look at the whole picture.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QRect

KINDS: Dict[str, str] = {"card": "Card numbers", "cardish": "Long numbers that look like cards (check digit wrong: may be a misread)", "id": "ID numbers", "email": "Email addresses", "url": "Web addresses",
                         "ip": "IP addresses", "phone": "Phone numbers"}
PRIORITY = ["id", "card", "cardish", "ip", "email", "url", "phone"]  # when two matches overlap, the earlier kind keeps the text
PAD = 3  # pixels added round a box, so the edge of a letter is not left
LIMITS = ("This only finds what Windows can read. Text that is small, tilted or turned, in a monospace font, very faint or cut off at an "
          "edge may be missed or read wrongly, and a number read with a wrong digit may be covered only in part. Look over the whole "
          "picture yourself before you share it.")


@dataclass
class Match:
    kind: str
    text: str
    rect: QRect

    @property
    def label(self) -> str:
        return KINDS[self.kind]


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _iban_ok(text: str) -> bool:
    s = re.sub(r"\s", "", text).upper()
    if not 15 <= len(s) <= 34 or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", s):
        return False
    moved = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


_RUN = re.compile(r"(?<!\d)\d(?:[ .\-]{0,2}\d)*(?!\d)")  # digits with spaces, dashes or dots between them, whatever stands beside the run
MAX_RUN_DIGITS = 40


def card_spans(text: str) -> List[Tuple[int, int, bool]]:
    """(start, end, checked) of every card number in `text`: a run of 13 to 19 digits that passes the check digit (checked=True), found
    inside longer runs of digits and separators (an expiry date, an order number, a year or a label beside it makes no difference), or,
    when a run has the shape of a card number but fails the check (a misread digit, say), the whole run with checked=False."""
    out: List[Tuple[int, int, bool]] = []
    for run in _RUN.finditer(text):
        s0 = run.start()
        digits = [(s0 + i, c) for i, c in enumerate(run.group()) if c.isdigit()]
        n = len(digits)
        if n < 13 or n > MAX_RUN_DIGITS:
            continue
        # where the groups of the run start and end (in digits)
        starts, ends = [0], []
        for k in range(1, n):
            if digits[k][0] - digits[k - 1][0] > 1:  # a separator lies between these two digits
                starts.append(k)
                ends.append(k)
        ends.append(n)
        string = "".join(c for _p, c in digits)

        def good(a, b):
            part = string[a:b]
            return 13 <= len(part) <= 19 and len(set(part)) > 1 and _luhn(part)

        wins = [(a, b) for a in starts for b in ends if good(a, b)]  # aligned with the groups first
        if not wins:
            for L in (16, 15):  # then 16 or 15 digits glued to what is beside them (no space before a cvv, say): from the start or to the end of a group
                wins += [(a, a + L) for a in starts if a + L <= n and good(a, a + L)]
                wins += [(b - L, b) for b in ends if b - L >= 0 and good(b - L, b)]
        used: List[List[int]] = []  # windows that overlap are one detail: the box covers all of them (a neighbour that may be part is hidden too)
        for a, b in sorted(wins):
            if used and a < used[-1][1]:
                used[-1][1] = max(used[-1][1], b)
            else:
                used.append([a, b])
        for a, b in used:
            out.append((digits[a][0], digits[b - 1][0] + 1, True))
        if not used and 13 <= n <= 19 and len(set(string)) > 1:
            groups = [e - s for s, e in zip(starts, ends)]
            shaped = len(groups) == 1 or (len(groups) >= 3 and all(g in (4, 5, 6) for g in groups[:-1])) or groups[:1] == [4]
            if shaped:
                out.append((digits[0][0], digits[-1][0] + 1, False))
    return sorted(out)


def _ipv6(m: re.Match) -> bool:
    t = m.group()
    if t.count("::") > 1 or ":::" in t:
        return False
    groups = [g for g in t.split(":") if g]
    if not all(len(g) <= 4 and all(c in "0123456789abcdefABCDEF" for c in g) for g in groups):
        return False
    if "::" in t:
        return len(groups) >= 2 or t == "::1"
    return len(t.split(":")) == 8 and len(groups) == 8  # (a time such as 12:30:45 is never one)


def _phone(m: re.Match) -> bool:
    t = m.group()
    digits = re.sub(r"\D", "", t)
    if not 9 <= len(digits) <= 15:
        return False
    if not (t.startswith("+") or t.startswith("(") or re.search(r"[\s.()-]", t)):
        return False  # a bare run of digits is more often an order number than a phone number
    if re.fullmatch(r"\d{1,4}[.-]\d{1,2}[.-]\d{1,4}", t):
        return False  # a date
    return True


def _ip4(m: re.Match) -> bool:
    return all(int(p) <= 255 for p in m.group().split("."))


# (kind, pattern, check)
PATTERNS: List[Tuple[str, "re.Pattern", Optional[Callable[[re.Match], bool]]]] = [
    ("id", re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])"), lambda m: not m.group().startswith(("000", "666", "9")) and m.group()[4:6] != "00"),
    ("id", re.compile(r"(?<![\w])[A-CEGHJ-PR-TW-Z]{2}[ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D](?![\w])"), None),  # a UK National Insurance number
    ("id", re.compile(r"(?<![\w])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{2,4}){3,8}(?![\w])"), lambda m: _iban_ok(m.group())),
    ("ip", re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w]|\.\d)"), _ip4),
    ("ip", re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])"), _ipv6),
    ("email", re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"), None),
    ("url", re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.I), None),
    ("phone", re.compile(r"(?<![\w.])(?:\+?\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?\d{2,4}(?:[ .-]?\d{2,4}){2,4}(?![\w])"), _phone),
]
TRAILING = ".,;:!?)]}'\""


def find(words, kinds=None) -> List[Match]:
    """The details in `words` (ocr.Word list, in reading order): one Match per detail, with the box that covers the words it is in.
    `kinds` limits which kinds are looked for (default all). Matches are in reading order, none overlapping."""
    wanted = set(kinds) if kinds is not None else set(KINDS)
    # group into lines: words that overlap vertically by more than half belong together
    lines: List[list] = []
    for w in words:
        for ln in lines:
            ref = ln[0].rect
            overlap = min(ref.bottom(), w.rect.bottom()) - max(ref.top(), w.rect.top())
            if overlap > 0.5 * min(ref.height(), w.rect.height()):
                ln.append(w)
                break
        else:
            lines.append([w])
    found: List[Tuple[int, int, int, Match]] = []  # (line no., start, end, match)
    for ln_no, ln in enumerate(lines):
        ln.sort(key=lambda w: w.rect.x())
        text, spans, pos = "", [], 0
        for w in ln:
            if text:
                text += " "
                pos += 1
            spans.append((pos, pos + len(w.text), w))
            text += w.text
            pos += len(w.text)
        taken: List[Tuple[int, int, str]] = []
        for kind in PRIORITY:
            if kind not in wanted:
                continue
            if kind in ("card", "cardish"):  # found by their digits (see card_spans), not by one pattern
                for s, e, checked in card_spans(text):
                    if checked != (kind == "card") or any(s < te and ts < e for ts, te, _k in taken):
                        continue
                    hit = [w for ws, we, w in spans if ws < e and we > s]
                    if hit:
                        box = QRect()
                        for w in hit:
                            box = box.united(w.rect)
                        taken.append((s, e, kind))
                        found.append((ln_no, s, e, Match(kind, text[s:e], box.adjusted(-PAD, -PAD, PAD, PAD))))
                continue
            for k, pattern, check in PATTERNS:
                if k != kind:
                    continue
                for m in pattern.finditer(text):
                    s, e = m.start(), m.end()
                    if kind == "url":
                        while e > s and text[e - 1] in TRAILING:
                            e -= 1
                        if e - s < 5:
                            continue
                    if check is not None and not check(m):
                        continue
                    if any(s < te and ts < e for ts, te, _k in taken):
                        continue  # the text is already part of a more specific detail
                    hit = [w for ws, we, w in spans if ws < e and we > s]
                    if not hit:
                        continue
                    box = QRect()
                    for w in hit:
                        box = box.united(w.rect)
                    box = box.adjusted(-PAD, -PAD, PAD, PAD)
                    taken.append((s, e, kind))
                    found.append((ln_no, s, e, Match(kind, text[s:e], box)))
    found.sort(key=lambda t: (t[3].rect.y(), t[3].rect.x()))
    return [m for _l, _s, _e, m in found]
