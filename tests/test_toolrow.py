from document import Item
"""The editor's layout: one row of tool icons across the top ("More" holds the less used ones), the properties and the capture's details in tabs on the right."""
import pytest
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTabWidget, QToolButton

import store
import friendlyicons
from conftest import noise_image
from document import Document
from editor import MAIN_TOOLS, TOOL_KEYS, Editor


@pytest.fixture
def ed(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    e = Editor(Document(noise_image(300, 200, seed=2)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    e.show()
    yield e
    e._dirty = False
    e.close()


def in_row(ed):
    lay = ed.tool_row.layout()
    return [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None]


def test_the_main_tools_are_one_row_of_icons_across_the_top_and_the_rest_are_under_more(ed):
    row = in_row(ed)
    shown = [next(k for k, bb in ed.tool_buttons.items() if bb is b) for b in row if b in ed.tool_buttons.values()]  # (in the layout's order)
    assert shown == list(MAIN_TOOLS)  # (in the order of the work, across the top)
    assert ed.more_button in row and ed.more_button.text() == "More"
    for k in shown:
        b = ed.tool_buttons[k]
        assert not b.icon().isNull() and "press" in b.toolTip()
    every = {k for k, _l, _h in TOOL_KEYS}
    assert every == set(shown) | set(ed.more_actions)  # (no tool is lost: each has a button in the row or a line under More)
    assert len(ed.more_actions) >= 8 and not set(shown) & set(ed.more_actions)
    assert [a.text().split("\t")[0] for a in ed.more_button.menu().actions()][:4] == ["Line", "Ellipse", "Rounded box", "Pen"]


def test_a_tool_chosen_under_more_is_the_tool_and_more_shows_it(ed):
    for key in ed.more_actions:
        ed.more_actions[key].trigger()
        assert ed.canvas.tool == key and ed.tool_buttons[key].isChecked()
        assert ed.more_actions[key].isChecked() and sum(a.isChecked() for a in ed.more_actions.values()) == 1
        assert ed.more_button.isChecked() and ed.more_button.text() != "More"
    ed.tool_buttons["arrow"].click()
    assert ed.canvas.tool == "arrow" and not ed.more_button.isChecked() and ed.more_button.text() == "More"
    assert not any(a.isChecked() for a in ed.more_actions.values())


def test_every_tool_still_has_its_key_and_every_glyph_is_drawn(ed):
    for key, _label, hot in TOOL_KEYS:
        assert key in friendlyicons.GLYPHS and not friendlyicons.icon(key).isNull()
        act = next(a for a in ed.actions() if a.shortcut() == QKeySequence(hot) and a.text() == "")
        act.trigger()
        assert ed.canvas.tool == key


def test_the_symbols_follow_one_palette_in_friendlyicons_and_not_the_look(ed, monkeypatch):
    """The symbols have their own colors (friendlyicons.PALETTE, changed in one place): a new look does not repaint them."""
    before = ed.tool_buttons["box"].icon().pixmap(26, 26).toImage()
    ed.set_tool_icons("#00ff00")
    assert ed.tool_buttons["box"].icon().pixmap(26, 26).toImage() == before
    monkeypatch.setitem(friendlyicons.PALETTE, "blue", "#ff0000")
    ed.set_tool_icons()
    assert ed.tool_buttons["box"].icon().pixmap(26, 26).toImage() != before

def test_the_panel_on_the_right_has_the_properties_and_the_capture_details_in_tabs(ed):
    assert isinstance(ed.side, QTabWidget) and [ed.side.tabText(i) for i in range(ed.side.count())] == ["Properties", "Info", "Effects"]
    props, info = ed.side.widget(0), ed.side.widget(1)
    assert props.isAncestorOf(ed.thick) and props.isAncestorOf(ed.color_more) and props.isAncestorOf(ed.style_box)  # (color, thickness, styles; the hex entry is in the More colors menu)
    for w in (ed.title, ed.tag_box, ed.notes_area, ed.margin_box):
        assert info.isAncestorOf(w)
    texts = {b.text() for b in info.findChildren(QPushButton)}
    assert {"Copy picture", "Save as…", "Export Markdown…", "Add to guide"} <= texts  # (nothing the old right side had is lost)
    assert ed.canvas.parent() is not ed.side  # (the picture is in the middle, not in a tab)


def test_copy_and_save_are_one_click_away_at_the_top(ed, monkeypatch):
    called = []
    monkeypatch.setattr(ed, "copy", lambda: called.append("copy"))
    monkeypatch.setattr(ed, "save_png", lambda: called.append("save"))
    ed.top_buttons["copy"].click()
    ed.top_buttons["save"].click()
    assert called == ["copy", "save"] and ed.top_buttons["copy"] in in_row(ed)


def shown(ed):
    return {name for name, w in ed.prop_sections.items() if not w.isHidden()}


def test_the_properties_tab_shows_only_what_the_chosen_tool_uses(ed):
    ed.choose("arrow")
    assert shown(ed) == {"styles", "colour", "thickness", "opacity", "line", "shapefx", "preview"}  # (the two ends are in the line's row)
    ed.choose("pin")
    assert shown(ed) == {"styles", "colour", "pins", "opacity", "preview"}
    ed.choose("blur")
    assert shown(ed) == {"styles", "blur", "opacity", "preview"}
    ed.choose("redact")
    assert shown(ed) == {"redact", "preview"}
    ed.choose("wand")
    assert shown(ed) == {"pixels", "preview"}
    ed.choose("crop")
    assert shown(ed) == {"preview"}


def test_a_tool_with_no_list_and_the_select_tool_without_a_mark_show_every_section(ed):
    ed.choose("select")
    assert shown(ed) == set(ed.prop_sections)


def test_show_all_properties_shows_every_section_for_any_tool(ed):
    ed.choose("redact")
    ed.show_all_props.setChecked(True)
    assert shown(ed) == set(ed.prop_sections)
    ed.show_all_props.setChecked(False)
    assert shown(ed) == {"redact", "preview"}


def test_the_chosen_mark_decides_which_properties_show(ed):
    from document import Item

    ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60))
    box = ed.canvas.doc.items[-1]
    ed.choose("select")
    ed.canvas._select(box.id)
    assert "thickness" in shown(ed) and "pins" not in shown(ed) and "text" not in shown(ed)
    ed.canvas.doc.add(Item("text", x=70, y=70, text="Hi"))
    ed.canvas._select(ed.canvas.doc.items[-1].id)
    assert "text" in shown(ed) and "thickness" not in shown(ed)


def test_every_control_is_in_a_section_so_none_is_lost(ed):
    for w in (ed.thick, ed.opacity, ed.blur_amount, ed.dash, ed.shadow, ed.fill, ed.pin_shape, ed.pin_label, ed.pin_start, ed.font_box, ed.text_size,
              ed.align, ed.text_bg, ed.text_outline, ed.outline_w, ed.tolerance, ed.eraser, ed.lens, ed.behind, ed.preview, ed.hex_box,
              ed.style_box, ed.fav_box, *ed.end_boxes.values()):
        if w is ed.hex_box:  # (the hex entry is in the More colors drop-down: that is its place, and it is one place)
            assert ed.color_popup.isAncestorOf(w)
            continue
        assert any(sec.isAncestorOf(w) for sec in ed.prop_sections.values()), w


def test_a_new_look_redraws_the_tool_icons_of_the_open_editors(tmp_path, monkeypatch):
    import app as appmod
    import hotkeys

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    ctl = appmod.Controller(grab=lambda: None, windows=lambda own=(): [], use_tray=False, register_keys=False)
    e = ctl.open_document(Document(noise_image(100, 80, seed=1)))
    first = e.tool_buttons["box"].icon().pixmap(26, 26).toImage()
    ctl.set_look(1 if ctl.settings.get("theme", 1) != 1 else 12)
    assert e.tool_buttons["box"].icon().pixmap(26, 26).toImage() == first  # (the symbols keep their colors in every look)
    e._dirty = False
    e.close()


def test_the_bottom_row_shows_the_size_of_the_picture_and_the_zoom_and_follows_both(ed):
    assert ed.size_label.text() == "300 × 200 px"
    ed.zoom_buttons["actual"].click()
    assert ed.canvas.zoom == 1.0 and ed.zoom_menu_button.text() == "100%"
    ed.zoom_buttons["in"].click()
    assert ed.zoom_menu_button.text() == "125%"
    ed.zoom_buttons["out"].click()
    ed.zoom_buttons["out"].click()
    assert ed.zoom_menu_button.text() == "80%"
    ed.canvas.doc.base = noise_image(3000, 2000, seed=4)
    ed.canvas.changed.emit()
    assert ed.size_label.text() == "3000 × 2000 px"
    ed.zoom_buttons["fit"].click()
    QTest.qWait(50)
    assert ed.canvas.zoom < 0.6 and ed.zoom_menu_button.text() == f"{round(ed.canvas.zoom * 100)}%"  # (fitted to the window: the figure follows)


def test_the_strip_offers_the_newest_captures_and_a_click_opens_one_in_the_same_window(tmp_path, monkeypatch):
    import app as appmod
    import hotkeys

    monkeypatch.setenv("SIDENOTE_DATA", str(tmp_path / "home"))
    monkeypatch.setattr(hotkeys, "_register", lambda *a, **k: 0)
    monkeypatch.setattr(hotkeys, "_unregister", lambda *a, **k: None)
    ctl = appmod.Controller(grab=lambda: None, windows=lambda own=(): [], use_tray=False, register_keys=False)
    ids = []
    for n in range(14):
        d, _e = appmod._new_document(noise_image(40, 30, seed=n), "")
        d.title = f"cap{n}"
        store.save(d)
        ids.append(d.id)
    e = ctl.open_capture(ids[0])
    recent = [t.cid for t in e.strip.tiles if t.recent]
    assert len(recent) == ctl.RECENT_IN_STRIP == 10 and ids[0] not in recent
    assert recent == [i for i in reversed(ids) if i != ids[0]][:10]  # (newest first)
    tile = next(t for t in e.strip.tiles if t.recent)
    tile.picture.click()
    assert len(ctl.editors) == 2 and ctl.shell.current_editor().canvas.doc.id == tile.cid
    for x in list(ctl.editors):
        x._dirty = False
        x.close()


def test_a_callout_is_a_text_mark_with_a_tail_and_shows_the_line_properties_too(ed):
    from document import Item

    ed.canvas.doc.add(Item("text", x=70, y=70, text="Hi", points=[[120.0, 140.0]]))
    ed.choose("select")
    ed.canvas._select(ed.canvas.doc.items[-1].id)
    assert {"text", "thickness", "line"} <= shown(ed)
    ed.canvas.doc.add(Item("text", x=20, y=20, text="Plain"))
    ed.canvas._select(ed.canvas.doc.items[-1].id)
    assert "text" in shown(ed) and "thickness" not in shown(ed)


def test_clicking_a_picture_in_the_editor_applies_its_style(ed, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    ed.choose("box")
    ed.canvas.color = "#00aa00"
    ed.canvas.pen_width = 9.0
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Green box", True)))
    ed.save_style()
    ed.canvas.color, ed.canvas.pen_width = "#ff0000", 2.0
    button = next(b for b in ed.style_gallery.buttons if b.toolTip() == "Green box")
    button.click()
    assert ed.canvas.color == "#00aa00" and ed.canvas.pen_width == 9.0


def test_the_theme_box_lists_the_saved_themes_and_choosing_one_adds_its_looks_to_the_gallery(ed):
    import store
    import styles

    lib = store.load_styles()
    styles.add_theme(lib, styles.make_theme("Sunset", ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]))
    store.save_styles(lib)
    ed._refresh_styles()
    assert [ed.theme_box.itemText(i) for i in range(ed.theme_box.count())] [0] == "No theme" and "Sunset" in [ed.theme_box.itemText(i) for i in range(ed.theme_box.count())]
    ed.choose("pin")
    ed.theme_box.setCurrentIndex(0)  # (the starter theme is in use on a first run: the baseline is no theme)
    ed._theme_picked()
    before = len(ed.style_gallery.buttons)
    ed.theme_box.setCurrentIndex(ed.theme_box.findText("Sunset"))
    ed._theme_picked()
    assert store.load_styles()["active"] == "Sunset"
    assert len(ed.style_gallery.buttons) > before  # (the theme's pins are in the gallery after the person's own)
    ed.theme_box.setCurrentIndex(0)
    ed._theme_picked()
    assert store.load_styles()["active"] == "" and len(ed.style_gallery.buttons) == before


def test_the_properties_have_a_header_with_help_and_a_large_color_tile_in_the_color_in_use(ed, monkeypatch):
    assert ed.props_title.text() == "Tool options" and ed.props_help.toolTip()
    ed.set_color("#12ab34")
    ed._show_style()
    assert ed.color_tile.toolTip().count("#12AB34") == 1 and "#12ab34" in ed.color_tile.styleSheet()
    from PySide6.QtWidgets import QColorDialog

    monkeypatch.setattr(QColorDialog, "getColor", staticmethod(lambda *a, **k: __import__("PySide6.QtGui", fromlist=["QColor"]).QColor("#ff0000")))
    ed.choose_color()  # (the tile opens its drop-down now: the chooser is one choice in it)
    assert ed.canvas.color == "#ff0000" and "#FF0000" in ed.color_tile.toolTip()


def test_a_slider_and_its_number_box_move_together_and_the_pictures_are_drawn(ed):
    ed.thick_box.setValue(9)
    assert ed.thick.value() == 9 and ed.canvas.pen_width == 9.0
    ed.thick.setValue(4)
    assert ed.thick_box.value() == 4
    ed.opacity_box.setValue(50)
    assert ed.opacity.value() == 50 and abs(ed.canvas.style["opacity"] - 0.5) < 1e-9
    ed.blur_box.setValue(20)
    assert ed.blur_amount.value() == 20
    from editor import end_picture, line_picture

    assert not end_picture("arrow").isNull() and not line_picture("dash").isNull()
    assert ed.dash.itemIcon(1).isNull() is False and ed.end_boxes["end"].itemIcon(1).isNull() is False


def test_the_footer_has_recent_tags_zoom_and_properties(ed, monkeypatch):
    """The footer: Recent (the strip) and Tags on the left, the zoom as a menu and its size, Properties on the right."""
    assert ed.recent_toggle.text() == "Recent" and ed.recent_toggle.isChecked()
    ed.recent_toggle.setChecked(False)
    assert ed.strip.hidden_by_person and ed.strip.isHidden()
    ed.recent_toggle.setChecked(True)
    assert not ed.strip.hidden_by_person
    assert ed.props_toggle.text() == "Properties" and ed.props_toggle.isChecked()
    ed.props_toggle.setChecked(False)
    assert ed.side.isHidden()
    ed.props_toggle.setChecked(True)
    assert not ed.side.isHidden()
    ed._show_view()
    assert ed.zoom_menu_button.text() == f"{round(ed.canvas.zoom * 100)}%"  # (the figure only: the menu draws its own arrow)
    acts = [a.text() for a in ed.zoom_menu_button.menu().actions()]
    assert acts == ["Zoom in", "Zoom out", "Fit to window", "Actual size (100%)"]
    ed.props_toggle.setChecked(False)
    tag_btn = next(b for b in ed.footer.findChildren(QToolButton) if b.text() == "Tags")
    tag_btn.click()
    assert ed.side.currentWidget() is ed.info_tab and not ed.side.isHidden() and ed.props_toggle.isChecked()  # (the Tags button really opens the tags)


def test_the_recent_tray_tiles_show_the_kind_of_capture_and_the_name(ed):
    ed.strip.set_items([{"id": "x", "title": "Login", "pinned": False, "open": True, "thumb": None},
                        {"id": "y", "title": "", "pinned": False, "open": False, "recent": True, "thumb": None}], "x")
    tiles = ed.strip.tiles
    assert len(tiles) == 2
    t = tiles[0]
    assert t.kind.text() == "PNG" and t.kind.objectName() == "kindBadge"
    from PySide6.QtCore import Qt

    assert t.label.text() and t.label.alignment() & Qt.AlignHCenter


def test_a_chosen_mark_takes_a_new_direction_and_new_marks_take_the_style(ed):
    box = ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60, color="#123456", width=3, shadow=True))
    ed.choose("select")
    ed.canvas._select(box.id, chosen=True)
    ed.canvas.set_style("shadow_dir", "0,-1")
    assert ed.canvas.item(box.id).shadow_dir == "0,-1"
    ed.canvas.set_style("shadow", True)
    ed.canvas.set_style("shadow_dir", "-1,1")
    ed.choose("box")
    made = ed.canvas._new_item("box")
    assert made.shadow_dir == "-1,1"


