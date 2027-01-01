"""Build tests/golden/cases.json: the edits the golden tests replay.

Run once, from the map editor folder, with the sandbox mod in place:
    .venv\\Scripts\\python tests\\tools\\make_cases.py

Cases come from two places:
- every distinct edit stored in backups/*/changes.json (what the owner really did), and
- hand-made cases for the edits the backups don't cover, with provinces and states picked from the
  sandbox as it is now (neighbouring provinces in one state, a lake, a state with two owners ...).

Nothing is written to the mod: edits are applied in memory only, to check each case does something.
"""

import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)

from engine import edits  # noqa: E402
from engine.project import DEFAULT_MOD_FOLDER, Project  # noqa: E402
from engine.province_ops import cid  # noqa: E402

OUT = os.path.join(HERE, "tests", "golden", "cases.json")


def harvested():
    seen, out = set(), []
    for f in sorted(glob.glob(os.path.join(HERE, "backups", "*", "changes.json"))):
        with open(f, encoding="utf-8") as fh:
            m = json.load(fh)
        for e in m.get("edits", []):
            op = e.get("op") if isinstance(e, dict) else None
            if not op:
                continue
            op = {k: v for k, v in op.items()}
            key = json.dumps(op, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            n = sum(1 for c in out if c["ops"][0]["op"] == op["op"]) + 1
            out.append({"name": f"backup_{op['op']}_{n}", "ops": [op]})
    return out


class Picker:
    def __init__(self, ws):
        self.ws, self.p = ws, ws.p
        self.pm = ws.pm()
        self.H, self.W = self.pm.shape

    def box(self, pid):
        ys, xs = self.ws._where(pid)
        return ys, xs

    def neighbours(self, pid):
        ys, xs = self.box(pid)
        y0, y1, x0, x1 = (
            max(ys.min() - 1, 0),
            min(ys.max() + 2, self.H),
            max(xs.min() - 1, 0),
            min(xs.max() + 2, self.W),
        )
        sub = self.pm[y0:y1, x0:x1]
        me = sub == int(pid[1:], 16)
        grow = me.copy()
        grow[1:, :] |= me[:-1, :]
        grow[:-1, :] |= me[1:, :]
        grow[:, 1:] |= me[:, :-1]
        grow[:, :-1] |= me[:, 1:]
        return sorted({cid(c) for c in np.unique(sub[grow & ~me]).tolist()})

    def land_pair_same_state(self, state, owner=None):
        """Two neighbouring land provinces of one state (and owner)."""
        provs = sorted(
            x
            for x, s in self.ws.pstate.items()
            if s == state and (owner is None or self.ws.powner.get(x) == owner)
        )
        for a in provs:
            for b in self.neighbours(a):
                if b in provs:
                    return a, b
        return None

    def mid_line(self, pid):
        ys, xs = self.box(pid)
        cx = float(np.median(xs)) + 0.5
        col = ys[xs == int(np.median(xs))]
        return [cx, float(col.min()) - 2], [cx, float(col.max()) + 3]

    def inner_point(self, pid):
        ys, xs = self.box(pid)
        i = len(ys) // 2
        return [float(xs[i]) + 0.5, float(ys[i]) + 0.5]


def handmade(ws):
    p, pk = ws.p, Picker(ws)
    cases = []

    def add(name, *ops):
        cases.append({"name": name, "ops": list(ops)})

    # states and owners (Brandenburg is split between DDR, FRA, GBR, POL and USA in the sandbox)
    add(
        "move_share",
        {"op": "move", "provinces": ["x28CEC2", "x514C51"], "to": "STATE_BRANDENBURG", "pops": "share"},
    )
    add("move_stay", {"op": "move", "provinces": ["x28CEC2"], "to": "STATE_BRANDENBURG", "pops": "stay"})
    add(
        "move_custom",
        {
            "op": "move",
            "provinces": ["x28CEC2"],
            "to": "STATE_BRANDENBURG",
            "pops": "custom",
            "pop_share": 25,
            "building_share": "",
        },
    )
    add("move_error_sea", {"op": "move", "provinces": ["x1ACBFD"], "to": "STATE_BRANDENBURG"})
    add("give_share", {"op": "give", "provinces": ["x178C99", "x55FD02"], "country": "POL", "pops": "share"})
    add(
        "give_custom",
        {
            "op": "give",
            "provinces": ["x178C99"],
            "country": "POL",
            "pops": "custom",
            "pop_share": 10,
            "building_share": 50,
        },
    )
    add(
        "give_whole_state",
        {
            "op": "give",
            "provinces": sorted(x for x, s in ws.pstate.items() if s == "STATE_LOWER_LUSATIA"),
            "country": "POL",
            "pops": "share",
        },
    )
    add("give_error_tag", {"op": "give", "provinces": ["x178C99"], "country": "ZZZ"})
    add(
        "new_state",
        {
            "op": "new_state",
            "key": "STATE_TEST_NEW",
            "name": "Test New",
            "provinces": ["x28CEC2", "x514C51"],
            "pops": "share",
        },
    )
    add(
        "new_state_custom",
        {
            "op": "new_state",
            "key": "STATE_TEST_NEW",
            "name": "Test New",
            "provinces": ["x28CEC2"],
            "pops": "custom",
            "pop_share": 50,
            "building_share": 0,
        },
    )
    add("merge_posen", {"op": "merge", "from": "STATE_POSEN", "into": "STATE_GREATER_POLAND"})
    add(
        "new_state_then_remove",
        {
            "op": "new_state",
            "key": "STATE_TEST_NEW",
            "name": "Test New",
            "provinces": ["x28CEC2"],
            "pops": "share",
        },
        {"op": "move", "provinces": ["x28CEC2"], "to": "STATE_POSEN", "pops": "share"},
        {"op": "remove_state", "state": "STATE_TEST_NEW"},
    )
    add(
        "merge_then_new_state_again",
        {"op": "merge", "from": "STATE_LOWER_LUSATIA", "into": "STATE_BRANDENBURG"},
        {
            "op": "new_state",
            "key": "STATE_TEST_LUSATIA",
            "name": "Test Lusatia",
            "provinces": ["x76EF4E", "x82F9A8", "xDF4020"],
            "pops": "share",
        },
    )
    add(
        "merge_then_same_key_error",
        {"op": "merge", "from": "STATE_LOWER_LUSATIA", "into": "STATE_BRANDENBURG"},
        {
            "op": "new_state",
            "key": "STATE_LOWER_LUSATIA",
            "name": "Lower Lusatia",
            "provinces": ["x76EF4E"],
            "pops": "share",
        },
    )
    pair = pk.land_pair_same_state("STATE_BRANDENBURG", "DDR")
    add("locator_city", {"op": "locator", "state": "STATE_BRANDENBURG", "kind": "city", "province": pair[1]})
    add(
        "hub_names_default",
        {
            "op": "hub_names",
            "state": "STATE_BRANDENBURG",
            "culture": None,
            "names": {"city": "Testburg", "farm": "Testfeld", "mine": "", "wood": "Testwald"},
        },
    )
    add(
        "hub_names_culture",
        {
            "op": "hub_names",
            "state": "STATE_BRANDENBURG",
            "culture": "polish",
            "names": {"city": "Testów", "farm": "", "mine": "", "wood": ""},
        },
    )
    add(
        "hub_names_remove",
        {"op": "hub_names", "state": "STATE_LOWER_LUSATIA", "culture": "polish", "remove": True},
    )
    add("pictures", {"op": "pictures"})

    # pictures
    pics = [x for x in ws.pictures_info() if x["state"] == "STATE_BRANDENBURG"]
    if pics:
        pic = pics[0]
        add(
            "picture_place",
            {
                "op": "picture_place",
                "id": pic["id"],
                "kind": pic["kind"],
                "state": pic["state"],
                "x": float(pic["x"]) + 3.0,
                "z": float(pic["z"]) - 2.0,
            },
        )

    # province shapes
    big = max((x for x, s in ws.pstate.items() if s == "STATE_BRANDENBURG"), key=lambda x: len(pk.box(x)[0]))
    a, b = pk.mid_line(big)
    add("split_line", {"op": "split_line", "provinces": [big], "a": a, "b": b, "new_side": "west"})
    add(
        "paint_new",
        {"op": "paint", "target": "new", "inside": big, "points": [pk.inner_point(big)], "radius": 3},
    )
    nb = next(x for x in pk.neighbours(big) if ws.pstate.get(x))
    ys, xs = pk.box(nb)
    edge = None
    bys, bxs = pk.box(big)
    bset = set(zip(bys.tolist(), bxs.tolist(), strict=False))
    for y, x in zip(ys.tolist(), xs.tolist(), strict=False):
        if (y, x + 1) in bset or (y, x - 1) in bset or (y + 1, x) in bset or (y - 1, x) in bset:
            edge = [x + 0.5, y + 0.5]
            break
    add("paint_border", {"op": "paint", "target": big, "points": [edge], "radius": 3, "border": True})
    add("paint_over", {"op": "paint", "target": big, "points": [edge], "radius": 2})
    add("merge_provinces", {"op": "merge_provinces", "from": [pair[0]], "into": pair[1]})
    add("subdivide", {"op": "subdivide", "provinces": [big], "size": 20})
    add(
        "tidy_slivers_selected",
        {
            "op": "tidy_slivers",
            "max_px": 40,
            "provinces": sorted(x for x, s in ws.pstate.items() if s == "STATE_BRANDENBURG"),
        },
    )
    add(
        "split_then_tidy",
        {"op": "split_line", "provinces": [big], "a": a, "b": b, "new_side": "west"},
        {"op": "tidy_slivers", "max_px": 3},
    )
    add("terrain", {"op": "terrain", "provinces": [big, nb], "terrain": "hills"})
    add("terrain_error", {"op": "terrain", "provinces": [big], "terrain": "ocean"})

    # traits
    add("traits_add", {"op": "traits", "state": "STATE_BRANDENBURG", "add": ["state_trait_oder_river"]})
    add(
        "traits_remove",
        {"op": "traits", "state": "STATE_BRANDENBURG", "remove": ["state_trait_berlin_lakes"]},
    )
    add(
        "trait_new",
        {
            "op": "trait",
            "new": True,
            "key": "state_trait_test_hills",
            "name": "Test Hills",
            "icon": "gfx/interface/icons/state_trait_icons/river.dds",
            "modifiers": {"state_infrastructure_add": "5"},
            "states": ["STATE_BRANDENBURG"],
        },
    )
    add("delete_trait", {"op": "delete_trait", "key": "state_trait_berlin_lakes"})

    # water: a lake into sea, then its lanes and splines (the lake-to-sea sequence)
    # every lake in the sandbox already has route points, so lanes are tested on a new piece cut off a sea
    lake = next(x for x in sorted(p.lakes) if len(pk.box(x)[0]) > 200)
    to_sea = {
        "op": "water",
        "provinces": [lake],
        "to": "sea",
        "seas": [{"province": lake, "key": "STATE_TEST_LAKE_SEA", "name": "Test Lake Sea"}],
    }
    add("water_to_sea", to_sea)
    add("water_to_sea_then_splines", to_sea, {"op": "naval_splines", "provinces": [lake]})
    add("sea_lanes_error_has_points", to_sea, {"op": "sea_lanes", "provinces": [lake]})
    bare = ws.lanes_missing()[:2]
    if bare:
        add("sea_lanes", {"op": "sea_lanes", "provinces": bare})
        add(
            "sea_lanes_then_splines",
            {"op": "sea_lanes", "provinces": bare},
            {"op": "naval_splines", "provinces": bare},
        )
    add("water_to_lake", {"op": "water", "provinces": ["x1ECBFD"], "to": "lake"})

    # straits and canals
    add("delete_strait", {"op": "delete_strait", "key": "strait_mackinac"})
    add(
        "delete_then_new_strait",
        {"op": "delete_strait", "key": "strait_mackinac"},
        {
            "op": "strait",
            "from": "x1DCBCB",
            "to": "x1CFDFD",
            "kind": "natural",
            "name": "Straits of Mackinac",
            "key": "mackinac",
            "start": [2164, 979],
            "stop": [2165, 979],
            "land": ["xE76A88", "x781E75"],
            "full_control": False,
        },
    )
    add("canal_model_remove", {"op": "canal_model_remove", "key": "welland"})

    # ports and roads
    add("port_suggested", {"op": "port", "state": "STATE_SINAI"})
    add("port_back", {"op": "port", "state": "STATE_SINAI", "province": "xC01060"})
    add(
        "road_remove",
        {
            "op": "road_remove",
            "from": "STATE_YEMEN",
            "from_kind": "port",
            "to": "STATE_HEDJAZ",
            "to_kind": "port",
        },
    )
    add(
        "roads_connect",
        {"op": "roads_connect", "state": "STATE_YEMEN", "type": "road", "neighbours": ["STATE_NEJD"]},
    )
    add("roads_redo", {"op": "roads_redo", "state": "STATE_YEMEN"})

    # state values and people
    info = ws.people_info("STATE_BRANDENBURG")
    pops = [
        dict(i=x["i"], culture=x["culture"], religion=x["religion"], size=x["size"])
        for x in info["pops"]["DDR"]
    ]
    pops[0]["size"] = pops[0]["size"] // 2
    pops.append({"i": None, "culture": "polish", "religion": "catholic", "size": 1234})
    add("state_pops", {"op": "state_pops", "state": "STATE_BRANDENBURG", "tag": "DDR", "pops": pops})
    bl = []
    for x in info["buildings"]["DDR"]:
        bl.append(
            {
                "id": x["id"],
                "building": x["building"],
                "levels": [e["levels"] for e in x["entries"] if not e.get("owner")],
                "add": [],
            }
        )
    if bl:
        bl[0]["levels"] = [lv + 1 for lv in bl[0]["levels"]]
    bl.append(
        {"building": "building_wheat_farm", "owners": [{"kind": "country", "country": "DDR", "levels": 2}]}
    )
    add(
        "state_buildings",
        {"op": "state_buildings", "state": "STATE_BRANDENBURG", "tag": "DDR", "buildings": bl},
    )
    add("war_damage_fix_all", {"op": "war_damage_fix"})
    add("war_damage_fix_one", {"op": "war_damage_fix", "states": ["STATE_BRANDENBURG"]})

    # "Fix it for me", one per kind the checker offers now
    kinds = {}
    for i in ws.before:
        btn = i.get("button") or {}
        item = btn.get("item")
        if item and item.get("fix") not in kinds:
            kinds[item["fix"]] = item
    for k, item in sorted(kinds.items()):
        add(f"fix_{k}", {"op": "fix", "fixes": [item]})
    extra = {
        "locator": {"fix": "locator", "state": "STATE_BRANDENBURG", "kind": "wood"},
        "port": {"fix": "port", "state": "STATE_SINAI"},
        "pops": {"fix": "pops", "state": "STATE_BRANDENBURG", "tag": "USA", "to": "DDR"},
        "pops_delete": {"fix": "pops", "state": "STATE_BRANDENBURG", "tag": "USA", "to": ""},
    }
    if pics:
        extra["picture"] = {
            "fix": "picture",
            "id": pic["id"],
            "kind": pic["kind"],
            "x": float(pic["x"]) + 1.0,
            "z": float(pic["z"]),
        }
    for k, item in extra.items():
        if k not in kinds:
            add(f"fix_{k}", {"op": "fix", "fixes": [item]})
    add(
        "paint_border_then_fix_pieces",
        {"op": "paint", "target": big, "points": [edge], "radius": 3, "border": True},
        {"op": "fix", "fixes": [{"fix": "pieces", "province": nb}]},
    )
    fix_items = [(i.get("button") or {}).get("item") for i in ws.before]
    fix_items = [x for x in fix_items if x][:5]
    if len(fix_items) > 1:
        add("fix_several", {"op": "fix", "fixes": fix_items})
    return cases


def main():
    p = Project(os.path.join(DEFAULT_MOD_FOLDER, "CWP Map Sandbox"))
    ws = edits.Workspace(p)
    ws._replay()
    cases = harvested() + handmade(ws)
    names = [c["name"] for c in cases]
    assert len(names) == len(set(names)), "duplicate case names"
    for c in cases:  # report what each does now
        ws.discard()
        try:
            for op in c["ops"]:
                ws.apply(json.loads(json.dumps(op)))
            r = f"ok, {len(ws.changed_files())} file(s), {len(ws.changed_bins())} binary, png {ws.pmap_changed()}"
        except Exception as e:  # noqa: BLE001
            r = f"{type(e).__name__}: {str(e)[:100]}"
        print(f"{c['name']:<36} {r}")
    ws.discard()
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cases, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(len(cases), "cases ->", OUT)


if __name__ == "__main__":
    main()
