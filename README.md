# Victoria 3 map editor

An offline editor for the map and starting set-up of a **Victoria 3 mod**, in your web browser. Open your mod
like a project, look at it on the map (owners, states, population, terrain, straits, sea and land routes,
problems), and edit it: move provinces between states, give them to another country, make, merge and remove
states, cut and paint provinces, lakes and sea, straits and canals, ports, roads and railways, hub names,
state details, state traits, pops and buildings, terrain, war damage and map pictures. Every edit waits in a
list you can undo; nothing is written to your mod until you review the changed files and save.

It is a small Python program with no internet connection and no account: it runs on your computer, and only
your own browser tab talks to it.

## Paradox's files

**No Paradox files are included in this project.** The editor reads the game's files from your own copy of
Victoria 3 and never changes them; it only writes into the mod you open. The game, its files and everything
in them stay Paradox Interactive's. This project isn't made, approved or supported by Paradox Interactive.
You need your own copy of the game to use it.

## Download (Windows, nothing to install)

1. Open this project's **Releases** page (on the right-hand side of the GitHub page) and download
   `Victoria-3-Map-Editor-portable.zip`.
2. Right-click the zip, choose **Extract All...**, and open the extracted folder.
3. Double-click **Open Victoria 3 Map Editor.bat**. A black window opens (keep it open while you work) and the
   editor opens in your web browser. Press **Guide** in the top bar to learn the rest.

The folder carries its own small copy of Python and the two add-ons the editor uses, so you don't need to install
anything and no Python you already have is touched. If Windows says "Windows protected your PC", press
**More info**, then **Run anyway**: it says this about any program it hasn't seen before. To remove the editor,
delete the folder. Windows only; you need your own copy of Victoria 3.

## Install from the source code (developers, or other systems)

