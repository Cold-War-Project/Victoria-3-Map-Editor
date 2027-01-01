"""More provinces: cut each selected land province into pieces of about a chosen size (part of the Workspace).

more, smaller provinces where fronts matter (the inner German border, Korea,
Vietnam, Israel/Palestine ...), so a moving front takes smaller bites of a state; any modder picks where.

  {"op": "subdivide", "provinces": ["x123456", ...], "size": 150}

For each province bigger than 1.5 × size: k = area / size pieces (rounded), placed by spreading k seeds
over the province (farthest-point) and a few rounds of k-means, so pieces come out compact and about the
same size. Pieces that fall apart (a seed's area cut by a narrow neck) keep their biggest part; the rest
joins the neighbouring piece it touches most. The original id keeps the piece under the province's map
picture (city first), else the biggest piece; every other piece is a new province made like a painted one
(same state, owner, terrain and lists, via _province_added). Pops and buildings are per state, so they
don't change. Deterministic, so replaying the edit gives the same pieces (colours are kept in op["_new"]).
"""

import numpy as np

from .coords import picture_row
from .errors import EditError
from .pdx import prov_id
from .province_ops import cid, cint
from .registry import Edit, Route

MAX_PROVINCES = 250000  # adaptive Uint16/Uint32 browser index supports >65,535 provinces


def _components(mask):
    """Label the 4-connected parts of a 2D bool mask: (labels, count)."""
    lab = np.zeros(mask.shape, np.int32)
    n = 0
    H, W = mask.shape
    for y0, x0 in zip(*np.nonzero(mask), strict=False):
        if lab[y0, x0]:
            continue
        n += 1
        stack = [(y0, x0)]
        lab[y0, x0] = n
        while stack:
            y, x = stack.pop()
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < H and 0 <= xx < W and mask[yy, xx] and not lab[yy, xx]:
                    lab[yy, xx] = n
                    stack.append((yy, xx))
    return lab, n


def _pieces(ys, xs, k):
    """Piece number (0..k-1) for each pixel: farthest-point seeds, then k-means."""
    pts = np.stack([xs, ys], 1).astype(float)
    c = pts.mean(0)
    seeds = [int(np.argmin(((pts - c) ** 2).sum(1)))]
    d = ((pts - pts[seeds[0]]) ** 2).sum(1)
    for _ in range(1, k):
        s = int(np.argmax(d))
        seeds.append(s)
        d = np.minimum(d, ((pts - pts[s]) ** 2).sum(1))
    cent = pts[seeds].copy()
    for _ in range(10):
        lab = np.argmin(((pts[:, None, :] - cent[None, :, :]) ** 2).sum(2), 1)
        new = np.array([pts[lab == j].mean(0) if (lab == j).any() else cent[j] for j in range(k)])
        if np.allclose(new, cent):
            break
        cent = new
    return lab


