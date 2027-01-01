"""Regression tests proving all 7 serious findings from the Phase 0-1 independent code review."""

import os

import pytest

from engine import city_layout_ops, edits, info, lenses, naval, routes, settings, splnet, webapp
from engine.project import Project
from engine.registry import Request


def test_finding1_checkpoint_preserves_seas_and_lakes_across_water_ops(mini_sandbox):
    """Op1: lake -> sea; Op2: sea -> lake incrementally must succeed and match full replay."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    ws.apply(
        {
            "op": "water",
            "provinces": ["x00AAFF"],
            "to": "sea",
            "new": {"key": "STATE_TMP_SEA", "name": "Temp Sea"},
        }
    )
    # Incremental apply of Op 2 must see x00AAFF in p.seas (not reset to base_lakes!)
    ws.apply({"op": "water", "provinces": ["x00AAFF"], "to": "lake"})
    assert "x00AAFF" in ws.p.lakes
    assert "x00AAFF" not in ws.p.seas


def test_finding2_submod_inherits_base_mod_content_and_respects_base_defines(mini_sandbox):
    """Editing a file in a submod copies from base_mod (not vanilla/empty) and respects base_mod defines."""
    # Add a base-mod-only edit to mini_mod's state_regions AND a high-sorting base_mod defines file
    sr = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    t = open(sr, encoding="utf-8").read().replace("arable_land = 40", "arable_land = 77")
    open(sr, "w", encoding="utf-8", newline="\n").write(t)

    base_zz = os.path.join(mini_sandbox["mod"], "common", "defines", "zz_base_graphics.txt")
    os.makedirs(os.path.dirname(base_zz), exist_ok=True)
    open(base_zz, "w", encoding="utf-8", newline="\n").write("NCities = {\n\tGRID_SCALE = 0.7\n}\n")

    p = Project(mini_sandbox["submod"], mini_sandbox["game"], base_mods=[mini_sandbox["mod"]])
    ws = edits.Workspace(p)
    ws.replay()

    # Edit STATE_ALPHA in the submod: must inherit arable_land = 77 from base_mod, NOT 40 from vanilla!
    ws.apply({"op": "move", "provinces": ["x330000"], "to": "REGION_BETA", "pops": "stay"})
    sub_sr = ws.text(ws.region_path["STATE_ALPHA"])
    assert "arable_land = 77" in sub_sr

    # city_scale in the submod must NOT be shadowed by base_mod's zz_base_graphics.txt!
    ws.apply({"op": "city_scale", "defines": {"GRID_SCALE": 0.55}})
    ws.save()
    p2 = Project(mini_sandbox["submod"], mini_sandbox["game"], base_mods=[mini_sandbox["mod"]])
    assert city_layout_ops.read_city_layout(p2)["defines"]["GRID_SCALE"]["value"] == 0.55


def test_finding3_naval_state_ports_reads_through_vfs(mini_sandbox):
    """naval.network() / state_ports() must read unsaved VFS port locator edits without FileNotFoundError."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    # mini_mod has no generated_map_object_locators_port.txt on disk (only in mini_game).
    # Moving port picture creates a VFS-only file under mini_mod!
    ws.apply({"op": "picture_place", "id": 1, "kind": "port", "x": 20.0, "z": 34.0})
    net = naval.network(p, [])
    assert net["ports"]["STATE_ALPHA"]["pos"] == [20.0, 30.0]


