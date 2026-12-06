# Review: browser side (web/viewer.html, web/guide.html), 2026-12-06

Read-only review. Line numbers are as of 2026-12-06, before any refactor. Installed tools: Python 3.10 with Pillow and NumPy. No Node, no Playwright.

**Already good:**
- no inline `onclick=`;
- text is escaped everywhere with `esc()`;
- one delegated handler for the guide links;
- one server entry point for edits.

## 1. Structural problems, worst first

1. **The whole panel is rebuilt on every change, and building it starts data loads.**
   - `editPanel()` (3437–3651) rewrites the whole panel and is called 134 times.
   - The functions that build the boxes also start fetches: `svHtml` 2606, `portHtml` 2849, `damageHtml` 2908, `canalHtml` 2985, `straitHtml` 2544, `editPanel` 3508/3514. Each fetch ends by calling `editPanel()` again.
   - So when a load finishes, it wipes text typed into other boxes. Only some boxes save typed text first (`keep()` 2553/2791/3007; hand copies at 2157/2173). Scroll is patched in only one place (3077).
   - **Duplicate id (real bug):** `id="edCultures"` is made in both People (2712) and Hub names (3674).
   - **Hidden coupling:** the `edStates2` datalist is defined inside the Merge box (3497) but used by 5 boxes.
2. **Globals.**
   - About 100 top-level `let` variables.
   - `editSend` (3877–3900) clears about 25 caches that belong to other features. `loadProject` (377) clears a different set.
   - **Bug risk:** the trait Apply (3844) copies part of `editSend`, but skips clearing NAV, LENS and diff, and doesn't increase `editRev`.
3. **Map mouse handling.**
   - `mousedown` (706–732) checks five tools in turn, and mouseup and mousemove repeat the checks.
   - dblclick and contextmenu are registered twice (canals 3097/3109, roads 3250/3261).
   - `editClick` (2147–2230) switches on 14 `editPick` strings.
   - There are three window Esc handlers (997, 3916, 3979). In Edit mode Esc first shows Welcome, then rebuilds Edit. Esc to close the Guide also clears the selection.
4. **Repeated code.**
   - Screen-to-map maths is written out 10 times even though `toMap` exists (689).
   - The "no province" value `65535` appears 26 times.
   - `pCount` is built in 3 places.
   - The province-id lookup Map is rebuilt 10 times. `pIndex` uses `indexOf` across 40k provinces, inside draw loops.
   - The canal and road planners are near copies.
   - The key-from-name helper exists 3 times (3579, 3308, 3820), and "That isn't a land state" appears 7 times.
   - Zoom-to-box exists 3 times (831, 3046, 3187).
5. **Error handling.**
   - 64 `fetch` calls but only 15 `r.ok` checks (none at 342, 813, 1017, 1367). A 409 or 500 leaves the panel on "Loading…".
   - Errors go to four places: `editMsg`, `status()`, `alert` (3647) or the console.
   - Overlapping requests are handled three ways: `editRev`, `*Loading` flags, or not at all.
6. **CSS.**
   - One 160-line block that grew by adding, plus 194 inline `style=` attributes inside JS strings.
   - Four modals (`#setmodal`, `#trmodal`, `#modal`, `#guidemodal`) repeat the same overlay rules.
   - `.issue`, `.rt-alt`, `.rt-main`, `.edit-item` and `.tip` are all the same "left bar" box, written separately.
   - Canvas colours are not design tokens, and z-index values are picked ad hoc.
7. **Magic numbers.** Hit radii of 6, 8 and 9 px; zoom factor 0.0015; zoom limits 0.05–16; `PAD` 60; stripe mask `&7 <3`.
8. **Accessibility.**
   - 0 `aria-` attributes.
   - About 17 inputs labelled only by their placeholder.
   - "More in the guide" is an `<a>` with no `href` (3931), and country chips are clickable `<span>`s (848), so keyboard users can't reach either.
   - Modals are not `<dialog>`s and don't keep focus inside.
   - The status footer has no `aria-live`.
   - Legends rely on colour only.
9. **Section comments in the wrong place:** 1244–1245 has two headers back to back, and the "canal buildings" header at 2891 sits above the war damage code.

## 2. Target layout (plain ES modules, no build step)

The server serves only `/` and `/guide.html` (319–322). It needs a static route for `web/js/**` and `web/css/**`, sent as text/javascript and text/css, with a check that requested paths stay inside web/.

```
web/index.html
web/css/ tokens.css base.css layout.css panel.css map-overlays.css modals.css
web/js/main.js
web/js/core/ store.js (state + event bus: project:loaded, edit:applied, selection:changed)
             api.js (getJSON/postJSON, checks ok, one error shape)  edits.js (editSend, undo/redo/review)
             mapdata.js (pidx, boxes, NONE=65535, provIndex Map, pCount, screenToMap, provAt)
             canvas.js (view, wheel/pan, requestDraw, layers)  tools.js (one active tool + Esc priority)
             picker.js (await pick.landState / country / province / point)
             panel.js (box registry, shared datalists, keeps typed text and scroll)  dom.js ($, esc, fmt, tip, sorter)
web/js/lib/  geom.js colour.js navgrid.js
web/js/view/ modes.js lenses.js problems.js search.js info.js diff.js straits.js terrain.js routes-sea.js routes-land.js
web/js/features/ selection move give locator new-state merge-states shapes-cut shapes-paint shapes-merge
             subdivide slivers water straits canal-route canal-building state-details people port roads hubs
             traits terrain-paint war-damage pictures edit-list
```

