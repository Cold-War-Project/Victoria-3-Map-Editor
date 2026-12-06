"""Editing provinces and states, with a safety net.

How it works:
- Edits wait in a list (Workspace.ops) until saved. Each edit is replayed on the files' text in
  memory, and the map reads that text (pdx.OVERLAY), so the map shows edits before they are saved.
- Undo and redo just shorten or lengthen the list and replay it.
- Saving shows the list of changed files and what the checker thinks, keeps a backup of every
  file it changes (backups/<date time>/), writes each file in its own format (byte order mark,
  line endings) and can be undone with undo_last_save().
- Only lines that need to change are touched; everything else in a file stays as written.

Edits ("ops") are JSON objects such as {"op": "move", "provinces": [...], "to": "STATE_X"}.
Each op lives in one feature module (state_ops.py, canal_ops.py, ...): the module's class holds
_op_<name>(), and its EDITS list at the bottom registers the op's title and test card steps
(see registry.py). Shared helpers for the state files are in state_files.py.
"""

import datetime
import hashlib
import json
import os
import shutil

from . import lenses, locations, pdx, registry, settings
from . import textedit as te
from .canal_ops import CanalOps
from .damage_ops import DamageOps
from .errors import EditError  # noqa: F401 - also used as edits.EditError
from .fix_ops import FixOps
from .hub_ops import HubOps
from .lane_ops import LaneOps
from .naming import Naming
from .paths import norm
from .people_ops import PeopleOps
from .port_ops import PortOps
from .province_ops import ProvinceOps
from .road_ops import RoadOps
from .spline_ops import SplineOps
from .state_files import StateFiles
from .state_ops import (
    LOCATOR_KINDS,  # noqa: E402,F401 - kept as edits.LOCATOR_KINDS
    StateOps,
)
from .state_value_ops import StateValueOps
from .strait_ops import StraitOps
from .subdivide_ops import SliverOps, SubdivideOps
from .terrain_ops import TerrainOps
from .trait_ops import TraitOps
from .water_ops import WaterOps

_norm = norm  # kept as edits._norm


def editable(p):
    """(True, "") if this project may be edited, else (False, why not)."""
    if not p.mod:
        return False, "This is the unmodded game. Open a mod to edit it."
    # folders the user protected in settings.json ("protected"; see engine/locations.py and the README)
    name = os.path.basename(p.mod).lower()
    for rule in locations.protected():
        if rule.get("name") and name == rule["name"].lower():
            return False, rule.get(
                "why"
            ) or f"{rule['name']} is protected in settings.json, so editing is switched off."
        if rule.get("folder") and _norm(p.mod).startswith(_norm(rule["folder"])):
            return False, rule.get("why") or (
                f"This folder is inside {rule['folder']}, which is protected in settings.json, "
                "so editing is switched off."
            )
    return True, ""