class SubdivideOps:
    def _op_subdivide(self, op):
        size = float(op.get("size") or 0)
        if size < 4:
            raise EditError("Pick a piece size of at least 4 pixels.")
        ps = sorted({prov_id(x) for x in op.get("provinces") or []})
        if not ps:
            raise EditError(
                "Select the provinces to cut into smaller ones first (click them, or use Box or Lasso)."
            )
        pm = self.pm()
        H, W = pm.shape
        try:
            pics = self.pictures_info()
        except Exception:
            pics = []
        made, skipped_small, skipped_water = 0, [], []
        detail = []
        for pid in ps:
            if self._kind(pid) != "land":
                skipped_water.append(pid)
                continue
            ys, xs = self._where(pid)
            area = len(ys)
            k = int(round(area / size))
            if area < 1.5 * size or k < 2:
                skipped_small.append(pid)
                continue
            lab = _pieces(ys, xs, k)
            # keep each piece in one piece: its biggest part stays, the rest joins a neighbour
            y0, x0 = ys.min(), xs.min()
            grid = np.full((ys.max() - y0 + 1, xs.max() - x0 + 1), -1, np.int32)
            grid[ys - y0, xs - x0] = lab
            for j in range(k):
                comp, n = _components(grid == j)
                if n <= 1:
                    continue
                sizes = np.bincount(comp.ravel())[1:]
                keep = int(np.argmax(sizes)) + 1
                for part in range(1, n + 1):
                    if part == keep:
                        continue
                    cy, cx = np.nonzero(comp == part)
                    votes = {}
                    for yy, xx in zip(cy, cx, strict=False):
                        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                            a, b = yy + dy, xx + dx
                            if 0 <= a < grid.shape[0] and 0 <= b < grid.shape[1]:
                                v = int(grid[a, b])
                                if v >= 0 and v != j:
                                    votes[v] = votes.get(v, 0) + 1
                    if votes:
                        grid[cy, cx] = max(votes, key=votes.get)
            lab = grid[ys - y0, xs - x0]
            used = sorted(set(lab.tolist()))
            # which piece keeps the old id: the one under its picture (city first), else the biggest
            keep = None
            mine = sorted([p for p in pics if p["locator"] == pid], key=lambda p: p["kind"] != "city")
            for p in mine:
                px, py = int(p["x"]), picture_row(p["z"], H)
                if (
                    y0 <= py < y0 + grid.shape[0]
                    and x0 <= px < x0 + grid.shape[1]
                    and grid[py - y0, px - x0] >= 0
                ):
                    keep = int(grid[py - y0, px - x0])
                    break
            if keep is None:
                keep = max(used, key=lambda j: int((lab == j).sum()))
            sizes = []
            for j in used:
                n_px = int((lab == j).sum())
                sizes.append(n_px)
                if j == keep:
                    continue
                new = cid(self._new_colour(op, f"{pid}:{j}"))
                m = lab == j
                ny, nx = ys[m], xs[m]
                pm[ny, nx] = cint(new)
                self._set_new_bbox(cint(new), int(ny.min()), int(ny.max()) + 1, int(nx.min()), int(nx.max()) + 1)
                self._province_added(new, pid)
                made += 1
            detail.append(f"{pid} ({area} px) into {len(used)} ({min(sizes)}-{max(sizes)} px)")
        if not made:
            why = []
            if skipped_small:
                why.append(f"{len(skipped_small)} already smaller than 1.5 × {size:g} px")
            if skipped_water:
                why.append(f"{len(skipped_water)} sea or lake")
            raise EditError(
                "Nothing to cut: "
                + (", ".join(why) or "no land provinces selected")
                + ". Try a smaller piece size."
            )
        total = len(self._colours) if getattr(self, "_colours", None) else 0
        self.note(
            f"{made} new province(s), pieces of about {size:g} px: "
            + "; ".join(detail[:12])
            + (f"; and {len(detail) - 12} more" if len(detail) > 12 else "")
            + ". Each piece stays in its "
            "province's state, with the same owner, terrain and lists; pops and buildings don't change."
        )
        if skipped_small:
            self.note(
                f"Left as they are (already smaller than 1.5 × {size:g} px): {len(skipped_small)} province(s)."
            )
        if skipped_water:
            self.note(
                f"Sea and lake provinces aren't cut: {', '.join(skipped_water[:8])}"
                + (" …" if len(skipped_water) > 8 else "")
                + "."
            )
        if total > MAX_PROVINCES:
            raise EditError(
                f"That would make {total} provinces; the editor can show at most {MAX_PROVINCES}. Use a bigger piece size or a smaller area."
            )


