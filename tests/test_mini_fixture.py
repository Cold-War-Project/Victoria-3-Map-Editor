"""Verify the checked-in synthetic 128x64 mini_game / mini_mod / mini_submod fixture runs
100% offline with zero Victoria 3 installation and zero skipped tests."""

import os

from PIL import Image

from engine import edits
from engine.splnet import Splnet


def test_mini_fixture_loads_offline(mini_project, mini_sandbox):
    p = mini_project
    assert p.name == "Mini Mod"
    # Verify non-vanilla 128x64 dimensions
    with Image.open(p.file("map_data/provinces.png")) as im:
        assert im.size == (128, 64)
    # States: STATE_ALPHA (standard), REGION_BETA (non-STATE_ key), STATE_MINI_SEA (in 01_custom_seas.txt)
    assert set(p.states.keys()) == {"STATE_ALPHA", "REGION_BETA", "STATE_MINI_SEA"}
    assert p.states["STATE_MINI_SEA"]["file"] == "01_custom_seas.txt"
    assert p.states["STATE_MINI_SEA"]["is_sea"] is True
    assert p.seas == {"x0000AA"}
    assert p.lakes == {"x00AAFF"}
    # Countries: 3-char AAA + 4-char BBBB
    assert set(p.countries.keys()) == {"AAA", "BBBB"}
    # Split state ownership
    assert p.province_owner["x110000"] == "AAA"
    assert p.province_owner["x220000"] == "AAA"
    assert p.province_owner["x330000"] == "BBBB"
    assert p.province_owner["x440000"] == "BBBB"
    assert p.province_owner["x550000"] == "BBBB"
    assert p.province_owner["x660000"] == "BBBB"
    # Multi-file buildings exist
    bfiles = [os.path.basename(x) for x in p.folder_files("common/history/buildings")]
    assert bfiles == ["00_buildings.txt", "01_extra_buildings.txt"]
    # Valid version 4 splnet
    sp_path = p.file("gfx/map/spline_network/spline_network.splnet")
    assert sp_path is not None
    with open(sp_path, "rb") as f:
        sp = Splnet(f.read())
    assert sp.version == 4
    assert len(sp.anchors) == 6
    assert len(sp.strips) == 3
    # Localization
    assert p.loc["STATE_ALPHA"] == "Alpha"
    assert p.loc["AAA"] == "Alphia"
    # Defines, spline styles, city types exist
    assert p.file("common/defines/00_graphics.txt") is not None
    assert p.file("gfx/map/spline_network/spline_styles/00_default.txt") is not None
    assert p.file("gfx/map/city_data/city_types/default_city.txt") is not None
    # Submod exists on disk with trailing comma metadata
    assert os.path.isfile(os.path.join(mini_sandbox["submod"], ".metadata", "metadata.json"))


def test_mini_workspace_basic_op(mini_ws):
    mini_ws.apply({"op": "move", "provinces": ["x330000"], "to": "REGION_BETA", "pops": "share"})
    assert mini_ws.pstate["x330000"] == "REGION_BETA"
    assert mini_ws.changed_files()
    mini_ws.undo()
    assert mini_ws.pstate["x330000"] == "STATE_ALPHA"
    assert edits.editable(mini_ws.p)[0] is True
