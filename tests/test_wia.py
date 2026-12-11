"""Scanners and cameras (wia.py) against WIA objects made in Python: the list of devices, one picture taken, the failures, the stop, and that every COM
object (and the callback Windows is given) is let go of. No real scanner or camera is ever touched: the two calls that reach Windows are replaced
in conftest, and here a made-up device manager stands in."""
import ctypes
import os
import threading
from ctypes import POINTER, c_int32, c_uint32, c_ulong, c_void_p, wintypes

import pytest

import com
import wia
from test_steps_checks import FakeCom

sig = ctypes.WINFUNCTYPE
OLE = ctypes.WinDLL("oleaut32")
OLE.SysAllocString.restype = c_void_p
OLE.SysAllocString.argtypes = [ctypes.c_wchar_p]
OLE.SysFreeString.argtypes = [c_void_p]
PNG_BYTES = b"\x89PNG-made-up-picture-bytes" * 50


class Item:
    """A made-up WIA item (device root, flatbed, feeder, folder or picture)."""

    def __init__(self, name="item", itype=wia.T_TRANSFER | wia.T_FILE, flat=False, children=(), props=None, fail_write=(), download=None, category=None):
        self.name, self.itype, self.flat, self.children = name, itype, flat, list(children)
        self.category = category  # a category GUID text; None: flatbed when flat, else the feeder's
        self.props = props or {}
        self.fail_write = set(fail_write)
        self.written = []  # (property id, kind, value)
        self.download = download  # None: write PNG_BYTES; or a function (cb pointer, item) -> hr
        self.downloads = 0


class Device:
    def __init__(self, dev_id="{dev-1}", name="Fake Scan 3000", kind=1, root=None, fail_create=0, subtype=0):
        self.id, self.name, self.kind, self.root, self.fail_create = dev_id, name, kind, root, fail_create
        self.subtype = subtype


