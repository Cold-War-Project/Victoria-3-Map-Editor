"""Browser baseline: drives the real editor screen in Chromium (Playwright) and compares what it shows with
the recorded baseline: the side panel's HTML after each step, and a hash of the map picture.

Runs the editor's own server in this process on a spare port, with the sandbox open. Edits made through the
screen are only kept in memory; the last step always presses "Throw all away", and the server's edit list
is discarded at the end whatever happens. Fails on any error in the browser's console.

Record again with --update-golden (only from trusted code).
"""

import hashlib
import json
import os
import re
import threading
import time

import pytest

from tests import paths

pytestmark = [pytest.mark.sandbox, pytest.mark.browser]

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "browser.json")
PAGES = os.path.join(HERE, "golden", "browser")
OUT = os.path.join(HERE, "_output", "browser")
VIEW = {"width": 1500, "height": 950}

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def server(project):
    from engine import server as srv

    srv.state["project"] = project
    srv.state["game"] = paths.game()
    srv.state["ws"] = None
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    # no start screen, tips on (the owner's usual set-up)
    from urllib.request import Request, urlopen

    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    urlopen(
        Request(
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


def stable(html):
    """The panel with its problem items in a fixed order: the checker lists them in an order that varies
    between runs (sets), so only which items are shown is compared. The load time is left out too."""
    html = re.sub(r"Loaded in [\d.]+s", "Loaded in ?s", html)
    if 'class="issue' not in html:
        return html
    head, *items = html.split('<div class="issue')
    return head + "".join(sorted('<div class="issue' + x for x in items))


class Driver:
    def __init__(self, page):
        self.page = page
        self.pending = set()
        self.errors = []
        page.on("request", self._req)
        page.on("requestfinished", self._done)
        page.on("requestfailed", self._done)
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        self.steps = {}

    @staticmethod
    def _counts(r):
        u = r.url
        return "/api/ping" not in u and "/api/bye" not in u and not u.startswith("data:")

    def _req(self, r):
        if self._counts(r):
            self.pending.add(r)

    def _done(self, r):
        self.pending.discard(r)

    def open(self, url):
        """Load the page and wait until the mod is open and its map loaded. settle() alone can return before
        the page has even started loading (no request running yet), so wait for the page to say it has loaded
        the mod (map/load.js sets body data-loaded)."""
        self.page.goto(url)
        self.page.wait_for_function("() => !!document.body.dataset.loaded", timeout=180000)
        self.settle()

    def settle(self, timeout=180):
        """Wait until no request is running and nothing on screen says it is busy, for a short while."""
        end = time.time() + timeout
        quiet = 0
        while time.time() < end:
            busy = bool(self.pending) or self.page.evaluate(
                "() => !!document.querySelector('#panel .busy, #status .busy, #legend .busy')"
                " || document.body.dataset.bordersReady === '0'"
                " || document.body.dataset.labelsReady === '0'"
            )
            quiet = 0 if busy else quiet + 1
            if quiet >= 4:
                return
            self.page.wait_for_timeout(150)
        raise AssertionError("the page stayed busy: " + ", ".join(r.url for r in self.pending))

    def panel(self):
        html = self.page.inner_html("#panel")
        return re.sub(r"\s+", " ", html).strip()

    def canvas(self):
        data = self.page.evaluate("() => document.getElementById('map').toDataURL('image/png')")
        return hashlib.sha1(data.encode()).hexdigest()

    def record(self, name, legend=False):
        self.settle()
        self.steps[name] = {"panel": self.panel(), "canvas": self.canvas()}
        if legend:
            self.steps[name]["legend"] = re.sub(r"\s+", " ", self.page.inner_html("#legend")).strip()

    def click(self, sel):
        self.page.click(sel)
        self.settle()


def shift_click(page, x, y):
    page.keyboard.down("Shift")
    page.mouse.click(x, y)
    page.keyboard.up("Shift")


def run_scenarios(d):
    page = d.page
    d.settle()
    d.record("01 loaded", legend=True)
    for m in ("provinces", "states", "population", "terrain", "changes", "owners"):
        d.click(f"[data-mode={m}]")
        d.record(f"02 mode {m}", legend=True)
    lenses = page.eval_on_selector_all("#lensSel option", "os => os.map(o => o.value).filter(v => v)")
    for v in lenses:
        page.select_option("#lensSel", v)
        d.settle()
        d.record(f"03 lens {v}", legend=True)
    d.click("[data-mode=owners]")
    d.click("#straitsBtn")
    d.record("04 straits on")
    d.click("#straitsBtn")
    page.click("#cmdBtn")
    page.fill("#search", "Brandenburg")
    d.settle()
    d.steps["05 search results"] = {
        "panel": re.sub(r"\s+", " ", page.inner_html("#results")).strip(),
        "canvas": "",
    }
    page.press("#search", "Enter")
    d.record("06 search picked")
    box = page.locator("#map").bounding_box()
    centre = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.click(*centre)
    d.record("07 state clicked")
    d.click("#routesBtn")
    d.record("08 routes")
    d.click("#routesBtn")
    page.keyboard.press("Escape")
    d.settle()
    # editing: select one province, move it, undo, redo, throw all away
    d.record("10 edit open")
    if page.is_visible("#edAllTools"):
        d.click("#edAllTools")  # ensure All tools view if Questions mode was saved
    d.record("10b all tools")
    page.click("#cmdBtn")
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()
    page.mouse.dblclick(*centre)
    d.settle()
    d.record("11 edit state selected")
    d.click("#edClear")
    page.mouse.click(*centre)
    d.record("12 edit one selected")
    page.fill("#edTarget", "Posen (STATE_POSEN)")
    d.click("#edMove")
    d.record("13 after move")
    d.click("#edUndo")
    d.record("14 after undo")
    d.click("#edRedo")
    d.record("15 after redo")
    d.click("#edReview")
    d.record("16 review")
    page.keyboard.press("Escape")
    d.settle()
    d.record("17 after escape")
    d.click("#revBackMap")
    d.click("#edTab-edits")
    d.record("17b edits tab")
    d.click("#edDiscard")  # asks first in the app's own dialog
    d.click("#dlgOk")
    d.record("18 thrown away")


def test_browser_baseline(server, update_golden):
    from playwright.sync_api import sync_playwright

    from tests.conftest import launch_browser

    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport=VIEW, device_scale_factor=1)
            d = Driver(page)
            d.open(server + "/")
            try:
                run_scenarios(d)
            finally:
                try:
                    if page.locator("#edTab-edits").count():
                        d.click("#edTab-edits")
                    if page.locator("#edDiscard").count() and page.locator("#edDiscard").is_enabled():
                        d.click("#edDiscard")
                        d.click("#dlgOk")
                except Exception:  # noqa: BLE001 - best effort; the server's list is discarded anyway
                    pass
                page.screenshot(path=os.path.join(OUT, "last.png"))
        finally:
            browser.close()
    assert not d.errors, "errors in the browser console:\n" + "\n".join(d.errors[:10])
    got = {
        k: {
            "panel_sha1": hashlib.sha1(stable(v["panel"]).encode()).hexdigest(),
            "canvas": v["canvas"],
            "legend_sha1": hashlib.sha1(v["legend"].encode()).hexdigest() if "legend" in v else None,
        }
        for k, v in d.steps.items()
    }
    for k, v in d.steps.items():
        with open(os.path.join(OUT, re.sub(r"[^\w]+", "_", k) + ".html"), "w", encoding="utf-8") as f:
            f.write(v["panel"] + "\n<!-- legend -->\n" + v.get("legend", ""))
    if update_golden or not os.path.isfile(GOLDEN):
        os.makedirs(PAGES, exist_ok=True)
        for k, v in d.steps.items():
            with open(
                os.path.join(PAGES, re.sub(r"[^\w]+", "_", k) + ".html"), "w", encoding="utf-8", newline="\n"
            ) as f:
                f.write(v["panel"] + "\n<!-- legend -->\n" + v.get("legend", ""))
        with open(GOLDEN, "w", encoding="utf-8", newline="\n") as f:
            json.dump(got, f, indent=1, sort_keys=True)
            f.write("\n")
        return
    with open(GOLDEN, encoding="utf-8") as f:
        want = json.load(f)
    bad = [k for k in sorted(set(want) | set(got)) if want.get(k) != got.get(k)]
    assert not bad, (
        "differs from the baseline: "
        + ", ".join(bad)
        + "\nCompare tests/_output/browser/*.html with tests/golden/browser/*.html"
    )
