"""Snapjot was called Sidenote before 0.2.0: the data folder moves at the first start with nothing lost, and every file made before the rename
(a project, a backup, a preset file, a theme) still opens. A double-clicked project file (either ending) opens in the running copy."""
import json
import os
import re
import zipfile
from pathlib import Path

import pytest

import archive
import handoff
import presets
import snapjot
import store
import styles
from document import Document

ROOT = Path(__file__).resolve().parent.parent


def _tree(folder):
    """Every file under a folder: relative path -> bytes."""
    out = {}
    for base, _dirs, files in os.walk(folder):
        for f in files:
            full = os.path.join(base, f)
            out[os.path.relpath(full, folder)] = open(full, "rb").read()
    return out


def _old_folder(tmp_path):
    """A data folder as Sidenote left it: captures, settings with paths into the folder, a stale lock, a log."""
    old = tmp_path / "Local" / "Sidenote"
    for cid in ("0123456789ab", "ba9876543210"):
        (old / "captures" / cid).mkdir(parents=True)
        (old / "captures" / cid / "doc.json").write_text(json.dumps({"id": cid, "title": "t " + cid}))
        (old / "captures" / cid / "base.png").write_bytes(b"\x89PNG fake " + cid.encode())
    (old / "printed").mkdir()
    (old / "printed" / "a.pdf").write_bytes(b"%PDF fake")
    settings = {"theme": 1, "printed_folder": str(old / "printed"), "save_folder": "D:\\Pictures", "nested": {"where": [str(old), "C:\\elsewhere"]},
                "other": str(old) + "-not-inside"}
    (old / "settings.json").write_text(json.dumps(settings))
    (old / "sidenote.lock").write_text("12345\nhost\nSidenote.exe\n")
    (old / "sidenote.log").write_text("old log\n")
    return old


def test_the_old_data_folder_becomes_the_new_one_with_nothing_lost(tmp_path):
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    before = _tree(old)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    assert not old.exists() and new.is_dir()
    after = _tree(new)
    for rel, data in before.items():
        if rel in ("settings.json", "sidenote.lock", "sidenote.log"):
            continue
        assert after[rel] == data, rel  # every capture and file, byte for byte
    assert "sidenote.lock" not in after  # (the old program's lock: it is not running)
    assert after["snapjot.log"] == before["sidenote.log"] and "sidenote.log" not in after
    s = json.loads(after["settings.json"])
    assert s["printed_folder"] == str(new / "printed")  # a path into the old folder points into the new one
    assert s["nested"]["where"] == [str(new), "C:\\elsewhere"]
    assert s["save_folder"] == "D:\\Pictures" and s["other"] == str(old) + "-not-inside"  # anything else is left as it was
    assert s["theme"] == 1


def test_the_library_place_is_pointed_into_the_new_folder(tmp_path):
    old = _old_folder(tmp_path)
    (old / "library_location.json").write_text(json.dumps({"captures": str(old / "mylib")}))
    new = tmp_path / "Local" / "Snapjot"
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    assert json.loads((new / "library_location.json").read_text())["captures"] == str(new / "mylib")


def test_nothing_moves_when_the_new_folder_is_there_or_there_is_no_old_one(tmp_path):
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    new.mkdir()
    before = _tree(old)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    assert _tree(old) == before and _tree(new) == {}  # (two folders are never merged)
    assert store.move_old_folder(str(tmp_path / "none"), str(tmp_path / "new2"), old_running=lambda: False) == ""
    assert not (tmp_path / "new2").exists()


def test_while_the_old_program_runs_nothing_moves_and_the_person_is_told(tmp_path):
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    before = _tree(old)
    why = store.move_old_folder(str(old), str(new), old_running=lambda: True)
    assert "Quit Sidenote" in why and not new.exists() and _tree(old) == before


