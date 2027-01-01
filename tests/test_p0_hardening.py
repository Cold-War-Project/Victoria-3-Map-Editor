"""Pass 1 P0 hardening regression tests: security, confinement, Paradox invariants, and contracts."""

import http.client
import json
import os
import socket
import threading
import time

import numpy as np
import pytest

from engine import canal_ops, edits, naming, project, routes, server, splnet, webapp
from engine.errors import EditError
from engine.pdx import cint
from engine.registry import Request


# ---------- 1. Naming & path confinement ----------


def test_untrusted_mod_settings_json_falls_back_to_defaults(mini_project):
    cfg = os.path.join(mini_project.mod, "map_editor_settings.json")
    with open(cfg, "w", encoding="utf-8") as f:
        json.dump(
            {
                "prefix": "../../pwn_",
                "files": {
                    "canal_buildings": "../../escape.txt",
                    "canal_locators": r"C:\Windows\evil.txt",
                    "strait_defs": "common/strait_definitions/ok_straits.txt",
                },
            },
            f,
        )
    nm = naming.Naming(mini_project.mod)
    assert nm.prefix == naming.DEFAULTS["prefix"]
    assert nm.file("canal_buildings").replace("\\", "/") == "common/buildings/map_editor_canals.txt"
    assert nm.file("canal_locators").replace("\\", "/") == "gfx/map/map_object_data/map_editor_canal_locators.txt"
    assert nm.file("strait_defs").replace("\\", "/") == "common/strait_definitions/ok_straits.txt"


def test_workspace_blocks_path_traversal_and_symlink_escape(mini_ws, monkeypatch):
    with pytest.raises(EditError, match="outside the open mod folder"):
        mini_ws.mod_file("../../outside.txt")
    with pytest.raises(EditError, match="outside the open mod folder"):
        mini_ws.bin_put(os.path.join(mini_ws.p.mod, "..", "outside.bin"), b"bad")

    # Simulate a directory symlink inside the mod pointing outside the mod
    target = os.path.join(mini_ws.p.mod, "linked_dir", "evil.txt")
    real_outside = os.path.abspath(os.path.join(mini_ws.p.mod, "..", "outside_target", "evil.txt"))
    orig_realpath = os.path.realpath

    def fake_realpath(p):
        if os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(target)):
            return real_outside
        return orig_realpath(p)

    monkeypatch.setattr(os.path, "realpath", fake_realpath)
    with pytest.raises(EditError, match="outside the open mod folder"):
        mini_ws.mod_file("linked_dir/evil.txt")


# ---------- 2. Safe Copy & Git worktree detection ----------


