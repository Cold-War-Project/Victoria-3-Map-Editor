"""Canal routes and canal models (part of the Workspace in edits.py).

The route planner (viewer: Canal route box) asks suggest_route() for a first route, finding the cheapest
path between two map pixels that stays near rivers (river pull), goes round high ground (hill weight)
and keeps clear of town pictures. The modder then adds, drags or removes points, and the route is kept
with the canal.

Ops:
  {"op": "canal_model", "key": "st_lawrence", "points": [[x, y], ...] (map pixels, y from the TOP),
   "model": "kiel" | "suez" | "panama" | "blender", "width": 1.0, "gates": 6}
      Keeps the route in map_editor_canals.json at the top of the mod (the game ignores it) and places a
      canal model on the map:
      - kiel / suez / panama: the game's own model, put at the route's middle, turned to the route's
        direction and scaled to its length (at most 1.5 x: a long route needs its own model);
      - blender: a model built along the route by Blender (make_path_canal.py, Blender path in Mod
        settings), saved as gfx/models/buildings/canals/<prefix><key>_canal.mesh + .asset.
      Either way a game_object_locator <prefix><key>_canal_locator is written to the canal locators file
      (Mod settings). The canal building (Canals box) uses the entity and locator.
  {"op": "canal_model_remove", "key": "st_lawrence"}
"""

import glob
import hashlib
import heapq
import json
import math
import os
import re
import shutil
import subprocess
import sys

import numpy as np

from . import settings, terrain
from . import textedit as te
from .coords import game_z
from .errors import EditError
from .paths import norm
from .registry import Edit, Route

ROUTES_FILE = "map_editor_canals.json"

# the game's canal models: entity, locator, and the adjacencies.csv type that tells their direction
MODELS = {
    "kiel": (
        "canal_kiel_entity",
        "canal_kiel_locator",
        "canal_kiel",
        "gfx/models/buildings/canals/canal_kiel.mesh",
    ),
    "suez": ("canal_suezcanal_01_entity", "canal_suez_locator", "canal_suez", None),
    "panama": ("canal_panamacanal_01_entity", "canal_panama_locator", "canal_panama", None),
}


# ---------- the route ----------


def suggest_route(p, x1, y1, x2, y2, hill=1.0, pull=3.0, clear=4.0, spacing=4.0):
    """A first route from (x1, y1) to (x2, y2) (map pixels, y from the top).
    Returns {points: [[x, y], ...] every `spacing` units, length, high, low, towns}."""
    pad = 40
    map_h = p.map_h
    x0, xe = int(min(x1, x2)) - pad, int(max(x1, x2)) + pad
    y0, ye = max(0, int(min(y1, y2)) - pad), min(map_h, int(max(y1, y2)) + pad)
    if (xe - x0) * (ye - y0) > 420 * 420:
        raise EditError(
            "The two ends are too far apart for one route (more than about 340 map pixels). "
            "Plan a shorter canal, or place the points by hand."
        )
    hm = terrain.heights(p)
    riv = terrain.rivers(p)
    Wm = hm.shape[1]
    cols = np.arange(x0, xe) % Wm  # the map wraps east-west
    hsub = hm[y0:ye][:, cols].astype(float)
    river = riv[y0:ye][:, cols] < 250
    H, W = hsub.shape
    gy, gx = np.mgrid[0:H, 0:W]
    ry, rx = np.nonzero(river)
    if len(rx):
        far = np.full((H, W), 1e9)
        for i in range(0, len(rx), 200):  # distance to the nearest river pixel
            d2 = (gx[..., None] - rx[i : i + 200]) ** 2 + (gy[..., None] - ry[i : i + 200]) ** 2
            far = np.minimum(far, np.sqrt(d2.min(-1)))
        low = hsub[river].min()
    else:
        far = np.zeros((H, W))
        low = float(np.percentile(hsub, 5))
    cost = 1 + hill * (np.maximum(0, hsub - low) / 1500.0) ** 2 + pull * np.maximum(0, far - 1)
    towns = []
    for t in terrain.towns(p, map_h):
        tx, ty = t["x"] - x0, t["y"] - y0
        if 0 <= tx < W and 0 <= ty < H:
            towns.append(t["name"])
            cost = cost + 200 * (np.hypot(gx + 0.5 - tx, gy + 0.5 - ty) < clear)
    s = (int(x1) - x0, int(y1) - y0)
    e = (int(x2) - x0, int(y2) - y0)
    dist = {s: 0.0}
    prev = {}
    pq = [(0.0, s)]
    while pq:
        d, (x, y) = heapq.heappop(pq)
        if (x, y) == e:
            break
        if d > dist[(x, y)]:
            continue
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nx, ny = x + dx, y + dy
                if (dx or dy) and 0 <= nx < W and 0 <= ny < H:
                    nd = d + math.hypot(dx, dy) * cost[ny, nx]
                    if nd < dist.get((nx, ny), 1e18):
                        dist[(nx, ny)] = nd
                        prev[(nx, ny)] = (x, y)
                        heapq.heappush(pq, (nd, (nx, ny)))
    path = [e]
    while path[-1] != s:
        path.append(prev[path[-1]])
    path.reverse()
    P = np.array(
        [(x1 + 0.0, y1 + 0.0)] + [(x + x0 + 0.5, y + y0 + 0.5) for x, y in path] + [(x2 + 0.0, y2 + 0.0)]
    )
    for _ in range(6):  # smooth away the pixel staircase (ends fixed)
        Q = P.copy()
        Q[1:-1] = (P[:-2] + 2 * P[1:-1] + P[2:]) / 4
        P = Q
    seg = np.hypot(*np.diff(P, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])
    n = max(2, int(round(cum[-1] / spacing)) + 1)
    t = np.linspace(0, cum[-1], n)
    P = np.stack([np.interp(t, cum, P[:, 0]), np.interp(t, cum, P[:, 1])], 1)
    pts = [[round(float(a), 2), round(float(b), 2)] for a, b in P]
    hs = route_heights(hm, dense(pts))
    return {
        "points": pts,
        "length": round(float(cum[-1]), 1),
        "high": int(max(hs)),
        "low": int(min(hs)),
        "towns": towns,
    }


