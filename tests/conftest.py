"""Shared test setup: Qt runs without a screen (the offscreen platform), so no test ever touches the user's desktop."""
import os
import random
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tempfile

# Nothing a test does may reach the person's real captures (%LOCALAPPDATA%\Snapjot): from the first import on, the data folder is a
# temporary one, each test gets a fresh one of its own below, and store.home() refuses the real folder under pytest.
os.environ["SNAPJOT_DATA"] = tempfile.mkdtemp(prefix="snapjot-pytest-")
for _old in ("SIDENOTE_DATA", "SIDENOTE_HOME"):  # (the names from before the rename also override the folder: none may come from the shell)
    os.environ.pop(_old, None)
import atexit
import shutil

_RUN_DATA = os.environ["SNAPJOT_DATA"]
atexit.register(shutil.rmtree, _RUN_DATA, True)  # (a run leaves nothing behind in %TEMP%)


def pytest_sessionfinish(session, exitstatus):
    """Also when the interpreter dies at exit (the offscreen clipboard can crash it, and atexit then never runs)."""
    shutil.rmtree(_RUN_DATA, True)


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def _own_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("SNAPJOT_DATA", str(tmp_path / "snapjot-data"))
    monkeypatch.delenv("SIDENOTE_DATA", raising=False)
    monkeypatch.delenv("SIDENOTE_HOME", raising=False)


def close_live_editors() -> int:
    """Every Editor still open stops its autosave, is told it has nothing to keep, and closes. Returns how many were closed."""
    editor = sys.modules.get("editor")
    if editor is None:
        return 0
    import shiboken6

    n = 0
    for w in list(QApplication.topLevelWidgets()):
        if isinstance(w, editor.Editor) and shiboken6.isValid(w):
            try:
                w.autosave.stop()
                w._dirty = False
                w._discarded = True
                w.close()
                n += 1
            except RuntimeError:
                pass
    return n


@pytest.fixture(autouse=True)
def _no_look_left_behind():
    """The look a test applied (skin.apply) is not the next test's: the glow of the dusk look is drawn only while a look is in use."""
    yield
    import skin
    skin.reset()


@pytest.fixture(autouse=True)
def _no_editor_left_open():
    """An Editor a test left open (dirty, with its 1.5 s autosave timer running) would save its capture into whatever data folder the NEXT test is using
    (store.home() reads SNAPJOT_DATA when it is called). After every test every live Editor is closed (see close_live_editors)."""
    yield
    close_live_editors()


@pytest.fixture(autouse=True)
def _no_camera_held_over():
    """A made-up camera that a test left 'not given back' must not make the next test refuse to open one (the list is kept by the program, not by a recording)."""
    yield
    webcam = sys.modules.get("webcam")
    if webcam is not None:
        webcam._unreleased.clear()


@pytest.fixture(scope="session", autouse=True)
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    import gc

    for w in QApplication.topLevelWidgets():  # windows a test left (a bar, a dialog) are destroyed here, in order, not by the interpreter's exit
        w.close()
        w.deleteLater()
    for _ in range(3):
        app.processEvents()
        app.sendPostedEvents(None, 0)  # (DeferredDelete)
        gc.collect()
    app.clipboard().clear()  # the offscreen clipboard crashes at exit while it holds a mime data a test put there


def noise_image(w=320, h=200, seed=1) -> QImage:
    """A picture of random pixels: no two neighbours alike, so anything of it that survives a redaction shows."""
    img = QImage(w, h, QImage.Format_ARGB32)
    rnd = random.Random(seed)
    data = bytearray()
    for _ in range(w * h):
        data += bytes((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256), 255))
    mv = img.bits()
    mv[: len(data)] = bytes(data)
    return img


def pixels(img: QImage, rect) -> list:
    out = []
    for y in range(rect.y(), rect.y() + rect.height()):
        for x in range(rect.x(), rect.x() + rect.width()):
            out.append(img.pixel(x, y))
    return out


def same_fraction(a: QImage, b: QImage, rect) -> float:
    """How much of `rect` is pixel for pixel the same in the two pictures."""
    pa, pb = pixels(a, rect), pixels(b, rect)
    return sum(1 for x, y in zip(pa, pb) if x == y) / max(1, len(pa))


@pytest.fixture(autouse=True)
def _never_touch_the_real_pointer(monkeypatch):
    """No test moves the developer's pointer or sends a wheel turn: a test of the pointer way fakes capture._user32 itself."""
    import capture

    def refuse():
        raise RuntimeError("a test reached the real pointer: fake capture._user32")

    monkeypatch.setattr(capture, "_user32", refuse)