class FakeWia:
    """The device manager and everything under it. Each reference handed out is its own object with its own release count (FakeCom)."""

    def __init__(self, devices, fail_enum=0, fail_next=0):
        self.fake = FakeCom()
        self.devices, self.fail_enum, self.fail_next = devices, fail_enum, fail_next
        self.created = []  # device ids asked for
        self.cancel_after = None

    # --- property storages ---
    def _bstr(self, text):
        return OLE.SysAllocString(text)

    def dev_storage(self, dev):
        def read(this, n, specs, vals):
            arr = ctypes.cast(specs, POINTER(wia.PROPSPEC))
            out = ctypes.cast(vals, POINTER(wia.PROPVARIANT))
            for i in range(n):
                pid = arr[i].u.propid
                v = out[i]
                if pid == wia.P_DEV_ID:
                    v.vt, v.u.p = wia.VT_BSTR, self._bstr(dev.id)
                elif pid == wia.P_DEV_NAME and dev.name is not None:
                    v.vt, v.u.p = wia.VT_BSTR, self._bstr(dev.name)
                elif pid == wia.P_DEV_TYPE:
                    v.vt, v.u.l = wia.VT_UI4, (dev.kind << 16) | dev.subtype  # (Sti.h: the kind is the high word, the subtype the low word)
            return 0

        return self.fake.make({3: sig(c_int32, c_void_p, c_ulong, c_void_p, c_void_p)(read)}, name="IWiaPropertyStorage")

    def item_storage(self, item):
        def read(this, n, specs, vals):
            arr = ctypes.cast(specs, POINTER(wia.PROPSPEC))
            out = ctypes.cast(vals, POINTER(wia.PROPVARIANT))
            for i in range(n):
                pid = arr[i].u.propid
                if pid in item.props:
                    out[i].vt, out[i].u.l = wia.VT_I4, item.props[pid]
            return 0

        def write(this, n, specs, vals, first):
            spec = ctypes.cast(specs, POINTER(wia.PROPSPEC))[0]
            var = ctypes.cast(vals, POINTER(wia.PROPVARIANT))[0]
            pid = spec.u.propid
            if var.vt == wia.VT_CLSID:
                value = ctypes.string_at(var.u.p, 16)
            else:
                value = var.u.l
            item.written.append((pid, var.vt, value))
            if (pid, value) in item.fail_write or pid in item.fail_write:
                return -2147024809  # E_INVALIDARG
            return 0

        return self.fake.make({3: sig(c_int32, c_void_p, c_ulong, c_void_p, c_void_p)(read),
                               4: sig(c_int32, c_void_p, c_ulong, c_void_p, c_void_p, c_uint32)(write)}, name="IWiaPropertyStorage(item)")

    # --- the transfer: calls back into the callback object like Windows does ---
    def transfer(self, item, cancel_after_progress=False):
        def download(this, flags, cb):
            item.downloads += 1
            if item.download is not None:
                return item.download(cb, item)
            return default_download(ctypes.cast(c_void_p(cb), POINTER(POINTER(c_void_p)))[0], cb)

        return self.fake.make({3: sig(c_int32, c_void_p, c_int32, c_void_p)(download)}, name="IWiaTransfer")

    def make_item(self, item, in_enum=False):
        def qi(this, iid, out):
            text = ctypes.string_at(iid, 16)
            if text == ctypes.string_at(ctypes.addressof(com.guid(wia.IID_PROPERTY_STORAGE)), 16):
                ctypes.cast(out, POINTER(c_void_p))[0] = self.item_storage(item)["ptr"].value
                return 0
            if text == ctypes.string_at(ctypes.addressof(com.guid(wia.IID_TRANSFER)), 16):
                ctypes.cast(out, POINTER(c_void_p))[0] = self.transfer(item)["ptr"].value
                return 0
            return -2147467262

        def children(this, category, out):
            if not item.children:
                ctypes.cast(out, POINTER(c_void_p))[0] = None
                return 1  # S_FALSE: no children
            ctypes.cast(out, POINTER(c_void_p))[0] = self.enum_of(item.children, self.make_item)["ptr"].value
            return 0

        def category(this, out):
            g = com.guid(item.category or (wia.CATEGORY_FLATBED if item.flat else "{FE131934-F84C-42AD-8DA4-6129CDDD7288}"))
            ctypes.memmove(out, ctypes.addressof(g), 16)
            return 0

        def itype(this, out):
            ctypes.cast(out, POINTER(c_int32))[0] = item.itype
            return 0

        return self.fake.make({0: sig(c_int32, c_void_p, c_void_p, c_void_p)(qi), 5: sig(c_int32, c_void_p, c_void_p, c_void_p)(children),
                               7: sig(c_int32, c_void_p, c_void_p)(category), 8: sig(c_int32, c_void_p, c_void_p)(itype)}, name="IWiaItem2:" + item.name)

    def enum_of(self, things, make):
        pos = [0]

        def nxt(this, celt, out, fetched):
            if self.fail_next and pos[0] >= 1:
                return self.fail_next
            if pos[0] >= len(things):
                ctypes.cast(fetched, POINTER(c_ulong))[0] = 0
                return 1
            ctypes.cast(out, POINTER(c_void_p))[0] = make(things[pos[0]])["ptr"].value
            pos[0] += 1
            ctypes.cast(fetched, POINTER(c_ulong))[0] = 1
            return 0

        return self.fake.make({3: sig(c_int32, c_void_p, c_ulong, c_void_p, c_void_p)(nxt)}, name="enum")

    def manager(self):
        def enum_info(this, flags, out):
            if self.fail_enum:
                return self.fail_enum
            ctypes.cast(out, POINTER(c_void_p))[0] = self.enum_of(self.devices, self.dev_storage)["ptr"].value
            return 0

        def create(this, flags, bstr, out):
            dev_id = ctypes.wstring_at(bstr)
            self.created.append(dev_id)
            dev = next((d for d in self.devices if d.id == dev_id), None)
            if dev is None or dev.fail_create:
                return dev.fail_create if dev else -2147024894
            ctypes.cast(out, POINTER(c_void_p))[0] = self.make_item(dev.root)["ptr"].value
            return 0

        ref = self.fake.make({3: sig(c_int32, c_void_p, c_int32, c_void_p)(enum_info),
                              4: sig(c_int32, c_void_p, c_int32, c_void_p, c_void_p)(create)}, name="IWiaDevMgr2")
        return com.Obj(ref["ptr"], "IWiaDevMgr2")

    def session(self):
        return wia._Session(self.manager())


