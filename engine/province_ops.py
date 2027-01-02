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

import base64
import hashlib
import io
import json
import os
import re
import stat
import threading

import numpy as np
from PIL import Image

from . import settings
from . import textedit as te
from .coords import game_z, node_row, picture_row
from .errors import EditError
from .paths import norm
from .pdx import cid, cint, prov_id  # noqa: F401 - cid, cint kept as province_ops.cid/cint
from .registry import Edit, Route

PNG_REL = os.path.join("map_data", "provinces.png")
TERRAIN_REL = os.path.join("map_data", "province_terrains.txt")
DEFAULT_REL = os.path.join("map_data", "default.map")
ADJ_REL = os.path.join("map_data", "adjacencies.csv")
NAVAL_REL = os.path.join("common", "travel_network", "naval_network.txt")
REGION_LISTS = ("impassable", "prime_land")
SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_IMPORT_BYTES = 32 * 1024 * 1024
MAX_IMPORT_DIM = 20000
MAX_IMPORT_PIXELS = 128_000_000
MAX_IMPORT_CACHE_FILES = 20
MAX_IMPORT_CACHE_BYTES = 200 * 1024 * 1024
_PILLOW_LIMIT_LOCK = threading.Lock()


def _import_cache_dir():
    return os.path.join(settings.CACHE, "imports")


def _pack_rgb(rgb):
    return (
        (rgb[..., 0].astype(np.int32) << 16)
        | (rgb[..., 1].astype(np.int32) << 8)
        | rgb[..., 2].astype(np.int32)
    )


def _read_local_png(p_str):
    """Safely read a regular local PNG file with strict size and magic-header checks."""
    p_str = str(p_str or "").strip().strip('"')
    if not p_str:
        raise EditError("Paste a local path to a .png file first.")
    try:
        st = os.stat(p_str)
    except OSError as e:
        raise EditError(f"Could not access {p_str}: {e}") from e
    if not stat.S_ISREG(st.st_mode):
        raise EditError(f"Not a regular file: {p_str}")
    if st.st_size < 24:
        raise EditError("That file is empty or too small to be a PNG image.")
    if st.st_size > MAX_IMPORT_BYTES:
        raise EditError(
            f"That PNG file is too large ({st.st_size / (1024 * 1024):.1f} MB; max {MAX_IMPORT_BYTES // (1024 * 1024)} MB)."
        )
    try:
        with open(p_str, "rb") as f:
            head = f.read(8)
            if head != PNG_SIG:
                raise EditError("That file is not a valid PNG image (missing PNG header).")
            rest = f.read(MAX_IMPORT_BYTES - 7)
    except OSError as e:
        raise EditError(f"Could not read {p_str}: {e}") from e
    raw = head + rest
    if len(raw) > MAX_IMPORT_BYTES:
        raise EditError(f"That PNG file exceeds the {MAX_IMPORT_BYTES // (1024 * 1024)} MB limit.")
    return raw, os.path.basename(p_str)


def _decode_png_bytes(raw):
    """Validate PNG header, format, dimensions, and pixel budget BEFORE decoding pixels."""
    if not raw or len(raw) < 24:
        raise EditError("That file is empty or too small to be a PNG image.")
    if len(raw) > MAX_IMPORT_BYTES:
        raise EditError(f"That PNG exceeds the {MAX_IMPORT_BYTES // (1024 * 1024)} MB size limit.")
    if raw[:8] != PNG_SIG:
        raise EditError("Only PNG files are supported (missing PNG signature).")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            if img.format != "PNG":
                raise EditError(f"Only PNG files are supported (got {img.format or 'unknown'}).")
            w, h = img.size
            if w < 1 or h < 1 or w > MAX_IMPORT_DIM or h > MAX_IMPORT_DIM:
                raise EditError(
                    f"Image size {w}x{h} is outside the supported range (1..{MAX_IMPORT_DIM})."
                )
            if w * h > MAX_IMPORT_PIXELS:
                raise EditError(
                    f"Image has {w * h:,} pixels ({w}x{h}), exceeding the {MAX_IMPORT_PIXELS:,} pixel safety limit."
                )
            with _PILLOW_LIMIT_LOCK:
                old_limit = Image.MAX_IMAGE_PIXELS
                try:
                    Image.MAX_IMAGE_PIXELS = MAX_IMPORT_PIXELS + 1
                    img.load()
                    has_alpha = False
                    if img.mode in ("RGBA", "LA", "PA"):
                        alpha = np.asarray(img.convert("RGBA"))[..., 3]
                        has_alpha = bool((alpha < 255).any())
                    elif img.mode == "P" and "transparency" in img.info:
                        alpha = np.asarray(img.convert("RGBA"))[..., 3]
                        has_alpha = bool((alpha < 255).any())
                    rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
                finally:
                    Image.MAX_IMAGE_PIXELS = old_limit
    except EditError:
        raise
    except Exception as e:
        raise EditError(f"Could not read that image as a PNG: {e}") from e
    return _pack_rgb(rgb), has_alpha, w, h


def _referenced_import_sha1s(extra_keep=()):
    """Collect import_sha1 fingerprints referenced by unsaved edit files (never evicted)."""
    keep = {s for s in extra_keep if SHA1_RE.fullmatch(s or "")}
    unsaved_dir = settings.UNSAVED
    if os.path.isdir(unsaved_dir):
        for fn in os.listdir(unsaved_dir):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(unsaved_dir, fn), encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            for lst_k in ("ops", "redo"):
                for op in data.get(lst_k) or []:
                    if isinstance(op, dict) and op.get("op") == "import_provinces":
                        s = str(op.get("import_sha1") or "").lower()
                        if SHA1_RE.fullmatch(s):
                            keep.add(s)
    return keep


def _prune_import_cache(keep_sha1s=()):
    """Keep cache/imports bounded by count & bytes while never deleting referenced imports."""
    cdir = _import_cache_dir()
    if not os.path.isdir(cdir):
        return
    keep = _referenced_import_sha1s(keep_sha1s)
    entries = []
    total_bytes = 0
    for fn in os.listdir(cdir):
        if not fn.endswith(".png"):
            continue
        fp = os.path.join(cdir, fn)
        try:
            st = os.stat(fp)
        except OSError:
            continue
        sha1 = fn[:-4].lower()
        entries.append((st.st_mtime, st.st_size, sha1, fp))
        total_bytes += st.st_size
    if len(entries) <= MAX_IMPORT_CACHE_FILES and total_bytes <= MAX_IMPORT_CACHE_BYTES:
        return
    entries.sort(key=lambda t: t[0])  # oldest first
    count = len(entries)
    for _mt, sz, sha1, fp in entries:
        if count <= MAX_IMPORT_CACHE_FILES and total_bytes <= MAX_IMPORT_CACHE_BYTES:
            break
        if sha1 in keep:
            continue
        try:
            os.remove(fp)
            count -= 1
            total_bytes -= sz
        except OSError:
            pass


