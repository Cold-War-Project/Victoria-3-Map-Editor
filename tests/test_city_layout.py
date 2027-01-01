"""Task 1.8: City Layout, Building Scale, Growth & Road Width tests."""

import os

import pytest

from engine import city_layout_ops, edits, test_card, webapp
from engine.project import Project
from engine.registry import Request


def test_read_city_layout_route_and_values(mini_project):
    r = webapp.find("GET", "/api/edit/city_layout")
    assert r is not None
    code, body, _ = webapp.dispatch(r, Request(mini_project, {}, {}, "/api/edit/city_layout"))
    assert code == 200
    assert body["defines"]["GRID_SCALE"]["value"] == 1.1
    assert body["defines"]["MESH_SCALE"]["value"] == 1.0
    assert body["defines"]["GRID_SCALE"]["source_file"] == "common/defines/00_graphics.txt"
    assert body["spline_widths"]["railroad"]["value"] == 2.0
    keys = [c["key"] for c in body["city_types"]]
    assert keys == ["default_city", "default_port"]


def test_city_scale_writes_defines_and_spline_widths_and_test_card(mini_sandbox):
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    ws.apply(
        {
            "op": "city_scale",
            "defines": {
                "MESH_SCALE": 0.5,
                "GRID_SCALE": 0.6,
                "CITY_ROAD_DISTANCE_BIAS": 0.75,
                "CELL_SCORE_ROAD_PENALTY": 25.0,
            },
            "spline_widths": {"railroad": 1.2, "dirtroad": 1.3},
        }
    )

    info = city_layout_ops.read_city_layout(p)
    assert info["defines"]["MESH_SCALE"]["value"] == 0.5
    assert info["defines"]["GRID_SCALE"]["value"] == 0.6
    assert info["defines"]["CITY_ROAD_DISTANCE_BIAS"]["value"] == 0.75
    assert info["spline_widths"]["railroad"]["value"] == 1.2
    assert info["spline_widths"]["dirtroad"]["value"] == 1.3

    # Save & verify test card includes Cities.DrawDebugLines + LIFO undo restores cleanly
    res = ws.save()
    assert any("map_editor_graphics.txt" in f for f in res["files"])
    assert any("00_default.txt" in f for f in res["files"])
    card = test_card.test_card(ws)
    assert "Cities.DrawDebugLines" in card["text"]

    edits.undo_last_save(p)
    after_undo = city_layout_ops.read_city_layout(p)
    assert after_undo["defines"]["GRID_SCALE"]["value"] == 1.1
    assert after_undo["spline_widths"]["railroad"]["value"] == 2.0


def test_city_scale_respects_alphabetical_mod_defines_shadowing(mini_sandbox):
    """When a mod already has common/defines/zz_custom_graphics.txt setting GRID_SCALE,
    city_scale must detect it as winner and edit IT in place so Victoria 3 doesn't shadow our edit!"""
    zz = os.path.join(mini_sandbox["mod"], "common", "defines", "zz_custom_graphics.txt")
    os.makedirs(os.path.dirname(zz), exist_ok=True)
    open(zz, "w", encoding="utf-8", newline="\n").write(
        "NCities = {\n\tGRID_SCALE = 0.8\n\tMESH_SCALE = 0.9\n}\n"
    )

    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    info0 = city_layout_ops.read_city_layout(p)
    assert info0["defines"]["GRID_SCALE"]["value"] == 0.8
    assert info0["defines"]["GRID_SCALE"]["source_file"] == "common/defines/zz_custom_graphics.txt"

    ws = edits.Workspace(p)
    ws.replay()
    ws.apply({"op": "city_scale", "defines": {"GRID_SCALE": 0.55}})
    ws.save()

    # Reload fresh Project: 0.55 MUST win (not shadowed by zz_custom_graphics.txt!)
    p2 = Project(mini_sandbox["mod"], mini_sandbox["game"])
    info1 = city_layout_ops.read_city_layout(p2)
    assert info1["defines"]["GRID_SCALE"]["value"] == 0.55
    assert info1["defines"]["GRID_SCALE"]["source_file"] == "common/defines/zz_custom_graphics.txt"
    assert "GRID_SCALE = 0.55" in open(zz, encoding="utf-8").read()


def test_city_type_growth_single_and_bulk_and_validation(mini_sandbox):
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    # Invalid bounds rejected cleanly
    with pytest.raises(edits.EditError):
        ws.apply({"op": "city_scale", "defines": {"MESH_SCALE": 99.0}})
    with pytest.raises(edits.EditError):
        ws.apply({"op": "city_scale", "spline_widths": {"naval_route": 1.0}})
    with pytest.raises(edits.EditError):
        ws.apply({"op": "city_type_growth", "keys": ["default_city"], "min_residential_buildings": 200, "max_residential_buildings": 50})
    with pytest.raises(edits.EditError):
        ws.apply({"op": "city_type_growth", "keys": ["default_city"], "offsets": {"mid_building_offsets": {"position": 2.5}}})

    # Valid bulk apply_to_type="city" + tighten jitter
    ws.apply(
        {
            "op": "city_type_growth",
            "apply_to_type": "city",
            "min_residential_buildings": 4,
            "max_residential_buildings": 100,
            "max_residence_points": 140,
            "offsets": {
                "mid_building_offsets": {"position": 0.05, "rotation": 4.0},
                "poor_building_offsets": {"position": 0.05},
            },
        }
    )
    info = city_layout_ops.read_city_layout(p)
    by_k = {c["key"]: c for c in info["city_types"]}
    assert by_k["default_city"]["min_residential_buildings"] == 4
    assert by_k["default_city"]["max_residential_buildings"] == 100
    assert by_k["default_city"]["max_residence_points"] == 140
    assert by_k["default_city"]["offsets"]["mid_building_offsets"]["position"] == 0.05
    assert by_k["default_city"]["offsets"]["poor_building_offsets"]["position"] == 0.05
    # default_port untouched!
    assert by_k["default_port"]["max_residential_buildings"] == 40
