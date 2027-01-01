"""A port for a state on the shore (part of the Workspace in edits.py).

What the game needs for a state that touches the sea (Victoria 3 1.15.3). Without it
error.log says "State Region X is coastal but is missing a port hub" and "No Port / Treaty Port
province designated for coastal State Region":
  map_data/state_regions     port = "xAAAAAA"     a province of the state on the shore (the port hub)
                             naval_exit_id = 3045 the id of the sea state its ships sail out into
                                                  (a sea state is exactly one sea province)
  gfx/map/map_object_data/generated_map_object_locators_port.txt
      the port picture: an instance with id = the state's id, position = { x 0 z } (z counted from the
      bottom of the map). The game's own 371 ports stand on land, one or two pixels from the water, and
      are turned a quarter turn (about 90 degrees) anticlockwise from the direction of the water
      (measured on vanilla).

Op:
  {"op": "port", "state": "STATE_OHIO", "province": "xAAAAAA", "sea": "xBBBBBB",
   "at": [x, y] (map pixels, y from the top; optional), "angle": degrees (optional)}
      Without "at"/"angle" the editor puts the picture on the shore of that sea nearest the state's city.
"""

import math
import re

import numpy as np

from . import textedit as te
from .coords import game_z  # noqa: E402
from .errors import EditError
from .pdx import cid, cint, prov_id
from .registry import Edit, Route
from .state_ops import PIC_REL


