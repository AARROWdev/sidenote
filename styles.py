"""Saved styles (our own "style gallery"), favorites and themes. A style is a name, a tool and the properties that tool uses; a theme is a
palette of 4 to 8 colors and the styles made from it. Plain data, checked on every read: a damaged or hostile file gives defaults."""
from __future__ import annotations

import json
import re
import uuid
from typing import Dict, List, Optional, Tuple

from PySide6.QtGui import QColor

from document import ALIGNS, DASHES, END_STYLES, PIN_SHAPES, clean_shadow_dir

STYLE_TOOLS = ("pin", "arrow", "line", "box", "ellipse", "rounded", "highlight", "blur", "pen", "text")
MAX_PER_TOOL = 12
MAX_FAVORITES = 24
MAX_THEMES = 8
MIN_COLORS, MAX_COLORS = 4, 8
MAX_NAME = 40
MAX_FILE = 200_000
THEME_FORMAT = "snapjot-theme"
_THEME_FORMATS = (THEME_FORMAT, "sidenote-theme")  # (a theme exported before the program was renamed, 0.1)

_HEX = re.compile(r"#[0-9a-fA-F]{6}")

# which properties each tool has (the others mean nothing to it and are left out of its styles)
TOOL_KEYS: Dict[str, Tuple[str, ...]] = {
    "pin": ("color", "shape"),
    "arrow": ("color", "width", "opacity", "dash", "shadow", "shadow_dir", "start", "end"),
    "line": ("color", "width", "opacity", "dash", "shadow", "shadow_dir", "start", "end"),
    "box": ("color", "width", "opacity", "dash", "shadow", "shadow_dir", "fill"),
    "ellipse": ("color", "width", "opacity", "dash", "shadow", "shadow_dir", "fill"),
    "rounded": ("color", "width", "opacity", "dash", "shadow", "shadow_dir", "fill"),
    "highlight": ("color", "opacity", "shadow", "shadow_dir"),
    "blur": ("amount",),
    "magnify": ("color", "width", "opacity", "shadow", "shadow_dir"),
    "spotlight": ("opacity",),
    "pen": ("color", "width", "opacity", "dash", "shadow", "shadow_dir"),
    "text": ("color", "opacity", "shadow", "shadow_dir", "font", "size", "bold", "italic", "underline", "outline", "outline_w", "align", "bg"),
}


def _num(v, lo: float, hi: float) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):  # (a 400 digit number is too big for a float)
        return None
    return min(max(f, lo), hi) if f == f and abs(f) != float("inf") else None


def _clean_props(tool: str, raw) -> dict:
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for k in TOOL_KEYS.get(tool, ()):
        if k not in raw:
            continue
        v = raw[k]
        if k == "color" and isinstance(v, str) and _HEX.fullmatch(v):
            out[k] = v.lower()
        elif k == "width" and _num(v, 1, 60) is not None:
            out[k] = _num(v, 1, 60)
        elif k == "opacity" and _num(v, 0.1, 1) is not None:
            out[k] = _num(v, 0.1, 1)
        elif k == "shadow_dir" and clean_shadow_dir(v) == v:
            out[k] = v
        elif k == "dash" and v in DASHES:
            out[k] = v
        elif k in ("start", "end") and v in END_STYLES:
            out[k] = v
        elif k in ("shadow", "fill", "bold", "italic", "underline", "bg") and isinstance(v, bool):
            out[k] = v
        elif k == "shape" and v in PIN_SHAPES:
            out[k] = v
        elif k == "amount" and _num(v, 6, 40) is not None:
            out[k] = _num(v, 6, 40)
        elif k == "size" and _num(v, 6, 400) is not None:
            out[k] = _num(v, 6, 400)
        elif k == "outline_w" and _num(v, 0, 20) is not None:
            out[k] = _num(v, 0, 20)
        elif k == "outline" and isinstance(v, str) and (v == "auto" or v == "" or _HEX.fullmatch(v)):
            out[k] = v.lower()
        elif k == "align" and v in ALIGNS:
            out[k] = v
        elif k == "font" and isinstance(v, str):
            out[k] = v[:80]
    return out


_ID = re.compile(r"[A-Za-z0-9:_.\-]{1,80}")


def new_id() -> str:
    """A stable id for a style: it is the style's identity (a name can repeat, a place can move; an id does neither)."""
    return uuid.uuid4().hex[:12]


