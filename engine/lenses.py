"""Map modes beyond the basic ones ("lenses"), and the problem checker.

A lens returns values for each state (or each province) plus how to colour them:
    kind "ramp"     : numbers, coloured low -> high
    kind "category" : named groups with their own colours
Every lens has a plain-English description of what it shows and why it's useful.
"""

import colorsys
import os
import re

from . import textedit as te

# ---------------------------------------------------------------- helpers


def _land_states(p):
    return {k: s for k, s in p.states.items() if not s["is_sea"]}


def _res_total(st):
    out = {}
    for t, n in st["capped_resources"].items():
        if isinstance(n, int):
            out[t] = out.get(t, 0) + n
    for r in st["resources"]:
        out[r["type"]] = out.get(r["type"], 0) + r["discovered"] + r["undiscovered"]
    return out


def _num(v, default=0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


PALETTE = [
    [230, 159, 0],
    [86, 180, 233],
    [0, 158, 115],
    [240, 228, 66],
    [0, 114, 178],
    [213, 94, 0],
    [204, 121, 167],
    [150, 150, 150],
    [160, 110, 60],
    [120, 200, 120],
    [200, 80, 80],
    [140, 120, 220],
]

TERRAIN_COLOURS = {
    "plains": [170, 196, 110],
    "farmland": [214, 200, 110],
    "forest": [60, 120, 60],
    "hills": [160, 130, 90],
    "mountain": [120, 110, 105],
    "desert": [226, 200, 140],
    "jungle": [30, 100, 50],
    "wetland": [80, 140, 130],
    "tundra": [190, 200, 205],
    "savanna": [200, 180, 90],
    "snow": [240, 240, 245],
    "ocean": [38, 66, 97],
    "lakes": [64, 110, 150],
}

# ---------------------------------------------------------------- lenses


def lens_list(p):
    cultures = {}
    for sp in p.state_pops.values():
        for c, n in sp.get("by_culture", {}).items():
            cultures[c] = cultures.get(c, 0) + n
    resources = sorted({t for s in p.states.values() for t in _res_total(s)})
    return [
        {
            "id": "terrain",
            "group": "Map",
            "label": "Terrain types",
            "description": "The terrain type of every province (from province_terrains.txt).",
        },
        {
            "id": "resource",
            "group": "Map",
            "label": "Resource",
            "description": "How much of one resource each state has (capped, discovered and undiscovered added together).",
            "options": resources,
            "option_label": "Resource",
        },
        {
            "id": "homeland",
            "group": "Map",
            "label": "Homelands",
            "description": "Where a culture has its homelands, and where its people live outside them.",
            "options": [c for c, _ in sorted(cultures.items(), key=lambda kv: -kv[1])],
            "option_label": "Culture",
        },
        {
            "id": "seazones",
            "group": "Map",
            "label": "Sea zones",
            "description": "Each sea zone in its own colour, and each coastal state in the colour of the sea zone its "
            "ships leave into (its naval exit). Straits are drawn as lines.",
        },
        {
            "id": "arable",
            "group": "Map",
            "label": "Arable land",
            "description": "Arable land per state. This limits how many farms and plantations can be built.",
        },
        {
            "id": "crowding",
            "group": "Assess",
            "label": "People per arable land",
            "description": "Starting population divided by arable land. Very high values mean many people and little "
            "farmland: a state likely to import food or have poor pops.",
        },
        {
            "id": "size",
            "group": "Assess",
            "label": "State size (provinces)",
            "description": "How many provinces each state has. Look for states far bigger or smaller than their "
            "neighbours; they can feel odd to play and to fight over.",
        },
        {
            "id": "provsize",
            "group": "Assess",
            "label": "Province size",
            "description": "How big each land province is, in pixels of provinces.png (wasteland left out). Big provinces mean a moving front "
            "takes big bites of a state; to get smaller ones, select them in Edit mode and use More "
            "provinces. The lists show states by their average province size.",
        },
        {
            "id": "diversity",
            "group": "Assess",
            "label": "Culture mix",
            "description": "How mixed each state's population is: 0% = everyone is one culture, high = no culture is a "
            "clear majority. Useful for spotting states that should have more unrest or separatism.",
        },
        {
            "id": "nohomeland",
            "group": "Assess",
            "label": "People outside their homeland",
            "description": "Share of each state's people whose culture has no homeland there. High values are "
            "settler, migrant or diaspora populations; check they're meant to be there.",
        },
        {
            "id": "split",
            "group": "Assess",
            "label": "Split states",
            "description": "States shared between more than one country at the start. Each part is its own state in "
            "game, which matters for borders, wars and treaties.",
        },
        {
            "id": "untapped",
            "group": "Assess",
            "label": "Undiscovered resources",
            "description": "Share of each state's mine/oil/etc. resources that are still undiscovered. Shows where "
            "future discoveries (and growth) will happen.",
        },
        {
            "id": "richness",
            "group": "Assess",
            "label": "Resource richness",
            "description": "All resource amounts in a state added together (capped + discovered + undiscovered). "
            "Shows the resource heartlands, and empty states that may need some.",
        },
        {
            "id": "noport",
            "group": "Assess",
            "label": "Coast with no port",
            "description": "Land states that touch the sea but have no port (no port picture and no naval exit), so "
            "nothing can be shipped from them and no fleet can dock. Lakes don't count as sea. Some are "
            "fine (tiny or frozen coasts); check the ones that should have one.",
        },
        {
            "id": "countryres",
            "group": "Assess",
            "label": "Resource totals per country",
            "description": "How much of one resource each country has in all its states (capped, discovered and "
            "undiscovered added together). A split state's amount is shared between its owners by how "
            "many of its provinces each owns. The lists show countries.",
            "options": resources,
            "option_label": "Resource",
        },
        {
            "id": "problems",
            "group": "Check",
            "label": "Problems",
            "description": "Mistakes the checker found in the map files. Click a state to see what's wrong and how to fix it.",
        },
    ]


def lens(p, lid, opt=None):
    land = _land_states(p)
    if lid == "terrain":
        cats = sorted(set(p.terrain.values()))
        return {
            "scope": "province",
            "kind": "category",
            "values": dict(p.terrain),
            "categories": [
                {"value": c, "label": c, "color": TERRAIN_COLOURS.get(c, PALETTE[i % len(PALETTE)])}
                for i, c in enumerate(cats)
            ],
        }
    if lid == "resource":
        vals = {k: _res_total(s).get(opt, 0) for k, s in land.items()}
        vals = {k: v for k, v in vals.items() if v}
        return {
            "scope": "state",
            "kind": "ramp",
            "values": vals,
            "unit": "amount",
            "title": (opt or "").replace("building_", "").replace("_", " "),
        }
    if lid == "homeland":
        vals = {}
        for k in land:
            home = opt in p.homelands.get(k, [])
            pop = p.state_pops.get(k, {}).get("by_culture", {}).get(opt, 0)
            if home and pop:
                vals[k] = "home"
            elif home:
                vals[k] = "home_empty"
            elif pop:
                vals[k] = "outside"
        return {
            "scope": "state",
            "kind": "category",
            "values": vals,
            "categories": [
                {"value": "home", "label": "Homeland, people live here", "color": [0, 158, 115]},
                {
                    "value": "home_empty",
                    "label": "Homeland, but nobody of this culture lives here",
                    "color": [240, 228, 66],
                },
                {
                    "value": "outside",
                    "label": "People live here, but it isn't their homeland",
                    "color": [213, 94, 0],
                },
            ],
        }
    if lid == "seazones":
        seas = {k: s for k, s in p.states.items() if s["is_sea"]}
        id_to_sea = {str(s["id"]): k for k, s in seas.items()}
        sea_keys = sorted(seas, key=lambda k: int(_num(seas[k]["id"])))
        # golden-angle hues: neighbouring sea zones (by id) get clearly different colours
        colour = {}
        for i, k in enumerate(sea_keys):
            r, g, b = colorsys.hsv_to_rgb((i * 0.618034) % 1, 0.45 + 0.3 * (i % 3) / 2, 0.75 + 0.2 * (i % 2))
            colour[k] = [round(r * 255), round(g * 255), round(b * 255)]
        vals = {k: k for k in sea_keys}
        for k, s in land.items():
            sea = id_to_sea.get(str(s["naval_exit_id"])) if s["naval_exit_id"] else None
            if sea:
                vals[k] = sea
        return {
            "scope": "state",
            "kind": "category",
            "values": vals,
            "hide_legend": True,
            "categories": [{"value": k, "label": p.state_name(k), "color": colour[k]} for k in sea_keys],
        }
    if lid == "arable":
        return {
            "scope": "state",
            "kind": "ramp",
            "unit": "arable land",
            "values": {k: _num(s["arable_land"]) for k, s in land.items()},
        }
    if lid == "crowding":
        vals = {}
        for k, s in land.items():
            pop = p.state_pops.get(k, {}).get("total", 0)
            ar = _num(s["arable_land"])
            if pop and ar:
                vals[k] = round(pop / ar)
        return {
            "scope": "state",
            "kind": "ramp",
            "unit": "people per arable land",
            "log": True,
            "values": vals,
        }
    if lid == "size":
        return {
            "scope": "state",
            "kind": "ramp",
            "unit": "provinces",
            "values": {k: len(s["provinces"]) for k, s in land.items()},
        }
    if lid == "diversity":
        vals = {}
        for k in land:
            bc = p.state_pops.get(k, {}).get("by_culture", {})
            tot = sum(bc.values())
            if tot:
                vals[k] = round(100 * (1 - max(bc.values()) / tot))
        return {"scope": "state", "kind": "ramp", "unit": "% not of the largest culture", "values": vals}
    if lid == "nohomeland":
        vals = {}
        for k in land:
            bc = p.state_pops.get(k, {}).get("by_culture", {})
            tot = sum(bc.values())
            if tot:
                homes = set(p.homelands.get(k, []))
                vals[k] = round(100 * sum(n for c, n in bc.items() if c not in homes) / tot)
        return {"scope": "state", "kind": "ramp", "unit": "% of people", "values": vals}
    if lid == "split":
        vals = {}
        for k in land:
            n = len(p.state_owners.get(k, {}))
            if n > 1:
                vals[k] = "split3" if n > 2 else "split2"
        return {
            "scope": "state",
            "kind": "category",
            "values": vals,
            "categories": [
                {"value": "split2", "label": "Shared by 2 countries", "color": [240, 228, 66]},
                {"value": "split3", "label": "Shared by 3 or more", "color": [213, 94, 0]},
            ],
        }
    if lid == "untapped":
        vals = {}
        for k, s in land.items():
            und = sum(r["undiscovered"] for r in s["resources"])
            tot = sum(_res_total(s).values())
            if tot:
                vals[k] = round(100 * und / tot)
        return {"scope": "state", "kind": "ramp", "unit": "% undiscovered", "values": vals}
    if lid == "richness":
        return {
            "scope": "state",
            "kind": "ramp",
            "unit": "total resource amount",
            "values": {k: sum(_res_total(s).values()) for k, s in land.items()},
        }
    if lid == "countryres":
        tot = {}
        for k, s in land.items():
            amount = _res_total(s).get(opt, 0)
            owners = p.state_owners.get(k) or {}
            n = sum(o["provinces"] for o in owners.values())
            if not amount or not n:
                continue
            for tag, o in owners.items():
                tot[tag] = tot.get(tag, 0) + amount * o["provinces"] / n
        tot = {t: round(v) for t, v in tot.items() if round(v)}
        vals = {
            x: tot[t]
            for x, t in p.province_owner.items()
            if t in tot and x not in p.seas and x not in p.lakes
        }
        return {
            "scope": "province",
            "kind": "ramp",
            "values": vals,
            "unit": "amount",
            "log": True,
            "summary": tot,
            "summary_kind": "country",
            "title": (opt or "").replace("building_", "").replace("_", " "),
        }
    if lid == "problems":
        issues = check(p)
        worst = {}
        prov = {}
        for i in issues:
            sev = {"error": "error", "warning": "warning", "note": "note"}[i["severity"]]
            if i.get("state"):
                cur = worst.get(i["state"])
                if cur is None or ORDER[sev] > ORDER[cur]:
                    worst[i["state"]] = sev
            for pr in i.get("provinces", []):
                prov[pr] = sev
        return {
            "scope": "state",
            "kind": "category",
            "values": worst,
            "province_values": prov,
            "categories": [
                {"value": "error", "label": "Error: will break or behave wrongly", "color": [225, 55, 55]},
                {"value": "warning", "label": "Warning: probably a mistake", "color": [235, 150, 45]},
                {"value": "note", "label": "Note: worth a look", "color": [240, 228, 66]},
            ],
            "count": {s: sum(1 for i in issues if i["severity"] == s) for s in ("error", "warning", "note")},
        }
    return None


ORDER = {"note": 1, "warning": 2, "error": 3}

# ---------------------------------------------------------------- problem checker


def check(p):
    """Every problem found, each with what's wrong and how to fix it. Each kind of check is one function in
    CHECKS below, called with the project and add(severity, state, what, fix, provinces=(), button=None)."""
    out = []

    def add(sev, state, what, fix, provinces=(), button=None):
        i = {"severity": sev, "state": state, "what": what, "fix": fix, "provinces": list(provinces)}
        if button:
            i["button"] = button  # "Fix it for me" (fix_ops.py): {"label", "group", "item"} or a choice form
        out.append(i)

    for fn in CHECKS:
        fn(p, add)
    # provinces the border brush cut into pieces (only while those edits wait to be saved: needs the picture)
    ws = getattr(p, "workspace", None)
    if ws is not None and getattr(ws, "_painted", None):
        out += ws.piece_problems()
    sev_rank = {"error": 0, "warning": 1, "note": 2}
    out.sort(key=lambda i: (sev_rank.get(i["severity"], 9), i.get("state") or "", i.get("what") or ""))
    return out


def _check_duplicates(p, add):
    """Provinces or states defined twice, and state ids used twice."""
    for msg in p.problems:
        add("error", None, msg, "Each province and state may only be defined once. Remove the duplicate.")
    ids = {}
    for k, s in p.states.items():
        ids.setdefault(str(s["id"]), []).append(k)
    for i, keys in ids.items():
        if len(keys) > 1 and i != "None":
            for k in keys:
                add(
                    "error",
                    k,
                    f"State id {i} is used by {len(keys)} states: {', '.join(keys)}.",
                    "Give each state its own id = number in map_data/state_regions.",
                )


def _check_unstated(p, add):
    # land provinces that no state lists
    for pid, terr in p.terrain.items():
        if pid in p.seas or pid in p.lakes or pid in p.province_state:
            continue
        add(
            "warning",
            None,
            f"Province {pid} ({terr}) isn't in any state.",
            "Add it to the provinces = { } list of the state it belongs to in map_data/state_regions. "
            "If it's meant to be impassable wasteland, it still needs a state.",
            [pid],
        )


def _check_land_states(p, add):
    """Each land state: locators, port and naval exit, owners, pops, farms and subsistence building."""
    seas_by_id = {str(s["id"]): k for k, s in p.states.items() if s["is_sea"]}
    sea_prov = {i: p.states[k]["provinces"][0] for i, k in seas_by_id.items() if p.states[k]["provinces"]}
    for k, s in p.states.items():
        if s["is_sea"]:
            continue
        provs = set(s["provinces"])
        name = p.state_name(k)
        # locators
        for kind in ("city", "farm", "mine", "wood"):
            loc = s["locators"].get(kind)
            if not loc:
                add(
                    "warning",
                    k,
                    f"{name} has no {kind} locator.",
                    f'Add {kind} = "xXXXXXX" to the state in map_data/state_regions, using one of its own provinces.',
                    button=_loc_button(k, kind),
                )
            elif loc not in provs:
                where = p.state_name(p.province_state[loc]) if loc in p.province_state else "no state"
                add(
                    "error",
                    k,
                    f"{name}'s {kind} locator {loc} isn't one of its provinces (it's in {where}).",
                    f"Change {kind} = to a province inside {name}.",
                    [loc],
                    button=_loc_button(k, kind),
                )
        port = s["locators"].get("port")
        if port and port not in provs:
            add(
                "error",
                k,
                f"{name}'s port locator {port} isn't one of its provinces.",
                f"Change port = to a coastal province inside {name}.",
                [port],
                button=_port_button(k),
            )
        if port and p.loc and f"HUB_NAME_{k}_port" not in p.loc:
            add(
                "warning",
                k,
                f"{name} has a port locator ({port}) but no port hub name (HUB_NAME_{k}_port).",
                f"Set a port name for {name} under Towns -> Hub names so the port has a clean in-game label.",
                [port],
            )
        if port and not s["naval_exit_id"]:
            add(
                "warning",
                k,
                f"{name} has a port locator but no naval exit.",
                "Add naval_exit_id = <id of the sea zone> so ships can leave its ports, or remove the port.",
                button=_port_button(k),
            )
        if s["naval_exit_id"] and not port:
            add(
                "warning",
                k,
                f"{name} has a naval exit but no port locator.",
                'Add port = "xXXXXXX" with a coastal province of the state.',
                button=_port_button(k, sea_prov.get(str(s["naval_exit_id"]))),
            )
        if s["naval_exit_id"] and str(s["naval_exit_id"]) not in seas_by_id:
            add(
                "error",
                k,
                f"{name}'s naval exit {s['naval_exit_id']} isn't the id of any sea zone.",
                "Use the id = of a sea zone from the mod's sea state regions file.",
            )
        for list_name in ("impassable", "prime_land"):
            for pid in s.get(list_name) or []:
                if pid not in provs:
                    add(
                        "warning",
                        k,
                        f"{name}'s {list_name} lists {pid}, which isn't one of its provinces.",
                        f"Remove {pid} from {list_name} in map_data/state_regions.",
                        [pid],
                    )
        # ownership
        unowned = sorted(provs - set(p.province_owner))
        if s["provinces"] and len(unowned) == len(provs):
            if p.state_pops.get(k, {}).get("total"):
                add(
                    "error",
                    k,
                    f"{name} has pops but nobody owns it.",
                    "Add a create_state for it in common/history/states, or remove its pops.",
                )
            else:
                add(
                    "note",
                    k,
                    f"{name} isn't owned by anyone at the start.",
                    "Fine if it's meant to be empty land. Otherwise add a create_state in common/history/states.",
                )
        elif unowned:
            add(
                "warning",
                k,
                f"{len(unowned)} of {name}'s provinces aren't owned by anyone.",
                "Add them to an owned_provinces list in common/history/states (they're probably missing "
                "after provinces were moved).",
                unowned,
            )
        for tag in p.state_owners.get(k, {}):
            if tag not in p.countries:
                add(
                    "error",
                    k,
                    f"{name} is owned by {tag}, which isn't defined.",
                    f"Define {tag} in common/country_definitions, or give the state another owner.",
                )
        for tag, n in p.state_pops.get(k, {}).get("by_country", {}).items():
            if tag not in p.state_owners.get(k, {}):
                add(
                    "error",
                    k,
                    f"{name} has pops for {tag}, but {tag} owns no part of it.",
                    f"Change region_state:{tag} in common/history/pops to the real owner, or give {tag} part of the state.",
                    button={
                        "label": "Fix it…",
                        "choice": "pops",
                        "state": k,
                        "tag": tag,
                        "people": n,
                        "owners": sorted(p.state_owners.get(k, {})),
                    },
                )
        if p.state_owners.get(k) and not p.state_pops.get(k, {}).get("total"):
            add(
                "warning",
                k,
                f"{name} is owned but has no pops.",
                "Add create_pop entries for it in common/history/pops.",
            )
        if s["arable_resources"] and not _num(s["arable_land"]):
            add(
                "warning",
                k,
                f"{name} allows farms but has no arable land.",
                "Give it arable_land = a number, or remove arable_resources.",
            )
        if not s["subsistence_building"]:
            add(
                "warning",
                k,
                f"{name} has no subsistence building.",
                'Add subsistence_building = "building_subsistence_farm" (or another one).',
            )


def _check_owned_history(p, add):
    # provinces owned in history but sitting in another state
    for pid, tag in p.province_owner.items():
        if pid not in p.province_state:
            add(
                "error",
                None,
                f"{tag} owns province {pid}, but it isn't in any state.",
                "Remove it from owned_provinces in common/history/states, or add it to a state.",
                [pid],
            )

    # provinces owned under one state in history but sitting in another state in map_data
    for pid, hs in p.province_history_state.items():
        rs = p.province_state.get(pid)
        if rs and rs != hs:
            add(
                "error",
                hs,
                f"{p.state_name(hs)}'s history gives {p.province_owner.get(pid)} province {pid}, "
                f"but that province is in {p.state_name(rs)}.",
                f"Move {pid} to s:{rs} in common/history/states, or put it back in {hs}.",
                [pid],
            )


def _check_capitals(p, add):
    # capitals
    for tag in {t for owners in p.state_owners.values() for t in owners}:
        c = p.countries.get(tag)
        if c and c["capital"] and tag not in p.state_owners.get(c["capital"], {}):
            add(
                "note",
                c["capital"] if c["capital"] in p.states else None,
                f"{p.country_name(tag)} ({tag}) has its capital in {c['capital']}, but doesn't own it.",
                "The game picks another capital, so it still works (the unmodded game does this too). "
                "To control which one, change capital = in common/country_definitions to a state it owns.",
            )


def _check_war_damage(p, add):
    # war damage: every owner of a war-damaged state should have its own line
    for k, dmg in getattr(p, "devastation", {}).items():
        owners = p.state_owners.get(k, {})
        for tag in sorted(set(owners) - set(dmg)):
            src = max(dmg, key=lambda x: (owners.get(x, {}).get("provinces", 0), dmg[x]))
            add(
                "note",
                k,
                f"{p.country_name(tag)} ({tag})'s part of {p.state_name(k)} has no war damage, but "
                f"{', '.join(f'{x} {dmg[x]:g}' for x in sorted(dmg))} do.",
                f"In the Edit panel, War damage box, press 'Add the missing war damage' (copies {src}'s {dmg[src]:g}). "
                f"Or add region_state:{tag} = {{ add_devastation = {dmg[src]:g} }} to s:{k} in common/history/states.",
                button=_dmg_button(k),
            )
        for tag in sorted(set(dmg) - set(owners)):
            add(
                "warning",
                k,
                f"{p.state_name(k)} has war damage for {tag}, which owns none of it.",
                f"Take the region_state:{tag} line out of s:{k} in common/history/states.",
                button=_dmg_button(k),
            )


def _check_traits(p, add):
    # state traits: every trait a state names must be defined, with an icon that exists
    defs = _trait_defs(p)
    for k, s in p.states.items():
        for t in s.get("traits", []):
            if t not in defs:
                add(
                    "error",
                    k,
                    f"{p.state_name(k)} has the trait {t}, but no file in common/state_traits defines it.",
                    "Make the trait (Edit panel, State traits), or take it off the state.",
                )
    for t, icon in defs.items():
        if icon and not p.file(icon):
            add(
                "warning",
                None,
                f"The trait {t} uses the icon {icon}, which isn't in the mod or the game.",
                "Change its icon (Edit panel, State traits, Change).",
            )


def _check_spline_anchors(p, add):
    """Validate spline_network.splnet version and check that all hub/road anchors sit inside the map."""
    sp_path = p.file("gfx/map/spline_network/spline_network.splnet")
    if not sp_path:
        return
    try:
        from .splnet import Splnet, SplnetError

        net = Splnet(p.read_bytes(sp_path))
    except (OSError, SplnetError):
        return
    if not getattr(net, "spline_write_supported", True):
        add(
            "warning",
            None,
            net.version_warning or f"Unsupported spline_network.splnet version {net.version}.",
            "Spline editing is disabled for this format version to prevent corrupting spline_network.splnet.",
        )
        return
    W, H = getattr(p, "map_w", 0), getattr(p, "map_h", 0)
    if not W or not H:
        return
    # Horizontal x can legitimately wrap past [0, W] across the Pacific dateline; vertical z cannot
    oob = [
        (aid, x, z)
        for aid, (x, z) in net.anchors.items()
        if not (-W <= x <= 2 * W and -1 <= z <= H + 1)
    ]
    if oob:
        sample = ", ".join(f"anchor {aid} ({x:.1f}, {z:.1f})" for aid, x, z in sorted(oob)[:5])
        add(
            "warning",
            None,
            f"{len(oob)} spline anchor(s) in spline_network.splnet lie outside the {W}x{H} map ({sample}).",
            "Check moved hub pictures or regenerate road/naval splines for affected states.",
        )


def _check_canals(p, add):
    """Warn if an artificial canal in common/strait_definitions has no canal building opening it."""
    opened = set()
    for path in p.folder_files("common/buildings"):
        try:
            t = p.read_text(path)
        except OSError:
            continue
        if "strait" in t:
            opened.update(re.findall(r'\bstrait\s*=\s*"?(\w+)"?', t))
    seen = {}
    for path in p.folder_files("common/strait_definitions"):
        try:
            t = p.read_text(path)
        except OSError:
            continue
        for c in te.children(t):
            body = t[c["open"] : c["close"]]
            m = re.search(r"\btype\s*=\s*(\w+)", body)
            seen[c["key"]] = m.group(1).lower() if m else ""
    for key, kind in sorted(seen.items()):
        if kind == "artificial" and key not in opened:
            label = p.loc.get(key) or key
            add(
                "warning",
                None,
                f"Artificial canal '{label}' ({key}) has no canal building.",
                "Fleets stay blocked until a canal building with strait = "
                f"{key} is built (add one under Water -> Canal building, or change the crossing to a Natural strait).",
            )


CHECKS = [
    _check_duplicates,
    _check_unstated,
    _check_land_states,
    _check_owned_history,
    _check_capitals,
    _check_war_damage,
    _check_traits,
    _check_canals,
    _check_spline_anchors,
]


def _loc_button(k, kind):
    return {
        "label": "Fix it",
        "group": f"locator:{kind}",
        "group_label": f"{kind} locators",
        "item": {"fix": "locator", "state": k, "kind": kind},
    }


def _port_button(k, sea=None):
    item = {"fix": "port", "state": k}
    if sea:
        item["sea"] = sea
    return {"label": "Fix it", "group": "port", "group_label": "ports and naval exits", "item": item}


def _dmg_button(k):
    return {
        "label": "Fix it",
        "group": "war_damage",
        "group_label": "war damage lines",
        "item": {"fix": "war_damage", "state": k},
    }


def _trait_defs(p):
    """{trait key: icon} from common/state_traits, including new files with unsaved edits."""
    files = {os.path.basename(x).lower(): x for x in p.folder_files("common/state_traits")}
    out = {}
    for name in sorted(files):
        try:
            t = p.read_text(files[name])
        except OSError:
            continue
        for c in te.children(t):
            m = re.search(r'\bicon\s*=\s*"?([^"\s}]+)', t[c["open"] : c["close"]])
            out[c["key"]] = m.group(1) if m else ""
    return out
