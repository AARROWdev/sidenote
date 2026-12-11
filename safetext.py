"""Text from a shared file (a preset, a theme, a project, a title) shown in a message, a tooltip or a label.

Qt reads a string that holds a tag as rich text, and rich text can load a picture from another place (a network share sends the
Windows login hash). So such text is shown as plain text: a message box or a label is set to plain text, and a tooltip, which
Qt can always read as rich text, gets the angle brackets replaced with look-alike ones."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox


def plain(text) -> str:
    return str(text).replace("<", "\u2039").replace(">", "\u203a")


def plain_message(parent, icon, title: str, text: str, buttons=QMessageBox.Ok, default=None) -> int:
    box = QMessageBox(icon, title, "", buttons, parent)
    box.setTextFormat(Qt.PlainText)
    box.setText(str(text))
    if default is not None:
        box.setDefaultButton(default)
    return box.exec()
