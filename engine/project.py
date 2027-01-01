"""A project: one mod folder on top of the game's own files.

Loads the map data the way the game does:
- folders named in the mod's replace_paths ignore the game's files,
- otherwise a mod file with the same name replaces the game's file, and new files are added.
Read only: nothing here writes to disk (engine/edits.py does the editing).
"""

import colorsys
import hashlib
import json
import os
import re
import struct
import time

from . import locations, pdx
from .pdx import _MISSING, VFS, Block, Tagged, prov_id, strip_scope


# Resolved dynamically on demand (never frozen at import time so Settings changes apply live)
def default_game():
    return locations.find_game() or os.path.join(r"C:\Program Files (x86)\Steam", locations.GAME_FOLDER)


def default_mod_folder():
    return locations.mod_folder()


def __getattr__(name):
    if name == "DEFAULT_GAME":
        return default_game()
    if name == "DEFAULT_MOD_FOLDER":
        return default_mod_folder()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def read_metadata(mod_path):
    p = os.path.join(mod_path, ".metadata", "metadata.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8-sig") as f:
            text = f.read()
    except OSError:
        return None
    try:
        return json.loads(text)
    except ValueError:
        # metadata.json often has trailing commas before } or ]; strip them cleanly before json.loads
        cleaned = re.sub(r",\s*([}\]])", r"\1", text)
        try:
            return json.loads(cleaned)
        except ValueError:
            name = re.search(r'"name"\s*:\s*"([^"]*)"', text)
            return {
                "name": name.group(1) if name else os.path.basename(mod_path),
                "game_custom_data": {"replace_paths": []},
            }


def list_mods(folder=None):
    if folder is None:
        folder = locations.mod_folder()
    mods = []
    if not os.path.isdir(folder):
        return mods
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        meta = read_metadata(path) if os.path.isdir(path) else None
        if meta is not None:
            mods.append(
                {
                    "folder": name,
                    "path": path,
                    "name": meta.get("name") or name,
                    "id": meta.get("id") or "",
                    "relationships": meta.get("relationships") or [],
                }
            )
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


def _norm_replace_paths(meta):
    rp = ((meta or {}).get("game_custom_data") or {}).get("replace_paths") or []
    return {p.strip().strip("/").replace("\\", "/").lower() for p in rp if isinstance(p, str) and p.strip()}


def _is_replaced(rel, replace_paths):
    """True if `rel` or any ancestor directory of `rel` is listed in `replace_paths`."""
    if not replace_paths:
        return False
    cur = rel.replace("\\", "/").strip("/").lower()
    while cur:
        if cur in replace_paths:
            return True
        if "/" not in cur:
            break
        cur = cur.rsplit("/", 1)[0]
    return False


