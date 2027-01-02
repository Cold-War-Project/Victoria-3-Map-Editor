"""The editor's own routes: its pages, the map data, read-only lookups, the edit list and settings.
Routes for one feature's edit box live in that feature's module (its ROUTES list); see webapp.py for the
wrapper every route goes through.
"""

import base64
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from urllib.parse import unquote

from . import diff, edits, info, land, lenses, locations, naming, naval, settings, terrain, test_card
from .crossings import adjacencies
from .errors import EditError
from .project import Project, list_mods, read_metadata
from .webapp import route, state

WEB = settings.WEB


def file_reply(path, ctype):
    try:
        with open(path, "rb") as f:
            return 200, f.read(), ctype
    except (OSError, TypeError):
        return 404, {"error": "not found"}


def open_project(path, base_mods=None):
    with state["rwlock"].write_lock():
        state["ws"] = None
        state["diff"] = None
        state["naval"] = None
        state["land"] = None
        state["session_provinces"] = None
        state["pmap_patches"] = {}
        state["pmap_png"] = None
        state["project"] = Project(path, state["game"], base_mods=base_mods or None)
    settings.put("last_mod", path)
    recents = [p for p in (settings.get("recents") or []) if os.path.normcase(p) != os.path.normcase(path)]
    recents.insert(0, path)
    settings.put("recents", recents[:8])
    return state["project"]


def ui_settings():
    return dict(
        {"tips": True, "start_screen": True, "theme": "system", "inspector_width": 344, "data_split": 36},
        **settings.load().get("ui", {}),
    )


def _valid_game_dir(path):
    return bool(path and os.path.isfile(os.path.join(path, "map_data", "provinces.png")))


def _mod_badge(path):
    """Classify a mod folder for the Landing Screen & Top Bar without creating a full Project."""
    fake = type("_P", (), {"mod": path, "game": state.get("game") or locations.find_game()})()
    ok, why = edits.editable(fake)
    low = os.path.realpath(path).replace("\\", "/").lower() if os.path.isdir(path) else ""
    if not ok:
        if "workshop" in why.lower() or "/steamapps/workshop/" in low:
            return "workshop", why, False
        return "protected", why, False
    return "editable", "", True


# ---------- data helpers ----------


_SESSION_PROVS_LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()


def _is_git_repo(path):
    """True for standard .git directories as well as Git worktrees/submodules where .git is a file."""
    return bool(path and os.path.exists(os.path.join(path, ".git")))


def province_list(p):
    """Session-stable append-only province list: starts sorted for each opened Project, then appends
    newly created province IDs to the end so existing browser pixel indices never shift mid-session."""
    current = set(p.province_state) | set(p.terrain) | p.seas | p.lakes
    with _SESSION_PROVS_LOCK:
        cached = state.get("session_provinces")
        if cached is not None and cached[0] is p:
            order, seen = cached[1], cached[2]
            extras = sorted(current - seen)
            if extras:
                order.extend(extras)
                seen.update(extras)
            return list(order)
        order = sorted(current)
        state["session_provinces"] = (p, order, set(order))
        return list(order)


def _merge_dirty_rects(rects, max_w, max_h):
    """Normalize and merge overlapping or adjacent [x0, y0, x1, y1] dirty rectangles."""
    clean = []
    for x0, y0, x1, y1 in rects:
        x0 = max(0, min(max_w, int(x0)))
        y0 = max(0, min(max_h, int(y0)))
        x1 = max(0, min(max_w, int(x1)))
        y1 = max(0, min(max_h, int(y1)))
        if x1 > x0 and y1 > y0:
            clean.append([x0, y0, x1, y1])
    if len(clean) <= 1:
        return [tuple(r) for r in clean]
    merged = True
    while merged:
        merged = False
        out = []
        for r in clean:
            hit = False
            for o in out:
                if r[0] <= o[2] + 4 and r[2] + 4 >= o[0] and r[1] <= o[3] + 4 and r[3] + 4 >= o[1]:
                    o[0] = min(o[0], r[0])
                    o[1] = min(o[1], r[1])
                    o[2] = max(o[2], r[2])
                    o[3] = max(o[3], r[3])
                    hit = True
                    merged = True
                    break
            if not hit:
                out.append(r)
        clean = out
    return [tuple(r) for r in clean]


def get_diff(against):
    """The comparison of the open mod with vanilla (against = "") or another mod folder. Cached."""
    p = state["project"]
    key = (p.mod, against or "")
    with _CACHE_LOCK:
        cached = state.get("diff")
        if cached and cached[0] == key and cached[1] is p and cached[2] is p.vfs:
            return cached[3]
    base = Project(against or None, state["game"])
    d = diff.Diff(p, base)
    with _CACHE_LOCK:
        state["diff"] = (key, p, p.vfs, d)
    return d


def unsaved_path(p):
    """One file per mod folder, in the Map editor's folder (never inside the mod)."""
    name = re.sub(r"[^\w\- ]+", "_", os.path.basename(os.path.normpath(p.mod or "mod")))
    h = hashlib.sha1(os.path.normcase(os.path.abspath(p.mod or "")).encode("utf-8")).hexdigest()[:8]
    return os.path.join(settings.UNSAVED, f"{name} {h}.json")


