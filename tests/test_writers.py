"""Every place that writes pixels (a file, the clipboard) must come through the redaction gate: store.save for the library,
export._gate for everything that leaves the program. A new writer anywhere else fails this test, so a future feature cannot
reopen the hole where an unredacted picture is written after a redaction."""
import ast
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"tests", "docs", "build", "dist", ".venv", "__pycache__", "installer", ".git"}
WRITE_ATTRS = {"save", "setImage", "setPixmap", "setMimeData", "setImageData", "setUrls", "write", "write_bytes", "write_text",
               "startfile", "setOutputFileName", "send", "sendall", "sendto", "writestr"}
MODULE_FUNCS = {  # module -> the functions of it that put a file somewhere, start a program or reach out; matched as module.name and as
    # `from module import name` (also with an alias)
    "shutil": {"copyfile", "copy", "copy2", "copyfileobj", "copytree", "move", "make_archive", "copymode", "copystat"},
    "os": {"startfile", "system", "popen", "replace", "rename", "renames", "link", "symlink", "open", "spawnl", "spawnv", "execv", "execl", "truncate"},
    "tarfile": {"open"}, "gzip": {"open"}, "bz2": {"open"}, "lzma": {"open"},
    "subprocess": {"run", "Popen", "call", "check_call", "check_output"}, "webbrowser": {"open", "open_new", "open_new_tab"},
    "tempfile": {"mkstemp", "NamedTemporaryFile"}, "json": {"dump"}, "pickle": {"dump"}, "marshal": {"dump"},
    "QDesktopServices": {"openUrl"}, "QProcess": {"startDetached"}, "urllib.request": {"urlopen", "urlretrieve"}, "request": {"urlopen", "urlretrieve"},
}
BARE_NAMES = {"urlopen", "urlretrieve"}  # wherever they come from
OFFICE_VERBS = {"AddPicture", "InsertFile", "InsertFromFile", "InsertPicture", "Paste", "PasteSpecial"}  # the automation calls that put pixels into another program's document
OFFICE_SENDERS = {"send_picture", "send_in_background", "send_document"}  # officecom's entry points: pixels into the Word / PowerPoint / Excel that is open
WRITE_CONSTRUCTORS = {"QPdfWriter", "QPrinter", "QImageWriter", "QDrag", "QPicture", "QMimeData", "QPrintDialog", "QSvgGenerator", "ZipFile",
                      "QFile", "QSaveFile", "QTextStream", "QProcess", "QTemporaryFile", "TarFile"}
PAGED_NAMES = re.compile(r"printer|pdf|writer|paged|device", re.I)  # QPainter(<one of these>) paints on a printer or a file

