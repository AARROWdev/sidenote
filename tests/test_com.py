"""The shared COM layer (com.py) against a COM object made in Python: how a method is found, that every object is let go of exactly once on
every way out (including a failure part way), and that nothing stays counted as live. This is the leak test the video, audio, UI
Automation and text-recognition code all rely on."""
import ctypes
import gc
from ctypes import POINTER, c_int32, c_uint32, c_void_p

import pytest

import com


class Fake:
    """A COM object whose methods are Python functions: QueryInterface 0, AddRef 1, Release 2, then `methods` from 3."""

    def __init__(self, methods=None, name="fake"):
        self.releases = 0
        self.calls = []
        qi_t = ctypes.WINFUNCTYPE(c_int32, c_void_p, c_void_p, c_void_p)
        ref_t = ctypes.WINFUNCTYPE(c_uint32, c_void_p)

        def qi(this, iid, out):
            child = Fake(name="child")
            keep.append(child)
            ctypes.cast(out, POINTER(c_void_p))[0] = child.ptr.value
            return 0

        def add(this):
            return 2

        def rel(this):
            self.releases += 1
            return 1

        def m3(this, a):
            self.calls.append(("m3", a))
            return 0 if a >= 0 else -2147467259  # E_FAIL-ish (0x80004005)

        def m4(this, out):
            ctypes.cast(out, POINTER(c_void_p))[0] = keep_child().ptr.value
            return 0

        def keep_child():
            c = Fake(name="grandchild")
            keep.append(c)
            return c

        keep = self.keep = []
        self._fns = [qi_t(qi), ref_t(add), ref_t(rel), ctypes.WINFUNCTYPE(c_int32, c_void_p, c_int32)(m3),
                     ctypes.WINFUNCTYPE(c_int32, c_void_p, c_void_p)(m4)]
        self.table = (c_void_p * len(self._fns))(*[ctypes.cast(f, c_void_p).value for f in self._fns])
        self.obj = ctypes.c_void_p(ctypes.addressof(self.table))
        self.holder = ctypes.pointer(self.obj)  # the object: its first field is the table
        self.ptr = c_void_p(ctypes.addressof(self.obj))
        self.name = name


@pytest.fixture(autouse=True)
def nothing_live_before_and_after():
    gc.collect()
    before = com.live_count()
    noted = len(com.forgotten())
    yield
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)  # widgets closed in the test are deleted before the count
    gc.collect()
    assert com.live_count() == before, com.live_names()
    assert len(com.forgotten()) == noted, com.forgotten()[noted:]


def test_a_method_is_found_by_its_place_and_a_failure_code_becomes_an_error():
    f = Fake()
    o = com.Obj(f.ptr, "fake")
    assert o.call(3, [c_int32], 5) == 0 and f.calls == [("m3", 5)]
    o.call_ok(3, [c_int32], 1)
    with pytest.raises(com.ComError) as e:
        o.call_ok(3, [c_int32], -1, what="the thing")
    assert e.value.hr == 0x80004005 and "the thing failed (0x80004005)" in str(e.value) and isinstance(e.value, OSError)
    o.release()


def test_release_gives_the_reference_back_exactly_once_however_often_it_is_asked():
    f = Fake()
    o = com.Obj(f.ptr, "fake")
    assert com.live_count() >= 1 and o.alive
    o.release()
    o.release()
    assert f.releases == 1 and not o.alive
    with pytest.raises(OSError):
        o.call(3, [c_int32], 1)  # a call after release is an error, not a crash


def test_a_with_block_releases_on_a_failure_part_way():
    f = Fake()
    with pytest.raises(com.ComError):
        with com.Obj(f.ptr, "fake") as o:
            o.call_ok(3, [c_int32], -1)
    assert f.releases == 1


def test_a_forgotten_object_is_released_when_it_is_collected_and_noted():
    f = Fake()
    o = com.Obj(f.ptr, "forgotten")
    assert "forgotten" in com.live_names()
    del o
    gc.collect()
    assert f.releases == 1 and "forgotten" not in com.live_names()
    assert com.forgotten()[-1] == "forgotten", "the live count is 0 again, so only this note shows that nobody released it"
    del com._forgotten[-1]  # (the note is this test's own: the fixture must not fail it)


def test_a_release_that_was_made_is_not_noted_and_a_function_that_forgets_one_is_the_case_the_count_cannot_see():
    f = Fake()

    def careful():
        with com.Obj(f.ptr, "careful"):
            pass

    careful()
    gc.collect()
    assert "careful" not in com.forgotten() and f.releases == 1
    g = Fake()

    def forgetful():
        com.Obj(g.ptr, "forgetful")  # never released by the code

    forgetful()
    gc.collect()
    assert com.live_count() == 0 and g.releases == 1, "the live count after a collection is 0: it cannot see this"
    assert com.forgotten()[-1] == "forgetful"
    del com._forgotten[-1]


def test_a_bag_releases_everything_it_holds_newest_first_even_when_the_block_fails():
    fakes = [Fake(name=f"f{i}") for i in range(3)]
    with pytest.raises(RuntimeError):
        with com.Bag() as bag:
            for f in fakes:
                bag.add(com.Obj(f.ptr, f.name))
            raise RuntimeError("part way")
    assert [f.releases for f in fakes] == [1, 1, 1]
    assert not {"f0", "f1", "f2"} & set(com.live_names())


def test_a_null_pointer_is_refused_and_an_out_pointer_that_stayed_null_is_none():
    with pytest.raises(OSError):
        com.Obj(0)
    assert com.take(c_void_p(0)) is None


def test_methods_that_hand_out_other_objects_give_owned_objects_that_are_counted():
    f = Fake()
    with com.Obj(f.ptr, "parent") as o:
        child = o.get_pointer(4, "child")
        assert child.alive and "child" in com.live_names()
        child.release()
    assert "child" not in com.live_names()


def test_the_rest_of_the_program_uses_this_layer_and_none_of_its_own():
    """ocr.py and uia.py take their COM objects from com.py (one place to get release right)."""
    import ocr
    import uia

    assert ocr._Obj is com.Obj and ocr.GUID is com.GUID and ocr._check is com.check
    assert uia.com is com
