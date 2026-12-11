"""What the Library shows: the captures grouped (by date, program, tag) and searched, as plain data so it is tested without a window."""
from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")

# a facet is what the person picked in the tree: ("all",), ("recent",), ("date", year, month), ("app", name), ("tag", name), ("untagged",)
ALL = ("all",)
RECENT_DAYS = 7


def _local(ts: float):
    return time.localtime(ts or 0)


def build_facets(entries: List[dict], now: Optional[float] = None) -> List[Tuple[str, tuple, int]]:
    """The tree as a flat list of (label, facet, count), parents first. Dates are year > month, programs and tags are by name."""
    now = time.time() if now is None else now
    out: List[Tuple[str, tuple, int]] = [(f"All captures", ALL, len(entries))]
    recent = sum(1 for e in entries if now - (e.get("created") or 0) <= RECENT_DAYS * 86400)
    out.append((f"Last {RECENT_DAYS} days", ("recent",), recent))
    months: Dict[Tuple[int, int], int] = {}
    for e in entries:
        t = _local(e.get("created") or 0)
        months[(t.tm_year, t.tm_mon)] = months.get((t.tm_year, t.tm_mon), 0) + 1
    for year in sorted({y for y, _m in months}, reverse=True):
        out.append((str(year), ("date", year, 0), sum(c for (y, _m), c in months.items() if y == year)))
        for (y, m) in sorted((k for k in months if k[0] == year), reverse=True):
            out.append(("    " + MONTHS[m - 1], ("date", y, m), months[(y, m)]))
    apps: Dict[str, int] = {}
    tags: Dict[str, int] = {}
    untagged = 0
    for e in entries:
        apps[e.get("app") or ""] = apps.get(e.get("app") or "", 0) + 1
        for t in e.get("tags") or []:
            tags[t] = tags.get(t, 0) + 1
        if not e.get("tags"):
            untagged += 1
    for name in sorted(apps, key=lambda a: (a == "", a.lower())):
        out.append(("Program: " + (name or "unknown"), ("app", name), apps[name]))
    for name in sorted(tags):
        out.append(("Tag: " + name, ("tag", name), tags[name]))
    out.append(("Untagged", ("untagged",), untagged))
    return out


def in_facet(e: dict, facet: tuple, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    kind = facet[0]
    if kind == "all":
        return True
    if kind == "recent":
        return now - (e.get("created") or 0) <= RECENT_DAYS * 86400
    if kind == "date":
        t = _local(e.get("created") or 0)
        return t.tm_year == facet[1] and (facet[2] == 0 or t.tm_mon == facet[2])
    if kind == "app":
        return (e.get("app") or "") == facet[1]
    if kind == "tag":
        return facet[1] in (e.get("tags") or [])
    if kind == "untagged":
        return not e.get("tags")
    return True


def matches(e: dict, query: str) -> bool:
    """Every word of the query is somewhere in the capture's title, tags, program name or the words of its notes and text marks."""
    words = [w for w in (query or "").lower().split() if w]
    if not words:
        return True
    hay = " ".join([(e.get("title") or ""), " ".join(e.get("tags") or []), (e.get("app") or ""), (e.get("text") or "")]).lower()
    return all(w in hay for w in words)


def visible(entries: List[dict], facet: tuple = ALL, query: str = "", now: Optional[float] = None) -> List[dict]:
    return [e for e in entries if in_facet(e, facet, now) and matches(e, query)]