def legacy_id(tool: str, name: str) -> str:
    """The id of a person's own style saved before ids existed: the same every time it is read (tool and name are unique together)."""
    import hashlib

    return "o" + hashlib.sha1(f"{tool}|{name}".encode("utf-8")).hexdigest()[:16]


def has_legacy_ids(raw) -> bool:
    """True when a saved library has an own style or a favorite with no id (a file from before ids)."""
    if not isinstance(raw, dict):
        return False
    own = raw.get("styles") if isinstance(raw.get("styles"), dict) else {}
    items = [s for bucket in own.values() if isinstance(bucket, list) for s in bucket]
    items += [f for f in (raw.get("favorites") or []) if isinstance(f, dict)]
    return any(not (isinstance(s, dict) and isinstance(s.get("id"), str) and _ID.fullmatch(s.get("id"))) for s in items)


def migrate_favorite_ids(lib: dict) -> None:
    """Gives each favorite the id of the style it is a favorite of: the own style, else a theme's style, of the same tool, name and
    properties (a favorite saved before ids is matched this way, once; a second run finds the ids already there)."""
    own = [s for bucket in lib["styles"].values() for s in bucket]
    themed = [s for t in lib["themes"] for bucket in t["styles"].values() for s in bucket]
    for f in lib["favorites"]:
        match = next((s for s in own + themed if s["tool"] == f["tool"] and s["name"] == f["name"] and s["props"] == f["props"]), None)
        if match is None:
            match = next((s for s in own if s["tool"] == f["tool"] and s["name"] == f["name"]), None)
        if match is not None:
            f["id"] = match["id"]


def clean_style(raw) -> Optional[dict]:
    """{"id", "name", "tool", "props"} or None when it is not a usable style. A style with no usable id gets a new one."""
    if not isinstance(raw, dict) or raw.get("tool") not in STYLE_TOOLS:
        return None
    name = raw.get("name")
    name = name.replace("<", "").replace(">", "") if isinstance(name, str) else name  # (a name is shown as plain text: no tag can come in with it)
    name = " ".join(name.split())[:MAX_NAME] if isinstance(name, str) else ""
    props = _clean_props(raw["tool"], raw.get("props"))
    if not name or not props:
        return None
    sid = raw.get("id") if isinstance(raw.get("id"), str) and _ID.fullmatch(raw.get("id")) else legacy_id(raw["tool"], name)
    return {"id": sid, "name": name, "tool": raw["tool"], "props": props}


def clean_colors(raw) -> List[str]:
    if not isinstance(raw, list):
        return []
    out = []
    for c in raw:
        if isinstance(c, str) and _HEX.fullmatch(c) and c.lower() not in out:
            out.append(c.lower())
    return out[:MAX_COLORS]


def clean_theme(raw) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    name = name.replace("<", "").replace(">", "") if isinstance(name, str) else name  # (shown as plain text: no tag comes in with a name)
    name = " ".join(name.split())[:MAX_NAME] if isinstance(name, str) else ""
    colors = clean_colors(raw.get("colors"))
    if not name or len(colors) < MIN_COLORS:
        return None
    made = clean_styles_by_tool(raw.get("styles")) or theme_styles(colors)
    _theme_ids(name, made)
    return {"name": name, "colors": colors, "styles": made}


def _theme_ids(theme: str, by_tool: Dict[str, List[dict]]) -> None:
    """Each style of a theme gets an id made from the theme's name, its tool and its name: the same every time it is read, and not
    the id of one of the person's own styles."""
    import hashlib

    for tool, items in by_tool.items():
        for s in items:
            s["id"] = "t" + hashlib.sha1(f"{theme}|{tool}|{s['name']}".encode("utf-8")).hexdigest()[:16]


def clean_styles_by_tool(raw) -> Dict[str, List[dict]]:
    out: Dict[str, List[dict]] = {}
    if isinstance(raw, dict):
        for tool in STYLE_TOOLS:
            items = raw.get(tool)
            if isinstance(items, list):
                good = [s for s in (clean_style({**s, "tool": tool}) if isinstance(s, dict) else None for s in items[:MAX_PER_TOOL]) if s]
                if good:
                    out[tool] = good
    return out


