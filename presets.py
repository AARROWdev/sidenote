"""Capture presets: a saved way of capturing (what to take, the wait, effects to put on it, where it goes, its own hotkey).

Only data and its checking live here, so the settings file (and a preset file from somewhere else) can be read without trusting it: anything that is
not as expected is dropped or replaced by a safe value.
"""
from __future__ import annotations

import json
from typing import Dict, List

MAX_PRESETS = 60
MENU_FIRST = 12  # a menu lists this many presets itself; any more are under "More presets", in pages of MENU_PAGE
MENU_PAGE = 12
MAX_NAME = 30
MODES = (("region", "An area"), ("screen", "The whole screen"), ("window", "A window"), ("scroll", "A scrolling window"), ("hscroll", "A window scrolling sideways"), ("panorama", "A window I scroll myself"),
         ("menu", "An open menu"),
         ("multiarea", "Several areas in one picture"),
         ("freehand", "A freehand shape"),
         ("scroll2d", "A window scrolling both ways"), ("repeat", "The same as last time"))
OUTPUTS = (("editor", "Open in the editor"), ("clipboard", "Copy to the clipboard"), ("file", "Save a file in the pictures folder"))
# the effects a preset can add, in the order they are applied: key -> (label, the settings the effect is called with)
EFFECT_CHOICES: Dict[str, tuple] = {  # (color first, then the shape of the edge, then what goes round the outside)
    "sharpen": ("Sharpen", {"amount": 50}),
    "grayscale": ("Black and white", {}),
    "sepia": ("Sepia", {}),
    "round_corners": ("Rounded corners", {"radius": 16}),
    "torn_edge": ("A torn edge", {"size": 14}),
    "border": ("A border", {"width": 2}),
    "shadow": ("A drop shadow", {"size": 16}),
}
MAX_EFFECTS = len(EFFECT_CHOICES)


def effect_calls(preset: dict):
    """[(effect name, its settings)] in the order a preset applies them (the order of EFFECT_CHOICES, whatever order they were ticked in:
    a shadow always comes after a border, never under it)."""
    chosen = set(preset.get("effects", []))
    return [(k, dict(v[1])) for k, v in EFFECT_CHOICES.items() if k in chosen]


def blank(n: int = 1) -> dict:
    return {"name": f"Preset {n}", "mode": "region", "delay": 0, "effects": [], "output": "editor", "hotkey": ""}


def clean(raw) -> dict | None:
    """One preset made safe, or None when it is not a preset at all."""
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    name = " ".join("".join(c for c in name if (c.isprintable() or c.isspace()) and c not in "<>").split())[:MAX_NAME] if isinstance(name, str) else ""  # (no control or direction-changing characters, no angle brackets: a name is shown as plain text, never read as a tag)
    mode = raw.get("mode") if isinstance(raw.get("mode"), str) and raw.get("mode") in dict(MODES) else "region"  # (a list or a dict from a file is not even hashable)
    output = raw.get("output") if isinstance(raw.get("output"), str) and raw.get("output") in dict(OUTPUTS) else "editor"
    delay = raw.get("delay")
    delay = min(max(delay, 0), 30) if isinstance(delay, int) and not isinstance(delay, bool) else 0
    effects = raw.get("effects")
    effects = [e for e in EFFECT_CHOICES if isinstance(effects, list) and e in effects]
    hotkey = raw.get("hotkey")
    hotkey = hotkey.strip() if isinstance(hotkey, str) and len(hotkey.strip()) <= 40 else ""
    return {"name": name or "Preset", "mode": mode, "delay": delay, "effects": effects, "output": output, "hotkey": hotkey}


def clean_list(raw) -> List[dict]:
    out: List[dict] = []
    for r in raw if isinstance(raw, list) else []:
        p = clean(r)
        if p is not None:
            out.append(p)
        if len(out) >= MAX_PRESETS:
            break
    return out


def menu_plan(count: int):
    """How a menu lists `count` presets: (how many are listed directly, [(title, first, end)] for the "More presets" entry). One page is listed in
    "More presets" itself; several pages are submenus of it. Numbers are places in the list (the presets are `items[first:end]`)."""
    direct = min(max(count, 0), MENU_FIRST)
    rest = count - direct
    if rest <= 0:
        return direct, []
    if rest <= MENU_PAGE:
        return direct, [("More presets", direct, count)]
    return direct, [(f"Presets {a + 1} to {min(a + MENU_PAGE, count)}", a, min(a + MENU_PAGE, count)) for a in range(direct, count, MENU_PAGE)]


def hotkey_name(index: int) -> str:
    """The name a preset's hotkey is held under (its place in the list, from 1)."""
    return f"preset{index + 1}"


# ---- preset files (.snappresets): a few presets to give to another computer or keep as a copy ----
FILE_KIND = "snapjot-presets"
FILE_VERSION = 1
FILE_EXT = ".snappresets"
FILE_FILTER = "Snapjot presets (*.snappresets)"
OPEN_FILTER = "Snapjot presets (*.snappresets *.sidepresets)"  # (.sidepresets: a preset file from before the program was renamed, 0.1)
_FILE_KINDS = (FILE_KIND, "sidenote-presets")
MAX_FILE_BYTES = 200 * 1024  # a file bigger than this is not read at all
MAX_READ = 500  # the most entries looked at in one file (the rest are not presets Snapjot will ever add: the limit is MAX_PRESETS)


class FileError(ValueError):
    """A preset file that cannot be used: the message is a plain sentence for the person."""


def export_text(items) -> str:
    """The presets as the text of a .snappresets file: JSON, data only (a name, a way, a wait, effects, where it goes, a hotkey), with a version number."""
    return json.dumps({"format": FILE_KIND, "version": FILE_VERSION, "presets": clean_list(items)}, indent=1, ensure_ascii=False) + "\n"


