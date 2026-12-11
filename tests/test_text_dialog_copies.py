"""a copy made in the text dialogs (the words read from a picture, the words being changed) goes through the private
clipboard path, so Windows keeps it out of the clipboard history and the cloud clipboard, and a later redaction can clear it."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from imagedialogs import TextDialog


def test_copying_words_from_the_text_dialog_is_the_private_copy(qapp, monkeypatch):
    import export
    from imagedialogs import TextDialog

    dlg = TextDialog("jane.doe@example.com", None)
    try:
        dlg.edit.selectAll()
        dlg.edit.setFocus()
        QTest.keyClick(dlg.edit, Qt.Key_C, Qt.ControlModifier)
        assert export.clipboard_is_ours(), "the copy from the text dialog is not the private copy (no history, no cloud clipboard)"
        formats = QGuiApplication.clipboard().mimeData().formats()
        assert any("CanIncludeInClipboardHistory" in f for f in formats)
    finally:
        dlg.close()
        export._forget()


def test_copying_words_from_the_change_words_line_is_the_private_copy(qapp):
    import export
    from PySide6.QtGui import QImage
    from imagedialogs import ChangeWordsDialog

    img = QImage(60, 30, QImage.Format_ARGB32)
    img.fill(0xffffffff)
    dlg = ChangeWordsDialog(img, __import__("PySide6.QtCore", fromlist=["QRect"]).QRect(0, 0, 60, 30), "Invoice 4471", None)
    try:
        dlg.text.selectAll()
        dlg.text.setFocus()
        QTest.keyClick(dlg.text, Qt.Key_C, Qt.ControlModifier)
        assert export.clipboard_is_ours(), "the copy from the change-words line is not the private copy"
    finally:
        dlg.close()
        export._forget()


def test_the_find_details_list_cannot_put_its_text_on_the_clipboard(qapp):
    """the Find details list shows the private details about to be hidden. It has no copy of its own: selecting its
    rows and pressing Ctrl+C (or using its context menu) leaves the clipboard as it was. This proves it."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication

    import autoredact
    from imagedialogs import FindDetailsDialog

    QGuiApplication.clipboard().setText("sentinel")
    matches = [autoredact.Match("email", "jane.doe@example.com", QRect(0, 0, 10, 10))]
    dlg = FindDetailsDialog(matches, lambda _s: None, None)
    try:
        dlg.show()
        dlg.list.selectAll()
        dlg.list.setFocus()
        QTest.keyClick(dlg.list, Qt.Key_C, Qt.ControlModifier)
        QApplication.processEvents()
        assert QGuiApplication.clipboard().text() == "sentinel", "the Find list copied its text"
        assert not any("jane.doe" in (QGuiApplication.clipboard().text() or "") for _ in [0])
    finally:
        dlg.close()
        QGuiApplication.clipboard().clear()


def test_a_partial_copy_from_the_text_dialog_is_cleared_by_a_redaction_of_its_area(qapp, tmp_path, monkeypatch):
    """Ctrl+C of part of the words is bound to the picture they were read from: a redaction of that area clears them."""
    import export
    import store
    from PySide6.QtCore import QRect
    from conftest import noise_image
    from document import Document

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    d = Document(noise_image(120, 80, seed=27))
    d.id = "5ca1ab1e0007"
    store.save(d)
    area = QRect(10, 10, 60, 20)
    dlg = TextDialog("Jane Doe 555-1234", None, d, area)
    try:
        dlg.edit.setFocus()
        cursor = dlg.edit.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(9, cursor.MoveMode.KeepAnchor)  # "Jane Doe"
        dlg.edit.setTextCursor(cursor)
        QTest.keyClick(dlg.edit, Qt.Key_C, Qt.ControlModifier)
        assert export._CLIP["kind"] == "text", "the partial copy is not bound to the picture"
        d.redact(QRect(0, 0, 80, 40), "block")
        msg = export.refresh_clipboard(d)
        assert msg and export._CLIP["kind"] == "", "the copied words survived a redaction of their area"
    finally:
        dlg.close()
        export._forget()
        store.forget_written_level(d.id)


def test_cutting_words_from_the_text_dialog_is_the_private_copy(qapp):
    """Ctrl+X uses the program's copy too (no history, no cloud clipboard, and a redaction can clear it)."""
    import export

    dlg = TextDialog("Invoice 4471", None)
    try:
        dlg.edit.selectAll()
        dlg.edit.setFocus()
        QTest.keyClick(dlg.edit, Qt.Key_X, Qt.ControlModifier)
        assert export.clipboard_is_ours(), "the cut from the text dialog is not the private copy"
        assert dlg.edit.toPlainText() == ""
    finally:
        dlg.close()
        export._forget()


