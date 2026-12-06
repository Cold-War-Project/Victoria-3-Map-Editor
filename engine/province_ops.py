"""Province edits: split a province along a line, paint (a new province, or move a border), merge.

The province map is map_data/provinces.png: every province is one colour (x76EF4E = RGB 76 EF 4E).
Changing it means changing every file that names a province:

  map_data/state_regions     provinces, impassable, prime_land, and the city/port/farm/mine/wood locators
  common/history/states      owned_provinces of each country's part of a state
  map_data/province_terrains.txt   one terrain per province
  map_data/default.map       sea_starts and lakes lists
  map_data/adjacencies.csv   From and To of straits and canals (decided by where their end points are)
  common/travel_network/naval_network.txt   the province of each sea route node
  common/strategic_regions   capital_province
  common/strait_definitions  land and sea end points

Script that names a province (p:x123456 in events, decisions, ...) is only listed, to check by hand.

A new province gets an unused colour and starts as a copy of the one it was cut from: same state,
same owner, same terrain, same lists. Use Move and Give afterwards. A province painted or merged away
is replaced by the one that took it over, wherever it was named.

Ops (see edits.py):
  {"op": "split_line", "provinces": [...], "a": [x, y], "b": [x, y], "new_side": "smaller|north|south|east|west"}
  {"op": "paint", "target": "x123456" | "new", "inside": "x123456", "points": [[x, y], ...], "radius": 3}
  {"op": "merge_provinces", "from": [...], "into": "x123456"}
Coordinates are provinces.png pixels, y counted from the top.
"""

import io
import os
import re

import numpy as np
from PIL import Image

from . import pdx
from . import textedit as te
from .errors import EditError
from .paths import norm
from .pdx import cid, cint, prov_id  # noqa: F401 - cid, cint kept as province_ops.cid/cint
from .registry import Edit

PNG_REL = os.path.join("map_data", "provinces.png")
TERRAIN_REL = os.path.join("map_data", "province_terrains.txt")
DEFAULT_REL = os.path.join("map_data", "default.map")
ADJ_REL = os.path.join("map_data", "adjacencies.csv")
NAVAL_REL = os.path.join("common", "travel_network", "naval_network.txt")
REGION_LISTS = ("impassable", "prime_land")


