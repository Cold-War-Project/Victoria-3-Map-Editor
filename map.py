r"""Victoria 3 map editor: command line.

Examples (run from this folder):
    python map.py --mod "My Mod" info state STATE_SVEALAND
    python map.py --mod "My Mod" info province x9686A5
    python map.py --mod "My Mod" info country SWE
    python map.py --mod "My Mod" find coal
    python map.py --mod "My Mod" check
    python map.py --mod "My Mod" diff                  (what the mod changes, in numbers)
    python map.py --mod "My Mod" diff STATE_SVEALAND   (one state's changes)
    python map.py --mod "My Mod" diff --against "D:\...\My Mod backup"   (compare two copies of a mod)
    python map.py serve                 (opens the map in the browser)

Editing (try it on a copy of your mod first). Shows what it would do, then saves with a backup:
    python map.py --mod "My Mod copy" edit move x28CEC2 x514C51 --to STATE_POSEN
    python map.py --mod "My Mod copy" edit move x28CEC2 --to STATE_POSEN --pops stay
    python map.py --mod "My Mod copy" edit locator STATE_BRANDENBURG wood x61C0A0
    python map.py --mod "My Mod copy" edit give x999CEE x2141A0 --country GER   (part of a state = split state)
    python map.py --mod "My Mod copy" edit new-state x76EF4E x82F9A8 --key STATE_LOWER_LUSATIA --name "Lower Lusatia"
    python map.py --mod "My Mod copy" edit merge STATE_POSEN STATE_GREATER_POLAND   (the first goes into the second)
    python map.py --mod "My Mod copy" edit remove-state STATE_X                     (only a state with no provinces)
    python map.py --mod "My Mod copy" edit ops edits.json   (a JSON list of edits, see engine/edits.py)
    python map.py --mod "My Mod copy" edit undo-save        (put back the files of the last save)
    add --dry-run to an edit to see the result and the checker's view without saving.
    add --json to any question to get the answer as JSON.

--mod takes a folder name inside the game's mod folder, or a full path.
Without --mod, the last mod opened in the browser is used.
"""

import argparse
import json
import logging
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from engine import info, locations, settings  # noqa: E402
from engine.project import Project, default_game  # noqa: E402


def _setup_logging():
    try:
        os.makedirs(settings.LOGS, exist_ok=True)
        logging.basicConfig(
            filename=os.path.join(settings.LOGS, "editor.log"),
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(message)s",
        )
    except OSError:
        pass


def _fatal_alert(title, message):
    """Show a native Windows dialog when launched without a console (pythonw.exe), else print to stderr."""
    logging.error("%s: %s", title, message)
    if sys.platform == "win32" and (sys.stderr is None or os.environ.get("VIC3MAP_MINIMIZED") == "1"):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, str(message), str(title), 0x10)
            if sys.stderr is None:
                return
        except Exception:
            pass
    if sys.stderr is not None:
        print(f"{title}: {message}", file=sys.stderr)


def load_settings():
    return settings.load()


def resolve_mod(arg):
    if not arg:
        return load_settings().get("last_mod")
    if os.path.isdir(arg):
        return arg
    p = os.path.join(locations.mod_folder(), arg)
    if os.path.isdir(p):
        return p
    sys.exit(f"Can't find the mod folder: {arg}")


def show(obj, indent=0):
    pad = "  " * indent
    if isinstance(obj, dict):
        for k, v in obj.items():
            if v in (None, [], {}, ""):
                continue
            if isinstance(v, (dict, list)):
                print(f"{pad}{k}:")
                show(v, indent + 1)
            else:
                print(f"{pad}{k}: {v}")
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (list, tuple)) and len(item) == 2 and not isinstance(item[0], (dict, list)):
                print(
                    f"{pad}- {item[0]}: {item[1]:,}"
                    if isinstance(item[1], int)
                    else f"{pad}- {item[0]}: {item[1]}"
                )
            elif isinstance(item, dict):
                print(f"{pad}-")
                show(item, indent + 1)
            else:
                print(f"{pad}- {item}")
    else:
        print(f"{pad}{obj}")


