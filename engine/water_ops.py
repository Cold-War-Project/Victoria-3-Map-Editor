"""Lakes into sea, and sea into lakes (part of the Workspace in edits.py).

Owner's rule (2026-12-05): only water changes type here (lake <-> sea). Land <-> water would need the
height map and other map pictures, which this editor never touches.

What tells the game a water province's type:
  map_data/default.map           sea_starts = { ... } (sea) and lakes = { ... } (lake)
  map_data/province_terrains.txt "ocean" (sea) or "lakes" (lake)
  map_data/state_regions/99_seas.txt   every sea province is in a sea state (lakes are in none)
  common/strategic_regions       every sea state is in a water strategic region
  common/travel_network/naval_network.txt   route points of sea provinces. The game does NOT add any
      for lakes made sea (ship test 2026-12-05: "No naval route exists"), so lakes made sea get sea
      lanes from lane_ops.py straight away.
  map_data/adjacencies.csv, common/strait_definitions   straits and canals that end in a sea

Op:
  {"op": "water", "provinces": [...], "to": "sea", "seas": [{"province": "x1DCBCB", "key": "STATE_LAKE_MICHIGAN", "name": "Lake Michigan"}, ...]}
  {"op": "water", "provinces": ["x1DCBCB"], "to": "sea", "new": {"key": "STATE_LAKE_MICHIGAN", "name": "Lake Michigan"}}
      Lakes become sea. In the game every sea state is exactly ONE province (all 106 of the game's are;
      tested 2026-12-05: a 5-province sea state gives "Invalid sea state region ... must have exactly one"),
      so each lake gets its own new sea state (in the mod's 99_seas.txt) with its own water strategic
      region (the editor's own file, see naming.py "water_regions"). Joining an existing sea state is refused.
  {"op": "water", "provinces": [...], "to": "lake"}
      Sea provinces become lakes: out of their sea state (an emptied sea state is removed, with its
      strategic region if that is left empty), out of the sea route points.
"""

import os
import re

import numpy as np

from . import textedit as te
from .errors import EditError
from .pdx import cid, cint, prov_id
from .registry import Edit

DEFAULT_REL = os.path.join("map_data", "default.map")
TERRAIN_REL = os.path.join("map_data", "province_terrains.txt")
NAVAL_REL = os.path.join("common", "travel_network", "naval_network.txt")
ADJ_REL = os.path.join("map_data", "adjacencies.csv")
SEAS_REL = os.path.join("map_data", "state_regions", "99_seas.txt")


