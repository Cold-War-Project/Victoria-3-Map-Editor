"""City layout, building scale, growth caps, road-avoidance scoring & road/railway ribbon width.

Edits strictly verified Victoria 3 text files (no binary hacks, never copying full vanilla 00_graphics.txt):
  - common/defines/<prefix>map_editor_graphics.txt (or an existing higher-sorting mod defines file):
      NCities.MESH_SCALE, GRID_SCALE, NUM_GRID_LAYOUTS, *_ROAD_DISTANCE_BIAS
      NGraphics.CELL_SCORE_ROAD_PENALTY, DYNAMIC_TERRAIN_ROAD_WIDTH
  - gfx/map/spline_network/spline_styles/00_default.txt:
      width for land splines (railroad, dirtroad, pavedroad, pavedroadsandstone, undeveloped)
  - gfx/map/city_data/city_types/*.txt:
      min_residential_buildings, max_residential_buildings, max_residence_points,
      rich/mid/poor/building_offsets { position, rotation }

Ops:
  {"op": "city_scale", "defines": {"MESH_SCALE": 0.5, "GRID_SCALE": 0.6, ...},
   "spline_widths": {"railroad": 1.2, ...}}
  {"op": "city_type_growth", "keys": ["default_city"] | "apply_to_type": "city",
   "min_residential_buildings": 2, "max_residential_buildings": 120, "max_residence_points": 180,
   "offsets": {"mid_building_offsets": {"position": 0.05, "rotation": 5.0}}}
"""

import os
import re
import threading

from . import pdx
from . import textedit as te
from .errors import EditError
from .registry import Edit, Route

_CL_CACHE_LOCK = threading.Lock()
_CL_CACHE = {}

SPLINE_STYLES_REL = os.path.join("gfx", "map", "spline_network", "spline_styles", "00_default.txt")
CITY_TYPES_DIR = "gfx/map/city_data/city_types"
DEFINES_DIR = "common/defines"

# (section, default, min, max, is_int)
DEFINE_SPECS = {
    "MESH_SCALE": ("NCities", 1.0, 0.1, 3.0, False),
    "GRID_SCALE": ("NCities", 1.1, 0.2, 3.0, False),
    "NUM_GRID_LAYOUTS": ("NCities", 16, 1, 64, True),
    "CELL_SCORE_ROAD_PENALTY": ("NGraphics", 10.0, 0.0, 100.0, False),
    "CITY_ROAD_DISTANCE_BIAS": ("NCities", -1.0, -5.0, 5.0, False),
    "PORT_ROAD_DISTANCE_BIAS": ("NCities", -1.0, -5.0, 5.0, False),
    "FARM_ROAD_DISTANCE_BIAS": ("NCities", 0.25, -5.0, 5.0, False),
    "MINE_ROAD_DISTANCE_BIAS": ("NCities", 0.25, -5.0, 5.0, False),
    "WOOD_ROAD_DISTANCE_BIAS": ("NCities", 0.25, -5.0, 5.0, False),
    "DYNAMIC_TERRAIN_ROAD_WIDTH": ("NGraphics", 2.5, 0.5, 10.0, False),
}

LAND_SPLINE_STYLES = (
    "railroad",
    "dirtroad",
    "pavedroad",
    "pavedroadsandstone",
    "undeveloped",
)
SPLINE_WIDTH_BOUNDS = (0.3, 6.0)

OFFSET_BLOCKS = (
    "rich_building_offsets",
    "mid_building_offsets",
    "poor_building_offsets",
    "building_offsets",
)