def test_the_shadow_grid_sets_the_direction_and_the_middle_turns_it_off(ed):
    box = ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60, color="#123456", width=3))
    ed.choose("select")
    ed.canvas._select(box.id, chosen=True)
    ed.shadow.cells[(1, 0)].click()  # (a shadow to the right)
    got = ed.canvas.item(box.id)
    assert got.shadow and got.shadow_dir == "1,0"
    assert ed.shadow.cells[(1, 0)].isChecked() and not ed.shadow.cells[(0, 0)].isChecked()
    ed.shadow.cells[(0, 0)].click()  # (the middle: no shadow)
    assert not ed.canvas.item(box.id).shadow
    assert ed.shadow.cells[(0, 0)].isChecked()
    ed.shadow.set_value(True, "-1,-1")
    assert ed.shadow.cells[(-1, -1)].isChecked() and not ed.shadow.cells[(0, 0)].isChecked()


def test_the_effects_tab_applies_an_effect_with_its_setting_and_the_footer_button_opens_it(ed):
    titles = [ed.side.tabText(i) for i in range(ed.side.count())]
    assert "Effects" in titles
    ed.effects_toggle.click()
    assert ed.side.currentWidget() is ed.effects_panel and not ed.side.isHidden()
    before = ed.canvas.doc.base.size()
    apply_btn, slider, box = ed.effects_panel.rows["border"]
    slider.setValue(9)
    assert box.value() == 9  # (the number box and the slider are one setting)
    apply_btn.click()
    assert ed.canvas.doc.base.size() != before  # (a border makes the picture bigger)
    apply_btn2, slider2, _b = ed.effects_panel.rows["grayscale"]
    assert slider2.isHidden() and not apply_btn2.isHidden()  # (grayscale has no setting: no slider to show)


