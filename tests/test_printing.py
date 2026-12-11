"""Nothing a test does may reach a real printer, and no test launches another program."""
import os

import pytest
from PySide6.QtGui import QPdfWriter

import export
from conftest import noise_image
from document import Document


class FakePrinter:
    """What a QPrinter reports, without asking Windows for its printer list (a real QPrinter does, and prints dump traces in the suite)."""

    def __init__(self, fmt, out=""):
        self.fmt, self.out = fmt, out

    def outputFormat(self):
        return self.fmt

    def outputFileName(self):
        return self.out


def test_a_real_printer_is_refused_in_test_mode_and_nothing_is_drawn():
    from PySide6.QtPrintSupport import QPrinter

    doc = Document(noise_image(40, 30))
    default = FakePrinter(QPrinter.NativeFormat)  # what the machine's default printer reports
    with pytest.raises(OSError, match="refused in test mode"):
        export.print_image(doc, default)
    assert not export._printer_allowed(default)


def test_a_pdf_printer_is_allowed_only_inside_the_temporary_folders(tmp_path):
    from PySide6.QtPrintSupport import QPrinter

    assert export._printer_allowed(FakePrinter(QPrinter.PdfFormat, str(tmp_path / "p.pdf")))
    assert not export._printer_allowed(FakePrinter(QPrinter.PdfFormat, os.path.join(os.path.expanduser("~"), "Documents", "oops.pdf")))
    assert not export._printer_allowed(FakePrinter(QPrinter.PdfFormat, ""))
    assert not export._printer_allowed(FakePrinter(QPrinter.NativeFormat, str(tmp_path / "p.pdf")))
    assert export._printer_allowed(QPdfWriter(str(tmp_path / "w.pdf")))


def test_a_printer_that_cannot_open_is_an_error_not_a_quiet_success(tmp_path):
    doc = Document(noise_image(40, 30))

    class Dead(QPdfWriter):  # a device whose painter cannot start
        def paintEngine(self):
            return None

    with pytest.raises(OSError):
        export.print_image(doc, Dead(str(tmp_path / "d.pdf")))
