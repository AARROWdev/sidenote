"""the library folder is given to the signed-in account by its SID, with Windows' own icacls, and a folder Windows did not confirm is
not used as the library."""
import subprocess

import store


class Done:
    def __init__(self, code):
        self.returncode = code
        self.stdout = ""  # (a listing of the ACL: none, in these tests)


def test_the_grant_is_by_sid_with_the_system_icacls(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(store.sys, "platform", "win32")
    monkeypatch.setattr(store, "_this_account_sid", lambda: "S-1-5-21-1-2-3-1001")
    monkeypatch.setattr(subprocess, "run", lambda args, **k: (seen.append(args), Done(0))[1])
    assert store.restrict_to_this_user(str(tmp_path)) is True
    args = seen[0]
    assert args[0].lower().endswith(r"system32\icacls.exe") and "*S-1-5-21-1-2-3-1001:(OI)(CI)F" in args
    assert "/inheritance:r" in args and "/grant:r" in args


def test_a_failed_grant_is_reported_and_the_folder_is_not_used_as_the_library(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "is_network", lambda p: False)
    monkeypatch.setattr(store, "restrict_to_this_user", lambda p: False)
    target, why = store.check_library_folder(str(tmp_path))
    assert target is None and "could not make that folder private" in why


def test_no_sid_means_no_grant(monkeypatch, tmp_path):
    monkeypatch.setattr(store.sys, "platform", "win32")
    monkeypatch.setattr(store, "_this_account_sid", lambda: "")
    assert store.restrict_to_this_user(str(tmp_path)) is False


def test_an_existing_library_folder_keeps_no_entry_of_another_account(tmp_path):
    """a folder that already grants Everyone read is made private: after the call, the ACL read back names this account
    and no other principal (the protected DACL). Before the fix the Everyone entry stayed."""
    import subprocess
    import sys
    import pytest
    import store

    if sys.platform != "win32":
        pytest.skip("Windows permissions")
    folder = tmp_path / "Sidenote library"
    folder.mkdir()
    sys32 = store._system32("icacls.exe")
    subprocess.run([sys32, str(folder), "/grant", "*S-1-1-0:(OI)(CI)R"], capture_output=True, check=True)  # Everyone: read
    assert store.restrict_to_this_user(str(folder)) is True
    listing = subprocess.run([sys32, str(folder)], capture_output=True, text=True).stdout
    assert "Everyone" not in listing and "S-1-1-0" not in listing, listing
    import getpass
    assert getpass.getuser().lower() in listing.lower()  # this account is still given the folder (icacls prints the name)


def test_the_windows_programs_come_from_the_system_folder_not_from_the_environment(monkeypatch):
    """whoami and icacls are run from the system folder Windows reports (GetSystemDirectoryW), not from a SystemRoot or
    WINDIR the environment may have changed."""
    import sys

    import pytest

    if sys.platform != "win32":
        pytest.skip("Windows folders")
    monkeypatch.setenv("SystemRoot", r"C:\Evil")
    monkeypatch.setenv("WINDIR", r"C:\Evil")
    assert "evil" not in store._system32("icacls.exe").lower()


def _junction(link, target):
    """A directory junction (mklink /J needs no administrator rights, so the test always runs)."""
    import subprocess
    import sys

    if sys.platform != "win32":
        import pytest

        pytest.skip("junctions are a Windows feature")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)


def test_a_library_inside_a_link_is_not_used(tmp_path, monkeypatch):
    """A library folder that is a junction (or sits under one) is refused: a link can lead to another computer's share."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / store.LIBRARY_FOLDER_NAME  # a junction that IS the library folder (its name is the library's own)
    _junction(link, real)
    monkeypatch.setattr(store, "restrict_to_this_user", lambda p: True)
    target, why = store.check_library_folder(str(tmp_path))
    assert target is None and why, "a library folder behind a link was accepted"


def test_a_library_whose_parent_is_a_link_is_not_used(tmp_path, monkeypatch):
    """The chosen folder itself is a junction: refused as well."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "chosen"
    _junction(link, real)
    monkeypatch.setattr(store, "restrict_to_this_user", lambda p: True)
    target, why = store.check_library_folder(str(link))
    assert target is None and why, "a library chosen through a link was accepted"


def test_a_missing_chosen_library_is_not_silently_recreated(tmp_path, monkeypatch):
    """a chosen library folder that has gone (a disconnected drive, a deleted folder) is not recreated by a save with
    inherited permissions: the save is refused and nothing is written."""
    import os

    from PySide6.QtGui import QImage

    from document import Document

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    chosen = tmp_path / "chosen"
    chosen.mkdir()
    store.set_library_location(str(chosen))
    img = QImage(20, 20, QImage.Format_ARGB32)
    img.fill(0xffffffff)
    d = Document(img)
    d.id = "5ca1ab1e0005"
    chosen.rmdir()
    try:
        store.save(d)
        wrote = True
    except OSError:
        wrote = False
    assert not wrote and not os.path.exists(str(chosen)), "a missing chosen library was recreated and written to"


def test_a_folder_owned_by_another_account_is_refused_as_a_library(tmp_path, monkeypatch):
    """a folder another account owns is not used as the library (that account could change what is in it)."""
    import sys

    import pytest

    if sys.platform != "win32":
        pytest.skip("Windows owners")
    monkeypatch.setattr(store, "_owner_sid", lambda p: "S-1-5-21-9-9-9-500", raising=False)
    monkeypatch.setattr(store, "_this_account_sid", lambda: "S-1-5-21-1-2-3-1001")
    monkeypatch.setattr(store, "restrict_to_this_user", lambda p: True)
    target, why = store.check_library_folder(str(tmp_path))
    assert target is None and "another account" in why, (target, why)


def test_the_data_folder_is_given_to_this_account_only(tmp_path, monkeypatch):
    """the data folder holds the library, the recordings, the settings and the library location. It is made private to
    this account when Sidenote starts, whatever the folder was before (it may have been shared with everyone)."""
    import os
    import subprocess
    import sys

    import pytest

    if sys.platform != "win32":
        pytest.skip("Windows permissions")
    data = tmp_path / "data"
    data.mkdir()
    subprocess.run([store._system32("icacls.exe"), str(data), "/grant", "*S-1-1-0:(OI)(CI)R"], capture_output=True, check=True)
    monkeypatch.setenv("SIDENOTE_DATA", str(data))
    store.protect_home()
    listing = subprocess.run([store._system32("icacls.exe"), str(data)], capture_output=True, text=True).stdout
    assert "Everyone" not in listing and os.environ.get("SIDENOTE_DATA")