PRESETS = {
    "vanilla": {
        "label": "Vanilla Defaults",
        "defines": {
            "GRID_SCALE": 1.1,
            "MESH_SCALE": 1.0,
            "CITY_ROAD_DISTANCE_BIAS": -1.0,
            "PORT_ROAD_DISTANCE_BIAS": -1.0,
            "CELL_SCORE_ROAD_PENALTY": 10.0,
        },
        "spline_widths": {k: 2.0 for k in LAND_SPLINE_STYLES},
    },
    "dense_slim": {
        "label": "Dense Cities & Slim Rails",
        "defines": {
            "GRID_SCALE": 0.6,
            "MESH_SCALE": 0.5,
            "CITY_ROAD_DISTANCE_BIAS": 0.75,
            "PORT_ROAD_DISTANCE_BIAS": 0.75,
            "CELL_SCORE_ROAD_PENALTY": 25.0,
        },
        "spline_widths": {k: 1.2 for k in LAND_SPLINE_STYLES},
    },
    "ultra_compact": {
        "label": "Ultra-Compact Metropolises",
        "defines": {
            "GRID_SCALE": 0.45,
            "MESH_SCALE": 0.4,
            "CITY_ROAD_DISTANCE_BIAS": 1.25,
            "PORT_ROAD_DISTANCE_BIAS": 1.25,
            "CELL_SCORE_ROAD_PENALTY": 40.0,
        },
        "spline_widths": {k: 1.0 for k in LAND_SPLINE_STYLES},
    },
}


def _fmt_num(val, is_int=False):
    if is_int:
        return str(int(round(val)))
    s = f"{float(val):.4f}".rstrip("0").rstrip(".")
    return s if "." in s else s + ".0"


def _rel_display(p, path):
    for root in [p.mod] + list(getattr(p, "base_mods", [])) + [p.game]:
        if not root:
            continue
        try:
            rel = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
            if not rel.startswith(".."):
                return rel.replace("\\", "/")
        except ValueError:
            continue
    return path.replace("\\", "/")


def _validate_num(name, raw, lo, hi, is_int=False):
    try:
        v = float(raw)
    except (TypeError, ValueError) as e:
        raise EditError(f"{name} must be a number (got {raw!r}).") from e
    if is_int:
        if v != int(v):
            raise EditError(f"{name} must be a whole number (got {raw!r}).")
        v = int(v)
    if v < lo or v > hi:
        raise EditError(f"{name} must be between {lo:g} and {hi:g} (got {raw!r}).")
    return v


