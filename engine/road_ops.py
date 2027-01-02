"""Roads and railways between states (part of the Workspace in edits.py). PLAN.md Next list item 6.

Where they live: gfx/map/spline_network/spline_network.splnet (format in splnet.py). Measured on the game's
1.15.3 file: 1,430 dirt road strips (type 0) and 2,334 railway strips (type 1). Each state has up
to five anchors, id = state id * 100 + k, standing exactly on its map pictures: k = 0 city, 1 farm, 2 mine,
3 port, 4 wood. A strip runs hub to hub, inside a state or to a neighbouring state, through in-between points
(1 << 28 | n) about 6 px apart. A pair of hubs has one strip, a road or a railway, never both. Armies travel
along them (railway 1.0, dirt road 1.5 in NTravelNetwork).

a "connect to neighbours" button that also changes a link of the other kind to
the kind picked; neighbours are states sharing a land border and states joined by a crossing in
adjacencies.csv; a route planner like the canal one: the ends stay on the states' hubs, the path between them
is set by the modder with points.

Suggested paths follow the ground (): the slope from the game's height map makes a
pixel dearer, much more for railways than for roads (railway x(1 + (slope/300)^2), road x(1 + (slope/550)^2),
capped; slope = height units per map pixel, smoothed: the North German plain is about 70, the Yemeni
highlands 500, the Alps 900); flat land beside the sea or a river is a little cheaper (x0.8). Links already
on the map are left as they are.

Ops:
  {"op": "road", "type": "road" | "railway", "from": "STATE_A", "from_kind": "city", "to": "STATE_B",
   "to_kind": "city", "points": [[x, y], ...]}
      One link along the points (map pixels, y from the top; the first and last are the hubs and are put
      exactly on them). Replaces a link between the same two hubs.
  {"op": "roads_connect", "state": "STATE_A", "type": "road" | "railway", "neighbours": [...] (default all)}
      Every neighbour with no link gets one city to city along a suggested path; links of the other kind
      between the two states become the kind picked.
  {"op": "road_remove", "from": "STATE_A", "from_kind": "city", "to": "STATE_B", "to_kind": "city"}
  {"op": "roads_redo", "state": "STATE_A", "detours": "keep" | "take"}
      Every link at the state's spots gets a fresh path that follows the ground (same ends, same kind). With
      "keep" a path more than 1.5 times as long as the old one is not used (the
      modder chooses keep or take each time).
"""

import heapq
import math
import re

import numpy as np

from . import city_layout_ops, terrain
from .coords import game_z  # noqa: E402
from .errors import EditError
from .paths import norm
from .pdx import cid, cint
from .registry import Edit, Route
from .splnet import MID, NAVAL, Splnet, SplnetError

KINDS = {"city": 0, "farm": 1, "mine": 2, "port": 3, "wood": 4}
TYPES = {"road": 0, "railway": 1}
SPACING = 6.0


def _curve(P, step=1.0):
    """Catmull-Rom curve through the points (the same as the canal planner's)."""
    if len(P) < 3:
        out = []
        for a, b in zip(P, P[1:], strict=False):
            n = max(1, int(math.dist(a, b) / step))
            out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
        return out + [tuple(P[-1])]
    Q = [P[0]] + list(P) + [P[-1]]
    out = []
    for i in range(1, len(Q) - 2):
        p0, p1, p2, p3 = Q[i - 1], Q[i], Q[i + 1], Q[i + 2]
        n = max(1, int(math.dist(p1, p2) / step))
        for k in range(n):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(
                tuple(
                    0.5
                    * (
                        2 * p1[c]
                        + (-p0[c] + p2[c]) * t
                        + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2
                        + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3
                    )
                    for c in (0, 1)
                )
            )
    out.append(tuple(P[-1]))
    return out


def _even(line, spacing=SPACING):
    """Points about every spacing px along a line, without its two ends (at least one, like the game's)."""
    total = sum(math.dist(a, b) for a, b in zip(line, line[1:], strict=False))
    n = max(1, int(round(total / spacing)) - 1)
    step = total / (n + 1)
    out, walked, nxt = [], 0.0, step
    for a, b in zip(line, line[1:], strict=False):
        seg = math.dist(a, b)
        while seg > 0 and walked + seg >= nxt and len(out) < n:
            t = (nxt - walked) / seg
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            nxt += step
        walked += seg
    return out


