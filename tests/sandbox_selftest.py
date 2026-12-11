r"""Runs checks of the PACKED program inside Windows Sandbox (a throwaway machine): nothing of it touches this computer's screen
or keyboard.

  python tests/sandbox_selftest.py            the program's real self test: a real screen grab, the real window list, a real key
                                              press and the exports of a real capture (build\dist\Sidenote)
  python tests/sandbox_selftest.py dpi        the same self test at several display scales (100%, 125%, 150% ...), the scale changed
                                              from inside the Sandbox
  python tests/sandbox_selftest.py repeat 1.25 20
                                              the self test again and again at ONE display scale (after one uncounted run at 100%), to find out
                                              whether a check that failed once is a real fault or a one-off; every run's result is kept
  python tests/sandbox_selftest.py installer the installer: silent per-user install, the shortcuts and the start-up entry, the
                                              installed program working, uninstall refused while it runs, uninstall clean
                                              (dist\SidenoteSetup-<ver>.exe)

Needs build.ps1 to have run. One Sandbox can run at a time on a PC; a running one is never closed by this script unless it started it.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "build" / "dist" / "Sidenote"


def sandbox_pids():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-Process WindowsSandbox* -ErrorAction SilentlyContinue | ForEach-Object { $_.Id }"],
                         capture_output=True, text=True).stdout.split()
    return {int(x) for x in out if x.isdigit()}


def run_in_sandbox(folders, command, result_name, timeout=420):
    """folders: [(host folder, sandbox folder, read-only)]. command runs at logon inside. Returns the parsed result JSON."""
    if sandbox_pids():
        sys.exit("a Windows Sandbox is already running: only one can run at a time, and it may not be mine to close")
    evidence = Path(os.environ.get("SIDENOTE_EVIDENCE") or tempfile.gettempdir()) / ("sidenote-sbx-" + time.strftime("%H%M%S"))
    evidence.mkdir(parents=True)
    folders = list(folders) + [(evidence, r"C:\evidence", False)]
    mapped = "".join(
        f"    <MappedFolder><HostFolder>{h}</HostFolder><SandboxFolder>{s}</SandboxFolder><ReadOnly>{str(ro).lower()}</ReadOnly></MappedFolder>\n"
        for h, s, ro in folders)
    wsb = evidence / "run.wsb"
    wsb.write_text(f"<Configuration>\n  <VGpu>Disable</VGpu>\n  <Networking>Disable</Networking>\n  <MappedFolders>\n{mapped}  </MappedFolders>\n"
                   f"  <LogonCommand><Command>{command}</Command></LogonCommand>\n</Configuration>\n", encoding="utf-8")
    before = sandbox_pids()
    subprocess.Popen(["WindowsSandbox.exe", str(wsb)])
    result = evidence / result_name
    deadline = time.time() + timeout
    while time.time() < deadline and not result.exists():
        time.sleep(5)
    time.sleep(3)
    for pid in sandbox_pids() - before:  # only what this run started
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue"])
    if not result.exists():
        sys.exit("nothing was written (evidence folder: %s)" % evidence)
    return json.loads(result.read_text(encoding="utf-8-sig")), evidence


def report(data, evidence):
    for k, v in data.items():
        if not k.startswith("_"):
            print(("PASS " if v["ok"] else "FAIL ") + k, "" if v["ok"] else json.dumps(v["detail"])[:400])
    print("ALL OK" if data.get("_all_ok") else "FAILED", "- evidence:", evidence)
    sys.exit(0 if data.get("_all_ok") else 1)


def _write_sample_pdf(path):
    """A two-page PDF made here (Qt's own writer): the installed program is asked to draw it."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QGuiApplication, QPageSize, QPainter, QPdfWriter

    app = QGuiApplication.instance() or QGuiApplication([])
    w = QPdfWriter(str(path))
    w.setPageSize(QPageSize(QPageSize.A6))
    p = QPainter(w)
    for i in range(2):
        if i:
            w.newPage()
        p.fillRect(QRect(200, 200, 2000, 2000), QColor("black"))
    p.end()
    del app


def main(argv):
    if argv[1:2] == ["installer"]:
        setups = sorted((ROOT / "dist").glob("SidenoteSetup-*.exe"))
        if not setups:
            sys.exit("build the installer first (build.ps1)")
        setup_dir = Path(os.environ.get("SIDENOTE_EVIDENCE") or tempfile.gettempdir()) / "sidenote-setup-only"
        setup_dir.mkdir(exist_ok=True)
        for old in setup_dir.glob("*"):
            old.unlink()
        (setup_dir / setups[-1].name).write_bytes(setups[-1].read_bytes())
        _write_sample_pdf(setup_dir / "sample.pdf")  # (the installed program draws it in its helper process: installer_check.ps1)
        data, ev = run_in_sandbox(
            [(setup_dir, r"C:\setup", True), (ROOT / "tests", r"C:\checks", True)],
            r'powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\checks\installer_check.ps1 &amp; shutdown /s /t 0',
            "installer.json")
    elif argv[1:2] == ["repeat"]:
        if not (DIST / "Sidenote.exe").exists():
            sys.exit("build the program first (build.ps1)")
        usage = "usage: sandbox_selftest.py repeat <scale 1 to 4, e.g. 1.25> <count 1-100>"
        try:
            scale = argv[2] if len(argv) > 2 else "1.25"
            count = int(argv[3]) if len(argv) > 3 else 20
            ok = 1.0 <= float(scale) <= 4.0 and 1 <= count <= 100 and all(c in "0123456789." for c in scale)  # (digits and dots only: it goes into a command line)
        except ValueError:
            ok = False
        if not ok:
            sys.exit(usage)
        data, ev = run_in_sandbox(
            [(DIST, r"C:\app", True), (ROOT / "tests", r"C:\checks", True)],
            r'powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\checks\dpi_repeat.ps1 -Scale %s -Count %d &amp; shutdown /s /t 0' % (scale, count),
            "repeat.json", timeout=240 + 90 * (count + 1))
    elif argv[1:2] == ["dpi"]:
        if not (DIST / "Sidenote.exe").exists():
            sys.exit("build the program first (build.ps1)")
        data, ev = run_in_sandbox(
            [(DIST, r"C:\app", True), (ROOT / "tests", r"C:\checks", True)],
            r'powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\checks\dpi_check.ps1 &amp; shutdown /s /t 0',
            "dpi.json", timeout=900)
    else:
        if not (DIST / "Sidenote.exe").exists():
            sys.exit("build the program first (build.ps1)")
        data, ev = run_in_sandbox(
            [(DIST, r"C:\app", True)],
            r'cmd.exe /c "C:\app\Sidenote.exe --selftest C:\evidence\selftest.json &amp; shutdown /s /t 0"',
            "selftest.json")
    report(data, ev)


if __name__ == "__main__":
    main(sys.argv)
