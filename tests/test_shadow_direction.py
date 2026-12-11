"""The drop shadow has a direction (a real property): saved, loaded, drawn where it says, set on the chosen marks and kept in the styles."""
import json

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage

import styles
from document import Document, Item, clean_shadow_dir, shadow_step


def test_the_direction_is_checked_and_the_default_is_bottom_right():
    assert clean_shadow_dir("-1,0") == "-1,0" and clean_shadow_dir("2,2") == "1,1" and clean_shadow_dir(None) == "1,1"
    assert shadow_step(Item("box", shadow=True)) == (1, 1)
    assert shadow_step(Item("box", shadow=True, shadow_dir="-1,-1")) == (-1, -1)


def test_a_direction_is_saved_and_loaded_and_the_default_is_not_written(qapp):
    img = QImage(60, 40, QImage.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    d = Document(img)
    plain = d.add(Item("box", x=5, y=5, x2=30, y2=30, shadow=True))
    turned = d.add(Item("box", x=5, y=5, x2=30, y2=30, shadow=True, shadow_dir="-1,0"))
    text = d.to_dict()
    saved = {i["id"]: i for i in text["items"]} if isinstance(text.get("items"), list) else None
    raw = json.dumps(d.to_dict())
    assert '"shadow_dir": "-1,0"' in raw or '"shadow_dir":"-1,0"' in raw
    assert raw.count("shadow_dir") == 1  # (only the turned shadow: the default is left out of the file)
    back = Document.from_dict(json.loads(raw), img)
    got = {i.id: i for i in back.items}
    assert got[turned.id].shadow_dir == "-1,0" and got[plain.id].shadow_dir == "1,1"


def test_a_saved_style_keeps_its_direction_and_a_bad_one_is_dropped():
    lib = {"styles": {}}
    raw = {"name": "Up shadow", "tool": "box", "props": {"color": "#112233", "shadow": True, "shadow_dir": "0,-1"}}
    s = styles.clean_style(raw)
    assert s["props"]["shadow_dir"] == "0,-1"
    bad = styles.clean_style({"name": "Bad", "tool": "box", "props": {"shadow_dir": "9,9"}})
    assert bad is None or "shadow_dir" not in bad["props"]


def test_a_stored_zero_direction_is_no_direction_and_the_default_is_used():
    """n4: "0,0" is not a direction (the grid's middle is no shadow): it reads as the default bottom right."""
    assert clean_shadow_dir("0,0") == "1,1"
    assert shadow_step(Item("box", shadow=True, shadow_dir="0,0")) == (1, 1)
