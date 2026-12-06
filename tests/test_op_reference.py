"""docs/op-reference.md is made from the edit registry (engine/op_reference.py), so it can't drift from the
code: this fails when an edit, a field, a fix or a route changes and the file wasn't made again."""

import os

from engine import op_reference, registry

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "op-reference.md")


def test_every_edit_is_listed():
    text = op_reference.build()
    for name in registry.edits():
        assert f"\n### `{name}`\n" in text, name


def test_fields_are_read_from_the_code():
    fields = op_reference.fields(registry.get("move").apply)
    assert fields["to"] == (True, None)
    assert fields["provinces"][0] is True
    assert fields["pops"] == (False, "share")


def test_reference_is_up_to_date():
    with open(DOC, encoding="utf-8") as f:
        on_disk = f.read()
    assert on_disk == op_reference.build(), (
        "docs/op-reference.md is out of date: run  python map.py ops --write"
    )
