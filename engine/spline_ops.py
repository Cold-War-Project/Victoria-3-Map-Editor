"""Naval splines: the dashed sea lanes ships actually sail along (part of the Workspace in edits.py).

Note: even with route points in naval_network.txt, ships couldn't reach the
lakes made into sea. The game's fleets follow the naval strips in gfx/map/spline_network/spline_network.splnet
(see splnet.py for the file): every sea state has a hub on its sea_from_spline point, linked by
"naval route" strips to the hubs of the seas it borders (through straits and canals too: the Suez strip
runs along the canal) and by "coastal naval route" strips to each port whose naval_exit_id is that sea.
The game's file never knew about the lakes, so it has no hub or strip there.

Op:
  {"op": "naval_splines", "provinces": ["x1ACBFD", ...]}
      For the sea state of each province (it needs its sea lanes first, for the hub's place): a hub; a
      naval route strip to the hub of every bordering sea that has one (touching on the map, or joined by
      an adjacencies.csv row; along the canal's planned route when the editor has one); a coastal strip
      from every port that sails into it. A port that sailed into another sea before loses its old strip.
      The strips follow the deepest water, with a point about every SPACING px, like the game's.
"""

import heapq
import math
import os
import re

import numpy as np

from . import textedit as te
from .coords import game_z, node_row
from .errors import EditError
from .lane_ops import NAVAL_REL, _depth
from .paths import norm
from .pdx import cid, cint, prov_id
from .registry import Edit
from .splnet import MID, T_COASTAL, T_NAVAL, Splnet, SplnetError, lookup_key

SPL_REL = os.path.join("gfx", "map", "spline_network", "spline_network.splnet")
PORT_PIC_REL = os.path.join("gfx", "map", "map_object_data", "generated_map_object_locators_port.txt")

SPACING = 24


def _line_px(a, b, map_w=0):
    """Pixels on the straight line from a to b (x, y), wrapping shortest path across map_w if set."""
    dx = b[0] - a[0]
    if map_w:
        half = map_w * 0.5
        if dx > half:
            dx -= map_w
        elif dx < -half:
            dx += map_w
    dy = b[1] - a[1]
    n = int(max(abs(dx), abs(dy))) + 1
    if map_w:
        return [
            (int(round(a[0] + dx * k / n)) % map_w, int(round(a[1] + dy * k / n)))
            for k in range(n + 1)
        ]
    return [
        (int(round(a[0] + dx * k / n)), int(round(a[1] + dy * k / n)))
        for k in range(n + 1)
    ]


def _path(mask, start, end, land=None):
    """Cheapest 8-neighbour path over mask pixels from start to end ((x, y) in mask coordinates), keeping
    away from the shore: a step costs its length x (1 + 4 / depth). With land = a cost, it may also cross
    pixels off the mask at that cost each (for a lake in pieces, like Lake Erie and Lake St. Clair)."""
    depth = _depth(mask).astype(np.float32)
    h, w = mask.shape
    cost = np.where(depth > 0, 1.0 + 4.0 / np.maximum(depth, 1), np.inf if land is None else float(land))
    mask = np.ones_like(mask) if land is not None else mask
    sx, sy = start
    ex, ey = end
    best = {(sx, sy): 0.0}
    prev = {}
    q = [(0.0, sx, sy)]
    steps = [
        (-1, 0, 1.0),
        (1, 0, 1.0),
        (0, -1, 1.0),
        (0, 1, 1.0),
        (-1, -1, 1.4142),
        (1, -1, 1.4142),
        (-1, 1, 1.4142),
        (1, 1, 1.4142),
    ]
    while q:
        d, x, y = heapq.heappop(q)
        if (x, y) == (ex, ey):
            break
        if d > best.get((x, y), math.inf):
            continue
        for dx, dy, ln in steps:
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and mask[ny, nx]:
                nd = d + ln * float(cost[ny, nx])
                if nd < best.get((nx, ny), math.inf):
                    best[(nx, ny)] = nd
                    prev[(nx, ny)] = (x, y)
                    heapq.heappush(q, (nd, nx, ny))
    if (ex, ey) not in prev and (ex, ey) != (sx, sy):
        return None
    out = [(ex, ey)]
    while out[-1] != (sx, sy):
        out.append(prev[out[-1]])
    return out[::-1]


