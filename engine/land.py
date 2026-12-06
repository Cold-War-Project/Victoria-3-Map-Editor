"""Land travel data for the army route estimate (owner's picks 2026-12-05: road type picked per route; days
from one in-game timing; inside the Routes tool with a Land/Sea switch).

Armies really travel on the binary spline network (roads and railways between state hubs), whose road
types the game decides while it runs, so the browser estimates instead: province to province (neighbours
on provinces.png, centre to centre), each step's length times the game's cost multiplier for the chosen
road type (common/defines NTravelNetwork, 1.15.3):
  railway 1.0, hardened (paved) road 1.25, dirt road 1.5, no road 2.0, no road in a harsh terrain 4.0
  (terrains with label_travel_harsh_environment: hills, mountain, jungle, wetland, desert, tundra, snow);
  a crossing over the sea (adjacencies.csv type "sea") costs 4.0 per pixel + 100.
Wasteland (a state's impassable provinces), lakes and sea are not walked on.
"""

from . import pdx
from .pdx import Block, prov_id

HARSH_LABEL = "label_travel_harsh_environment"
COSTS = {
    "railway": 1.0,
    "paved": 1.25,
    "dirt": 1.5,
    "none": 2.0,
    "harsh": 4.0,
    "crossing": 4.0,
    "crossing_fixed": 100,
}


def harsh_terrains(p):
    out = set()
    for path in p.folder_files("common/terrain"):
        for key, body in pdx.parse_file(path).items():
            if isinstance(body, Block) and HARSH_LABEL in [v for v in body.get_all("label")]:
                out.add(key)
    return out


def impassable(p):
    out = set()
    for path in p.folder_files("map_data/state_regions"):
        for key, body in pdx.parse_file(path).items():
            if isinstance(body, Block) and isinstance(body.get("impassable"), Block):
                out.update(prov_id(v) for v in body.get("impassable").values())
    return out


def land_data(p, adjacencies, calibration=None):
    harsh_t = harsh_terrains(p)
    return {
        "costs": COSTS,
        "harsh_terrains": sorted(harsh_t),
        "harsh": sorted(x for x, t in p.terrain.items() if t in harsh_t),
        "impassable": sorted(impassable(p)),
        "cities": {k: s["locators"]["city"] for k, s in p.states.items() if s["locators"].get("city")},
        "crossings": [
            [
                a["from"],
                a["to"],
                next((s for s in (a.get("comment"), a.get("through")) if s and s.lower() != "none"), ""),
            ]
            for a in adjacencies
            if a["type"] == "sea"
        ],
        "calibration": calibration,
    }
