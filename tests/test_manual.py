"""Tier 2 Headless CI Manual Suite (Gate 7) — zero Victoria 3 install required.

Verifies:
1. Built `manual/index.html`, `manual/img/*.webp` (< 5 MB total), `manual/manual.pdf`, `manual/manifest.json`.
2. Every `data-guide` / `guide:` anchor in `web/` exists in `manual/index.html` and `manifest.json`.
3. Every bold UI button label (`<strong class="ui-btn">`) matches live UI labels in `web/`.
4. 1:1 badge-count == step-count parity and geometry verification flags in `manifest.json`.
5. Opens `manual/index.html` over `file://` in Chromium with zero console/page/network errors,
   clicks every TOC link, every internal cross-link, and every search result, checks `<img alt>` & loads,
   and verifies `@media print` expands `<details>` and hides sidebar chrome.
6. Verifies `/manual/` HTTP serving and path-traversal rejection.
7. Smoke-tests `tests/tools/make_manual.py` 3-part SVG annotator on synthetic `mini_mod`.
"""

from __future__ import annotations

import glob
import html
import json
import os
import re
from pathlib import Path

import pytest

from engine import routes, settings
from engine.registry import Request
from tests.conftest import launch_browser

playwright = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "manual"
WEB = ROOT / "web"


def _read_manual():
    idx = MANUAL / "index.html"
    man = MANUAL / "manifest.json"
    assert idx.is_file(), "manual/index.html missing (run: python tests/tools/make_manual.py)"
    assert man.is_file(), "manual/manifest.json missing (run: python tests/tools/make_manual.py)"
    return idx.read_text(encoding="utf-8"), json.loads(man.read_text(encoding="utf-8"))


def test_manual_assets_budget_and_pdf():
    text, manifest = _read_manual()
    img_dir = MANUAL / "img"
    webps = sorted(img_dir.rglob("*.webp"))
    light_webps = sorted(img_dir.glob("*.webp"))
    dark_webps = sorted((img_dir / "dark").glob("*.webp"))
    assert light_webps, "manual/img has no light .webp plates"
    assert len(dark_webps) == len(light_webps), "manual/img/dark must have a dark WebP for every light plate"
    total = sum(p.stat().st_size for p in webps)
    assert total < 5_000_000, f"Manual WebP total {total:,} bytes exceeds 5 MB cap"
    assert manifest["total_webp_bytes"] == total

    pdf = MANUAL / "manual.pdf"
    assert pdf.is_file(), "manual/manual.pdf missing"
    pdf_head = pdf.read_bytes()[:8]
    assert pdf_head.startswith(b"%PDF-"), "manual/manual.pdf is not a valid PDF"
    assert pdf.stat().st_size > 20_000

    # Zero CWP / private dev leaks in manual outputs
    leak_re = re.compile(
        r"Claude|Ports\.md|\bcwp_|\bCWP\b|Cold War Project|F:\\Modding|\.\./Blender|2026-12-\d\d",
        re.I,
    )
    assert not leak_re.search(text), "Private leak detected in manual/index.html"
    assert not leak_re.search(json.dumps(manifest)), "Private leak detected in manual/manifest.json"
    # Relative ./img/ paths only (never root-relative /img/ which breaks file://)
    assert 'src="/img/' not in text, "Root-relative /img/ path breaks offline file:// viewing"
    assert '<script type="module"' not in text, "ES modules break offline file:// viewing via CORS"


def test_manual_anchors_cover_all_web_guide_links():
    text, manifest = _read_manual()
    html_ids = set(re.findall(r'\bid="([^"]+)"', text))
    manifest_ids = set(manifest.get("anchors") or [])

    wanted = set()
    for path in glob.glob(str(WEB / "**" / "*.js"), recursive=True) + [str(WEB / "viewer.html")]:
        src = Path(path).read_text(encoding="utf-8")
        wanted |= set(re.findall(r'guide:\s*"(g-[\w-]+)"', src))
        wanted |= set(re.findall(r'data-guide="(g-[\w-]+)"', src))
        wanted |= set(re.findall(r'(?:tip|openGuide)\([^)]*?"(g-[\w-]+)"', src))
    assert wanted, "Expected guide links in web/"
    assert not (wanted - html_ids), f"Missing manual anchors for web links: {sorted(wanted - html_ids)}"
    assert not (wanted - manifest_ids), f"Missing manifest anchors: {sorted(wanted - manifest_ids)}"