# (file, function) -> why it may write. Everything else is a failure.
GATED = {  # public writers: each must call _gate(...) itself
    ("export.py", "save_png"), ("export.py", "to_clipboard"), ("export.py", "copy_capture"),
    ("export.py", "save_image"), ("export.py", "print_image"),
}
INTERNAL = {  # low level: reached only through a gated or sealing caller (checked below)
    ("export.py", "_write_atomic"): "export._write_guide, called by export_guide after _gate",
    ("export.py", "_put_on_clipboard"): "the one clipboard writer: only to_clipboard and copy_capture call it (checked below)",
    ("document.py", "cursor_to_png"): {"save"},  # the mouse pointer's own small picture, into a memory buffer (a QBuffer): nothing is written anywhere
    ("store.py", "_atomic_write"): "store.save / save_settings",
    ("store.py", "_save_image"): "store.save",
    ("store.py", "save"): {"os.replace"},  # moves the staged picture into place (the old one aside until doc.json is written); save refuses first
    ("editor.py", "DragHandle.start_drag"): {"QMimeData(...)", "QDrag(...)", "setData(<mime type>)", "setMimeData"},  # a text/uri-list of a file save_image (gated) made, no image data
    ("imagedialogs.py", "ChangeWordsDialog.refresh"): {"setPixmap"},  # shows the real change on the part of a copy of the picture in a label (nothing is written anywhere)
    ("imagedialogs.py", "_PreviewDialog.refresh"): {"setPixmap"},  # shows the effect run on a small copy of the picture in a label (nothing is written anywhere)
    ("effectspanel.py", "EffectsPanel.__init__"): {"setPixmap"},  # shows what each effect does to a built-in sample picture (not the person's capture) in a small label: nothing is written
    ("recorddialogs.py", "TrimDialog.show_at"): {"setPixmap"},  # shows a picture read back from a recording (sealed when it was recorded) in a label: nothing is written
    ("store.py", "check_library_folder"): {"open(w)", "write"},  # an empty marker file to prove the folder can be written, removed at once
    ("export.py", "_tmp_beside"): {"tempfile.mkstemp"},  # an empty temporary name beside the target: the write fills it, then it replaces the target (no picture is written here)
    ("archive.py", "_tmp_beside"): {"tempfile.mkstemp"},  # the same for a backup or a project file: nothing is drawn or written by this helper itself
    ("store.py", "restrict_to_this_user"): {"subprocess.run"},
    ("store.py", "_other_principals"): {"subprocess.run"},  # lists the ACL of a library folder (reads only: nothing is written)
    ("store.py", "_this_account_sid"): {"subprocess.run"},  # asks Windows (whoami) which account is signed in: nothing is written  # runs icacls to give a library folder to this user only: no picture is written
    ("handoff.py", "queue_open"): {"open(w)", "json.dump", "os.replace"},  # a request to open a file: its path as text, written beside and moved into place (no picture)
    ("store.py", "move_old_folder"): {"os.rename"},  # the data folder from before the rename takes the new name, in one rename: nothing is written or drawn
    ("store.py", "_finish_move"): {"os.replace"},  # after that move, the old log takes the new name (sidenote.log -> snapjot.log): text, no picture
    ("app.py", "start_controller"): {"os.replace"},  # moves a damaged settings.json aside (settings.broken.json): text, no picture
    ("export.py", "export_guide"): {"os.rename"},  # the finished guide folder takes its name; written after _gate (checked below)
    ("export.py", "copy_text"): {"QMimeData(...)", "setData(<mime type>)", "setMimeData"},  # text only (read from a picture): no pixels
    ("archive.py", "save_project"): {"save", "ZipFile(...)", "writestr", "open(rb+)", "os.replace"},  # calls export._gate first (checked below)
    ("archive.py", "write_backup"): {"ZipFile(...)", "writestr", "open(rb+)", "os.replace"},  # the library's own files, written by store.save (sealed)
    ("archive.py", "restore_backup"): {"ZipFile(...)"},  # reads only; every capture goes in through store.save
    ("archive.py", "load_project"): {"ZipFile(...)"},  # reads only
    ("styledialogs.py", "ThemeDialog.export"): "a theme file: colors and style numbers only, no picture",
    ("presetdialogs.py", "PresetsDialog.export_presets"): {"open(w)", "write", "os.replace"},  # a preset file: names, numbers and words only, no picture (written beside, then moved into place)
    ("editor.py", "Editor.print_picture"): {"QPrinter(...)", "QPrintDialog(...)"},  # prints through export.print_image (gated)
    ("editor.py", "Editor.opener"): {"startfile"},  # launches a file that export.save_image (gated) made
    ("officecom.py", "_in_word"): {"office:AddPicture"},  # the three senders put the file officecom was handed into the open document: reached only through send_picture
    ("officecom.py", "_in_powerpoint"): {"office:AddPicture"},
    ("officecom.py", "_in_excel"): {"office:AddPicture"},
    ("editor.py", "Editor.office_sender"): {"officecom.send_in_background"},  # the one caller: Editor.send_to_office hands it a file Editor._temp_file made through export.save_image (checked below)
    ("officecom.py", "send_in_background"): {"shutil.copyfile"},  # a private copy (same bytes, plain name) of the file Editor._temp_file made through export.save_image (gated), for the program to read
    ("pdfrender.py", "_page"): {"open(wb)"},  # an empty file in a private temp folder that Windows draws one page of a PDF into: read back into memory, the folder deleted (the library keeps the picture through store.save)
    ("snapjot.py", "_keep_a_log.hook"): "a text log of errors, no pixels",
    ("snapjot.py", "_keep_a_log"): "a text log of errors, no pixels",
    ("make_icon.py", "main"): "a developer tool for the program's own icon, not shipped",
    ("selftest.py", "smoke"): "writes made-up pictures into a temp folder of its own, in the packed self test",
    ("selftest.py", "run"): "the self test's own evidence files",
    ("selftest.py", "run.scrolling"): "a label's pixmap in a test window",
    ("selftest.py", "_scroll_failure"): {"save"},  # only inside Windows Sandbox (the self test refuses to run elsewhere): the made-up test pictures and a grab of the test's own window, into the evidence folder, when the scrolling check fails
    ("pdfrender.py", "_render"): {"subprocess.Popen"},  # starts this program's own short-lived helper (snapjot --render-pdf), which has Windows draw the pages of one printed PDF as PNG files in a private snapjot-pdf-* temp folder (removed by the parent when it is done, and swept at the next start when the program ended first); the pages become captures only through store.save, in the parent
    ("pdfrender.py", "child_main.say"): {"write"},  # the helper's one line of progress on its own stdout (text, no picture)
    ("selftest.py", "run.red_backdrop"): {"subprocess.Popen"},  # starts the second copy of the program that shows the red window to record (nothing is written by it)
}


