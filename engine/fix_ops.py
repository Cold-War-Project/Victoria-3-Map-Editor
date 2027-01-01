""" "Fix it for me" buttons on problems (part of the Workspace in edits.py).

buttons for clear-cut problems and for ones that need a choice (a small form
asks); a missing or misplaced farm/mine/wood/city locator goes to the province under that kind's map
picture (else the city province, else the state's biggest province); pops for a country that owns none of
the state are moved to one of its owners or deleted; one button per problem, plus "Fix all like this" in
the Problems list (still one edit).

The checker (lenses.check) gives each fixable problem a "fix" item. The viewer sends them as one op:
  {"op": "fix", "fixes": [item, ...]}
Items, each built on an existing edit:
  {"fix": "locator", "state": "STATE_X", "kind": "city|farm|mine|wood"}     -> locator
  {"fix": "port", "state": "STATE_X" [, "sea": "xSEA"]}                     -> port (the Port box's suggestion)
  {"fix": "war_damage", "state": "STATE_X"}                                 -> damage_sync (as war_damage_fix)
  {"fix": "pops", "state": "STATE_X", "tag": "TAG", "to": "OWNER" | ""}     -> pops move ("" = delete them)
  {"fix": "picture", "id": 123, "kind": "farm", "x": 1.0, "z": 2.0}         -> pictures_move
  {"fix": "pieces", "province": "x123456"}                                  -> stray bits to the province round them
With several items, one that can't be done is noted and the rest still go ahead.
"""

import re

import numpy as np

from . import registry
from . import textedit as te
from .coords import game_z, picture_row
from .errors import EditError
from .paths import norm
from .pdx import cid, cint, prov_id
from .registry import Edit


