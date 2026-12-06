"""Sea lanes: route points for ships in sea provinces that have none (part of the Workspace in edits.py).

Found 2026-12-05 (ship test, screenshot 102): lakes made into sea get no route points from the game, so
ships can't reach them ("No naval route exists"), even through an open canal. The game's points are in
common/travel_network/naval_network.txt (y counted from the BOTTOM of the map). Measured on 1.15.3:
  11,010 nodes = 7,586 type=sea (lanes, about 8.5 px apart, 2-3 links each), 3,328 type=harbor (exactly
  one per coastal land province, one link to the nearest sea node, usually just off the shore) and 96
  type=sea_from_spline (one per sea zone, the green circle in game, linked to 1-2 sea nodes about 4 px
  away). connections = { { from=a to=b } } by node number (counted from 0).
  The node's pixel row is MAP_H - 1 - y (checked on the game's file: 10,781 of 11,010 points on sea that way,
  9,897 with MAP_H - y). First written as MAP_H - y: the 60 points on the water's edge fell on land and the
  game threw them out ("Invalid or non-sea province for a naval node ... discarding it"). The game's canals are not in
  this file: the adjacencies.csv row joins two seas that have nodes.

Op:
  {"op": "sea_lanes", "provinces": ["x1ACBFD", ...]}
      For each sea province: a lattice of sea nodes about SPACING px apart (each on the deepest water
      pixel of its square, so narrow necks keep a node), linked to neighbours where the straight line
      stays in the water; pieces that end up apart are joined; one sea_from_spline node at the deepest
      point; one harbor node for each shore land province that has none yet. New nodes are added at the
      end of the list, so no existing number changes.
"""

import math
import os
import re

import numpy as np

from . import textedit as te
from .errors import EditError
from .pdx import prov_id

NAVAL_REL = os.path.join("common", "travel_network", "naval_network.txt")
from .coords import MAP_H, node_row  # noqa: E402,F401
from .pdx import cid, cint
from .registry import Edit, Route

SPACING = 8
DEPTH_CAP = 8


def _depth(mask):
    """How many 4-neighbour erosions each pixel survives (0 = outside, 1 = edge, ...), capped."""
    d = mask.astype(np.int16)
    cur = mask.copy()
    for k in range(2, DEPTH_CAP + 1):
        e = cur.copy()
        e[1:] &= cur[:-1]
        e[:-1] &= cur[1:]
        e[:, 1:] &= cur[:, :-1]
        e[:, :-1] &= cur[:, 1:]
        e[0, :] = e[-1, :] = False
        e[:, 0] = e[:, -1] = False
        if not e.any():
            break
        d[e] = k
        cur = e
    return d


def _line_in(mask, a, b):
    """True if the straight line from a to b (x, y in mask coordinates) stays on mask pixels."""
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) * 2 + 1
    for k in range(n + 1):
        t = k / n
        x = int(round(a[0] + (b[0] - a[0]) * t))
        y = int(round(a[1] + (b[1] - a[1]) * t))
        if not mask[y, x]:
            return False
    return True