def _imported(tree):
    """name used in this file -> (module, original name) for every `from module import name [as alias]`."""
    got = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                got[a.asname or a.name] = (n.module, a.name)
    return got


def _calls(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    found = []
    imported = _imported(tree)

    class V(ast.NodeVisitor):
        def __init__(self):
            self.stack = []

        def _scope(self, n):
            self.stack.append(n.name)
            self.generic_visit(n)
            self.stack.pop()

        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scope

        def visit_Call(self, n):
            f, what = n.func, None
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            recv = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
            if isinstance(f, ast.Attribute) and f.attr in WRITE_ATTRS:
                if f.attr == "save" and not n.args and not n.keywords:  # QPainter.save(): the painter's own state, nothing is written
                    pass
                elif not (f.attr == "save" and recv == "store"):  # store.save IS the gate
                    what = f.attr
            elif isinstance(f, ast.Attribute) and f.attr == "setData" and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                what = "setData(<mime type>)"  # (an item's setData(Qt.UserRole, ...) is not a string)
            elif isinstance(f, ast.Attribute) and f.attr in MODULE_FUNCS.get(recv, ()):
                what = recv + "." + f.attr
            elif isinstance(f, ast.Name) and f.id in imported and imported[f.id][1] in (MODULE_FUNCS.get(imported[f.id][0].split(".")[-1], set()) | MODULE_FUNCS.get(imported[f.id][0], set())):
                what = imported[f.id][0] + "." + imported[f.id][1]  # `from shutil import copyfile as cp` ... cp(a, b)
            elif isinstance(f, ast.Attribute) and f.attr in ("call", "get") and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value in OFFICE_VERBS:
                what = "office:" + str(n.args[0].value)  # shapes.call("AddPicture", path, ...): a picture goes into another program's document
            elif (name in OFFICE_SENDERS and recv == "officecom") or (isinstance(f, ast.Name) and imported.get(f.id, ("", ""))[0] == "officecom"
                                                                      and imported[f.id][1] in OFFICE_SENDERS):
                what = "officecom." + (name if recv else imported[f.id][1])  # officecom.send_picture(...) / `from officecom import send_in_background as go`
            elif name in BARE_NAMES:
                what = name
            elif name in WRITE_CONSTRUCTORS:
                what = name + "(...)"
            elif name == "QPainter" and n.args and isinstance(n.args[0], ast.Name) and PAGED_NAMES.search(n.args[0].id):
                what = "QPainter(" + n.args[0].id + ")"  # painting on a printer or a PDF
            elif name == "open":
                skip = 1 if (isinstance(f, ast.Name) or recv == "io") else 0  # open(path, mode) and io.open(path, mode); Path.open(mode)
                mode = ""
                if len(n.args) > skip and isinstance(n.args[skip], ast.Constant):
                    mode = str(n.args[skip].value)
                for k in n.keywords:
                    if k.arg == "mode" and isinstance(k.value, ast.Constant):
                        mode = str(k.value.value)
                if any(c in mode for c in "wax+"):
                    what = "open(" + mode + ")"
            if what:
                found.append((".".join(self.stack), what, n.lineno))
            self.generic_visit(n)

    V().visit(tree)
    return tree, found


def _files():
    for d, dirs, files in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for fn in files:
            if fn.endswith(".py"):
                yield os.path.join(d, fn)


def _calls_in(tree, func_name):
    """Names of the functions called inside the function `func_name` (anywhere in the module)."""
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name:
            for c in ast.walk(n):
                if isinstance(c, ast.Call):
                    f = c.func
                    names.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return names


def test_every_writer_of_pixels_is_a_known_one():
    unknown = []
    for path in _files():
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        _tree, found = _calls(path)
        for qual, what, line in found:
            top = qual.split(".")[0] if qual else ""
            key = (rel, qual)
            if key in GATED or (rel, top) in GATED:
                continue
            if key in INTERNAL:
                allowed = INTERNAL[key]
                if isinstance(allowed, str) or what in allowed:  # a set names the only calls that entry may make
                    continue
            unknown.append(f"{rel}:{line} {qual or '<module>'} calls {what}")
    assert not unknown, ("a new place writes pixels or files without going through the redaction gate (store.save / export._gate):\n"
                         + "\n".join(unknown))


def test_the_public_writers_call_the_gate_and_the_library_save_seals():
    tree = ast.parse(open(os.path.join(ROOT, "export.py"), encoding="utf-8").read())
    for _f, name in GATED:
        assert "_gate" in _calls_in(tree, name), f"export.{name} writes without calling _gate"
    for name in ("export_markdown", "export_guide"):  # these write through save_png / _write_guide, and gate first themselves
        assert "_gate" in _calls_in(tree, name), f"export.{name} does not call _gate"
    st = ast.parse(open(os.path.join(ROOT, "store.py"), encoding="utf-8").read())
    assert {"seal", "is_sealed"} <= _calls_in(st, "save")
    assert "seal" in _calls_in(tree, "_gate") and "is_sealed" in _calls_in(tree, "_gate")


def test_the_project_and_backup_files_go_through_the_gate_and_the_library_save():
    tree = ast.parse(open(os.path.join(ROOT, "archive.py"), encoding="utf-8").read())
    assert "_gate" in _calls_in(tree, "save_project")  # a project file is a pixel writer: gated like every other
    assert "save" in _calls_in(tree, "restore_backup")  # restored captures are sealed by the library's own save
    assert "save" not in _calls_in(tree, "write_backup")  # a backup copies what the library already wrote, it encodes nothing new


def test_the_low_level_writers_are_only_reached_from_where_they_are_gated():
    for rel, low, allowed in (("store.py", "_save_image", {"save", "write_clip_thumb"}),
                              ("store.py", "_atomic_write", {"save", "save_settings", "update_meta", "save_styles", "set_library_location", "save_clip_meta", "_repoint"}),  # (update_meta: tags and title in doc.json only, never a picture; _repoint: paths in settings.json and library_location.json after the move from the old data folder)
                              ("export.py", "_write_atomic", {"_write_guide", "export_markdown", "write_gif"})):
        tree = ast.parse(open(os.path.join(ROOT, rel), encoding="utf-8").read())
        callers = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for c in ast.walk(n):
                    if isinstance(c, ast.Call) and getattr(c.func, "id", getattr(c.func, "attr", "")) == low:
                        callers.add(n.name)
        assert callers <= allowed | {low}, f"{rel}: {low} is called from {callers - allowed}"
    tree = ast.parse(open(os.path.join(ROOT, "export.py"), encoding="utf-8").read())
    callers = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            for c in ast.walk(n):
                if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_put_on_clipboard":
                    callers.add(n.name)
    assert callers == {"to_clipboard", "copy_capture", "copy_selection"}, callers
    src = open(os.path.join(ROOT, "export.py"), encoding="utf-8").read()
    for name in ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard", "ExcludeClipboardContentFromMonitorProcessing"):
        assert name in src  # the helper asks Windows to keep the picture out of history, cloud and monitors
    for path in _files():  # and nobody outside uses them
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        if rel in ("store.py", "export.py") or rel.startswith("tests"):
            continue
        src = open(path, encoding="utf-8").read()
        for low in ("_save_image(", "_atomic_write(", "_write_atomic("):
            assert low not in src, f"{rel} reaches around the gate with {low}"


def test_the_scan_catches_every_form_of_save_including_keyword_only_ones(tmp_path):
    """Planted calls: QImage.save written with keywords only must be flagged, the painter's own save() must not."""
    src = tmp_path / "planted.py"
    src.write_text(
        "def a(img, p):\n    img.save(fileName=p)\n"
        "def b(img, p):\n    img.save(format='PNG', fileName=p)\n"
        "def c(img, p):\n    img.save(p, 'PNG')\n"
        "def d(img, p):\n    img.save(p)\n"
        "def e(painter):\n    painter.save()\n",
        encoding="utf-8")
    _tree, found = _calls(str(src))
    assert sorted(q for q, _w, _l in found) == ["a", "b", "c", "d"]


def _allowed(rel, qual, what):
    top = qual.split('.')[0] if qual else ''
    if (rel, qual) in GATED or (rel, top) in GATED:
        return True
    a = INTERNAL.get((rel, qual))
    return a is not None and (isinstance(a, str) or what in a)


def test_every_form_of_writer_is_flagged_when_planted_and_the_exemptions_are_narrow(tmp_path):
    """Planted: each way out of the program (a printer, a PDF, an image writer, a drag, mime with image data or a file, a copy of a
    file, launching a program, a socket) must be seen by the scan, and the drag function may only make the calls it needs."""
    forms = {
        'qpdf': 'QPdfWriter(path)', 'qprinter': 'QPrinter(QPrinter.HighResolution)', 'qimagew': 'QImageWriter(path).write(img)',
        'qdrag': 'QDrag(widget)', 'qpicture': 'QPicture()', 'qmime': 'QMimeData()', 'qpaint_printer': 'QPainter(printer)',
        'qpaint_pdf': 'QPainter(pdf)', 'setimagedata': 'md.setImageData(img)', 'seturls': 'md.setUrls([u])', 'setdata': 'md.setData("image/png", b)',
        'copyfile': 'shutil.copyfile(a, b)', 'copy2': 'shutil.copy2(a, b)', 'move': 'shutil.move(a, b)', 'startfile': 'os.startfile(path)',
        'outfile': 'printer.setOutputFileName(path)', 'iowrite': 'io.open(path, "wb")', 'pathopen': 'Path(p).open("wb")', 'sock': 'sock.sendall(data)',
        'copytree': 'shutil.copytree(a, b)', 'makearch': 'shutil.make_archive(a, "zip", b)', 'osreplace': 'os.replace(a, b)',
        'osrename': 'os.rename(a, b)', 'oslink': 'os.symlink(a, b)', 'osopen': 'os.open(a, 1)', 'qfile': 'QFile(path)', 'qsave': 'QSaveFile(path)',
        'qtext': 'QTextStream(fh)', 'tar': 'tarfile.open(path, "w")', 'gz': 'gzip.open(path, "wb")', 'subp': 'subprocess.run(["x"])',
        'web': 'webbrowser.open(path)', 'desk': 'QDesktopServices.openUrl(u)', 'qproc': 'QProcess.startDetached("x")', 'jdump': 'json.dump(data, fh)',
        'office_add': 'shapes.call("AddPicture", path, False, True)', 'office_send': 'officecom.send_picture("powerpoint", path)',
        'office_insertfile': 'rng.call("InsertFile", p)', 'office_paste': 'rng.call("Paste")', 'office_get': 'x.get("InsertFromFile", p)',
        'office_from_import': 'go("word", path)', 'office_background': 'officecom.send_in_background("excel", path)',
        'mks': 'tempfile.mkstemp()', 'urlo': 'urlopen(path)', 'fromcopy': 'copyfile(a, b)', 'fromalias': 'cp(a, b)', 'fromrepl': 'replace(a, b)',
        'fromcopytree': 'copytree(a, b)', 'filewrite': 'fh.write(data)', 'zipw': 'zipfile.ZipFile(path, "w")', 'zipstr': 'z.writestr("a", data)', 'setmimedata': 'cb.setMimeData(md)', 'save_kw': 'img.save(fileName=path)',
    }
    lines = ['from shutil import copyfile, copytree', 'from shutil import copy2 as cp', 'from os import replace', 'from officecom import send_picture as go']
    for k, expr in forms.items():
        lines += [f'def f_{k}(path, img, widget, printer, pdf, md, b, a, p, u, sock, data, fh, cb):', f'    {expr}']
    src = tmp_path / 'planted.py'
    src.write_text(chr(10).join(lines) + chr(10), encoding='utf-8')
    _tree, found = _calls(str(src))
    seen = {q for q, _w, _l in found}
    missing = [k for k in forms if 'f_' + k not in seen]
    assert not missing, 'the scan does not see: ' + ', '.join(missing)
    # the drag function may build its mime data and start the drag, and nothing else
    for what in ('setImageData', 'save', 'write', 'QPdfWriter(...)', 'shutil.copyfile', 'startfile', 'setUrls', 'open(wb)'):
        assert not _allowed('editor.py', 'DragHandle.start_drag', what), what
    for what in ('QMimeData(...)', 'QDrag(...)', 'setData(<mime type>)', 'setMimeData'):
        assert _allowed('editor.py', 'DragHandle.start_drag', what), what
    assert not _allowed('editor.py', 'Editor.opener', 'setImageData') and not _allowed('editor.py', 'Editor.print_picture', 'QPdfWriter(...)')


ENCODER_NAMES = {"VideoWriter", "write_frame", "write_audio", "write_clip_thumb"}


def _encoder_leaks(source: str, rel: str) -> list:
    """Everything in `source` that could reach a video or GIF encoder other than by the front door (export.py): any use of the encoder names (as a
    call, an attribute, an alias, a bare name or a string handed to getattr), any import of one, gif.encode through any alias, a module imported by
    name from a string, and getattr on those modules with a name that is not a plain word. Reading (mf.VideoReader, constants) is fine."""
    tree = ast.parse(source)
    found = []
    aliases = {}  # a local name -> "mf" or "gif"
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name in ("mf", "gif"):
                    aliases[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom) and n.module in ("mf", "gif"):
            for a in n.names:
                if a.name in ENCODER_NAMES | {"encode", "*"}:
                    found.append(f"{rel}:{n.lineno} imports {n.module}.{a.name}")
    for _ in range(3):  # (V = mf; W = V: names that stand for the modules)
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Name) and n.value.id in aliases:
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        aliases.setdefault(t.id, aliases[n.value.id])
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute):
            if n.attr in ENCODER_NAMES:
                found.append(f"{rel}:{n.lineno} .{n.attr}")
            elif n.attr == "encode" and isinstance(n.value, ast.Name) and aliases.get(n.value.id) == "gif":
                found.append(f"{rel}:{n.lineno} gif.encode")
        elif isinstance(n, ast.Name) and n.id in ENCODER_NAMES:
            found.append(f"{rel}:{n.lineno} {n.id}")
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in ENCODER_NAMES | {"encode"}:
            found.append(f"{rel}:{n.lineno} the string {n.value!r}")
        elif isinstance(n, ast.Call):
            fname = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            args = list(n.args)
            if fname in ("import_module", "__import__") and args and isinstance(args[0], ast.Constant) and args[0].value in ("mf", "gif"):
                found.append(f"{rel}:{n.lineno} imports {args[0].value} by name")
            if fname == "getattr" and len(args) >= 2 and isinstance(args[0], ast.Name) and aliases.get(args[0].id) and not isinstance(args[1], ast.Constant):
                found.append(f"{rel}:{n.lineno} getattr on {aliases[args[0].id]} with a computed name")
        elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value in ("mf", "gif") and getattr(n.value, "attr", "") == "modules":
            found.append(f"{rel}:{n.lineno} sys.modules[{n.slice.value!r}]")
    return found