class Workspace(
    StateFiles,
    StateOps,
    HubOps,
    ProvinceOps,
    TraitOps,
    WaterOps,
    StraitOps,
    CanalOps,
    PortOps,
    LaneOps,
    SplineOps,
    StateValueOps,
    DamageOps,
    SubdivideOps,
    SliverOps,
    TerrainOps,
    PeopleOps,
    FixOps,
    RoadOps,
):
    def __init__(self, p):
        self._ro, self._refs, self.created_changes = {}, {}, {}
        self.new_ids = 0
        self._cached_lists = None  # modifier types and technologies, for checking new traits
        self.p = p
        self.ops, self.redo = [], []
        self.orig = {}  # normcase path -> (real path, text, fmt), as on disk
        self.files = {}  # normcase path -> edited text
        self.bins = {}  # normcase path -> (path, bytes, or None to delete): binary files (canal models)
        self.notes = []  # what the edits did, in plain words, one list per op
        self.before = None  # checker results before any edit
        p.workspace = self  # the checker asks it about provinces the border brush cut into pieces
        self._snapshot()

    # ---------- the starting point ----------

    def _snapshot(self):
        p = self.p
        self.base_pstate = dict(p.province_state)
        self.base_powner = dict(p.province_owner)
        self.base_locators = {k: dict(s["locators"]) for k, s in p.states.items()}
        self.base_region_path = {k: s["path"] for k, s in p.states.items()}
        self.base_history_path = dict(p.history_file)
        self.base_pops_path = dict(p.pops_file)
        self.region_path = dict(self.base_region_path)
        self.history_path = dict(self.base_history_path)
        self.pops_path = dict(self.base_pops_path)
        ids = [int(s["id"]) for s in p.states.values() if str(s.get("id") or "").isdigit()]
        self.base_max_id = max(ids) if ids else 0
        self.building_files = p.folder_files("common/history/buildings")
        self.base_loc = dict(p.loc)
        self.naming = Naming(p.mod)
        self._keyfile_cache = {}
        self.before = lenses.check(p)

    # ---------- files ----------

    def mod_twin(self, path):
        """The mod's path for a file: a game file is edited as a same-name copy in the mod (made by
        mod_file, with a note at the top); the game's own files are never changed."""
        if self.p.source(path) == "mod":
            return path
        rel = os.path.relpath(path, self.p.game)
        if rel.startswith(".."):
            raise EditError(f"{path} is neither in the mod nor in the game.")
        return self.mod_file(rel)

    def text(self, path):
        path = self.mod_twin(path)
        k = _norm(path)
        if k in self.files:
            return self.files[k]
        if k not in self.orig:
            t, fmt = te.load(path)
            self.orig[k] = (path, t, fmt)
        return self.orig[k][1]

    def put(self, path, text):
        path = self.mod_twin(path)
        self.text(path)
        self.files[_norm(path)] = text

    def changed_files(self):
        return [self.orig[k][0] for k, t in self.files.items() if t != self.orig[k][1]]

    def bin_put(self, path, data):
        self.bins[_norm(path)] = (path, data)

    def bin_drop(self, path):
        if os.path.isfile(path):
            self.bins[_norm(path)] = (path, None)
        else:
            self.bins.pop(_norm(path), None)

    def changed_bins(self):
        out = []
        for path, data in self.bins.values():
            old = None
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    old = f.read()
            if old != data:
                out.append((path, data))
        return out

    # ---------- replaying ----------

    def apply(self, op):
        self.redo = []
        self.ops.append(op)
        try:
            self.replay()
        except Exception:
            self.ops.pop()
            self.replay()
            raise

    def undo(self):
        if self.ops:
            self.redo.append(self.ops.pop())
            self.replay()

    def redo_one(self):
        if self.redo:
            self.ops.append(self.redo.pop())
            self.replay()

    def discard(self):
        self.ops, self.redo = [], []
        self.replay()

    def jump(self, n):
        """Keep the first n edits: later ones go to Redo, or come back from Redo (one replay)."""
        n = int(n)
        if n < 0 or n > len(self.ops) + len(self.redo):
            raise EditError("There's no edit there.")
        if n == len(self.ops):
            return
        while len(self.ops) > n:
            self.redo.append(self.ops.pop())
        while len(self.ops) < n:
            self.ops.append(self.redo.pop())
        try:
            self.replay()
        except Exception:
            raise

    def restore(self, ops, redo):
        """Bring back an edit list kept from an earlier run (owner's pick 2026-12-05: ask first)."""
        self.ops, self.redo = list(ops), list(redo)
        try:
            self.replay()
        except Exception as e:
            self.ops, self.redo = [], []
            self.replay()
            raise EditError(
                f"Those edits no longer fit the mod's files ({e}). They are kept in the Unsaved edits folder; throw them away to stop being asked."
            )

    def ensure_replayed(self):
        """Set up the edited state (province lists, locators, files) if nothing has replayed yet."""
        if not hasattr(self, "pstate"):
            self.replay()

    def replay(self):
        self.files = {}
        self.bins = {}
        self.notes = []
        self.pstate = dict(self.base_pstate)
        self.powner = dict(self.base_powner)
        self.locators = {k: dict(v) for k, v in self.base_locators.items()}
        self.region_path = dict(self.base_region_path)
        self.history_path = dict(self.base_history_path)
        self.pops_path = dict(self.base_pops_path)
        self.new_ids, self._refs, self.created_changes = 0, {}, {}
        self._new_seas = set()
        self.pmap, self._colours = None, None  # province picture: copied from the base on first use
        self._painted = (
            set()
        )  # provinces the border brush changed (the checker looks for ones cut into pieces)
        pdx.OVERLAY.clear()  # read the files as on disk while replaying (the overlay is rebuilt at the end)
        self.p.reload_map()  # province edits change the sea and lake lists
        self.naming = Naming(self.p.mod)  # the mod's naming settings may have changed
        self.p.loc.clear()
        self.p.loc.update(self.base_loc)
        for op in self.ops:
            self.note_list = []
            e = registry.get(op.get("op", ""))
            if not e:
                raise EditError(f"Unknown edit: {op.get('op')}")
            e.apply(self, op)
            self.notes.append({"op": op, "what": describe(self.p, op), "notes": self.note_list})
        self.fill_headers()
        self._refresh()

    def _refresh(self):
        pdx.OVERLAY.clear()
        for k, t in self.files.items():
            pdx.OVERLAY[k] = t
            o = self.orig[k]
            if len(o) > 3 and not os.path.isfile(o[0]):
                # a new copy of a game file: until it's saved, the map reads the game's file, so show it there
                gp = os.path.join(self.p.game, os.path.relpath(o[0], self.p.mod))
                if os.path.isfile(gp):
                    pdx.OVERLAY[_norm(gp)] = t
        self.p.reload_states()
        self.p.reload_map()
        self.p.reload_terrain()

    def note(self, text):
        self.note_list.append(text)

    # ---------- saving ----------

    def preview(self):
        after = lenses.check(self.p)
        key = lambda i: (i["severity"], i["state"], i["what"])
        b = {key(i) for i in self.before}
        a = {key(i) for i in after}
        new = [i for i in after if key(i) not in b]
        fixed = [i for i in self.before if key(i) not in a]
        files = []
        for path in self.changed_files():
            old = self.orig[_norm(path)][1].split("\n")
            new_t = self.files[_norm(path)].split("\n")
            files.append(
                {
                    "path": path,
                    "rel": os.path.relpath(path, self.p.mod).replace("\\", "/"),
                    "lines_before": len(old),
                    "lines_after": len(new_t),
                }
            )
        if self.pmap_changed():
            files.append(
                {
                    "path": os.path.join(self.p.mod, "map_data", "provinces.png"),
                    "rel": "map_data/provinces.png",
                    "lines_before": None,
                    "lines_after": None,
                    "picture": True,
                }
            )
        for path, data in self.changed_bins():
            files.append(
                {
                    "path": path,
                    "rel": os.path.relpath(path, self.p.mod).replace("\\", "/"),
                    "lines_before": None,
                    "lines_after": None,
                    "picture": True,
                    "deleted": data is None,
                }
            )
        return {"edits": self.notes, "files": files, "new_problems": new, "fixed_problems": fixed}

    def save(self):
        files = self.changed_files()
        png = self.png_bytes() if self.pmap_changed() else None
        bins = self.changed_bins()
        if not files and png is None and not bins:
            raise EditError("Nothing to save.")
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
        folder = os.path.join(settings.BACKUPS, stamp)
        manifest = {"mod": self.p.mod, "saved": stamp, "edits": self.notes, "files": []}
        os.makedirs(folder, exist_ok=True)  # also when every file is new (no "before" copies)
        for path in files:
            if not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, self.p.mod)
            dst = os.path.join(folder, "before", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
        for path in files:
            k = _norm(path)
            created = not os.path.isfile(path)
            data = te.dump(self.files[k], self.orig[k][2])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            manifest["files"].append(
                {
                    "path": path,
                    "rel": os.path.relpath(path, self.p.mod),
                    "created": created,
                    "written_sha1": hashlib.sha1(data).hexdigest(),
                }
            )
        if png is not None:
            path = os.path.join(self.p.mod, "map_data", "provinces.png")
            rel = os.path.relpath(path, self.p.mod)
            created = not os.path.isfile(path)
            if not created:
                dst = os.path.join(folder, "before", rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(path, dst)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(png)
            manifest["files"].append(
                {"path": path, "rel": rel, "created": created, "written_sha1": hashlib.sha1(png).hexdigest()}
            )
            self._pm_base_arr = None  # read the new picture next time
            self.pmap = None
        for path, data in bins:
            rel = os.path.relpath(path, self.p.mod)
            existed = os.path.isfile(path)
            if existed:
                dst = os.path.join(folder, "before", rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(path, dst)
            if data is None:
                if existed:
                    os.remove(path)
                    manifest["files"].append(
                        {"path": path, "rel": rel, "created": False, "deleted": True, "written_sha1": None}
                    )
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            manifest["files"].append(
                {
                    "path": path,
                    "rel": rel,
                    "created": not existed,
                    "written_sha1": hashlib.sha1(data).hexdigest(),
                }
            )
        with open(os.path.join(folder, "changes.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        pdx.OVERLAY.clear()
        self.p.reload_states()
        self.p.reload_map()
        self.p.reload_terrain()
        self.ops, self.redo, self.files, self.orig, self.notes, self.bins = [], [], {}, {}, [], {}
        self._ro, self._refs = {}, {}
        self._snapshot()
        return {"saved": stamp, "files": [m["rel"] for m in manifest["files"]], "backup": folder}


def saves(mod=None):
    """Saved edits, newest first."""
    out = []
    if not os.path.isdir(settings.BACKUPS):
        return out
    for name in sorted(os.listdir(settings.BACKUPS), reverse=True):
        mpath = os.path.join(settings.BACKUPS, name, "changes.json")
        try:
            with open(mpath, "r", encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        if m.get("undone") or (mod and _norm(m.get("mod", "")) != _norm(mod)):
            continue
        m["folder"] = os.path.join(settings.BACKUPS, name)
        out.append(m)
    return out


def undo_last_save(p):
    """Put back the files from the newest backup of this mod, if nobody changed them since."""
    s = saves(p.mod)
    if not s:
        raise EditError("There's no saved edit to undo.")
    m = s[0]
    changed = []
    for f in m["files"]:
        if f.get("deleted"):
            if os.path.exists(f["path"]):
                changed.append(f["rel"])  # something new stands where the deleted file was
            continue
        try:
            with open(f["path"], "rb") as fh:
                if hashlib.sha1(fh.read()).hexdigest() != f["written_sha1"]:
                    changed.append(f["rel"])
        except OSError:
            changed.append(f["rel"])
    if changed:
        raise EditError(
            "These files were changed after that save, so undoing it would lose work: "
            + ", ".join(changed)
            + f". The backup is in {m['folder']}."
        )
    for f in m["files"]:
        if f.get("created"):
            os.remove(f["path"])  # the file didn't exist before that save
        else:
            os.makedirs(os.path.dirname(f["path"]), exist_ok=True)
            shutil.copy2(os.path.join(m["folder"], "before", f["rel"]), f["path"])
    m["undone"] = datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
    folder = m.pop("folder")
    with open(os.path.join(folder, "changes.json"), "w", encoding="utf-8") as fh:
        json.dump(m, fh, indent=2, ensure_ascii=False)
    pdx.OVERLAY.clear()
    p.reload_states()
    p.reload_map()
    p.reload_terrain()
    p.reload_localisation()
    return {"undone": m["saved"], "files": [f["rel"] for f in m["files"]]}


def describe(p, op):
    """The edit's title in plain words, from the feature that owns it."""
    e = registry.get(op.get("op"))
    return e.describe(p, op) if e else json.dumps(op)