def main():
    _setup_logging()
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Victoria 3 map editor")
    ap.add_argument("--mod", help="mod folder name or path")
    ap.add_argument("--game", default=load_settings().get("game", default_game()))
    ap.add_argument("--json", action="store_true", help="print JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("info", help="information on a state, province or country")
    pi.add_argument("what", choices=["state", "province", "country"])
    pi.add_argument("key")
    pf = sub.add_parser("find", help="search")
    pf.add_argument("text", nargs="+")
    sub.add_parser("check", help="list problems the loader noticed")
    pd = sub.add_parser("diff", help="compare the mod with the unmodded game")
    pd.add_argument("state", nargs="?", help="a state key, for that state's changes only")
    pd.add_argument("--against", help="compare with this mod folder instead of the unmodded game")
    pd.add_argument("--report", action="store_true", help="print a Markdown change list for the team")
    sub.add_parser("mods", help="list the mods in the game's mod folder")
    pe = sub.add_parser("edit", help="edit provinces and states (saved with a backup)")
    pe.add_argument(
        "action",
        choices=[
            "move",
            "give",
            "new-state",
            "merge",
            "remove-state",
            "locator",
            "pictures",
            "ops",
            "undo-save",
        ],
    )
    pe.add_argument(
        "args", nargs="*", help="provinces (move); STATE kind province (locator); a JSON file (ops)"
    )
    pe.add_argument("--to", help="state to move the provinces to")
    pe.add_argument("--country", help="country tag to give the provinces to")
    pe.add_argument("--key", help="key of a new state, e.g. STATE_LOWER_LUSATIA")
    pe.add_argument("--name", help='name of a new state, e.g. "Lower Lusatia"')
    pe.add_argument("--pops", choices=["share", "stay", "custom"], default="share")
    pe.add_argument("--pop-share", help="with --pops custom: percent of the pops that go (0-100)")
    pe.add_argument(
        "--building-share", help="with --pops custom: percent of the building levels that go (0-100)"
    )
    pe.add_argument("--dry-run", action="store_true", help="show what would happen, save nothing")
    pr = sub.add_parser("render", help="save a PNG picture of part of the map (in the Renders folder)")
    pr.add_argument("--states", nargs="+", help="state keys (or names); the picture shows them with a margin")
    pr.add_argument(
        "--box", nargs=4, type=int, metavar=("X0", "Y0", "X1", "Y1"), help="map pixels, y from the top"
    )
    pr.add_argument(
        "--mode", default="owners", help="provinces, states, owners, seazones, or lens:<id>[:option]"
    )
    pr.add_argument("--size", type=int, default=1600, help="longest side of the picture in pixels")
    pr.add_argument(
        "--margin", type=float, default=0.15, help="with --states: margin round them (0.15 = 15%%)"
    )
    pr.add_argument("--no-routes", action="store_true", help="leave out the naval route lines")
    pr.add_argument("--out", help="file to write (default: Renders/<date time> <area> <mode>.png)")
    po = sub.add_parser(
        "ops", help="the op reference (every edit and its fields), made from the edit registry"
    )
    po.add_argument("--write", action="store_true", help="write docs/op-reference.md instead of printing it")
    ps = sub.add_parser("serve", help="open the map in the browser")
    ps.add_argument("--port", type=int, default=None)
    ps.add_argument("--no-browser", action="store_true")
    ps.add_argument("--auto-stop", action="store_true", help="stop when the browser tab has been closed")
    a = ap.parse_args()

    if a.cmd == "serve":
        from engine.server import serve

        port = 8642 if a.port is None else a.port
        serve(
            port,
            a.game,
            resolve_mod(a.mod) if a.mod else None,
            not a.no_browser,
            a.auto_stop,
            explicit_port=a.port is not None,
        )
        return

    if a.cmd == "ops":
        from engine import op_reference

        print(op_reference.write()) if a.write else print(op_reference.build())
        return

    if a.cmd == "mods":
        from engine.project import list_mods

        result = list_mods()
        print(json.dumps(result, indent=2, ensure_ascii=False)) if a.json else show(result)
        return

    mod = resolve_mod(a.mod)
    p = Project(mod, a.game)
    if a.cmd == "edit":
        return run_edit(p, a)
    if a.cmd == "render":
        from engine.render import RenderError, render

        try:
            result = render(p, a.states, a.box, a.mode, a.size, a.out, not a.no_routes, a.margin)
        except RenderError as e:
            sys.exit(str(e))
    elif a.cmd == "info":
        fn = {"state": info.state_info, "province": info.province_info, "country": info.country_info}[a.what]
        result = fn(p, a.key)
        if result is None:
            sys.exit(f"Not found: {a.key}")
    elif a.cmd == "find":
        result = info.find(p, " ".join(a.text))
    elif a.cmd == "diff":
        from engine.diff import Diff

        d = Diff(p, Project(resolve_mod(a.against) if a.against else None, a.game))
        if a.report:
            print(d.report())
            return
        if a.state:
            key = a.state.upper()
            if key not in p.states and not key.startswith("STATE_") and ("STATE_" + key) in p.states:
                key = "STATE_" + key
            result = {"state": key, "changes": d.state(key) or ["same as vanilla"]}
        else:
            result = d.summary()
    else:
        from engine.lenses import check

        issues = check(p)
        result = {
            "project": p.name,
            "counts": {s: sum(1 for i in issues if i["severity"] == s) for s in ("error", "warning", "note")},
            "problems": [f"[{i['severity']}] {i['what']}  FIX: {i['fix']}" for i in issues] or ["none found"],
        }

    if a.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"[{p.name}]")
        show(result)