def test_a_failed_move_changes_nothing_and_says_why(tmp_path, monkeypatch):
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    before = _tree(old)

    def refuse(a, b):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(store.os, "rename", refuse)
    why = store.move_old_folder(str(old), str(new), old_running=lambda: False)
    assert "could not move" in why and "Access is denied" in why
    assert not new.exists() and _tree(old) == before  # (the next start tries again)


def test_a_data_folder_set_by_hand_is_never_moved(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    old = _old_folder(tmp_path)
    assert os.environ.get("SNAPJOT_DATA")  # (the tests' own folder)
    assert store.move_old_folder() == "" and old.is_dir() and not (tmp_path / "Local" / "Snapjot").exists()


def test_the_start_moves_the_folder_before_anything_reads_it():
    src = (ROOT / "snapjot.py").read_text(encoding="utf-8")
    main = src[src.index("def main("):]
    assert main.index("store.move_old_folder()") < main.index("store.load_settings()") < main.index("os.makedirs(store.home()")


def test_a_project_file_from_before_the_rename_opens(tmp_path):
    from PySide6.QtGui import QImage

    im = QImage(40, 30, QImage.Format_ARGB32)
    im.fill(0xFF3366AA)
    d = Document(im)
    new = archive.save_project(d, str(tmp_path / ("now" + archive.PROJECT_EXT)))
    assert new.endswith(".snapjot")
    with zipfile.ZipFile(new) as z:
        assert json.loads(z.read("project.json"))["format"] == "snapjot-project"
        members = {n: z.read(n) for n in z.namelist()}
    members["project.json"] = json.dumps({"format": "sidenote-project", "version": 1}).encode()
    old = tmp_path / "before.sidenote"
    with zipfile.ZipFile(old, "w") as z:
        for n, b in members.items():
            z.writestr(n, b)
    doc, why = archive.load_project(str(old))
    assert doc is not None and why == "" and doc.base.size().width() == 40
    for p in ("a.snapjot", "b.SIDENOTE", "c.Snapjot", "d.sidenote"):
        assert archive.is_project_file(p)
    assert not archive.is_project_file("e.png") and not archive.is_project_file("f.sidenote.png")
    assert "*.snapjot" in archive.PROJECT_FILTER and "*.sidenote" in archive.PROJECT_FILTER


def test_a_backup_from_before_the_rename_restores(tmp_path, monkeypatch):
    from PySide6.QtGui import QImage

    im = QImage(20, 20, QImage.Format_ARGB32)
    im.fill(0xFF00AA00)
    store.save(Document(im))
    path = str(tmp_path / "b.zip")
    archive.write_backup(path)
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist()}
    head = json.loads(members["backup.json"])
    assert head["format"] == "snapjot-backup"
    head["format"] = "sidenote-backup"
    members["backup.json"] = json.dumps(head).encode()
    old = str(tmp_path / "old.zip")
    with zipfile.ZipFile(old, "w") as z:
        for n, b in members.items():
            z.writestr(n, b)
    monkeypatch.setenv("SNAPJOT_DATA", str(tmp_path / "fresh"))  # (restored into an empty library: a capture that is there already is not added again)
    added, *_ = archive.restore_backup(old)
    assert added == 1


def test_preset_and_theme_files_from_before_the_rename_open():
    doc = {"format": "sidenote-presets", "version": presets.FILE_VERSION, "presets": []}
    got = presets.read_file(json.dumps(doc).encode())
    assert got["presets"] == []
    assert "*.sidepresets" in presets.OPEN_FILTER and "*.snappresets" in presets.OPEN_FILTER and presets.FILE_EXT == ".snappresets"
    theme = {"name": "Old", "colors": ["#112233", "#445566", "#778899", "#aabbcc"]}
    t, why = styles.import_theme(json.dumps({"format": "sidenote-theme", "version": 1, **theme}))
    assert t is not None and why == "" and t["name"] == "Old"
    assert json.loads(styles.export_theme(theme))["format"] == "snapjot-theme"


