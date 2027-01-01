"""Small, careful text edits inside Paradox script files.

The editor changes only the lines it has to, so the rest of a file (comments, spacing, order)
stays exactly as the team wrote it. Texts here always use "\\n"; load() and dump() keep each
file's own byte order mark and line endings.
"""

import re

from .errors import EditError

_TOKEN = re.compile(r'#[^\n]*|"(?:[^"\\\n]|\\.)*"|[{}]|=|[^\s{}=#"]+')


def load(path):
    """(text with \\n line endings, the file's format) from a file on disk. Strict UTF-8 (no U+FFFD)."""
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        line = raw[: e.start].count(b"\n") + 1
        raise EditError(
            f"Invalid UTF-8 in {path} at line {line}, byte {e.start} ({e.reason}). "
            "Save the file as UTF-8 before editing it here."
        ) from e
    crlf = "\r\n" in text
    return text.replace("\r\n", "\n"), {"bom": bom, "crlf": crlf}


def dump(text, fmt):
    """Bytes to write, in the file's own format."""
    if fmt.get("crlf"):
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    data = text.encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if fmt.get("bom") else data


def match_close(text, open_pos):
    """Index of the } that closes the { at open_pos."""
    depth = 0
    for m in _TOKEN.finditer(text, open_pos):
        t = m.group()
        if t == "{":
            depth += 1
        elif t == "}":
            depth -= 1
            if depth == 0:
                return m.start()
    raise ValueError("unbalanced braces")


def children(text, lo=0, hi=None):
    """Blocks written directly inside text[lo:hi] as  key = { ... }.

    Each is a dict: key, start (where the key begins), open and close (the brace positions).
    For the inside of a block, pass lo = its open + 1 and hi = its close.
    """
    hi = len(text) if hi is None else hi
    out = []
    toks = []
    for m in _TOKEN.finditer(text, lo, hi):
        t = m.group()
        if t.startswith("#"):
            continue
        toks.append((t, m.start()))
    i, n = 0, len(toks)
    while i < n:
        t, pos = toks[i]
        if t == "{":
            close = match_close(text, pos)
            while i < n and toks[i][1] <= close:
                i += 1
            continue
        if t not in ("=", "}") and i + 2 < n and toks[i + 1][0] == "=" and toks[i + 2][0] == "{":
            close = match_close(text, toks[i + 2][1])
            out.append({"key": t.strip('"'), "start": pos, "open": toks[i + 2][1], "close": close})
            while i < n and toks[i][1] <= close:
                i += 1
            continue
        i += 1
    return out


def child(text, lo, hi, key):
    for c in children(text, lo, hi):
        if c["key"] == key:
            return c
    return None


def inner(b):
    """(lo, hi) of the inside of a block found by children()."""
    return b["open"] + 1, b["close"]


def line_start(text, pos):
    return text.rfind("\n", 0, pos) + 1


def indent_at(text, pos):
    s = line_start(text, pos)
    m = re.match(r"[ \t]*", text[s:pos])
    return m.group()


def whole_lines(text, b):
    """(start, end) covering a block's full lines, for removing it without leaving a blank line."""
    s = line_start(text, b["start"])
    if text[s : b["start"]].strip():
        s = b["start"]
    e = b["close"] + 1
    m = re.match(r"[ \t]*(#[^\n]*)?\n?", text[e:])
    return s, e + (m.end() if m else 0)


def reindent(block_text, indent):
    """Move a block of lines to a new indent, keeping their indents relative to each other."""
    lines = re.sub(r"^(?:[ \t]*\n)+", "", block_text).rstrip().split("\n")
    first = re.match(r"[ \t]*", lines[0]).group()
    out = []
    for ln in lines:
        if ln.startswith(first):
            ln = ln[len(first) :]
        else:
            ln = ln.lstrip(" \t")
        out.append((indent + ln) if ln.strip() else "")
    return "\n".join(out) + "\n"


def step(text):
    """One indent step used in a text: a tab if it uses tabs, else four spaces."""
    return "\t" if re.search(r"^\t", text, re.M) else "    "


def replace(text, lo, hi, new):
    return text[:lo] + new + text[hi:]


# ---------- fast lookups in big files ----------
# children() reads every token in its range, which is slow on the 47,000-line history files when
# done after every small change. These find one block by its key with regular expressions and
# brace counting instead (comments are ignored; braces inside quoted strings are assumed absent,
# which holds for the map and history files).

_COMMENT = re.compile(r"#[^\n]*")
_STR_OR_COMMENT = re.compile(r'"(?:[^"\\\n]|\\.)*"|#[^\n]*')
_QUOTED = re.compile(r'"(?:[^"\\\n]|\\.)*"')


def depth_at(text, lo, pos):
    """How many blocks deep pos is, counting from lo (ignoring comments and quoted strings)."""
    s = _STR_OR_COMMENT.sub("", text[lo:pos])
    return s.count("{") - s.count("}")


def find_block(text, key, lo=0, hi=None, depth=0):
    """The block  key = { ... }  at this depth inside text[lo:hi] (depth 0 = directly inside), or None."""
    hi = len(text) if hi is None else hi
    pat = re.compile(r"(?<![^\s{}])" + re.escape(key) + r"\s*=\s*\{")
    for m in pat.finditer(text, lo, hi):
        ls = line_start(text, m.start())
        if "#" in _QUOTED.sub("", text[ls : m.start()]):
            continue
        if depth_at(text, lo, m.start()) == depth:
            op = m.end() - 1
            return {"key": key, "start": m.start(), "open": op, "close": match_close(text, op)}
    return None


def top_block(text):
    """The file's first top-level block (e.g. STATES = { }), found without reading the whole file."""
    m = re.compile(r"^[ \t]*([^\s=#{}\"]+)\s*=\s*\{", re.M).search(text)
    if not m:
        return None
    op = m.end() - 1
    close = len(text)
    while True:
        close = text.rfind("}", 0, close)
        if close < 0:
            return None
        if "#" not in text[line_start(text, close) : close]:
            break
    # only if that last brace really closes this block (one top block in the file)
    if depth_at(text, op, close) != 1:
        close = match_close(text, op)
    return {"key": m.group(1), "start": m.start(1), "open": op, "close": close}