def test_the_number_boxes_follow_the_style_the_panel_shows_for_a_chosen_mark(ed):
    """after the panel shows a mark's style, each number box shows the value its slider shows, and typing in a box moves the slider."""
    thin = ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60, color="#123456", width=3, opacity=0.3, amount=30))
    ed.choose("select")
    ed.canvas._select(thin.id, chosen=True)
    ed.thick.setValue(7)  # (the slider is moved while its signals are blocked by the panel: the box must not be left behind)
    ed._show_style()
    assert ed.thick.value() == ed.thick_box.value()
    assert ed.opacity.value() == ed.opacity_box.value()
    assert ed.blur_box.value() == ed.blur_amount.value()
    ed.thick_box.setValue(5)
    assert ed.thick.value() == 5 and ed.canvas.pen_width == 5.0


def test_the_blur_slider_stays_in_its_row_with_its_number_box(ed):
    """the blur slider is inside its row with the number box (not moved out of it into the section)."""
    assert ed.blur_amount.parentWidget() is ed._blur_row
    assert ed.blur_box.parentWidget() is ed._blur_row


def test_two_styles_with_one_name_stay_apart_in_the_gallery(ed):
    """a pick is the style that was clicked, even when a theme and the person's own styles share a name (Box 1)."""
    import store
    import styles

    lib = store.load_styles()
    styles.add_style(lib, {"name": "Box 1", "tool": "box", "props": {"color": "#123456", "width": 2}})
    styles.add_theme(lib, styles.make_theme("Sunset", ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]))
    lib["active"] = "Sunset"
    store.save_styles(lib)
    ed._refresh_styles()
    ed.choose("box")
    ed._refresh_styles()
    boxes = [b for b in ed.style_gallery.buttons if b.toolTip() == "Box 1"]
    assert len(boxes) == 2
    boxes[1].click()  # (the theme's Box 1)
    assert ed.canvas.color == "#ff0000"  # (the theme's first color, not the person's #123456)
    boxes = [b for b in ed.style_gallery.buttons if b.toolTip() == "Box 1"]  # (a pick redraws the gallery: its tiles are new)
    boxes[0].click()
    assert ed.canvas.color == "#123456"


