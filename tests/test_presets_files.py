"""Preset files: export to a .sidepresets file and import from one. The file is not trusted: size, types, names, hotkeys and the limit are all checked, and
nothing in it is ever run. File names come from fakes of the file dialogs; nothing touches a real folder but the test's own."""
import json
import os

import pytest
from PySide6.QtWidgets import QDialogButtonBox

import hotkeys
import presetdialogs
import presets
import store


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "running_process_names", lambda: set())


def P(name="Docs", mode="screen", hotkey="", **kw):
    return presets.clean({"name": name, "mode": mode, "hotkey": hotkey, **kw})


def file_of(obj) -> bytes:
    return json.dumps(obj).encode("utf-8")


def good(items, version=1):
    return file_of({"format": "sidenote-presets", "version": version, "presets": items})


# ---- the file format ----
def test_the_file_is_json_with_a_format_a_version_and_only_the_known_fields():
    items = [P("One", "window", "Ctrl+Alt+Shift+1", delay=5, effects=["border", "shadow"], output="file"), P("Two")]
    text = presets.export_text(items)
    doc = json.loads(text)
    assert doc["format"] == "sidenote-presets" and doc["version"] == 1 and doc["presets"] == items
    assert set(doc) == {"format", "version", "presets"} and all(set(p) == {"name", "mode", "delay", "effects", "output", "hotkey"} for p in doc["presets"])
    assert presets.FILE_EXT == ".sidepresets" and "*.sidepresets" in presets.FILE_FILTER


def test_a_file_written_and_read_back_gives_the_same_presets_including_odd_names():
    items = [P("Café “quoted” 日本語"), P("A & B"), P("x" * 30, effects=list(presets.EFFECT_CHOICES)), P("Last", "panorama", "Ctrl+Alt+Shift+F24", delay=30, output="clipboard")]
    got = presets.read_file(presets.export_text(items).encode("utf-8"))
    assert got == {"presets": items, "skipped": 0, "fixed": 0}
    assert presets.read_file(b"\xef\xbb\xbf" + presets.export_text(items).encode("utf-8"))["presets"] == items  # (a file saved with a byte-order mark)
    assert presets.read_file(presets.export_text([]).encode("utf-8")) == {"presets": [], "skipped": 0, "fixed": 0}


def test_exporting_more_than_the_limit_writes_only_the_limit():
    assert len(json.loads(presets.export_text([P(f"Name{i}") for i in range(100)]))["presets"]) == 60


# ---- hostile files ----
@pytest.mark.parametrize("data", [
    b"", b"not json", b"\xff\xfe\x00bad bytes", b"[]", b"[1, 2, 3]", b"null", b"42", b'"text"', b"{}", b'{"format": "other", "version": 1, "presets": []}',
    b'{"format": "sidenote-presets"}', b'{"format": "sidenote-presets", "version": "1", "presets": []}', b'{"format": "sidenote-presets", "version": true, "presets": []}',
    b'{"format": "sidenote-presets", "version": 0, "presets": []}', b'{"format": "sidenote-presets", "version": 1.0, "presets": []}',
    b"[" * 150_000, b'{"a":' * 30_000, b"1" * 190_000,
])
def test_a_file_that_is_not_ours_is_refused_with_a_plain_sentence(data):
    with pytest.raises(presets.FileError) as e:
        presets.read_file(data)
    assert str(e.value) == "That is not a Sidenote preset file."


def test_a_file_without_a_list_of_presets_or_from_a_newer_sidenote_says_so():
    with pytest.raises(presets.FileError, match="no presets"):
        presets.read_file(file_of({"format": "sidenote-presets", "version": 1, "presets": {"a": 1}}))
    with pytest.raises(presets.FileError, match="newer Sidenote"):
        presets.read_file(good([], version=2))
    with pytest.raises(presets.FileError, match="newer Sidenote"):
        presets.read_file(good([], version=10 ** 30))


def test_a_file_over_two_hundred_kilobytes_is_refused_before_it_is_read():
    big = good([{"name": "x" * 100}] * 3000)
    assert len(big) > 200 * 1024
    with pytest.raises(presets.FileError, match="too big"):
        presets.read_file(big)
    assert len(presets.read_file(good([{"name": "x"}] * 100))["presets"]) == 100  # (a hundred is no problem to read; the limit is on adding)
    edge = good([P("a")], 1)
    padded = edge[:-1] + b" " * (200 * 1024 - len(edge)) + edge[-1:]  # exactly the limit
    assert len(padded) == 200 * 1024 and len(presets.read_file(padded)["presets"]) == 1
    with pytest.raises(presets.FileError, match="too big"):
        presets.read_file(padded + b" ")


