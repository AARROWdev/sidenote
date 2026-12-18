"""Files that hold a capture away from the library: one editable project file (.snapjot), and a backup of the whole library.

Both are zip files made from the library's own pictures and notes. Nothing is ever extracted by name to the disk: members are read
by exact name, their sizes are checked before and while they are read, pictures are decoded and written again by the library, so a
crafted file cannot write outside the library, fill the disk or smuggle in metadata.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
import zipfile
from typing import List, Optional, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage, QImageReader

import export
import store
from document import SCHEMA, Document

PROJECT_FORMAT = "snapjot-project"
BACKUP_FORMAT = "snapjot-backup"
PROJECT_EXT = ".snapjot"  # what a project file is saved as
PROJECT_EXTS = (PROJECT_EXT, ".sidenote")  # what opens as one: .sidenote is a project file from before the program was renamed (0.1)
PROJECT_FILTER = "Snapjot project (*.snapjot *.sidenote)"
_PROJECT_FORMATS = (PROJECT_FORMAT, "sidenote-project")  # (the name inside a file from before the rename)
_BACKUP_FORMATS = (BACKUP_FORMAT, "sidenote-backup")


def is_project_file(path: str) -> bool:
    """Whether a path is named as a project file (either ending, in any case)."""
    return path.lower().endswith(PROJECT_EXTS)
MAX_PICTURE_BYTES = 700_000_000  # a PNG of noise at store.MAX_PIXELS is about 480 MB
MAX_PROJECT_FILE = 800_000_000
MAX_BACKUP_MEMBERS = 20000
MEMBER = re.compile(r"captures/([0-9a-f]{12})/(base\.png|doc\.json)")


def _tmp_beside(path: str) -> str:
    """A temporary name of its own beside the target (never a name another file already has): the write goes there, then over the target."""
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=os.path.basename(path) + ".", suffix=".part")
    os.close(fd)
    return tmp


def _read_member(z: zipfile.ZipFile, name: str, limit: int) -> Optional[bytes]:
    """The bytes of one member, or None when it is missing, bigger than `limit` (checked as declared and again while reading), encrypted
    or damaged: whatever is wrong with a member, it is not trusted and nothing is raised."""
    try:
        info = z.getinfo(name)
        if info.file_size > limit or info.flag_bits & 0x1:
            return None
        with z.open(info) as f:
            data = f.read(limit + 1)
        return data if len(data) <= limit else None
    except Exception:  # KeyError, a damaged stream (zlib.error), an encrypted member (RuntimeError), a bad checksum
        return None


def _json_dict(data: Optional[bytes]) -> Optional[dict]:
    """The object a JSON member holds, or None when it is not valid JSON, is nested too deeply to read, or is not an object."""
    if data is None:
        return None
    try:
        got = json.loads(data.decode("utf-8"))
    except Exception:  # ValueError, UnicodeDecodeError, RecursionError
        return None
    return got if isinstance(got, dict) else None


def _decode(data: bytes) -> Optional[QImage]:
    """A picture from PNG bytes, refused when it is not a PNG or its header says it is too big (nothing is decoded first). The decode
    lifts Qt's 256 MB default, because the library does the same for its own read (see store.lifted_allocation_limit)."""
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.ReadOnly)
    r = QImageReader(buf)
    if bytes(r.format()).lower() != b"png":  # (the member is called base.png: ICO, SVG, TGA and the rest are not accepted under that name)
        return None
    s = r.size()
    if not s.isValid() or s.width() * s.height() > store.MAX_PIXELS:
        return None
    with store.lifted_allocation_limit():
        img = r.read()
    if img.isNull():
        return None
    plain = store.plain_picture(img)
    return None if plain.isNull() else plain


