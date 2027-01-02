"""Straits and canals between two sea provinces (part of the Workspace in edits.py).

A named strait or canal is two pieces of text (checked against the game's Kiel, Suez, Gibraltar ...):
  map_data/adjacencies.csv     From;To;Type;Through;start_x;start_y;stop_x;stop_y;adjacency_rule_name;Comment
      From/To = the two sea provinces, Type = canal_<name> (the game uses canal_ for natural straits too,
      e.g. canal_gibraltar), Through = -1, start = a point in From, stop = a point in To,
      y counted from the BOTTOM of the map.
  common/strait_definitions    canal_<name> = { type = artificial ... } or strait_<name> = { type = natural ... }
      with two land endpoints (the land on each side, or at each end of a canal) and the two sea endpoints.
Its shown name is a localisation key equal to the definition key (canal_kiel: "Kiel Canal").

Ops:
  {"op": "strait", "from": "x1CFDFD", "to": "x1BDFFD", "kind": "natural" | "canal", "name": "Detroit River",
   "key": "detroit_river" (optional, made from the name), "start": [x, y], "stop": [x, y] (map pixels, y from the TOP),
   "land": ["xAAAAAA", "xBBBBBB"], "grievance_mult": 0.5, "full_control": false}
  {"op": "delete_strait", "key": "canal_detroit_river"}
      Takes the adjacencies.csv row(s) and the definition out (and the editor's name for it).
"""

import os
import re

from . import naming
from . import textedit as te
from .coords import game_z
from .errors import EditError
from .paths import norm
from .pdx import prov_id
from .registry import Edit

ADJ_REL = os.path.join("map_data", "adjacencies.csv")


def slug(name):
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", name.lower())).strip("_")


