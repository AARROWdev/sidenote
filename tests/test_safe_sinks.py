"""A message box that shows text from a file or a setting must show it as plain text. Qt reads a string with a tag
as rich text, and a tag like <img src="//host/share/x"> makes Windows contact that server with the login hash. Every message box goes
through safetext.plain_message (plain text, always); this scan fails on any direct call to QMessageBox's static helpers."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIRECT = re.compile(r"QMessageBox\.(warning|information|question|critical|about)\s*\(")


def _sources():
    for p in sorted(ROOT.glob("*.py")):
        if p.name != "safetext.py":
            yield p


def test_no_message_box_shows_text_as_rich_text_by_default():
    hits = []
    for p in _sources():
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if DIRECT.search(line):
                hits.append(f"{p.name}:{n}: {line.strip()[:110]}")
    assert not hits, "direct QMessageBox helpers (AutoText, so rich text): \n" + "\n".join(hits[:40]) + f"\n({len(hits)} total)"