def test_star_and_delete_reach_the_style_picked_in_the_gallery(ed, monkeypatch):
    """after a click on a gallery picture, Star and Delete act on that style (the list is hidden, so its choice must not be needed)."""
    import store
    import styles

    lib = store.load_styles()
    styles.add_style(lib, {"name": "Keep me", "tool": "box", "props": {"color": "#111111", "width": 2}})
    styles.add_style(lib, {"name": "Drop me", "tool": "box", "props": {"color": "#222222", "width": 2}})
    store.save_styles(lib)
    ed.choose("box")
    ed._refresh_styles()
    drop = next(b for b in ed.style_gallery.buttons if b.toolTip() == "Drop me")
    drop.click()
    ed.star_style()
    assert any(styles.is_favorite(store.load_styles(), s) for s in store.load_styles()["styles"]["box"] if s["name"] == "Drop me")
    ed.delete_style()
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["Keep me"]


def test_the_line_pictures_are_drawn_in_the_text_color_of_the_look(ed):
    """the line-style and line-end pictures are in the look's text color (visible on the dark look), and are made again for a new look."""
    from PySide6.QtGui import QColor

    def ink_of(icon):
        img = icon.pixmap(64, 16).toImage()
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() > 200:
                    return c
        return None

    ed.set_tool_icons("#f0e0ff")  # (a light ink, as the dark look's text is)
    c = ink_of(ed.dash.itemIcon(0))
    assert c is not None and abs(c.red() - 0xf0) < 25 and abs(c.blue() - 0xff) < 25
    cb = ed.end_boxes["end"]
    e = ink_of(cb.itemIcon(1))
    assert e is not None and e.red() > 200


def test_the_first_run_opens_with_the_starter_theme_so_the_gallery_is_full(ed):
    """with nothing saved yet, the starter theme is in use and every tool's gallery has its looks; a choice saved later is kept."""
    import store
    import styles

    lib = store.load_styles()
    assert lib["active"] == styles.STARTER_NAME
    assert len(styles.styles_for(lib, "arrow")) >= 2
    ed.choose("arrow")
    ed._refresh_styles()
    assert len(ed.style_gallery.buttons) >= 2
    lib["active"] = ""
    store.save_styles(lib)
    assert store.load_styles()["active"] == ""  # (once saved, the person's choice stands)


def test_the_color_tile_letters_show_on_bright_colors_too(ed):
    """m1: yellow, lime and cyan get dark letters (the lightness rule put white on them)."""
    from PySide6.QtGui import QColor

    for hexc in ("#FFFF00", "#FFD400", "#00FFFF"):
        ed.set_color(hexc)
        ink = next(v.split(":")[1].strip(" ;") for v in ed.color_tile.styleSheet().split(";") if v.strip().startswith("color"))
        assert QColor(ink).lightness() < 128, hexc


def test_the_question_mark_says_what_the_chosen_tools_properties_do(ed):
    """m4: the "?" of the tool options is a button that does something: it names the chosen tool's properties in the status bar."""
    ed.choose("arrow")
    ed.props_help.click()
    assert "Arrow" in ed.status.currentMessage() and "dash" in ed.status.currentMessage()
    ed.choose("crop")
    ed.props_help.click()
    assert "Crop" in ed.status.currentMessage()


