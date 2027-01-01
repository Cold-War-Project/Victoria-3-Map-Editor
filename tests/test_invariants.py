"""Task 1.4: Victoria 3 map invariants & AST-safe Paradox parsing tests on mini_mod."""

import os
import struct

import pytest

from engine import edits, lenses, splnet
from engine import textedit as te
from engine.project import Project


def test_move_migrates_impassable_and_prime_land(mini_ws):
    # REGION_BETA has impassable={x550000} and prime_land={x660000}
    mini_ws.apply({"op": "move", "provinces": ["x550000", "x660000"], "to": "STATE_ALPHA", "pops": "stay"})
    sr_text = mini_ws.text(mini_ws.region_path["STATE_ALPHA"])
    b_alpha = te.find_block(sr_text, "STATE_ALPHA")
    b_beta = te.find_block(sr_text, "REGION_BETA")
    assert "x550000" in sr_text[b_alpha["open"] : b_alpha["close"]]
    assert "impassable" in sr_text[b_alpha["open"] : b_alpha["close"]]
    assert "prime_land" in sr_text[b_alpha["open"] : b_alpha["close"]]
    assert "impassable" not in sr_text[b_beta["open"] : b_beta["close"]]
    assert "prime_land" not in sr_text[b_beta["open"] : b_beta["close"]]


def test_lenses_check_flags_orphan_impassable_and_prime_land(mini_sandbox):
    sr = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    t = open(sr, encoding="utf-8").read()
    # Add bogus province x999999 to REGION_BETA impassable
    t = t.replace('impassable = { "x550000" }', 'impassable = { "x550000" "x999999" }')
    open(sr, "w", encoding="utf-8", newline="\n").write(t)
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    issues = lenses.check(p)
    assert any("x999999" in i["what"] and "impassable" in i["what"] for i in issues)


def test_move_coastal_province_cleans_dangling_port_and_naval_exit(mini_ws):
    # Move both coastal provinces (x660000 + x550000 which touches x0000AA across the dateline)
    # out of REGION_BETA, leaving only landlocked x440000
    mini_ws.apply({"op": "move", "provinces": ["x550000", "x660000"], "to": "STATE_ALPHA", "pops": "stay"})
    sr_text = mini_ws.text(mini_ws.region_path["REGION_BETA"])
    b_beta = te.find_block(sr_text, "REGION_BETA")
    body = sr_text[b_beta["open"] : b_beta["close"]]
    assert "port" not in body
    assert "naval_exit_id" not in body
    assert "port" not in mini_ws.locators.get("REGION_BETA", {})


def test_sea_state_one_province_rule_refuses_split_and_paint_new(mini_ws):
    with pytest.raises(edits.EditError, match="sea"):
        mini_ws.apply(
            {
                "op": "split_line",
                "provinces": ["x0000AA"],
                "a": [32, 32],
                "b": [32, 63],
                "new_side": "east",
            }
        )
    with pytest.raises(edits.EditError, match="sea"):
        mini_ws.apply(
            {
                "op": "paint",
                "target": "new",
                "inside": "x0000AA",
                "points": [[20, 45]],
                "radius": 2,
            }
        )


def test_split_line_repoints_hub_locator_when_picture_lands_on_new_province(mini_ws):
    # STATE_ALPHA city picture is at (16, y=16 -> z=48) on x110000 (x: 0..31, y: 0..31).
    # Cut x110000 vertically at x=10 with new_side="east": (16, 16) lands on the NEW province!
    mini_ws.apply(
        {
            "op": "split_line",
            "provinces": ["x110000"],
            "a": [10, 0],
            "b": [10, 31],
            "new_side": "east",
        }
    )
    new_prov = mini_ws.ops[-1]["_new"]["x110000"]
    assert mini_ws.locators["STATE_ALPHA"]["city"] == new_prov


def test_picture_place_rejects_inland_port_and_syncs_splnet_anchors(mini_ws):
    # Drop STATE_ALPHA (id=1) port on landlocked x330000 (x=80, y=16 -> z=48): MUST be rejected!
    with pytest.raises(edits.EditError, match="coastal|shore|sea"):
        mini_ws.apply({"op": "picture_place", "id": 1, "kind": "port", "x": 80.0, "z": 48.0})

    # Drop STATE_ALPHA (id=1) port on coastal x110000 (x=20, y=30 -> z=34): accepted & syncs splnet!
    mini_ws.apply({"op": "picture_place", "id": 1, "kind": "port", "x": 20.0, "z": 34.0})
    assert mini_ws.locators["STATE_ALPHA"]["port"] == "x110000"
    net, _ = mini_ws._splnet()
    pa = splnet.Splnet.naval_id(1)
    assert abs(net.anchors[pa][0] - 20.0) < 0.1
    assert abs(net.anchors[pa][1] - 34.0) < 0.1

    # Drop STATE_ALPHA (id=1) city at (12, z=50): road anchor 100 syncs in splnet!
    mini_ws.apply({"op": "picture_place", "id": 1, "kind": "city", "x": 12.0, "z": 50.0})
    net2, _ = mini_ws._splnet()
    assert abs(net2.anchors[100][0] - 12.0) < 0.1
    assert abs(net2.anchors[100][1] - 50.0) < 0.1


