"""Getting a capture out of Sidenote: a PNG file, the clipboard, a Markdown page, or a step guide made of several captures.

Every way out draws the picture with `render.render`, from the document's picture as it is (a redacted area is already
destroyed in it), so none of them can bring back what was redacted.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import tempfile
from typing import Iterable, List, Optional

from PySide6.QtCore import QByteArray, QMarginsF, QMimeData, QRect, QSizeF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPageSize, QPainter, QPdfWriter

from document import Document
from render import render

_UNSAFE = re.compile(r"[^\w._ -]+")  # letters of any script stay; separators, quotes and control characters go
_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?$", re.IGNORECASE)  # devices, with any extension (COM¹ too)


def safe_name(text: str, fallback: str = "capture", limit: int = 60) -> str:
    """A file name part made of plain characters only (no path separators, no dots at the ends, never empty, never a device name)."""
    s = _UNSAFE.sub("-", str(text or "")).strip(" .-_")[:limit].strip(" .-_")
    s = s or fallback
    m = _DEVICE.match(s)
    if m:  # "nul", "com1" and "Con. call notes" are devices (Windows reads the part before the first dot): the stem gets a suffix
        s = m.group(1) + "-file" + s[len(m.group(1)):]
    return s


def unique_path(folder: str, name: str, ext: str) -> str:
    """folder\\name.ext, or name-2.ext ... when that exists: nothing is ever overwritten."""
    name = safe_name(name, "capture", limit=200)
    base = os.path.join(folder, name)
    path = base + ext
    n = 2
    while os.path.exists(path):
        if n > 10000:
            raise OSError("There are too many files with that name in " + folder)
        path = f"{base}-{n}{ext}"
        n += 1
    return path


def unique_dir(parent: str, name: str) -> str:
    """parent\\name, or name-2 ... : a folder that does not exist yet."""
    return unique_path(parent, name, "")


def _tmp_beside(path: str) -> str:
    """A temporary name of its own beside the target (never a name another file already has): the write goes there, then over the target."""
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=os.path.basename(path) + ".", suffix=".part")
    os.close(fd)
    return tmp


def _write_atomic(path: str, data: bytes):
    """Written beside, flushed to the disk, then renamed over the target: a file is whole or not there."""
    tmp = _tmp_beside(path)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def save_png(doc: Document, path: str, with_margin: bool = True, dark: bool = False) -> str:
    _gate(doc)
    """Writes the finished picture as a PNG (no metadata). Returns the path."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    img = render(doc, with_margin, dark)
    tmp = _tmp_beside(path)
    try:
        if not img.save(tmp, "PNG"):
            raise OSError("The picture could not be saved: " + path)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPG", ".jpeg": "JPG", ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF", ".webp": "WEBP", ".pdf": "PDF"}
SAVE_FILTER = ("Pictures (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.pdf);;PNG (*.png);;JPEG (*.jpg *.jpeg);;Bitmap (*.bmp);;"
               "TIFF (*.tif *.tiff);;WebP (*.webp);;PDF document (*.pdf)")
FORMAT_ENDINGS = (".png", ".jpg", ".bmp", ".tif", ".webp", ".pdf")


def ending_for_filter(selected: str, fallback: str = ".png") -> str:
    """The file ending that goes with the file type chosen in the Save dialog ("JPEG (*.jpg *.jpeg)" gives ".jpg"); the generic
    "Pictures" entry, or nothing, gives `fallback`."""
    low = (selected or "").lower()
    if low.startswith("pictures") or "(" not in low:
        return fallback
    for word in low[low.index("(") + 1:].replace(")", " ").split():
        end = "." + word.lstrip("*.").strip()
        if end in IMAGE_FORMATS:
            return ".jpg" if end == ".jpeg" else ".tif" if end == ".tiff" else end
    return fallback


def _flat(img: QImage) -> QImage:
    """The picture on white (for the formats that have no transparency)."""
    out = QImage(img.size(), QImage.Format_RGB32)
    out.fill(QColor("#ffffff"))
    p = QPainter(out)
    try:
        p.drawImage(0, 0, img)
    finally:
        p.end()
    return out