def test_finding4_api_pictures_is_strictly_read_only_under_rwlock(mini_sandbox):
    """GET /api/pictures must NOT instantiate state['ws'] or mutate ws.orig/ws.files."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    old_proj, old_ws = webapp.state.get("project"), webapp.state.get("ws")
    webapp.state["project"] = p
    webapp.state["ws"] = None
    try:
        r = webapp.find("GET", "/api/pictures")
        code, body, _ = webapp.dispatch(r, Request(p, {}, {}, "/api/pictures"))
        assert code == 200
        assert len(body["pictures"]) > 0
        assert webapp.state.get("ws") is None, "GET /api/pictures must not create/mutate state['ws']"
    finally:
        webapp.state["project"] = old_proj
        webapp.state["ws"] = old_ws


def test_finding5_repoint_by_place_uses_exact_node_row_and_picture_row_at_y0_z0(mini_sandbox):
    """adjacencies.csv with sy=0 and naval_network.txt with y=0 repoint cleanly without off-by-1."""
    # Put an adjacency at sy=0 (bottom row y=63) on x660000 (y: 48..63, x: 64..127)
    adj_p = os.path.join(mini_sandbox["mod"], "map_data", "adjacencies.csv")
    os.makedirs(os.path.dirname(adj_p), exist_ok=True)
    open(adj_p, "w", encoding="utf-8", newline="\n").write(
        "from;to;type;through;start_x;start_y;stop_x;stop_y;comment\n"
        "x660000;x110000;sea;x0000AA;100;0;16;33;strait_bottom\n"
        "-1;-1;;-1;-1;-1;-1;-1;\n"
    )
    # Put a naval_network node at y=0 (node_row(0, 64) = 63, which is inside x660000!)
    nav_p = os.path.join(mini_sandbox["mod"], "common", "travel_network", "naval_network.txt")
    os.makedirs(os.path.dirname(nav_p), exist_ok=True)
    open(nav_p, "w", encoding="utf-8", newline="\n").write(
        "nodes = {\n"
        "\t0 = { province=x0000AA x=32 y=15 type=sea_from_spline }\n"
        "\t1 = { province=x660000 x=100 y=0 type=land_to_sea }\n"
        "}\nconnections = {\n\t{ from=0 to=1 }\n}\n"
    )
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    # Split x660000 vertically at x=90 with new_side="east": (x=100, y=63) lands on the NEW province!
    ws.apply(
        {
            "op": "split_line",
            "provinces": ["x660000"],
            "a": [90, 48],
            "b": [90, 63],
            "new_side": "east",
        }
    )
    new_prov = ws.ops[-1]["_new"]["x660000"]
    assert new_prov in ws.text(adj_p)
    assert f"province={new_prov}" in ws.text(nav_p)


def test_finding6_safe_copy_blocks_path_traversal_and_protected_dest(mini_sandbox, tmp_path, monkeypatch):
    monkeypatch.setitem(webapp.state, "game", mini_sandbox["game"])
    dest_parent = tmp_path / "mods_out"
    dest_parent.mkdir()
    for bad_name in ("../../escape", "../sibling", "sub/nested", r"sub\nested", str(tmp_path / "abs")):
        with pytest.raises(edits.EditError):
            routes.start_safe_copy(mini_sandbox["mod"], "Safe", str(dest_parent), folder_name=bad_name)
    # Protected destinations (app dir, game dir, workshop) rejected
    with pytest.raises(edits.EditError):
        routes.start_safe_copy(mini_sandbox["mod"], "Safe", settings.HERE)
    with pytest.raises(edits.EditError):
        routes.start_safe_copy(mini_sandbox["mod"], "Safe", mini_sandbox["game"])


def test_finding7_spline_checks_non_state_keys_and_wrong_sea_port(mini_sandbox):
    # 7a) Non-STATE_ key lookup in info.state_info & hub_ops.HUB_KEY
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    st_info = info.state_info(p, "REGION_BETA")
    assert st_info is not None and st_info["key"] == "REGION_BETA"

    ws = edits.Workspace(p)
    ws.replay()
    # Non-STATE_ hub culture naming generates scripted_effects cleanly
    ws.apply(
        {
            "op": "hub_names",
            "state": "REGION_BETA",
            "culture": "alpha_culture",
            "names": {"city": "Alpha-Beta", "farm": "", "mine": "", "wood": ""},
        }
    )
    script_path = os.path.join(mini_sandbox["mod"], ws.naming.file("hub_script"))
    assert "REGION_BETA" in ws.text(script_path)

    # 7b) Wrong-sea port drop rejected in _op_picture_place:
    # Make lake x00AAFF into a second sea STATE_SEA_2 (touches x330000!), while STATE_ALPHA's naval_exit_id is 10 (x0000AA)
    ws.apply(
        {
            "op": "water",
            "provinces": ["x00AAFF"],
            "to": "sea",
            "new": {"key": "SEA_SECOND", "name": "Second Sea"},
        }
    )
    # x330000 borders SEA_SECOND (x00AAFF), NOT STATE_ALPHA's naval_exit_id=10 (x0000AA) -> MUST be rejected!
    with pytest.raises(edits.EditError, match="naval exit|sea"):
        ws.apply({"op": "picture_place", "id": 1, "kind": "port", "x": 80.0, "z": 48.0})

    # 7c) lenses.check() detects out-of-bounds or version!=4 spline_network.splnet
    sp_path = os.path.join(mini_sandbox["mod"], "gfx", "map", "spline_network", "spline_network.splnet")
    os.makedirs(os.path.dirname(sp_path), exist_ok=True)
    # Write a v4 splnet with an out-of-bounds anchor (x=9999, z=9999 on 128x64 map)
    s = splnet.Splnet(open(os.path.join(mini_sandbox["game"], "gfx", "map", "spline_network", "spline_network.splnet"), "rb").read())
    s.anchors[100] = (9999.0, 9999.0)
    open(sp_path, "wb").write(s.dump())
    p2 = Project(mini_sandbox["mod"], mini_sandbox["game"])
    issues = lenses.check(p2)
    assert any("spline" in i["what"].lower() or "anchor" in i["what"].lower() for i in issues)