def test_the_zoom_shows_one_figure_and_no_glyph_the_font_lacks(ed):
    """m6: the zoom is one menu button showing the percentage: the duplicate label is not in the zoom row, and no triangle character."""
    ed.canvas.set_zoom(1.25)
    ed._show_view()
    assert ed.zoom_menu_button.text() == "125%" and "▾" not in ed.zoom_menu_button.text()
    row = ed.zoom_menu_button.parentWidget().layout()
    assert not hasattr(ed, "zoom_label")  # (one figure: the menu button; there is no second label to keep up to date)


def test_a_typed_number_is_applied_once_when_it_is_finished(ed):
    """n2: the number box does not apply each digit as it is typed (keyboard tracking is off)."""
    seen = []
    ed.thick.valueChanged.connect(seen.append)
    ed.thick_box.setValue(1)
    seen.clear()
    ed.thick_box.lineEdit().setText("12")
    assert seen == []  # (no digit has been applied yet)
    ed.thick_box.interpretText()  # (the number is finished: it is read and applied once)
    assert seen == [12] and ed.thick.value() == 12 and ed.canvas.pen_width == 12.0
    assert ed.thick_box.keyboardTracking() is False


def test_recent_is_off_when_the_strip_has_nothing_to_show(ed):
    """m5: with one capture and nothing else in the strip, Recent is off and says why; with another capture in it, it is on."""
    ed.strip.set_items([{"id": "x", "title": "Only", "pinned": False, "open": True, "thumb": None}], "x")
    assert not ed.recent_toggle.isEnabled() and "Nothing else" in ed.recent_toggle.toolTip()
    ed.strip.set_items([{"id": "x", "title": "A", "pinned": False, "open": True, "thumb": None},
                        {"id": "y", "title": "B", "pinned": False, "open": False, "recent": True, "thumb": None}], "x")
    assert ed.recent_toggle.isEnabled()


def test_the_dash_pictures_share_one_pattern_with_the_gallery(ed):
    from PySide6.QtCore import Qt
    """n3: a dashed line and a dotted line are drawn differently, and the line picture uses the gallery's dash pattern (one helper)."""
    from editor import line_picture
    import stylegallery

    solid = line_picture("solid").toImage()
    dashed = line_picture("dash").toImage()
    assert solid != dashed
    pen = stylegallery.dash_pen(QColor("#000000"), 3, "dash")
    assert pen.style() == Qt.CustomDashLine and list(pen.dashPattern()) == [3.0, 2.2]


def test_the_menu_bar_reads_file_edit_image_view(ed):
    """m13: the menus are in the order a person expects: File, Edit, Image, View."""
    titles = [a.text().replace("&", "") for a in ed.menuBar().actions()]
    assert titles[:4] == ["File", "Edit", "Image", "View"]


def test_the_tool_row_is_flat_and_the_chosen_tool_alone_is_on_a_pale_tab(ed):
    """m11: no boxes around the tools; the chosen one is checked (the pale tab), and the row's style says so."""
    assert "border:none" in ed.tool_row.styleSheet() and "QToolButton:checked" in ed.tool_row.styleSheet()
    ed.choose("arrow")
    checked = [k for k, b in ed.tool_buttons.items() if b.isChecked()]
    assert checked == ["arrow"]


def test_the_tool_row_words_take_the_look_text_color(ed):
    """m11: the words of the row are the look's text color (readable on the chosen tab in every look), not a fixed dark gray."""
    ed.set_tool_icons("#f4f4ff")
    assert "color:#f4f4ff" in ed.tool_row.styleSheet()
    ed.choose("arrow")
    assert "QToolButton:checked" in ed.tool_row.styleSheet()


def test_the_footer_words_are_flat_like_the_tool_row(ed):
    """m12: Recent, Properties and Effects are flat words (no loud fill), in the look's color, like the tool row."""
    for b in (ed.recent_toggle, ed.props_toggle, ed.effects_toggle):
        assert "border:none" in b.styleSheet() and "background:transparent" in b.styleSheet()


def test_delete_and_star_never_take_a_different_style_with_the_same_name(ed):
    """a theme's "Box 1" and the person's own "Box 1" are different styles. Deleting the theme's removes nothing of the person's; starring
    one stars only that one; deleting the person's own removes only it."""
    import store
    import styles

    lib = store.load_styles()
    styles.add_style(lib, {"name": "Box 1", "tool": "box", "props": {"color": "#123456", "width": 2}})
    styles.add_theme(lib, styles.make_theme("Sunset", ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]))
    lib["active"] = "Sunset"
    store.save_styles(lib)
    ed.choose("box")
    ed._refresh_styles()
    own_first = [b for b in ed.style_gallery.buttons if b.toolTip() == "Box 1"]
    own_first[1].click()  # (the theme's Box 1: it is in the gallery second)
    ed.delete_style()
    after = store.load_styles()
    assert [s["props"]["color"] for s in after["styles"]["box"]] == ["#123456"]  # (the person's own is still there)
    assert "theme" in ed.status.currentMessage()
    ed._refresh_styles()
    own_first = [b for b in ed.style_gallery.buttons if b.toolTip() == "Box 1"]
    own_first[1].click()
    ed.star_style()
    stars = [b.toolTip() for b in ed.style_gallery.buttons]
    assert stars.count("\u2605 Box 1") == 1 and stars.count("Box 1") == 1  # (only the theme's Box 1 is starred)
    lib = store.load_styles()
    assert [f["props"]["color"] for f in lib["favorites"] if f["name"] == "Box 1"] == ["#ff0000"]
    ed._refresh_styles()
    own = [b for b in ed.style_gallery.buttons if b.toolTip() in ("Box 1", "\u2605 Box 1")]
    own[0].click()  # (the person's own Box 1)
    ed.delete_style()
    assert store.load_styles()["styles"].get("box", []) == []  # (the own one is deleted, and only it)


