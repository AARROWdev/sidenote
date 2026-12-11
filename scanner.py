"""The scanner and camera way, without the windows: what is offered, and the work that runs on the job's thread (scanjob.py).

A picture from a device is written by Windows into a file in a folder made for this one picture (in the user's own temp folder, with a
name this program chose), is read into memory at once and the file and its folder are deleted: it is never kept as a file. The device's own
dialog is never used. The picture then goes through the capture path like any other (app.Controller.keep_scan).
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from typing import Callable, List

from PySide6.QtGui import QImage

import store
import wia

DPI_CHOICES = (100, 200, 300, 600)
DEFAULT_DPI = 300
COLOR_CHOICES = (("color", "Color"), ("gray", "Gray"))
PREFIX = "sidenote-scan-"  # the private folders (so that an old one that could not be deleted is found again)
TAG = "scanner"
APP = "Scanner"
OLD_AFTER_S = 3600
NO_DEVICE = wia.NO_DEVICE


def valid_choice(device_id, dpi, color) -> bool:
    """A device id that is text, one of the offered resolutions, and a color choice that is a plain yes or no."""
    return isinstance(device_id, str) and bool(device_id) and dpi in DPI_CHOICES and isinstance(color, bool)


def list_work(cancel, beat) -> List[wia.Device]:
    """The scanners and cameras (names only), or raises with a sentence. An empty list is "none found"."""
    beat()
    got = wia.list_devices()
    if cancel.is_set():
        raise wia.Canceled("Canceled.")
    return got


def scan_work(device_id: str, dpi: int, color: bool) -> Callable:
    """The job's work for one picture: returns a QImage (plain pixels, nothing else) or raises with a sentence."""

    def work(cancel, beat):
        if not valid_choice(device_id, dpi, color):
            raise wia.ScanError("That choice cannot be scanned.")
        return take(device_id, dpi, color, cancel, beat)

    return work


def take(device_id: str, dpi: int, color: bool, cancel, beat) -> QImage:
    sweep()
    folder = tempfile.mkdtemp(prefix=PREFIX)
    try:
        path = wia.acquire(device_id, dpi, color, folder, cancel, beat)
        if os.path.dirname(os.path.abspath(path)) != os.path.abspath(folder):  # (only a file in the folder made for it is ever read)
            raise wia.ScanError("The scanner or camera did not give a picture.")
        try:
            img, why = store.read_picture(path)
        finally:
            remove_file(path)  # (at once: the picture is in memory now, or it could not be read)
        if img is None or img.isNull():
            raise wia.ScanError("The picture from the scanner or camera could not be read" + (": " + why if why else "."))
        return img
    finally:
        remove_folder(folder)


def remove_file(path: str) -> bool:
    """Deletes the file, trying again for a moment (Windows may still hold it for an instant). False when it is still there."""
    for _ in range(10):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.05)
    return not os.path.exists(path)


def remove_folder(folder: str):
    for _ in range(10):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return
        time.sleep(0.05)


def sweep(now: float = 0.0):
    """Deletes this program's own scan folders that were left more than an hour ago (a crash, a file Windows held on to)."""
    now = now or time.time()
    try:
        root = tempfile.gettempdir()
        names = [n for n in os.listdir(root) if n.startswith(PREFIX)]
    except OSError:
        return
    for n in names:
        p = os.path.join(root, n)
        try:
            if os.path.isdir(p) and not os.path.islink(p) and now - os.path.getmtime(p) > OLD_AFTER_S:
                remove_folder(p)
        except OSError:
            pass
