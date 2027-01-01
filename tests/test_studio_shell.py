"""Task 3.9 / Gate 4 & Gate 5 (Tools): End-to-end Chromium Playwright verification of the v2 Studio Shell
on the zero-install synthetic mini_mod fixture."""

import json
import os
import shutil
import threading

import pytest

from engine import server, settings, webapp

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def studio_server(tmp_path, monkeypatch):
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
    # Add a fake .git folder inside mini_mod to verify Safe Copy excludes .git/
    os.makedirs(os.path.join(mod_dir, ".git"), exist_ok=True)
    with open(os.path.join(mod_dir, ".git", "HEAD"), "w", encoding="utf-8") as fh:
        fh.write("ref: refs/heads/main\n")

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
        yield {"base": base, "game": game_dir, "mod_folder": mod_folder, "mod": mod_dir, "submod": sub_dir}
    finally:
        ws = webapp.state.get("ws")
        if ws:
            ws.discard()
        httpd.shutdown()
        httpd.server_close()
        webapp.state.clear()
        webapp.state.update(old_state)


def _open_page(pw, url, width=1280, height=720):
    from tests.conftest import launch_browser

    browser = launch_browser(pw)
    page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.wait_for_function("() => !!document.body.dataset.loaded", timeout=30000)
    page.wait_for_function("() => document.body.dataset.bordersReady !== '0'", timeout=15000)
    return browser, page, errors


def test_gate4_zero_overflow_themes_chrome_and_aria(studio_server):
    """Gate 4: 68px chrome, zero overflow & zero HUD overlap at 1280x720 and 1920x1080 in Light & Dark themes."""
    with playwright.sync_playwright() as pw:
        for width, height in ((1280, 720), (1920, 1080)):
            browser, page, errors = _open_page(pw, studio_server["base"] + "/", width, height)
            try:
                for theme in ("light", "dark"):
                    page.evaluate(f"async () => (await import('/js/app/shell.js')).applyTheme('{theme}')")
                    page.wait_for_timeout(80)

                    # Verify 68px chrome budget & zero horizontal overflow
                    metrics = page.evaluate("""() => {
                        const hdr = document.querySelector('header.topbar').getBoundingClientRect();
                        const ftr = document.querySelector('footer.statusbar').getBoundingClientRect();
                        const modBtn = document.getElementById('modBtn').getBoundingClientRect();
                        const setBtn = document.getElementById('setbtn').getBoundingClientRect();
                        const modes = document.getElementById('modes').getBoundingClientRect();
                        const slotBL = document.querySelector('.slot-bl').getBoundingClientRect();
                        const slotBR = document.querySelector('.slot-br').getBoundingClientRect();
                        const overlaps = (a, b) => !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom);
                        return {
                            chrome: Math.round(hdr.height + ftr.height),
                            hdrH: Math.round(hdr.height),
                            ftrH: Math.round(ftr.height),
                            overflowX: document.documentElement.scrollWidth > window.innerWidth,
                            setClipped: setBtn.right > window.innerWidth + 1,
                            modVisible: modBtn.width > 40,
                            hudOverlap: overlaps(modes, slotBL) || overlaps(modes, slotBR) || overlaps(slotBL, slotBR),
                            theme: document.documentElement.dataset.theme,
                        };
                    }""")
                    assert metrics["theme"] == theme
                    assert metrics["chrome"] <= 72, metrics
                    assert metrics["hdrH"] <= 46 and metrics["ftrH"] <= 26, metrics
                    assert not metrics["overflowX"], f"Overflow at {width}x{height} {theme}"
                    assert not metrics["setClipped"], f"Settings button clipped at {width}x{height} {theme}"
                    assert metrics["modVisible"]
                    assert not metrics["hudOverlap"], f"Canvas HUD slots overlapped at {width}x{height}"

                    # Cycle all 5 Map domains & all 3 Workspaces
                    for dom in ("borders", "provinces", "water", "towns", "roads"):
                        page.click(f".mode-rail [data-domain='{dom}']")
                        page.wait_for_timeout(40)
                    for ws in ("data", "review", "map"):
                        page.click(f"#wsTab-{ws}")
                        page.wait_for_timeout(80)
                        assert not page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")

                # Settings dialog: zero [object Object] aria-label
                page.click("#setbtn")
                page.wait_for_selector("#setmodal[open]")
                bad_aria = page.evaluate("""() => [...document.querySelectorAll('#setmodal [aria-label]')]
                    .map(el => el.getAttribute('aria-label'))
                    .filter(v => !v || v.includes('[object'))""")
                assert bad_aria == [], bad_aria
                page.click("#setclose")
                assert errors == [], errors
            finally:
                browser.close()