def keep_unsaved(p, ws):
    """Write the edit list after every change, so a restart can bring it back; remove it when empty."""
    path = unsaved_path(p)
    if ws and (ws.ops or ws.redo):
        os.makedirs(settings.UNSAVED, exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(
                {"mod": p.mod, "kept": time.strftime("%Y-%m-%d %H:%M"), "ops": ws.ops, "redo": ws.redo}, f
            )
        os.replace(path + ".tmp", path)
    elif os.path.isfile(path):
        os.remove(path)


def read_unsaved(p):
    try:
        with open(unsaved_path(p), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def edit_status(p):
    ok, why = edits.editable(p)
    ws = state.get("ws") if ok else None
    if ws and ws.p is not p:
        ws = None
    last = edits.saves(p.mod)[:1]
    kept = None
    if ok and not (ws and (ws.ops or ws.redo)):
        k = read_unsaved(p)
        if k and (k.get("ops") or k.get("redo")):

            def what(op):
                try:
                    return edits.describe(p, op)
                except Exception:
                    return op.get("op", "?")

            kept = {
                "kept": k.get("kept", ""),
                "edits": [what(o) for o in k.get("ops", [])],
                "redo": len(k.get("redo", [])),
            }
    return {
        "editable": ok,
        "why": why,
        "kept": kept,
        "edits": ws.notes if ws else [],
        "redo_list": [edits.describe(p, o) for o in reversed(ws.redo)] if ws else [],
        "can_undo": bool(ws and ws.ops),
        "can_redo": bool(ws and ws.redo),
        "files": (len(ws.changed_files()) + (1 if ws.pmap_changed() else 0) + len(ws.changed_bins()))
        if ws
        else 0,
        "last_save": {
            "saved": last[0]["saved"],
            "files": [f["rel"] for f in last[0]["files"]],
            "edits": [e["what"] for e in last[0].get("edits", [])],
        }
        if last
        else None,
    }


def forget_cached():
    """After an edit: forget cached results that depend on the states."""
    state["naval"] = None
    state["land"] = None
    state["diff"] = None


def map_data(p):
    """Everything the browser needs to draw map modes, in compact lists."""
    provinces = province_list(p)
    state_keys = sorted(p.states)
    s_index = {k: i for i, k in enumerate(state_keys)}
    tags = sorted(p.countries)
    c_index = {t: i for i, t in enumerate(tags)}
    unknown_tags = sorted({t for t in p.province_owner.values() if t not in c_index})
    for t in unknown_tags:
        c_index[t] = len(tags)
        tags.append(t)
    country_state_counts = {}
    for _sk, owners in p.state_owners.items():
        for ot in owners:
            country_state_counts[ot] = country_state_counts.get(ot, 0) + 1
    return {
        "name": p.name,
        "mod": p.mod,
        "is_git": _is_git_repo(p.mod),
        "base_mods": list(getattr(p, "base_mods", [])),
        "map_w": p.map_w,
        "map_h": p.map_h,
        "load_seconds": p.load_seconds,
        "pmap_rev": state.get("pmap_mutation_rev", 0),
        "problems": p.problems,
        "provinces": provinces,
        "pstate": [s_index.get(p.province_state.get(x), -1) for x in provinces],
        "powner": [c_index.get(p.province_owner.get(x), -1) for x in provinces],
        "ptype": [1 if x in p.seas else 2 if x in p.lakes else 0 for x in provinces],
        "states": [
            {
                "key": k,
                "name": p.state_name(k),
                "city": p.loc.get(f"HUB_NAME_{k}_city", ""),
                "port": bool(p.states[k].get("locators", {}).get("port") or p.states[k].get("naval_exit_id")),
                "pop": p.state_pops.get(k, {}).get("total", 0),
                "sea": p.states[k]["is_sea"],
                "provinces": len(p.states[k]["provinces"]),
                "arable": p.states[k].get("arable_land") or 0,
                "owners": [
                    {"tag": ot, "provs": od.get("provinces", 0)}
                    for ot, od in sorted((p.state_owners.get(k) or {}).items())
                ],
                "traits": len(p.states[k].get("traits") or []),
            }
            for k in state_keys
        ],
        "countries": [
            {
                "tag": t,
                "name": p.country_name(t),
                "color": p.countries[t]["color"] if t in p.countries else [255, 0, 255],
                "defined": t in p.countries,
                "capital": p.countries[t].get("capital") if t in p.countries else None,
                "states": country_state_counts.get(t, 0),
                "cultures": p.countries[t]["cultures"] if t in p.countries else [],
            }
            for t in tags
        ],
    }


_OLD_NAME_FILES = {
    "hub_script": "map_editor_hub_names.txt",
    "hub_on_actions": "map_editor_hub_names_on_actions.txt",
    "hub_names": "map_editor_hub_names_l_english.yml",
    "state_names": "map_editor_states_l_english.yml",
}


def naming_info(p):
    """The mod's naming settings for the Mod settings window."""
    n = naming.Naming(p.mod)
    old = []
    # files the editor made under other names (settings changed since): they aren't moved
    for f, stem in _OLD_NAME_FILES.items():
        here = os.path.normcase(n.file(f))
        for dirpath, _, files in os.walk(os.path.join(p.mod, n.file(f).split(os.sep)[0])):
            for x in files:
                rel = os.path.relpath(os.path.join(dirpath, x), p.mod)
                if x.endswith(stem) and os.path.normcase(rel) != here:
                    old.append(rel.replace(os.sep, "/"))
    return {
        "values": naming.flatten(n.values),
        "defaults": naming.flatten(naming.DEFAULTS),
        "mod": naming.mod_values(p.mod),
        "local": naming.local_values(p.mod),
        "sources": n.sources,
        "labels": {k: {"label": a, "help": b} for k, (a, b) in naming.LABELS.items()},
        "order": list(naming.LABELS),
        "mod_file": os.path.join(p.mod, naming.MOD_FILE),
        "mod_file_exists": os.path.isfile(os.path.join(p.mod, naming.MOD_FILE)),
        "can_save_mod": edits.editable(p)[0],
        "why_not": edits.editable(p)[1],
        "files_now": {f: n.file(f).replace(os.sep, "/") for f in n.values["files"]},
        "key_now": n.key("hub_effect"),
        "old_files": sorted(set(old)),
    }


# ---------- pages and the start screen (no mod needed) ----------


@route("/api/ping", project=False)
def ping(r):
    state["last_ping"] = time.time()
    return {"ok": True}


@route("/api/bye", method="POST", project=False)
def bye_post(r):  # sent by the browser as the tab closes (a beacon, so not JSON)
    state["bye"] = time.time()
    return {"ok": True}


@route("/", project=False)
@route("/index.html", project=False)
def page(r):
    return file_reply(os.path.join(WEB, "viewer.html"), "text/html; charset=utf-8")


@route("/guide.html", project=False)
def guide(r):
    return file_reply(os.path.join(WEB, "guide.html"), "text/html; charset=utf-8")


MANUAL_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".webp": "image/webp",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}


def _safe_static_path(root_dir, rel_parts):
    """Resolve URL path segments strictly inside root_dir; reject traversal, backslashes, or drive letters."""
    if not rel_parts:
        return None
    clean = []
    for raw in rel_parts:
        seg = unquote(raw)
        if not seg or seg in (".", "..") or "\\" in seg or "/" in seg or ":" in seg:
            return None
        clean.append(seg)
    top = os.path.realpath(root_dir)
    path = os.path.realpath(os.path.join(top, *clean))
    if not locations.is_under(path, top) or not os.path.isfile(path):
        return None
    return path


@route("/manual", project=False)
@route("/manual/", prefix=True, project=False)
def manual_static(r):
    """Serve the standalone illustrated manual from manual/ (read-only, strictly confined to settings.MANUAL)."""
    if r.path == "/manual":
        return 302, b"", "text/plain; charset=utf-8", {"Location": "/manual/"}
    rel = r.path[len("/manual/") :]
    parts = [p for p in rel.split("/") if p] if rel else ["index.html"]
    path = _safe_static_path(settings.MANUAL, parts)
    ctype = MANUAL_TYPES.get(os.path.splitext(path)[1].lower()) if path else None
    if not path or not ctype:
        return 404, {"error": "not found"}
    return file_reply(path, ctype)


STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}


