# Review: Python side (map.py, engine/*.py), 2026-12-06

Read-only review of 11,404 lines, plus an AST pass over cross-module calls, function lengths and unused names. Line numbers are as of 2026-12-06, before any refactor.

## 1. Structural problems, biggest first

1. **Workspace is one god object spread over 19 files.** `edits.py:109` mixes in 18 `*Ops` classes, and each mixin reaches into the others' private parts through `self`. Counted `self._x` calls into another file's methods:
   - state_ops → edits: 72
   - people_ops → edits: 46
   - province_ops → edits: 41
   - canal_ops → edits: 32
   - state_value_ops → state_ops: 12 (`_rblock`, `_after_line`)
   - subdivide_ops → province_ops: 11
   - state_value_ops → canal_ops: 7 (`_drop_line`, `_set_line`)

   No mixin can be read, tested or removed alone, and the leading underscore means nothing.
   - `edits.py:405-926` is about 500 lines of shared state-file helpers (`_region_*`, `_history_*`, `_pops_move`, `_buildings_move` (105 lines), `_find_rs`). In practice they are the base layer for most features.
   - Attributes are created in `_replay()` (`edits.py:247`), not in `__init__`. That is why 9 places use `hasattr(ws, "pstate")` or `getattr(self, "pstate", None)`, and why `server.py` calls `ws._replay()`.
2. **One feature is spread over 3–5 places, and each uses string dispatch.**
   - Apply: `getattr(self, "_op_"+name)` (`edits.py:263`).
   - Title: the 134-line `describe()` if-chain (`edits.py:1083-1216`).
   - Test card: `getattr(self, "_"+name)` (`test_card.py:123-130`, 40 methods, with a silent fallback).
   - Fixes: `getattr(self, "_fix_"+...)` (`fix_ops.py:42`), plus a second if-chain for `fix` inside `describe` (`edits.py:1180-1201`).
   - The op list in the `edits.py:1-81` docstring is stale. It is missing port, sea_lanes, naval_splines, state_values/people/name/pops/buildings, terrain, subdivide, tidy_slivers, picture_place, war_damage_fix and canal_building.

   Adding or removing an edit therefore touches:
   - edits.py (the mixin list and describe),
   - the ops file,
   - test_card.py,
   - often server.py,
   - the HTML,
   - map.py's argparse.
3. **The server is one if-chain.**
   - `do_GET` is 230 lines (`server.py:309`) and `do_POST` 96 (`:540`).
   - The same block is pasted about 12 times: editable? → 400; lock; workspace(p); `hasattr pstate` → `_replay`; try/EditError → 400.
   - `/map/provinces.png` reads `ws` before taking the lock (`:331`), and `/api/edit/preview` takes no lock at all (`:507`).
   - **Security, to fix before sharing:**
     - There is no Host or Origin check, and POST bodies are parsed as JSON whatever their Content-Type (`:546`).
     - So any web page open in the owner's browser can send a "simple" text/plain POST to `127.0.0.1:8642/api/edit/op` and then `/api/edit/save`, which writes mod files.
     - `/api/open` loads any folder.
     - DNS rebinding works too.
4. **Global mutable state and private calls across modules.**
   - `pdx.OVERLAY` (`pdx.py:114`) is a module-wide dict that the workspace swaps.
   - `p._ws = self` (`edits.py:121`) is read in `lenses.py:387`.
   - `p._load_default_map()` and `p._load_terrain()` are called from edits.py and server.py (12 private calls).
   - Module caches: `trait_ops._CACHE` (`:34`) and `road_ops._HEIGHTS`.
   - `server.state` is a dict used as a god object.
   - server.py calls `naming._flat`, which is private.
5. **Duplicated helpers and constants.**
   - `_err()` is defined in 15 files. It is a workaround for a circular import: `EditError` lives in edits.py, which imports every mixin.
   - `MAP_H = 3616` is copied in 6 files (canal, lane, port, road, spline, strait), plus `terrain.towns(p, map_height=3616)`.
   - **Trap:** lane_ops and some spline_ops sites use `MAP_H - 1 - y`, while the rest use `MAP_H - y`, on purpose (`lane_ops.py:10-11`). Keep two clearly named helpers.
   - `HERE` is defined in 6 files. settings.json is read and written separately in `map.py:42-52` and `server.py:23-47`.
6. **Personal and hard-coded paths.**
   - `project.py:17` has `F:\SteamLibrary\...`.
   - `edits.editable()` (`edits.py:92-102`) hard-codes CWP-Main and F:\Modding.
   - These belong in config.
7. **Very long functions** (lines):
   - `render.render` 196
   - `lenses.check` 149
   - `_op_sea_lanes` 140
   - `lenses.lens` 129
   - `_op_state_buildings` 110
   - `_op_new_state` 105
   - `_op_canal_building` 103
   - `_op_subdivide` 91
8. **About 100 imports inside functions** (server 14, state_ops 15, trait_ops 8, fix_ops 7). Most are dodges around circular imports.
9. **Error handling.**
   - A no-op `try/except Exception: raise` in `jump()` (`edits.py:232-235`).
   - `spline_ops.py:170,183,323` swallow errors silently.
   - `test_card()` both builds the card and writes the file.
10. **Dead code.** `lenses.problems_for_state` (`:433`) and `map.save_settings` (`:50`) are never used.
    - Short opaque names are used across modules: `_ps`, `pm`, `_kind`, `_rblock`, `b()`.
    - There are 64 lambdas and some very long one-liners.

## 2. Target layout

