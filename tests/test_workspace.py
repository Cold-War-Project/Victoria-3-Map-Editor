"""Workspace behaviour: undo, redo, jump, discard and restore leave the same files; a failing edit rolls back."""

import json

import pytest

from engine import edits

pytestmark = pytest.mark.sandbox

A = {"op": "traits", "state": "STATE_BRANDENBURG", "add": ["state_trait_oder_river"]}
B = {"op": "terrain", "provinces": ["x28CEC2"], "terrain": "hills"}
C = {"op": "move", "provinces": ["x28CEC2"], "to": "STATE_BRANDENBURG", "pops": "share"}
BAD = {"op": "move", "provinces": ["x1ACBFD"], "to": "STATE_BRANDENBURG"}


def state(ws):
    return (
        dict(ws.files),
        [json.dumps(o, sort_keys=True) for o in ws.ops],
        len(ws.redo),
        len(ws.notes),
        dict(ws.pstate),
        dict(ws.powner),
    )


def fresh(ws, *ops):
    ws.discard()
    for op in ops:
        ws.apply(json.loads(json.dumps(op)))
    return state(ws)


def test_undo_redo_jump(clean_ws):
    ws = clean_ws
    one, two, three = fresh(ws, A), fresh(ws, A, B), fresh(ws, A, B, C)
    ws.undo()
    assert state(ws)[:2] == two[:2]
    ws.undo()
    assert state(ws)[:2] == one[:2]
    ws.redo_one()
    ws.redo_one()
    assert state(ws)[0] == three[0]
    ws.jump(1)
    assert state(ws)[:2] == one[:2] and len(ws.redo) == 2
    ws.jump(3)
    assert state(ws)[0] == three[0] and not ws.redo
    with pytest.raises(edits.EditError):
        ws.jump(7)


def test_new_edit_clears_redo(clean_ws):
    ws = clean_ws
    fresh(ws, A, B)
    ws.undo()
    assert ws.redo
    ws.apply(json.loads(json.dumps(C)))
    assert not ws.redo


def test_discard_gives_clean_files(clean_ws):
    ws = clean_ws
    fresh(ws, A, B, C)
    ws.discard()
    assert not ws.changed_files() and not ws.ops and not ws.redo and not ws.pmap_changed()


def test_failing_edit_rolls_back(clean_ws):
    ws = clean_ws
    before = fresh(ws, A)
    with pytest.raises(edits.EditError):
        ws.apply(json.loads(json.dumps(BAD)))
    assert state(ws) == before


def test_restore(clean_ws):
    ws = clean_ws
    want = fresh(ws, A, B)
    ws.discard()
    ws.restore([json.loads(json.dumps(A)), json.loads(json.dumps(B))], [])
    assert state(ws)[0] == want[0]
    with pytest.raises(edits.EditError):
        ws.restore([json.loads(json.dumps(BAD))], [])
    assert not ws.ops


def test_unknown_edit(clean_ws):
    with pytest.raises(Exception, match="Unknown edit"):
        clean_ws.apply({"op": "no_such_edit"})
    assert not clean_ws.ops