def test_wrong_types_inside_the_file_are_dropped_or_made_safe_never_used():
    items = [1, "text", None, [1], True, {"name": 7, "mode": ["x"], "delay": "5", "effects": "all", "output": {"a": 1}, "hotkey": 12},  # (a list or a dict is not even a way)
             {"name": "Ok", "mode": "scheduled", "delay": 99, "effects": ["shadow", {"x": 1}, "format c:", "border"], "output": "everywhere", "hotkey": "x" * 60},
             {"name": "Line\nbreak\tand\x00nul‮RTL  gaps", "mode": "interval"}, {"name": "Fine", "mode": "hscroll", "delay": 4, "output": "clipboard"}]
    got = presets.read_file(good(items))
    assert got["skipped"] == 5 and got["fixed"] == 3
    names = [p["name"] for p in got["presets"]]
    assert names == ["Preset", "Ok", "Line break andnulRTL gaps", "Fine"]
    odd = got["presets"][1]
    assert odd == {"name": "Ok", "mode": "region", "delay": 30, "effects": ["border", "shadow"], "output": "editor", "hotkey": ""}
    assert got["presets"][0] == {"name": "Preset", "mode": "region", "delay": 0, "effects": [], "output": "editor", "hotkey": ""}
    assert got["presets"][3]["mode"] == "hscroll" and got["presets"][3]["delay"] == 4


def test_a_settings_file_with_a_list_or_a_dict_for_a_way_loads_instead_of_failing():
    os.makedirs(store.home(), exist_ok=True)
    with open(os.path.join(store.home(), "settings.json"), "w") as f:
        json.dump({"version": 1, "presets": [{"name": "A", "mode": ["x"], "output": {"a": 1}}, {"name": "B", "mode": {"k": 1}}]}, f)
    got = store.load_settings()["presets"]
    assert [(p["name"], p["mode"], p["output"]) for p in got] == [("A", "region", "editor"), ("B", "region", "editor")]


def test_nothing_in_a_file_is_ever_run_a_hostile_one_is_just_data():
    evil = [{"name": "__import__('os').system('calc')", "mode": "__import__('os')", "effects": ["__import__('os')"], "output": "os.system", "hotkey": "$(calc)"}]
    got = presets.read_file(good(evil))["presets"]
    assert got[0]["name"] == "__import__('os').system('calc')"[:30] and got[0]["mode"] == "region" and got[0]["effects"] == [] and got[0]["output"] == "editor"
    import inspect

    src = inspect.getsource(presets)
    assert "eval(" not in src and "exec(" not in src and "pickle" not in src and "import os" not in src  # (data in, data out: no code is built from a file)


def test_a_hundred_presets_in_a_file_are_read_in_full_and_added_only_up_to_the_limit():
    got = presets.read_file(good([{"name": f"Name{i}"} for i in range(100)]))
    assert len(got["presets"]) == 100
    r = presets.merge([], got["presets"], [])
    assert len(r["added"]) == 60 and r["left_out"] == 40 and r["added"][-1]["name"] == "Name59"
    r = presets.merge([P(f"E{i}") for i in range(55)], got["presets"], [])
    assert [p["name"] for p in r["added"]] == [f"Name{i}" for i in range(5)] and r["left_out"] == 95
    r = presets.merge([P(f"E{i}") for i in range(60)], got["presets"], [])
    assert r["added"] == [] and r["left_out"] == 100


def test_a_file_with_a_very_long_list_is_cut_at_five_hundred_entries():
    data = good([{"name": "a"}] * 5000)
    assert len(data) <= 200 * 1024
    got = presets.read_file(data)
    assert len(got["presets"]) == 500 and got["skipped"] == 4500