def test_a_library_folder_made_before_the_rename_is_used_as_it_is(tmp_path):
    assert store.library_target(str(tmp_path / "Sidenote library")) == str(tmp_path / "Sidenote library")
    assert store.library_target(str(tmp_path / "Snapjot library")) == str(tmp_path / "Snapjot library")
    assert store.library_target(str(tmp_path / "x")) == os.path.join(str(tmp_path / "x"), "Snapjot library")


# ---- a double-clicked project file ----
def test_the_files_to_open_come_from_the_open_flag():
    assert snapjot._files_to_open(["--open", "C:\\a b\\x.sidenote"]) == ["C:\\a b\\x.sidenote"]
    assert snapjot._files_to_open(["--open"]) == [] and snapjot._files_to_open(["--open", "--editor"]) == []
    assert snapjot._files_to_open(["--editor"]) == []


def test_open_requests_are_taken_once_oldest_first_and_old_ones_are_dropped(tmp_path):
    folder = str(tmp_path)
    assert len(handoff.queue_open(["b.snapjot"], folder, now=1000.0)) == 1
    assert len(handoff.queue_open(["a.sidenote"], folder, now=999.0)) == 1
    got = handoff.take_opens(folder, now=1001.0)
    assert got == [os.path.abspath("a.sidenote"), os.path.abspath("b.snapjot")]
    assert handoff.take_opens(folder, now=1001.0) == []  # (each is opened once)
    handoff.queue_open(["late.snapjot"], folder, now=1000.0)
    assert handoff.take_opens(folder, now=1000.0 + handoff.OPEN_MAX_AGE_S + 5) == []  # a request nobody heard is not opened much later
    assert os.listdir(os.path.join(folder, handoff.OPEN_FOLDER)) == []


def test_a_broken_request_is_removed_and_not_opened(tmp_path):
    where = tmp_path / handoff.OPEN_FOLDER
    where.mkdir()
    (where / "1000-aaaa.json").write_text("{not json")
    (where / "1000-bbbb.json").write_text(json.dumps({"path": 5}))
    (where / "x-cccc.json").write_text(json.dumps({"path": "C:\\y.snapjot"}))
    assert handoff.take_opens(str(tmp_path), now=1.0) == []
    assert list(where.iterdir()) == []


def test_only_a_project_file_is_opened_from_a_request(monkeypatch):
    opened = []

    class Ctl:
        def open_project(self, p):
            opened.append(p)

    monkeypatch.setattr(handoff, "take_opens", lambda: ["C:\\a.sidenote", "C:\\b.exe", "C:\\c.snapjot"])
    snapjot._open_waiting(Ctl())
    assert opened == ["C:\\a.sidenote", "C:\\c.snapjot"]


def test_the_installer_opens_both_endings_with_the_open_flag():
    iss = (ROOT / "installer" / "snapjot.iss").read_text(encoding="utf-8")
    assert re.search(r'Subkey: "Software\\Classes\\\.snapjot"; ValueType: string; ValueName: ""; ValueData: "Snapjot\.Project"', iss)
    assert re.search(r'Subkey: "Software\\Classes\\\.sidenote"; ValueType: string; ValueName: ""; ValueData: "Snapjot\.Project"', iss)
    assert '"""{app}\\Snapjot.exe"" --open ""%1"""' in iss
    assert "ChangesAssociations=yes" in iss
    # the upgrade from the old name: same AppId, the old shortcuts and startup entry go, Restart Manager closes the old program
    assert "AppId={{6F1B2C7E-3A54-4D0B-9E21-5B7A8C4D1F36}" in iss and "UsePreviousAppDir=no" in iss
    for old in ("{autoprograms}\\Sidenote.lnk", "{autoprograms}\\Sidenote Editor.lnk", "{autodesktop}\\Sidenote.lnk", "{autodesktop}\\Sidenote Editor.lnk"):
        assert 'Type: files; Name: "%s"' % old in iss
    assert "RegDeleteValue(HKEY_CURRENT_USER, 'Software\\Microsoft\\Windows\\CurrentVersion\\Run', 'Sidenote');" in iss
    assert "RegisterExtraCloseApplicationsResource(False, OldDir + 'Sidenote.exe')" in iss


