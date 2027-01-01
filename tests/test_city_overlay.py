"""Task 2.7: /api/splines/land endpoint, live city_scale reflection, and on-map city-footprint vs railway overlap."""

import json
import threading
import urllib.request

import pytest

from tests.conftest import launch_browser


def _req(base, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method="GET" if body is None else "POST")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read())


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
    _req(base, "/api/ui", {"start_screen": False, "tips": True})
    yield base
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None
    srv.state["session_provinces"] = None


def test_splines_land_endpoint_reflects_live_city_scale(mini_server):
    status, data = _req(mini_server, "/api/splines/land")
    assert status == 200
    assert isinstance(data["links"], list)
    assert isinstance(data["hubs"], list)
    assert data["grid_scale"] == pytest.approx(1.1)
    assert data["spline_widths"]["railroad"] == pytest.approx(2.0)

    # Apply unsaved city_scale edit and confirm /api/splines/land reads live VFS values
    status2, _ = _req(
        mini_server,
        "/api/edit/op",
        {"op": {"op": "city_scale", "defines": {"GRID_SCALE": 0.55}, "spline_widths": {"railroad": 1.1}}},
    )
    assert status2 == 200
    _, data2 = _req(mini_server, "/api/splines/land")
    assert data2["grid_scale"] == pytest.approx(0.55)
    assert data2["spline_widths"]["railroad"] == pytest.approx(1.1)


def test_city_footprint_overlap_detection_and_layers_popover(mini_server):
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

            # 1. Open Layers popover via UI click and toggle City footprints
            page.click("#layersBtn")
            assert page.is_visible("#layersPop")
            page.check("#layCityFootprints")
            page.wait_for_function("() => !!window._cityOvReady || document.getElementById('layerOverlapBadge').style.display !== 'none'", timeout=10000)

            # 2. Verify computeCityOverlaps flags passing railways and clears when GRID_SCALE shrinks or hub moves
            res = page.evaluate("""async () => {
              const { computeCityOverlaps, drawCityFootprints } = await import('/js/map/city-overlay.js');
              const { S } = await import('/js/core/store.js');
              const { draw } = await import('/js/map/view.js');
              const { canvas } = await import('/js/core/canvas.js');

              const sample = {
                grid_scale: 1.1,
                mesh_scale: 1.0,
                max_residential_buildings: 150,
                spline_widths: { railroad: 2.0, pavedroad: 2.0 },
                hubs: [
                  { state: 'STATE_A', kind: 'city', name: 'Alpha', x: 50, y: 30 },
                  { state: 'STATE_B', kind: 'city', name: 'Beta', x: 100, y: 30 },
                ],
                links: [
                  // Passing railway from STATE_C -> STATE_D cutting 3px past STATE_A city center
                  { sid: 1, type: 'railway', from_state: 'STATE_C', from_kind: 'city', to_state: 'STATE_D', to_kind: 'city', points: [[30, 33], [70, 33]] },
                  // Own terminus railway for STATE_B (not a passing overlap)
                  { sid: 2, type: 'railway', from_state: 'STATE_B', from_kind: 'city', to_state: 'STATE_D', to_kind: 'city', points: [[100, 30], [120, 30]] },
                ],
              };
              const rWide = computeCityOverlaps(sample, 128);
              const rCompact = computeCityOverlaps({ ...sample, grid_scale: 0.3, spline_widths: { railroad: 0.6 } }, 128);
              const rMoved = computeCityOverlaps({
                ...sample,
                hubs: [
                  { state: 'STATE_A', kind: 'city', name: 'Alpha', x: 50, y: 10 },
                  { state: 'STATE_B', kind: 'city', name: 'Beta', x: 100, y: 30 },
                ],
              }, 128);

              // Render on canvas and confirm visible difference
              S.layers.cityFootprints = false;
              draw();
              const beforeUrl = canvas.toDataURL('image/png');
              S.CITY_OV = rWide;
              S.layers.cityFootprints = true;
              draw();
              const afterUrl = canvas.toDataURL('image/png');

              return {
                wideOverlaps: rWide.overlaps,
                alphaHitWide: rWide.hubs[0].overlap,
                betaHitWide: rWide.hubs[1].overlap,
                compactOverlaps: rCompact.overlaps,
                movedOverlaps: rMoved.overlaps,
                visualChanged: beforeUrl !== afterUrl,
                hasDrawFn: typeof drawCityFootprints === 'function',
              };
            }""")
            assert res["wideOverlaps"] == 1
            assert res["alphaHitWide"] is True
            assert res["betaHitWide"] is False
            assert res["compactOverlaps"] == 0
            assert res["movedOverlaps"] == 0
            assert res["visualChanged"] is True
            assert errors == []
        finally:
            browser.close()
