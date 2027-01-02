"""The Terrain map mode: the real ground from the height map, rivers and town pictures.

map_data/heightmap.png   16-bit grey, twice the size of provinces.png (so 2 x 2 height pixels per map pixel)
map_data/rivers.png      palette picture, map size: index < 250 = river (the colour is its width),
                         254 = water, 255 = land
gfx/map/map_object_data/*locators_city.txt   town pictures; position = { x height z }, z counted from
                         the bottom of the map (map pixel y = map height - z)

The relief picture takes a few seconds to make, so it is kept in the editor's cache folder and only
made again when the height map or rivers file changes.
"""

import hashlib
import io
import os
import re
import threading

import numpy as np
from PIL import Image

from . import settings
from .coords import game_z

# land colours by height (the game's valleys are about 5,000, high mountains 25,000 and more)
RAMP = [
    (0, (88, 118, 72)),
    (5000, (104, 136, 80)),
    (8000, (150, 158, 98)),
    (12000, (176, 160, 110)),
    (18000, (150, 120, 90)),
    (26000, (180, 170, 165)),
    (40000, (245, 245, 245)),
]


def _np():
    Image.MAX_IMAGE_PIXELS = None
    return np, Image


def _key(p):
    parts = [f"dim|{p.map_w}x{p.map_h}"]
    for rel in ("map_data/heightmap.png", "map_data/rivers.png", "map_data/heightmap.heightmap"):
        f = p.file(rel)
        parts.append(f"{f}|{os.path.getmtime(f) if f else 0}")
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:16]


_CACHE_LOCK = threading.Lock()


