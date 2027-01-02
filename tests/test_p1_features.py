"""Pass 2 P1 regression tests: hillshade, dateline/axis knife, port avoid-city, naval density, merge_many, validator warnings."""

import os

import numpy as np
import pytest
from PIL import Image

from engine import edits, lenses, project, routes, splnet, terrain, webapp
from engine.errors import EditError
from engine.pdx import cid, cint
from engine.registry import Request


def test_hillshade_png_route_returns_neutral_greyscale(mini_project):
    r = webapp.find("GET", "/map/hillshade.png")
    assert r is not None
    code, body, ct = webapp.dispatch(r, Request(mini_project, {}, {}, "/map/hillshade.png"))
    assert code == 200
    assert ct == "image/png"
    import io

    img = Image.open(io.BytesIO(body))
    assert img.mode == "L"
    assert img.size == (mini_project.map_w, mini_project.map_h)
    arr = np.asarray(img)
    # Neutral light greyscale (never black mud under multiply)
    assert arr.min() >= 140
    assert arr.mean() >= 200


def test_straight_knife_vertical_line_north_south_no_degeneracy(mini_sandbox):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    prov = p.states["STATE_ALPHA"]["provinces"][0]
    ys, xs = np.where(ws.pm() == cint(prov))
    mid_x = int(round(float(xs.mean())))
    y0, y1 = int(ys.min()), int(ys.max())
    before_n = len(p.province_state)
    # Perfectly vertical cut line (dx == 0) with new_side="north" must still split cleanly!
    ws.apply({"op": "split_line", "provinces": [prov], "a": [mid_x, y0 - 1], "b": [mid_x, y1 + 1], "new_side": "north"})
    # Verify a new province was created
    assert len(ws.pstate) == before_n + 1


def test_port_suggest_avoids_city_province_when_free_coast_exists(mini_sandbox):
    # Make STATE_ALPHA have two coastal provinces: city (x110000) and x220000, remove existing port
    sr_path = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    sr = open(sr_path, encoding="utf-8-sig").read().replace('    port = "x220000"\n', "").replace('    farm = "x220000"\n', "")
    with open(sr_path, "w", encoding="utf-8-sig") as f:
        f.write(sr)
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    sug = ws.port_suggest("STATE_ALPHA")
    assert sug["pick"] is not None
    # If multiple coastal provinces touch sea, port_suggest must avoid stacking onto city x110000
    coastal_provs = [c["province"] for c in sug["coast"]]
    if len(coastal_provs) > 1 and "x110000" in coastal_provs:
        assert sug["pick"]["province"] != "x110000"


def test_validator_warns_artificial_canal_without_building_and_missing_port_loc(mini_sandbox):
    st_dir = os.path.join(mini_sandbox["mod"], "common", "strait_definitions")
    os.makedirs(st_dir, exist_ok=True)
    with open(os.path.join(st_dir, "00_test_canals.txt"), "w", encoding="utf-8-sig") as f:
        f.write('canal_welland_test = {\n\ttype = artificial\n}\n')
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    # Ensure loc is non-empty without HUB_NAME_STATE_ALPHA_port
    p.loc.pop("HUB_NAME_STATE_ALPHA_port", None)
    p.loc["STATE_ALPHA"] = "Alpha"
    issues = lenses.check(p)
    assert any("canal_welland_test" in i["what"] and i["severity"] == "warning" for i in issues)
    assert any("HUB_NAME_STATE_ALPHA_port" in i["what"] and i["severity"] == "warning" for i in issues)


