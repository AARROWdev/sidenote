import json
import os

import pytest
from PySide6.QtWidgets import QFileDialog

import store
import styles
import styledialogs

COLORS = ["#d9480f", "#1971c2", "#2f9e44", "#f08c00"]


def _no_ids(by_tool):
    """The styles of a theme or a library without their ids (ids are checked on their own: see test_styles_have_stable_ids)."""
    return {tool: [{k: v for k, v in s.items() if k != "id"} for s in items] for tool, items in by_tool.items()}


def test_styles_have_stable_ids():
    """Every style has an id; a theme's ids are the same every time it is read; a saved-again style keeps its id."""
    lib = styles.starter_library()
    ids = [s["id"] for items in lib["themes"][0]["styles"].values() for s in items]
    assert len(ids) == len(set(ids)) and ids == [s["id"] for items in styles.starter_library()["themes"][0]["styles"].values() for s in items]
    mine = styles.empty_library()
    styles.add_style(mine, {"name": "A", "tool": "box", "props": {"color": "#123456"}})
    sid = mine["styles"]["box"][0]["id"]
    styles.add_style(mine, {"name": "A", "tool": "box", "props": {"color": "#654321"}})
    assert mine["styles"]["box"][0]["id"] == sid


def test_a_style_is_checked_and_only_keeps_what_its_tool_has():
    s = styles.clean_style({"name": "  Big   red ", "tool": "arrow", "props": {"color": "#FF0000", "width": 9999, "fill": True, "end": "round", "junk": 1, "dash": "zigzag"}})
    assert {k: v for k, v in s.items() if k != "id"} == {"name": "Big red", "tool": "arrow", "props": {"color": "#ff0000", "width": 60.0, "end": "round"}}  # no fill for an arrow, no bad dash
    for bad in (None, 5, {"name": "", "tool": "arrow", "props": {"color": "#ff0000"}}, {"name": "x", "tool": "nope", "props": {"color": "#ff0000"}},
                {"name": "x", "tool": "box", "props": {}}, {"name": "x", "tool": "box", "props": {"color": "red"}}):
        assert styles.clean_style(bad) is None
    t = styles.clean_style({"name": "t", "tool": "text", "props": {"size": float("nan"), "bold": "yes", "outline": "auto", "font": "x" * 500}})
    assert t["props"] == {"outline": "auto", "font": "x" * 80}


def test_saving_replacing_ordering_starring_and_deleting_styles():
    lib = styles.empty_library()
    mk = lambda n, c="#112233": {"name": n, "tool": "box", "props": {"color": c, "width": 3.0}}
    assert styles.add_style(lib, mk("A")) and styles.add_style(lib, mk("B"))
    assert styles.add_style(lib, mk("A", "#445566")) and [s["props"]["color"] for s in lib["styles"]["box"]] == ["#445566", "#112233"]  # replaced in place
    assert styles.move_style(lib, "box", "A", 1) and [s["name"] for s in lib["styles"]["box"]] == ["B", "A"]
    assert not styles.move_style(lib, "box", "A", 1) and not styles.move_style(lib, "box", "zzz", 1)
    own_a = lib["styles"]["box"][next(n for n, x in enumerate(lib["styles"]["box"]) if x["name"] == "A")]  # (the style as the library holds it: its id)
    assert styles.toggle_favorite(lib, own_a) and styles.is_favorite(lib, own_a) and not styles.toggle_favorite(lib, own_a)
    for n in range(styles.MAX_PER_TOOL):
        styles.add_style(lib, mk(f"n{n}"))
    assert not styles.add_style(lib, mk("one too many")) and len(lib["styles"]["box"]) == styles.MAX_PER_TOOL
    assert styles.remove_style(lib, "box", "B") and not styles.remove_style(lib, "box", "B")


def test_a_theme_makes_styles_for_every_tool_and_gives_its_colors():
    t = styles.make_theme("Autumn", COLORS)
    assert t["colors"] == COLORS and set(t["styles"]) == set(styles.STYLE_TOOLS)
    assert all(s["props"] for lst in t["styles"].values() for s in lst)
    assert {s["props"]["color"] for s in t["styles"]["arrow"]} <= set(COLORS)
    assert styles.make_theme("", COLORS) is None and styles.make_theme("x", COLORS[:3]) is None
    assert styles.make_theme("x", ["#ff0000", "#FF0000", "#00ff00", "#0000ff"]) is None  # duplicates do not count
    lib = styles.empty_library()
    assert styles.add_theme(lib, t)
    lib["active"] = "Autumn"
    assert styles.active_colors(lib) == COLORS and len(styles.styles_for(lib, "box")) == len(t["styles"]["box"])
    styles.add_style(lib, {"name": "mine", "tool": "box", "props": {"color": "#010203"}})
    assert styles.styles_for(lib, "box")[0]["name"] == "mine"  # the person's own come first
    for n in range(styles.MAX_THEMES + 3):
        styles.add_theme(lib, styles.make_theme(f"T{n}", COLORS))
    assert len(lib["themes"]) == styles.MAX_THEMES
    assert styles.remove_theme(lib, "Autumn") and lib["active"] == ""