def _store_import_bytes(raw, keep_sha1s=()):
    """Validate and cache external PNG bytes by SHA-1 inside settings.CACHE/imports (never in the mod)."""
    arr, has_alpha, w, h = _decode_png_bytes(raw)
    sha1 = hashlib.sha1(raw).hexdigest()
    cdir = _import_cache_dir()
    os.makedirs(cdir, exist_ok=True)
    dst = os.path.join(cdir, f"{sha1}.png")
    if not os.path.isfile(dst):
        tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, dst)
        except Exception:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise
    else:
        try:
            os.utime(dst, None)
        except OSError:
            pass
    _prune_import_cache(keep_sha1s=tuple(keep_sha1s) + (sha1,))
    return sha1, arr, has_alpha, w, h


def _load_cached_import(sha1):
    if not SHA1_RE.fullmatch(sha1 or ""):
        raise EditError("Invalid import reference (expected a cached PNG fingerprint).")
    path = os.path.join(_import_cache_dir(), f"{sha1}.png")
    if not os.path.isfile(path):
        raise EditError(
            "The cached external provinces.png is no longer available. Pick the PNG file again to re-import."
        )
    try:
        os.utime(path, None)
    except OSError:
        pass
    raw, _ = _read_local_png(path)
    return _decode_png_bytes(raw)


def _clean_aa_pixels(arr, aa_colours):
    """Vectorized NumPy replacement of stray tiny anti-aliasing colours with the most common
    non-AA 4-neighbour colour (with east-west dateline wrap)."""
    if not aa_colours:
        return arr, 0, 0
    out = arr.copy()
    H, W = out.shape
    lut = np.zeros(1 << 24, dtype=bool)
    lut[np.asarray(sorted(aa_colours), dtype=np.int32)] = True
    bad = lut[out]
    ys, xs = np.nonzero(bad)
    if not len(ys):
        return out, 0, 0
    fixed = 0
    for _ in range(8):
        if not len(ys):
            break
        m = len(ys)
        vals = np.full((4, m), -1, dtype=np.int32)
        valid = np.zeros((4, m), dtype=bool)
        # 0: up
        ok_u = ys > 0
        if ok_u.any():
            yu = ys[ok_u] - 1
            xu = xs[ok_u]
            vu = ~bad[yu, xu]
            idx_u = np.nonzero(ok_u)[0][vu]
            vals[0, idx_u] = out[yu[vu], xu[vu]]
            valid[0, idx_u] = True
        # 1: down
        ok_d = ys + 1 < H
        if ok_d.any():
            yd = ys[ok_d] + 1
            xd = xs[ok_d]
            vd = ~bad[yd, xd]
            idx_d = np.nonzero(ok_d)[0][vd]
            vals[1, idx_d] = out[yd[vd], xd[vd]]
            valid[1, idx_d] = True
        # 2: left (dateline wrap)
        xl = (xs - 1) % W
        vl = ~bad[ys, xl]
        vals[2, vl] = out[ys[vl], xl[vl]]
        valid[2, vl] = True
        # 3: right (dateline wrap)
        xr = (xs + 1) % W
        vr = ~bad[ys, xr]
        vals[3, vr] = out[ys[vr], xr[vr]]
        valid[3, vr] = True

        any_ok = valid.any(axis=0)
        if not any_ok.any():
            break
        # Count occurrences of each of the 4 candidate values among valid neighbours
        counts = np.zeros((4, m), dtype=np.int8)
        for i in range(4):
            ci = vals[i]
            vi = valid[i]
            for j in range(4):
                counts[i] += (vi & valid[j] & (vals[j] == ci)).astype(np.int8)
        best_idx = np.argmax(counts, axis=0)
        chosen = vals[best_idx, np.arange(m)]

        out[ys[any_ok], xs[any_ok]] = chosen[any_ok]
        bad[ys[any_ok], xs[any_ok]] = False
        fixed += int(any_ok.sum())
        rem = ~any_ok
        ys, xs = ys[rem], xs[rem]
    return out, fixed, int(len(ys))