def test_the_starter_theme_saved_before_the_rename_takes_the_new_name_and_keeps_its_favorites():
    lib = styles.starter_library()
    raw = json.loads(json.dumps(lib))
    old_ids = {}
    for t in raw["themes"]:
        if t["name"] == styles.STARTER_NAME:
            t["name"] = styles.OLD_STARTER_NAME
            styles._theme_ids(styles.OLD_STARTER_NAME, t["styles"])
            first_tool = next(iter(t["styles"]))
            fav = dict(t["styles"][first_tool][0], tool=first_tool)
            old_ids[fav["id"]] = (first_tool, fav["name"])
    raw["active"] = styles.OLD_STARTER_NAME
    raw["favorites"] = [fav]
    got = styles.clean_library(raw)
    assert got["active"] == styles.STARTER_NAME and [t["name"] for t in got["themes"]] == [styles.STARTER_NAME]
    tool, name = old_ids[fav["id"]]
    new_id = next(s["id"] for s in got["themes"][0]["styles"][tool] if s["name"] == name)
    assert got["favorites"][0]["id"] == new_id and styles.is_favorite(got, dict(next(s for s in got["themes"][0]["styles"][tool] if s["name"] == name), tool=tool))
    assert styles.clean_library(got) == got  # (read again, it stays as it is)


# ---- the move's edges ----
def _junction(link, target):
    import subprocess

    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    assert r.returncode == 0, r


def test_a_link_above_the_old_folder_does_not_stop_the_move(tmp_path):
    """%LOCALAPPDATA% (or the profile) behind a junction: only the old folder itself is looked at, so the move still happens."""
    real = tmp_path / "real"
    real.mkdir()
    _junction(tmp_path / "J", real)
    old = _old_folder(real)
    before = _tree(old)
    old_via, new_via = tmp_path / "J" / "Local" / "Sidenote", tmp_path / "J" / "Local" / "Snapjot"
    assert store.has_link(str(old_via)) and not store._is_link(str(old_via))
    assert store.move_old_folder(str(old_via), str(new_via), old_running=lambda: False) == ""
    assert not old.exists() and _tree(real / "Local" / "Snapjot")["captures\\0123456789ab\\base.png"] == before["captures\\0123456789ab\\base.png"]
    assert store.old_folder_notice(str(old_via), str(new_via)) == ""


def test_an_old_folder_that_is_itself_a_link_is_left_and_the_person_is_told_at_each_start(tmp_path):
    target = _old_folder(tmp_path / "elsewhere")
    old, new = tmp_path / "Local" / "Sidenote", tmp_path / "Local" / "Snapjot"
    old.parent.mkdir()
    _junction(old, target)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    assert store._is_link(str(old)) and not new.exists()  # (a link is never moved or followed into a rename)
    why = store.old_folder_notice(str(old), str(new))
    assert "link" in why and str(old / "captures") in why and str(new / "captures") in why and "Quit" in why
    assert store.old_folder_notice(str(old), str(new)) == why  # (said again at the next start, until they are brought in)


def test_with_both_folders_there_nothing_is_merged_and_the_old_captures_are_named(tmp_path):
    """A rollback (Snapjot uninstalled, Sidenote used again, Snapjot reinstalled), or a run from source: the captures are not stranded without a word."""
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    (new / "captures" / "ffffffffffff").mkdir(parents=True)
    before = _tree(old)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    assert _tree(old) == before
    why = store.old_folder_notice(str(old), str(new))
    assert "a Snapjot folder was there already (" + str(new) + ")" in why and str(old / "captures") in why and str(new / "captures") in why
    for cid in os.listdir(old / "captures"):  # the person brings them in as told: nothing more is said
        os.rename(old / "captures" / cid, new / "captures" / cid)
    assert store.old_folder_notice(str(old), str(new)) == ""
    assert store.old_folder_notice(str(tmp_path / "none"), str(new)) == ""


