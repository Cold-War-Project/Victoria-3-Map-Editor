"""A project: one mod folder on top of the game's own files.

Loads the map data the way the game does:
- folders named in the mod's replace_paths ignore the game's files,
- otherwise a mod file with the same name replaces the game's file, and new files are added.
Read only: nothing here writes to disk (engine/edits.py does the editing).
"""

import colorsys
import json
import os
import re
import time

from . import locations, pdx
from .pdx import Block, Tagged, prov_id, strip_scope

# found through Steam, or set in settings.json (engine/locations.py); the fallback is Steam's usual place
DEFAULT_GAME = locations.find_game() or os.path.join(r"C:\Program Files (x86)\Steam", locations.GAME_FOLDER)
DEFAULT_MOD_FOLDER = locations.mod_folder()


def read_metadata(mod_path):
    p = os.path.join(mod_path, ".metadata", "metadata.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        # metadata.json sometimes has trailing commas; fall back to a rough read
        text = open(p, "r", encoding="utf-8-sig", errors="replace").read()
        name = re.search(r'"name"\s*:\s*"([^"]*)"', text)
        paths = (
            re.findall(r'"([a-z_]+(?:/[a-z_]+)*)"', text.split("replace_paths", 1)[-1])
            if "replace_paths" in text
            else []
        )
        return {
            "name": name.group(1) if name else os.path.basename(mod_path),
            "game_custom_data": {"replace_paths": paths},
        }


def list_mods(folder=DEFAULT_MOD_FOLDER):
    mods = []
    if not os.path.isdir(folder):
        return mods
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        meta = read_metadata(path) if os.path.isdir(path) else None
        if meta is not None:
            mods.append({"folder": name, "path": path, "name": meta.get("name") or name})
    return mods


def _color(value):
    """Turn a Paradox colour value into (r, g, b) 0-255, or None."""
    tag = "rgb"
    if isinstance(value, Tagged):
        tag, value = value.tag, value.block
    if not isinstance(value, Block):
        return None
    try:
        nums = [float(v) for v in value.values()[:3]]
    except ValueError:
        return None
    if len(nums) < 3:
        return None
    if tag == "hsv":
        r, g, b = colorsys.hsv_to_rgb(*nums)
        return [round(r * 255), round(g * 255), round(b * 255)]
    if tag == "hsv360":
        r, g, b = colorsys.hsv_to_rgb(nums[0] / 360, nums[1] / 100, nums[2] / 100)
        return [round(r * 255), round(g * 255), round(b * 255)]
    if all(v <= 1.0 for v in nums) and any(v != int(v) for v in nums):
        return [round(v * 255) for v in nums]
    return [int(v) for v in nums]


class Project:
    def __init__(self, mod_path, game_path=DEFAULT_GAME):
        self.mod = os.path.normpath(mod_path) if mod_path else None
        self.game = os.path.normpath(game_path)
        meta = read_metadata(self.mod) if self.mod else None
        self.name = (meta or {}).get("name") or (os.path.basename(self.mod) if self.mod else "Vanilla")
        rp = ((meta or {}).get("game_custom_data") or {}).get("replace_paths") or []
        self.replace_paths = {p.strip().strip("/").replace("\\", "/").lower() for p in rp}
        self.problems = []  # things the loader noticed, shown by "check" later
        t = time.time()
        self._load()
        self.load_seconds = round(time.time() - t, 1)

    # ---------- finding files ----------

    def folder_files(self, rel, ext=".txt"):
        """Files the game would load from a folder, in load order (by file name)."""
        rel = rel.replace("\\", "/").strip("/")
        found = {}
        if rel.lower() not in self.replace_paths or not self.mod:
            d = os.path.join(self.game, rel)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(ext):
                        found[f.lower()] = os.path.join(d, f)
        if self.mod:
            d = os.path.join(self.mod, rel)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(ext):
                        found[f.lower()] = os.path.join(d, f)
        return [found[k] for k in sorted(found)]

    def file(self, rel):
        """A single file: the mod's copy if it has one, else the game's."""
        if self.mod:
            p = os.path.join(self.mod, rel)
            if os.path.isfile(p):
                return p
        p = os.path.join(self.game, rel)
        return p if os.path.isfile(p) else None

    def source(self, path):
        """'mod' or 'game', for showing where something comes from."""
        if self.mod and os.path.normcase(path).startswith(os.path.normcase(self.mod)):
            return "mod"
        return "game"

    # ---------- loading ----------

    def _load(self):
        self.reload_map()
        self.reload_states()
        self._load_countries()
        self.reload_terrain()
        self.reload_localisation()

    def reload_map(self):
        self.seas, self.lakes = set(), set()
        p = self.file("map_data/default.map")
        if not p:
            self.problems.append("map_data/default.map not found")
            return
        b = pdx.parse_file(p)
        for v in (b.get("sea_starts") or Block()).values():
            self.seas.add(prov_id(v))
        for v in (b.get("lakes") or Block()).values():
            self.lakes.add(prov_id(v))

    def reload_states(self):
        """Read states, ownership and pops again (after an edit)."""
        self._load_state_regions()
        self._load_history_states()
        self._load_pops()

    def _load_state_regions(self):
        self.states = {}  # STATE_X -> dict
        self.province_state = {}  # x123456 -> STATE_X
        for path in self.folder_files("map_data/state_regions"):
            src = self.source(path)
            fname = os.path.basename(path)
            for key, body in pdx.parse_file(path).items():
                if not isinstance(body, Block):
                    continue
                provs = [prov_id(v) for v in (body.get("provinces") or Block()).values()]
                resources = []
                for r in body.get_all("resource"):
                    if isinstance(r, Block):
                        resources.append(
                            {
                                "type": r.get("type"),
                                "discovered": int(float(r.get("discovered_amount", 0) or 0)),
                                "undiscovered": int(float(r.get("undiscovered_amount", 0) or 0)),
                            }
                        )
                capped = {}
                cb = body.get("capped_resources")
                if isinstance(cb, Block):
                    for k, v in cb.items():
                        try:
                            capped[k] = int(float(v))
                        except ValueError:
                            capped[k] = v
                st = {
                    "key": key,
                    "id": body.get("id"),
                    "file": fname,
                    "path": path,
                    "from": src,
                    "provinces": provs,
                    "subsistence_building": body.get("subsistence_building"),
                    "traits": list((body.get("traits") or Block()).values()),
                    "arable_land": body.get("arable_land"),
                    "arable_resources": list((body.get("arable_resources") or Block()).values()),
                    "capped_resources": capped,
                    "resources": resources,
                    "naval_exit_id": body.get("naval_exit_id"),
                    "locators": {
                        k: prov_id(body.get(k))
                        for k in ("city", "port", "farm", "mine", "wood")
                        if body.get(k)
                    },
                    "is_sea": all(p in self.seas for p in provs) and bool(provs),
                }
                if key in self.states:
                    self.problems.append(f"{key} is defined twice (second time in {fname})")
                self.states[key] = st
                for p in provs:
                    if p in self.province_state and self.province_state[p] != key:
                        self.problems.append(f"Province {p} is in both {self.province_state[p]} and {key}")
                    self.province_state[p] = key

    def _load_history_states(self):
        self.province_owner = {}  # x123456 -> TAG
        self.state_owners = {}  # STATE_X -> {TAG: {"provinces": n, "type": ...}}
        self.homelands = {}  # STATE_X -> [culture]
        self.claims = {}  # STATE_X -> [TAG]
        self.devastation = {}  # STATE_X -> {TAG: add_devastation} (region_state:TAG = { add_devastation = n })
        self.history_file = {}  # STATE_X -> the history file that sets it up
        self.province_history_state = {}  # x123456 -> the s:STATE_X block that lists it as owned
        for path in self.folder_files("common/history/states"):
            root = pdx.parse_file(path)
            for top_key, top in root.items():
                if not isinstance(top, Block):
                    continue
                for skey, sbody in top.items():
                    if not isinstance(sbody, Block):
                        continue
                    state = strip_scope(skey)
                    self.history_file.setdefault(state, path)
                    for cs in sbody.get_all("create_state"):
                        if not isinstance(cs, Block):
                            continue
                        tag = strip_scope(cs.get("country") or "")
                        provs = [prov_id(v) for v in (cs.get("owned_provinces") or Block()).values()]
                        for p in provs:
                            self.province_owner[p] = tag
                            self.province_history_state[p] = state
                        info = self.state_owners.setdefault(state, {}).setdefault(
                            tag, {"provinces": 0, "type": None}
                        )
                        info["provinces"] += len(provs)
                        info["type"] = cs.get("state_type") or info["type"]
                    for rk, rv in sbody.items():
                        if isinstance(rk, str) and rk.startswith("region_state:") and isinstance(rv, Block):
                            d = rv.get("add_devastation")
                            try:
                                self.devastation.setdefault(state, {})[rk.split(":", 1)[1]] = float(d)
                            except (TypeError, ValueError):
                                pass
                    for h in sbody.get_all("add_homeland"):
                        if isinstance(h, str):
                            self.homelands.setdefault(state, []).append(strip_scope(h))
                    for c in sbody.get_all("add_claim"):
                        if isinstance(c, str):
                            self.claims.setdefault(state, []).append(strip_scope(c))

    def _load_pops(self):
        self.state_pops = {}  # STATE_X -> {"total": n, "by_country": {}, "by_culture": {}, "by_type": {}}
        self.pops_file = {}  # STATE_X -> the pops file that has its pops
        for path in self.folder_files("common/history/pops"):
            root = pdx.parse_file(path)
            for top_key, top in root.items():
                if not isinstance(top, Block):
                    continue
                for skey, sbody in top.items():
                    if not isinstance(sbody, Block):
                        continue
                    state = strip_scope(skey)
                    self.pops_file.setdefault(state, path)
                    rec = self.state_pops.setdefault(
                        state, {"total": 0, "by_country": {}, "by_culture": {}, "by_type": {}}
                    )
                    for rkey, rbody in sbody.items():
                        if not isinstance(rbody, Block):
                            continue
                        tag = strip_scope(rkey)
                        for cp in rbody.get_all("create_pop"):
                            if not isinstance(cp, Block):
                                continue
                            try:
                                size = int(float(cp.get("size", 0) or 0))
                            except ValueError:
                                continue
                            culture = cp.get("culture") or "?"
                            ptype = cp.get("pop_type") or "(automatic)"
                            rec["total"] += size
                            rec["by_country"][tag] = rec["by_country"].get(tag, 0) + size
                            rec["by_culture"][culture] = rec["by_culture"].get(culture, 0) + size
                            rec["by_type"][ptype] = rec["by_type"].get(ptype, 0) + size

    def _load_countries(self):
        self.countries = {}  # TAG -> {"color": [r,g,b], ...}
        for path in self.folder_files("common/country_definitions"):
            for tag, body in pdx.parse_file(path).items():
                if not isinstance(body, Block):
                    continue
                self.countries[tag] = {
                    "tag": tag,
                    "color": _color(body.get("color")) or [128, 128, 128],
                    "capital": body.get("capital"),
                    "cultures": list((body.get("cultures") or Block()).values()),
                    "tier": body.get("tier"),
                    "type": body.get("country_type"),
                    "file": os.path.basename(path),
                }

    def reload_terrain(self):
        self.terrain = {}
        p = self.file("map_data/province_terrains.txt")
        if not p:
            return
        for line in pdx.read_text(p).splitlines():
            m = re.match(r'\s*(x?[0-9A-Fa-f]{6})\s*=\s*"?([\w]+)"?', line)
            if m:
                self.terrain[prov_id(m.group(1))] = m.group(2)

    def reload_localisation(self):
        """Only the names the map needs: states, countries, city/port/etc. names (HUB_NAME_*) and ship types."""
        self.loc = {}
        want = re.compile(
            r'^\s*((?:STATE_|HUB_NAME_|ship_type_)[\w]+|[A-Z][A-Z0-9]{2}(?:_ADJ)?):\d*\s+"(.*)"\s*(?:#.*)?$'
        )
        folders = []
        for base in (self.game, self.mod):
            if not base:
                continue
            folders.append(os.path.join(base, "localization", "english"))
            folders.append(os.path.join(base, "localization", "replace", "english"))
            folders.append(os.path.join(base, "localization", "replace"))
        for folder in folders:
            if not os.path.isdir(folder):
                continue
            for dirpath, _, files in os.walk(folder):
                for f in sorted(files):
                    if not f.lower().endswith(".yml"):
                        continue
                    if "english" not in f.lower() and "l_english" not in f.lower():
                        continue
                    try:
                        text = pdx.read_text(os.path.join(dirpath, f))
                    except OSError:
                        continue
                    if (
                        "STATE_" not in text
                        and "HUB_NAME_" not in text
                        and "_ADJ" not in text
                        and "ship_type_" not in text
                        and len(text) > 200000
                    ):
                        continue
                    for line in text.splitlines():
                        m = want.match(line)
                        if m:
                            self.loc[m.group(1)] = m.group(2)

    # ---------- simple lookups ----------

    def state_name(self, key):
        return self.loc.get(key, key)

    def country_name(self, tag):
        return self.loc.get(tag, tag)

    def hub_names(self, key):
        """City, port, farm, mine and wood names of a state."""
        out = {}
        for kind in ("city", "port", "farm", "mine", "wood"):
            n = self.loc.get(f"HUB_NAME_{key}_{kind}")
            if n:
                out[kind] = n
        return out