def _write_cache_atomic(path, data):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def heights(p):
    """The height map resampled to the province map's size (map_w x map_h), as float32."""
    np, Image = _np()
    img = Image.open(p.file("map_data/heightmap.png"))
    hm = np.array(img)
    H2, W2 = hm.shape[:2]
    H = p.map_h or (H2 // 2)
    W = p.map_w or (W2 // 2)
    if H2 == H * 2 and W2 == W * 2:
        out = np.empty((H, W), np.float32)
        for y in range(0, H, 512):  # in strips, so it never needs much memory
            y1 = min(H, y + 512)
            s = hm[y * 2 : y1 * 2, : W * 2].astype(np.uint32).reshape(y1 - y, 2, W, 2).sum((1, 3))
            out[y:y1] = s / 4.0
        return out
    if H2 == H and W2 == W:
        return hm.astype(np.float32)
    res = Image.fromarray(hm.astype(np.float32)).resize((W, H), Image.BILINEAR)
    return np.array(res, dtype=np.float32)


def rivers(p):
    np, Image = _np()
    img = Image.open(p.file("map_data/rivers.png"))
    W, H = p.map_w, p.map_h
    if W and H and img.size != (W, H):
        img = img.resize((W, H), Image.NEAREST)
    return np.array(img)


def _cached(p, name):
    os.makedirs(settings.CACHE, exist_ok=True)
    return os.path.join(settings.CACHE, f"{_key(p)}_{name}")


def relief_png(p):
    """PNG bytes of the shaded relief with rivers (map size). Cached on disk."""
    with _CACHE_LOCK:
        path = _cached(p, "relief.png")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
        np, Image = _np()
        h = heights(p)
        riv = rivers(p)
        H, W = h.shape
        # light from the north-west: brighter on slopes that face it
        gy, gx = np.gradient(h)
        shade = np.clip(1.0 + (-gx - gy) * 0.0009, 0.55, 1.45)
        del gx, gy
        xs = np.array([r[0] for r in RAMP], np.float32)
        rgb = np.empty((H, W, 3), np.uint8)
        for c in range(3):
            base = np.interp(h, xs, np.array([r[1][c] for r in RAMP], np.float32))
            rgb[..., c] = np.clip(base * shade, 0, 255).astype(np.uint8)
        del shade
        rv = riv < 250
        rgb[rv] = (40, 110, 210)
        w = riv == 254  # water in the rivers file: drawn darker blue (the viewer also colours sea and lakes)
        rgb[w] = (34, 62, 96)
        img = Image.fromarray(rgb, "RGB")
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        data = buf.getvalue()
        for old in os.listdir(settings.CACHE):  # only one relief kept per map (old ones are deleted)
            if old.endswith("_relief.png") and not old.startswith(_key(p)):
                try:
                    os.remove(os.path.join(settings.CACHE, old))
                except OSError:
                    pass
        _write_cache_atomic(path, data)
        return data


def hillshade_png(p):
    """Neutral greyscale slope hillshade PNG for multiply-blending over Owners/States without darkening flat plains."""
    with _CACHE_LOCK:
        path = _cached(p, "hillshade.png")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
        np, Image = _np()
        h = heights(p)
        riv = rivers(p)
        gy, gx = np.gradient(h)
        # Neutral white (242) on flat terrain so multiply preserves political colours; slopes shade softly 150..255
        gray = np.clip(242.0 + (-gx - gy) * 0.22, 150.0, 255.0).astype(np.uint8)
        del gx, gy
        gray[riv == 254] = 248  # keep ocean/lake water bright and neutral
        gray[riv < 250] = 212   # subtle river crease
        img = Image.fromarray(gray, "L")
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        data = buf.getvalue()
        for old in os.listdir(settings.CACHE):
            if old.endswith("_hillshade.png") and not old.startswith(_key(p)):
                try:
                    os.remove(os.path.join(settings.CACHE, old))
                except OSError:
                    pass
        _write_cache_atomic(path, data)
        return data


def height_bin(p):
    """Heights at a quarter of the map's size (each value = mean of a 4 x 4 map-pixel square), as
    little-endian uint16 bytes, for the viewer's hover read-out. Cached."""
    with _CACHE_LOCK:
        path = _cached(p, "height4.bin")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
        np, _ = _np()
        h = heights(p)
        H, W = h.shape
        q = h[: H // 4 * 4, : W // 4 * 4].reshape(H // 4, 4, W // 4, 4).mean((1, 3))
        data = np.clip(q, 0, 65535).astype("<u2").tobytes()
        _write_cache_atomic(path, data)
        return data


SEA_LEVEL = 4980.0  # Victoria 3 default waterlevel (~3.8 / 50 * 65535)


def _sea_level(p):
    """Parse waterlevel from map_data/heightmap.heightmap if configured, else default SEA_LEVEL."""
    hm_cfg = p.file("map_data/heightmap.heightmap")
    if hm_cfg:
        try:
            txt = p.read_text(hm_cfg)
            m = re.search(r"\bwaterlevel\s*=\s*([\d.]+)", txt, re.I)
            if m:
                wl = float(m.group(1))
                # World-unit waterlevel (e.g. 3.8 out of 50.0) vs raw 16-bit heightmap units
                if wl <= 100.0:
                    m_max = re.search(r"\bmax_height\s*=\s*([\d.]+)", txt, re.I)
                    max_h = float(m_max.group(1)) if m_max else 50.0
                    return (wl / max(1.0, max_h)) * 65535.0
                return wl
        except (OSError, ValueError):
            pass
    return SEA_LEVEL


def shoreline_png(p):
    """Transparent RGBA PNG with a 1px cyan contour along the heightmap sea-level shoreline. Cached."""
    with _CACHE_LOCK:
        path = _cached(p, "shoreline.png")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
        np, Image = _np()
        h = heights(p)
        H, W = h.shape
        water = h <= _sea_level(p)
        if not water.any() or water.all():
            riv = rivers(p)
            water = riv == 254
        # 4-connected shoreline pixels (land/water transition, wrapped east-west)
        edge = np.zeros((H, W), dtype=bool)
        edge |= water != np.roll(water, 1, axis=1)
        edge |= water != np.roll(water, -1, axis=1)
        edge[1:, :] |= water[1:, :] != water[:-1, :]
        edge[:-1, :] |= water[:-1, :] != water[1:, :]
        # Keep strictly the coastal pixel on the water/land boundary (1px crisp line on land edge)
        line = edge & ~water
        if not line.any():
            line = edge
        rgba = np.zeros((H, W, 4), dtype=np.uint8)
        rgba[line] = (64, 214, 255, 225)
        buf = io.BytesIO()
        Image.fromarray(rgba, "RGBA").save(buf, "PNG", compress_level=1)
        data = buf.getvalue()
        for old in os.listdir(settings.CACHE):
            if old.endswith("_shoreline.png") and not old.startswith(_key(p)):
                try:
                    os.remove(os.path.join(settings.CACHE, old))
                except OSError:
                    pass
        _write_cache_atomic(path, data)
        return data


POS_RE = re.compile(r"\bid\s*=\s*(\d+)[^{}]*?position\s*=\s*\{\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", re.S)


def towns(p, map_height=None):
    """Town pictures (city locators): [{state, name, x, y}] in map pixels (y from the top)."""
    if map_height is None:
        map_height = p.map_h
    ids = {}
    for k, s in p.states.items():
        if str(s.get("id") or "").isdigit():
            ids[int(s["id"])] = k
    seen = {}
    for path in p.folder_files("gfx/map/map_object_data"):
        if not os.path.basename(path).endswith("locators_city.txt"):
            continue
        t = p.read_text(path)
        for m in POS_RE.finditer(t):
            i, x, z = int(m.group(1)), float(m.group(2)), float(m.group(4))
            if x < 0 or i not in ids:
                continue
            key = ids[i]
            seen[key] = {
                "state": key,
                "name": _town_name(p, key),
                "x": round(x, 2),
                "y": round(game_z(z, map_height), 2),
            }
    return list(seen.values())


def _town_name(p, key):
    hub = p.loc.get(f"HUB_NAME_{key}_city")
    if hub and not hub.startswith("$"):
        return hub
    return p.state_name(key)