def _cheapest(cost, start, end):
    """Cheapest 8-neighbour path over a cost grid ((x, y) in grid coordinates); inf = can't go."""
    h, w = cost.shape
    sx, sy = start
    ex, ey = end
    best = np.full(cost.shape, np.inf)
    best[sy, sx] = 0.0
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
        if d > best[y, x]:
            continue
        for dx, dy, ln in steps:
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                c = cost[ny, nx]
                if c == np.inf:
                    continue
                nd = d + ln * c
                if nd < best[ny, nx]:
                    best[ny, nx] = nd
                    prev[(nx, ny)] = (x, y)
                    heapq.heappush(q, (nd, nx, ny))
    if (ex, ey) != (sx, sy) and (ex, ey) not in prev:
        return None
    out = [(ex, ey)]
    while out[-1] != (sx, sy):
        out.append(prev[out[-1]])
    return out[::-1]


_HEIGHTS = {}


def _heights(p):
    """The height map at map size, kept between calls (it takes a second or two to read)."""
    try:
        k = terrain._key(p)
    except Exception:  # noqa: BLE001 - no height map: routes ignore the ground
        return None
    if k not in _HEIGHTS:
        _HEIGHTS.clear()
        _HEIGHTS[k] = (terrain.heights(p), terrain.rivers(p))
    return _HEIGHTS[k]


SLOPE = {"railway": 300.0, "road": 550.0}
DETOUR = 1.5  # roads_redo with "keep": a new path longer than this many times the old one is not used
CAP = 40.0