def default_download(vt, cb, item_name="Flatbed", full_name="Root\\Flatbed", pages=1, data=PNG_BYTES, before_progress=None):
    """What Windows does: asks the callback for a stream, writes into it, says the stream is complete."""
    next_stream = sig(c_int32, c_void_p, c_int32, c_void_p, c_void_p, POINTER(c_void_p))(vt[4])
    progress_fn = sig(c_int32, c_void_p, c_int32, POINTER(wia.TransferParams))(vt[3])
    release = sig(c_uint32, c_void_p)(vt[2])
    addref = sig(c_uint32, c_void_p)(vt[1])
    this = c_void_p(cb)
    addref(this)  # (Windows keeps its own reference while it works)
    hr_all = 0
    try:
        for page in range(pages):
            a, b = OLE.SysAllocString(item_name), OLE.SysAllocString(full_name)
            stream = c_void_p()
            hr = next_stream(this, 0, a, b, ctypes.byref(stream))
            OLE.SysFreeString(a)
            OLE.SysFreeString(b)
            if hr < 0:
                hr_all = hr
                break
            svt = ctypes.cast(stream, POINTER(POINTER(c_void_p)))[0]
            written = c_ulong()
            sig(c_int32, c_void_p, c_void_p, c_ulong, POINTER(c_ulong))(svt[4])(stream, data, len(data), ctypes.byref(written))
            sig(c_uint32, c_void_p)(svt[2])(stream)
            if before_progress:
                before_progress()
            p = wia.TransferParams(wia.MSG_END_OF_STREAM, 100, len(data), 0)
            if progress_fn(this, 0, ctypes.byref(p)) == 1:  # S_FALSE: stop
                hr_all = 1
                break
    finally:
        release(this)
    return hr_all


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "scan-folder"
    d.mkdir()
    return str(d)


def scanner(items=None, **kw):
    flat = Item("Flatbed", flat=True, props={wia.P_MAX_H: 8500, wia.P_MAX_V: 11700})
    return Device(root=Item("Root", wia.T_ROOT | wia.T_DEVICE, children=items if items is not None else [flat]), **kw), flat


def run(fw, device_id="{dev-1}", dpi=300, color=True, folder=".", cancel=None):
    s = fw.session()
    try:
        return s.acquire(device_id, dpi, color, folder, cancel or threading.Event(), lambda: None)
    finally:
        s.close()


def assert_clean(fw):
    assert fw.fake.all_released_once(), [(r["name"], r["rel"]) for r in fw.fake.refs if r["rel"] != 1]
    assert wia._callbacks == [], "the callback object was let go of"


# ---- the list ----
def test_the_list_gives_names_and_kinds_only_and_skips_webcams_and_nameless_devices():
    live = com.live_count()
    devs = [Device("{a}", "  Fake\tScan   3000 ", 1), Device("{b}", "Pocket Camera", 2), Device("{c}", "Integrated Webcam", 3, subtype=1), Device("{d}", None, 1),
            Device("{e}", "x" * 300, 2), Device("{f}", "Scanner with a subtype", 1, subtype=2), Device("{g}", "Camera with a subtype", 2, subtype=1)]
    fw = FakeWia(devs)
    s = fw.session()
    try:
        got = s.devices()
    finally:
        s.close()
    assert [(d.id, d.name, d.kind) for d in got] == [("{a}", "Fake Scan 3000", "scanner"), ("{b}", "Pocket Camera", "camera"), ("{e}", "x" * wia.MAX_NAME, "camera"),
                                                                    ("{f}", "Scanner with a subtype", "scanner"), ("{g}", "Camera with a subtype", "camera")]
    assert_clean(fw)
    assert com.live_count() == live


def test_no_device_is_an_empty_list_and_a_failed_list_is_a_sentence(monkeypatch):
    fw = FakeWia([])
    s = fw.session()
    try:
        assert s.devices() == []
    finally:
        s.close()
    assert_clean(fw)
    fw = FakeWia([Device("{a}", "A", 1)], fail_enum=-2147023174)  # RPC server unavailable
    s = fw.session()
    try:
        with pytest.raises(com.ComError):
            s.devices()
    finally:
        s.close()
    assert_clean(fw)

    def broken():
        raise com.ComError("EnumDeviceInfo", -2147023174)

    monkeypatch.setattr(wia, "_list", broken)
    with pytest.raises(wia.ScanError) as e:
        wia.list_devices()
    assert "could not list" in str(e.value)