def read_file(data: bytes) -> dict:
    """What a .snappresets file holds, made safe: {"presets": [clean presets], "skipped": entries that were not presets, "fixed": presets whose way, wait
    or destination was not understood and was replaced by the usual one}. The file is not trusted: too big, not UTF-8, not JSON, not ours, or from a newer
    version raises FileError; anything wrong inside it is dropped or replaced by a safe value, never used as it is."""
    if len(data) > MAX_FILE_BYTES:
        raise FileError(f"That file is too big to be a preset file (the most is {MAX_FILE_BYTES // 1024} KB).")
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except Exception:  # (not UTF-8, not JSON, nested too deep ...: all the same to the person)
        raise FileError("That is not a Snapjot preset file.") from None
    if not isinstance(doc, dict) or doc.get("format") not in _FILE_KINDS:
        raise FileError("That is not a Snapjot preset file.")
    version = doc.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise FileError("That is not a Snapjot preset file.")
    if version > FILE_VERSION:
        raise FileError("That file was made by a newer Snapjot. Update Snapjot to read it.")
    raw = doc.get("presets")
    if not isinstance(raw, list):
        raise FileError("That file has no presets in it.")
    out: List[dict] = []
    skipped = max(0, len(raw) - MAX_READ)
    fixed = 0
    for r in raw[:MAX_READ]:
        p = clean(r)
        if p is None:
            skipped += 1
            continue
        if any(k in r and r[k] != p[k] for k in ("mode", "output", "delay")):
            fixed += 1
        out.append(p)
    return {"presets": out, "skipped": skipped, "fixed": fixed}


def _free_name(name: str, used: set) -> str:
    """`name`, or "name 2", "name 3" ... when that is already taken (letters in any case count as the same; the name stays within MAX_NAME)."""
    if name.lower() not in used:
        return name
    n = 2
    while True:
        suffix = f" {n}"
        candidate = name[:MAX_NAME - len(suffix)].rstrip() + suffix
        if candidate.lower() not in used:
            return candidate
        n += 1


def merge(existing: List[dict], incoming: List[dict], taken=(), limit: int = MAX_PRESETS) -> dict:
    """What adding `incoming` presets to the `existing` ones does (nothing is changed here): {"added": the presets to add, "renamed": [(old, new)],
    "dropped": [(name, hotkey, why)] hotkeys that were left off, "left_out": how many did not fit in `limit`}. A name already used is made "Name 2".
    A hotkey that Snapjot cannot use, or that an action in `taken` or a preset already has, is left off (the preset is still added)."""
    import hotkeys

    used = {p["name"].lower() for p in existing}
    keys = [p["hotkey"] for p in existing if p["hotkey"]]
    taken = [t for t in taken if t]
    room = max(0, limit - len(existing))
    added, renamed, dropped = [], [], []
    for src in incoming[:room]:
        p = dict(src, effects=list(src["effects"]))
        name = _free_name(p["name"], used)
        if name != p["name"]:
            renamed.append((p["name"], name))
            p["name"] = name
        used.add(name.lower())
        spec = p["hotkey"]
        if spec:
            why = ""
            try:
                hotkeys.parse(spec)
            except ValueError:
                why = "it is not a combination Snapjot can use"
            else:
                if any(hotkeys.same(spec, t) for t in taken):
                    why = "an action of Snapjot already uses it"
                elif any(hotkeys.same(spec, k) for k in keys):
                    why = "another preset already uses it"
            if why:
                dropped.append((name, spec, why))
                p["hotkey"] = ""
            else:
                keys.append(spec)
        added.append(p)
    return {"added": added, "renamed": renamed, "dropped": dropped, "left_out": max(0, len(incoming) - room)}


def printable(text: str, limit: int = 40) -> str:
    """Text from a file shown in a question: no control, direction or other invisible characters (they could write lines of their own), at most `limit` long."""
    import unicodedata

    return "".join(c for c in str(text) if not unicodedata.category(c).startswith("C"))[:limit]


def describe_merge(result: dict, skipped: int = 0, fixed: int = 0, limit: int = MAX_PRESETS) -> str:
    """The plain sentences that say what an import will do (shown before anything is added)."""
    added = result["added"]
    lines = [f"{len(added)} preset(s) will be added: " + ", ".join(p["name"] for p in added[:8]) + (f" and {len(added) - 8} more." if len(added) > 8 else ".")] if added else []
    # a hotkey is a shortcut for every program while Snapjot runs: each kept one is named before anything is added
    lines += [f"“{p['name']}” takes the hotkey {printable(p['hotkey'])} (it works in every program while Snapjot runs)." for p in added if p.get("hotkey")]
    lines += [f"“{old}” is added as “{new}”, because that name is taken." for old, new in result["renamed"][:5]]
    if len(result["renamed"]) > 5:
        lines.append(f"{len(result['renamed']) - 5} more were renamed the same way.")
    lines += [f"“{name}” is added without its hotkey {printable(spec)}: {printable(why, 160)}." for name, spec, why in result["dropped"][:5]]
    if len(result["dropped"]) > 5:
        lines.append(f"{len(result['dropped']) - 5} more were added without their hotkey.")
    if result["left_out"]:
        left = result["left_out"]
        lines.append(f"Only {limit} presets fit, so {left} of the file's presets {'was' if left == 1 else 'were'} left out.")
    if skipped:
        lines.append("1 entry in the file was not a preset and was left out." if skipped == 1 else f"{skipped} entries in the file were not presets and were left out.")
    if fixed:
        lines.append(f"{fixed} preset(s) used a way or setting this Snapjot does not know; the usual one is used instead.")
    return "\n".join(lines)