def dense(points, step=1.0):
    """A smooth curve through the points (Catmull-Rom), one point every `step` map units."""
    if len(points) < 3:
        (ax, ay), (bx, by) = points[0], points[-1]
        n = max(1, int(math.hypot(bx - ax, by - ay) / step))
        return [[ax + (bx - ax) * k / n, ay + (by - ay) * k / n] for k in range(n + 1)]
    P = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        n = max(1, int(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / step))
        for k in range(n):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(
                [
                    0.5
                    * (
                        (2 * p1[c])
                        + (-p0[c] + p2[c]) * t
                        + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2
                        + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3
                    )
                    for c in (0, 1)
                ]
            )
    out.append(list(points[-1]))
    return out


def route_heights(hm, pts):
    H, W = hm.shape
    return [float(hm[min(H - 1, max(0, int(y))), int(x) % W]) for x, y in pts]


def route_length(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:], strict=False))


def _quat_angle(q):
    """The turn round the up axis of a locator rotation (x y z w), in radians (+ = x axis towards north)."""
    x, y, z, w = q
    if not any(q):
        return 0.0
    return 2 * math.atan2(y, w)


class CanalOps:
    # ---------- the routes file at the top of the mod ----------

    def _routes_path(self):
        path = os.path.join(self.p.mod, ROUTES_FILE)
        k = norm(path)
        if k not in self.orig:
            if os.path.isfile(path):
                self.text(path)
            else:
                self.orig[k] = (path, "", {"bom": False, "crlf": False}, "created", "")
        return path

    def canal_routes(self):
        t = self.text(self._routes_path())
        try:
            return json.loads(t) if t.strip() else {}
        except ValueError:
            return {}

    def _routes_put(self, data):
        # one line per canal, so the file stays short and readable
        rows = [
            f' "{k}": {json.dumps(v, ensure_ascii=False)}' for k, v in sorted(data.items()) if k != "_about"
        ]
        about = "Canal routes planned with the map editor (map pixels, y from the top). The game doesn't load this file."
        txt = '{\n "_about": ' + json.dumps(about) + ",\n" + ",\n".join(rows) + "\n}\n"
        self.put(self._routes_path(), txt if any(k != "_about" for k in data) else "")

    # ---------- locators ----------

    def _locator_set(self, name, x, z, angle=0.0, scale=1.0):
        mp = self.mod_file(self.naming.file("canal_locators"))
        t = self.text(mp)
        if not t.strip():
            t = self.naming.note("canal_locators")
        t = self._locator_drop_text(t, name)
        qy, qw = math.sin(angle / 2), math.cos(angle / 2)
        block = (
            f'game_object_locator={{\n\tname="{name}"\n\tclamp_to_water_level=no\n\trender_under_water=yes\n'
            f'\tgenerated_content=no\n\tlayer="static"\n\tinstances={{\n\t\t{{\n\t\t\tid=1\n'
            f"\t\t\tposition={{ {x:.6f} 0.000000 {z:.6f} }}\n\t\t\trotation={{ 0.000000 {qy:.6f} 0.000000 {qw:.6f} }}\n"
            f"\t\t\tscale={{ {scale:.6f} {scale:.6f} {scale:.6f} }}\n\t\t}}\n\t}}\n}}\n"
        )
        t = t.rstrip("\n") + ("\n" if t.strip() else "") + block
        self.put(mp, t)

    @staticmethod
    def _locator_drop_text(t, name):
        for b in reversed(te.children(t)):
            if b["key"] == "game_object_locator" and re.search(
                r'name\s*=\s*"?' + re.escape(name) + r'"?\s', t[b["open"] : b["close"]]
            ):
                s, e = te.whole_lines(t, b)
                t = t[:s] + t[e:]
        return t

    def _game_locator(self, name):
        """(x, z, angle) of one of the game's locators, or None."""
        for path in self.p.folder_files("gfx/map/map_object_data"):
            t = self._read(path)
            i = t.find(f'"{name}"')
            if i < 0:
                continue
            m = re.search(
                r"position=\{\s*([-\d.]+)\s+[-\d.]+\s+([-\d.]+)\s*\}\s*rotation=\{\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)",
                t[i : i + 600],
            )
            if m:
                return (
                    float(m.group(1)),
                    float(m.group(2)),
                    _quat_angle([float(m.group(k)) for k in range(3, 7)]),
                )
        return None

    def _model_shape(self, model):
        """(direction the model runs in its own file, its end-to-end length), from the game's adjacency row
        for that canal and its locator's turn."""
        ent, loc, adj, _ = MODELS[model]
        path = self.p.file(os.path.join("map_data", "adjacencies.csv"))
        row = None
        for ln in self.text(path).split("\n") if path else []:
            c = ln.split(";")
            if len(c) > 7 and c[2].strip() == adj:
                row = [float(v) for v in c[4:8]]
        gl = self._game_locator(loc)
        if not row or not gl:
            return 0.0, 30.0
        (sx, sz, tx, tz) = row
        return math.atan2(tz - sz, tx - sx) - gl[2], math.hypot(tx - sx, tz - sz)

    # ---------- the edits ----------

    def _op_canal_model(self, op):
        key = re.sub(r"[^a-z0-9_]", "", (op.get("key") or "").lower())
        pts = [[float(a), float(b)] for a, b in (op.get("points") or [])]
        model = op.get("model") or "kiel"
        if not key:
            raise EditError("The canal needs a key (its strait's name), e.g. st_lawrence.")
        if len(pts) < 2:
            raise EditError("The route needs at least a start and an end point.")
        if model not in MODELS and model != "blender":
            raise EditError(f"Unknown model {model}: pick Kiel, Suez, Panama or Blender.")
        name = self._model_name(key)
        loc_name = name + "_locator"
        curve = dense(pts)
        length = route_length(curve)
        xs, ys = [p[0] for p in curve], [p[1] for p in curve]
        cx, cy = round((min(xs) + max(xs)) / 2), round((min(ys) + max(ys)) / 2)
        routes = self.canal_routes()
        old = routes.get(key, {})
        entry = {
            "points": [[round(a, 2), round(b, 2)] for a, b in pts],
            "model": model,
            "locator": loc_name,
            "length": round(length, 1),
        }
        map_h = self.p.map_h
        if model == "blender":
            width, gates = float(op.get("width") or 1.0), int(op.get("gates") or 6)
            cz = game_z(cy, map_h)
            mesh = self._blender_mesh(name, curve, (cx, cz), width, gates)
            rel_mesh = os.path.join("gfx", "models", "buildings", "canals", name + ".mesh")
            self.bin_put(os.path.join(self.p.mod, rel_mesh), mesh)
            asset = os.path.join(self.p.mod, "gfx", "models", "buildings", "canals", name + ".asset")
            self.mod_file(os.path.relpath(asset, self.p.mod))
            self.put(asset, self._asset_text(name))
            self._locator_set(loc_name, cx, cz)
            entry.update(entity=name + "_entity", width=width, gates=gates)
            self.note(
                f"Canal model for {key}: built by Blender along the route ({length:.0f} map units, {gates} lock gates, "
                f"channel {width:g} wide): {rel_mesh.replace(os.sep, '/')} + .asset (entity {name}_entity), "
                f"locator {loc_name} at ({cx}, {cz}). Both parts stick to the ground."
            )
        else:
            ent = MODELS[model][0]
            mdir, mlen = self._model_shape(model)
            (ax, ay), (bx, by) = curve[0], curve[-1]
            rdir = math.atan2(game_z(by, map_h) - game_z(ay, map_h), bx - ax)
            chord = math.hypot(bx - ax, by - ay)
            scale = max(0.3, min(1.5, chord / mlen if mlen else 1.0))
            angle = rdir - mdir
            cz = game_z(cy, map_h)
            self._locator_set(loc_name, cx, cz, angle, scale)
            entry.update(entity=ent, scale=round(scale, 3), turn_degrees=round(math.degrees(angle), 1))
            self.note(
                f"Canal model for {key}: the game's {model.title()} model ({ent}) at the route's middle ({cx}, {cz}), "
                f"turned {math.degrees(angle):.0f} degrees, scale {scale:.2f}; locator {loc_name}."
                + (
                    " The route is longer than the model even at 1.5 x: a model built along the route (Blender) fits better."
                    if chord / mlen > 1.5
                    else ""
                )
            )
        if old.get("model") == "blender" and model != "blender":
            self._drop_blender_files(name)
        routes[key] = entry
        self._routes_put(routes)
        self.note(
            f"Route kept in {ROUTES_FILE} (the game ignores it). The canal building uses entity {entry['entity']} and locator {loc_name}."
        )
        self._splines_after_canal(key)

    def _op_canal_model_remove(self, op):
        key = (op.get("key") or "").lower()
        routes = self.canal_routes()
        if key not in routes:
            raise EditError(f"There's no planned canal called {key}.")
        e = routes.pop(key)
        name = self._model_name(key)
        mp = self.mod_file(self.naming.file("canal_locators"))
        t = self._locator_drop_text(self.text(mp), e.get("locator", name + "_locator"))
        if not te.children(t):
            t = ""
        self.put(mp, t)
        if e.get("model") == "blender":
            self._drop_blender_files(name)
        self._routes_put(routes)
        self.note(f"Removed the route and model of {key}.")
        self._splines_after_canal(key)

    def _model_name(self, key):
        return f"{self.naming.prefix}{key}" + ("" if key.endswith("canal") else "_canal")

    def _drop_blender_files(self, name):
        folder = os.path.join(self.p.mod, "gfx", "models", "buildings", "canals")
        self.bin_drop(os.path.join(folder, name + ".mesh"))
        asset = os.path.join(folder, name + ".asset")
        if os.path.isfile(asset) or any(k.endswith(os.path.normcase(name + ".asset")) for k in self.orig):
            self.put(asset, "")

    # ---------- the canal building ----------

    def canal_buildings(self):
        """{building key: (path, text, block)} for buildings in the canals group (bg_canals) or with strait =."""
        out = {}
        paths = list(self.p.folder_files("common/buildings"))
        mine = os.path.join(self.p.mod, self.naming.file("canal_buildings"))
        if norm(mine) in self.orig and all(norm(x) != norm(mine) for x in paths):
            paths.append(mine)
        for path in paths:
            t = self._read(path)
            if "bg_canals" not in t and "strait" not in t:
                continue
            for b in te.children(t):
                body = t[b["open"] : b["close"]]
                if re.search(r"\bbuilding_group\s*=\s*bg_canals\b", body) or re.search(r"\bstrait\s*=", body):
                    out[b["key"]] = (path, t, b)
        return out

    def canal_buildings_info(self):
        out = []
        for k, (path, t, b) in sorted(self.canal_buildings().items()):
            body = t[b["open"] : b["close"]]
            g = lambda rx, _b=body: (re.search(rx, _b) or [None, None])[1]
            out.append(
                {
                    "key": k,
                    "name": self.p.loc.get(k, ""),
                    "strait": g(r"\bstrait\s*=\s*(\w+)"),
                    "entity": g(r'entity_constructed\s*=\s*\{\s*"?([\w.]+)'),
                    "locator": g(r'\blocator\s*=\s*"?([\w.]+)'),
                    "buildable": not re.search(r"\bbuildable\s*=\s*no\b", body)
                    and not re.search(r"possible\s*=\s*\{\s*always\s*=\s*no\s*\}", body),
                    "pmg": g(r"production_method_groups\s*=\s*\{\s*(\w+)"),
                    "file": self.p.rel_path(path).replace(os.sep, "/"),
                }
            )
        return out

    @staticmethod
    def _find_kv(t, b, key):
        """(start of the line, end of the value) of `key = value` directly inside block b, or None.
        A { } value is followed to its closing brace, however many lines it has."""
        lo, hi = te.inner(b)
        for m in re.finditer(r"^[ \t]*" + re.escape(key) + r"\s*\??=\s*", t[lo:hi], re.M):
            s = lo + m.start()
            if te.depth_at(t, lo, s) != 0:
                continue
            v = lo + m.end()
            if t[v] == "{":
                e = te.match_close(t, v) + 1
            else:
                e = v + len(re.match(r"\S+", t[v:]).group())
            return s, e
        return None

    @classmethod
    def _set_line(cls, t, b, key, value, after=None):
        """Set `key = value` directly inside block b (replacing the old value, or added after the `after` line)."""
        hit = cls._find_kv(t, b, key)
        if hit:
            s, e = hit
            ind = re.match(r"[ \t]*", t[s:]).group()
            old = re.match(r"[ \t]*#[^\n]*map editor[^\n]*", t[e:])  # an old note from a hand-made trial
            if old:
                e += old.end()
            return t[:s] + f"{ind}{key} = {value}" + t[e:]
        lo, hi = te.inner(b)
        kids = re.search(r"^([ \t]+)\S", t[lo:hi], re.M)
        ind = kids.group(1) if kids else te.indent_at(t, b["start"]) + te.step(t)
        pos = None
        if after:
            ha = cls._find_kv(t, b, after)
            if ha:
                pos = t.find("\n", ha[1]) + 1
        if pos is None:
            pos = t.find("\n", lo) + 1
        return t[:pos] + f"{ind}{key} = {value}\n" + t[pos:]

    @classmethod
    def _drop_line(cls, t, b, key):
        hit = cls._find_kv(t, b, key)
        if not hit:
            return t
        s, e = hit
        m = re.match(r"[ \t]*(#[^\n]*)?\n?", t[e:])
        return t[:s] + t[e + m.end() :]

    def _set_loc(self, key, name):
        """A shown name: changed in place where the mod already has the key, else in the editor's names file."""
        for path in self._loc_files():
            t = self._read(path)
            m = re.search(r"^([ \t]*" + re.escape(key) + r':\d*\s*")([^"\n]*)(")', t, re.M)
            if m:
                if m.group(2) != name:
                    t = self.text(path)
                    m = re.search(r"^([ \t]*" + re.escape(key) + r':\d*\s*")([^"\n]*)(")', t, re.M)
                    self.put(path, t[: m.start(2)] + name.replace('"', "'") + t[m.end(2) :])
                    self.note(
                        f'Shown name of {key}: "{m.group(2)}" → "{name}" ({os.path.relpath(path, self.p.mod).replace(os.sep, "/")}).'
                    )
                self.p.loc[key] = name
                return
        self.name_set("strait_names", key, name)

    def _loc_files(self):
        out = []
        base = os.path.join(self.p.mod, "localization", "english")
        for dirpath, _, files in os.walk(base):
            out += [os.path.join(dirpath, f) for f in sorted(files) if f.endswith(".yml")]
        return out

    def _op_canal_building(self, op):
        """{"building": key of an existing building, or "new": {"key", "name"}; "strait"; "canal" (route key, for the
        model); "state"; "buildable"; "name" (shown name); "built": {"country", "pm"} or null}."""
        state = (op.get("state") or "").upper()
        if state and state not in self.region_path:
            raise EditError(f"There's no state called {state}.")
        blds = self.canal_buildings()
        key = op.get("building")
        new = op.get("new")
        if new:
            key = (new.get("key") or "").strip()
            if not re.fullmatch(r"building_[a-z0-9_]+", key):
                raise EditError(
                    "A new building's key looks like building_st_lawrence_canal (small letters, numbers and _)."
                )
            if key in blds:
                raise EditError(f"There's already a building called {key}.")
            if not state:
                raise EditError("Pick the state the canal is in.")
            mp = self.mod_file(self.naming.file("canal_buildings"))
            t = self.text(mp)
            if not t.strip():
                t = self.naming.note("canal_buildings")
            pmg = op.get("pmg") or self._default_pmg()
            t = (
                t.rstrip("\n")
                + ("\n\n" if t.strip() else "")
                + (
                    f'{key} = {{\n\tbuilding_group = bg_canals\n\ticon = "gfx/interface/icons/building_icons/kiel_canal.dds"\n'
                    f"\texpandable = no\n\tdownsizeable = no\n\tunique = yes\n\trequired_construction = construction_cost_canal\n\n"
                    f"\tai_value = 50000\n\n\tpotential = {{\n\t\tstate_region = s:{state}\n\t}}\n\n\tpossible = {{\n\t\talways = no\n\t}}\n\n"
                    f"\tentity_not_constructed = {{ }}\n\tentity_under_construction = {{ }}\n\tentity_constructed = {{ }}\n\n"
                    f"\tcity_gfx_interactions = {{\n\t\tclear_collision_mesh_area = yes\n\t\tclear_size_area = no\n\t}}\n\n"
                    f"\tproduction_method_groups = {{\n\t\t{pmg}\n\t}}\n\n"
                    f'\tbackground = "gfx/interface/icons/building_icons/backgrounds/building_panel_bg_harbour.dds"\n}}\n'
                )
            )
            self.put(mp, t)
            self.note(
                f"New canal building {key} in {self.naming.file('canal_buildings').replace(os.sep, '/')} (production methods {pmg})."
            )
            blds = self.canal_buildings()
            if key not in blds:  # a brand-new file isn't listed by folder_files yet
                t = self.text(mp)
                blds[key] = (mp, t, te.child(t, 0, len(t), key))
        if key not in blds:
            raise EditError(f"There's no canal building called {key}.")
        path, _, _ = blds[key]
        t = self.text(path)
        b = te.child(t, 0, len(t), key)
        what = []
        strait = op.get("strait")
        if strait:
            if strait not in self.strait_defs():
                raise EditError(f"There's no strait or canal called {strait}.")
            t = self._set_line(t, b, "strait", strait, after="building_group")
            what.append(f"opens {strait}")
        canal = op.get("canal")
        if canal:
            r = self.canal_routes().get(canal)
            if not r:
                raise EditError(f"The canal {canal} has no planned route and model yet (Canal route box).")
            b = te.child(t, 0, len(t), key)
            t = self._set_line(
                t, b, "entity_constructed", '{ "' + r["entity"] + '" }', after="entity_under_construction"
            )
            b = te.child(t, 0, len(t), key)
            t = self._set_line(t, b, "locator", '"' + r["locator"] + '"', after="entity_constructed")
            what.append(f"model {r['entity']} at {r['locator']}")
        if "buildable" in op and state:
            b = te.child(t, 0, len(t), key)
            if op["buildable"]:
                t = self._drop_line(t, b, "buildable")
                b = te.child(t, 0, len(t), key)
                t = self._set_line(
                    t, b, "potential", f"{{ state_region = s:{state} }}", after="required_construction"
                )
                b = te.child(t, 0, len(t), key)
                t = self._set_line(
                    t,
                    b,
                    "possible",
                    f"{{ owner ?= {{ owns_entire_state_region = {state} }} }}",
                    after="potential",
                )
                what.append(f"can be built in {self.p.state_name(state)} by a country owning all of it")
            else:
                if not re.search(r"^\s*buildable\s*=\s*no\b", t[b["open"] : b["close"]], re.M):
                    t = self._set_line(t, b, "buildable", "no", after="expandable")
                b = te.child(t, 0, len(t), key)
                hit = self._find_kv(t, b, "possible")
                if not hit or re.sub(r"\s+", " ", t[hit[0] : hit[1]]).strip() != "possible = { always = no }":
                    t = self._set_line(t, b, "possible", "{ always = no }", after="potential")
                what.append("can't be built in game")
        self.put(path, t)
        if op.get("name"):
            self._set_loc(key, op["name"].strip())
        built = op.get("built")
        if built:
            if not state:
                raise EditError("Pick the state where it stands at the start.")
            tag = (built.get("country") or "").upper()
            owner_tags = {o for pid, o in self.powner.items() if self.pstate.get(pid) == state}
            if tag not in owner_tags:
                raise EditError(
                    f"{tag or 'That country'} owns no land in {self.p.state_name(state)} at the start."
                )
            pm = built.get("pm") or self._default_pm(t, te.child(t, 0, len(t), key))
            files = self.building_files_with(state)
            if not files:
                raise EditError(f"No start-up building history mentions {self.p.state_name(state)}.")
            hp = files[0]
            already = [x for x in files if self._built_in(x, state, key)]
            if already:
                what.append(f"already built at the start in {os.path.basename(already[0])}")
            else:
                ht = self.text(hp)
                eq = "=" if re.search(r"create_building=\{", ht) else " = "
                blk = (
                    f'create_building{eq}{{\n\tbuilding{eq}"{key}"\n\tadd_ownership{eq}{{\n\t\tcountry{eq}{{\n'
                    f'\t\t\tcountry{eq}"c:{tag}"\n\t\t\tlevels{eq}1\n\t\t}}\n\t}}\n\treserves{eq}1\n'
                    f'\tactivate_production_methods{eq}{{ "{pm}" }}\n}}\n'
                )
                self.building_add(hp, state, tag, key, blk)
                what.append(
                    f"built at the start (level 1, {tag}, {pm}) in {os.path.relpath(hp, self.p.mod if self.p.source(hp) == 'mod' else self.p.game).replace(os.sep, '/')}"
                )
        self.note(f"{key}: " + "; ".join(what) + ".")

    def _built_in(self, path, state, key):
        """True if path's start-up history builds key in state."""
        t = self.text(path)
        sb = self.state_block(t, self.top_block(t), state)
        return (
            bool(sb)
            and re.search(r'building\s*=\s*"?' + re.escape(key) + r'"?(\s|$)', t[sb["open"] : sb["close"]])
            is not None
        )

    def _default_pmg(self):
        for path in self.p.folder_files("common/production_method_groups"):
            t = self._read(path)
            for k in ("pmg_canal_minor", "pmg_canal"):
                if re.search(r"^" + k + r"\s*=", t, re.M):
                    return k
        return "pmg_canal"

    def _default_pm(self, t, b):
        """The first production method of the building's first group."""
        m = re.search(r"production_method_groups\s*=\s*\{\s*(\w+)", t[b["open"] : b["close"]])
        if not m:
            return "pm_canal"
        for path in self.p.folder_files("common/production_method_groups"):
            pt = self._read(path)
            g = te.child(pt, 0, len(pt), m.group(1))
            if g:
                pm = re.search(r"production_methods\s*=\s*\{\s*(\w+)", pt[g["open"] : g["close"]])
                if pm:
                    return pm.group(1)
        return "pm_canal"

    # ---------- Blender ----------

    @staticmethod
    def canal_mesh_name(name):
        """Deterministic Paradox mesh-settings base name matching engine/blender/make_path_canal.py."""
        stem = (name or "custom_canal").strip()
        if stem.startswith("m_"):
            stem = stem[2:]
        return f"m_{stem}"

    def _asset_text(self, name):
        base = self.canal_mesh_name(name)
        stone = f"{base}_stone"
        water = f"{base}_water"
        return (
            f"# Canal model built along a planned route by the map editor (Blender, make_path_canal.py).\n"
            f"# Built around its locator (no turn); uses the game's Kiel canal textures; both parts stick to the ground.\n"
            f'pdxmesh = {{\n\tname = "{name}_mesh"\n\tfile = "{name}.mesh"\n\n'
            f'\tmeshsettings = {{\n\t\tname = "{stone}"\n\t\tindex = 0\n'
            f'\t\ttexture_diffuse = "kielcanal_structure_diffuse.dds"\n\t\ttexture_normal = "kielcanal_structure_normal.dds"\n'
            f'\t\ttexture_specular = "kielcanal_structure_properties.dds"\n\t\tshader = "standard"\n'
            f'\t\tshader_file = "gfx/FX/pdxmesh.shader"\n\t\tadditional_shader_defines = {{ "PDX_MESH_SNAP_VERTICES_TO_TERRAIN" }}\n\t}}\n\n'
            f'\tmeshsettings = {{\n\t\tname = "{water}"\n\t\tindex = 0\n\t\ttexture_diffuse = "nodiffuse.dds"\n'
            f'\t\ttexture_normal = "nonormal.dds"\n\t\ttexture_specular = "nospec.dds"\n\t\tshader = "water_canal"\n'
            f'\t\tshader_file = "gfx/FX/pdxwater.shader"\n\t\tsubpass = Water\n\t\tshadow_shader = ""\n\t}}\n}}\n\n'
            f'entity = {{\n\tname = "{name}_entity"\n\tpdxmesh = "{name}_mesh"\n}}\n'
        )

    def _blender_mesh(self, name, curve, centre, width, gates):
        """The .mesh bytes, from Blender (cached by route and settings, so replaying edits is quick)."""
        exe = detect_blender()
        if not exe:
            raise EditError(
                "No Blender set up: put the path of blender.exe in Mod settings (Blender, optional), "
                "or use one of the game's models (Kiel, Suez or Panama)."
            )
        if not os.path.isfile(settings.CANAL_SCRIPT):
            raise EditError(f"Bundled Blender canal script is missing: {settings.CANAL_SCRIPT}")
        kiel = self.p.file(MODELS["kiel"][3])
        if not kiel or not os.path.isfile(kiel):
            raise EditError(
                "Could not find Victoria 3's reference Kiel canal mesh needed for Blender materials."
            )
        cx, cz = centre
        map_h = self.p.map_h
        data = {
            "centre": [cx, cz],
            "points": [[round(x - cx, 3), round(game_z(y, map_h) - cz, 3)] for x, y in curve],
            "length": route_length(curve),
        }
        sig = hashlib.sha1(json.dumps([data, width, gates, name]).encode()).hexdigest()[:16]
        os.makedirs(settings.CACHE, exist_ok=True)
        out = os.path.join(settings.CACHE, f"canal_{sig}.mesh")
        if not os.path.isfile(out):
            pj = os.path.join(settings.CACHE, f"canal_{sig}.json")
            with open(pj, "w", encoding="utf-8") as f:
                json.dump(data, f)
            r = subprocess.run(
                [
                    exe,
                    "-b",
                    "--python",
                    settings.CANAL_SCRIPT,
                    "--",
                    kiel,
                    pj,
                    out,
                    str(gates),
                    str(width),
                    name,
                ],
                capture_output=True,
                text=True,
                timeout=600,
            )
            combined = (r.stderr or "") + "\n" + (r.stdout or "")
            if "VIC3MAP_ERROR: MISSING_IO_PDX_MESH" in combined:
                raise EditError(
                    "Blender is installed, but the free Paradox Mesh add-on (io_pdx_mesh) is missing. "
                    "Install 'IO PDX Mesh' in Blender (Edit -> Preferences -> Get Extensions) and try again."
                )
            if "VIC3MAP_ERROR: MISSING_KIEL_MATERIALS" in combined:
                raise EditError(
                    "The Kiel canal reference mesh did not contain the expected stone/water materials."
                )
            if r.returncode or not os.path.isfile(out):
                raise EditError("Blender couldn't build the model: " + combined.strip()[-600:])
        with open(out, "rb") as f:
            return f.read()


