"""The Sandbox self test drives the area picker, so it must work with adjusting on (the default) and off."""
import pytest
from PySide6.QtCore import QPoint, QRect

import selftest
from test_app import make, run_later


@pytest.mark.parametrize("adjust", [True, False])
def test_the_self_tests_area_step_makes_the_capture_whether_adjusting_is_on_or_off(adjust):
    ctl = make()
    try:
        ctl.settings["adjust_area"] = adjust
        run_later(ctl, "region")
        pk = ctl.pickers[0]
        selftest.take_area(pk, QPoint(100, 50), QPoint(299, 149))
        assert len(ctl.editors) == 1 and ctl.pickers == [] and not ctl._busy  # (the scrolling check after it gets a fresh picker)
        d = ctl.editors[0].canvas.doc
        assert (d.base.width(), d.base.height()) == (200, 100)
        for e in list(ctl.editors):
            e._dirty = False
            e.close()
    finally:
        ctl.quit()  # (the controller's own windows and pickers go with it: nothing is left for the end of the test session)
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


def test_the_self_test_has_no_other_step_that_takes_an_area_by_hand():
    """Every picker step of selftest.py that ends an area pick goes through take_area (a bare release + _finish would hang on adjusting)."""
    import re
    import inspect

    src = inspect.getsource(selftest)
    for m in re.finditer(r"ctl\.start\(\"(region|record|text)\"\)", src):
        window = src[m.end():m.end() + 900]
        assert "take_area(" in window or "pk.model.cancel()" in window, f"a {m.group(1)} pick in selftest.py is not finished through take_area"