PLANTED_ENCODER_FORMS = {
    "attribute call": "import mf\nmf.VideoWriter('a', 1, 1, 1)\n",
    "gif.encode": "import gif\ngif.encode([], [])\n",
    "write_frame on anything": "x._w.write_frame(b'', 0, 1)\n",
    "import gif as g": "import gif as g\ng.encode([], [])\n",
    "from gif import encode": "from gif import encode\nencode([], [])\n",
    "from mf import VideoWriter as VW": "from mf import VideoWriter as VW\nVW('a', 1, 1, 1)\n",
    "alias of the class": "import mf\nV = mf.VideoWriter\nV('a', 1, 1, 1)\n",
    "getattr with the name": "import mf\ngetattr(mf, 'VideoWriter')('a', 1, 1, 1)\n",
    "getattr with a computed name": "import mf\nname = 'Video' + 'Writer'\ngetattr(mf, name)('a', 1, 1, 1)\n",
    "alias of the module": "import gif\nG = gif\nG.encode([], [])\n",
    "imported by name": "import importlib\nimportlib.import_module('mf').VideoWriter\n",
    "__import__": "m = __import__('gif')\nm.encode([], [])\n",
    "sys.modules": "import sys\nsys.modules['gif'].encode([], [])\n",
    "write_audio": "w.write_audio(b'', 0, 1)\n",
    "the thumbnail writer": "import store\nstore.write_clip_thumb('id', None)\n",
}