def save_image(doc: Document, path: str, with_margin: bool = True, dark: bool = False, quality: int = 90) -> str:
    """Writes the finished picture as PNG, JPEG, BMP, TIFF, WebP or PDF, by the ending of `path` (no metadata beyond what the
    format needs). Returns the path."""
    _gate(doc)
    import store

    if store.in_test_mode() and not _in_safe_roots(path):  # a test or probe never writes into the person's own folders
        raise OSError("Saving outside the temporary folder is refused in test mode: " + path)
    fmt = IMAGE_FORMATS.get(os.path.splitext(path)[1].lower())
    if fmt is None:
        raise OSError("Sidenote saves .png, .jpg, .bmp, .tif, .webp and .pdf: " + path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    img = render(doc, with_margin, dark)
    tmp = _tmp_beside(path)
    try:
        if fmt == "PDF":
            w = QPdfWriter(tmp)
            w.setResolution(96)
            w.setPageSize(QPageSize(QSizeF(img.width() / 96 * 25.4, img.height() / 96 * 25.4), QPageSize.Millimeter))
            w.setPageMargins(QMarginsF(0, 0, 0, 0))
            w.setCreator("")
            w.setTitle("")
            p = QPainter(w)
            try:
                p.drawImage(0, 0, _flat(img))
            finally:
                p.end()
            del w
        else:
            if fmt == "WEBP":
                ok = img.save(tmp, fmt, 100)  # 100 is lossless: the text in a screenshot stays sharp
            elif fmt in ("PNG", "TIFF"):
                ok = img.save(tmp, fmt)
            elif fmt == "JPG":
                ok = _flat(img).save(tmp, fmt, quality)
            else:
                ok = _flat(img).save(tmp, fmt)
            if not ok:
                raise OSError("The picture could not be saved: " + path)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


def _in_safe_roots(path: str) -> bool:
    import store

    return store.in_safe_roots(path)


def _printer_allowed(printer) -> bool:
    """In test mode (see store.in_test_mode) only a file may be printed to: a QPrinter set to PDF with an output file inside the
    temporary folder or the data folder. A real printer is refused, so no test or probe ever puts paper in a person's printer."""
    import tempfile

    import store

    if not store.in_test_mode() or not hasattr(printer, "outputFormat"):  # (a QPdfWriter has no printer to use)
        return True
    try:
        from PySide6.QtPrintSupport import QPrinter
    except Exception:
        return False
    if printer.outputFormat() != QPrinter.PdfFormat:
        return False
    return _in_safe_roots(printer.outputFileName())


def print_image(doc: Document, printer, with_margin: bool = True, dark: bool = False):
    """Prints the finished picture on `printer` (a QPrinter), scaled to fit the page."""
    if not _printer_allowed(printer):
        raise OSError("Printing to a real printer is refused in test mode: only a PDF file in the temporary folder is allowed.")
    _gate(doc)
    img = _flat(render(doc, with_margin, dark))
    p = QPainter(printer)
    if not p.isActive():  # an offline or invalid printer: nothing would be drawn, and nobody told
        raise OSError("The printer could not be opened.")
    try:
        page = p.viewport()
        size = img.size().scaled(page.size(), Qt.KeepAspectRatio)
        p.setViewport(page.x(), page.y(), size.width(), size.height())
        p.setWindow(img.rect())
        p.drawImage(0, 0, img)
    finally:
        p.end()


def _gate(doc: Document):
    """Every function here that lets pixels out of the program (a file, the clipboard) comes through this first: redactions are
    sealed (final) before anything is written, and an unsealed document is refused."""
    doc.seal()
    if not doc.is_sealed():
        raise OSError("The picture's redactions could not be made final, so nothing was written.")
    import store
    if doc.level < store.written_levels().get(doc.id, 0):  # a picture older than the redaction the library holds is never written
        raise OSError("This picture is older than its saved redaction, so nothing was written.")


# Windows keeps what is copied in the clipboard history (Win+V) and, if the person turned it on, sends it to their other devices.
# A picture Sidenote copies may have held something that was later redacted, so it asks Windows not to keep or upload it, and to
# keep clipboard monitors away from it. (The names are Windows' own; a DWORD of 0 means "no".)
CLIPBOARD_NO_HISTORY = ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")
CLIPBOARD_NO_MONITOR = "ExcludeClipboardContentFromMonitorProcessing"


CLIP_TOKEN = "application/x-sidenote-clip"  # marks what Sidenote itself put on the clipboard, so it never clears what the person copied since
_last_token = ""


def _mark_ours(md: QMimeData):
    import uuid

    global _last_token
    _last_token = uuid.uuid4().hex
    md.setData(CLIP_TOKEN, QByteArray(_last_token.encode("ascii")))


def clipboard_is_ours() -> bool:
    """Whether the clipboard still holds what Sidenote last put there (nothing was copied over it since)."""
    md = QGuiApplication.clipboard().mimeData()
    return bool(_last_token) and md is not None and md.hasFormat(CLIP_TOKEN) and bytes(md.data(CLIP_TOKEN)).decode("ascii", "ignore") == _last_token


# What is on the clipboard, app-wide: one record, whichever capture or editor made the copy. It holds the capture's id, the kind of
# copy, the redaction level it was made at and the area it came from. A redaction only ever refreshes the copy made from that same capture.
_CLIP = {"id": "", "kind": "", "level": 0, "area": None, "owner": None, "geom": 0}


def _record(doc, kind: str, area=None):
    """Makes this the copy on the clipboard: the one before it (of another capture) is forgotten, as are its flags."""
    prev = _CLIP["owner"]
    if prev is not None and prev is not doc:
        prev.clip, prev.clip_level, prev.clip_area = "", 0, None
    _CLIP.update(id=doc.id, kind=kind, level=doc.level, area=(QRect(area) if area is not None else None), owner=doc,
                 geom=doc.geometry_rev)
    doc.clip, doc.clip_level, doc.clip_area = kind, doc.level, _CLIP["area"]


def _forget():
    prev = _CLIP["owner"]
    if prev is not None:
        prev.clip, prev.clip_level, prev.clip_area = "", 0, None
    _CLIP.update(id="", kind="", level=0, area=None, owner=None, geom=0)


def _put_on_clipboard(img: QImage):
    """THE way a picture reaches the clipboard (test_writers fails on any other): the picture, plus Windows' request that it is
    kept out of the clipboard history, the cloud clipboard and clipboard monitors."""
    md = QMimeData()
    md.setImageData(img)
    _mark_ours(md)
    for name in CLIPBOARD_NO_HISTORY:
        md.setData('application/x-qt-windows-mime;value="%s"' % name, QByteArray(bytes(4)))
    md.setData('application/x-qt-windows-mime;value="%s"' % CLIPBOARD_NO_MONITOR, QByteArray((1).to_bytes(4, "little")))
    QGuiApplication.clipboard().setMimeData(md)


def copy_text(text: str, doc: Optional[Document] = None, area: Optional[QRect] = None):
    """Plain text (what was read from a picture) on the clipboard, kept out of the clipboard history, the cloud clipboard and monitors
    like a picture is. Text only: no pixels go anywhere here. Given the capture it was read from (and the area of it, None for all of it),
    a redaction made there afterwards takes the text off the clipboard (see refresh_clipboard)."""
    md = QMimeData()
    md.setText(text)
    _mark_ours(md)
    for name in CLIPBOARD_NO_HISTORY:
        md.setData('application/x-qt-windows-mime;value="%s"' % name, QByteArray(bytes(4)))
    md.setData('application/x-qt-windows-mime;value="%s"' % CLIPBOARD_NO_MONITOR, QByteArray((1).to_bytes(4, "little")))
    QGuiApplication.clipboard().setMimeData(md)
    if doc is not None:
        _record(doc, "text", area)
    else:
        _forget()  # (text not from a capture: no picture's copy may be refreshed over it)


def to_clipboard(doc: Document, with_margin: bool = True, dark: bool = False) -> QImage:
    _gate(doc)
    img = render(doc, with_margin, dark)
    _put_on_clipboard(img)
    _record(doc, "picture")  # so that a redaction made later replaces it (see refresh_clipboard)
    return img


def copy_selection(doc: Document, part: QImage):
    """The chosen pixels of a capture (a picture of their own, from Document.copy_pixels) on the clipboard. Gated like every picture that leaves;
    a redaction made afterwards clears it (refresh_clipboard), since it may hold pixels that were then hidden."""
    _gate(doc)
    if part.isNull():
        return
    _put_on_clipboard(part)
    _record(doc, "selection")


def copy_capture(doc: Document):
    """The plain picture of a new capture on the clipboard (the setting 'copy every capture')."""
    _gate(doc)
    _put_on_clipboard(_plain_picture(doc))
    _record(doc, "base")


def _plain_picture(doc: Document) -> QImage:
    """The picture with no marks on it, except the mouse pointer (a capture taken with 'show the pointer' has it as a mark of its own, and the plain copy
    of that capture has always had the pointer in it)."""
    pointers = [i for i in doc.items if i.kind == "cursor"]
    if not pointers:
        return doc.base
    only = Document(doc.base)
    only.items = pointers
    return render(only, False, False)


def refresh_clipboard(doc: Document, with_margin: bool = True, dark: bool = False) -> str:
    """What of this capture is on the clipboard is made to match a redaction made since: a picture is replaced by the redacted one, copied
    pixels are cleared, and words read from the picture are cleared when a redaction touched the area they came from. Only a copy made from
    this capture is touched (another capture's copy, and anything the person copied since, is left alone). Returns a sentence, or ""."""
    kind = _CLIP["kind"]
    if not kind:
        return ""
    if not clipboard_is_ours():
        _forget()  # something else is on the clipboard now
        return ""
    if _CLIP["id"] != doc.id:
        return ""  # another capture's copy: a redaction here does not touch it
    if kind == "text" and _CLIP["geom"] != doc.geometry_rev:  # the picture was cropped, turned, flipped or resized: the words' places are not the same
        QGuiApplication.clipboard().clear()
        _forget()
        return "The words copied from this picture were cleared from the clipboard because the picture was changed in shape."
    if kind not in ("picture", "base") and doc.level <= _CLIP["level"]:
        return ""  # nothing redacted since the copy was made (a picture is re-made from the capture: its level restarts after a reopen)
    if kind == "picture":
        to_clipboard(doc, with_margin, dark)
        return ""
    if kind == "base":
        copy_capture(doc)
        return ""
    if kind == "selection":  # pixels that may have been hidden since: nothing of them is left on the clipboard
        QGuiApplication.clipboard().clear()
        _forget()
        return "The pixels copied from this picture were cleared from the clipboard because of the redaction."
    if kind == "text":
        area = _CLIP["area"]
        touched = [r for lvl, r in doc.redacted if lvl > _CLIP["level"] and (area is None or r.intersects(area.adjusted(-4, -4, 4, 4)))]
        if touched:
            QGuiApplication.clipboard().clear()
            _forget()
            return "The words copied from this picture were cleared from the clipboard because a redaction covers where they came from."
        _CLIP["level"] = doc.level  # not touched: still good, and the next redaction is checked from here
        doc.clip_level = doc.level
    return ""


_LINE_START = re.compile(r"^(\s*)(?:([-+=])|(\d+)([.)]))")


def _md_escape(text: str) -> str:
    """Text safe to put in Markdown: its own punctuation is escaped, and so is what would start a list, heading or rule at the
    beginning of a line ("1. first", "- x"), and "&" (an entity such as &lt; would otherwise be turned into a character)."""
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):  # (a lone CR is a line break too)
        line = re.sub(r"([\\`*_{}\[\]<>#|!~&])", r"\\\1", line)
        line = _LINE_START.sub(lambda m: m.group(1) + (("\\" + m.group(2)) if m.group(2) else (m.group(3) + "\\" + m.group(4))), line)
        out.append(line)
    return "  \n   ".join(out)


