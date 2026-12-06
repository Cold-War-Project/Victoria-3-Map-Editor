# UI plan (Phase B, step B1)

Written 2026-12-06. Design only: nothing here is built until the owner approves it. Mock-ups: open `docs/ui-mockups.html` in a browser (double-click it). Inventory of every feature: `docs/reviews/2026-12-06 web review.md`, section 4.

Status: **approved by the owner 2026-12-06** (all six questions answered, section 11). Next: B2, built in the order of section 10.

## 1. What is wrong now (seen on screen 2026-12-06)

- With Edit on and **nothing selected**, the panel is already about 12 screens long: Selected, Merge, Province shapes (5 tools), Lake or sea, Straits and canals (3 parts), Pops and buildings, Hub names, State traits, Terrain, War damage (16 rows), Map pictures, Edits not saved, Last save. With one state selected another 7 boxes appear (Move, Give, Locator, New state, State details, Port, Roads).
- The boxes are in the order the features were built, not the order of a job. Review and save is at the very bottom.
- Three ways to choose a state (the selection; Hub names and Traits have their own box plus Show; water has its own selection).
- Most boxes explain themselves three times: a tip, a grey paragraph, and the guide.
- Pick buttons only say in the bottom bar what to click, and nothing says how to stop.
- 13 browser pop-ups (`confirm`, `prompt`, `alert`) next to the app's own windows.
- Seven different words for the main button (Apply, Make it, Cut, Use this route, Do it, Merge them, Fix it for me) and five for stopping (Put back, Start again, Throw all away, Clear, Close).

## 2. The layout

Nothing changes in the top bar, the map, the read-only panels (state, country, province, Problems, Changes), or Routes. The redesign is the **Edit panel** plus the parts every screen shares (dialogs, pick mode, buttons, help).

The Edit panel, top to bottom (mock-up 1):

1. **Selection bar** (always shown, sticky at the top): what is selected, in one line ("3 provinces in Brandenburg · DDR 2, POL 1"), with Box, Lasso and Clear. Water provinces are counted separately ("2 sea").
2. **Task tabs**: Borders · State · Provinces · Sea · Edits. Only one task is on screen at a time.
3. **The open tab's boxes**, as folding sections (title line with a ▸/▾ arrow and a "?" that opens the guide page). Each tab remembers which sections are open.
4. **Sticky footer** (always shown, sticky at the bottom): "4 edits not saved", Undo, Redo, and **Review and save…** (the one gold button). Clicking the count opens the Edits tab.

### The five tabs

