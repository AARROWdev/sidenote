"""os.path.realpath opens a linked share before anything refuses it, so product code never calls it. A link is found
with store.has_link (lstat and junction checks), which does not follow the link."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CALL = re.compile(r"os\.path\.realpath\(")


def test_no_product_code_resolves_a_path_with_realpath():
    hits = []
    for p in sorted(ROOT.glob("*.py")):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if CALL.search(line):
                hits.append(f"{p.name}:{n}: {line.strip()[:110]}")
    assert not hits, "realpath in product code (it opens a linked share):\n" + "\n".join(hits)


def test_a_linked_folder_is_found_without_following_it(tmp_path):
    import store

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    import subprocess
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True, check=True)  # a junction: needs no rights
    assert store.has_link(str(link)) is True
    assert store.has_link(str(real)) is False
    assert store.has_link(str(link / "x")) is True