def test_git_worktree_detection_and_safe_copy_guards(tmp_path):
    src = tmp_path / "worktree_mod"
    src.mkdir()
    (src / ".git").write_text("gitdir: C:/some/repo/.git/worktrees/wt1\n", encoding="utf-8")
    (src / ".metadata").mkdir()
    (src / ".metadata" / "metadata.json").write_text(json.dumps({"name": "WT Mod"}), encoding="utf-8")
    (src / "map_data").mkdir()
    (src / "map_data" / "test.txt").write_text("ok = yes\n", encoding="utf-8")

    assert routes._is_git_repo(str(src)) is True

    # Destination inside source must be refused
    with pytest.raises(EditError, match="inside its own source folder"):
        routes.start_safe_copy(str(src), "Nested Copy", dest_parent=str(src), folder_name="nested_copy")

    # Clean destination copies files and excludes .git file
    dst = tmp_path / "safe_copy_out"
    job = routes.start_safe_copy(str(src), "WT Safe Copy", dest_parent=str(tmp_path), folder_name="safe_copy_out")
    jid = job.get("job_id") or job.get("id")
    deadline = time.time() + 10
    while time.time() < deadline:
        st = routes.safe_copy_status(jid)
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.02)
    st = routes.safe_copy_status(jid)
    assert st["status"] == "done", st
    assert not (dst / ".git").exists()
    assert (dst / "map_data" / "test.txt").is_file()
    meta = json.loads((dst / ".metadata" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["name"] == "WT Safe Copy"


# ---------- 3. HTTP security hardening ----------


def test_server_rejects_missing_host_and_bad_json_and_sets_nosniff(mini_project):
    prev_p, prev_ws = server.state.get("project"), server.state.get("ws")
    server.state["project"] = mini_project
    server.state["ws"] = None
    srv = server.Server(("127.0.0.1", 0), server.Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # 1. Valid GET includes X-Content-Type-Options: nosniff
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/api/blender/status")
        r = c.getresponse()
        r.read()
        assert r.status == 200
        assert r.getheader("X-Content-Type-Options") == "nosniff"
        c.close()

        # 2. Invalid JSON POST returns 400 (not 500)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request(
            "POST",
            "/api/edit/op",
            body=b"{not valid json",
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
        )
        r = c.getresponse()
        r.read()
        assert r.status == 400
        c.close()

        # 3. Non-object JSON POST returns 400
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request(
            "POST",
            "/api/edit/op",
            body=b"[1, 2, 3]",
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
        )
        r = c.getresponse()
        r.read()
        assert r.status == 400
        c.close()

        # 4. Missing Host header is rejected with 403
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(b"GET /api/blender/status HTTP/1.0\r\n\r\n")
            resp = sock.recv(1024).decode("latin1")
        assert "403" in resp.splitlines()[0]
    finally:
        srv.shutdown()
        srv.server_close()
        server.state["project"] = prev_p
        server.state["ws"] = prev_ws


# ---------- 4. Defines editing in-place for mod defines ----------


def test_city_scale_edits_existing_mod_defines_in_place(mini_sandbox):
    mod_def = os.path.join(mini_sandbox["mod"], "common", "defines", "custom_mod_graphics.txt")
    os.makedirs(os.path.dirname(mod_def), exist_ok=True)
    with open(mod_def, "w", encoding="utf-8-sig") as f:
        f.write("NCities = {\n\tMESH_SCALE = 1.0\n}\n")
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.apply({"op": "city_scale", "defines": {"MESH_SCALE": 0.75}})
    ws.save()

    updated = open(mod_def, encoding="utf-8-sig").read()
    assert "MESH_SCALE = 0.75" in updated
    # Must NOT create a shadowing map_editor_graphics.txt when mod already owns the define
    shadow = os.path.join(mini_sandbox["mod"], "common", "defines", "map_editor_graphics.txt")
    assert not os.path.exists(shadow)


# ---------- 5. Resource building migration guard ----------


def test_buildings_move_skips_zero_discovered_mine(mini_sandbox):
    sr_path = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    sr = open(sr_path, encoding="utf-8-sig").read()
    sr = sr.replace(
        "bg_coal_mining = 20",
        "bg_coal_mining = 20\n        building_iron_mine = 20",
    )
    sr = sr.replace(
        "REGION_BETA = {",
        'REGION_BETA = {\n    resource = {\n        type = "building_iron_mine"\n        undiscovered_amount = 15\n    }',
    )
    with open(sr_path, "w", encoding="utf-8-sig") as f:
        f.write(sr)

    bld_path = os.path.join(mini_sandbox["mod"], "common", "history", "buildings", "00_test.txt")
    os.makedirs(os.path.dirname(bld_path), exist_ok=True)
    with open(bld_path, "w", encoding="utf-8-sig") as f:
        f.write(
            "BUILDINGS = {\n"
            "\ts:STATE_ALPHA = {\n"
            "\t\tregion_state:AAA = {\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "building_iron_mine"\n'
            "\t\t\t\tadd_ownership = {\n"
            "\t\t\t\t\tcountry = { country = c:AAA levels = 2 }\n"
            "\t\t\t\t}\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        )
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.buildings_move("STATE_ALPHA", "REGION_BETA", "AAA", 0.5)
    t = ws.text(bld_path)
    assert "s:REGION_BETA" not in t
    assert "building_iron_mine" in t
    assert any("building_iron_mine" in n and "REGION_BETA" in n for n in ws.note_list)


# ---------- 6. Fix locator prefers unused province & rescues stranded 3D picture ----------


def test_fix_locator_prefers_unused_province_and_moves_stranded_picture(mini_sandbox):
    p0 = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws0 = edits.Workspace(p0)
    beta_prov = p0.states["REGION_BETA"]["provinces"][0]
    ys, xs = np.where(ws0.pm() == cint(beta_prov))
    bx, by = float(xs[0]) + 0.5, float(ys[0]) + 0.5

    pic_dir = os.path.join(mini_sandbox["mod"], "gfx", "map", "map_object_data")
    os.makedirs(pic_dir, exist_ok=True)
    pic_file = os.path.join(pic_dir, "generated_map_object_locators_mine.txt")
    H = p0.map_h
    with open(pic_file, "w", encoding="utf-8-sig") as f:
        f.write(
            "game_object_locator={\n"
            '\tname="mine"\n'
            "\tinstances={\n"
            "\t\t{\n"
            "\t\t\tid=1\n"
            f"\t\t\tposition={{ {bx:.6f} 0.000000 {H - by:.6f} }}\n"
            "\t\t\trotation={ 0.000000 0.000000 0.000000 1.000000 }\n"
            "\t\t\tscale={ 1.000000 1.000000 1.000000 }\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        )
    # Unset wood so x330000 is unused in STATE_ALPHA, and misplace mine onto REGION_BETA's land
    sr_path = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    sr = (
        open(sr_path, encoding="utf-8-sig")
        .read()
        .replace('    wood = "x330000"\n', "")
        .replace('    mine = "x110000"\n', f'    mine = "{beta_prov}"\n', 1)
    )
    with open(sr_path, "w", encoding="utf-8-sig") as f:
        f.write(sr)

    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    city_prov = ws.locators["STATE_ALPHA"].get("city")
    ws.apply({"op": "fix", "fixes": [{"fix": "locator", "state": "STATE_ALPHA", "kind": "mine"}]})

    picked = ws.locators["STATE_ALPHA"]["mine"]
    assert ws.pstate[picked] == "STATE_ALPHA"
    assert picked != city_prov
    assert picked == "x330000"
    assert ws._picture_province("STATE_ALPHA", "mine") == picked


# ---------- 7. State merge cleans up orphaned splines in spline_network.splnet ----------


def test_merge_state_drops_orphaned_splines(mini_sandbox):
    p0 = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    sn_path = os.path.join(mini_sandbox["mod"], "gfx", "map", "spline_network", "spline_network.splnet")
    os.makedirs(os.path.dirname(sn_path), exist_ok=True)
    a1 = 1 * 100 + 0
    a1_farm = 1 * 100 + 2
    a2 = 2 * 100 + 0
    colliding_mid = splnet.MID | (2 * 100 + 5)  # midpoint whose low bits happen to match state id 2!
    sn = splnet.Splnet.__new__(splnet.Splnet)
    sn.version = 4
    sn.spline_write_supported = True
    sn.version_warning = None
    sn.anchors = {
        a1: (10.0, float(p0.map_h - 10)),
        a1_farm: (15.0, float(p0.map_h - 12)),
        a2: (50.0, float(p0.map_h - 10)),
        colliding_mid: (12.5, float(p0.map_h - 11)),
    }
    sn.strips = {}
    sn.lookup = {}
    sn.add_strip(0, a1, a2, [(30.0, float(p0.map_h - 10))])
    # Unrelated strip on STATE_ALPHA whose midpoint has low bits 205 (must NOT be deleted!)
    sid_keep = sn.next_index() << 8 | 0
    sn.strips[sid_keep] = [a1, colliding_mid, a1_farm]
    sn.lookup.setdefault(splnet.lookup_key(a1, a1_farm, 0), []).append(sid_keep)
    with open(sn_path, "wb") as f:
        f.write(sn.dump())

    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.apply({"op": "merge", "from": "REGION_BETA", "into": "STATE_ALPHA"})
    ws.save()

    after = splnet.Splnet(open(sn_path, "rb").read())
    assert all((a // 100) != 2 for a in after.anchors if not (a & splnet.MID))
    assert colliding_mid in after.anchors
    assert len(after.strips) == 1
    assert sid_keep in after.strips


# ---------- 8. Blender status & Diagnostics contract ----------


def test_blender_status_and_diagnostics_contract(mini_project):
    st = canal_ops.blender_status()
    for key in ("configured", "executable", "blender", "source", "ready", "script", "script_exists"):
        assert key in st

    r = webapp.find("GET", "/api/diagnostics")
    assert r is not None
    code, body, _ = webapp.dispatch(r, Request(mini_project, {}, {}, "/api/diagnostics"))
    assert code == 200
    assert "script: True" in body["text"]
    assert "script: None" not in body["text"]


# ---------- 9. Atomic undo rollback on mid-undo failure ----------


def test_undo_last_save_rolls_back_on_error(mini_sandbox, monkeypatch):
    sr_path = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    orig_text = open(sr_path, encoding="utf-8-sig").read()
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.apply({"op": "state_values", "state": "STATE_ALPHA", "arable_land": 99})
    ws.save()
    saved_text = open(sr_path, encoding="utf-8-sig").read()
    assert "99" in saved_text

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(edits.Workspace, "_atomic_write_bytes", staticmethod(boom))
    with pytest.raises(EditError, match="rolled back"):
        edits.undo_last_save(p)

    # Original post-save state on disk must remain intact
    assert open(sr_path, encoding="utf-8-sig").read() == saved_text
    assert orig_text != saved_text
    assert len(edits.saves(p.mod)) == 1