def test_a_moved_library_place_in_the_old_folder_is_named_where_the_captures_really_are(tmp_path):
    old = _old_folder(tmp_path)
    lib = tmp_path / "D" / "Sidenote library"
    (lib / "0123456789ab").mkdir(parents=True)
    (old / "library_location.json").write_text(json.dumps({"captures": str(lib)}))
    new = tmp_path / "Local" / "Snapjot"
    new.mkdir()
    assert str(lib) in store.old_folder_notice(str(old), str(new))


def test_a_library_the_person_picked_in_the_old_folder_is_kept_while_both_folders_are_there(tmp_path):
    """Told where the old captures are, the person picks that folder as the library (and the old printed folder): later starts leave those paths."""
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    new.mkdir()
    picked = {"captures": str(old / "captures")}
    (new / "library_location.json").write_text(json.dumps(picked))
    (new / "settings.json").write_text(json.dumps({"printed_folder": str(old / "printed")}))
    for _ in range(2):
        assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
        assert json.loads((new / "library_location.json").read_text()) == picked
        assert json.loads((new / "settings.json").read_text())["printed_folder"] == str(old / "printed")
    assert store.old_folder_notice(str(old), str(new)) == ""  # (its captures are the library now: nothing to bring in)


def test_a_failed_repoint_does_not_stop_the_start_and_the_next_start_finishes_it(tmp_path, monkeypatch):
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    real_write = store._atomic_write

    def full_disk(path, data):
        raise OSError(28, "There is not enough space on the disk")

    monkeypatch.setattr(store, "_atomic_write", full_disk)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""  # (no crash: the folder is moved, the paths wait)
    assert not old.exists() and json.loads((new / "settings.json").read_text())["printed_folder"] == str(old / "printed")
    monkeypatch.setattr(store, "_atomic_write", real_write)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    assert json.loads((new / "settings.json").read_text())["printed_folder"] == str(new / "printed")


def test_a_start_ended_right_after_the_rename_is_finished_by_the_next(tmp_path):
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    os.rename(old, new)  # (the first start was ended here: nothing else was done)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == ""
    s = json.loads((new / "settings.json").read_text())
    assert s["printed_folder"] == str(new / "printed") and s["nested"]["where"] == [str(new), "C:\\elsewhere"]
    assert not (new / "sidenote.lock").exists() and (new / "snapjot.log").read_text() == "old log\n"
    once = _tree(new)
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == "" and _tree(new) == once  # (again: nothing changes)


def test_a_file_the_old_program_holds_open_stops_the_move_with_nothing_changed(tmp_path):
    """Sidenote starting while the move happens: a file it holds open makes the rename fail, and the folder is left whole."""
    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    before = _tree(old)
    with open(old / "captures" / "0123456789ab" / "base.png", "rb"):
        why = store.move_old_folder(str(old), str(new), old_running=lambda: False)
    assert "could not move" in why and "Nothing was changed" in why
    assert not new.exists() and _tree(old) == before
    assert store.move_old_folder(str(old), str(new), old_running=lambda: False) == "" and not old.exists()  # (the next start moves it)