@route("/js/", prefix=True, project=False)
@route("/css/", prefix=True, project=False)
@route("/img/", prefix=True, project=False)
def static(r):
    """The page's own scripts, styles and pictures, from web/js, web/css and web/img (nothing outside them)."""
    parts = [p for p in r.path.strip("/").split("/") if p]
    if len(parts) < 2 or parts[0] not in ("js", "css", "img"):
        return 404, {"error": "not found"}
    top = os.path.join(WEB, parts[0])
    path = _safe_static_path(top, parts[1:])
    ctype = STATIC_TYPES.get(os.path.splitext(path)[1].lower()) if path else None
    if not path or not ctype:
        return 404, {"error": "not found"}
    return file_reply(path, ctype)


@route("/api/ui", project=False)
def ui(r):
    return ui_settings()


@route("/api/ui", method="POST", project=False)
def ui_post(r):
    # start screen, help tips, theme and split sizes, remembered on this computer
    out = ui_settings()
    for k in ("tips", "start_screen"):
        if k in r.body:
            out[k] = bool(r.body[k])
    if r.body.get("theme") in ("light", "dark", "system"):
        out["theme"] = r.body["theme"]
    if "inspector_width" in r.body:
        try:
            out["inspector_width"] = max(280, min(640, int(r.body["inspector_width"])))
        except (TypeError, ValueError):
            pass
    if "data_split" in r.body:
        try:
            out["data_split"] = max(18, min(65, int(r.body["data_split"])))
        except (TypeError, ValueError):
            pass
    settings.put("ui", out)
    return out


@route("/api/app/setup", project=False)
def app_setup_get(r):
    game = state.get("game") or locations.find_game() or ""
    game_valid = _valid_game_dir(game)
    spl_ok = True
    if r.p is not None:
        spl_ok = bool(getattr(r.p, "spline_write_supported", True))
    return {
        "game": game,
        "game_valid": game_valid,
        "mod_folder": locations.mod_folder(),
        "protected": locations.protected(),
        "workshop_roots": locations.workshop_roots(),
        "recents": [p for p in (settings.get("recents") or []) if os.path.isdir(p)][:8],
        "spline_write_supported": spl_ok,
        "theme": ui_settings().get("theme", "system"),
    }


@route("/api/app/setup", method="POST", project=False)
def app_setup_post(r):
    body = r.body or {}
    if "game" in body:
        g = str(body.get("game") or "").strip().strip('"')
        if g:
            if not _valid_game_dir(g):
                return 400, {
                    "error": (
                        "That folder does not look like Victoria 3's 'game' folder "
                        "(missing map_data/provinces.png)."
                    )
                }
            settings.put("game", g)
            state["game"] = g
        else:
            settings.put("game", "")
            state["game"] = locations.find_game()
    if "mod_folder" in body:
        mf = str(body.get("mod_folder") or "").strip().strip('"')
        if mf and not os.path.isdir(mf):
            return 400, {"error": f"Mod folder not found: {mf}"}
        settings.put("mod_folder", mf)
    if "protected" in body and isinstance(body["protected"], list):
        clean = []
        for item in body["protected"]:
            if isinstance(item, dict) and (item.get("name") or item.get("folder")):
                entry = {}
                if item.get("name"):
                    entry["name"] = str(item["name"]).strip()
                if item.get("folder"):
                    entry["folder"] = str(item["folder"]).strip()
                if item.get("why"):
                    entry["why"] = str(item["why"]).strip()
                clean.append(entry)
        settings.put("protected", clean)
    return app_setup_get(r)


