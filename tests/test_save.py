"""Saving on a throw-away mod in a temporary folder: backup, byte-exact undo, refusal when a file changed."""

import json
import os

import pytest

from tests import paths

pytestmark = pytest.mark.sandbox


@pytest.fixture(scope="module")
def tmp_mod(tmp_path_factory):
    mod = tmp_path_factory.mktemp("mods") / "Throwaway Test Mod"
    (mod / ".metadata").mkdir(parents=True)
    (mod / ".metadata" / "metadata.json").write_text(
        json.dumps({"name": "Throwaway Test Mod"}), encoding="utf-8"
    )
    return str(mod)


@pytest.fixture(scope="module")
def tws(tmp_mod):
    from engine import edits
    from engine.project import Project

    p = Project(tmp_mod, paths.game())
    w = edits.Workspace(p)
    w.replay()
    return w


def files_under(folder):
    out = {}
    for root, _d, fs in os.walk(folder):
        for f in fs:
            p = os.path.join(root, f)
            if ".metadata" not in p:
                out[os.path.relpath(p, folder)] = open(p, "rb").read()
    return out


def test_save_and_undo_round_trip(tws, tmp_mod):
    from engine import edits, settings

    assert edits.editable(tws.p)[0]
    tws.apply({"op": "state_name", "state": "STATE_SVEALAND", "name": "Test Svealand"})
    r1 = tws.save()
    after1 = files_under(tmp_mod)
    assert after1, "the first save should create a file in the mod"
    assert os.path.isfile(os.path.join(r1["backup"], "changes.json"))
    assert os.path.normcase(r1["backup"]).startswith(os.path.normcase(settings.BACKUPS))
    tws.apply({"op": "state_name", "state": "STATE_SVEALAND", "name": "Test Svealand Two"})
    tws.save()
    assert files_under(tmp_mod) != after1
    edits.undo_last_save(tws.p)
    assert files_under(tmp_mod) == after1
    edits.undo_last_save(tws.p)
    assert files_under(tmp_mod) == {}


def test_undo_refused_after_outside_change(tws, tmp_mod):
    from engine import edits

    tws.apply({"op": "state_name", "state": "STATE_SVEALAND", "name": "Test Svealand Three"})
    r = tws.save()
    path = os.path.join(tmp_mod, r["files"][0])
    with open(path, "ab") as f:
        f.write(b"# changed by hand\n")
    with pytest.raises(edits.EditError, match="changed after that save"):
        edits.undo_last_save(tws.p)


def test_nothing_to_save(tws):
    from engine import edits

    tws.discard()
    with pytest.raises(edits.EditError, match="Nothing to save"):
        tws.save()
