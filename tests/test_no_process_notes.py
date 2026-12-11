"""Process notes are not written into the source: finding numbers in comments and docstrings, round and audit labels, finding codes,
owner and approval notes, and commit hashes in prose. Every tracked text file is checked (not only Python), except the licence
texts, which are copied verbatim from their authors. The patterns are split so this file itself contains none of the words."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXEMPT_FILES = {"hotkeys.py", "test_hotkeys.py", "test_no_process_notes.py"}
EXEMPT_DIRS = {".git", ".venv", "build", "dist", "__pycache__", "LICENSES"}
PATS = [
    (re.compile(r"(?<!p)r[e]view", re.I), "audit word"),
    (re.compile(r"\bfind[i]ngs\b", re.I), "finding word"),
    (re.compile(r"\bround\s+\d", re.I), "round n"),
    (re.compile(r"(?<![\w#])[BMN]\d{1,2}(?![\w])"), "finding id"),
    (re.compile(r"(?<![\w#])[XYJN]\d{1,2}(?:/[XYJN]?\d{1,2})?(?![\w])"), "finding code"),
    (re.compile(r"(?<![\w#])[A-Z]\d{1,2}:"), "finding code"),
    (re.compile(r"\([A-Z]\d{1,2}:"), "finding code"),
    (re.compile(r"\bP\d{1,3}\b"), "finding code"),
    (re.compile(r"\bab[6]", re.I), "ab name"),
    (re.compile(r"def test_[a-z]{1,2}\d+[a-z]?_"), "test name with a code"),
    (re.compile(r"\b(pass|item)\s+\d+[a-z]?:", re.I), "pass or item label"),
    (re.compile(r"\bthe owner\b", re.I), "owner note"),
    (re.compile(r"\bapprove[d]\b", re.I), "approval note"),
    (re.compile(r"\bM[i]lestone\s*\d", re.I), "milestone"),
    (re.compile(r"\bM[4]\b"), "milestone"),
    (re.compile(r"^\s*\"\"\"#\d+[:.]"), "finding number"),
    (re.compile(r"\(#\d+\)"), "finding number"),
    (re.compile(r"\bt[i]cket\b", re.I), "task tag"),
    (re.compile(r"\bRB\d"), "audit tag"),
    (re.compile(r"#[^\n\"']*?(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b"), "commit-like hash in a comment"),
]


def _text_files():
    """every file under the project that is text (binary files, the build and the virtual environment are skipped)"""
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or any(part in EXEMPT_DIRS or part.startswith(".") for part in p.relative_to(ROOT).parts[:-1]):
            continue
        if p.name in EXEMPT_FILES:
            continue
        try:
            yield p, p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


def test_no_process_note_is_in_the_source():
    hits = []
    for p, text in _text_files():
        rel = p.relative_to(ROOT).as_posix()
        for n, line in enumerate(text.splitlines(), 1):
            for rx, label in PATS:
                if rx.search(line):
                    hits.append(f"{rel}:{n} [{label}]")
                    break
    assert not hits, "process notes in the source: " + ", ".join(hits[:40]) + f" ({len(hits)} total)"
