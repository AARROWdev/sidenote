"""The words the program shows (and its code's strings) are American spelling (the rule for UI text). A British spelling fails this."""
import ast
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRITISH = re.compile(r"colour|favourit|behaviour|centre|\bgrey\b|cancelled|labelled|licence|recognis|organis|\bmodelled\b|travelled", re.I)
# these are data values kept as they are (saved in files, or internal names of a stored choice), not words the person reads
DATA_VALUES = {"colour", "replace_colour", "centre"}


def test_no_british_spelling_in_the_program_strings():
    bad = []
    for path in sorted(glob.glob(os.path.join(ROOT, "*.py"))):
        tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
                if text in DATA_VALUES:
                    continue
                if BRITISH.search(text):
                    bad.append(f"{os.path.basename(path)}:{node.lineno}: {text[:70]!r}")
    assert not bad, "British spelling in the program's strings (use American):\n" + "\n".join(bad[:40])
