"""Task 1.2: Per-Project immutable VFS, RWLock, fixed reload order & Project.problems reset tests."""

import concurrent.futures
import os
import threading

from engine import diff, edits, naval, pdx, webapp
from engine.project import Project
from engine.registry import Request


def test_no_global_pdx_overlay():
    assert not hasattr(pdx, "OVERLAY"), "Module-global pdx.OVERLAY must be removed"


def test_sea_to_lake_save_and_undo_keeps_is_sea(mini_sandbox):
    """Saving and undoing sea -> lake must run reload_map() BEFORE reload_states() so is_sea stays True."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    assert p.states["STATE_MINI_SEA"]["is_sea"] is True
    ws = edits.Workspace(p)
    ws.replay()

    # Convert sea x0000AA -> lake
    ws.apply({"op": "water", "provinces": ["x0000AA"], "to": "lake"})
    assert "x0000AA" in p.lakes
    assert "x0000AA" not in p.seas
    assert "STATE_MINI_SEA" not in p.states

    ws.save()
    assert "x0000AA" in p.lakes
    assert "STATE_MINI_SEA" not in p.states

    # Undo the save: reload_map() MUST run before reload_states() so STATE_MINI_SEA has is_sea == True!
    edits.undo_last_save(p)
    assert "x0000AA" in p.seas
    assert "STATE_MINI_SEA" in p.states
    assert p.states["STATE_MINI_SEA"]["is_sea"] is True


def test_project_problems_do_not_duplicate_on_edits(mini_sandbox):
    """Applying 5 edits on a mod with a duplicate province must not duplicate Project.problems."""
    sr = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    txt = open(sr, encoding="utf-8").read()
    # Introduce a deliberate duplicate province x110000 in REGION_BETA
    txt = txt.replace('"x440000" "x550000" "x660000"', '"x110000" "x440000" "x550000" "x660000"')
    open(sr, "w", encoding="utf-8", newline="\n").write(txt)

    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    initial_probs = list(p.problems)
    assert any("x110000" in msg for msg in initial_probs)
    initial_count = len(initial_probs)

    ws = edits.Workspace(p)
    ws.replay()
    for _ in range(5):
        ws.apply({"op": "terrain", "provinces": ["x220000"], "terrain": "hills"})
        ws.undo()
    assert len(p.problems) == initial_count


def test_naval_sees_unsaved_vfs_while_diff_stays_unpoisoned(mini_sandbox):
    """naval.py sees unsaved VFS edits on p, while a base Project for diff.py never sees p's VFS."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    # Make lake x00AAFF into sea (automatically adds sea lanes to naval_network.txt in VFS only)
    ws.apply(
        {
            "op": "water",
            "provinces": ["x00AAFF"],
            "to": "sea",
            "new": {"key": "STATE_LAKE_SEA", "name": "Lake Sea"},
        }
    )

    net_mod = naval.network(p, [])
    provs_in_net = {n[0] for n in net_mod["nodes"]}
    assert "x00AAFF" in provs_in_net

    # Fresh vanilla Project must NOT see p's in-memory VFS overlay
    base = Project(None, mini_sandbox["game"])
    net_base = naval.network(base, [])
    provs_in_base = {n[0] for n in net_base["nodes"]}
    assert "x00AAFF" not in provs_in_base
    assert "x00AAFF" in base.lakes
    assert "x00AAFF" not in base.seas

    d = diff.Diff(p, base)
    assert "STATE_LAKE_SEA" in d.state_changes
    assert "STATE_LAKE_SEA" not in base.states


def test_rwlock_concurrent_reads_and_writes(mini_sandbox):
    """16 concurrent GET /api/project + POST /api/edit/op threads produce 0 exceptions."""
    from engine import routes  # noqa: F401 - register routes

    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    old_proj, old_game, old_ws = webapp.state.get("project"), webapp.state.get("game"), webapp.state.get("ws")
    webapp.state["project"] = p
    webapp.state["game"] = mini_sandbox["game"]
    webapp.state["ws"] = None
    try:
        r_get = webapp.find("GET", "/api/data")
        r_op = webapp.find("POST", "/api/edit/op")
        r_undo = webapp.find("POST", "/api/edit/undo")
        assert r_get and r_op and r_undo

        errors = []
        barrier = threading.Barrier(16)

        writer_provs = ["x110000", "x220000", "x330000", "x440000"]

        def worker(i):
            try:
                barrier.wait(timeout=5)
                for step in range(4):
                    if i % 4 == 0:
                        prov = writer_provs[i // 4]
                        ter = "forest" if step % 2 == 0 else "hills"
                        if prov == "x330000":
                            ter = "hills" if step % 2 == 0 else "plains"
                        st, body, _ = webapp.dispatch(
                            r_op,
                            Request(
                                p,
                                {},
                                {"op": {"op": "terrain", "provinces": [prov], "terrain": ter}},
                                "/api/edit/op",
                            ),
                        )
                        assert st == 200, (st, body)
                    else:
                        st, body, _ = webapp.dispatch(r_get, Request(p, {}, {}, "/api/data"))
                        assert st == 200, (st, body)
                        assert "states" in body
            except Exception as e:
                errors.append((i, repr(e)))

        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            futs = [pool.submit(worker, i) for i in range(16)]
            for f in futs:
                f.result()
        assert errors == [], f"Concurrent RWLock errors: {errors}"
    finally:
        webapp.state["project"] = old_proj
        webapp.state["game"] = old_game
        webapp.state["ws"] = old_ws