class LaneOps:
    def _naval_parts(self, t):
        nb = te.child(t, 0, len(t), "nodes")
        cb = te.child(t, 0, len(t), "connections")
        if not nb or not cb:
            raise EditError("naval_network.txt has no nodes = { } or connections = { } list.")
        nodes = re.findall(
            r"province=(x?\w+)\s+x=(-?\d+)\s+y=(-?\d+)\s+type=(\w+)", t[nb["open"] : nb["close"]]
        )
        return nb, cb, [(prov_id(p), int(x), int(y), ty) for p, x, y, ty in nodes]

    def lanes_missing(self):
        """Sea provinces with no route points at all."""
        path = self.p.file(NAVAL_REL)
        if not path:
            return []
        have = {prov_id(m) for m in re.findall(r"province=(x?\w+)", self.text(path))}
        return sorted(x for x in self._sea_set() if x not in have)

    def _op_sea_lanes(self, op):
        ps = sorted({prov_id(x) for x in op.get("provinces") or []})
        if not ps:
            raise EditError("Select the sea provinces that need sea lanes first.")
        seas = self._sea_set()
        bad = [x for x in ps if x not in seas]
        if bad:
            raise EditError(
                "Only sea provinces get sea lanes: " + ", ".join(bad) + " isn't sea (make lakes sea first)."
            )
        path = self.p.file(NAVAL_REL)
        if not path:
            raise EditError("The mod and the game have no common/travel_network/naval_network.txt.")
        t = self.text(path)
        nb, cb, old = self._naval_parts(t)
        have = {n[0] for n in old}
        already = [x for x in ps if x in have]
        if already:
            raise EditError(
                "These already have route points: "
                + ", ".join(already)
                + ". Sea lanes are only added to sea with none."
            )
        harbor_provs = {n[0] for n in old if n[3] == "harbor"}
        pm = self.pm()
        H, W = pm.shape
        new_nodes, new_links = [], []  # nodes: (province, x, y_from_top, type); links: (i, j) in new_nodes
        report = []
        for pid in ps:
            ys, xs = np.nonzero(pm == cint(pid))
            if not len(ys):
                raise EditError(f"{pid} isn't on the map.")
            y0, y1 = max(0, ys.min() - 2), min(H, ys.max() + 3)
            x0, x1 = max(0, xs.min() - 2), min(W, xs.max() + 3)
            crop = pm[y0:y1, x0:x1]
            mask = crop == cint(pid)
            depth = _depth(mask)
            first = len(new_nodes)
            # one node per SPACING square, on its deepest pixel (nearest the square's middle on a tie)
            cells = {}
            hh, ww = mask.shape
            for cy in range(0, hh, SPACING):
                for cx in range(0, ww, SPACING):
                    d = depth[cy : cy + SPACING, cx : cx + SPACING]
                    if not d.any():
                        continue
                    yy, xx = np.nonzero(d == d.max())
                    mid = (SPACING - 1) / 2
                    k = int(np.argmin((yy - mid) ** 2 + (xx - mid) ** 2))
                    cells[(cy // SPACING, cx // SPACING)] = (int(cx + xx[k]), int(cy + yy[k]))
            keys = list(cells)
            index = {c: first + n for n, c in enumerate(keys)}
            for c in keys:
                x, y = cells[c]
                new_nodes.append((pid, x + x0, y + y0, "sea"))
            # links to the neighbouring squares, where the line stays in the water
            for r, c in keys:
                for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                    o = (r + dr, c + dc)
                    if o in cells and _line_in(mask, cells[(r, c)], cells[o]):
                        new_links.append((index[(r, c)], index[o]))
            # join pieces that ended up apart (closest pair whose line stays in the water)
            ids = [index[c] for c in keys]
            parent = {i: i for i in ids}

            def find(i):
                while parent[i] != i:
                    parent[i] = parent[parent[i]]
                    i = parent[i]
                return i

            for a, b in new_links:
                if a in parent and b in parent:
                    parent[find(a)] = find(b)
            apart = 0
            for _ in range(len(ids)):
                groups = {}
                for i in ids:
                    groups.setdefault(find(i), []).append(i)
                if len(groups) < 2:
                    break
                main = max(groups.values(), key=len)
                rest = [i for i in ids if find(i) != find(main[0])]
                pairs = sorted(
                    (math.hypot(new_nodes[a][1] - new_nodes[b][1], new_nodes[a][2] - new_nodes[b][2]), a, b)
                    for a in main
                    for b in rest
                )
                joined = False
                for _, a, b in pairs[:400]:
                    if _line_in(
                        mask,
                        (new_nodes[a][1] - x0, new_nodes[a][2] - y0),
                        (new_nodes[b][1] - x0, new_nodes[b][2] - y0),
                    ):
                        new_links.append((a, b))
                        parent[find(b)] = find(a)
                        joined = True
                        break
                if not joined:
                    _, a, b = pairs[0]  # no straight water line: join the closest pair anyway
                    new_links.append((a, b))
                    parent[find(b)] = find(a)
                    apart += 1
            # the sea zone's centre (green circle): the deepest point, linked to the 2 nearest sea nodes
            yy, xx = np.nonzero(depth == depth.max())
            cy_, cx_ = yy.mean(), xx.mean()
            k = int(np.argmin((yy - cy_) ** 2 + (xx - cx_) ** 2))
            centre = len(new_nodes)
            new_nodes.append((pid, int(xx[k] + x0), int(yy[k] + y0), "sea_from_spline"))
            near = sorted(
                ids,
                key=lambda i: (
                    (new_nodes[i][1] - new_nodes[centre][1]) ** 2
                    + (new_nodes[i][2] - new_nodes[centre][2]) ** 2
                ),
            )
            for i in near[:2]:
                new_links.append((i, centre))
            # a harbor for each shore land province that has none: on the water next to the middle of its shore
            shore = {}
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nbm = np.roll(np.roll(crop, -dy, 0), -dx, 1)
                hit = mask.copy()
                if dy == -1:
                    hit[-1, :] = False
                if dy == 1:
                    hit[0, :] = False
                if dx == -1:
                    hit[:, -1] = False
                if dx == 1:
                    hit[:, 0] = False
                for wy, wx in zip(*np.nonzero(hit)):
                    q = cid(nbm[wy, wx])
                    if q != pid and q not in seas and q not in self.p.lakes and q in self._ps():
                        shore.setdefault(q, []).append((int(wx), int(wy)))
            harbors = 0
            for q, px in sorted(shore.items()):
                if q in harbor_provs:
                    continue
                mx = sum(p[0] for p in px) / len(px)
                my = sum(p[1] for p in px) / len(px)
                wx, wy = min(px, key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2)
                h = len(new_nodes)
                new_nodes.append((q, wx + x0, wy + y0, "harbor"))
                harbor_provs.add(q)
                j = min(
                    ids,
                    key=lambda i: (
                        (new_nodes[i][1] - new_nodes[h][1]) ** 2 + (new_nodes[i][2] - new_nodes[h][2]) ** 2
                    ),
                )
                new_links.append((j, h))
                harbors += 1
            name = self.p.state_name(self._ps().get(pid)) if self._ps().get(pid) else pid
            report.append(
                f"{name} ({pid}): {len(ids)} lane points, 1 centre, {harbors} harbours"
                + (f" ({apart} piece(s) joined without a straight water line: check)" if apart else "")
            )
        # write them at the end of both lists, in the file's own layout
        base = len(old)
        nodes_txt = "".join(
            f" {{\nprovince={p} x={x} y={node_row(y)} type={ty}\t}}" for p, x, y, ty in new_nodes
        )
        links_txt = "".join(f" {{\nfrom={a + base} to={b + base} \t}}" for a, b in new_links)
        # each list ends "...\t} }": the new items go after the last item's closing brace
        # (connections first, as they come after the nodes in the file)
        ni = t.rfind("}", nb["open"] + 1, nb["close"])
        ci = t.rfind("}", cb["open"] + 1, cb["close"])
        t = t[: ci + 1] + links_txt + t[ci + 1 :]
        t = t[: ni + 1] + nodes_txt + t[ni + 1 :]
        self.put(path, t)
        self.created_note(self.mod_twin(path), "added sea lanes for " + ", ".join(ps) + " (the map editor)")
        self.note(
            f"Sea lanes added to naval_network.txt ({len(new_nodes)} points, {len(new_links)} links, "
            f"numbered from {base}): " + "; ".join(report) + "."
        )
        self._ports_cache = None


# ---------- what each edit is called, and its test card steps ----------


def describe_sea_lanes(p, op):
    ps = op.get("provinces", [])
    return f"Sea lanes for {ps[0] if len(ps) == 1 else f'{len(ps)} sea provinces'}"


def card_sea_lanes(c, op):
    c.fleet_check(c.sea_names(op.get("provinces", [])), "sea lanes were added there")


EDITS = [
    Edit("sea_lanes", apply=LaneOps._op_sea_lanes, describe=describe_sea_lanes, card=card_sea_lanes),
]


def _lanes_route(r):
    return {"missing": r.ws.lanes_missing(), "no_splines": r.ws.splines_missing()}


ROUTES = [Route("/api/edit/lanes", _lanes_route, workspace=True, replay=True)]
