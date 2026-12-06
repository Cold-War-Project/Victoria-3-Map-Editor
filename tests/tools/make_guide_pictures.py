"""Makes the pictures of the in-app guide (web/img/guide/*.png).

It starts the editor's own server on a spare port with the sandbox mod open, drives it in Chromium (Playwright)
and takes screenshots. Numbered gold circles ("callouts") are drawn on top of the page just before each shot
and removed again, so the guide's numbered steps match the pictures. Nothing is saved to the mod: every edit
stays in memory and is thrown away at the end.

Run again after any change to the screen:

    .venv\\Scripts\\python -m tests.tools.make_guide_pictures            (all pictures)
    .venv\\Scripts\\python -m tests.tools.make_guide_pictures lake-sea   (only those whose name starts with it)

Each picture is one function in SHOTS. To add one: write a function taking the driver `d`, and add it to SHOTS.
"""

import json
import os
import sys
import tempfile
import threading
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tests import paths  # noqa: E402
from tests.test_browser import Driver  # noqa: E402

OUT = os.path.join(ROOT, "web", "img", "guide")
VIEW = {"width": 1500, "height": 1250}  # tall, so the whole side panel fits in a picture

CALLOUT_JS = """
(marks) => {
  for (const m of marks) {
    let r;
    if (m.sel.startsWith("xy:")) {  // a point on the screen, for something on the map
      const [px, py] = m.sel.slice(3).split(",").map(Number);
      r = { left: px + 12, right: px, top: py };
    } else {
      const el = document.querySelector(m.sel);
      if (!el) throw new Error("callout target not found: " + m.sel);
      r = el.getBoundingClientRect();
    }
    const b = document.createElement("div");
    b.className = "guide-callout";
    b.textContent = m.n;
    const x = m.at === "right" ? r.right - 4 : r.left - 12, y = r.top + (m.dy ?? 0) - 12;
    b.style.cssText = `position:fixed;z-index:99999;left:${x}px;top:${y}px;width:26px;height:26px;border-radius:50%;
      background:#d4a537;color:#111;font:700 15px/26px Segoe UI,Arial,sans-serif;text-align:center;
      border:2px solid #111;box-shadow:0 1px 4px #000a;pointer-events:none`;
    document.body.appendChild(b);
  }
}
"""

# what the page is told to do when we want a province on the screen (the map's view is a module-level object)
SHOW_PROVINCE_JS = """
async ([id, scale, inside]) => {
  const { S } = await import("/js/core/store.js");
  const { view, canvas } = await import("/js/core/canvas.js");
  const { draw } = await import("/js/map/view.js");
  const k = S.D.provinces.indexOf(id);
  let n = 0, sx = 0, sy = 0;
  for (let i = 0; i < S.pidx.length; i++) if (S.pidx[i] === k) { n++; sx += i % S.W; sy += (i / S.W) | 0; }
  let cx = sx / n, cy = sy / n;
  if (inside) {  // a pixel of the province itself, nearest its middle (a sea can curve round land)
    let bd = 1e18;
    for (let i = 0; i < S.pidx.length; i++) if (S.pidx[i] === k) { const x = i % S.W, y = (i / S.W) | 0, d = (x - sx / n) ** 2 + (y - sy / n) ** 2; if (d < bd) { bd = d; cx = x + 0.5; cy = y + 0.5; } }
  }
  const r = canvas.getBoundingClientRect();
  view.scale = scale; view.ox = r.width / 2 - cx * scale; view.oy = r.height / 2 - cy * scale;
  draw();
  return [r.left + r.width / 2, r.top + r.height / 2];
}
"""


