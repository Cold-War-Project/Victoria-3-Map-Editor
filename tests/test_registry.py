"""The edit registry: every edit is declared once, with a title and test card steps."""

import pytest

from engine import registry


def test_every_edit_complete():
    eds = registry.edits()
    assert len(eds) == 40
    for name, e in eds.items():
        assert e.name == name
        assert callable(e.apply) and callable(e.describe) and callable(e.card), name


def test_fix_kinds():
    for kind in ("locator", "port", "war_damage", "pops", "picture", "pieces"):
        assert callable(registry.fix(kind))
    assert registry.fix("nonsense") is None


def test_duplicate_names_refused(monkeypatch):
    import types

    dup = types.SimpleNamespace(
        __name__="dup", EDITS=[registry.Edit("x", apply=print), registry.Edit("x", apply=print)]
    )
    monkeypatch.setattr(registry, "_MODULES", [])
    monkeypatch.setattr(registry, "_EDITS", {})
    monkeypatch.setattr(registry, "_FIXES", {})
    monkeypatch.setattr(registry, "FEATURES", ["dup"])
    monkeypatch.setattr(registry.importlib, "import_module", lambda name: dup)
    with pytest.raises(RuntimeError, match="Two edits"):
        registry.load()


def test_custom_shares():
    assert registry.custom_shares({"pop_share": 25, "building_share": ""}) == " (25% of the pops)"
    assert registry.custom_shares({}) == ""