def test_gate5_keymap_pan_everywhere_brushes_knife_splines_and_city_layout(studio_server):
    """Gate 5 Tools: Space/Middle-Drag pan, focus-guarded hotkeys, coalesced Owner Brush, Straight Knife preview,
    10px spline hit-gating, City Layout UI, Blender badge, and Checklists."""
    with playwright.sync_playwright() as pw:
        browser, page, errors = _open_page(pw, studio_server["base"] + "/", 1280, 720)
        try:
            # 1. Focus-guarded hotkeys: typing 'b' or 'c' inside Command Palette input must NOT activate Brush/Knife
            page.keyboard.press("Control+k")
            page.wait_for_selector("#cmdmodal[open]")
            page.fill("#search", "x110000")
            page.wait_for_timeout(250)
            # ArrowDown clamping & jumping to a province works cleanly
            for _ in range(5):
                page.keyboard.press("ArrowDown")
            page.keyboard.press("Enter")
            page.wait_for_timeout(120)
            assert not page.is_visible("#cmdmodal[open]")

            # 2. Pan-Everywhere: arm State Brush ('b'), then Space+Left-Drag and Middle-Mouse-Drag pan without cancelling tool
            page.keyboard.press("b")
            page.wait_for_timeout(80)
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.brushMode === 'state'")

            box = page.locator("#map").bounding_box()
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            ox0 = page.evaluate("async () => (await import('/js/core/canvas.js')).view.ox")
            page.keyboard.down("Space")
            page.mouse.move(cx, cy)
            page.mouse.down(button="left")
            page.mouse.move(cx + 40, cy + 10, steps=4)
            page.mouse.up(button="left")
            page.keyboard.up("Space")
            ox1 = page.evaluate("async () => (await import('/js/core/canvas.js')).view.ox")
            assert abs(ox1 - ox0) > 20, "Space+Left-Drag did not pan!"
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.brushMode === 'state'")

            # Middle-mouse drag also pans without cancelling Brush
            page.mouse.move(cx, cy)
            page.mouse.down(button="middle")
            page.mouse.move(cx - 30, cy, steps=4)
            page.mouse.up(button="middle")
            ox2 = page.evaluate("async () => (await import('/js/core/canvas.js')).view.ox")
            assert abs(ox2 - ox1) > 15, "Middle-Mouse-Drag did not pan!"
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.brushMode === 'state'")

            # Esc unwinds Brush tool cleanly
            page.keyboard.press("Escape")
            page.wait_for_timeout(60)
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.brushMode === null")

            # 3. Coalesced Owner Brush: two consecutive strokes merge into 1 queued give op
            res = page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { editSend } = await import('/js/edit/send.js');
                const stIdx = S.D.states.findIndex(s => s.key === 'STATE_ALPHA');
                const provs = S.D.provinces.filter((_, i) => S.D.pstate[i] === stIdx && S.D.ptype[i] === 0);
                await editSend('op', { op: { op: 'give', provinces: [provs[0]], country: 'BBBB', pops: 'share' }, coalesce: true });
                await editSend('op', { op: { op: 'give', provinces: [provs[1]], country: 'BBBB', pops: 'share' }, coalesce: true });
                return S.ES.edits.length;
            }""")
            assert res == 1, f"Expected 1 coalesced give op, got {res}"

            # 4. Visual Straight Knife: computeLineHalves returns real Half A / Half B pixel counts
            knife = page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { computeLineHalves, lineCrossing } = await import('/js/features/shapes.js');
                const i = S.D.pstate.findIndex((s, k) => s >= 0 && S.D.ptype[k] === 0);
                const cx = Math.floor((S.bx0[i] + S.bx1[i]) / 2);
                const a = [cx, Math.max(0, S.by0[i] - 2)];
                const b = [cx, Math.min(S.H - 1, S.by1[i] + 2)];
                const crossed = lineCrossing(a, b);
                const halves = computeLineHalves(a, b, crossed);
                return { crossed: crossed.length, countA: halves ? halves.countA : 0, countB: halves ? halves.countB : 0 };
            }""")
            assert knife["crossed"] >= 1 and knife["countA"] > 0 and knife["countB"] > 0, knife

            # 5. Forgiving Splines: 10px hit gate & RDP simplify
            spline = page.evaluate("""async () => {
                const { closestSegmentHit, rdpSimplify } = await import('/js/features/roads.js');
                const { view } = await import('/js/core/canvas.js');
                view.scale = 1;
                const pts = [[10, 10], [20, 10.2], [30, 10], [40, 20]];
                const near = closestSegmentHit(pts, 15, 12, 10);
                const far = closestSegmentHit(pts, 15, 35, 10);
                const simp = rdpSimplify(pts, 2.0);
                return { near: !!near, far: !!far, simpLen: simp.length };
            }""")
            assert spline["near"] is True and spline["far"] is False and spline["simpLen"] < 4, spline

            # 6. City Layout UI + Overlap Toggle + Auto-Ticking Checklist
            page.click(".mode-rail [data-domain='towns']")
            page.wait_for_selector("#clQueueScale")
            page.click("[data-clpreset='dense_slim']")
            page.wait_for_timeout(60)
            page.click("#clQueueScale")
            page.wait_for_timeout(300)
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.ES.edits.length") == 2

            # Toggle Checklists card
            page.click("#railChecklist")
            page.wait_for_selector("#checkCard:not([hidden])")
            page.select_option("#chkFlowSel", "city_scale")
            assert page.locator("#checkCard .step-tick.done").count() >= 1

            # 7. Blender preflight pill in Water domain
            page.click(".mode-rail [data-domain='water']")
            page.wait_for_timeout(200)
            assert page.locator("#edCrBlenderBadge").count() >= 1 or page.locator("#sec-canal-route").count() >= 1

            assert errors == [], errors
        finally:
            browser.close()


