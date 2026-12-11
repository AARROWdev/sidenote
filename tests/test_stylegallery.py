"""The Style presets gallery: a picture for each saved style of the tool in hand, drawn from the style's own properties; a click applies it."""
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMessageBox

import stylegallery
from stylegallery import StyleGallery, preview


def _ink_pixels(pm, rgb):
    img = pm.toImage()
    hits = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 100 and abs(c.red() - rgb.red()) < 40 and abs(c.green() - rgb.green()) < 40 and abs(c.blue() - rgb.blue()) < 40:
                hits += 1
    return hits


def test_a_picture_is_drawn_in_the_color_of_its_style_for_every_tool(qapp):
    red = QColor("#ff0000")
    for tool in ("arrow", "line", "box", "ellipse", "rounded", "pen", "text", "pin"):
        pm = preview(tool, {"color": "#ff0000", "width": 4, "opacity": 1.0}, QSize(64, 46), 1.0)
        assert pm.width() == 64 and _ink_pixels(pm, red) > 20, tool
    hl = preview("highlight", {"color": "#ff0000", "opacity": 1.0}, QSize(64, 46), 1.0).toImage()  # (a highlight is see-through: pink on the paper)
    pinkish = sum(1 for y in range(hl.height()) for x in range(hl.width()) if hl.pixelColor(x, y).red() > 200 and hl.pixelColor(x, y).green() < 170)
    assert pinkish > 40


def test_a_dashed_style_draws_less_ink_than_a_solid_one(qapp):
    solid = _ink_pixels(preview("line", {"color": "#00ff00", "width": 4, "dash": "solid"}), QColor("#00ff00"))
    dashed = _ink_pixels(preview("line", {"color": "#00ff00", "width": 4, "dash": "dash"}), QColor("#00ff00"))
    assert 0 < dashed < solid


def test_the_gallery_shows_one_picture_per_style_and_a_click_gives_that_style(qapp):
    g = StyleGallery()
    styles = [{"name": "Red arrow", "props": {"color": "#ff0000"}}, {"name": "Blue arrow", "props": {"color": "#0000ff"}}]
    g.set_styles(styles, "arrow", starred=[False, True], current=0)
    assert len(g.buttons) == 2 and g.buttons[0].isChecked() and g.empty.isHidden()
    assert g.buttons[1].toolTip() == "\u2605 Blue arrow"
    got = []
    g.chosen.connect(got.append)
    g.buttons[1].click()
    assert got == [styles[1]]


def test_a_tool_without_styles_says_so(qapp):
    g = StyleGallery()
    g.set_styles([], "")
    assert g.buttons == [] and not g.empty.isHidden() and g.grid_host.isHidden()


def test_the_style_in_use_is_marked_in_the_gallery(qapp):
    """m2: the picture of the style in use is the one that is marked (checked), and only that one."""
    g = StyleGallery()
    g.set_styles([{"name": "A", "props": {}}, {"name": "B", "props": {}}, {"name": "C", "props": {}}], "box", current=1)
    assert [b.isChecked() for b in g.buttons] == [False, True, False]


def test_the_pictures_show_a_shadow_a_text_background_and_a_blur_strength(qapp):
    """m3: the pictures differ where the styles differ: a shadow, a text background, and how strong a blur is."""
    plain = preview("box", {"color": "#ff0000", "width": 4}).toImage()
    shaded = preview("box", {"color": "#ff0000", "width": 4, "shadow": True}).toImage()
    assert shaded != plain  # (the shadow is a dark copy under the box: the picture changes)
    bg = preview("text", {"color": "#1b3a6b", "bg": True}).toImage()
    nobg = preview("text", {"color": "#1b3a6b", "bg": False}).toImage()
    assert bg != nobg
    soft = preview("blur", {"amount": 6}).toImage()
    strong = preview("blur", {"amount": 36}).toImage()
    assert soft != strong


def test_the_shadow_grid_is_a_compact_square_and_its_middle_is_a_glyph_the_font_has(qapp):
    """the 3 x 3 grid is compact (not spread over the panel) and its middle "no shadow" is a cross, not a dot the font lacks."""
    from stylegallery import ShadowGrid

    g = ShadowGrid()
    assert g.cells[(-1, -1)].width() == 18 and g.cells[(0, 0)].text() == "\u00d7"
    assert g.cells[(0, 0)].text() != "\u25cf"


