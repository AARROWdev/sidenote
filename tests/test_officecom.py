"""putting a picture into the open Word, PowerPoint or Excel (officecom.py). The sending logic is run against made-up Office programs; the automation
layer itself (VARIANTs, GetIDsOfNames, Invoke, property put, objects handed back) is run for real against Windows' own Scripting.Dictionary, which is part of
Windows, has no window and talks to nothing. No real Office program is started, spoken to or even looked for by the tests."""
import ctypes
import os
import sys
from ctypes import POINTER, byref, c_void_p

import pytest
from PySide6.QtGui import QColor, QImage

import com
import officecom


# ---- the sending, against made-up programs ----
class Fake:
    """A made-up automation object: what is read from it comes from `props`, every call is written in `log`."""

    def __init__(self, log, path="", props=None, calls=None):
        self.log, self.path, self.props, self.calls = log, path, props or {}, calls or {}
        self.released = False

    def get(self, name, *args):
        self.log.append((self.path + "." + name, args))
        v = self.props.get(name)
        return v(*args) if callable(v) else v

    def call(self, name, *args):
        self.log.append((self.path + "." + name, args))
        v = self.calls.get(name)
        return v(*args) if callable(v) else v

    def release(self):
        self.released = True


def picture(tmp_path, w=400, h=200):
    p = str(tmp_path / "pic.png")
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("#336699"))
    assert img.save(p, "PNG")
    return p


def word(log, docs=1):
    inline = Fake(log, "Selection.InlineShapes")
    sel = Fake(log, "Selection", {"InlineShapes": inline, "Range": Fake(log, "Selection.Range")})
    return Fake(log, "Word", {"Documents": Fake(log, "Documents", {"Count": docs}), "Selection": sel})


def test_a_picture_goes_into_the_front_word_document_at_the_cursor_embedded_not_linked(tmp_path):
    log = []
    app = word(log)
    said = officecom.send_picture("word", picture(tmp_path), opener=lambda progid: app)
    adds = [c for c in log if c[0] == "Selection.InlineShapes.AddPicture"]
    assert len(adds) == 1 and adds[0][1][:3] == (picture(tmp_path), False, True), "not linked, saved inside the document"
    assert "Word" in said and app.released


def test_a_program_that_is_not_open_or_has_nothing_open_says_so_and_is_not_started(tmp_path):
    with pytest.raises(officecom.OfficeError, match="Word is not open"):
        officecom.send_picture("word", picture(tmp_path), opener=lambda progid: None)
    log = []
    app = word(log, docs=0)
    with pytest.raises(officecom.OfficeError, match="no document open"):
        officecom.send_picture("word", picture(tmp_path), opener=lambda progid: app)
    assert not [c for c in log if c[0].endswith("AddPicture")] and app.released
    with pytest.raises(officecom.OfficeError):
        officecom.send_picture("onenote", picture(tmp_path), opener=lambda progid: None)


def test_powerpoint_gets_a_new_blank_slide_at_the_end_with_the_picture_fitted_and_centerd(tmp_path):
    log = []
    shapes = Fake(log, "slide.Shapes")
    slide = Fake(log, "slide", {"Shapes": shapes})
    slides = Fake(log, "Slides", {"Count": 3}, {"Add": lambda i, layout: slide})
    pres = Fake(log, "Pres", {"PageSetup": Fake(log, "PageSetup", {"SlideWidth": 720.0, "SlideHeight": 540.0}), "Slides": slides})
    app = Fake(log, "PowerPoint", {"Presentations": Fake(log, "Presentations", {"Count": 1}), "ActivePresentation": pres})
    path = picture(tmp_path, 2000, 1000)  # 1500 x 750 points: too big for a 720 x 540 slide
    officecom.send_picture("powerpoint", path, opener=lambda progid: app)
    add = [c for c in log if c[0] == "Slides.Add"][0]
    assert add[1] == (4, 12), "a blank slide after the last of three"
    (p, linked, saved, left, top, w, h) = [c for c in log if c[0] == "slide.Shapes.AddPicture"][0][1]
    assert (p, linked, saved) == (path, False, True)
    assert w <= 720 * 0.9 + 0.01 and h <= 540 * 0.9 + 0.01 and abs(w / h - 2) < 0.01
    assert abs(left - (720 - w) / 2) < 0.01 and abs(top - (540 - h) / 2) < 0.01
    small = picture(tmp_path, 100, 50)
    log.clear()
    officecom.send_picture("powerpoint", small, opener=lambda progid: app)
    (_p, _l, _s, left, top, w, h) = [c for c in log if c[0] == "slide.Shapes.AddPicture"][0][1]
    assert abs(w - 75) < 0.01 and abs(h - 37.5) < 0.01, "a small picture is not enlarged"


