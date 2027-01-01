"""Regression tests proving every Serious finding from the Phase 2 independent code review is fixed."""

import concurrent.futures
import io
import os
import threading
import urllib.request

import numpy as np
import pytest
from PIL import Image

from tests.conftest import launch_browser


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
    req = urllib.request.Request(
        base + "/api/ui",
        data=b'{"start_screen": false, "tips": true}',
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=15).read()
    yield base, mini_sandbox
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None
    srv.state["session_provinces"] = None


def test_fix4_road_strip_unwraps_dateline(mini_ws):
    """Serious #4: Writing a dateline road via _op_road must NOT slash across the middle of the map."""
    ws = mini_ws
    pm = ws.pm()
    H, W = pm.shape
    from engine.coords import game_z
    from engine.pdx import cint

    land_states = [k for k, s in ws.p.states.items() if not s["is_sea"]]
    s_a, s_b = land_states[0], land_states[1]
    prov_a = next(p for p, s in ws.pstate.items() if s == s_a and ws._kind(p) == "land")
    prov_b = next(p for p, s in ws.pstate.items() if s == s_b and ws._kind(p) == "land")
    sea_prov = next(iter(ws.p.seas))
    pm[10:20, 0:10] = cint(prov_a)
    pm[10:20, W - 10 : W] = cint(prov_b)
    pm[10:20, 30:98] = cint(sea_prov)

    net, mp = ws._road_net()
    sid_a, sid_b = ws._sid_of(s_a), ws._sid_of(s_b)
    net.anchors[sid_a * 100] = (4.0, game_z(15.0, H))
    net.anchors[sid_b * 100] = (float(W - 4), game_z(15.0, H))
    ws.bin_put(mp, net.dump())

    sug = ws.road_suggest(s_a, "city", s_b, "city", typ="railway")
    ws._op_road(
        {
            "op": "road",
            "type": "railway",
            "from": s_a,
            "from_kind": "city",
            "to": s_b,
            "to_kind": "city",
            "points": sug["points"],
        }
    )
    net_after, _ = ws._road_net()
    a_id, b_id = sid_a * 100, sid_b * 100
    strip = next(
        pts for s, pts in net_after.strips.items() if s & 255 == 1 and {pts[0], pts[-1]} == {a_id, b_id}
    )
    for aid in strip:
        mx, _mz = net_after.anchors[aid]
        assert mx < 16.0 or mx > W - 16.0, f"Dateline road midpoint slashed across map at x={mx}"


def test_fix5_and_10a_concurrent_shoreline_and_custom_waterlevel(mini_server):
    """Serious #5 & #10a: Concurrent /api/data + /map/shoreline.png are race-free, and custom waterlevel updates shoreline."""
    base, sb = mini_server

    def hit_data(_):
        with urllib.request.urlopen(base + "/api/data", timeout=15) as r:
            return r.status

    def hit_shore(_):
        with urllib.request.urlopen(base + "/map/shoreline.png", timeout=15) as r:
            return r.read()

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        f_data = [ex.submit(hit_data, i) for i in range(6)]
        f_shore = [ex.submit(hit_shore, i) for i in range(6)]
        assert all(f.result() == 200 for f in f_data)
        pngs = [f.result() for f in f_shore]
    assert len(set(pngs)) == 1
    arr1 = np.asarray(Image.open(io.BytesIO(pngs[0])).convert("RGBA"))

    # Add a custom heightmap.heightmap with a higher waterlevel (15.0 / 50.0 * 65535 = ~19660)
    hm_cfg = os.path.join(sb["mod"], "map_data", "heightmap.heightmap")
    os.makedirs(os.path.dirname(hm_cfg), exist_ok=True)
    with open(hm_cfg, "w", encoding="utf-8") as f:
        f.write("waterlevel = 15.0\nmax_height = 50.0\n")
    with urllib.request.urlopen(base + "/map/shoreline.png", timeout=15) as r2:
        arr2 = np.asarray(Image.open(io.BytesIO(r2.read())).convert("RGBA"))
    assert not np.array_equal(arr1, arr2), "Custom waterlevel in heightmap.heightmap must change shoreline contour"