def test_the_scan_for_a_way_round_the_encoders_sees_every_planted_form_and_leaves_reading_alone():
    missed = [k for k, src in PLANTED_ENCODER_FORMS.items() if not _encoder_leaks(src, "planted.py")]
    assert not missed, "the scan does not see: " + ", ".join(missed)
    fine = "import mf\nimport gif\nfrom gif import MAX_SIDE, PRESETS\nfrom mf import VideoReader, TICKS\nwith mf.VideoReader('a') as r:\n    r.read_video()\nx = gif.MAX_SIDE + mf.TICKS\ns = 'a'.encode('utf-8')\n"
    assert _encoder_leaks(fine, "fine.py") == []


def test_video_and_gif_writers_are_reached_only_through_the_sealing_functions_of_export():
    """Every picture of a recording or a GIF passes export.seal_frame (it paints the hidden areas black) before an encoder sees it: the
    encoders (mf.VideoWriter, gif.encode) are called from export.py and nowhere else, the one place that writes a frame is ClipWriter.add
    which seals first, gif.encode is called only by write_gif which seals each picture, and the thumbnail is written only by ClipWriter.add."""
    outside = []
    for path in _files():
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        if rel in ("export.py", "mf.py", "gif.py"):
            continue
        outside += _encoder_leaks(open(path, encoding="utf-8").read(), rel)
    assert not outside, "a video or GIF writer is reached from outside export.py:\n" + "\n".join(outside)
    tree = ast.parse(open(os.path.join(ROOT, "export.py"), encoding="utf-8").read())

    def calls_in_method(cls_name, method):
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef) and n.name == cls_name:
                for m in n.body:
                    if isinstance(m, ast.FunctionDef) and m.name == method:
                        return {getattr(c.func, "attr", getattr(c.func, "id", "")) for c in ast.walk(m) if isinstance(c, ast.Call)}
        return set()

    assert {"seal_frame", "write_frame"} <= calls_in_method("ClipWriter", "add")
    assert "write_clip_thumb" in calls_in_method("ClipWriter", "add")
    assert "write_frame" not in calls_in_method("ClipWriter", "add_audio") and "write_audio" in calls_in_method("ClipWriter", "add_audio")
    assert "seal_frame" in _calls_in(tree, "write_gif") and "encode" in _calls_in(tree, "write_gif")
    # in export.py the encoders are called from these places only
    inside = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for c in ast.walk(n):
                if isinstance(c, ast.Call):
                    f = c.func
                    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                    if name in ("VideoWriter", "write_frame") or (name == "encode" and getattr(getattr(f, "value", None), "id", "") == "gif"):
                        inside.setdefault(name, set()).add(n.name)
    assert inside == {"VideoWriter": {"__init__"}, "write_frame": {"add"}, "encode": {"write_gif"}}, inside
    # a SealedFrame can only be built inside seal_frame
    builders = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            for c in ast.walk(n):
                if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "SealedFrame":
                    builders.add(n.name)
    assert builders == {"seal_frame"}, builders


