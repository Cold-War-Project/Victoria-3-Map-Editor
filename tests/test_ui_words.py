"""Button words (docs/ui-plan.md, section 5): one word per meaning, checked in one place. Every button label in
the page's code (web/js, web/viewer.html) and the Fix buttons the engine sends is listed, and the test fails
on a word the plan replaced. The page also uses the app's own dialog, never the browser's confirm, prompt or
alert (section 7)."""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")

# the words the plan replaced (the "Replaces" column), and what they became
OLD = {
    "Apply": "verb + what, e.g. Move them, Save the names",
    "Make it": "verb + what, e.g. Make the canal",
    "Do it": "verb + what, e.g. Fix it",
    "Use this route": "Save the route",
    "Merge them": "Merge",
    "Pick": "Pick on map",
    "Pick a country": "Pick on map",
    "Clear the line": "Cancel",
    "Stop box": "Cancel (in the banner on the map)",
    "Stop lasso": "Cancel (in the banner on the map)",
    "Start again": "Clear, or say what it does (Try again, Plan again)",
    "Put back": "Clear changes",
    "Throw all away": "Throw away all…",
    "Take off": "Remove",
    "Remove these names": "Remove…",
    "Delete": "Remove",
    "Fix it for me": "Fix it",
    "Clear selection": "Clear",
}
OLD_START = ("Apply ", "Delete ", "Fix it for me")

BUTTON = re.compile(r"<button\b[^>]*>(.*?)</button>", re.S)
LITERAL = re.compile(r'"([^"$`<>{}]*)"')


def sources():
    for root, _, files in os.walk(os.path.join(WEB, "js")):
        for f in files:
            if f.endswith(".js"):
                yield os.path.join(root, f)
    yield os.path.join(WEB, "viewer.html")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def labels_in(text):
    """Every label a <button> can show: its plain text, and the quoted words inside its ${...} parts (the two
    sides of a ternary)."""
    out = []
    for m in BUTTON.finditer(text):
        inner = m.group(1)
        exprs = re.findall(r"\$\{(.*?)\}", inner, re.S)
        plain = re.sub(r"\$\{.*?\}", " ", inner, flags=re.S)
        plain = re.sub(r"<[^>]+>", " ", plain)
        plain = " ".join(plain.split())
        if plain:
            out.append(plain)
        for e in exprs:
            out += [w.strip() for w in LITERAL.findall(e) if w.strip()]
    return out


def all_labels():
    found = []
    for path in sources():
        rel = os.path.relpath(path, ROOT)
        text = read(path)
        found += [(rel, x) for x in labels_in(text)]
        # labels given as data (Fix buttons on problems)
        found += [(rel, x) for x in re.findall(r'\blabel: "([^"]+)"', text)]
    for f in os.listdir(os.path.join(ROOT, "engine")):
        if f.endswith(".py"):
            text = read(os.path.join(ROOT, "engine", f))
            found += [(f"engine/{f}", x) for x in re.findall(r'"label": "(Fix[^"]*)"', text)]
    return found


def test_button_words():
    found = all_labels()
    assert len(found) > 150, "the label finder found too few buttons"
    words = {x for _, x in found}
    for new in ("Pick on map", "Throw away all…", "Review and save…", "Cancel", "Fix it"):
        assert new in words, f"no button says {new!r}"
    bad = []
    for rel, x in found:
        w = x.rstrip("…").strip()
        if w in OLD or x.startswith(OLD_START):
            bad.append(f"{rel}: {x!r} (use {OLD.get(w, 'a verb and what it does')})")
    assert not bad, "old button words:\n" + "\n".join(sorted(set(bad)))


def test_no_browser_popups():
    bad = []
    for path in sources():
        code = re.sub(r"//.*", "", read(path))
        for m in re.finditer(r"(?<![\w.$])(confirm|prompt|alert)\(", code):
            bad.append(f"{os.path.relpath(path, ROOT)}: {m.group(1)}(")
    assert not bad, "browser pop-ups (use app/dialog.js):\n" + "\n".join(bad)


def test_inputs_have_labels():
    """Every text box, number box, list and slider has a name a screen reader can read out (docs/ui-plan.md,
    section 8): a <label for=...>, a <label> around it, or aria-label. A placeholder alone isn't one."""
    tag = re.compile(r"<(input|select|textarea)\b([^>]*)>", re.S)
    bad = []
    for path in sources():
        text = open(path, encoding="utf-8").read()
        fors = set(re.findall(r'<label[^>]*\bfor="([^"]+)"', text))
        for m in tag.finditer(text):
            attrs = m.group(2)
            if re.search(r'type="(hidden|radio|checkbox|button|submit)"', attrs) and "<label" in text[max(0, m.start() - 200):m.start()]:
                continue
            if "aria-label" in attrs or "aria-labelledby" in attrs:
                continue
            idm = re.search(r'\bid="([^"]+)"', attrs)
            if idm and idm.group(1) in fors:
                continue
            before = text[max(0, m.start() - 300):m.start()]
            if before.rfind("<label") > before.rfind("</label>"):  # inside a <label>
                continue
            line = text.count("\n", 0, m.start()) + 1
            bad.append(f"{os.path.relpath(path, WEB)}:{line}: <{m.group(1)}{attrs[:60]}")
    assert not bad, "inputs with no label:\n" + "\n".join(bad)