def _md_ref(ref: str) -> str:
    """An image file name as a Markdown link target: spaces and other characters are %-encoded so the picture shows."""
    return "".join(c if (c.isascii() and (c.isalnum() or c in "-._~/")) else "".join("%%%02X" % b for b in c.encode("utf-8")) for c in ref)


def notes_of(doc: Document) -> List[str]:
    return [p.text.strip() for p in doc.pins()]


def guide_notes(doc: Document) -> List[str]:
    """The notes a guide prints under a step's picture. A recorded step's pin note is the sentence the recorder wrote: when it is the only
    note and the person has not changed it, it is not printed (the heading, or the person's own title, says it). A note the person wrote or
    changed is always printed, and so is every note of a capture that is not a recorded step."""
    notes = notes_of(doc)
    if len(notes) == 1 and doc.step_note_is_automatic(notes[0]):
        return []
    if len(notes) == 1 and not doc.step and "step capture" in doc.tags and notes[0] and notes[0] == doc.title.strip():
        return []  # (a step recorded before the sentence was kept with its place)
    return notes


def _md_notes(doc: Document, notes: List[str]) -> List[str]:
    """The notes as a list: numbered ones as a numbered list from the starting value, lettered ones as bullets led by their letter."""
    if doc.pin_label == "letter":
        return [f"- **{doc.pin_text(n)}.** {_md_escape(t) if t else '(no note)'}" for n, t in enumerate(notes, 1)]
    return [f"{doc.pin_text(n)}. {_md_escape(t) if t else '(no note)'}" for n, t in enumerate(notes, 1)]


