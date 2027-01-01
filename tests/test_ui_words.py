"""Button words & accessibility hygiene (Gate 4):
- No non-writing button may say 'Save' (only actual disk-writing buttons: Save to mod, Save anyway,
  Settings/Blender/Folder/Timing disk-save buttons, or Undo save).
- No browser pop-ups (confirm/prompt/alert).
- Every input, select and textarea has an accessible label.
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")

OLD = {
    "Apply": "verb + what, e.g. Move them, Add to change list",
    "Make it": "verb + what, e.g. Make the canal",
    "Do it": "verb + what, e.g. Fix it",
    "Use this route": "Add route to change list",
    "Merge them": "Merge",
    "Pick": "Pick on map",
    "Pick a country": "Pick on map",
    "Clear the line": "Cancel",
    "Stop box": "Cancel",
    "Stop lasso": "Cancel",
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

# Only buttons that actually write to disk (or jump to the Save workspace / undo a disk save) may contain "Save"
ALLOWED_SAVE_LABELS = {
    "3. Review & Save",
    "Save to mod",
    "Save anyway",
    "Save game path",
    "Save folder settings",
    "Save Blender path",
    "Save just for me",
    "Save for this mod",
    "Save timing",
    "Undo the last save",
    "Undo this save",
    "Open Review & Save",
    "Go to 3. Review & Save workspace",
}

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
    for new in ("Pick on map", "Throw away all…", "Cancel", "Fix it"):
        assert new in words, f"no button says {new!r}"
    bad = []
    for rel, x in found:
        w = x.rstrip("…").strip().replace("&amp;", "&")
        if w in OLD or x.startswith(OLD_START):
            bad.append(f"{rel}: {x!r} (use {OLD.get(w, 'a verb and what it does')})")
        # Ban "Save" on all non-writing buttons (Design §3.1.D)
        if re.search(r"\bsave\b", w, re.I):
            cleaned = re.sub(r"\s+\d+$", "", w).strip()
            if cleaned not in ALLOWED_SAVE_LABELS:
                bad.append(f"{rel}: non-writing button says {x!r} (use 'Add to change list' or verb+object)")
    assert not bad, "button word violations:\n" + "\n".join(sorted(set(bad)))


def test_no_browser_popups():
    bad = []
    for path in sources():
        code = re.sub(r"//.*", "", read(path))
        for m in re.finditer(r"(?<![\w.$])(confirm|prompt|alert)\(", code):
            bad.append(f"{os.path.relpath(path, ROOT)}: {m.group(1)}(")
    assert not bad, "browser pop-ups (use app/dialog.js):\n" + "\n".join(bad)


def test_inputs_have_labels():
    tag = re.compile(r"<(input|select|textarea)\b([^>]*)>", re.S)
    bad = []
    for path in sources():
        text = open(path, encoding="utf-8").read()
        fors = set(re.findall(r'<label[^>]*\bfor="([^"]+)"', text))
        for m in tag.finditer(text):
            attrs = m.group(2)
            if re.search(r'type="(hidden|radio|checkbox|button|submit)"', attrs) and "<label" in text[max(0, m.start() - 200) : m.start()]:
                continue
            if "aria-label" in attrs or "aria-labelledby" in attrs:
                continue
            idm = re.search(r'\bid="([^"]+)"', attrs)
            if idm and idm.group(1) in fors:
                continue
            before = text[max(0, m.start() - 300) : m.start()]
            if before.rfind("<label") > before.rfind("</label>"):
                continue
            line = text.count("\n", 0, m.start()) + 1
            bad.append(f"{os.path.relpath(path, WEB)}:{line}: <{m.group(1)}{attrs[:60]}")
    assert not bad, "inputs with no label:\n" + "\n".join(bad)