@pytest.fixture(autouse=True)
def _never_listen_to_the_real_mouse_or_ask_the_real_screen(monkeypatch):
    """No test installs a mouse hook or asks UI Automation about the developer's screen: step-capture tests give their own."""
    import steps
    import uia

    def refuse_hook():
        raise RuntimeError("a test reached the real mouse hook: pass hook_factory")

    def refuse_ask(x, y):
        raise RuntimeError("a test reached UI Automation: pass ask or replace uia._ask")

    def refuse_chain(hwnd, x, y):
        raise RuntimeError("a test reached UI Automation: pass inside_ask or replace uia._ask_chain")

    monkeypatch.setattr(steps, "_hook_api", refuse_hook)
    monkeypatch.setattr(uia, "_ask", refuse_ask)
    monkeypatch.setattr(uia, "_ask_chain", refuse_chain)


@pytest.fixture(autouse=True)
def _never_open_a_real_sound_device(monkeypatch):
    """No test opens the developer's microphone or listens to the sound the computer plays: a recorder test gives its own audio_factory."""
    import wasapi

    def refuse():
        raise RuntimeError("a test reached a real sound device: pass audio_factory")

    monkeypatch.setattr(wasapi, "_ole", refuse)


@pytest.fixture(autouse=True)
def _never_open_a_real_camera(monkeypatch):
    """No test opens the developer's camera (or even lists it): a recorder test gives its own camera_factory and camera names. Asking which cameras
    exist is answered with 'none' because the listing call fails here."""
    import mf

    def refuse():
        raise RuntimeError("a test reached a real camera: pass camera_factory / cameras")

    monkeypatch.setattr(mf, "_enum_cameras", refuse)


@pytest.fixture(autouse=True)
def _never_reach_a_real_scanner_or_camera(monkeypatch):
    """No test lists or opens the developer's scanner or camera (WIA): a test of the scanner way gives its own list and its own picture."""
    import wia

    def refuse_list():
        raise RuntimeError("a test reached a real scanner: replace wia._list")

    def refuse_acquire(*a):
        raise RuntimeError("a test reached a real scanner: replace wia._acquire")

    monkeypatch.setattr(wia, "_list", refuse_list)
    monkeypatch.setattr(wia, "_acquire", refuse_acquire)


@pytest.fixture(autouse=True)
def _no_com_object_outlives_a_test():
    """Every COM object (text recognition, UI Automation, video, sound) is let go of by the end of the test that made it: a forgotten release
    anywhere fails the test that exposed it, with the name of the object."""
    import gc

    import com

    gc.collect()
    before = com.live_count()
    noted = len(com.forgotten())
    yield
    gc.collect()
    assert com.live_count() == before, "COM objects left alive: " + ", ".join(com.live_names())
    assert len(com.forgotten()) == noted, "COM objects nobody released (the garbage collector had to): " + ", ".join(com.forgotten()[noted:])


@pytest.fixture(autouse=True)
def _no_window_outlives_a_test():
    """A window one test left open (an editor, a dialog) is hidden when it ends: the next test must not find it on the screen, where a click or a
    picture would meet it (step capture treats every open window of Snapjot's as its own). Hidden, not closed: closing would ask questions."""
    yield
    for w in QApplication.topLevelWidgets():
        try:
            if w.isVisible():
                w.hide()
        except RuntimeError:  # (already deleted)
            pass


def as_static(fn, kind=None):
    """A test stub for safetext.plain_message that keeps the old QMessageBox.<kind>(parent, title, text, ...) argument order. Only a
    call of that kind goes to the stub; any other kind falls through to the stub that was installed before (so two stubs can stand)."""
    import safetext
    from PySide6.QtWidgets import QMessageBox
    prev = safetext.plain_message
    icons = {"warning": QMessageBox.Warning, "information": QMessageBox.Information, "question": QMessageBox.Question,
             "critical": QMessageBox.Critical, "about": QMessageBox.NoIcon}

    def stub(parent, icon, title, text, *rest, **kw):
        if kind is None or icon == icons[kind]:
            return fn(parent, title, text, *rest, **kw)
        return prev(parent, icon, title, text, *rest, **kw)
    return stub


from safetext import plain_message as REAL_PLAIN_MESSAGE  # (the real one, for the tests that check it; the fixture below replaces it)


@pytest.fixture(autouse=True)
def no_modal_message(monkeypatch):
    """No test opens a real message box (a modal box waits for a person and would hang the run). Every message goes through
    safetext.plain_message: this replaces it with a recorder that returns the safe answer (No for a question, Ok otherwise).
    A test that cares about a message stubs it or reads `recorded`."""
    import safetext
    from PySide6.QtWidgets import QMessageBox

    recorded = []

    def recorder(parent, icon, title, text, *rest, **kw):
        recorded.append((icon, title, text))
        return QMessageBox.No if icon == QMessageBox.Question else QMessageBox.Ok

    monkeypatch.setattr(safetext, "plain_message", recorder)
    yield recorded