def ground_cost(p, x0, y0, x1, y1, typ="road", water=None, x_shift=0):
    """A cost multiplier for each map pixel in the box: steeper = dearer; flat coast or river land a bit cheaper."""
    hr = _heights(p)
    if hr is None:
        return np.ones((y1 - y0, x1 - x0), np.float32)
    h, riv = hr
    H, W = h.shape
    gx0, gy0, gx1, gy1 = max(0, x0 - 2), max(0, y0 - 2), min(W, x1 + 2), min(H, y1 + 2)
    if x_shift:
        gcols = (np.arange(gx0, gx1) - x_shift) % W
        s = h[gy0:gy1][:, gcols].astype(np.float32)
        rcols = (np.arange(x0, x1) - x_shift) % W
        riv_sub = riv[y0:y1][:, rcols]
    else:
        s = h[gy0:gy1, gx0:gx1].astype(np.float32)
        riv_sub = riv[y0:y1, x0:x1]
    g = np.zeros_like(s)
    g[:, 1:-1] = np.abs(s[:, 2:] - s[:, :-2]) / 2
    g[1:-1, :] = np.maximum(g[1:-1, :], np.abs(s[2:, :] - s[:-2, :]) / 2)
    sm = (
        sum(np.roll(np.roll(g, dy, 0), dx, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
    )  # 3 x 3 smoothing
    sm = sm[y0 - gy0 : y0 - gy0 + (y1 - y0), x0 - gx0 : x0 - gx0 + (x1 - x0)]
    mult = np.minimum(1.0 + (sm / SLOPE.get(typ, 550.0)) ** 2, CAP)
    near = riv_sub < 250
    if water is not None:
        near = near | water
    for _ in range(3):
        n2 = near.copy()
        n2[1:] |= near[:-1]
        n2[:-1] |= near[1:]
        n2[:, 1:] |= near[:, :-1]
        n2[:, :-1] |= near[:, 1:]
        near = n2
    flat = sm < SLOPE.get(typ, 550.0) * 0.6
    mult[near & flat] *= 0.8
    return mult.astype(np.float32)


class RoadOps:
    # ---------- hubs and links ----------

    def _road_net(self):
        net, mp = self._splnet()
        return net, mp

    def _sid_of(self, key):
        sid = {v: k for k, v in self._state_ids().items()}.get(key)
        if sid is None:
            raise EditError(f"There's no state called {key}.")
        return int(sid)

    def _pic_xz(self, key, kind):
        """(x, z) of a state's map picture of this kind, or None."""
        rel, mp, src = self._pic_path(kind)
        if not src:
            return None
        k = norm(mp)
        t = self.files.get(k) or (self.orig[k][1] if k in self.orig else self.p.read_text(src))
        inst, _ = self._pic_instances(t)
        sid = self._sid_of(key)
        if sid not in inst:
            return None
        m = self.POS_RE.search(t, *inst[sid])
        return (float(m.group(1)), float(m.group(3))) if m else None

    def road_hubs(self, key, net=None):
        """{kind: (anchor id, (x, y from the top), exists in the file)} for a land state."""
        net = net or self._road_net()[0]
        sid = self._sid_of(key)
        out = {}
        map_h = self.p.map_h
        for kind, k in KINDS.items():
            a = sid * 100 + k
            if a in net.anchors:
                x, z = net.anchors[a]
                out[kind] = (a, (x, game_z(z, map_h)), True)
            else:
                xz = self._pic_xz(key, kind)
                if xz:
                    out[kind] = (a, (xz[0], game_z(xz[1], map_h)), False)
        return out

    @staticmethod
    def _owner_state(a):
        return None if a & MID or a & NAVAL else a // 100

    def road_links(self, key, net=None):
        """The roads and railways at a state's hubs: [{sid, type, from, from_kind, to, to_kind, points}]."""
        net = net or self._road_net()[0]
        sid = self._sid_of(key)
        ids = self._state_ids()
        kind_of = {v: k for k, v in KINDS.items()}
        out = []
        for s, pts in net.strips.items():
            if s & 255 not in (0, 1):
                continue
            a, b = pts[0], pts[-1]
            if self._owner_state(a) != sid and self._owner_state(b) != sid:
                continue
            if self._owner_state(a) != sid:
                a, b = b, a
                pts = pts[::-1]
            other = ids.get(self._owner_state(b))
            out.append(
                {
                    "sid": s,
                    "type": "railway" if s & 255 == 1 else "road",
                    "from": key,
                    "from_kind": kind_of.get(a % 100, str(a % 100)),
                    "to": other,
                    "to_kind": kind_of.get(b % 100, str(b % 100)),
                    "to_name": self.p.state_name(other) if other else str(b),
                    "points": [
                        [round(net.anchors[x][0], 2), round(game_z(net.anchors[x][1], self.p.map_h), 2)]
                        for x in pts
                        if x in net.anchors
                    ],
                }
            )
        out.sort(key=lambda r: (r["to"] == key, r["to_name"], r["from_kind"]))
        return out

    def road_neighbours(self, key):
        """{state: "border" | "crossing name"}: land states sharing a border, or joined by an adjacencies.csv row."""
        pm = self.pm()
        provs = [x for x, s in self.pstate.items() if s == key and self._kind(x) == "land"]
        if not provs:
            return {}
        cols = np.array([cint(x) for x in provs], dtype=np.int32)
        ys, xs = np.nonzero(np.isin(pm, cols))
        y0, y1 = max(0, ys.min() - 1), min(pm.shape[0], ys.max() + 2)
        x0, x1 = max(0, xs.min() - 1), min(pm.shape[1], xs.max() + 2)
        sub = pm[y0:y1, x0:x1]
        mine = np.isin(sub, cols)
        near = set()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(mine, dy, 0), dx, 1)
            # Mask rolled crop boundaries so opposite edges of the crop are never treated as neighbours
            if dy == 1:
                sh[0, :] = False
            elif dy == -1:
                sh[-1, :] = False
            if dx == 1:
                sh[:, 0] = False
            elif dx == -1:
                sh[:, -1] = False
            near |= set(np.unique(sub[sh & ~mine]).tolist())
        # East-west dateline wraparound across x = 0 / W
        W = pm.shape[1]
        left_ys = ys[xs == 0]
        if len(left_ys):
            near |= set(np.unique(pm[left_ys, W - 1]).tolist())
        right_ys = ys[xs == W - 1]
        if len(right_ys):
            near |= set(np.unique(pm[right_ys, 0]).tolist())
        near -= set(cols.tolist())
        out = {}
        for c in near:
            o = cid(c)
            st = self.pstate.get(o)
            if st and st != key and self._kind(o) == "land" and st not in self._sea_states():
                out[st] = "border"
        mine_set = set(provs)
        for a, b, name, _s, _e in self._adj_links():
            for x, y in ((a, b), (b, a)):
                if x in mine_set and self._kind(y) == "land":
                    st = self.pstate.get(y)
                    if st and st != key and st not in out:
                        out[st] = name or "a crossing"
        return out

    def road_info(self, key):
        key = (key or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        net = self._road_net()[0]
        hubs = self.road_hubs(key, net)
        links = self.road_links(key, net)
        nb = self.road_neighbours(key)
        rows = []
        for k, how in sorted(nb.items(), key=lambda kv: self.p.state_name(kv[0])):
            ls = [l for l in links if l["to"] == k]
            rows.append(
                {
                    "key": k,
                    "name": self.p.state_name(k),
                    "via": how,
                    "links": [
                        {"type": l["type"], "from_kind": l["from_kind"], "to_kind": l["to_kind"]} for l in ls
                    ],
                }
            )
        return {
            "state": key,
            "name": self.p.state_name(key),
            "hubs": {
                k: {"at": [round(v[1][0], 2), round(v[1][1], 2)], "in_file": v[2]} for k, v in hubs.items()
            },
            "neighbours": rows,
            "links": links,
        }

    # ---------- a suggested path ----------

    def road_suggest(self, a_key, a_kind, b_key, b_kind, every=14, typ="road"):
        """Control points (x, y from the top) for a link between two hubs, over land: the two states' land
        costs 1 a pixel, other land 3, lakes and sea 40 (only for a crossing), times the ground (ground_cost:
        slopes dearer, railways more so; flat coast and river land a little cheaper)."""
        net = self._road_net()[0]
        ha, hb = self.road_hubs(a_key, net).get(a_kind), self.road_hubs(b_key, net).get(b_kind)
        if not ha or not hb:
            miss = a_key if not ha else b_key
            raise EditError(
                f"{self.p.state_name(miss)} has no {a_kind if not ha else b_kind} spot (no map picture of that kind)."
            )
        (ax, ay), (bx, by) = ha[1], hb[1]
        pm = self.pm()
        H, W = pm.shape
        x_shift = (W // 2) if abs(ax - bx) > W / 2 else 0
        ax_u = (ax + x_shift) % W if x_shift else ax
        bx_u = (bx + x_shift) % W if x_shift else bx
        pad = int(max(40, 0.5 * math.dist((ax_u, ay), (bx_u, by))))
        x0, x1 = max(0, int(min(ax_u, bx_u)) - pad), min(W, int(max(ax_u, bx_u)) + pad + 1)
        y0, y1 = max(0, int(min(ay, by)) - pad), min(H, int(max(ay, by)) + pad + 1)
        if x_shift:
            cols = (np.arange(x0, x1) - x_shift) % W
            sub = pm[y0:y1][:, cols]
        else:
            sub = pm[y0:y1, x0:x1]
        two = [x for x, s in self.pstate.items() if s in (a_key, b_key)]
        inside = np.isin(sub, np.array([cint(x) for x in two], dtype=np.int32))
        water = np.isin(
            sub, np.array([cint(x) for x in (set(self.p.seas) | set(self.p.lakes))] or [-1], dtype=np.int32)
        )
        cost = np.where(inside, 1.0, 3.0) * ground_cost(self.p, x0, y0, x1, y1, typ, water, x_shift=x_shift)
        cost[water] = 40.0
        path = _cheapest(cost, (int(ax_u) - x0, int(ay) - y0), (int(bx_u) - x0, int(by) - y0))
        if path is None:
            raise EditError("No way over land between those two spots.")
        crossed = sum(1 for x, y in path if water[y, x])
        pts = [path[i] for i in range(0, len(path), every)]
        ctrl = (
            [[round(ax, 2), round(ay, 2)]]
            + [[round((x + x0 + 0.5 - x_shift) % W, 2) if x_shift else x + x0 + 0.5, y + y0 + 0.5] for x, y in pts[1:]]
            + [[round(bx, 2), round(by, 2)]]
        )
        if len(ctrl) > 2:
            dx_end = abs(ctrl[-2][0] - ctrl[-1][0])
            dx_end = min(dx_end, W - dx_end)
            if math.hypot(dx_end, ctrl[-2][1] - ctrl[-1][1]) < every / 2:
                ctrl.pop(-2)
        length = sum(math.dist(p, q) for p, q in zip(path, path[1:], strict=False))
        climb = 0
        hr = _heights(self.p)
        if hr is not None:
            hs = [float(hr[0][y + y0, (x + x0 - x_shift) % W if x_shift else x + x0]) for x, y in path]
            climb = round(sum(max(0.0, b - a) for a, b in zip(hs, hs[1:], strict=False)))
        return {"points": ctrl, "length": round(length, 1), "water": crossed, "climb": climb, "type": typ}

    # ---------- writing ----------

    def _hub_anchor(self, net, key, kind):
        h = self.road_hubs(key, net).get(kind)
        if not h:
            raise EditError(
                f"{self.p.state_name(key)} has no {kind} spot (no map picture of that kind), so a road can't end there."
            )
        a, (x, y), there = h
        if not there:
            net.anchors[a] = (float(x), float(game_z(y, self.p.map_h)))
        return a, (x, y)

    def _road_strip(self, net, typ, a, b, ctrl):
        for s in [s for s, pts in net.strips.items() if s & 255 in (0, 1) and {pts[0], pts[-1]} == {a, b}]:
            net.drop_strip(s)
        W = self.p.map_w or 0
        # Unwrap control points continuously across x = 0 / W so dateline roads never slash across the globe
        pts = [tuple(p) for p in ctrl]
        if W and len(pts) >= 2:
            unwrapped = [pts[0]]
            half = W * 0.5
            for px, py in pts[1:]:
                prev_x = unwrapped[-1][0]
                dx = px - (prev_x % W)
                if dx > half:
                    dx -= W
                elif dx < -half:
                    dx += W
                unwrapped.append((prev_x + dx, py))
            pts = unwrapped
        mids = _even(_curve(pts, 1.0))
        map_h = self.p.map_h
        if W:
            mids = [(x % W, y) for x, y in mids]
        return net.add_strip(typ, a, b, [(x, game_z(y, map_h)) for x, y in mids]), len(mids)

    def _port_hub_follow(self, key, at):
        """A state's port moved: the game wants the port anchor (state id * 100 + 3) inside the port province
        (error.log: "port hub province ... does not contain the port spline anchor"). Move the anchor to the new
        port picture (at = x, y from the top) and redraw each road or railway that ends there along a fresh path."""
        net, mp = self._road_net()
        a = self._sid_of(key) * 100 + KINDS["port"]
        if a not in net.anchors:
            return
        ox, oz = net.anchors[a]
        nx, nz = float(at[0]), float(game_z(at[1], self.p.map_h))
        if math.dist((ox, oz), (nx, nz)) < 0.5:
            return
        net.anchors[a] = (nx, nz)
        links = [
            (s, pts[0], pts[-1])
            for s, pts in net.strips.items()
            if s & 255 in (0, 1) and a in (pts[0], pts[-1])
        ]
        self.bin_put(mp, net.dump())
        ids = self._state_ids()
        kind_of = {v: k for k, v in KINDS.items()}
        done, kept = [], []
        for s, p0, p1 in links:
            other = p1 if p0 == a else p0
            okey, okind = ids.get(self._owner_state(other)), kind_of.get(other % 100)
            word = "railway" if s & 255 == 1 else "road"
            name = f"{word} to {self.p.state_name(okey) if okey else other}'s {okind}"
            try:
                pts = self.road_suggest(key, "port", okey, okind, typ=word)["points"]
                net, mp = self._road_net()
                self._road_strip(net, s & 255, a, other, pts)
                self.bin_put(mp, net.dump())
                done.append(name)
            except Exception:
                kept.append(name)
        self.note(
            f"{self.p.state_name(key)}'s port anchor in spline_network.splnet moved to the new port"
            + (f"; redrawn: {', '.join(done)}" if done else "")
            + (f"; left on its old path (no way over land found): {', '.join(kept)}" if kept else "")
            + "."
        )

    def _land_hub_follow(self, key, kind, x, z):
        """Move a land hub's road/railway anchor in spline_network.splnet when its map picture moves."""
        if kind not in KINDS:
            return
        try:
            net, mp = self._road_net()
        except Exception:
            return
        if not getattr(net, "spline_write_supported", True):
            return
        a = self._sid_of(key) * 100 + KINDS[kind]
        if a not in net.anchors:
            return
        ox, oz = net.anchors[a]
        if math.dist((ox, oz), (float(x), float(z))) < 0.5:
            return
        net.anchors[a] = (float(x), float(z))
        self.bin_put(mp, net.dump())

    def _op_road(self, op):
        typ = TYPES.get(op.get("type"))
        if typ is None:
            raise EditError("Pick road or railway.")
        fa, fb = (op.get("from") or "").upper(), (op.get("to") or "").upper()
        ka, kb = op.get("from_kind") or "city", op.get("to_kind") or "city"
        if (fa, ka) == (fb, kb):
            raise EditError("A road needs two different ends.")
        net, mp = self._road_net()
        a, pa = self._hub_anchor(net, fa, ka)
        b, pb = self._hub_anchor(net, fb, kb)
        pts = [list(p) for p in (op.get("points") or [])]
        if len(pts) < 2:
            pts = self.road_suggest(fa, ka, fb, kb, typ=op.get("type"))["points"]
        pts[0], pts[-1] = list(pa), list(pb)
        _, n = self._road_strip(net, typ, a, b, pts)
        self.bin_put(mp, net.dump())
        self.note(
            f"{op.get('type').capitalize()} from {self.p.state_name(fa)}'s {ka} to {self.p.state_name(fb)}'s {kb} "
            f"({n} points) in gfx/map/spline_network/spline_network.splnet."
        )

    def _op_road_remove(self, op):
        fa, fb = (op.get("from") or "").upper(), (op.get("to") or "").upper()
        ka, kb = op.get("from_kind") or "city", op.get("to_kind") or "city"
        net, mp = self._road_net()
        hubs_a, hubs_b = self.road_hubs(fa, net), self.road_hubs(fb, net)
        a = hubs_a.get(ka)
        b = hubs_b.get(kb)
        gone = [
            s
            for s, pts in net.strips.items()
            if a and b and s & 255 in (0, 1) and {pts[0], pts[-1]} == {a[0], b[0]}
        ]
        if not gone:
            raise EditError("There's no road or railway between those two spots.")
        for s in gone:
            net.drop_strip(s)
        self.bin_put(mp, net.dump())
        if fa == fb:
            self.note(f"Removed the link inside {self.p.state_name(fa)} ({ka} to {kb}).")
        else:
            self.note(f"Removed the link from {self.p.state_name(fa)}'s {ka} to {self.p.state_name(fb)}'s {kb}.")

    def _op_roads_connect(self, op):
        key = (op.get("state") or "").upper()
        typ = TYPES.get(op.get("type"))
        if typ is None:
            raise EditError("Pick road or railway.")
        word = op.get("type")
        nb = self.road_neighbours(key)
        want = [k.upper() for k in op.get("neighbours") or []] or sorted(nb)
        net, mp = self._road_net()
        sid = self._sid_of(key)
        made, changed, had, skipped = [], [], [], []
        for k in want:
            if k not in nb:
                skipped.append(f"{self.p.state_name(k)} (not a neighbour)")
                continue
            osid = self._sid_of(k)
            links = [
                s
                for s, pts in net.strips.items()
                if s & 255 in (0, 1)
                and {self._owner_state(pts[0]), self._owner_state(pts[-1])} == {sid, osid}
            ]
            if links:
                other = [s for s in links if s & 255 != typ]
                for s in other:
                    net.retype(s, typ)
                (changed if other else had).append(self.p.state_name(k))
                continue
            try:
                sug = self.road_suggest(key, "city", k, "city", typ=word)
                a, _ = self._hub_anchor(net, key, "city")
                b, _ = self._hub_anchor(net, k, "city")
                self._road_strip(net, typ, a, b, sug["points"])
                made.append(self.p.state_name(k) + (f" (across {nb[k]})" if nb[k] != "border" else ""))
            except Exception as e:  # noqa: BLE001 - one neighbour that can't be done shouldn't stop the rest
                skipped.append(f"{self.p.state_name(k)} ({e})")
        if not made and not changed:
            raise EditError(
                f"Nothing to do: {self.p.state_name(key)} is already linked by {word} to "
                + (", ".join(had) if had else "no one")
                + (". Skipped: " + "; ".join(skipped) if skipped else ".")
            )
        self.bin_put(mp, net.dump())
        bits = []
        if made:
            bits.append(f"new {word}s to " + ", ".join(made))
        if changed:
            bits.append(f"links changed to {word} with " + ", ".join(changed))
        if had:
            bits.append(f"already {word}: " + ", ".join(had))
        if skipped:
            bits.append("skipped: " + "; ".join(skipped))
        self.note(f"{self.p.state_name(key)}: " + "; ".join(bits) + ".")

    # ---------- re-planning a state's links along the ground ----------

    def _op_roads_redo(self, op):
        """{"op": "roads_redo", "state": "STATE_A", "detours": "keep" | "take"}
        Every road and railway at the state's spots (to neighbours and inside the state) gets a fresh path from
        road_suggest, which follows the ground; each keeps its two ends and its kind. With "keep" (the default)
        a new path more than DETOUR times as long as the old one is not used and the old path stays."""
        key = (op.get("state") or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        take = op.get("detours") == "take"
        net, mp = self._road_net()
        ids = self._state_ids()
        kind_of = {v: k for k, v in KINDS.items()}
        sid = self._sid_of(key)
        strips = [
            (s, pts[0], pts[-1])
            for s, pts in net.strips.items()
            if s & 255 in (0, 1) and sid in (self._owner_state(pts[0]), self._owner_state(pts[-1]))
        ]
        if not strips:
            raise EditError(f"{self.p.state_name(key)} has no roads or railways to redo.")

        def length(s):
            pts = [net.anchors[x] for x in net.strips[s] if x in net.anchors]
            return sum(math.dist(p, q) for p, q in zip(pts, pts[1:], strict=False))

        done, kept, failed = [], [], []
        for s, a, b in strips:
            if self._owner_state(a) != sid:
                a, b = b, a
            okey = ids.get(self._owner_state(b))
            ka, kb = kind_of.get(a % 100), kind_of.get(b % 100)
            word = "railway" if s & 255 == 1 else "road"
            name = (
                f"{word} {ka}-{kb}"
                if okey == key
                else f"{word} to {self.p.state_name(okey) if okey else b}"
                + (f" ({ka}-{kb})" if (ka, kb) != ("city", "city") else "")
            )
            if not okey or not ka or not kb:
                failed.append(f"{name} (an end isn't a state's spot)")
                continue
            try:
                sug = self.road_suggest(key, ka, okey, kb, typ=word)
            except Exception as e:  # noqa: BLE001 - one link that can't be done shouldn't stop the rest
                failed.append(f"{name} ({e})")
                continue
            old = length(s)
            if not take and old > 0 and sug["length"] > DETOUR * old:
                kept.append(f"{name} (new path {sug['length'] / old:.1f} times as long)")
                continue
            self._road_strip(net, s & 255, a, b, sug["points"])
            done.append(name)
        if not done:
            raise EditError(
                f"Nothing redone in {self.p.state_name(key)}."
                + (" Kept: " + "; ".join(kept) + "." if kept else "")
                + (" Couldn't: " + "; ".join(failed) + "." if failed else "")
            )
        self.bin_put(mp, net.dump())
        self.note(
            f"{self.p.state_name(key)}: {len(done)} link(s) re-planned along the ground: "
            + ", ".join(done)
            + "."
            + (
                " Old path kept (long detour; plan it by hand, or redo with 'take the new path anyway'): "
                + "; ".join(kept)
                + "."
                if kept
                else ""
            )
            + (" Couldn't redo: " + "; ".join(failed) + "." if failed else "")
        )


# ---------- what each edit is called, and its test card steps ----------


def describe_road(p, op):
    fa = (op.get("from") or "").upper()
    fb = (op.get("to") or "").upper()
    ka = op.get("from_kind") or "city"
    kb = op.get("to_kind") or "city"
    if fa == fb:
        return f"{(op.get('type') or 'road').capitalize()} inside {p.state_name(fa)} ({ka} to {kb})"
    return f"{(op.get('type') or 'road').capitalize()} from {p.state_name(fa)}'s {ka} to {p.state_name(fb)}'s {kb}"


def card_road(c, op):
    """A road or railway drawn in the roads planner (road_ops.py)."""
    a, b = (op.get("from") or "").upper(), (op.get("to") or "").upper()
    ka, kb = op.get("from_kind") or "city", op.get("to_kind") or "city"
    kind = op.get("type") or "road"
    c.splnet_step()
    rail_note = (
        "(a railway may only show once a state has a Railway building; if neither has one, build one first, or use the console) "
        if kind == "railway"
        else ""
    )
    if a == b:
        c.add(
            f"Zoom in on {c.where(a)}. A {kind} should run inside {c.sname(a)} from its {ka} to its {kb} "
            f"along the route you drew {rail_note}and there should be no second line between the same two spots."
        )
        return
    c.add(
        f"Zoom in on the border of {c.where(a)} and {c.where(b)}. A {kind} should run from {c.sname(a)}'s "
        f"{ka} to {c.sname(b)}'s {kb} along the route you drew {rail_note}"
        "and there should be no second line between the same two places."
    )


def describe_road_remove(p, op):
    fa = (op.get("from") or "").upper()
    fb = (op.get("to") or "").upper()
    ka = op.get("from_kind") or "city"
    kb = op.get("to_kind") or "city"
    if fa == fb:
        return f"Remove the link inside {p.state_name(fa)} ({ka} to {kb})"
    return f"Remove the link from {p.state_name(fa)}'s {ka} to {p.state_name(fb)}'s {kb}"


def card_road_remove(c, op):
    a, b = (op.get("from") or "").upper(), (op.get("to") or "").upper()
    ka, kb = op.get("from_kind") or "city", op.get("to_kind") or "city"
    c.splnet_step()
    if a == b:
        c.add(
            f"Zoom in on {c.where(a)}: the road or railway inside {c.sname(a)} between its {ka} and {kb} "
            "should be gone, and the other lines there should look as before."
        )
        return
    c.add(
        f"Zoom in on the border of {c.where(a)} and {c.where(b)}: the road or railway between "
        f"{c.sname(a)} and {c.sname(b)} should be gone, and the other lines there should look as before."
    )


def describe_roads_connect(p, op):
    n = op.get("neighbours") or []
    return f"Connect {p.state_name((op.get('state') or '').upper())} to {', '.join(p.state_name(x.upper()) for x in n) if n else 'its neighbours'} by {op.get('type')}"


def card_roads_connect(c, op):
    key = (op.get("state") or "").upper()
    kind = op.get("type") or "road"
    c.splnet_step()
    names = next((m.group(1) for n in c.notes for m in [re.search(r"new \w+s? to (.+?)\.?$", n)] if m), "")
    c.add(
        f"Zoom in on {c.where(key)}: a {kind} should leave its city towards each neighbour"
        + (f" ({names})" if names else "")
        + ", and any old link of the other kind there should now be a "
        + kind
        + (" (a railway may only show once a state has a Railway building)." if kind == "railway" else ".")
    )


def describe_roads_redo(p, op):
    return (
        f"Re-plan the roads and railways of {p.state_name((op.get('state') or '').upper())} along the ground"
        + (" (long detours taken)" if op.get("detours") == "take" else "")
    )


def card_roads_redo(c, op):
    key = (op.get("state") or "").upper()
    c.splnet_step()
    c.add(
        f"Zoom in on {c.where(key)} and follow each of its roads and railways: they should keep to valleys, "
        "passes and coasts rather than running straight over hills and mountains, and each should still end at the "
        "same towns and buildings as before."
    )
    kept = [n for n in c.notes if "Old path kept" in n]
    if kept:
        c.add(
            "Some links kept their old path because the new one was a long detour (see the edit's notes in the "
            "editor); those should look exactly as before."
        )


EDITS = [
    Edit("road", apply=RoadOps._op_road, describe=describe_road, card=card_road),
    Edit("road_remove", apply=RoadOps._op_road_remove, describe=describe_road_remove, card=card_road_remove),
    Edit(
        "roads_connect",
        apply=RoadOps._op_roads_connect,
        describe=describe_roads_connect,
        card=card_roads_connect,
    ),
    Edit("roads_redo", apply=RoadOps._op_roads_redo, describe=describe_roads_redo, card=card_roads_redo),
]


def read_land_splines(p):
    """Read-only snapshot of all land road/railway strips, hub positions, and live city layout metrics
    for the on-map city-footprint vs railway overlap preview overlay."""
    from .state_ops import read_pictures_info

    layout = city_layout_ops.read_city_layout(p)
    grid_scale = float(layout["defines"]["GRID_SCALE"]["value"])
    mesh_scale = float(layout["defines"]["MESH_SCALE"]["value"])
    spline_widths = {k: float(v["value"]) for k, v in layout["spline_widths"].items()}
    city_caps = [
        int(c["max_residential_buildings"])
        for c in layout.get("city_types", [])
        if c.get("city_type") == "city"
    ]
    max_res = max(city_caps) if city_caps else 150

    map_h = p.map_h
    hubs = []
    if p.mod or p.game:
        for pc in read_pictures_info(p):
            hubs.append(
                {
                    "state": pc["state"],
                    "kind": pc["kind"],
                    "name": p.state_name(pc["state"]) if pc["state"] in p.states else pc["state"],
                    "x": round(float(pc["x"]), 2),
                    "y": round(float(game_z(float(pc["z"]), map_h)), 2),
                }
            )

    links = []
    spl_path = p.file("gfx/map/spline_network/spline_network.splnet")
    if spl_path:
        try:
            net = Splnet(p.read_bytes(spl_path))
        except (OSError, SplnetError):
            net = None
        if net is not None:
            ids = {
                int(s["id"]): k
                for k, s in p.states.items()
                if str(s.get("id") or "").isdigit()
            }
            kind_of = {v: k for k, v in KINDS.items()}
            for sid, pts in net.strips.items():
                stype = sid & 255
                if stype not in (0, 1) or len(pts) < 2:
                    continue
                a, b = pts[0], pts[-1]
                st_a = None if (a & MID or a & NAVAL) else ids.get(a // 100)
                st_b = None if (b & MID or b & NAVAL) else ids.get(b // 100)
                coords = [
                    [round(net.anchors[x][0], 2), round(game_z(net.anchors[x][1], map_h), 2)]
                    for x in pts
                    if x in net.anchors
                ]
                if len(coords) < 2:
                    continue
                links.append(
                    {
                        "sid": sid,
                        "type": "railway" if stype == 1 else "road",
                        "from_state": st_a,
                        "from_kind": kind_of.get(a % 100) if st_a else None,
                        "to_state": st_b,
                        "to_kind": kind_of.get(b % 100) if st_b else None,
                        "points": coords,
                    }
                )

    return {
        "links": links,
        "hubs": hubs,
        "grid_scale": grid_scale,
        "mesh_scale": mesh_scale,
        "spline_widths": spline_widths,
        "max_residential_buildings": max_res,
    }


def _roads_route(r):
    return r.ws.road_info(r.q.get("state", ""))


def _road_suggest_route(r):
    q = r.q
    return r.ws.road_suggest(
        q.get("from", "").upper(),
        q.get("from_kind", "city"),
        q.get("to", "").upper(),
        q.get("to_kind", "city"),
        typ=q.get("type", "road"),
    )


def _land_splines_route(r):
    return read_land_splines(r.p)


ROUTES = [
    Route("/api/edit/roads", _roads_route, workspace=True, replay=True),
    Route("/api/edit/road_suggest", _road_suggest_route, workspace=True, replay=True),
    Route("/api/splines/land", _land_splines_route),
]