def test_excel_gets_the_picture_on_the_active_sheet_at_the_active_cell(tmp_path):
    log = []
    shapes = Fake(log, "Shapes")
    app = Fake(log, "Excel", {"Workbooks": Fake(log, "Workbooks", {"Count": 1}), "ActiveSheet": Fake(log, "Sheet", {"Shapes": shapes}),
                              "ActiveCell": Fake(log, "Cell", {"Left": 96.0, "Top": 30.0})})
    officecom.send_picture("excel", picture(tmp_path, 200, 100), opener=lambda progid: app)
    add = [c for c in log if c[0] == "Shapes.AddPicture"][0][1]
    assert add[1:3] == (False, True) and add[3:] == (96.0, 30.0, 150.0, 75.0)


def test_which_programs_are_open_is_asked_without_starting_any():
    asked = []

    def opener(progid):
        asked.append(progid)
        return Fake([]) if progid.startswith("Word") else None

    assert officecom.running(opener) == {"word": True, "powerpoint": False, "excel": False}
    assert asked == ["Word.Application", "PowerPoint.Application", "Excel.Application"]
    assert officecom.running(lambda progid: (_ for _ in ()).throw(OSError("no"))) == {"word": False, "powerpoint": False, "excel": False}


# ---- the automation layer, for real, against Windows' Scripting.Dictionary (no window, no network, no Office) ----
def _create(progid):
    com.ensure_apartment()
    ole = ctypes.WinDLL("ole32")
    ole.CLSIDFromProgID.argtypes = [ctypes.c_wchar_p, POINTER(com.GUID)]
    ole.CoCreateInstance.argtypes = [POINTER(com.GUID), c_void_p, ctypes.c_uint32, POINTER(com.GUID), POINTER(c_void_p)]
    clsid = com.GUID()
    assert ole.CLSIDFromProgID(progid, byref(clsid)) >= 0
    out = c_void_p()
    assert ole.CoCreateInstance(byref(clsid), None, 1, byref(com.guid(officecom.IID_IDISPATCH)), byref(out)) >= 0
    return officecom.Dispatch(com.Obj(out, "IDispatch"))


needs_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows automation")


@needs_windows
def test_the_automation_layer_reads_calls_and_sets_with_every_kind_of_value():
    with _create("Scripting.Dictionary") as d:
        assert d.get("Count") == 0
        d.call("Add", "text", "héllo wörld")
        d.call("Add", "int", 42)
        d.call("Add", "big", 5_000_000_000)
        d.call("Add", "float", 2.5)
        d.call("Add", "yes", True)
        d.call("Add", "no", False)
        assert d.get("Count") == 6
        assert d.get("Item", "text") == "héllo wörld"
        assert d.get("Item", "int") == 42 and d.get("Item", "big") == 5_000_000_000
        assert d.get("Item", "float") == 2.5
        assert d.get("Item", "yes") is True and d.get("Item", "no") is False
        assert d.get("Exists", "int") is True and d.get("Exists", "nothing") is False
        d.call("Remove", "int")
        assert d.get("Count") == 5
        keys = d.get("Keys")  # (a list of values comes back as an array: not a kind this layer reads)
        assert keys is None
    with _create("Scripting.Dictionary") as d2:
        d2.put("CompareMode", 1)  # a property set, on an empty dictionary (text compare: keys ignore case)
        assert d2.get("CompareMode") == 1
        d2.call("Add", "Key", 1)
        assert d2.get("Exists", "KEY") is True