def test_theme_files_round_trip_and_refuse_nonsense():
    t = styles.make_theme("Sea", COLORS)
    back, why = styles.import_theme(styles.export_theme(t))
    assert why == "" and back["name"] == "Sea" and back["colors"] == COLORS and _no_ids(back["styles"]) == _no_ids(t["styles"])
    for text in ("", "{", "[]", json.dumps({"format": "other"}), json.dumps({"format": styles.THEME_FORMAT, "name": "x", "colors": ["#ff0000"]}),
                 "x" * (styles.MAX_FILE + 1)):
        assert styles.import_theme(text)[0] is None
    hostile = json.dumps({"format": styles.THEME_FORMAT, "name": "H", "colors": COLORS,
                          "styles": {"box": [{"name": "a", "props": {"color": "javascript:1", "width": "abc"}}] * 100}})
    got, _ = styles.import_theme(hostile)
    assert _no_ids(got["styles"]) == _no_ids(styles.theme_styles(COLORS))  # nothing usable in the file's styles: the generated ones are used


def test_the_styles_file_survives_damage():
    assert store.load_styles() == styles.starter_library()  # (the first run: nothing saved, the starter theme in use)
    store.save_styles(styles.empty_library())
    assert store.load_styles() == styles.empty_library()
    lib = styles.empty_library()
    styles.add_style(lib, {"name": "A", "tool": "pen", "props": {"color": "#123456"}})
    store.save_styles(lib)
    assert store.load_styles()["styles"]["pen"][0]["name"] == "A"
    path = store.home() + "/styles.json"
    for text in ("{ not json", json.dumps({"styles": {"pen": "x"}, "favorites": 5, "themes": [None, 3], "active": 7}), " " * (store.MAX_STYLES_FILE + 10)):
        with open(path, "w") as f:
            f.write(text)
        assert store.load_styles() == styles.empty_library()


def test_the_theme_window_makes_uses_exports_and_imports_themes(tmp_path, monkeypatch):
    store.save_styles(styles.empty_library())  # (a library with no themes of its own: the starter is only for a first run)
    colors = iter(["#112233", "#445566"])
    dlg = styledialogs.ThemeDialog(ask_color=lambda cur: next(colors))
    dlg.name.setText("Mine")
    dlg.change_color(0)
    dlg.add_color()
    dlg.make()
    lib = store.load_styles()
    assert lib["active"] == "Mine" and lib["themes"][0]["colors"][0] == "#112233" and len(lib["themes"][0]["colors"]) == 5
    dlg.name.setText("")
    dlg.make()
    assert "name" in dlg.info.text().lower()
    dlg.list.setCurrentRow(0)
    target = tmp_path / "mine.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), "")))
    dlg.export()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(target), "")))
    dlg.delete()
    assert store.load_styles()["themes"] == []
    dlg.import_file()
    assert store.load_styles()["themes"][0]["name"] == "Mine" and store.load_styles()["active"] == ""
    dlg.list.setCurrentRow(0)
    dlg.use()
    assert store.load_styles()["active"] == "Mine"
    dlg.stop()
    assert store.load_styles()["active"] == ""
    bad = tmp_path / "bad.json"
    bad.write_text("nope")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(bad), "")))
    dlg.import_file()
    assert "not a theme" in dlg.info.text()


def test_theme_import_survives_deep_nesting_huge_numbers_and_odd_names():
    """a message for every kind of bad file, never an uncaught error."""
    import json as _json

    import styles

    for text in ("[" * 150000, '{"format": "sidenote-theme", "name": "x", "colors": ["#ffffff"] , "styles": {"box": [{"name": "a", "props": {"width": ' + "9" * 400 + "}}]}}",
                 "{" * 5000, "9" * 400, "null", "[]", ""):
        t, why = styles.import_theme(text)
        assert t is None and why
    ok = {"format": styles.THEME_FORMAT, "name": ["a", "a"], "colors": ["#111111", "#222222", "#333333", "#444444"]}
    assert styles.import_theme(_json.dumps(ok))[0] is None  # a list is not a name
    ok["name"] = "fine"
    ok["styles"] = {"box": [{"name": "w", "props": {"width": float("1e999") if False else 10 ** 400}}]}
    t, why = styles.import_theme(_json.dumps(ok))
    assert t is not None and t["name"] == "fine"  # the absurd number is dropped, the theme is kept
    assert styles.clean_style({"tool": "box", "name": ["x"], "props": {}}) is None


def test_the_starter_gives_every_tool_a_full_row_with_the_dots_and_the_yellow_highlighter():
    """a first run's gallery is a full row per tool (about eight, blur four), its dots include red, black and white, the default red is one
    of them, and the highlighter is yellow (not teal or navy)."""
    lib = styles.starter_library()
    th = next(t for t in lib["themes"] if t["name"] == lib["active"])
    for tool in ("pin", "arrow", "line", "box", "ellipse", "rounded", "highlight", "pen", "text"):
        assert len(th["styles"][tool]) >= 8, tool
    assert len(th["styles"]["blur"]) >= 4
    dots = styles.active_colors(lib)
    assert {"#ff3b30", "#111111", "#ffffff", "#ffd23f"} <= set(dots)  # (red, black, white and yellow are the dots)
    assert th["styles"]["highlight"][0]["props"]["color"] == "#ffd23f"
    assert all(s["props"].get("color") in dots for t in th["styles"].values() for s in t if "color" in s["props"])