class PortOps:
    def _ps(self):
        """Province -> state: the replay's (with unsaved edits), or the loaded map's outside a replay."""
        return getattr(self, "pstate", None) or self.p.province_state

    def _sea_set(self):
        seas = set(self.p.seas)
        sea_states = self._sea_states()
        for pid, st in self._ps().items():
            if st in sea_states:
                seas.add(pid)
        return seas

    def _sea_state_ids(self):
        """{sea province: (sea state key, id)}"""
        ids = {k: i for i, k in self._state_ids().items()}
        out = {}
        sea_states = self._sea_states()
        for pid, st in self._ps().items():
            if st in sea_states and st in ids:
                out[pid] = (st, ids[st])
        return out

    def _state_land(self, state):
        seas = self._sea_set()
        return [
            pid
            for pid, st in self._ps().items()
            if st == state and pid not in seas and pid not in self.p.lakes
        ]

    def port_coast(self, state):
        """The state's shore: {(land province, sea province): [(x, y), ...]} (land pixels next to that sea),
        and the middle of the state's city province (x, y), or None."""
        pm = self.pm()
        land = self._state_land(state)
        if not land:
            raise EditError(f"{state} has no land provinces.")
        mask = np.isin(pm, [cint(x) for x in land])
        ys, xs = np.nonzero(mask)
        y0, y1 = max(0, ys.min() - 1), min(pm.shape[0], ys.max() + 2)
        x0, x1 = max(0, xs.min() - 1), min(pm.shape[1], xs.max() + 2)
        crop = pm[y0:y1, x0:x1]
        m = mask[y0:y1, x0:x1]
        seas = {cint(x) for x in self._sea_set()}
        out = {}
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nb = np.roll(np.roll(crop, -dy, 0), -dx, 1)
            hit = m & np.isin(nb, list(seas))
            # np.roll wraps round the crop's edge: those pixels aren't neighbours
            if dy == -1:
                hit[-1, :] = False
            if dy == 1:
                hit[0, :] = False
            if dx == -1:
                hit[:, -1] = False
            if dx == 1:
                hit[:, 0] = False
            for yy, xx in zip(*np.nonzero(hit), strict=False):
                key = (cid(crop[yy, xx]), cid(nb[yy, xx]))
                out.setdefault(key, set()).add((int(xx + x0), int(yy + y0)))
        city = ((getattr(self, "locators", None) or self.base_locators).get(state) or {}).get("city")
        centre = None
        if city and city in self._ps():
            cy, cx = np.nonzero(pm == cint(city))
            if len(cy):
                centre = (float(cx.mean()), float(cy.mean()))
        if centre is None:
            centre = (float(xs.mean()), float(ys.mean()))
        return {k: sorted(v) for k, v in out.items()}, centre

    def _port_spot(self, pixels, sea, centre, at=None):
        """The shore pixel nearest the city (or the spot picked), and the picture's turn (degrees) from the
        water around it."""
        cx, cy = centre
        if at:
            x, y = int(at[0]), int(at[1])
        else:
            x, y = min(pixels, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
        pm = self.pm()
        R = 10
        win = pm[max(0, y - R) : y + R + 1, max(0, x - R) : x + R + 1]
        wy, wx = np.nonzero(win == cint(sea))
        dx = float(wx.mean() + max(0, x - R) - x) if len(wx) else 0.0
        dy = float(wy.mean() + max(0, y - R) - y) if len(wy) else -1.0
        to_water = math.degrees(math.atan2(-dy, dx))  # + = towards the north, like the game's turns
        angle = (to_water + 90 + 180) % 360 - 180
        return [x + 0.5, y + 0.5], round(angle, 1)

    def port_suggest(self, state, province=None, sea=None, at=None):
        """What the Port box shows: the shore provinces and seas, what the state has now, and a suggestion."""
        self.ensure_replayed()
        if state not in self.region_path:
            raise EditError(f"There's no state called {state}.")
        if state in self._sea_states():
            raise EditError(f"{state} is a sea state.")
        coast, centre = self.port_coast(state)
        exits = self._sea_state_ids()
        body = self._region_text(state)
        port = re.search(r'\bport\s*=\s*"?(x?[0-9A-Fa-f]{6})"?', body)
        ne = re.search(r"\bnaval_exit_id\s*=\s*(\d+)", body)
        cur = {
            "port": prov_id(port.group(1)) if port else None,
            "naval_exit_id": int(ne.group(1)) if ne else None,
        }
        cur["sea"] = next((s for s, (_, i) in exits.items() if cur["naval_exit_id"] == i), None)
        cur["sea_name"] = self.p.state_name(exits[cur["sea"]][0]) if cur["sea"] else None
        shores = {}
        for (lp, sp), px in coast.items():
            if sp not in exits:
                continue
            d = min((x - centre[0]) ** 2 + (y - centre[1]) ** 2 for x, y in px) ** 0.5
            shores.setdefault(lp, []).append(
                {
                    "sea": sp,
                    "key": exits[sp][0],
                    "id": exits[sp][1],
                    "name": self.p.state_name(exits[sp][0]),
                    "touch": len(px),
                    "dist": round(d, 1),
                }
            )
        out = {
            "state": state,
            "name": self.p.state_name(state),
            "current": cur,
            "city": [round(centre[0], 1), round(centre[1], 1)],
            "coast": [
                {
                    "province": lp,
                    "seas": sorted(v, key=lambda s: -s["touch"]),
                    "dist": min(s["dist"] for s in v),
                }
                for lp, v in shores.items()
            ],
        }
        other_locs = {
            p
            for k, p in ((getattr(self, "locators", None) or self.base_locators).get(state) or {}).items()
            if k != "port" and p
        }
        out["coast"].sort(key=lambda c: (c["province"] in other_locs, c["dist"]))
        if not out["coast"]:
            out["pick"] = None
            return out
        # the province: the one asked for, else the port it has now (if on the shore), else nearest the city
        by = {c["province"]: c for c in out["coast"]}
        pv = prov_id(province) if province else None
        if pv and pv not in by:
            raise EditError(f"{pv} isn't on {out['name']}'s shore.")
        pv = pv or (cur["port"] if cur["port"] in by else out["coast"][0]["province"])
        seas = [s["sea"] for s in by[pv]["seas"]]
        sp = prov_id(sea) if sea else None
        if sp and sp not in seas:
            raise EditError(f"{pv} doesn't touch the sea {sp}.")
        sp = sp or (cur["sea"] if cur["sea"] in seas else seas[0])
        if at:
            ax, ay = int(at[0]), int(at[1])
            if not (0 <= ay < self.pm().shape[0] and 0 <= ax < self.pm().shape[1]) or self.pm()[
                ay, ax
            ] != cint(pv):
                raise EditError(
                    f"That spot isn't in the port province {pv}. Pick a spot inside it, by the water."
                )
        at, angle = self._port_spot(coast[(pv, sp)], sp, centre, at)
        out["pick"] = {
            "province": pv,
            "sea": sp,
            "key": exits[sp][0],
            "id": exits[sp][1],
            "at": at,
            "angle": angle,
        }
        return out

    def _region_text(self, state):
        t = self.text(self.region_path[state])
        b = self.region_block(t, state)
        return t[b["open"] : b["close"]]

    # ---------- the op ----------

    def _op_port(self, op):
        state = (op.get("state") or "").upper()
        s = self.port_suggest(state, op.get("province"), op.get("sea"), op.get("at"))
        pick = s["pick"]
        if not pick:
            raise EditError(f"{s['name']} doesn't touch any sea state, so it can't have a port.")
        if op.get("angle") not in (None, ""):
            pick["angle"] = float(op["angle"])
        # port = in the state region
        self._op_locator({"state": state, "kind": "port", "province": pick["province"]})
        self.note_list.pop()  # _op_locator's own note: said below instead
        # naval_exit_id = in the state region, after port =
        path = self.region_path[state]
        t = self.text(path)
        b = self.region_block(t, state)
        lo, hi = te.inner(b)
        m = re.compile(r"^([ \t]*)naval_exit_id\s*=\s*\d+[ \t]*$", re.M).search(t, lo, hi)
        if m:
            t = te.replace(t, m.start(), m.end(), f"{m.group(1)}naval_exit_id = {pick['id']}")
        else:
            pm_ = re.compile(r"^([ \t]*)port\s*=.*$", re.M).search(t, lo, hi)
            nl = t.index("\n", pm_.end()) + 1 if pm_ and "\n" in t[pm_.end() :] else pm_.end()
            t = te.replace(t, nl, nl, f"{pm_.group(1)}naval_exit_id = {pick['id']}\n")
        self.put(path, t)
        # the port picture
        self._port_picture(state, pick["at"], pick["angle"])
        self._splines_after_port(state, int(pick["id"]), pick["at"])
        self._port_hub_follow(state, pick["at"])
        if not self.p.loc.get(f"HUB_NAME_{state}_port"):
            self.note(
                f"{s['name']} has no port name yet (HUB_NAME_{state}_port), so the game would show that key "
                "on the map: give it one in the Hub names box."
            )
        old = s["current"]
        was = (
            f" (was port {old['port'] or 'none'}, naval exit {old['naval_exit_id'] or 'none'})"
            if old["port"] or old["naval_exit_id"]
            else ""
        )
        self.note(
            f"{s['name']}: port {pick['province']}, ships sail out into {self.p.state_name(pick['key'])} "
            f"({pick['key']}, naval_exit_id = {pick['id']}){was}. Port picture at ({pick['at'][0]:.1f}, "
            f"{pick['at'][1]:.1f}), turned {pick['angle']:.0f} degrees."
        )

    def _port_picture(self, state, at, angle):
        ids = {k: i for i, k in self._state_ids().items()}
        sid = ids.get(state)
        if sid is None:
            raise EditError(f"{state} has no id.")
        rel = PIC_REL.format("port")
        mp = self.mod_file(rel)
        t = self.text(mp)
        inst, b = self._pic_instances(t)
        if b is None:
            raise EditError(f"{rel} has no instances = {{ }} list.")
        a = math.radians(angle)
        qy, qw = math.sin(a / 2), math.cos(a / 2)
        x, z = at[0], game_z(at[1], self.p.map_h)
        if sid in inst:
            s, e = inst[sid]
            old = t[s:e]
            ind = re.match(r"[ \t]*", old).group(0)
            inner = ind + "\t"
        else:
            # the indent of the file's other instances
            first = next(iter(inst.values()), None)
            ind = re.match(r"[ \t]*", t[first[0] :]).group(0) if first else "\t\t"
            inner = ind + "\t"
        block = (
            f"{ind}{{\n{inner}id={sid}\n{inner}position={{ {x:.6f} 0.000000 {z:.6f} }}\n"
            f"{inner}rotation={{ 0.000000 {qy:.6f} 0.000000 {qw:.6f} }}\n"
            f"{inner}scale={{ 1.000000 1.000000 1.000000 }}\n{ind}}}\n"
        )
        if sid in inst:
            s, e = inst[sid]
            t = t[:s] + block + t[e:]
        else:
            after = [c for c in sorted(inst) if c > sid]
            at_ = inst[after[0]][0] if after else te.line_start(t, b["close"])
            t = t[:at_] + block + t[at_:]
        self.put(mp, t)
        self.created_note(mp, f"port picture for id {sid} ({state}) placed by the map editor")


# ---------- what each edit is called, and its test card steps ----------


def describe_port(p, op):
    return f"Port for {p.state_name((op.get('state') or '').upper())}: {op.get('province') or 'suggested province'}, out into {op.get('sea') or 'the suggested sea'}"


def card_port(c, op):
    key = (op.get("state") or "").upper()
    c.add(
        f"Click {c.where(key)} and open its buildings: Port and Naval Base should be in the list you can build."
    )
    sea = next(
        (m.group(1) for n in c.notes for m in [re.search(r"ships sail out into (.+?) \(STATE_", n)] if m),
        None,
    )
    if sea:
        c.add(
            f"Its port should open onto the {sea}: hover the port picture, or look at a fleet stationed there "
            f"(it should sit in the {sea})."
        )
    for line in c.picture_lines(key, ["port"]):
        c.add(line)


EDITS = [
    Edit("port", apply=PortOps._op_port, describe=describe_port, card=card_port),
]


def _port_route(r):
    q = r.q
    at = None
    if q.get("at"):
        parts = q["at"].split(",")
        if len(parts) != 2:
            raise EditError("'at' must be two comma-separated numbers (x,y).")
        try:
            at = [float(v) for v in parts]
        except ValueError as e:
            raise EditError("'at' must be two numbers (x,y).") from e
    return r.ws.port_suggest(q.get("state", "").upper(), q.get("province") or None, q.get("sea") or None, at)


ROUTES = [Route("/api/edit/port", _port_route, workspace=True)]