def test_two_starts_at_once_take_turns_and_both_see_the_folder_moved(tmp_path):
    """The first start is slow between the rename and the repoint; the others wait for it and read the settings only once they point into the new folder."""
    import subprocess
    import sys

    old = _old_folder(tmp_path)
    new = tmp_path / "Local" / "Snapjot"
    code = ("import sys, json, time, os; sys.path.insert(0, %r); import store\n"
            "real = store._finish_move\n"
            "store._finish_move = lambda o, n: (time.sleep(1.5), real(o, n))\n"
            "out = store.move_old_folder(%r, %r, old_running=lambda: False)\n"
            "p = os.path.join(%r, 'settings.json')\n"
            "print(json.dumps([out, json.load(open(p))['printed_folder'] if os.path.exists(p) else None]))\n") % (str(ROOT), str(old), str(new), str(new))
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) for _ in range(4)]
    results = [p.communicate(timeout=120) for p in procs]
    for p, (out, err) in zip(procs, results):
        assert p.returncode == 0, err
        assert json.loads(out) == ["", str(new / "printed")], out
    assert not old.exists() and (new / "captures" / "0123456789ab" / "base.png").is_file()


def _run_main(tmp_path, local, prelude="", args=()):
    """snapjot.main in its own process, with %LOCALAPPDATA% in a temporary folder and no data folder set: the real start, up to the window
    (start_controller ends it with 7). Sentences are printed, not shown."""
    import subprocess
    import sys

    code = ("import sys; sys.path.insert(0, %r)\n"
            "import safetext, app\n"
            "safetext.plain_message = lambda parent, icon, title, text: print('SAID:' + text)\n"
            "def stop():\n    raise SystemExit(7)\n"
            "app.start_controller = stop\n"
            "%s\n"
            "import snapjot\nsys.exit(snapjot.main(%r))\n") % (str(ROOT), prelude, list(args))
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", "SNAPJOT_DATA", "SIDENOTE_DATA", "SIDENOTE_HOME")}
    env["LOCALAPPDATA"] = str(local)
    env["QT_QPA_PLATFORM"] = "offscreen"
    return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120, env=env)


def test_the_real_start_moves_the_old_folder_and_points_the_settings_into_the_new_one(tmp_path):
    old = _old_folder(tmp_path)
    local = tmp_path / "Local"
    before = _tree(old)
    r = _run_main(tmp_path, local, prelude="import store; store.old_program_running = lambda: False")
    assert r.returncode == 7, r
    assert "SAID:" not in r.stdout, r.stdout
    new = local / "Snapjot"
    assert not old.exists() and new.is_dir()
    after = _tree(new)
    assert all(after[k] == v for k, v in before.items() if k.startswith("captures"))
    assert json.loads(after["settings.json"])["printed_folder"] == str(new / "printed")
    assert after["snapjot.log"].startswith(before["sidenote.log"]) and "sidenote.lock" not in after


def test_the_real_start_refuses_while_the_old_program_runs_and_touches_nothing(tmp_path):
    old = _old_folder(tmp_path)
    local = tmp_path / "Local"
    before = _tree(old)
    r = _run_main(tmp_path, local, prelude="import store; store.old_program_running = lambda: True")
    assert r.returncode == 1, r
    assert "SAID:Snapjot is the new name of Sidenote, and Sidenote is still running." in r.stdout
    assert _tree(old) == before and not (local / "Snapjot").exists()


def test_the_real_start_with_both_folders_says_where_the_old_captures_are(tmp_path):
    old = _old_folder(tmp_path)
    local = tmp_path / "Local"
    (local / "Snapjot").mkdir()
    prelude = ("import store; store.old_program_running = lambda: False\n"
               "class C:\n    notices = []\n    problems = []\n"
               "def stop():\n    print('NOTICES:' + '|'.join(C.notices))\n    raise SystemExit(7)\n"
               "import app; app.start_controller = lambda: C\n"
               "import handoff\nclass L:\n    def __init__(self, *a, **k): pass\n    def attach(self, f): pass\n    def close(self): pass\n"
               "handoff.Listener = L\n"
               "C.show_library = C.show_capture_window = lambda *a: None\nC.tray = 1\n"
               "import PySide6.QtWidgets as W; W.QApplication.exec = lambda self: 7\n")
    r = _run_main(tmp_path, local, prelude=prelude)
    assert r.returncode == 7, r
    assert "SAID:Snapjot is the new name of Sidenote. Your Sidenote captures were not moved" in r.stdout and str(old / "captures") in r.stdout


