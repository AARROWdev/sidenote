""""Play once" writes no loop block (a GIF plays once); "Play three times" says two extra plays."""
from PySide6.QtGui import QColor, QImage

import gif


def _frames():
    img = QImage(8, 8, QImage.Format_ARGB32)
    img.fill(QColor("#336699"))
    return [img, img]


def test_play_once_has_no_loop_block_and_play_three_times_says_two_extra(qapp):
    once = gif.encode(_frames(), [10, 10], loop=1)
    three = gif.encode(_frames(), [10, 10], loop=3)
    forever = gif.encode(_frames(), [10, 10], loop=0)
    assert b"NETSCAPE2.0" not in once
    assert three[three.index(b"NETSCAPE2.0") + 13:three.index(b"NETSCAPE2.0") + 15] == (2).to_bytes(2, "little")
    assert forever[forever.index(b"NETSCAPE2.0") + 13:forever.index(b"NETSCAPE2.0") + 15] == (0).to_bytes(2, "little")
