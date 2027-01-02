"""Verify frozen v1 JSON-op equivalence fixtures cover every registered v1 op and replay cleanly."""

import json
import os

import pytest

from engine import edits, registry

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES_PATH = os.path.join(HERE, "golden", "v1_op_fixtures.json")

with open(FIXTURES_PATH, encoding="utf-8") as _f:
    _DATA = json.load(_f)

FIXTURES = _DATA["fixtures"]
FIXTURE_BY_OP = {f["op"]: f for f in FIXTURES}

# Ops added in v2 (tested in their own dedicated test suites)
V2_NEW_OPS = {
    "city_scale",
    "city_type_growth",
    "import_provinces",
    "merge_many",
    "naval_splines_density",
    "sea_lanes_rebuild",
}


def test_every_registered_op_has_fixture():
    """Every v1 registered op in engine/registry.py must have a frozen fixture entry."""
    reg = set(registry.edits().keys()) - V2_NEW_OPS
    missing = sorted(reg - set(FIXTURE_BY_OP.keys()))
    assert not missing, f"Registered ops missing from v1_op_fixtures.json: {missing}"
    assert len(FIXTURES) >= 40


def test_fixture_schema_well_formed():
    for entry in FIXTURES:
        assert entry["op"] == entry["expected_op_json"]["op"]
        assert isinstance(entry["input_description"], str) and entry["input_description"]
        assert isinstance(entry["ops"], list) and len(entry["ops"]) >= 1
        assert entry["replay_mode"] in ("ok", "requires_generated")


@pytest.mark.sandbox
@pytest.mark.parametrize("entry", FIXTURES, ids=[f["op"] for f in FIXTURES])
def test_v1_op_fixture_replays(entry, clean_ws):
    """Replay every frozen v1 op fixture in memory against the sandbox without unexpected error."""
    if entry["replay_mode"] == "ok":
        for op in entry["ops"]:
            clean_ws.apply(json.loads(json.dumps(op)))
        assert edits.describe(clean_ws.p, entry["expected_op_json"]) == entry["v1_describe"]
    else:
        # `pictures` either fills from Victoria 3's generated/ files or says there is nothing to fill yet
        try:
            for op in entry["ops"]:
                clean_ws.apply(json.loads(json.dumps(op)))
        except edits.EditError as e:
            msg = str(e).lower()
            assert any(tok in msg for tok in ("positions", "generated", "nothing to do"))
        assert edits.describe(clean_ws.p, entry["expected_op_json"]) == entry["v1_describe"]
