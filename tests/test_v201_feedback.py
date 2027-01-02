"""v2.0.1 Discord feedback fixes & critic-panel regression tests:
1) 1x1 single-pixel minimum province brush (engine + live real-mouse UI + dateline/OOB safety)
2) External provinces.png smart import & sync (security caps, decompression bomb, AA cleanup,
   cross-kind & inland-port safety, cache eviction, resize & live Undo canvas sync)
   + client-side Reference Image Overlay in Layers (viewport & HUD collision safety)
3) Road & canal planner save discoverability (banner action, WCAG-safe Enter shortcut,
   top-of-panel placement, clean vs dirty Ctrl+S guard, #dlgAdd commit)
4) Intra-state road & railway planning (Inside <State> UI, add & remove test-card wording)
"""

import os
import shutil
import struct
import threading
import zlib

import numpy as np
import pytest
from PIL import Image

from engine import edits, project, province_ops, server, settings, terrain, test_card, webapp
from engine.errors import EditError
from engine.pdx import cid, cint

playwright = pytest.importorskip("playwright.sync_api")


def _make_fake_png_header(width, height):
    """Build a tiny (~60 byte) syntactically valid PNG header claiming huge IHDR dimensions."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    return sig + ihdr + iend


# ---------- Engine unit & integration tests ----------


def test_paint_1x1_single_pixel_diagonal_oob_and_dateline(mini_sandbox):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    H, W = ws.pm().shape

    # Pick an interior pixel well inside x110000
    ys, xs = np.where(ws.pm() == cint("x110000"))
    cx, cy = int(round(float(xs.mean()))), int(round(float(ys.mean())))

    # 1. Single click at radius=0.5 paints EXACTLY 1 pixel (not a 5-pixel 3x3 '+' cross!)
    ws.apply({"op": "paint", "target": "new", "inside": "x110000", "points": [[cx, cy]], "radius": 0.5})
    new_pid = ws.ops[-1]["_new"]["0"]
    assert int((ws.pm() == cint(new_pid)).sum()) == 1
    ny, nx = np.where(ws.pm() == cint(new_pid))
    assert (int(nx[0]), int(ny[0])) == (cx, cy)

    # 2. Diagonal 4-pixel drag at radius=0.5 paints EXACTLY 4 crisp pixels with zero gaps or '+' thickening
    ws.undo()
    ws.apply(
        {
            "op": "paint",
            "target": "new",
            "inside": "x110000",
            "points": [[cx - 2, cy - 2], [cx + 1, cy + 1]],
            "radius": 0.5,
        }
    )
    diag_pid = ws.ops[-1]["_new"]["0"]
    dy, dx = np.where(ws.pm() == cint(diag_pid))
    got_pts = sorted(zip(dx.tolist(), dy.tolist(), strict=False))
    assert got_pts == [(cx - 2, cy - 2), (cx - 1, cy - 1), (cx, cy), (cx + 1, cy + 1)]

    # 3. Backwards compatibility: radius=1 still paints the 5-pixel 3x3 '+' cross
    ws.undo()
    ws.apply({"op": "paint", "target": "new", "inside": "x110000", "points": [[cx, cy]], "radius": 1})
    plus_pid = ws.ops[-1]["_new"]["0"]
    assert int((ws.pm() == cint(plus_pid)).sum()) == 5
    ws.undo()

    # 4. Off-map / out-of-bounds stroke returns clean EditError (never ValueError broadcast crash)
    for bad_r in (0.5, 2.0):
        with pytest.raises(EditError):
            ws.apply({"op": "paint", "target": "new", "inside": "x110000", "points": [[-20, -20]], "radius": bad_r})

    # 5. Dateline-wrapping 1x1 stroke (x=W-1 to x=0) paints ONLY wrapped edges, NEVER a mid-map slash
    y0, x0, mask = ws._stroke_mask([[W - 1, cy], [0, cy]], 0.5)
    assert mask.shape[1] == W
    painted_xs = sorted(set(np.where(mask)[1].tolist()))
    assert painted_xs == [0, W - 1], f"Dateline stroke slashed across map: {painted_xs}"


def test_import_provinces_smart_sync_new_removed_aa_repoint_and_roundtrip(mini_sandbox, tmp_path):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    png_src = p.file("map_data/provinces.png")
    orig_rgb = np.asarray(Image.open(png_src).convert("RGB"), dtype=np.uint8)
    mod_rgb = orig_rgb.copy()

    pm0 = ws.pm()
    y1, x1 = np.where(pm0 == cint("x110000"))
    cx, cy = int(round(float(x1.mean()))), int(round(float(y1.mean())))

    # 1) Paint a 4x4 (16 px) brand-new province x77CC88 inside x110000
    mod_rgb[cy - 2 : cy + 2, cx - 2 : cx + 2] = (0x77, 0xCC, 0x88)

    # 2) Paint 2 stray anti-aliasing fringe pixels (x123456) inside x110000 (far from x77CC88)
    aa_y, aa_x = int(y1.min()) + 2, int(x1.min()) + 2
    mod_rgb[aa_y, aa_x] = (0x12, 0x34, 0x56)
    mod_rgb[aa_y, aa_x + 1] = (0x12, 0x34, 0x56)

    # 3) Completely erase x330000 by painting x220000 over all its pixels
    y3, x3 = np.where(pm0 == cint("x330000"))
    assert len(y3) > 0
    mod_rgb[y3, x3] = (0x22, 0x00, 0x00)

    ext_path = tmp_path / "edited_provinces.png"
    Image.fromarray(mod_rgb, "RGB").save(ext_path, "PNG")

    # Preview without AA cleanup
    prev_raw = ws.import_provinces_preview(path=str(ext_path), clean_aa=False)
    assert prev_raw["same_size"] is True
    assert prev_raw["aa_count"] == 1
    assert prev_raw["aa_pixels"] == 2
    assert prev_raw["new_count"] == 2
    assert "x77CC88" in prev_raw["new_sample"]
    assert "x123456" in prev_raw["new_sample"]
    assert prev_raw["removed_count"] == 1
    assert "x330000" in prev_raw["removed_sample"]

    # Preview WITH AA cleanup using cached SHA-1 (no re-upload)
    prev_clean = ws.import_provinces_preview(import_sha1=prev_raw["import_sha1"], clean_aa=True)
    assert prev_clean["aa_cleaned_pixels"] == 2
    assert prev_clean["aa_remaining_pixels"] == 0
    assert prev_clean["new_count"] == 1
    assert prev_clean["new_sample"] == ["x77CC88"]
    assert prev_clean["removed_sample"] == ["x330000"]

    # Apply smart import
    ws.apply(
        {
            "op": "import_provinces",
            "import_sha1": prev_raw["import_sha1"],
            "filename": "edited_provinces.png",
            "sync": True,
            "clean_aa": True,
            "aa_max_px": 3,
        }
    )

    assert "x77CC88" in ws.pstate and ws.pstate["x77CC88"] == "STATE_ALPHA"
    assert ws.powner.get("x77CC88") == ws.powner.get("x110000")
    assert "x77CC88" in p.terrain
    assert "x123456" not in ws.pstate
    assert int((ws.pm() == cint("x123456")).sum()) == 0
    assert "x330000" not in ws.pstate
    assert "x330000" not in p.states["STATE_ALPHA"]["provinces"]

    # Pending Changes Map touched_summary must include affected provinces & states
    touched_provs, touched_states = ws.touched_summary()
    assert "x77CC88" in touched_provs
    assert "STATE_ALPHA" in touched_states

    # Undo & redo preserve full fidelity
    ws.undo()
    assert "x77CC88" not in ws.pstate
    assert "x330000" in ws.pstate
    ws.redo_one()
    assert "x77CC88" in ws.pstate
    assert "x330000" not in ws.pstate

    # Save & undo_last_save round-trip cleanly
    res = ws.save()
    assert any("provinces.png" in f for f in res["files"])
    p_after = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    assert "x77CC88" in p_after.province_state
    assert "x330000" not in p_after.province_state

    edits.undo_last_save(p_after)
    p_restored = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    assert "x77CC88" not in p_restored.province_state
    assert "x330000" in p_restored.province_state


def test_import_provinces_size_mismatch_terrain_key_and_touched_summary(mini_sandbox, tmp_path):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    key_before = terrain._key(p)
    # Create a smaller custom-size PNG (64x48)
    small = np.zeros((48, 64, 3), dtype=np.uint8)
    small[:, :] = (0x11, 0x00, 0x00)
    small_path = tmp_path / "custom_size.png"
    Image.fromarray(small, "RGB").save(small_path, "PNG")

    prev = ws.import_provinces_preview(path=str(small_path))
    assert prev["same_size"] is False
    assert prev["import_size"] == [64, 48]

    # Refuses sync=True on dimension mismatch
    with pytest.raises(EditError, match="Turn off 'Sync"):
        ws.apply({"op": "import_provinces", "import_sha1": prev["import_sha1"], "sync": True})

    # Succeeds with sync=False, updates project dimensions & terrain cache key, and populates touched_summary
    ws.apply({"op": "import_provinces", "import_sha1": prev["import_sha1"], "sync": False})
    assert (p.map_w, p.map_h) == (64, 48)
    assert terrain._key(p) != key_before
    # terrain.heights(p) must produce (48, 64) matching the new dimensions instead of stale cached shape
    h_arr = terrain.heights(p)
    assert h_arr.shape == (48, 64)
    touched_provs, touched_states = ws.touched_summary()
    assert "x110000" in touched_provs
    assert "STATE_ALPHA" in touched_states

    ws.save()
    saved_img = Image.open(os.path.join(mini_sandbox["mod"], "map_data", "provinces.png"))
    assert saved_img.size == (64, 48)


def test_import_provinces_security_limits_validation_and_cache_eviction(mini_sandbox, tmp_path, monkeypatch):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    # 1. Non-PNG (valid JPEG masquerading as .png) rejected before pixel decode
    jpg_path = tmp_path / "fake.png"
    Image.fromarray(np.zeros((16, 16, 3), dtype=np.uint8), "RGB").save(jpg_path, "JPEG")
    with pytest.raises(EditError, match="not a valid PNG|Only PNG"):
        ws.import_provinces_preview(path=str(jpg_path))

    # 2. Decompression bomb header (13000x13000 = 169M px > 128M limit) rejected BEFORE img.load()
    bomb_path = tmp_path / "bomb.png"
    bomb_path.write_bytes(_make_fake_png_header(13000, 13000))
    with pytest.raises(EditError, match="pixel safety limit"):
        ws.import_provinces_preview(path=str(bomb_path))

    # 3. Single dimension exceeding MAX_IMPORT_DIM (25000x10) rejected BEFORE img.load()
    wide_path = tmp_path / "wide.png"
    wide_path.write_bytes(_make_fake_png_header(25000, 10))
    with pytest.raises(EditError, match="outside the supported range"):
        ws.import_provinces_preview(path=str(wide_path))

    # 4. Non-regular path (directory) rejected cleanly with EditError
    with pytest.raises(EditError, match="Not a regular file"):
        ws.import_provinces_preview(path=str(tmp_path))

    # 5. Oversized local file rejected by pre-read stat size check
    orig_png = p.file("map_data/provinces.png")
    monkeypatch.setattr(province_ops, "MAX_IMPORT_BYTES", 64)
    with pytest.raises(EditError, match="too large"):
        ws.import_provinces_preview(path=orig_png)
    monkeypatch.undo()

    # 6. Path traversal in import_sha1 rejected strictly
    with pytest.raises(EditError, match="Invalid import reference"):
        ws.apply({"op": "import_provinces", "import_sha1": "../../etc/passwd", "sync": False})

    # 7. Palette ("P") PNG with transparency chunk is accurately flagged as has_alpha=True
    pal_img = Image.new("P", (16, 16), 0)
    pal_img.putpalette([17, 0, 0, 34, 0, 0] + [0] * (768 - 6))
    pal_path = tmp_path / "pal_alpha.png"
    pal_img.save(pal_path, "PNG", transparency=0)
    prev_pal = ws.import_provinces_preview(path=str(pal_path))
    assert prev_pal["has_alpha"] is True

    # 8. Cache pruning caps unreferenced files while strictly preserving active op SHA-1
    monkeypatch.setattr(province_ops, "MAX_IMPORT_CACHE_FILES", 2)
    orig_rgb = np.asarray(Image.open(orig_png).convert("RGB"), dtype=np.uint8)
    keep_rgb = orig_rgb.copy()
    keep_rgb[0, 0] = (0x77, 0xCC, 0x88)
    keep_p = tmp_path / "keep.png"
    Image.fromarray(keep_rgb, "RGB").save(keep_p, "PNG")
    prev_keep = ws.import_provinces_preview(path=str(keep_p))
    ws.apply({"op": "import_provinces", "import_sha1": prev_keep["import_sha1"], "sync": False})

    # Store 4 extra unreferenced previews so cache pruning runs
    for i in range(4):
        img_i = np.full((16, 16, 3), (10 + i, 20, 30), dtype=np.uint8)
        pi = tmp_path / f"extra_{i}.png"
        Image.fromarray(img_i, "RGB").save(pi, "PNG")
        ws.import_provinces_preview(path=str(pi))

    cache_dir = province_ops._import_cache_dir()
    cached_pngs = [f for f in os.listdir(cache_dir) if f.endswith(".png")]
    assert f"{prev_keep['import_sha1']}.png" in cached_pngs
    assert len(cached_pngs) <= 3  # 2 cap + 1 protected active op


def test_import_provinces_cross_kind_and_inland_port_safety(mini_sandbox, tmp_path):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    png_src = p.file("map_data/provinces.png")
    orig_rgb = np.asarray(Image.open(png_src).convert("RGB"), dtype=np.uint8)
    pm0 = ws.pm()

    # Verify mini_mod has sea province x0000AA
    assert "x0000AA" in p.seas
    ys_sea, xs_sea = np.where(pm0 == cint("x0000AA"))
    assert len(ys_sea) > 0

    # Test 1: Paint land x110000 over ALL of sea x0000AA, plus a brand-new colour x55AA55 over half of it
    mod_rgb = orig_rgb.copy()
    half = len(ys_sea) // 2
    mod_rgb[ys_sea[:half], xs_sea[:half]] = (0x11, 0x00, 0x00)
    mod_rgb[ys_sea[half:], xs_sea[half:]] = (0x55, 0xAA, 0x55)
    cross_path = tmp_path / "cross_kind.png"
    Image.fromarray(mod_rgb, "RGB").save(cross_path, "PNG")

    prev = ws.import_provinces_preview(path=str(cross_path))
    ws.apply({"op": "import_provinces", "import_sha1": prev["import_sha1"], "sync": True})

    # New colour drawn over sea MUST NOT be auto-registered
    assert "x55AA55" not in ws.pstate and "x55AA55" not in p.seas
    # naval_network.txt must NOT have x0000AA replaced with land province x110000 or unregistered x55AA55!
    nav_path = p.file(province_ops.NAVAL_REL)
    if nav_path:
        nav_txt = ws.text(nav_path)
        assert "province=x55AA55" not in nav_txt
        # x0000AA sea node should have been dropped rather than turned into a land province sea-node
        assert "province=x0000AA" not in nav_txt

    ws.undo()

    # Test 2: Inland port protection during import_provinces repoint
    # Move STATE_ALPHA's port picture onto an inland-only new province x66DD66 (surrounded completely by x110000)
    y1, x1 = np.where(pm0 == cint("x110000"))
    # Find port picture coords for STATE_ALPHA if present
    pics = [pc for pc in ws.pictures_info() if pc.get("state") == "STATE_ALPHA" and pc.get("kind") == "port"]
    if pics:
        pc = pics[0]
        H, W = pm0.shape
        px, py = int(pc["x"]), province_ops.picture_row(float(pc["z"]), H)
        old_port_prov = ws.locators.get("STATE_ALPHA", {}).get("port")
        # Carve an inland island of x220000 (not touching x0000FF) around the port picture if needed,
        # or cover the entire sea strip next to (px, py) with x110000 and paint x66DD66 strictly inland at (px, py).
        mod2 = orig_rgb.copy()
        # Make a 5x5 inland patch of x66DD66 centered on (px, py), surrounded by a 2px ring of x110000 (no sea!)
        y_lo, y_hi = max(0, py - 4), min(H, py + 5)
        x_lo, x_hi = max(0, px - 4), min(W, px + 5)
        mod2[y_lo:y_hi, x_lo:x_hi] = (0x11, 0x00, 0x00)
        iy_lo, iy_hi = max(0, py - 2), min(H, py + 3)
        ix_lo, ix_hi = max(0, px - 2), min(W, px + 3)
        mod2[iy_lo:iy_hi, ix_lo:ix_hi] = (0x66, 0xDD, 0x66)
        inland_path = tmp_path / "inland_port.png"
        Image.fromarray(mod2, "RGB").save(inland_path, "PNG")
        prev2 = ws.import_provinces_preview(path=str(inland_path))
        ws.apply({"op": "import_provinces", "import_sha1": prev2["import_sha1"], "sync": True})
        # Port locator MUST NOT be set to inland province x66DD66
        assert ws.locators.get("STATE_ALPHA", {}).get("port") != "x66DD66"
        assert ws.locators.get("STATE_ALPHA", {}).get("port") == old_port_prov
        assert any("inland province x66DD66" in n for n in ws.notes[-1]["notes"])
        ws.undo()

    # Test 3 (Blocker R2-1): Erase STATE_ALPHA's port (x220000) AND x330000 simultaneously -> must NOT crash!
    mod3 = orig_rgb.copy()
    y2, x2 = np.where(pm0 == cint("x220000"))
    y3, x3 = np.where(pm0 == cint("x330000"))
    mod3[y2, x2] = (0x11, 0x00, 0x00)
    mod3[y3, x3] = (0x11, 0x00, 0x00)
    multi_path = tmp_path / "multi_remove_port.png"
    Image.fromarray(mod3, "RGB").save(multi_path, "PNG")
    prev3 = ws.import_provinces_preview(path=str(multi_path))
    ws.apply({"op": "import_provinces", "import_sha1": prev3["import_sha1"], "sync": True})
    assert "x220000" not in ws.pstate and "x330000" not in ws.pstate
    # Remaining x110000 touches sea now so port is x110000 (or safely removed if landlocked), never a vanished prov
    cur_port = ws.locators.get("STATE_ALPHA", {}).get("port")
    assert cur_port in ("x110000", None)
    ws.undo()

    # Test 4 (Blocker R2-3): naval_network.txt type=land_to_sea node refuses sea province, accepts land province
    H, W = pm0.shape
    node_py = province_ops.node_row(33.0, H)
    node_px = 48
    # 4a: Paint sea x0000AA under the land_to_sea node (x220000 at x=48, y=33) -> must refuse overwriting with x0000AA!
    mod4a = orig_rgb.copy()
    mod4a[max(0, node_py - 1) : min(H, node_py + 2), max(0, node_px - 1) : min(W, node_px + 2)] = (0x00, 0x00, 0xAA)
    p4a = tmp_path / "land_to_sea_eroded.png"
    Image.fromarray(mod4a, "RGB").save(p4a, "PNG")
    prev4a = ws.import_provinces_preview(path=str(p4a))
    ws.apply({"op": "import_provinces", "import_sha1": prev4a["import_sha1"], "sync": True})
    nav_after_sea = ws.text(p.file(province_ops.NAVAL_REL))
    assert "province=x0000AA x=48 y=33" not in nav_after_sea
    assert "province=x220000 x=48 y=33" in nav_after_sea
    ws.undo()

    # 4b: Paint land x110000 under the land_to_sea node -> MUST validly repoint to x110000!
    mod4b = orig_rgb.copy()
    mod4b[max(0, node_py - 1) : min(H, node_py + 2), max(0, node_px - 1) : min(W, node_px + 2)] = (0x11, 0x00, 0x00)
    p4b = tmp_path / "land_to_sea_repointed.png"
    Image.fromarray(mod4b, "RGB").save(p4b, "PNG")
    prev4b = ws.import_provinces_preview(path=str(p4b))
    ws.apply({"op": "import_provinces", "import_sha1": prev4b["import_sha1"], "sync": True})
    nav_after_land = ws.text(p.file(province_ops.NAVAL_REL))
    assert "province=x110000 x=48 y=33" in nav_after_land
    ws.undo()


def test_clean_aa_vectorized_dateline_wrap():
    # 5x6 array: pixel at (y=2, x=0) is AA colour 99, its wrapped west neighbour (y=2, x=5) and north/south/east are 11
    arr = np.full((5, 6), 11, dtype=np.int32)
    arr[2, 0] = 99
    arr[2, 1] = 22  # 1 east neighbour is 22; 3 neighbours (north, south, wrapped west) are 11
    cleaned, n_clean, n_rem = province_ops._clean_aa_pixels(arr, [99])
    assert n_clean == 1 and n_rem == 0
    assert int(cleaned[2, 0]) == 11


def test_internal_road_add_and_remove_description_and_test_card(mini_sandbox):
    p = project.Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    info = ws.road_info("STATE_ALPHA")
    assert "city" in info["hubs"] and "farm" in info["hubs"]

    ws.apply(
        {
            "op": "road",
            "type": "railway",
            "from": "STATE_ALPHA",
            "from_kind": "city",
            "to": "STATE_ALPHA",
            "to_kind": "farm",
            "points": [],
        }
    )
    after = ws.road_info("STATE_ALPHA")
    inner = [l for l in after["links"] if l["to"] == "STATE_ALPHA"]
    assert any({l["from_kind"], l["to_kind"]} == {"city", "farm"} and l["type"] == "railway" for l in inner)

    assert "inside" in ws.notes[-1]["what"].lower()
    ws.save()
    card = test_card.test_card(ws)
    assert "run inside" in card["text"].lower()
    assert "border of" not in card["text"].lower()

    # Now remove that internal link and verify intra-state remove wording + test card!
    ws.apply(
        {
            "op": "road_remove",
            "from": "STATE_ALPHA",
            "from_kind": "city",
            "to": "STATE_ALPHA",
            "to_kind": "farm",
        }
    )
    assert "inside" in ws.notes[-1]["what"].lower()
    ws.save()
    card_rm = test_card.test_card(ws)
    assert "inside" in card_rm["text"].lower()
    assert "between alpha and alpha" not in card_rm["text"].lower()


# ---------- Live-app Chromium Playwright E2E test driving every v2.0.1 workflow ----------


@pytest.fixture()
def live_v201_server(tmp_path, monkeypatch):
    root = os.path.dirname(os.path.abspath(__file__))
    fix = os.path.join(root, "fixtures")
    game_dir = str(tmp_path / "mini_game")
    mod_folder = str(tmp_path / "mods")
    os.makedirs(mod_folder, exist_ok=True)
    mod_dir = os.path.join(mod_folder, "mini_mod")
    shutil.copytree(os.path.join(fix, "mini_game"), game_dir)
    shutil.copytree(os.path.join(fix, "mini_mod"), mod_dir)

    cfg_path = str(tmp_path / "settings.json")
    monkeypatch.setattr(settings, "FILE", cfg_path)
    monkeypatch.setattr(settings, "BACKUPS", str(tmp_path / "backups"))
    monkeypatch.setattr(settings, "UNSAVED", str(tmp_path / "unsaved"))
    monkeypatch.setattr(settings, "CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("VIC3MAP_NO_OS_OPEN", "1")
    settings.put("game", game_dir)
    settings.put("mod_folder", mod_folder)

    old_state = dict(webapp.state)
    webapp.state["game"] = game_dir
    server.open_project(mod_dir)
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    webapp.state["httpd"] = httpd
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield {"base": base, "game": game_dir, "mod": mod_dir, "tmp": tmp_path}
    finally:
        ws = webapp.state.get("ws")
        if ws:
            ws.discard()
        httpd.shutdown()
        httpd.server_close()
        webapp.state.clear()
        webapp.state.update(old_state)


@pytest.mark.browser
def test_live_app_v201_all_feedback_workflows(live_v201_server):
    """Drives the live browser app end-to-end via real mouse/keyboard interactions with zero errors."""
    from tests.conftest import launch_browser

    orig_png = os.path.join(live_v201_server["mod"], "map_data", "provinces.png")
    orig_rgb = np.asarray(Image.open(orig_png).convert("RGB"), dtype=np.uint8)
    orig_h, orig_w = orig_rgb.shape[:2]
    packed = (
        (orig_rgb[..., 0].astype(np.int32) << 16)
        | (orig_rgb[..., 1].astype(np.int32) << 8)
        | orig_rgb[..., 2].astype(np.int32)
    )
    y1, x1 = np.where(packed == cint("x110000"))
    cx, cy = int(round(float(x1.mean()))), int(round(float(y1.mean())))

    # External edited PNG (16px new colour x77CC88 + 2px AA fringe x123456) with tricky chars in filename
    ext_rgb = orig_rgb.copy()
    ext_rgb[cy - 2 : cy + 2, cx - 2 : cx + 2] = (0x77, 0xCC, 0x88)
    aa_y, aa_x = int(y1.min()) + 2, int(x1.min()) + 2
    ext_rgb[aa_y, aa_x] = (0x12, 0x34, 0x56)
    ext_rgb[aa_y, aa_x + 1] = (0x12, 0x34, 0x56)
    ext_path = live_v201_server["tmp"] / "ext_prov_'&test.png"
    Image.fromarray(ext_rgb, "RGB").save(ext_path, "PNG")

    # Resized PNG (64x48) to verify live resize & Undo canvas sync
    small_rgb = np.full((48, 64, 3), (0x11, 0x00, 0x00), dtype=np.uint8)
    small_path = live_v201_server["tmp"] / "resized_64x48.png"
    Image.fromarray(small_rgb, "RGB").save(small_path, "PNG")

    ref_path = live_v201_server["tmp"] / "reference_overlay_very_long_filename_check.png"
    ref_img = np.full((64, 128, 3), 180, dtype=np.uint8)
    Image.fromarray(ref_img, "RGB").save(ref_path, "PNG")

    with playwright.sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        errors = []
        page_errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        try:
            page.goto(live_v201_server["base"] + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)
            page.wait_for_function("() => document.body.dataset.bordersReady !== '0'", timeout=15000)

            # ---- 1. Pixel Brush tool-strip safety + 1x1 px REAL mouse paint + live banner ----
            # Switch to Provinces domain first, then click Pixel Brush with no selection -> must start pick mode!
            page.click(".mode-rail [data-domain='provinces']")
            page.wait_for_selector(".tool-strip [data-tool='pixel_brush']", state="visible", timeout=10000)
            page.click(".tool-strip [data-tool='pixel_brush']")
            pick_state = page.evaluate("async () => { const { S } = await import('/js/core/store.js'); return { pick: S.editPick, provTool: S.provTool }; }")
            assert pick_state["pick"] == "paintprov" and pick_state["provTool"] is None

            # Compute exact screen coordinate of map pixel (cx, cy) inside x110000
            screen_pt = page.evaluate(f"""async () => {{
                const {{ canvas, view }} = await import('/js/core/canvas.js');
                const r = canvas.getBoundingClientRect();
                return {{ x: r.left + view.ox + ({cx} + 0.5) * view.scale, y: r.top + view.oy + ({cy} + 0.5) * view.scale }};
            }}""")
            # First real mouse click picks x110000 AND auto-arms the Pixel Brush!
            page.mouse.click(screen_pt["x"], screen_pt["y"])
            page.wait_for_function(
                "async () => { const { S } = await import('/js/core/store.js'); return S.paintProv === 'x110000' && S.provTool === 'paint'; }",
                timeout=10000,
            )
            page.wait_for_selector("#edBrush")
            page.evaluate("""() => {
                const el = document.getElementById('edBrush');
                el.value = '0';
                el.dispatchEvent(new Event('input', { bubbles: true }));
            }""")
            assert page.locator("#edBrushV").inner_text().strip() == "1×1 px"
            # Live banner must immediately reflect 1x1 px
            assert "1×1 px" in page.locator("#mapbanner").inner_text()
            # Stop painting button (#edPaint) must NOT be disabled while painting
            assert not page.locator("#edPaint").is_disabled()

            # Second real mouse click on #map canvas at (cx, cy) paints EXACTLY 1 pixel!
            page.mouse.click(screen_pt["x"], screen_pt["y"])
            page.wait_for_function(
                "() => document.getElementById('pendingBadge')?.textContent === '1' && !document.getElementById('pendingBadge').hidden",
                timeout=15000,
            )
            note_1px = page.evaluate(
                "async () => (await import('/js/core/store.js')).S.ES.edits[0].notes.join(' ')"
            )
            assert "(1 px)" in note_1px, f"Expected real 1x1 px click paint, got: {note_1px}"

            # Stop paint mode & undo back to clean baseline
            page.click("#edPaint")
            page.click("#tbUndo")
            page.wait_for_function(
                "() => document.getElementById('pendingBadge')?.hidden === true",
                timeout=15000,
            )

            # ---- 2. Intra-state road planning + WCAG Enter safety + Clean/Dirty Ctrl+S + #dlgAdd ----
            page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { pIndex } = await import('/js/core/mapdata.js');
                const { setMapDomain } = await import('/js/app/shell.js');
                const { editPanel } = await import('/js/edit/panel.js');
                S.editSel.clear();
                S.editSel.add(pIndex('x110000'));
                setMapDomain('roads');
                editPanel();
            }""")
            page.wait_for_selector("#edRdInnerNew", timeout=15000)
            page.click("#edRdInnerNew")
            page.wait_for_selector("#edRoadPlannerCard", timeout=15000)

            # Planner card visible at top of inspector; floating banner shows Add route (Enter) + Close
            planner_box = page.locator("#edRoadPlannerCard").bounding_box()
            scroll_box = page.locator("#edScroll").bounding_box()
            assert planner_box and scroll_box
            assert planner_box["y"] < scroll_box["y"] + scroll_box["height"]
            assert page.locator("#bannerAct").is_visible()
            assert "Add route" in page.locator("#bannerAct").inner_text()
            assert "Close the planner" in page.locator("#bannerStop").inner_text()

            # WCAG 2.1.1 check: pressing Enter while focused on Close button MUST close (NOT commit!)
            page.locator("#edRrClose").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.getElementById('edRoadPlannerCard')", timeout=10000)
            assert page.locator("#pendingBadge").is_hidden()

            # Re-open planner; verify changing selection to REGION_BETA does NOT clobber S.RD (UX Blocker B)
            page.click("#edRdInnerNew")
            page.wait_for_selector("#edRoadPlannerCard", timeout=15000)
            rd_state_after_sel = page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { pIndex } = await import('/js/core/mapdata.js');
                const { editPanel } = await import('/js/edit/panel.js');
                S.editSel.clear();
                S.editSel.add(pIndex('x440000'));
                editPanel();
                return { rdState: S.RD && S.RD.state, rrFrom: S.RR && S.RR.from, cardVis: !!document.getElementById('edRoadPlannerCard') };
            }""")
            assert rd_state_after_sel == {"rdState": "STATE_ALPHA", "rrFrom": "STATE_ALPHA", "cardVis": True}
            # Restore selection to STATE_ALPHA, blur controls, and press Enter to commit via banner
            page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { pIndex } = await import('/js/core/mapdata.js');
                S.editSel.clear();
                S.editSel.add(pIndex('x110000'));
                if (document.activeElement) document.activeElement.blur();
            }""")
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.getElementById('pendingBadge')?.textContent === '1' && !document.getElementById('edRoadPlannerCard')",
                timeout=15000,
            )
            road_what = page.evaluate("async () => (await import('/js/core/store.js')).S.ES.edits[0].what")
            assert "inside" in road_what.lower(), road_what

            # Re-open existing internal link (clean/unmodified): Ctrl+S should quietly close without nagging modal
            page.wait_for_selector("[data-rdinner='0']", timeout=15000)
            page.click("[data-rdinner='0']")
            page.wait_for_selector("#edRoadPlannerCard", timeout=15000)
            page.keyboard.press("Control+s")
            page.wait_for_selector("#ws-review.active", timeout=10000)
            assert page.locator("#dlgAdd").count() == 0

            # Now make a real draft change (switch railway -> road) and press Ctrl+S -> #dlgAdd commits AND opens Review!
            page.click("#wsTab-map")
            page.wait_for_selector("[data-rdinner='0']", timeout=10000)
            page.click("[data-rdinner='0']")
            page.wait_for_selector("#edRrType", timeout=10000)
            page.select_option("#edRrType", "road")
            page.keyboard.press("Control+s")
            page.wait_for_selector("#dlgAdd", timeout=10000)
            assert page.locator("#dlgDiscard").inner_text().strip() == "Discard draft"
            page.click("#dlgAdd")
            page.wait_for_selector("#ws-review.active", timeout=15000)
            page.wait_for_function(
                "() => document.getElementById('pendingBadge')?.textContent === '2'",
                timeout=15000,
            )

            # ---- 3. External provinces.png Smart Import + Error Clears Stale Preview + Resize & Undo ----
            page.click("#wsTab-map")
            page.wait_for_timeout(120)
            page.click(".mode-rail [data-domain='provinces']")
            page.wait_for_selector("#sec-import-provinces")
            page.evaluate("""async () => {
                const { openSection } = await import('/js/edit/panel.js');
                openSection('import-provinces');
            }""")
            page.wait_for_selector("#edImpFile", state="attached", timeout=10000)
            page.set_input_files("#edImpFile", str(ext_path))
            page.wait_for_selector("#edImpPreview", timeout=15000)

            preview_text = page.locator("#edImpPreview").inner_text()
            assert "Possible anti-aliasing" in preview_text, preview_text
            assert "x77CC88" in preview_text, preview_text

            # Toggle AA cleanup checkbox and verify cleaned pixel count appears
            page.check("#edImpCleanAA")
            page.wait_for_function(
                "() => (document.getElementById('edImpPreview')?.innerText || '').includes('Cleaned 2 px')",
                timeout=15000,
            )

            # Queue the import into the change list
            page.click("#edImpApply")
            page.wait_for_function(
                "() => document.getElementById('pendingBadge')?.textContent === '3'",
                timeout=15000,
            )
            has_new_prov = page.evaluate(
                "async () => (await import('/js/core/store.js')).S.D.provinces.includes('x77CC88')"
            )
            assert has_new_prov is True

            # Trigger an invalid path load via Enter -> must show error and clear any stale preview
            assert errors == [], f"Unexpected browser errors before invalid-path check: {errors}"
            page.fill("#edImpPath", str(live_v201_server["tmp"] / "does_not_exist.png"))
            page.locator("#edImpPath").press("Enter")
            page.wait_for_selector("#edImpErr", timeout=10000)
            assert page.locator("#edImpPreview").count() == 0
            # Expect exactly the single intentional HTTP 400 console log for does_not_exist.png
            assert len(errors) <= 1 and all("400" in e for e in errors), errors
            errors.clear()

            # Resize import (64x48), switch to Review (hiding #ws-map!), Undo from Review,
            # return to Map & wheel-zoom -> must NOT produce scale=0 or infinite-loop freeze (Blocker R2-2)!
            page.set_input_files("#edImpFile", str(small_path))
            page.wait_for_selector("#edImpPreview", timeout=15000)
            assert page.locator("#edImpSync").is_disabled()
            page.click("#edImpApply")
            page.wait_for_function(
                "async () => { const { S } = await import('/js/core/store.js'); return S.W === 64 && S.H === 48 && S.modeCanvas.width === 64; }",
                timeout=15000,
            )
            page.click("#wsTab-review")
            page.wait_for_selector("#ws-review.active", timeout=10000)
            page.click("#tbUndo")
            page.wait_for_function(
                f"async () => {{ const {{ S }} = await import('/js/core/store.js'); return S.W === {orig_w} && S.H === {orig_h} && S.modeCanvas.width === {orig_w}; }}",
                timeout=15000,
            )
            page.click("#wsTab-map")
            page.wait_for_selector("#ws-map.active", timeout=10000)
            view_after_undo = page.evaluate("async () => { const { view } = await import('/js/core/canvas.js'); return { scale: view.scale, ox: view.ox, oy: view.oy }; }")
            assert view_after_undo["scale"] > 0 and view_after_undo["scale"] < 1e6
            # Wheel zoom on the restored canvas must stay finite and responsive
            map_box = page.locator("#map").bounding_box()
            page.mouse.move(map_box["x"] + map_box["width"] / 2, map_box["y"] + map_box["height"] / 2)
            page.mouse.wheel(0, -120)
            view_after_wheel = page.evaluate("async () => { const { view } = await import('/js/core/canvas.js'); return { scale: view.scale, ox: view.ox, oy: view.oy }; }")
            assert view_after_wheel["scale"] > view_after_undo["scale"] and abs(view_after_wheel["ox"]) < 1e7

            # ---- 4. Reference Image Overlay in Layers + Zero HUD Overlap at 1280x720 ----
            page.click("#layersBtn")
            page.wait_for_selector("#layRefPick", timeout=5000)
            page.set_input_files("#layRefFile", str(ref_path))
            page.wait_for_selector("#layRefName:not([hidden])", timeout=10000)
            assert "reference_overlay" in page.locator("#layRefName").inner_text()
            has_ref = page.evaluate("async () => !!(await import('/js/core/store.js')).S.REF_OVERLAY?.bitmap")
            assert has_ref is True

            # Verify #layersPop stays strictly inside viewport and never collides with #modes
            pop_box = page.locator("#layersPop").bounding_box()
            modes_box = page.locator("#modes").bounding_box()
            assert pop_box and modes_box
            assert pop_box["y"] >= 0 and pop_box["y"] + pop_box["height"] <= 720
            assert pop_box["x"] >= 0 and pop_box["x"] + pop_box["width"] <= 1280
            # No overlap between layersPop and map modes bar
            overlaps_modes = not (
                pop_box["x"] + pop_box["width"] <= modes_box["x"]
                or modes_box["x"] + modes_box["width"] <= pop_box["x"]
                or pop_box["y"] + pop_box["height"] <= modes_box["y"]
                or modes_box["y"] + modes_box["height"] <= pop_box["y"]
            )
            assert not overlaps_modes, f"layersPop {pop_box} overlapped #modes {modes_box}"

            page.click("#layRefClear")
            page.wait_for_timeout(80)
            has_ref_after = page.evaluate("async () => !!(await import('/js/core/store.js')).S.REF_OVERLAY")
            assert has_ref_after is False

            # Zero unexpected console errors or uncaught JS errors across the entire live session
            assert page_errors == [], f"Uncaught page errors: {page_errors}"
            assert errors == [], f"Browser console errors: {errors}"
        finally:
            browser.close()
