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


# Pending edits: full path (os.path.normcase) -> the file's edited text. read_text returns
# these instead of the file on disk, so the map shows edits before they are saved.
OVERLAY = {}


def read_text(path):
    t = OVERLAY.get(os.path.normcase(os.path.abspath(path)))
    if t is not None:
        return t
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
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
    return "x%06X" % int(c)