class ProvinceOps:
    # ---------- the picture ----------

    def _pm_base(self):
        """The province map as it is on disk: int32 colours, [y, x]. Kept between replays (it's big)."""
        if getattr(self, "_pm_base_arr", None) is None:
            self._record_disk_sha1(os.path.join(self.p.mod, PNG_REL))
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
            base_bb = getattr(self, "_base_bboxes", None)
            self._bboxes = {k: list(v) for k, v in base_bb.items()} if base_bb else {}
        return self.pmap

    def _bbox_of(self, c):
        """Conservative bounding box [y0, y1, x0, x1] guaranteed to contain all pixels of colour c, or None."""
        pm = self.pm()
        if getattr(self, "_bboxes", None) is None:
            self._bboxes = {}
        bb = self._bboxes.get(c)
        if bb is not None:
            return bb
        base_bb = getattr(self, "_base_bboxes", None)
        if base_bb is None:
            base_bb = self._base_bboxes = {}
        if c in base_bb and not self.pmap_changed():
            bb = list(base_bb[c])
            self._bboxes[c] = bb
            return bb
        ys, xs = np.nonzero(pm == c)
        if not len(ys):
            return None
        bb = [int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1]
        self._bboxes[c] = bb
        if not self.pmap_changed():
            base_bb[c] = list(bb)
        return bb

    def _mark_dirty(self, y0, y1, x0, x1):
        """Record a mutated [x0, y0, x1, y1] pixel rectangle for the current op's dirty-rect patch."""
        H, W = self.pm().shape
        x0 = max(0, min(W, int(x0)))
        x1 = max(0, min(W, int(x1)))
        y0 = max(0, min(H, int(y0)))
        y1 = max(0, min(H, int(y1)))
        if x1 > x0 and y1 > y0:
            cur = getattr(self, "_cur_op_dirty", None)
            if cur is not None:
                cur.append((x0, y0, x1, y1))

    def _set_new_bbox(self, c, y0, y1, x0, x1):
        """Record the exact bounding box of a brand-new province colour c."""
        if getattr(self, "_bboxes", None) is None:
            self._bboxes = {}
        self._bboxes[c] = [int(y0), int(y1), int(x0), int(x1)]
        self._mark_dirty(y0, y1, x0, x1)

    def _expand_bbox(self, c, y0, y1, x0, x1):
        """Expand an existing colour c's conservative bounding box to include [y0:y1, x0:x1]."""
        bb = self._bbox_of(c)
        if bb is None:
            self._bboxes[c] = [int(y0), int(y1), int(x0), int(x1)]
        else:
            if y0 < bb[0]:
                bb[0] = int(y0)
            if y1 > bb[1]:
                bb[1] = int(y1)
            if x0 < bb[2]:
                bb[2] = int(x0)
            if x1 > bb[3]:
                bb[3] = int(x1)
        self._mark_dirty(y0, y1, x0, x1)

    def _count_pixels(self, c):
        """Count pixels of colour c using its conservative bbox slice instead of scanning the full map."""
        bb = self._bbox_of(c)
        if bb is None:
            return 0
        y0, y1, x0, x1 = bb
        return int((self.pm()[y0:y1, x0:x1] == c).sum())

    def _has_pixels(self, c):
        bb = self._bbox_of(c)
        if bb is None:
            return False
        y0, y1, x0, x1 = bb
        return bool((self.pm()[y0:y1, x0:x1] == c).any())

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
        bb = self._bbox_of(c)
        if bb is None:
            raise EditError(f"Province {prov_id(pid)} isn't on the map.")
        y0, y1, x0, x1 = bb
        ys, xs = np.nonzero(self.pm()[y0:y1, x0:x1] == c)
        if not len(ys):
            raise EditError(f"Province {prov_id(pid)} isn't on the map.")
        return ys + y0, xs + x0

    # ---------- ops ----------

    def _op_split_line(self, op):
        (ax, ay), (bx, by) = op["a"], op["b"]
        if (ax, ay) == (bx, by):
            raise EditError("The line needs two different points.")
        side_pref = op.get("new_side", "smaller")
        far = {"north": (0, -1e7), "south": (0, 1e7), "west": (-1e7, 0), "east": (1e7, 0)}
        W = self.pm().shape[1]
        dx = float(bx) - float(ax)
        if W:
            if dx > W * 0.5:
                dx -= W
            elif dx < -W * 0.5:
                dx += W
        dy = float(by) - float(ay)
        made, missed = [], []
        for pid in op.get("provinces") or []:
            pid = prov_id(pid)
            if self._kind(pid) == "sea":
                raise EditError(
                    f"{pid} is a sea province. Victoria 3 requires exactly one province per sea state, "
                    "so sea provinces cannot be split."
                )
            ys, xs = self._where(pid)
            dxs = xs.astype(np.float64) - float(ax)
            if W:
                dxs = np.where(dxs > W * 0.5, dxs - W, np.where(dxs < -W * 0.5, dxs + W, dxs))
            dys = ys.astype(np.float64) - float(ay)
            cross = dx * dys - dy * dxs
            pos = cross > 0
            n1 = int(pos.sum())
            if n1 == 0 or n1 == len(pos):
                missed.append(pid)
                continue
            if side_pref in far:
                fx, fy = far[side_pref]
                ref_cross = dx * fy - dy * fx
                if abs(ref_cross) > 1e-6:
                    newmask = pos if ref_cross > 0 else ~pos
                else:
                    # Axis-aligned line parallel to requested cardinal direction: compare half centroids
                    if side_pref == "north":
                        newmask = pos if ys[pos].mean() < ys[~pos].mean() else ~pos
                    elif side_pref == "south":
                        newmask = pos if ys[pos].mean() > ys[~pos].mean() else ~pos
                    elif side_pref == "west":
                        newmask = pos if dxs[pos].mean() < dxs[~pos].mean() else ~pos
                    else:
                        newmask = pos if dxs[pos].mean() > dxs[~pos].mean() else ~pos
            else:
                newmask = pos if n1 <= len(pos) - n1 else ~pos
            new = cid(self._new_colour(op, pid))
            ny, nx = ys[newmask], xs[newmask]
            self.pm()[ny, nx] = cint(new)
            self._set_new_bbox(cint(new), int(ny.min()), int(ny.max()) + 1, int(nx.min()), int(nx.max()) + 1)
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

    def _stroke_samples(self, points, W):
        """Return (samples, wrapped) interpolated across the east-west dateline shortest-arc."""
        pts = np.array(points, dtype=float)
        wrapped = False
        samples = [(float(pts[0, 0]), float(pts[0, 1]))]
        half_w = W * 0.5
        for a, b in zip(pts[:-1], pts[1:], strict=False):
            ax, ay = float(a[0]), float(a[1])
            bx, by = float(b[0]), float(b[1])
            dx = bx - ax
            if W and abs(dx) > half_w:
                dx = dx - W if dx > half_w else dx + W
                wrapped = True
            dy = by - ay
            n = max(1, int(np.ceil(max(abs(dx), abs(dy)))))
            for k in range(1, n + 1):
                t = k / n
                sx = ax + dx * t
                if wrapped and W:
                    sx = sx % W
                samples.append((sx, ay + dy * t))
        return samples, wrapped

    def _stroke_mask(self, points, r):
        """(y0, x0, mask) of the pixels the brush covered.
        When r <= 0.5, paints a crisp 1x1 single-pixel stroke (gap-free, dateline-safe)."""
        pts = np.array(points, dtype=float)
        H, W = self.pm().shape
        samples, wrapped = self._stroke_samples(pts, W)
        pad = 1 if r <= 0.5 else r + 1
        if wrapped:
            x0, x1 = 0, W
        else:
            x0 = int(max(0, min(W, np.floor(pts[:, 0].min() - pad))))
            x1 = int(max(0, min(W, np.ceil(pts[:, 0].max() + pad + 1))))
        y0 = int(max(0, min(H, np.floor(pts[:, 1].min() - pad))))
        y1 = int(max(0, min(H, np.ceil(pts[:, 1].max() + pad + 1))))
        if y1 <= y0 or x1 <= x0:
            return y0, x0, np.zeros((0, 0), bool)
        if r <= 0.5:
            mask = np.zeros((y1 - y0, x1 - x0), bool)
            for sx, sy in samples:
                ix = int(round(sx))
                if wrapped and W:
                    ix %= W
                iy = int(round(sy))
                if x0 <= ix < x1 and y0 <= iy < y1:
                    mask[iy - y0, ix - x0] = True
            return y0, x0, mask
        yy, xx = np.mgrid[y0:y1, x0:x1]
        mask = np.zeros(yy.shape, bool)
        r2 = r * r
        half_w = W * 0.5
        for sx, sy in samples:
            dx = xx - sx
            if wrapped and W:
                dx = np.where(dx > half_w, dx - W, np.where(dx < -half_w, dx + W, dx))
            mask |= dx * dx + (yy - sy) ** 2 <= r2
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
            if self._kind(src) == "sea":
                raise EditError(
                    f"{src} is a sea province. Victoria 3 requires exactly one province per sea state, "
                    "so a new province cannot be painted inside a sea."
                )
            m = mask & (region == cint(src))
            n = int(m.sum())
            if not n:
                raise EditError(
                    f"The brush didn't touch {src}. A new province is painted inside one province."
                )
            if n == self._count_pixels(cint(src)):
                raise EditError(f"That would paint over all of {src}. Leave some of it.")
            new = cid(self._new_colour(op))
            region[m] = cint(new)
            self._set_new_bbox(cint(new), y0, y0 + mask.shape[0], x0, x0 + mask.shape[1])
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
        if took:
            self._expand_bbox(cint(tgt), y0, y0 + mask.shape[0], x0, x0 + mask.shape[1])
        self.note(
            f"{tgt} grew into: "
            + ", ".join(took)
            + "."
            + (f" Left alone (not {kind}): {', '.join(skipped)}." if skipped else "")
        )
        for c in under:
            v = cid(c)
            if v not in skipped and not self._has_pixels(c):
                self._province_removed(v, tgt)

    def _paint_border(self, op, tgt, kind, y0, x0, mask, region):
        """Border brush (borders only). The stroke takes land only from the neighbour it
        starts on (or, starting inside the painted province, the first one it enters); the neighbour always keeps
        at least a tenth of its pixels, so no province is made or removed; land that changes state or owner is
        noted; a province left in more pieces than before is listed by the checker (piece_problems)."""
        pm = self.pm()
        H, W = pm.shape
        ct = cint(tgt)
        frm = None
        samples, wrapped = self._stroke_samples(op["points"], W)
        for sx, sy in samples:
            xi = int(round(sx)) % W if wrapped and W else int(round(sx))
            yi = int(round(sy))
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
        size = self._count_pixels(cf)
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
        self._expand_bbox(ct, y0, y0 + mask.shape[0], x0, x0 + mask.shape[1])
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
        for sy, sx in zip(ys - y0 + 1, xs - x0 + 1, strict=False):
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
            self._expand_bbox(cint(into), int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
            old_sea_state = self.pstate.get(f) if kind == "sea" else None
            self._province_removed(f, into)
            if old_sea_state and not any(s == old_sea_state for s in self.pstate.values()):
                # Full sea-state cleanup: drop empty sea state block, strategic regions, loc, and naval spline hub
                if hasattr(self, "_drop_sea_state"):
                    self._drop_sea_state(old_sea_state)
                elif hasattr(self, "_drop_state_region_and_lists"):
                    self._drop_state_region_and_lists(old_sea_state)
            done.append(f)
        if not done:
            raise EditError("Pick provinces to merge into another one.")
        self.note(f"Merged into {into}: {', '.join(done)}.")

    # ---------- importing an external provinces.png ----------

    def _active_import_sha1s(self):
        out = []
        for lst in (getattr(self, "ops", ()), getattr(self, "redo", ())):
            for op in lst:
                if isinstance(op, dict) and op.get("op") == "import_provinces":
                    s = str(op.get("import_sha1") or "").lower()
                    if SHA1_RE.fullmatch(s):
                        out.append(s)
        return tuple(out)

    def _pm_readonly(self):
        """Current province map array without forcing a mutable copy during read-only preview."""
        if getattr(self, "pmap", None) is not None:
            return self.pmap
        return self._pm_base()

    def _analyze_import_array(self, inc, clean_aa=False, aa_max_px=3):
        """Compare incoming int32 RGB array against current map, flagging new/removed colours and AA fringes."""
        cur = self._pm_readonly()
        H, W = cur.shape
        H2, W2 = inc.shape
        same_size = (H2, W2) == (H, W)

        cur_vals = np.unique(cur)
        known_on_map = set(cur_vals.tolist())
        known_in_files = (
            {cint(x) for x in self.pstate}
            | {cint(x) for x in self.p.seas}
            | {cint(x) for x in self.p.lakes}
        )
        known_all = known_on_map | known_in_files

        vals, counts = np.unique(inc, return_counts=True)
        raw_new = {int(c): int(n) for c, n in zip(vals.tolist(), counts.tolist(), strict=False) if int(c) not in known_all}
        aa_colours = sorted(c for c, n in raw_new.items() if n <= aa_max_px)
        aa_pixels = sum(raw_new[c] for c in aa_colours)

        cleaned_arr = inc
        aa_cleaned_px = 0
        aa_remaining_px = aa_pixels
        if clean_aa and aa_colours:
            cleaned_arr, aa_cleaned_px, aa_remaining_px = _clean_aa_pixels(inc, aa_colours)
            vals, counts = np.unique(cleaned_arr, return_counts=True)
            raw_new = {
                int(c): int(n)
                for c, n in zip(vals.tolist(), counts.tolist(), strict=False)
                if int(c) not in known_all
            }

        inc_set = set(vals.tolist())
        new_colours = sorted(raw_new.keys())
        removed_colours = sorted(c for c in known_on_map if c not in inc_set)
        changed_pixels = int((cleaned_arr != cur).sum()) if same_size else int(H2 * W2)

        repoint_pics = 0
        if same_size and changed_pixels and hasattr(self, "pictures_info"):
            try:
                for pc in self.pictures_info():
                    px, py = int(pc["x"]), picture_row(float(pc["z"]), H)
                    if 0 <= px < W and 0 <= py < H and int(cur[py, px]) != int(cleaned_arr[py, px]):
                        repoint_pics += 1
            except Exception:
                repoint_pics = 0

        summary = {
            "same_size": same_size,
            "current_size": [int(W), int(H)],
            "import_size": [int(W2), int(H2)],
            "changed_pixels": changed_pixels,
            "already_identical": bool(same_size and changed_pixels == 0),
            "total_colours": int(len(vals)),
            "new_count": len(new_colours),
            "new_sample": [cid(c) for c in new_colours[:12]],
            "removed_count": len(removed_colours),
            "removed_sample": [cid(c) for c in removed_colours[:12]],
            "aa_count": len(aa_colours),
            "aa_pixels": int(aa_pixels),
            "aa_cleaned_pixels": int(aa_cleaned_px),
            "aa_remaining_pixels": int(aa_remaining_px),
            "aa_max_px": int(aa_max_px),
            "repoint_pictures": int(repoint_pics),
        }
        return cleaned_arr, new_colours, removed_colours, summary

    def import_provinces_preview(self, *, png_b64=None, path=None, import_sha1=None, filename=None, clean_aa=False, aa_max_px=3):
        """Decode/cache an external provinces.png and return a preview report without mutating the workspace."""
        aa_max_px = max(1, min(20, int(aa_max_px or 3)))
        has_alpha = False
        keep = self._active_import_sha1s()
        if png_b64:
            if len(png_b64) > (MAX_IMPORT_BYTES * 4 // 3) + 64:
                raise EditError(f"Uploaded PNG exceeds the {MAX_IMPORT_BYTES // (1024 * 1024)} MB limit.")
            try:
                raw = base64.b64decode(png_b64, validate=True)
            except Exception as e:
                raise EditError(f"Uploaded PNG data was not valid base64: {e}") from e
            sha1, arr, has_alpha, _w, _h = _store_import_bytes(raw, keep_sha1s=keep)
            fname = os.path.basename(filename or "provinces.png")
        elif path:
            raw, fname = _read_local_png(path)
            sha1, arr, has_alpha, _w, _h = _store_import_bytes(raw, keep_sha1s=keep)
        elif import_sha1:
            sha1 = str(import_sha1).strip().lower()
            arr, has_alpha, _w, _h = _load_cached_import(sha1)
            fname = os.path.basename(filename or "provinces.png")
        else:
            raise EditError("Choose a PNG file or paste a local file path to provinces.png first.")

        _, _new_c, _rem_c, summary = self._analyze_import_array(arr, clean_aa=bool(clean_aa), aa_max_px=aa_max_px)
        summary["import_sha1"] = sha1
        summary["filename"] = fname
        summary["has_alpha"] = bool(has_alpha)
        summary["clean_aa"] = bool(clean_aa)
        return summary

    def _is_registered_province(self, pid):
        return pid in self.pstate or pid in self.p.seas or pid in self.p.lakes

    def _repoint_after_import(self, old_pm, new_pm, renamed_map=None, old_kinds=None):
        """After replacing provinces.png (same dimensions), safely repoint hub locators, straits,
        and naval nodes whose pixel coordinate moved onto a different compatible province."""
        H, W = new_pm.shape
        renamed_map = renamed_map or {}
        old_kinds = old_kinds or {}
        loc_moved = 0
        if hasattr(self, "pictures_info"):
            try:
                pics = self.pictures_info()
            except Exception:
                pics = []
            for pc in pics:
                key = pc.get("state")
                kind = pc.get("kind")
                if not key or not kind:
                    continue
                px, py = int(pc["x"]), picture_row(float(pc["z"]), H)
                if not (0 <= px < W and 0 <= py < H):
                    continue
                oc, nc = int(old_pm[py, px]), int(new_pm[py, px])
                if oc == nc:
                    continue
                new_pid = prov_id(cid(nc))
                if self.pstate.get(new_pid) != key or self.locators.get(key, {}).get(kind) == new_pid:
                    continue
                if kind == "port":
                    if hasattr(self, "_prov_touches_sea") and not self._prov_touches_sea(new_pid):
                        self.note(
                            f"Warning: {key}'s port picture now sits on inland province {new_pid} (port locator was kept on a coastal province)."
                        )
                        continue
                    self._op_locator({"state": key, "kind": kind, "province": new_pid})
                    loc_moved += 1
                    if hasattr(self, "_port_hub_follow"):
                        self._port_hub_follow(key, (float(pc["x"]), game_z(float(pc["z"]), H)))
                else:
                    self._op_locator({"state": key, "kind": kind, "province": new_pid})
                    loc_moved += 1

        adj_moved = 0
        adj_warns = 0
        path = self._file(ADJ_REL)
        if path:
            t = self.text(path)
            out = []
            for line in t.split("\n"):
                c = line.split(";")
                if len(c) >= 8 and not line.startswith("#"):
                    try:
                        sx, sy, ex, ey = (float(c[4]), float(c[5]), float(c[6]), float(c[7]))
                    except ValueError:
                        sx = sy = ex = ey = -1.0
                    for idx, px_f, py_f, other_idx in ((0, sx, sy, 1), (1, ex, ey, 0)):
                        if px_f < 0:
                            continue
                        px_i, py_i = int(px_f) % W, picture_row(py_f, H)
                        if not (0 <= py_i < H):
                            continue
                        oc, nc = int(old_pm[py_i, px_i]), int(new_pm[py_i, px_i])
                        if oc == nc:
                            continue
                        old_pid = cid(oc)
                        cur_pid = prov_id(c[idx])
                        if cur_pid not in (old_pid, renamed_map.get(old_pid)):
                            continue
                        new_pid = cid(nc)
                        expected_kind = old_kinds.get(old_pid) or self._kind(cur_pid)
                        if (
                            not self._is_registered_province(new_pid)
                            or self._kind(new_pid) != expected_kind
                            or new_pid == prov_id(c[other_idx])
                        ):
                            adj_warns += 1
                            continue
                        c[idx] = new_pid
                        adj_moved += 1
                    line = ";".join(c)
                out.append(line)
            if adj_moved:
                self.put(path, "\n".join(out))
        if adj_warns:
            self.note(
                f"Warning: {adj_warns} strait/canal endpoint(s) in adjacencies.csv landed on an incompatible "
                "or duplicate province after import and were left for manual review."
            )

        nav_moved = 0
        nav_warns = 0
        npath = self._file(NAVAL_REL)
        if npath:
            t = self.text(npath)
            node_rx = re.compile(
                r"\{[^{}]*?\bprovince=(x[0-9A-Fa-f]{6})\s+x=(-?[\d.]+)\s+y=(-?[\d.]+)[^{}]*?\}",
                re.I | re.S,
            )

            def fix_nav(m):
                nonlocal nav_moved, nav_warns
                block = m.group(0)
                px, py = int(float(m.group(2))) % W, node_row(float(m.group(3)), H)
                if not (0 <= py < H):
                    return block
                oc, nc = int(old_pm[py, px]), int(new_pm[py, px])
                if oc == nc:
                    return block
                old_pid = cid(oc)
                cur_pid = prov_id(m.group(1))
                if cur_pid not in (old_pid, renamed_map.get(old_pid)):
                    return block
                new_pid = cid(nc)
                tm = re.search(r"\btype=(\w+)", block)
                ntype = (tm.group(1).lower() if tm else "")
                if ntype in ("sea", "sea_from_spline"):
                    want_kind = "sea"
                elif ntype in ("port", "harbor", "land_to_sea", "land"):
                    want_kind = "land"
                else:
                    want_kind = old_kinds.get(old_pid) or self._kind(cur_pid)
                if not self._is_registered_province(new_pid) or self._kind(new_pid) != want_kind:
                    nav_warns += 1
                    return block
                nav_moved += 1
                return block.replace(m.group(1), new_pid, 1)

            t2 = node_rx.sub(fix_nav, t)
            if nav_moved:
                self.put(npath, t2)
                self._ports_cache = None
        if nav_warns:
            self.note(
                f"Warning: {nav_warns} node(s) in naval_network.txt moved onto an incompatible land/sea pixel "
                "after import and were left untouched."
            )
        return loc_moved, adj_moved, nav_moved

    def _op_import_provinces(self, op):
        """Import an external provinces.png (cached by SHA-1 or from a local path) as one undoable edit,
        optionally cleaning anti-aliasing fringes and syncing new/removed provinces and locators."""
        sha1 = str(op.get("import_sha1") or "").strip().lower()
        path = str(op.get("path") or "").strip().strip('"')
        filename = op.get("filename") or (os.path.basename(path) if path else "provinces.png")
        sync = bool(op.get("sync", True))
        clean_aa = bool(op.get("clean_aa", False))
        aa_max_px = max(1, min(20, int(op.get("aa_max_px", 3))))

        if sha1:
            inc, _has_alpha, _w, _h = _load_cached_import(sha1)
        elif path:
            raw, fname = _read_local_png(path)
            sha1, inc, _has_alpha, _w, _h = _store_import_bytes(raw, keep_sha1s=self._active_import_sha1s())
            op["import_sha1"] = sha1
            if not op.get("filename"):
                filename = fname
        else:
            raise EditError("Import needs an uploaded PNG (import_sha1) or a local file path.")

        old_pm = self.pm().copy()
        cleaned, new_colours, removed_colours, summary = self._analyze_import_array(
            inc, clean_aa=clean_aa, aa_max_px=aa_max_px
        )
        if summary["already_identical"]:
            raise EditError("That provinces.png is identical to the current map (0 pixels changed).")
        if not summary["same_size"] and sync:
            cw, ch = summary["current_size"]
            iw, ih = summary["import_size"]
            raise EditError(
                f"Imported image is {iw}x{ih}, while the current map is {cw}x{ch}. "
                "Turn off 'Sync states, owners, terrain, and locators' to replace map_data/provinces.png for a new map size."
            )

        # Apply the new pixel array to the workspace
        self.pmap = cleaned.copy()
        self._colours = None
        self._bboxes = {}
        self._mark_dirty(0, cleaned.shape[0], 0, cleaned.shape[1])

        added_n = 0
        skipped_sea_new = set()
        removed_n = 0
        cross_kind_removed = []
        loc_moved = adj_moved = nav_moved = 0

        if sync and summary["same_size"]:
            # Single-pass O(H*W) vectorized pairing on changed pixels for all new & removed colours
            diff = cleaned != old_pm
            old_chg = old_pm[diff]
            new_chg = cleaned[diff]
            under_map = {}  # new_c -> [(old_c, count), ...] sorted descending
            over_map = {}  # old_c -> [(new_c, count), ...] sorted descending
            if len(old_chg):
                pairs = (new_chg.astype(np.int64) << 24) | old_chg.astype(np.int64)
                u_pairs, p_counts = np.unique(pairs, return_counts=True)
                new_set = set(new_colours)
                rem_set = set(removed_colours)
                for packed, cnt in zip(u_pairs.tolist(), p_counts.tolist(), strict=False):
                    nc = int(packed >> 24)
                    oc = int(packed & 0xFFFFFF)
                    if nc in new_set:
                        under_map.setdefault(nc, []).append((oc, cnt))
                    if oc in rem_set:
                        over_map.setdefault(oc, []).append((nc, cnt))
                for lst in under_map.values():
                    lst.sort(key=lambda t: (-t[1], t[0]))
                for lst in over_map.values():
                    lst.sort(key=lambda t: (-t[1], t[0]))

            old_kinds = {cid(rc): self._kind(cid(rc)) for rc in removed_colours}
            for nc in new_colours:
                pairs_nc = under_map.get(nc)
                if not pairs_nc:
                    continue
                # True majority old colour (preferring a registered colour if tied/mixed with unknown)
                src_c = pairs_nc[0][0]
                for oc, _cnt in pairs_nc:
                    if self._is_registered_province(cid(oc)):
                        src_c = oc
                        break
                src_id = cid(src_c)
                new_id = cid(nc)
                if self._kind(src_id) == "sea":
                    skipped_sea_new.add(new_id)
                    continue
                self._province_added(new_id, src_id, repoint=False)
                added_n += 1

            # 2. Clean up vanished colours (strictly same-kind & registered replacement, else safe drop)
            batch_renames = {}
            unmatched_seas = []
            for rc in removed_colours:
                old_id = cid(rc)
                old_kind = old_kinds[old_id]
                into_id = None
                for nc, _cnt in over_map.get(rc, ()):
                    cand = cid(nc)
                    if (
                        cand not in skipped_sea_new
                        and self._is_registered_province(cand)
                        and self._kind(cand) == old_kind
                    ):
                        into_id = cand
                        break
                old_sea_state = self.pstate.get(old_id) if old_kind == "sea" else None
                self._province_removed(old_id, into_id, batch_rename=batch_renames)
                if into_id is None:
                    cross_kind_removed.append(old_id)
                    if old_kind == "sea":
                        unmatched_seas.append(old_id)
                if old_sea_state and not any(s == old_sea_state for s in self.pstate.values()):
                    if hasattr(self, "_drop_sea_state"):
                        self._drop_sea_state(old_sea_state)
                    elif hasattr(self, "_drop_state_region_and_lists"):
                        self._drop_state_region_and_lists(old_sea_state)
                removed_n += 1

            if batch_renames:
                self._rename_provinces_batch(batch_renames)
            if unmatched_seas and hasattr(self, "_naval_drop"):
                self._naval_drop(unmatched_seas)
                self._ports_cache = None

            # 3. Single repoint pass for hub locators, straits, and naval nodes on changed pixels
            loc_moved, adj_moved, nav_moved = self._repoint_after_import(
                old_pm, cleaned, renamed_map=batch_renames, old_kinds=old_kinds
            )

        bits = [
            f"Imported {filename} ({summary['import_size'][0]}x{summary['import_size'][1]}, "
            f"{summary['changed_pixels']:,} px changed)"
        ]
        if summary["aa_cleaned_pixels"]:
            bits.append(f"cleaned {summary['aa_cleaned_pixels']:,} anti-aliased fringe px")
        if sync and summary["same_size"]:
            if added_n:
                bits.append(f"registered {added_n} new province(s)")
            if removed_n:
                bits.append(f"removed {removed_n} vanished province(s)")
            if loc_moved:
                bits.append(f"repointed {loc_moved} hub locator(s)")
            if adj_moved:
                bits.append(f"repointed {adj_moved} strait end(s)")
            if nav_moved:
                bits.append(f"repointed {nav_moved} sea route node(s)")
        else:
            bits.append("replaced map image only (text files left untouched)")
        self.note("; ".join(bits) + ".")
        if skipped_sea_new:
            sample_sea = sorted(skipped_sea_new)[:6]
            self.note(
                f"Skipped auto-registering {len(skipped_sea_new)} new colour(s) drawn over sea provinces "
                f"({', '.join(sample_sea)}): Victoria 3 requires exactly one province per sea state."
            )
        if cross_kind_removed:
            self.note(
                f"Note: {len(cross_kind_removed)} vanished province(s) ({', '.join(cross_kind_removed[:6])}) "
                "were covered by a different land/sea/lake kind and removed without cross-kind renaming; "
                "check straits or strategic regions if any referenced them."
            )

    # ---------- keeping the files in step ----------

    def _file(self, rel):
        path = self.p.file(rel)
        return path

    def _province_added(self, new, src, repoint=True):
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
            if not re.search(r'^[ \t]*"?' + new + r'"?\s*=', t, re.M | re.I):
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
        if repoint:
            self._repoint_by_place(src, new)

    def _province_removed(self, old, into, batch_rename=None):
        key = self.pstate.pop(old, None)
        owner = self.powner.pop(old, None)
        if key:
            self.region_remove(key, [old])
            for name in REGION_LISTS:
                self._region_named_list(key, name, lambda ids: [x for x in ids if x != old])
            same = bool(into) and self.pstate.get(into) == key
            for kind, pv in list(self.locators.get(key, {}).items()):
                if pv == old:
                    left = sorted(x for x, s in self.pstate.items() if s == key)
                    on_map = [x for x in left if self._has_pixels(cint(x))]
                    if kind == "port":
                        coastal = [x for x in on_map if hasattr(self, "_prov_touches_sea") and self._prov_touches_sea(x)]
                        if same and into in coastal:
                            to = into
                        elif coastal:
                            to = coastal[0]
                        else:
                            to = None
                            if hasattr(self, "_clean_dangling_port_if_landlocked"):
                                self._clean_dangling_port_if_landlocked(key)
                            else:
                                self.note(f"{key} has no coastal provinces left for its port locator {old}.")
                            continue
                    else:
                        to = into if (same and into in on_map) else (on_map[0] if on_map else (left[0] if left else None))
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
        if into:
            if batch_rename is not None:
                batch_rename[old] = into
            else:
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

    def _region_named_list_get(self, key, name):
        """Return province ids currently in a state's named list (impassable, prime_land)."""
        path = self.region_path.get(key)
        if not path:
            return []
        t = self.text(path)
        b = self.region_block(t, key)
        pv = te.child(t, *te.inner(b), name)
        if not pv:
            return []
        return [prov_id(x) for x in re.findall(r"x?[0-9A-Fa-f]{6}", t[pv["open"] + 1 : pv["close"]])]

    def _region_named_list_add(self, key, name, to_add):
        """Add province ids to a state's named list (impassable, prime_land), creating it if absent."""
        if not to_add:
            return
        path = self.region_path[key]
        t = self.text(path)
        b = self.region_block(t, key)
        pv = te.child(t, *te.inner(b), name)
        if pv:
            self._region_named_list(
                key, name, lambda ids: list(dict.fromkeys(ids + [x for x in to_add if x not in ids]))
            )
            return
        pr = te.child(t, *te.inner(b), "provinces")
        if not pr:
            return
        ind = te.indent_at(t, pr["start"])
        q = '"' if '"' in t[pr["open"] : pr["close"]] else ""
        line = f"{ind}{name} = {{ " + " ".join(f"{q}{x}{q}" for x in dict.fromkeys(to_add)) + " }\n"
        _, after = te.whole_lines(t, pr)
        self.put(path, te.replace(t, after, after, line))

    def _repoint_by_place(self, src, new):
        """After a split or paint-new: straits, sea nodes, and hub locators of src whose picture/point
        now lies on new belong to new."""
        pm = self.pm()
        H, W = pm.shape
        on_new = lambda x, y: 0 <= y < H and pm[int(y), int(x) % W] == cint(new)
        # Repoint hub locators (city, port, farm, mine, wood) when their map picture now sits on `new`
        key = self.pstate.get(new)
        locs_of_key = self.locators.get(key, {}) if key else {}
        matching_kinds = [k for k in ("city", "port", "farm", "mine", "wood") if locs_of_key.get(k) == src]
        if key and matching_kinds and hasattr(self, "_pic_path"):
            sid = None
            st_obj = self.p.states.get(key)
            if st_obj and str(st_obj.get("id") or "").isdigit():
                sid = int(st_obj["id"])
            elif hasattr(self, "_state_ids"):
                sid = {v: i for i, v in self._state_ids().items()}.get(key)
            if sid is not None:
                for kind in matching_kinds:
                    rel, mp, src_pic = self._pic_path(kind)
                    if not src_pic:
                        continue
                    pt = self.files.get(norm(mp)) or (
                        self.orig[norm(mp)][1] if norm(mp) in self.orig else self.p.read_text(src_pic)
                    )
                    inst, _ = self._pic_instances(pt)
                    if sid not in inst:
                        continue
                    m = self.POS_RE.search(pt, *inst[sid])
                    if not m:
                        continue
                    px, pz = float(m.group(1)), float(m.group(3))
                    py = picture_row(pz, H)
                    if 0 <= int(px) < W and int(pm[py, int(px)]) == cint(new):
                        if kind == "port":
                            if hasattr(self, "_prov_touches_sea") and not self._prov_touches_sea(new):
                                self.note(
                                    f"Warning: {key}'s port picture now sits on inland province {new} (port locator kept on coastal province)."
                                )
                                continue
                            self._op_locator({"state": key, "kind": kind, "province": new})
                            if hasattr(self, "_port_hub_follow"):
                                self._port_hub_follow(key, (px, game_z(pz, H)))
                        else:
                            self._op_locator({"state": key, "kind": kind, "province": new})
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
                        sx = sy = ex = ey = -1.0
                    if sx >= 0 and prov_id(c[0]) == src and on_new(sx, picture_row(sy, H)):
                        c[0] = new
                        changed += 1
                    if ex >= 0 and prov_id(c[1]) == src and on_new(ex, picture_row(ey, H)):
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
                if on_new(float(m.group(2)), node_row(float(m.group(3)), H)):
                    n[0] += 1
                    return m.group(0).replace(m.group(1), new, 1)
                return m.group(0)

            t2 = re.sub(r"province=(" + src + r")\s+x=(-?[\d.]+)\s+y=(-?[\d.]+)", fix, t, flags=re.I)
            if n[0]:
                self.put(path, t2)
                self._ports_cache = None
                self.note(f"{n[0]} sea route node(s) now in {new}.")

    def _naval_ports(self):
        if getattr(self, "_ports_cache", None) is None:
            path = self._file(NAVAL_REL)
            if path:
                t = self.text(path) if self._known(path) else self.p.read_text(path)
                self._ports_cache = {prov_id(m) for m in re.findall(r"province=(\w+)", t)}
            else:
                self._ports_cache = set()
        return self._ports_cache

    def _rename_provinces_batch(self, renames):
        """Single-pass batch rename for {old_id: into_id} across straits, sea routes, and strategic regions."""
        if not renames:
            return
        lower_map = {k.lower(): v for k, v in renames.items()}
        alt = "|".join(re.escape(k) for k in sorted(renames))
        rx = re.compile(r'(?<![\w:])("?)(' + alt + r")\1(?![\w])", re.I)
        ports = self._naval_ports()
        targets = [self._file(ADJ_REL)]
        if any(old in ports for old in renames):
            targets.append(self._file(NAVAL_REL))
        targets += self.p.folder_files("common/strategic_regions") + self.p.folder_files(
            "common/strait_definitions"
        )
        swaps = 0
        nav_path = self._file(NAVAL_REL)
        for path in [x for x in targets if x]:
            raw = self.text(path) if self._known(path) else self.p.read_text(path)
            if not rx.search(raw):
                continue
            t = self.text(path)
            t2, n = rx.subn(lambda m: f"{m.group(1)}{lower_map[m.group(2).lower()]}{m.group(1)}", t)
            if n:
                self.put(path, t2)
                swaps += n
                if nav_path and norm(path) == norm(nav_path):
                    self._ports_cache = None
        if swaps:
            self.note(
                f"{len(renames)} removed province(s) were renamed {swaps} time(s) in straits, sea routes, or strategic regions."
            )
        ref_map = self._script_refs()
        for old, into in sorted(renames.items()):
            refs = ref_map.get(old, [])
            if refs:
                self.note(
                    f"Script still names p:{old} (check by hand, it may need p:{into}): "
                    + ", ".join(refs[:6])
                    + (f" and {len(refs) - 6} more" if len(refs) > 6 else "")
                    + "."
                )

    def _rename_province(self, old, into):
        """old is gone: every file that names it names into instead (script is only listed)."""
        swaps = 0
        rx = re.compile(r'(?<![\w:])("?)' + old + r"\1(?![\w])", re.I)
        nav_path = self._file(NAVAL_REL)
        targets = [self._file(ADJ_REL)]
        if old in self._naval_ports():
            targets.append(nav_path)
        targets += self.p.folder_files("common/strategic_regions") + self.p.folder_files(
            "common/strait_definitions"
        )
        for path in [x for x in targets if x]:
            t = self.text(path) if self._known(path) or old.lower() in self.p.read_text(path).lower() else None
            if t is None:
                continue
            t2, n = rx.subn(lambda m: f"{m.group(1)}{into}{m.group(1)}", t)
            if n:
                self.put(path, t2)
                swaps += n
                if nav_path and norm(path) == norm(nav_path):
                    self._ports_cache = None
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
                                t = self.p.read_text(path)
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
                "data) is not changed, because Victoria 3 accepts changed provinces without it. If the game crashes "
                "while loading, or the map shows odd blocky shapes near the painted border, close it and check "
                "error.log for map_data and province lines."
            )
        return
    if op.get("target") == "new":
        c.add(
            f"Find the new province painted inside {op.get('inside')}: its border should follow the painted shape."
        )
    else:
        c.add(
            f"Find province {op.get('target')}: its border should follow the painted shape."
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


def describe_import_provinces(p, op):
    fname = op.get("filename") or "provinces.png"
    mode = "with sync" if op.get("sync", True) else "image only"
    return f"Import external {fname} ({mode})"


def card_import_provinces(c, op):
    c.add(
        "Zoom in on the areas changed by your imported provinces.png: new province shapes should have crisp "
        "borders with no magenta unknown pixels, and nearby hub pictures and straits should sit on the right land."
    )


def _import_preview_route(r):
    b = r.body or {}
    return r.ws.import_provinces_preview(
        png_b64=b.get("png_b64"),
        path=b.get("path"),
        import_sha1=b.get("import_sha1"),
        filename=b.get("filename"),
        clean_aa=bool(b.get("clean_aa", False)),
        aa_max_px=b.get("aa_max_px", 3),
    )


EDITS = [
    Edit(
        "import_provinces",
        apply=ProvinceOps._op_import_provinces,
        describe=describe_import_provinces,
        card=card_import_provinces,
    ),
    Edit(
        "merge_provinces",
        apply=ProvinceOps._op_merge_provinces,
        describe=describe_merge_provinces,
        card=card_merge_provinces,
    ),
    Edit("paint", apply=ProvinceOps._op_paint, describe=describe_paint, card=card_paint),
    Edit("split_line", apply=ProvinceOps._op_split_line, describe=describe_split_line, card=card_split_line),
]

ROUTES = [
    Route("/api/edit/import_provinces_preview", _import_preview_route, method="POST", workspace=True, replay=True),
]