# ---- adding to what there is ----
def test_a_name_that_is_taken_gets_a_number_in_any_case_and_stays_within_thirty_characters():
    existing = [P("Docs"), P("docs 2"), P("x" * 30)]
    r = presets.merge(existing, [P("Docs"), P("DOCS"), P("Docs"), P("x" * 30), P("New"), P("new")], [])
    names = [p["name"] for p in r["added"]]
    assert names == ["Docs 3", "DOCS 4", "Docs 5", "x" * 28 + " 2", "New", "new 2"]
    assert all(len(n) <= presets.MAX_NAME for n in names)
    assert r["renamed"] == [("Docs", "Docs 3"), ("DOCS", "DOCS 4"), ("Docs", "Docs 5"), ("x" * 30, "x" * 28 + " 2"), ("new", "new 2")]
    assert len({n.lower() for n in names} | {p["name"].lower() for p in existing}) == len(names) + len(existing)


def test_a_hotkey_that_clashes_is_left_off_and_the_preset_is_still_added():
    existing = [P("Mine", hotkey="Ctrl+Alt+Shift+1")]
    incoming = [P("A", hotkey="PrintScreen"), P("B", hotkey="ctrl + alt + shift + 1"), P("C", hotkey="Q"), P("D", hotkey="Ctrl+Alt+Shift+2"), P("E", hotkey="alt+ctrl+shift+2"),
                P("F", hotkey="Win+Shift+S"), P("G", hotkey="Ctrl+Alt+Shift+3"), P("H")]
    incoming[5]["hotkey"] = "NoSuchKey+Z"
    r = presets.merge(existing, incoming, ["printscreen", "Ctrl+PrintScreen", ""])
    by = {p["name"]: p["hotkey"] for p in r["added"]}
    assert by == {"A": "", "B": "", "C": "", "D": "Ctrl+Alt+Shift+2", "E": "", "F": "", "G": "Ctrl+Alt+Shift+3", "H": ""}
    why = {name: w for name, _spec, w in r["dropped"]}
    assert why == {"A": "an action of Sidenote already uses it", "B": "another preset already uses it", "C": "it is not a combination Sidenote can use",
                   "E": "another preset already uses it", "F": "it is not a combination Sidenote can use"}
    assert [spec for _n, spec, _w in r["dropped"]][:2] == ["PrintScreen", "ctrl + alt + shift + 1"]


def test_the_hotkey_of_a_preset_that_does_not_fit_is_not_counted():
    r = presets.merge([P(f"E{i}") for i in range(59)], [P("In", hotkey="Ctrl+Alt+Shift+9"), P("Out", hotkey="Ctrl+Alt+Shift+8")], [])
    assert [p["name"] for p in r["added"]] == ["In"] and r["dropped"] == [] and r["left_out"] == 1


def test_merging_changes_nothing_that_was_passed_in():
    existing = [P("Docs", hotkey="Ctrl+Alt+Shift+1", effects=["border"])]
    incoming = [P("Docs", hotkey="Ctrl+Alt+Shift+1", effects=["shadow"])]
    before = json.dumps([existing, incoming])
    r = presets.merge(existing, incoming, [])
    r["added"][0]["effects"].append("sepia")
    assert json.dumps([existing, incoming]) == before


def test_the_sentences_that_say_what_an_import_will_do_are_plain_and_short_lists_stay_short():
    r = presets.merge([P("Docs", hotkey="Ctrl+Alt+Shift+1")], [P("Docs", hotkey="Ctrl+Alt+Shift+1"), P("Web")], [])
    text = presets.describe_merge(r, skipped=1, fixed=2)
    assert "2 preset(s) will be added: Docs 2, Web." in text and "“Docs” is added as “Docs 2”, because that name is taken." in text
    assert "“Docs 2” is added without its hotkey Ctrl+Alt+Shift+1: another preset already uses it." in text
    assert "1 entry in the file was not a preset and was left out." in text
    assert "2 preset(s) used a way or setting this Sidenote does not know" in text
    many = presets.merge([], [P(f"Same", hotkey="PrintScreen") for _ in range(20)], ["PrintScreen"])
    lines = presets.describe_merge(many).splitlines()
    assert len(lines) <= 14 and "more were renamed the same way" in presets.describe_merge(many) and "more were added without their hotkey" in presets.describe_merge(many)
    assert "Only 60 presets fit, so 40 of the file's presets were left out." in presets.describe_merge(presets.merge([], [P(f"Name{i}") for i in range(100)], []))
    twelve = presets.describe_merge(presets.merge([], [P(f"Name{i}") for i in range(12)], []))
    assert twelve == "12 preset(s) will be added: Name0, Name1, Name2, Name3, Name4, Name5, Name6, Name7 and 4 more."