@route("/api/app/stop", method="POST", project=False)
def app_stop(r):
    state["bye"] = time.time()
    httpd = state.get("httpd")
    if httpd is not None:
        threading.Timer(0.15, httpd.shutdown).start()
    return {"ok": True}


@route("/api/diagnostics", project=False)
def diagnostics_route(r):
    from .canal_ops import blender_status

    home = os.path.expanduser("~")

    def _redact(text):
        if not text:
            return ""
        s = str(text)
        if home and len(home) > 3:
            s = s.replace(home, "<HOME>").replace(home.replace("\\", "/"), "<HOME>")
        return s

    lines = [
        "Victoria 3 Map Editor Diagnostics",
        f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python: {sys.version.split()[0]}",
        f"Game valid: {_valid_game_dir(state.get('game') or locations.find_game() or '')}",
    ]
    if r.p is not None:
        lines.append(
            f"Active mod: {r.p.name} ({r.p.map_w}x{r.p.map_h}, "
            f"{len(r.p.states)} states, {len(getattr(r.p, 'base_mods', []))} base mod(s))"
        )
    bs = blender_status()
    lines.append(f"Blender: {'ready' if bs.get('ready') else 'not configured'} (script: {bs.get('script_exists')})")
    log_path = os.path.join(settings.LOGS, "editor.log")
    if os.path.isfile(log_path):
        try:
            with open(log_path, encoding="utf-8", errors="replace") as f:
                tail = f.read().splitlines()[-30:]
            if tail:
                lines.append("\nRecent log:")
                lines.extend(_redact(ln) for ln in tail)
        except OSError:
            pass
    return {"text": "\n".join(lines)}


@route("/api/mods", project=False)
def mods(r):
    raw = list_mods()
    out = []
    for m in raw:
        status_kind, why, is_ed = _mod_badge(m["path"])
        out.append(
            dict(
                m,
                status=status_kind,
                editable=is_ed,
                why=why,
                is_git=_is_git_repo(m["path"]),
                is_submod=bool(m.get("relationships")),
            )
        )
    recents = []
    for rp in settings.get("recents") or []:
        if os.path.isdir(rp) and read_metadata(rp) is not None:
            meta = read_metadata(rp) or {}
            status_kind, why, is_ed = _mod_badge(rp)
            recents.append(
                {
                    "path": rp,
                    "folder": os.path.basename(os.path.normpath(rp)),
                    "name": meta.get("name") or os.path.basename(os.path.normpath(rp)),
                    "status": status_kind,
                    "editable": is_ed,
                    "why": why,
                    "is_git": _is_git_repo(rp),
                }
            )
    game = state.get("game") or locations.find_game() or ""
    return {
        "mods": out,
        "recents": recents[:8],
        "mod_folder": locations.mod_folder(),
        "current": r.p.mod if r.p else None,
        "game_valid": _valid_game_dir(game),
    }


_SAFE_COPY_JOBS = {}
_SAFE_COPY_LOCK = threading.Lock()