def test_a_project_file_given_on_its_own_is_opened_and_typing_the_old_ending_keeps_it():
    assert snapjot._files_to_open(["C:\\x\\a.sidenote"]) == ["C:\\x\\a.sidenote"]  # (Open with, a file dropped on the icon)
    assert snapjot._files_to_open(["C:\\x\\b.SNAPJOT", "--editor"]) == ["C:\\x\\b.SNAPJOT"]
    assert snapjot._files_to_open(["C:\\x\\c.png"]) == [] and snapjot._files_to_open(["--open", "C:\\x\\c.png"]) == ["C:\\x\\c.png"]
    src = (ROOT / "editor.py").read_text(encoding="utf-8")
    assert "if not archive.is_project_file(path):  # (a name typed with the old ending" in src


def test_a_start_that_cannot_hand_over_takes_its_requests_back(tmp_path):
    folder = str(tmp_path)
    mine = handoff.queue_open(["a.snapjot", "b.sidenote"], folder)
    assert len(mine) == 2 and all(os.path.isfile(m) for m in mine)
    handoff.cancel_opens(mine)
    assert handoff.take_opens(folder) == []
    src = (ROOT / "snapjot.py").read_text(encoding="utf-8")
    assert 'if taken != "handed":\n            handoff.cancel_opens(queued)' in src


def test_a_request_waits_for_a_busy_window_for_a_while(tmp_path):
    folder = str(tmp_path)
    handoff.queue_open(["slow.snapjot"], folder, now=1000.0)
    assert handoff.take_opens(folder, now=1000.0 + 300) == [os.path.abspath("slow.snapjot")]  # (five minutes of a blocked window: still opened)
    handoff.queue_open(["crashed.snapjot"], folder, now=1000.0)
    assert handoff.take_opens(folder, now=1000.0 + 660) == []  # (left by a start that crashed: not opened at a much later start)


def test_a_real_second_start_hands_its_file_to_the_running_copy(tmp_path):
    """Two processes: this one listens as the running copy's Editor; the other queues a project file and asks, as a double click does."""
    import subprocess
    import sys

    from PySide6.QtWidgets import QApplication

    data = str(tmp_path / "data")
    os.makedirs(data)
    name = handoff.event_name(data, editor=True)
    QApplication.instance() or QApplication([])
    ln = handoff.Listener(name)
    got = []
    ln.attach(lambda: got.extend(handoff.take_opens(data)))
    project = str(tmp_path / "from before.sidenote")
    code = ("import sys; sys.path.insert(0, %r); import handoff\n"
            "q = handoff.queue_open([%r], %r)\n"
            "sys.exit(0 if len(q) == 1 and handoff.ask_running(0, %r, wait_s=0, editor=True) else 3)\n") % (str(ROOT), project, data, name)
    try:
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r
        import time

        end = time.monotonic() + 5
        while not got and time.monotonic() < end:
            QApplication.instance().processEvents()
            time.sleep(0.01)
        assert got == [project]
    finally:
        ln.close()


def test_favorites_of_two_same_named_styles_of_the_old_starter_each_follow_their_own():
    raw = json.loads(json.dumps(styles.starter_library()))
    t = raw["themes"][0]
    t["name"] = styles.OLD_STARTER_NAME
    tool = next(iter(t["styles"]))
    twin = json.loads(json.dumps(t["styles"][tool][0]))
    t["styles"][tool].insert(1, twin)  # (a second style of the same name in one tool)
    styles._theme_ids(styles.OLD_STARTER_NAME, t["styles"])
    raw["favorites"] = [dict(t["styles"][tool][1], tool=tool)]
    got = styles.clean_library(raw)
    mine = got["themes"][0]["styles"][tool]
    assert got["themes"][0]["name"] == styles.STARTER_NAME and got["favorites"][0]["id"] == mine[1]["id"]