def clean_library(raw) -> dict:
    """The whole styles file: {"styles": {tool: [...]}, "favorites": [...], "themes": [...], "active": theme name or ""}."""
    raw = raw if isinstance(raw, dict) else {}
    fav = [s for s in (clean_style(f) for f in (raw.get("favorites") or [])[:MAX_FAVORITES] if isinstance(f, dict)) if s]
    themes = [t for t in (clean_theme(t) for t in (raw.get("themes") or [])[:MAX_THEMES] if isinstance(t, dict)) if t]
    names = [t["name"] for t in themes]
    active = raw.get("active") if raw.get("active") in names else ""
    if OLD_STARTER_NAME in names and STARTER_NAME not in names:  # the starter theme saved before the rename takes the new name; its favorites follow it
        t = themes[names.index(OLD_STARTER_NAME)]
        before = [s["id"] for items in t["styles"].values() for s in items]
        t["name"] = STARTER_NAME
        _theme_ids(STARTER_NAME, t["styles"])
        moved = dict(zip(before, (s["id"] for items in t["styles"].values() for s in items)))  # (style by style, in order: two styles of one name are still two)
        for f in fav:
            if f.get("id") in moved:
                f["id"] = moved[f["id"]]
        active = STARTER_NAME if active == OLD_STARTER_NAME else active
    return {"styles": clean_styles_by_tool(raw.get("styles")), "favorites": fav, "themes": themes, "active": active}


def empty_library() -> dict:
    return clean_library({})


STARTER_NAME = "Snapjot starter"
OLD_STARTER_NAME = "Sidenote starter"  # (its name before the program was renamed: clean_library gives a saved one the new name)
# the eight colors of the starter (its dots, too): red (the default color), orange, yellow (the highlighter), green, blue, navy, black, white
STARTER_COLORS = ("#ff3b30", "#ff7a3d", "#ffd23f", "#34c759", "#2f7de1", "#1b3a6b", "#111111", "#ffffff")
STARTER_NAMES = {"#ff3b30": "Red", "#ff7a3d": "Orange", "#ffd23f": "Yellow", "#34c759": "Green", "#2f7de1": "Blue",
                 "#1b3a6b": "Navy", "#111111": "Black", "#ffffff": "White"}


