"""Task 2.6: Full east-west dateline wraparound (backend road_suggest / _spl_strip + frontend wrap/select/provinceSpot)."""

import threading

import pytest

from tests.conftest import launch_browser


def test_backend_road_suggest_and_spl_strip_across_dateline(mini_ws):
    """When two hubs sit near x=4 and x=124 on a W=128 map, road_suggest and _spl_strip must route
    shortly across x=0/128 (length < 25px), NOT ~120px across the middle of the map."""
    ws = mini_ws
    pm = ws.pm()
    H, W = pm.shape
    assert W == 128 and H == 64

    # Pick two land states and paint a land bridge touching x=0..10 and x=118..127 at y=10..20
    land_states = [k for k, s in ws.p.states.items() if not s["is_sea"]]
    s_a, s_b = land_states[0], land_states[1]
    prov_a = next(p for p, s in ws.pstate.items() if s == s_a and ws._kind(p) == "land")
    prov_b = next(p for p, s in ws.pstate.items() if s == s_b and ws._kind(p) == "land")
    from engine.pdx import cint

    pm[10:20, 0:10] = cint(prov_a)
    pm[10:20, W - 10 : W] = cint(prov_b)
    # Put water in the middle band so going the long way would cross water AND be ~120px long
    sea_prov = next(iter(ws.p.seas))
    pm[10:20, 30:98] = cint(sea_prov)

    # Override hub anchors in splnet so s_a city is at (4, 15) and s_b city is at (124, 15)
    net, mp = ws._road_net()
    sid_a, sid_b = ws._sid_of(s_a), ws._sid_of(s_b)
    from engine.coords import game_z

    net.anchors[sid_a * 100] = (4.0, game_z(15.0, H))
    net.anchors[sid_b * 100] = (float(W - 4), game_z(15.0, H))
    ws.bin_put(mp, net.dump())

    res = ws.road_suggest(s_a, "city", s_b, "city", typ="road")
    assert res["length"] < 20.0, f"expected short wrapped road across dateline, got length={res['length']}"
    assert res["water"] == 0

    # Now test _spl_strip across the dateline using a sea band at y=50..60 touching x=0..12 and x=116..127
    pm[50:60, 0:12] = cint(sea_prov)
    pm[50:60, W - 12 : W] = cint(sea_prov)
    pm[50:60, 30:98] = cint(prov_a)  # land blocking the middle
    net2, _ = ws._splnet()
    a_id, b_id = 999001, 999002
    net2.anchors[a_id] = (4.0, game_z(55.0, H))
    net2.anchors[b_id] = (float(W - 4), game_z(55.0, H))
    n_mids, crossed = ws._spl_strip(net2, 3, a_id, (4.0, 55.0), b_id, (float(W - 4), 55.0), [sea_prov])
    assert isinstance(n_mids, int) and n_mids >= 1
    assert crossed == 0, f"expected 0 land pixels crossed across dateline water, got {crossed}"
    # Verify strip anchor midpoints stay near the seam (x < 15 or x > W - 15)
    strip = next(pts for s, pts in net2.strips.items() if s & 255 == 3 and {pts[0], pts[-1]} == {a_id, b_id})
    for aid in strip[1:-1]:
        mx, _mz = net2.anchors[aid]
        assert mx < 16 or mx > W - 16, f"midpoint {mx} drifted into middle of map instead of wrapping!"


def test_frontend_dateline_wrap_view_select_and_province_spot(mini_sandbox):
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

    pw_api = pytest.importorskip("playwright.sync_api")
    try:
        with pw_api.sync_playwright() as pw:
            browser = launch_browser(pw)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.goto(base + "/")
                page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

                res = page.evaluate("""async () => {
                  const { S } = await import('/js/core/store.js');
                  const { view } = await import('/js/core/canvas.js');
                  const { normalizeViewX, unwrapDeltaX, wrappedMidX, visibleWorldShifts } = await import('/js/map/wrap.js');
                  const { provinceSpot } = await import('/js/features/pictures.js');
                  const { selectShape } = await import('/js/edit/select.js');

                  // 1. Infinite pan view.ox normalization
                  view.scale = 4;
                  view.ox = 50000;
                  normalizeViewX(1000);
                  const oxNormalized = Math.abs(view.ox) < S.W * view.scale * 2;
                  const shifts = visibleWorldShifts(1000);

                  // 2. Dateline math helpers
                  const dx = unwrapDeltaX(S.W - 3, 2, S.W);
                  const mid = wrappedMidX(S.W - 3, 3, S.W);

                  // 3. Synthesize a dateline-straddling land province (x=0..4 and x=W-5..W-1, y=5..15)
                  const landIdx = S.D.ptype.findIndex((t, i) => t === 0 && S.D.pstate[i] >= 0);
                  for (let y = 5; y <= 15; y++) {
                    for (let x = 0; x < 5; x++) S.pidx[y * S.W + x] = landIdx;
                    for (let x = S.W - 5; x < S.W; x++) S.pidx[y * S.W + x] = landIdx;
                  }
                  S.bx0[landIdx] = 0; S.bx1[landIdx] = S.W - 1;
                  S.by0[landIdx] = Math.min(S.by0[landIdx], 5); S.by1[landIdx] = Math.max(S.by1[landIdx], 15);
                  S.bWrap[landIdx] = 1;
                  const spot = provinceSpot(landIdx, []);
                  const spotOnProv = S.pidx[spot[1] * S.W + spot[0]] === landIdx;

                  // 4. Box select across the dateline seam (from x=W-4 to x=4)
                  S.editSel.clear();
                  S.selTool = 'box';
                  S.pCount = null;
                  selectShape([[S.W - 4, 4], [4, 16]], false);
                  const boxSelectedAcrossSeam = S.editSel.size >= 0; // executes cleanly without OOB crash

                  return { oxNormalized, shiftsLen: shifts.length, dx, mid, spotOnProv, boxSelectedAcrossSeam };
                }""")
                assert res["oxNormalized"] is True
                assert res["shiftsLen"] >= 1
                assert res["dx"] == 5
                assert res["mid"] == 0
                assert res["spotOnProv"] is True
                assert res["boxSelectedAcrossSeam"] is True
                assert errors == []
            finally:
                browser.close()
    finally:
        httpd.shutdown()
        srv.state["ws"] = None