class ProvinceOps:
    # ---------- the picture ----------

    def _pm_base(self):
        """The province map as it is on disk: int32 colours, [y, x]. Kept between replays (it's big)."""
        if getattr(self, "_pm_base_arr", None) is None:
            path = self.p.file(PNG_REL)
            if not path:
                raise EditError("The mod and the game have no map_data/provinces.png.")
            a = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
            self._pm_base_arr = (
                (a[..., 0].astype(np.int32) << 16) | (a[..., 1].astype(np.int32) << 8) | a[..., 2]
            )
        return self._pm_base_arr

    def pm(self):
        """The province map with this replay's edits (made on first use)."""
        if getattr(self, "pmap", None) is None:
            self.pmap = self._pm_base().copy()
            self._colours = None
        return self.pmap

    def pmap_changed(self):
        return getattr(self, "pmap", None) is not None and not np.array_equal(self.pmap, self._pm_base())

    def png_bytes(self, fast=False):
        """The edited provinces.png (RGB, like the game's)."""
        a = self.pm()
        rgb = np.dstack(((a >> 16) & 255, (a >> 8) & 255, a & 255)).astype(np.uint8)
        buf = io.BytesIO()
        Image.fromarray(rgb, "RGB").save(buf, "PNG", compress_level=1 if fast else 6)
        return buf.getvalue()

    def _new_colour(self, op=None, slot="0"):
        """An unused colour for a new province. The op keeps it (op["_new"]), so replaying the edits
        (after every edit, undo or redo) gives the province the same id again."""
        if self._colours is None:
            self._colours = set(np.unique(self.pm()).tolist())
        kept = op.setdefault("_new", {}) if op is not None else {}
        if slot in kept:
            c = cint(kept[slot])
            if c in self._colours and c not in getattr(self, "_mine", set()):
                raise EditError(
                    f"The new province {kept[slot]} clashes with a province that exists now. Undo this edit and do it again."
                )
        else:
            rng = np.random.default_rng()
            while True:
                c = int(rng.integers(0x101010, 0xF0F0F0))
                # keep clear of pure black/white and of anything already used (also by text files)
                if c not in self._colours and cid(c) not in self.pstate and cid(c) not in self.p.terrain:
                    break
            kept[slot] = cid(c)
        self._colours.add(c)
        return c

    def _kind(self, pid):
        pid = prov_id(pid)
        return "sea" if pid in self.p.seas else "lake" if pid in self.p.lakes else "land"

    def _where(self, pid):
        c = cint(pid)
        ys, xs = np.nonzero(self.pm() == c)
        if not len(ys):
            raise EditError(f"Province {prov_id(pid)} isn't on the map.")
        return ys, xs

    # ---------- ops ----------

    def _op_split_line(self, op):
        (ax, ay), (bx, by) = op["a"], op["b"]
        if (ax, ay) == (bx, by):
            raise EditError("The line needs two different points.")
        side_pref = op.get("new_side", "smaller")
        far = {"north": (0, -1e7), "south": (0, 1e7), "west": (-1e7, 0), "east": (1e7, 0)}
        made, missed = [], []
        for pid in op.get("provinces") or []:
            pid = prov_id(pid)
            ys, xs = self._where(pid)
            cross = (bx - ax) * (ys - ay) - (by - ay) * (xs - ax)
            pos = cross > 0
            n1 = int(pos.sum())
            if n1 == 0 or n1 == len(pos):
                missed.append(pid)
                continue
            if side_pref in far:
                fx, fy = far[side_pref]
                newmask = pos if (bx - ax) * (ay + fy - ay) - (by - ay) * (ax + fx - ax) > 0 else ~pos
            else:
                newmask = pos if n1 <= len(pos) - n1 else ~pos
            new = cid(self._new_colour(op, pid))
            self.pm()[ys[newmask], xs[newmask]] = cint(new)
            self._province_added(new, pid)
            made.append(f"{new} ({int(newmask.sum())} px, from {pid})")
        if not made:
            raise EditError(
                "The line doesn't cut right through any of those provinces. Draw it from one side of a province to the other."
            )
        self.note(
            "New province(s): " + ", ".join(made) + ". Each starts in the same state, with the same owner "
            "and terrain as the one it was cut from."
        )
        if missed:
            self.note(f"Not cut (the line only touches them): {', '.join(missed)}.")

    def _stroke_mask(self, points, r):
        """(y0, x0, mask) of the pixels the brush covered."""
        pts = np.array(points, dtype=float)
        H, W = self.pm().shape
        x0, y0 = int(max(0, pts[:, 0].min() - r - 1)), int(max(0, pts[:, 1].min() - r - 1))
        x1, y1 = int(min(W, pts[:, 0].max() + r + 2)), int(min(H, pts[:, 1].max() + r + 2))
        yy, xx = np.mgrid[y0:y1, x0:x1]
        mask = np.zeros(yy.shape, bool)
        samples = [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            n = int(max(abs(b - a))) + 1
            for t in np.linspace(0, 1, n + 1)[1:]:
                samples.append(a + (b - a) * t)
        for sx, sy in samples:
            mask |= (xx - sx) ** 2 + (yy - sy) ** 2 <= r * r
        return y0, x0, mask

    def _op_paint(self, op):
        r = max(0.5, float(op.get("radius", 2)))
        if not op.get("points"):
            raise EditError("Nothing was painted.")
        y0, x0, mask = self._stroke_mask(op["points"], r)
        pm = self.pm()
        region = pm[y0 : y0 + mask.shape[0], x0 : x0 + mask.shape[1]]
        if op.get("target") == "new":
            src = prov_id(op.get("inside") or "")
            m = mask & (region == cint(src))
            n = int(m.sum())
            if not n:
                raise EditError(
                    f"The brush didn't touch {src}. A new province is painted inside one province."
                )
            if n == int((pm == cint(src)).sum()):
                raise EditError(f"That would paint over all of {src}. Leave some of it.")
            new = cid(self._new_colour(op))
            region[m] = cint(new)
            self._province_added(new, src)
            self.note(
                f"New province {new} painted inside {src} ({n} px), in the same state, with the same owner and terrain."
            )
            return
        tgt = prov_id(op["target"])
        kind = self._kind(tgt)
        if op.get("border"):
            return self._paint_border(op, tgt, kind, y0, x0, mask, region)
        under = set(np.unique(region[mask]).tolist()) - {cint(tgt)}
        took, skipped = [], []
        for c in under:
            v = cid(c)
            if self._kind(v) != kind:
                skipped.append(v)
                continue
            m = mask & (region == c)
            region[m] = cint(tgt)
            took.append(f"{v} ({int(m.sum())} px)")
        if not took:
            raise EditError(
                f"The brush only touched {tgt} itself"
                + (" or other kinds of province (sea, lake, land don't mix)." if skipped else ".")
            )
        self.note(
            f"{tgt} grew into: "
            + ", ".join(took)
            + "."
            + (f" Left alone (not {kind}): {', '.join(skipped)}." if skipped else "")
        )
        for c in under:
            v = cid(c)
            if v not in skipped and not (pm == c).any():
                self._province_removed(v, tgt)

    def _paint_border(self, op, tgt, kind, y0, x0, mask, region):
        """Border brush (owner's picks 2026-12-05: borders only). The stroke takes land only from the neighbour it
        starts on (or, starting inside the painted province, the first one it enters); the neighbour always keeps
        at least a tenth of its pixels, so no province is made or removed; land that changes state or owner is
        noted; a province left in more pieces than before is listed by the checker (piece_problems)."""
        pm = self.pm()
        H, W = pm.shape
        ct = cint(tgt)
        frm = None
        for x, y in op["points"]:
            xi, yi = int(x), int(y)
            if 0 <= xi < W and 0 <= yi < H and int(pm[yi, xi]) != ct:
                frm = cid(int(pm[yi, xi]))
                break
        if not frm:
            raise EditError(
                f"The stroke stayed inside {tgt}. Start it on the neighbour to take land from, or drag from {tgt} into it."
            )
        if self._kind(frm) != kind:
            raise EditError(
                f"The stroke starts on {frm}, which is {self._kind(frm)}; {tgt} is {kind}. Land only takes land, sea only sea."
            )
        cf = cint(frm)
        m = mask & (region == cf)
        n = int(m.sum())
        size = int((pm == cf).sum())
        keep = max(4, size // 10)
        kept = 0
        if size - n < keep:
            # leave the neighbour its pixels farthest from the painted province
            ys, xs = np.nonzero(m)
            ty, tx = np.nonzero(region == ct)
            if len(ty):
                d = (ys[:, None] - ty[None, :: max(1, len(ty) // 400)]) ** 2 + (
                    xs[:, None] - tx[None, :: max(1, len(tx) // 400)]
                ) ** 2
                far = np.argsort(-d.min(axis=1))
            else:
                far = np.arange(len(ys))
            kept = min(len(ys), keep - (size - n))
            back = far[:kept]
            m[ys[back], xs[back]] = False
            n = int(m.sum())
        if not n:
            raise EditError(
                f"{frm} is already as small as the border brush allows ({size} px). Use Merge provinces to remove it."
            )
        region[m] = ct
        self.note(
            f"{tgt} took {n} px from {frm}"
            + (
                f" ({frm} keeps its last {size - n} px: the border brush never removes a province)"
                if kept
                else ""
            )
            + "."
        )
        st_t, st_f = self.pstate.get(tgt), self.pstate.get(frm)
        if kind == "land" and st_t != st_f:
            self.note(
                f"That land moved from {self.p.state_name(st_f) if st_f else 'no state'} to {self.p.state_name(st_t) if st_t else 'no state'}. "
                "Pops, buildings and resources stay with their states: check the numbers if the piece was big."
            )
        ow_t, ow_f = self.powner.get(tgt), self.powner.get(frm)
        if kind == "land" and ow_t != ow_f:
            self.note(f"That land now belongs to {ow_t or 'no one'} (it was {ow_f or 'no one'}'s).")
        self._painted = getattr(self, "_painted", set()) | {tgt, frm}

    def _pieces(self, arr, c):
        """Number of separate pieces (4-connected) of colour c in arr, and their pixel lists, biggest first."""
        ys, xs = np.nonzero(arr == c)
        if not len(ys):
            return []
        y0, x0 = ys.min(), xs.min()
        sub = np.zeros((ys.max() - y0 + 3, xs.max() - x0 + 3), bool)
        sub[ys - y0 + 1, xs - x0 + 1] = True
        lab = np.zeros(sub.shape, np.int32)
        out = []
        for sy, sx in zip(ys - y0 + 1, xs - x0 + 1):
            if lab[sy, sx]:
                continue
            k = len(out) + 1
            stack, px = [(sy, sx)], []
            lab[sy, sx] = k
            while stack:
                y, x = stack.pop()
                px.append((y + y0 - 1, x + x0 - 1))
                for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    if sub[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = k
                        stack.append((ny, nx))
            out.append(px)
        out.sort(key=len, reverse=True)
        return out

    def piece_problems(self):
        """Provinces the border brush left in more separate pieces than they had before (for the checker)."""
        out = []
        for pid in sorted(getattr(self, "_painted", set())):
            c = cint(pid)
            now = self._pieces(self.pm(), c)
            before = self._pieces(self._pm_base(), c)
            if len(now) > max(1, len(before)):
                stray = sum(len(x) for x in now[1:])
                st = self.pstate.get(pid)
                out.append(
                    {
                        "severity": "warning",
                        "state": st,
                        "provinces": [pid],
                        "what": f"Province {pid} is now in {len(now)} separate pieces (it had {max(1, len(before))}); "
                        f"{stray} px are cut off from the rest.",
                        "fix": "Paint the cut-off bits back, or let the editor give each stray piece to the province around it.",
                        "button": {
                            "label": "Fix it",
                            "group": "pieces",
                            "group_label": "provinces in pieces",
                            "item": {"fix": "pieces", "province": pid},
                        },
                    }
                )
        return out

    def _op_merge_provinces(self, op):
        into = prov_id(op["into"])
        self._where(into)
        kind = self._kind(into)
        pm = self.pm()
        done = []
        for f in op.get("from") or []:
            f = prov_id(f)
            if f == into:
                continue
            if self._kind(f) != kind:
                raise EditError(f"{f} is {self._kind(f)} and {into} is {kind}: they can't be merged.")
            ys, xs = self._where(f)
            pm[ys, xs] = cint(into)
            self._province_removed(f, into)
            done.append(f)
        if not done:
            raise EditError("Pick provinces to merge into another one.")
        self.note(f"Merged into {into}: {', '.join(done)}.")

    # ---------- keeping the files in step ----------

    def _file(self, rel):
        path = self.p.file(rel)
        return path

    def _province_added(self, new, src):
        key = self.pstate.get(src)
        if key:
            self.region_add(key, [new])
            self.pstate[new] = key
            for name in REGION_LISTS:
                self._region_named_list(key, name, lambda ids: ids + [new] if src in ids else ids)
            owner = self.powner.get(src)
            if owner:
                self.history_add(key, owner, [new])
                self.powner[new] = owner
        path = self._file(TERRAIN_REL)
        if path:
            t = self.text(path)
            m = re.search(r'^[ \t]*"?' + src + r'"?\s*=\s*("?\w+"?)[^\n]*\n?', t, re.M | re.I)
            if m:
                line = f"{new}={m.group(1)}\n"
                t = te.replace(t, m.end(), m.end(), line if t[m.end() - 1 : m.end()] == "\n" else "\n" + line)
                self.put(path, t)
            else:
                self.note(f"{src} has no terrain in province_terrains.txt, so {new} has none either.")
        path = self._file(DEFAULT_REL)
        if path:
            t = self.text(path)
            t2 = re.sub(
                r'(?<![\w"])("?)' + src + r'\1(?![\w"])',
                lambda m: f"{m.group(0)} {m.group(1)}{new}{m.group(1)}",
                t,
                flags=re.I,
            )
            if t2 != t:
                self.put(path, t2)
                (self.p.seas if src in self.p.seas else self.p.lakes).add(new)
        self._repoint_by_place(src, new)

    def _province_removed(self, old, into):
        key = self.pstate.pop(old, None)
        owner = self.powner.pop(old, None)
        if key:
            self.region_remove(key, [old])
            for name in REGION_LISTS:
                self._region_named_list(key, name, lambda ids: [x for x in ids if x != old])
            same = self.pstate.get(into) == key
            for kind, pv in list(self.locators.get(key, {}).items()):
                if pv == old:
                    left = sorted(x for x, s in self.pstate.items() if s == key)
                    to = into if same else (left[0] if left else None)
                    if to:
                        self._op_locator({"state": key, "kind": kind, "province": to})
                        self.note(f"{key}'s {kind} locator was {old}; it is now {to}.")
                    else:
                        self.note(
                            f"{key} has no provinces left, so its {kind} locator {old} points nowhere. Merge or remove the state."
                        )
            if owner:
                if self.history_remove(key, owner, [old]):
                    self.note(f"{owner} owns no part of {key} any more (its create_state there was removed).")
            if not any(s == key for s in self.pstate.values()):
                self.note(f"{key} has no provinces left: merge it into another state or remove it.")
        path = self._file(TERRAIN_REL)
        if path:
            t = self.text(path)
            t2 = re.sub(r'^[ \t]*"?' + old + r'"?\s*=[^\n]*\n?', "", t, flags=re.M | re.I)
            if t2 != t:
                self.put(path, t2)
        path = self._file(DEFAULT_REL)
        if path:
            t = self.text(path)
            t2 = re.sub(r'[ \t]*(?<![\w"])"?' + old + r'"?(?![\w"])', "", t, flags=re.I)
            if t2 != t:
                self.put(path, t2)
        self.p.seas.discard(old)
        self.p.lakes.discard(old)
        self._rename_province(old, into)

    def _region_named_list(self, key, name, change):
        """Change a province list (impassable, prime_land) in a state's block, if it has one."""
        path = self.region_path[key]
        t = self.text(path)
        b = self.region_block(t, key)
        pv = te.child(t, *te.inner(b), name)
        if not pv:
            return
        body = t[pv["open"] + 1 : pv["close"]]
        ids = [prov_id(x) for x in re.findall(r"x?[0-9A-Fa-f]{6}", body)]
        new = change(list(ids))
        if new == ids:
            return
        if not new:
            s, e = te.whole_lines(t, pv)
            self.put(path, t[:s] + t[e:])
            return
        q = '"' if '"' in body else ""
        self.put(
            path, te.replace(t, pv["open"] + 1, pv["close"], " " + " ".join(f"{q}{x}{q}" for x in new) + " ")
        )

    def _repoint_by_place(self, src, new):
        """After a split: straits and sea nodes of src whose point now lies on new belong to new."""
        pm = self.pm()
        H, W = pm.shape
        on_new = lambda x, y: 0 <= y < H and pm[int(y), int(x) % W] == cint(new)
        path = self._file(ADJ_REL)
        if path:
            t = self.text(path)
            out, changed = [], 0
            for line in t.split("\n"):
                c = line.split(";")
                if len(c) >= 8 and not line.startswith("#"):
                    try:
                        sx, sy, ex, ey = (float(c[4]), float(c[5]), float(c[6]), float(c[7]))
                    except ValueError:
                        sx = -1
                    if sx >= 0:
                        if prov_id(c[0]) == src and on_new(sx, H - sy):
                            c[0] = new
                            changed += 1
                        if prov_id(c[1]) == src and ex >= 0 and on_new(ex, H - ey):
                            c[1] = new
                            changed += 1
                        line = ";".join(c)
                out.append(line)
            if changed:
                self.put(path, "\n".join(out))
                self.note(f"{changed} strait end(s) in adjacencies.csv now on {new}.")
        path = self._file(NAVAL_REL)
        if path and (self._kind(src) != "land" or src in self._naval_ports()):
            t = self.text(path)
            n = [0]

            def fix(m):
                if on_new(float(m.group(2)), H - float(m.group(3))):
                    n[0] += 1
                    return m.group(0).replace(m.group(1), new, 1)
                return m.group(0)

            t2 = re.sub(r"province=(" + src + r")\s+x=(-?[\d.]+)\s+y=(-?[\d.]+)", fix, t, flags=re.I)
            if n[0]:
                self.put(path, t2)
                self.note(f"{n[0]} sea route node(s) now in {new}.")

    def _naval_ports(self):
        if getattr(self, "_ports_cache", None) is None:
            path = self._file(NAVAL_REL)
            t = pdx.read_text(path) if path else ""
            self._ports_cache = {prov_id(m) for m in re.findall(r"province=(\w+)", t)}
        return self._ports_cache

    def _rename_province(self, old, into):
        """old is gone: every file that names it names into instead (script is only listed)."""
        swaps = 0
        rx = re.compile(r'(?<![\w:])("?)' + old + r"\1(?![\w])", re.I)
        targets = [self._file(ADJ_REL)]
        if old in self._naval_ports():
            targets.append(self._file(NAVAL_REL))
        targets += self.p.folder_files("common/strategic_regions") + self.p.folder_files(
            "common/strait_definitions"
        )
        for path in [x for x in targets if x]:
            t = self.text(path) if self._known(path) or old.lower() in pdx.read_text(path).lower() else None
            if t is None:
                continue
            t2, n = rx.subn(lambda m: f"{m.group(1)}{into}{m.group(1)}", t)
            if n:
                self.put(path, t2)
                swaps += n
        if swaps:
            self.note(
                f"{old} was named {swaps} time(s) in straits, sea routes or strategic regions: now {into}."
            )
        refs = self._script_refs().get(old, [])
        if refs:
            self.note(
                f"Script still names p:{old} (check by hand, it may need p:{into}): "
                + ", ".join(refs[:6])
                + (f" and {len(refs) - 6} more" if len(refs) > 6 else "")
                + "."
            )

    def _known(self, path):
        return norm(self.mod_twin(path)) in self.files

    def _script_refs(self):
        """{province: [file:line]} for p:x123456 in the mod's and game's script (read once)."""
        if getattr(self, "_pref_cache", None) is None:
            out = {}
            for folder in ("common", "events"):
                for base in [self.p.game] + ([self.p.mod] if self.p.mod else []):
                    root = os.path.join(base, folder)
                    for d, _, fs in os.walk(root):
                        for f in fs:
                            if not f.endswith(".txt"):
                                continue
                            path = os.path.join(d, f)
                            try:
                                t = pdx.read_text(path)
                            except OSError:
                                continue
                            if "p:x" not in t and "p:X" not in t:
                                continue
                            for m in re.finditer(r"p:(x[0-9A-Fa-f]{6})", t):
                                line = t.count("\n", 0, m.start()) + 1
                                out.setdefault(prov_id(m.group(1)), []).append(
                                    f"{os.path.relpath(path, base).replace(os.sep, '/')}:{line}"
                                )
            self._pref_cache = out
        return self._pref_cache


# ---------- what each edit is called, and its test card steps ----------


def describe_merge_provinces(p, op):
    fs = op.get("from", [])
    return f"Merge {fs[0] if len(fs) == 1 else f'{len(fs)} provinces'} into {op.get('into')}"


def card_merge_provinces(c, op):
    c.add(f"Find province {op.get('into')}: the merged provinces should now be one, with no border inside.")


def describe_paint(p, op):
    if op.get("target") == "new":
        return f"Paint a new province inside {op.get('inside')}"
    if op.get("border"):
        return f"Move the border of {op.get('target')} (border brush)"
    return f"Paint {op.get('target')} over its neighbours"


def card_paint(c, op):
    if op.get("border"):
        frm = next(
            (m.group(1) for n in c.notes for m in [re.search(r"took \d+ px from (x\w{6})", n)] if m),
            "its neighbour",
        )
        key = c.ws.pstate.get(op.get("target")) if hasattr(c.ws, "pstate") else None
        where = f" in {c.where(key)}" if key else ""
        c.add(
            f"Find province {op.get('target')}{where}. Its border with {frm} should follow the painted shape, "
            "with no stray dots, and both provinces should still be there."
        )
        if not getattr(c, "_nodes_step", False):
            c._nodes_step = True
            c.add(
                "The border brush changes only map_data/provinces.png; map_data/nodes.dat (the game's terrain "
                "data) is not changed, because the game accepts changed provinces without it (tested with new "
                "provinces on 2026-12-05). If the game crashes while loading, or the map shows odd blocky shapes "
                "near the painted border, close it and tell Claude: Claude will check error.log for map_data and "
                "province lines."
            )
        return
    c.add(
        f"Find province {op.get('target') if op.get('target') != 'new' else 'the new one inside ' + str(op.get('inside'))}: its border should follow the painted shape."
    )


def describe_split_line(p, op):
    ps = op.get("provinces", [])
    what = ps[0] if len(ps) == 1 else f"{len(ps)} provinces"
    return f"Cut {what} along a line into new provinces"


def card_split_line(c, op):
    for key in c.prov_state(op.get("provinces", [])):
        c.add(
            f"Find {c.where(key)}: the cut province(s) should show as new provinces with clean borders, no stray dots."
        )


EDITS = [
    Edit(
        "merge_provinces",
        apply=ProvinceOps._op_merge_provinces,
        describe=describe_merge_provinces,
        card=card_merge_provinces,
    ),
    Edit("paint", apply=ProvinceOps._op_paint, describe=describe_paint, card=card_paint),
    Edit("split_line", apply=ProvinceOps._op_split_line, describe=describe_split_line, card=card_split_line),
]
