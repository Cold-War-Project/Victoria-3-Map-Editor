"""Task 1.3: Deterministic pre-fill_headers checkpoints, coalesce=True, bbox pixel ops,
pmap_mutation_rev, redo preservation, deterministic lenses.check, and people_ops self-kind fix."""

import copy
import os
import random
import subprocess
import sys

import pytest

from engine import edits, people_ops, webapp
from engine.project import Project
from engine.registry import Request


def _ws_signature(ws):
    """Capture complete observable state of a Workspace for byte-for-byte comparison."""
    files = {k: ws.files[k] for k in sorted(ws.files) if ws.files[k] != ws.orig[k][1]}
    bins = {k: v[1] for k, v in sorted(ws.bins.items())}
    pm = ws.pmap.tobytes() if ws.pmap is not None else None
    return {
        "files": files,
        "bins": bins,
        "pmap": pm,
        "pstate": dict(sorted(ws.pstate.items())),
        "powner": dict(sorted(ws.powner.items())),
        "locators": {k: dict(sorted(v.items())) for k, v in sorted(ws.locators.items())},
        "notes": ws.notes,
        "ops": ws.ops,
    }


def test_50_sequence_fuzz_checkpointed_vs_full_replay(mini_sandbox):
    """50 randomized multi-op sequences mixing move, give, coalesce=True, split_line, paint,
    new_state, EditError failures, undo, and jump must match full-from-0 replay() byte-for-byte."""
    rng = random.Random(20270101)
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    for seq_idx in range(50):
        ws.discard()
        steps = rng.randint(4, 9)
        for step in range(steps):
            choice = rng.choice(
                [
                    "move",
                    "move_coalesce",
                    "give",
                    "give_coalesce",
                    "terrain",
                    "split_line",
                    "paint_border",
                    "new_state",
                    "bad_op",
                    "undo",
                    "jump",
                ]
            )
            try:
                if choice == "move":
                    prov = rng.choice(["x110000", "x220000", "x330000", "x440000", "x660000"])
                    target = "REGION_BETA" if ws.pstate.get(prov) == "STATE_ALPHA" else "STATE_ALPHA"
                    ws.apply({"op": "move", "provinces": [prov], "to": target, "pops": "share"})
                elif choice == "move_coalesce":
                    prov = rng.choice(["x110000", "x220000", "x330000"])
                    ws.apply(
                        {"op": "move", "provinces": [prov], "to": "REGION_BETA", "pops": "share"},
                        coalesce=True,
                    )
                elif choice == "give":
                    prov = rng.choice(["x110000", "x220000", "x330000", "x440000"])
                    country = "BBBB" if ws.powner.get(prov) == "AAA" else "AAA"
                    ws.apply({"op": "give", "provinces": [prov], "country": country, "pops": "share"})
                elif choice == "give_coalesce":
                    prov = rng.choice(["x110000", "x220000", "x330000"])
                    ws.apply(
                        {"op": "give", "provinces": [prov], "country": "AAA", "pops": "share"},
                        coalesce=True,
                    )
                elif choice == "terrain":
                    prov = rng.choice(["x110000", "x220000", "x330000", "x440000"])
                    ter = rng.choice(["plains", "hills", "forest", "mountain"])
                    ws.apply({"op": "terrain", "provinces": [prov], "terrain": ter})
                elif choice == "split_line":
                    ws.apply(
                        {
                            "op": "split_line",
                            "provinces": ["x110000"],
                            "a": [16, 0],
                            "b": [16, 31],
                            "new_side": "east",
                        }
                    )
                elif choice == "paint_border":
                    ws.apply(
                        {
                            "op": "paint",
                            "target": "x110000",
                            "border": True,
                            "points": [[33, 15], [34, 15]],
                            "radius": 2,
                        }
                    )
                elif choice == "new_state":
                    key = f"STATE_FUZZ_{seq_idx}_{step}"
                    ws.apply(
                        {
                            "op": "new_state",
                            "key": key,
                            "name": f"Fuzz {seq_idx} {step}",
                            "provinces": ["x330000"],
                            "pops": "share",
                        }
                    )
                elif choice == "bad_op":
                    prev_redo = copy.deepcopy(ws.redo)
                    with pytest.raises(edits.EditError):
                        ws.apply({"op": "move", "provinces": ["x110000"], "to": "STATE_DOES_NOT_EXIST"})
                    assert ws.redo == prev_redo
                elif choice == "undo":
                    ws.undo()
                elif choice == "jump":
                    total = len(ws.ops) + len(ws.redo)
                    if total > 0:
                        ws.jump(rng.randint(0, total))
            except edits.EditError:
                pass

        # Now compare checkpointed state byte-for-byte with a fresh full replay from 0
        inc_sig = _ws_signature(ws)
        ops_copy = copy.deepcopy(ws.ops)

        p2 = Project(mini_sandbox["mod"], mini_sandbox["game"])
        ws2 = edits.Workspace(p2)
        ws2.ops = ops_copy
        ws2.replay()
        full_sig = _ws_signature(ws2)

        assert inc_sig["ops"] == full_sig["ops"], f"seq {seq_idx}: ops differ"
        assert inc_sig["pstate"] == full_sig["pstate"], f"seq {seq_idx}: pstate differs"
        assert inc_sig["powner"] == full_sig["powner"], f"seq {seq_idx}: powner differs"
        assert inc_sig["locators"] == full_sig["locators"], f"seq {seq_idx}: locators differ"
        assert inc_sig["files"] == full_sig["files"], f"seq {seq_idx}: files differ"
        assert inc_sig["bins"] == full_sig["bins"], f"seq {seq_idx}: bins differ"
        assert inc_sig["pmap"] == full_sig["pmap"], f"seq {seq_idx}: pmap differs"
        assert inc_sig["notes"] == full_sig["notes"], f"seq {seq_idx}: notes differ"