def test_the_starter_names_say_what_they_draw():
    """a text "box" is named a box (solid in its color); a blur is named by its strength, not by a color it does not have."""
    lib = styles.starter_library()
    th = next(t for t in lib["themes"] if t["name"] == lib["active"])
    names = [s["name"] for s in th["styles"]["text"]]
    assert not any("on dark" in n or "on white" in n or "on yellow" in n for n in names)
    for s in th["styles"]["text"]:
        assert s["props"].get("bg") == (s["name"].endswith("box")), s["name"]
    assert [s["name"] for s in th["styles"]["blur"]][:4] == ["Soft", "Medium", "Strong", "Very strong"]


def _legacy_file(tmp_path):
    """The caller's file as an earlier Sidenote wrote it: styles with no ids, favorites with no ids, starred by name."""
    import json

    raw = {"styles": {"box": [{"name": "A", "tool": "box", "props": {"color": "#111111", "width": 2}},
                              {"name": "B", "tool": "box", "props": {"color": "#222222", "width": 2}}]},
           "favorites": [{"name": "B", "tool": "box", "props": {"color": "#222222", "width": 2}}],
           "themes": [], "active": ""}
    os.makedirs(store.home(), exist_ok=True)
    path = store.home() + "/styles.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f)
    return path


def test_an_old_file_keeps_its_stars_gets_stable_ids_once_and_then_works(tmp_path, monkeypatch):
    """a styles.json from before ids: after the first load its stars are there, the file is written with ids, two loads give the
    same ids, a second load writes nothing, and star, move and delete work on it."""
    import json

    path = _legacy_file(tmp_path)
    first = store.load_styles()
    b = next(s for s in first["styles"]["box"] if s["name"] == "B")
    assert styles.is_favorite(first, b)  # (the star is kept)
    assert not styles.is_favorite(first, next(s for s in first["styles"]["box"] if s["name"] == "A"))
    raw = json.load(open(path, encoding="utf-8"))
    assert all(isinstance(s.get("id"), str) for s in raw["styles"]["box"]) and all(isinstance(f.get("id"), str) for f in raw["favorites"])
    mtime = os.path.getmtime(path)
    second = store.load_styles()
    assert [s["id"] for s in second["styles"]["box"]] == [s["id"] for s in first["styles"]["box"]]  # (stable across loads)
    assert [f["id"] for f in second["favorites"]] == [f["id"] for f in first["favorites"]]
    assert os.path.getmtime(path) == mtime  # (idempotent: the second load wrote nothing)
    assert styles.is_favorite(second, b)
    lib = store.load_styles()
    assert styles.move_style_by_id(lib, "box", b["id"], -1)
    store.save_styles(lib)
    lib = store.load_styles()
    assert [s["name"] for s in lib["styles"]["box"]] == ["B", "A"]
    assert styles.remove_style_by_id(lib, "box", b["id"])
    store.save_styles(lib)
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["A"]
    assert store.load_styles()["favorites"] == []  # (the star goes with its style)


def test_an_old_favorite_of_a_theme_style_is_matched_to_the_theme_style(tmp_path):
    """a favorite of a theme's style (no id in the old file) is matched by tool, name and properties to that theme style."""
    import json

    lib = styles.starter_library()
    th = next(t for t in lib["themes"] if t["name"] == lib["active"])
    arrow = th["styles"]["arrow"][0]
    raw = {"styles": {}, "favorites": [{"name": arrow["name"], "tool": "arrow", "props": arrow["props"]}], "themes": json.loads(json.dumps(lib["themes"])),
           "active": lib["active"]}
    for t in raw["themes"]:
        for bucket in t["styles"].values():
            for s in bucket:
                s.pop("id", None)
    os.makedirs(store.home(), exist_ok=True)
    with open(store.home() + "/styles.json", "w", encoding="utf-8") as f:
        json.dump(raw, f)
    got = store.load_styles()
    assert got["favorites"][0]["id"] == arrow["id"]  # (the theme's own id, the one its style has)


def test_the_starter_row_is_a_full_set_per_tool_with_unique_names():
    """Each tool's starter row has its full set (twelve; blur six), each name is unique within its tool, and every
    color is one of the eight dots."""
    lib = styles.starter_library()
    th = next(t for t in lib["themes"] if t["name"] == lib["active"])
    for tool, items in th["styles"].items():
        assert len(items) == (6 if tool == "blur" else 12), (tool, len(items))
        names = [s["name"] for s in items]
        assert len(names) == len(set(names)), (tool, names)
    dots = set(styles.active_colors(lib))
    assert all(s["props"].get("color") in dots for items in th["styles"].values() for s in items if "color" in s["props"])
