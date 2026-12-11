"""The built program (build/dist/Sidenote), when it has been built: it holds nothing that can reach the network and it runs."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "build" / "dist" / "Sidenote"
pytestmark = pytest.mark.skipif(not (DIST / "Sidenote.exe").exists() or sys.platform != "win32", reason="not built (run build.ps1)")


def test_the_built_folder_holds_nothing_that_can_reach_the_network():
    sys.path.insert(0, str(ROOT / "tests"))
    from check_bundle import offenders

    assert offenders(DIST) == []


def test_the_built_program_starts_and_does_its_work_on_a_hidden_desktop():
    sys.path.insert(0, str(ROOT / "tests"))
    from hidden import run_command

    res = run_command(lambda result: f'"{DIST / "Sidenote.exe"}" --smoke "{result}"', str(DIST), timeout=120)
    assert res.get("ok") is True, res
    assert res["network_modules"] == [] and res["icon"] is True


def test_the_self_test_refuses_to_run_outside_the_sandbox(tmp_path):
    import subprocess

    r = subprocess.run([str(DIST / "Sidenote.exe"), "--selftest", str(tmp_path / "x.json")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and not (tmp_path / "x.json").exists()


def test_the_bundle_check_refuses_the_svg_and_pdf_modules():
    """an SVG or PDF module in the program can open links, so the bundle check refuses them by name (qsvg, qpdf)."""
    import check_bundle

    for name in ("PySide6/qsvg.dll", "PySide6/plugins/imageformats/qsvg.dll", "PySide6/qpdf.dll", "PySide6/Qt6Svg.dll", "PySide6/Qt6Pdf.dll"):
        assert check_bundle.FORBIDDEN.search(name), name