def test_the_office_exit_goes_through_one_gated_caller():
    """Pixels that go into the Word / PowerPoint / Excel document that is open leave the program like any export. The scan above sees every
    AddPicture / InsertFile / Paste call and every officecom.send_* call outside the entries it names; this checks that the one caller is gated: the file
    that Editor.send_to_office hands over is made by Editor._temp_file, which seals (a note kept, redactions final) and writes through export.save_image
    (which calls _gate), and nothing else calls officecom's senders."""
    tree = ast.parse(open(os.path.join(ROOT, "editor.py"), encoding="utf-8").read())
    assert {"_before_export", "save_image"} <= _calls_in(tree, "_temp_file")
    assert {"_temp_file", "office_sender"} <= _calls_in(tree, "send_to_office")
    callers = set()
    for path in _files():
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        _t, found = _calls(path)
        for qual, what, _line in found:
            if what.startswith("officecom.send") or what.startswith("office:"):
                callers.add((rel, qual))
    assert callers == {("editor.py", "Editor.office_sender"), ("officecom.py", "_in_word"), ("officecom.py", "_in_powerpoint"), ("officecom.py", "_in_excel")}, callers
    ed = open(os.path.join(ROOT, "editor.py"), encoding="utf-8").read()
    assert ed.count("office_sender(") == 2, "defined once, called once (Editor.send_to_office)"
    assert "save_image" in open(os.path.join(ROOT, "export.py"), encoding="utf-8").read() and "_gate" in _calls_in(ast.parse(open(os.path.join(ROOT, "export.py"), encoding="utf-8").read()), "save_image")
