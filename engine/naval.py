"""Ship routes: the data the browser needs (sea route file, straits and canals, ship speeds, defines).

The route itself is found in the browser (web/viewer.html, "Ship routes"), because it needs the
water pixels of provinces.png and Python here has no image library yet. Once Pillow/NumPy are
installed (planned for the render command) the route search can move here for the command line.
Days = route cost / (ship speed x a factor), the factor timed once in game.
"""

import os
import re
import struct

from .pdx import parse_file, prov_id


def map_size(p):
    """Width and height of provinces.png, read from its header."""
    with open(p.file("map_data/provinces.png"), "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def _defines(p):
    """NTravelNetwork values, the mod's overriding the game's."""
    vals = {}
    for path in p.folder_files("common/defines"):
        try:
            tree = parse_file(path)
        except Exception:
            continue
        for key, block in tree.items():
            if key == "NTravelNetwork" and hasattr(block, "items"):
                for k, v in block.items():
                    try:
                        vals[k] = float(v)
                    except (TypeError, ValueError):
                        pass
    return vals


def ship_speeds(p):
    """ship_type key -> ship_movement_speed_add, from common/ship_types (the mod's replacing the game's)."""
    out = {}
    for path in p.folder_files("common/ship_types"):
        try:
            tree = parse_file(path)
        except Exception:
            continue
        for key, block in tree.items():
            if not hasattr(block, "get"):
                continue
            mod = block.get("modifier")
            sp = mod.get("ship_movement_speed_add") if hasattr(mod, "get") else None
            if sp is not None:
                try:
                    out[key] = {
                        "speed": float(sp),
                        "group": str(block.get("ship_group", "")),
                        "name": p.loc.get(key, key),
                    }
                except ValueError:
                    pass
    return out


def network(p, adjacencies):
    """Everything the browser needs to find ship routes.

    The game builds most of its sea routes when it starts: a hex grid over open water
    (NAVAL_NODE_HEX_SPACING) plus coast contours. naval_network.txt holds only part of that
    (coasts and harbours, in 27 unconnected pieces), so the browser builds a water grid from
    provinces.png and adds the file's nodes and links to it for harbours and narrow straits.
    """
    W, H = map_size(p)
    path = p.file("common/travel_network/naval_network.txt")
    nodes, links = [], []
    if path:
        text = open(path, "r", encoding="utf-8-sig", errors="replace").read()
        ci = text.index("connections")
        # y in the file counts from the bottom of the map: turn it round to match provinces.png
        for m in re.findall(r"province=(\w+)\s+x=(-?[\d.]+)\s+y=(-?[\d.]+)\s+type=(\w+)", text[:ci]):
            nodes.append([prov_id(m[0]), round(float(m[1]) % W, 1), round(H - float(m[2]), 1), m[3]])
        n = len(nodes)
        for a, b in re.findall(r"from=(\d+)\s+to=(\d+)", text[ci:]):
            if int(a) < n and int(b) < n:
                links.append([int(a), int(b)])
    straits = []
    for a in adjacencies:
        s = a.get("strait")
        if s:
            straits.append(
                {
                    "key": s["key"],
                    "kind": s.get("kind", ""),
                    "from": a["from"],
                    "to": a["to"],
                    "start": a["start"],
                    "stop": a["stop"],
                    "name": s["key"].split("_", 1)[1].replace("_", " ").title(),
                }
            )
    speeds = ship_speeds(p)
    ports = state_ports(p, H)
    return {
        "width": W,
        "height": H,
        "file": path
        and os.path.relpath(path, p.mod if p.source(path) == "mod" else p.game).replace("\\", "/"),
        "file_source": path and p.source(path),
        "nodes": nodes,
        "links": links,
        "straits": straits,
        "defines": _defines(p),
        "ports": ports,
        "ships": [
            {"key": k, "name": v["name"], "speed": v["speed"], "group": v["group"]}
            for k, v in sorted(speeds.items(), key=lambda kv: (kv[1]["group"], kv[1]["speed"]))
        ],
    }


def state_ports(p, H):
    """Each coastal state's port: its port province, the sea state of its naval exit, and where the
    game draws the port (gfx/map/map_object_data/generated_map_object_locators_port.txt; the
    instance id is the state id, position x and z, z counting from the bottom of the map)."""
    pos = {}
    path = p.file("gfx/map/map_object_data/generated_map_object_locators_port.txt")
    if path:
        text = open(path, "r", encoding="utf-8-sig", errors="replace").read()
        for m in re.finditer(r"id\s*=\s*(\d+)\s+position\s*=\s*\{\s*([-\d.]+)\s+[-\d.]+\s+([-\d.]+)", text):
            pos[m.group(1)] = [round(float(m.group(2)), 1), round(H - float(m.group(3)), 1)]
    by_id = {str(st.get("id")): k for k, st in p.states.items() if st.get("id") is not None}
    out = {}
    for k, st in p.states.items():
        exit_id = st.get("naval_exit_id")
        port = (st.get("locators") or {}).get("port")
        if exit_id is None or not port:
            continue
        out[k] = {
            "port": port,
            "name": p.hub_names(k).get("port"),
            "exit": by_id.get(str(exit_id)),
            "pos": pos.get(str(st.get("id"))),
        }
    return out