# ---- the window ----
class Files:
    """The file dialogs and questions of the preset window, made up."""

    def __init__(self, dlg, save="", open_="", yes=True):
        self.said, self.asked, self.save, self.open_, self.yes = [], [], save, open_, yes
        self.saves = []
        dlg.ask_save = lambda suggested: self.saves.append(suggested) or self.save
        dlg.ask_open = lambda: self.open_
        dlg.confirm = lambda text: self.asked.append(text) or self.yes
        dlg.tell = lambda text: self.said.append(text)


def dialog(items=(), taken=(), **kw):
    d = presetdialogs.PresetsDialog(list(items), list(taken))
    return d, Files(d, **kw)


def test_export_all_writes_every_preset_to_the_chosen_file_and_adds_the_ending(qapp, tmp_path):
    items = [P("One", hotkey="Ctrl+Alt+Shift+1"), P("Two", "window"), P("Three")]
    d, f = dialog(items, save=str(tmp_path / "mine"))
    assert d.export_presets() is True
    path = tmp_path / "mine.sidepresets"
    assert path.exists() and not (tmp_path / "mine").exists() and f.saves == ["Sidenote presets.sidepresets"]
    assert presets.read_file(path.read_bytes())["presets"] == items and "3 preset(s)" in d.note.text() and f.said == []
    d2, f2 = dialog(save=str(tmp_path / "again.SIDEPRESETS"))  # (an ending in capitals is an ending)
    d2.items = [P("Z")]
    assert d2.export_presets() and (tmp_path / "again.SIDEPRESETS").exists() and not (tmp_path / "again.SIDEPRESETS.sidepresets").exists()


def test_export_this_one_writes_only_the_chosen_preset(qapp, tmp_path):
    d, f = dialog([P("One"), P("Two"), P("Three")], save=str(tmp_path / "x.sidepresets"))
    d.list.setCurrentRow(1)
    assert d.export_presets(selected_only=True)
    assert [p["name"] for p in presets.read_file((tmp_path / "x.sidepresets").read_bytes())["presets"]] == ["Two"]
    assert f.saves == ["Two.sidepresets"]


def test_a_canceled_export_or_an_empty_list_or_an_unwritable_place_writes_nothing_and_says_so(qapp, tmp_path):
    d, f = dialog([P("One")], save="")
    assert d.export_presets() is False and f.said == [] and list(tmp_path.iterdir()) == []
    e, g = dialog([], save=str(tmp_path / "e.sidepresets"))
    assert e.export_presets() is False and g.said == ["There are no presets to export."] and not (tmp_path / "e.sidepresets").exists()
    h, i = dialog([P("One")], save=str(tmp_path / "no such folder" / "h.sidepresets"))
    assert h.export_presets() is False and len(i.said) == 1 and i.said[0].startswith("The presets could not be saved:")


def test_a_failed_export_does_not_damage_a_file_that_was_there(qapp, tmp_path, monkeypatch):
    path = tmp_path / "keep.sidepresets"
    path.write_bytes(b"OLD")
    d, f = dialog([P("One")], save=str(path))
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("busy")))
    assert d.export_presets() is False and path.read_bytes() == b"OLD" and f.said and not [n for n in os.listdir(tmp_path) if n != "keep.sidepresets"]


def test_import_adds_after_the_ones_there_after_showing_what_will_be_added(qapp, tmp_path):
    path = tmp_path / "in.sidepresets"
    path.write_bytes(good([{"name": "Docs", "mode": "window"}, {"name": "New", "hotkey": "PrintScreen"}, {"name": "Other", "hotkey": "Ctrl+Alt+Shift+4"}]))
    d, f = dialog([P("Docs"), P("Mine")], taken=["PrintScreen"], open_=str(path))
    assert d.import_presets() is True
    assert [p["name"] for p in d.items] == ["Docs", "Mine", "Docs 2", "New", "Other"] and d.list.count() == 5 and d.list.currentRow() == 2
    assert d.items[0] == P("Docs") and d.items[2]["mode"] == "window" and d.items[3]["hotkey"] == "" and d.items[4]["hotkey"] == "Ctrl+Alt+Shift+4"
    assert len(f.asked) == 1 and "3 preset(s) will be added: Docs 2, New, Other." in f.asked[0] and "Docs 2" in f.asked[0] and "PrintScreen" in f.asked[0] and f.asked[0].endswith("Add them?")
    assert d.buttons.button(QDialogButtonBox.Ok).isEnabled() and [p["name"] for p in d.result_presets()] == ["Docs", "Mine", "Docs 2", "New", "Other"]


