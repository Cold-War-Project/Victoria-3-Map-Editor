"""Generate the checked-in ~100 KB synthetic CI fixtures:
  tests/fixtures/mini_game/
  tests/fixtures/mini_mod/
  tests/fixtures/mini_submod/

Every file uses hand-worked expected values on a non-vanilla 128x64 map (H=64) so any
leftover 3616 hardcode or off-by-1 coordinate bug fails immediately without needing a
Victoria 3 installation.

Run from repo root:
    .venv\\Scripts\\python tests/tools/build_mini_fixtures.py
"""

import os
import shutil
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.splnet import MID, NAVAL, T_COASTAL, Splnet, lookup_key  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
MINI_GAME = os.path.join(FIXTURES, "mini_game")
MINI_MOD = os.path.join(FIXTURES, "mini_mod")
MINI_SUBMOD = os.path.join(FIXTURES, "mini_submod")

W, H = 128, 64


def write_text(base, rel, content, bom=False):
    p = os.path.join(base, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    enc = "utf-8-sig" if bom else "utf-8"
    with open(p, "w", encoding=enc, newline="\n") as f:
        f.write(content)


def write_bytes(base, rel, data):
    p = os.path.join(base, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


def build_provinces_png(base):
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    # Top row land (y: 0..31)
    arr[0:32, 0:32] = (0x11, 0x00, 0x00)  # x110000: STATE_ALPHA (AAA, coastal, touches x=0)
    arr[0:32, 32:64] = (0x22, 0x00, 0x00)  # x220000: STATE_ALPHA (AAA, coastal, port)
    arr[0:32, 64:96] = (0x33, 0x00, 0x00)  # x330000: STATE_ALPHA (BBBB, landlocked, borders lake)
    arr[0:32, 96:128] = (0x44, 0x00, 0x00)  # x440000: REGION_BETA (BBBB, landlocked, touches x=127)
    # Bottom-left sea (y: 32..63, x: 0..63)
    arr[32:64, 0:64] = (0x00, 0x00, 0xAA)  # x0000AA: STATE_MINI_SEA
    # Middle-right lake (y: 32..47, x: 64..95)
    arr[32:48, 64:96] = (0x00, 0xAA, 0xFF)  # x00AAFF: lake
    # Middle-far-right impassable (y: 32..47, x: 96..127)
    arr[32:48, 96:128] = (0x55, 0x00, 0x00)  # x550000: REGION_BETA (BBBB, impassable)
    # Bottom-right prime_land coastal (y: 48..63, x: 64..127)
    arr[48:64, 64:128] = (0x66, 0x00, 0x00)  # x660000: REGION_BETA (BBBB, prime_land, coastal, port)
    p = os.path.join(base, "map_data", "provinces.png")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    Image.fromarray(arr, "RGB").save(p, "PNG")


def build_heightmap_and_rivers(base):
    # 256x128 16-bit heightmap (2x provinces.png)
    hm = np.full((H * 2, W * 2), 6000, dtype=np.uint16)
    hm[64:128, 0:128] = 1000  # sea low
    hm[64:96, 128:192] = 2000  # lake low
    hm[64:96, 192:256] = 22000  # impassable mountains high
    p_hm = os.path.join(base, "map_data", "heightmap.png")
    Image.fromarray(hm).save(p_hm, "PNG")

    # 128x64 palette rivers.png (255=land, 254=water, 3=river)
    riv = np.full((H, W), 255, dtype=np.uint8)
    riv[32:64, 0:64] = 254
    riv[32:48, 64:96] = 254
    riv[4:32, 20] = 3
    img = Image.fromarray(riv, mode="P")
    pal = [i % 256 for i in range(768)]
    img.putpalette(pal)
    img.save(os.path.join(base, "map_data", "rivers.png"), "PNG")


def build_splnet_bytes():
    s = Splnet.__new__(Splnet)
    s.version = 4
    s.anchors = {}
    s.strips = {}
    s.lookup = {}
    # Land city anchors: STATE_ALPHA (id=1 -> 100) at (16, z=48), REGION_BETA (id=2 -> 200) at (112, z=48)
    a_alpha = 100
    a_beta = 200
    mid_road = MID | 1
    s.anchors[a_alpha] = (16.0, 48.0)
    s.anchors[a_beta] = (112.0, 48.0)
    s.anchors[mid_road] = (64.0, 48.0)
    road_strip = (1 << 8) | 1  # railway (type 1)
    s.strips[road_strip] = [a_alpha, mid_road, a_beta]
    s.lookup[lookup_key(a_alpha, a_beta, 1)] = [road_strip]

    # Naval anchors: STATE_MINI_SEA (id=10 -> NAVAL|1000) at (32, z=16)
    # STATE_ALPHA port (id=1 -> NAVAL|100) at (48, z=34)
    # REGION_BETA port (id=2 -> NAVAL|200) at (66, z=8)
    n_sea = NAVAL | 1000
    n_alpha = NAVAL | 100
    n_beta = NAVAL | 200
    s.anchors[n_sea] = (32.0, 16.0)
    s.anchors[n_alpha] = (48.0, 34.0)
    s.anchors[n_beta] = (66.0, 8.0)

    c1 = (2 << 8) | T_COASTAL
    c2 = (3 << 8) | T_COASTAL
    s.strips[c1] = [n_alpha, n_sea]
    s.lookup[lookup_key(n_alpha, n_sea, T_COASTAL)] = [c1]
    s.strips[c2] = [n_beta, n_sea]
    s.lookup[lookup_key(n_beta, n_sea, T_COASTAL)] = [c2]
    return s.dump()


def locator_file(name, entries):
    blocks = []
    for sid, x, z in entries:
        blocks.append(
            f"\t\t{{\n"
            f"\t\t\tid={sid}\n"
            f"\t\t\tposition={{ {x:.6f} 0.000000 {z:.6f} }}\n"
            f"\t\t\trotation={{ -0.000000 -0.000000 -0.000000 1.000000 }}\n"
            f"\t\t\tscale={{ 1.000000 1.000000 1.000000 }}\n"
            f"\t\t}}\n"
        )
    return (
        f"game_object_locator={{\n"
        f'\tname="{name}"\n'
        f"\tclamp_to_water_level=no\n"
        f"\trender_under_water=no\n"
        f"\tgenerated_content=yes\n"
        f'\tlayer="city_layer"\n'
        f"\tinstances={{\n"
        + "".join(blocks)
        + "\t}\n}\n"
    )


def build_all():
    for d in (MINI_GAME, MINI_MOD, MINI_SUBMOD):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d, exist_ok=True)

    # ---------- mini_game ----------
    build_provinces_png(MINI_GAME)
    build_heightmap_and_rivers(MINI_GAME)

    write_text(
        MINI_GAME,
        "map_data/default.map",
        (
            'provinces = "provinces.png"\n'
            'rivers = "rivers.png"\n'
            'topology = "heightmap.png"\n'
            'adjacencies = "adjacencies.csv"\n'
            "sea_starts = { x0000AA }\n"
            "lakes = { x00AAFF }\n"
        ),
    )

    write_text(
        MINI_GAME,
        "map_data/province_terrains.txt",
        (
            'x110000="plains"\n'
            'x220000="plains"\n'
            'x330000="forest"\n'
            'x440000="hills"\n'
            'x550000="mountain"\n'
            'x660000="plains"\n'
            'x0000AA="ocean"\n'
            'x00AAFF="lakes"\n'
        ),
    )

    write_text(
        MINI_GAME,
        "map_data/adjacencies.csv",
        (
            "from;to;type;through;start_x;start_y;stop_x;stop_y;comment\n"
            "x110000;x660000;sea;x0000AA;16;33;64;8;strait_mini_channel\n"
            "-1;-1;;-1;-1;-1;-1;-1;\n"
        ),
    )

    write_text(
        MINI_GAME,
        "map_data/state_regions/00_states.txt",
        (
            "STATE_ALPHA = {\n"
            "    id = 1\n"
            '    subsistence_building = "building_subsistence_farms"\n'
            '    provinces = { "x110000" "x220000" "x330000" }\n'
            '    city = "x110000"\n'
            '    port = "x220000"\n'
            '    farm = "x220000"\n'
            '    mine = "x110000"\n'
            '    wood = "x330000"\n'
            "    arable_land = 40\n"
            '    arable_resources = { "bg_wheat_farms" }\n'
            "    capped_resources = {\n"
            "        bg_coal_mining = 20\n"
            "        bg_logging = 10\n"
            "    }\n"
            "    naval_exit_id = 10\n"
            '    traits = { "state_trait_fertile" }\n'
            "}\n\n"
            "REGION_BETA = {\n"
            "    id = 2\n"
            '    subsistence_building = "building_subsistence_farms"\n'
            '    provinces = { "x440000" "x550000" "x660000" }\n'
            '    impassable = { "x550000" }\n'
            '    prime_land = { "x660000" }\n'
            '    city = "x440000"\n'
            '    port = "x660000"\n'
            '    farm = "x660000"\n'
            '    mine = "x440000"\n'
            '    wood = "x550000"\n'
            "    arable_land = 30\n"
            '    arable_resources = { "bg_wheat_farms" }\n'
            "    capped_resources = {\n"
            "        bg_coal_mining = 15\n"
            "    }\n"
            "    naval_exit_id = 10\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "map_data/state_regions/01_custom_seas.txt",
        'STATE_MINI_SEA = {\n    id = 10\n    provinces = { "x0000AA" }\n}\n',
    )

    write_text(
        MINI_GAME,
        "common/history/states/00_states.txt",
        (
            "STATES = {\n"
            "\ts:STATE_ALPHA = {\n"
            "\t\tcreate_state = {\n"
            "\t\t\tcountry = c:AAA\n"
            "\t\t\towned_provinces = { x110000 x220000 }\n"
            "\t\t}\n"
            "\t\tcreate_state = {\n"
            "\t\t\tcountry = c:BBBB\n"
            "\t\t\towned_provinces = { x330000 }\n"
            "\t\t}\n"
            "\t\tregion_state:AAA = {\n"
            "\t\t\tadd_devastation = 15\n"
            "\t\t}\n"
            "\t\tadd_homeland = cu:alpha_culture\n"
            "\t\tadd_claim = c:BBBB\n"
            "\t}\n"
            "\ts:REGION_BETA = {\n"
            "\t\tcreate_state = {\n"
            "\t\t\tcountry = c:BBBB\n"
            "\t\t\towned_provinces = { x440000 x550000 x660000 }\n"
            "\t\t}\n"
            "\t\tadd_homeland = cu:beta_culture\n"
            "\t}\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/history/pops/00_pops.txt",
        (
            "POPS = {\n"
            "\ts:STATE_ALPHA = {\n"
            "\t\tregion_state:AAA = {\n"
            "\t\t\tcreate_pop = {\n"
            "\t\t\t\tculture = alpha_culture\n"
            "\t\t\t\treligion = alpha_faith\n"
            "\t\t\t\tsize = 10000\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\tregion_state:BBBB = {\n"
            "\t\t\tcreate_pop = {\n"
            "\t\t\t\tculture = beta_culture\n"
            "\t\t\t\treligion = beta_faith\n"
            "\t\t\t\tsize = 5000\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "\ts:REGION_BETA = {\n"
            "\t\tregion_state:BBBB = {\n"
            "\t\t\tcreate_pop = {\n"
            "\t\t\t\tculture = beta_culture\n"
            "\t\t\t\treligion = beta_faith\n"
            "\t\t\t\tsize = 12000\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        ),
    )

    # Multi-file buildings (file 1 & file 2), including financial district, manor house,
    # self-owned building, building without add_ownership, and custom non-building_ key
    write_text(
        MINI_GAME,
        "common/history/buildings/00_buildings.txt",
        (
            "BUILDINGS = {\n"
            "\ts:STATE_ALPHA = {\n"
            "\t\tregion_state:AAA = {\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "building_coal_mine"\n'
            "\t\t\t\tadd_ownership = {\n"
            "\t\t\t\t\tcountry = {\n"
            '\t\t\t\t\t\tcountry = "c:AAA"\n'
            "\t\t\t\t\t\tlevels = 4\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\treserves = 1\n"
            "\t\t\t}\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "building_port"\n'
            "\t\t\t\tlevel = 2\n"
            "\t\t\t\treserves = 1\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\tregion_state:BBBB = {\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "building_logging_camp"\n'
            "\t\t\t\tadd_ownership = {\n"
            "\t\t\t\t\tbuilding = {\n"
            '\t\t\t\t\t\ttype = "building_financial_district"\n'
            '\t\t\t\t\t\tcountry = "c:BBBB"\n'
            "\t\t\t\t\t\tlevels = 2\n"
            '\t\t\t\t\t\tregion = "REGION_BETA"\n'
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\treserves = 1\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "\ts:REGION_BETA = {\n"
            "\t\tregion_state:BBBB = {\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "building_coal_mine"\n'
            "\t\t\t\tadd_ownership = {\n"
            "\t\t\t\t\tbuilding = {\n"
            '\t\t\t\t\t\ttype = "building_manor_house"\n'
            '\t\t\t\t\t\tcountry = "c:BBBB"\n'
            "\t\t\t\t\t\tlevels = 4\n"
            '\t\t\t\t\t\tregion = "REGION_BETA"\n'
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\treserves = 1\n"
            "\t\t\t}\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "building_wheat_farm"\n'
            "\t\t\t\tadd_ownership = {\n"
            "\t\t\t\t\tbuilding = {\n"
            '\t\t\t\t\t\ttype = "building_wheat_farm"\n'
            '\t\t\t\t\t\tcountry = "c:BBBB"\n'
            "\t\t\t\t\t\tlevels = 2\n"
            '\t\t\t\t\t\tregion = "REGION_BETA"\n'
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\treserves = 1\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/history/buildings/01_extra_buildings.txt",
        (
            "BUILDINGS = {\n"
            "\ts:REGION_BETA = {\n"
            "\t\tregion_state:BBBB = {\n"
            "\t\t\tcreate_building = {\n"
            '\t\t\t\tbuilding = "custom_factory"\n'
            "\t\t\t\tadd_ownership = {\n"
            "\t\t\t\t\tcountry = {\n"
            '\t\t\t\t\t\tcountry = "c:BBBB"\n'
            "\t\t\t\t\t\tlevels = 6\n"
            "\t\t\t\t\t}\n"
            "\t\t\t\t}\n"
            "\t\t\t\treserves = 1\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/country_definitions/00_countries.txt",
        (
            "AAA = {\n"
            "\tcolor = { 200 40 40 }\n"
            "\tcountry_type = recognized\n"
            "\ttier = kingdom\n"
            "\tcultures = { alpha_culture }\n"
            "\tcapital = STATE_ALPHA\n"
            "}\n\n"
            "BBBB = {\n"
            "\tcolor = { 40 80 200 }\n"
            "\tcountry_type = recognized\n"
            "\ttier = kingdom\n"
            "\tcultures = { beta_culture }\n"
            "\tcapital = REGION_BETA\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/cultures/00_cultures.txt",
        "alpha_culture = {\n\tcolor = { 200 40 40 }\n}\nbeta_culture = {\n\tcolor = { 40 80 200 }\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/religions/00_religions.txt",
        "alpha_faith = {\n\tcolor = { 200 200 40 }\n}\nbeta_faith = {\n\tcolor = { 40 200 200 }\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/state_traits/00_traits.txt",
        (
            "state_trait_fertile = {\n"
            '\ticon = "gfx/interface/icons/state_trait_icons/good_soils.dds"\n'
            "\tmodifier = {\n"
            "\t\tbuilding_group_bg_agriculture_throughput_add = 0.1\n"
            "\t}\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/modifier_type_definitions/00_mods.txt",
        (
            "building_group_bg_agriculture_throughput_add = {\n"
            "\tdecimals = 1\n"
            "\tpercent = yes\n"
            "}\n"
            "state_infrastructure_add = {\n"
            "\tdecimals = 0\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/buildings/00_buildings.txt",
        (
            "building_coal_mine = {\n\tbuilding_group = bg_coal_mining\n}\n"
            "building_logging_camp = {\n\tbuilding_group = bg_logging\n}\n"
            "building_wheat_farm = {\n\tbuilding_group = bg_wheat_farms\n}\n"
            "building_port = {\n\tbuilding_group = bg_public_infrastructure\n}\n"
            "building_subsistence_farms = {\n\tbuilding_group = bg_subsistence_agriculture\n}\n"
            "custom_factory = {\n\tbuilding_group = bg_manufacturing\n}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/goods/00_goods.txt",
        "coal = {\n\tcost = 30\n}\nwood = {\n\tcost = 20\n}\ngrain = {\n\tcost = 20\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/ship_types/00_ships.txt",
        "ship_type_frigate = {\n\tship_group = naval\n\tmodifier = {\n\t\tship_movement_speed_add = 10\n\t}\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/strategic_regions/00_regions.txt",
        "region_mini = {\n\tstates = { STATE_ALPHA REGION_BETA }\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/production_method_groups/00_pmgs.txt",
        "pmg_canal = {\n\tproduction_methods = { pm_canal }\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/technology/technologies/00_tech.txt",
        "tech_railways = {\n\tera = era_1\n}\n",
    )

    write_text(
        MINI_GAME,
        "common/terrain/00_terrain.txt",
        (
            "plains = {\n\tcolor = { 120 180 90 }\n}\n"
            "forest = {\n\tcolor = { 60 120 60 }\n}\n"
            "hills = {\n\tcolor = { 140 120 80 }\n\tlabel = label_travel_harsh_environment\n}\n"
            "mountain = {\n\tcolor = { 120 110 110 }\n\tlabel = label_travel_harsh_environment\n}\n"
            "ocean = {\n\tcolor = { 20 50 120 }\n\tlabel = label_water\n}\n"
            "lakes = {\n\tcolor = { 50 120 180 }\n\tlabel = label_water\n}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/defines/00_graphics.txt",
        (
            "NGraphics = {\n"
            "\tDYNAMIC_TERRAIN_ROAD_WIDTH = 2.5\n"
            "\tCELL_SCORE_ROAD_PENALTY = 10.0\n"
            "}\n\n"
            "NCities = {\n"
            "\tNUM_GRID_LAYOUTS = 16\n"
            "\tGRID_SCALE = 1.1\n"
            "\tMESH_SCALE = 1.0\n"
            "\tCITY_ROAD_DISTANCE_BIAS = -1.00\n"
            "\tFARM_ROAD_DISTANCE_BIAS = 0.25\n"
            "\tMINE_ROAD_DISTANCE_BIAS = 0.25\n"
            "\tPORT_ROAD_DISTANCE_BIAS = -1.00\n"
            "\tWOOD_ROAD_DISTANCE_BIAS = 0.25\n"
            "}\n\n"
            "NTravelNetwork = {\n"
            "\tNAVAL_NODE_HEX_SPACING = 12\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "gfx/map/spline_network/spline_styles/00_default.txt",
        (
            "dirtroad = {\n\tspline = {\n\t\twidth = 2\n\t}\n}\n\n"
            "railroad = {\n\tspline = {\n\t\twidth = 2\n\t}\n}\n\n"
            "pavedroad = {\n\tspline = {\n\t\twidth = 2\n\t}\n}\n\n"
            "pavedroadsandstone = {\n\tspline = {\n\t\twidth = 2\n\t}\n}\n\n"
            "undeveloped = {\n\tspline = {\n\t\twidth = 2\n\t}\n}\n\n"
            "naval_route = {\n\tspline = {\n\t\twidth = 8\n\t}\n}\n\n"
            "coastal_naval_route = {\n\tspline = {\n\t\twidth = 1\n\t}\n}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "gfx/map/city_data/city_types/default_city.txt",
        (
            "default_city = {\n"
            "\tcity_type = city\n"
            "\tweight = -1\n"
            "\tmin_residential_buildings = 2\n"
            "\tmax_residential_buildings = 150\n"
            "\tmax_residence_points = 200\n"
            "\trich_building_offsets = {\n"
            "\t\tposition = 0.0\n"
            "\t\trotation = 0.0\n"
            "\t}\n"
            "\tmid_building_offsets = {\n"
            "\t\tposition = 0.2\n"
            "\t\trotation = 6.25\n"
            "\t}\n"
            "\tpoor_building_offsets = {\n"
            "\t\tposition = 0.2\n"
            "\t\trotation = 360.0\n"
            "\t}\n"
            "\tbuilding_offsets = {\n"
            "\t\tposition = 0.0\n"
            "\t\trotation = 0.0\n"
            "\t}\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "gfx/map/city_data/city_types/default_port.txt",
        (
            "default_port = {\n"
            "\tcity_type = port\n"
            "\tweight = -1\n"
            "\tmin_residential_buildings = 1\n"
            "\tmax_residential_buildings = 40\n"
            "\tmax_residence_points = 60\n"
            "\trich_building_offsets = {\n"
            "\t\tposition = 0.1\n"
            "\t\trotation = 0.0\n"
            "\t}\n"
            "\tmid_building_offsets = {\n"
            "\t\tposition = 0.1\n"
            "\t\trotation = 0.0\n"
            "\t}\n"
            "\tpoor_building_offsets = {\n"
            "\t\tposition = 0.1\n"
            "\t\trotation = 0.0\n"
            "\t}\n"
            "\tbuilding_offsets = {\n"
            "\t\tposition = 0.0\n"
            "\t\trotation = 0.0\n"
            "\t}\n"
            "}\n"
        ),
    )

    write_text(
        MINI_GAME,
        "common/travel_network/naval_network.txt",
        (
            "nodes = {\n"
            "\t0 = { province=x0000AA x=32 y=15 type=sea_from_spline }\n"
            "\t1 = { province=x220000 x=48 y=33 type=land_to_sea }\n"
            "\t2 = { province=x660000 x=66 y=7 type=land_to_sea }\n"
            "}\n"
            "connections = {\n"
            "\t{ from=0 to=1 }\n"
            "\t{ from=0 to=2 }\n"
            "}\n"
        ),
    )

    write_bytes(MINI_GAME, "gfx/map/spline_network/spline_network.splnet", build_splnet_bytes())

    # Hub locator pictures: exact (x, z = H - y) positions on their locator provinces
    # STATE_ALPHA (id=1): city=(16, y=16 -> z=48) on x110000, port=(48, y=30 -> z=34) on x220000,
    #   farm=(40, y=10 -> z=54) on x220000, mine=(10, y=10 -> z=54) on x110000, wood=(80, y=16 -> z=48) on x330000
    # REGION_BETA (id=2): city=(112, y=16 -> z=48) on x440000, port=(66, y=56 -> z=8) on x660000,
    #   farm=(80, y=56 -> z=8) on x660000, mine=(104, y=16 -> z=48) on x440000, wood=(112, y=40 -> z=24) on x550000
    locs = {
        "city": [(1, 16.0, 48.0), (2, 112.0, 48.0)],
        "port": [(1, 48.0, 34.0), (2, 66.0, 8.0)],
        "farm": [(1, 40.0, 54.0), (2, 80.0, 8.0)],
        "mine": [(1, 10.0, 54.0), (2, 104.0, 48.0)],
        "wood": [(1, 80.0, 48.0), (2, 112.0, 24.0)],
    }
    for kind, entries in locs.items():
        write_text(
            MINI_GAME,
            f"gfx/map/map_object_data/generated_map_object_locators_{kind}.txt",
            locator_file(kind, entries),
        )

    write_text(
        MINI_GAME,
        "localization/english/mini_l_english.yml",
        (
            "l_english:\n"
            ' STATE_ALPHA:0 "Alpha"\n'
            ' REGION_BETA:0 "Beta Region"\n'
            ' STATE_MINI_SEA:0 "Mini Sea"\n'
            ' AAA:0 "Alphia"\n'
            ' AAA_ADJ:0 "Alphian"\n'
            ' BBBB:0 "Betaland"\n'
            ' BBBB_ADJ:0 "Betalandic"\n'
            ' HUB_NAME_STATE_ALPHA_city:0 "Alpha City"\n'
            ' HUB_NAME_REGION_BETA_city:0 "Beta Town"\n'
            ' ship_type_frigate:0 "Frigate"\n'
        ),
        bom=True,
    )

    write_text(
        MINI_GAME,
        "localization/german/mini_l_german.yml",
        (
            "l_german:\n"
            ' STATE_ALPHA:0 "Alpha (DE)"\n'
            ' REGION_BETA:0 "Beta-Region"\n'
            ' STATE_MINI_SEA:0 "Minisee"\n'
            ' AAA:0 "Alphia"\n'
            ' BBBB:0 "Betaland"\n'
        ),
        bom=True,
    )

    # ---------- mini_mod ----------
    write_text(
        MINI_MOD,
        ".metadata/metadata.json",
        (
            "{\n"
            '  "name": "Mini Mod",\n'
            '  "id": "mini.mod.fixture",\n'
            '  "version": "1.0",\n'
            '  "supported_game_version": "1.15.*",\n'
            '  "game_custom_data": {\n'
            '    "replace_paths": []\n'
            "  }\n"
            "}\n"
        ),
    )
    # Give mini_mod its own copy of provinces.png, default.map, and state_regions so it acts like a real map mod
    for rel in (
        "map_data/provinces.png",
        "map_data/default.map",
        "map_data/state_regions/00_states.txt",
        "map_data/state_regions/01_custom_seas.txt",
        "common/history/states/00_states.txt",
        "common/history/pops/00_pops.txt",
        "common/history/buildings/00_buildings.txt",
        "common/history/buildings/01_extra_buildings.txt",
    ):
        src = os.path.join(MINI_GAME, rel.replace("/", os.sep))
        dst = os.path.join(MINI_MOD, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    # ---------- mini_submod ----------
    # Intentional trailing comma in metadata.json + relationships + replace_paths on parent folder
    write_text(
        MINI_SUBMOD,
        ".metadata/metadata.json",
        (
            "{\n"
            '  "name": "Mini Submod",\n'
            '  "id": "mini.submod.fixture",\n'
            '  "version": "1.0",\n'
            '  "relationships": [\n'
            '    { "rel_type": "dependency", "id": "mini.mod.fixture", "display_name": "Mini Mod", },\n'
            "  ],\n"
            '  "game_custom_data": {\n'
            '    "replace_paths": [\n'
            '      "common/state_traits",\n'
            "    ],\n"
            "  },\n"
            "}\n"
        ),
    )
    write_text(
        MINI_SUBMOD,
        "common/state_traits/sub_traits.txt",
        (
            "state_trait_submod_only = {\n"
            '\ticon = "gfx/interface/icons/state_trait_icons/good_soils.dds"\n'
            "\tmodifier = {\n"
            "\t\tstate_infrastructure_add = 5\n"
            "\t}\n"
            "}\n"
        ),
    )
    write_text(
        MINI_SUBMOD,
        "localization/english/submod_l_english.yml",
        'l_english:\n STATE_ALPHA:0 "Alpha Submod"\n',
        bom=True,
    )

    total = 0
    for d in (MINI_GAME, MINI_MOD, MINI_SUBMOD):
        for r, _, fs in os.walk(d):
            for f in fs:
                total += os.path.getsize(os.path.join(r, f))
    print(f"Built mini_game, mini_mod, mini_submod ({total / 1024:.1f} KB total)")


if __name__ == "__main__":
    build_all()
