"""The editor's own routes: its pages, the map data, read-only lookups, the edit list and settings.
Routes for one feature's edit box live in that feature's module (its ROUTES list); see webapp.py for the
wrapper every route goes through.
"""

import hashlib
import json
import os
import re
import time
import traceback

from . import diff, edits, info, land, lenses, naming, naval, pdx, settings, terrain, test_card
from .crossings import adjacencies
from .errors import EditError
from .project import DEFAULT_MOD_FOLDER, Project, list_mods, read_metadata
from .webapp import route, state, workspace

WEB = settings.WEB


def file_reply(path, ctype):
    try:
        with open(path, "rb") as f:
            return 200, f.read(), ctype
    except (OSError, TypeError):
        return 404, {"error": "not found"}


def open_project(path):
    with state["lock"]:
        pdx.OVERLAY.clear()
        state["ws"] = None
        state["project"] = Project(path, state["game"])
    settings.put("last_mod", path)
    return state["project"]


def ui_settings():
    return dict({"tips": True, "start_screen": True}, **settings.load().get("ui", {}))


# ---------- data helpers ----------


def province_list(p):
    return sorted(set(p.province_state) | set(p.terrain) | p.seas | p.lakes)


def get_diff(against):
    """The comparison of the open mod with vanilla (against = "") or another mod folder. Cached."""
    p = state["project"]
    key = (p.mod, against or "")
    cached = state.get("diff")
    if cached and cached[0] == key and cached[1] is p:
        return cached[2]
    with state["lock"]:
        base = Project(against or None, state["game"])
        d = diff.Diff(p, base)
        state["diff"] = (key, p, d)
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
        with open(unsaved_path(p), "r", encoding="utf-8") as f:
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
    return {
        "name": p.name,
        "mod": p.mod,
        "load_seconds": p.load_seconds,
        "pmap_rev": state.get("pmap_rev", 0),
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
            }
            for k in state_keys
        ],
        "countries": [
            {
                "tag": t,
                "name": p.country_name(t),
                "color": p.countries[t]["color"] if t in p.countries else [255, 0, 255],
                "defined": t in p.countries,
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


@route("/api/bye", project=False)
def bye(r):
    state["bye"] = time.time()
    return {"ok": True}


@route("/api/bye", method="POST", project=False)
def bye_post(r):  # sent by the browser as the tab closes (a beacon, so not JSON)
    return bye(r)


@route("/", project=False)
@route("/index.html", project=False)
def page(r):
    return file_reply(os.path.join(WEB, "viewer.html"), "text/html; charset=utf-8")


@route("/guide.html", project=False)
def guide(r):
    return file_reply(os.path.join(WEB, "guide.html"), "text/html; charset=utf-8")


STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


@route("/js/", prefix=True, project=False)
@route("/css/", prefix=True, project=False)
@route("/img/", prefix=True, project=False)
def static(r):
    """The page's own scripts, styles and pictures, from web/js, web/css and web/img (nothing outside them)."""
    top = os.path.realpath(os.path.join(WEB, r.path.strip("/").split("/")[0]))
    path = os.path.realpath(os.path.join(WEB, *r.path.strip("/").split("/")))
    ctype = STATIC_TYPES.get(os.path.splitext(path)[1].lower())
    if not ctype or os.path.commonpath([top, path]) != top or not os.path.isfile(path):
        return 404, {"error": "not found"}
    return file_reply(path, ctype)


@route("/api/ui", project=False)
def ui(r):
    return ui_settings()


@route("/api/ui", method="POST", project=False)
def ui_post(r):
    # the start screen and help tips switches, remembered on this computer
    out = ui_settings()
    out.update({k: bool(v) for k, v in r.body.items() if k in ("tips", "start_screen")})
    settings.put("ui", out)
    return out


@route("/api/mods", project=False)
def mods(r):
    return {"mods": list_mods(), "mod_folder": DEFAULT_MOD_FOLDER, "current": r.p.mod if r.p else None}


@route("/api/open", method="POST", project=False)
def open_mod(r):
    path = r.body.get("path", "")
    if not os.path.isdir(path):
        return 400, {"error": f"Folder not found: {path}"}
    if read_metadata(path) is None:
        return 400, {
            "error": f"That folder isn't a Victoria 3 mod (it has no .metadata/metadata.json): {path}"
        }
    try:
        p = open_project(path)
    except Exception as e:  # show any loading error in the browser
        return 500, {"error": f"Couldn't load the mod: {e}"}
    return {"name": p.name}


@route("/api/blender")
def blender(r):
    exe = settings.load().get("blender") or ""
    return {"blender": exe, "found": bool(exe) and os.path.isfile(exe)}


@route("/api/blender", method="POST", project=False)
def blender_post(r):
    exe = (r.body.get("blender") or "").strip().strip('"')
    if exe and not (os.path.isfile(exe) and exe.lower().endswith("blender.exe")):
        return 400, {"error": "That isn't a blender.exe file on this computer."}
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
        rev = state.get("pmap_rev", 0)
        if state.get("pmap_png", (None,))[0] != rev:
            state["pmap_png"] = (rev, ws.png_bytes(fast=True))
        return 200, state["pmap_png"][1], "image/png"
    return file_reply(r.p.file("map_data/provinces.png"), "image/png")


@route("/map/terrain.png", lock=True)
def terrain_png(r):
    return 200, terrain.relief_png(r.p), "image/png"


@route("/map/height4.bin", lock=True)
def height_bin(r):
    return 200, terrain.height_bin(r.p), "application/octet-stream"


@route("/api/towns")
def towns(r):
    return {"towns": terrain.towns(r.p)}


@route("/api/land", lock=True)
def land_route(r):
    if not state.get("land"):
        state["land"] = land.land_data(r.p, adjacencies(r.p))
    return dict(state["land"], calibration=settings.load().get("land_calibration"))


@route("/api/info")
def info_route(r):
    fn = {"state": info.state_info, "province": info.province_info, "country": info.country_info}.get(
        r.q.get("kind")
    )
    res = fn(r.p, r.q.get("key", "")) if fn else None
    return (200, res) if res else (404, {"error": "not found"})


@route("/api/find")
def find(r):
    return info.find(r.p, r.q.get("q", ""), int(r.q.get("limit", 60)))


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
    with state["lock"]:
        ws = state.get("ws")
        if ws is not None and ws.p is p:
            ws.replay()  # waiting edits now use the new names
    return naming_info(p)


@route("/api/pictures")
def pictures(r):
    # read only, so the problem checker can use it on any mod (the unmodded game: nothing)
    if not r.p.mod:
        return {"pictures": []}
    with state["lock"]:
        return {"pictures": workspace(r.p).pictures_info()}


@route("/api/adjacencies")
def adjacencies_route(r):
    return adjacencies(r.p)


@route("/api/naval")
def naval_route(r):
    cached = state.get("naval")
    if not cached or cached[0] is not r.p:
        state["naval"] = (r.p, naval.network(r.p, adjacencies(r.p)))
    return dict(state["naval"][1], calibration=settings.load().get("naval_calibration"))


@route("/map/base_provinces.png")
@route("/api/diff/", prefix=True)
def diff_route(r):
    against = r.q.get("against", "")
    if against and not os.path.isdir(against):
        return 400, {"error": f"Folder not found: {against}"}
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


@route("/api/edit/test_card", workspace=True)
def card(r):
    return test_card.test_card(r.ws)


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
        ws.apply(body.get("op") or {})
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
        return ws.save()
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
    try:
        result = _edit_action(r.ws, p, action, r.body)
        if action != "forget":
            keep_unsaved(p, state.get("ws"))
        forget_cached()
        # the province picture changed (or went back): the browser reloads it when this number moves
        ws = state.get("ws")
        now = bool(ws and ws.pmap_changed())
        if (
            now
            or state.get("pmap_was")
            or (
                action in ("save", "undo-save")
                and result
                and any("provinces.png" in f for f in result.get("files", []))
            )
        ):
            state["pmap_rev"] = state.get("pmap_rev", 0) + 1
        state["pmap_was"] = now
    except EditError:
        raise
    except Exception as e:
        traceback.print_exc()
        return 500, {"error": f"The edit failed: {e}"}
    return {"result": result, "status": edit_status(p), "data": map_data(p)}