def starter_styles() -> Dict[str, List[dict]]:
    """A full starter row for every tool (about eight each), made from the starter colors: what a first run's gallery shows."""
    def mk(tool, color, variant, **props):
        return {"name": f"{STARTER_NAMES[color]} {variant}", "tool": tool, "props": _clean_props(tool, {"color": color, **props})}

    red, orange, yellow, green, blue, navy, black, white = STARTER_COLORS
    out: Dict[str, List[dict]] = {}
    out["arrow"] = [mk("arrow", c, v, width=w, dash=d, end="arrow") for c, v, w, d in (
        (red, "arrow", 5, "solid"), (orange, "arrow", 5, "solid"), (blue, "arrow", 5, "solid"), (black, "arrow", 4, "solid"),
        (red, "dashed", 4, "dash"), (blue, "dashed", 4, "dash"), (green, "arrow", 5, "solid"), (navy, "thin", 2, "solid"))]
    out["line"] = [mk("line", c, v, width=w, dash=d) for c, v, w, d in (
        (red, "line", 4, "solid"), (black, "line", 3, "solid"), (blue, "line", 4, "solid"), (green, "line", 4, "solid"),
        (orange, "dashed", 4, "dash"), (navy, "dotted", 3, "dot"), (red, "thin", 2, "solid"), (black, "dashed", 3, "dash"))]
    out["box"] = [mk("box", c, v, width=w, dash=d, fill=f) for c, v, w, d, f in (
        (red, "box", 4, "solid", False), (orange, "box", 4, "solid", False), (blue, "box", 4, "solid", False),
        (black, "box", 3, "solid", False), (yellow, "filled", 4, "solid", True), (blue, "filled", 4, "solid", True),
        (red, "dashed", 3, "dash", False), (green, "dotted", 3, "dot", False))]
    out["ellipse"] = [mk("ellipse", c, v, width=w, dash=d, fill=f) for c, v, w, d, f in (
        (red, "oval", 4, "solid", False), (blue, "oval", 4, "solid", False), (orange, "oval", 4, "solid", False),
        (black, "oval", 3, "solid", False), (yellow, "filled", 4, "solid", True), (green, "filled", 4, "solid", True),
        (red, "dashed", 3, "dash", False), (navy, "dotted", 3, "dot", False))]
    out["rounded"] = [mk("rounded", c, v, width=w, dash=d, fill=f) for c, v, w, d, f in (
        (red, "rounded", 4, "solid", False), (blue, "rounded", 4, "solid", False), (orange, "rounded", 4, "solid", False),
        (black, "rounded", 3, "solid", False), (yellow, "filled", 4, "solid", True), (green, "filled", 4, "solid", True),
        (red, "dashed", 3, "dash", False), (navy, "dotted", 3, "dot", False))]
    out["highlight"] = [mk("highlight", c, v, opacity=o) for c, v, o in (
        (yellow, "highlight", 1.0), (green, "highlight", 1.0), (orange, "highlight", 1.0), (red, "highlight", 1.0),
        (blue, "highlight", 1.0), (yellow, "soft", 0.5), (green, "soft", 0.5), (orange, "soft", 0.5))]
    out["blur"] = [{"name": v.capitalize(), "tool": "blur", "props": _clean_props("blur", {"amount": a})}
                   for v, a in (("soft", 6), ("medium", 12), ("strong", 24), ("very strong", 36))]  # (a blur has no color: its names say how strong)
    out["pen"] = [mk("pen", c, v, width=w, opacity=o) for c, v, w, o in (
        (red, "pen", 4, 1.0), (black, "pen", 3, 1.0), (blue, "pen", 4, 1.0), (green, "pen", 4, 1.0),
        (red, "marker", 8, 0.6), (blue, "marker", 8, 0.6), (yellow, "marker", 8, 0.6), (navy, "thin", 2, 1.0))]
    # a text "box" is a solid box in the color with the letters in the contrasting color (what the mark draws): named so
    out["text"] = [mk("text", c, v, bold=b, bg=bg) for c, v, b, bg in (
        (black, "text", True, False), (red, "text", True, False), (blue, "text", True, False), (navy, "text", True, False),
        (red, "plain", False, False), (black, "box", True, True), (red, "box", True, True), (yellow, "box", True, True))]
    out["pin"] = [mk("pin", c, v, shape=s) for c, v, s in (
        (red, "pin", "circle"), (orange, "pin", "circle"), (yellow, "pin", "circle"), (green, "pin", "circle"),
        (blue, "pin", "circle"), (black, "pin", "square"), (red, "square", "square"), (navy, "pointed", "pointed"))]
    # the rest of each tool's row, up to twelve (the most a theme keeps per tool): more widths, dashes, fills and ends
    out["arrow"] += [mk("arrow", c, v, width=w, dash=d, end="arrow") for c, v, w, d in (
        (yellow, "arrow", 5, "solid"), (green, "dashed", 4, "dash"), (black, "thick", 8, "solid"), (navy, "thick", 8, "solid"))]
    out["line"] += [mk("line", c, v, width=w, dash=d) for c, v, w, d in (
        (yellow, "line", 4, "solid"), (orange, "thick", 8, "solid"), (green, "dashed", 4, "dash"), (blue, "dotted", 3, "dot"))]
    out["box"] += [mk("box", c, v, width=w, dash=d, fill=f) for c, v, w, d, f in (
        (green, "box", 4, "solid", False), (navy, "filled", 4, "solid", True), (orange, "dashed", 3, "dash", False),
        (black, "thick", 6, "solid", False))]
    out["ellipse"] += [mk("ellipse", c, v, width=w, dash=d, fill=f) for c, v, w, d, f in (
        (orange, "filled", 4, "solid", True), (black, "thick", 6, "solid", False), (navy, "dashed", 3, "dash", False),
        (green, "oval", 4, "solid", False))]
    out["rounded"] += [mk("rounded", c, v, width=w, dash=d, fill=f) for c, v, w, d, f in (
        (orange, "filled", 4, "solid", True), (black, "thick", 6, "solid", False), (navy, "dashed", 3, "dash", False),
        (blue, "filled", 4, "solid", True))]
    out["highlight"] += [mk("highlight", c, v, opacity=o) for c, v, o in (
        (red, "soft", 0.5), (blue, "soft", 0.5), (yellow, "strong", 0.8), (orange, "strong", 0.8))]
    out["pen"] += [mk("pen", c, v, width=w, opacity=o, dash=d) for c, v, w, o, d in (
        (orange, "pen", 4, 1.0, "solid"), (black, "marker", 8, 0.6, "solid"), (green, "marker", 8, 0.6, "solid"),
        (navy, "dashed", 3, 1.0, "dash"))]
    out["text"] += [mk("text", c, v, bold=b, bg=bg) for c, v, b, bg in (
        (orange, "text", True, False), (green, "text", True, False), (navy, "box", True, True), (blue, "plain", False, False))]
    out["pin"] += [mk("pin", c, v, shape=s) for c, v, s in (
        (blue, "square", "square"), (green, "square", "square"), (orange, "square", "square"), (green, "pointed", "pointed"))]
    out["blur"] += [{"name": v.capitalize(), "tool": "blur", "props": _clean_props("blur", {"amount": a})} for v, a in (("light", 8), ("heavy", 40))]
    return {tool: [s for s in items if s][:MAX_PER_TOOL] for tool, items in out.items()}