A feature registers like this:

```js
registerBox({ id, title, group, order, guide, when(ctx), load(ctx), render(ctx), wire(root, ctx),
              layer: { draw(g, view) }, tool, onEditApplied() })
```

- Each box renders into its own `<section data-box>`.
- Map tools share one interface: `{cursor, down, move, up, dblclick, contextmenu, key, draw}`.
- The canal and road planners share one PolylineEditor.

## 3. Refactor steps, each checkable on its own

0. git init; set up the tests below; record a baseline.
1. Add the static route on the server.
2. Move the CSS out as-is into `css/*.css`.
3. Load the script as a module (`<script type="module" src="js/main.js">`), still as one file.
4. Replace bare globals with `S.x` on the store, one feature group per commit. This comes first because modules can't reassign each other's `let`s.
5. Pull out `dom`, `colour`, `geom` and `mapdata`, and remove the duplicates.
6. Add `api.js`, and send the trait Apply through `editSend` (fixes the reset bug).
7. Add the event bus. Each feature clears its own cache on `edit:applied`.
8. Add the tool manager. Move all canvas listeners into it and merge the three Esc handlers.
9. Replace the `editPick` switch with `picker.js`.
10. Move boxes into the registry one at a time, simplest first, keeping the full rebuild and the same order (identical HTML).
11. Switch to per-box refresh and move loads out of render. This changes behaviour slightly (typed text survives), so flag it to the owner.
12. Split the view side.
13. Accessibility markup that doesn't change looks.

**Testing: Playwright for Python** as a dev-only tool (`pip install playwright` plus Chromium, about 150 MB; ask the owner first). `tests/smoke.py`:
- starts `map.py serve` on a spare port with CWP Map Sandbox;
- runs the scenarios: each map mode and lens, search, a state click, Straits, sea and land routes, Edit with one, many and water selections, edit ops, then undo and discard;
- compares the normalised `#panel` HTML and a hash of `modeCanvas` with the baseline;
- fails on any console error;
- always ends with discard.

The same script can take the guide screenshots. No-install fallback: a stdlib `tests/api_smoke.py`, plus a `?selftest` script run inside the page.

## 4. Notes for the UI redesign

**Inventory:**
- **Top bar:** mod name; 6 map modes (Provinces, States, Owners, Population, Terrain, Changes); More… menu (Map, Assessments, Checks/Problems); Straits; Routes; search; edit label; Edit; Guide; Tips; Mod settings; Open a mod.
- **Overlays:** legend (compare-with selector, lens option), straits legend, hover status bar.
- **Modals:** start screen, open mod, guide, naming settings plus Blender path, trait editor, text modal (team change list, test card).
- **Read-only panels:** overview, state, country, province, changes summary, lens highest/lowest, Problems with Fix it / Fix all, crossing detail, all search results.
- **Routes:** Sea (ship, speed, open canals, save/undo timing) and Land (road type, save/forget timing).
- **Edit panel, about 22 boxes in on-screen order:**
  - kept edits from last time;
  - Selected (Box, Lasso, Clear);
  - Move; Give; Locator; New state; Merge/Remove states;
  - Province shapes: cut line, paint new/border, merge provinces, more provinces, tidy tiny provinces;
  - Lake or sea, with sea lanes and naval splines;
  - Straits and canals: make, canal route/model planner, canal building, remove;
  - State details; Pops and buildings (owner sub-form); Port; Roads and railways with planner;
  - Hub names; State traits; Terrain (Apply, brush); War damage;
  - Map pictures (fill in, drag, check, move);
  - Edits not saved (go back / bring back / undo all, Undo, Redo, Throw away, Review); Last save (test card, undo save); Review and save.

**Usability problems:**
- **Panel length.** With one state selected every box shows, in the order features were added, and Review and save is at the very bottom. Better: a sticky footer (count, Undo/Redo, Review) and task tabs or accordions.
- **Three ways to choose a state.** Some boxes use the selection, Hubs and Traits have their own picker plus Show, and the water boxes use a separate water selection.
- **Inconsistent wording.**
  - Actions: Apply / Make it / Cut / Use this route / Do it / Fix it for me.
  - Pick buttons: Pick / Pick on map / Pick a country.
  - Reset and exit: Put back / Start again / Throw all away / Clear / Close.
  - The primary button style is used unevenly.
- **Guide out of date:** it says "More provinces", but the button reads "Cut into pieces" (2412).
- **Pick mode is easy to miss.** Pick instructions appear only in the footer, nothing shows how to cancel, and modes where the map stops panning are explained only in text.
- **Help overlaps.** A tip, a permanent `.sub` paragraph and the guide often say the same thing; Map pictures has two of each. Tips off barely shortens the panel.
- **Mixed dialogs.** Native confirm/prompt/alert sit alongside custom modals.
- **Hidden behaviour.** Fix it exists only in Problems mode; the canal planner switches to Terrain without saying so; Routes turns Edit off.

**Illustrated guide** (0 images now): generate them with the Playwright script into `web/img/guide/`, with numbered callouts.
- Overall layout.
- Changes mode with compare-with.
- Problems with Fix it.
- Straits legend.
- A sea route without a canal.
- Selection keys.
- Move and Give, before and after.
- Cut line, step by step.
- Paint vs border brush.
- More provinces.
- **The full lake-to-sea sequence** (water, then lanes, splines, port and strait). It spans five boxes, so it needs a how-to most.
- The canal and road planners.
- The picture-drag dots.
- The pops owner form.
- The trait modal.
- Review and save with new problems.
- Settings.