class StraitOps:
    # ---------- names in the editor's own localisation file ----------

    def name_set(self, setting, key, name):
        rel = self.naming.file(setting)
        mp = self.mod_file(rel)
        t = naming.write_loc_file(
            self.text(mp),
            naming.lang_of_loc_path(rel),
            [(key, name)],
            note=self.naming.note(setting),
        )
        self.put(mp, t)
        self.p.loc[key] = name

    def name_drop(self, setting, key):
        mp = os.path.join(self.p.mod, self.naming.file(setting))
        if norm(mp) not in self.orig and not os.path.isfile(mp):
            return
        t = self.text(mp)
        t2 = re.sub(r"^ " + re.escape(key) + r":.*\n", "", t, flags=re.M)
        if t2 != t:
            if not re.search(r"^ \w", t2, re.M) and self.orig[norm(mp)][1] == "":
                t2 = ""
            self.put(mp, t2)

    # ---------- reading what's there ----------

    def strait_defs(self):
        """{key: (path, text, block)} for every strait definition the game would load."""
        out = {}
        for path in self.p.folder_files("common/strait_definitions"):
            t = self._read(path)
            for b in te.children(t):
                out[b["key"]] = (path, t, b)
        mine = self.mod_file_if_exists("strait_defs")
        if mine:
            t = self.text(mine)
            for b in te.children(t):
                out[b["key"]] = (mine, t, b)
        return out

    def mod_file_if_exists(self, setting):
        mp = os.path.join(self.p.mod, self.naming.file(setting))
        return mp if (norm(mp) in self.orig or os.path.isfile(mp)) else None

    def adj_rows(self):
        path = self.p.file(ADJ_REL)
        return self.text(path).split("\n") if path else []

    def _sea(self, pid):
        return pid in self.p.seas

    # ---------- making one ----------

    def _op_strait(self, op):
        a, b = prov_id(op.get("from", "")), prov_id(op.get("to", ""))
        kind = op.get("kind")
        name = (op.get("name") or "").strip()
        if kind not in ("natural", "canal"):
            raise EditError("Pick what it is: a natural strait or a canal.")
        if not a or not b or a == b:
            raise EditError("Click two different sea provinces.")
        for x in (a, b):
            if not self._sea(x):
                raise EditError(
                    f"{x} isn't sea (a lake has to be turned into sea first, with 'Lake or sea')."
                )
        if not name:
            raise EditError("Give it a name, e.g. Detroit River or Welland Canal.")
        base = slug(op.get("key") or name)
        if not op.get(
            "key"
        ):  # like the game's keys: "Kiel Canal" -> canal_kiel, "Strait of Gibraltar" -> strait_gibraltar
            base = re.sub(r"^(strait_of_|the_)|_(canal|strait|straits)$", "", base) or base
        if not base:
            raise EditError("The name needs some letters or numbers.")
        dkey = ("canal_" if kind == "canal" else "strait_") + base
        ctype = "canal_" + base
        defs = self.strait_defs()
        if dkey in defs:
            raise EditError(f"There's already a strait or canal called {dkey}.")
        for k, (_, t, blk) in defs.items():
            body = t[blk["open"] : blk["close"]]
            ends = {prov_id(m) for m in re.findall(r"(?:first|second)_sea_endpoint\s*=\s*(\w+)", body)}
            if ends == {a, b}:
                raise EditError(f"{a} and {b} are already joined by {k}.")
        land = [prov_id(x) for x in (op.get("land") or []) if x]
        if len(land) != 2:
            raise EditError("Pick the land on each side (two land provinces).")
        if land[0] == land[1]:
            raise EditError(
                "Land 1 and Land 2 must be two different land provinces "
                "(Victoria 3 requires distinct land endpoints on straits and canals)."
            )
        for x in land:
            if x in self.p.seas or x in self.p.lakes or x not in self.pstate:
                raise EditError(f"{x} isn't land in a state.")
        start, stop = op.get("start"), op.get("stop")
        if not start or not stop:
            raise EditError("The start and end points are missing.")
        sx, sy = int(round(start[0])), int(round(start[1]))
        tx, ty = int(round(stop[0])), int(round(stop[1]))
        # adjacencies.csv (copied into the mod first if it only has the game's)
        path = self.p.file(ADJ_REL)
        t = self.text(path)
        nl = "\n"
        map_h = self.p.map_h
        row = f"{a};{b};{ctype};-1;{sx};{game_z(sy, map_h)};{tx};{game_z(ty, map_h)};;{name}"
        lines = t.split(nl)
        # before a trailing empty line, so the file keeps its ending
        end = len(lines)
        while end > 0 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, row)
        self.put(path, nl.join(lines))
        # the definition
        grv = op.get("grievance_mult")
        grv = 0.5 if grv in (None, "") and kind == "canal" else grv
        full = "yes" if op.get("full_control") else "no"
        block = (
            f"{dkey} = {{\n\ttype = {'artificial' if kind == 'canal' else 'natural'}\n\n"
            f"\ttotal_block_requires_full_control = {full}\n\tmilitary_block_requires_full_control = {full}\n"
            + (f"\n\tgrievance_mult = {float(grv):g}\n" if grv not in (None, "") else "")
            + f"\n\tfirst_land_endpoint = {land[0]}\n\tsecond_land_endpoint = {land[1]}\n\n"
            f"\tfirst_sea_endpoint = {a}\n\tsecond_sea_endpoint = {b}\n}}\n"
        )
        dp = self.mod_file(self.naming.file("strait_defs"))
        dt = self.text(dp)
        if not dt.strip():
            dt = self.naming.note("strait_defs") + "\n"
        dt = dt.rstrip("\n") + "\n\n" + block
        self.put(dp, dt)
        self.name_set("strait_names", dkey, name)
        what = "canal" if kind == "canal" else "natural strait"
        self.note(
            f"New {what} {name} ({dkey}): {a} ({self._pname(a)}) to {b} ({self._pname(b)}); adjacencies.csv row "
            f"type {ctype}; definition in {self.naming.file('strait_defs').replace(os.sep, '/')}; land ends {land[0]}, {land[1]}."
        )
        if kind == "canal":
            self.note(
                "A canal only opens for ships once its building is built: give it a canal building (Canals box) "
                "and, if it should be open at the start, start-up history."
            )

    def _pname(self, pid):
        st = self.pstate.get(pid)
        return self.p.state_name(st) if st else "no state"

    # ---------- taking one out ----------

    def _op_delete_strait(self, op):
        key = (op.get("key") or "").strip()
        defs = self.strait_defs()
        if key not in defs:
            raise EditError(f"There's no strait or canal called {key}.")
        path, t, b = defs[key]
        body = t[b["open"] : b["close"]]
        ends = {prov_id(m) for m in re.findall(r"(?:first|second)_sea_endpoint\s*=\s*(\w+)", body)}
        self._drop_block(path, self.text(path), te.child(self.text(path), 0, len(self.text(path)), key))
        left = self.text(path)
        if not te.children(left) and self.orig[norm(self.mod_twin(path))][1] == "":
            self.put(path, "")  # the editor's own file, now empty: not written
        ctype = "canal_" + key.split("_", 1)[1]
        apath = self.p.file(ADJ_REL)
        lines = self.text(apath).split("\n")
        keep, gone = [], 0
        for ln in lines:
            c = ln.split(";")
            if len(c) > 2 and (c[2].strip() == ctype or {prov_id(c[0]), prov_id(c[1])} == ends):
                gone += 1
                continue
            keep.append(ln)
        if gone:
            self.put(apath, "\n".join(keep))
        self.name_drop("strait_names", key)
        self.note(f"Removed {key}: its definition and {gone} adjacencies.csv row(s).")
        users = []
        for bp in self.p.folder_files("common/buildings"):
            if re.search(r"\bstrait\s*=\s*" + re.escape(key) + r"\b", self._read(bp)):
                users.append(os.path.basename(bp))
        if users:
            self.note(
                "Buildings still name it with strait = "
                + key
                + " (change them by hand or in the Canals box): "
                + ", ".join(users)
                + "."
            )

    # ---------- moving the end points of a crossing's line ----------

    def _op_strait_ends(self, op):
        """{"op": "strait_ends", "type": "canal_hormuz", "start": [x, y], "stop": [x, y]} (map pixels, y from the TOP).
        Rewrites start_x/start_y/stop_x/stop_y of the adjacencies.csv row(s) of that type; the rest of the row stays."""
        ctype = (op.get("type") or "").strip()
        start, stop = op.get("start"), op.get("stop")
        if not ctype:
            raise EditError("Say which crossing (its Type in adjacencies.csv, e.g. canal_hormuz).")
        if not start and not stop:
            raise EditError("Give a new start point, end point, or both.")
        apath = self.p.file(ADJ_REL)
        lines = self.text(apath).split("\n")
        done = []
        for i, ln in enumerate(lines):
            body = ln.rstrip("\r")
            c = body.split(";")
            if len(c) < 8 or c[2].strip() != ctype:
                continue
            old = c[4:8]
            map_h = self.p.map_h
            if start:
                c[4], c[5] = str(int(round(start[0]))), str(game_z(int(round(start[1])), map_h))
            if stop:
                c[6], c[7] = str(int(round(stop[0]))), str(game_z(int(round(stop[1])), map_h))
            lines[i] = ";".join(c) + ln[len(body) :]
            done.append(
                f"{c[0]} to {c[1]}: start {old[0]},{old[1]} -> {c[4]},{c[5]}, end {old[2]},{old[3]} -> {c[6]},{c[7]}"
            )
        if not done:
            raise EditError(f"adjacencies.csv has no row of type {ctype}.")
        self.put(apath, "\n".join(lines))
        self.note(
            f"{ctype} line moved in adjacencies.csv (y counted from the bottom): " + "; ".join(done) + "."
        )


