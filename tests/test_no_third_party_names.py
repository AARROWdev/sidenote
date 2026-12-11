"""No word or phrase of the banned list appears in the source. The list is stored as SHA-256 hashes of the lower-case phrases, so the
names themselves are not written here. Each line is split into words, and every run of one to three words is hashed and compared."""
import hashlib
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
BANNED = {
    "bd34967b7f70f07b9108a4a4dfee9e360157f434fb3ab9681b797d06761568da",
    "08c900ea619369276730b9b72250c33cc84712825886aa42c2251ea311163312",
    "9f043b3aa6954ca95f18dbd6ce2c6cd01ff38a0be156826e974f4b368e8913a0",
}
EXEMPT = {"hotkeys.py", "test_hotkeys.py", "test_no_third_party_names.py"}


def _runs(line: str):
    words = re.findall(r"[a-z0-9]+", line.lower())
    for n in (1, 2, 3):
        for i in range(len(words) - n + 1):
            yield " ".join(words[i:i + n])


def test_no_banned_phrase_is_in_the_source():
    hits = []
    files = list(ROOT.glob("*.py")) + list((ROOT / "tests").glob("*.py")) + list((ROOT / "docs").glob("*.py")) + [ROOT / "README.md", ROOT / "BLUEBIRD.md"]
    for p in sorted(files):
        if not p.exists() or p.name in EXEMPT:
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for run in _runs(line):
                if hashlib.sha256(run.encode("utf-8")).hexdigest() in BANNED:
                    hits.append(f"{p.name}:{n}")
                    break
    assert not hits, "banned phrase in: " + ", ".join(hits[:40])
