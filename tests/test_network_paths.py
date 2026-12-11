"""every spelling of a share is refused (mixed slashes, the extended forms), and a preset file on a share is not read."""
import store

bs = chr(92)
SHARES = [
    "//?/GLOBALROOT/Device/Mup/203.0.113.7/s/x",
    bs + "??" + bs + "GLOBALROOT" + bs + "Device",
    bs * 2 + "." + bs + bs + "GLOBALROOT",
    bs * 2 + "host" + bs + "share",
    "//host/share",
    bs + "/host/s",
    "/" + bs + "host" + bs + "s",
    bs + "??" + bs + "UNC" + bs + "host" + bs + "s",
    bs * 2 + "?" + bs + "UNC" + bs + "host" + bs + "s",
    # a dot-dot after a device prefix collapses to a share; these were read as local drives.
    "//./C:/../UNC/host/share/x.png",
    bs * 2 + "." + bs + "C:" + bs + ".." + bs + "UNC" + bs + "host" + bs + "share" + bs + "x.png",
    "//?/C:/../UNC/host/share/x.png",
    "\\?/C:/../UNC/host/share/x.png",
    "/" + bs + "?" + bs + "C:/../UNC/host/share/x.png",
    "//?/C:/../GLOBALROOT/Device/Mup/host/s/x",
]
LOCAL = [
    bs * 2 + "?" + bs + "C:" + bs + "x",
    bs + "??" + bs + "C:" + bs + "x",
    "C:" + bs + "Users" + bs + "x",
    "",
]


def test_every_spelling_of_a_share_is_a_network_path():
    assert [p for p in SHARES if not store.is_network(p)] == []


def test_a_local_drive_is_not_a_network_path():
    assert [p for p in LOCAL if store.is_network(p)] == []


def test_a_saved_folder_on_a_share_is_never_touched(monkeypatch):
    """the saved folder of the pictures is checked with is_network before anything asks Windows about it (isdir on a
    share contacts that computer). A share saved in the settings is not used, and it is not asked about."""
    import os

    import store as st

    asked = []
    real = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda p: asked.append(p) or real(p))
    share = bs * 2 + "host" + bs + "share"
    folder = st.default_folder({"save_folder": share})
    assert share not in asked, asked
    assert folder != share


def test_a_data_folder_on_a_share_is_refused(monkeypatch):
    """the data folder (SIDENOTE_DATA) holds the captures and the settings: one on another computer is refused."""
    import pytest

    monkeypatch.setenv("SIDENOTE_DATA", bs * 2 + "host" + bs + "share" + bs + "data")
    with pytest.raises(RuntimeError):
        store.home()
