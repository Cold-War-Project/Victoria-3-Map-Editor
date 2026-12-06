"""Saving a picture of part of the map, so Claude can look at an area (PLAN.md Next list item 7).

Owner's picks (2026-12-05): pictures go in the Map editor's Renders folder; state names, state and country
borders, straits and canals and the naval route lines are drawn on top; command only (no browser button).

    python map.py --mod "My Mod copy" render --states STATE_EGYPT STATE_SINAI --mode seazones
    python map.py --mod "My Mod copy" render --box 3000 1000 4200 1800 --mode owners

Area: the states named (their land, with a margin round it), or a box in map pixels (x0 y0 x1 y1, y counted
from the top, as in the editor's bottom bar), or the whole map.
Modes: provinces, states, owners, seazones (sea zones in their own colours; each coastal land state in a pale
copy of the colour of the sea its ships sail out into, its naval exit), or any map mode from the More… list by
its id (lens:arable, lens:resource:bg_coal_mining …).
Drawn on top: country borders (black), state borders (dark grey), province borders when zoomed in, straits and
canals from adjacencies.csv (gold; canals dashed), the naval routes in spline_network.splnet (blue: sea to sea
solid, port to sea thin), state and sea names, and a key of the countries (owners mode).
It reads the files as saved: edits waiting in the browser's edit list are not in the picture.
"""

import colorsys
import datetime
import hashlib
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import lenses, settings
from .crossings import adjacencies
from .pdx import prov_id
from .splnet import T_COASTAL, T_NAVAL, Splnet

RAMP = [(40, 30, 60), (90, 40, 110), (170, 60, 100), (230, 120, 60), (250, 210, 90), (255, 255, 200)]
SEA, LAKE, NOSTATE = (70, 110, 160), (90, 140, 190), (120, 120, 120)
MODES = ("provinces", "states", "owners", "seazones")


class RenderError(Exception):
    pass


def _hash_col(key, light=False):
    h = int(hashlib.md5(key.encode()).hexdigest()[:8], 16)
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, 0.35 + (h >> 9) % 30 / 100, 0.75 + (h >> 16) % 20 / 100)
    return tuple(int(v * 255) for v in (r, g, b))


def _mix(c, w, f):
    return tuple(int(a * (1 - f) + b * f) for a, b in zip(c, w))


def _font(size):
    for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _province_map(p):
    path = p.file("map_data/provinces.png")
    if not path:
        raise RenderError("The mod and the game have no map_data/provinces.png.")
    a = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
    return (a[..., 0].astype(np.int32) << 16) | (a[..., 1].astype(np.int32) << 8) | a[..., 2]


def _area(p, pm, states, box, margin):
    H, W = pm.shape
    if box:
        x0, y0, x1, y1 = (int(v) for v in box)
        x0, x1 = sorted((max(0, x0), min(W, x1)))
        y0, y1 = sorted((max(0, y0), min(H, y1)))
        if x1 - x0 < 8 or y1 - y0 < 8:
            raise RenderError("That box is too small (or off the map).")
        return x0, y0, x1, y1, f"box {x0} {y0} {x1} {y1}"
    if states:
        keys = []
        for s in states:
            k = (
                s.upper()
                if s.upper() in p.states
                else s.upper()
                if s.upper().startswith("STATE_")
                else "STATE_" + s.upper().replace(" ", "_")
            )
            if k not in p.states:
                raise RenderError(f"There's no state called {s}.")
            keys.append(k)
        cols = np.array([int(x[1:], 16) for k in keys for x in p.states[k]["provinces"]], dtype=np.int32)
        ys, xs = np.nonzero(np.isin(pm, cols))
        if not len(ys):
            raise RenderError("Those states aren't on the map.")
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        pad = max(40, int(max(x1 - x0, y1 - y0) * margin))
        x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
        name = ", ".join(p.state_name(k) for k in keys[:3]) + (f" +{len(keys) - 3}" if len(keys) > 3 else "")
        return int(x0), int(y0), int(x1), int(y1), name
    return 0, 0, W, H, "whole map"