def detect_blender():
    """Find configured or auto-detected Blender executable across Windows, macOS, and Linux."""
    configured = (settings.get("blender") or "").strip()
    if configured and os.path.isfile(configured):
        return configured
    found = shutil.which("blender")
    if found and os.path.isfile(found):
        return found
    candidates = []
    if sys.platform == "win32":
        for base in (r"C:\Program Files\Blender Foundation", r"C:\Program Files (x86)\Blender Foundation"):
            candidates += sorted(glob.glob(os.path.join(base, "Blender *", "blender.exe")), reverse=True)
    elif sys.platform == "darwin":
        candidates.append("/Applications/Blender.app/Contents/MacOS/Blender")
    else:
        candidates += ["/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender"]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def blender_status():
    """Read-only preflight status for Blender and the bundled canal script."""
    configured = (settings.get("blender") or "").strip()
    exe = detect_blender()
    script_ok = os.path.isfile(settings.CANAL_SCRIPT)
    if exe:
        source = "configured" if (configured and os.path.normcase(exe) == os.path.normcase(configured)) else "auto"
    else:
        source = None
    return {
        "configured": configured or None,
        "executable": exe,
        "blender": exe or "",
        "source": source,
        "ready": bool(exe and script_ok),
        "script": settings.CANAL_SCRIPT,
        "script_exists": script_ok,
    }