def test_manual_badge_step_parity_and_ui_buttons():
    text, manifest = _read_manual()
    plates = manifest.get("plates") or []
    assert plates, "manifest.json lists no plates"

    # Verify 1:1 badge_count == step_count and geometry flags
    step_counts = {}
    for pid, ol_body in re.findall(
        r'<ol class="callout-steps" data-for-plate="([^"]+)">(.*?)</ol>', text, re.S
    ):
        step_counts[pid] = len(re.findall(r"<li>", ol_body))

    for pl in plates:
        assert pl.get("zero_clip_verified") is True, f"Plate {pl['id']} not zero-clip verified"
        assert pl.get("zero_overlap_verified") is True, f"Plate {pl['id']} not zero-overlap verified"
        assert (MANUAL / "img" / pl["file"]).is_file(), f"Plate file missing: {pl['file']}"
        if pl["archetype"] != "diff":
            assert pl["badge_count"] > 0, f"Annotated plate {pl['id']} has 0 badges"
            assert pl["badge_count"] == pl["step_count"], f"Manifest badge/step mismatch on {pl['id']}"
            assert step_counts.get(pl["id"]) == pl["badge_count"], (
                f"HTML step count ({step_counts.get(pl['id'])}) != badge count ({pl['badge_count']}) on {pl['id']}"
            )

    # Verify every bold UI button label in the manual matches an actual button/control text in web/
    btn_labels = set()
    btn_re = re.compile(r"<button\b[^>]*>(.*?)</button>", re.S | re.I)
    for path in glob.glob(str(WEB / "**" / "*.js"), recursive=True) + [str(WEB / "viewer.html")]:
        src = Path(path).read_text(encoding="utf-8")
        for inner in btn_re.findall(src):
            for expr in re.findall(r"\$\{([^}]+)\}", inner):
                for lit in re.findall(r'"([^"]+)"', expr):
                    btn_labels.add(html.unescape(lit).strip())
            clean = re.sub(r"<[^>]+>", " ", inner)
            clean = re.sub(r"\$\{[^}]+\}", " ", clean)
            clean = re.sub(r"\s+", " ", html.unescape(clean)).strip()
            if clean:
                btn_labels.add(clean)
        for m in re.findall(r'\bok:\s*"([^"]+)"', src):
            btn_labels.add(m.strip())
    ui_buttons = manifest.get("ui_buttons") or []
    assert ui_buttons, "manifest.json lists no ui_buttons"
    missing_btns = [b for b in ui_buttons if not any(b == lbl or b in lbl.split("  ") for lbl in btn_labels) and not any(lbl.startswith(b + " ") or lbl == b for lbl in btn_labels)]
    assert not missing_btns, f"Manual bold UI button labels not found in real <button> labels: {missing_btns}"


def test_manual_offline_file_uri_toc_crosslinks_search_images_and_print():
    idx = (MANUAL / "index.html").resolve()
    file_url = idx.as_uri()
    with playwright.sync_playwright() as p:
        browser = launch_browser(p)
        page = browser.new_page(viewport={"width": 1280, "height": 860}, color_scheme="light")
        errors = []
        failed_reqs = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("requestfailed", lambda r: failed_reqs.append(r.url))

        page.goto(file_url, wait_until="load")
        assert not errors, f"Console/page errors on file:// manual: {errors}"
        assert not failed_reqs, f"Failed resource loads on file:// manual: {failed_reqs}"

        # Every <img> loads cleanly and has non-empty alt text
        img_check = page.evaluate(
            """() => Array.from(document.querySelectorAll('img')).map(im => ({
                src: im.getAttribute('src'),
                alt: (im.getAttribute('alt') || '').trim(),
                ok: im.complete && im.naturalWidth > 0
            }))"""
        )
        assert img_check, "No <img> elements rendered in manual"
        assert all(i["ok"] for i in img_check), f"Broken images over file://: {[i for i in img_check if not i['ok']]}"
        assert all(len(i["alt"]) > 5 for i in img_check), f"Missing/short alt text: {[i for i in img_check if len(i['alt']) <= 5]}"

        # Click every TOC link and confirm target exists and is visible
        toc_links = page.locator("#manualToc a.toc-link")
        n_toc = toc_links.count()
        assert n_toc >= 20, f"Expected full 5-track TOC, got {n_toc} links"
        for i in range(n_toc):
            lnk = toc_links.nth(i)
            href = lnk.get_attribute("href")
            assert href and href.startswith("#")
            lnk.click()
            target_id = href[1:]
            assert page.locator(f"#{target_id}").is_visible(), f"TOC target #{target_id} not visible"

        # Click every internal cross-link inside .content
        cross_links = page.locator('.content a[href^="#"]')
        for i in range(cross_links.count()):
            lnk = cross_links.nth(i)
            href = lnk.get_attribute("href")
            lnk.click()
            target_id = href[1:]
            assert page.locator(f"#{target_id}").is_visible(), f"Cross-link target #{target_id} not visible"

        # Exercise inline offline search and click every result
        for term in ("brush", "city scale", "blender", "canal", "diff", "backup", "shortcut"):
            page.fill("#manualSearch", term)
            hits = page.locator("#searchResults a.search-hit")
            n_hits = hits.count()
            assert n_hits >= 1, f"Search for {term!r} returned 0 results"
            for i in range(n_hits):
                hit = hits.nth(i)
                href = hit.get_attribute("href")
                hit.click()
                target_id = href[1:]
                assert page.locator(f"#{target_id}").is_visible(), f"Search hit #{target_id} not visible"
        page.fill("#manualSearch", "")

        # Verify @media print hides sidebar, shows print stamp, and beforeprint expands <details> with non-zero height
        page.emulate_media(media="print")
        page.evaluate("() => window.dispatchEvent(new Event('beforeprint'))")
        print_state = page.evaluate(
            """() => {
                const sb = getComputedStyle(document.querySelector('.sidebar')).display;
                const st = getComputedStyle(document.querySelector('.print-stamp')).display;
                const det = document.querySelector('details');
                const dp = document.querySelector('details p');
                return {
                    sidebar: sb,
                    stamp: st,
                    detailsOpen: Boolean(det && det.open),
                    detailsPHeight: dp ? dp.getBoundingClientRect().height : 0,
                };
            }"""
        )
        assert print_state["sidebar"] == "none", f"Sidebar not hidden in print: {print_state}"
        assert print_state["stamp"] != "none", f"Print stamp hidden in print: {print_state}"
        assert print_state["detailsOpen"] is True, f"<details> not opened on beforeprint: {print_state}"
        assert print_state["detailsPHeight"] > 0, f"<details> content has 0 height in print: {print_state}"
        assert not errors, f"Console/page errors during manual interaction: {errors}"

        # Verify dark mode (?theme=dark) activates dark theme and loads matching dark screenshots
        page_dark = browser.new_page(viewport={"width": 1280, "height": 860})
        dark_errors = []
        dark_failed = []
        page_dark.on("console", lambda m: dark_errors.append(m.text) if m.type == "error" else None)
        page_dark.on("pageerror", lambda e: dark_errors.append(str(e)))
        page_dark.on("requestfailed", lambda r: dark_failed.append(r.url))
        page_dark.goto(file_url + "?theme=dark", wait_until="load")
        assert page_dark.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
        dark_imgs = page_dark.evaluate(
            """() => Array.from(document.querySelectorAll('img')).map(im => ({
                src: im.getAttribute('src'),
                ok: im.complete && im.naturalWidth > 0
            }))"""
        )
        assert dark_imgs and all("/img/dark/" in (i["src"] or "") for i in dark_imgs), (
            f"Dark mode did not switch all images to /img/dark/: {dark_imgs}"
        )
        assert all(i["ok"] for i in dark_imgs), f"Broken dark images over file://: {[i for i in dark_imgs if not i['ok']]}"
        # Toggle back to Light mode inside the manual and verify images swap back to light plates
        page_dark.click("#themeToggle")
        page_dark.wait_for_timeout(150)
        assert page_dark.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"
        light_after = page_dark.evaluate(
            """() => Array.from(document.querySelectorAll('img')).every(im =>
                (im.getAttribute('src') || '').startsWith('./img/') &&
                !(im.getAttribute('src') || '').includes('/img/dark/')
            )"""
        )
        assert light_after, "Toggling back to Light theme did not restore light screenshots"
        assert not dark_errors and not dark_failed, f"Dark manual errors: {dark_errors} / {dark_failed}"
        browser.close()