def _lens_colours(p, lid, opt, ids, kind):
    r = lenses.lens(p, lid, opt)
    if not r:
        raise RenderError(
            f"Unknown map mode: {lid}. Modes: {', '.join(MODES)}, or lens:<id> with an id from: "
            + ", ".join(l["id"] for l in lenses.lens_list(p))
        )
    vals = []
    for pid in ids:
        v = None
        if r.get("province_values") and pid in r["province_values"]:
            v = r["province_values"][pid]
        elif r.get("scope") == "province":
            v = r["values"].get(pid)
        else:
            st = p.province_state.get(pid)
            v = r["values"].get(st) if st else None
        vals.append(v)
    out = []
    if r.get("kind") == "ramp":
        nums = np.array([float(v) for v in vals if isinstance(v, (int, float))] or [0.0])
        lo, hi = np.percentile(nums, 5), np.percentile(nums, 95)
        hi = hi if hi > lo else lo + 1
        for v, k in zip(vals, kind):
            if not isinstance(v, (int, float)):
                out.append(SEA if k == "sea" else LAKE if k == "lake" else NOSTATE)
                continue
            f = min(1.0, max(0.0, (float(v) - lo) / (hi - lo))) * (len(RAMP) - 1)
            i = min(int(f), len(RAMP) - 2)
            out.append(_mix(RAMP[i], RAMP[i + 1], f - i))
        title = f"{r.get('title') or lid} (5%-95% range {lo:,.4g} to {hi:,.4g} {r.get('unit') or ''})"
    else:
        cat = {c["value"]: tuple(c["color"]) for c in r.get("categories") or []}
        for v, k in zip(vals, kind):
            out.append(cat.get(v) or (SEA if k == "sea" else LAKE if k == "lake" else NOSTATE))
        title = r.get("title") or lid
    return out, title


def render(p, states=None, box=None, mode="owners", size=1600, out=None, routes=True, margin=0.15):
    """Save a PNG of part of the map. Returns {"path", "area", "box", "scale", "legend"}."""
    pm = _province_map(p)
    H, W = pm.shape
    x0, y0, x1, y1, area_name = _area(p, pm, states, box, margin)
    crop = pm[y0:y1, x0:x1]
    uniq, inv = np.unique(crop, return_inverse=True)
    inv = inv.reshape(crop.shape)
    ids = [prov_id(f"x{c:06X}") for c in uniq.tolist()]
    kind = ["sea" if i in p.seas else "lake" if i in p.lakes else "land" for i in ids]
    st = [p.province_state.get(i) for i in ids]
    ow = [p.province_owner.get(i) for i in ids]

    cols, title = _colours(p, mode, uniq, kind, st, ow, ids)
    lut = np.array(cols, dtype=np.uint8)
    img = lut[inv]
    scale = min(size / max(x1 - x0, y1 - y0), 4.0)
    _draw_borders(img, inv, kind, st, ow, scale)

    ow_ = int(round((x1 - x0) * scale)), int(round((y1 - y0) * scale))
    im = Image.fromarray(img, "RGB").resize(ow_, Image.NEAREST if scale >= 1 else Image.BILINEAR)
    d = ImageDraw.Draw(im)

    def at(x, y):
        return ((x - x0) * scale, (y - y0) * scale)

    box = (x0, y0, x1, y1)
    legend = _draw_naval_routes(d, p, at, box, H, scale) if routes else []
    font = _font(max(11, min(22, int(9 * scale**0.5 + 4))))
    small = _font(max(10, min(18, int(8 * scale**0.5 + 3))))
    legend += _draw_crossings(d, p, at, box, H, scale, small)
    places, areas = _draw_names(d, p, at, x0, y0, inv, uniq, st, scale, font, small)
    keyrows = _draw_key(d, im, p, mode, title, area_name, box, scale, legend, kind, ow, areas)
    out = out or _out_path(area_name, mode)
    im.save(out)
    return {
        "path": out,
        "area": area_name,
        "box": [x0, y0, x1, y1],
        "scale": round(scale, 3),
        "size": list(im.size),
        "names": places,
        "legend": keyrows,
    }


def _colours(p, mode, uniq, kind, st, ow, ids):
    """Each province's colour for the map mode, and the mode's title."""
    title = mode
    if mode == "provinces":
        cols = [((c >> 16) & 255, (c >> 8) & 255, c & 255) for c in uniq.tolist()]
    elif mode == "states":
        cols = [
            SEA if k == "sea" else LAKE if k == "lake" else _hash_col(s) if s else NOSTATE
            for k, s in zip(kind, st)
        ]
    elif mode == "owners":
        cols = []
        for k, t in zip(kind, ow):
            c = p.countries.get(t, {}).get("color") if t else None
            cols.append(SEA if k == "sea" else LAKE if k == "lake" else tuple(c[:3]) if c else NOSTATE)
    elif mode == "seazones":
        exit_sea = {}
        sea_by_id = {str(s["id"]): k for k, s in p.states.items() if s["is_sea"]}
        for k, s in p.states.items():
            if not s["is_sea"] and s.get("naval_exit_id"):
                exit_sea[k] = sea_by_id.get(str(s["naval_exit_id"]))
        cols = []
        for k, s in zip(kind, st):
            if k == "sea":
                cols.append(_vivid(s or "sea"))
            elif k == "lake":
                cols.append(LAKE)
            elif s and exit_sea.get(s):
                cols.append(_mix(_vivid(exit_sea[s]), (255, 255, 255), 0.55))
            else:
                cols.append((205, 200, 190))
        title = "sea zones (land: pale colour of its naval exit; grey: no naval exit)"
    elif mode.startswith("lens:"):
        bits = mode.split(":", 2)
        cols, title = _lens_colours(p, bits[1], bits[2] if len(bits) > 2 else None, ids, kind)
    else:
        raise RenderError(
            f"Unknown mode {mode}. Modes: {', '.join(MODES)}, or lens:<id> (a map mode from More…)."
        )
    return cols, title