# ---------- what each edit is called, and its test card steps ----------


def describe_canal_building(p, op):
    who = op.get("building") or (op.get("new") or {}).get("key")
    return (
        f"Canal building {who}"
        + (f" for {op['strait']}" if op.get("strait") else "")
        + (f" (built for {op['built'].get('country')} at the start)" if op.get("built") else "")
    )


def card_canal_building(c, op):
    b = op.get("building") or (op.get("new") or {}).get("key")
    if op.get("built"):
        c.add(
            f"Open the buildings of the state with the canal: {b} should be there already, owned by {c.cname(op['built'].get('country'))}."
        )
    else:
        c.add(f"Open the buildings of the state with the canal: {b} should be in the list you can build.")


def describe_canal_model(p, op):
    return f"Canal route and model for {op.get('key')} ({op.get('model', 'kiel')}, {len(op.get('points') or [])} points)"


def card_canal_model(c, op):
    c.add(
        f"Find the canal {op.get('key')}: its 3D model should run along the planned route, with no gap at either end."
    )


def describe_canal_model_remove(p, op):
    return f"Remove the canal route and model of {op.get('key')}"


def card_canal_model_remove(c, op):
    c.add(f"The canal model of {op.get('key')} should be gone.")


EDITS = [
    Edit(
        "canal_building",
        apply=CanalOps._op_canal_building,
        describe=describe_canal_building,
        card=card_canal_building,
    ),
    Edit("canal_model", apply=CanalOps._op_canal_model, describe=describe_canal_model, card=card_canal_model),
    Edit(
        "canal_model_remove",
        apply=CanalOps._op_canal_model_remove,
        describe=describe_canal_model_remove,
        card=card_canal_model_remove,
    ),
]


def _canals_route(r):
    ws = r.ws
    return {
        "buildings": ws.canal_buildings_info(),
        "routes": ws.canal_routes(),
        "straits": sorted(ws.strait_defs()),
    }


def _canal_routes_route(r):
    return {"routes": r.ws.canal_routes()}


def _canal_suggest_route(r):
    q = r.q

    def f(k, d=None):
        val = q.get(k)
        if val in (None, ""):
            if d is None:
                raise EditError(f"Missing required coordinate parameter: {k}")
            return d
        try:
            return float(val)
        except ValueError as e:
            raise EditError(f"Invalid numeric parameter {k}={val!r}") from e

    return suggest_route(
        r.p, f("x1"), f("y1"), f("x2"), f("y2"), f("hill", 1.0), f("pull", 3.0), f("clear", 4.0)
    )


def _blender_status_route(r):
    return blender_status()


ROUTES = [
    Route("/api/edit/canals", _canals_route, workspace=True),
    # read by the map on any mod: a mod that can't be edited just has no planned routes
    Route("/api/canal/routes", _canal_routes_route, workspace=True, not_editable={"routes": {}}),
    Route("/api/canal/suggest", _canal_suggest_route),
    Route("/api/blender/status", _blender_status_route, project=False),
]