class FixOps:
    def _op_fix(self, op):
        items = op.get("fixes") or []
        if not items:
            raise EditError("Nothing to fix.")
        done = 0
        for it in items:
            fn = registry.fix(str(it.get("fix")))
            if not fn:
                raise EditError(f"Unknown fix: {it.get('fix')}")
            if len(items) == 1:
                fn(self, it)
                return
            try:
                fn(self, it)
                done += 1
            except EditError as e:
                self.note(f"Not fixed ({it.get('state') or it.get('id')}): {e}")
        if not done:
            raise EditError("None of these could be fixed: " + "; ".join(self.note_list[-3:]))

    # ---------- locators ----------

    def _picture_province(self, key, kind):
        """The province under the state's map picture of this kind, if it stands on the state's own land."""
        if kind not in ("city", "farm", "mine", "wood", "port"):
            return None
        rel, mp, src = self._pic_path(kind)
        if not src:
            return None
        k = norm(mp)
        t = self.files.get(k) or (self.orig[k][1] if k in self.orig else self.p.read_text(src))
        sid = {v: i for i, v in self._state_ids().items()}.get(key)
        inst, _ = self._pic_instances(t)
        if sid not in inst:
            return None
        s, e = inst[sid]
        m = self.POS_RE.search(t, s, e)
        if not m:
            return None
        pm = self.pm()
        H, W = pm.shape
        px, py = int(float(m.group(1))), picture_row(float(m.group(3)), H)
        if not (0 <= px < W and 0 <= py < H):
            return None
        prov = prov_id(cid(int(pm[py, px])))
        return prov if self.pstate.get(prov) == key else None

    def _biggest_province(self, key, exclude=()):
        excl = set(exclude)
        provs = sorted(
            x for x, s in self.pstate.items() if s == key and self._kind(x) == "land" and x not in excl
        )
        if not provs:
            return None
        cols = np.array([cint(x) for x in provs], dtype=np.int32)
        pm = self.pm()
        vals, counts = np.unique(pm[np.isin(pm, cols)], return_counts=True)
        if not len(vals):
            return provs[0]
        return prov_id(cid(int(vals[int(np.argmax(counts))])))

    def _province_picture_point(self, prov):
        """Return an interior (x, z) point inside prov for placing a 3D map picture."""
        pm = self.pm()
        H, _W = pm.shape
        ys, xs = np.where(pm == cint(prov))
        if not len(xs):
            return None
        mx, my = float(xs.mean()), float(ys.mean())
        idx = int(np.argmin((xs - mx) ** 2 + (ys - my) ** 2))
        px = float(xs[idx]) + 0.5
        py = float(ys[idx]) + 0.5
        return px, game_z(py, H)

    def _has_picture(self, key, kind):
        """Return state numeric id if key has a map picture entry of kind, else None."""
        if kind not in ("city", "farm", "mine", "wood", "port"):
            return None
        _rel, mp, src = self._pic_path(kind)
        if not src:
            return None
        k = norm(mp)
        t = self.files.get(k) or (self.orig[k][1] if k in self.orig else self.p.read_text(src))
        sid = {v: i for i, v in self._state_ids().items()}.get(key)
        if sid is None:
            return None
        inst, _ = self._pic_instances(t)
        return sid if sid in inst else None

    def locator_pick(self, key, kind):
        """(province, why) for a state's missing or misplaced locator."""
        prov = self._picture_province(key, kind)
        if prov:
            return prov, f"the province its {kind} picture stands on"
        used = {
            p
            for k, p in self.locators.get(key, {}).items()
            if k != kind and p and self.pstate.get(p) == key
        }
        prov = self._biggest_province(key, exclude=used)
        if prov:
            return prov, "its biggest unused land province (no picture on its land)"
        city = self.locators.get(key, {}).get("city")
        if kind != "city" and city and self.pstate.get(city) == key:
            return city, "its city province (no picture on its land)"
        prov = self._biggest_province(key)
        if prov:
            return prov, "its biggest province (no picture on its land)"
        raise EditError(f"{self.p.state_name(key)} has no land provinces.")

    def _fix_locator(self, it):
        key, kind = (it.get("state") or "").upper(), it.get("kind")
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        pic_on_land = self._picture_province(key, kind)
        prov, why = self.locator_pick(key, kind)
        self._op_locator({"state": key, "kind": kind, "province": prov})
        self.note(f"Picked {prov}, {why}.")
        if not pic_on_land and kind in ("city", "farm", "mine", "wood"):
            sid = self._has_picture(key, kind)
            if sid is not None:
                pt = self._province_picture_point(prov)
                if pt:
                    self._op_pictures_move({"moves": [{"id": sid, "kind": kind, "x": pt[0], "z": pt[1]}]})

    # ---------- port and naval exit ----------

    def _fix_port(self, it):
        op = {"state": (it.get("state") or "").upper()}
        if it.get("sea"):
            op["sea"] = it["sea"]
        self._op_port(op)

    # ---------- war damage ----------

    def _fix_war_damage(self, it):
        key = (it.get("state") or "").upper()
        miss = [m for m in self.damage_missing() if m["state"] == key]
        if miss:
            added, gone = self.damage_sync(key, miss[0]["value"], f" from {miss[0]['from']}")
        else:
            added, gone = self.damage_sync(key)
        if not added and not gone:
            raise EditError(f"{self.p.state_name(key)}'s war damage lines already match its owners.")

    # ---------- pops for a country that owns none of the state ----------

    def _fix_pops(self, it):
        key, tag, to = (
            (it.get("state") or "").upper(),
            (it.get("tag") or "").upper(),
            (it.get("to") or "").upper(),
        )
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        owners = {self.powner[x] for x, s in self.pstate.items() if s == key and self.powner.get(x)}
        if tag in owners:
            raise EditError(f"{tag} owns part of {self.p.state_name(key)} now, so its pops there are fine.")
        path = self.pops_path.get(key)
        t, sb, rs = self.find_rs(path, key, tag) if path else (None, None, None)
        if not rs:
            raise EditError(f"{self.p.state_name(key)} has no pops for {tag}.")
        if to:
            if to not in owners:
                raise EditError(f"{to} owns no part of {self.p.state_name(key)}.")
            self.pops_move(key, key, tag, 1, new_tag=to)
            return
        pops = [c for c in te.children(t, *te.inner(rs)) if c["key"] == "create_pop"]
        total = sum(
            int(m.group(1))
            for c in pops
            for m in [re.search(r"\bsize\s*=\s*(\d+)", t[c["open"] : c["close"]])]
            if m
        )
        s, e = te.whole_lines(t, rs)
        self.put(path, t[:s] + t[e:])
        self.note(f"Deleted {tag}'s {len(pops)} pop(s) in {self.p.state_name(key)} ({total:,} people).")

    # ---------- a map picture off its locator province ----------

    def _fix_picture(self, it):
        self._op_pictures_move({"moves": [{"id": it["id"], "kind": it["kind"], "x": it["x"], "z": it["z"]}]})

    # ---------- a province the border brush cut into pieces ----------

    def _fix_pieces(self, it):
        pid = prov_id(it.get("province") or "")
        c = cint(pid)
        pm = self.pm()
        H, W = pm.shape
        pieces = self._pieces(pm, c)
        if len(pieces) < 2:
            raise EditError(f"{pid} is in one piece now.")
        kind = self._kind(pid)
        my_state = self.pstate.get(pid)
        my_owner = self.powner.get(pid)
        done = []
        skipped_archipelago = 0
        for px in pieces[1:]:
            ys = np.array([y for y, _ in px])
            xs = np.array([x for _, x in px])
            near = {}
            touches_water = False
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = np.clip(ys + dy, 0, H - 1), np.clip(xs + dx, 0, W - 1)
                for v in pm[ny, nx].tolist():
                    if v == c:
                        continue
                    nb = cid(v)
                    nb_kind = self._kind(nb)
                    if kind == "land" and nb_kind in ("sea", "lake"):
                        touches_water = True
                        continue
                    if nb_kind != kind:
                        continue
                    # Restrict landlocked stray-piece repair strictly to same-state AND same-owner neighbours
                    if kind == "land" and (self.pstate.get(nb) != my_state or self.powner.get(nb) != my_owner):
                        continue
                    near[v] = near.get(v, 0) + 1
            if touches_water:
                skipped_archipelago += 1
                continue
            if not near:
                continue
            to = max(near, key=near.get)
            pm[ys, xs] = to
            self._expand_bbox(int(to), int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
            done.append(f"{len(px)} px to {cid(to)}")
            self._painted = getattr(self, "_painted", set()) | {cid(to)}
        if not done:
            if skipped_archipelago:
                raise EditError(
                    f"The extra piece(s) of {pid} touch water (coastal/offshore archipelago) and are never auto-repaired."
                )
            raise EditError(
                f"The stray pieces of {pid} touch no neighbour of the same state ({my_state}) and owner ({my_owner})."
            )
        self.note(f"{pid}'s stray pieces given to the province around each: " + ", ".join(done) + ".")


# ---------- what each edit is called, and its test card steps ----------


def describe_fix(p, op):
    its = op.get("fixes") or []
    if len(its) != 1:
        return f"Fix {len(its)} problems"
    i = its[0]
    st = p.state_name((i.get("state") or "").upper()) if i.get("state") else ""
    f = i.get("fix")
    if f == "locator":
        return f"Fix {st}'s {i.get('kind')} locator"
    if f == "port":
        return f"Fix {st}'s port and naval exit"
    if f == "war_damage":
        return f"Fix {st}'s war damage lines"
    if f == "pops":
        return f"{i.get('tag')}'s pops in {st}: " + (
            f"give them to {i['to']}" if i.get("to") else "delete them"
        )
    if f == "picture":
        return f"Move a {i.get('kind')} picture onto its locator province"
    if f == "pieces":
        return f"Give the stray pieces of {i.get('province')} to the provinces round them"
    return f"Fix: {f}"


def card_fix(c, op):
    """ "Fix it for me" (fix_ops.py): each item gets the step of the edit it was built on."""
    for it in op.get("fixes") or []:
        f, key = it.get("fix"), (it.get("state") or "").upper()
        if f == "locator":
            m = next(
                (
                    m
                    for n in c.notes
                    for m in [re.search(key + "'s " + str(it.get("kind")) + r" locator is now (x\w{6})", n)]
                    if m
                ),
                None,
            )
            registry.get("locator").card(
                c,
                {
                    "state": key,
                    "kind": it.get("kind"),
                    "province": m.group(1) if m else "the province the editor picked",
                },
            )
        elif f == "port":
            registry.get("port").card(c, {"state": key})
        elif f == "war_damage":
            c.add(
                f"Click {c.where(key)} and hover each owner's part: every owner should show devastation (war damage), "
                "and no country that owns none of the state should be listed."
            )
        elif f == "pops":
            tag, to = (it.get("tag") or "").upper(), (it.get("to") or "").upper()
            if to:
                c.add(
                    f"Click {c.where(key)}, then {c.cname(to)}'s part, and open Population: the people who were "
                    f"listed under {c.cname(tag)} should now be part of {c.cname(to)}'s pops."
                )
            else:
                c.add(
                    f"Click {c.where(key)} and open Population: {c.cname(tag)}'s pops there were deleted, "
                    "so the state's total should be lower by that much."
                )
        elif f == "picture":
            registry.get("pictures_move").card(c, {"moves": [it]})


FIXES = {
    kind: getattr(FixOps, "_fix_" + kind)
    for kind in ("locator", "port", "war_damage", "pops", "picture", "pieces")
}

EDITS = [
    Edit("fix", apply=FixOps._op_fix, describe=describe_fix, card=card_fix),
]