```
pyproject.toml  README.md  LICENSE  map.py  (thin shim -> vic3map.cli:main)
vic3map/
  core/      errors.py  coords.py (MAP_H, game_z(y), node_row(y))  paths.py  settings.py
  script/    pdx.py  textedit.py
  game/      project.py  naming.py  splnet.py  terrain.py  land.py  naval.py
  analysis/  info.py  diff.py  render.py  map_modes.py  checks/ (one function per problem, registered)
  edits/     workspace.py (file store, ops list, replay, undo/redo/jump/restore)
             saving.py (save, backups, saves(), undo_last_save)
             registry.py (Edit spec + discovery)
             shared/ state_files.py, pops_buildings.py, pictures.py, province_map.py, seas.py, refs.py
             ops/ states.py hubs.py provinces.py subdivide.py traits.py water.py straits.py canals.py
                  ports.py lanes.py splines.py roads.py state_values.py people.py damage.py terrain.py fixes.py
  testcard/  card.py (build() separate from write())
  server/    app.py (route table, Host/Origin guard, JSON helpers)  routes_core.py  routes_edit.py
  cli/       main.py  edit.py
```

**One feature = one module.** Each `ops/*.py` declares:
- `EDITS = [Edit(name, apply, describe, card, doc)]`
- optional `ROUTES`
- optional `FIXES`

`registry.py` finds them all with `pkgutil.iter_modules` and raises an error on duplicate names.
- Replay, describe, the test card and fix all look up the registry.
- The server merges `ROUTES` through one `@workspace_route(editable=True, replay=True)` wrapper, which does the lock, the editable check and EditError → 400.
- Ops become functions taking `ws`, so `Workspace` ends up with no base classes.
- A leading underscore means "this module only". Anything shared goes in `edits/shared/` under a public name.

## 3. Tests first

- **Golden replay with no copy of the sandbox.** Edits stay in memory until `save()` (`ws.files`, `ws.bins`, `ws.png_bytes()`). Snapshot to `tests/golden/<case>.json`:
  - each text file as a unified diff against `ws.orig`;
  - sha1 of the binaries;
  - the notes;
  - `describe()`;
  - the card steps.
- `--update-golden` rewrites the goldens.
- Scrub `date.today()`: `state_ops.py:56` puts the date in a note header.
- **Op corpus:**
  - 23 op types can be harvested from `backups/*/changes.json`.
  - 17 need hand-written cases: paint, merge_provinces, subdivide, tidy_slivers, terrain, delete_trait, delete_strait, canal_model_remove, road_remove, roads_connect, roads_redo, remove_state, state_pops, state_buildings, war_damage_fix, picture_place, and one fix per kind.
- **Workspace semantics:**
  - apply/undo/redo/jump/discard/restore leave identical files;
  - a failing op rolls back;
  - `editable()` refusals.
- **Save round trip:** on a small temp mod with `BACKUPS` monkeypatched. Check byte-identical restore, the refusal when a file changed after the save, and created/deleted files.
- **Unit tests:**
  - `textedit` byte round trip (BOM/CRLF);
  - `splnet` byte round trip on the game's file;
  - `pdx` parsing;
  - `naming.check`.
- **Server contract:** start `ThreadingHTTPServer` on port 0 and check every route's status and key set.
- **`lenses.check(sandbox)`:** snapshot.
- **Speed:**
  - one session-scoped Project;
  - `ws.discard()` between tests;
  - keep `cache/`;
  - mark sandbox tests `@pytest.mark.sandbox` and skip them when the game or the sandbox is missing.

## 4. Tooling

- **Git:** `git init` and a `.gitignore` covering backups/, cache/, Unsaved edits/, Renders/, Test cards/, settings.json and __pycache__.
- **pyproject.toml:**
  - Python >= 3.10, with numpy and Pillow;
  - a dev extra with pytest and ruff;
  - a `vic3map` console script.
- **venv:** numpy isn't importable under `python -I`, so it's probably in user site-packages; a venv fixes that.
- **ruff:** rules E,F,I,B,UP; `ruff format` as one separate, formatting-only commit.
- **Type hints where cheap:** the `Edit` dataclass, Workspace's public API, Project's public attributes, `Op = dict[str, Any]`, a TypedDict for problems.
- **Config:** the game path and protected folders go into settings, with Steam auto-detection and an env-var override.
- **README:** what it is, install, run, the safety model, and how to add an edit. Generate the op reference from the registry.
- **LICENSE:** MIT, or GPL-3.0 if derivatives must stay open. State that no Paradox game files are included.

## 5. Ordered refactor steps (each checked by the full golden suite unless noted)

1. git init + .gitignore; commit as-is.
2. Test harness plus goldens recorded from the current code.
3. `core/errors.py`; delete the 15 `_err` copies.
4. `core/coords.py` (`MAP_H`, `game_z`, `node_row`), keeping each site's exact formula.
5. `core/settings.py` and `paths.py`, shared by map.py and server.py; BACKUPS overridable.
6. Remove dead code.
7. Make Workspace state explicit:
   - `reset()` in `__init__` and a public `ensure_replayed()`;
   - public `Project.reload_map()` / `reload_terrain()`;
   - `check(p, ws=None)` instead of `p._ws`.
8. `registry.py` with a shim that registers every existing `_op_*`, `Card._*` and `_fix_*`; switch the 3 dispatchers to it.
9. Move the shared helpers into `edits/shared/` under public names.
10. Move features one at a time: op, describe and card together into `ops/<feature>.py`. Small ones first (terrain, damage, hubs); states and provinces last.
11. Server route table and `workspace_route` wrapper; put the png and preview routes under the lock.
12. Host/Origin check, and require application/json on POST. This changes behaviour on purpose (for outside callers only), so get the owner's OK first.
13. Split the long functions.
14. Hoist the remaining function-local imports.
15. ruff format commit; README, LICENSE and the generated op reference.