def test_a_failure_in_the_middle_of_the_list_releases_what_was_made():
    fw = FakeWia([Device("{a}", "A", 1), Device("{b}", "B", 1)], fail_next=-2147467259)
    s = fw.session()
    try:
        with pytest.raises(com.ComError):
            s.devices()
    finally:
        s.close()
    assert_clean(fw)


# ---- one picture ----
def test_a_scan_writes_the_choices_asks_for_the_whole_bed_and_leaves_one_file(folder):
    dev, flat = scanner()
    fw = FakeWia([dev])
    path = run(fw, folder=folder, dpi=300, color=True)
    assert path == os.path.join(folder, "scan.png") and open(path, "rb").read() == PNG_BYTES
    assert os.listdir(folder) == ["scan.png"]
    written = {(pid, kind): value for pid, kind, value in flat.written}
    assert written[(wia.P_XRES, wia.VT_I4)] == 300 and written[(wia.P_YRES, wia.VT_I4)] == 300
    assert written[(wia.P_DATATYPE, wia.VT_I4)] == wia.DATA_COLOR
    assert written[(wia.P_XPOS, wia.VT_I4)] == 0 and written[(wia.P_YPOS, wia.VT_I4)] == 0
    assert written[(wia.P_XEXTENT, wia.VT_I4)] == 8500 * 300 // 1000 and written[(wia.P_YEXTENT, wia.VT_I4)] == 11700 * 300 // 1000
    fmt = [v for pid, kind, v in flat.written if pid == wia.P_FORMAT]
    assert fmt == [ctypes.string_at(ctypes.addressof(com.guid(wia.FORMAT_PNG)), 16)]
    assert fw.created == ["{dev-1}"] and flat.downloads == 1
    assert_clean(fw)


def test_gray_is_asked_for_and_the_resolution_is_written_before_the_area(folder):
    dev, flat = scanner()
    fw = FakeWia([dev])
    run(fw, folder=folder, dpi=100, color=False)
    ids = [pid for pid, _k, _v in flat.written]
    assert ids.index(wia.P_XRES) < ids.index(wia.P_XEXTENT) and ids.index(wia.P_YRES) < ids.index(wia.P_YEXTENT)
    assert (wia.P_DATATYPE, wia.VT_I4, wia.DATA_GRAY) in flat.written
    assert_clean(fw)


def test_the_flatbed_is_used_before_the_feeder_even_when_the_feeder_is_listed_first(folder):
    feeder = Item("Feeder", flat=False)
    flat = Item("Flatbed", flat=True)
    dev = Device(root=Item("Root", wia.T_ROOT, children=[feeder, flat]))
    fw = FakeWia([dev])
    run(fw, folder=folder)
    assert flat.downloads == 1 and feeder.downloads == 0
    assert_clean(fw)


def test_a_scanner_with_only_a_feeder_uses_it(folder):
    feeder = Item("Feeder", flat=False)
    fw = FakeWia([Device(root=Item("Root", wia.T_ROOT, children=[feeder]))])
    run(fw, folder=folder)
    assert feeder.downloads == 1
    assert_clean(fw)


def test_a_camera_gives_its_newest_picture_found_inside_folders(folder):
    old = Item("old", wia.T_IMAGE | wia.T_FILE | wia.T_TRANSFER)
    inner = Item("inner", wia.T_IMAGE | wia.T_FILE | wia.T_TRANSFER)
    newest = Item("newest", wia.T_IMAGE | wia.T_FILE | wia.T_TRANSFER)
    deleted = Item("gone", wia.T_IMAGE | wia.T_DELETED)
    store = Item("DCIM", wia.T_FOLDER, children=[inner, newest, deleted])
    fw = FakeWia([Device(kind=2, root=Item("Root", wia.T_ROOT, children=[old, store]))])
    path = run(fw, folder=folder)
    assert (old.downloads, inner.downloads, newest.downloads, deleted.downloads) == (0, 0, 1, 0)
    assert path == os.path.join(folder, "scan.img") and newest.written == [], "a camera's picture is taken as it is: nothing is written to it"
    assert_clean(fw)


