"""Every file in the built program is matched to the component it comes from and to the license texts that ship with it.

Run after a build (build.ps1 does): `python tests/check_licenses.py build\\dist\\Sidenote` checks that every executable, DLL and
module in the folder is in the table below, and that each license file named here is in the program's LICENSES folder. It can also
write THIRD-PARTY-NOTICES.md from the same table (`--write`), so the notices and the check cannot drift apart."""
import fnmatch
import os
import sys

MS = ("Microsoft Visual C++ runtime and Windows API stubs", "Microsoft; redistributed under the Microsoft Visual C++ Redistributable terms",
      [], "Microsoft Corporation")
# (file name pattern relative to the program folder, component, license, texts, copyright notice)
TABLE = [
    ("Sidenote.exe", "Sidenote program and the PyInstaller bootloader", "GPL-2.0-or-later with the PyInstaller bootloader exception",
     ["PyInstaller-COPYING.txt"], "Copyright (c) 2013-2026, PyInstaller Development Team"),
    ("_internal/VCRUNTIME140*.dll", *MS), ("_internal/MSVCP140*.dll", *MS), ("_internal/ucrtbase.dll", *MS),
    ("_internal/api-ms-win-*.dll", *MS),
    ("_internal/python3.dll", "Python", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/python314.dll", "Python", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/unicodedata.pyd", "Python", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/_queue.pyd", "Python", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/_uuid.pyd", "Python", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/_wmi.pyd", "Python", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/_ctypes.pyd", "Python and libffi", "PSF-2.0; MIT", ["PSF-2.0.txt", "libffi.txt"], "Copyright (c) 2001-2026 Python Software Foundation; libffi - Copyright (c) 1996-2026 Anthony Green, Red Hat, Inc and others"),
    ("_internal/libffi-8.dll", "libffi", "MIT", ["libffi.txt"], "Copyright (c) 1996-2026 Anthony Green, Red Hat, Inc and others"),
    ("_internal/_hashlib.pyd", "Python and OpenSSL", "PSF-2.0; Apache-2.0", ["PSF-2.0.txt", "OpenSSL-Apache-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation; OpenSSL project authors"),
    ("_internal/libcrypto-3.dll", "OpenSSL libcrypto", "Apache-2.0", ["OpenSSL-Apache-2.0.txt"], "Copyright (c) 1998-2026 The OpenSSL Project Authors"),
    ("_internal/_lzma.pyd", "Python and xz (liblzma)", "PSF-2.0; public domain (xz)", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation; xz (liblzma) is in the public domain"),
    ("_internal/_bz2.pyd", "Python and bzip2", "PSF-2.0; bzip2 license", ["PSF-2.0.txt", "bzip2.txt"], "Copyright (c) 2001-2026 Python Software Foundation; bzip2 - Copyright (C) 1996-2019 Julian R Seward"),
    ("_internal/_zstd.pyd", "Python and zstd", "PSF-2.0; BSD-3-Clause", ["PSF-2.0.txt", "zstd.txt"], "Copyright (c) 2001-2026 Python Software Foundation; zstd - Copyright (c) Meta Platforms, Inc. and affiliates"),
    ("_internal/_decimal.pyd", "Python and libmpdec", "PSF-2.0; BSD-2-Clause", ["PSF-2.0.txt", "libmpdec.txt"], "Copyright (c) 2001-2026 Python Software Foundation; libmpdec - Copyright (c) 2008-2020 Stefan Krah"),
    ("_internal/PySide6/plugins/imageformats/qjpeg.dll", "Qt JPEG plugin with libjpeg-turbo", "LGPL-3.0-only; IJG; BSD-3-Clause",
     ["LGPL-3.0-only.txt", "libjpeg-turbo.txt", "IJG.txt"], "Copyright (C) The Qt Company Ltd.; Copyright (C) 1991-2026 The libjpeg-turbo Project and many others"),
    ("_internal/PySide6/plugins/imageformats/qtiff.dll", "Qt TIFF plugin with libtiff", "LGPL-3.0-only; libtiff",
     ["LGPL-3.0-only.txt", "libtiff.txt"], "Copyright (C) The Qt Company Ltd.; libtiff - Copyright (c) 1988-1997 Sam Leffler; Copyright (c) 1991-1997 Silicon Graphics, Inc."),
    ("_internal/PySide6/plugins/imageformats/qwebp.dll", "Qt WebP plugin with libwebp", "LGPL-3.0-only; BSD-3-Clause",
     ["LGPL-3.0-only.txt", "libwebp.txt"], "Copyright (C) The Qt Company Ltd.; libwebp - Copyright (c) 2010, Google Inc."),
    ("_internal/PySide6/plugins/imageformats/*.dll", "Qt image format plugins", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/PySide6/plugins/platforms/*.dll", "Qt platform plugins", "LGPL-3.0-only", ["LGPL-3.0-only.txt", "Qt-LGPL-3.0-qtbase.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/PySide6/plugins/styles/*.dll", "Qt style plugin", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/PySide6/plugins/generic/*.dll", "Qt generic plugin", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/PySide6/**", "Qt for Python (PySide6) and Qt 6", "LGPL-3.0-only (Qt and PySide6; see the relinking notice)",
     ["LGPL-3.0-only.txt", "GPL-3.0-only.txt", "Qt-LGPL-3.0-qtbase.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/shiboken6/**", "Shiboken6", "LGPL-3.0-only", ["LGPL-3.0-only.txt", "GPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/pyside6.abi3.dll", "Qt for Python (PySide6)", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/QtCore.pyd", "Qt for Python (PySide6)", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/QtGui.pyd", "Qt for Python (PySide6)", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/QtPrintSupport.pyd", "Qt for Python (PySide6)", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/QtWidgets.pyd", "Qt for Python (PySide6)", "LGPL-3.0-only", ["LGPL-3.0-only.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/Qt6Core.dll", "Qt 6 Core (with zlib, PCRE2, double-conversion, tinycbor)", "LGPL-3.0-only; zlib; BSD-3-Clause; MIT; PCRE2 BSD",
     ["LGPL-3.0-only.txt", "Qt-LGPL-3.0-qtbase.txt", "zlib.txt", "PCRE2.txt", "double-conversion.txt", "tinycbor.txt"],
     "Copyright (C) The Qt Company Ltd. and other contributors; zlib - Jean-loup Gailly and Mark Adler; PCRE2 - University of Cambridge"),
    ("_internal/Qt6Gui.dll", "Qt 6 GUI (with FreeType, HarfBuzz, libpng, md4c, libjpeg-turbo)", "LGPL-3.0-only; FTL; MIT; zlib; libpng; IJG",
     ["LGPL-3.0-only.txt", "Qt-LGPL-3.0-qtbase.txt", "FTL.txt", "harfbuzz.txt", "libpng.txt", "md4c.txt", "zlib.txt", "IJG.txt", "Unicode-3.0.txt"],
     "Copyright (C) The Qt Company Ltd. and other contributors; FreeType Project (FTL); HarfBuzz - Copyright 2010-2022 Google, Inc.; libpng - The PNG Reference Library Authors; md4c - Copyright 2016-2026 Martin Mitas; Unicode Consortium"),
    ("_internal/Qt6Widgets.dll", "Qt 6 Widgets", "LGPL-3.0-only", ["LGPL-3.0-only.txt", "Qt-LGPL-3.0-qtbase.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/Qt6PrintSupport.dll", "Qt 6 PrintSupport", "LGPL-3.0-only", ["LGPL-3.0-only.txt", "Qt-LGPL-3.0-qtbase.txt"], "Copyright (C) The Qt Company Ltd. and other contributors"),
    ("_internal/fonts/**", "Inter typeface", "SIL Open Font License 1.1", ["Inter-OFL-LICENSE.txt"], "Copyright 2016 The Inter Project Authors"),
    ("_internal/base_library.zip", "Python standard library", "PSF-2.0", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
    ("_internal/**/*.pyc", "Python standard library and program modules", "PSF-2.0; Sidenote (MIT)", ["PSF-2.0.txt"], "Copyright (c) 2001-2026 Python Software Foundation"),
]
# Qt's software OpenGL fallback (Mesa llvmpipe): not shipped, since Sidenote does not use it. A build that contains it fails the check.
FORBIDDEN = "opengl32sw.dll"
NOTICE_FILES = ["LICENSE", "README.md", "THIRD-PARTY-NOTICES.md"]


def match(rel: str):
    for pat, *rest in TABLE:
        if fnmatch.fnmatch(rel, pat) or (pat.endswith("/**") and rel.startswith(pat[:-3] + "/")):
            return (pat,) + tuple(rest)
    return None


def inventory(folder: str):
    out = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/")
            out.append(rel)
    return sorted(out)


def check(folder: str, licenses_dir: str) -> list:
    problems = []
    for rel in inventory(folder):
        if os.path.basename(rel).lower() == FORBIDDEN:
            problems.append("the software OpenGL fallback is in the program (build.ps1 must remove it): " + rel)
        if rel.lower().endswith((".exe", ".dll", ".pyd", ".zip", ".pyc")) or rel.startswith("_internal/PySide6/") or rel.startswith("_internal/shiboken6/"):
            if match(rel) is None:
                problems.append("not in the license table: " + rel)
    for _pat, _component, _lic, texts, _c in TABLE:
        for t in texts:
            if not (os.path.isfile(os.path.join(licenses_dir, t)) or os.path.isfile(os.path.join(os.path.dirname(licenses_dir), t))):
                problems.append("license text missing from the LICENSES folder: " + t)
    return problems


def notices() -> str:
    lines = ["# Third-party software in Sidenote", "",
             "Sidenote itself is MIT-licensed (see `LICENSE`). The Windows program bundles the software below. Each one keeps its own license.",
             "The full text of every license named here is in the `LICENSES` folder, beside the program (copied by the build).", "",
             "| Files in the program | Component | License | Texts in `LICENSES` | Copyright notice |", "|---|---|---|---|---|"]
    for pat, component, lic, texts, copy in TABLE:
        lines.append(f"| `{pat}` | {component} | {lic} | {', '.join(texts)} | {copy} |")
    lines += ["", "## Notes", "",
              "- The Microsoft runtime files are redistributed under the Visual C++ Redistributable terms. The text of those terms is not in the `LICENSES` folder: it is Microsoft's own, and it is published at Microsoft's site.",
              "- Python package versions and their license identifiers were read from the installed packages (pip-licenses) when the program was built; see `LICENSES/python-packages.md`.",
              "- The LGPL components may be replaced by another compatible build of them in the program folder (the relinking right of LGPL-3.0, section 4).",
              "- The Qt Virtual Keyboard, the QML, network, PDF, SVG, OpenGL and SQL modules and the software OpenGL fallback are removed from the program (see `build.ps1`).", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    if "--write" in sys.argv:
        with open(os.path.join(root, "THIRD-PARTY-NOTICES.md"), "w", encoding="utf-8", newline="") as f:
            f.write(notices())
        print("written")
        sys.exit(0)
    folder = sys.argv[1]
    problems = check(folder, os.path.join(folder, "LICENSES"))
    for p in problems:
        print(p)
    sys.exit(1 if problems else 0)
