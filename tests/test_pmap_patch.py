"""Task 2.1: Session-stable province indices, dirty-rect /api/edit/pmap_patch, and adaptive Uint16/Uint32 pidx."""

import base64
import io
import json
import threading
import urllib.request

import numpy as np
import pytest
from PIL import Image


def _req(base, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method="GET" if body is None else "POST")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


@pytest.fixture
def mini_server(mini_sandbox):
    from engine import routes
    from engine import server as srv

    srv.state["game"] = mini_sandbox["game"]
    srv.state["pmap_mutation_rev"] = 0
    srv.state["pmap_rev"] = 0
    srv.state["pmap_patches"] = {}
    srv.state["session_provinces"] = None
    routes.open_project(mini_sandbox["mod"])
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None
    srv.state["session_provinces"] = None


def _decode_png(raw):
    return np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.uint8)


def test_pmap_patch_and_session_stable_indices(mini_server):
    # Initial map data & full baseline pixels
    _, _, raw_data = _req(mini_server, "/api/data")
    d0 = json.loads(raw_data)
    provs0 = d0["provinces"]
    rev0 = d0["pmap_rev"]
    assert provs0 == sorted(provs0)
    _, _, png0 = _req(mini_server, "/map/provinces.png")
    img = _decode_png(png0).copy()

    # Find a land province with enough pixels to split
    land_idx = next(i for i, t in enumerate(d0["ptype"]) if t == 0 and d0["pstate"][i] >= 0)
    land_pid = provs0[land_idx]
    target_col = int(land_pid[1:], 16)
    packed = (img[..., 0].astype(np.int32) << 16) | (img[..., 1].astype(np.int32) << 8) | img[..., 2]
    ys, xs = np.nonzero(packed == target_col)
    mx = int(round(float(xs.mean())))
    y0, y1 = int(ys.min()), int(ys.max())

    # 1. Non-pixel op (terrain) must NOT bump pmap_rev
    _, _, res_t = _req(
        mini_server,
        "/api/edit/op",
        {"op": {"op": "terrain", "provinces": [land_pid], "terrain": "hills"}},
    )
    dt = json.loads(res_t)["data"]
    assert dt["pmap_rev"] == rev0
    _, _, patch_same = _req(mini_server, f"/api/edit/pmap_patch?since={rev0}")
    psame = json.loads(patch_same)
    assert psame["full"] is False and psame["rects"] == []

    # 2. Split line forcing a LOW hex colour (x010101) — must append at END, never shifting existing indices!
    _, _, res_split = _req(
        mini_server,
        "/api/edit/op",
        {
            "op": {
                "op": "split_line",
                "provinces": [land_pid],
                "a": [mx, max(0, y0 - 1)],
                "b": [mx, min(img.shape[0] - 1, y1 + 1)],
                "new_side": "smaller",
                "_new": {land_pid: "x010101"},
            }
        },
    )
    ds = json.loads(res_split)["data"]
    rev1 = ds["pmap_rev"]
    assert rev1 == rev0 + 1
    assert ds["provinces"][: len(provs0)] == provs0
    assert ds["provinces"][-1] == "x010101"

    # Fetch dirty-rect patch and apply it onto our local RGB buffer
    _, _, patch_raw = _req(mini_server, f"/api/edit/pmap_patch?since={rev0}")
    patch = json.loads(patch_raw)
    assert patch["full"] is False
    assert patch["rev"] == rev1
    assert len(patch["rects"]) >= 1
    for rc in patch["rects"]:
        buf = np.frombuffer(base64.b64decode(rc["rgb_b64"]), dtype=np.uint8).reshape(rc["h"], rc["w"], 3)
        img[rc["y"] : rc["y"] + rc["h"], rc["x"] : rc["x"] + rc["w"]] = buf

    # Compare patched local buffer byte-for-byte against full /map/provinces.png
    _, _, png1 = _req(mini_server, "/map/provinces.png")
    assert np.array_equal(img, _decode_png(png1))

    # 3. Undo must also produce a clean dirty-rect patch restoring original pixels
    _, _, res_undo = _req(mini_server, "/api/edit/undo", {})
    rev2 = json.loads(res_undo)["data"]["pmap_rev"]
    assert rev2 == rev1 + 1
    _, _, patch_u_raw = _req(mini_server, f"/api/edit/pmap_patch?since={rev1}")
    patch_u = json.loads(patch_u_raw)
    assert patch_u["full"] is False
    for rc in patch_u["rects"]:
        buf = np.frombuffer(base64.b64decode(rc["rgb_b64"]), dtype=np.uint8).reshape(rc["h"], rc["w"], 3)
        img[rc["y"] : rc["y"] + rc["h"], rc["x"] : rc["x"] + rc["w"]] = buf
    assert np.array_equal(img, _decode_png(png0))

    # 4. Stale/invalid `since` returns {full: true}
    _, _, stale_raw = _req(mini_server, "/api/edit/pmap_patch?since=-5")
    assert json.loads(stale_raw)["full"] is True
    _, _, bad_raw = _req(mini_server, "/api/edit/pmap_patch?since=abc")
    assert json.loads(bad_raw)["full"] is True


