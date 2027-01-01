"""The browser page's modules (web/js): every name a module imports exists in the module it comes from and is
used, and each module only imports modules that exist. The browser test can't reach every corner of the page,
so these are checked by reading the files."""

import os
import re

WEB_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "js")
IMPORT = re.compile(r'^import \{ ([^}]*) \} from "([^"]+)";', re.M)
EXPORT = re.compile(r"^export (?:async )?(?:function|const|class) ([\w$]+).*$", re.M)


def modules():
    for root, _, files in os.walk(WEB_JS):
        for f in files:
            if f.endswith(".js"):
                yield os.path.join(root, f)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def exports(path):
    out = set()
    for m in EXPORT.finditer(read(path)):
        out.add(m.group(1))
        if m.group(0).startswith("export const"):
            out.update(re.findall(r"[\])}\d\"], ([\w$]+) = ", m.group(0)))
    return out


def test_imports_exist_and_are_used():
    problems = []
    for path in modules():
        text = read(path)
        rest = IMPORT.sub("", text)
        for m in IMPORT.finditer(text):
            target = os.path.normpath(os.path.join(os.path.dirname(path), m.group(2)))
            rel = os.path.relpath(path, WEB_JS)
            if not os.path.isfile(target):
                problems.append(f"{rel}: imports a missing module {m.group(2)}")
                continue
            have = exports(target)
            for part in m.group(1).split(","):
                name, _, alias = part.strip().partition(" as ")
                if name not in have:
                    problems.append(f"{rel}: {name} isn't exported by {m.group(2)}")
                if not re.search(r"(?<![\w$.])" + re.escape(alias or name) + r"(?![\w$])", rest):
                    problems.append(f"{rel}: {alias or name} is imported but not used")
    assert not problems, "\n".join(problems)


def test_every_setup_is_called():
    main = read(os.path.join(WEB_JS, "main.js"))
    for path in modules():
        if "export function setup()" in read(path):
            rel = "./" + os.path.relpath(path, WEB_JS).replace(os.sep, "/")
            assert f'from "{rel}"' in main and re.search(
                r"import \{ setup as (\w+) \} from \"" + re.escape(rel), main
            ), rel


BOX = re.compile(r'registerBox\(\{\s*id: "([\w-]+)",(?: tab: "(\w+)",)? order: (\d+)(?:, inside: "([\w-]+)")?')


def boxes():
    out = []
    for path in modules():
        for m in BOX.finditer(read(path)):
            out.append((m.group(1), int(m.group(3)), m.group(4), os.path.relpath(path, WEB_JS), m.group(2)))
    return out


def test_edit_panel_boxes_are_registered():
    """Each box of the Edit panel lives in its own feature's module and registers itself (edit/boxes.js);
    panel.js only draws the frame (top, list of edits, last save) and asks the registry for the boxes."""
    panel = read(os.path.join(WEB_JS, "edit", "panel.js"))
    assert "../features/" not in panel, "panel.js should not import feature modules"
    found = boxes()
    ids = [b[0] for b in found]
    assert len(ids) >= 18, found
    assert len(ids) == len(set(ids)), "a box id is used twice"
    for inside in {b[2] for b in found if b[2]}:
        assert inside in ids, f"no box called {inside} to put boxes inside"
    for b in found:
        assert bool(b[2]) != bool(b[4]), f"{b[0]}: a box is either on a tab or inside another box"
        assert b[4] in (None, "borders", "state", "provinces", "sea", "towns", "roads", "edits"), f"{b[0]}: no tab called {b[4]}"
    places = [(b[2] or b[4], b[1]) for b in found]
    assert len(places) == len(set(places)), "two boxes share an order number in the same place"


def test_every_pick_has_a_handler():
    """A Pick button sets S.editPick to a name; the click on the map goes to the handler registered under
    that name (edit/picks.js). edit.js no longer tests the names one by one."""
    edit = read(os.path.join(WEB_JS, "edit", "edit.js"))
    assert "S.editPick ===" not in edit and "S.editPick.startsWith" not in edit
    names, handled = set(), set()
    for path in modules():
        text = read(path)
        names.update(re.findall(r'S\.editPick = "(\w+)"', text))
        names.update(re.findall(r'pick\("(\w+)", "', text))  # the strait box's own pick helper
        names.update(re.findall(r'startPick\("(\w+)"', text))  # edit/picks.js
        for m in re.finditer(r"registerPick\((\[[^\]]*\]|\"\w+\")", text):
            handled.update(re.findall(r'"(\w+)"', m.group(1)))
    names.discard("lineB")  # set by the lineA pick itself
    assert names, "no picks found"
    assert names <= handled, f"picks without a handler: {sorted(names - handled)}"


def test_shared_helpers_written_once():
    """Helpers that were written out in several modules now live in one place: NONE (no province on a pixel),
    pIndex and pCount in core/mapdata.js, mapPoint (screen to map) in core/canvas.js."""
    once = {
        "65535": "core/mapdata.js",
        "ev.clientX - r.left - view.ox": "core/canvas.js",
        "S.pCount = new": "core/mapdata.js",
        "provinces.indexOf(": "core/mapdata.js",
    }
    problems = []
    for path in modules():
        rel = os.path.relpath(path, WEB_JS).replace(os.sep, "/")
        code = re.sub(r"//.*", "", read(path))
        for text, home in once.items():
            if text in code and rel != home:
                problems.append(f"{rel}: {text} (use the helper in {home})")
    assert not problems, "\n".join(problems)


def test_answers_are_read_through_api_js():
    """Every answer the page reads goes through core/api.js, which checks r.ok: an error answer becomes an
    error with the server's own message, instead of being used as if it were the data asked for."""
    raw = re.compile(r"\.then\(\(r\) => r\.(json|blob|text|arrayBuffer)\(\)\)")
    problems = []
    for path in modules():
        rel = os.path.relpath(path, WEB_JS).replace(os.sep, "/")
        if rel != "core/api.js":
            problems += [f"{rel}: r.{m.group(1)}() without an r.ok check" for m in raw.finditer(read(path))]
    assert not problems, "\n".join(problems)