def start_safe_copy(source, name, dest_parent=None, folder_name=None):
    """Start an async Safe Copy of a mod folder: excludes .git/, updates metadata.json name & assigns a fresh unique id."""
    src = os.path.abspath(source or "")
    meta = read_metadata(src) if os.path.isdir(src) else None
    if meta is None:
        raise EditError("Source folder is not a Victoria 3 mod (missing .metadata/metadata.json).")
    new_name = (name or "").strip()
    if not new_name:
        raise EditError("Give the new copy a name.")
    parent = os.path.abspath(dest_parent or locations.mod_folder())
    if folder_name is not None:
        raw_folder = str(folder_name).strip()
        if (
            not raw_folder
            or os.path.isabs(raw_folder)
            or "/" in raw_folder
            or "\\" in raw_folder
            or ".." in raw_folder
            or re.search(r'[:*?"<>|]', raw_folder)
        ):
            raise EditError("Invalid destination folder name (must be a single folder name, not a path).")
        safe_folder = raw_folder.strip(" .")
    else:
        safe_folder = re.sub(r'[/\\:*?"<>|]+', "_", new_name).strip(" .")
    if not safe_folder or safe_folder in (".", ".."):
        raise EditError("Invalid destination folder name.")
    dst = os.path.abspath(os.path.join(parent, safe_folder))
    if not locations.is_under(dst, parent) or os.path.dirname(os.path.realpath(dst)) != os.path.realpath(parent):
        raise EditError("Destination folder escapes the target directory.")
    # Refuse writing copies into protected folders (app folder, game install + parent, Steam Workshop, user protected, or inside src)
    game_dir = state.get("game") or locations.find_game()
    if locations.is_under(dst, src):
        raise EditError("Cannot copy a mod inside its own source folder.")
    if locations.is_under(dst, settings.HERE):
        raise EditError("Cannot copy a mod inside the Map Editor's own folder.")
    if game_dir:
        game_parent = os.path.dirname(os.path.abspath(game_dir))
        if locations.is_under(dst, game_dir) or (
            os.path.basename(os.path.normpath(game_dir)).lower() == "game"
            and locations.is_under(dst, game_parent)
        ):
            raise EditError("Cannot copy a mod inside Victoria 3's game install folder.")
    dst_slash = os.path.realpath(dst).replace("\\", "/").lower()
    if "/steamapps/workshop/" in dst_slash or any(
        locations.is_under(dst, w) for w in locations.workshop_roots()
    ):
        raise EditError("Cannot copy a mod inside Steam Workshop.")
    for rule in locations.protected():
        if rule.get("folder") and locations.is_under(dst, rule["folder"]):
            raise EditError(rule.get("why") or "Cannot copy a mod into a protected folder.")
        if rule.get("name") and os.path.normcase(safe_folder) == os.path.normcase(rule["name"]):
            raise EditError(rule.get("why") or "Cannot create a copy with a protected mod folder name.")
    if os.path.exists(dst):
        raise EditError(f"A folder named {safe_folder!r} already exists in {parent}.")

    job_id = uuid.uuid4().hex[:12]
    job = {
        "job_id": job_id,
        "status": "running",
        "source": src,
        "dest": dst,
        "name": new_name,
        "files_done": 0,
        "files_total": 0,
        "bytes_done": 0,
        "cancel": False,
        "error": None,
    }
    with _SAFE_COPY_LOCK:
        _SAFE_COPY_JOBS[job_id] = job

    def _run():
        try:
            all_files = []
            for root, dirs, files in os.walk(src, followlinks=False):
                dirs[:] = [
                    d
                    for d in dirs
                    if d != ".git"
                    and not os.path.islink(os.path.join(root, d))
                ]
                for fn in files:
                    if fn == ".git":
                        continue
                    fp = os.path.join(root, fn)
                    if os.path.islink(fp) and not locations.is_under(fp, src):
                        continue
                    all_files.append(fp)
            with _SAFE_COPY_LOCK:
                job["files_total"] = len(all_files)
            os.makedirs(dst, exist_ok=True)
            for fpath in all_files:
                with _SAFE_COPY_LOCK:
                    if job["cancel"]:
                        cancelled = True
                    else:
                        cancelled = False
                if cancelled:
                    shutil.rmtree(dst, ignore_errors=True)
                    with _SAFE_COPY_LOCK:
                        job["status"] = "cancelled"
                    return
                rel = os.path.relpath(fpath, src)
                out_path = os.path.join(dst, rel)
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                shutil.copy2(fpath, out_path)
                try:
                    sz = os.path.getsize(fpath)
                except OSError:
                    sz = 0
                with _SAFE_COPY_LOCK:
                    job["files_done"] += 1
                    job["bytes_done"] += sz
            new_meta = dict(meta)
            new_meta["name"] = new_name
            new_meta["id"] = f"vic3map.copy.{uuid.uuid4().hex[:12]}"
            mpath = os.path.join(dst, ".metadata", "metadata.json")
            os.makedirs(os.path.dirname(mpath), exist_ok=True)
            with open(mpath, "w", encoding="utf-8", newline="\n") as mf:
                json.dump(new_meta, mf, indent=2, ensure_ascii=False)
                mf.write("\n")
            with _SAFE_COPY_LOCK:
                job["status"] = "done"
        except Exception as exc:
            shutil.rmtree(dst, ignore_errors=True)
            with _SAFE_COPY_LOCK:
                job["status"] = "error"
                job["error"] = str(exc)

    threading.Thread(target=_run, daemon=True).start()
    return {"job_id": job_id, "status": "running", "dest": dst}


def safe_copy_status(job_id):
    with _SAFE_COPY_LOCK:
        job = _SAFE_COPY_JOBS.get(job_id)
        if not job:
            return None
        return {k: v for k, v in job.items() if k != "cancel"}


@route("/api/mods/safe_copy", method="POST", project=False)
def mods_safe_copy(r):
    return start_safe_copy(
        r.body.get("source"),
        r.body.get("name"),
        r.body.get("dest_folder"),
        r.body.get("folder_name"),
    )


@route("/api/mods/safe_copy/status", project=False)
def mods_safe_copy_status(r):
    st = safe_copy_status(r.q.get("job_id", ""))
    if st is None:
        return 404, {"error": "Copy job not found."}
    return st


@route("/api/mods/safe_copy/cancel", method="POST", project=False)
def mods_safe_copy_cancel(r):
    jid = r.body.get("job_id", "")
    with _SAFE_COPY_LOCK:
        job = _SAFE_COPY_JOBS.get(jid)
        if not job:
            return 404, {"error": "Copy job not found."}
        job["cancel"] = True
    return {"ok": True}


@route("/api/backups")
def backups_list(r):
    """Completed backups for the open mod, newest first (LIFO rollback order)."""
    items = []
    for m in edits.saves(r.p.mod):
        items.append(
            {
                "saved": m.get("saved"),
                "edits": len(m.get("edits") or []),
                "edit_notes": [e.get("what") for e in (m.get("edits") or []) if isinstance(e, dict)],
                "files": [f.get("rel") for f in m.get("files") or []],
                "folder": m.get("folder"),
            }
        )
    return {"backups": items, "backup_dir": settings.BACKUPS}


@route("/api/backups/open_folder", method="POST")
def backups_open_folder(r):
    os.makedirs(settings.BACKUPS, exist_ok=True)
    opened = False
    if os.environ.get("VIC3MAP_NO_OS_OPEN") != "1":
        try:
            if sys.platform == "win32":
                os.startfile(settings.BACKUPS)
                opened = True
            elif sys.platform == "darwin":
                subprocess.Popen(["open", settings.BACKUPS])
                opened = True
            else:
                subprocess.Popen(["xdg-open", settings.BACKUPS])
                opened = True
        except OSError:
            opened = False
    return {"path": settings.BACKUPS, "opened": opened}