# a pixel (as a screen point) of a land province that touches the given water province, and that province's id
NEIGHBOUR_JS = """
async (id) => {
  const { S } = await import("/js/core/store.js");
  const { view, canvas } = await import("/js/core/canvas.js");
  const k = S.D.provinces.indexOf(id), count = new Map(), at = new Map();
  for (let i = 0; i < S.pidx.length; i++) {
    if (S.pidx[i] !== k) continue;
    const x = i % S.W, y = (i / S.W) | 0;
    for (const j of [i - 1, i + 1, i - S.W, i + S.W]) {
      const q = S.pidx[j];
      if (q === undefined || q === 65535 || q === k || S.D.ptype[q] !== 0) continue;
      count.set(q, (count.get(q) || 0) + 1); at.set(q, [x, y]);
    }
  }
  let best = -1; for (const [q, n] of count) if (best < 0 || n > count.get(best)) best = q;
  const r = canvas.getBoundingClientRect(), [x, y] = at.get(best);
  // the land pixel itself is next to the water: step 3 pixels further from the water, along the same row
  return [r.left + view.ox + (x + 0.5) * view.scale, r.top + view.oy + (y + 0.5) * view.scale, S.D.provinces[best]];
}
"""


class Pictures:
    def __init__(self, page, d):
        self.page, self.d = page, d
        self.made = []

    def shot(self, name, marks=(), clip=None, selector=None, rows=None, include=(), pad=(40, 30)):
        """Draw the callouts (list of (number, css selector[, "right"])), take the picture, take the callouts off.
        With `selector`, the picture is that element; `rows=(top, bottom)` keeps only those rows of it (pixels
        from its top). Without `rows`, a panel picture shows the callouts' rows with some room around them."""
        self.d.settle()
        ms = []
        for m in marks:
            n, sel, *rest = m
            ms.append(
                {"n": n, "sel": sel, "at": rest[0] if rest else "left", "dy": rest[1] if len(rest) > 1 else 0}
            )
        self.page.evaluate(CALLOUT_JS, ms)
        path = os.path.join(OUT, name + ".png")
        if selector:
            box = self.page.locator(selector).bounding_box()
            if rows is None and marks:
                ys = [
                    self.page.locator(s).first.bounding_box() for s in [m["sel"] for m in ms] + list(include)
                ]
                rows = (
                    min(b["y"] for b in ys) - box["y"] - 40,
                    max(b["y"] + b["height"] for b in ys) - box["y"] + 30,
                )
            top, bottom = rows if rows else (0, box["height"])
            top, bottom = max(0, top), min(box["height"], bottom)
            self.page.screenshot(
                path=path,
                clip={"x": box["x"], "y": box["y"] + top, "width": box["width"], "height": bottom - top},
            )
        else:
            self.page.screenshot(path=path, clip=clip)
        self.page.evaluate("() => document.querySelectorAll('.guide-callout').forEach((e) => e.remove())")
        self.made.append(name)

    def zoom(self, factor):
        """Zoom the map about the middle of the map area."""
        self.page.evaluate(
            """async (f) => {
              const { view, canvas } = await import("/js/core/canvas.js");
              const { draw } = await import("/js/map/view.js");
              const r = canvas.getBoundingClientRect(), mx = r.width / 2, my = r.height / 2;
              view.ox = mx - (mx - view.ox) * f; view.oy = my - (my - view.oy) * f; view.scale *= f;
              draw();
            }""",
            factor,
        )
        self.d.settle()

    def centre_on(self, province, scale=1.2):
        self.page.evaluate(SHOW_PROVINCE_JS, [province, scale])
        self.d.settle()

    def click_province(self, province, scale=1.2, inside=False):
        x, y = self.page.evaluate(SHOW_PROVINCE_JS, [province, scale, inside])
        self.page.mouse.click(x, y)
        self.d.settle()


# ---------------------------------------------------------------- the pictures

LAKE = os.environ.get("GUIDE_LAKE", "x01C8C8")