class SliverOps:
    """Tidy up tiny provinces: merge each land province of at most max_px pixels into
    the neighbour it shares the longest border with, if that neighbour is land in the same state with the same
    owner. Islands (no such neighbour), slivers on a border between countries and locator provinces (city, port,
    farm, mine, wood) are left alone and listed.

      {"op": "tidy_slivers", "max_px": 6, "provinces": [...optional: only these]}
    """

    def slivers(self, max_px, scope=None):
        self.ensure_replayed()
        pm = self.pm()
        cols, counts = np.unique(pm, return_counts=True)
        locs = {pv for d in self.locators.values() for pv in d.values()}
        want = {prov_id(x) for x in scope} if scope else None
        found, kept = [], {"island or other owner": 0, "locator": 0}
        H, W = pm.shape
        for c, n in zip(cols.tolist(), counts.tolist(), strict=False):
            if n > max_px:
                continue
            pid = cid(c)
            if want is not None and pid not in want:
                continue
            if self._kind(pid) != "land" or pid not in self.pstate:
                continue
            if pid in locs:
                kept["locator"] += 1
                continue
            ys, xs = np.nonzero(pm == c)
            votes = {}
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                yy, xx = ys + dy, xs + dx
                ok = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
                for v in pm[yy[ok], xx[ok]].tolist():
                    if v != c:
                        votes[v] = votes.get(v, 0) + 1
            best = None
            for v, _k in sorted(votes.items(), key=lambda kv: -kv[1]):
                nb = cid(v)
                if (
                    self._kind(nb) == "land"
                    and self.pstate.get(nb) == self.pstate[pid]
                    and self.powner.get(nb) == self.powner.get(pid)
                ):
                    best = nb
                    break
            if best:
                found.append({"province": pid, "into": best, "px": n, "state": self.pstate[pid]})
            else:
                kept["island or other owner"] += 1
        return found, kept

    def hygiene(self, scope=None):
        """Classify disconnected land provinces in O(W*H) using bbox-cropped scans:
        - newly_fragmented: became multi-piece compared to base provinces.png (high priority)
        - landlocked_stray: pre-existing extra land pieces surrounded by same-state + same-owner land
        - coastal_archipelago: extra pieces touching sea/lake (informational only, never auto-repaired)
        """
        self.ensure_replayed()
        pm = self.pm()
        base_pm = self._pm_base_arr if getattr(self, "_pm_base_arr", None) is not None else pm
        H, W = pm.shape
        want = {prov_id(x) for x in scope} if scope else None

        # Single-pass bbox table (reuses workspace _bboxes when available, else computes in O(W*H))
        bboxes = getattr(self, "_bboxes", None)
        if not bboxes:
            bboxes = {}
            cols_arr = np.unique(pm)
            if want is not None:
                cols_arr = np.array([c for c in cols_arr.tolist() if cid(c) in want], dtype=np.int32)
            for c in cols_arr.tolist():
                ys, xs = np.nonzero(pm == c)
                if len(ys):
                    bboxes[int(c)] = (int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)

        def _components_in_bbox(arr, color_int, bb):
            y0, y1, x0, x1 = bb
            y0 = max(0, y0)
            y1 = min(H, y1)
            x0 = max(0, x0)
            x1 = min(W, x1)
            if y1 <= y0 or x1 <= x0:
                return []
            sub = arr[y0:y1, x0:x1]
            lys, lxs = np.nonzero(sub == color_int)
            if len(lys) < 2:
                return []
            wraps_x = x0 == 0 and x1 == W
            pts = set(zip((lys + y0).tolist(), (lxs + x0).tolist(), strict=False))
            comps = []
            while pts:
                seed = next(iter(pts))
                stack = [seed]
                pts.remove(seed)
                comp = []
                while stack:
                    cy, cx = stack.pop()
                    comp.append((cy, cx))
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny = cy + dy
                        if not (0 <= ny < H):
                            continue
                        nx = (cx + dx) % W if wraps_x else cx + dx
                        if (ny, nx) in pts:
                            pts.remove((ny, nx))
                            stack.append((ny, nx))
                comps.append(comp)
            comps.sort(key=len, reverse=True)
            return comps

        base_bboxes = getattr(self, "_base_bboxes", None) or bboxes
        newly_fragmented = []
        landlocked_stray = []
        coastal_archipelago = []

        for c, bb in list(bboxes.items()):
            pid = cid(c)
            if want is not None and pid not in want:
                continue
            if self._kind(pid) != "land" or pid not in self.pstate:
                continue
            comps = _components_in_bbox(pm, c, bb)
            if len(comps) <= 1:
                continue
            base_bb = base_bboxes.get(c, bb)
            base_comps = _components_in_bbox(base_pm, c, base_bb) if base_pm is not pm else comps
            is_new = len(comps) > max(1, len(base_comps))
            my_state = self.pstate.get(pid)
            my_owner = self.powner.get(pid)
            extra = comps[1:]
            has_landlocked_repair = False
            all_touch_water = True
            for comp in extra:
                touches_water = False
                same_nb = False
                for cy, cx in comp:
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny, nx = cy + dy, (cx + dx) % W
                        if not (0 <= ny < H):
                            continue
                        v = int(pm[ny, nx])
                        if v == c:
                            continue
                        nb = cid(v)
                        nb_kind = self._kind(nb)
                        if nb_kind in ("sea", "lake"):
                            touches_water = True
                        elif nb_kind == "land" and self.pstate.get(nb) == my_state and self.powner.get(nb) == my_owner:
                            same_nb = True
                if not touches_water:
                    all_touch_water = False
                    if same_nb:
                        has_landlocked_repair = True
            rec = {
                "province": pid,
                "state": my_state,
                "state_name": self.p.state_name(my_state),
                "owner": my_owner or "",
                "pieces": len(comps),
                "extra_px": sum(len(x) for x in extra),
                "can_repair": has_landlocked_repair,
            }
            if is_new:
                newly_fragmented.append(rec)
            elif all_touch_water:
                rec["can_repair"] = False
                coastal_archipelago.append(rec)
            elif has_landlocked_repair:
                landlocked_stray.append(rec)
            else:
                rec["can_repair"] = False
                coastal_archipelago.append(rec)

        return {
            "newly_fragmented": newly_fragmented,
            "landlocked_stray": landlocked_stray,
            "coastal_archipelago": coastal_archipelago,
        }

    def _op_tidy_slivers(self, op):
        max_px = int(op.get("max_px") or 0)
        if not 1 <= max_px <= 200:
            raise EditError("Pick a size between 1 and 200 pixels.")
        found, kept = self.slivers(max_px, op.get("provinces") or None)
        if not found:
            raise EditError(
                f"No land province of {max_px} pixels or less can be merged into a neighbour of the same state and owner."
            )
        pm = self.pm()
        done = []
        for f in found:
            if f["into"] in {d["province"] for d in done}:
                continue  # its neighbour was merged away just now; the next tidy-up catches it
            ys, xs = self._where(f["province"])
            pm[ys, xs] = cint(f["into"])
            self._expand_bbox(cint(f["into"]), int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
            self._province_removed(f["province"], f["into"])
            done.append(f)
        self.note(
            f"Merged {len(done)} tiny province(s) of {max_px} px or less into a neighbour of the same state and owner: "
            + ", ".join(f"{d['province']} ({d['px']} px) into {d['into']}" for d in done[:10])
            + (f" and {len(done) - 10} more" if len(done) > 10 else "")
            + "."
        )
        left = [f"{n} {k}" for k, n in kept.items() if n]
        if left:
            self.note(
                "Left alone (islands, slivers on a border with another owner, and city/port/farm/mine/wood provinces): "
                + ", ".join(left)
                + "."
            )


# ---------- what each edit is called, and its test card steps ----------


def describe_subdivide(p, op):
    ps = op.get("provinces", [])
    return f"Cut {ps[0] if len(ps) == 1 else f'{len(ps)} provinces'} into pieces of about {op.get('size')} px"


def card_subdivide(c, op):
    ps = op.get("provinces", [])
    for key in c.prov_state(ps):
        c.add(
            f"Find {c.where(key)}: the {len(ps)} cut province(s) should now be many smaller provinces "
            f"(about {op.get('size')} pixels across each) with clean borders, no stray dots. Hover a few: "
            "each should belong to the same state and owner as before."
        )


def describe_tidy_slivers(p, op):
    ps = op.get("provinces") or []
    return f"Tidy up provinces of {op.get('max_px')} px or less" + (
        f" among {len(ps)} selected" if ps else " (whole map)"
    )


def card_tidy_slivers(c, op):
    merged = [n for n in c.notes if "merged" in n.lower() or "into" in n.lower()]
    c.add(
        "Tiny provinces were merged into a neighbour"
        + (f" ({'; '.join(merged[:3])})" if merged else "")
        + ". Find one of them: there should be no tiny province left there, and no stray dots on the border."
    )


EDITS = [
    Edit("subdivide", apply=SubdivideOps._op_subdivide, describe=describe_subdivide, card=card_subdivide),
    Edit(
        "tidy_slivers",
        apply=SliverOps._op_tidy_slivers,
        describe=describe_tidy_slivers,
        card=card_tidy_slivers,
    ),
]


def _slivers_route(r):
    raw = r.body.get("max_px")
    try:
        max_px = 6 if raw is None or raw == "" else int(raw)
    except (TypeError, ValueError) as e:
        raise EditError("max_px must be a whole number.") from e
    found, kept = r.ws.slivers(max_px, r.body.get("provinces") or None)
    return {"found": found, "kept": kept}


def _hygiene_route(r):
    return r.ws.hygiene(r.body.get("provinces") or None)


ROUTES = [
    Route(
        "/api/slivers",
        _slivers_route,
        method="POST",
        workspace=True,
        no_project=(400, {"error": "No mod open."}),
    ),
    Route(
        "/api/hygiene",
        _hygiene_route,
        method="POST",
        workspace=True,
        no_project=(400, {"error": "No mod open."}),
    ),
]