def _resample(px, spacing):
    """Smoothed points about every spacing px along a pixel path, without its two ends."""
    if len(px) < 3:
        return []
    k = 4
    sm = []
    for i in range(len(px)):
        lo, hi = max(0, i - k), min(len(px), i + k + 1)
        sm.append((sum(p[0] for p in px[lo:hi]) / (hi - lo), sum(p[1] for p in px[lo:hi]) / (hi - lo)))
    total = sum(math.dist(a, b) for a, b in zip(sm, sm[1:], strict=False))
    n = max(1, int(round(total / spacing)) - 1)  # the game's coastal strips always have a point between
    step = total / (n + 1)
    out, walked, nxt = [], 0.0, step
    for a, b in zip(sm, sm[1:], strict=False):
        seg = math.dist(a, b)
        while seg > 0 and walked + seg >= nxt and len(out) < n:
            t = (nxt - walked) / seg
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            nxt += step
        walked += seg
    return out


class SplineOps:
    # ---------- reading ----------

    def _splnet(self):
        mp = os.path.join(self.p.mod, SPL_REL)
        self._record_disk_sha1(mp)
        if norm(mp) in self.bins and self.bins[norm(mp)][1] is not None:
            data = self.bins[norm(mp)][1]
        else:
            path = mp if os.path.isfile(mp) else self.p.file(SPL_REL)
            if not path or not os.path.isfile(path):
                raise EditError(
                    "Neither the mod nor the game has gfx/map/spline_network/spline_network.splnet."
                )
            data = self.p.read_bytes(path)
        try:
            return Splnet(data), mp
        except SplnetError as e:
            raise EditError(f"The spline file couldn't be read: {e}") from e

    def _hub_points(self):
        """{sea province: (x, y from the top)} of its sea_from_spline point in naval_network.txt."""
        path = self.p.file(NAVAL_REL)
        if not path:
            return {}
        t = self.text(path)
        out = {}
        map_h = self.p.map_h
        for p, x, y in re.findall(r"province=(x?\w+)\s+x=(-?\d+)\s+y=(-?\d+)\s+type=sea_from_spline", t):
            out.setdefault(prov_id(p), (int(x), node_row(int(y), map_h)))
        return out

    def _port_spots(self):
        """{land state id: (x, y from the top)} from the port pictures."""
        path = self.p.file(PORT_PIC_REL)
        if not path:
            return {}
        t = self.text(path)
        inst, _ = self._pic_instances(t)
        out = {}
        map_h = self.p.map_h
        for sid, (s, e) in inst.items():
            m = re.search(r"position\s*=\s*\{\s*([-\d.]+)\s+[-\d.]+\s+([-\d.]+)", t[s:e])
            if m:
                out[sid] = (float(m.group(1)), game_z(float(m.group(2)), map_h))
        return out

    def _naval_exits(self):
        """{land state key: naval_exit_id}"""
        out = {}
        for path in set(self.region_path.values()):
            t = self.text(path)
            for b in te.children(t):
                e = re.search(r"\bnaval_exit_id\s*=\s*(\d+)", t[b["open"] : b["close"]])
                if e:
                    out[b["key"]] = int(e.group(1))
        return out

    def _adj_links(self):
        """[(province a, province b, strait name, start (x, y top) or None, stop or None)] from adjacencies.csv."""
        out = []
        for line in self.adj_rows()[1:]:
            c = line.strip().split(";")
            if len(c) < 8 or c[0].startswith("#") or not c[0]:
                continue
            try:
                a, b = prov_id(c[0]), prov_id(c[1])
            except Exception:
                continue
            map_h = self.p.map_h
            pt = lambda x, y, _mh=map_h: (
                (float(x), game_z(float(y), _mh))
                if x.strip() not in ("", "-1") and y.strip() not in ("", "-1")
                else None
            )
            try:
                out.append((a, b, c[2].strip(), pt(c[4], c[5]), pt(c[6], c[7])))
            except ValueError:
                out.append((a, b, c[2].strip(), None, None))
        return out

    def splines_missing(self):
        """Sea provinces whose sea state has no hub in the spline file."""
        try:
            net, _ = self._splnet()
        except Exception:
            return []
        return sorted(
            pid
            for pid, (key, sid) in self._sea_state_ids().items()
            if Splnet.naval_id(sid) not in net.anchors
        )

    # ---------- building blocks ----------

    def _sea_states_map(self):
        """(sea province -> (state key, id), sea state key -> (id, [its provinces]))"""
        sea_ids = self._sea_state_ids()
        states = {}
        for pid, (key, sid) in sea_ids.items():
            states.setdefault(key, (sid, []))[1].append(pid)
        return sea_ids, states

    def _spl_strip(self, net, typ, a_anchor, a_pt, b_anchor, b_pt, provs, extra=()):
        """A strip from a_anchor to b_anchor along the deepest water of provs (plus the extra pixels).
        Unwraps horizontally across x = 0 / W when endpoints or provinces straddle the dateline.
        Returns (points between, land pixels crossed), (None, 0) with no path, ("already", 0) if there is one."""
        if lookup_key(a_anchor, b_anchor, typ) in net.lookup:
            return "already", 0
        pm = self.pm()
        H, W = pm.shape
        ext = list(extra) + [(int(a_pt[0]), int(a_pt[1])), (int(b_pt[0]), int(b_pt[1]))]
        pts = [np.nonzero(pm == cint(q)) for q in provs]
        ys = np.concatenate([p[0] for p in pts] + [np.array([e[1] for e in ext], dtype=np.int64)])
        xs = np.concatenate([p[1] for p in pts] + [np.array([e[0] for e in ext], dtype=np.int64)])
        wraps = abs(a_pt[0] - b_pt[0]) > W / 2 or (len(xs) > 0 and int(xs.min()) == 0 and int(xs.max()) == W - 1)
        x_shift = (W // 2) if wraps else 0
        if x_shift:
            xs = (xs + x_shift) % W
            ext = [((ex + x_shift) % W, ey) for ex, ey in ext]
            a_u = ((a_pt[0] + x_shift) % W, a_pt[1])
            b_u = ((b_pt[0] + x_shift) % W, b_pt[1])
        else:
            a_u, b_u = a_pt, b_pt
        y0, y1 = max(0, int(ys.min()) - 3), min(H, int(ys.max()) + 4)
        x0, x1 = max(0, int(xs.min()) - 3), min(W, int(xs.max()) + 4)
        if x_shift:
            cols = (np.arange(x0, x1) - x_shift) % W
            sub = pm[y0:y1][:, cols]
        else:
            sub = pm[y0:y1, x0:x1]
        m = np.isin(sub, [cint(q) for q in provs])
        for ex, ey in ext:
            m[max(0, ey - y0 - 1) : max(0, ey - y0 + 2), max(0, ex - x0 - 1) : max(0, ex - x0 + 2)] = True

        def snap(pt):
            px, py = int(pt[0]) - x0, int(pt[1]) - y0
            if 0 <= py < m.shape[0] and 0 <= px < m.shape[1] and m[py, px]:
                return px, py
            yy, xx = np.nonzero(m)
            k = int(np.argmin((xx - px) ** 2 + (yy - py) ** 2))
            return int(xx[k]), int(yy[k])

        a, b = snap(a_u), snap(b_u)
        crossed = 0
        path = _path(m, a, b)
        if path is None:
            path = _path(m, a, b, land=40)
            if path is None:
                return None, 0
            crossed = sum(1 for x, y in path if not m[y, x])
        map_h = self.p.map_h
        mids = [
            (((x + x0 + 0.5 - x_shift) % W) if x_shift else (x + x0 + 0.5), game_z(y + y0 + 0.5, map_h))
            for x, y in _resample(path, SPACING)
        ]
        net.add_strip(typ, a_anchor, b_anchor, mids)
        return len(mids), crossed

    def _hub_pt(self, net, anchor):
        x, z = net.anchors[anchor]
        return (x, game_z(z, self.p.map_h))

    def _link_way(self, k1, k2, sea_ids):
        """(strait name, extra pixels) for the way between two sea states: an adjacencies.csv row between
        them, along its canal's planned route if there is one; (None, []) if they only touch."""
        routes = self.canal_routes() if hasattr(self, "canal_routes") else {}
        for a, b, name, start, stop in self._adj_links():
            if a in sea_ids and b in sea_ids and {sea_ids[a][0], sea_ids[b][0]} == {k1, k2}:
                r = routes.get(name[6:] if name.startswith("canal_") else name) or routes.get(name)
                pts = [tuple(p) for p in (r or {}).get("points", [])]
                chain = [p for p in [start] + pts + [stop] if p]
                if pts and start:
                    mw = self.p.map_w or 0
                    def _wdist(p1, p2, _mw=mw):
                        dx = abs(p1[0] - p2[0])
                        if _mw:
                            dx = min(dx, _mw - dx)
                        return math.hypot(dx, p1[1] - p2[1])
                    if _wdist(start, pts[0]) > _wdist(start, pts[-1]):
                        chain = [start] + pts[::-1] + ([stop] if stop else [])
                extra = []
                for p, q in zip(chain, chain[1:], strict=False):
                    extra += _line_px(p, q, self.p.map_w or 0)
                return name, extra
        return None, []

    def _hub_link(self, net, k1, k2, sea_ids, states):
        """The naval route strip between two sea states' hubs; a plain-words line for the note, or None."""
        k1, k2 = sorted((k1, k2))
        h1, h2 = Splnet.naval_id(states[k1][0]), Splnet.naval_id(states[k2][0])
        if h1 not in net.anchors or h2 not in net.anchors:
            return None  # the other sea has no hub (some Arctic seas in the game's own file)
        name, extra = self._link_way(k1, k2, sea_ids)
        n, crossed = self._spl_strip(
            net,
            T_NAVAL,
            h1,
            self._hub_pt(net, h1),
            h2,
            self._hub_pt(net, h2),
            states[k1][1] + states[k2][1],
            extra,
        )
        via = (f" through {name}" if name else "") + (f", crossing {crossed} px of land" if crossed else "")
        if n is None:
            return f"no water path from {self.p.state_name(k1)} to {self.p.state_name(k2)}{via}: check"
        if n == "already":
            return None
        return f"{self.p.state_name(k1)} to {self.p.state_name(k2)}{via} ({n} points)"

    def _port_lane(self, net, land, land_id, exit_id, spot, states_by_id):
        """Redo the coastal strip from a land state's port (spot: x, y from the top) to its sea's hub.
        Returns a plain-words line, or None if nothing changed."""
        pa = Splnet.naval_id(land_id)
        hub = Splnet.naval_id(exit_id)
        old = [s for s in net.strips_at(pa) if s & 255 == T_COASTAL]
        for s in old:
            net.drop_strip(s)
        if hub not in net.anchors or exit_id not in states_by_id:
            if old:
                if not net.strips_at(pa):
                    net.anchors.pop(pa, None)
                return f"port of {self.p.state_name(land)}: old lane removed (its sea has no naval splines)"
            return None
        net.anchors[pa] = (float(spot[0]), float(game_z(spot[1], self.p.map_h)))
        n, _ = self._spl_strip(
            net, T_COASTAL, pa, spot, hub, self._hub_pt(net, hub), states_by_id[exit_id][1]
        )
        if n is None:
            return f"no water path from {self.p.state_name(land)}'s port: check"
        return (
            f"port of {self.p.state_name(land)} ({n} points"
            + (", its old lane replaced" if old else "")
            + ")"
        )

    def _spl_save(self, net, mp, before):
        data = net.dump()
        if data != before:
            self.bin_put(mp, data)
            return True
        return False

    # ---------- keeping the lanes in step with other edits ----------

    def _splines_drop_state(self, state_id, state_key=""):
        """A land state was merged or removed: drop all road/rail/coastal anchors & strips owned by state_id
        from spline_network.splnet (only when the mod already has or supports spline writes)."""
        if not getattr(self.p, "spline_write_supported", True):
            return
        try:
            net, mp = self._splnet()
        except Exception:
            return
        owned = [aid for aid in list(net.anchors) if not (aid & MID) and ((aid & 0x7FFFFF) // 100) == state_id]
        if not owned:
            return
        before = net.dump()
        dropped_strips = 0
        for aid in owned:
            for s in list(net.strips_at(aid)):
                net.drop_strip(s)
                dropped_strips += 1
            net.anchors.pop(aid, None)
        if self._spl_save(net, mp, before):
            who = state_key or f"state #{state_id}"
            self.note(
                f"{who}'s spline anchors ({len(owned)}) and {dropped_strips} strip(s) "
                "removed from spline_network.splnet."
            )

    def _splines_drop_hub(self, sea_id):
        """A sea state was removed: take out its hub and every lane to it (ports left with no lane lose their anchor)."""
        net, mp = self._splnet()
        hub = Splnet.naval_id(sea_id)
        if hub not in net.anchors:
            return
        before = net.dump()
        ends = set()
        for s in net.strips_at(hub):
            pts = net.strips[s]
            ends |= {pts[0], pts[-1]}
            net.drop_strip(s)
        net.anchors.pop(hub, None)
        sea_sids = {sid for _, (_, sid) in self._sea_state_ids().items()}
        ports = [
            a for a in ends - {hub} if ((a & 0x7FFFFF) // 100) not in sea_sids and not net.strips_at(a)
        ]
        for a in ports:
            net.anchors.pop(a, None)
        self._spl_save(net, mp, before)
        self.note(
            f"Its naval splines were taken out too: the hub and {len(ends) - 1} lane(s) in spline_network.splnet."
        )

    def _splines_after_port(self, land, exit_id, spot):
        """A port was set or moved: redo its lane to the sea it sails into, if that sea has naval splines."""
        try:
            net, mp = self._splnet()
        except Exception:
            return
        ids = {k: i for i, k in self._state_ids().items()}
        if land not in ids:
            return
        pa, hub = Splnet.naval_id(ids[land]), Splnet.naval_id(exit_id)
        if hub not in net.anchors and not net.strips_at(pa):
            return  # nothing drawn for this port either way
        before = net.dump()
        _, states = self._sea_states_map()
        line = self._port_lane(
            net, land, ids[land], exit_id, spot, {sid: (sid, provs) for sid, provs in states.values()}
        )
        if self._spl_save(net, mp, before) and line:
            self.note("Naval splines: " + line + ".")

    def _splines_after_canal(self, key):
        """A canal route was drawn, changed or removed: redo the lane between the two seas it joins."""
        names = {key, "canal_" + key}
        try:
            net, mp = self._splnet()
        except Exception:
            return
        sea_ids, states = self._sea_states_map()
        before = net.dump()
        lines = []
        for a, b, name, _s, _e in self._adj_links():
            if name not in names or a not in sea_ids or b not in sea_ids:
                continue
            k1, k2 = sorted((sea_ids[a][0], sea_ids[b][0]))
            h1, h2 = Splnet.naval_id(states[k1][0]), Splnet.naval_id(states[k2][0])
            old = net.lookup.get(lookup_key(h1, h2, T_NAVAL), [])
            if not old:
                continue  # no lane there yet (Add naval splines makes it)
            for s in list(old):
                net.drop_strip(s)
            line = self._hub_link(net, k1, k2, sea_ids, states)
            if line:
                lines.append(line)
        if self._spl_save(net, mp, before):
            self.note("Naval splines redrawn along the route: " + "; ".join(lines) + ".")

    # ---------- the op ----------

    def _op_naval_splines(self, op):
        ps = sorted({prov_id(x) for x in op.get("provinces") or []})
        if not ps:
            raise EditError("Select the sea provinces that need naval splines first.")
        seas = self._sea_set()
        sea_ids, states = self._sea_states_map()
        bad = [x for x in ps if x not in seas or x not in sea_ids]
        if bad:
            raise EditError("Only sea provinces in a sea state get naval splines: " + ", ".join(bad) + ".")
        hubs_at = self._hub_points()
        no_hub = [x for x in ps if x not in hubs_at]
        if no_hub:
            raise EditError(
                "Add sea lanes first (they place the sea's centre point): " + ", ".join(no_hub) + "."
            )
        net, mp = self._splnet()
        pm = self.pm()
        new = {}  # sea state key -> hub anchor
        for pid in ps:
            key, sid = sea_ids[pid]
            hub = Splnet.naval_id(sid)
            if hub in net.anchors:
                raise EditError(f"{self.p.state_name(key)} ({key}) already has naval splines.")
            if key in new:
                continue
            x, y = hubs_at[pid]
            net.anchors[hub] = (float(x), float(node_row(y, self.p.map_h)))
            new[key] = hub
        report = []
        # sea to sea: touching on the map, or joined by an adjacencies.csv row (along a planned canal route)
        pairs = set()
        for key in new:
            for q in states[key][1]:
                ys, xs = np.nonzero(pm == cint(q))
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    yy = np.clip(ys + dy, 0, pm.shape[0] - 1)
                    xx = (xs + dx) % pm.shape[1]
                    for c in np.unique(pm[yy, xx]):
                        o = cid(c)
                        if o in sea_ids and sea_ids[o][0] != key:
                            pairs.add(tuple(sorted((key, sea_ids[o][0]))))
        for a, b, _n, _s, _e in self._adj_links():
            if (
                a in sea_ids
                and b in sea_ids
                and sea_ids[a][0] != sea_ids[b][0]
                and (sea_ids[a][0] in new or sea_ids[b][0] in new)
            ):
                pairs.add(tuple(sorted((sea_ids[a][0], sea_ids[b][0]))))
        for k1, k2 in sorted(pairs):
            line = self._hub_link(net, k1, k2, sea_ids, states)
            if line:
                report.append(line)
        # ports that sail into the new seas
        ids = self._state_ids()
        rev = {v: k for k, v in ids.items()}
        spots = self._port_spots()
        by_id = {sid: (sid, provs) for sid, provs in states.values()}
        new_ids = {states[k][0] for k in new}
        for land, exit_id in sorted(self._naval_exits().items()):
            if exit_id not in new_ids or land not in rev:
                continue
            if rev[land] not in spots:
                report.append(f"{self.p.state_name(land)} has no port picture, so no lane")
                continue
            line = self._port_lane(net, land, rev[land], exit_id, spots[rev[land]], by_id)
            if line:
                report.append(line)
        self.bin_put(mp, net.dump())
        self.note(
            "Naval splines added to gfx/map/spline_network/spline_network.splnet (the mod's own copy of the "
            "game's file; "
            + ", ".join(self.p.state_name(k) for k in new)
            + " got a hub): "
            + "; ".join(report)
            + "."
        )

    @staticmethod
    def _resample_polyline(pts, spacing, map_w=0):
        """Resample an anchor polyline [(x, z), ...] to interior midpoints spaced ~spacing apart (endpoints excluded)."""
        if len(pts) < 2:
            return []
        # Unwrap X across dateline so distance and interpolation never jump across the world seam
        u = [(float(pts[0][0]), float(pts[0][1]))]
        half = map_w * 0.5 if map_w else 0.0
        for x, z in pts[1:]:
            px = u[-1][0]
            dx = float(x) - px
            if half:
                while dx > half:
                    dx -= map_w
                while dx < -half:
                    dx += map_w
            u.append((px + dx, float(z)))
        cum = [0.0]
        for a, b in zip(u[:-1], u[1:], strict=False):
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        total = cum[-1]
        if total <= spacing * 1.25:
            return []
        steps = max(1, int(round(total / spacing)))
        if steps <= 1:
            return []
        mids = []
        seg = 0
        for k in range(1, steps):
            target = total * k / steps
            while seg + 1 < len(cum) - 1 and cum[seg + 1] < target:
                seg += 1
            seg_len = cum[seg + 1] - cum[seg]
            t = (target - cum[seg]) / seg_len if seg_len > 1e-6 else 0.0
            rx = u[seg][0] + (u[seg + 1][0] - u[seg][0]) * t
            rz = u[seg][1] + (u[seg + 1][1] - u[seg][1]) * t
            if map_w:
                rx = rx % map_w
            mids.append((round(rx, 3), round(rz, 3)))
        return mids

    def _op_naval_splines_density(self, op):
        """Resample T_NAVAL & T_COASTAL spline strips attached to selected sea zone(s) to a new midpoint spacing.
        Strictly preserves Victoria 3's 1-hub-per-sea-state invariant (endpoints stay untouched)."""
        if not getattr(self.p, "spline_write_supported", True):
            raise EditError(
                getattr(self.p, "spline_version_warning", None)
                or "This mod's spline_network.splnet format version is not supported for writing."
            )
        ps = sorted({prov_id(x) for x in op.get("provinces") or []})
        if not ps:
            raise EditError("Select one or more sea provinces to densify their naval splines.")
        try:
            spacing = float(op.get("spacing", 12))
        except (TypeError, ValueError) as e:
            raise EditError("Spacing must be a number between 4 and 32 px.") from e
        if not (4.0 <= spacing <= 32.0):
            raise EditError("Naval spline spacing must be between 4 and 32 map pixels.")

        sea_ids = self._sea_state_ids()
        bad = [x for x in ps if x not in sea_ids]
        if bad:
            raise EditError("Not a sea province: " + ", ".join(bad) + ".")
        net, mp = self._splnet()
        hubs = []
        missing = []
        for pid in ps:
            sk, sid = sea_ids[pid]
            hub = Splnet.naval_id(sid)
            if hub in net.anchors:
                hubs.append((sk, hub))
            else:
                missing.append(self.p.state_name(sk))
        if not hubs:
            raise EditError(
                "None of the selected seas have naval splines yet ("
                + ", ".join(missing)
                + "). Add naval splines first."
            )
        before = net.dump()
        strip_ids = set()
        for _sk, hub in hubs:
            for sid in net.strips_at(hub):
                if (sid & 0xFF) in (T_NAVAL, T_COASTAL):
                    strip_ids.add(sid)
        if not strip_ids:
            raise EditError("No naval or coastal spline strips are attached to the selected sea(s).")

        mids_before = 0
        mids_after = 0
        map_w = getattr(self.p, "map_w", 0) or 0
        for sid in sorted(strip_ids):
            if sid not in net.strips:
                continue
            pts_ids = net.strips[sid]
            typ = sid & 0xFF
            a, b = pts_ids[0], pts_ids[-1]
            coords = [net.anchors[aid] for aid in pts_ids if aid in net.anchors]
            if len(coords) < 2:
                continue
            mids_before += max(0, len(pts_ids) - 2)
            new_mids = self._resample_polyline(coords, spacing, map_w=map_w)
            mids_after += len(new_mids)
            net.drop_strip(sid)
            net.add_strip(typ, a, b, new_mids)

        self._spl_save(net, mp, before)
        names = ", ".join(self.p.state_name(sk) for sk, _ in hubs)
        self.note(
            f"Resampled {len(strip_ids)} naval/coastal spline strip(s) touching {names} to {spacing:g} px spacing "
            f"({mids_before} -> {mids_after} midpoint anchors; 1 hub per sea state preserved)."
        )


# ---------- what each edit is called, and its test card steps ----------


def describe_naval_splines(p, op):
    ps = op.get("provinces", [])
    return f"Naval splines for {ps[0] if len(ps) == 1 else f'{len(ps)} sea provinces'}"


def card_naval_splines(c, op):
    c.fleet_check(c.sea_names(op.get("provinces", [])), "the naval routes were added there")
    c.add("Look at those seas on the map: a dashed blue naval route should run through each one.")


def describe_naval_splines_density(p, op):
    ps = op.get("provinces", [])
    sp = op.get("spacing", 12)
    return f"Naval spline density ({sp:g} px) for {ps[0] if len(ps) == 1 else f'{len(ps)} sea provinces'}"


def card_naval_splines_density(c, op):
    c.fleet_check(c.sea_names(op.get("provinces", [])), "the denser naval spline waypoints were saved")
    c.add("Order a fleet across those seas and verify the dashed naval route animates smoothly with no gaps.")


EDITS = [
    Edit(
        "naval_splines",
        apply=SplineOps._op_naval_splines,
        describe=describe_naval_splines,
        card=card_naval_splines,
    ),
    Edit(
        "naval_splines_density",
        apply=SplineOps._op_naval_splines_density,
        describe=describe_naval_splines_density,
        card=card_naval_splines_density,
    ),
]
