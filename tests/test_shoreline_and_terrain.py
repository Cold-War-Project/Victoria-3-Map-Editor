"""Task 2.4: Cached Hillshade + Rivers underlay (free 118 MB S.TERR.px) and Shoreline boundary overlay."""

import io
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
    yield base
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None
    srv.state["session_provinces"] = None


def test_shoreline_endpoint_and_cache(mini_server):
    with urllib.request.urlopen(mini_server + "/map/shoreline.png", timeout=30) as r:
        assert r.status == 200
        assert "image/png" in r.headers.get("Content-Type", "")
        raw1 = r.read()
    arr = np.asarray(Image.open(io.BytesIO(raw1)).convert("RGBA"), dtype=np.uint8)
    assert arr.shape == (64, 128, 4)
    # Must contain both transparent interior pixels and opaque cyan shoreline pixels
    alpha = arr[..., 3]
    assert int((alpha > 0).sum()) > 10
    assert int((alpha == 0).sum()) > 1000
    # Second request hits disk cache and returns identical bytes
    with urllib.request.urlopen(mini_server + "/map/shoreline.png", timeout=30) as r2:
        assert r2.read() == raw1


def test_hillshade_underlay_frees_terr_px_and_composites(mini_server):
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
              const { canvas } = await import('/js/core/canvas.js');
              const { draw } = await import('/js/map/view.js');
              const { loadTerrain, loadHillshade, loadShoreline } = await import('/js/view/terrain.js');
              const { bordersReady } = await import('/js/map/borders.js');
              await bordersReady();
              draw();
              const baseUrl = canvas.toDataURL('image/png');

              await loadTerrain();
              await loadHillshade();
              const noPxBuffer = S.TERR.px === undefined;
              const hasBitmap = S.TERR.bitmap instanceof ImageBitmap;

              S.layers.hillshadeOpacity = 0.6;
              draw();
              const hsUrl = canvas.toDataURL('image/png');

              S.layers.hillshadeOpacity = 0;
              await loadShoreline();
              S.layers.shoreline = true;
              draw();
              const shoreUrl = canvas.toDataURL('image/png');

              return {
                noPxBuffer,
                hasBitmap,
                hillshadeVisible: hsUrl !== baseUrl,
                shorelineVisible: shoreUrl !== baseUrl,
              };
            }""")
            assert res == {
                "noPxBuffer": True,
                "hasBitmap": True,
                "hillshadeVisible": True,
                "shorelineVisible": True,
            }
            assert errors == []
        finally:
            browser.close()