# ---------- what each edit is called, and its test card steps ----------


def describe_delete_strait(p, op):
    return f"Remove the strait or canal {op.get('key')}"


def card_delete_strait(c, op):
    c.add(f"The strait or canal {op.get('key')} should be gone from the map.")


def describe_strait(p, op):
    return f"New {'canal' if op.get('kind') == 'canal' else 'natural strait'} {op.get('name', '')}: {op.get('from')} to {op.get('to')}"


def card_strait(c, op):
    kind = "canal" if op.get("kind") == "canal" else "strait"
    c.add(
        f"Find the new {kind} {op.get('name', '')}: an arrow or crossing should join {op.get('from')} and {op.get('to')}."
    )


def describe_strait_ends(p, op):
    return f"Move the end points of the {op.get('type')} line"


def card_strait_ends(c, op):
    ctype = op.get("type") or "the crossing"
    nice = ctype.replace("canal_", "").replace("_", " ").title()
    c.add(
        f"Zoom in on the {nice} crossing. Where the game draws a crossing line there, it should be short and go "
        "straight across the water between the two seas; no line should reach from there across the land to "
        'somewhere far away. Then hover the sea on each side: both should be reachable by ships (no "No naval '
        'route exists" when you send a fleet across).'
    )


EDITS = [
    Edit(
        "delete_strait",
        apply=StraitOps._op_delete_strait,
        describe=describe_delete_strait,
        card=card_delete_strait,
    ),
    Edit("strait", apply=StraitOps._op_strait, describe=describe_strait, card=card_strait),
    Edit(
        "strait_ends", apply=StraitOps._op_strait_ends, describe=describe_strait_ends, card=card_strait_ends
    ),
]