def starter_library() -> dict:
    """What a person has on the first run (no styles saved yet): the starter theme in use, so every tool opens on a full gallery."""
    lib = empty_library()
    theme = make_theme(STARTER_NAME, list(STARTER_COLORS))
    theme["styles"] = clean_styles_by_tool(starter_styles())
    _theme_ids(STARTER_NAME, theme["styles"])
    add_theme(lib, theme)
    lib["active"] = STARTER_NAME
    return lib


def styles_for(lib: dict, tool: str) -> List[dict]:
    """The gallery for a tool: the person's own styles, then the active theme's."""
    own = list(lib["styles"].get(tool, []))
    th = next((t for t in lib["themes"] if t["name"] == lib["active"]), None)
    return own + (list(th["styles"].get(tool, [])) if th else [])


def add_style(lib: dict, style: dict) -> bool:
    """Saves a style (a same-named one for that tool is replaced, and keeps its id, so its favorite follows it). False when the tool
    already has the most it may."""
    s = clean_style(style)
    if s is None:
        return False
    bucket = lib["styles"].setdefault(s["tool"], [])
    for n, old in enumerate(bucket):
        if old["name"] == s["name"]:
            s["id"] = old["id"]
            bucket[n] = s
            for f in lib["favorites"]:  # (the favorite of this style shows the look it has now)
                if f.get("id") == s["id"]:
                    f.update(name=s["name"], props=s["props"])
            return True
    if len(bucket) >= MAX_PER_TOOL:
        return False
    bucket.append(s)
    return True


def remove_style(lib: dict, tool: str, name: str) -> bool:
    bucket = lib["styles"].get(tool, [])
    keep = [s for s in bucket if s["name"] != name]
    if len(keep) == len(bucket):
        return False
    if keep:
        lib["styles"][tool] = keep
    else:
        lib["styles"].pop(tool, None)
    return True


def toggle_favorite(lib: dict, style: dict) -> bool:
    """Stars a style by its id (or takes the star off). Returns True when it is now a favorite; False when removed or when the list is full."""
    s = clean_style(style)
    if s is None:
        return False
    for n, f in enumerate(lib["favorites"]):
        if f.get("id") == s["id"]:
            del lib["favorites"][n]
            return False
    if len(lib["favorites"]) >= MAX_FAVORITES:
        return False
    lib["favorites"].append(s)
    return True


def is_favorite(lib: dict, style: dict) -> bool:
    return any(f.get("id") == style.get("id") for f in lib["favorites"])


def own_style(lib: dict, tool: str, sid: str) -> Optional[dict]:
    """The person's own style with this id, read from the library as it is now (None when it is not one of theirs)."""
    return next((s for s in lib["styles"].get(tool, []) if s.get("id") == sid), None)


def find_style(lib: dict, tool: str, sid: str) -> Optional[dict]:
    """A style by id, from the person's own list or from the active theme (None when neither has it)."""
    own = own_style(lib, tool, sid)
    if own is not None:
        return own
    th = next((t for t in lib["themes"] if t["name"] == lib["active"]), None)
    return next((s for s in (th["styles"].get(tool, []) if th else []) if s.get("id") == sid), None)


def move_style(lib: dict, tool: str, name: str, delta: int) -> bool:
    """Moves the person's own style of this name up or down (by its id)."""
    own = next((s for s in lib["styles"].get(tool, []) if s["name"] == name), None)
    return own is not None and move_style_by_id(lib, tool, own["id"], delta)


def remove_style_by_id(lib: dict, tool: str, sid: str) -> bool:
    """Deletes the person's own style with this id, and its favorite. False (and nothing changes) when it is not one of theirs."""
    bucket = lib["styles"].get(tool, [])
    keep = [s for s in bucket if s.get("id") != sid]
    if len(keep) == len(bucket):
        return False
    if keep:
        lib["styles"][tool] = keep
    else:
        lib["styles"].pop(tool, None)
    lib["favorites"] = [f for f in lib["favorites"] if f.get("id") != sid]
    return True