@needs_windows
def test_an_object_that_comes_back_is_a_working_object_that_is_let_go():
    with _create("Scripting.FileSystemObject") as fso:
        folder = fso.get("GetFolder", os.path.dirname(os.path.abspath(__file__)))
        assert isinstance(folder, officecom.Dispatch)
        with folder:
            assert folder.get("Name") == "tests"
            assert folder.get("Files").get("Count") > 3
        assert fso.get("GetBaseName", "C:\\a\\b.txt") == "b"
        assert fso.get("FileExists", os.path.abspath(__file__)) is True


@needs_windows
def test_a_refusal_from_the_program_is_said_in_a_sentence_and_an_unknown_name_too():
    with _create("Scripting.Dictionary") as d:
        d.call("Add", "k", 1)
        with pytest.raises(officecom.OfficeError) as e:
            d.call("Add", "k", 2)  # the same key twice: the program's own error text comes through
        assert str(e.value) and "0x" not in str(e.value)
        with pytest.raises(officecom.OfficeError):
            d.put("CompareMode", 1)  # (not allowed once there is something in it)
        with pytest.raises(officecom.OfficeError, match="does not know"):
            d.get("NoSuchThing")
        d.call("Add", "optional", officecom.MISSING)  # (an argument left out is not an error to Windows)
        assert d.get("Count") == 2


@needs_windows
def test_a_program_that_is_not_registered_is_not_open():
    assert officecom._active("Sidenote.NoSuchProgram.1") is None


class WordText:
    """A made-up Word that behaves as the documentation says: a picture put into a range that is not empty REPLACES the text of the range; into an empty
    range it is inserted there. The selection is a range of a made-up text."""

    def __init__(self, text, start, end):
        self.text, self.sel_start, self.sel_end, self.log = text, start, end, []

    def put(self, start, end, what):
        self.text = self.text[:start] + what + self.text[end:]


class WRange:
    def __init__(self, word, start, end):
        self.word, self.start, self.end = word, start, end
        self.released = False

    def get(self, name, *args):
        return {"Start": self.start, "End": self.end}[name]

    def call(self, name, *args):
        self.word.log.append(("Range." + name, args))
        if name == "Collapse":
            if args == (0,):  # wdCollapseEnd
                self.start = self.end
            else:
                self.end = self.start

    def release(self):
        self.released = True


class WSelection:
    def __init__(self, word):
        self.word = word
        self.released = False

    def get(self, name, *args):
        if name == "Range":
            return WRange(self.word, self.word.sel_start, self.word.sel_end)  # a copy: the selection itself is not touched by what is done to it
        if name == "InlineShapes":
            return WShapes(self.word, self)
        raise KeyError(name)

    def release(self):
        self.released = True


class WShapes:
    def __init__(self, word, sel):
        self.word, self.sel = word, sel
        self.released = False

    def call(self, name, *args):
        self.word.log.append(("AddPicture", args))
        rng = args[3] if len(args) > 3 else WRange(self.word, self.word.sel_start, self.word.sel_end)  # (no range: the selection itself)
        self.word.put(rng.start, rng.end, "[PICTURE]")

    def release(self):
        self.released = True


class WWord:
    def __init__(self, word):
        self.word, self.released = word, False

    def get(self, name, *args):
        if name == "Documents":
            return Fake([], "Documents", {"Count": 1})
        if name == "Selection":
            return WSelection(self.word)
        raise KeyError(name)

    def release(self):
        self.released = True


def test_text_the_person_has_selected_in_word_is_never_replaced_by_the_picture(tmp_path):
    w = WordText("Dear Jane Doe, the total is 4471.", 5, 13)  # "Jane Doe" is selected
    said = officecom.send_picture("word", picture(tmp_path), opener=lambda progid: WWord(w))
    assert "Jane Doe" in w.text and w.text.count("Jane Doe") == 1, "the selected words are still there: " + w.text
    assert w.text == "Dear Jane Doe[PICTURE], the total is 4471.", "the picture went in after the selection"
    assert (w.sel_start, w.sel_end) == (5, 13), "and the person's selection was not moved"
    assert ("Range.Collapse", (0,)) in w.log and "after" in said
    # with nothing selected (a cursor) it goes in at the cursor, as before
    w2 = WordText("Dear Jane Doe.", 14, 14)
    officecom.send_picture("word", picture(tmp_path), opener=lambda progid: WWord(w2))
    assert w2.text == "Dear Jane Doe.[PICTURE]"


