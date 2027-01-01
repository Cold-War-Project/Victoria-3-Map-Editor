"""Reader for Paradox script files (the game's .txt format).

A parsed file is a Block: a list of Entry(key, op, value).
- key is None for bare list items, e.g. the "x0974E5" items inside provinces = { ... }.
- value is a str, a Block, or a Tagged (for things like rgb { 1 2 3 } and hsv { ... }).
"""

import os
import re
from collections import namedtuple

Entry = namedtuple("Entry", "key op value")
Tagged = namedtuple("Tagged", "tag block")


class Block(list):
    def get(self, key, default=None):
        for e in self:
            if e.key == key:
                return e.value
        return default

    def get_all(self, key):
        return [e.value for e in self if e.key == key]

    def values(self):
        """Bare items of a list block, e.g. provinces = { "x1" "x2" }."""
        return [e.value for e in self if e.key is None]

    def items(self):
        return [(e.key, e.value) for e in self if e.key is not None]


_TOKEN = re.compile(
    r"(?P<ws>\s+)"
    r"|(?P<comment>#[^\n]*)"
    r'|(?P<str>"(?:[^"\\\n]|\\.)*")'
    r"|(?P<brace>[{}])"
    r"|(?P<op>[<>!?=]=|[=<>])"
    r'|(?P<word>[^\s{}=<>"#]+)'
)

_TAGS = {"rgb", "hsv", "hsv360", "hex"}


def tokenize(text):
    out = []
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        if kind in ("ws", "comment"):
            continue
        tok = m.group()
        if kind == "str":
            out.append(("w", tok[1:-1]))
        elif kind == "brace":
            out.append((tok, tok))
        elif kind == "op":
            out.append(("op", tok))
        else:
            out.append(("w", tok))
    return out


def parse(text):
    toks = tokenize(text)
    pos = 0
    n = len(toks)

    def block(top):
        nonlocal pos
        b = Block()
        while pos < n:
            kind, tok = toks[pos]
            if kind == "}":
                pos += 1
                if top:
                    continue  # stray closing brace: ignore, like the game does (with an error)
                return b
            if kind == "{":
                pos += 1
                b.append(Entry(None, None, block(False)))
                continue
            if kind == "op":  # stray operator
                pos += 1
                continue
            pos += 1
            if pos < n and toks[pos][0] == "op":
                op = toks[pos][1]
                pos += 1
                b.append(Entry(tok, op, value()))
            elif pos < n and toks[pos][0] == "{" and tok.lower() in _TAGS:
                pos += 1
                b.append(Entry(None, None, Tagged(tok.lower(), block(False))))
            else:
                b.append(Entry(None, None, tok))
        return b

    def value():
        nonlocal pos
        if pos >= n:
            return ""
        kind, tok = toks[pos]
        pos += 1
        if kind == "{":
            return block(False)
        if kind == "w" and pos < n and toks[pos][0] == "{" and tok.lower() in _TAGS:
            pos += 1
            return Tagged(tok.lower(), block(False))
        return tok

    return block(True)


_MISSING = object()


class VFS:
    """Immutable per-Project virtual file overlay (edited text and binary files before saving).

    Replacing `project.vfs = VFS(...)` swaps the whole overlay atomically without mutating shared
    state across projects or concurrent reader threads.
    """

    __slots__ = ("_text", "_bins", "_orig_paths")

    def __init__(self, text_files=None, bin_files=None):
        self._text = {}
        self._orig_paths = {}
        if text_files:
            for path, content in text_files.items():
                k = os.path.normcase(os.path.abspath(path))
                self._text[k] = content
                self._orig_paths[k] = os.path.abspath(path)
        self._bins = {}
        if bin_files:
            for path, data in bin_files.items():
                k = os.path.normcase(os.path.abspath(path))
                self._bins[k] = data
                self._orig_paths[k] = os.path.abspath(path)

    def get_text(self, path):
        if not self._text:
            return None
        return self._text.get(os.path.normcase(os.path.abspath(path)))

    def has_text(self, path):
        if not self._text:
            return False
        return os.path.normcase(os.path.abspath(path)) in self._text

    def get_bytes(self, path):
        """Return bytes, None (deleted), or _MISSING if not overlaid."""
        if not self._bins:
            return _MISSING
        return self._bins.get(os.path.normcase(os.path.abspath(path)), _MISSING)

    def has_any(self, path):
        k = os.path.normcase(os.path.abspath(path))
        if k in self._text:
            return True
        if k in self._bins:
            return self._bins[k] is not None
        return False

    def is_deleted(self, path):
        if not self._bins:
            return False
        k = os.path.normcase(os.path.abspath(path))
        return k in self._bins and self._bins[k] is None

    def folder_paths(self, folder, ext=".txt", recursive=False):
        """Overlaid files inside `folder` (direct children, or nested when recursive=True) ending with `ext`."""
        if not self._text and not self._bins:
            return []
        root = os.path.normcase(os.path.abspath(folder))
        prefix = root + os.sep
        ext_l = ext.lower()
        out = []
        for k in set(self._text) | set(self._bins):
            if k in self._bins and self._bins[k] is None:
                continue
            orig = self._orig_paths[k]
            if not orig.lower().endswith(ext_l):
                continue
            d = os.path.normcase(os.path.dirname(orig))
            if d == root or (recursive and d.startswith(prefix)):
                out.append(orig)
        return out


def read_text(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def parse_file(path):
    return parse(read_text(path))


def strip_scope(value):
    """c:SWE -> SWE, s:STATE_X -> STATE_X, cu:swedish -> swedish."""
    if isinstance(value, str) and ":" in value:
        return value.split(":", 1)[1]
    return value


def prov_id(value):
    """Normalise a province id to the form x0974E5."""
    v = value.strip().strip('"')
    if v[:1] in ("x", "X"):
        v = v[1:]
    return "x" + v.upper()


def cint(pid):
    """A province id as the colour number, e.g. "x00FF00" -> 65280."""
    return int(prov_id(pid)[1:], 16)


def cid(c):
    """A colour number as a province id, e.g. 65280 -> "x00FF00"."""
    return f"x{int(c):06X}"