def move_style_by_id(lib: dict, tool: str, sid: str, delta: int) -> bool:
    """Moves the person's own style with this id up or down by `delta` places. False when it is not one of theirs or cannot move."""
    bucket = lib["styles"].get(tool, [])
    idx = next((n for n, s in enumerate(bucket) if s.get("id") == sid), -1)
    new = idx + delta
    if idx < 0 or not 0 <= new < len(bucket):
        return False
    bucket[idx], bucket[new] = bucket[new], bucket[idx]
    return True


def contrast_ink(color: str) -> str:
    return "#ffffff" if QColor(color).lightness() < 140 else "#111111"


def theme_styles(colors: List[str]) -> Dict[str, List[dict]]:
    """Styles for every tool made from a palette: the first colors for the main marks, the rest for fills, text boxes and highlights."""
    c = clean_colors(colors)
    if len(c) < MIN_COLORS:
        return {}
    at = lambda i: c[i % len(c)]
    def mk(tool, name, **props):
        return {"name": name, "tool": tool, "props": _clean_props(tool, props)}

    out = {
        "pin": [mk("pin", "Pin 1", color=at(0), shape="circle"), mk("pin", "Pin 2", color=at(1), shape="pointed"),
                mk("pin", "Pin 3", color=at(2), shape="square")],
        "arrow": [mk("arrow", "Arrow 1", color=at(0), width=5, end="arrow"), mk("arrow", "Arrow 2", color=at(1), width=4, end="arrow", dash="dash")],
        "line": [mk("line", "Line 1", color=at(0), width=4), mk("line", "Line 2", color=at(2), width=3, dash="dot")],
        "box": [mk("box", "Box 1", color=at(0), width=4), mk("box", "Box 2", color=at(1), width=4, fill=True, opacity=0.5),
                mk("box", "Box 3", color=at(2), width=3, dash="dash", shadow=True)],
        "ellipse": [mk("ellipse", "Ellipse 1", color=at(1), width=4), mk("ellipse", "Ellipse 2", color=at(3), width=4, fill=True, opacity=0.5)],
        "rounded": [mk("rounded", "Rounded 1", color=at(2), width=4), mk("rounded", "Rounded 2", color=at(0), width=3, fill=True, opacity=0.6)],
        "highlight": [mk("highlight", "Highlight 1", color=at(2)), mk("highlight", "Highlight 2", color=at(3))],
        "blur": [mk("blur", "Soft", amount=10), mk("blur", "Strong", amount=24)],
        "pen": [mk("pen", "Pen 1", color=at(0), width=4), mk("pen", "Pen 2", color=at(1), width=8, opacity=0.6)],
        "text": [mk("text", "Text 1", color=at(0), bold=True, bg=True), mk("text", "Text 2", color=at(1), bold=False, bg=True, size=20),
                 mk("text", "Text 3", color=at(2), bold=True, bg=False, outline="auto", outline_w=2)],
    }
    return out


def make_theme(name: str, colors: List[str]) -> Optional[dict]:
    return clean_theme({"name": name, "colors": colors})


def add_theme(lib: dict, theme: dict) -> bool:
    t = clean_theme(theme)
    if t is None:
        return False
    for n, old in enumerate(lib["themes"]):
        if old["name"] == t["name"]:
            lib["themes"][n] = t
            return True
    if len(lib["themes"]) >= MAX_THEMES:
        return False
    lib["themes"].append(t)
    return True


def remove_theme(lib: dict, name: str) -> bool:
    keep = [t for t in lib["themes"] if t["name"] != name]
    if len(keep) == len(lib["themes"]):
        return False
    lib["themes"] = keep
    if lib["active"] == name:
        lib["active"] = ""
    return True


def active_colors(lib: dict) -> List[str]:
    th = next((t for t in lib["themes"] if t["name"] == lib["active"]), None)
    return list(th["colors"]) if th else []


def export_theme(theme: dict) -> str:
    return json.dumps({"format": THEME_FORMAT, "version": 1, **theme}, indent=1)


def import_theme(text: str) -> Tuple[Optional[dict], str]:
    """A theme from the text of a theme file: (theme, "") or (None, why not)."""
    if len(text) > MAX_FILE:
        return None, "That file is too big to be a theme."
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError):  # (a file of 150000 "[" is nested too deeply to read)
        return None, "That is not a theme file."
    if not isinstance(raw, dict) or raw.get("format") not in _THEME_FORMATS:
        return None, "That is not a Snapjot theme file."
    t = clean_theme(raw)
    return (t, "") if t else (None, "That theme file has no name or fewer than 4 colors.")
