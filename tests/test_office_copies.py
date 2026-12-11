"""a picture handed to another program is forgotten only once its folder is really gone, so a redaction can still remove it."""
import os

import officecom


def test_a_copy_that_cannot_be_removed_stays_on_the_list(tmp_path):
    folder = str(tmp_path / "held")
    os.makedirs(folder)
    officecom._private.add(folder)
    try:
        assert officecom._forget_if_gone(folder) is False  # still there (a program has it open): kept
        assert folder in officecom._private
        os.rmdir(folder)
        assert officecom._forget_if_gone(folder) is True  # gone now: forgotten
        assert folder not in officecom._private
    finally:
        officecom._private.discard(folder)


def test_a_redaction_wipes_the_copies_that_are_still_there(tmp_path):
    folder = str(tmp_path / "copy")
    os.makedirs(folder)
    open(os.path.join(folder, "picture.png"), "wb").write(b"x")
    officecom._private.add(folder)
    officecom.wipe_private_copies()
    assert not os.path.exists(folder) and folder not in officecom._private
