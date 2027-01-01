"""Quick state edits: a state's name, its numbers, and its homelands and claims (part of the Workspace in edits.py).

Where they live:
  localization                      STATE_X: "Name"  (set where the mod has it, else in the editor's names file)
  map_data/state_regions            arable_land, arable_resources = { }, capped_resources = { building = n },
                                    resource = { type undiscovered_amount discovered_amount [depleted_type
                                    discover_chance_mult ...] } (one block per discoverable resource),
                                    subsistence_building, naval_exit_id
  common/history/states             s:STATE_X = { ... add_homeland = cu:culture  add_claim = c:TAG }

Ops:
  {"op": "state_name", "state": "STATE_X", "name": "New name"}
  {"op": "state_values", "state": "STATE_X", "arable_land": 120, "arable_resources": [...],
   "capped": {"building_coal_mine": 40}, "resources": [{"type": ..., "discovered": n, "undiscovered": n}],
   "subsistence_building": "building_subsistence_farm", "naval_exit_id": 3045 or null}
      Each key given is the whole new value; keys left out stay as they are. Resource blocks keep their
      other lines (depleted_type, discover_chance_mult); only the amounts change.
  {"op": "state_people", "state": "STATE_X", "homelands": [cultures], "claims": [TAGS]}
      The whole new lists (either may be left out).
"""

import re

from . import textedit as te
from .card_words import building_name
from .errors import EditError
from .registry import Edit, Route

NUM = re.compile(r"^\d+(\.\d+)?$")


def _n(v):
    s = str(v).strip()
    if not NUM.match(s):
        raise EditError(f"{v!r} isn't a number (whole numbers or decimals, 0 or more).")
    f = float(s)
    return str(int(f)) if f == int(f) else s