def test_saying_no_to_an_import_adds_nothing(qapp, tmp_path):
    path = tmp_path / "in.sidepresets"
    path.write_bytes(good([{"name": "New"}]))
    d, f = dialog([P("Mine")], open_=str(path), yes=False)
    assert d.import_presets() is False and [p["name"] for p in d.items] == ["Mine"] and len(f.asked) == 1


def test_a_canceled_open_or_a_bad_file_adds_nothing_and_says_why(qapp, tmp_path):
    d, f = dialog([P("Mine")], open_="")
    assert d.import_presets() is False and f.said == [] and f.asked == []
    bad = tmp_path / "bad.sidepresets"
    bad.write_bytes(b"MZ\x90\x00 not presets")
    d.ask_open = lambda: str(bad)
    assert d.import_presets() is False and f.said == ["That is not a Sidenote preset file."] and [p["name"] for p in d.items] == ["Mine"]
    huge = tmp_path / "huge.sidepresets"
    huge.write_bytes(b"x" * (200 * 1024 + 5))
    d.ask_open = lambda: str(huge)
    assert d.import_presets() is False and "too big" in f.said[-1]
    d.ask_open = lambda: str(tmp_path / "missing.sidepresets")
    assert d.import_presets() is False and f.said[-1].startswith("That file could not be read:")
    d.ask_open = lambda: str(tmp_path)  # (a folder)
    assert d.import_presets() is False and f.said[-1].startswith("That file could not be read:")


def test_a_file_with_nothing_to_add_says_so_and_asks_nothing(qapp, tmp_path):
    path = tmp_path / "empty.sidepresets"
    path.write_bytes(good([]))
    d, f = dialog([P("Mine")], open_=str(path))
    assert d.import_presets() is False and f.said == ["There are no presets in that file."] and f.asked == []
    path.write_bytes(good([1, 2, "x"]))
    assert d.import_presets() is False and "3 entries in the file were not presets" in f.said[-1] and f.asked == []


def test_import_into_a_full_list_adds_nothing_and_says_the_limit(qapp, tmp_path):
    path = tmp_path / "in.sidepresets"
    path.write_bytes(good([{"name": "New"}]))
    d, f = dialog([P(f"E{i}") for i in range(60)], open_=str(path))
    assert d.import_presets() is False and len(d.items) == 60
    assert f.said == ["Only 60 presets fit, so 1 of the file's presets was left out."] and f.asked == []


def test_import_of_a_hundred_presets_fills_the_list_to_sixty_and_tells_how_many_were_left(qapp, tmp_path):
    path = tmp_path / "in.sidepresets"
    path.write_bytes(good([{"name": f"Name{i}"} for i in range(100)]))
    d, f = dialog([P("Mine")], open_=str(path))
    assert d.import_presets() is True and len(d.items) == 60 and d.list.count() == 60 and not d.add_btn.isEnabled()
    assert "59 preset(s) will be added" in f.asked[0] and "Only 60 presets fit, so 41 of the file's presets were left out." in f.asked[0]


def test_a_file_exported_here_imports_into_an_empty_list_unchanged(qapp, tmp_path):
    items = [P("A", "region", "Ctrl+Alt+Shift+1", delay=3, effects=["sepia"], output="file"), P("B", "panorama", "", output="clipboard"), P("C & D")]
    d, f = dialog(items, save=str(tmp_path / "rt.sidepresets"))
    d.export_presets()
    e, g = dialog([], open_=str(tmp_path / "rt.sidepresets"))
    assert e.import_presets() and e.result_presets() == items and g.said == []


def test_the_dialog_has_the_buttons_and_the_real_file_dialogs_are_the_default(qapp):
    d = presetdialogs.PresetsDialog([], [])
    assert d.export_all_btn.text() == "Export all…" and d.export_one_btn.text() == "Export this one…" and d.import_btn.text() == "Import…"
    assert not d.export_all_btn.isEnabled() and not d.export_one_btn.isEnabled() and d.import_btn.isEnabled()
    d.add()
    assert d.export_all_btn.isEnabled() and d.export_one_btn.isEnabled()
    d.remove()
    assert not d.export_all_btn.isEnabled()