1. Install **Victoria 3** (the editor finds it through Steam).
2. Install **Python 3.10 or newer** from [python.org](https://www.python.org/).
3. In this folder, install the two add-ons the editor uses (for map pictures):

   ```
   python -m pip install numpy Pillow
   ```

   or `python -m pip install -e .` to install it as a package (this also gives a `vic3map` command).

## Run

- **Windows:** double-click `Open map editor.bat`. A black window opens (keep it open) and the map opens in
  your browser. It stops by itself about 20 seconds after you close the browser tab.
- **Any system:** `python map.py serve`, then open <http://127.0.0.1:8642/>.

Pick your mod from the list, or paste the path of its folder. The built-in guide (the **Guide** button in the top bar) explains
every part of the screen; it is also `web/guide.html`.

**Work on a copy of your mod first.** Copy its folder in the game's mod folder and give the copy its own name
in `.metadata/metadata.json`. Enable only one of the two in the game's launcher.

### Settings

The editor keeps its own settings in `settings.json` in this folder (made on first use; not shared). Most are
set from the screen. These you can add by hand:

| Setting | What it does |
| --- | --- |
| `"game": "D:\\Games\\Victoria 3\\game"` | The game's `game` folder, if Steam doesn't know where it is. `python map.py --game "..."` does the same for one run. |
| `"mod_folder": "D:\\My mods"` | The folder the game loads mods from, if it isn't `Documents\Paradox Interactive\Victoria 3\mod`. |
| `"protected": [{"name": "Team Mod", "why": "The team's own copy."}, {"folder": "D:\\Notes"}]` | Folders the editor must never edit: `name` is any mod folder with that name, `folder` is everything inside that folder. `why` is shown in the Edit panel. |

## How it keeps your work safe

- **The game's files are never changed.** The editor reads the game and your mod, and writes only into the mod
  you opened. It doesn't check where that mod came from: to change a Workshop mod, copy it into your mod folder
  first, and protect Steam's workshop folder (`...\steamapps\workshop`) in Settings if you want to be sure.
- **Nothing is written until you save.** Edits wait in a list (kept on disk, so a crash or a restart doesn't
  lose them). Undo, Redo and "Go back to here" work on that list. **Review and save** shows every file that will
  change, runs the problem checker, and only then writes.
- **Every save has a backup** (the `backups` folder: the files as they were, and what changed).
  **Undo the last save** puts them back, and refuses if a file changed since, so later work is never lost.
- **Protected folders** (see Settings) can't be edited at all.
- **Only your own browser tab can use it.** The server listens on 127.0.0.1 only, answers only requests sent
  to its own address, takes changes only as JSON from its own page (a request from another website is
  refused), and opens only real mod folders (ones with `.metadata/metadata.json`).
- Files are saved the way the game expects (UTF-8 with BOM where the game uses it, the file's own line
  endings), and edits keep each file's layout and comments.

## Command line

`python map.py --help` lists everything. A few examples:

```
python map.py mods                                   (the mods in the game's mod folder)
python map.py --mod "My Mod" info state STATE_SVEALAND
python map.py --mod "My Mod" find coal
python map.py --mod "My Mod" check                   (problems)
python map.py --mod "My Mod" diff                    (what the mod changes)
python map.py --mod "My Mod copy" edit move x28CEC2 --to STATE_POSEN --dry-run
python map.py --mod "My Mod copy" edit ops edits.json   (a list of ops, see docs/op-reference.md)
python map.py --mod "My Mod" render --states STATE_EGYPT --mode seazones
python map.py ops                                    (the op reference)
```

## How the code is laid out

- `map.py`: the command line.
- `engine/`: reads, checks and writes the files. `project.py` (a mod on top of the game), `pdx.py`
  (Paradox script), `textedit.py` (careful in-place edits), `lenses.py` (map modes and the problem checker),
  `edits.py` (the `Workspace`: the list of waiting edits, replay, undo, save with backup), `registry.py` (every
  edit, fix and web address the features declare), one `*_ops.py` module per feature, `server.py` and
  `webapp.py` (the local web server), `locations.py` (where the game and the mod folder are), `settings.py`.
- `web/`: the screen. `viewer.html`, `css/viewer.css`, `guide.html`, and `js/` (ES modules, no build step):
  `core/` (the shared store `S`, the event bus, the map tool manager, `api.js` for every request), `map/`,
  `view/` (map modes), `panel/`, `edit/` (the Edit panel frame, its box and pick registries, sending edits),
  `features/` (one module per edit box), `app/` (opening a mod, settings, the guide). `main.js` calls each
  module's `setup()`.
- `docs/op-reference.md`: every edit (op) and its fields, made from the registry.
- `tests/`: see Tests below.

## Adding or removing a feature

A feature is an engine module (what the edit does to the files) and a browser module (its box in the Edit
panel). Each declares itself; nothing else needs a list of features changed, except the two lines named below.

**The edit (engine).** In a feature module `engine/<name>_ops.py`:

1. Write `_op_<name>(self, op)` in its class (a mixin of the `Workspace`). Read the op's fields, change the
   files through the workspace's helpers, and `raise EditError("plain words")` when it can't be done.
2. Write `describe_<name>(p, op)` (the edit's title in the list, in plain words) and, if the edit needs its
   own in-game check, `card_<name>(card, op)` (steps for the test card).
3. Add `Edit("<name>", apply=..., describe=..., card=...)` to the module's `EDITS` list at the bottom. If its
   box needs data from the server, add `Route("/api/edit/<name>", handler, workspace=True)` to its `ROUTES`.
   A "Fix it for me" kind goes in `FIXES`.
4. A new module also goes in `registry.FEATURES` and on the `class Workspace(...)` line in `engine/edits.py`.
5. Run `python map.py ops --write` to update the op reference.

**The box (browser).** In `web/js/features/<name>.js`:

1. Write the box's `html(ctx)` (return `""` to show nothing; `ctx` has the selected provinces' state) and
   `wire(on)` (connect its buttons: `on("myButtonId", () => ...)`). Send an edit with
   `editSend("op", { op: { op: "<name>", ... } })`; read data with `getJSON(...)` from `core/api.js`.
2. In the module's `setup()`, call `registerBox({ id: "<name>", order: 155, html, wire })`. `order` places it
   among the others (they use 10, 20, 30 ...); `inside: "<box id>"` draws it inside another box.
3. A "Pick on map" button sets `S.editPick = "<pick name>"`; register what the click does with
   `registerPick("<pick name>", (h) => ...)` (`edit/picks.js`). Something that drags or draws on the map
   registers a tool with `registerTool(...)` (`core/tools.js`). Cached data that an edit makes stale is
   forgotten in `onEvent("edit:refresh", ...)` (`core/bus.js`).
4. Import the module's `setup` in `web/js/main.js` and call it.

**To remove a feature:** delete its browser module and its two lines in `main.js`; take its edits out of
`EDITS` (and `ROUTES`, `FIXES`), or delete the engine module and its lines in `registry.FEATURES` and on the
`class Workspace(...)` line. Then run the tests and `python map.py ops --write`.

## Tests

```
python -m pip install -e .[dev]
python -m playwright install chromium
python -m pytest tests -q
```

The engine's golden tests replay about 120 recorded edits on a read-only test mod and compare every changed
file; the browser tests drive the page in Chromium and always end with "Throw all away". Tests that need the
game and the test mod are skipped when they are missing: set `VIC3MAP_GAME` (the game's `game` folder) and
`VIC3MAP_SANDBOX` (a mod to test on, never changed by the tests) to run them. The goldens were recorded on one
particular mod, so on another mod record your own first (`--update-golden`, from a commit you trust).

## Licence

GPL-3.0: see `LICENSE`. The licence covers this editor's own code only, not the game or its files.
