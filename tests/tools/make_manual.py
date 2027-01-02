"""Tier 1 Manual Capture, 3-Part Vector SVG Annotator & PDF Generator.

Generates the self-contained offline illustrated manual in `manual/`:
  - `manual/index.html` (offline `file://`-safe HTML, inline classic JS search, `@media print`)
  - `manual/img/*.webp` (compressed vanilla Victoria 3 WebP plates, strictly < 5 MB total)
  - `manual/manual.pdf` (Playwright-rendered printable PDF with Editor + Victoria 3 versions)
  - `manual/manifest.json` (1:1 badge/step parity, bold UI button inventory, geometry checks)

Usage:
  Full vanilla Victoria 3 build (local pre-release):
      python tests/tools/make_manual.py

  Headless CI smoke test on synthetic mini_mod (zero Victoria 3 install required):
      python tests/tools/make_manual.py --mini --out <temp_dir>
"""

from __future__ import annotations

import argparse
import html
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EDITOR_VERSION = "2.0.1"
MAX_WEBP_TOTAL_BYTES = 5_000_000
GUTTER = 46
BADGE_R = 14
VIEWPORT_W = 1280
VIEWPORT_H = 800

# Okabe-Ito colorblind-safe strokes
PALETTE = {
    "vermilion": "#D55E00",
    "blue": "#0072B2",
    "teal": "#009E73",
}


# ---------------------------------------------------------------------------
# 3-Part Vector SVG Annotation Engine & Geometric Verification
# ---------------------------------------------------------------------------


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _nearest_point_on_rect(px: float, py: float, rx: float, ry: float, rw: float, rh: float) -> tuple[float, float]:
    """Nearest point on the boundary of rectangle (rx, ry, rw, rh) to external point (px, py)."""
    cx = _clamp(px, rx, rx + rw)
    cy = _clamp(py, ry, ry + rh)
    if rx < px < rx + rw and ry < py < ry + rh:
        dists = [
            (px - rx, (rx, py)),
            (rx + rw - px, (rx + rw, py)),
            (py - ry, (px, ry)),
            (ry + rh - py, (px, ry + rh)),
        ]
        return min(dists, key=lambda item: item[0])[1]
    return cx, cy


def _place_badges(targets: list[dict], width: int, height: int) -> list[dict]:
    """Place numbered badges strictly inside the outer whitespace gutter with collision avoidance."""
    vw = width + 2 * GUTTER
    vh = height + 2 * GUTTER
    margin = BADGE_R + 6
    min_sep = BADGE_R * 2 + 8

    placed: list[dict] = []

    def conflicts(bx: float, by: float) -> bool:
        for prev in placed:
            if math.hypot(bx - prev["bx"], by - prev["by"]) < min_sep:
                return True
        return False

    def candidate_slots(side: str, ideal: float) -> list[tuple[float, float]]:
        slots: list[tuple[float, float]] = []
        if side in ("top", "bottom"):
            y = GUTTER / 2.0 if side == "top" else vh - GUTTER / 2.0
            lo, hi = margin, vw - margin
            base = _clamp(ideal, lo, hi)
            slots.append((base, y))
            for step in range(1, 45):
                delta = step * (min_sep * 0.65)
                if base + delta <= hi:
                    slots.append((base + delta, y))
                if base - delta >= lo:
                    slots.append((base - delta, y))
        else:
            x = GUTTER / 2.0 if side == "left" else vw - GUTTER / 2.0
            lo, hi = margin, vh - margin
            base = _clamp(ideal, lo, hi)
            slots.append((x, base))
            for step in range(1, 45):
                delta = step * (min_sep * 0.65)
                if base + delta <= hi:
                    slots.append((x, base + delta))
                if base - delta >= lo:
                    slots.append((x, base - delta))
        return slots

    for t in targets:
        tx = t["x"] + GUTTER
        ty = t["y"] + GUTTER
        tw = t["w"]
        th = t["h"]
        cx = tx + tw / 2.0
        cy = ty + th / 2.0

        # Order gutter sides by distance from the target's outer edge
        sides = [
            (ty - GUTTER, "top", cx),
            ((height + GUTTER) - (ty + th), "bottom", cx),
            (tx - GUTTER, "left", cy),
            ((width + GUTTER) - (tx + tw), "right", cy),
        ]
        if t.get("prefer_side"):
            pref = t["prefer_side"]
            sides.sort(key=lambda s: (0 if s[1] == pref else 1, s[0]))
        else:
            sides.sort(key=lambda s: s[0])

        chosen: tuple[float, float] | None = None
        for _dist, side, ideal in sides:
            for bx, by in candidate_slots(side, ideal):
                if not conflicts(bx, by):
                    chosen = (bx, by)
                    break
            if chosen is not None:
                break
        if chosen is None:
            raise AssertionError(f"Could not place badge {t['n']} without overlap")

        placed.append(
            {
                "n": t["n"],
                "bx": round(chosen[0], 1),
                "by": round(chosen[1], 1),
                "rx": round(tx - 3.0, 1),
                "ry": round(ty - 3.0, 1),
                "rw": round(tw + 6.0, 1),
                "rh": round(th + 6.0, 1),
                "color": PALETTE.get(t.get("color", "vermilion"), PALETTE["vermilion"]),
                "label": t.get("label", ""),
            }
        )
    return placed


def verify_plate_geometry(targets: list[dict], placed: list[dict], width: int, height: int) -> None:
    """Assert zero clipped targets, zero badge overlaps, and zero badge-over-target collisions."""
    for t in targets:
        if t["w"] <= 1 or t["h"] <= 1:
            raise AssertionError(f"Target {t['n']} has degenerate size: {t}")
        if t["x"] < -2 or t["y"] < -2 or t["x"] + t["w"] > width + 2 or t["y"] + t["h"] > height + 2:
            raise AssertionError(f"Target {t['n']} is clipped outside {width}x{height}: {t}")

    for i, a in enumerate(placed):
        for b in placed[i + 1 :]:
            d = math.hypot(a["bx"] - b["bx"], a["by"] - b["by"])
            if d < BADGE_R * 2 + 2:
                raise AssertionError(f"Badges {a['n']} and {b['n']} overlap (dist={d:.1f})")
        for t in placed:
            nx, ny = _nearest_point_on_rect(a["bx"], a["by"], t["rx"], t["ry"], t["rw"], t["rh"])
            if math.hypot(a["bx"] - nx, a["by"] - ny) < BADGE_R - 1:
                raise AssertionError(f"Badge {a['n']} overlaps target frame {t['n']}")


def build_plate_svg(targets: list[dict], width: int, height: int, plate_id: str = "p") -> tuple[str, list[dict]]:
    """Build crisp 3-part vector SVG overlay (highlight frames + leader arrows + external badges)."""
    vw = width + 2 * GUTTER
    vh = height + 2 * GUTTER
    placed = _place_badges(targets, width, height)
    verify_plate_geometry(targets, placed, width, height)
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", plate_id)

    parts = [
        f'<svg class="plate-svg" viewBox="0 0 {vw} {vh}" role="img" aria-hidden="true">',
        "<defs>",
    ]
    for name, hexcol in PALETTE.items():
        parts.append(
            f'<marker id="arrow-{safe_id}-{name}" viewBox="0 0 10 10" refX="8.5" refY="5" '
            f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 1 L 9 5 L 0 9 z" fill="{hexcol}" stroke="#ffffff" stroke-width="0.9"/>'
            f"</marker>"
        )
    parts.append("</defs>")

    # Layer 1: Dual-stroke highlight frames (never covering button text)
    for item in placed:
        parts.append(
            f'<rect x="{item["rx"]}" y="{item["ry"]}" width="{item["rw"]}" height="{item["rh"]}" '
            f'rx="5" ry="5" fill="none" stroke="#ffffff" stroke-width="5" opacity="0.95"/>'
        )
        parts.append(
            f'<rect x="{item["rx"]}" y="{item["ry"]}" width="{item["rw"]}" height="{item["rh"]}" '
            f'rx="5" ry="5" fill="none" stroke="{item["color"]}" stroke-width="2.5"/>'
        )

    # Layer 2: Crisp dual-stroke leader arrows
    color_to_name = {v: k for k, v in PALETTE.items()}
    for item in placed:
        ax, ay = _nearest_point_on_rect(
            item["bx"], item["by"], item["rx"], item["ry"], item["rw"], item["rh"]
        )
        dx, dy = ax - item["bx"], ay - item["by"]
        dist = math.hypot(dx, dy) or 1.0
        sx = item["bx"] + (dx / dist) * (BADGE_R + 1.5)
        sy = item["by"] + (dy / dist) * (BADGE_R + 1.5)
        ex = ax - (dx / dist) * 2.5 if dist > BADGE_R + 8 else ax
        ey = ay - (dy / dist) * 2.5 if dist > BADGE_R + 8 else ay
        mname = color_to_name.get(item["color"], "vermilion")
        parts.append(
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
            f'stroke="#ffffff" stroke-width="4.5" stroke-linecap="round" opacity="0.92"/>'
        )
        parts.append(
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
            f'stroke="{item["color"]}" stroke-width="2.2" stroke-linecap="round" '
            f'marker-end="url(#arrow-{safe_id}-{mname})"/>'
        )

    # Layer 3: External numbered badges
    for item in placed:
        parts.append(
            f'<circle cx="{item["bx"]}" cy="{item["by"]}" r="{BADGE_R}" '
            f'fill="{item["color"]}" stroke="#ffffff" stroke-width="2.6"/>'
        )
        parts.append(
            f'<text x="{item["bx"]}" y="{item["by"] + 0.8}" text-anchor="middle" '
            f'dominant-baseline="central" fill="#ffffff" font-family="system-ui,Segoe UI,sans-serif" '
            f'font-size="13" font-weight="700">{item["n"]}</text>'
        )

    parts.append("</svg>")
    return "".join(parts), placed