def test_one_grid_click_is_one_undo_step_and_a_shadow_without_a_direction_falls_bottom_right(ed):
    """One click on the shadow grid is one Undo (the mark has no shadow again); a style with a shadow and no direction saved
    shows its shadow bottom right, whatever the grid last was."""
    box = ed.canvas.doc.add(Item("box", x=10, y=10, x2=60, y2=60, color="#123456", width=3))
    ed.choose("select")
    ed.canvas._select(box.id, chosen=True)
    ed.shadow.cells[(-1, -1)].click()
    assert ed.canvas.item(box.id).shadow and ed.canvas.item(box.id).shadow_dir == "-1,-1"
    ed.undo()
    assert not ed.canvas.item(box.id).shadow  # (one Undo takes the click back)
    ed.shadow.cells[(-1, -1)].click()
    ed.canvas.apply_props({"shadow": True})  # (a style with a shadow and no direction)
    assert ed.canvas.item(box.id).shadow_dir == "1,1"
    assert ed.canvas.style["shadow_dir"] == "1,1"


def test_the_library_refreshing_tags_does_not_open_the_panel_but_the_footer_button_does(ed):
    """show_tags (the Library's bulk Tags refreshes every open window with it) leaves the panel as the person had it; the footer's Tags opens it."""
    ed.props_toggle.setChecked(False)
    ed.side.setCurrentIndex(0)
    ed.show_tags()
    assert ed.side.isHidden() and ed.side.currentWidget() is not ed.info_tab
    ed.open_tags()
    assert not ed.side.isHidden() and ed.side.currentWidget() is ed.info_tab


def test_every_tool_says_what_its_properties_do(ed):
    """the "?" has a sentence for every tool (no tool shows the 'choose a tool' line once it is chosen)."""
    from editor import PROPS_HELP, TOOL_KEYS

    missing = [k for k, _l, _h in TOOL_KEYS if k not in PROPS_HELP]
    assert missing == [], missing


def test_apply_waits_for_a_setting_off_zero_for_the_color_effects(ed):
    """n5: brightness, contrast and saturation at 0 change nothing: their Apply is off until the setting is moved."""
    apply_btn, slider, _box = ed.effects_panel.rows["brightness"]
    assert not apply_btn.isEnabled()
    slider.setValue(20)
    assert apply_btn.isEnabled()
    slider.setValue(0)
    assert not apply_btn.isEnabled()


def test_the_size_sits_beside_the_zoom_on_one_line(ed):
    """Footer: the picture's size is on the same line as the zoom (not stacked above it)."""
    row = ed.zoom_menu_button.parentWidget().layout().itemAt(0).layout()  # (the zoom row is a nested row of the footer's view)
    widgets = [row.itemAt(k).widget() for k in range(row.count())]
    assert ed.size_label in widgets and ed.zoom_menu_button in widgets


def test_every_effect_row_shows_what_the_effect_does_and_perspective_and_watermark_open_their_settings(ed, monkeypatch):
    """each effect's row has its picture (the effect's own output on a sample); Perspective and Watermark are in the tab and open
    their settings dialogs."""
    from effectspanel import EFFECTS, preview_pixmap

    names = [n for _g, n, *_r in EFFECTS]
    assert "perspective" in names and "watermark" in names
    for _g, n, _label, _words, default, _lo, _hi, param in EFFECTS:
        assert not preview_pixmap(n, default, param).isNull(), n
    called = []
    monkeypatch.setattr(ed, "tilt", lambda: called.append("tilt"))
    monkeypatch.setattr(ed, "put_watermark", lambda: called.append("watermark"))
    ed.effects_panel.rows["perspective"][0].click()
    ed.effects_panel.rows["watermark"][0].click()
    assert called == ["tilt", "watermark"]


def _own(store_mod, tool="box"):
    return [(s["id"], s["name"], s["props"].get("color")) for s in store_mod.load_styles()["styles"].get(tool, [])]