class WaterOps:
    def _dm_list(self, t, name):
        b = te.child(t, 0, len(t), name)
        if not b:
            raise EditError(f"default.map has no {name} = {{ }} list.")
        return b

    def _dm_move(self, pids, frm, to):
        """Take pids out of default.map's frm list and add them to its to list."""
        path = self.p.file(DEFAULT_REL)
        t = self.text(path)
        b = self._dm_list(t, frm)
        body = t[b["open"] + 1 : b["close"]]
        for pid in pids:
            body = re.sub(r"[ \t]*(?<![\w])" + pid + r"(?![\w])", "", body, flags=re.I)
        t = t[: b["open"] + 1] + body + t[b["close"] :]
        b = self._dm_list(t, to)
        inner = t[b["open"] + 1 : b["close"]]
        add = " " + " ".join(pids)
        stripped = inner.rstrip()
        t = t[: b["open"] + 1] + stripped + add + inner[len(stripped) :] + t[b["close"] :]
        self.put(path, t)
        (self.p.lakes if frm == "lakes" else self.p.seas).difference_update(pids)
        (self.p.seas if to == "sea_starts" else self.p.lakes).update(pids)

    def _terrain_set(self, pids, terr):
        path = self.p.file(TERRAIN_REL)
        t = self.text(path)
        for pid in pids:
            t, n = re.subn(
                r'^([ \t]*"?' + pid + r'"?\s*=\s*)("?)\w+("?)',
                lambda m: f"{m.group(1)}{m.group(2)}{terr}{m.group(3)}",
                t,
                count=1,
                flags=re.M | re.I,
            )
            if not n:
                t = t.rstrip("\n") + f'\n{pid}="{terr}"\n'
        self.put(path, t)

    def _sea_states(self):
        return {
            k
            for k in self.region_path
            if self.p.states.get(k, {}).get("is_sea") or k in getattr(self, "_new_seas", set())
        }

    def _op_water(self, op):
        to = op.get("to")
        ps = sorted({prov_id(x) for x in op.get("provinces") or []})
        if not ps:
            raise EditError("Select the lake or sea provinces first.")
        if to == "sea":
            return self._lakes_to_sea(ps, op)
        if to == "lake":
            return self._sea_to_lakes(ps)
        raise EditError('Say what they become: "sea" or "lake".')

    # ---------- lake -> sea ----------

    def _lakes_to_sea(self, ps, op):
        bad = [x for x in ps if x not in self.p.lakes]
        if bad:
            kind = lambda x: "sea already" if x in self.p.seas else "land"
            raise EditError(
                "Only lakes can become sea here: " + ", ".join(f"{x} ({kind(x)})" for x in bad) + "."
            )
        if op.get("into"):
            raise EditError(
                "In the game a sea state is exactly one province, so a lake can't join an existing sea. "
                "Each lake becomes its own sea state; name each one."
            )
        seas = op.get("seas")
        if seas is None and op.get("new"):
            if len(ps) > 1:
                raise EditError(
                    "Each lake becomes its own sea state (the game allows one province per sea state): give each one a name."
                )
            seas = [dict(op["new"], province=ps[0])]
        seas = {prov_id(s.get("province", "")): s for s in seas or []}
        missing = [x for x in ps if x not in seas]
        if missing:
            raise EditError("Give a name and key for each lake: " + ", ".join(missing) + ".")
        keys = set()
        for pid in ps:
            s = seas[pid]
            key = (s.get("key") or "").strip().upper()
            name = (s.get("name") or "").strip()
            if not re.fullmatch(r"STATE_[A-Z0-9_]+", key):
                raise EditError(
                    f"{pid}: a sea state's key looks like STATE_LAKE_MICHIGAN (capital letters, numbers and _ only)."
                )
            if key in self.region_path or key in self.base_region_path or key in keys:
                raise EditError(f"There's already a state called {key}.")
            if not name:
                raise EditError(f"{pid}: give the new sea a name, e.g. Lake Michigan.")
            keys.add(key)
            self._new_sea_state(key, name, [pid])
            self.pstate[pid] = key
        self._dm_move(ps, "lakes", "sea_starts")
        self._terrain_set(ps, "ocean")
        self.note(f"{', '.join(ps)}: now sea (default.map sea_starts, terrain ocean).")
        self._op_sea_lanes({"provinces": ps})  # the game adds no route points for them by itself
        coast = self._coastal_land(ps)
        if coast:
            self.note(
                "Land states on its shore: "
                + ", ".join(self.p.state_name(k) for k in coast[:12])
                + (f" and {len(coast) - 12} more" if len(coast) > 12 else "")
                + ". None of them has a port or naval exit here yet; give one a port (Locator: port) and a naval exit to use it."
            )
        self.note(
            "Ships can only reach it from the ocean if a strait or canal joins it (e.g. a St. Lawrence canal), "
            "unless the game's route grid bridges a short gap by itself: check in game."
        )

    def _new_sea_state(self, key, name, ps):
        path = (
            os.path.join(self.p.mod, SEAS_REL)
            if os.path.isfile(os.path.join(self.p.mod, SEAS_REL))
            else self.p.file(SEAS_REL)
        )
        t = self.text(path)
        new_id = self.base_max_id + 1 + self.new_ids
        self.new_ids += 1
        q = '"' if re.search(r'provinces\s*=\s*\{\s*"', t) else ""
        ind = "    " if re.search(r"^    id\s*=", t, re.M) else "\t"
        block = (
            f"{key} = {{\n{ind}id = {new_id}\n{ind}provinces = {{ "
            + " ".join(f"{q}{x}{q}" for x in ps)
            + " }\n}\n"
        )
        t = t.rstrip("\n") + "\n\n" + block
        self.put(path, t)
        self.region_path[key] = self.mod_twin(path)
        self._new_seas = getattr(self, "_new_seas", set()) | {key}
        self.loc_add(key, name)
        self.p.loc[key] = name
        # its own water strategic region, in the editor's own file
        region = "region_" + key[len("STATE_") :].lower()
        rp = self.mod_file(self.naming.file("water_regions"))
        rt = self.text(rp)
        if not rt.strip():
            rt = self.naming.note("water_regions")
        rt = rt.rstrip("\n") + ("\n\n" if rt.strip() else "") + f"{region} = {{\n\tstates = {{ {key} }}\n}}\n"
        self.put(rp, rt)
        self.loc_add(region, name)
        self.note(
            f"New sea state {key} ({name}), id {new_id}, in {os.path.basename(path)}; its own water strategic region "
            f"{region} in {self.naming.file('water_regions').replace(os.sep, '/')}."
        )

    def _coastal_land(self, ps):
        """Land states touching these provinces on the province map."""
        pm = self.pm()
        mask = np.isin(pm, [cint(x) for x in ps])
        grown = mask.copy()
        grown[1:] |= mask[:-1]
        grown[:-1] |= mask[1:]
        grown[:, 1:] |= mask[:, :-1]
        grown[:, :-1] |= mask[:, 1:]
        edge = grown & ~mask
        out = set()
        for c in np.unique(pm[edge]).tolist():
            st = self.pstate.get(cid(c))
            if (
                st
                and cid(c) not in self.p.seas
                and cid(c) not in self.p.lakes
                and st not in self._sea_states()
            ):
                out.add(st)
        return sorted(out, key=lambda k: self.p.state_name(k))

    # ---------- sea -> lake ----------

    def _sea_to_lakes(self, ps):
        bad = [x for x in ps if x not in self.p.seas]
        if bad:
            kind = lambda x: "a lake already" if x in self.p.lakes else "land"
            raise EditError(
                "Only sea can become a lake here: " + ", ".join(f"{x} ({kind(x)})" for x in bad) + "."
            )
        by_state = {}
        for pid in ps:
            by_state.setdefault(self.pstate.get(pid), []).append(pid)
        for key, sps in by_state.items():
            if not key:
                continue
            self.region_remove(key, sps)
            for pid in sps:
                self.pstate.pop(pid, None)
            if not any(s == key for s in self.pstate.values()):
                self._drop_sea_state(key)
            else:
                self.note(
                    f"{len(sps)} province(s) taken out of the sea state {self.p.state_name(key)} ({key})."
                )
        self._dm_move(ps, "sea_starts", "lakes")
        self._terrain_set(ps, "lakes")
        self._naval_drop(ps)
        self.note(f"{', '.join(ps)}: now lake (default.map lakes, terrain lakes).")
        self._water_refs(ps)

    def _drop_sea_state(self, key):
        path, t, b = self._rblock(key)
        sid = re.search(r"\bid\s*=\s*(\d+)", t[b["open"] : b["close"]])
        self._drop_block(path, t, b)
        self.region_path.pop(key, None)
        regions = self.lists_edit(key)
        self._drop_empty_regions()
        self.loc_remove(key)
        self.note(
            f"The sea state {self.p.state_name(key)} ({key}) had no provinces left, so it was removed"
            + (f" and taken out of: {', '.join(regions)}." if regions else ".")
        )
        if sid:
            self._splines_drop_hub(int(sid.group(1)))
            exits = [k for k, s in self.p.states.items() if str(s.get("naval_exit_id") or "") == sid.group(1)]
            if exits:
                self.note(
                    "These states used it as their naval exit and need another (or no port): "
                    + ", ".join(self.p.state_name(k) for k in exits)
                    + "."
                )

    def _drop_empty_regions(self):
        """Strategic regions whose states list is now empty are removed (the game wants states in each)."""
        for k, txt in list(self.files.items()):
            path = self.orig[k][0]
            rel = os.path.relpath(path, self.p.mod).replace(os.sep, "/")
            if not rel.startswith("common/strategic_regions/"):
                continue
            t = txt
            for top in reversed(te.children(t)):
                st = te.child(t, *te.inner(top), "states")
                if st and not re.sub(r"#[^\n]*", "", t[st["open"] + 1 : st["close"]]).strip():
                    s, e = te.whole_lines(t, top)
                    if t[s - 2 : s] == "\n\n" and t[e : e + 1] == "\n":
                        e += 1
                    t = t[:s] + t[e:]
                    self.note(f"Its strategic region {top['key']} was left empty, so it was removed too.")
                    self.created_note(path, f"removed {top['key']}")
            if t != txt:
                self.put(path, t)

    def _naval_drop(self, ps):
        """Take the provinces' route points out of naval_network.txt and renumber the links."""
        path = self.p.file(NAVAL_REL)
        if not path:
            return
        t = self.text(path)
        gone = {x.lower() for x in ps}
        nb = te.child(t, 0, len(t), "nodes")
        cb = te.child(t, 0, len(t), "connections")
        if not nb or not cb:
            return
        # nodes are anonymous { } blocks: find them by brace scan
        items = [(m.start(), m.end()) for m in re.finditer(r"\{[^{}]*\}", t[nb["open"] + 1 : nb["close"]])]
        base = nb["open"] + 1
        keep_map, dropped = {}, 0
        new_nodes = []
        for i, (s, e) in enumerate(items):
            body = t[base + s : base + e]
            m = re.search(r"province=(\w+)", body)
            if m and m.group(1).lower() in gone:
                dropped += 1
                continue
            keep_map[i] = len(new_nodes)
            new_nodes.append(body)
        if not dropped:
            return
        conns = re.findall(r"\{\s*from=(\d+)\s+to=(\d+)\s*\}", t[cb["open"] + 1 : cb["close"]])
        kept = [
            (keep_map[int(a)], keep_map[int(b)])
            for a, b in conns
            if int(a) in keep_map and int(b) in keep_map
        ]
        # write both lists back in the file's own layout ("{ \nprovince=... type=sea\t} {")
        nodes_out = "{ " + " ".join("{\n" + re.sub(r"^\{\s*|\s*\}$", "", n) + "\t}" for n in new_nodes) + " }"
        conns_out = "{ " + " ".join(f"{{\nfrom={a} to={b} \t}}" for a, b in kept) + " }"
        t = t[: nb["open"]] + nodes_out + t[nb["close"] + 1 : cb["open"]] + conns_out + t[cb["close"] + 1 :]
        self.put(path, t)
        self.created_note(
            self.mod_twin(path),
            "removed the route points of " + ", ".join(ps) + " (now lakes) and renumbered the links",
        )
        self.note(
            f"{dropped} sea route point(s) and {len(conns) - len(kept)} link(s) taken out of naval_network.txt (the rest renumbered)."
        )
        self._ports_cache = None

    def _water_refs(self, ps):
        """Straits, canals and script that still name these provinces: listed to check by hand."""
        found = []
        path = self.p.file(ADJ_REL)
        if path:
            for n, line in enumerate(self.text(path).split("\n"), 1):
                c = line.split(";")
                if len(c) > 2 and (prov_id(c[0]) in ps or prov_id(c[1]) in ps):
                    found.append(f"adjacencies.csv:{n}")
        for path in self.p.folder_files("common/strait_definitions"):
            t = self._read(path)
            for pid in ps:
                if pid.lower() in t.lower():
                    found.append(f"{os.path.basename(path)} ({pid})")
        if found:
            self.note(
                "Straits or canals still end in it (check by hand, a strait into a lake won't work): "
                + ", ".join(found)
                + "."
            )


# ---------- what each edit is called, and its test card steps ----------


def describe_water(p, op):
    ps = op.get("provinces", [])
    what = ps[0] if len(ps) == 1 else f"{len(ps)} provinces"
    if op.get("to") == "lake":
        return f"Make {what} lake"
    seas = op.get("seas") or ([op["new"]] if op.get("new") else [])
    names = ", ".join(f"{s.get('name', '')} ({s.get('key', '')})" for s in seas)
    return f"Make {what} sea: " + (f"new sea state(s) {names}" if names else "?")


def card_water(c, op):
    ps = op.get("provinces", [])
    if op.get("to") == "lake":
        c.add(f"Find province(s) {', '.join(ps[:6])}: they should be lake now (water, no ships).")
    else:
        seas = ", ".join(
            s.get("name", "") for s in (op.get("seas") or ([op["new"]] if op.get("new") else []))
        )
        c.add(f"Find {seas or 'the new sea'}: it should be sea now. Hover it: the tooltip should name it.")


EDITS = [
    Edit("water", apply=WaterOps._op_water, describe=describe_water, card=card_water),
]