def test_a_camera_takes_pictures_only_never_a_video_or_a_sound(folder):
    pic = Item("pic", wia.T_IMAGE | wia.T_FILE | wia.T_TRANSFER)
    video = Item("clip", wia.T_VIDEO | wia.T_FILE | wia.T_TRANSFER)
    sound = Item("memo", wia.T_AUDIO | wia.T_FILE | wia.T_TRANSFER)
    fw = FakeWia([Device(kind=2, root=Item("Root", wia.T_ROOT, children=[pic, video, sound]))])
    run(fw, folder=folder)
    assert (pic.downloads, video.downloads, sound.downloads) == (1, 0, 0)
    assert_clean(fw)


def test_a_feeder_that_is_a_folder_and_can_be_transferred_from_is_used(folder):
    feeder = Item("Feeder", wia.T_FOLDER | wia.T_TRANSFER | wia.T_FILE, flat=False)
    fw = FakeWia([Device(root=Item("Root", wia.T_ROOT, children=[feeder]))])
    run(fw, folder=folder)
    assert feeder.downloads == 1
    assert_clean(fw)


def test_a_cameras_folder_that_can_be_transferred_is_never_taken_instead_of_the_newest_picture(folder):
    first = Item("IMG_1", wia.T_IMAGE | wia.T_FILE | wia.T_TRANSFER)
    second = Item("IMG_2", wia.T_IMAGE | wia.T_FILE | wia.T_TRANSFER)
    dcim = Item("DCIM", wia.T_FOLDER | wia.T_TRANSFER, children=[first, second])
    after = Item("Folder after", wia.T_FOLDER | wia.T_TRANSFER)  # (listed after the pictures: it must not win)
    fw = FakeWia([Device(kind=2, root=Item("Root", wia.T_ROOT, children=[dcim, after]))])
    run(fw, folder=folder)
    assert (first.downloads, second.downloads, dcim.downloads, after.downloads) == (0, 1, 0, 0)
    assert_clean(fw)


def test_a_part_of_a_feeder_that_reads_a_barcode_or_imprints_is_not_scanned(folder):
    barcode = Item("Barcode", wia.T_TRANSFER | wia.T_FILE, category="{36E178A0-473F-494B-AF8F-6C3F6D7486FC}")
    imprinter = Item("Imprinter", wia.T_TRANSFER | wia.T_FILE, category="{FC65016D-9202-43DD-91A7-64C2954CFB8B}")
    front = Item("Front", wia.T_TRANSFER | wia.T_FILE, category="{4823175C-3B28-487B-A7E6-EEBC17614FD1}")
    fw = FakeWia([Device(root=Item("Root", wia.T_ROOT, children=[barcode, imprinter, front]))])
    run(fw, folder=folder)
    assert (barcode.downloads, imprinter.downloads, front.downloads) == (0, 0, 1)
    assert_clean(fw)


def test_a_camera_with_nothing_on_it_says_so(folder):
    fw = FakeWia([Device(kind=2, root=Item("Root", wia.T_ROOT, children=[]))])
    with pytest.raises(wia.ScanError) as e:
        run(fw, folder=folder)
    assert "nothing to scan or no picture" in str(e.value)
    assert_clean(fw)


def test_a_resolution_the_scanner_refuses_is_a_sentence_and_nothing_leaks(folder):
    dev, flat = scanner()
    flat.fail_write = {wia.P_XRES}
    fw = FakeWia([dev])
    with pytest.raises(wia.ScanError) as e:
        run(fw, folder=folder, dpi=600)
    assert "does not take 600 dpi" in str(e.value) and flat.downloads == 0
    assert_clean(fw)


def test_a_scanner_that_cannot_do_gray_says_so(folder):
    dev, flat = scanner()
    flat.fail_write = {wia.P_DATATYPE}
    fw = FakeWia([dev])
    with pytest.raises(wia.ScanError) as e:
        run(fw, folder=folder, color=False)
    assert "does not do gray" in str(e.value)
    assert_clean(fw)


def test_when_png_is_refused_bmp_is_asked_for_and_the_file_says_so(folder):
    dev, flat = scanner()
    flat.fail_write = {(wia.P_FORMAT, ctypes.string_at(ctypes.addressof(com.guid(wia.FORMAT_PNG)), 16))}
    fw = FakeWia([dev])
    path = run(fw, folder=folder)
    assert path.endswith("scan.bmp")
    fmts = [v for pid, _k, v in flat.written if pid == wia.P_FORMAT]
    assert fmts[-1] == ctypes.string_at(ctypes.addressof(com.guid(wia.FORMAT_BMP)), 16)
    assert_clean(fw)