def test_two_windows_a_stale_gallery_deletes_only_the_style_clicked(tmp_path, ed):
    """window B deletes one of three own styles while window A still shows the old list. A's click on the middle style and Delete
    removes that style (by its id), not the one that now sits at its old place."""
    import store
    import styles
    from document import Document
    from editor import Editor

    for n, c in enumerate(("#111111", "#222222", "#333333")):
        styles.add_style(store.load_styles(), {"name": f"S{n}", "tool": "box", "props": {"color": c, "width": 2}}) or None
    lib = store.load_styles()
    lib["styles"]["box"] = []
    for n, c in enumerate(("#111111", "#222222", "#333333")):
        styles.add_style(lib, {"name": f"S{n}", "tool": "box", "props": {"color": c, "width": 2}})
    store.save_styles(lib)
    ed.choose("box")
    ed._refresh_styles()  # (window A: its list is the three now)
    other = Editor(Document(noise_image(120, 90, seed=5)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    other.show()
    other.choose("box")
    other._refresh_styles()
    first = next(s for s in store.load_styles()["styles"]["box"] if s["name"] == "S0")
    other._choose_style(first["id"])
    other.delete_style()  # (window B removes S0)
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["S1", "S2"]
    middle = next(b for b in ed.style_gallery.buttons if b.toolTip() == "S1")  # (window A still lists S0, S1, S2)
    middle.click()
    ed.delete_style()
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["S2"]  # (only S1 went)
    other._dirty = False
    other.close()


def test_a_theme_pick_never_deletes_an_own_style_even_with_the_same_name_and_a_stale_window(tmp_path, ed):
    """the theme's "Box 1" is picked in a window whose list is stale; Delete says it belongs to the theme and removes nothing,
    and the person's own style saved meanwhile is still there."""
    import store
    import styles
    from document import Document
    from editor import Editor

    lib = store.load_styles()
    styles.add_theme(lib, styles.make_theme("Sunset", ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]))
    lib["active"] = "Sunset"
    store.save_styles(lib)
    ed.choose("box")
    ed._refresh_styles()
    theme_box = next(b for b in ed.style_gallery.buttons if b.toolTip() == "Box 1")
    other = Editor(Document(noise_image(120, 90, seed=6)), settings=dict(store.DEFAULT_SETTINGS, save_folder=str(tmp_path)))
    other.show()
    other.choose("box")
    lib = store.load_styles()
    styles.add_style(lib, {"name": "Mine", "tool": "box", "props": {"color": "#123456", "width": 2}})
    store.save_styles(lib)
    theme_box.click()
    ed.delete_style()
    assert "theme" in ed.status.currentMessage()
    assert "Mine" in [s["name"] for s in store.load_styles()["styles"]["box"]]
    other._dirty = False
    other.close()


def test_a_drop_down_choice_can_be_starred_moved_and_deleted(ed):
    """a style chosen in the drop-down (no gallery click) is the chosen one: star, move and delete act on it."""
    import store
    import styles

    lib = store.load_styles()
    styles.add_style(lib, {"name": "First", "tool": "box", "props": {"color": "#101010", "width": 2}})
    styles.add_style(lib, {"name": "Second", "tool": "box", "props": {"color": "#202020", "width": 2}})
    lib["active"] = ""
    store.save_styles(lib)
    ed.choose("box")
    ed._refresh_styles()
    ed.style_box.setCurrentIndex(ed.style_box.findText("Second"))  # (the list choice, as a person makes it)
    ed.star_style()
    assert any(f["name"] == "Second" for f in store.load_styles()["favorites"])
    ed.style_box.setCurrentIndex(ed.style_box.findText("\u2605 Second"))
    ed.move_style(-1)
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["Second", "First"]
    ed.delete_style()
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["First"]
    assert not any(f["name"] == "Second" for f in store.load_styles()["favorites"])  # (its favorite goes with it)


def test_a_moved_style_stays_the_one_chosen_and_marked(ed):
    """n7: after a move the same style is still chosen: it is the one marked in the gallery, and the next move moves it again."""
    import store
    import styles

    lib = store.load_styles()
    styles.add_style(lib, {"name": "Alpha", "tool": "box", "props": {"color": "#111111", "width": 2}})
    styles.add_style(lib, {"name": "Beta", "tool": "box", "props": {"color": "#222222", "width": 2}})
    lib["active"] = ""
    store.save_styles(lib)
    ed.choose("box")
    ed._refresh_styles()
    next(b for b in ed.style_gallery.buttons if b.toolTip() == "Beta").click()
    ed.move_style(-1)
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["Beta", "Alpha"]
    marked = [b.toolTip() for b in ed.style_gallery.buttons if b.isChecked()]
    assert marked == ["Beta"]
    ed.move_style(1)
    assert [s["name"] for s in store.load_styles()["styles"]["box"]] == ["Alpha", "Beta"]


def test_a_saved_again_style_keeps_its_star_with_its_new_look(ed):
    """saving a style again (same name) keeps its id: its star stays, and the favorite shows the look it has now."""
    import store
    import styles

    lib = store.load_styles()
    styles.add_style(lib, {"name": "Box X", "tool": "box", "props": {"color": "#111111", "width": 2}})
    styles.toggle_favorite(lib, styles.own_style(lib, "box", styles.own_style(lib, "box", lib["styles"]["box"][0]["id"])["id"]))
    store.save_styles(lib)
    lib = store.load_styles()
    styles.add_style(lib, {"name": "Box X", "tool": "box", "props": {"color": "#abcdef", "width": 2}})
    store.save_styles(lib)
    lib = store.load_styles()
    fav = next(f for f in lib["favorites"] if f["name"] == "Box X")
    assert fav["props"]["color"] == "#abcdef" and fav["id"] == lib["styles"]["box"][0]["id"]


def test_the_style_row_is_two_symbols_and_the_moves_and_delete_are_in_the_picture_menu(ed):
    """m7: the row has save and star as symbols (not five gray words); Themes is behind the Theme box's Manage; up, down and delete are
    in the right-click menu of a picture."""
    assert set(ed.style_buttons) == {"save", "star"} and all(b.text() == "" and not b.icon().isNull() for b in ed.style_buttons.values())
    assert not any(b.text() == "Themes…" for b in ed.findChildren(QPushButton))
    assert any(b.text() == "Manage…" for b in ed.findChildren(QToolButton))
    assert [a.text() for a in ed._build_style_menu().actions() if a.text()] == ["Star it", "Move up", "Move down", "Delete"]


def test_the_panel_order_is_style_presets_then_tool_properties_then_color(ed):
    """m8: the Styles band comes first, then the styles, then the tool options band, then the color."""
    col = ed.prop_col
    items = [col.itemAt(k).widget() for k in range(col.count()) if col.itemAt(k).widget() is not None]
    head = ed.props_title.parentWidget()  # (the tool options band, with its help button)
    styles_section = ed.prop_sections["styles"]
    color_section = ed.prop_sections["colour"]
    assert items.index(styles_section) < items.index(head) < items.index(color_section)
    assert items.index(ed.show_all_props) < items.index(color_section)


def test_the_color_beyond_the_presets_is_one_drop_down_with_hex_eyedropper_and_chooser(ed):
    """m9 (part): the hex entry, the eyedropper and the color chooser are one drop-down ("More colors"), not three loose buttons."""
    from PySide6.QtWidgets import QMenu

    assert ed.color_tile.clicked is not None  # (the tile is the control: its drop-down is the popup)
    texts = [b.text() for b in ed.color_popup.findChildren(QPushButton) if b.text()]
    assert texts[:2] == ["Eyedropper: take a color from the picture", "Choose any color\u2026"]
    assert ed.hex_box in ed.color_popup.findChildren(type(ed.hex_box))


def test_the_line_pictures_are_one_row_and_the_ends_show_only_for_lines_and_arrows(ed):
    """m10: the start, the line and the end pictures are one row (start, line, end); the two ends show for arrows and lines only."""
    row = ed.dash.parentWidget()
    assert ed.end_wraps["start"].parentWidget() is row and ed.end_wraps["end"].parentWidget() is row
    ed.choose("arrow")
    ed._show_props_for("arrow")
    assert not ed.end_wraps["start"].isHidden() and not ed.end_wraps["end"].isHidden()
    ed._show_props_for("box")
    assert ed.end_wraps["start"].isHidden() and ed.end_wraps["end"].isHidden()


def test_the_presets_are_in_the_color_tiles_drop_down_with_the_eyedropper(ed):
    """m9: the color presets are a row inside the color tile's drop-down (not loose in the panel), with the eyedropper and the chooser."""
    menu = ed.color_popup
    assert ed.palette_buttons and all(menu.isAncestorOf(b) for b in ed.palette_buttons)
    assert not any(ed.prop_sections["colour"].parent().isAncestorOf(b) and not menu.isAncestorOf(b) for b in ed.palette_buttons)


def test_the_gallery_fits_the_properties_panel_with_the_arrow_tool(ed):
    """Style presets: with the arrow tool chosen the gallery is no wider than the Properties panel (no swatch is cut off on the right).
    The look is set to the default first: the width depends on the font, and another test may have left a different look."""
    import app as appmod

    appmod.apply_look(1)
    ed.choose("arrow")
    ed._refresh_styles()
    ed.resize(1454, 806)
    ed.show()
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    assert ed.style_gallery.width() <= ed.side.width()


def test_the_color_drop_down_is_not_painted_in_the_color_in_use(ed):
    """The color's style rule is for the tile only (an objectName selector): the drop-down under it has no rule of its own and no second arrow."""
    ed.use_custom_color("#123456")
    rule = ed.color_tile.styleSheet()
    assert rule.lstrip().startswith("QToolButton#colorTile") and "QToolButton#colorTile::menu-indicator" in rule
    assert ed.color_popup.styleSheet() == ""


def test_the_persons_own_colors_are_in_the_drop_down(ed):
    """a color the person chose is reachable again: the "Your colors" row is inside the color's drop-down."""
    ed.use_custom_color("#123456")
    menu = ed.color_popup
    assert menu.isAncestorOf(ed.color_popup.mine)
    assert any(w.text() == "Your colors" for w in menu.findChildren(QLabel))
    assert any(b.toolTip() == "#123456" for b in ed.color_popup.mine.buttons)


def test_a_preset_click_takes_the_color_and_closes_the_drop_down(ed):
    """a click on a preset in the color's drop-down sets the color and closes the drop-down."""
    from PySide6.QtTest import QTest

    menu = ed.color_popup
    menu.show()
    QApplication.processEvents()
    target = ed.palette_buttons[2]
    QTest.mouseClick(target, Qt.LeftButton)
    QApplication.processEvents()
    assert ed.canvas.color == target.styleSheet().split("background:")[1].split(";")[0]
    assert not menu.isVisible()


def test_the_own_colors_heading_is_hidden_until_there_is_a_color(ed):
    """with no color the person has kept, the "Your colors" heading is not shown; after one is kept it is."""
    ed.settings["custom_colors"] = []
    ed._show_custom()
    assert ed.color_popup.mine.isHidden() and ed.color_popup.mine_label.isHidden()
    ed.use_custom_color("#123456")
    assert not ed.color_popup.mine.isHidden() and not ed.color_popup.mine_label.isHidden()


def test_a_bad_hex_in_the_drop_down_says_so_under_the_box_and_goes_when_typed_again(ed):
    """The hex message is a label in the drop-down (not a tooltip window): shown for a bad entry, hidden as the person types."""
    ed.hex_box.setText("zz")
    ed._hex_entered()
    assert not ed.color_popup.hex_note.isHidden()
    assert "six digits" in ed.color_popup.hex_note.text()
    ed.hex_box.textEdited.emit("zzz")
    assert ed.color_popup.hex_note.isHidden()


def test_the_title_box_follows_a_title_that_a_change_rewrites(ed):
    """when a change rewrites the title (the step words of a removed place), the Title box shows the new title, so typing does not write the old one back."""
    ed.canvas.doc.title = "Click in the old bank page"
    ed._changed()
    assert ed.title.text() == "Click in the old bank page"
    ed.canvas.doc.title = "Click in the Sign in button"  # (what the document does when the place of a word is cut away)
    ed._changed()
    assert ed.title.text() == "Click in the Sign in button"


def test_the_properties_page_fits_its_panel_for_every_tool_at_the_default_and_the_minimum_size(ed):
    """The panel shows every control whole (it scrolls up and down; nothing is cut off on the right) for each tool, at the default size and at
    the smallest size the editor takes. The look is the default one: the widths depend on the font."""
    import app as appmod
    from editor import MAIN_TOOLS

    appmod.apply_look(1)
    scroll = ed.side.widget(0)
    for size in ((1240, 800), None):
        ed.resize(1240, 800) if size else ed.resize(ed.minimumSizeHint())
        ed.show()
        QApplication.processEvents()
        for tool in MAIN_TOOLS:
            ed.choose(tool)
            ed._refresh_styles()
            QApplication.processEvents()
            page = scroll.widget()
            assert page.minimumSizeHint().width() <= scroll.viewport().width(), (tool, size, page.minimumSizeHint().width(), scroll.viewport().width())


def test_the_color_swatches_are_one_focus_stop_with_arrows_wrapping_and_enter_or_space_to_take_one(ed):
    """The swatch row is one focus stop (its swatches are not Tab stops), the arrows move between swatches and wrap at the row's ends,
    Enter or Space takes the color, Tab is not the row's, and each swatch's screen-reader name is its color."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    popup = ed.color_popup
    popup.show_below(QPoint(10, 10))
    QApplication.processEvents()
    row = popup.presets
    assert row.focusPolicy() == Qt.StrongFocus
    assert all(b.focusPolicy() == Qt.NoFocus for b in row.buttons)
    assert row.accessibleName() == "Presets" and row.buttons[0].accessibleName() == row.colors[0].upper()
    row.setFocus()
    QApplication.processEvents()
    n = len(row.colors)
    assert n >= 2
    row.index = n - 1
    QTest.keyClick(row, Qt.Key_Right)
    assert row.index == 0  # wraps at the end
    QTest.keyClick(row, Qt.Key_Left)
    assert row.index == n - 1  # and at the start
    row.index = 0
    QTest.keyClick(row, Qt.Key_Right)
    assert row.index == 1
    QTest.keyClick(row, Qt.Key_Tab)
    assert row.index == 1  # Tab is the window's: the row does not take it
    chosen = row.colors[row.index]
    QTest.keyClick(row, Qt.Key_Return)
    assert ed.canvas.color.lower() == chosen.lower()
    row.index = 2
    QTest.keyClick(row, Qt.Key_Space)
    assert ed.canvas.color.lower() == row.colors[2].lower()