# ---- the right sentence, whichever call fails ----
class CannedObj:
    """A made-up COM object that answers every call with one HRESULT (GetIDsOfNames is slot 5, Invoke slot 6)."""

    def __init__(self, answers=None, query_error=None):
        self.answers, self.query_error, self.released = answers or {}, query_error, 0
        self.ptr = ctypes.c_void_p(1)

    def call(self, index, types, *args):
        hr = self.answers.get(index, 0)
        return hr - (1 << 32) if hr >= 0x80000000 else hr

    def query(self, iid, name=""):
        if self.query_error is not None:
            raise self.query_error
        return CannedObj()

    def release(self):
        self.released += 1


BUSY_CODES = [0x80010001, 0x8001010A, 0x800AC472]
GONE_CODES = [0x80010108, 0x800706BA, 0x800706BE]


@pytest.mark.parametrize("slot", [5, 6], ids=["the first look-up of a name", "the call itself"])
def test_a_busy_or_closing_office_gets_the_right_sentence_at_every_call(slot):
    for code in BUSY_CODES:
        with pytest.raises(officecom.OfficeError) as e:
            officecom.Dispatch(CannedObj({slot: code})).get("Documents")
        assert "busy" in str(e.value) and "dialog" in str(e.value), (hex(code), str(e.value))
    for code in GONE_CODES:
        with pytest.raises(officecom.OfficeError) as e:
            officecom.Dispatch(CannedObj({slot: code})).get("Documents")
        assert "closed or stopped answering" in str(e.value) and "does not know" not in str(e.value), (hex(code), str(e.value))
    with pytest.raises(officecom.OfficeError, match="does not know 'Documents'"):
        officecom.Dispatch(CannedObj({slot: 0x80020006})).get("Documents")  # only DISP_E_UNKNOWNNAME means that
    with pytest.raises(officecom.OfficeError, match=r"did not accept 'Documents' \(0x80004005\)"):
        officecom.Dispatch(CannedObj({slot: 0x80004005})).get("Documents")


def test_a_program_that_is_open_but_will_not_be_reached_is_not_called_not_open(monkeypatch):
    class Dll:
        def __init__(self, hr):
            self.hr = hr

        def GetActiveObject(self, clsid, reserved, unk):
            unk._obj.value = 1 if self.hr >= 0 else 0
            return self.hr

        def CLSIDFromProgID(self, progid, clsid):
            return 0

    def run(get_hr, query_error=None):
        import store

        holder = Dll(get_hr)
        monkeypatch.setattr(store, "in_test_mode", lambda: False)  # (every Windows call below is a stand-in: nothing real is reached)
        monkeypatch.setattr(officecom, "_oleaut", lambda: holder)
        monkeypatch.setattr(officecom, "_ole32", lambda: holder)
        monkeypatch.setattr(officecom.com, "Obj", lambda ptr, name="": CannedObj(query_error=query_error))
        monkeypatch.setattr(officecom.com, "ensure_apartment", lambda: None)
        return officecom._active("Word.Application")

    assert run(0x800401E3 - (1 << 32)) is None, "not in the table of running programs: it is not open"
    with pytest.raises(officecom.OfficeError, match="busy"):
        run(0x8001010A - (1 << 32))
    with pytest.raises(officecom.OfficeError, match="is open but did not answer.*administrator"):
        run(0x80070005 - (1 << 32))
    with pytest.raises(officecom.OfficeError, match="busy"):  # found, but the query for IDispatch is refused because a dialog is open
        run(0, query_error=com.ComError("QueryInterface", 0x80010001))
    with pytest.raises(officecom.OfficeError, match="Word is open but did not answer"):
        run(0, query_error=com.ComError("QueryInterface", 0x80004002))
    assert isinstance(run(0), officecom.Dispatch)