def test_an_empty_feeder_and_an_offline_scanner_are_plain_sentences(folder):
    for hr, words in ((0x80210003, "no paper"), (0x80210005, "turned off or not connected"), (0x8021000D, "Another program is using")):
        dev, flat = scanner()
        flat.download = lambda cb, item, hr=hr: ctypes.c_int32(hr).value
        fw = FakeWia([dev])
        with pytest.raises(wia.ScanError) as e:
            run(fw, folder=folder)
        assert words in str(e.value), hr
        assert_clean(fw)


def test_an_unknown_failure_code_is_still_a_sentence_with_the_code():
    assert "0x80210099" in wia.explain(0x80210099) and wia.explain(0x80210015) == wia.NO_DEVICE


def test_a_device_that_cannot_be_opened_or_is_gone(folder):
    dev, _ = scanner(fail_create=ctypes.c_int32(0x8021000A).value)
    fw = FakeWia([dev])
    with pytest.raises(wia.ScanError) as e:
        run(fw, folder=folder)
    assert "could not talk to" in str(e.value) or "talk to the scanner" in str(e.value)
    assert_clean(fw)
    fw = FakeWia([scanner()[0]])
    with pytest.raises(wia.ScanError) as e:
        run(fw, device_id="{someone-else}", folder=folder)
    assert "not there any more" in str(e.value) and fw.created == []
    assert_clean(fw)


def test_a_stop_before_the_transfer_never_starts_it(folder):
    dev, flat = scanner()
    fw = FakeWia([dev])
    stop = threading.Event()
    stop.set()
    with pytest.raises(wia.Canceled):
        run(fw, folder=folder, cancel=stop)
    assert flat.downloads == 0 and fw.created == [], "the device was not even opened"
    assert_clean(fw)


def test_a_stop_during_the_transfer_answers_stop_to_windows_and_raises_canceled(folder):
    dev, flat = scanner()
    stop = threading.Event()

    def download(cb, item):
        vt = ctypes.cast(c_void_p(cb), POINTER(POINTER(c_void_p)))[0]
        answers.append(default_download(vt, cb, before_progress=stop.set))  # the person presses Cancel while it is working
        return answers[-1]

    answers = []
    flat.download = download
    fw = FakeWia([dev])
    with pytest.raises(wia.Canceled):
        run(fw, folder=folder, cancel=stop)
    assert answers == [1], "Windows was answered S_FALSE: stop"
    assert_clean(fw)


def test_a_second_page_is_refused_and_the_first_is_kept(folder):
    dev, flat = scanner()
    seen = []

    def download(cb, item):
        vt = ctypes.cast(c_void_p(cb), POINTER(POINTER(c_void_p)))[0]
        hr = default_download(vt, cb, pages=2)
        seen.append(hr)
        return hr

    flat.download = download
    fw = FakeWia([dev])
    path = run(fw, folder=folder)
    assert seen and seen[0] < 0, "Windows was told no to the second stream"
    assert open(path, "rb").read() == PNG_BYTES and os.listdir(folder) == ["scan.png"]
    assert_clean(fw)


def test_the_device_cannot_choose_the_file_name(folder, tmp_path):
    dev, flat = scanner()

    def download(cb, item):
        vt = ctypes.cast(c_void_p(cb), POINTER(POINTER(c_void_p)))[0]
        return default_download(vt, cb, item_name="..\\..\\evil.exe", full_name="C:\\Windows\\evil.exe")

    flat.download = download
    fw = FakeWia([dev])
    path = run(fw, folder=folder)
    assert os.path.dirname(path) == folder and os.path.basename(path) == "scan.png"
    assert sorted(os.listdir(folder)) == ["scan.png"] and sorted(os.listdir(tmp_path)) == ["scan-folder"]
    assert_clean(fw)


def test_a_transfer_that_ends_with_no_complete_picture_is_a_failure(folder):
    dev, flat = scanner()
    flat.download = lambda cb, item: 0  # Windows says all is well and wrote nothing
    fw = FakeWia([dev])
    with pytest.raises(wia.ScanError) as e:
        run(fw, folder=folder)
    assert "did not give a picture" in str(e.value)
    assert_clean(fw)