def read_city_layout(p):
    """Read effective city defines (with winning alphabetical source_file), spline widths, and city types."""
    cache_key = (id(p), id(p.vfs))
    with _CL_CACHE_LOCK:
        hit = _CL_CACHE.get(cache_key)
        if hit is not None:
            return hit
    # 1. Defines (loaded in alphabetical order by Paradox: later files win)
    defines = {}
    for key, (section, default, lo, hi, is_int) in DEFINE_SPECS.items():
        defines[key] = {
            "section": section,
            "value": default,
            "vanilla": default,
            "min": lo,
            "max": hi,
            "is_int": is_int,
            "source_file": None,
            "source": "default",
            "path": None,
        }
    for path in p.folder_files(DEFINES_DIR):
        try:
            tree = p.parse_file(path)
        except Exception:
            continue
        src = p.source(path)
        rel = _rel_display(p, path)
        for sec_name, block in tree.items():
            if sec_name not in ("NCities", "NGraphics") or not isinstance(block, pdx.Block):
                continue
            for k, v in block.items():
                if k not in DEFINE_SPECS or DEFINE_SPECS[k][0] != sec_name:
                    continue
                try:
                    num = int(float(v)) if DEFINE_SPECS[k][4] else float(v)
                except (TypeError, ValueError):
                    continue
                defines[k]["value"] = num
                defines[k]["source_file"] = rel
                defines[k]["source"] = src
                defines[k]["path"] = path

    # 2. Spline widths from gfx/map/spline_network/spline_styles/00_default.txt
    spline_widths = {}
    sp_path = p.file(SPLINE_STYLES_REL)
    if sp_path:
        try:
            tree = p.parse_file(sp_path)
        except Exception:
            tree = pdx.Block()
        for style in LAND_SPLINE_STYLES:
            blk = tree.get(style)
            w = 2.0
            if isinstance(blk, pdx.Block):
                sp = blk.get("spline")
                if isinstance(sp, pdx.Block) and sp.get("width") is not None:
                    try:
                        w = float(sp.get("width"))
                    except (TypeError, ValueError):
                        pass
            spline_widths[style] = {
                "value": w,
                "vanilla": 2.0,
                "min": SPLINE_WIDTH_BOUNDS[0],
                "max": SPLINE_WIDTH_BOUNDS[1],
            }
    else:
        for style in LAND_SPLINE_STYLES:
            spline_widths[style] = {
                "value": 2.0,
                "vanilla": 2.0,
                "min": SPLINE_WIDTH_BOUNDS[0],
                "max": SPLINE_WIDTH_BOUNDS[1],
            }

    # 3. City types from gfx/map/city_data/city_types/*.txt
    city_map = {}
    for path in p.folder_files(CITY_TYPES_DIR):
        try:
            tree = p.parse_file(path)
        except Exception:
            continue
        rel = _rel_display(p, path)
        src = p.source(path)
        for key, body in tree.items():
            if not key or not isinstance(body, pdx.Block):
                continue
            ctype = str(body.get("city_type") or "city")
            offsets = {}
            for ob in OFFSET_BLOCKS:
                blk = body.get(ob)
                if isinstance(blk, pdx.Block):
                    try:
                        pos = float(blk.get("position", 0.0))
                    except (TypeError, ValueError):
                        pos = 0.0
                    try:
                        rot = float(blk.get("rotation", 0.0))
                    except (TypeError, ValueError):
                        rot = 0.0
                    offsets[ob] = {"position": pos, "rotation": rot}

            def _int_field(fname, default, _body=body):
                raw = _body.get(fname)
                try:
                    return int(float(raw)) if raw is not None else default
                except (TypeError, ValueError):
                    return default

            city_map[key] = {
                "key": key,
                "city_type": ctype,
                "file": rel,
                "path": path,
                "source": src,
                "min_residential_buildings": _int_field("min_residential_buildings", 2),
                "max_residential_buildings": _int_field("max_residential_buildings", 150),
                "max_residence_points": _int_field("max_residence_points", 200),
                "offsets": offsets,
            }

    city_types = sorted(city_map.values(), key=lambda c: (c["city_type"], c["key"].lower()))
    res = {
        "defines": {
            k: {fk: fv for fk, fv in d.items() if fk != "path"} for k, d in defines.items()
        },
        "spline_widths": spline_widths,
        "spline_styles_file": _rel_display(p, sp_path) if sp_path else SPLINE_STYLES_REL.replace("\\", "/"),
        "city_types": [{fk: fv for fk, fv in c.items() if fk != "path"} for c in city_types],
        "presets": PRESETS,
    }
    with _CL_CACHE_LOCK:
        if len(_CL_CACHE) >= 4:
            _CL_CACHE.clear()
        _CL_CACHE[cache_key] = res
    return res


def _set_key_in_block(t, b, key, val_str):
    """Set or insert `key = val_str` inside block `b` (preserving formatting and comments)."""
    lo, hi = te.inner(b)
    body = t[lo:hi]
    m = re.search(r"^([ \t]*" + re.escape(key) + r"\s*=\s*)([^\s#\n]+)", body, re.M)
    if m:
        return t[: lo + m.start(2)] + val_str + t[lo + m.end(2) :]
    ind = te.indent_at(t, b["start"]) + te.step(t)
    cl = te.line_start(t, b["close"])
    return te.replace(t, cl, cl, f"{ind}{key} = {val_str}\n")