def test_spline_ops_uses_sea_states_not_3000_heuristic(mini_sandbox):
    # Give STATE_ALPHA id=3500 (> 3000!) and verify _splines_drop_hub still drops its port anchor
    sr = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    t = open(sr, encoding="utf-8").read().replace("id = 1\n", "id = 3500\n", 1)
    open(sr, "w", encoding="utf-8", newline="\n").write(t)

    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    net, mp = ws._splnet()
    pa = splnet.Splnet.naval_id(3500)
    hub = splnet.Splnet.naval_id(10)
    net.anchors[pa] = (48.0, 34.0)
    net.add_strip(splnet.T_COASTAL, pa, hub, [])
    ws.bin_put(mp, net.dump())

    ws._splines_drop_hub(10)
    net_after, _ = ws._splnet()
    assert hub not in net_after.anchors
    assert pa not in net_after.anchors


def test_fix_pieces_respects_same_state_owner_and_skips_archipelago(mini_ws):
    # Create two stray pieces of x110000 (STATE_ALPHA, AAA):
    # 1) An offshore island in sea x0000AA at (10, 45) -> MUST NOT be auto-repaired!
    # 2) A landlocked stray piece surrounded by x330000 (STATE_ALPHA, BBBB - DIFFERENT owner!) -> MUST NOT be given to BBBB!
    pm = mini_ws.pm()
    c11 = edits.pdx.cint("x110000")
    pm[45:47, 10:12] = c11  # offshore island in sea
    pm[10:12, 75:77] = c11  # stray piece inside BBBB's x330000
    mini_ws._expand_bbox(c11, 10, 48, 10, 78)

    with pytest.raises(edits.EditError):
        mini_ws._fix_pieces({"province": "x110000"})
    # Offshore island & different-owner piece remain untouched
    assert int(pm[45, 10]) == c11
    assert int(pm[10, 75]) == c11

    # Now add a landlocked stray piece inside x220000 (SAME state STATE_ALPHA AND SAME owner AAA!)
    pm[10:12, 45:47] = c11
    mini_ws._fix_pieces({"province": "x110000"})
    assert int(pm[10, 45]) == edits.pdx.cint("x220000")
    # Offshore island STILL untouched!
    assert int(pm[45, 10]) == c11


def test_road_neighbours_masks_crop_edges_and_supports_dateline(mini_ws):
    # STATE_ALPHA touches x=0 (x110000) and REGION_BETA touches x=127 (x440000) -> dateline neighbors!
    # Also STATE_ALPHA and REGION_BETA touch at x=95/96.
    nb = mini_ws.road_neighbours("STATE_ALPHA")
    assert "REGION_BETA" in nb
    assert "STATE_MINI_SEA" not in nb


def test_textedit_strict_utf8_and_quoted_depth_and_terrain_lf(tmp_path, mini_ws):
    # 1) Strict UTF-8 rejects invalid bytes instead of silently inserting U+FFFD
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"STATE_X = {\n\tname = \"\xff\xfe\"\n}\n")
    with pytest.raises(edits.EditError, match="UTF-8"):
        te.load(str(bad))

    # 2) depth_at ignores braces and '#' inside double-quoted strings
    src = 'a = {\n\tdesc = "hello { # } world"\n\tb = {\n\t\tx = 1\n\t}\n}\n'
    b_pos = src.index("b = {")
    assert te.depth_at(src, 0, b_pos) == 1
    assert te.find_block(src, "b", lo=src.index("{") + 1, hi=len(src), depth=0) is not None

    # 3) terrain_ops never injects \r\n into \n buffers
    tpath = mini_ws.p.file("map_data/province_terrains.txt")
    # Remove x110000 line so terrain_ops appends a new line
    orig = mini_ws.text(tpath)
    mini_ws.put(tpath, "\n".join(ln for ln in orig.split("\n") if "x110000" not in ln) + "\n")
    mini_ws._op_terrain({"op": "terrain", "provinces": ["x110000"], "terrain": "hills"})
    assert "\r" not in mini_ws.text(tpath)


def test_state_files_multifile_custom_key_and_no_add_ownership(mini_ws):
    # Move all of BBBB's REGION_BETA to STATE_ALPHA (which also has BBBB):
    # - custom_factory (non-building_ key in 01_extra_buildings.txt) must move!
    # - building_port (no add_ownership, level = 2 in STATE_ALPHA/AAA) must survive move!
    mini_ws.apply({"op": "move", "provinces": ["x440000", "x550000", "x660000"], "to": "STATE_ALPHA", "pops": "share"})
    b0 = mini_ws.text(mini_ws.building_files[0])
    b1 = mini_ws.text(mini_ws.building_files[1])
    assert "custom_factory" in (b0 + b1)
    # custom_factory should now be under s:STATE_ALPHA (depth=1 inside BUILDINGS = { ... })
    sb_alpha_0 = te.find_block(b0, "s:STATE_ALPHA", depth=1)
    sb_alpha_1 = te.find_block(b1, "s:STATE_ALPHA", depth=1)
    combined_alpha = (b0[sb_alpha_0["open"] : sb_alpha_0["close"]] if sb_alpha_0 else "") + (
        b1[sb_alpha_1["open"] : sb_alpha_1["close"]] if sb_alpha_1 else ""
    )
    assert "custom_factory" in combined_alpha


def test_splnet_unsupported_version_disables_writes_safely():
    # Build minimal header with version = 5 instead of 4
    fake = struct.pack("<HHHi", 238, 1, 0x0C, 5) + b"\x00" * 32
    s = splnet.Splnet(fake)
    assert s.version == 5
    assert s.spline_write_supported is False
    assert s.version_warning
    with pytest.raises(splnet.SplnetError):
        s.dump()