def test_coalesce_merges_consecutive_brush_strokes_into_one_op(mini_ws):
    mini_ws.apply({"op": "move", "provinces": ["x110000"], "to": "REGION_BETA", "pops": "share"}, coalesce=True)
    mini_ws.apply({"op": "move", "provinces": ["x220000"], "to": "REGION_BETA", "pops": "share"}, coalesce=True)
    assert len(mini_ws.ops) == 1
    assert mini_ws.ops[0]["provinces"] == ["x110000", "x220000"]
    assert mini_ws.pstate["x110000"] == "REGION_BETA"
    assert mini_ws.pstate["x220000"] == "REGION_BETA"

    # Different policy does NOT coalesce
    mini_ws.apply({"op": "move", "provinces": ["x330000"], "to": "REGION_BETA", "pops": "stay"}, coalesce=True)
    assert len(mini_ws.ops) == 2

    # Single undo removes second op; second undo removes the entire coalesced brush stroke
    mini_ws.undo()
    assert len(mini_ws.ops) == 1
    mini_ws.undo()
    assert len(mini_ws.ops) == 0
    assert mini_ws.pstate["x110000"] == "STATE_ALPHA"
    assert mini_ws.pstate["x220000"] == "STATE_ALPHA"


def test_failed_apply_preserves_redo_and_failed_jump_rolls_back(mini_ws):
    mini_ws.apply({"op": "terrain", "provinces": ["x110000"], "terrain": "hills"})
    mini_ws.apply({"op": "terrain", "provinces": ["x220000"], "terrain": "forest"})
    mini_ws.undo()
    assert len(mini_ws.ops) == 1 and len(mini_ws.redo) == 1

    # Failed apply must preserve redo!
    with pytest.raises(edits.EditError):
        mini_ws.apply({"op": "terrain", "provinces": ["x110000"], "terrain": "not_a_terrain"})
    assert len(mini_ws.ops) == 1
    assert len(mini_ws.redo) == 1

    # Failed jump (e.g. corrupt op in redo) must roll back ops and redo cleanly!
    mini_ws.redo.append({"op": "nonexistent_op_xyz"})
    with pytest.raises(edits.EditError):
        mini_ws.jump(3)
    assert len(mini_ws.ops) == 1
    assert len(mini_ws.redo) == 2


def test_pmap_mutation_rev_does_not_bump_on_non_pixel_edits(mini_sandbox):
    from engine import routes  # noqa: F401

    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    old_proj, old_game, old_ws = webapp.state.get("project"), webapp.state.get("game"), webapp.state.get("ws")
    webapp.state["project"] = p
    webapp.state["game"] = mini_sandbox["game"]
    webapp.state["ws"] = None
    try:
        r_op = webapp.find("POST", "/api/edit/op")
        # 1. Pixel-mutating op bumps pmap_mutation_rev
        rev0 = webapp.state.get("pmap_mutation_rev", 0)
        st, body, _ = webapp.dispatch(
            r_op,
            Request(
                p,
                {},
                {
                    "op": {
                        "op": "split_line",
                        "provinces": ["x110000"],
                        "a": [16, 0],
                        "b": [16, 31],
                        "new_side": "east",
                    }
                },
                "/api/edit/op",
            ),
        )
        assert st == 200, body
        rev1 = webapp.state.get("pmap_mutation_rev", 0)
        assert rev1 == rev0 + 1

        # 2. Subsequent non-pixel edits MUST NOT bump pmap_mutation_rev!
        st2, body2, _ = webapp.dispatch(
            r_op,
            Request(
                p,
                {},
                {"op": {"op": "terrain", "provinces": ["x220000"], "terrain": "hills"}},
                "/api/edit/op",
            ),
        )
        assert st2 == 200, body2
        rev2 = webapp.state.get("pmap_mutation_rev", 0)
        assert rev2 == rev1
    finally:
        webapp.state["project"] = old_proj
        webapp.state["game"] = old_game
        webapp.state["ws"] = old_ws


def test_lenses_check_deterministic_across_hash_seeds(mini_sandbox):
    """5 PYTHONHASHSEED runs of lenses.check() return identical JSON."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = (
        "import json; from engine.project import Project; from engine import lenses; "
        f"p = Project({mini_sandbox['mod']!r}, {mini_sandbox['game']!r}); "
        "print(json.dumps(lenses.check(p), ensure_ascii=False))"
    )
    outputs = []
    for seed in ("1", "42", "999", "123456", "987654321"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, check=True)
        outputs.append(r.stdout.strip())
    assert len(set(outputs)) == 1, "lenses.check() order varied across PYTHONHASHSEEDs"


def test_people_ops_self_owned_card():
    class FakeCard:
        def __init__(self):
            self.lines = []

        def add(self, s):
            self.lines.append(s)

        def where(self, k):
            return k

        def cname(self, t):
            return t

        def sname(self, k):
            return k

    c = FakeCard()
    people_ops.card_state_buildings(
        c,
        {
            "state": "REGION_BETA",
            "tag": "BBBB",
            "buildings": [
                {
                    "building": "building_wheat_farm",
                    "owners": [{"kind": "self", "levels": 2, "country": "BBBB"}],
                }
            ],
        },
    )
    assert any("owned by the building itself" in ln for ln in c.lines)
