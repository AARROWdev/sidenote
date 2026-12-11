"""Sidenote never reaches the network, and neither do the libraries it uses (nothing phones home, nothing checks for updates)."""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SOURCES = sorted(p for p in ROOT.glob("*.py"))

import network_modules

NETWORK_MODULES = set(network_modules.PYTHON)
NETWORK_QT = tuple(network_modules.QT)


def imports_of(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
            for a in node.names:
                yield node.module + "." + a.name


def test_no_source_file_imports_a_network_module():
    assert SOURCES
    for p in SOURCES:
        for name in imports_of(p):
            top = name.split(".")[0]
            assert top not in NETWORK_MODULES, f"{p.name} imports {name}"
            assert not any(q in name for q in NETWORK_QT), f"{p.name} imports {name}"


def test_no_source_file_contains_an_address_to_call_or_opens_one():
    for p in SOURCES:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"https?://|ftp://|wss?://", text), f"{p.name} has a web address"
        assert "QDesktopServices" not in text and "openUrl" not in text, p.name
        assert "QUrl" not in text, p.name


def test_the_html_that_a_guide_writes_loads_nothing_from_elsewhere(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT))
    from conftest import noise_image
    from document import Document, Item
    from export import export_guide

    d = Document(noise_image(100, 80))
    d.add(Item("pin", x=5, y=5, text="x"))
    r = export_guide([d], str(tmp_path / "g"), "t")
    html = Path(r["html"]).read_text(encoding="utf-8")
    assert not re.search(r"(src|href)\s*=\s*[\"'](?!images/)", html)
    assert "http" not in html and "<script" not in html and "@import" not in html and "url(" not in html


def test_the_whole_program_runs_with_every_route_to_the_network_unimportable():
    r = subprocess.run([sys.executable, "-I", str(ROOT / "tests" / "no_network_flow.py")], capture_output=True, text=True, timeout=170, cwd=str(ROOT))
    assert r.returncode == 0 and r.stdout.startswith("OK"), r.stdout + r.stderr


def test_the_requirements_name_only_pyside6():
    lines = [l.strip() for l in (ROOT / "requirements.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
    assert len(lines) == 1 and lines[0].lower().startswith("pyside6")


def test_no_program_file_imports_concurrent_futures_or_multiprocessing():
    """concurrent.futures reaches for multiprocessing (concurrent.futures.process), which needs sockets: in the packed program, built without them, the program then
    does not even start (found by the built-program test after GridRun began to use a thread pool)."""
    import ast
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for name in sorted(os.listdir(root)):
        if not name.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(root, name), encoding="utf-8").read())
        for n in ast.walk(tree):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            bad += [f"{name}:{n.lineno} imports {m}" for m in mods if m.split(".")[0] in ("concurrent", "multiprocessing")]
    assert bad == [], bad

