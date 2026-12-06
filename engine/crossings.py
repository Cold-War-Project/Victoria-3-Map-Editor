"""The crossings between provinces: map_data/adjacencies.csv (straits, canals ...) and their
common/strait_definitions, as the map and the render command show them."""

import os

from . import pdx
from .pdx import parse_file, prov_id


def strait_definitions(p):
    """common/strait_definitions: key -> its settings (natural or artificial, blockade rules ...)."""
    out = {}
    paths = p.folder_files("common/strait_definitions")
    if p.mod:  # new files that wait to be saved (the editor's own straits file)
        here = os.path.normcase(os.path.join(p.mod, "common", "strait_definitions"))
        known = {os.path.normcase(os.path.abspath(x)) for x in paths}
        paths += [k for k in pdx.OVERLAY if k.startswith(here) and k.endswith(".txt") and k not in known]
    for path in paths:
        for key, b in parse_file(path).items():
            if not hasattr(b, "get"):
                continue
            d = {
                "key": key,
                "kind": str(b.get("type", "")),
                "file": os.path.relpath(path, p.mod if p.source(path) == "mod" else p.game).replace(
                    "\\", "/"
                ),
                "source": p.source(path),
            }
            for k in (
                "total_block_requires_full_control",
                "military_block_requires_full_control",
                "tolls_require_full_control",
                "grievance_mult",
            ):
                if b.get(k) is not None:
                    d[k] = str(b.get(k))
            for k in (
                "first_land_endpoint",
                "second_land_endpoint",
                "first_sea_endpoint",
                "second_sea_endpoint",
            ):
                if b.get(k) is not None:
                    d[k] = prov_id(str(b.get(k)))
            out[key] = d
    return out


def _match_strait(a, defs):
    """The strait definition for an adjacency line: same two sea provinces, else the same name after canal_/strait_."""
    pair = {a["from"], a["to"]}
    for d in defs.values():
        if {d.get("first_sea_endpoint"), d.get("second_sea_endpoint")} == pair:
            return d
    name = a["type"].split("_", 1)[1] if "_" in a["type"] else a["type"]
    for d in defs.values():
        if d["key"].split("_", 1)[-1] == name:
            return d
    return None


def adjacencies(p):
    """The crossings in map_data/adjacencies.csv (straits, canals ...)."""
    defs = strait_definitions(p)
    path = p.file("map_data/adjacencies.csv")
    out = []
    if not path:
        return out
    lines = pdx.read_text(path).splitlines()  # with edits that wait to be saved
    game_path = os.path.join(p.game, "map_data", "adjacencies.csv")
    game_lines = set()
    if os.path.isfile(game_path):
        with open(game_path, "r", encoding="utf-8-sig", errors="replace") as f:
            game_lines = {line.strip().lower() for line in f.read().splitlines()}
    for line in lines[1:]:
        cols = line.split(";")
        if len(cols) < 8 or not cols[0].strip() or cols[0].strip().startswith("#"):
            continue
        try:
            nums = [int(float(c)) for c in cols[4:8]]
        except ValueError:
            continue
        out.append(
            {
                "from": prov_id(cols[0]),
                "to": prov_id(cols[1]),
                "type": cols[2].strip(),
                "through": cols[3].strip(),
                "start": nums[0:2],
                "stop": nums[2:4],
                "rule": cols[8].strip() if len(cols) > 8 else "",
                "comment": cols[9].strip() if len(cols) > 9 else "",
                "in_game": line.strip().lower() in game_lines,
            }
        )
        if out[-1]["type"] not in ("sea", "river", "impassable", "special"):
            out[-1]["strait"] = _match_strait(out[-1], defs)
    return out
