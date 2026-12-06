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

import numpy as np
from PIL import Image

from . import pdx, settings
from .coords import MAP_H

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
    parts = []
    for rel in ("map_data/heightmap.png", "map_data/rivers.png"):
        f = p.file(rel)
        parts.append(f"{f}|{os.path.getmtime(f) if f else 0}")
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:16]


def heights(p):
    """The height map shrunk to the province map's size (mean of each 2 x 2), as float32."""
    np, Image = _np()
    hm = np.array(Image.open(p.file("map_data/heightmap.png")))
    H2, W2 = hm.shape
    H, W = H2 // 2, W2 // 2
    out = np.empty((H, W), np.float32)
    for y in range(0, H, 512):  # in strips, so it never needs much memory
        y1 = min(H, y + 512)
        s = hm[y * 2 : y1 * 2, : W * 2].astype(np.uint32).reshape(y1 - y, 2, W, 2).sum((1, 3))
        out[y:y1] = s / 4.0
    return out


def rivers(p):
    np, Image = _np()
    return np.array(Image.open(p.file("map_data/rivers.png")))


def _cached(p, name):
    os.makedirs(settings.CACHE, exist_ok=True)
    return os.path.join(settings.CACHE, f"{_key(p)}_{name}")


def relief_png(p):
    """PNG bytes of the shaded relief with rivers (map size). Cached on disk."""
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
    with open(path, "wb") as f:
        f.write(data)
    return data


def height_bin(p):
    """Heights at a quarter of the map's size (each value = mean of a 4 x 4 map-pixel square), as
    little-endian uint16 bytes, for the viewer's hover read-out. Cached."""
    path = _cached(p, "height4.bin")
    if os.path.isfile(path):
        with open(path, "rb") as f:
            return f.read()
    np, _ = _np()
    h = heights(p)
    H, W = h.shape
    q = h[: H // 4 * 4, : W // 4 * 4].reshape(H // 4, 4, W // 4, 4).mean((1, 3))
    data = np.clip(q, 0, 65535).astype("<u2").tobytes()
    with open(path, "wb") as f:
        f.write(data)
    return data


POS_RE = re.compile(r"\bid\s*=\s*(\d+)[^{}]*?position\s*=\s*\{\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", re.S)


def towns(p, map_height=MAP_H):
    """Town pictures (city locators): [{state, name, x, y}] in map pixels (y from the top)."""
    ids = {}
    for k, s in p.states.items():
        if str(s.get("id") or "").isdigit():
            ids[int(s["id"])] = k
    seen = {}
    for path in p.folder_files("gfx/map/map_object_data"):
        if not os.path.basename(path).endswith("locators_city.txt"):
            continue
        t = pdx.read_text(path)
        for m in POS_RE.finditer(t):
            i, x, z = int(m.group(1)), float(m.group(2)), float(m.group(4))
            if x < 0 or i not in ids:
                continue
            key = ids[i]
            seen[key] = {
                "state": key,
                "name": _town_name(p, key),
                "x": round(x, 2),
                "y": round(map_height - z, 2),
            }
    return list(seen.values())


def _town_name(p, key):
    hub = p.loc.get(f"HUB_NAME_{key}_city")
    if hub and not hub.startswith("$"):
        return hub
    return p.state_name(key)