def test_manual_http_routes_and_path_confinement():
    # Bare /manual redirects to /manual/ so relative ./img/ and ./manual.pdf resolve properly
    code, _body, _ctype, headers = routes.manual_static(Request(p=None, q={}, body={}, path="/manual"))
    assert code == 302 and headers.get("Location") == "/manual/"

    code, body, ctype = routes.manual_static(Request(p=None, q={}, body={}, path="/manual/"))
    assert code == 200 and "text/html" in ctype and b"Illustrated Manual" in body

    code, body, ctype = routes.manual_static(Request(p=None, q={}, body={}, path="/manual/img/dark/01-landing-setup.webp"))
    assert code == 200 and ctype == "image/webp" and len(body) > 1000

    code, body, ctype = routes.manual_static(Request(p=None, q={}, body={}, path="/manual/manual.pdf"))
    assert code == 200 and ctype == "application/pdf" and body.startswith(b"%PDF-")

    code, body, ctype = routes.manual_static(Request(p=None, q={}, body={}, path="/manual/manifest.json"))
    assert code == 200 and "application/json" in ctype

    # Path traversal and Windows cross-drive paths return 404 (never 500)
    code, *_ = routes.manual_static(Request(p=None, q={}, body={}, path="/manual/../map.py"))
    assert code == 404
    code, *_ = routes.manual_static(Request(p=None, q={}, body={}, path="/manual/C:/Windows/win.ini"))
    assert code == 404
    code, *_ = routes.static(Request(p=None, q={}, body={}, path="/js/C:/foo.js"))
    assert code == 404
    assert os.path.isdir(settings.MANUAL)


def test_manual_mini_svg_annotator_smoke(tmp_path):
    """Smoke-test the 3-part SVG annotator & geometry verifier on synthetic mini_mod (zero Victoria 3)."""
    from tests.tools.make_manual import build_manual

    out = tmp_path / "mini_manual"
    manifest = build_manual(out, mini=True, skip_pdf=True)
    assert manifest["mode"] == "mini"
    assert len(manifest["plates"]) == 1
    pl = manifest["plates"][0]
    assert pl["badge_count"] == 6
    assert pl["zero_clip_verified"] is True
    assert pl["zero_overlap_verified"] is True
    assert (out / "index.html").is_file()
    assert (out / "img" / pl["file"]).is_file()