def test_a_document_in_protected_view_gets_a_sentence_that_says_what_to_do(tmp_path):
    for kind, props in (("word", {"Documents": Fake([], "Documents", {"Count": 0})}), ("powerpoint", {"Presentations": Fake([], "P", {"Count": 0})}),
                        ("excel", {"Workbooks": Fake([], "W", {"Count": 0})})):
        with pytest.raises(officecom.OfficeError, match="Enable Editing"):
            officecom.send_picture(kind, picture(tmp_path), opener=lambda progid, p=props: Fake([], "App", p))


def test_in_test_mode_the_office_programs_are_never_looked_for_even_without_an_opener(monkeypatch):
    looked = []
    monkeypatch.setattr(officecom, "_oleaut", lambda: looked.append("oleaut") or None)
    monkeypatch.setattr(officecom, "_ole32", lambda: looked.append("ole32") or None)
    for kind in officecom.APPS:
        with pytest.raises(officecom.OfficeError, match="refused in test mode"):
            officecom._active(officecom.APPS[kind][0])
        with pytest.raises(officecom.OfficeError, match="refused in test mode"):
            officecom.send_picture(kind, "x.png")
    assert officecom.running() == {"word": False, "powerpoint": False, "excel": False}, "asking which are open finds none, and reaches for none"
    assert looked == [], "no Windows call that could find a real Office was made"


# ---- a program with nothing to put it in says so, in a sentence ----
def test_a_program_that_gives_back_nothing_for_the_selection_sheet_or_presentation_says_so_and_does_not_crash(tmp_path):
    none_props = {
        "word": {"Documents": Fake([], "Documents", {"Count": 1}), "Selection": None},
        "powerpoint": {"Presentations": Fake([], "P", {"Count": 1}), "ActivePresentation": None},
        "excel": {"Workbooks": Fake([], "W", {"Count": 1}), "ActiveSheet": None},  # (a hidden workbook counts in Workbooks; the start screen has no sheet)
    }
    for kind, props in none_props.items():
        app = Fake([], "App", props)
        with pytest.raises(officecom.OfficeError) as e:
            officecom.send_picture(kind, picture(tmp_path), opener=lambda progid, a=app: a)
        assert "NoneType" not in str(e.value) and "attribute" not in str(e.value), str(e.value)
        assert app.released
    # PowerPoint whose page setup gives back nothing usable
    pres = Fake([], "Pres", {"PageSetup": Fake([], "PS", {"SlideWidth": None, "SlideHeight": None})})
    app = Fake([], "App", {"Presentations": Fake([], "P", {"Count": 1}), "ActivePresentation": pres})
    with pytest.raises(officecom.OfficeError, match="how big its slides are"):
        officecom.send_picture("powerpoint", picture(tmp_path), opener=lambda progid: app)


def test_when_powerpoint_refuses_the_picture_after_the_new_slide_the_person_is_told_the_blank_slide_is_there(tmp_path):
    log = []

    def refuse(*a):
        raise officecom.OfficeError("Picture file is locked.")

    shapes = Fake(log, "slide.Shapes", {}, {"AddPicture": refuse})
    slide = Fake(log, "slide", {"Shapes": shapes})
    slides = Fake(log, "Slides", {"Count": 3}, {"Add": lambda i, layout: slide})
    pres = Fake(log, "Pres", {"PageSetup": Fake(log, "PS", {"SlideWidth": 720.0, "SlideHeight": 540.0}), "Slides": slides})
    app = Fake(log, "PowerPoint", {"Presentations": Fake(log, "Ps", {"Count": 1}), "ActivePresentation": pres})
    with pytest.raises(officecom.OfficeError) as e:
        officecom.send_picture("powerpoint", picture(tmp_path), opener=lambda progid: app)
    text = str(e.value)
    assert "Picture file is locked." in text and "blank slide was already added" in text and "Ctrl+Z" in text
    assert not [c for c in log if c[0].endswith("Delete") or c[0].endswith("Remove")], "nothing is deleted by this module"