def lake_sea(p):
    """The lake-to-sea walk-through: select the lake, name it, make it sea, add its sea lanes."""
    d, page = p.d, p.page
    d.click("#editBtn")
    d.click("#edTab-sea")
    p.click_province(LAKE)
    p.shot(
        "lake-sea-1-select",
        marks=[(1, "#editBtn"), (2, "#edTab-sea"), (3, "#edWaterBox")],
        clip={"x": 440, "y": 0, "width": 1060, "height": 700},
    )
    page.fill(".edWName", "Lake Vanern")
    d.settle()
    p.shot("lake-sea-2-name", marks=[(1, ".edWName"), (2, ".edWKey"), (3, "#edWater")], selector="#panel")
    d.click("#edWater")
    p.click_province(LAKE)  # the lake is sea now: select it again
    p.shot("lake-sea-3-made", selector="#panel", rows=(0, 330))
    # a shore state: Shift+click land next to the lake
    page.evaluate(SHOW_PROVINCE_JS, [LAKE, 1.2])
    x, y, shore = page.evaluate(NEIGHBOUR_JS, LAKE)
    page.keyboard.down("Shift")
    page.mouse.click(x, y)
    page.keyboard.up("Shift")
    d.settle()
    page.select_option("#edPortProv", shore)  # the shore province on the lake; its sea is the new one
    d.settle()
    p.shot(
        "lake-sea-4-port", marks=[(1, "#edPortProv"), (2, "#edPortSea"), (3, "#edPortGo")], selector="#panel"
    )
    d.click("#edPortGo")
    page.evaluate(SHOW_PROVINCE_JS, [LAKE, 1.2])
    d.click("#sech-lanes")  # starts folded
    page.locator("#edSplines").scroll_into_view_if_needed()
    p.shot("lake-sea-5-splines", marks=[(1, "#edSplines")], selector="#panel", include=["#sech-lanes"])
    d.click("#edSplines")
    d.click("#edTab-edits")
    p.shot("lake-sea-6-edits", marks=[(1, "#edTab-edits")], selector="#panel", rows=(0, 700))


def borders_move(p):
    """Borders tab: select one province, move it to another state, give it to another country."""
    d, page = p.d, p.page
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()
    d.click("#editBtn")
    d.click("#edTab-borders")
    box = page.locator("#map").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.click(cx, cy)
    d.settle()
    p.shot(
        "borders-1-select",
        marks=[(1, f"xy:{cx},{cy}"), (2, "#edTab-borders"), (3, "#edTarget")],
        clip={"x": 380, "y": 60, "width": 1120, "height": 700},
    )
    page.fill("#edTarget", "Posen (STATE_POSEN)")
    d.settle()
    p.shot(
        "borders-2-move", marks=[(1, "#edTarget"), (2, "#edTargetPick"), (3, "#edMove")], selector="#panel"
    )
    d.click("#edMove")
    page.fill("#edCountry", "Russia")
    d.settle()
    page.locator("#edGive").evaluate("e => e.scrollIntoView({ block: 'center' })")
    p.shot(
        "borders-3-give", marks=[(1, "#edCountry"), (2, "#edCountryPick"), (3, "#edGive")], selector="#panel"
    )


def scroll_panel(p, selector, below=0):
    """Scroll the side panel's own list (not the page) so the element sits `below` pixels under the list's top."""
    p.page.evaluate(
        """([sel, below]) => {
          const sc = document.getElementById("edScroll"), e = document.querySelector(sel);
          sc.scrollTop += e.getBoundingClientRect().top - sc.getBoundingClientRect().top - below;
        }""",
        [selector, below],
    )
    p.d.settle()


def open_section(p, sec):
    """Open a folding section of the side panel (if it is folded) and scroll it to the top."""
    if p.page.locator(f"#sech-{sec}").get_attribute("aria-expanded") != "true":
        p.d.click(f"#sech-{sec}")
    scroll_panel(p, f"#sech-{sec}")