class StateValueOps:
    # ---------- reading ----------

    def _building_keys(self):
        if getattr(self, "_bkeys", None) is None:
            found = set()
            for path in self.p.folder_files("common/buildings"):
                for b in te.children(self._read(path)):
                    key = b["key"]
                    if ":" in key:
                        key = key.split(":", 1)[1]
                    if key:
                        found.add(key)
            self._bkeys = found
        return self._bkeys

    def _state_options(self):
        """What the map's states already use, for the drop-downs."""
        ar, cap, res, sub = set(), set(), set(), set()
        for path in set(self.region_path.values()):
            t = self.text(path)
            for m in re.finditer(r"arable_resources\s*=\s*\{([^}]*)\}", t):
                ar |= set(re.findall(r'"?(\w+)"?', m.group(1)))
            for m in re.finditer(r"capped_resources\s*=\s*\{([^}]*)\}", t):
                cap |= set(re.findall(r"(\w+)\s*=", m.group(1)))
            res |= set(re.findall(r'\btype\s*=\s*"?([A-Za-z_]\w*)', t))
            sub |= set(re.findall(r'subsistence_building\s*=\s*"?(\w+)', t))
        ids = self._state_ids()
        seas = sorted((i, k) for i, k in ids.items() if k in self._sea_states())
        tags = sorted(self.p.countries)
        return {
            "arable": sorted(ar),
            "capped": sorted(cap),
            "resource": sorted(res),
            "subsistence": sorted(sub),
            "seas": [{"id": i, "key": k, "name": self.p.state_name(k)} for i, k in seas],
            "cultures": self.cultures(),
            "countries": [{"tag": t, "name": self.p.loc.get(t) or t} for t in tags],
        }

    def _res_blocks(self, t, b):
        out = []
        for c in te.children(t, *te.inner(b)):
            if c["key"] == "resource":
                ty = re.search(r'\btype\s*=\s*"?(\w+)"?', t[c["open"] : c["close"]])
                out.append((ty.group(1) if ty else None, c))
        return out

    def _history_people(self, key):
        """(homelands, claims) from the state's start-up history, as the files stand now."""
        path = self.history_path.get(key)
        if not path:
            return [], []
        t = self.text(path)
        sb = self.state_block(t, self.history_root(t), key)
        if not sb:
            return [], []
        body = t[sb["open"] : sb["close"]]
        return (
            re.findall(r"^\s*add_homeland\s*=\s*\"?(?:cu:)?(\w+)", body, re.M),
            re.findall(r"^\s*add_claim\s*=\s*\"?(?:c:)?(\w+)", body, re.M),
        )

    def state_values_info(self, key):
        key = (key or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        path, t, b = self._rblock(key)
        body = t[b["open"] : b["close"]]
        v = self.region_values(key)
        sub = re.search(r'^\s*subsistence_building\s*=\s*"?(\w+)', body, re.M)
        ne = re.search(r"^\s*naval_exit_id\s*=\s*(\d+)", body, re.M)
        res = []
        for ty, c in self._res_blocks(t, b):
            inner = t[c["open"] : c["close"]]
            u = re.search(r"\bundiscovered_amount\s*=\s*([\d.]+)", inner)
            d = re.search(r"(?<!un)discovered_amount\s*=\s*([\d.]+)", inner)
            extra = [
                k
                for k in re.findall(r"^\s*(\w+)\s*=", inner[1:], re.M)
                if k not in ("type", "undiscovered_amount", "discovered_amount")
            ]
            res.append(
                {
                    "type": ty,
                    "undiscovered": float(u.group(1)) if u else 0,
                    "discovered": float(d.group(1)) if d else 0,
                    "other": extra,
                }
            )
        homes, claims = self._history_people(key)
        return {
            "state": key,
            "name": self.p.state_name(key),
            "is_sea": key in self._sea_states(),
            "arable_land": v["arable"],
            "arable_resources": v["arable_resources"],
            "capped": v["capped"],
            "resources": res,
            "subsistence_building": sub.group(1) if sub else "",
            "naval_exit_id": int(ne.group(1)) if ne else None,
            "port": bool(re.search(r"^\s*port\s*=", body, re.M)),
            "homelands": homes,
            "claims": claims,
            "has_history": bool(self.history_path.get(key)),
            "options": self._state_options(),
        }

    # ---------- the name ----------

    def _op_state_name(self, op):
        key = (op.get("state") or "").upper()
        name = (op.get("name") or "").strip()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        if not name:
            raise EditError("Type the new name first.")
        old = self.p.state_name(key)
        if name == old:
            raise EditError("That's already its name.")
        self.loc_set(key, name)
        self.note(
            f"{key} renamed from {old} to {name} (localisation; the key stays {key}, so scripts that name it still work)."
        )

    # ---------- the numbers ----------

    def _op_state_values(self, op):
        key = (op.get("state") or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        name = self.p.state_name(key)
        known = self._building_keys()
        bad = lambda ks: [k for k in ks if k not in known]
        before = self.state_values_info(key)
        done = []
        # arable land
        if "arable_land" in op:
            val = _n(op["arable_land"])
            if float(val) != float(before["arable_land"] or 0):
                path, t, b = self._rblock(key)
                self.put(path, self._set_line(t, b, "arable_land", val, after="wood"))
                done.append(f"arable land {before['arable_land']:g} → {val}")
        # crops that can grow
        if "arable_resources" in op:
            new = [k for k in op["arable_resources"] if k]
            if bad(new):
                raise EditError("Not a building: " + ", ".join(bad(new)) + ".")
            if new != before["arable_resources"]:
                self.region_set_list(key, "arable_resources", new)
                add = [k for k in new if k not in before["arable_resources"]]
                gone = [k for k in before["arable_resources"] if k not in new]
                done.append(
                    "crops: " + ", ".join([f"+{k}" for k in add] + [f"−{k}" for k in gone] or ["new order"])
                )
        # capped resources
        if "capped" in op:
            new = {k: _n(v) for k, v in (op["capped"] or {}).items() if k and float(_n(v)) > 0}
            if bad(new):
                raise EditError("Not a building: " + ", ".join(bad(new)) + ".")
            old = {k: v for k, v in before["capped"].items()}
            if {k: float(v) for k, v in new.items()} != {k: float(v) for k, v in old.items()}:
                self._capped_write(key, new)
                ch = [
                    f"{k} {old.get(k, 0):g} → {new.get(k, 0)}"
                    for k in sorted(set(new) | set(old))
                    if float(new.get(k, 0)) != float(old.get(k, 0))
                ]
                done.append("capped: " + ", ".join(ch))
        # discoverable resources
        if "resources" in op:
            new = {}
            for r in op["resources"] or []:
                if r.get("type"):
                    new[r["type"]] = (_n(r.get("discovered") or 0), _n(r.get("undiscovered") or 0))
            if bad(new):
                raise EditError("Not a building: " + ", ".join(bad(new)) + ".")
            ch = self._resources_write(key, new, before["resources"])
            if ch:
                done.append("resources: " + ", ".join(ch))
        # subsistence building
        if "subsistence_building" in op:
            sb = (op["subsistence_building"] or "").strip()
            if sb and sb not in known:
                raise EditError(f"{sb} isn't a building.")
            if sb and sb != before["subsistence_building"]:
                path, t, b = self._rblock(key)
                self.put(path, self._set_line(t, b, "subsistence_building", f'"{sb}"', after="id"))
                done.append(f"subsistence building {before['subsistence_building'] or 'none'} → {sb}")
        # naval exit
        if "naval_exit_id" in op:
            ne = op["naval_exit_id"]
            ne = int(ne) if ne not in (None, "", 0, "0") else None
            if ne != before["naval_exit_id"]:
                path, t, b = self._rblock(key)
                if ne is None:
                    self.put(path, self._drop_line(t, b, "naval_exit_id"))
                    done.append("no naval exit now")
                    if before["port"]:
                        self.note(
                            f"{name} still has a port but no naval exit: the checker will list it. "
                            "Take the port away (Locator box) or give it a naval exit."
                        )
                else:
                    ids = self._state_ids()
                    if ne not in ids or ids[ne] not in self._sea_states():
                        raise EditError(f"{ne} isn't a sea state's id.")
                    self.put(path, self._set_line(t, b, "naval_exit_id", str(ne), after="port"))
                    done.append(f"naval exit → {self.p.state_name(ids[ne])} ({ne})")
                    if not before["port"]:
                        self.note(
                            f"{name} has no port, so the naval exit does nothing yet: give it one in the Port box."
                        )
                    else:
                        spot = self._port_spots().get({k: i for i, k in ids.items()}.get(key))
                        if spot:
                            self._splines_after_port(key, ne, spot)
        if not done:
            raise EditError("Nothing changes: those are already the state's values.")
        self.note(f"{name}: " + "; ".join(done) + ".")

    def _capped_write(self, key, new):
        path, t, b = self._rblock(key)
        c = te.child(t, *te.inner(b), "capped_resources")
        if c:
            if not new:
                s, e = te.whole_lines(t, c)
                self.put(path, t[:s] + t[e:])
                return
            ind = te.indent_at(t, c["start"])
            inner = "".join(f"\n{ind}{te.step(t)}{k} = {v}" for k, v in new.items()) + f"\n{ind}"
            self.put(path, te.replace(t, c["open"] + 1, c["close"], inner))
        elif new:
            ind = te.indent_at(t, te.child(t, *te.inner(b), "provinces")["start"])
            at = self._after_line(t, b, ("arable_resources", "arable_land", "provinces"))
            body = "".join(f"{ind}{te.step(t)}{k} = {v}\n" for k, v in new.items())
            self.put(path, te.replace(t, at, at, f"{ind}capped_resources = {{\n{body}{ind}}}\n"))

    def _resources_write(self, key, new, old):
        """new: {type: (discovered, undiscovered)}. Returns the changes in words."""
        ch = []
        oldmap = {r["type"]: r for r in old}
        # change or remove the existing blocks, last first so earlier positions hold
        path, t, b = self._rblock(key)
        for ty, c in reversed(self._res_blocks(t, b)):
            if ty not in new:
                s, e = te.whole_lines(t, c)
                t = t[:s] + t[e:]
                ch.append(f"−{ty}")
                continue
            d, u = new[ty]
            o = oldmap.get(ty, {})
            if float(u) != float(o.get("undiscovered", 0)):
                t = self._set_line(t, c, "undiscovered_amount", u, after="type")
                c = [
                    x
                    for x in te.children(t, *te.inner(self.region_block(t, key)))
                    if x["start"] == c["start"]
                ][0]
            if float(d) != float(o.get("discovered", 0)):
                if float(d) == 0:
                    t = self._drop_line(t, c, "discovered_amount")
                else:
                    t = self._set_line(t, c, "discovered_amount", d, after="undiscovered_amount")
            if (float(d), float(u)) != (float(o.get("discovered", 0)), float(o.get("undiscovered", 0))):
                ch.append(f"{ty} {o.get('discovered', 0):g}+{o.get('undiscovered', 0):g} → {d}+{u}")
        # new blocks after the last resource block (or the capped resources)
        add = [ty for ty in new if ty not in oldmap]
        if add:
            b = self.region_block(t, key)
            ind = te.indent_at(t, te.child(t, *te.inner(b), "provinces")["start"])
            st = te.step(t)
            rb = self._res_blocks(t, b)
            at = (
                t.index("\n", rb[-1][1]["close"]) + 1
                if rb
                else self._after_line(
                    t, b, ("capped_resources", "arable_resources", "arable_land", "provinces")
                )
            )
            text = ""
            for ty in add:
                d, u = new[ty]
                text += (
                    f'{ind}resource = {{\n{ind}{st}type = "{ty}"\n{ind}{st}undiscovered_amount = {u}\n'
                    + (f"{ind}{st}discovered_amount = {d}\n" if float(d) else "")
                    + f"{ind}}}\n"
                )
                ch.append(f"+{ty} {d}+{u}")
            t = te.replace(t, at, at, text)
        if ch:
            self.put(path, t)
        return ch

    # ---------- homelands and claims ----------

    def _op_state_people(self, op):
        key = (op.get("state") or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        path = self.history_path.get(key)
        if not path:
            raise EditError(
                f"{self.p.state_name(key)} has no start-up history (nobody owns it at the start), so it can't have homelands or claims."
            )
        homes, claims = self._history_people(key)
        cultures = set(self.cultures())
        new_h = list(dict.fromkeys(op["homelands"])) if "homelands" in op else homes
        new_c = list(dict.fromkeys(x.upper() for x in op["claims"])) if "claims" in op else claims
        badc = [c for c in new_h if c not in cultures]
        if badc:
            raise EditError("Not a culture: " + ", ".join(badc) + ".")
        badt = [c for c in new_c if c not in self.p.countries]
        if badt:
            raise EditError("Not a country tag: " + ", ".join(badt) + ".")
        if new_h == homes and new_c == claims:
            raise EditError("Nothing changes: those are already its homelands and claims.")
        t = self.text(path)
        sb = self.state_block(t, self.history_root(t), key)
        lo, hi = te.inner(sb)
        # take out the lines that go
        drop = [(r"add_homeland", "cu:", h) for h in homes if h not in new_h] + [
            (r"add_claim", "c:", c) for c in claims if c not in new_c
        ]
        for kw, pre, v in drop:
            m = re.compile(
                r"^[ \t]*" + kw + r"\s*=\s*\"?(?:" + pre + r")?" + re.escape(v) + r"\b\"?[^\n]*\n", re.M
            ).search(t, lo, hi)
            if m:
                t = t[: m.start()] + t[m.end() :]
                hi -= m.end() - m.start()
        # add the new ones after the last line of their kind (or at the end of the state's block)
        sb = self.state_block(t, self.history_root(t), key)
        ind = te.indent_at(t, sb["start"]) + te.step(t)
        for kw, pre, vals in (
            ("add_homeland", "cu:", [h for h in new_h if h not in homes]),
            ("add_claim", "c:", [c for c in new_c if c not in claims]),
        ):
            if not vals:
                continue
            sb = self.state_block(t, self.history_root(t), key)
            lo, hi = te.inner(sb)
            other = "add_claim" if kw == "add_homeland" else "add_homeland"
            last = None
            for want in (kw, other):
                for m in re.compile(r"^[ \t]*" + want + r"\s*=.*$", re.M).finditer(t, lo, hi):
                    last = m
                if last:
                    break
            at = last.end() + 1 if last else t.rindex("\n", lo, sb["close"]) + 1
            t = t[:at] + "".join(f"{ind}{kw} = {pre}{v}\n" for v in vals) + t[at:]
        self.put(path, t)
        name = self.p.state_name(key)
        words = (
            [f"homeland +{h}" for h in new_h if h not in homes]
            + [f"homeland −{h}" for h in homes if h not in new_h]
            + [f"claim +{c}" for c in new_c if c not in claims]
            + [f"claim −{c}" for c in claims if c not in new_c]
        )
        self.note(f"{name}: " + ", ".join(words) + " (common/history/states).")


# ---------- what each edit is called, and its test card steps ----------


def describe_state_name(p, op):
    return f"Rename {op.get('state')} to {op.get('name')}"


def card_state_name(c, op):
    key = op.get("state", "").upper()
    c.add(
        f'Find {c.where(key)}: on the map and in its state panel it should be called "{op.get("name")}", '
        "with nothing extra after the name."
    )


def describe_state_people(p, op):
    return f"Homelands and claims of {p.state_name(op.get('state', ''))}"


def card_state_people(c, op):
    key = op.get("state", "").upper()
    c.where(key)
    if op.get("homelands") is not None:
        c.add(
            f"In {c.sname(key)}'s state panel, the homelands should be: {', '.join(op['homelands']) or 'none'}."
        )
    if op.get("claims") is not None:
        names = ", ".join(c.cname(tag) for tag in op["claims"]) or "no one"
        c.add(
            f"Hover {c.sname(key)} in the Diplomatic map mode (or look under claims in its state panel): it should be claimed by {names}."
        )


def describe_state_values(p, op):
    return f"Numbers of {p.state_name(op.get('state', ''))}"


def card_state_values(c, op):
    key = op.get("state", "").upper()
    parts = []
    for n in c.notes:
        if ": " in n and not n.startswith(("STATE_",)):
            parts += [x.strip().rstrip(".") for x in n.split(": ", 1)[1].split("; ")]
    part = lambda word: next((x for x in parts if x.startswith(word)), None)
    c.add(f"Click {c.where(key)} and open its buildings.")
    if part("arable land"):
        c.add(
            f"Arable land should be {op['arable_land']} (was {part('arable land').split(' ')[2]}): hover a farm's arable land figure."
        )
    crops = part("crops:")
    if crops:
        add = [building_name(x[1:]) for x in crops[7:].split(", ") if x.startswith("+")]
        gone = [building_name(x[1:]) for x in crops[7:].split(", ") if x.startswith("−")]
        if add:
            c.add("These should now be buildable: " + ", ".join(add) + ".")
        if gone:
            c.add("These should no longer be buildable: " + ", ".join(gone) + ".")
    if part("capped:"):
        c.add(
            "These should have this many levels at most: "
            + ", ".join(f"{building_name(k)} {v}" for k, v in (op.get("capped") or {}).items())
            + "."
        )
    res = part("resources:")
    if res:
        named = [r for r in op.get("resources") or [] if r.get("type") and r["type"] in res]
        shown = [r for r in named if float(r.get("discovered") or 0) > 0]
        hidden = [r for r in named if float(r.get("discovered") or 0) <= 0]
        if shown:
            c.add(
                "These should be listed with this much found: "
                + ", ".join(f"{building_name(r['type'])} {r.get('discovered')}" for r in shown)
                + "."
            )
        if hidden:
            c.add(
                "These have nothing found at the start, so they will NOT be listed until some is discovered "
                "(that's normal): "
                + ", ".join(
                    f"{building_name(r['type'])} (0 found, {r.get('undiscovered')} to find)" for r in hidden
                )
                + "."
            )
        if "−" in res:
            c.add("Any resource taken away should be gone from the list.")
    if part("subsistence building"):
        c.add(f"The peasants' building should be {building_name(op['subsistence_building'])}.")
    ne = part("naval exit") or part("no naval exit")
    if ne:
        c.add("Its port should open onto " + (ne.split("→ ")[-1] if "→" in ne else "no sea") + ".")


EDITS = [
    Edit(
        "state_name", apply=StateValueOps._op_state_name, describe=describe_state_name, card=card_state_name
    ),
    Edit(
        "state_people",
        apply=StateValueOps._op_state_people,
        describe=describe_state_people,
        card=card_state_people,
    ),
    Edit(
        "state_values",
        apply=StateValueOps._op_state_values,
        describe=describe_state_values,
        card=card_state_values,
    ),
]


def _state_values_route(r):
    return r.ws.state_values_info(r.q.get("state", ""))


ROUTES = [Route("/api/edit/state_values", _state_values_route, workspace=True, replay=True)]