class CityLayoutOps:
    def _define_target_file(self, key, section, existing_winners):
        """Pick which active-mod defines file should hold `key` so Paradox alphabetical loading always applies it.

        If the mod OR a base mod already defines `key` in a file whose filename sorts AFTER our default
        `graphics_defines` file (e.g. `zz_custom_graphics.txt`), edit its active-mod copy (`mod_twin`)
        so our change overrides it cleanly without ever mutating a base mod!
        """
        default_rel = self.naming.file("graphics_defines")
        default_abs = os.path.join(self.p.mod, default_rel)
        default_bn = os.path.basename(default_abs).lower()
        winner = existing_winners.get(key)
        if winner and (
            self.p.source(winner) == "mod" or os.path.basename(winner).lower() >= default_bn
        ):
            return self.mod_twin(winner), False
        return default_abs, True

    def _current_mod_define_winners(self):
        """{define_key: file_path} for defines set in mod or base_mod files (highest alphabetical wins)."""
        winners = {}
        paths = self.p.folder_files(DEFINES_DIR)
        for path in paths:
            src = self.p.source(path)
            if src not in ("mod", "base_mod"):
                continue
            try:
                t = self.text(path) if src == "mod" else self.p.read_text(path)
                tree = pdx.parse(t)
            except Exception:
                continue
            for sec_name, block in tree.items():
                if sec_name not in ("NCities", "NGraphics") or not isinstance(block, pdx.Block):
                    continue
                for k, _v in block.items():
                    if k in DEFINE_SPECS and DEFINE_SPECS[k][0] == sec_name:
                        winners[k] = path
        return winners

    def _op_city_scale(self, op):
        req_defs = op.get("defines") or {}
        req_widths = op.get("spline_widths") or {}
        if not req_defs and not req_widths:
            raise EditError("Give at least one city define or road/railway width to change.")

        # Validate all defines first
        clean_defs = {}
        for k, raw in req_defs.items():
            if k not in DEFINE_SPECS:
                raise EditError(f"Unknown city layout define: {k}.")
            sec, _dflt, lo, hi, is_int = DEFINE_SPECS[k]
            clean_defs[k] = (sec, _validate_num(k, raw, lo, hi, is_int), is_int)

        # Validate all spline widths first
        clean_widths = {}
        for style, raw in req_widths.items():
            if style not in LAND_SPLINE_STYLES:
                raise EditError(
                    f"Unknown land road/railway style: {style}. Allowed: {', '.join(LAND_SPLINE_STYLES)}."
                )
            clean_widths[style] = _validate_num(f"{style} width", raw, *SPLINE_WIDTH_BOUNDS, is_int=False)

        # Apply defines (respecting alphabetical mod defines shadowing!)
        notes = []
        if clean_defs:
            winners = self._current_mod_define_winners()
            by_file = {}
            for k, (sec, val, is_int) in clean_defs.items():
                target_path, is_default = self._define_target_file(k, sec, winners)
                by_file.setdefault((target_path, is_default), []).append((k, sec, val, is_int))

            for (target_path, is_default), items in by_file.items():
                if is_default:
                    rel = self.naming.file("graphics_defines")
                    mp = self.mod_file(rel)
                    t = self.text(mp)
                    if not t.strip():
                        t = self.naming.note("graphics_defines")
                else:
                    mp = target_path
                    t = self.text(mp)

                for k, sec, val, is_int in items:
                    val_str = _fmt_num(val, is_int)
                    b = te.find_block(t, sec)
                    if not b:
                        sep = "\n\n" if t.strip() else ""
                        t = t.rstrip("\n") + f"{sep}{sec} = {{\n\t{k} = {val_str}\n}}\n"
                    else:
                        t = _set_key_in_block(t, b, k, val_str)
                self.put(mp, t)
                rel_disp = _rel_display(self.p, mp)
                notes.append(
                    f"{rel_disp}: " + ", ".join(f"{k}={_fmt_num(val, is_int)}" for k, _s, val, is_int in items)
                )

        # Apply road/railway ribbon widths in spline_styles/00_default.txt
        if clean_widths:
            sp_src = self.p.file(SPLINE_STYLES_REL)
            if not sp_src:
                raise EditError(f"Neither the mod nor the game has {SPLINE_STYLES_REL}.")
            mp = self.mod_twin(sp_src)
            t = self.text(mp)
            for style, w in clean_widths.items():
                sb = te.find_block(t, style)
                if not sb:
                    raise EditError(f"Style {style} not found in {SPLINE_STYLES_REL}.")
                sp = te.child(t, *te.inner(sb), "spline")
                if not sp:
                    raise EditError(f"Style {style} has no spline = {{ }} block.")
                t = _set_key_in_block(t, sp, "width", _fmt_num(w, False))
            if not t.endswith("\n"):
                t += "\n"
            # Preserve clean CRLF endings when copying vanilla spline_styles on Windows mods
            k_mp = os.path.normcase(os.path.abspath(mp))
            if k_mp in self.orig and len(self.orig[k_mp]) > 3 and os.name == "nt":
                self.orig[k_mp][2]["crlf"] = True
            self.put(mp, t)
            self.created_note(mp, "adjusted land road/railway spline widths")
            notes.append(
                "road/rail widths: " + ", ".join(f"{s}={_fmt_num(w)}" for s, w in clean_widths.items())
            )

        self.note("City scale & road width updated (" + "; ".join(notes) + ").")

    def _op_city_type_growth(self, op):
        # Resolve target city type keys
        all_paths = self.p.folder_files(CITY_TYPES_DIR)
        key_to_path = {}
        key_to_type = {}
        for path in all_paths:
            try:
                tree = self.p.parse_file(path)
            except Exception:
                continue
            for k, body in tree.items():
                if k and isinstance(body, pdx.Block):
                    key_to_path[k] = path
                    key_to_type[k] = str(body.get("city_type") or "city")

        keys = list(op.get("keys") or [])
        apply_type = (op.get("apply_to_type") or "").strip().lower()
        if apply_type:
            keys = sorted(k for k, ct in key_to_type.items() if ct.lower() == apply_type)
            if not keys:
                raise EditError(f"No city types of kind {apply_type!r} found in {CITY_TYPES_DIR}.")
        if not keys:
            raise EditError("Pick at least one city style (or choose 'Apply to all of type').")
        missing = [k for k in keys if k not in key_to_path]
        if missing:
            raise EditError("Unknown city type key(s): " + ", ".join(missing) + ".")

        # Validate requested fields
        int_updates = {}
        for fname, lo, hi in (
            ("min_residential_buildings", 0, 500),
            ("max_residential_buildings", 1, 1000),
            ("max_residence_points", 1, 5000),
        ):
            if op.get(fname) is not None:
                int_updates[fname] = _validate_num(fname, op[fname], lo, hi, is_int=True)
        if (
            "min_residential_buildings" in int_updates
            and "max_residential_buildings" in int_updates
            and int_updates["min_residential_buildings"] > int_updates["max_residential_buildings"]
        ):
            raise EditError("min_residential_buildings cannot be greater than max_residential_buildings.")

        raw_offsets = op.get("offsets") or {}
        clean_offsets = {}
        for ob, vals in raw_offsets.items():
            if ob not in OFFSET_BLOCKS:
                raise EditError(f"Unknown offset block: {ob}.")
            if not isinstance(vals, dict):
                raise EditError(f"{ob} must be an object with position and/or rotation.")
            entry = {}
            if vals.get("position") is not None:
                entry["position"] = _validate_num(f"{ob}.position", vals["position"], 0.0, 1.0, False)
            if vals.get("rotation") is not None:
                entry["rotation"] = _validate_num(f"{ob}.rotation", vals["rotation"], 0.0, 360.0, False)
            if entry:
                clean_offsets[ob] = entry

        if not int_updates and not clean_offsets:
            raise EditError("Give at least one growth cap or offset value to change.")

        # Apply edits in place (only copying vanilla files that hold modified keys)
        by_path = {}
        for k in keys:
            by_path.setdefault(key_to_path[k], []).append(k)

        for src_path, klist in by_path.items():
            mp = self.mod_twin(src_path)
            t = self.text(mp)
            for k in klist:
                b = te.find_block(t, k)
                if not b:
                    raise EditError(f"Could not find block {k} in {os.path.basename(mp)}.")
                for fname, val in int_updates.items():
                    b = te.find_block(t, k)
                    t = _set_key_in_block(t, b, fname, str(val))
                for ob, entry in clean_offsets.items():
                    b = te.find_block(t, k)
                    obb = te.child(t, *te.inner(b), ob)
                    if not obb:
                        ind = te.indent_at(t, b["start"]) + te.step(t)
                        s1 = te.step(t)
                        lines = [f"{ind}{ob} = {{"]
                        for ok, ov in entry.items():
                            lines.append(f"{ind}{s1}{ok} = {_fmt_num(ov, False)}")
                        lines.append(f"{ind}}}\n")
                        cl = te.line_start(t, b["close"])
                        t = te.replace(t, cl, cl, "\n".join(lines))
                    else:
                        for ok, ov in entry.items():
                            b = te.find_block(t, k)
                            obb = te.child(t, *te.inner(b), ob)
                            t = _set_key_in_block(t, obb, ok, _fmt_num(ov, False))
            self.put(mp, t)
            self.created_note(mp, f"updated city growth/jitter for {', '.join(klist)}")

        summary_bits = [f"{k}={v}" for k, v in int_updates.items()]
        if clean_offsets:
            summary_bits.append(f"offsets ({', '.join(sorted(clean_offsets))})")
        target_desc = f"all '{apply_type}' city styles ({len(keys)})" if apply_type else ", ".join(keys)
        self.note(f"Updated city growth & jitter for {target_desc}: " + ", ".join(summary_bits) + ".")