@route("/api/open", method="POST", project=False)
def open_mod(r):
    path = r.body.get("path", "")
    base_mods = r.body.get("base_mods") or []
    if not isinstance(base_mods, list):
        return 400, {"error": "base_mods must be a list of mod folder paths."}
    if not os.path.isdir(path):
        return 400, {"error": f"Folder not found: {path}"}
    if read_metadata(path) is None:
        return 400, {
            "error": f"That folder isn't a Victoria 3 mod (it has no .metadata/metadata.json): {path}"
        }
    clean_bases = []
    for bp in base_mods:
        bp = str(bp or "").strip()
        if not bp:
            continue
        if not os.path.isdir(bp) or read_metadata(bp) is None:
            return 400, {"error": f"Base mod folder is not a valid Victoria 3 mod: {bp}"}
        clean_bases.append(bp)
    try:
        p = open_project(path, base_mods=clean_bases)
    except Exception as e:  # show any loading error in the browser
        return 500, {"error": f"Couldn't load the mod: {e}"}
    return {"name": p.name, "base_mods": clean_bases}


@route("/api/blender")
def blender(r):
    exe = settings.load().get("blender") or ""
    return {"blender": exe, "found": bool(exe) and os.path.isfile(exe)}


@route("/api/blender", method="POST", project=False)
def blender_post(r):
    exe = (r.body.get("blender") or "").strip().strip('"')
    if exe:
        base = os.path.basename(exe).lower()
        ok_name = base == "blender.exe" if sys.platform == "win32" else base in ("blender", "blender.exe")
        if not (os.path.isfile(exe) and ok_name):
            return 400, {"error": "That does not look like a Blender executable on this computer."}
    settings.put("blender", exe)
    return {"blender": exe, "found": bool(exe)}


@route("/api/land/calibrate", method="POST", project=False)
def land_calibrate(r):
    # the in-game timing: route cost per day (null clears it)
    cal = r.body.get("calibration")
    settings.put("land_calibration", cal)
    return {"calibration": cal}


@route("/api/naval/calibrate", method="POST", project=False)
def naval_calibrate(r):
    # the in-game timing: days per unit of route cost at speed 1 (null clears it)
    cal = r.body.get("calibration")
    settings.put("naval_calibration", cal)
    return {"calibration": cal}


# ---------- the map and read-only lookups ----------


@route("/api/data")
def data(r):
    return map_data(r.p)


@route("/map/provinces.png", lock=True)
def provinces_png(r):
    ws = state.get("ws")
    if ws and ws.p is r.p and ws.pmap_changed():
        # province edits not saved yet: send the edited picture (cached per revision)
        rev = state.get("pmap_mutation_rev", 0)
        with _CACHE_LOCK:
            cached = state.get("pmap_png")
            if not cached or cached[0] != rev:
                data = ws.png_bytes(fast=True)
                state["pmap_png"] = (rev, data)
            else:
                data = cached[1]
        return 200, data, "image/png"
    return file_reply(r.p.file("map_data/provinces.png"), "image/png")


@route("/map/terrain.png", lock=True)
def terrain_png(r):
    return 200, terrain.relief_png(r.p), "image/png"


@route("/map/hillshade.png", lock=True)
def hillshade_png(r):
    return 200, terrain.hillshade_png(r.p), "image/png"


@route("/map/shoreline.png", lock=True)
def shoreline_png(r):
    return 200, terrain.shoreline_png(r.p), "image/png"


@route("/map/height4.bin", lock=True)
def height_bin(r):
    return 200, terrain.height_bin(r.p), "application/octet-stream"


@route("/api/towns")
def towns(r):
    return {"towns": terrain.towns(r.p)}


@route("/api/land", lock=True)
def land_route(r):
    with _CACHE_LOCK:
        cached = state.get("land")
    if not cached:
        data = land.land_data(r.p, adjacencies(r.p))
        with _CACHE_LOCK:
            state["land"] = data
            cached = data
    return dict(cached, calibration=settings.load().get("land_calibration"))


@route("/api/info")
def info_route(r):
    fn = {"state": info.state_info, "province": info.province_info, "country": info.country_info}.get(
        r.q.get("kind")
    )
    res = fn(r.p, r.q.get("key", "")) if fn else None
    return (200, res) if res else (404, {"error": "not found"})


@route("/api/find")
def find(r):
    raw_limit = r.q.get("limit", 60)
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError) as e:
        raise EditError("limit must be a whole number.") from e
    if limit < 1:
        raise EditError("limit must be at least 1.")
    return info.find(r.p, r.q.get("q", ""), limit)


@route("/api/lenses")
def lens_list(r):
    return lenses.lens_list(r.p)


@route("/api/lens")
def lens(r):
    res = lenses.lens(r.p, r.q.get("id"), r.q.get("opt"))
    return (200, res) if res else (404, {"error": "unknown map mode"})


@route("/api/problems")
def problems(r):
    issues = lenses.check(r.p)
    if "state" in r.q:
        issues = [i for i in issues if i["state"] == r.q["state"]]
    return issues


@route("/api/naming")
def naming_route(r):
    return naming_info(r.p)


@route("/api/naming", method="POST")
def naming_post(r):
    p = r.p
    where, values = r.body.get("where"), r.body.get("values") or {}
    full = dict(naming.flatten(naming.DEFAULTS), **{k: v for k, v in values.items() if k in naming.LABELS})
    if where in ("mod", "local"):
        bad = naming.check(full)
        if bad:
            return 400, {"error": "Some settings need fixing first.", "bad": bad}
    if where == "mod":
        ok, why = edits.editable(p)
        if not ok:
            return 400, {"error": why + " Use 'Save just for me' instead."}
        naming.save_mod(p.mod, full)
    elif where == "local":
        # only what differs from the mod's own file (or the defaults) is kept as yours
        base = dict(naming.flatten(naming.DEFAULTS), **naming.mod_values(p.mod))
        naming.save_local(p.mod, {k: v for k, v in full.items() if v != base.get(k)})
    elif where == "forget":
        naming.save_local(p.mod, {})
    else:
        return 400, {"error": "unknown place to save"}
    ws = state.get("ws")
    if ws is not None and ws.p is p:
        ws.replay()  # waiting edits now use the new names
    return naming_info(p)


