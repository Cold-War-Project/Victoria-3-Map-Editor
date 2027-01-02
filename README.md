# Victoria 3 Map Editor v2 (v2.0.1)

An offline, browser-based studio editor for the map and starting setup of any **Victoria 3 mod** (standard mods, submods, and total conversions with custom map dimensions).

Open a mod cleanly in a 3-workspace studio (**1. Map**, **2. Data**, **3. Review & Save**) to redraw state borders, paint country ownership, cut/paint (`1×1 px` single-pixel minimum)/subdivide provinces, **import externally edited `provinces.png` files with anti-aliasing cleanup**, trace over a **Reference Image Overlay**, turn lakes into navigable seas, plan canals (with optional custom Blender meshes) and **internal or external roads/railways**, adjust hub tethers, tune **city scale, density, growth, and road/railway widths**, edit pops/buildings/traits/claims, and verify every change with lazy unified diffs and deterministic mod checks before saving.

It runs 100% locally on `127.0.0.1` with no internet connection, no account, and no telemetry.

## Paradox's Files

**No Paradox files are included in this project.** The editor reads Victoria 3's vanilla files from your own installation and never modifies them; it only writes to the mod folder you open. Victoria 3 and all game assets remain the property of Paradox Interactive. This project is not made, endorsed, or supported by Paradox Interactive.

## Download (Windows Portable ZIP — Nothing to Install)

1. Download **`Victoria-3-Map-Editor-v2-portable.zip`** (and optional `.sha256` checksum) from the Releases page.
2. Right-click the ZIP, choose **Extract All…**, and open the extracted folder.
3. Double-click **`Open Victoria 3 Map Editor.bat`**.
   - If Windows SmartScreen says *"Windows protected your PC"*, click **More info** → **Run anyway**.
   - A minimized console window starts (logging to `logs/editor.log`) and the editor opens in your browser.
   - If Victoria 3 is installed outside Steam (Xbox/MS Store, custom library, or portable drive), the **First-Run Setup** screen lets you paste your `Victoria 3\game` folder path immediately.
4. Click **?** in the top bar (or open `manual/index.html` / `manual/manual.pdf` offline) for the full 11-playbook illustrated manual.

The portable folder bundles its own small embeddable Python 3.10 + `numpy` + `Pillow`, so nothing is installed to your system Python or Windows Registry. Delete the folder to uninstall.

## Install from Source (Developers / macOS / Linux)

