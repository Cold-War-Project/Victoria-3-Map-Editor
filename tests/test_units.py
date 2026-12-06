"""Small unit tests that need no mod: text formats, the script parser, naming checks, the edit lock."""

import os

import pytest

from engine import naming, pdx
from engine import textedit as te


@pytest.mark.parametrize(
    "raw",
    [
        b"\xef\xbb\xbfa = {\r\n\tb = 1\r\n}\r\n",
        b"a = {\n\tb = 1\n}\n",
        b"\xef\xbb\xbfa = 1\n",
        b'l_english:\r\n STATE_X:0 "\xc5\x81\xc3\xb3d\xc5\xba"\r\n',
        b"",
    ],
)
def test_textedit_round_trip(tmp_path, raw):
    f = tmp_path / "x.txt"
    f.write_bytes(raw)
    text, fmt = te.load(str(f))
    assert "\r" not in text
    assert te.dump(text, fmt) == raw


def test_textedit_children():
    t = "a = { x = 1 }\nb = {\n\tc = { y = 2 }\n}\n"
    kids = te.children(t)
    assert [k["key"] for k in kids] == ["a", "b"]
    assert t[kids[1]["open"]] == "{" and t[kids[1]["close"]] == "}"
    inner = te.children(t, kids[1]["open"] + 1, kids[1]["close"])
    assert [k["key"] for k in inner] == ["c"]


def test_pdx_parse():
    b = pdx.parse(
        's:STATE_X = { add_claim = c:POL provinces = { "x0A0B0C" x123456 } color = hsv{ 0.5 0.5 0.5 } } # c\n}'
    )
    e = b.entries[0] if hasattr(b, "entries") else list(b)[0]
    assert e.key == "s:STATE_X"
    assert pdx.strip_scope("c:POL") == "POL"
    assert pdx.prov_id('"x0a0b0c"') == "x0A0B0C"
    assert pdx.prov_id("123456") == "x123456"


def test_naming_defaults_pass_check():
    assert naming.check(naming.flatten(naming.DEFAULTS)) == {}


def test_naming_check_catches_bad_values():
    flat = naming.flatten(naming.DEFAULTS)
    flat["prefix"] = "bad prefix!"
    flat["files.hub_names"] = "localization/english/no_replace_l_english.yml"
    flat["notes.state_names"] = "not a comment"
    bad = naming.check(flat)
    assert set(bad) >= {"prefix", "files.hub_names", "notes.state_names"}


class FakeProject:
    def __init__(self, mod):
        self.mod = mod


def test_editable_rules(tmp_path, monkeypatch):
    """The owner's protections (now in settings.json, "protected") still refuse the team's working copy and
    anything inside the records folder."""
    import json

    from engine import settings
    from engine.edits import editable

    f = tmp_path / "settings.json"
    f.write_text(
        json.dumps({"protected": [{"name": "CWP-Main", "why": "team copy"}, {"folder": r"F:\Modding"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "FILE", str(f))
    assert editable(FakeProject(None))[0] is False
    assert editable(FakeProject(os.path.join("C:\\", "x", "mod", "CWP-Main")))[0] is False
    assert editable(FakeProject(r"F:\Modding\Victoria 3\something"))[0] is False
    assert editable(FakeProject(os.path.join("C:\\", "x", "mod", "CWP Map Sandbox"))) == (True, "")
