"""Task 1.1: Dynamic map_h & exact coordinate unification tests."""

import os
import re

import numpy as np
from PIL import Image

from engine import coords, terrain
from engine.project import Project


def test_no_hardcoded_3616_in_engine():
    engine_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine")
    hits = []
    for fname in sorted(os.listdir(engine_dir)):
        if not fname.endswith(".py"):
            continue
        text = open(os.path.join(engine_dir, fname), encoding="utf-8").read()
        if "3616" in text or re.search(r"\bMAP_H\b", text):
            hits.append(fname)
    assert hits == [], f"Found leftover 3616 or MAP_H references in engine/: {hits}"


def test_coord_formulas_boundaries():
    for H in (64, 3616):
        # game_z: y=0 -> H, y=H-1 -> 1, round-trip exact
        assert coords.game_z(0, H) == H
        assert coords.game_z(H - 1, H) == 1
        assert coords.game_z(coords.game_z(17.5, H), H) == 17.5

        # picture_row: clamp(floor(H - z), 0, H - 1)
        assert coords.picture_row(H, H) == 0
        assert coords.picture_row(H + 5, H) == 0
        assert coords.picture_row(1.0, H) == H - 1
        assert coords.picture_row(0.0, H) == H - 1
        assert coords.picture_row(0.1, H) == H - 1
        assert coords.picture_row(H - 16.0, H) == 16
        assert coords.picture_row(H - 16.2, H) == 16

        # node_row: strictly H - 1 - int(z) for naval_network.txt
        assert coords.node_row(0, H) == H - 1
        assert coords.node_row(H - 1, H) == 0
        assert coords.node_row(coords.node_row(15, H), H) == 15


def test_project_reads_dynamic_map_dimensions(mini_project):
    assert mini_project.map_w == 128
    assert mini_project.map_h == 64


def test_towns_and_ops_use_dynamic_map_h(mini_project, mini_ws):
    towns = terrain.towns(mini_project)
    by_state = {t["state"]: t for t in towns}
    # STATE_ALPHA city is at (16, z=48) on H=64 -> y = 64 - 48 = 16
    assert by_state["STATE_ALPHA"]["x"] == 16.0
    assert by_state["STATE_ALPHA"]["y"] == 16.0
    assert by_state["REGION_BETA"]["x"] == 112.0
    assert by_state["REGION_BETA"]["y"] == 16.0

    # Road hub anchor coordinates on H=64
    hubs = mini_ws.road_hubs("STATE_ALPHA")
    assert hubs["city"][1] == (16.0, 16.0)

    # Strait endpoints on H=64
    mini_ws.apply(
        {
            "op": "strait_ends",
            "type": "sea",
            "start": [16, 20],
            "stop": [64, 50],
        }
    )
    adj_text = mini_ws.text(mini_ws.p.file("map_data/adjacencies.csv"))
    assert ";16;44;64;14;" in adj_text


def test_terrain_dynamic_resampling(mini_sandbox):
    """Heightmap & rivers of non-2x custom dimensions resample cleanly to (map_w, map_h)."""
    game_dir = mini_sandbox["game"]
    # Replace heightmap with 1x (128x64) and rivers with 2x (256x128)
    hm = np.full((64, 128), 7500, dtype=np.uint16)
    Image.fromarray(hm).save(os.path.join(game_dir, "map_data", "heightmap.png"), "PNG")
    riv = np.full((128, 256), 255, dtype=np.uint8)
    riv[64:, :128] = 254
    img = Image.fromarray(riv, mode="P")
    img.putpalette([i % 256 for i in range(768)])
    img.save(os.path.join(game_dir, "map_data", "rivers.png"), "PNG")

    p = Project(mini_sandbox["mod"], game_dir)
    h = terrain.heights(p)
    r = terrain.rivers(p)
    assert h.shape == (64, 128)
    assert r.shape == (64, 128)
    assert abs(float(h[10, 10]) - 7500.0) < 1.0
    assert int(r[40, 10]) == 254