# ---------- titles & test card steps ----------


def describe_city_scale(p, op):
    bits = []
    defs = op.get("defines") or {}
    if "MESH_SCALE" in defs:
        bits.append(f"building scale {defs['MESH_SCALE']}")
    if "GRID_SCALE" in defs:
        bits.append(f"grid scale {defs['GRID_SCALE']}")
    if op.get("spline_widths"):
        bits.append("road/rail widths")
    return "City scale & road width" + (f" ({', '.join(bits)})" if bits else "")


def card_city_scale(c, op):
    c.add(
        "Zoom in on a dense city province with a railway nearby, select the province, open the debug console (~), "
        "and run `Cities.DrawDebugLines`. Verify the city grid spacing, building scale, road/railway strip width, "
        "and that buildings keep clear of railway tracks."
    )


def describe_city_type_growth(p, op):
    if op.get("apply_to_type"):
        return f"City growth & jitter for all {op['apply_to_type']} styles"
    keys = op.get("keys") or []
    return f"City growth & jitter ({', '.join(keys[:3])}{'…' if len(keys) > 3 else ''})"


def card_city_type_growth(c, op):
    c.add(
        "Select a dense city using the edited city style, open the debug console (~), and run "
        "`Cities.DrawDebugLines` to verify residential building count, sprawl footprint, and in-cell alignment."
    )


EDITS = [
    Edit("city_scale", apply=CityLayoutOps._op_city_scale, describe=describe_city_scale, card=card_city_scale),
    Edit(
        "city_type_growth",
        apply=CityLayoutOps._op_city_type_growth,
        describe=describe_city_type_growth,
        card=card_city_type_growth,
    ),
]


def _city_layout_route(r):
    return read_city_layout(r.p)


ROUTES = [
    Route("/api/edit/city_layout", _city_layout_route, workspace=False),
]
