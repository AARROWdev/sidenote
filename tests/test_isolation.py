"""a test that leaves a dirty Editor open must not be able to write its capture into the NEXT test's data folder (the editor's 1.5 s autosave
timer fires whenever a later test pumps events, and store.home() reads SIDENOTE_DATA at call time)."""
import conftest
import store
from document import Document
from editor import Editor
from conftest import noise_image
from PySide6.QtTest import QTest


def test_a_dirty_editor_left_open_is_closed_and_its_autosave_stopped_between_tests(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "first"))
    ed = Editor(Document(noise_image(80, 60, seed=4)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    ed.show()
    ed._dirty = True  # (what a test that edits and ends without closing leaves)
    ed.autosave.setInterval(50)
    ed.autosave.start()
    assert conftest.close_live_editors() == 1
    assert not ed.isVisible() and not ed.autosave.isActive()
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "second"))  # the next test's folder ...
    QTest.qWait(200)  # ... while it pumps events for a while
    assert store.entries() == [], "nothing from the earlier test was written into it"


def test_the_self_test_puts_back_what_it_patches_in_a_finally():
    """the scrolling check patches ScrollRun.result to keep the run's pictures; an early return or a fault must not leave it patched. (The self test
    only runs inside Windows Sandbox, so the shape of the code is what can be checked here.)"""
    import ast
    import os

    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "selftest.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    restored_in_finally = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            for stmt in node.finalbody:
                if (isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == "result" for t in stmt.targets)
                        and isinstance(stmt.value, ast.Name) and stmt.value.id == "_real_result"):  # (the one that was saved before it was patched, not another)
                    restored_in_finally = True
    assert restored_in_finally, "ScrollRun.result is patched and must be restored, from the copy taken before, in a finally"
    saved = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_real_result" for t in n.targets)
             and isinstance(n.value, ast.Attribute) and n.value.attr == "result"]
    assert saved, "_real_result must be what ScrollRun.result was before it was patched"