def _draw_borders(img, inv, kind, st, ow, scale):
    """Province edges (when zoomed in), state borders in dark grey and country borders in black."""
    st_idx = {k: n for n, k in enumerate(sorted({s for s in st if s}))}
    ow_idx = {k: n for n, k in enumerate(sorted({t for t in ow if t}))}
    st_a = np.array([st_idx.get(s, -1 - (k != "land")) for s, k in zip(st, kind)], dtype=np.int32)[inv]
    ow_a = np.array([ow_idx.get(t, -1 - (k != "land")) for t, k in zip(ow, kind)], dtype=np.int32)[inv]

    def edges(a):
        e = np.zeros(a.shape, bool)
        e[:, 1:] |= a[:, 1:] != a[:, :-1]
        e[1:, :] |= a[1:, :] != a[:-1, :]
        return e

    if scale >= 1.5:
        img[edges(inv)] = (img[edges(inv)] * 0.75).astype(np.uint8)
    img[edges(st_a)] = (60, 60, 60)
    img[edges(ow_a) & (ow_a >= 0).astype(bool)] = (0, 0, 0)


def _draw_naval_routes(d, p, at, box, H, scale):
    """The naval routes from spline_network.splnet; returns lines for the key."""
    x0, y0, x1, y1 = box
    legend = []
    sp = p.file("gfx/map/spline_network/spline_network.splnet")
    if sp:
        with open(sp, "rb") as f:
            net = Splnet(f.read())
        n = 0
        for sid, anchors in net.strips.items():
            typ = sid & 255
            if typ not in (T_NAVAL, T_COASTAL):
                continue
            pts = [net.anchors[a] for a in anchors if a in net.anchors]
            pts = [(x, H - z) for x, z in pts]
            if not any(x0 <= x < x1 and y0 <= y < y1 for x, y in pts):
                continue
            d.line(
                [at(x, y) for x, y in pts],
                fill=(20, 40, 140) if typ == T_NAVAL else (40, 80, 200),
                width=max(1, int(scale * (1.2 if typ == T_NAVAL else 0.6))),
            )
            n += 1
        if n:
            legend.append(f"blue lines: {n} naval routes (thick: sea to sea, thin: port to sea)")
    return legend


def _draw_crossings(d, p, at, box, H, scale, small):
    """Straits and canals in gold (canals dashed), with their names; returns lines for the key."""
    x0, y0, x1, y1 = box
    legend = []
    ns = 0
    for a in adjacencies(p):
        if a["type"] in ("impassable", "river"):
            continue
        (sx, sy), (ex, ey) = a["start"], a["stop"]
        if min(sx, ex) < 0:
            continue
        sy, ey = H - sy, H - ey
        if not (x0 <= sx < x1 and y0 <= sy < y1) and not (x0 <= ex < x1 and y0 <= ey < y1):
            continue
        canal = (a.get("strait") or {}).get("type") == "artificial" or "canal" in (
            a.get("comment") or ""
        ).lower()
        _line(d, at(sx, sy), at(ex, ey), (230, 180, 20), max(2, int(scale)), dashed=canal)
        label = (a.get("strait") or {}).get("key") or a.get("comment") or ""
        if label.strip().lower() in ("none", "-"):
            label = ""
        if label:
            mx, my = at((sx + ex) / 2, (sy + ey) / 2)
            _text(d, (mx + 4, my + 2), label.replace("strait_", "").replace("_", " "), small, (120, 80, 0))
        ns += 1
    if ns:
        legend.append(f"gold lines: {ns} straits and crossings (dashed: canals)")

    return legend


