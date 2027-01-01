"""Task 3.1 tests: Phase 3 backend APIs (lazy unified diffs, setup/stop, enriched mods/data, hygiene, changelog, diagnostics)."""

import json
import os
import shutil
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
import pytest
from PIL import Image

from engine import server, settings, webapp


@pytest.fixture()
def phase3_server(tmp_path, monkeypatch):
    """Isolated HTTP server backed by a temp copy of mini_mod + mini_game + mini_submod."""
    root = os.path.dirname(os.path.abspath(__file__))
    fix = os.path.join(root, "fixtures")
    game_dir = str(tmp_path / "mini_game")
    mod_folder = str(tmp_path / "mods")
    os.makedirs(mod_folder, exist_ok=True)
    mod_dir = os.path.join(mod_folder, "mini_mod")
    sub_dir = os.path.join(mod_folder, "mini_submod")
    shutil.copytree(os.path.join(fix, "mini_game"), game_dir)
    shutil.copytree(os.path.join(fix, "mini_mod"), mod_dir)
    shutil.copytree(os.path.join(fix, "mini_submod"), sub_dir)

    cfg_path = str(tmp_path / "settings.json")
    monkeypatch.setattr(settings, "FILE", cfg_path)
    monkeypatch.setattr(settings, "BACKUPS", str(tmp_path / "backups"))
    monkeypatch.setattr(settings, "UNSAVED", str(tmp_path / "unsaved"))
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
        yield {
            "base": base,
            "game": game_dir,
            "mod_folder": mod_folder,
            "mod": mod_dir,
            "submod": sub_dir,
            "tmp": tmp_path,
        }
    finally:
        ws = webapp.state.get("ws")
        if ws:
            ws.discard()
        httpd.shutdown()
        httpd.server_close()
        webapp.state.clear()
        webapp.state.update(old_state)


def _get(base, path):
    with urlopen(base + path) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def _get_json(base, path):
    code, _, raw = _get(base, path)
    return code, json.loads(raw.decode("utf-8"))


