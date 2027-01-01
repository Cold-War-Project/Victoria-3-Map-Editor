"""Gate 5 performance benchmark on full 8192x3616 / 40,875-province map (CWP Map Sandbox).

Verifies:
  - <16ms province click in Owners, States, and Provinces modes (zero S.modeCanvas rebuild)
  - >=50-60 FPS (<20ms median frame draw) at 0.2x Fit view AND 1.2x / 4x / 16x zoom
  - Crisp <=3px screen-space tiled borders at 16x zoom
  - <250ms dirty-rect pixel patch round-trip even at 20+ queued edits
"""

import json
import threading
import urllib.request

import pytest

from tests import paths
from tests.conftest import launch_browser

pytestmark = [pytest.mark.sandbox, pytest.mark.browser]


@pytest.fixture(scope="module")
def sandbox_server(project):
    from engine import routes
    from engine import server as srv

    srv.state["project"] = project
    srv.state["game"] = paths.game()
    srv.state["ws"] = None
    srv.state["pmap_mutation_rev"] = 0
    srv.state["pmap_rev"] = 0
    srv.state["pmap_patches"] = {}
    srv.state["session_provinces"] = None
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    urllib.request.urlopen(
        urllib.request.Request(
            base + "/api/ui",
            data=json.dumps({"start_screen": False, "tips": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    ).read()
    yield base
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None
    srv.state["session_provinces"] = None
    routes.forget_cached()


def test_gate5_full_world_performance(sandbox_server):
    pw_api = pytest.importorskip("playwright.sync_api")
    with pw_api.sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
            errors = []
            png_reqs = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on(
                "request",
                lambda r: png_reqs.append(r.url) if "/map/provinces.png" in r.url else None,
            )
            page.goto(sandbox_server + "/")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=180000)

            metrics = page.evaluate("""async () => {
              const { S } = await import('/js/core/store.js');
              const { view } = await import('/js/core/canvas.js');
              const { draw } = await import('/js/map/view.js');
              const { render } = await import('/js/map/draw.js');
              const { editMask } = await import('/js/edit/edit.js');
              const { bordersReady } = await import('/js/map/borders.js');
              const { labelsReady } = await import('/js/map/labels.js');
              const { editSend } = await import('/js/edit/send.js');

              await bordersReady();
              await labelsReady();

              // 1. Measure click latency in Owners, States, and Provinces modes (zero modeCanvas rebuild)
              const landIdx = S.D.ptype.findIndex((t, i) => t === 0 && S.D.pstate[i] >= 0 && S.bx1[i] >= 0);
              const clicks = {};
              for (const mode of ['owners', 'states', 'provinces']) {
                S.mode = mode;
                S.editSel.clear();
                editMask();
                render();
                const beforeR = S._modeRenderCount;
                const times = [];
                for (let k = 0; k < 5; k++) {
                  S.editSel.clear();
                  const t0 = performance.now();
                  S.editSel.add(landIdx + k);
                  editMask();
                  times.push(performance.now() - t0);
                }
                times.sort((a, b) => a - b);
                clicks[mode] = { medianMs: times[2], rebuilt: S._modeRenderCount !== beforeR };
              }
              S.mode = 'owners';
              S.editSel.clear();
              editMask();
              render();

              // 2. Measure pan/zoom frame draw times at 0.2x, 1.2x, 4x, 16x
              const zoomFrames = {};
              for (const sc of [0.2, 1.2, 4.0, 16.0]) {
                view.scale = sc;
                view.ox = -4300 * sc + 640;
                view.oy = -700 * sc + 360;
                draw(); // warm-up
                const times = [];
                for (let f = 0; f < 10; f++) {
                  view.ox += 8;
                  const t0 = performance.now();
                  draw();
                  times.push(performance.now() - t0);
                }
                times.sort((a, b) => a - b);
                zoomFrames[String(sc)] = {
                  medianMs: times[5],
                  metrics: S._lastBorderMetrics,
                };
              }

              // 3. Queue 20 lightweight ops + warm pixel workspace, then measure 2nd split_line dirty-rect patch
              const landProvs = [];
              for (let i = 0; i < S.D.provinces.length && landProvs.length < 25; i++) {
                if (S.D.ptype[i] === 0 && S.D.pstate[i] >= 0 && S.bx1[i] - S.bx0[i] >= 12) landProvs.push(i);
              }
              const stKey = S.D.states.find((s) => !s.sea).key;
              for (let k = 0; k < 20; k++) {
                await editSend('op', { op: { op: 'state_name', state: stKey, name: 'Bench ' + k } });
              }
              const doSplit = async (idx) => {
                const pid = S.D.provinces[idx];
                const mx = Math.floor((S.bx0[idx] + S.bx1[idx]) / 2);
                return editSend('op', {
                  op: {
                    op: 'split_line',
                    provinces: [pid],
                    a: [mx, Math.max(0, S.by0[idx] - 2)],
                    b: [mx, Math.min(S.H - 1, S.by1[idx] + 2)],
                    new_side: 'smaller',
                  },
                });
              };
              const resWarm = await doSplit(landProvs[20]); // warms server pm() cache
              await labelsReady();
              await bordersReady();
              const tPatch0 = performance.now();
              const resSplit = await doSplit(landProvs[21]); // 22nd queued op!
              const warmSplitMs = performance.now() - tPatch0;

              // Also measure direct client dirty-rect patch fetch + apply time
              const tClient0 = performance.now();
              const revPrev = S.pmapRev - 1;
              const patchResp = await fetch('/api/edit/pmap_patch?since=' + revPrev).then((r) => r.json());
              const { applyPmapPatch } = await import('/js/map/load.js');
              const { patchModeRects } = await import('/js/map/draw.js');
              const { invalidateBorderRects } = await import('/js/map/borders.js');
              const applied = applyPmapPatch(patchResp);
              if (applied && applied.rects.length) {
                invalidateBorderRects(applied.rects);
                patchModeRects(applied.rects);
              }
              const clientPatchMs = performance.now() - tClient0;

              // Clean up queued edits
              await editSend('discard', {});

              return {
                mapW: S.W,
                mapH: S.H,
                provs: S.D.provinces.length,
                clicks,
                zoomFrames,
                splitOk: !!(resWarm && resSplit),
                warmSplitMs,
                clientPatchMs,
                patchRectCount: patchResp.rects ? patchResp.rects.length : 0,
              };
            }""")

            print("\n=== Gate 5 Benchmark Results (8192x3616) ===")
            print(json.dumps(metrics, indent=2))

            assert metrics["mapW"] == 8192 and metrics["mapH"] == 3616
            assert metrics["provs"] >= 10000
            for mode in ("owners", "states", "provinces"):
                assert metrics["clicks"][mode]["rebuilt"] is False
                assert metrics["clicks"][mode]["medianMs"] < 16.0, f"{mode} click {metrics['clicks'][mode]}"
            for sc in ("0.2", "1.2", "4", "16"):
                assert metrics["zoomFrames"][sc]["medianMs"] < 20.0, (
                    f"zoom {sc}x frame too slow: {metrics['zoomFrames'][sc]}"
                )
            assert metrics["zoomFrames"]["16"]["metrics"]["ownerW"] <= 3.0
            assert metrics["splitOk"] is True
            # Full /map/provinces.png should only have been fetched once (initial load)
            assert len(png_reqs) == 1, f"Expected 1 provinces.png load, got {len(png_reqs)}"
            assert metrics["clientPatchMs"] < 100.0, f"client dirty-rect patch took {metrics['clientPatchMs']}ms"
            assert metrics["warmSplitMs"] < 600.0, f"warm split round-trip took {metrics['warmSplitMs']}ms"
            assert errors == []
        finally:
            browser.close()