def _draw_names(d, p, at, x0, y0, inv, uniq, st, scale, font, small):
    """State and sea names, biggest first, skipping ones that would overlap; returns the states named
    and each province's area in pixels."""
    places = []
    areas = np.bincount(inv.ravel(), minlength=len(uniq))
    by_state = {}
    for n, s in enumerate(st):
        if s:
            by_state.setdefault(s, []).append(n)
    taken = []
    rows = []
    for s, ns_ in by_state.items():
        px = int(areas[ns_].sum())
        if px * scale * scale < 600:
            continue
        rows.append((px, s, ns_))
    rows.sort(reverse=True)
    for px, s, ns_ in rows[:150]:
        mask = np.isin(inv, ns_)
        ys, xs = np.nonzero(mask[::2, ::2])
        if not len(ys):
            continue
        cx, cy = x0 + float(np.median(xs)) * 2, y0 + float(np.median(ys)) * 2
        sea = p.states[s]["is_sea"]
        text = p.state_name(s)
        f = small if sea else font
        tx, ty = at(cx, cy)
        bb = d.textbbox((0, 0), text, font=f)
        w_, h_ = bb[2] - bb[0], bb[3] - bb[1]
        r = (tx - w_ / 2, ty - h_ / 2, tx + w_ / 2, ty + h_ / 2)
        if any(not (r[2] < q[0] or r[0] > q[2] or r[3] < q[1] or r[1] > q[3]) for q in taken):
            continue
        taken.append(r)
        _text(d, (r[0], r[1]), text, f, (10, 30, 90) if sea else (0, 0, 0), halo=True)
        places.append(s)

    return places, areas


def _draw_key(d, im, p, mode, title, area_name, box, scale, legend, kind, ow, areas):
    """The title and key in the top left corner; returns its lines."""
    x0, y0, x1, y1 = box
    keyrows = [
        f"{p.name}: {area_name}",
        title,
        f"map x {x0}-{x1}, y {y0}-{y1} (from the top), {scale:.2f} picture px per map px",
    ] + legend
    if mode == "owners":
        tags = {}
        for n, t in enumerate(ow):
            if t and kind[n] == "land":
                tags[t] = tags.get(t, 0) + int(areas[n])
        top = sorted(tags.items(), key=lambda kv: -kv[1])[:14]
        keyrows.append("owners: " + ", ".join(f"{p.country_name(t)} ({t})" for t, _ in top))
    tf = _font(13)
    y = 4
    for line in keyrows:
        bb = d.textbbox((0, 0), line, font=tf)
        d.rectangle((2, y - 1, 8 + bb[2], y + bb[3] + 2), fill=(255, 255, 255))
        d.text((5, y), line, font=tf, fill=(0, 0, 0))
        y += bb[3] + 5
    if mode == "owners":
        x = 6
        y += 2
        for t, _ in top:
            c = tuple(p.countries.get(t, {}).get("color", (128, 128, 128))[:3])
            bb = d.textbbox((0, 0), t, font=tf)
            if x + bb[2] + 30 > im.width:
                x, y = 6, y + 20
            d.rectangle((x, y, x + 14, y + 14), fill=c, outline=(0, 0, 0))
            d.rectangle((x + 16, y - 1, x + 20 + bb[2], y + 15), fill=(255, 255, 255))
            d.text((x + 18, y), t, font=tf, fill=(0, 0, 0))
            x += bb[2] + 34

    return keyrows


def _out_path(area_name, mode):
    """Renders/<date time> <area> <mode>.png"""
    os.makedirs(settings.RENDERS, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
    safe = re.sub(r"[^\w ,+-]", "", area_name)[:60].strip()
    return os.path.join(settings.RENDERS, f"{stamp} {safe} {mode.replace(':', ' ')}.png")


def _vivid(key):
    h = int(hashlib.md5(key.encode()).hexdigest()[:8], 16)
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, 0.55 + (h >> 9) % 25 / 100, 0.7 + (h >> 16) % 25 / 100)
    return tuple(int(v * 255) for v in (r, g, b))


def _line(d, a, b, fill, width, dashed=False):
    if not dashed:
        d.line([a, b], fill=fill, width=width)
        return
    n = max(1, int(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 / 8))
    for i in range(0, n, 2):
        f0, f1 = i / n, min(1, (i + 1) / n)
        d.line(
            [
                (a[0] + (b[0] - a[0]) * f0, a[1] + (b[1] - a[1]) * f0),
                (a[0] + (b[0] - a[0]) * f1, a[1] + (b[1] - a[1]) * f1),
            ],
            fill=fill,
            width=width,
        )


def _text(d, xy, text, font, fill, halo=True):
    if halo:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            d.text((xy[0] + dx, xy[1] + dy), text, font=font, fill=(255, 255, 255))
    d.text(xy, text, font=font, fill=fill)
