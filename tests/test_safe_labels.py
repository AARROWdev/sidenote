"""A label, a button, a tooltip or a title that shows text from a file, a setting or a name is
given that text through safetext.plain (the angle brackets become look-alikes) or is set to plain text. Qt reads a string with a tag
as rich text, which can make Windows contact a network server with the login hash. This scan fails on any dynamic text that is not
guarded. Literal texts written in the code are not dynamic and are not checked."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Rich text is read only by labels and tooltips. Line edits, text edits, buttons and check boxes never read a tag, so changing
# their text would only change what the person typed; they are not checked.
SINK = re.compile(r"QLabel\(|setToolTip\(|(?:label|lbl|tip|badge|caption|hint|note)\w*\.setText\(", re.I)
LITERAL = re.compile(r"\(\s*(\"[^\"]*\"|'[^']*')\s*\)|\(\s*\)")
GUARD = re.compile(r"PlainText|plain\(|plain_label|safetext\.plain")


def test_every_dynamic_label_tooltip_and_title_is_plain_or_guarded():
    hits = []
    for p in sorted(ROOT.glob("*.py")):
        if p.name == "safetext.py":
            continue
        src = p.read_text(encoding="utf-8").splitlines()
        for i, ln in enumerate(src):
            if not SINK.search(ln) or LITERAL.search(ln):
                continue
            ctx = "\n".join(src[max(0, i - 3): i + 4])
            if GUARD.search(ctx):
                continue
            hits.append(f"{p.name}:{i + 1}: {ln.strip()[:100]}")
    assert not hits, "dynamic text in a label, tooltip or title without plain text:\n" + "\n".join(hits[:30]) + f"\n({len(hits)} total)"