def _post_json(base, path, body):
    req = Request(
        base + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_lazy_diff_text_binary_truncation_and_copied_vanilla(phase3_server):
    base = phase3_server["base"]

    # 1. Queue a text edit (city_scale modifies vanilla spline_styles + creates graphics defines)
    code, res = _post_json(
        base,
        "/api/edit/op",
        {"op": {"op": "city_scale", "defines": {"MESH_SCALE": 0.5, "GRID_SCALE": 0.6}, "spline_widths": {"railroad": 1.2}}},
    )
    assert code == 200, res

    # 2. Queue a pixel edit (split_line on a land province in STATE_ALPHA)
    code, data = _get_json(base, "/api/data")
    assert code == 200
    assert data["map_w"] == 128 and data["map_h"] == 64
    assert any(c["tag"] == "AAA" and "capital" in c and "states" in c for c in data["countries"])
    assert any(s["key"] == "STATE_ALPHA" and isinstance(s["owners"], list) for s in data["states"])

    # Paint a tiny 2px new province inside a real interior pixel of STATE_ALPHA so provinces.png changes
    st_alpha = next(i for i, s in enumerate(data["states"]) if s["key"] == "STATE_ALPHA")
    p0 = next(data["provinces"][i] for i, s in enumerate(data["pstate"]) if s == st_alpha and data["ptype"][i] == 0)
    mod_png = os.path.join(phase3_server["mod"], "map_data", "provinces.png")
    arr = np.asarray(Image.open(mod_png).convert("RGB"), dtype=np.uint8)
    pv = int(p0[1:], 16)
    ys, xs = np.nonzero((arr[:, :, 0] == ((pv >> 16) & 255)) & (arr[:, :, 1] == ((pv >> 8) & 255)) & (arr[:, :, 2] == (pv & 255)))
    cx, cy = int(xs[len(xs) // 2]), int(ys[len(ys) // 2])
    code, res = _post_json(
        base,
        "/api/edit/op",
        {"op": {"op": "paint", "target": "new", "inside": p0, "points": [[cx, cy], [cx + 1, cy]], "radius": 2}},
    )
    assert code == 200, res

    # 3. Preview lists text + binary + touched_provinces/states
    code, prev = _get_json(base, "/api/edit/preview")
    assert code == 200
    assert prev["touched_provinces"]
    rels = {f["rel"]: f for f in prev["files"]}
    assert "map_data/provinces.png" in rels
    assert rels["map_data/provinces.png"]["binary"] is True
    sp_rel = "gfx/map/spline_network/spline_styles/00_default.txt"
    assert sp_rel in rels
    assert rels[sp_rel]["copied_vanilla"] is True

    # 4. Lazy diff on text file: truncation cap + full + download
    code, d_trunc = _get_json(base, f"/api/edit/diff?file={sp_rel}&limit=4")
    assert code == 200
    assert d_trunc["binary"] is False
    assert d_trunc["copied_vanilla"] is True
    assert d_trunc["shown_lines"] <= 4
    assert d_trunc["truncated"] is (d_trunc["total_lines"] > 4)
    assert "+width = 1.2" in _get_json(base, f"/api/edit/diff?file={sp_rel}&full=1")[1]["diff"] or "1.2" in _get_json(base, f"/api/edit/diff?file={sp_rel}&full=1")[1]["diff"]

    code, ctype, patch_bytes = _get(base, f"/api/edit/diff?file={sp_rel}&download=1")
    assert code == 200
    assert "text/plain" in ctype
    assert b"@@" in patch_bytes

    # 5. Lazy diff on binary file returns Binary Summary Card
    code, d_bin = _get_json(base, "/api/edit/diff?file=map_data/provinces.png")
    assert code == 200
    assert d_bin["binary"] is True
    assert d_bin["kind"] == "image"
    assert d_bin["bytes_after"] > 0
    assert "128" in d_bin["summary"]

    # 6. Path traversal rejected
    code, err = _post_json(base, "/api/open", {"path": str(phase3_server["tmp"] / "nope")})
    assert code == 400
    try:
        _get_json(base, "/api/edit/diff?file=../settings.json")
        raise AssertionError("expected 400")
    except HTTPError as e:
        assert e.code == 400

    # 7. Discord changelog & Diagnostics
    code, ch = _get_json(base, "/api/edit/changelog")
    assert code == 200 and ch["source"] == "pending" and "**" in ch["text"]
    code, diag = _get_json(base, "/api/diagnostics")
    assert code == 200 and "Victoria 3 Map Editor Diagnostics" in diag["text"]


def test_app_setup_mods_submod_ui_and_backups(phase3_server):
    base = phase3_server["base"]

    # 1. Setup GET & POST validation
    code, st = _get_json(base, "/api/app/setup")
    assert code == 200 and st["game_valid"] is True

    code, bad = _post_json(base, "/api/app/setup", {"game": str(phase3_server["tmp"])})
    assert code == 400 and "provinces.png" in bad["error"]

    code, ok = _post_json(base, "/api/app/setup", {"game": phase3_server["game"]})
    assert code == 200 and ok["game_valid"] is True

    # 2. UI theme & split persistence
    code, ui = _post_json(base, "/api/ui", {"theme": "dark", "inspector_width": 400, "data_split": 30})
    assert code == 200 and ui["theme"] == "dark" and ui["inspector_width"] == 400 and ui["data_split"] == 30

    # 3. Enriched /api/mods includes badges + submod flag + recents
    code, mods = _get_json(base, "/api/mods")
    assert code == 200 and mods["game_valid"] is True
    by_folder = {m["folder"]: m for m in mods["mods"]}
    assert by_folder["mini_mod"]["status"] == "editable"
    assert by_folder["mini_submod"]["is_submod"] is True

    # 4. Open submod with base_mods layering
    code, opened = _post_json(base, "/api/open", {"path": phase3_server["submod"], "base_mods": [phase3_server["mod"]]})
    assert code == 200 and opened["base_mods"] == [phase3_server["mod"]]

    # 5. Backups list & open_folder
    code, bks = _get_json(base, "/api/backups")
    assert code == 200 and "backup_dir" in bks
    code, of = _post_json(base, "/api/backups/open_folder", {})
    assert code == 200 and of["path"] == bks["backup_dir"]


def test_hygiene_classifies_landlocked_stray_vs_coastal_archipelago(phase3_server):
    base = phase3_server["base"]
    # Build a synthetic fragmented province on a copy inside mod_dir:
    # Add 2 tiny detached pixels of p0: one surrounded by land of same state/owner (landlocked_stray),
    # and another province with a detached pixel touching sea (coastal_archipelago).
    mod_png = os.path.join(phase3_server["mod"], "map_data", "provinces.png")
    img = np.asarray(Image.open(mod_png).convert("RGB"), dtype=np.uint8).copy()

    # Inspect colors in STATE_ALPHA (provinces x111111, x222222, x333333) and sea
    code, data = _get_json(base, "/api/data")
    assert code == 200
    st_alpha = next(i for i, s in enumerate(data["states"]) if s["key"] == "STATE_ALPHA")
    alpha_provs = [data["provinces"][i] for i, s in enumerate(data["pstate"]) if s == st_alpha and data["ptype"][i] == 0]
    sea_provs = [data["provinces"][i] for i, t in enumerate(data["ptype"]) if t == 1]
    assert len(alpha_provs) >= 2 and sea_provs

    def hex_to_rgb(h):
        v = int(h[1:], 16)
        return ((v >> 16) & 255, (v >> 8) & 255, v & 255)

    p_a, p_b = alpha_provs[0], alpha_provs[1]
    p_sea = sea_provs[0]
    rgb_a, rgb_b, rgb_sea = hex_to_rgb(p_a), hex_to_rgb(p_b), hex_to_rgb(p_sea)

    # Find an interior pixel of p_b surrounded by p_b on all 4 sides, and drop a 1px stray of p_a there
    mask_b = (img[:, :, 0] == rgb_b[0]) & (img[:, :, 1] == rgb_b[1]) & (img[:, :, 2] == rgb_b[2])
    ys, xs = np.nonzero(mask_b)
    placed_stray = False
    for y, x in zip(ys.tolist(), xs.tolist(), strict=False):
        if 2 <= y < img.shape[0] - 2 and 2 <= x < img.shape[1] - 2:
            if mask_b[y - 1, x] and mask_b[y + 1, x] and mask_b[y, x - 1] and mask_b[y, x + 1]:
                img[y, x] = rgb_a
                placed_stray = True
                break
    assert placed_stray

    # Find an interior sea pixel and place a 1px coastal island of p_b there (touches water -> archipelago)
    mask_s = (img[:, :, 0] == rgb_sea[0]) & (img[:, :, 1] == rgb_sea[1]) & (img[:, :, 2] == rgb_sea[2])
    sys_, sxs = np.nonzero(mask_s)
    placed_island = False
    for y, x in zip(sys_.tolist(), sxs.tolist(), strict=False):
        if 2 <= y < img.shape[0] - 2 and 2 <= x < img.shape[1] - 2:
            if mask_s[y - 1, x] and mask_s[y + 1, x] and mask_s[y, x - 1] and mask_s[y, x + 1]:
                img[y, x] = rgb_b
                placed_island = True
                break
    assert placed_island

    Image.fromarray(img, "RGB").save(mod_png)
    # Reopen so base_pm includes these two pre-existing fragments
    code, _ = _post_json(base, "/api/open", {"path": phase3_server["mod"]})
    assert code == 200

    code, hyg = _post_json(base, "/api/hygiene", {})
    assert code == 200
    stray_ids = {r["province"] for r in hyg["landlocked_stray"]}
    arch_ids = {r["province"] for r in hyg["coastal_archipelago"]}
    assert p_a in stray_ids
    assert all(r["can_repair"] is True for r in hyg["landlocked_stray"])
    assert p_b in arch_ids
    assert all(r["can_repair"] is False for r in hyg["coastal_archipelago"])