def state_tab(p):
    """State tab: select a whole state, then its land, homelands and claims, traits, pops and buildings."""
    d, page = p.d, p.page
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()
    d.click("#editBtn")
    box = page.locator("#map").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.keyboard.down("Shift")
    page.mouse.click(cx, cy)
    page.keyboard.up("Shift")
    d.settle()
    d.click("#edTab-state")
    p.shot(
        "state-1-select",
        marks=[(1, f"xy:{cx},{cy}"), (2, "#edTab-state")],
        clip={"x": 380, "y": 60, "width": 1120, "height": 560},
    )
    open_section(p, "state-land")
    p.shot(
        "state-2-land",
        marks=[(1, "#edSVName"), (2, "#edSVRename"), (3, "#edSVArable")],
        selector="#panel",
        include=["#sech-state-land"],
        pad=(10, 150),
    )
    scroll_panel(p, "#edSVNums", 700)
    p.shot("state-3-land-save", marks=[(1, "#edSVNums"), (2, "#edSVReset")], selector="#panel", pad=(140, 50))
    open_section(p, "state-claims")
    p.shot(
        "state-4-claims",
        marks=[
            (1, "#edSVHomeAdd"),
            (2, "#edSVHomeBtn"),
            (3, "#edSVClaimAdd"),
            (4, "#edSVClaimBtn"),
            (5, "#edSVPeople"),
        ],
        selector="#panel",
        include=["#sech-state-claims"],
        pad=(10, 40),
    )
    open_section(p, "traits")
    p.shot(
        "state-5-traits",
        marks=[(1, "#edTrAdd"), (2, "#edTrAddBtn"), (3, "#edTrNew"), (4, "#edTrFind")],
        selector="#panel",
        include=["#sech-traits"],
        pad=(10, 40),
    )
    open_section(p, "people")
    p.shot(
        "state-6-people",
        marks=[(1, "#edPopAdd"), (2, "#edPopApply"), (3, "#edPeoReset")],
        selector="#panel",
        include=["#sech-people"],
        pad=(10, 200),
    )


def provinces_tab(p):
    """Provinces tab: cut with a line, paint, merge, more provinces, tiny provinces, terrain."""
    d, page = p.d, p.page
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()
    d.click("#editBtn")
    box = page.locator("#map").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.click(cx, cy)
    d.settle()
    p.zoom(3)
    d.click("#edTab-provinces")
    open_section(p, "cut")
    d.click("#edLine")
    ax, ay, bx, by = cx - 45, cy - 80, cx + 45, cy + 80
    page.mouse.click(ax, ay)
    d.settle()
    page.mouse.click(bx, by)
    d.settle()
    p.shot(
        "provinces-1-cut",
        marks=[(1, f"xy:{ax},{ay}"), (2, f"xy:{bx},{by}"), (3, "#edLineSide"), (4, "#edCut")],
        clip={"x": 380, "y": 60, "width": 1120, "height": 700},
    )
    d.click("#edLineClear")  # nothing is cut; the picture shows the line
    open_section(p, "paint")
    p.shot(
        "provinces-2-paint",
        marks=[(1, "#edPaintPick"), (2, "#edBrush"), (3, "#edPaint")],
        selector="#panel",
        include=["#sech-paint"],
        pad=(10, 60),
    )
    open_section(p, "merge-provinces")
    p.shot(
        "provinces-3-merge",
        marks=[(1, "#edMergePick"), (2, "#edMergeP")],
        selector="#panel",
        include=["#sech-merge-provinces"],
        pad=(10, 130),
    )
    open_section(p, "more-provinces")
    p.shot(
        "provinces-4-more",
        marks=[(1, "#edPieceSize"), (2, "#edMoreProv")],
        selector="#panel",
        include=["#sech-more-provinces"],
        pad=(10, 60),
    )
    open_section(p, "slivers")
    p.shot(
        "provinces-5-slivers",
        marks=[(1, "#edSliverMax"), (2, "#edSliverFind")],
        selector="#panel",
        include=["#sech-slivers"],
        pad=(10, 60),
    )
    open_section(p, "terrain")
    p.shot(
        "provinces-6-terrain",
        marks=[(1, "#edTerrain"), (2, "#edTerrApply"), (3, "#edTBrushSize"), (4, "#edTBrush")],
        selector="#panel",
        include=["#sech-terrain"],
        pad=(10, 40),
    )


