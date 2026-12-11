"""Where features built apart meet: every default key is its own, every way is in every list that must know it, and no module calls something another feature removed."""
import ast
import glob
import os
import re

import app as appmod
import capturewindow as cw
import hotkeys
import presets
import store

ROOT = os.path.dirname(os.path.dirname(__file__))


def test_every_default_key_and_every_fallback_key_is_its_own_and_a_fallback_is_never_another_ways_default():
    defaults = store.DEFAULT_SETTINGS["hotkeys"]
    names = list(defaults)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert not hotkeys.same(defaults[a], defaults[b]), (a, b, defaults[a])
    fallbacks = store.FALLBACK_HOTKEYS
    fnames = list(fallbacks)
    for i, a in enumerate(fnames):
        for b in fnames[i + 1:]:
            assert not hotkeys.same(fallbacks[a], fallbacks[b]), (a, b, fallbacks[a])
    for f, spec in fallbacks.items():
        assert not any(hotkeys.same(spec, d) for d in defaults.values()), (f, spec)
        hotkeys.parse(spec)
    for n, spec in defaults.items():
        hotkeys.parse(spec)


def test_every_action_has_a_default_key_and_a_fallback_and_every_key_belongs_to_an_action():
    actions = {name for name, _ in appmod.ACTIONS}
    assert actions == set(store.DEFAULT_SETTINGS["hotkeys"]), actions ^ set(store.DEFAULT_SETTINGS["hotkeys"])
    assert set(store.FALLBACK_HOTKEYS) <= actions and actions - set(store.FALLBACK_HOTKEYS) <= {"repeat"} | set(), actions - set(store.FALLBACK_HOTKEYS)


def test_every_way_the_launchers_offer_is_an_action_with_a_label_and_a_capture_window_entry():
    actions = {name for name, _ in appmod.ACTIONS}
    for mode in store.IMAGE_LAUNCH + store.VIDEO_LAUNCH:
        assert mode in actions and mode in cw.WAY_LABELS and mode in cw.CAPS, mode
    for mode in cw.WAY_LABELS:
        assert mode in cw.CAPS and mode in actions, mode
    for mode, _ in presets.MODES:
        assert mode in actions, mode
    assert set(appmod.SCROLL_MODES) <= actions and set(appmod.SHAPE_MODES) <= actions and set(appmod.RECORD_MODES) <= actions


def test_no_module_calls_a_controller_method_that_does_not_exist():
    tree = ast.parse(open(os.path.join(ROOT, "app.py"), encoding="utf-8").read())
    ctl = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Controller")
    have = {n.name for n in ctl.body if isinstance(n, ast.FunctionDef)}
    for n in ctl.body:
        if isinstance(n, ast.Assign):
            have |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    for n in ast.walk(ctl):
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and isinstance(n.value, ast.Name) and n.value.id == "self":
            have.add(n.attr)
    missing = []
    for path in glob.glob(os.path.join(ROOT, "*.py")):
        for n in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
            if isinstance(n, ast.Attribute) and not n.attr.startswith("__"):
                v = n.value
                if (isinstance(v, ast.Name) and v.id in ("ctl", "controller")) or (isinstance(v, ast.Attribute) and v.attr in ("ctl", "controller")):
                    if n.attr not in have:
                        missing.append((os.path.basename(path), n.lineno, n.attr))
    assert missing == []


def test_no_module_uses_a_name_that_is_not_defined_or_imported():
    import builtins
    import symtable

    bad = []
    for path in sorted(glob.glob(os.path.join(ROOT, "*.py"))):
        src = open(path, encoding="utf-8").read()
        top = symtable.symtable(src, path, "exec")
        names = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}

        def walk(t):
            for s in t.get_symbols():
                if t.get_type() != "module" and s.is_global() and s.is_referenced() and s.get_name() not in names and not hasattr(builtins, s.get_name()) \
                        and s.get_name() not in ("__file__", "__name__", "__class__"):
                    bad.append((os.path.basename(path), t.get_name(), s.get_name()))
            for c in t.get_children():
                walk(c)

        walk(top)
    assert bad == []


def test_the_part_of_a_window_is_remembered_in_one_shape_everywhere():
    """`inside` is (x, y, width, height, window width, window height): every place that reads it goes through capture.part_of_window."""
    unpack = re.compile(r"=\s*(last|target|self\.target)(\.get\(|\[)\s*[\"']inside[\"']")
    for path in glob.glob(os.path.join(ROOT, "*.py")):
        for i, line in enumerate(open(path, encoding="utf-8"), 1):
            assert not unpack.search(line) or "part_of_window" in line, (os.path.basename(path), i, line.strip())