@route("/api/pictures")
def pictures(r):
    # Strictly read-only via Project + VFS (never mutates state["ws"] under a shared read lock)
    if not r.p.mod:
        return {"pictures": []}
    from .state_ops import read_pictures_info

    return {"pictures": read_pictures_info(r.p)}


@route("/api/adjacencies")
def adjacencies_route(r):
    return adjacencies(r.p)


@route("/api/naval")
def naval_route(r):
    with _CACHE_LOCK:
        cached = state.get("naval")
    if not cached or cached[0] is not r.p or cached[1] is not r.p.vfs:
        data = naval.network(r.p, adjacencies(r.p))
        with _CACHE_LOCK:
            state["naval"] = (r.p, r.p.vfs, data)
            cached = state["naval"]
    return dict(cached[2], calibration=settings.load().get("naval_calibration"))


@route("/map/base_provinces.png")
@route("/api/diff/", prefix=True)
def diff_route(r):
    against = r.q.get("against", "")
    if against:
        if not os.path.isdir(against):
            return 400, {"error": f"Folder not found: {against}"}
        if read_metadata(against) is None:
            return 400, {"error": "That folder is not a Victoria 3 mod (missing .metadata/metadata.json)."}
    try:
        d = get_diff(against)
    except Exception as e:
        return 500, {"error": f"Couldn't load the copy to compare with: {e}"}
    if r.path == "/api/diff/summary":
        return d.summary()
    if r.path == "/api/diff/provinces":
        return {
            "codes": [d.province_code(x) for x in province_list(r.p)],
            "compared_with": f"{d.v.name} ({os.path.basename(d.v.mod)} folder)"
            if d.v.mod
            else "the unmodded game",
        }
    if r.path == "/api/diff/report":
        return {"text": d.report()}
    if r.path == "/api/diff/state":
        return {"key": r.q.get("key"), "changes": d.state(r.q.get("key", ""))}
    return file_reply(d.v.file("map_data/provinces.png"), "image/png")


# ---------- the list of waiting edits ----------


@route("/api/edit/status")
def status(r):
    return edit_status(r.p)


@route("/api/edit/preview", workspace=True)
def preview(r):
    return r.ws.preview()


@route("/api/edit/diff", workspace=True)
def edit_diff(r):
    rel = r.q.get("file", "")
    full = r.q.get("full") in ("1", "true", "yes")
    download = r.q.get("download") in ("1", "true", "yes")
    raw_limit = r.q.get("limit", "450")
    try:
        limit = max(1, min(10000, int(raw_limit)))
    except (TypeError, ValueError):
        limit = 450
    res = r.ws.diff_file(rel, limit=limit, full=full or download)
    if download and not res.get("binary"):
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(res.get("rel") or "changes"))
        return (
            200,
            (res.get("diff") or "") + "\n",
            "text/plain; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="{stem}.patch"'},
        )
    return res


@route("/api/edit/changelog")
def edit_changelog(r):
    ws = state.get("ws")
    if ws is not None and ws.p is r.p and ws.notes:
        lines = [f"**{r.p.name} — Pending Changes ({len(ws.notes)})**"]
        for e in ws.notes:
            lines.append(f"- {e['what']}")
        return {"text": "\n".join(lines), "source": "pending"}
    last = edits.saves(r.p.mod)[:1]
    if last:
        lines = [f"**{r.p.name} — Saved Changes ({last[0].get('saved', '')})**"]
        for e in last[0].get("edits") or []:
            lines.append(f"- {e['what'] if isinstance(e, dict) else e}")
        return {"text": "\n".join(lines), "source": "last_save"}
    return {"text": f"**{r.p.name}** — No edits recorded yet.", "source": "empty"}


@route("/api/edit/test_card", workspace=True)
def card(r):
    return test_card.test_card(r.ws)