def edits_tab(p):
    """Edits tab and the Review screen, with one edit waiting."""
    d, page = p.d, p.page
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()
    d.click("#editBtn")
    box = page.locator("#map").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.click(cx, cy)
    d.settle()
    d.click("#edTab-borders")
    page.fill("#edTarget", "Posen (STATE_POSEN)")
    d.click("#edMove")
    d.click("#edTab-edits")
    p.shot(
        "edits-1-list",
        marks=[(1, "#secb-edits-list"), (2, "#edDiscard")],
        selector="#panel",
        include=["#sech-edits-list"],
        pad=(10, 90),
    )
    p.shot(
        "edits-2-footer",
        marks=[(1, "#edCount"), (2, "#edUndo"), (3, "#edRedo"), (4, "#edReview")],
        clip={"x": 1120, "y": 1170, "width": 380, "height": 80},
    )
    d.click("#edReview")
    p.shot(
        "edits-3-review",
        marks=[(1, "#edBack"), (2, "#edSave")],
        clip={"x": 1120, "y": 48, "width": 380, "height": 780},
    )
    d.click("#edBack")
    d.click("#edTab-edits")
    d.click("#edDiscard")
    d.click("#dlgOk")


def sea_tab(p):
    """Sea tab: where the strait, canal route and canal building boxes are."""
    d = p.d
    d.click("#editBtn")
    d.click("#edTab-sea")
    p.click_province(LAKE)
    for sec in ("straits", "canal-route", "canal-building"):
        open_section(p, sec)
    scroll_panel(p, "#sech-straits", 0)
    p.shot(
        "sea-1-boxes",
        marks=[(1, "#edStraitBox"), (2, "#edCrKey"), (3, "#edCrOpen"), (4, "#edCbKey")],
        selector="#panel",
        include=["#sech-straits"],
        pad=(10, 60),
    )


def look_around(p):
    """The top bar and the map modes, with a state selected."""
    d, page = p.d, p.page
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()
    box = page.locator("#map").bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    d.settle()
    p.shot(
        "look-1-screen",
        marks=[
            (1, "[data-mode=provinces]"),
            (2, "#lensSel"),
            (3, "#straitsBtn"),
            (4, "#routesBtn"),
            (5, "#search"),
            (6, "#editBtn"),
            (7, "#guidebtn"),
        ],
        clip={"x": 0, "y": 0, "width": 1500, "height": 560},
    )


def canal_walk(p):
    """A canal from Lake Vanern to the sea beside it: make the lake sea, join the two, plan the route, add the building."""
    d, page = p.d, p.page
    d.click("#editBtn")
    d.click("#edTab-sea")
    p.click_province(LAKE)
    page.fill(".edWName", "Lake Vanern")
    d.click("#edWater")
    # select both seas: the new one, and the sea to its west
    p.click_province(LAKE)
    p.click_province("x0AC8FA", 0.8, inside=True)
    open_section(p, "straits")
    page.fill("#edStName", "Gota Canal")
    d.settle()
    p.shot(
        "canal-1-join",
        marks=[(1, "#edStName"), (2, "#edStStart"), (3, "#edStL0"), (4, "#edStMake")],
        selector="#panel",
        include=["#sech-straits"],
        pad=(10, 60),
    )
    d.click("#edStMake")
    open_section(p, "canal-route")
    page.select_option("#edCrKey", "gota")
    d.settle()
    p.shot(
        "canal-2-route-box",
        marks=[(1, "#edCrKey"), (2, "#edCrOpen")],
        selector="#panel",
        include=["#sech-canal-route"],
        pad=(10, 60),
    )
    d.click("#edCrOpen")
    d.settle()
    p.shot(
        "canal-3-planner",
        marks=[(1, "#mapbanner"), (2, "#edCrSuggest"), (3, "#edCrModel"), (4, "#edCrUse")],
        clip={"x": 0, "y": 48, "width": 1500, "height": 1100},
    )
    d.click("#edCrUse")
    for sec in (
        "water",
        "port",
        "straits",
        "canal-route",
    ):  # fold the others, so this box fits in the picture
        d.click(f"#sech-{sec}")
    open_section(p, "canal-building")
    page.select_option("#edCbKey", "__new")
    d.settle()
    page.fill("#edCbNewKey", "building_gota_canal")
    page.fill("#edCbName", "Gota Canal")
    for sel in ("#edCbStrait", "#edCbModel"):
        values = page.eval_on_selector_all(sel + " option", "os => os.map((o) => o.value)")
        mine = [v for v in values if "gota" in v.lower()]
        if mine:
            page.select_option(sel, mine[0])
    d.settle()
    p.shot(
        "canal-4-building",
        marks=[
            (1, "#edCbKey"),
            (2, "#edCbNewKey"),
            (3, "#edCbName"),
            (4, "#edCbStrait"),
            (5, "#edCbModel"),
            (6, "#edCbApply"),
        ],
        selector="#panel",
        include=["#sech-canal-building"],
        pad=(10, 40),
    )
    d.click("#edTab-edits")
    d.click("#edDiscard")
    d.click("#dlgOk")