def _save_webp(png_bytes: bytes, dest: Path, quality: int = 82) -> tuple[int, int, int]:
    """Save Playwright PNG bytes as a compressed WebP plate and return (w, h, bytes)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    im.save(dest, format="WEBP", quality=quality, method=6)
    return im.width, im.height, dest.stat().st_size


# ---------------------------------------------------------------------------
# Helpers for Live Playwright Capture
# ---------------------------------------------------------------------------


def _detect_vic3_version(game_dir: str) -> str:
    """Read Victoria 3 version from launcher-settings.json beside the game folder."""
    cand = Path(game_dir).parent / "launcher" / "launcher-settings.json"
    try:
        data = json.loads(cand.read_text(encoding="utf-8"))
        return str(data.get("rawVersion") or data.get("version") or "1.15.x")
    except Exception:
        return "1.15.x"


def _measure_selectors(page, specs: list[dict]) -> list[dict]:
    """Resolve live DOM selectors (or explicit fractional map rects) to viewport pixel boxes."""
    overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
    if overflow:
        raise AssertionError("Horizontal DOM overflow detected before manual screenshot capture")

    targets = []
    for idx, spec in enumerate(specs, 1):
        if "selector" in spec:
            loc = page.locator(spec["selector"]).first
            loc.wait_for(state="visible", timeout=10000)
            box = loc.bounding_box()
            if not box:
                page.wait_for_timeout(150)
                box = loc.bounding_box()
            if not box:
                raise AssertionError(f"Selector not visible: {spec['selector']}")
            x, y, w, h = box["x"], box["y"], box["width"], box["height"]
            # Clamp slightly tall scrollable panes to viewport height cleanly
            if y < 0:
                h += y
                y = 0
            if y + h > VIEWPORT_H:
                h = VIEWPORT_H - y - 2
            if x < 0:
                w += x
                x = 0
            if x + w > VIEWPORT_W:
                w = VIEWPORT_W - x - 2
        else:
            # Explicit normalized box inside #mapwrap
            mbox = page.locator("#mapwrap").bounding_box()
            if not mbox:
                raise AssertionError("#mapwrap missing")
            x = mbox["x"] + spec["rx"] * mbox["width"]
            y = mbox["y"] + spec["ry"] * mbox["height"]
            w = spec["rw"] * mbox["width"]
            h = spec["rh"] * mbox["height"]
        targets.append(
            {
                "n": idx,
                "x": round(x, 1),
                "y": round(y, 1),
                "w": round(max(12.0, w), 1),
                "h": round(max(12.0, h), 1),
                "color": spec.get("color", "vermilion"),
                "prefer_side": spec.get("prefer_side"),
                "label": spec.get("label", ""),
            }
        )
    return targets


def _sanitize_dom_paths(page) -> None:
    """Replace host temp/username paths in visible UI chrome with generic public example paths."""
    page.evaluate(
        """() => {
            const mp = document.getElementById('modPath');
            if (mp) {
                mp.textContent = 'Mods/Victoria 3 (Vanilla Sample)';
                mp.title = 'Mods/Victoria 3 (Vanilla Sample)';
            }
            const cp = document.getElementById('custompath');
            if (cp) cp.placeholder = 'C:\\\\Users\\\\Modder\\\\Documents\\\\Paradox Interactive\\\\Victoria 3\\\\mod\\\\My Mod';
            document.querySelectorAll('#overlay .path').forEach((el) => {
                const raw = (el.textContent || '').replace(/\\\\/g, '/');
                const leaf = raw.split('/').filter(Boolean).pop() || 'Victoria 3 (Vanilla Sample)';
                el.textContent = 'Documents/Paradox Interactive/Victoria 3/mod/' + leaf;
            });
        }"""
    )


def _capture_dark_variant(page, img_dir: Path, filename: str, quality: int = 80) -> tuple[str, int]:
    """Flip the live page to dark theme momentarily, capture matching WebP into img/dark/, and restore light."""
    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
    page.wait_for_timeout(100)
    _sanitize_dom_paths(page)
    png_dark = page.screenshot(type="png")
    dark_rel = f"dark/{filename}"
    _, _, dark_bytes = _save_webp(png_dark, img_dir / "dark" / filename, quality=quality)
    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
    page.wait_for_timeout(60)
    return dark_rel, dark_bytes


def _capture_annotated(page, img_dir: Path, plate_id: str, archetype: str, specs: list[dict], quality: int = 80) -> dict:
    """Measure targets, capture Light & Dark screenshots, write WebPs, build & verify 3-part SVG."""
    page.mouse.move(1, 1)
    _sanitize_dom_paths(page)
    page.wait_for_timeout(180)
    targets = _measure_selectors(page, specs)
    png = page.screenshot(type="png")
    filename = f"{plate_id}.webp"
    w, h, nbytes = _save_webp(png, img_dir / filename, quality=quality)
    dark_file, dark_bytes = _capture_dark_variant(page, img_dir, filename, quality=quality)
    svg_html, placed = build_plate_svg(targets, w, h, plate_id=plate_id)
    return {
        "id": plate_id,
        "file": filename,
        "dark_file": dark_file,
        "archetype": archetype,
        "width": w,
        "height": h,
        "bytes": nbytes,
        "dark_bytes": dark_bytes,
        "badge_count": len(placed),
        "svg": svg_html,
        "zero_clip_verified": True,
        "zero_overlap_verified": True,
    }


def _focus_state(page, state_key: str, zoom_scale: float | None = None):
    """Select and center the map cleanly on a vanilla state by key."""
    page.evaluate(
        """async ([key, scale]) => {
            const { S } = await import('/js/core/store.js');
            const { zoomToMask } = await import('/js/panel/info.js');
            const { editMask } = await import('/js/edit/edit.js');
            const { editPanel } = await import('/js/edit/panel.js');
            const { draw } = await import('/js/map/view.js');
            if (!S.D) return;
            const si = S.D.states.findIndex(s => s.key === key);
            if (si < 0) return;
            S.editSel.clear();
            for (let k = 0; k < S.D.provinces.length; k++) {
                if (S.D.pstate[k] === si) S.editSel.add(k);
            }
            editMask();
            if (S.selMask) zoomToMask(S.selMask, scale || 4.2);
            editPanel();
            draw();
        }""",
        [state_key, zoom_scale],
    )
    page.wait_for_timeout(320)


def _select_one_province_in_state(page, state_key: str, zoom_scale: float = 5.0):
    """Select a single province inside a state and zoom in cleanly."""
    page.evaluate(
        """async ([key, scale]) => {
            const { S } = await import('/js/core/store.js');
            const { zoomToMask } = await import('/js/panel/info.js');
            const { editMask } = await import('/js/edit/edit.js');
            const { draw } = await import('/js/map/view.js');
            const { editPanel } = await import('/js/edit/panel.js');
            if (!S.D) return;
            const si = S.D.states.findIndex(s => s.key === key);
            if (si < 0) return;
            const idxs = [];
            for (let k = 0; k < S.D.provinces.length; k++) {
                if (S.D.pstate[k] === si) idxs.push(k);
            }
            if (!idxs.length) return;
            const pick = idxs[Math.floor(idxs.length / 2)];
            S.editSel.clear();
            S.editSel.add(pick);
            editMask();
            if (S.selMask) zoomToMask(S.selMask, scale);
            editPanel();
            draw();
        }""",
        [state_key, zoom_scale],
    )
    page.wait_for_timeout(280)


def _reset_workspace(page):
    """Discard any waiting edits via API and reset UI to Map workspace cleanly."""
    page.evaluate(
        """async () => {
            const { editSend } = await import('/js/edit/send.js');
            const { S } = await import('/js/core/store.js');
            if (S.ES && S.ES.edits && S.ES.edits.length) {
                await editSend('discard', {});
            }
        }"""
    )
    page.click("#wsTab-map")
    page.wait_for_selector("#ws-map.active", timeout=5000)
    page.click('[data-domain="borders"]')
    page.click("#toolSelect")
    page.wait_for_timeout(240)


def _start_capture_server(game_dir: str, mod_dir: str, mod_folder: str | None = None):
    """Launch an isolated in-process Map Editor server on an ephemeral port."""
    from engine import routes, server, settings
    from engine.webapp import state

    tmp_cfg = tempfile.TemporaryDirectory(prefix="vic3map_manual_cfg_")
    orig_paths = {
        "FILE": settings.FILE,
        "BACKUPS": settings.BACKUPS,
        "UNSAVED": settings.UNSAVED,
        "CACHE": settings.CACHE,
        "LOGS": settings.LOGS,
    }
    settings.FILE = os.path.join(tmp_cfg.name, "settings.json")
    settings.BACKUPS = os.path.join(tmp_cfg.name, "backups")
    settings.UNSAVED = os.path.join(tmp_cfg.name, "unsaved")
    settings.CACHE = os.path.join(tmp_cfg.name, "cache")
    settings.LOGS = os.path.join(tmp_cfg.name, "logs")
    cfg = {
        "game": game_dir,
        "recents": [],
        "ui": {"theme": "light", "tips": True, "start_screen": False},
    }
    if mod_folder:
        cfg["mod_folder"] = mod_folder
    settings.save(cfg)

    state["game"] = game_dir
    routes.open_project(mod_dir)
    # Keep recents empty for clean Landing Screen captures
    settings.put("recents", [])
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    def stop():
        httpd.shutdown()
        httpd.server_close()
        for k, v in orig_paths.items():
            setattr(settings, k, v)
        tmp_cfg.cleanup()

    return f"http://127.0.0.1:{port}", stop


def capture_vanilla_plates(game_dir: str, img_dir: Path) -> tuple[dict[str, dict], str]:
    """Capture all clean vanilla Victoria 3 plates (Prussia, Sweden/Lake Vanern, Egypt/Suez)."""
    from playwright.sync_api import sync_playwright

    from tests.conftest import launch_browser

    vic3_ver = _detect_vic3_version(game_dir)
    tmp_mod = tempfile.TemporaryDirectory(prefix="vic3map_vanilla_wrapper_")
    mods_dir = Path(tmp_mod.name) / "mods"
    mod_root = mods_dir / "Victoria 3 (Vanilla Sample)"
    meta_dir = mod_root / ".metadata"
    meta_dir.mkdir(parents=True, exist_ok=True)
    (meta_dir / "metadata.json").write_text(
        json.dumps(
            {
                "name": "Victoria 3 (Vanilla Sample)",
                "id": "vic3map.manual.vanilla.sample",
                "version": "1.0",
                "game_id": "victoria3",
                "supported_game_version": vic3_ver,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    # Second clean sample mod so the Landing Screen shows a realistic mod list (zero personal mods!)
    ex_meta = mods_dir / "Example Border Mod" / ".metadata"
    ex_meta.mkdir(parents=True, exist_ok=True)
    (ex_meta / "metadata.json").write_text(
        json.dumps(
            {
                "name": "Example Border Mod",
                "id": "vic3map.manual.example.borders",
                "version": "1.0",
                "game_id": "victoria3",
                "supported_game_version": vic3_ver,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    url, stop_server = _start_capture_server(game_dir, str(mod_root), mod_folder=str(mods_dir))
    plates: dict[str, dict] = {}
    try:
        with sync_playwright() as p:
            browser = launch_browser(p)
            ctx = browser.new_context(viewport={"width": VIEWPORT_W, "height": VIEWPORT_H})
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=60000)
            page.wait_for_function("() => document.body.dataset.bordersReady !== '0'", timeout=30000)
            page.wait_for_timeout(400)

            # Force clean light theme
            page.evaluate(
                """async () => {
                    const { setUI } = await import('/js/app/guide.js');
                    await setUI({ theme: 'light', tips: true });
                }"""
            )
            page.wait_for_timeout(200)

            # Plate 1: Merged Landing Screen & Async Safe Copy
            page.click("#modBtn")
            page.wait_for_selector("#overlay[open]", timeout=5000)
            page.click("#safeCopyToggle")
            page.wait_for_selector("#safeCopyBox:not([hidden])", timeout=5000)
            plates["01-landing-setup"] = _capture_annotated(
                page,
                img_dir,
                "01-landing-setup",
                "task",
                [
                    {"selector": "#modSearch", "color": "vermilion", "prefer_side": "top"},
                    {"selector": "#safeCopyToggle", "color": "blue", "prefer_side": "top"},
                    {"selector": "#scStart", "color": "teal", "prefer_side": "right"},
                    {"selector": "#submodDetails", "color": "blue", "prefer_side": "bottom"},
                ],
            )
            page.click("#closeopen")
            page.wait_for_timeout(200)

            # Plate 2: Workspace 1 — Map Studio Anatomy (Prussia / Brandenburg)
            _focus_state(page, "STATE_BRANDENBURG", zoom_scale=4.2)
            plates["02-workspace-map"] = _capture_annotated(
                page,
                img_dir,
                "02-workspace-map",
                "anatomy",
                [
                    {"selector": ".tb-center", "color": "vermilion", "prefer_side": "top"},
                    {"selector": ".mode-rail", "color": "blue", "prefer_side": "left"},
                    {"selector": ".tool-strip", "color": "blue", "prefer_side": "left"},
                    {"selector": "#modes", "color": "vermilion", "prefer_side": "top"},
                    {"selector": "#panel", "color": "teal", "prefer_side": "right"},
                    {"selector": "#stCoords", "color": "blue", "prefer_side": "bottom"},
                ],
            )

            # Plate 3: Workspace 2 — Data Studio Anatomy (Brandenburg State Sheet — Land & Resources)
            page.click("#wsTab-data")
            page.wait_for_selector("#ws-data.active", timeout=5000)
            page.evaluate(
                """async () => {
                    const { S } = await import('/js/core/store.js');
                    const { renderDataWorkspace } = await import('/js/workspaces/data.js');
                    S.dataStateKey = 'STATE_BRANDENBURG';
                    renderDataWorkspace();
                }"""
            )
            page.wait_for_selector('[data-dtab="land"]', timeout=10000)
            page.click('[data-dtab="land"]')
            page.wait_for_function(
                "() => { const b = document.getElementById('dataBody'); return b && !b.querySelector('.busy') && b.textContent.trim().length > 40; }",
                timeout=15000,
            )
            page.wait_for_timeout(250)
            plates["03-workspace-data"] = _capture_annotated(
                page,
                img_dir,
                "03-workspace-data",
                "anatomy",
                [
                    {"selector": "#dataLeft", "color": "blue", "prefer_side": "left"},
                    {"selector": "#dataToolbar", "color": "vermilion", "prefer_side": "top"},
                    {"selector": "#dataSubtabs", "color": "vermilion", "prefer_side": "top"},
                    {"selector": "#dataBody", "color": "teal", "prefer_side": "right"},
                ],
            )

            # Plate 14 (grab while in Data workspace): People (Pops) Sheet
            page.click('[data-dtab="people"]')
            page.wait_for_function(
                "() => { const b = document.getElementById('dataBody'); return b && !b.querySelector('.busy') && b.textContent.trim().length > 40; }",
                timeout=15000,
            )
            page.wait_for_timeout(250)
            plates["14-state-data-pops"] = _capture_annotated(
                page,
                img_dir,
                "14-state-data-pops",
                "task",
                [
                    {"selector": "#dataSubtabs", "color": "vermilion", "prefer_side": "top"},
                    {"selector": "#dataBody", "color": "blue", "prefer_side": "right"},
                    {"selector": "#dataMapTitle", "color": "teal", "prefer_side": "left"},
                ],
            )

            # Return to Map workspace for Playbook 1 (Before / During / After State Brush Strip)
            page.click("#wsTab-map")
            page.wait_for_selector("#ws-map.active", timeout=5000)
            _focus_state(page, "STATE_POSEN", zoom_scale=4.5)
            page.click('#modes [data-mode="states"]')
            page.wait_for_timeout(250)
            # Before shot (clean PNG->WebP strip frame, Light + Dark)
            _sanitize_dom_paths(page)
            page.mouse.move(1, 1)
            w_b, h_b, b_b = _save_webp(page.screenshot(type="png"), img_dir / "05-state-brush-before.webp", 78)
            df_b, db_b = _capture_dark_variant(page, img_dir, "05-state-brush-before.webp", 78)
            plates["05-state-brush-before"] = {
                "id": "05-state-brush-before",
                "file": "05-state-brush-before.webp",
                "dark_file": df_b,
                "archetype": "diff",
                "width": w_b,
                "height": h_b,
                "bytes": b_b,
                "dark_bytes": db_b,
                "badge_count": 0,
                "svg": "",
                "zero_clip_verified": True,
                "zero_overlap_verified": True,
            }
            # During shot: State Brush active with Brandenburg target picked
            page.click("#toolStateBrush")
            page.wait_for_timeout(200)
            page.evaluate(
                """async () => {
                    const { S } = await import('/js/core/store.js');
                    const { editPanel } = await import('/js/edit/panel.js');
                    S.brushTargetState = 'STATE_BRANDENBURG';
                    editPanel();
                }"""
            )
            page.wait_for_timeout(200)
            _sanitize_dom_paths(page)
            page.mouse.move(1, 1)
            w_d, h_d, b_d = _save_webp(page.screenshot(type="png"), img_dir / "05-state-brush-during.webp", 78)
            df_d, db_d = _capture_dark_variant(page, img_dir, "05-state-brush-during.webp", 78)
            plates["05-state-brush-during"] = {
                "id": "05-state-brush-during",
                "file": "05-state-brush-during.webp",
                "dark_file": df_d,
                "archetype": "diff",
                "width": w_d,
                "height": h_d,
                "bytes": b_d,
                "dark_bytes": db_d,
                "badge_count": 0,
                "svg": "",
                "zero_clip_verified": True,
                "zero_overlap_verified": True,
            }
            # After shot: apply a real move of 2 Posen provinces into Brandenburg
            page.evaluate(
                """async () => {
                    const { S } = await import('/js/core/store.js');
                    const { editSend } = await import('/js/edit/send.js');
                    const si = S.D.states.findIndex(s => s.key === 'STATE_POSEN');
                    const ps = [];
                    if (si >= 0) {
                        for (let k = 0; k < S.D.provinces.length; k++) {
                            if (S.D.pstate[k] === si) ps.push(S.D.provinces[k]);
                        }
                    }
                    if (ps.length >= 2) {
                        await editSend('op', { op: { op: 'move', provinces: ps.slice(0, 2), to: 'STATE_BRANDENBURG', pops: 'share' } });
                    }
                }"""
            )
            page.wait_for_timeout(350)
            _sanitize_dom_paths(page)
            page.mouse.move(1, 1)
            w_a, h_a, b_a = _save_webp(page.screenshot(type="png"), img_dir / "05-state-brush-after.webp", 78)
            df_a, db_a = _capture_dark_variant(page, img_dir, "05-state-brush-after.webp", 78)
            plates["05-state-brush-after"] = {
                "id": "05-state-brush-after",
                "file": "05-state-brush-after.webp",
                "dark_file": df_a,
                "archetype": "diff",
                "width": w_a,
                "height": h_a,
                "bytes": b_a,
                "dark_bytes": db_a,
                "badge_count": 0,
                "svg": "",
                "zero_clip_verified": True,
                "zero_overlap_verified": True,
            }

            # Plate 4 & 15 (grab Review & Save while we have a live pending edit!)
            page.click("#wsTab-review")
            page.wait_for_selector("#ws-review.active", timeout=5000)
            page.wait_for_selector("#edSave", timeout=20000)
            page.wait_for_timeout(350)
            plates["04-workspace-review"] = _capture_annotated(
                page,
                img_dir,
                "04-workspace-review",
                "anatomy",
                [
                    {"selector": "#revModePending", "color": "vermilion", "prefer_side": "top"},
                    {"selector": "#revLeft", "color": "blue", "prefer_side": "left"},
                    {"selector": "#revBody", "color": "vermilion", "prefer_side": "right"},
                    {"selector": "#revFooter", "color": "teal", "prefer_side": "bottom"},
                ],
            )
            # Expand the first changed file diff lazily for Plate 15
            first_diff = page.locator("#revBody [data-rdiff]").first
            if first_diff.count():
                first_diff.click()
                page.wait_for_selector("#revDiffView .diff-box, #revBinCard", timeout=10000)
                page.evaluate("() => { const d = document.getElementById('revDiffView'); if (d) d.scrollIntoView({ block: 'center' }); }")
                page.wait_for_timeout(250)
            plates["15-review-diff-testcard"] = _capture_annotated(
                page,
                img_dir,
                "15-review-diff-testcard",
                "task",
                [
                    {"selector": "#revBody", "color": "vermilion", "prefer_side": "right"},
                    {"selector": "#revFooter", "color": "teal", "prefer_side": "bottom"},
                    {"selector": "#wsTab-review", "color": "blue", "prefer_side": "top"},
                ],
            )

            # Discard the pending move cleanly before remaining captures
            _reset_workspace(page)
            page.click('#modes [data-mode="owners"]')
            page.wait_for_timeout(200)

            # Plate 6: Owner Brush & Split States (Prussia / Brandenburg)
            _focus_state(page, "STATE_BRANDENBURG", zoom_scale=4.0)
            page.click("#toolOwnerBrush")
            page.wait_for_timeout(200)
            plates["06-owner-brush"] = _capture_annotated(
                page,
                img_dir,
                "06-owner-brush",
                "task",
                [
                    {"selector": "#toolOwnerBrush", "color": "vermilion", "prefer_side": "left"},
                    {"selector": "#toolEyedropper", "color": "blue", "prefer_side": "left"},
                    {"selector": "#panel", "color": "teal", "prefer_side": "right"},
                ],
            )

            # Plate 7: Creating, Merging & Removing States
            page.click("#toolSelect")
            _select_one_province_in_state(page, "STATE_SILESIA", zoom_scale=4.2)
            page.evaluate(
                """() => {
                    for (const id of ['sech-brush', 'sech-move', 'sech-give', 'sech-new-state']) {
                        const el = document.getElementById(id);
                        if (el && el.getAttribute('aria-expanded') === 'true') el.click();
                    }
                    const el = document.getElementById('sech-merge-states');
                    if (el && el.getAttribute('aria-expanded') === 'false') el.click();
                    const ns = document.getElementById('sech-new-state');
                    if (ns) ns.scrollIntoView({ block: 'start' });
                }"""
            )
            page.wait_for_timeout(220)
            plates["07-new-merge-states"] = _capture_annotated(
                page,
                img_dir,
                "07-new-merge-states",
                "task",
                [
                    {"selector": "#sech-new-state", "color": "vermilion", "prefer_side": "right"},
                    {"selector": "#sech-merge-states", "color": "blue", "prefer_side": "right"},
                    {"selector": "#modes", "color": "teal", "prefer_side": "top"},
                ],
            )

            # Plate 8: Straight Knife, Border Brush, Subdivide & Map Hygiene
            page.click('[data-domain="provinces"]')
            page.wait_for_timeout(200)
            _select_one_province_in_state(page, "STATE_BRANDENBURG", zoom_scale=6.0)
            page.click("#toolKnife")
            page.evaluate(
                """() => {
                    for (const id of ['sech-paint', 'sech-merge-provinces', 'sech-more-provinces']) {
                        const el = document.getElementById(id);
                        if (el && el.getAttribute('aria-expanded') === 'true') el.click();
                    }
                    const cut = document.getElementById('sech-cut');
                    if (cut) cut.scrollIntoView({ block: 'start' });
                }"""
            )
            page.wait_for_timeout(220)
            plates["08-knife-hygiene"] = _capture_annotated(
                page,
                img_dir,
                "08-knife-hygiene",
                "task",
                [
                    {"selector": "#toolKnife", "color": "vermilion", "prefer_side": "left"},
                    {"selector": "#toolPixelBrush", "color": "blue", "prefer_side": "left"},
                    {"selector": "#sech-cut", "color": "vermilion", "prefer_side": "right"},
                    {"selector": "#sech-slivers", "color": "teal", "prefer_side": "right"},
                ],
            )

            # Plate 9: Lake-to-Sea 8-Step Chain (Sweden / Lake Vanern)
            page.click("#toolSelect")
            _focus_state(page, "STATE_SVEALAND", zoom_scale=4.5)
            page.click('[data-domain="water"]')
            page.wait_for_selector("#sech-water", timeout=5000)
            page.click("#railChecklist")
            page.wait_for_selector("#chkFlowSel", timeout=5000)
            page.select_option("#chkFlowSel", "lake_sea")
            page.wait_for_timeout(250)
            plates["09-lake-to-sea"] = _capture_annotated(
                page,
                img_dir,
                "09-lake-to-sea",
                "task",
                [
                    {"selector": '[data-domain="water"]', "color": "vermilion", "prefer_side": "left"},
                    {"selector": "#checkCard", "color": "teal", "prefer_side": "bottom"},
                    {"selector": "#sech-water", "color": "blue", "prefer_side": "right"},
                ],
            )
            page.click("#railChecklist")
            page.wait_for_timeout(150)

            # Plate 10: Digging a Canal & Custom Blender Canal Meshes (Egypt / Suez)
            _focus_state(page, "STATE_SINAI", zoom_scale=4.2)
            page.click('#modes [data-mode="terrain"]')
            page.wait_for_function(
                "async () => { const { S } = await import('/js/core/store.js'); return !!(S.TERR && S.TERR.img); }",
                timeout=15000,
            )
            page.evaluate(
                """() => {
                    for (const id of ['sech-water', 'sech-port']) {
                        const el = document.getElementById(id);
                        if (el && el.getAttribute('aria-expanded') === 'true') el.click();
                    }
                    for (const id of ['sech-straits', 'sech-canal-route']) {
                        const el = document.getElementById(id);
                        if (el && el.getAttribute('aria-expanded') === 'false') el.click();
                    }
                    const st = document.getElementById('sech-straits');
                    if (st) st.scrollIntoView({ block: 'start' });
                }"""
            )
            page.wait_for_selector("#edCrBlenderBadge", timeout=10000)
            page.wait_for_timeout(350)
            plates["10-canal-blender"] = _capture_annotated(
                page,
                img_dir,
                "10-canal-blender",
                "task",
                [
                    {"selector": '#modes [data-mode="terrain"]', "color": "blue", "prefer_side": "top"},
                    {"selector": "#sech-straits", "color": "vermilion", "prefer_side": "right"},
                    {"selector": "#sech-canal-route", "color": "teal", "prefer_side": "right"},
                ],
            )

            # Plate 11: Moving Towns, Locators & Hub Tethers (Sweden / Svealand)
            page.click('#modes [data-mode="owners"]')
            page.click('[data-domain="towns"]')
            page.wait_for_timeout(250)
            _focus_state(page, "STATE_SVEALAND", zoom_scale=5.0)
            page.evaluate(
                """() => {
                    const t = document.getElementById('sech-towns');
                    if (t && t.getAttribute('aria-expanded') === 'false') t.click();
                    if (t) t.scrollIntoView({ block: 'start' });
                }"""
            )
            page.wait_for_timeout(200)
            plates["11-hubs-tethers"] = _capture_annotated(
                page,
                img_dir,
                "11-hubs-tethers",
                "task",
                [
                    {"selector": '[data-domain="towns"]', "color": "vermilion", "prefer_side": "left"},
                    {"selector": "#toolHubDrag", "color": "blue", "prefer_side": "left"},
                    {"selector": "#sech-towns", "color": "teal", "prefer_side": "right"},
                ],
            )

            # Plate 12: City Layout, Building Scale, Growth & Road Width + Overlap Preview (Brandenburg)
            _focus_state(page, "STATE_BRANDENBURG", zoom_scale=5.2)
            page.evaluate(
                """() => {
                    const t = document.getElementById('sech-towns');
                    if (t && t.getAttribute('aria-expanded') === 'true') t.click();
                    const sec = document.getElementById('sech-city-layout');
                    if (sec) sec.scrollIntoView({ block: 'start' });
                }"""
            )
            page.wait_for_selector("#clToggleOverlap", timeout=10000)
            page.click("#clToggleOverlap")
            page.wait_for_timeout(500)
            plates["12-city-layout"] = _capture_annotated(
                page,
                img_dir,
                "12-city-layout",
                "task",
                [
                    {"selector": "#sech-city-layout", "color": "vermilion", "prefer_side": "right"},
                    {"selector": "#layersBtn", "color": "blue", "prefer_side": "bottom"},
                    {"selector": "#panel", "color": "teal", "prefer_side": "right"},
                ],
            )
            # Turn off city footprints layer cleanly
            page.click("#clToggleOverlap")
            page.wait_for_timeout(150)

            # Plate 13: Roads & Railways (Proxy vs Raw Splines)
            page.click('[data-domain="roads"]')
            page.wait_for_timeout(250)
            _focus_state(page, "STATE_BRANDENBURG", zoom_scale=5.2)
            plates["13-roads-splines"] = _capture_annotated(
                page,
                img_dir,
                "13-roads-splines",
                "task",
                [
                    {"selector": '[data-domain="roads"]', "color": "vermilion", "prefer_side": "left"},
                    {"selector": "#sech-roads", "color": "teal", "prefer_side": "right"},
                    {"selector": "#routesBtn", "color": "blue", "prefer_side": "left"},
                ],
            )

            browser.close()
    finally:
        stop_server()
        tmp_mod.cleanup()

    return plates, vic3_ver


def capture_mini_smoke(out_dir: Path) -> tuple[dict[str, dict], str]:
    """Fast headless CI smoke test on synthetic mini_mod (zero Victoria 3 install required)."""
    from playwright.sync_api import sync_playwright

    from tests.conftest import MINI_GAME, MINI_MOD, launch_browser

    tmp = tempfile.TemporaryDirectory(prefix="vic3map_mini_manual_")
    try:
        game = str(Path(tmp.name) / "game")
        mod = str(Path(tmp.name) / "mod")
        shutil.copytree(MINI_GAME, game)
        shutil.copytree(MINI_MOD, mod)
        url, stop_server = _start_capture_server(game, mod)
        img_dir = out_dir / "img"
        plates: dict[str, dict] = {}
        try:
            with sync_playwright() as p:
                browser = launch_browser(p)
                ctx = browser.new_context(viewport={"width": VIEWPORT_W, "height": VIEWPORT_H})
                page = ctx.new_page()
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)
                page.wait_for_function("() => document.body.dataset.bordersReady !== '0'", timeout=15000)
                page.wait_for_timeout(250)
                plates["02-workspace-map"] = _capture_annotated(
                    page,
                    img_dir,
                    "02-workspace-map",
                    "anatomy",
                    [
                        {"selector": ".tb-center", "color": "vermilion", "prefer_side": "top"},
                        {"selector": ".mode-rail", "color": "blue", "prefer_side": "left"},
                        {"selector": ".tool-strip", "color": "blue", "prefer_side": "left"},
                        {"selector": "#modes", "color": "vermilion", "prefer_side": "top"},
                        {"selector": "#panel", "color": "teal", "prefer_side": "right"},
                        {"selector": "#stCoords", "color": "blue", "prefer_side": "bottom"},
                    ],
                )
                browser.close()
        finally:
            stop_server()
        return plates, "mini-fixture"
    finally:
        tmp.cleanup()


# ---------------------------------------------------------------------------
# Manual Content & Self-Contained Offline HTML Renderer
# ---------------------------------------------------------------------------


def _btn(label: str) -> str:
    return f'<strong class="ui-btn">{html.escape(label)}</strong>'


def _figure(plate: dict | None, caption: str, alt: str) -> str:
    if not plate:
        return ""
    vw = plate["width"] + 2 * GUTTER
    vh = plate["height"] + 2 * GUTTER
    left_pct = (GUTTER / vw) * 100.0
    top_pct = (GUTTER / vh) * 100.0
    w_pct = (plate["width"] / vw) * 100.0
    h_pct = (plate["height"] / vh) * 100.0
    light_src = f'./img/{html.escape(plate["file"])}'
    dark_attr = f' data-dark="./img/{html.escape(plate["dark_file"])}"' if plate.get("dark_file") else ""
    return (
        f'<figure class="plate-fig" data-plate="{html.escape(plate["id"])}" '
        f'data-archetype="{html.escape(plate["archetype"])}" '
        f'data-badges="{plate["badge_count"]}">'
        f'<div class="plate-frame" style="aspect-ratio: {vw} / {vh};">'
        f'<img src="{light_src}" data-light="{light_src}"{dark_attr} alt="{html.escape(alt)}" '
        f'width="{plate["width"]}" height="{plate["height"]}" '
        f'style="left:{left_pct:.3f}%;top:{top_pct:.3f}%;width:{w_pct:.3f}%;height:{h_pct:.3f}%;">'
        f"{plate['svg']}"
        f"</div>"
        f"<figcaption>{html.escape(caption)}</figcaption>"
        f"</figure>"
    )


def _diff_strip(before: dict | None, during: dict | None, after: dict | None, caption: str) -> str:
    if not (before and during and after):
        return ""
    cards = [
        ("Before", before, "Vanilla Posen and Brandenburg state borders before editing"),
        ("During", during, "State Brush targeting Brandenburg over Posen border"),
        ("After", after, "Updated state borders after moving provinces into Brandenburg"),
    ]
    inner = "".join(
        f'<div class="strip-card">'
        f'<span class="strip-tag">{label}</span>'
        f'<img src="./img/{html.escape(pl["file"])}" data-light="./img/{html.escape(pl["file"])}"'
        + (f' data-dark="./img/{html.escape(pl["dark_file"])}"' if pl.get("dark_file") else "")
        + f' alt="{html.escape(alt)}" width="{pl["width"]}" height="{pl["height"]}">'
        f"</div>"
        for label, pl, alt in cards
    )
    return (
        f'<figure class="plate-fig strip-fig" data-plate="05-state-brush-strip" data-archetype="diff" data-badges="0">'
        f'<div class="strip-3">{inner}</div>'
        f"<figcaption>{html.escape(caption)}</figcaption>"
        f"</figure>"
    )


def _steps_ol(items: list[str], plate_id: str | None = None) -> str:
    attr = f' data-for-plate="{html.escape(plate_id)}"' if plate_id else ""
    lis = "".join(f"<li>{item}</li>" for item in items)
    return f'<ol class="callout-steps"{attr}>{lis}</ol>'


def render_manual_html(plates: dict[str, dict], vic3_ver: str) -> tuple[str, list[dict], list[str]]:
    """Render the complete 5-Track / 11-Playbook offline HTML manual + manifest metadata."""

    blender_link = '<a href="#g-blender">Blender + io_pdx_mesh</a>'
    # Track & Section structure: every `data-guide` anchor used in web/ is guaranteed present!
    sections_html = f"""
    <!-- ==================== TRACK 1 ==================== -->
    <article class="track" id="track-1">
      <div class="track-kicker">Track 1</div>
      <h2>Quickstart: 0 to First Safe Edit in 5 Minutes</h2>

      <section class="sec" id="g-first-change" data-title="Quickstart: Download, Setup & First Safe Edit">
        <h3>1. Download, Windows SmartScreen &amp; First-Run Setup</h3>
        <p>Victoria 3 Map Editor runs 100% offline on your own computer. It reads Victoria 3's vanilla map from your Steam or Xbox/MS Store installation and writes only to the mod folder you open — never to the base game and never to Steam Workshop downloads.</p>
        <ol class="plain-steps">
          <li>Download <code>Victoria-3-Map-Editor-v2-portable.zip</code>, right-click it, choose <strong>Extract All…</strong>, and open the extracted folder.</li>
          <li>Double-click <code>Open Victoria 3 Map Editor.bat</code>. If Windows SmartScreen asks for confirmation on an unsigned local script, click <strong>More info</strong> then <strong>Run anyway</strong>.</li>
          <li>If Victoria 3 is installed outside Steam's default path (for example Xbox/MS Store, a portable library, or Linux), the <strong>First-Run Setup</strong> box appears automatically. Paste the path to Victoria 3's <code>game</code> folder (the one containing <code>map_data/provinces.png</code>) and click {_btn("Save game path")}.</li>
        </ol>

        <h3>2. Opening a Mod &amp; Creating an Async Safe Copy</h3>
        <p>Never experiment directly on a subscribed Steam Workshop mod or your only working copy. Steam Workshop folders, the Victoria 3 install folder, and the editor's own folder are automatically write-protected.</p>
        {_figure(plates.get("01-landing-setup"), "Merged Landing Screen with mod search, Async Safe Copy, and optional submod base-mod layering.", "Merged Landing Screen showing mod search bar, Safe Copy panel, Start Safe Copy button, and Submod layering")}
        {_steps_ol([
            "Type in <strong>Filter mods</strong> to narrow your installed mods by name or folder.",
            f"Click {_btn('Safe Copy…')} to clone any mod (including a locked Workshop mod) into your Documents mod folder without <code>.git/</code> and with a fresh unique <code>metadata.json</code> ID.",
            f"Click {_btn('Start Safe Copy')} to copy asynchronously with live progress and cancel support, then open the new copy.",
            "Expand <strong>Submod layering (optional base mods)</strong> if your mod builds on top of a total conversion or map overhaul."
        ], "01-landing-setup")}

        <h3>3. Making Your First Edit, Checking Diffs &amp; Saving Safely</h3>
        <p>Every change stays in memory (and an automatic crash-recovery draft outside your mod) until you visit <strong>3. Review &amp; Save</strong> and click {_btn("Save to mod")}. Every save creates a timestamped backup with strict LIFO rollback. Because Victoria 3 bakes map state definitions and starting ownership into save files, always test map edits by starting a <strong>new campaign</strong>.</p>
        <p>Need to close the editor cleanly? Open Settings (⚙) and click {_btn("Stop editor")}, or close the browser tab (the launcher stops automatically shortly afterwards).</p>
      </section>
    </article>

    <!-- ==================== TRACK 2 ==================== -->
    <article class="track" id="track-2">
      <div class="track-kicker">Track 2</div>
      <h2>Workspace Anatomy &amp; Shortcuts</h2>

      <section class="sec" id="g-look" data-title="Workspace 1: Map Studio Anatomy">
        <h3>Workspace 1 — Map Studio</h3>
        <p>The Studio Shell fits cleanly in <code>1280×720</code> and <code>1920×1080</code> in both Light and Dark themes with a compact 68px top/bottom chrome budget so the map stays front and center.</p>
        {_figure(plates.get("02-workspace-map"), "Workspace 1 (Map Studio) showing the three workspace tabs, domain rail, tool strip, map modes, inspector, and dual coordinates.", "Map Studio workspace over vanilla Prussia and Brandenburg with six numbered callouts")}
        {_steps_ol([
            f"Switch between {_btn('1. Map')}, {_btn('2. Data')}, and {_btn('3. Review & Save')} at any time without losing pending edits.",
            "Pick a domain in the left <strong>Mode Rail</strong> (<strong>Borders</strong>, <strong>Provs</strong>, <strong>Water</strong>, <strong>Towns</strong>, <strong>Roads</strong>, or <strong>Steps</strong> checklists).",
            "Pick an active map tool in the <strong>Tool Strip</strong> (Select, Box, Lasso, State Brush, Owner Brush, Eyedropper, Straight Knife, Pixel Brush, Terrain Brush, Hub Drag).",
            f"Switch map views ({_btn('Owners')}, {_btn('States')}, {_btn('Provinces')}, {_btn('Terrain')}, {_btn('Pop')}, {_btn('Changes')}, or <strong>Lenses…</strong>) without clearing your selection.",
            "Inspect or edit the selected provinces and states in the resizable right-hand <strong>Inspector</strong>.",
            "Read live dual coordinates in the status bar: <code>PNG (x, y)</code> and Victoria 3's bottom-up <code>Vic3 Z = H - y</code> (used by locators, adjacencies, splines, and canals; note that <code>naval_network.txt</code> uses <code>H - 1 - y</code>)."
        ], "02-workspace-map")}
      </section>

      <section class="sec" id="g-anatomy-data" data-title="Workspace 2: Data Studio Anatomy">
        <h3>Workspace 2 — Data Studio (States &amp; Countries)</h3>
        <p>Use <strong>2. Data</strong> when editing dense tables — population rows, starting buildings, arable land, capped resources, state traits, homelands, and claims — with a synchronized mini-map on the left and a 7-tab State Sheet on the right.</p>
        {_figure(plates.get("03-workspace-data"), "Workspace 2 (Data Studio) showing the State Preview mini-map, toolbar, 7-tab State Sheet, and editor body.", "Data Studio workspace open on Brandenburg with four numbered callouts")}
        {_steps_ol([
            "Focus any state or country in the <strong>State Preview</strong> mini-map on the left (click <strong>Hide Map</strong> for an extra-wide table).",
            "Filter states or countries, switch between <strong>States</strong> and <strong>Countries</strong> lists, or jump back to the list from the toolbar.",
            "Move across the 7 State Sheet tabs: <strong>Overview</strong>, <strong>Owners</strong>, <strong>People</strong>, <strong>Buildings</strong>, <strong>Land &amp; Resources</strong>, <strong>Traits</strong>, and <strong>Homelands &amp; Claims</strong>.",
            "Edit rows directly — unsaved drafts stay protected per owner/state and prompt before leaving if you forget to queue them."
        ], "03-workspace-data")}
      </section>

      <section class="sec" id="g-anatomy-review" data-title="Workspace 3: Review & Save Anatomy">
        <h3>Workspace 3 — Review &amp; Save</h3>
        <p>Nothing touches disk until you review your pending changes here. The sole green {_btn("Save to mod")} button lives at the bottom right of this workspace.</p>
        {_figure(plates.get("04-workspace-review"), "Workspace 3 (Review & Save) showing the Pending Changes Map, lazy diffs, validation checks, and Save footer.", "Review and Save workspace showing a pending border change in Brandenburg and Posen")}
        {_steps_ol([
            f"Toggle between {_btn('Pending Changes Map')} (highlights only what your queued edits touched) and {_btn('Compare vs Vanilla / Folder')}.",
            "Click any highlighted state on the review map to inspect its changes or jump back to it in Map/Data.",
            "Expand any changed text file lazily to inspect Paradox-highlighted unified diffs, download a <code>.patch</code>, or review validation warnings.",
            f"Use the footer to copy a Discord changelog, open an in-game test checklist, discard edits, or click {_btn('Save to mod')}."
        ], "04-workspace-review")}
      </section>

      <section class="sec" id="g-shortcuts" data-title="Keyboard, Mouse & Layer Cheat Sheet">
        <h3>Keyboard, Mouse &amp; Layers Cheat Sheet</h3>
        <table class="data-tbl">
          <thead><tr><th>Shortcut / Gesture</th><th>Action</th></tr></thead>
          <tbody>
            <tr><td><kbd>Space</kbd> + Left-Drag or Middle-Mouse-Drag</td><td>Pan the map from <strong>any</strong> active tool (including Brushes, Knife, and Splines)</td></tr>
            <tr><td>Left-Click / <kbd>Shift</kbd>+Click</td><td>Select one province / add or toggle province in selection</td></tr>
            <tr><td>Double-Click / <kbd>Ctrl</kbd>+Double-Click</td><td>Select an entire state region / owner slice of a state</td></tr>
            <tr><td><kbd>V</kbd> / <kbd>M</kbd> / <kbd>L</kbd></td><td>Select tool / Box select / Lasso select</td></tr>
            <tr><td><kbd>B</kbd> / <kbd>Shift</kbd>+<kbd>B</kbd> / <kbd>I</kbd> or <kbd>Alt</kbd>+Click</td><td>State Brush / Owner Brush / Eyedropper</td></tr>
            <tr><td><kbd>C</kbd></td><td>Straight Knife (cut province with a straight line)</td></tr>
            <tr><td><kbd>[</kbd> / <kbd>]</kbd></td><td>Decrease / increase brush size (1–60 px state/owner brush; <strong>1×1 px</strong> single pixel, 3×3 (+), up to 20 px radius pixel brush)</td></tr>
            <tr><td><kbd>Enter</kbd></td><td>Confirm active Straight Knife cut, or add open Road / Canal route to the change list (when no button or text input is focused)</td></tr>
            <tr><td><kbd>Ctrl</kbd>+<kbd>S</kbd></td><td>Open <strong>3. Review &amp; Save</strong> (prompts first if an open Road or Canal draft has unsaved edits)</td></tr>
            <tr><td><kbd>1</kbd> / <kbd>2</kbd></td><td>Switch map mode to Owners / States</td></tr>
            <tr><td><kbd>Ctrl</kbd>+<kbd>K</kbd></td><td>Open the Command Palette (jump to any state, province, country, or command)</td></tr>
            <tr><td><kbd>Ctrl</kbd>+<kbd>Z</kbd> / <kbd>Ctrl</kbd>+<kbd>Y</kbd></td><td>Undo / Redo (operates on local spline draft while Roads/Canal planner is active)</td></tr>
            <tr><td><kbd>Esc</kbd></td><td>Cancel active pick/draw mode or close popovers</td></tr>
          </tbody>
        </table>
        <p>Open {_btn("Layers")} at the bottom left of the Map workspace to blend <strong>Hillshade</strong> relief (0–100%), load a client-side <strong>Reference overlay (stretched to map)</strong> PNG/JPG/WebP tracing guide with live opacity beneath the borders, toggle <strong>Shoreline boundary</strong>, show <strong>Province IDs (at 6x+)</strong>, show <strong>Province borders (1x–1.5x)</strong>, or enable <strong>City footprints &amp; railways</strong> overlap rings.</p>
      </section>
    </article>

    <!-- ==================== TRACK 3 ==================== -->
    <article class="track" id="track-3">
      <div class="track-kicker">Track 3</div>
      <h2>Core Modding Playbooks (11 Illustrated Guides)</h2>

      <!-- Playbook 1 -->
      <section class="sec" id="g-borders" data-title="Playbook 1: Redrawing State Borders">
        <h3>Playbook 1 — Redrawing State Borders (State Brush &amp; Move)</h3>
        <p>Moving provinces between states redraws state borders while keeping each province's starting country owner intact. Use either the <strong>State Brush</strong> (<kbd>B</kbd>) for rapid painting or <strong>Move to another state</strong> for exact province selections. Every continuous brush drag coalesces into a single clean undo step.</p>
        {_diff_strip(plates.get("05-state-brush-before"), plates.get("05-state-brush-during"), plates.get("05-state-brush-after"), "Before, During, and After moving border provinces from Posen into Brandenburg in vanilla Victoria 3.")}
        <ol class="plain-steps">
          <li>Press <kbd>2</kbd> to view <strong>States</strong> and press <kbd>B</kbd> to activate the <strong>State Brush</strong>.</li>
          <li>Hold <kbd>Alt</kbd>+Click on the destination state (for example <code>STATE_BRANDENBURG</code>) to sample it with the Eyedropper, or pick it in the inspector.</li>
          <li>Adjust brush size with <kbd>[</kbd> and <kbd>]</kbd>, choose how pops/buildings migrate (proportional share, stay, or custom), and drag across the border provinces.</li>
          <li>Release the mouse: the editor coalesces the stroke into one move op, updates <code>impassable</code>/<code>prime_land</code>/ports cleanly, and keeps your selection ready.</li>
        </ol>
      </section>

      <!-- Playbook 2 -->
      <section class="sec" id="g-give" data-title="Playbook 2: Painting Country Ownership & Split States">
        <h3>Playbook 2 — Painting Country Ownership &amp; Split States (Owner Brush)</h3>
        <p>Giving provinces to another country changes who owns that land at game start without moving state borders. If two countries own provinces inside the same state region, Victoria 3 automatically treats it as a <strong>split state</strong>.</p>
        {_figure(plates.get("06-owner-brush"), "Owner Brush and Eyedropper active over Prussia in the Borders domain.", "Map workspace with Owner Brush active on vanilla Brandenburg and Silesia")}
        {_steps_ol([
            "Press <kbd>Shift</kbd>+<kbd>B</kbd> or click the <strong>Owner Brush</strong> button in the tool strip.",
            "Click the <strong>Eyedropper</strong> (<kbd>I</kbd> or <kbd>Alt</kbd>+Click) on any country to sample its tag without leaving Owner Brush mode.",
            "Set brush radius and pop/building migration options in the right-hand inspector, then paint across provinces (even across multiple states in one stroke)."
        ], "06-owner-brush")}
      </section>

      <!-- Playbook 3 -->
      <section class="sec" id="g-actions" data-title="Playbook 3: Creating, Merging & Removing States">
        <h3>Playbook 3 — Creating, Merging &amp; Removing States</h3>
        <p>Split provinces off into a brand-new state region, merge two existing states together, or remove an empty state cleanly — updating state definitions, history, pops, buildings, hub locators, and localization YAML automatically.</p>
        {_figure(plates.get("07-new-merge-states"), "New State and Merge/Remove State controls inside the Borders inspector.", "Borders inspector showing New state from these and Merge or remove states sections")}
        {_steps_ol([
            "Select the provinces you want to split off and expand <strong>New state from these</strong>: enter a unique <code>STATE_…</code> key, display name, and pop/building share.",
            "To combine two or more states in one undoable edit (or remove a state left with zero provinces), expand <strong>Merge or remove states</strong>, choose the target state to keep, add one or more states to absorb, and click <strong>Merge</strong>.",
            "Switch to <strong>States</strong> mode (<kbd>2</kbd>) to verify the updated borders and check <strong>3. Review &amp; Save</strong> for any scripts that still reference a removed state key."
        ], "07-new-merge-states")}
      </section>

      <!-- Playbook 4 -->
      <section class="sec" id="g-provincespage" data-title="Playbook 4: Cutting, Painting, Subdividing & Map Hygiene">
        <h3>Playbook 4 — Cutting, Painting, Subdividing &amp; Map Hygiene</h3>
        <p>When existing province shapes don't match your border, switch to the <strong>Provs</strong> domain to edit <code>map_data/provinces.png</code> directly with real-time dirty-rect previews and automatic hub-locator repointing.</p>
        {_figure(plates.get("08-knife-hygiene"), "Provinces domain with Straight Knife, Pixel/Border Brush, and Archipelago-safe Map Hygiene.", "Provinces domain focused on a Brandenburg province with Straight Knife active")}
        {_steps_ol([
            "Click the <strong>Straight Knife</strong> (<kbd>C</kbd>) and click two points across a province to preview <strong>Half A</strong> and <strong>Half B</strong> (click either shaded half to switch sides), then press <kbd>Enter</kbd> or click <strong>Cut</strong>.",
            "Use the <strong>Pixel / Border Brush</strong> (<strong>1×1 px</strong> single-pixel minimum, <code>3×3 (+)</code>, up to 20 px radius) to sculpt crisp single-pixel boundaries or paint a brand-new province inside an existing one; hub locators automatically follow their picture coordinates.",
            "Expand <strong>Straight Knife (Cut with a line)</strong> or <strong>Subdivide (More provinces)</strong> (live Voronoi preview) in the inspector to tune cut parameters and queue the edit.",
            "Run <strong>Map Hygiene &amp; Slivers</strong> to detect tiny slivers and disconnected fragments — the scanner is archipelago-safe and only proposes merging same-state, same-owner landlocked fragments."
        ], "08-knife-hygiene")}
        <div class="anchor-sub" id="g-import-provinces">
          <h4>Importing an External <code>provinces.png</code> &amp; Reference Image Overlays</h4>
          <p>If you prefer painting province boundaries in Photoshop, GIMP, or Paint.NET, expand <strong>Import external provinces.png</strong> inside the <strong>Provs</strong> domain — or load a visual tracing guide in <strong>Layers → Reference overlay</strong>.</p>
          <ol class="plain-steps">
            <li>Click <strong>Choose PNG file…</strong> (up to 22 MB in-browser) or paste a local file path and click <strong>Preview path</strong> (supports larger local PNGs cleanly without browser base64 overhead).</li>
            <li>Inspect the live preview card: changed pixel count, new and removed colours, hub pictures sitting on changed pixels, and whether dimensions match your current map.</li>
            <li>If your image editor accidentally left smoothed edge fringes, tick <strong>Clean stray 1–3 px anti-aliasing fringes</strong> to merge those stray pixels into their neighbouring provinces and re-verify the cleaned preview live.</li>
            <li>Keep <strong>Sync states, owners, terrain, and locators</strong> ticked (for same-size maps) to register new land provinces, drop vanished provinces, and repoint locators/straits/sea nodes in one undoable edit — or untick sync when replacing <code>map_data/provinces.png</code> with new map dimensions for a total conversion.</li>
            <li>Click <strong>Import into change list</strong> (you can Undo/Redo the whole import cleanly, and review it in <strong>3. Review &amp; Save</strong> before anything writes to disk).</li>
          </ol>
          <p>Want to trace over an external reference map inside the editor without modifying <code>provinces.png</code>? Click <strong>Layers</strong> at the bottom left, click <strong>Load reference image…</strong>, and adjust <strong>Ref. opacity</strong> — the image stays strictly in your browser beneath crisp province/state borders.</p>
        </div>
        <div class="anchor-sub" id="g-terrainpaint">
          <h4>Province Terrain Painting</h4>
          <p>Inside the <strong>Provs</strong> domain, open <strong>Terrain</strong> (or pick the <strong>Terrain Brush</strong>) to reassign gameplay terrain (plains, forest, mountains, desert, etc.) in <code>map_data/province_terrains.txt</code>. Gameplay terrain controls combat and movement speed without altering the 3D ground heightmap.</p>
        </div>
      </section>

      <!-- Playbook 5 -->
      <section class="sec" id="g-lakesea" data-title="Playbook 5: Lake-to-Sea 8-Step Chain">
        <h3>Playbook 5 — Lake-to-Sea 8-Step Chain (Sweden / Lake Vänern)</h3>
        <p>Turning an inland lake into navigable sea requires updating province types, sea states, ports, naval exits, sea lanes, and straits in order. Open the auto-ticking <strong>Steps</strong> checklist in the <strong>Water</strong> domain so every step ticks off as you queue it.</p>
        {_figure(plates.get("09-lake-to-sea"), "Water & Maritime domain over vanilla Sweden and Lake Vanern with the live step-by-step checklist open.", "Water workspace over vanilla Svealand and Lake Vanern showing the Lake to sea checklist")}
        {_steps_ol([
            "Open the <strong>Water</strong> domain in the left mode rail.",
            "Click <strong>Steps</strong> at the bottom of the rail to open the auto-ticking <strong>Lake-to-Sea</strong> checklist alongside the map.",
            "Select the lake provinces and use <strong>Lake or sea</strong>, <strong>Port</strong>, and <strong>Sea lanes and naval splines</strong> in order — the editor enforces Victoria 3's 1-province-per-sea-state invariant automatically."
        ], "09-lake-to-sea")}
        <div class="anchor-sub" id="g-water">
          <h4>Lake/Sea Conversion &amp; Sea Lanes</h4>
          <p>Each navigable sea node in Victoria 3 must be its own single-province sea state. After converting a lake to sea — or on any existing sea zone — open <strong>Sea lanes and naval splines</strong> to add shipping connections, rebuild sea-lane node density, or resample naval spline waypoints without breaking the 1-hub-per-sea-state rule.</p>
        </div>
        <div class="anchor-sub" id="g-ports">
          <h4>Coastal Ports &amp; Naval Exits</h4>
          <p>Select a coastal land state and open <strong>Port</strong> to assign a port province on the shoreline and set its <code>naval_exit_id</code> to the adjacent sea state. The engine rejects inland provinces automatically.</p>
        </div>
      </section>

      <!-- Playbook 6 -->
      <section class="sec" id="g-canals" data-title="Playbook 6: Digging a Canal & Custom Blender Canal Meshes">
        <h3>Playbook 6 — Digging a Canal &amp; Custom Blender Canal Meshes (Egypt / Suez)</h3>
        <p>A navigable canal in Victoria 3 combines a strait adjacency between two sea zones, a canal building/state trait that unlocks passage, and an optional 3D canal mesh placed along a terrain route.</p>
        {_figure(plates.get("10-canal-blender"), "Terrain mode over vanilla Egypt and Sinai with Straits and Canal Route & Model open.", "Water workspace over vanilla Sinai and Suez showing Terrain mode, Straits, and Canal Route boxes")}
        {_steps_ol([
            "Switch to <strong>Terrain</strong> view to inspect elevation, rivers, and nearby towns along the isthmus.",
            "Open <strong>Straits and canals</strong>, click <strong>Pick From-Sea</strong> and <strong>Pick To-Sea</strong> on the two sea zones, choose <em>Canal</em>, and name the canal.",
            f"Open <strong>Canal route and model</strong>: plan the path with forgiving spline handles (drag handles, double-click within 10px <code>+</code> to insert, right-click to delete, <kbd>Ctrl</kbd>+<kbd>Z</kbd> for local draft undo), then click <strong>Add canal route (Enter)</strong> on the floating banner or press <kbd>Enter</kbd> to queue it. Reuse a game canal model (Kiel, Suez, Panama) or configure {blender_link} to generate a custom mesh fitted to your route."
        ], "10-canal-blender")}
        <div class="anchor-sub" id="g-straits">
          <h4>Natural Straits &amp; Land Crossings</h4>
          <p>Use <strong>Straits and canals</strong> in the <strong>Water</strong> domain to add or edit natural sea straits and land crossings in <code>map_data/adjacencies.csv</code>. Toggle the <strong>Straits &amp; Crossings</strong> button (⇄) in the tool strip to preview them on the map.</p>
        </div>
      </section>

      <!-- Playbook 7 -->
      <section class="sec" id="g-hubs" data-title="Playbook 7: Moving Towns, Locators & Hub Tethers">
        <h3>Playbook 7 — Moving Towns, Locators &amp; Hub Tethers (C / P / F / M / W)</h3>
        <p>Each Victoria 3 state has up to five hubs: <strong>C</strong>ity, <strong>P</strong>ort, <strong>F</strong>arm, <strong>M</strong>ine, and <strong>W</strong>ood. Each hub has two separate parts: its <em>locator province</em> (in <code>map_data/state_regions/</code>) and its <em>map picture position</em> (in <code>gfx/map/map_object_data/</code>).</p>
        {_figure(plates.get("11-hubs-tethers"), "Towns & Hubs domain over vanilla Sweden showing hub pins, Hub Drag tool, and Towns inspector.", "Towns workspace over vanilla Svealand with Hub Drag tool and Towns section highlighted")}
        {_steps_ol([
            "Switch to the <strong>Towns</strong> domain to display <code>C / P / F / M / W</code> hub pins across the visible map.",
            "Activate <strong>Drag Hub Pictures &amp; Tethers</strong> (📍) to drag any hub pin directly on the map. Dashed red tether lines immediately warn you whenever a hub picture sits outside its locator province or on another country's land.",
            "Use <strong>Towns: spots, names and pictures</strong> in the inspector to reassign locator provinces, rename hubs in localization, or snap pictures back onto their locator province."
        ], "11-hubs-tethers")}
        <div class="anchor-sub" id="g-pictures">
          <h4>Why Hub Tethers Matter</h4>
          <p>Victoria 3 draws each 3D town where its <code>map_object_data</code> coordinates say — even if a border change gave that ground to another country. Red tether lines make misaligned hubs obvious before you launch the game, and dragging a port hub automatically syncs its <code>.splnet</code> coastal anchor.</p>
        </div>
      </section>

      <!-- Playbook 8 -->
      <section class="sec" id="g-city-layout" data-title="Playbook 8: City Layout, Building Scale, Growth & Road Width">
        <h3>Playbook 8 — City Layout, Building Scale, Growth &amp; Road Width (Avoiding Railway Overlap)</h3>
        <p>Control how compact cities look, how large buildings and road/railway ribbons render, how far cities grow, and how strongly cities steer away from railways — strictly through verified Victoria 3 text defines, spline styles, and city-type files.</p>
        {_figure(plates.get("12-city-layout"), "City scale, density & road width card in the Towns domain with City footprints & railways overlap preview enabled over Brandenburg.", "Towns workspace showing City scale card and city footprint overlap rings over vanilla Brandenburg")}
        {_steps_ol([
            "Open <strong>City scale, density &amp; road width</strong> inside the <strong>Towns</strong> domain (also reachable via the quick-link in <strong>Roads</strong>).",
            f"Click {_btn('Layers')} and enable <strong>City footprints &amp; railways</strong> to draw live scaled city-footprint circles alongside railway ribbons. Any hub whose footprint crosses a railway highlights with an amber overlap ring so you can drag the hub pin or curve the railway spline.",
            "Start from a Quick Preset (<em>Vanilla Defaults</em>, <em>Dense Cities &amp; Slim Rails</em>, or <em>Ultra-Compact Metropolises</em>) or fine-tune <code>NCities.MESH_SCALE</code>, <code>NCities.GRID_SCALE</code>, road-avoidance biases, <code>spline_styles</code> road/rail widths, and per-city-type residential caps and in-cell jitter."
        ], "12-city-layout")}
        <div class="callout-note">
          <strong>Engine Limits &amp; Alphabetical Defines Detection:</strong> Building scale, grid spacing, road avoidance, and road width are <strong>mod-wide</strong> in Victoria 3. If your mod already defines <code>GRID_SCALE</code> or <code>MESH_SCALE</code> in another <code>common/defines/*.txt</code> file, the editor detects which file wins alphabetically and edits or overrides it cleanly. Road-avoidance defines are soft cell-scoring weights; in tight provinces where a railway crosses right over a hub, drag the hub pin or curve the railway spline on the map. After saving, verify exact grid spacing in-game with the Paradox debug command <code>Cities.DrawDebugLines</code>.
        </div>
      </section>

      <!-- Playbook 9 -->
      <section class="sec" id="g-roads" data-title="Playbook 9: Roads & Railways (Proxy vs Raw Splines)">
        <h3>Playbook 9 — Roads &amp; Railways (Proxy vs Raw Splines)</h3>
        <p>Plan or adjust road and railway splines in <code>gfx/map/spline_network/spline_network.splnet</code> without fighting hundreds of dense vertices. The editor simplifies raw splines into forgiving <strong>Proxy Handles</strong> (toggleable back to Raw mode at any time).</p>
        {_figure(plates.get("13-roads-splines"), "Roads & Logistics domain over vanilla Brandenburg with Roads planner and Route Tester highlighted.", "Roads workspace over vanilla Brandenburg showing Roads and railways inspector and Route Tester button")}
        {_steps_ol([
            "Switch to the <strong>Roads</strong> domain and double-click a state to load its connected spline segments.",
            "Open <strong>Roads and railways</strong> to drag handles smoothly, double-click within 10px (where the blue <code>+</code> badge appears) to insert a handle, right-click a handle to remove it, or press <kbd>Ctrl</kbd>+<kbd>Z</kbd> for local draft undo. When finished, click <strong>Add route (Enter)</strong> on the floating map banner, click <strong>Add route to change list</strong> in the planner card, or press <kbd>Enter</kbd> (pressing <kbd>Ctrl</kbd>+<kbd>S</kbd> or leaving the tab while a modified draft is open prompts you so nothing is lost).",
            "Click the <strong>Route Tester</strong> (🧭) in the tool strip to test army march times or ship voyage times across your network."
        ], "13-roads-splines")}
        <div class="anchor-sub" id="g-internal-roads">
          <h4>Planning Internal Hub-to-Hub Roads &amp; Railways</h4>
          <p>Inside <strong>Roads and railways</strong>, the <strong>Inside &lt;State&gt;</strong> section lists every existing road or railway connecting two hubs within the same state region (for example <em>town – mine</em> or <em>town – farm</em>). Click <strong>Plan</strong> beside any internal link to reshape or remove it, or click <strong>Plan internal link</strong> to connect any two hubs inside that state.</p>
          <div class="callout-note">
            <strong>Tip — Why moving a hub doesn't always move a nearby railway:</strong> In Victoria 3's <code>spline_network.splnet</code>, dragging a hub pin moves every road and railway actually anchored to that hub. If a railway still stays put underneath a moved hub, that hub has no spline anchor in the file — the track you see is another link passing right underneath its icon (for example, in vanilla Victoria 3, East Switzerland's farm hub has no anchor of its own; the line under it is East Switzerland's internal <em>town – mine</em> railway). Use <strong>Inside &lt;State&gt; → Plan</strong> to reshape that line or add a dedicated link to the hub.
          </div>
        </div>
        <div class="anchor-sub" id="g-land">
          <h4>Army Land Route Tester</h4>
          <p>Compare travel days between two land states across open ground, dirt roads, paved roads, and railways to check whether a new corridor or pass works as intended.</p>
        </div>
        <div class="anchor-sub" id="g-sea">
          <h4>Naval Ship Route Tester</h4>
          <p>Compute the fastest naval voyage between two coastal or sea states, and toggle canals closed to confirm the fallback detour around Cape Horn or the Cape of Good Hope.</p>
        </div>
      </section>

      <!-- Playbook 10 -->
      <section class="sec" id="g-statepage" data-title="Playbook 10: State Data — Pops, Buildings, Land, Traits & Homelands">
        <h3>Playbook 10 — State Data (Pops, Buildings, Land, Traits &amp; Homelands)</h3>
        <p>Edit starting population groups, building levels, arable land, capped resources, state traits, homelands, and claims from either the Map inspector or the wide <strong>2. Data</strong> workspace.</p>
        {_figure(plates.get("14-state-data-pops"), "Workspace 2 Data State Sheet showing Brandenburg's Pops & Buildings table.", "Data workspace showing Pops tab for Brandenburg with three numbered callouts")}
        {_steps_ol([
            "Switch across the <strong>State Sheet</strong> tabs (<strong>Overview</strong>, <strong>Owners</strong>, <strong>People</strong>, <strong>Buildings</strong>, <strong>Land &amp; Resources</strong>, <strong>Traits</strong>, and <strong>Homelands &amp; Claims</strong>).",
            "Filter or add rows directly in the wide table; edits are buffered per owner and never silently discarded when switching owners or tabs.",
            "Check the <strong>State Preview</strong> mini-map on the left to confirm which state region and owners you are modifying before queuing the edit."
        ], "14-state-data-pops")}
        <div class="anchor-sub" id="g-damage">
          <h4>War Damage &amp; Split-State Cleanup</h4>
          <p>When a split state has war-damage entries in history files, the <strong>War damage</strong> box in the Borders domain lists any owners missing matching entries so you can align them cleanly.</p>
        </div>
      </section>

      <!-- Playbook 11 -->
      <section class="sec" id="g-edit" data-title="Playbook 11: Validation, Unified Diffs, Saving & In-Game Testing">
        <h3>Playbook 11 — Validation, Unified Diffs, Saving &amp; In-Game Testing</h3>
        <p>Before writing a single file to disk, <strong>3. Review &amp; Save</strong> lists every queued edit, runs the deterministic mod checker, generates lazy unified diffs (and downloadable <code>.patch</code> files), and builds a tailored in-game test checklist.</p>
        {_figure(plates.get("15-review-diff-testcard"), "Workspace 3 Review & Save with an expanded Paradox-highlighted diff and Save footer.", "Review and Save workspace showing expanded file diff and Save to mod footer")}
        {_steps_ol([
            "Inspect the pending edit list, click any changed file to load its lazy Paradox-highlighted diff (or download <code>.patch</code>), and inspect Binary Summary Cards for <code>provinces.png</code> or <code>.splnet</code>.",
            f"Click {_btn('Save to mod')} to perform a crash-safe atomic write with a fresh timestamped backup. Use <strong>Backup History</strong> for strict LIFO sequential rollback if you ever want to restore the previous save.",
            "Keep an eye on the <strong>3. Review &amp; Save</strong> badge dot: it lights up whenever the problem checker finds a map issue in your mod."
        ], "15-review-diff-testcard")}
        <div class="anchor-sub" id="g-testcard">
          <h4>In-Game Testing (Observer Mode &amp; <code>Cities.DrawDebugLines</code>)</h4>
          <ol class="plain-steps">
            <li>Open the <strong>In-Game Test Checklist</strong> from the Review footer (it automatically includes steps for the exact states, hubs, canals, and city-scale changes you saved).</li>
            <li>Launch Victoria 3 in Debug Mode (<code>-debug_mode</code>) with your mod enabled and start a <strong>new campaign</strong> (observer mode works well for checking the map without triggering player events).</li>
            <li>If you edited <strong>City scale, density &amp; road width</strong>, select a dense city province, open the console, and run <code>Cities.DrawDebugLines</code> to inspect the exact 3D city grid cells and road/railway clearance.</li>
            <li>Check <code>Documents\\Paradox Interactive\\Victoria 3\\logs\\error.log</code> after loading to verify zero new map errors.</li>
          </ol>
        </div>
      </section>
    </article>

    <!-- ==================== TRACK 4 ==================== -->
    <article class="track" id="track-4">
      <div class="track-kicker">Track 4</div>
      <h2>Advanced Modding, Teams &amp; Compatibility</h2>

      <section class="sec" id="g-submods" data-title="Submods, Base Mods & replace_paths">
        <h3>Submods, Ordered Base Mods &amp; <code>replace_paths</code></h3>
        <p>When opening a submod from the Landing Screen, expand <strong>Submod layering (optional base mods)</strong> and tick the base mod(s) underneath it in load order. Base mods are opened strictly read-only. The Virtual File System honors ancestor-directory <code>replace_paths</code> (including localization folders) and strips trailing commas cleanly when reading <code>.metadata/metadata.json</code>.</p>
      </section>

      <section class="sec" id="g-custom-dims" data-title="Custom Map Dimensions & Total Conversions">
        <h3>Custom Map Dimensions &amp; Total Conversions</h3>
        <p>The editor reads <code>(map_width, map_height)</code> dynamically from <code>map_data/provinces.png</code> — never hardcoding vanilla's <code>8192×3616</code>. Arbitrary state keys (even without a <code>STATE_</code> prefix), 4-character country tags, custom heightmap/river resolutions, and maps with over 65,535 provinces (adaptive <code>Uint16/Uint32</code> buffers) are supported out of the box.</p>
      </section>

      <section class="sec" id="g-i18n" data-title="Non-English Localization & UTF-8 BOM">
        <h3>Non-English Localization &amp; UTF-8 BOM</h3>
        <p>All localization writers emit strict UTF-8 with BOM (<code>utf-8-sig</code>) and matching <code>l_&lt;language&gt;:</code> headers configured through <strong>Settings → Mod Naming</strong>, keeping Paradox's localization loader happy across English, German, French, Spanish, Russian, Chinese, Japanese, Korean, Polish, Portuguese, and Turkish mods.</p>
      </section>

      <section class="sec" id="g-teams" data-title="Team Git Workflows & LIFO Backups">
        <h3>Team Git Workflows &amp; LIFO Backups</h3>
        <p>When you open a Git checkout, the top bar displays a <strong>Git</strong> badge so you know commits are tracked. Use <strong>Copy Discord Changelog</strong> in <strong>3. Review &amp; Save</strong> to paste a clean bullet list of your edits into team channels, or download a <code>.patch</code> file for review. Backups live inside the editor's own <code>backups/</code> folder (never inside your mod repository) and roll back in strict LIFO order, refusing to overwrite if a file was edited externally after the save.</p>
      </section>

      <section class="sec" id="g-files-matrix" data-title="Files Touched Per Edit Matrix">
        <h3>"Files Touched Per Edit" Matrix</h3>
        <table class="data-tbl">
          <thead><tr><th>Edit / Feature</th><th>Victoria 3 Mod Files Written on Save</th></tr></thead>
          <tbody>
            <tr><td>State Brush / Move / Give / New / Merge / Remove State</td><td><code>map_data/state_regions/*.txt</code>, <code>common/history/states/*.txt</code>, <code>common/history/pops/*.txt</code>, <code>common/history/buildings/*.txt</code>, <code>localization/&lt;lang&gt;/*states*.yml</code></td></tr>
            <tr><td>Straight Knife / Pixel Brush / Import <code>provinces.png</code> / Merge Provinces / Subdivide / Map Hygiene</td><td><code>map_data/provinces.png</code>, <code>map_data/default.map</code>, <code>map_data/province_terrains.txt</code>, <code>map_data/state_regions/*.txt</code>, <code>common/history/states/*.txt</code>, <code>map_data/adjacencies.csv</code>, <code>common/travel_network/naval_network.txt</code></td></tr>
            <tr><td>Terrain Brush</td><td><code>map_data/province_terrains.txt</code></td></tr>
            <tr><td>Lake / Sea, Ports, Sea Lanes, Straits</td><td><code>map_data/default.map</code>, <code>map_data/state_regions/*.txt</code>, <code>map_data/adjacencies.csv</code>, <code>map_data/naval_network.txt</code>, <code>gfx/map/spline_network/spline_network.splnet</code></td></tr>
            <tr><td>Canal Route, Building &amp; Custom Mesh</td><td><code>map_data/adjacencies.csv</code>, <code>common/buildings/*.txt</code>, <code>gfx/map/map_object_data/*.txt</code>, <code>gfx/models/map_items/*.mesh</code> (when Blender builds a custom mesh)</td></tr>
            <tr><td>Hub Locators, Names &amp; Map Pictures</td><td><code>map_data/state_regions/*.txt</code>, <code>gfx/map/map_object_data/*.txt</code>, <code>localization/&lt;lang&gt;/*hub_names*.yml</code>, <code>common/on_actions/*hub_names*.txt</code></td></tr>
            <tr><td>City Scale, Road Avoidance &amp; Road Width</td><td><code>common/defines/*map_editor_graphics.txt</code> (or existing overriding mod defines file), <code>gfx/map/spline_network/spline_styles/00_default.txt</code></td></tr>
            <tr><td>City-Type Residential Growth &amp; Jitter</td><td><code>gfx/map/city_data/city_types/*.txt</code></td></tr>
            <tr><td>Roads &amp; Railways Splines</td><td><code>gfx/map/spline_network/spline_network.splnet</code></td></tr>
            <tr><td>State Details, Traits, Pops, Buildings, War Damage</td><td><code>map_data/state_regions/*.txt</code>, <code>common/history/states/*.txt</code>, <code>common/history/pops/*.txt</code>, <code>common/history/buildings/*.txt</code>, <code>common/history/military_deployments/*.txt</code></td></tr>
          </tbody>
        </table>
      </section>

      <section class="sec" id="g-invariants" data-title="Victoria 3 Map Invariants">
        <h3>Victoria 3 Map Invariants Enforced by the Engine</h3>
        <ul>
          <li><strong>1-Province Sea States:</strong> Every sea state region contains exactly one sea province; splits and merges preserve this rule.</li>
          <li><strong>Coastline Ports Only:</strong> A port locator must border a sea province and match a valid <code>naval_exit_id</code>; inland ports are rejected.</li>
          <li><strong>Unified Coordinate System:</strong> <code>Vic3 Z = H - y</code> for locators, adjacencies, splines, and canals; <code>H - 1 - y</code> strictly for <code>naval_network.txt</code>.</li>
          <li><strong>Hub Locator Tracking:</strong> After cutting or painting a new province, hub locators automatically repoint to whichever province now sits beneath their map picture coordinates.</li>
          <li><strong>Strict UTF-8 Integrity:</strong> The text editor refuses to corrupt broken encodings with silent replacement characters (<code>U+FFFD</code>) and preserves original line endings.</li>
        </ul>
      </section>

      <section class="sec" id="g-blender" data-title="Optional Blender + io_pdx_mesh Setup (3 Steps)">
        <h3>Optional Blender + <code>io_pdx_mesh</code> Setup (3 Steps)</h3>
        <p>You only need Blender if you want the editor to generate a <strong>custom 3D canal mesh</strong> curved along your exact route. Without Blender, you can still create working canals using Victoria 3's built-in Kiel, Suez, or Panama models.</p>
        <ol class="plain-steps">
          <li>Install <strong>Blender 4.2 or newer</strong> from <a href="https://www.blender.org/" target="_blank" rel="noopener">blender.org</a>.</li>
          <li>Install the <strong>io_pdx_mesh</strong> Paradox mesh exporter add-on/extension inside Blender (<em>Edit → Preferences → Add-ons / Get Extensions</em>) and enable it.</li>
          <li>In Victoria 3 Map Editor, open <strong>Settings (⚙)</strong>, paste the path to <code>blender.exe</code> (for example <code>C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe</code>), and click {_btn("Save Blender path")}. Once the status badge reads <strong>Blender ready</strong>, the bundled canal mesh generator is unlocked inside <strong>Water → Canal route and model</strong>.</li>
        </ol>
      </section>
    </article>

    <!-- ==================== TRACK 5 ==================== -->
    <article class="track" id="track-5">
      <div class="track-kicker">Track 5</div>
      <h2>Troubleshooting, Game Updates &amp; CLI Reference</h2>

      <section class="sec" id="g-updates" data-title="Victoria 3 Patch Checklist">
        <h3>Victoria 3 Patch Checklist</h3>
        <ol class="plain-steps">
          <li>After a major Victoria 3 update, launch the game once with <code>-script_docs</code> so <code>Documents\\Paradox Interactive\\Victoria 3\\docs\\modifiers.log</code> refreshes (the editor falls back cleanly when absent, but refreshed docs keep state-trait modifier lists up to date).</li>
          <li>If Paradox bumps the binary <code>.splnet</code> format beyond version <code>4</code>, the editor automatically disables spline writes and shows a clear compatibility banner while keeping all other map and data editors working safely.</li>
          <li>Open <strong>3. Review &amp; Save → Compare vs Vanilla / Folder</strong> to see whether a vanilla patch changed states your mod overrides.</li>
        </ol>
      </section>

      <section class="sec" id="g-recovery" data-title="Locked-File Recovery & Atomic Save Rollback">
        <h3>Locked-File Recovery &amp; External Edit Protection</h3>
        <p>Every save writes a backup manifest first, stages files as <code>.vic3map.tmp</code>, and atomically replaces them. If Windows holds a file lock (for example if Victoria 3 or another editor has a file open), the editor immediately rolls back every file from that save so your mod is never left half-written. If power is lost mid-save, the next launch detects the <code>in_progress</code> backup and restores cleanly.</p>
        <p>If another program edits a mod file on disk while you have pending edits, the editor detects the SHA-1/mtime change before saving and warns you instead of silently overwriting your external work.</p>
      </section>

      <section class="sec" id="g-ports-log" data-title="Port Conflicts & logs/editor.log">
        <h3>Port Conflicts &amp; <code>logs/editor.log</code></h3>
        <p>By default the editor starts on <code>127.0.0.1:8642</code>. If another copy of Victoria 3 Map Editor is already open there, double-clicking the launcher simply opens that tab. If a different program is using port <code>8642</code>, the editor automatically selects the next free port and prints the URL. Startup messages and fatal errors are logged to <code>logs/editor.log</code> inside the editor's folder.</p>
      </section>

      <section class="sec" id="g-diagnostics" data-title="Copy Diagnostics for Discord Support">
        <h3>Getting Help on Discord (<code>Copy Diagnostics</code>)</h3>
        <p>If something unexpected happens, open <strong>Settings (⚙)</strong> and click {_btn("Copy Diagnostics")}. This copies a compact, privacy-safe summary (editor version, OS, Python version, map dimensions, active errors, and recent log tail — with no personal usernames or unrelated paths) ready to paste into a Discord support thread.</p>
      </section>

      <section class="sec" id="g-cli" data-title="Command-Line (CLI) Reference">
        <h3>Command-Line (CLI) Reference</h3>
        <pre class="code-block"><code>python map.py serve [--port 8642] [--no-browser] [--auto-stop]
python map.py mods [--json]
python map.py --mod "My Mod" info state STATE_BRANDENBURG
python map.py --mod "My Mod" info province x9686A5
python map.py --mod "My Mod" info country PRU
python map.py --mod "My Mod" find coal
python map.py --mod "My Mod" check
python map.py --mod "My Mod" diff [STATE_BRANDENBURG] [--against "path"] [--report]
python map.py --mod "My Mod copy" edit move x28CEC2 --to STATE_POSEN --dry-run
python map.py --mod "My Mod copy" edit ops edits.json
python map.py --mod "My Mod copy" edit undo-save
python map.py --mod "My Mod" render --states STATE_LOWER_EGYPT --mode seazones
python map.py ops [--write]</code></pre>
      </section>
    </article>
    """

    # Extract TOC entries and inline offline search index directly from the rendered HTML
    sec_pattern = re.compile(r'<section class="sec" id="([^"]+)" data-title="([^"]+)">(.*?)</section>', re.S)
    search_index = []
    toc_groups: dict[str, list[tuple[str, str]]] = {
        "Track 1 — Quickstart": [],
        "Track 2 — Workspace Anatomy": [],
        "Track 3 — 11 Modding Playbooks": [],
        "Track 4 — Advanced & Teams": [],
        "Track 5 — Troubleshooting & CLI": [],
    }
    track_by_id = {
        "g-first-change": "Track 1 — Quickstart",
        "g-look": "Track 2 — Workspace Anatomy",
        "g-anatomy-data": "Track 2 — Workspace Anatomy",
        "g-anatomy-review": "Track 2 — Workspace Anatomy",
        "g-shortcuts": "Track 2 — Workspace Anatomy",
        "g-borders": "Track 3 — 11 Modding Playbooks",
        "g-give": "Track 3 — 11 Modding Playbooks",
        "g-actions": "Track 3 — 11 Modding Playbooks",
        "g-provincespage": "Track 3 — 11 Modding Playbooks",
        "g-lakesea": "Track 3 — 11 Modding Playbooks",
        "g-canals": "Track 3 — 11 Modding Playbooks",
        "g-hubs": "Track 3 — 11 Modding Playbooks",
        "g-city-layout": "Track 3 — 11 Modding Playbooks",
        "g-roads": "Track 3 — 11 Modding Playbooks",
        "g-statepage": "Track 3 — 11 Modding Playbooks",
        "g-edit": "Track 3 — 11 Modding Playbooks",
        "g-submods": "Track 4 — Advanced & Teams",
        "g-custom-dims": "Track 4 — Advanced & Teams",
        "g-i18n": "Track 4 — Advanced & Teams",
        "g-teams": "Track 4 — Advanced & Teams",
        "g-files-matrix": "Track 4 — Advanced & Teams",
        "g-invariants": "Track 4 — Advanced & Teams",
        "g-blender": "Track 4 — Advanced & Teams",
        "g-updates": "Track 5 — Troubleshooting & CLI",
        "g-recovery": "Track 5 — Troubleshooting & CLI",
        "g-ports-log": "Track 5 — Troubleshooting & CLI",
        "g-diagnostics": "Track 5 — Troubleshooting & CLI",
        "g-cli": "Track 5 — Troubleshooting & CLI",
    }

    for sid, stitle, body in sec_pattern.findall(sections_html):
        grp = track_by_id.get(sid, "Track 5 — Troubleshooting & CLI")
        toc_groups[grp].append((sid, stitle))
        plain = re.sub(r"<[^>]+>", " ", body)
        plain = re.sub(r"\s+", " ", html.unescape(plain)).strip()
        search_index.append({"id": sid, "title": stitle, "track": grp, "text": plain[:1400]})

    toc_html = "".join(
        f'<div class="toc-group"><div class="toc-head">{html.escape(grp)}</div><ul>'
        + "".join(
            f'<li><a class="toc-link" href="#{html.escape(sid)}">{html.escape(stitle)}</a></li>'
            for sid, stitle in items
        )
        + "</ul></div>"
        for grp, items in toc_groups.items()
    )

    # Extract only semantic section/track anchor IDs (excluding SVG marker IDs) and UI button labels
    all_anchors = sorted(
        a for a in set(re.findall(r'\bid="([^"]+)"', sections_html)) if a.startswith(("g-", "track-"))
    )
    ui_buttons = sorted(set(html.unescape(b) for b in re.findall(r'<strong class="ui-btn">([^<]+)</strong>', sections_html)))

    # Compute per-plate step_count from rendered <ol data-for-plate="...">
    step_counts: dict[str, int] = {}
    for pid, ol_body in re.findall(r'<ol class="callout-steps" data-for-plate="([^"]+)">(.*?)</ol>', sections_html, re.S):
        step_counts[pid] = len(re.findall(r"<li>", ol_body))

    manifest_plates = []
    for pid, pl in sorted(plates.items()):
        sc = step_counts.get(pid, 0)
        if pl["badge_count"] != sc and pl["archetype"] != "diff":
            raise AssertionError(
                f"Plate {pid} badge_count ({pl['badge_count']}) != step_count ({sc})"
            )
        manifest_plates.append(
            {
                "id": pl["id"],
                "file": pl["file"],
                "dark_file": pl.get("dark_file"),
                "archetype": pl["archetype"],
                "width": pl["width"],
                "height": pl["height"],
                "bytes": pl["bytes"],
                "dark_bytes": pl.get("dark_bytes", 0),
                "badge_count": pl["badge_count"],
                "step_count": sc,
                "zero_clip_verified": pl["zero_clip_verified"],
                "zero_overlap_verified": pl["zero_overlap_verified"],
            }
        )

    search_json = json.dumps(search_index, ensure_ascii=False).replace("</", "<\\/")

    full_html = f"""<!doctype html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Victoria 3 Map Editor v{EDITOR_VERSION} — Illustrated Manual</title>
<style>
  :root {{
    --bg: #f8fafc;
    --surface: #ffffff;
    --surface-alt: #f1f5f9;
    --plate-gutter: #eef2f7;
    --border: #cbd5e1;
    --text: #0f172a;
    --muted: #475569;
    --accent: #0072B2;
    --accent-soft: #e0f2fe;
    --vermilion: #D55E00;
    --teal: #009E73;
    --code-bg: #e2e8f0;
  }}
  [data-theme="dark"] {{
    --bg: #0f172a;
    --surface: #1e293b;
    --surface-alt: #0b1220;
    --plate-gutter: #162032;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --accent-soft: #0c4a6e;
    --code-bg: #334155;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    font-size: 15px;
    line-height: 1.62;
    color: var(--text);
    background: var(--bg);
  }}
  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 0.9em;
    background: var(--code-bg);
    padding: 1px 5px;
    border-radius: 4px;
  }}
  kbd {{
    display: inline-block;
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 0.85em;
    padding: 1px 6px;
    border: 1px solid var(--border);
    border-bottom-width: 2px;
    border-radius: 4px;
    background: var(--surface);
  }}
  .layout {{ display: flex; min-height: 100vh; }}
  .sidebar {{
    width: 300px;
    flex: 0 0 300px;
    position: sticky;
    top: 0;
    height: 100vh;
    overflow-y: auto;
    padding: 18px 16px 28px;
    background: var(--surface);
    border-right: 1px solid var(--border);
  }}
  .brand {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 12px;
  }}
  .brand h1 {{ font-size: 16px; margin: 0; line-height: 1.25; }}
  .ver-pill {{
    font-size: 11px;
    font-weight: 600;
    color: var(--muted);
    background: var(--surface-alt);
    border: 1px solid var(--border);
    padding: 2px 7px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .side-actions {{ display: flex; gap: 6px; margin-bottom: 12px; flex-wrap: wrap; }}
  .side-btn {{
    font-size: 12px;
    padding: 5px 9px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--surface-alt);
    color: var(--text);
    cursor: pointer;
    text-decoration: none;
  }}
  .side-btn:hover {{ border-color: var(--accent); text-decoration: none; }}
  .search-box {{ width: 100%; padding: 8px 10px; border-radius: 7px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 13px; margin-bottom: 10px; }}
  .search-results {{ margin: 0 0 14px; padding: 0; list-style: none; border: 1px solid var(--border); border-radius: 8px; background: var(--bg); }}
  .search-results[hidden] {{ display: none; }}
  .search-results li {{ border-bottom: 1px solid var(--border); }}
  .search-results li:last-child {{ border-bottom: none; }}
  .search-results a {{ display: block; padding: 8px 10px; font-size: 13px; color: var(--text); }}
  .search-results a:hover {{ background: var(--accent-soft); text-decoration: none; }}
  .search-results .sr-track {{ display: block; font-size: 11px; color: var(--muted); }}
  .toc-group {{ margin-bottom: 14px; }}
  .toc-head {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin: 0 0 5px; }}
  .toc-group ul {{ margin: 0; padding: 0; list-style: none; }}
  .toc-group li {{ margin: 2px 0; }}
  .toc-link {{ display: block; padding: 4px 7px; border-radius: 5px; font-size: 13px; color: var(--text); }}
  .toc-link:hover, .toc-link.active {{ background: var(--accent-soft); color: var(--text); text-decoration: none; }}

  .content {{ flex: 1 1 auto; min-width: 0; max-width: 980px; margin: 0 auto; padding: 28px 36px 80px; }}
  .hero {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 22px 26px;
    margin-bottom: 28px;
  }}
  .hero h1 {{ margin: 0 0 6px; font-size: 26px; }}
  .hero-meta {{ font-size: 13px; color: var(--muted); margin: 0 0 10px; }}
  .track {{ margin-bottom: 42px; }}
  .track-kicker {{ font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--accent); }}
  .track > h2 {{ margin: 4px 0 18px; font-size: 23px; border-bottom: 2px solid var(--border); padding-bottom: 8px; }}
  .sec {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 20px 24px;
    margin-bottom: 22px;
  }}
  .sec h3 {{ margin: 0 0 10px; font-size: 18px; }}
  .sec h4 {{ margin: 16px 0 6px; font-size: 15px; }}
  .anchor-sub {{ margin-top: 16px; padding-top: 12px; border-top: 1px dashed var(--border); }}
  .ui-btn {{
    display: inline-block;
    padding: 0 6px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--surface-alt);
    font-weight: 600;
    font-size: 0.92em;
  }}
  .plate-fig {{
    margin: 16px 0;
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px;
  }}
  .plate-frame {{
    position: relative;
    width: 100%;
    background: var(--plate-gutter);
    border-radius: 6px;
    overflow: hidden;
  }}
  .plate-frame img {{
    position: absolute;
    display: block;
    border: 1px solid var(--border);
    border-radius: 4px;
  }}
  .plate-svg {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
  }}
  .plate-fig figcaption {{
    margin-top: 8px;
    font-size: 13px;
    color: var(--muted);
    text-align: center;
  }}
  .strip-3 {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }}
  .strip-card {{
    position: relative;
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
    background: var(--surface);
  }}
  .strip-card img {{ display: block; width: 100%; height: auto; }}
  .strip-tag {{
    position: absolute;
    top: 6px;
    left: 6px;
    background: rgba(15, 23, 42, 0.85);
    color: #ffffff;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
  }}
  .callout-steps {{
    counter-reset: badge;
    list-style: none;
    padding-left: 0;
    margin: 12px 0 4px;
  }}
  .callout-steps li {{
    counter-increment: badge;
    position: relative;
    padding-left: 34px;
    margin: 8px 0;
  }}
  .callout-steps li::before {{
    content: counter(badge);
    position: absolute;
    left: 0;
    top: 1px;
    width: 23px;
    height: 23px;
    line-height: 23px;
    text-align: center;
    border-radius: 50%;
    background: var(--vermilion);
    color: #ffffff;
    font-size: 12px;
    font-weight: 700;
  }}
  .plain-steps {{ padding-left: 22px; }}
  .plain-steps li {{ margin: 6px 0; }}
  .callout-note {{
    margin-top: 14px;
    padding: 12px 14px;
    border-left: 4px solid var(--accent);
    background: var(--surface-alt);
    border-radius: 0 8px 8px 0;
    font-size: 14px;
  }}
  .data-tbl {{ width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 13.5px; }}
  .data-tbl th, .data-tbl td {{ border: 1px solid var(--border); padding: 7px 10px; text-align: left; vertical-align: top; }}
  .data-tbl th {{ background: var(--surface-alt); font-weight: 600; }}
  .code-block {{
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
    overflow-x: auto;
    font-size: 13px;
    line-height: 1.5;
  }}
  .code-block code {{ background: none; padding: 0; }}
  .print-stamp {{ display: none; }}
  details {{ margin: 10px 0; padding: 8px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-alt); }}
  summary {{ cursor: pointer; font-weight: 600; }}

  @media (max-width: 960px) {{
    .layout {{ flex-direction: column; }}
    .sidebar {{ width: 100%; height: auto; position: static; border-right: none; border-bottom: 1px solid var(--border); }}
    .content {{ padding: 20px 16px 50px; }}
    .strip-3 {{ grid-template-columns: 1fr; }}
  }}
  @media print {{
    body {{ background: #ffffff; color: #0f172a; font-size: 11pt; }}
    .sidebar, .side-actions, .search-box, .search-results {{ display: none !important; }}
    .content {{ max-width: none; padding: 0; }}
    .print-stamp {{ display: block; font-size: 9.5pt; color: #475569; margin-bottom: 10px; }}
    .sec, .plate-fig {{ break-inside: avoid; page-break-inside: avoid; box-shadow: none; }}
    .strip-3 {{ grid-template-columns: repeat(3, 1fr); gap: 6px; }}
    details > *:not(summary) {{ display: block !important; }}
  }}
</style>
</head>
<body>
<div class="layout">
  <aside class="sidebar" aria-label="Manual navigation">
    <div class="brand">
      <h1>Victoria 3 Map Editor</h1>
      <span class="ver-pill">v{EDITOR_VERSION}</span>
    </div>
    <div class="side-actions">
      <a class="side-btn" href="./manual.pdf" target="_blank" rel="noopener">Printable PDF</a>
      <button type="button" class="side-btn" id="themeToggle">Dark theme</button>
    </div>
    <input type="search" id="manualSearch" class="search-box" aria-label="Search the manual" placeholder="Search playbooks, tools, shortcuts…">
    <ul id="searchResults" class="search-results" hidden aria-label="Search results"></ul>
    <nav id="manualToc" aria-label="Table of contents">
      {toc_html}
    </nav>
  </aside>

  <main class="content">
    <div class="print-stamp">Victoria 3 Map Editor v{EDITOR_VERSION} · Illustrated Offline Manual · Verified on Victoria 3 {html.escape(vic3_ver)}</div>
    <header class="hero">
      <h1>Victoria 3 Map Editor — Illustrated Manual</h1>
      <p class="hero-meta">Editor <strong>v{EDITOR_VERSION}</strong> · Captures verified on vanilla <strong>Victoria 3 {html.escape(vic3_ver)}</strong> · 100% offline &amp; printable</p>
      <p>This manual covers every workspace, spatial brush, spline planner, city-scale control, Blender canal generator, validation check, and safe-saving rule in Victoria 3 Map Editor v2. Use the left table of contents or instant offline search to jump straight to any playbook.</p>
      <details>
        <summary>Quick note on offline &amp; print usage</summary>
        <p>You can open <code>manual/index.html</code> directly from your file manager (<code>file://</code>) without running the editor, or print/export <code>manual/manual.pdf</code>. All diagrams use colorblind-safe Okabe-Ito vector callouts placed outside button labels.</p>
      </details>
    </header>
    {sections_html}
  </main>
</div>

<script>
(function () {{
  var INDEX = {search_json};
  var searchEl = document.getElementById("manualSearch");
  var resEl = document.getElementById("searchResults");
  var themeBtn = document.getElementById("themeToggle");

  function escapeHtml(s) {{
    return String(s).replace(/[&<>"]/g, function (c) {{
      return {{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}}[c];
    }});
  }}

  function renderSearch(q) {{
    var term = (q || "").trim().toLowerCase();
    if (!term) {{
      resEl.innerHTML = "";
      resEl.hidden = true;
      return;
    }}
    var words = term.split(/\\s+/).filter(Boolean);
    var hits = [];
    for (var i = 0; i < INDEX.length; i++) {{
      var item = INDEX[i];
      var hay = (item.title + " " + item.track + " " + item.text).toLowerCase();
      var ok = true;
      for (var w = 0; w < words.length; w++) {{
        if (hay.indexOf(words[w]) === -1) {{ ok = false; break; }}
      }}
      if (ok) hits.push(item);
    }}
    if (!hits.length) {{
      resEl.innerHTML = '<li style="padding:8px 10px;font-size:12px;color:var(--muted);">No matching sections found.</li>';
      resEl.hidden = false;
      return;
    }}
    var htmlOut = "";
    for (var j = 0; j < Math.min(hits.length, 15); j++) {{
      var h = hits[j];
      htmlOut += '<li><a class="search-hit" href="#' + encodeURIComponent(h.id) + '">'
        + escapeHtml(h.title)
        + '<span class="sr-track">' + escapeHtml(h.track) + '</span></a></li>';
    }}
    resEl.innerHTML = htmlOut;
    resEl.hidden = false;
  }}

  if (searchEl) {{
    searchEl.addEventListener("input", function () {{ renderSearch(searchEl.value); }});
  }}

  function applyManualTheme(mode, persist) {{
    var m = mode === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", m);
    if (themeBtn) themeBtn.textContent = m === "dark" ? "Light theme" : "Dark theme";
    var imgs = document.querySelectorAll("img[data-light][data-dark]");
    for (var i = 0; i < imgs.length; i++) {{
      var want = m === "dark" ? imgs[i].getAttribute("data-dark") : imgs[i].getAttribute("data-light");
      if (want && imgs[i].getAttribute("src") !== want) imgs[i].setAttribute("src", want);
    }}
    if (persist) {{
      try {{ localStorage.setItem("vic3map_theme", m); }} catch (e) {{}}
    }}
  }}

  function resolveInitialTheme() {{
    try {{
      var params = new URLSearchParams(window.location.search || "");
      var q = params.get("theme");
      if (q === "dark" || q === "light") return q;
    }} catch (e) {{}}
    try {{
      var saved = localStorage.getItem("vic3map_theme");
      if (saved === "dark" || saved === "light") return saved;
    }} catch (e) {{}}
    try {{
      if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) return "dark";
    }} catch (e) {{}}
    return "light";
  }}

  applyManualTheme(resolveInitialTheme(), false);

  if (themeBtn) {{
    themeBtn.addEventListener("click", function () {{
      var cur = document.documentElement.getAttribute("data-theme") || "light";
      applyManualTheme(cur === "dark" ? "light" : "dark", true);
    }});
  }}

  // Live-sync if user changes Light/Dark theme in an open Map Editor tab
  window.addEventListener("storage", function (ev) {{
    if (ev.key === "vic3map_theme" && (ev.newValue === "dark" || ev.newValue === "light")) {{
      applyManualTheme(ev.newValue, false);
    }}
  }});

  var themeBeforePrint = null;
  window.addEventListener("beforeprint", function () {{
    themeBeforePrint = document.documentElement.getAttribute("data-theme") || "light";
    applyManualTheme("light", false);
    var ds = document.querySelectorAll("details");
    for (var i = 0; i < ds.length; i++) ds[i].setAttribute("open", "");
  }});
  window.addEventListener("afterprint", function () {{
    if (themeBeforePrint) applyManualTheme(themeBeforePrint, false);
    themeBeforePrint = null;
  }});

  function highlightActiveToc() {{
    var hash = (window.location.hash || "").replace(/^#/, "");
    var links = document.querySelectorAll(".toc-link");
    for (var i = 0; i < links.length; i++) {{
      links[i].classList.toggle("active", links[i].getAttribute("href") === "#" + hash);
    }}
  }}
  window.addEventListener("hashchange", highlightActiveToc);
  highlightActiveToc();
}})();
</script>
</body>
</html>
"""
    return full_html, manifest_plates, all_anchors + ["__ui_buttons__"] + ui_buttons


def render_manual_pdf(html_path: Path, pdf_path: Path) -> int:
    """Render compact manual/manual.pdf over file:// using Playwright Chromium with JPEG print plates."""
    from playwright.sync_api import sync_playwright

    from tests.conftest import launch_browser

    src_html = html_path.read_text(encoding="utf-8")
    img_root = html_path.parent / "img"

    with tempfile.TemporaryDirectory(prefix="vic3map_pdf_print_") as td:
        td_path = Path(td)
        jpg_dir = td_path / "img"
        jpg_dir.mkdir(parents=True, exist_ok=True)
        for webp in sorted(img_root.glob("*.webp")):
            im = Image.open(webp).convert("RGB")
            if im.width > 960:
                nh = round(im.height * (960 / im.width))
                im = im.resize((960, nh), Image.LANCZOS)
            im.save(jpg_dir / f"{webp.stem}.jpg", format="JPEG", quality=76, optimize=True)
        print_html = re.sub(r'\./img/([^"]+)\.webp', r'./img/\1.jpg', src_html)
        tmp_html = td_path / "index.html"
        tmp_html.write_text(print_html, encoding="utf-8")

        with sync_playwright() as p:
            browser = launch_browser(p)
            page = browser.new_page(viewport={"width": 1100, "height": 900}, color_scheme="light")
            page.goto(tmp_html.resolve().as_uri() + "?theme=light", wait_until="load")
            page.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")
            page.emulate_media(media="print")
            page.pdf(
                path=str(pdf_path),
                format="A4",
                print_background=True,
                margin={"top": "14mm", "right": "12mm", "bottom": "14mm", "left": "12mm"},
            )
            browser.close()
    return pdf_path.stat().st_size


def build_manual(out_dir: Path, mini: bool = False, game_dir: str | None = None, skip_pdf: bool = False) -> dict:
    """Build the full offline manual (or headless --mini smoke build) into out_dir."""
    img_dir = out_dir / "img"
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True, exist_ok=True)

    if mini:
        plates, vic3_ver = capture_mini_smoke(out_dir)
    else:
        from engine import locations

        resolved_game = game_dir or locations.find_game()
        if not resolved_game or not os.path.isfile(os.path.join(resolved_game, "map_data", "provinces.png")):
            raise SystemExit("Victoria 3 game folder not found. Pass --game <path> or run with --mini.")
        plates, vic3_ver = capture_vanilla_plates(resolved_game, img_dir)

    total_webp = sum(pl["bytes"] + pl.get("dark_bytes", 0) for pl in plates.values())
    if total_webp >= MAX_WEBP_TOTAL_BYTES:
        raise AssertionError(
            f"Manual WebP images exceed 5 MB cap: {total_webp:,} bytes >= {MAX_WEBP_TOTAL_BYTES:,}"
        )

    full_html, manifest_plates, combined = render_manual_html(plates, vic3_ver)
    split_idx = combined.index("__ui_buttons__")
    anchors = combined[:split_idx]
    ui_buttons = combined[split_idx + 1 :]

    html_path = out_dir / "index.html"
    html_path.write_text(full_html, encoding="utf-8", newline="\n")

    pdf_bytes = 0
    if not skip_pdf:
        pdf_bytes = render_manual_pdf(html_path, out_dir / "manual.pdf")

    manifest = {
        "editor_version": EDITOR_VERSION,
        "vic3_version": vic3_ver,
        "mode": "mini" if mini else "vanilla",
        "total_webp_bytes": total_webp,
        "max_webp_bytes": MAX_WEBP_TOTAL_BYTES,
        "pdf_bytes": pdf_bytes,
        "anchors": anchors,
        "ui_buttons": ui_buttons,
        "plates": manifest_plates,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def main():
    ap = argparse.ArgumentParser(description="Build the Victoria 3 Map Editor illustrated manual.")
    ap.add_argument("--out", default=str(ROOT / "manual"), help="Output directory (default: manual/)")
    ap.add_argument("--game", default=None, help="Victoria 3 game folder (default: auto-detect)")
    ap.add_argument("--mini", action="store_true", help="Headless CI smoke build on synthetic mini_mod")
    ap.add_argument("--no-pdf", action="store_true", help="Skip PDF rendering (faster for smoke tests)")
    args = ap.parse_args()

    t0 = time.time()
    manifest = build_manual(Path(args.out), mini=args.mini, game_dir=args.game, skip_pdf=args.no_pdf)
    dt = time.time() - t0
    print(
        f"Manual built ({manifest['mode']}) in {dt:.1f}s: "
        f"{len(manifest['plates'])} plates, "
        f"{manifest['total_webp_bytes'] / 1024:.1f} KB WebP, "
        f"{manifest['pdf_bytes'] / 1024:.1f} KB PDF -> {args.out}"
    )


if __name__ == "__main__":
    main()