def markdown(doc: Document, image_ref: str, heading: str = "") -> str:
    """The Markdown for one capture: its picture, then the numbered notes that the pins on the picture refer to."""
    lines = []
    title = heading or doc.title
    if title:
        lines += ["# " + _md_escape(title), ""]
    lines += [f"![{_md_escape(title or 'Screenshot')}]({_md_ref(image_ref)})", ""]
    notes = notes_of(doc)
    if notes:
        lines += _md_notes(doc, notes)
        lines.append("")
    return "\n".join(lines)


def export_markdown(doc: Document, folder: str, name: str = "") -> dict:
    """folder\\<name>.md and folder\\<name>.png: the picture has its pins and the notes are in the text (not in a margin)."""
    _gate(doc)
    os.makedirs(folder, exist_ok=True)
    base = safe_name(name or doc.title, "capture")
    png = unique_path(folder, base, ".png")
    save_png(doc, png, with_margin=False)
    md = unique_path(folder, os.path.splitext(os.path.basename(png))[0], ".md")
    _write_atomic(md, markdown(doc, os.path.basename(png)).encode("utf-8"))
    return {"markdown": md, "image": png}


_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
body{{font:16px/1.5 system-ui,Segoe UI,sans-serif;max-width:920px;margin:2rem auto;padding:0 1rem;color:#1b1e24}}
h1{{font-size:1.7rem}} h2{{font-size:1.15rem;margin-top:2.2rem}}
img{{max-width:100%;border:1px solid #d5d8de;border-radius:6px}}
ol{{padding-left:1.4rem}} li{{white-space:pre-line}}
</style></head><body>
<h1>{title}</h1>
{steps}
</body></html>
"""


MAX_BATCH = 500


def export_batch(ids, folder: str, ext: str = ".png", max_width: int = 0, max_height: int = 0, effects=(), with_margin: bool = True,
                 dark: bool = False, quality: int = 90, load=None) -> tuple:
    """Many kept captures written as files in `folder`, each as the finished picture (marks and notes on it), after being made smaller to
    fit `max_width` x `max_height` (0: no limit; never enlarged) and having the effects applied (a list of (name, settings), see effects.py).
    The captures in the library are not changed: each is read, changed in memory and written. Every file goes through save_image (so
    through the same gate as any other export) and none replaces a file that is already there.
    Returns (written, failed): [(capture id, path)] and [(capture id, why)]; one that cannot be read or written does not stop the rest."""
    import store

    ext = ext.lower()
    if ext not in IMAGE_FORMATS:
        raise ValueError("Sidenote saves .png, .jpg, .bmp, .tif, .webp and .pdf.")
    ids = list(ids)[:MAX_BATCH]
    if not ids:
        raise ValueError("There is nothing to export.")
    folder = os.path.abspath(folder)
    load = load or store.load
    written, failed = [], []
    with store.holding(ids):
        _batch_loop(ids, folder, ext, max_width, max_height, effects, with_margin, dark, quality, load, written, failed)
    return written, failed


def _batch_loop(ids, folder, ext, max_width, max_height, effects, with_margin, dark, quality, load, written, failed):
    for cid in ids:
        try:
            doc = load(cid)
            if doc is None:
                failed.append((cid, "it could not be read"))
                continue
            w, h = doc.base.width(), doc.base.height()
            limit_w, limit_h = int(max_width) or w, int(max_height) or h
            if w > limit_w or h > limit_h:  # fit inside, keeping the shape; never bigger than it was
                k = min(limit_w / w, limit_h / h)
                doc.resize(max(1, round(w * k)), max(1, round(h * k)))
            for name, params in effects:
                doc.effect(name, **params)
            path = unique_path(folder, doc.title or "capture", ext)
            save_image(doc, path, with_margin, dark, quality)
            written.append((cid, path))
        except Exception as e:  # (a full disk, a damaged capture ...) the others still go out
            failed.append((cid, str(e)))


def export_guide(docs: Iterable[Document], folder: str, title: str = "Guide") -> dict:
    """A numbered step guide from several captures: folder\\guide.md, folder\\guide.html and folder\\images\\step-NN.png.
    Each step shows its picture (with its numbered pins) and, below it, the notes the pins refer to."""
    docs = list(docs)
    for d in docs:
        _gate(d)
    if not docs:
        raise ValueError("A guide needs at least one capture.")
    folder = os.path.abspath(folder)
    parent = os.path.dirname(folder)
    os.makedirs(parent, exist_ok=True)
    if os.path.isdir(folder) and not os.listdir(folder):
        os.rmdir(folder)  # an empty folder is used as it is
    if os.path.exists(folder):  # a guide already there is never replaced or mixed with: the new one gets its own folder
        folder = unique_dir(parent, os.path.basename(folder))
    work = tempfile.mkdtemp(prefix=".guide-", dir=parent)  # written here whole, then renamed: no half-written guide in the folder
    try:
        result = _write_guide(docs, work, title)
        os.rename(work, folder)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return {k: ([p.replace(work, folder, 1) for p in v] if isinstance(v, list) else v.replace(work, folder, 1)) for k, v in result.items()}


def _write_guide(docs: List[Document], folder: str, title: str) -> dict:
    images = os.path.join(folder, "images")
    os.makedirs(images, exist_ok=True)
    md: List[str] = ["# " + _md_escape(title), ""]
    parts: List[str] = []
    files: List[str] = []
    for n, d in enumerate(docs, 1):
        step = d.title.strip() or f"Step {n}"
        rel = f"images/step-{n:02d}.png"
        path = os.path.join(folder, rel.replace("/", os.sep))
        save_png(d, path, with_margin=False)
        files.append(path)
        notes = guide_notes(d)
        md += [f"## {n}. {_md_escape(step)}", "", f"![{_md_escape(step)}]({_md_ref(rel)})", ""]
        md += _md_notes(d, notes)
        md.append("")
        items = "".join(f"<li>{html.escape(t) if t else '(no note)'}</li>" for t in notes)
        parts.append(
            f'<h2>{n}. {html.escape(step)}</h2>\n<p><img src="{rel}" alt="{html.escape(step)}"></p>\n'
            + (f'<ol type="{"A" if d.pin_label == "letter" else "1"}" start="{d.pin_start}">{items}</ol>' if items else "")
        )
    md_path = os.path.join(folder, "guide.md")
    html_path = os.path.join(folder, "guide.html")
    _write_atomic(md_path, "\n".join(md).encode("utf-8"))
    _write_atomic(html_path, _HTML.format(title=html.escape(title), steps="\n".join(parts)).encode("utf-8"))
    return {"markdown": md_path, "html": html_path, "images": files}

# ---- video and GIF ---------------------------------------------------------------------------------------------------------------
# Every picture that goes into a video or a GIF is made by `seal_frame`, the one function that paints the areas the person chose to
# hide (solid black, in a copy) before the encoder sees a single pixel. The writers take nothing else: a frame that was never sealed
# cannot be written, so a recording can never hold the original pixels of a hidden area, and the file has nothing to bring back.
MAX_HIDE_AREAS = 10


class SealedFrame:
    """A picture that has been through `seal_frame`. Only that function can make one."""

    __slots__ = ("image",)
    _key = object()

    def __init__(self, image: QImage, key=None):
        if key is not SealedFrame._key:
            raise TypeError("a SealedFrame is made only by seal_frame")
        self.image = image


def clean_hide(areas: Iterable) -> List[QRect]:
    """The areas to hide as rectangles: up to MAX_HIDE_AREAS, each with something in it. Accepts QRects or (x, y, w, h)."""
    out: List[QRect] = []
    for a in areas or ():
        r = QRect(a) if isinstance(a, QRect) else QRect(*[int(v) for v in a])
        r = r.normalized()
        if r.width() > 0 and r.height() > 0:
            out.append(r)
    return out[:MAX_HIDE_AREAS]


def seal_frame(img: QImage, hide: Iterable = ()) -> SealedFrame:
    """THE function every video or GIF frame goes through: a copy of the picture with each area to hide painted over in solid black."""
    out = img.copy().convertToFormat(QImage.Format_RGB32)  # (always a copy: never paint on the caller's own picture)
    areas = clean_hide(hide)
    if areas:
        p = QPainter(out)
        try:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            for r in areas:
                p.fillRect(r, QColor(0, 0, 0))
        finally:
            p.end()
    return SealedFrame(out, SealedFrame._key)


class ClipWriter:
    """A video file being written (see mf.VideoWriter). Frames are given as plain pictures and sealed here, so there is no way to
    write one that was not."""

    def __init__(self, path: str, width: int, height: int, fps: int = 30, audio: bool = False, hide: Iterable = (), bitrate: int = 0,
                 clip_id: str = ""):
        import mf
        import store

        store.refuse_unsafe_write(path)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.hide = clean_hide(hide)
        self.clip_id = clip_id
        self._w = mf.VideoWriter(path, width, height, fps, bitrate or max(1_000_000, min(12_000_000, width * height * 4)), audio)
        self.width, self.height = self._w.width, self._w.height
        self.frames = 0

    def add(self, img: QImage, t: int, dur: int):
        """One picture at time `t` for `dur` (100-nanosecond units)."""
        image = seal_frame(img, self.hide).image
        if image.width() != self.width or image.height() != self.height:
            if image.width() >= self.width and image.height() >= self.height:
                image = image.copy(0, 0, self.width, self.height)
            else:
                image = image.scaled(self.width, self.height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
        self._w.write_frame(bytes(image.constBits())[: self.width * self.height * 4], t, dur)
        self.frames += 1
        if self.frames == 1 and self.clip_id:
            import store

            try:
                store.write_clip_thumb(self.clip_id, image)  # (the first picture, already sealed)
            except OSError:
                pass  # (a preview: a file something else holds for a moment must never cost the person the recording)

    def add_audio(self, pcm: bytes, t: int, dur: int):
        self._w.write_audio(pcm, t, dur)

    def finish(self):
        self._w.finish()

    def abort(self):
        self._w.abort()


VIDEO_MAX = (1920, 1080)  # the biggest picture of a video made from captures
VIDEO_FPS = (10, 15, 24, 30)
MAX_VIDEO_PICTURES = 200
VIDEO_MIN_SIDE = 64  # the video encoder refuses a picture under about 34 pixels on a side: a smaller first capture is laid on a white picture this big
MAX_VIDEO_SECONDS = 30 * 60  # as long as a screen recording may be
VIDEO_MIN_FREE = 300 * 1024 * 1024  # a video is not started on a drive with less free space than this (as for a recording)


def _staged(img: QImage, w: int, h: int) -> QImage:
    """A finished picture laid on white in the middle of a w x h picture, as large as fits (a bigger one is made smaller, never stretched)."""
    out = QImage(w, h, QImage.Format_RGB32)
    out.fill(QColor("#ffffff"))
    if img.isNull():
        return out
    fit = img.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation) if (img.width() > w or img.height() > h) else img
    p = QPainter(out)
    try:
        p.drawImage((w - fit.width()) // 2, (h - fit.height()) // 2, fit)
    finally:
        p.end()
    return out


def video_from_pictures(ids, dst: str, seconds_each: float = 3.0, fade: float = 0.5, fps: int = 15, progress=None, clip_id: str = "", load=None) -> dict:
    """A video (no sound) of kept captures, each shown for `seconds_each` seconds with a cross-fade of `fade` seconds into the next, written to `dst`.
    Every capture goes through the gate first (its redactions are made final, so what is shown is what any export of it would show; a capture that
    cannot be made final stops the video) and every picture of the video through `ClipWriter.add`, which seals it like any recording. Captures are read one
    at a time. `progress(done, total)` may raise to stop; on any failure the file is not left. Returns {"path", "duration", "frames", "width", "height", "fps"}."""
    import store

    ids = list(ids)
    if not ids:
        raise ValueError("A video needs at least one capture.")
    if len(ids) > MAX_VIDEO_PICTURES:
        raise ValueError(f"A video can have at most {MAX_VIDEO_PICTURES} pictures (this has {len(ids)}).")
    seconds = min(30.0, max(0.5, float(seconds_each)))
    fade = min(max(0.0, float(fade)), seconds / 2, 2.0)
    fps = int(fps) if int(fps) in VIDEO_FPS else 15
    load = load or store.load
    tick = 10_000_000 // fps
    still = max(1, round(seconds * fps))
    blend = round(fade * fps)
    total = len(ids) * still
    if total / fps > MAX_VIDEO_SECONDS:
        m, s = divmod(int(round(total / fps)), 60)
        raise ValueError(f"That video would be {m}:{s:02d} long, and a video from captures can be at most {MAX_VIDEO_SECONDS // 60}:00. "
                         "Choose fewer pictures, or a shorter time for each.")
    import shutil

    try:
        free = shutil.disk_usage(os.path.dirname(os.path.abspath(dst)) or ".").free
    except OSError:
        free = VIDEO_MIN_FREE
    if free < VIDEO_MIN_FREE:
        raise OSError(f"There is not enough free space on the drive for a video (at least {VIDEO_MIN_FREE // (1024 * 1024)} MB is needed).")
    with store.holding(ids):
        def finished_picture(cid: str) -> QImage:
            doc = load(cid)
            if doc is None:
                raise OSError(f"The capture {cid} could not be read.")
            _gate(doc)
            return render(doc, False, False)

        first = finished_picture(ids[0])
        scale = min(1.0, VIDEO_MAX[0] / max(1, first.width()), VIDEO_MAX[1] / max(1, first.height()))
        w, h = max(2, int(max(1, first.width()) * scale) // 2 * 2), max(2, int(max(1, first.height()) * scale) // 2 * 2)
        w, h = max(VIDEO_MIN_SIDE, w), max(VIDEO_MIN_SIDE, h)  # (a tiny first capture sits in the middle of a white picture this big, as a small later one always did)
        writer = ClipWriter(dst, w, h, fps, audio=False, hide=(), clip_id=clip_id)
        n = done = 0
        try:
            cur = _staged(first, w, h)
            del first
            for i in range(len(ids)):
                nxt = _staged(finished_picture(ids[i + 1]), w, h) if i + 1 < len(ids) else None
                hold = still - (blend if nxt is not None else 0)
                for _ in range(max(1, hold)):
                    writer.add(cur, n * tick, tick)
                    n += 1
                    done += 1
                    if progress is not None:
                        progress(done, total)
                if nxt is not None:
                    for k in range(1, blend + 1):
                        mix = QImage(cur)
                        p = QPainter(mix)
                        try:
                            p.setOpacity(k / (blend + 1))
                            p.drawImage(0, 0, nxt)
                        finally:
                            p.end()
                        writer.add(mix, n * tick, tick)
                        n += 1
                        done += 1
                        if progress is not None:
                            progress(done, total)
                    cur = nxt
            writer.finish()
        except BaseException:
            writer.abort()
            try:
                os.remove(dst)
            except OSError:
                pass
            raise
    return {"path": dst, "duration": n * tick, "frames": n, "width": w, "height": h, "fps": fps}


def clean_ranges(ranges, limit: int) -> List[tuple]:
    """Sorted, non-overlapping (start, end) pairs inside 0..limit, each at least a tenth of a second long."""
    out: List[tuple] = []
    for a, b in sorted((max(0, int(a)), min(int(limit), int(b))) for a, b in ranges):
        if b - a < 1_000_000:
            continue
        if out and a <= out[-1][1]:  # (overlapping or touching parts become one)
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def trim_clip(src: str, dst: str, keep, hide: Iterable = (), progress=None, clip_id: str = "") -> dict:
    """A new video with only the parts of `src` inside the `keep` ranges ((start, end) in 100 ns units), joined in order, re-encoded (the
    cut is exact). The sound is cut with it. Every picture passes `seal_frame` again with the same areas to hide."""
    import mf

    with mf.VideoReader(src, audio=True) as r:
        ranges = clean_ranges(keep, r.duration or (1 << 62))
        if not ranges:
            raise ValueError("There is nothing to keep: the parts chosen are too short.")
        fps = max(1, round(r.fps) or 30)
        w = ClipWriter(dst, r.width, r.height, fps, audio=r.has_audio, hide=hide, clip_id=clip_id)
        offset = 0
        total = sum(b - a for a, b in ranges)
        try:
            for a, b in ranges:
                r.seek(a)
                while True:
                    got = r.read_video()
                    if got is None:
                        break
                    data, t, dur = got
                    if t + dur <= a:
                        continue  # (the jump lands on the key picture before the start)
                    if t >= b:
                        break
                    img = QImage(data, r.width, r.height, r.width * 4, QImage.Format_RGB32).copy()
                    w.add(img, offset + max(t, a) - a, dur or mf.TICKS // fps)
                    if progress is not None:
                        progress(min(total, offset + t - a), total)
                if r.has_audio:
                    r.seek(a)
                    while True:
                        got = r.read_audio()
                        if got is None:
                            break
                        pcm, t, _dur = got
                        n_all = len(pcm) // mf.AUDIO_BYTES_PER_FRAME
                        end = t + n_all * mf.TICKS // mf.AUDIO_RATE
                        if end <= a:
                            continue
                        if t >= b:
                            break
                        if t < a:
                            pcm, t = pcm[int((a - t) * mf.AUDIO_RATE // mf.TICKS) * mf.AUDIO_BYTES_PER_FRAME:], a
                        if end > b:
                            pcm = pcm[: int((b - t) * mf.AUDIO_RATE // mf.TICKS) * mf.AUDIO_BYTES_PER_FRAME]
                        n = len(pcm) // mf.AUDIO_BYTES_PER_FRAME
                        if n:
                            w.add_audio(pcm[: n * mf.AUDIO_BYTES_PER_FRAME], offset + t - a, n * mf.TICKS // mf.AUDIO_RATE)
                offset += b - a
            w.finish()
        except BaseException:
            w.abort()
            raise
    return {"path": dst, "duration": offset, "frames": w.frames}


def write_gif(frames, path: str, delays_cs=None, hide: Iterable = (), preset: str = "screen", loop: int = 0, fade: int = 0, colors: int = 0,
              dither: Optional[bool] = None, max_width: int = 0, progress=None, on_frame=None) -> str:
    """Writes an animated GIF of these pictures (QImages, or anything that yields them one at a time), each sealed first. `delays_cs` are in
    hundredths of a second: one number for all, a list, or (default) the preset's frame rate. `on_frame(n)` is called as each picture is read and
    sealed (it may raise to stop). Returns the path."""
    import gif
    import store

    store.refuse_unsafe_write(path)
    spec = gif.PRESETS.get(preset, gif.PRESETS["screen"])
    width = max_width or spec["max_width"]
    sealed = []
    for f in frames:  # (one at a time: each is sealed at its own size, then shrunk, so memory holds one big picture and many small ones)
        if len(sealed) >= gif.MAX_FRAMES:
            raise gif.GifError(f"A GIF can have at most {gif.MAX_FRAMES} pictures.")
        sealed.append(gif.fit(seal_frame(f, hide).image, width))
        if on_frame is not None:
            on_frame(len(sealed))
    if delays_cs is None:
        delays = [max(2, round(100 / spec["fps"]))] * len(sealed)
    elif isinstance(delays_cs, int):
        delays = [delays_cs] * len(sealed)
    else:
        delays = list(delays_cs)
    data = gif.encode(sealed, delays, loop=loop, colors=colors or spec["colors"], dither=spec["dither"] if dither is None else dither,
                      max_width=width, fade=fade, progress=progress)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    _write_atomic(path, data)
    return path