def run_edit(p, a):
    from engine import edits

    ok, why = edits.editable(p)
    if not ok:
        sys.exit(why)
    edits.recover_incomplete_saves(p.mod)
    try:
        if a.action == "undo-save":
            r = edits.undo_last_save(p)
            print(f"[{p.name}] Undid the save of {r['undone']}. Files put back: {', '.join(r['files'])}")
            return
        if a.action == "move":
            if not a.to or not a.args:
                sys.exit("Give the provinces and --to STATE_X.")
            ops = [
                {
                    "op": "move",
                    "provinces": a.args,
                    "to": a.to.upper(),
                    "pops": a.pops,
                    "pop_share": a.pop_share,
                    "building_share": a.building_share,
                }
            ]
        elif a.action == "give":
            if not a.country or not a.args:
                sys.exit("Give the provinces and --country TAG.")
            ops = [
                {
                    "op": "give",
                    "provinces": a.args,
                    "country": a.country.upper(),
                    "pops": a.pops,
                    "pop_share": a.pop_share,
                    "building_share": a.building_share,
                }
            ]
        elif a.action == "new-state":
            if not a.key or not a.name or not a.args:
                sys.exit('Give the provinces, --key STATE_X and --name "Its name".')
            ops = [
                {"op": "new_state", "provinces": a.args, "key": a.key.upper(), "name": a.name, "pops": a.pops}
            ]
        elif a.action == "merge":
            if len(a.args) != 2:
                sys.exit("Give two states: the one to merge, then the one it goes into.")
            ops = [{"op": "merge", "from": a.args[0].upper(), "into": a.args[1].upper()}]
        elif a.action == "remove-state":
            if len(a.args) != 1:
                sys.exit("Give the state to remove.")
            ops = [{"op": "remove_state", "state": a.args[0].upper()}]
        elif a.action == "locator":
            if len(a.args) != 3:
                sys.exit("Give: STATE_X kind province, e.g. STATE_BRANDENBURG wood x61C0A0")
            ops = [
                {
                    "op": "locator",
                    "state": a.args[0].upper(),
                    "kind": a.args[1].lower(),
                    "province": a.args[2],
                }
            ]
        elif a.action == "pictures":
            ops = [{"op": "pictures"}]
        else:
            with open(a.args[0], encoding="utf-8") as f:
                ops = json.load(f)
        w = edits.Workspace(p)
        for op in ops:
            w.apply(op)
        pv = w.preview()
    except edits.EditError as e:
        sys.exit(f"Not done: {e}")
    if a.json:
        print(json.dumps(pv, indent=2, ensure_ascii=False))
    else:
        print(f"[{p.name}]")
        for n, e in enumerate(pv["edits"], 1):
            print(f"{n}. {e['what']}")
            for x in e["notes"]:
                print(f"   - {x}")
        print("Files:", ", ".join(f["rel"] for f in pv["files"]))
        print(f"New problems: {len(pv['new_problems'])}")
        for i in pv["new_problems"]:
            print(f"   [{i['severity']}] {i['what']}  FIX: {i['fix']}")
        if pv["fixed_problems"]:
            print(f"Problems fixed: {len(pv['fixed_problems'])}")
    if a.dry_run:
        print("Dry run: nothing saved.")
        return
    r = w.save()
    print(f"Saved. Backup: {r['backup']}  (undo with: edit undo-save)")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        _fatal_alert("Victoria 3 Map Editor failed to start", str(exc))
        raise SystemExit(1) from exc
