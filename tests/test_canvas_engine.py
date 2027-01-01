"""Phase 2 Canvas2D Engine tests on synthetic mini_mod (zero Victoria 3 install required)."""

import threading

import pytest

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
    yield base
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None
    srv.state["session_provinces"] = None


def test_decoupled_selection_and_provinces_mode(mini_server):
    """Task 2.2: Clicking a province never rebuilds S.modeCanvas and draws cased outlines in ALL modes (including provinces)."""
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(mini_server + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

            res = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { editMask } = await import('/js/edit/edit.js');
              const { render } = await import('/js/map/draw.js');
              const { draw } = await import('/js/map/view.js');
              const { canvas } = await import('/js/core/canvas.js');

              const landIdx = S.D.ptype.findIndex((t, i) => t === 0 && S.D.pstate[i] >= 0);
              const out = {};
              for (const mode of ['owners', 'states', 'provinces']) {
                S.mode = mode;
                S.editSel.clear();
                editMask();
                render();
                const beforeCount = S._modeRenderCount;
                const beforeUrl = canvas.toDataURL('image/png');
                const t0 = performance.now();
                S.editSel.add(landIdx);
                editMask();
                const clickMs = performance.now() - t0;
                const afterCount = S._modeRenderCount;
                const afterUrl = canvas.toDataURL('image/png');
                out[mode] = {
                  modeRebuilt: afterCount !== beforeCount,
                  visualChanged: afterUrl !== beforeUrl,
                  hasSegs: !!(S.selOverlay && S.selOverlay.segs.length > 0),
                  clickMs,
                };
              }
              // Verify non-pixel move op patches only affected bboxes without incrementing _modeRenderCount or pmap_rev
              S.mode = 'owners';
              render();
              const revBefore = S.pmapRev;
              const rendersBefore = S._modeRenderCount;
              const states = S.D.states.filter((s) => !s.sea);
              const targetState = states.find((s) => S.D.states[S.D.pstate[landIdx]].key !== s.key);
              const { editSend } = await import('/js/edit/send.js');
              const j = await editSend('op', { op: { op: 'move', provinces: [S.D.provinces[landIdx]], to: targetState.key } });
              out.moveCheck = {
                ok: !!j,
                pmapRevUnchanged: S.pmapRev === revBefore,
                noFullRender: S._modeRenderCount === rendersBefore,
                selectionPreserved: S.editSel.has(landIdx),
              };
              draw();
              return out;
            }""")
            for mode in ("owners", "states", "provinces"):
                assert res[mode]["modeRebuilt"] is False, f"{mode}: selection rebuilt S.modeCanvas!"
                assert res[mode]["visualChanged"] is True, f"{mode}: selection not visible on canvas!"
                assert res[mode]["hasSegs"] is True
                assert res[mode]["clickMs"] < 16.0, f"{mode}: click took {res[mode]['clickMs']:.2f}ms"
            assert res["moveCheck"] == {
                "ok": True,
                "pmapRevUnchanged": True,
                "noFullRender": True,
                "selectionPreserved": True,
            }
            assert errors == []
        finally:
            browser.close()


def test_tiled_borders_and_lod(mini_server):
    """Task 2.3: 512x512 tiled Web Worker borders with 0.2x-16x LOD and crisp <=3px screen width at 16x."""
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(mini_server + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

            res = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { view } = await import('/js/core/canvas.js');
              const { draw } = await import('/js/map/view.js');
              const { bordersReady, getActiveBorderLod } = await import('/js/map/borders.js');
              await bordersReady();

              const tiers = {};
              for (const sc of [0.3, 1.2, 4.0, 16.0]) {
                view.scale = sc;
                view.ox = 100;
                view.oy = 100;
                draw();
                tiers[String(sc)] = {
                  lod: getActiveBorderLod(),
                  metrics: S._lastBorderMetrics,
                };
              }
              return { tiers, hasLowZoom: !!S.lowZoomBorders };
            }""")
            assert res["hasLowZoom"] is True
            assert res["tiers"]["0.3"]["lod"] == "low"
            assert res["tiers"]["0.3"]["metrics"]["provW"] == 0
            assert res["tiers"]["1.2"]["lod"] == "mid"
            assert res["tiers"]["1.2"]["metrics"]["provW"] == 0
            assert res["tiers"]["1.2"]["metrics"]["ownerW"] <= 3.0
            assert res["tiers"]["4"]["lod"] == "high"
            assert res["tiers"]["4"]["metrics"]["provW"] == 0.75
            assert res["tiers"]["16"]["lod"] == "high"
            assert res["tiers"]["16"]["metrics"]["ownerW"] <= 3.0
            assert res["tiers"]["16"]["metrics"]["tilesDrawn"] >= 1
            assert errors == []
        finally:
            browser.close()


def test_zoom_tiered_labels_and_collision(mini_server):
    """Task 2.5: Zoom-tiered labels (Countries -> States/Seas -> Hubs -> Prov IDs) with 0 AABB overlaps."""
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(mini_server + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)

            res = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { canvas, view } = await import('/js/core/canvas.js');
              const { draw } = await import('/js/map/view.js');
              const { labelsReady } = await import('/js/map/labels.js');
              await labelsReady();
              const r = canvas.getBoundingClientRect();

              const checkAt = (scale, provLabels = false) => {
                S.layers.labels = true;
                S.layers.provLabels = provLabels;
                view.scale = scale;
                view.ox = r.width / 2 - (S.W / 2) * scale;
                view.oy = r.height / 2 - (S.H / 2) * scale;
                draw();
                const placed = S._lastPlacedLabels || [];
                let overlaps = 0;
                for (let i = 0; i < placed.length; i++) {
                  for (let j = i + 1; j < placed.length; j++) {
                    const a = placed[i], b = placed[j];
                    if (a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0) overlaps++;
                  }
                }
                const tiers = [...new Set(placed.map((p) => p.tier))].sort();
                return { count: placed.length, tiers, overlaps };
              };

              return {
                z035: checkAt(0.35),
                z12: checkAt(1.2),
                z30: checkAt(3.0),
                z70: checkAt(7.0, true),
                off: (() => { S.layers.labels = false; draw(); return S._lastPlacedLabels.length; })(),
              };
            }""")
            assert res["z035"]["overlaps"] == 0
            assert "country" in res["z035"]["tiers"]
            assert res["z12"]["overlaps"] == 0
            assert any(t in res["z12"]["tiers"] for t in ("state", "sea"))
            assert res["z30"]["overlaps"] == 0
            assert res["z70"]["overlaps"] == 0
            assert "province" in res["z70"]["tiers"]
            assert res["off"] == 0
            assert errors == []
        finally:
            browser.close()