def check_guide(p):
    """Not a guide picture: opens the Guide on a page and saves two looks at it (page id in GUIDE_PAGE; run with the argument "check")."""
    page_id = os.environ.get("GUIDE_PAGE", "g-borders")
    p.page.evaluate("async (id) => (await import('/js/app/guide.js')).openGuide(id)", page_id)
    p.d.settle()
    p.page.wait_for_timeout(800)
    for n, y in enumerate((0, 700)):
        p.page.evaluate("(y) => document.querySelector('#guidebody').scrollTo(0, y)", y)
        p.page.wait_for_timeout(300)
        p.page.screenshot(
            path=os.path.join(ROOT, "tests", "_output", f"guide-check{n}.png"),
            clip={"x": 260, "y": 170, "width": 980, "height": 910},
        )


SHOTS = [
    lake_sea,
    borders_move,
    state_tab,
    provinces_tab,
    edits_tab,
    sea_tab,
    look_around,
    canal_walk,
    check_guide,
]


def post(base, path, body=None):
    """POST some JSON to the editor's own server."""
    req = Request(
        base + path,
        data=json.dumps(body or {}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return urlopen(req).read()


def main(only=""):
    from playwright.sync_api import sync_playwright

    from engine import server as srv
    from engine.project import Project

    os.makedirs(OUT, exist_ok=True)
    # edits, backups and settings go to a throw-away folder, as in the tests
    tmp = tempfile.mkdtemp(prefix="vic3guide_")
    import engine.settings as st

    for target, value in paths.write_targets(tmp, os.path.join(tmp, "settings.json")):
        mod, attr = target.rsplit(".", 1)
        setattr(sys.modules[mod], attr, value)
    with open(os.path.join(ROOT, "tests", "data", "naming_settings.json"), encoding="utf-8") as f:
        naming = json.load(f)
    naming["mod_naming"] = {
        os.path.normcase(os.path.abspath(paths.sandbox())): naming["mod_naming"]["<SANDBOX>"]
    }
    with open(os.path.join(tmp, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(naming, f)
    st.FILE = os.path.join(tmp, "settings.json")

    project = Project(paths.sandbox(), paths.game())
    srv.state["project"], srv.state["game"], srv.state["ws"] = project, paths.game(), None
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    urlopen(
        Request(
            base + "/api/ui",
            data=json.dumps({"start_screen": False, "tips": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    ).read()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                made, errors = [], []
                for fn in SHOTS:
                    name = fn.__name__.replace("_", "-")
                    if not (
                        any(name.startswith(o) for o in only.split(","))
                        and (only == "check" or name != "check-guide")
                    ):
                        continue
                    # every picture set gets its own fresh browser (no remembered tab, folded boxes or zoom) and no edits waiting
                    if srv.state.get("ws"):
                        # throw the edits away the way the screen does, so the server forgets its cached results too
                        for action in ("discard", "forget"):
                            post(base, "/api/edit/" + action)
                        srv.state["ws"] = None
                    context = browser.new_context(viewport=VIEW, device_scale_factor=1)
                    page = context.new_page()
                    d = Driver(page)
                    d.open(base + "/")
                    p = Pictures(page, d)
                    fn(p)
                    made += p.made
                    errors += d.errors
                    context.close()
                print("made:", ", ".join(made))
                if errors:
                    print("browser console errors:", errors[:5])
            finally:
                browser.close()
    finally:
        ws = srv.state.get("ws")
        if ws:
            ws.discard()
        httpd.shutdown()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