1. Install **Victoria 3** and **Python 3.10 or newer** from [python.org](https://www.python.org/).
2. Install the package (including `web/`, `manual/`, and the bundled Blender canal script):

   ```bash
   python -m pip install .
   ```

   Or for development:

   ```bash
   python -m pip install -e .[dev]
   ```

3. Launch the editor:

   ```bash
   vic3map serve
   # or: python map.py serve
   ```

   Then open `http://127.0.0.1:8642/` (if port 8642 is already used by another program, the editor automatically selects the next free port).

## What's New in v2.0.1

- **1×1 Single-Pixel Province Brush:** Lowered the Pixel / Border Brush minimum from `3×3 (+)` down to a true **`1×1 px`** single-pixel brush (with crisp gap-free diagonal drawing, high-contrast crosshair hover reticle, and automatic province-pick flow from the tool strip).
- **External `provinces.png` Smart Import & Reference Image Overlay:**
  - Load an externally edited `provinces.png` (from Photoshop, GIMP, Paint.NET, etc.) by file picker or local path under **Provs → Import external `provinces.png`**, preview changed pixels / new & vanished colours / hub repoints, automatically detect and clean stray 1–3 px anti-aliasing fringes, and sync states, owners, terrain, and locators in one undoable edit (or turn sync off to swap raw dimensions).
  - Load any PNG/JPG/WebP tracing guide in **Layers → Reference overlay (stretched to map)** with a live opacity slider rendered strictly beneath crisp borders.
- **Clearer Road & Canal Planner Saving:** Added a primary **`Add route (Enter)`** action button directly on the floating map banner beside **`Close the planner`**, anchored the planner card cleanly at the top of the panel, enabled **`Enter`** to add the active route (without hijacking focused buttons), and guarded modified drafts on **`Ctrl+S`** or workspace/mod switches.
- **Intra-State Road & Railway Planning:** Added an **`Inside <State>`** section and **`Plan internal link`** button under **Roads** so you can view, curve, add, or remove hub-to-hub roads and railways inside the same state region.

## Key Highlights in v2

- **3-Workspace Studio Shell (`1280×720` & `1920×1080`, Light & Dark WCAG AA themes):**
  - **1. Map:** High-FPS tiled cartographic canvas (`0.2x–16x`), hillshade, shoreline & reference-image overlays, State & Owner Brushes (atomic coalesced strokes + Eyedropper), Visual Straight Knife with Half A/B preview, `1×1 px`–`20 px` Pixel/Border Brush, external `provinces.png` Smart Import & AA cleanup, Voronoi Subdivide, archipelago-safe Map Hygiene, forgiving Proxy/Raw Road (internal & neighbour) & Canal Splines with local draft undo, Tethered Hub Pins (`C/P/F/M/W`), and `Ctrl+K` Command Palette.
  - **2. Data:** Wide sortable States & Countries tables with synchronized mini-map and 7-tab State Sheet (Overview, Owners, People, Buildings, Land & Resources, Traits, Homelands & Claims) with per-owner draft protection.
  - **3. Review & Save:** Pending Changes Map, Compare vs Vanilla/Folder, lazy Paradox-highlighted unified diffs + downloadable `.patch`, Binary Summary Cards, Copy Discord Changelog, tailored In-Game Test Checklist, LIFO Backup History, and the sole green **Save to mod** button.
- **City Layout, Building Scale, Growth & Road Width:** Tune `NCities.MESH_SCALE`, `NCities.GRID_SCALE`, road-avoidance biases, `spline_styles` road/railway widths, and per-city-type residential caps/jitter — with automatic alphabetical defines-override detection, live on-map **City Footprints vs Railways** overlap rings, and `Cities.DrawDebugLines` test-card integration.
- **Bundled Blender Canal Generator (Optional):** `engine/blender/make_path_canal.py` is bundled directly in the repo/package with live preflight checks (`Blender ready` vs `Blender not configured`) and fallback to Victoria 3's built-in Kiel, Suez, and Panama canal models.
- **Built-In Safety & Mod Compatibility:**
  - Automatic non-overridable write protection for Steam Workshop folders, Victoria 3's install directory, and the editor's own folder.
  - One-click **Async Safe Copy** (excludes `.git/` and generates a fresh unique `metadata.json` ID).
  - Crash-safe atomic saves (`before/` manifest + `.vic3map.tmp` + immediate rollback on Windows file locks + startup recovery of interrupted saves + external-edit SHA-1/mtime detection).
  - Ordered read-only **submod layering**, ancestor-directory `replace_paths`, dynamic map dimensions (no hardcoded `8192×3616`), adaptive `Uint16/Uint32` buffers, and multi-language UTF-8 BOM localization writers.
  - Illustrated offline manual at `manual/index.html` + printable `manual/manual.pdf`.

## Command-Line Interface

Run `python map.py --help` (or `vic3map --help`) for every command:

```bash
python map.py serve [--port 8642] [--no-browser] [--auto-stop]
python map.py mods [--json]
python map.py --mod "My Mod" info state STATE_BRANDENBURG
python map.py --mod "My Mod" info province x9686A5
python map.py --mod "My Mod" info country PRU
python map.py --mod "My Mod" find coal
python map.py --mod "My Mod" check
python map.py --mod "My Mod" diff [STATE_BRANDENBURG] [--against "path"] [--report]
python map.py --mod "My Mod copy" edit move x28CEC2 --to STATE_POSEN --dry-run
python map.py --mod "My Mod copy" edit ops edits.json
python map.py --mod "My Mod copy" edit undo-save
python map.py --mod "My Mod" render --states STATE_LOWER_EGYPT --mode seazones
python map.py ops [--write]
```

## Building & Testing

```bash
python -m pip install -e .[dev]
python -m pytest -m "not sandbox" -q
python -m ruff check .
python scripts/build_portable.py
```

The synthetic CI test suite (`pytest -m "not sandbox"`) runs with zero Victoria 3 installation required, covering engine correctness, submod layering, city layout, security/atomic saves, zero-leak linting, Playwright Studio Shell E2E, offline `file://` manual verification, and clean-room portable ZIP smoke testing.

## License

GPL-3.0-or-later — see `LICENSE`. This license covers the editor's own code only, not Victoria 3 or its files.