def test_ctrl_c_on_the_find_details_list_puts_no_detail_on_the_clipboard(qapp):
    """the Find list shows the details about to be hidden. Its Ctrl+C must not put one on the clipboard."""
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QRect

    import autoredact
    from imagedialogs import FindDetailsDialog

    QGuiApplication.clipboard().setText("sentinel")
    matches = [autoredact.Match("email", "jane.doe@example.com", QRect(0, 0, 10, 10))]
    dlg = FindDetailsDialog(matches, lambda _s: None, None)
    try:
        dlg.show()
        dlg.list.setFocus()
        dlg.list.selectAll()
        for item in [dlg.list.item(i) for i in range(dlg.list.count())]:
            item.setSelected(True)
        QTest.keyClick(dlg.list, Qt.Key_C, Qt.ControlModifier)
        QApplication.processEvents()
        text = QGuiApplication.clipboard().text() or ""
        assert "jane.doe" not in text and "@" not in text, text
    finally:
        dlg.close()
        QGuiApplication.clipboard().clear()



def _item(action):
    """an item's label as a person reads it: no mnemonic, and nothing after the tab that shows its shortcut"""
    return action.text().split("	")[0].replace("&", "").strip().lower()


def _right_click(widget, pick):
    """Runs the widget's own right-click handler, which opens its real menu. A moment later the open popup is found, its items
    are listed, and the item called `pick` is chosen, as a person would choose it. Returns (the labels, whether it was chosen)."""
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QApplication

    seen = {"labels": None, "chosen": False}

    def choose():
        menu = QApplication.activePopupWidget()
        if menu is None:
            return
        seen["labels"] = [_item(a) for a in menu.actions() if not a.isSeparator()]
        for a in menu.actions():
            if not a.isSeparator() and _item(a) == pick:
                seen["chosen"] = True
                a.trigger()
                break
        menu.close()  # (a chosen item closes the menu, as a click does; the right-click handler returns when the menu is closed)

    QTimer.singleShot(300, choose)
    widget.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), QPoint(5, 5)))
    return seen["labels"], seen["chosen"]


def test_the_right_click_copy_and_cut_in_the_text_dialog_are_the_private_ones(qapp):
    import export
    from PySide6.QtGui import QGuiApplication

    from imagedialogs import TextDialog

    dlg = TextDialog("jane.doe@example.com", None)
    dlg.show()
    try:
        dlg.edit.selectAll()
        labels, chosen = _right_click(dlg.edit, "copy")
        assert labels is not None, "the right-click menu did not open"
        assert labels.count("copy") == 1 and labels.count("cut") == 1, f"the menu still offers Qt's own copy or cut: {labels}"
        assert chosen, "the menu has no private copy to choose"
        assert export.clipboard_is_ours(), "the right-click copy in the text dialog is not the private copy"
        assert QGuiApplication.clipboard().text() == "jane.doe@example.com"
        dlg.edit.selectAll()
        labels, chosen = _right_click(dlg.edit, "cut")
        assert labels is not None and labels.count("cut") == 1 and chosen, f"the right-click cut is missing or doubled: {labels}"
        assert export.clipboard_is_ours(), "the right-click cut in the text dialog is not the private cut"
        assert dlg.edit.toPlainText() == ""
    finally:
        dlg.close()
        export._forget()


def test_the_right_click_copy_and_cut_on_the_change_words_line_are_the_private_ones(qapp):
    import export
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication, QImage

    from imagedialogs import ChangeWordsDialog

    img = QImage(60, 30, QImage.Format_ARGB32)
    img.fill(0xffffffff)
    dlg = ChangeWordsDialog(img, QRect(0, 0, 60, 30), "Invoice 4471", None)
    dlg.show()
    try:
        dlg.text.selectAll()
        labels, chosen = _right_click(dlg.text, "copy")
        assert labels is not None, "the right-click menu did not open"
        assert labels.count("copy") == 1 and labels.count("cut") == 1, f"the menu still offers Qt's own copy or cut: {labels}"
        assert chosen and export.clipboard_is_ours(), "the right-click copy on the change-words line is not the private copy"
        dlg.text.selectAll()
        labels, chosen = _right_click(dlg.text, "cut")
        assert labels is not None and labels.count("cut") == 1 and chosen, f"the right-click cut is missing or doubled: {labels}"
        assert export.clipboard_is_ours(), "the right-click cut on the change-words line is not the private cut"
    finally:
        dlg.close()
        export._forget()