def test_adaptive_pidx_and_dirty_patch_in_browser(mini_server):
    from tests.conftest import launch_browser

    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.add_init_script("localStorage.setItem('editMode', 'tools')")
            errors = []
            provinces_png_reqs = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on(
                "response",
                lambda r: errors.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 else None,
            )
            page.on(
                "request",
                lambda r: provinces_png_reqs.append(r.url) if "/map/provinces.png" in r.url else None,
            )
            page.goto(mini_server + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

            # Check adaptive Uint16 vs Uint32 allocation & promotion
            res = page.evaluate("""async () => {
              const md = await import('/js/core/mapdata.js');
              const { S } = await import('/js/core/store.js');
              const savedPidx = S.pidx, savedNone = S.NONE;
              md.allocPidx(16, 100);
              const smallIs16 = S.pidx instanceof Uint16Array && md.getNone() === 65535 && md.isNone(S.pidx[0]);
              S.pidx[1] = 42;
              const promoted = md.promotePidxIfNeeded(70000);
              const bigIs32 = S.pidx instanceof Uint32Array && md.getNone() === 0xFFFFFFFF
                && md.isNone(S.pidx[0]) && S.pidx[1] === 42;
              md.allocPidx(16, 70000);
              const direct32 = S.pidx instanceof Uint32Array && md.getNone() === 0xFFFFFFFF;
              // Restore real map state
              S.pidx = savedPidx; S.NONE = savedNone;
              return { smallIs16, promoted, bigIs32, direct32 };
            }""")
            assert res == {"smallIs16": True, "promoted": True, "bigIs32": True, "direct32": True}

            # Apply a split_line through editSend and confirm /map/provinces.png was NOT re-downloaded
            before_png_count = len(provinces_png_reqs)
            applied = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { editSend } = await import('/js/edit/send.js');
              const idx = S.D.ptype.findIndex((t, i) => t === 0 && S.D.pstate[i] >= 0);
              const pid = S.D.provinces[idx];
              const mx = Math.floor((S.bx0[idx] + S.bx1[idx]) / 2);
              const j = await editSend('op', {
                op: { op: 'split_line', provinces: [pid], a: [mx, Math.max(0, S.by0[idx] - 1)], b: [mx, Math.min(S.H - 1, S.by1[idx] + 1)], new_side: 'smaller' }
              });
              return { ok: !!j, rev: S.pmapRev, newCount: S.D.provinces.length };
            }""")
            assert applied["ok"] is True
            assert len(provinces_png_reqs) == before_png_count, (
                "dirty-rect patch should avoid re-downloading /map/provinces.png"
            )
            assert errors == []
        finally:
            browser.close()