# ---- big pictures are fitted in Word and Excel too ----
def test_a_picture_wider_than_the_text_in_word_is_made_as_wide_as_the_text_in_proportion_and_a_small_one_is_left(tmp_path):
    def run(width_pt):
        log = []
        shape = Fake(log, "InlineShape", {"Width": width_pt, "Height": width_pt / 2})
        shape.put = lambda name, value: log.append(("put." + name, value))
        inline = Fake(log, "Selection.InlineShapes", {}, {"AddPicture": lambda *a: shape})
        page = Fake(log, "PageSetup", {"PageWidth": 612.0, "LeftMargin": 72.0, "RightMargin": 72.0})
        sel = Fake(log, "Selection", {"InlineShapes": inline, "Range": Fake(log, "Range"), "PageSetup": page})
        app = Fake(log, "Word", {"Documents": Fake(log, "Documents", {"Count": 1}), "Selection": sel})
        officecom.send_picture("word", picture(tmp_path), opener=lambda progid: app)
        return [c for c in log if c[0].startswith("put.")]

    assert run(1440.0) == [("put.AlternativeText", "Picture from Sidenote"), ("put.LockAspectRatio", True), ("put.Width", 468.0)], "a 1920 px capture (1440 pt) in a 6.5 inch (468 pt) column"
    assert run(300.0) == [("put.AlternativeText", "Picture from Sidenote")], "a small one is left alone (its size is not changed; its alt text is plain)"


def test_a_big_capture_on_an_excel_sheet_is_made_to_fit_a_normal_window_in_proportion(tmp_path):
    log = []
    shapes = Fake(log, "Shapes")
    app = Fake(log, "Excel", {"Workbooks": Fake(log, "Workbooks", {"Count": 1}), "ActiveSheet": Fake(log, "Sheet", {"Shapes": shapes}),
                              "ActiveCell": Fake(log, "Cell", {"Left": 10.0, "Top": 20.0})})
    officecom.send_picture("excel", picture(tmp_path, 1920, 1080), opener=lambda progid: app)  # 1440 x 810 pt
    (_p, _l, _s, left, top, w, h) = [c for c in log if c[0] == "Shapes.AddPicture"][0][1]
    assert (left, top) == (10.0, 20.0) and w <= officecom.EXCEL_MAX_WIDTH + 0.01 and h <= officecom.EXCEL_MAX_HEIGHT + 0.01 and abs(w / h - 1920 / 1080) < 0.01


class ExceptionObj(CannedObj):
    """Answers Invoke with DISP_E_EXCEPTION and fills in EXCEPINFO the way a program does: its own code and (maybe) its own words."""

    def __init__(self, scode, text=""):
        super().__init__()
        self.scode, self.text = scode, text

    def call(self, index, types, *args):
        if index != 6:
            return 0
        exc = args[6]._obj  # (the byref'd EXCEPINFO)
        exc.scode = self.scode - (1 << 32) if self.scode >= 0x80000000 else self.scode
        if self.text:
            exc.bstrDescription = officecom._oleaut().SysAllocString(self.text)
        return 0x80020009 - (1 << 32)


@pytest.mark.parametrize("scode", BUSY_CODES + GONE_CODES, ids=lambda c: hex(c))
def test_a_busy_or_closed_office_that_answers_through_exception_info_gets_the_same_sentences(scode):
    """DISP_E_EXCEPTION used the program's own text and never read the code, so a busy Excel was 'The program refused that.'"""
    busy = scode in BUSY_CODES
    for text in ("", "Office's own words"):
        with pytest.raises(officecom.OfficeError) as e:
            officecom.Dispatch(ExceptionObj(scode, text)).get("ActiveSheet")
        want = "busy" if busy else "closed or stopped answering"
        assert want in str(e.value) and "own words" not in str(e.value), (hex(scode), text, str(e.value))


def test_an_exception_with_a_code_that_means_nothing_special_keeps_the_programs_own_words_or_the_plain_sentence():
    with pytest.raises(officecom.OfficeError, match="Office's own words"):
        officecom.Dispatch(ExceptionObj(0x800A03EC, "Office's own words")).get("ActiveSheet")
    with pytest.raises(officecom.OfficeError, match="The program refused that."):
        officecom.Dispatch(ExceptionObj(0x800A03EC)).get("ActiveSheet")