# ---- one editable project file ----
def save_project(doc: Document, path: str) -> str:
    """The capture with all its marks as one file: its picture (redactions already destroyed in it) and its notes. Returns the path."""
    export._gate(doc)
    store.refuse_unsafe_write(path)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not doc.base.save(buf, "PNG"):
        raise OSError("The picture could not be encoded.")
    png = bytes(buf.data())
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = _tmp_beside(path)
    try:
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr("project.json", json.dumps({"format": PROJECT_FORMAT, "version": 1}), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("doc.json", doc.dumps().encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("base.png", png, compress_type=zipfile.ZIP_STORED)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


def load_project(path: str) -> Tuple[Optional[Document], str]:
    """A document from a project file: (document, "") or (None, why not). It gets a new id, so opening a project never replaces a capture."""
    if store.is_network(path):
        return None, "Snapjot does not open files on other computers. Copy the file to this computer first."
    try:
        if os.path.getsize(path) > MAX_PROJECT_FILE:
            return None, "That project file is too big."
        with zipfile.ZipFile(path) as z:
            head = _json_dict(_read_member(z, "project.json", 1000))
            if head is None or head.get("format") not in _PROJECT_FORMATS:
                return None, "That is not a Snapjot project file."
            js = _read_member(z, "doc.json", store.MAX_JSON)
            png = _read_member(z, "base.png", MAX_PICTURE_BYTES)
        if js is None or png is None:
            return None, "That project file is damaged or too big."
        img = _decode(png)
        if img is None:
            return None, "The picture in that project file cannot be opened."
        data = _json_dict(js)
        if data is None:
            return None, "That project file is damaged."
        doc = Document.from_dict(data, img)
        doc.id = uuid.uuid4().hex[:12]
        doc.created = time.time()
        return doc, ""
    except zipfile.BadZipFile:
        return None, "That is not a Snapjot project file."
    except MemoryError:
        return None, "There is not enough memory to open that project file."
    except OSError as e:
        return None, "That file could not be read: " + str(e)
    except Exception as e:  # anything else a crafted or odd file can provoke: a message that does not blame the file for a fault in the program
        return None, f"That project file could not be opened ({type(e).__name__})."


# ---- backup and restore of the whole library ----
def write_backup(path: str) -> Tuple[int, List[str]]:
    """Every capture in the library (pictures and notes, as they are on the disk) in one zip file. Returns (how many captures are in it,
    the ids of those that could not be read and so are NOT in it: a file held by a virus scanner, a missing picture).
    The library's files already have their redactions destroyed (store.save sees to that before it writes anything)."""
    store.refuse_unsafe_write(path)
    base = store.captures_dir()
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = _tmp_beside(path)
    count = 0
    skipped: List[str] = []
    try:
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr("backup.json", json.dumps({"format": BACKUP_FORMAT, "version": 1, "made": time.time()}), compress_type=zipfile.ZIP_DEFLATED)
            for e in store.entries():
                cid = e["id"]
                src = os.path.join(base, cid)
                try:
                    with open(os.path.join(src, "base.png"), "rb") as f:
                        png = f.read()
                    with open(os.path.join(src, "doc.json"), "rb") as f:
                        js = f.read()
                except OSError:
                    skipped.append(cid)
                    continue
                z.writestr(f"captures/{cid}/base.png", png, compress_type=zipfile.ZIP_STORED)
                z.writestr(f"captures/{cid}/doc.json", js, compress_type=zipfile.ZIP_DEFLATED)
                count += 1
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return count, skipped


def restore_backup(path: str) -> Tuple[int, int, int]:
    """Puts the captures of a backup back into the library: (restored, already there, damaged). A capture that is already in the library is
    left as it is. Each one is read, checked and written again through the library's own save. A damaged capture (or one beyond the first
    MAX_BACKUP_MEMBERS) is counted and left out; nothing a file can hold stops the rest. Raises ValueError only when the file is not a
    backup at all."""
    restored = skipped = bad = 0
    if store.is_network(path):
        raise ValueError("Snapjot does not open files on other computers. Copy the file to this computer first.")
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:  # not a zip, unreadable
        raise ValueError("That is not a Snapjot backup file.") from e
    with z:
        try:
            head = _json_dict(_read_member(z, "backup.json", 1000))
            if head is None or head.get("format") not in _BACKUP_FORMATS:
                raise ValueError("not a backup")
            ids: List[str] = []
            seen = set()
            for info in z.infolist():
                m = MEMBER.fullmatch(info.filename)
                if m and m.group(2) == "doc.json" and m.group(1) not in seen:
                    seen.add(m.group(1))
                    if len(ids) < MAX_BACKUP_MEMBERS:
                        ids.append(m.group(1))
                    else:
                        bad += 1  # beyond the limit: said, not dropped silently
        except ValueError as e:
            raise ValueError("That is not a Snapjot backup file.") from e
        except Exception as e:
            raise ValueError("That is not a Snapjot backup file.") from e
        for cid in ids:
            try:
                if os.path.exists(os.path.join(store.captures_dir(), cid, "doc.json")):
                    skipped += 1
                    continue
                data = _json_dict(_read_member(z, f"captures/{cid}/doc.json", store.MAX_JSON))
                png = _read_member(z, f"captures/{cid}/base.png", MAX_PICTURE_BYTES)
                img = _decode(png) if png is not None else None
                if img is None or data is None or data.get("schema") != SCHEMA:
                    bad += 1
                    continue
                doc = Document.from_dict(data, img)
                doc.id = cid
                store.forget_written_level(doc.id)  # (a restored capture is read from its file: its count starts there)
                store.save(doc)
                restored += 1
            except Exception:  # an OSError from the disk, or anything a crafted member provokes: this capture is damaged, the rest go on
                bad += 1
    return restored, skipped, bad