def test_fix1_2_3_6_7_8_10b_browser_regressions(mini_server):
    """Proves Serious #1, #2, #3, #6, #7, #8, #10b in headless Chromium."""
    base, _ = mini_server
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(base + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

            # Serious #6: #layersBtn and #legend must NEVER overlap in Terrain or Population modes
            for mode in ("population", "terrain"):
                page.click(f"[data-mode={mode}]")
                page.wait_for_timeout(150)
                overlap = page.evaluate("""() => {
                  const a = document.getElementById('layersBtn').getBoundingClientRect();
                  const b = document.getElementById('legend').getBoundingClientRect();
                  if (b.width === 0 || b.height === 0) return false;
                  return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
                }""")
                assert overlap is False, f"#layersBtn overlapped #legend in {mode} mode"
            page.click("[data-mode=owners]")

            # Serious #1, #2, #3, #7, #8, #10b
            res = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { editSend } = await import('/js/edit/send.js');
              const { bordersReady, invalidateBorderRects } = await import('/js/map/borders.js');
              const { labelsReady } = await import('/js/map/labels.js');
              const { loadDiff } = await import('/js/view/compare.js');
              const { lineCrossing } = await import('/js/features/shapes.js');

              await bordersReady();
              await labelsReady();

              // Serious #1: Rapid back-to-back partial invalidations must resolve bordersReady() cleanly
              invalidateBorderRects([[0, 0, 20, 20]]);
              invalidateBorderRects([[80, 30, 100, 50]]);
              await Promise.race([
                bordersReady(),
                new Promise((_, rej) => setTimeout(() => rej(new Error('bordersReady hung!')), 5000)),
              ]);

              // Serious #10b: Renaming a state updates Layer 5 labels immediately
              const st0 = S.D.states.find((s) => !s.sea);
              const oldName = st0.name;
              await editSend('op', { op: { op: 'state_name', state: st0.key, name: 'Renamed Alpha' } });
              await labelsReady();
              const labelAfterRename = S.labelAnchors.states.find((x) => x.key === st0.key)?.text;

              // Serious #2 + #3 + #7: Move in state A + split_line in state B -> Changes detects shape -> Discard clears ghost bbox AND reverts state A colour
              const landStates = S.D.states.filter((s) => !s.sea);
              const provA = S.D.pstate.findIndex((st, i) => S.D.ptype[i] === 0 && st >= 0 && S.D.states[st].key === landStates[0].key);
              const provB = S.D.pstate.findIndex((st, i) => S.D.ptype[i] === 0 && st >= 0 && S.D.states[st].key === landStates[1].key && S.bx1[i] - S.bx0[i] >= 6);
              await editSend('op', { op: { op: 'move', provinces: [S.D.provinces[provA]], to: landStates[1].key } });
              const mx = Math.floor((S.bx0[provB] + S.bx1[provB]) / 2);
              await editSend('op', {
                op: {
                  op: 'split_line',
                  provinces: [S.D.provinces[provB]],
                  a: [mx, Math.max(0, S.by0[provB] - 1)],
                  b: [mx, Math.min(S.H - 1, S.by1[provB] + 1)],
                  new_side: 'smaller',
                  _new: { [S.D.provinces[provB]]: 'x010101' },
                },
              });
              const newIdx = S.D.provinces.indexOf('x010101');
              const hadBboxBeforeDiscard = S.bx1[newIdx] >= 0;

              // Serious #3: loadDiff uses S.rawCanvas so dirty-rect split_line appears in shapeCount
              S.against = '';
              await loadDiff();
              const shapeCountAfterSplit = S.diff ? S.diff.shapeCount : 0;

              // Discard all: both move (provA) and split_line (x010101) revert together
              await editSend('discard', {});
              await bordersReady();
              const ghostBboxCleared = S.bx1[newIdx] === -1;
              const provAReverted = S.D.states[S.D.pstate[provA]].key === landStates[0].key;
              // Sample pixel of provA on S.modeCanvas to verify Layer 1 flat-fill actually reverted
              const mctx = S.modeCanvas.getContext('2d');
              const pxA = mctx.getImageData(S.bx0[provA] + 1, S.by0[provA] + 1, 1, 1).data;
              const owA = S.D.countries[S.D.powner[provA]].color;
              const modeCanvasReverted = pxA[0] === owA[0] && pxA[1] === owA[1] && pxA[2] === owA[2];

              // Serious #8: lineCrossing across x=0/W wraps instead of crossing the middle
              const cross = lineCrossing([S.W - 2, S.by0[provA] + 1], [2, S.by0[provA] + 1]);

              return {
                oldName,
                labelAfterRename,
                hadBboxBeforeDiscard,
                shapeCountAfterSplit,
                ghostBboxCleared,
                provAReverted,
                modeCanvasReverted,
                crossCount: cross.length,
              };
            }""")
            assert res["labelAfterRename"] == "Renamed Alpha"
            assert res["hadBboxBeforeDiscard"] is True
            assert res["shapeCountAfterSplit"] > 0
            assert res["ghostBboxCleared"] is True
            assert res["provAReverted"] is True
            assert res["modeCanvasReverted"] is True
            assert res["crossCount"] <= 2  # only seam provinces, NOT the middle of the map
            assert errors == []
        finally:
            browser.close()


def test_minor_polish_save_rev_line_px_and_wrap_spans(mini_server):
    """Proves minor polish fixes: save doesn't bump pmap_rev, _line_px wraps dateline,
    provBoxes splits wrapped provinces, terrain tints water, and empty wrapped provinceSpot is safe."""
    import json

    from engine.spline_ops import _line_px

    # 1. _line_px dateline wrap
    pts = _line_px((124, 15), (4, 15), map_w=128)
    assert len(pts) <= 10
    assert all(x <= 5 or x >= 123 for x, _ in pts)

    # 2. Saving after split_line does NOT needlessly bump pmap_rev; undo-save DOES bump pmap_rev
    base, _ = mini_server

    def _call(path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(base + path, data=data, method="GET" if body is None else "POST")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())

    d0 = _call("/api/data")
    land_idx = next(i for i, t in enumerate(d0["ptype"]) if t == 0 and d0["pstate"][i] >= 0)
    land_pid = d0["provinces"][land_idx]
    # Split vertically at x=20 inside the land band of mini_mod
    res_split = _call(
        "/api/edit/op",
        {"op": {"op": "split_line", "provinces": [land_pid], "a": [20, 0], "b": [20, 63], "new_side": "smaller"}},
    )
    rev_after_split = res_split["data"]["pmap_rev"]
    res_save = _call("/api/edit/save", {})
    assert res_save["data"]["pmap_rev"] == rev_after_split, "save should not trigger needless pmap reload"
    res_undo_save = _call("/api/edit/undo-save", {})
    assert res_undo_save["data"]["pmap_rev"] == rev_after_split + 1, "undo-save must bump pmap_rev"

    # 3. Browser checks: provBoxes split, wrapped Tier 4 label near seam, empty wrapped provinceSpot safe, terrain water tint
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(base + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

            out = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { provBoxes } = await import('/js/core/mapdata.js');
              const { provinceSpot } = await import('/js/features/pictures.js');
              const { loadTerrain } = await import('/js/view/terrain.js');
              const { render } = await import('/js/map/draw.js');

              // Terrain mode tints sea pixels blue while keeping S.TERR.px undefined
              await loadTerrain();
              S.mode = 'terrain';
              render();
              const seaIdx = S.D.ptype.findIndex((t) => t === 1);
              const mctx = S.modeCanvas.getContext('2d');
              const spx = mctx.getImageData(S.bx0[seaIdx] + 1, S.by0[seaIdx] + 1, 1, 1).data;
              const seaTintedBlue = spx[2] > spx[0] + 15 && S.TERR.px === undefined;

              // provBoxes splits a wrapped province into 2 compact left/right boxes
              const p0 = 0;
              S.bWrap[p0] = 1;
              if (!S.bWrapSpans) S.bWrapSpans = new Map();
              S.bWrapSpans.set(p0, { lx1: 6, rx0: S.W - 7 });
              S.bx0[p0] = 0; S.bx1[p0] = S.W - 1; S.by0[p0] = 5; S.by1[p0] = 12;
              const boxes = provBoxes(p0);

              // Empty wrapped provinceSpot returns [0, 0] instead of throwing RangeError
              S.pidx.fill(S.NONE);
              const emptySpot = provinceSpot(p0, []);

              return { seaTintedBlue, boxCount: boxes.length, leftMax: boxes[0][2], rightMin: boxes[1][0], emptySpot };
            }""")
            assert out["seaTintedBlue"] is True
            assert out["boxCount"] == 2 and out["leftMax"] == 6 and out["rightMin"] == 121
            assert out["emptySpot"] == [0, 0]
            assert errors == []
        finally:
            browser.close()