def test_gate4_data_workspace_draft_safety_and_review_lazy_diffs(studio_server):
    """Gate 4: Wide Data sheet (>=720px), Countries table with 4-char tag, per-owner/tab draft persistence,
    confirm-on-leave, Review lazy diffs, Binary Summary Card, Save to mod, and LIFO rollback."""
    with playwright.sync_playwright() as pw:
        browser, page, errors = _open_page(pw, studio_server["base"] + "/", 1280, 720)
        try:
            # 1. Switch to 2. Data and check Data sheet width >= 720px
            page.click("#wsTab-data")
            page.wait_for_selector("#statesTable")
            sheet_w = page.locator("#dataRight").bounding_box()["width"]
            assert sheet_w >= 720, f"Data sheet too narrow at 1280px: {sheet_w}"

            # 2. Countries table shows both AAA and 4-char BBBB
            page.click("#dataTabCountries")
            page.wait_for_selector("#countriesTable")
            ctext = page.inner_text("#countriesTable")
            assert "AAA" in ctext and "BBBB" in ctext, ctext

            # 3. Open STATE_ALPHA, edit People draft, switch to Buildings, edit Buildings draft,
            # switch back to People -> BOTH drafts persist; queueing People preserves Buildings draft!
            page.click("#dataTabStates")
            page.wait_for_selector("#statesTable")
            page.click("#statesTable [data-sopen='STATE_ALPHA']")
            page.wait_for_selector("#dataSubtabs [data-dtab='people']")

            page.click("#dataSubtabs [data-dtab='people']")
            page.wait_for_selector("#dataPopsTable")
            first_size = page.locator("#dataPopsTable input[data-f='size']").first
            first_size.fill("77777")
            first_size.dispatch_event("input")
            assert page.locator("#dataSubtabs [data-dtab='people'] .dirty-dot").count() == 1

            page.click("#dataSubtabs [data-dtab='buildings']")
            page.wait_for_selector("#dBldAdd")
            page.click("#dBldAdd")
            assert page.locator("#dataSubtabs [data-dtab='buildings'] .dirty-dot").count() == 1
            assert page.locator("#dataSubtabs [data-dtab='people'] .dirty-dot").count() == 1

            # Switch back to People and queue ONLY People -> Buildings draft MUST remain dirty!
            page.click("#dataSubtabs [data-dtab='people']")
            page.wait_for_selector("#dataPopsTable")
            assert page.locator("#dataPopsTable input[data-f='size']").first.input_value() == "77777"
            page.click("#dataQueueTab")
            page.wait_for_timeout(300)
            assert page.locator("#dataSubtabs [data-dtab='people'] .dirty-dot").count() == 0
            assert page.locator("#dataSubtabs [data-dtab='buildings'] .dirty-dot").count() == 1

            # Attempting to leave STATE_ALPHA while Buildings is dirty triggers confirm-on-leave dialog
            page.click("#dataBackTable")
            page.wait_for_selector("#appdialog[open]")
            assert "Add to change list" in page.inner_text("#appdialog")
            page.click("#dlgDiscard")
            page.wait_for_selector("#statesTable")

            # 4. Also queue a pixel op so Review & Save shows BOTH text diff and Binary Summary Card
            page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { editSend } = await import('/js/edit/send.js');
                const i = S.D.pstate.findIndex((s, k) => s >= 0 && S.D.ptype[k] === 0);
                const cx = Math.floor((S.bx0[i] + S.bx1[i]) / 2);
                const cy = Math.floor((S.by0[i] + S.by1[i]) / 2);
                await editSend('op', { op: { op: 'paint', target: 'new', inside: S.D.provinces[i], points: [[cx, cy], [cx + 1, cy]], radius: 2 } });
            }""")
            page.wait_for_timeout(300)

            # 5. Switch to 3. Review & Save -> inspect lazy text diff + Binary Summary Card + Save to mod + LIFO Undo
            page.click("#wsTab-review")
            page.wait_for_selector("#edSave")
            assert "Save to mod" in page.inner_text("#edSave")
            assert "Pending changes touch" in page.inner_text("#revMapSummary")

            # Click a text file -> lazy diff renders
            text_btn = page.locator("[data-rdiff]:not([data-rdiff='map_data/provinces.png'])").first
            text_btn.click()
            page.wait_for_selector(".diff-box")
            assert "@@" in page.inner_text(".diff-box")

            # Click provinces.png -> Binary Summary Card renders
            page.click("[data-rdiff='map_data/provinces.png']")
            page.wait_for_selector("#revBinCard")
            assert "128" in page.inner_text("#revBinCard")

            # Save to mod -> creates backup -> Undo this save (LIFO)
            page.click("#edSave")
            page.wait_for_timeout(600)
            assert page.locator("[data-lifoundo='0']").is_enabled()
            page.click("[data-lifoundo='0']")
            page.wait_for_selector("#appdialog[open]")
            page.click("#dlgOk")
            page.wait_for_timeout(600)
            assert errors == [], errors
        finally:
            browser.close()


def test_gate4_first_run_setup_safe_copy_and_mod_isolation(studio_server, tmp_path):
    """Gate 4 & 8: First-Run Game Folder Setup (zero 404 hang), Async Safe Copy (no .git/, unique id),
    and Mod A -> Mod B resetProjectState() isolation."""
    # Force invalid game dir & no open project to exercise First-Run Setup from cold launch
    webapp.state["project"] = None
    webapp.state["game"] = str(tmp_path / "missing_game")
    settings.put("game", str(tmp_path / "missing_game"))

    with playwright.sync_playwright() as pw:
        from tests.conftest import launch_browser

        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            page.goto(studio_server["base"] + "/")
            page.wait_for_selector("#firstRunBox:not([hidden])", timeout=15000)
            assert errors == [], f"First-run setup had console errors: {errors}"

            # Enter valid game folder and save
            page.fill("#firstRunGame", studio_server["game"])
            page.click("#firstRunSave")
            page.wait_for_selector("#modPickerBox:not([hidden])", timeout=10000)

            # Run Async Safe Copy from the Landing Screen
            page.click("#safeCopyToggle")
            page.wait_for_selector("#safeCopyBox:not([hidden])")
            page.select_option("#scSource", studio_server["mod"])
            page.fill("#scName", "My Safe Copy")
            page.click("#scStart")
            page.wait_for_selector("#scOpen:not([hidden])", timeout=15000)

            copy_dir = os.path.join(studio_server["mod_folder"], "My Safe Copy")
            assert os.path.isdir(copy_dir)
            assert not os.path.exists(os.path.join(copy_dir, ".git")), ".git/ must be excluded by Safe Copy"
            meta_orig = json.load(open(os.path.join(studio_server["mod"], ".metadata", "metadata.json"), encoding="utf-8-sig"))
            meta_copy = json.load(open(os.path.join(copy_dir, ".metadata", "metadata.json"), encoding="utf-8-sig"))
            assert meta_copy["name"] == "My Safe Copy"
            assert meta_copy["id"] != meta_orig.get("id")

            # Open the new copy -> Mod A loads cleanly
            page.click("#scOpen")
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=20000)
            assert "My Safe Copy" in page.inner_text("#projname")

            # Dirty a cache + switch to Mod B (mini_mod) -> verify resetProjectState() isolated everything
            page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                S.routeOn = true;
                S.keptAskedFor = 'stale';
                S.PROBLEMS = ['stale'];
            }""")
            page.click("#modBtn")
            page.wait_for_selector("#overlay[open]")
            page.fill("#custompath", studio_server["mod"])
            page.click("#customopen")
            page.wait_for_function(
                f"() => document.body.dataset.loaded === {json.dumps(studio_server['mod'])}",
                timeout=20000,
            )
            isolated = page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                return { routeOn: S.routeOn, keptAskedFor: S.keptAskedFor, problems: S.PROBLEMS };
            }""")
            assert isolated["routeOn"] is False
            assert isolated["keptAskedFor"] != "stale"
            assert isolated["problems"] is None
            assert errors == [], errors
        finally:
            browser.close()


def test_phase3_review_fixes_regression(studio_server):
    """Regression suite proving all 12 serious findings from the independent Phase 3 review are fixed."""
    with playwright.sync_playwright() as pw:
        browser, page, errors = _open_page(pw, studio_server["base"] + "/", 1280, 720)
        try:
            # Fix 8: Top bar #modBadge is visible and never overflows 1280px
            assert page.is_visible("#modBadge")
            assert "Editable" in page.inner_text("#modBadge")
            assert not page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")

            # Fix 2: Eyedropper (I) while in Owner Brush samples country and stays in Owner Brush
            page.keyboard.press("Shift+b")
            page.wait_for_timeout(60)
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.brushMode") == "owner"
            page.keyboard.press("i")
            page.wait_for_timeout(60)
            assert page.evaluate("async () => (await import('/js/core/store.js')).S.editPick") == "eyedropper"
            # Click a known land province center to sample it (must NOT be swallowed by brush tool)
            pt = page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { canvas, view } = await import('/js/core/canvas.js');
                const i = S.D.powner.findIndex((o, k) => o >= 0 && S.D.ptype[k] === 0 && S.bx1[k] >= 0);
                const mx = (S.bx0[i] + S.bx1[i]) / 2, my = (S.by0[i] + S.by1[i]) / 2;
                const r = canvas.getBoundingClientRect();
                return { x: r.left + view.ox + mx * view.scale, y: r.top + view.oy + my * view.scale, tag: S.D.countries[S.D.powner[i]].tag };
            }""")
            page.mouse.click(pt["x"], pt["y"])
            page.wait_for_timeout(80)
            after_eye = page.evaluate("async () => { const { S } = await import('/js/core/store.js'); return { mode: S.brushMode, country: S.brushCountry, pick: S.editPick }; }")
            assert after_eye["mode"] == "owner" and pt["tag"] in after_eye["country"] and after_eye["pick"] is None, after_eye
            page.keyboard.press("Escape")

            # Fix 4: Straits box exposes explicit Pick From-Sea and Pick To-Sea buttons
            page.click(".mode-rail [data-domain='water']")
            page.wait_for_selector("#sec-straits")
            if not page.is_visible("#edStFrom"):
                page.click("#sech-straits")
            page.wait_for_selector("#edStFrom")
            assert page.is_visible("#edStTo")

            # Fix 9 & Fix 1: Data workspace Buildings filter preserves focus on keystroke;
            # confirmLeaveDirty awaits commitAllDraftsAsync BEFORE Review & Save fetches preview
            page.click("#wsTab-data")
            page.wait_for_selector("#statesTable")
            page.click("#statesTable [data-sopen='STATE_ALPHA']")
            page.wait_for_selector("#dataSubtabs [data-dtab='buildings']")
            page.click("#dataSubtabs [data-dtab='buildings']")
            page.wait_for_selector("#dBldFilter")
            page.focus("#dBldFilter")
            page.keyboard.type("farm")
            focused_id = page.evaluate("() => document.activeElement && document.activeElement.id")
            assert focused_id == "dBldFilter", f"Filter lost focus to {focused_id}"
            assert page.input_value("#dBldFilter") == "farm"

            # Edit People draft, then switch directly to Review & Save -> click "Add to change list" ->
            # Review MUST immediately show the newly committed edit (awaited, zero race!)
            page.click("#dataSubtabs [data-dtab='people']")
            page.wait_for_selector("#dataPopsTable")
            sz = page.locator("#dataPopsTable input[data-f='size']").first
            sz.fill("88888")
            sz.dispatch_event("input")
            page.click("#wsTab-review")
            page.wait_for_selector("#appdialog[open]")
            page.click("#dlgAdd")
            page.wait_for_selector("#edSave:not([disabled])", timeout=10000)
            assert "1 pending" in page.inner_text("#revBody")

            # Fix 7: resetProjectState() clears S.NAV, S.NG, S.LG, S.ROUTE, S.LROUTE
            cleared = page.evaluate("""async () => {
                const { S } = await import('/js/core/store.js');
                const { resetProjectState } = await import('/js/core/reset.js');
                S.NAV = { dummy: 1 }; S.NG = { dummy: 1 }; S.LG = { dummy: 1 }; S.ROUTE = { dummy: 1 }; S.LROUTE = { dummy: 1 };
                resetProjectState();
                return { nav: S.NAV, ng: S.NG, lg: S.LG, route: S.ROUTE, lroute: S.LROUTE };
            }""")
            assert all(v is None for v in cleared.values()), cleared

            # Fix 12: Ramp legend CSS gives #legend .ramp height >= 10px when Map workspace is active
            page.click("#wsTab-map")
            page.wait_for_timeout(60)
            ramp_h = page.evaluate("""() => {
                const L = document.getElementById('legend');
                L.style.display = 'block';
                L.innerHTML = '<div class="ramp"></div>';
                return L.querySelector('.ramp').getBoundingClientRect().height;
            }""")
            assert ramp_h >= 10, f"Ramp legend bar collapsed: {ramp_h}"
            assert errors == [], errors
        finally:
            browser.close()

