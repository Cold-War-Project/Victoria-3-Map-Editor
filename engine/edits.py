"""Editing provinces and states, with a safety net.

How it works:
- Edits wait in a list (Workspace.ops) until saved. Each edit is replayed on the files' text in
  memory, and the project reads that text through its immutable VFS snapshot (Project.vfs), so the
  map shows edits before they are saved without global mutable state.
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
import difflib
import hashlib
import json
import os
import shutil

from . import lenses, locations, pdx, registry, settings
from . import textedit as te
from .canal_ops import CanalOps
from .city_layout_ops import CityLayoutOps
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
    """(True, "") if this project may be edited, else (False, why not).

    Built-in non-overridable locks protect Steam Workshop downloads, the Victoria 3 game install,
    and the Map Editor's own folder (always resolved via realpath + commonpath so symlinks are
    caught and sibling folders like 'MyMod copy' are never false-locked).
    """
    if not p.mod:
        return False, "This is the unmodded game. Open a mod to edit it."
    mod_real = os.path.realpath(p.mod)
    mod_norm_slash = mod_real.replace("\\", "/").lower()
    # 1. Built-in Steam Workshop lock (VDF libraries + hardcoded 529340 workshop subpath)
    if "steamapps/workshop/content/529340" in mod_norm_slash or "/steamapps/workshop/" in mod_norm_slash:
        return (
            False,
            "This mod is inside Steam Workshop (read-only). Use Safe Copy to make your own editable copy first.",
        )
    for ws_root in locations.workshop_roots():
        if locations.is_under(mod_real, ws_root):
            return (
                False,
                "This mod is inside a Steam Workshop folder (read-only). Use Safe Copy to make your own editable copy first.",
            )
    # 2. Built-in Victoria 3 game install lock
    game_dir = getattr(p, "game", None)
    if game_dir:
        if locations.is_under(mod_real, game_dir):
            return False, "This folder is inside Victoria 3's game install (read-only)."
        game_parent = os.path.dirname(os.path.realpath(game_dir))
        if os.path.basename(os.path.realpath(game_dir)).lower() == "game" and locations.is_under(
            mod_real, game_parent
        ):
            return False, "This folder is inside Victoria 3's install folder (read-only)."
    # 3. Built-in Map Editor app folder lock
    if locations.is_under(mod_real, settings.HERE):
        return False, "This folder is inside the Map Editor's own install folder (read-only)."
    # 4. User-configured protections in settings.json ("protected")
    names = {
        os.path.basename(os.path.normpath(p.mod)).lower(),
        os.path.basename(os.path.normpath(mod_real)).lower(),
    }
    for rule in locations.protected():
        if rule.get("name") and rule["name"].lower() in names:
            return False, rule.get(
                "why"
            ) or f"{rule['name']} is protected in settings.json, so editing is switched off."
        if rule.get("folder") and locations.is_under(mod_real, rule["folder"]):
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
    CityLayoutOps,
):
    def __init__(self, p):
        self._ro, self._refs, self.created_changes = {}, {}, {}
        self.new_ids = 0
        self._cached_lists = None  # modifier types and technologies, for checking new traits
        self.p = p
        self.ops, self.redo = [], []
        self.orig = {}  # normcase path -> (real path, text, fmt), as on disk
        self._orig_disk_sha1 = {}  # normcase path -> sha1 of raw disk bytes when loaded
        self.files = {}  # normcase path -> edited text
        self.bins = {}  # normcase path -> (path, bytes, or None to delete): binary files (canal models)
        self.notes = []  # what the edits did, in plain words, one list per op
        self.note_list = []
        self.before = None  # checker results before any edit
        self._ckpt_prev = None  # pre-fill_headers checkpoint before the last op (for coalesce/rollback)
        self._ckpt_curr = None  # pre-fill_headers checkpoint after the last op (for incremental apply)
        self._op_dirty_list = []  # per-op list of dirty pixel rects [(x0, y0, x1, y1), ...]
        self._cur_op_dirty = None
        p.workspace = self  # the checker asks it about provinces the border brush cut into pieces
        self._snapshot()

    # ---------- the starting point ----------

    def _snapshot(self):
        p = self.p
        self.base_pstate = dict(p.province_state)
        self.base_powner = dict(p.province_owner)
        self.base_seas = set(p.seas)
        self.base_lakes = set(p.lakes)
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
        self._ckpt_prev = None
        self._ckpt_curr = None
        self.before = lenses.check(p)

    # ---------- files ----------

    def _assert_in_mod(self, path):
        """Ensure path (and every symlinked ancestor) resolves strictly inside the active mod folder."""
        if not self.p.mod:
            raise EditError("No mod folder is open for writing.")
        abs_mod = os.path.abspath(self.p.mod)
        abs_p = os.path.abspath(path)
        rel = locations.safe_relpath(abs_p, abs_mod)
        if not rel or rel == "." or rel.startswith("..") or os.path.isabs(rel):
            raise EditError(f"Refused to write outside the open mod folder: {path}")
        if not locations.is_under(abs_p, abs_mod):
            raise EditError(f"Refused to write through a symlink outside the open mod folder: {path}")
        return abs_p

    def mod_twin(self, path):
        """The mod's path for a file: a game or base-mod file is edited as a same-name copy in the active mod
        (made by mod_file, with a note at the top); the game's and base mods' files are never changed."""
        if self.p.source(path) == "mod":
            return self._assert_in_mod(path)
        for base in list(reversed(getattr(self.p, "base_mods", []))) + [self.p.game]:
            rel = locations.safe_relpath(path, base)
            if rel and not rel.startswith(".."):
                return self.mod_file(rel)
        raise EditError(f"{path} is neither in the mod nor in the game.")

    def _record_disk_sha1(self, path):
        """Record the disk SHA-1 (or None if absent) the first time this Workspace touches a mod file."""
        k = _norm(path)
        if k not in self._orig_disk_sha1:
            if os.path.isfile(path):
                with open(path, "rb") as fh:
                    self._orig_disk_sha1[k] = hashlib.sha1(fh.read()).hexdigest()
            else:
                self._orig_disk_sha1[k] = None

    def text(self, path):
        path = self.mod_twin(path)
        k = _norm(path)
        if k in self.files:
            return self.files[k]
        if k not in self.orig:
            t, fmt = te.load(path)
            self.orig[k] = (path, t, fmt)
            self._record_disk_sha1(path)
        return self.orig[k][1]

    def put(self, path, text):
        path = self.mod_twin(path)
        self.text(path)
        self.files[_norm(path)] = text

    def changed_files(self):
        return [self.orig[k][0] for k, t in self.files.items() if t != self.orig[k][1]]

    def bin_put(self, path, data):
        path = self._assert_in_mod(path)
        self._record_disk_sha1(path)
        self.bins[_norm(path)] = (path, data)

    def bin_drop(self, path):
        path = self._assert_in_mod(path)
        self._record_disk_sha1(path)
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

    # ---------- replaying & checkpoints ----------

    PIXEL_OPS = frozenset({"split_line", "paint", "merge_provinces", "subdivide", "tidy_slivers", "import_provinces"})

    @classmethod
    def _is_pixel_op(cls, op):
        kind = op.get("op")
        if kind in cls.PIXEL_OPS:
            return True
        if kind == "fix":
            return any((it or {}).get("fix") == "pieces" for it in (op.get("fixes") or []))
        return False

    def pixel_sig(self):
        """Deterministic signature of pixel-mutating ops currently applied (unchanged by non-pixel ops)."""
        items = [(i, op) for i, op in enumerate(self.ops) if self._is_pixel_op(op)]
        return hashlib.sha1(json.dumps(items, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    def _capture_ckpt(self):
        """Snapshot mutable workspace state BEFORE fill_headers() so incremental apply matches replay()."""
        bboxes = getattr(self, "_bboxes", None)
        return {
            "files": dict(self.files),
            "bins": dict(self.bins),
            "notes": list(self.notes),
            "pstate": dict(self.pstate),
            "powner": dict(self.powner),
            "locators": {k: dict(v) for k, v in self.locators.items()},
            "region_path": dict(self.region_path),
            "history_path": dict(self.history_path),
            "pops_path": dict(self.pops_path),
            "new_ids": self.new_ids,
            "created_changes": {k: list(v) for k, v in self.created_changes.items()},
            "_new_seas": set(self._new_seas),
            "_painted": set(self._painted),
            "pmap": self.pmap.copy() if self.pmap is not None else None,
            "_colours": set(self._colours) if self._colours is not None else None,
            "_bboxes": {k: list(v) for k, v in bboxes.items()} if bboxes is not None else None,
            "_op_dirty_list": [list(r) for r in getattr(self, "_op_dirty_list", [])],
            "loc": dict(self.p.loc),
            "seas": set(self.p.seas),
            "lakes": set(self.p.lakes),
        }

    def _restore_ckpt(self, ckpt):
        self.files = dict(ckpt["files"])
        self.bins = dict(ckpt["bins"])
        self.notes = list(ckpt["notes"])
        self.pstate = dict(ckpt["pstate"])
        self.powner = dict(ckpt["powner"])
        self.locators = {k: dict(v) for k, v in ckpt["locators"].items()}
        self.region_path = dict(ckpt["region_path"])
        self.history_path = dict(ckpt["history_path"])
        self.pops_path = dict(ckpt["pops_path"])
        self.new_ids = ckpt["new_ids"]
        self.created_changes = {k: list(v) for k, v in ckpt["created_changes"].items()}
        self._new_seas = set(ckpt["_new_seas"])
        self._painted = set(ckpt["_painted"])
        self.pmap = ckpt["pmap"].copy() if ckpt["pmap"] is not None else None
        self._colours = set(ckpt["_colours"]) if ckpt["_colours"] is not None else None
        self._bboxes = {k: list(v) for k, v in ckpt["_bboxes"].items()} if ckpt["_bboxes"] is not None else None
        self._op_dirty_list = [list(r) for r in ckpt.get("_op_dirty_list", [])]
        self._cur_op_dirty = None
        self._ports_cache = None
        self._refs = {}
        self.p.vfs = pdx.VFS()
        self.p.seas = set(ckpt["seas"])
        self.p.lakes = set(ckpt["lakes"])
        self.p.loc.clear()
        self.p.loc.update(ckpt["loc"])

    @staticmethod
    def _can_coalesce(last, op):
        kind = op.get("op")
        if kind not in ("move", "give") or last.get("op") != kind:
            return False
        if kind == "move" and last.get("to") != op.get("to"):
            return False
        if kind == "give" and last.get("country") != op.get("country"):
            return False
        return (
            last.get("pops") == op.get("pops")
            and last.get("pop_share") == op.get("pop_share")
            and last.get("building_share") == op.get("building_share")
        )

    def _run_one_op(self, op):
        self.note_list = []
        self._cur_op_dirty = []
        e = registry.get(op.get("op", ""))
        if not e:
            self._cur_op_dirty = None
            raise EditError(f"Unknown edit: {op.get('op')}")
        try:
            e.apply(self, op)
        finally:
            dirty = self._cur_op_dirty
            self._cur_op_dirty = None
        self._op_dirty_list.append(dirty)
        self.notes.append({"op": op, "what": describe(self.p, op), "notes": self.note_list})

    def apply(self, op, coalesce=False):
        if self._ckpt_curr is None:
            self.replay()
        old_ops = list(self.ops)
        old_redo = list(self.redo)
        old_prev = self._ckpt_prev
        old_curr = self._ckpt_curr
        try:
            self.naming = Naming(self.p.mod)
            if coalesce and self.ops and old_prev is not None and self._can_coalesce(self.ops[-1], op):
                merged = dict(self.ops[-1])
                p_old = [pdx.prov_id(x) for x in (self.ops[-1].get("provinces") or [])]
                p_new = [pdx.prov_id(x) for x in (op.get("provinces") or [])]
                merged["provinces"] = sorted(set(p_old) | set(p_new))
                self._restore_ckpt(old_prev)
                self._run_one_op(merged)
                self.ops[-1] = merged
                self.redo = []
                self._ckpt_curr = self._capture_ckpt()
            else:
                self._restore_ckpt(old_curr)
                self._run_one_op(op)
                self.ops.append(op)
                self.redo = []
                self._ckpt_prev = old_curr
                self._ckpt_curr = self._capture_ckpt()
            self.fill_headers()
            self._refresh(light=op.get("op") in ("city_scale", "city_type_growth"))
        except Exception:
            self.ops = old_ops
            self.redo = old_redo
            self._ckpt_prev = old_prev
            self._ckpt_curr = old_curr
            self._restore_ckpt(old_curr)
            self.fill_headers()
            self._refresh()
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
        old_ops, old_redo = list(self.ops), list(self.redo)
        while len(self.ops) > n:
            self.redo.append(self.ops.pop())
        while len(self.ops) < n:
            self.ops.append(self.redo.pop())
        try:
            self.replay()
        except Exception:
            self.ops, self.redo = old_ops, old_redo
            self.replay()
            raise

    def restore(self, ops, redo):
        """Bring back an edit list kept from an earlier run (ask first)."""
        self.ops, self.redo = list(ops), list(redo)
        try:
            self.replay()
        except Exception as e:
            self.ops, self.redo = [], []
            self.replay()
            raise EditError(
                f"Those edits no longer fit the mod's files ({e}). They are kept in the Unsaved edits folder; throw them away to stop being asked."
            ) from e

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
        self._bboxes = None
        self._op_dirty_list = []
        self._cur_op_dirty = None
        self._ports_cache = None
        self._painted = (
            set()
        )  # provinces the border brush changed (the checker looks for ones cut into pieces)
        self.p.vfs = pdx.VFS()  # read the files as on disk while replaying (VFS is rebuilt at the end)
        self.p.reload_map()  # province edits change the sea and lake lists
        self.naming = Naming(self.p.mod)  # the mod's naming settings may have changed
        self.p.loc.clear()
        self.p.loc.update(self.base_loc)
        self._ckpt_prev = None
        n = len(self.ops)
        for idx, op in enumerate(self.ops):
            if idx == n - 1:
                self._ckpt_prev = self._capture_ckpt()
            self._run_one_op(op)
        self._ckpt_curr = self._capture_ckpt()
        self.fill_headers()
        self._refresh()

    def _refresh(self, light=False):
        text_ov = {}
        for k, t in self.files.items():
            o = self.orig[k]
            text_ov[o[0]] = t
            if len(o) > 3 and not os.path.isfile(o[0]):
                # a new copy of a base-mod or game file: mirror it onto lower layers in VFS until saved
                rel = locations.safe_relpath(o[0], self.p.mod)
                if rel and not rel.startswith(".."):
                    for lower in list(reversed(getattr(self.p, "base_mods", []))) + [self.p.game]:
                        lp = os.path.join(lower, rel)
                        if os.path.isfile(lp):
                            text_ov[lp] = t
        bin_ov = {path: data for path, data in self.bins.values()}
        self.p.vfs = pdx.VFS(text_ov, bin_ov)
        if not light:
            self.p.reload_map()
            if getattr(self, "pmap", None) is not None:
                self.p.map_h, self.p.map_w = int(self.pmap.shape[0]), int(self.pmap.shape[1])
            self.p.reload_states()
            self.p.reload_terrain()

    def note(self, text):
        self.note_list.append(text)

    # ---------- saving ----------

    def touched_summary(self, detailed=False):
        """Return (touched_provinces, touched_states) modified by the current pending edits.
        With detailed=True, returns (touched_provinces, touched_states, direct_provinces, state_only_states)."""
        direct_provs = set()
        states = set()
        # Compare state/owner maps against baseline snapshot
        cur_pstate = getattr(self, "pstate", self.base_pstate)
        cur_powner = getattr(self, "powner", self.base_powner)
        all_p = set(self.base_pstate) | set(cur_pstate) | set(self.base_powner) | set(cur_powner)
        for pid in all_p:
            bs = self.base_pstate.get(pid)
            ns = cur_pstate.get(pid)
            bo = self.base_powner.get(pid)
            no = cur_powner.get(pid)
            if bs != ns or bo != no:
                direct_provs.add(pid)
                if bs:
                    states.add(bs)
                if ns:
                    states.add(ns)
        # Also collect explicit province/state targets from queued ops
        state_only = set()
        for op in self.ops:
            op_has_provs = False
            for k in ("provinces", "from"):
                v = op.get(k)
                if isinstance(v, list):
                    for x in v:
                        if isinstance(x, str) and x.startswith("x"):
                            direct_provs.add(x.lower())
                            op_has_provs = True
            for k in ("province", "target", "inside", "into"):
                v = op.get(k)
                if isinstance(v, str) and v.startswith("x"):
                    direct_provs.add(v.lower())
                    op_has_provs = True
            for k in ("state", "to", "from", "into"):
                v = op.get(k)
                if isinstance(v, str) and v in self.p.states:
                    states.add(v)
                    if not op_has_provs:
                        state_only.add(v)
        for pid in getattr(self, "_painted", set()):
            direct_provs.add(pid)
        if self.pmap_changed():
            import numpy as np

            cur_pm = self.pmap
            base_pm = self._pm_base()
            if cur_pm.shape == base_pm.shape:
                diff = cur_pm != base_pm
                changed_cols = set(np.unique(cur_pm[diff]).tolist()) | set(np.unique(base_pm[diff]).tolist())
            else:
                changed_cols = set(np.unique(cur_pm).tolist())
            for col in changed_cols:
                pid = pdx.cid(int(col))
                st_now = cur_pstate.get(pid)
                st_was = self.base_pstate.get(pid)
                if st_now or st_was or pid in self.p.seas or pid in self.p.lakes:
                    direct_provs.add(pid)
                    if st_now:
                        states.add(st_now)
                    if st_was:
                        states.add(st_was)
        provs = set(direct_provs)
        for sk in states:
            st = self.p.states.get(sk)
            if st:
                provs.update(st.get("provinces") or [])
        if detailed:
            return sorted(provs), sorted(states), sorted(direct_provs), sorted(state_only)
        return sorted(provs), sorted(states)

    def diff_file(self, rel, limit=450, full=False):
        """Return lazy unified diff (or Binary Summary Card) for one changed file relative to p.mod."""
        if not rel or os.path.isabs(rel) or ".." in rel.replace("\\", "/").split("/"):
            raise EditError("Invalid file path.")
        want = rel.replace("\\", "/").lstrip("/")
        # 1. Provinces PNG binary
        if want == "map_data/provinces.png":
            if not self.pmap_changed():
                raise EditError("map_data/provinces.png has no pending changes.")
            png = self.png_bytes(fast=True)
            dirty_rects = [rc for lst in getattr(self, "_op_dirty_list", []) for rc in lst]
            return {
                "binary": True,
                "rel": want,
                "kind": "image",
                "deleted": False,
                "bytes_after": len(png),
                "summary": (
                    f"Province map PNG ({self.p.map_w}×{self.p.map_h}), "
                    f"{len(dirty_rects)} edited region(s), {len(png):,} bytes"
                ),
            }
        # 2. Other binary files (.splnet, .mesh, etc.)
        for path, data in self.changed_bins():
            r = os.path.relpath(path, self.p.mod).replace("\\", "/")
            if r.lower() == want.lower():
                ext = os.path.splitext(r)[1].lower()
                kind = "spline_network" if ext == ".splnet" else "mesh" if ext == ".mesh" else "binary"
                summary = (
                    f"Removed binary file ({r})"
                    if data is None
                    else f"{kind.replace('_', ' ').title()} binary file ({len(data):,} bytes)"
                )
                return {
                    "binary": True,
                    "rel": r,
                    "kind": kind,
                    "deleted": data is None,
                    "bytes_after": 0 if data is None else len(data),
                    "summary": summary,
                }
        # 3. Changed text files
        for path in self.changed_files():
            r = os.path.relpath(path, self.p.mod).replace("\\", "/")
            if r.lower() == want.lower():
                k = _norm(path)
                o = self.orig[k]
                old_text = o[1]
                new_text = self.files[k]
                is_created = len(o) > 3 and o[3] == "created"
                copied_vanilla = bool(is_created and old_text)
                old_lines = old_text.splitlines()
                new_lines = new_text.splitlines()
                diff_lines = list(
                    difflib.unified_diff(
                        old_lines,
                        new_lines,
                        fromfile=("base/" if copied_vanilla else "a/") + r,
                        tofile="b/" + r,
                        n=3,
                        lineterm="",
                    )
                )
                added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
                removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
                total = len(diff_lines)
                cap = total if full else max(1, int(limit or 450))
                truncated = total > cap
                shown = diff_lines[:cap]
                return {
                    "binary": False,
                    "rel": r,
                    "created": bool(is_created),
                    "copied_vanilla": copied_vanilla,
                    "lines_before": len(old_lines),
                    "lines_after": len(new_lines),
                    "added_lines": added,
                    "removed_lines": removed,
                    "total_lines": total,
                    "shown_lines": len(shown),
                    "truncated": truncated,
                    "diff": "\n".join(shown),
                }
        raise EditError(f"No pending changes for {want}.")

    def preview(self):
        after = lenses.check(self.p)
        key = lambda i: (i["severity"], i["state"], i["what"])
        b = {key(i) for i in self.before}
        a = {key(i) for i in after}
        new = [i for i in after if key(i) not in b]
        fixed = [i for i in self.before if key(i) not in a]
        # Surface unresolved script references for states removed/merged by pending edits
        removed_states = []
        for op in self.ops:
            nm = op.get("op")
            if nm == "merge" and op.get("from"):
                removed_states.append(str(op["from"]).upper())
            elif nm == "merge_many":
                for sk in op.get("from") or []:
                    removed_states.append(str(sk).upper())
            elif nm == "remove_state" and op.get("state"):
                removed_states.append(str(op["state"]).upper())
        for sk in dict.fromkeys(removed_states):
            if sk in self.p.states:
                continue
            refs = self.references(sk) if hasattr(self, "references") else []
            if refs:
                more = f" and {len(refs) - 5} more" if len(refs) > 5 else ""
                new.append(
                    {
                        "severity": "warning",
                        "state": sk,
                        "what": f"{sk} was removed, but {len(refs)} script reference(s) still name it: {', '.join(refs[:5])}{more}.",
                        "how": "Update or remove those references (e.g. home_region, country_creation, events) so Victoria 3 does not log missing state region errors.",
                        "provinces": [],
                    }
                )
        files = []
        for path in self.changed_files():
            k = _norm(path)
            o = self.orig[k]
            old = o[1].split("\n")
            new_t = self.files[k].split("\n")
            is_created = len(o) > 3 and o[3] == "created"
            files.append(
                {
                    "path": path,
                    "rel": os.path.relpath(path, self.p.mod).replace("\\", "/"),
                    "lines_before": len(old),
                    "lines_after": len(new_t),
                    "binary": False,
                    "created": bool(is_created),
                    "copied_vanilla": bool(is_created and o[1]),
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
                    "binary": True,
                    "kind": "image",
                }
            )
        for path, data in self.changed_bins():
            rel = os.path.relpath(path, self.p.mod).replace("\\", "/")
            ext = os.path.splitext(rel)[1].lower()
            files.append(
                {
                    "path": path,
                    "rel": rel,
                    "lines_before": None,
                    "lines_after": None,
                    "picture": True,
                    "binary": True,
                    "kind": "spline_network" if ext == ".splnet" else "mesh" if ext == ".mesh" else "binary",
                    "bytes_after": 0 if data is None else len(data),
                    "deleted": data is None,
                }
            )
        touched_provinces, touched_states, direct_provinces, state_only_states = self.touched_summary(detailed=True)
        return {
            "edits": self.notes,
            "files": files,
            "new_problems": new,
            "fixed_problems": fixed,
            "pre_existing_problems": [i for i in after if key(i) in b],
            "touched_provinces": touched_provinces,
            "touched_direct_provinces": direct_provinces,
            "touched_states": touched_states,
            "touched_state_only": state_only_states,
        }

    @staticmethod
    def _atomic_write_bytes(path, data):
        import threading

        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.vic3map.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except Exception:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise

    @staticmethod
    def _write_manifest(folder, manifest):
        import threading

        mpath = os.path.join(folder, "changes.json")
        tmp = f"{mpath}.{os.getpid()}.{threading.get_ident()}.vic3map.tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)
            os.replace(tmp, mpath)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def save(self, force=False):
        files = self.changed_files()
        png = self.png_bytes() if self.pmap_changed() else None
        bins = self.changed_bins()
        if not files and png is None and not bins:
            raise EditError("Nothing to save.")

        # External-edit SHA-1 guard: refuse silent clobber if a file changed, appeared, or disappeared on disk
        if not force:
            conflicts = []
            targets = list(files)
            if png is not None:
                targets.append(os.path.join(self.p.mod, "map_data", "provinces.png"))
            targets.extend(path for path, _ in bins)
            for path in targets:
                k = _norm(path)
                if k not in self._orig_disk_sha1:
                    continue
                expected = self._orig_disk_sha1[k]
                exists = os.path.isfile(path)
                if expected is None:
                    if exists:
                        conflicts.append(os.path.relpath(path, self.p.mod).replace("\\", "/"))
                elif not exists:
                    conflicts.append(os.path.relpath(path, self.p.mod).replace("\\", "/"))
                else:
                    with open(path, "rb") as fh:
                        if hashlib.sha1(fh.read()).hexdigest() != expected:
                            conflicts.append(os.path.relpath(path, self.p.mod).replace("\\", "/"))
            if conflicts:
                raise EditError(
                    "These files were changed on disk outside the editor since you opened this mod: "
                    + ", ".join(dict.fromkeys(conflicts))
                    + ". Reload the mod or confirm Force Save."
                )

        # Sub-second unique backup ID so rapid consecutive saves never collide
        now = datetime.datetime.now()
        stamp = f"{now.strftime('%Y-%m-%d_%H%M%S_%f')}_{os.urandom(2).hex()}"
        folder = os.path.join(settings.BACKUPS, stamp)
        os.makedirs(folder, exist_ok=True)

        # Build the full write plan first (re-verifying mod confinement on every target)
        plan = []  # (path, rel, data_or_None, existed)
        for path in files:
            path = self._assert_in_mod(path)
            k = _norm(path)
            rel = os.path.relpath(path, self.p.mod)
            existed = os.path.isfile(path)
            data = te.dump(self.files[k], self.orig[k][2])
            plan.append((path, rel, data, existed))
        if png is not None:
            path = self._assert_in_mod(os.path.join(self.p.mod, "map_data", "provinces.png"))
            rel = os.path.relpath(path, self.p.mod)
            plan.append((path, rel, png, os.path.isfile(path)))
        for path, data in bins:
            path = self._assert_in_mod(path)
            rel = os.path.relpath(path, self.p.mod)
            existed = os.path.isfile(path)
            if data is None and not existed:
                continue
            plan.append((path, rel, data, existed))

        # Step 1: Copy ALL existing originals into before/ and write status='in_progress' BEFORE mutating mod
        manifest_files = []
        for path, rel, data, existed in plan:
            if existed:
                dst = os.path.join(folder, "before", rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(path, dst)
            entry = {
                "path": path,
                "rel": rel,
                "created": not existed,
                "written_sha1": None if data is None else hashlib.sha1(data).hexdigest(),
            }
            if data is None:
                entry["deleted"] = True
            manifest_files.append(entry)

        manifest = {
            "mod": self.p.mod,
            "saved": stamp,
            "status": "in_progress",
            "edits": self.notes,
            "files": manifest_files,
        }
        self._write_manifest(folder, manifest)

        # Step 2: Stage writes atomically with immediate in-process rollback on any failure (e.g. Windows lock)
        applied = []
        try:
            for path, rel, data, existed in plan:
                if data is None:
                    if existed and os.path.isfile(path):
                        os.remove(path)
                    applied.append((path, rel, existed, True))
                else:
                    self._atomic_write_bytes(path, data)
                    applied.append((path, rel, existed, False))
        except Exception as err:
            # Immediate byte-identical rollback of everything already touched
            for path, rel, existed, _deleted in reversed(applied):
                try:
                    if not existed:
                        if os.path.exists(path):
                            os.remove(path)
                    else:
                        bsrc = os.path.join(folder, "before", rel)
                        if os.path.isfile(bsrc):
                            os.makedirs(os.path.dirname(path), exist_ok=True)
                            shutil.copy2(bsrc, path)
                except OSError:
                    pass
            manifest["status"] = "rolled_back"
            manifest["error"] = str(err)
            try:
                self._write_manifest(folder, manifest)
            except OSError:
                pass
            raise EditError(
                f"Save failed and was rolled back cleanly (no mod files were left half-written): {err}"
            ) from err

        if png is not None:
            self._pm_base_arr = None
            self._base_bboxes = None
            self._bboxes = None
            self.pmap = None

        manifest["status"] = "completed"
        self._write_manifest(folder, manifest)
        self.p.vfs = pdx.VFS()
        self.p.reload_map()
        self.p.reload_states()
        self.p.reload_terrain()
        self.p.reload_localisation()
        self.ops, self.redo, self.files, self.orig, self.notes, self.bins = [], [], {}, {}, [], {}
        self._op_dirty_list = []
        self._cur_op_dirty = None
        self._orig_disk_sha1 = {}
        self._ro, self._refs = {}, {}
        self._snapshot()
        return {"saved": stamp, "files": [m["rel"] for m in manifest["files"]], "backup": folder}


def recover_incomplete_saves(mod=None):
    """Startup recovery: roll back any backup left in status='in_progress' after a mid-save crash/kill."""
    import logging

    recovered = []
    if not os.path.isdir(settings.BACKUPS):
        return recovered
    for name in sorted(os.listdir(settings.BACKUPS), reverse=True):
        folder = os.path.join(settings.BACKUPS, name)
        mpath = os.path.join(folder, "changes.json")
        try:
            with open(mpath, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        if m.get("status") != "in_progress":
            continue
        if mod and _norm(m.get("mod", "")) != _norm(mod):
            continue
        failed = []
        for entry in reversed(m.get("files") or []):
            path = entry.get("path")
            rel = entry.get("rel")
            if not path:
                continue
            tmp = path + ".vic3map.tmp"
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if entry.get("created"):
                if os.path.exists(path):
                    try:
                        os.remove(path)
                    except OSError as exc:
                        logging.error("Could not remove partial file during recovery (%s): %s", path, exc)
                        failed.append(rel or path)
            elif rel:
                bsrc = os.path.join(folder, "before", rel)
                if os.path.isfile(bsrc):
                    try:
                        with open(bsrc, "rb") as fh:
                            Workspace._atomic_write_bytes(path, fh.read())
                    except OSError as exc:
                        logging.error("Could not restore file during recovery (%s): %s", path, exc)
                        failed.append(rel)
        m["status"] = "recovery_partial" if failed else "recovered"
        if failed:
            m["failed_files"] = failed
        m["recovered_at"] = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        try:
            Workspace._write_manifest(folder, m)
        except OSError as exc:
            logging.error("Could not update recovery manifest (%s): %s", mpath, exc)
        recovered.append(m.get("saved") or name)
    return recovered


def saves(mod=None):
    """Completed, non-undone saved edits, newest first (LIFO order)."""
    out = []
    if not os.path.isdir(settings.BACKUPS):
        return out
    for name in sorted(os.listdir(settings.BACKUPS), reverse=True):
        mpath = os.path.join(settings.BACKUPS, name, "changes.json")
        try:
            with open(mpath, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        status = m.get("status", "completed")
        if status != "completed":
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
    # Capture current bytes before mutating so a mid-undo failure rolls back cleanly
    pre_undo = []
    for f in m["files"]:
        fp = f["path"]
        if not locations.is_under(fp, p.mod):
            raise EditError(f"Backup entry escapes the open mod folder: {f['rel']}")
        cur_bytes = None
        if os.path.isfile(fp):
            with open(fp, "rb") as fh:
                cur_bytes = fh.read()
        pre_undo.append((f, cur_bytes))

    done = []
    try:
        for f, cur_bytes in pre_undo:
            fp = f["path"]
            if f.get("created"):
                if os.path.isfile(fp):
                    os.remove(fp)
            else:
                bsrc = os.path.join(m["folder"], "before", f["rel"])
                with open(bsrc, "rb") as fh:
                    Workspace._atomic_write_bytes(fp, fh.read())
            done.append((f, cur_bytes))
    except OSError as err:
        for f, cur_bytes in reversed(done):
            try:
                if cur_bytes is None:
                    if os.path.exists(f["path"]):
                        os.remove(f["path"])
                else:
                    Workspace._atomic_write_bytes(f["path"], cur_bytes)
            except OSError:
                pass
        raise EditError(f"Undo save failed and was rolled back cleanly: {err}") from err
    m["undone"] = datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
    folder = m.pop("folder")
    Workspace._write_manifest(folder, m)
    p.vfs = pdx.VFS()
    p.reload_map()
    p.reload_states()
    p.reload_terrain()
    p.reload_localisation()
    return {"undone": m["saved"], "files": [f["rel"] for f in m["files"]]}


def describe(p, op):
    """The edit's title in plain words, from the feature that owns it."""
    e = registry.get(op.get("op"))
    return e.describe(p, op) if e else json.dumps(op)