@route("/api/edit/pmap_patch", lock=True)
def pmap_patch(r):
    """Return dirty-rect RGB patches for provinces.png since revision `since`, or {full: true}."""
    import numpy as np
    from PIL import Image

    cur_rev = state.get("pmap_mutation_rev", 0)
    raw_since = r.q.get("since", "")
    try:
        since = int(raw_since)
    except (TypeError, ValueError):
        return {"full": True, "rev": cur_rev}
    if since == cur_rev:
        return {"full": False, "rev": cur_rev, "map_w": r.p.map_w, "map_h": r.p.map_h, "rects": []}
    if since < 0 or since > cur_rev:
        return {"full": True, "rev": cur_rev}
    patches = state.get("pmap_patches") or {}
    all_rects = []
    for rev in range(since + 1, cur_rev + 1):
        entry = patches.get(rev)
        if entry is None:
            return {"full": True, "rev": cur_rev}
        all_rects.extend(entry)
    ws = state.get("ws")
    pm = None
    if ws is not None and ws.p is r.p:
        if getattr(ws, "pmap", None) is not None:
            pm = ws.pmap
        elif getattr(ws, "_pm_base_arr", None) is not None:
            pm = ws._pm_base_arr
    if pm is not None:
        H, W = pm.shape
    else:
        path = r.p.file("map_data/provinces.png")
        if not path:
            return {"full": True, "rev": cur_rev}
        arr = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
        H, W = arr.shape[:2]
    merged = _merge_dirty_rects(all_rects, W, H)
    total_px = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in merged)
    if not merged:
        return {"full": False, "rev": cur_rev, "map_w": W, "map_h": H, "rects": []}
    if total_px > max(1, (W * H) // 4) or total_px * 3 > 4 * 1024 * 1024:
        return {"full": True, "rev": cur_rev}
    out_rects = []
    for x0, y0, x1, y1 in merged:
        if pm is not None:
            sub = pm[y0:y1, x0:x1]
            rgb = np.dstack(((sub >> 16) & 255, (sub >> 8) & 255, sub & 255)).astype(np.uint8)
        else:
            rgb = arr[y0:y1, x0:x1]
        out_rects.append(
            {
                "x": x0,
                "y": y0,
                "w": x1 - x0,
                "h": y1 - y0,
                "rgb_b64": base64.b64encode(rgb.tobytes()).decode("ascii"),
            }
        )
    return {"full": False, "rev": cur_rev, "map_w": W, "map_h": H, "rects": out_rects}


def _edit_action(ws, p, action, body):
    """One action on the list of waiting edits; returns the action's result."""
    if action not in ("restore", "forget") and not (ws.ops or ws.redo):
        k = read_unsaved(p)
        if k and (k.get("ops") or k.get("redo")):
            raise EditError(
                f"You have {len(k.get('ops', []))} unsaved edit(s) from last time. "
                "Bring them back or throw them away first (the box at the top of the Edit panel)."
            )
    if action == "op":
        ws.apply(body.get("op") or {}, coalesce=bool(body.get("coalesce")))
    elif action == "undo":
        ws.undo()
    elif action == "redo":
        ws.redo_one()
    elif action == "discard":
        ws.discard()
    elif action == "jump":
        ws.jump(body.get("to", -1))
    elif action == "restore":
        k = read_unsaved(p)
        if not k:
            raise EditError("There are no kept edits to bring back.")
        if ws.ops or ws.redo:
            raise EditError("Save or throw away the edits waiting first.")
        ws.restore(k.get("ops", []), k.get("redo", []))
    elif action == "forget":
        if os.path.isfile(unsaved_path(p)):
            os.remove(unsaved_path(p))
    elif action == "save":
        return ws.save(force=bool(body.get("force")))
    elif action == "undo-save":
        if ws.ops:
            raise EditError("Save or discard the edits waiting first, then undo the last save.")
        out = edits.undo_last_save(p)
        state["ws"] = None
        return out
    return {}


EDIT_ACTIONS = ("op", "undo", "redo", "discard", "jump", "restore", "forget", "save", "undo-save")


@route("/api/edit/", method="POST", prefix=True, workspace=True)
def edit(r):
    """POST /api/edit/<action>: change the list of waiting edits, then send the new status and map data."""
    action, p = r.path[len("/api/edit/") :], r.p
    if action not in EDIT_ACTIONS:
        return 404, {"error": "unknown edit action"}
    before_sig = r.ws.pixel_sig()
    before_dims = (p.map_w, p.map_h)
    before_dirty = [list(x) for x in getattr(r.ws, "_op_dirty_list", [])]
    try:
        result = _edit_action(r.ws, p, action, r.body)
        if action != "forget":
            keep_unsaved(p, state.get("ws"))
        forget_cached()
        # Only bump pmap_mutation_rev when visual pixels actually changed:
        # `save` writes the current workspace pixels to disk (visually identical to what the browser already shows),
        # while `undo-save` restores an earlier provinces.png from backup.
        ws = state.get("ws")
        after_sig = ws.pixel_sig() if ws is not None else ""
        after_dims = (p.map_w, p.map_h)
        dims_changed = after_dims != before_dims
        if (action != "save" and (after_sig != before_sig or dims_changed)) or (
            action == "undo-save"
            and result
            and any("provinces.png" in f for f in result.get("files", []))
        ):
            new_rev = state.get("pmap_mutation_rev", 0) + 1
            state["pmap_mutation_rev"] = new_rev
            state["pmap_rev"] = new_rev
            patches = state.setdefault("pmap_patches", {})
            after_dirty = [list(x) for x in getattr(ws, "_op_dirty_list", [])] if ws is not None else []
            if dims_changed or (action == "op" and (r.body.get("op") or {}).get("op") == "import_provinces"):
                patches[new_rev] = None
            elif action == "op" and after_dirty:
                patches[new_rev] = list(after_dirty[-1])
            elif action == "undo" and before_dirty:
                patches[new_rev] = list(before_dirty[-1])
            elif action == "redo" and after_dirty:
                patches[new_rev] = list(after_dirty[-1])
            elif action == "discard" and before_dirty:
                patches[new_rev] = [rc for lst in before_dirty for rc in lst]
            elif action == "jump":
                if len(after_dirty) < len(before_dirty):
                    patches[new_rev] = [rc for lst in before_dirty[len(after_dirty) :] for rc in lst]
                elif len(after_dirty) > len(before_dirty):
                    patches[new_rev] = [rc for lst in after_dirty[len(before_dirty) :] for rc in lst]
                else:
                    patches[new_rev] = None
            else:
                patches[new_rev] = None
            # Keep ring buffer bounded to last 64 revisions
            if len(patches) > 64:
                for old_k in sorted(patches)[:-64]:
                    patches.pop(old_k, None)
    except EditError:
        raise
    except Exception as e:
        traceback.print_exc()
        return 500, {"error": f"The edit failed: {e}"}
    return {"result": result, "status": edit_status(p), "data": map_data(p)}