class Project:
    def __init__(self, mod_path, game_path=None, base_mods=None):
        if game_path is None:
            game_path = default_game()
        self.mod = os.path.abspath(mod_path) if mod_path else None
        self.game = os.path.abspath(game_path)
        self.base_mods = [os.path.abspath(b) for b in (base_mods or []) if b]
        self._base_replace = {b: _norm_replace_paths(read_metadata(b)) for b in self.base_mods}
        meta = read_metadata(self.mod) if self.mod else None
        self.metadata = meta or {}
        self.name = self.metadata.get("name") or (os.path.basename(self.mod) if self.mod else "Vanilla")
        self.replace_paths = _norm_replace_paths(meta)
        self.vfs = VFS()
        self._parse_cache = {}  # norm path -> (sha1, parsed Block)
        self._map_problems = []
        self._region_problems = []
        t = time.time()
        self._load()
        self.load_seconds = round(time.time() - t, 1)

    @property
    def problems(self):
        return self._map_problems + self._region_problems

    def read_text(self, path):
        t = self.vfs.get_text(path)
        if t is not None:
            return t
        return pdx.read_text(path)

    def read_bytes(self, path):
        b = self.vfs.get_bytes(path)
        if b is not _MISSING:
            if b is None:
                raise FileNotFoundError(path)
            return b
        with open(path, "rb") as f:
            return f.read()

    def parse_file(self, path):
        text = self.read_text(path)
        k = os.path.normcase(os.path.abspath(path))
        digest = hashlib.sha1(text.encode("utf-8", errors="surrogatepass")).digest()
        hit = self._parse_cache.get(k)
        if hit is not None and hit[0] == digest:
            return hit[1]
        parsed = pdx.parse(text)
        self._parse_cache[k] = (digest, parsed)
        return parsed

    # ---------- finding files ----------

    def _layers(self):
        """Ordered [(root_path, replace_paths, is_active_mod)] from lowest (game) to highest (mod)."""
        layers = [(self.game, set(), False)]
        for b in self.base_mods:
            layers.append((b, self._base_replace.get(b, set()), False))
        if self.mod:
            layers.append((self.mod, self.replace_paths, True))
        return layers

    def folder_files(self, rel, ext=".txt", recursive=False):
        """Files the game would load from a folder, in load order (respecting base_mods & ancestor replace_paths)."""
        rel = rel.replace("\\", "/").strip("/")
        ext_l = ext.lower()
        found = {}
        for root, rpaths, is_active in self._layers():
            if _is_replaced(rel, rpaths):
                found.clear()
            d = os.path.join(root, rel)
            if os.path.isdir(d):
                if recursive:
                    for dirpath, _dirs, files in os.walk(d):
                        for f in files:
                            if not f.lower().endswith(ext_l):
                                continue
                            full = os.path.join(dirpath, f)
                            if is_active and self.vfs.is_deleted(full):
                                continue
                            key = os.path.relpath(full, d).replace("\\", "/").lower()
                            found[key] = full
                else:
                    for f in os.listdir(d):
                        if f.lower().endswith(ext_l):
                            full = os.path.join(d, f)
                            if is_active and self.vfs.is_deleted(full):
                                continue
                            found[f.lower()] = full
            if is_active:
                for p in self.vfs.folder_paths(d, ext, recursive=recursive):
                    key = os.path.relpath(p, d).replace("\\", "/").lower() if recursive else os.path.basename(p).lower()
                    found[key] = p
        return [found[k] for k in sorted(found)]

    def file(self, rel):
        """A single file: active mod (including VFS) -> base_mods (top-down) -> game, respecting replace_paths."""
        rel_n = rel.replace("\\", "/").strip("/")
        parent = rel_n.rsplit("/", 1)[0] if "/" in rel_n else ""
        layers = self._layers()
        for root, rpaths, is_active in reversed(layers):
            p = os.path.join(root, rel)
            if is_active:
                if self.vfs.has_any(p) or (os.path.isfile(p) and not self.vfs.is_deleted(p)):
                    return p
            else:
                if os.path.isfile(p):
                    return p
            if parent and _is_replaced(parent, rpaths):
                return None
        return None

    def source(self, path):
        """'mod', 'base_mod', or 'game', for showing where something comes from (cross-drive safe)."""
        if self.mod and locations.is_under(path, self.mod):
            return "mod"
        for b in self.base_mods:
            if locations.is_under(path, b):
                return "base_mod"
        return "game"

    def rel_path(self, path):
        """Path relative to whichever layer (mod, base_mods, game) owns `path`."""
        roots = ([self.mod] if self.mod else []) + list(reversed(self.base_mods)) + [self.game]
        for root in roots:
            if locations.is_under(path, root):
                rel = locations.safe_relpath(path, root)
                if rel is not None and not rel.startswith(".."):
                    return rel
        return locations.safe_relpath(path, self.game) or os.path.basename(path)

    # ---------- loading ----------

    def _load(self):
        self.reload_map()
        self.reload_states()
        self._load_countries()
        self.reload_terrain()
        self.reload_localisation()

    def reload_map(self):
        self._map_problems = []
        self.seas, self.lakes = set(), set()
        self.map_w, self.map_h = 0, 0
        png = self.file("map_data/provinces.png")
        if png:
            try:
                head = self.read_bytes(png)[:24]
                if len(head) >= 24:
                    self.map_w, self.map_h = struct.unpack(">II", head[16:24])
            except OSError:
                pass
        p = self.file("map_data/default.map")
        if not p:
            self._map_problems.append("map_data/default.map not found")
            return
        b = self.parse_file(p)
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
        self._region_problems = []
        self.states = {}  # STATE_X -> dict
        self.province_state = {}  # x123456 -> STATE_X
        for path in self.folder_files("map_data/state_regions"):
            src = self.source(path)
            fname = os.path.basename(path)
            for key, body in self.parse_file(path).items():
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
                    "impassable": [prov_id(v) for v in (body.get("impassable") or Block()).values()],
                    "prime_land": [prov_id(v) for v in (body.get("prime_land") or Block()).values()],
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
                    self._region_problems.append(f"{key} is defined twice (second time in {fname})")
                self.states[key] = st
                for p in provs:
                    if p in self.province_state and self.province_state[p] != key:
                        self._region_problems.append(
                            f"Province {p} is in both {self.province_state[p]} and {key}"
                        )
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
            root = self.parse_file(path)
            for _top_key, top in root.items():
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
            root = self.parse_file(path)
            for _top_key, top in root.items():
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
            for tag, body in self.parse_file(path).items():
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
        for line in self.read_text(p).splitlines():
            m = re.match(r'\s*(x?[0-9A-Fa-f]{6})\s*=\s*"?([\w]+)"?', line)
            if m:
                self.terrain[prov_id(m.group(1))] = m.group(2)

    def reload_localisation(self, lang="english"):
        """Only the names the map needs: states (any key), countries (any tag), hubs (HUB_NAME_*) and ship types."""
        self.loc = {}
        state_keys = set(self.states)
        country_keys = set(self.countries) | {f"{t}_ADJ" for t in self.countries}
        want = re.compile(r'^\s*([A-Za-z][A-Za-z0-9_]+):\d*\s+"(.*)"\s*(?:#.*)?$')
        lang_l = (lang or "english").lower()
        rel_folders = [
            f"localization/{lang_l}",
            f"localization/replace/{lang_l}",
            "localization/replace",
        ]
        # Collect files across layers respecting ancestor replace_paths on localization
        layers = self._layers()
        for rel in rel_folders:
            layer_files = {}
            for root, rpaths, is_active in layers:
                if _is_replaced(rel, rpaths):
                    layer_files.clear()
                folder = os.path.join(root, rel)
                if os.path.isdir(folder):
                    for dirpath, _, files in os.walk(folder):
                        for f in sorted(files):
                            if not f.lower().endswith(".yml"):
                                continue
                            if lang_l not in f.lower() and f"l_{lang_l}" not in f.lower():
                                continue
                            full = os.path.join(dirpath, f)
                            if is_active and self.vfs.is_deleted(full):
                                continue
                            key = os.path.relpath(full, folder).replace("\\", "/").lower()
                            layer_files[key] = full
                if is_active:
                    for full in self.vfs.folder_paths(folder, ".yml", recursive=True):
                        if lang_l in os.path.basename(full).lower():
                            key = os.path.relpath(full, folder).replace("\\", "/").lower()
                            layer_files[key] = full
            for _, path in sorted(layer_files.items()):
                try:
                    text = self.read_text(path)
                except OSError:
                    continue
                for line in text.splitlines():
                    m = want.match(line)
                    if not m:
                        continue
                    k = m.group(1)
                    if (
                        k in state_keys
                        or k in country_keys
                        or k.startswith(("STATE_", "HUB_NAME_", "ship_type_"))
                    ):
                        self.loc[k] = m.group(2)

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
