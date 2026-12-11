"""A binary release ships the full text of every license it relies on (LGPL-3.0 with the GPL-3.0 text, Apache-2.0,
the MIT, BSD, PSF and IJG texts, and the others the bundled Qt modules carry), in a LICENSES folder that the build copies beside the
program. The notices file names that folder."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIC = ROOT / "LICENSES"
MARKERS = {
    "LGPL-3.0-only.txt": "GNU LESSER GENERAL PUBLIC LICENSE",
    "GPL-3.0-only.txt": "GNU GENERAL PUBLIC LICENSE",
    "Apache-2.0.txt": "Apache License",
    "MIT.txt": "Permission is hereby granted",
    "BSD-3-Clause.txt": "Redistribution and use in source and binary forms",
    "PSF-2.0.txt": "PYTHON SOFTWARE FOUNDATION LICENSE",
}


def test_the_full_license_texts_are_in_the_licenses_folder():
    missing = [name for name in MARKERS if not (LIC / name).is_file()]
    assert not missing, f"missing license texts: {missing}"
    wrong = [n for n, phrase in MARKERS.items() if phrase not in (LIC / n).read_text(encoding="utf-8", errors="replace")]
    assert not wrong, f"these files do not hold their license: {wrong}"


def test_the_build_copies_the_licenses_and_the_notices_name_them():
    build = (ROOT / "build.ps1").read_text(encoding="utf-8")
    assert "LICENSES" in build, "build.ps1 does not copy the LICENSES folder into the program"
    notices = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert "LICENSES" in notices, "THIRD-PARTY-NOTICES.md does not name the LICENSES folder"


def test_the_software_opengl_fallback_is_not_in_a_build(tmp_path):
    """Sidenote does not use Qt's software OpenGL fallback (Mesa): build.ps1 removes it, and the check fails on a build that holds it."""
    import sys

    sys.path.insert(0, str(ROOT / "tests"))
    import check_licenses

    folder = tmp_path / "Sidenote"
    (folder / "_internal" / "PySide6").mkdir(parents=True)
    (folder / "_internal" / "PySide6" / "opengl32sw.dll").write_bytes(b"MZ")
    problems = check_licenses.check(str(folder), str(tmp_path / "LICENSES"))
    assert any("software OpenGL fallback" in p for p in problems), problems
    build = (ROOT / "build.ps1").read_text(encoding="utf-8")
    assert "opengl32sw.dll" in build and "still in the build" in build, "build.ps1 does not remove the software OpenGL fallback"