| Tab | What it is for | Sections (today's boxes) |
|---|---|---|
| **Borders** | who owns what, which state a province is in | Move to another state · Give to another country · New state from these · Merge or remove states · War damage |
| **State** | everything about one state | Name, land and resources (State details) · Homelands and claims (State details) · Traits · Pops and buildings · Towns: locators, hub names and map pictures · Roads and railways |
| **Provinces** | the shapes and ground of provinces | Cut with a line · Paint and border brush · Merge provinces · More provinces · Tidy tiny provinces · Terrain (Apply and brush) |
| **Sea** | water, ports and ship routes | Lake or sea · Port (for the State tab's state) · Straits · Canal route and model · Canal building · Sea lanes and naval splines; plus a **"Lake to sea, step by step"** checklist at the top (mock-up 3) |
| **Edits** | the waiting list and the last save | Edits not saved (Go back to here / Bring back to here / Undo all / Throw away all) · Last save (Write a test card, Undo the last save) |

Why these five: each one is a kind of job the owner has actually done (the West Berlin sectors were Borders + Provinces; the Great Lakes were all Sea; Lower Lusatia was Borders + State). Locator moves from Borders into "Towns" in the State tab, together with hub names and map pictures, because all three are about the same town spots.

Only water picks a tab by itself (owner's pick): a new click on water opens Sea. For land the editor can't tell which task is meant, so it stays on the tab the user chose. The Edits tab shows the number of unsaved edits.

### "Kept edits from last time"

Today a box at the top of the panel. New (owner's pick): a dialog when the mod opens ("4 unsaved edits from last time: Bring them back / Throw them away"), because nothing else can be done until it is answered.

## 3. One way to choose a state

- **The working state is the state of the selection.** Shift+click a state, and every box that needs a state uses it. No more separate state boxes and Show buttons in Hub names and Traits.
- If the selection covers several states, the State tab shows a short list of them to choose from ("Selected provinces are in 3 states: Brandenburg, Saxony, Posen"), and choosing one selects that state.
- Where a box needs a **second** state or a country (Move to, Give to, Merge into, a building's owner), it uses the same **picker field** everywhere: type to search (states show "Name (KEY)", countries "Name (TAG)"), or **Pick on map**. One look, one behaviour (mock-up 2).
- **Water**: today water clicks go in their own selection. Proposed: one selection that can hold land and water; the selection bar counts them apart, Land boxes use the land, Sea boxes use the water. Owner's pick (2026-12-06): one selection.

## 4. Pick mode you can see

When a Pick on map button (or a drawing tool) is waiting for the map:

- a **banner at the top of the map** says what to click and has a **Cancel** button: "Click a province of the state to move them to. [Cancel] (or Esc)";
- the button that started it changes to "Picking…" and is highlighted;
- the map cursor is a crosshair;
- tools that stop the map from panning say so in the banner: "Painting: hold the left button and drag. Scroll still zooms. [Stop painting]".

The same banner serves: every Pick, Draw a line, Paint and border brush, Box and Lasso, Terrain brush, Drag pictures, and the canal and road planners ("Planner: drag points, double-click to add, right-click to remove. [Done]"). When the canal planner switches the map to Terrain, the banner says so and switching back is automatic when it closes.

Esc order (one rule): close a dialog → cancel a pick or tool → clear the selection. Esc never leaves Edit mode and never closes the Review screen by accident (fixes the "Esc on Review shows Welcome" bug from the Phase A hand-over).

## 5. Button words and styles

**Styles (mock-up 5):**

| Style | Use | Rule |
|---|---|---|
| **Main** (gold) | the action a section exists for | one per section, at its bottom right; Review and save in the footer |
| Normal | other actions | |
| Small | row actions in lists (Go back to here, Add, ×) | |
| **Danger** (red outline) | throws something away or can't be undone | always asks first in a dialog |
| Link | "?" guide links, "More…" | real buttons or links, reachable by keyboard |

**Words** (one word per meaning):

| Meaning | Word | Replaces |
|---|---|---|
| do the section's job | verb + what: **Move them**, **Give them**, **Make the state**, **Merge**, **Cut**, **Add**, **Save the route** | Apply, Make it, Do it, Use this route, Merge them |
| choose on the map | **Pick on map** | Pick, Pick a country |
| stop a pick or a tool before anything happened | **Cancel** | Clear the line, Stop box, Stop lasso |
| empty a selection or a form | **Clear** | Start again, Put back |
| take back an edit that was applied | **Undo** | |
| throw away all unsaved edits | **Throw away all** | Throw all away |
| take something out of the mod | **Remove** | Take off, Delete, Remove these names |
| close a window | **Close** | |
| a button that opens a window | ends with **…** | (already mostly so) |
| Fix buttons in Problems | **Fix it** / **Fix all N** | Fix it for me |

The words are checked in one place: a small test lists every button label and fails on a word from the "replaces" column.

## 6. Help: tips and guide

Today: tip + grey paragraph + guide, often saying the same thing.

Proposed rule:
- each section has **one short line** under its title: what it is for, at most one sentence;
- the section title has a **"?"** that opens the guide at its page;
- **everything longer lives only in the guide** (the guide is rewritten in B3 with pictures, so the long text moves there, not lost);
- lines that report results stay ("27% of DDR's pops go"; "2 pictures not on their province");
- warnings stay, in the warning style.

So the Tips switch goes (owner's pick 2026-12-06).

## 7. Dialogs instead of browser pop-ups

One dialog (the browser's own `<dialog>` element, which keeps the keyboard inside it and closes on Esc), in three shapes (mock-up 4):

- **Ask first**: title, what will happen, whether it can be undone, and two buttons named after the action ("Throw away 4 edits" / "Cancel"). Danger style when it can't be undone.
- **Type something**: replaces the two `prompt`s (trait name, compare-with folder; the folder gets a Browse-style text field with Paste).
- **Message**: replaces the `alert` (test card failure), or better, the error shows inside the panel where it happened.

The existing windows (start screen, Open a mod, Guide, Mod settings, Trait editor, Change list/Test card) move onto the same dialog frame: one look, one Close in the same place, Esc closes.

The 13 native pop-ups today: settings forget, kept edits forget, throw away, test card error, undo last save, canal route remove, hub names remove, merge states, strait remove, trait "which trait?", trait delete, make lakes, compare folder.

## 8. Accessibility basics (B4, built together with B2)

- every input has a visible label (17 have only a placeholder today);
- everything clickable is a `<button>` or a link with `href` (country chips, "More in the guide");
- tabs work with the arrow keys and say which one is open (`role="tablist"`, `aria-selected`);
- folding sections are buttons with `aria-expanded`;
- the status bar and the panel's messages are read out by screen readers (`aria-live="polite"`);
- a visible focus outline on everything (gold ring);
- legends name each colour in words, not only by colour;
- dialogs as `<dialog>` (focus stays inside, returns to the button after);
- text contrast: muted grey on the panel is about 6:1 today, fine; the disabled buttons need a check.

## 9. Open question: refresh one box at a time

Today every change redraws the whole Edit panel, and some boxes start loading data while being drawn; when a load finishes it redraws everything again, which can wipe what you typed in another box (A6, not built). With tabs, only the open tab is drawn, so the problem gets smaller by itself, but it is still there inside a tab.

- **Option A**: each section redraws only itself; loads start when the section opens, not while drawing. Typed text survives. Behaviour change: small, only for the better, but it changes what you see (a section can show "Loading…" while the rest stays as it was).
- **Option B**: keep redrawing the open tab as a whole, and save typed text before each redraw (patch).

Owner's pick (2026-12-06): **A**, built in B2.

## 10. Order of building (B2), each step tested and its own commit

1. Shared pieces: button styles and words, the dialog, the pick banner, the picker field (no layout change yet).
2. The panel frame: selection bar, tabs, sticky footer, Edits tab; boxes moved into tabs as they are (same insides).
3. Tab by tab (Borders, State, Provinces, Sea): folding sections, one-line help, "?" links, the one state picker, new words.
4. Per-box refresh (if the owner says yes).
5. Accessibility pass (B4), then the browser test baselines recorded again (the panel HTML changes on purpose).
6. Then B3: the guide rewritten with pictures from the test script.

## 11. Questions for the owner

Asked 2026-12-06 (first three):

1. Grouping the Edit panel: **A** tabs with folding sections inside (recommended) · B one long list of folding sections · C you choose.
2. Help text: **A** one short line + "?" to the guide; Tips switch removed (recommended) · B keep the Tips switch for the short line · C you choose.
3. Refresh one box at a time: **A** yes, build it in B2 (recommended) · B not now · C you choose.

Asked next:

4. One selection for land and water (section 3).
5. Kept edits as a dialog on opening (section 2).
6. Should the right tab open by itself on a new selection (section 2)?

Answers (2026-12-06): 1 A (tabs with folding sections), 2 A (one line + "?", Tips switch removed), 3 A (per-box refresh, built in B2).
Answers (2026-12-06): 4 A (one selection for land and water), 5 A (kept edits asked in a dialog when the mod opens), 6 A (only water opens a tab by itself; land never switches tabs).