def test_naval_splines_density_resamples_and_preserves_one_hub_per_sea(mini_sandbox):
    p0 = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    sn_path = os.path.join(mini_sandbox["mod"], "gfx", "map", "spline_network", "spline_network.splnet")
    os.makedirs(os.path.dirname(sn_path), exist_ok=True)
    # Sea state STATE_MINI_SEA has id=10; port of STATE_ALPHA has id=1
    sea_hub = splnet.Splnet.naval_id(10)
    port_hub = splnet.Splnet.naval_id(1)
    sn = splnet.Splnet.__new__(splnet.Splnet)
    sn.version = 4
    sn.spline_write_supported = True
    sn.version_warning = None
    sn.anchors = {
        sea_hub: (10.0, 20.0),
        port_hub: (70.0, 20.0),  # 60 px away
    }
    sn.strips = {}
    sn.lookup = {}
    sn.add_strip(splnet.T_COASTAL, port_hub, sea_hub, [(40.0, 20.0)])  # 1 midpoint originally
    with open(sn_path, "wb") as f:
        f.write(sn.dump())

    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.apply({"op": "naval_splines_density", "provinces": ["x0000AA"], "spacing": 10})
    ws.save()

    after = splnet.Splnet(open(sn_path, "rb").read())
    # Still strictly 1 sea hub anchor for sea state 10 (no duplicate sea hubs!)
    sea_hubs = [a for a in after.anchors if not (a & splnet.MID) and (a & splnet.NAVAL) and ((a & 0x7FFFFF) // 100) == 10]
    assert sea_hubs == [sea_hub]
    # Strip now has ~5 interior midpoints (60px / 10px - 1 = 5) instead of 1
    assert len(after.strips) == 1
    pts = next(iter(after.strips.values()))
    assert pts[0] == min(port_hub, sea_hub) and pts[-1] == max(port_hub, sea_hub)
    assert len(pts) >= 6  # 2 endpoints + >=4 midpoints


def test_sea_lanes_rebuild_increases_node_density_and_keeps_harbors(mini_sandbox):
    nav_dir = os.path.join(mini_sandbox["mod"], "common", "travel_network")
    os.makedirs(nav_dir, exist_ok=True)
    nav_path = os.path.join(nav_dir, "naval_network.txt")
    # Build minimal valid naval_network.txt with 1 sea node, 1 sea_from_spline, 1 harbor
    with open(nav_path, "w", encoding="utf-8-sig") as f:
        f.write(
            "nodes = {"
            " {\nprovince=x0000AA x=20 y=10 type=sea\t}"
            " {\nprovince=x0000AA x=22 y=10 type=sea_from_spline\t}"
            " {\nprovince=x220000 x=20 y=15 type=harbor\t}"
            " }\n"
            "connections = { {\nfrom=0 to=1 \t} {\nfrom=0 to=2 \t} }\n"
        )
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.apply({"op": "sea_lanes_rebuild", "provinces": ["x0000AA"], "spacing": 4})
    ws.save()

    t = open(nav_path, encoding="utf-8-sig").read()
    assert "type=sea_from_spline" in t
    assert "type=harbor" in t
    # 4 px lattice over x0000AA produces many more sea nodes than 1
    assert t.count("type=sea\t") > 2


def test_merge_many_and_preview_unresolved_ref_warning(mini_sandbox):
    # Add a third land state and a leftover script reference to REGION_BETA
    ev_dir = os.path.join(mini_sandbox["mod"], "common", "character_templates")
    os.makedirs(ev_dir, exist_ok=True)
    with open(os.path.join(ev_dir, "00_test_chars.txt"), "w", encoding="utf-8-sig") as f:
        f.write("test_char = {\n\thome_region = REGION_BETA\n}\n")

    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.apply({"op": "merge_many", "from": ["REGION_BETA"], "into": "STATE_ALPHA"})
    prev = ws.preview()
    assert any("REGION_BETA" in i["what"] and "00_test_chars.txt" in i["what"] and i["severity"] == "warning" for i in prev["new_problems"])
    ws.save()
    p2 = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    assert "REGION_BETA" not in p2.states
    assert "x440000" in p2.states["STATE_ALPHA"]["provinces"]


def test_strait_rejects_duplicate_land_endpoints(mini_sandbox):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    seas = sorted(p.seas)
    if len(seas) < 2:
        lake = sorted(p.lakes)[0]
        ws.apply({"op": "water", "provinces": [lake], "to": "sea", "new": {"key": "STATE_LAKE_TWO", "name": "Lake Two"}})
        seas = sorted(p.seas)
    s1, s2 = seas[0], seas[1]
    land_provs = sorted(pid for pid in p.province_state if pid not in p.seas and pid not in p.lakes)
    l1, l2 = land_provs[0], land_provs[1]
    with pytest.raises(EditError, match="two different land provinces"):
        ws.apply(
            {
                "op": "strait",
                "from": s1,
                "to": s2,
                "kind": "natural",
                "name": "Narrow Channel",
                "start": [10, 10],
                "stop": [20, 10],
                "land": [l1, l1],
            }
        )
    # Distinct land endpoints succeed
    ws.apply(
        {
            "op": "strait",
            "from": s1,
            "to": s2,
            "kind": "natural",
            "name": "Narrow Channel",
            "start": [10, 10],
            "stop": [20, 10],
            "land": [l1, l2],
        }
    )