def test_an_oversized_transfer_is_stopped(folder):
    dev, flat = scanner()

    def download(cb, item):
        vt = ctypes.cast(c_void_p(cb), POINTER(POINTER(c_void_p)))[0]
        progress = sig(c_int32, c_void_p, c_int32, POINTER(wia.TransferParams))(vt[3])
        p = wia.TransferParams(1, 50, wia.MAX_IMAGE_BYTES + 1, 0)
        answers.append(progress(c_void_p(cb), 0, ctypes.byref(p)))
        return answers[-1]

    answers = []
    flat.download = download
    fw = FakeWia([dev])
    with pytest.raises(wia.ScanError) as e:
        run(fw, folder=folder)
    assert "larger than Sidenote takes" in str(e.value)
    assert answers == [1], "an answer of S_FALSE (stop) to a transfer past the limit"
    assert_clean(fw)


# ---- the callback object itself ----
def test_the_callback_answers_only_for_its_own_interfaces_and_counts_its_references(tmp_path):
    cb = wia._Callback(str(tmp_path / "x.png"), threading.Event(), lambda: None)
    vt = ctypes.cast(cb.ptr, POINTER(POINTER(c_void_p)))[0]
    qi = sig(c_int32, c_void_p, POINTER(com.GUID), POINTER(c_void_p))(vt[0])
    out = c_void_p()
    assert qi(cb.ptr, ctypes.byref(com.guid(wia.IID_TRANSFER_CALLBACK)), ctypes.byref(out)) == 0 and out.value == cb.ptr.value and cb.refs == 2
    assert qi(cb.ptr, ctypes.byref(com.guid(wia.IID_UNKNOWN)), ctypes.byref(out)) == 0 and cb.refs == 3
    out = c_void_p()
    assert qi(cb.ptr, ctypes.byref(com.guid(wia.IID_TRANSFER)), ctypes.byref(out)) == wia.E_NOINTERFACE and not out.value and cb.refs == 3
    release = sig(c_uint32, c_void_p)(vt[2])
    assert sig(c_uint32, c_void_p)(vt[1])(cb.ptr) == 4 and cb.refs == 4
    release(cb.ptr)
    for left in (2, 1, 0):
        assert release(cb.ptr) == left
    assert cb not in wia._callbacks


def test_the_callback_hands_out_one_stream_only_and_writes_nowhere_but_its_file(tmp_path):
    path = str(tmp_path / "only.png")
    cb = wia._Callback(path, threading.Event(), lambda: None)
    out = c_void_p()
    assert cb._next_stream(None, 0, None, None, ctypes.pointer(out)) == 0 and out.value
    sig(c_uint32, c_void_p)(ctypes.cast(out, POINTER(POINTER(c_void_p)))[0][2])(out)  # let go of the stream
    out2 = c_void_p()
    assert cb._next_stream(None, 0, None, None, ctypes.pointer(out2)) == wia.E_ABORT and not out2.value
    assert os.listdir(tmp_path) == ["only.png"]
    cb._release(None)
    stop = threading.Event()
    stop.set()
    cb = wia._Callback(str(tmp_path / "never.png"), stop, lambda: None)
    assert cb._next_stream(None, 0, None, None, ctypes.pointer(out2)) == wia.E_ABORT and os.listdir(tmp_path) == ["only.png"], "no file after a stop"
    cb._release(None)


def test_a_failure_inside_the_callback_is_an_error_code_not_a_silent_success(tmp_path):
    def boom():
        raise RuntimeError("x")

    cb = wia._Callback(str(tmp_path / "x.png"), threading.Event(), boom)
    assert cb._progress(None, 0, None) == wia.E_FAIL
    out = c_void_p()
    assert cb._next_stream(None, 0, None, None, ctypes.pointer(out)) == wia.E_FAIL and not out.value
    cb._release(None)


# ---- the public calls ----
def test_acquire_turns_com_failures_into_sentences(monkeypatch, folder):
    def fail(*a):
        raise com.ComError("Download", 0x80210003)

    monkeypatch.setattr(wia, "_acquire", fail)
    with pytest.raises(wia.ScanError) as e:
        wia.acquire("{x}", 300, True, folder)
    assert "no paper" in str(e.value)

    def other(*a):
        raise OSError("disk")

    monkeypatch.setattr(wia, "_acquire", other)
    with pytest.raises(wia.ScanError) as e:
        wia.acquire("{x}", 300, True, folder)
    assert "disk" in str(e.value)