def test_a_text_box_tile_is_solid_in_its_color_with_contrasting_letters(qapp):
    """the tile of a text box is the solid box the mark draws (in its color), not a pale tint."""
    img = preview("text", {"color": "#111111", "bg": True, "bold": True}).toImage()
    inside = img.pixelColor(10, img.height() // 2)  # (inside the box, left of the letters)
    assert inside.red() < 40 and inside.green() < 40 and inside.blue() < 40  # (a dark box: the solid color)
    light = preview("text", {"color": "#ffd23f", "bg": True}).toImage()
    edge = light.pixelColor(10, light.height() // 2)
    assert edge.red() > 200 and edge.green() > 180 and edge.blue() < 120  # (a yellow box)


def test_the_middle_cross_of_the_shadow_grid_is_drawn_not_clipped(qapp):
    """the "no shadow" cell shows a cross in its drawn pixels (the test looks at the pixels, not at the text)."""
    from stylegallery import ShadowGrid

    g = ShadowGrid()
    g.resize(120, 120)
    g.show()
    qapp.processEvents()
    cell = g.cells[(0, 0)]
    cell.setChecked(False)
    img = cell.grab().toImage()
    colors = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y).name()
            colors[c] = colors.get(c, 0) + 1
    base = max(colors, key=colors.get)
    ink = sum(n for c, n in colors.items() if c != base)
    assert ink >= 12, (ink, colors)  # (a cross is more than a few pixels: it is drawn in the cell)
    assert cell.width() == 18 and cell.text() == "\u00d7"


def test_four_swatch_columns_fit_the_panel_and_have_no_frame(qapp):
    """Style presets: four columns of swatches fit the 262 px panel width (none is cut off), and a swatch has no frame of its own."""
    g = StyleGallery()
    g.set_styles([{"name": f"S{n}", "props": {}} for n in range(8)], "box")
    widest = max(b.width() for b in g.buttons)
    gap = g.grid.horizontalSpacing() if g.grid.horizontalSpacing() >= 0 else 1
    assert 4 * widest + 3 * gap <= 262
    assert "border:none" in g.buttons[0].styleSheet()


def test_a_picture_has_no_card_behind_it_so_it_sits_on_the_panel(qapp):
    """Swatches have no white paper card: the corner of a picture is see-through, the panel."""
    img = preview("arrow", {"color": "#ff0000", "width": 4}, QSize(52, 38), 1.0).toImage()
    assert img.pixelColor(1, 1).alpha() == 0 and img.pixelColor(img.width() - 2, 1).alpha() == 0


def test_a_dark_ink_has_a_light_ring_so_it_can_be_seen_on_the_dark_panel(qapp):
    """a black or navy swatch is drawn with a light ring round it, so the dark ink shows on the dark panel."""
    img = preview("arrow", {"color": "#000000", "width": 4}, QSize(52, 38), 1.0).toImage()
    light = sum(1 for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 200 and img.pixelColor(x, y).red() > 200)
    assert light > 10


def test_a_soft_and_a_strong_highlight_are_different_pictures(qapp):
    """a highlight's picture follows its opacity, so the soft and the strong yellow are not look-alike tiles."""
    def top_alpha(opacity):
        img = preview("highlight", {"color": "#ffd23f", "opacity": opacity}, QSize(52, 38), 1.0).toImage()
        return max(img.pixelColor(x, y).alpha() for y in range(img.height()) for x in range(img.width()))
    assert top_alpha(0.5) < top_alpha(0.8)


def test_a_highlight_picture_is_drawn_at_the_render_proportion(qapp):
    """a highlight's picture uses the render's rule (95/255 of its opacity, scaled 1.6 for the panel), so a full highlight is not a solid bar."""
    img = preview("highlight", {"color": "#ffd23f", "opacity": 1.0}, QSize(52, 38), 1.0).toImage()
    top = max(img.pixelColor(x, y).alpha() for y in range(img.height()) for x in range(img.width()))
    assert 130 <= top <= 165


def test_the_ring_is_only_for_dark_solid_marks(qapp):
    """a dotted dark line and a blur tile get no white ring (only a dark solid mark does)."""
    def light(pm):
        img = pm.toImage()
        return sum(1 for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 200 and img.pixelColor(x, y).red() > 200)
    assert light(preview("line", {"color": "#000080", "width": 4, "dash": "dot"}, QSize(52, 38), 1.0)) == 0
    assert light(preview("blur", {"amount": 20}, QSize(52, 38), 1.0)) == 0
    assert light(preview("arrow", {"color": "#000000", "width": 4}, QSize(52, 38), 1.0)) > 10
