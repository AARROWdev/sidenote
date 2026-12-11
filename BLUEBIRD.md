# Bluebird

Bluebird is the look of Sidenote's friendly windows: big targets, soft corners, one clear thing to press. `bluebird_style.py` is the reusable standard, built the way `suite_style.py` is for the Native look. The Native look is unchanged; a window opts in with one call, `bluebird_style.apply(window)`, and everything inside it (including the lists its dropdowns open) turns Bluebird. Nothing else in the program is touched.

Since the look (Settings > Look, `skin.py`) the capture window wears the dusk colors: `bluebird_style.set_palette(palette_from_theme(theme))` swaps the seven colors for the chosen preset's (blue = the button color, navy = the letters, sky = the glass of the rail and footer, orange = the accent of the big button, teal = the good color, gray = the line) and `apply(window)` restyles. The shapes, sizes and places do not change. With no palette set, the seven colors below are exactly what the standard says (the tests hold both).

## Colors (these seven and nothing else)

| Name | Hex | Used for |
|---|---|---|
| Blue | `#2F7DE1` | main buttons, the header |
| Navy | `#1B3A6B` | text, the active tab |
| Sky | `#E8F1FC` | panels (the rail, the footer) |
| Orange | `#FF7A3D` | the ONE big action button, nothing else |
| Teal | `#1FB5A5` | a toggle that is on |
| Gray | `#C9D2DE` | borders, a toggle that is off |
| White | `#FFFFFF` | the background |

Contrast (tested in `tests/test_bluebird_style.py`): navy on white 11.3, navy on sky 9.9, navy on orange 4.3 (the action button's letters are 20 px bold, large text needs 3), white on blue 4.1 (the header is 19 px bold, which counts as large text and needs 3; the 14 px bold letters of a blue button are below the 4.5 that small text needs, a **known limit** of the agreed blue: their hover and pressed shades `#2468C8` and `#1D57AB` are darker and pass 4.5). White on orange would be 2.6, so the action button's letters are navy. **Known limit:** gray on white is 1.5, below the 3 that the outline of a control should have; the dropdowns therefore carry a navy arrow, a toggle shows its state by the knob's side as well as by color, and a focused control gets a blue or navy ring.

## Shape

- Big rounded targets: corners of 8 to 12 px (`RADIUS` = 10), nothing pressed or chosen is lower than 44 px (`TARGET`).
- A left rail of big tabs with an icon above each name (`RailTab`). The chosen tab is white with a blue bar on its left.
- Labeled dropdowns: the name above the control (`field(label, widget)`), the control as wide as its column.
- Pill toggles (`Toggle`): teal when on, gray when off, a white knob. Space flips one; a screen reader reads its name.
- ONE big round orange action button with its hotkey printed under it (`ActionBlock`). A window has one, never two.
- A footer (sky) for the quiet things: presets on the left, opening the captures on the right (buttons with `objectName` `bbQuiet`).
- Icons are drawn in navy from simple shapes (`icon`, `icon_pixmap`; names in `ICONS`) at the screen's pixel ratio, so they are sharp at 150% and 200%: no picture files. The dropdown arrow is painted by `Combo` for the same reason (a stylesheet can only point at a file, and a path with an apostrophe or an accent in it breaks the whole sheet).
- A control that does not apply is dimmed: its switch or box fades and its words turn to a half-strength navy (`NAVY_FADED`, a shade of navy, not an eighth color).
- Keyboard: Space and Return press a button or flip a toggle (`Button`, `Toggle`); Up and Down choose the next tab on the rail (`RailTab`: a rail is one Tab stop); Down, F4, Return, the Menu key and Shift+F10 open a list (`MenuButton`).
- Keyboard: every control has a blue focus ring (the action button a thick navy one).

## Words

Friendly and plain: what a thing does, not what the program calls it inside. “Copy to clipboard”, “Wait before capturing”, “Open captures”. No jargon, no shouting, except the action button's single word.

## Using it

```python
import bluebird_style as bb
bb.apply(window)                      # the window and all it holds
tab = bb.RailTab("Image", "image")    # big tab with an icon
tog = bb.Toggle("Copy to clipboard")  # pill switch
act = bb.ActionBlock("CAPTURE")       # round orange button; act.set_hotkey("PrintScreen")
box = bb.field("Selection", combo)    # a labeled dropdown
```

Object names the stylesheet knows: `bbWindow` (set by `apply`), `bbHeader`, `bbRail`, `bbPanel`, `bbFooter`, `bbFieldLabel`, `bbHint`, `bbQuiet`, `bbAction`.
