"""The edit registry: every edit the editor can make, declared by the feature module that owns it.

Each feature module ends with a list like

    EDITS = [Edit("terrain", apply=TerrainOps._op_terrain, describe=describe_terrain, card=card_terrain)]

and, for "Fix it for me" kinds, a dict FIXES = {"war_damage": FixOps._fix_war_damage}; for the
addresses its edit box calls in the browser, ROUTES = [Route("/api/edit/damage", handler, workspace=True)]. Its helper class (a
"mixin", e.g. TerrainOps) gives the Workspace the methods the edit needs.

The Workspace (replaying edits), describe() (the edit's title), the test card and the fix edit all look
edits up here; the web server adds every module's ROUTES to its route table. To add an edit: write its module, list it in FEATURES below. To remove one: delete the
module and its line here. Two edits with the same name are an error.
"""

import importlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Op = dict  # an edit as JSON, e.g. {"op": "move", "provinces": [...], "to": "STATE_X"}

# feature modules, in the order their helper classes join the Workspace
FEATURES = [
    "state_ops",
    "hub_ops",
    "province_ops",
    "trait_ops",
    "water_ops",
    "strait_ops",
    "canal_ops",
    "port_ops",
    "lane_ops",
    "spline_ops",
    "state_value_ops",
    "damage_ops",
    "subdivide_ops",
    "terrain_ops",
    "people_ops",
    "fix_ops",
    "road_ops",
    "city_layout_ops",
]


@dataclass(frozen=True)
class Edit:
    """One kind of edit.

    apply(ws, op): change the workspace's files in memory (raise EditError if it can't be done).
    describe(p, op): a one-line title in plain words, e.g. "Move 2 provinces to Posen (STATE_POSEN)".
    card(card, op): add in-game test steps to a test_card.Card (None: a generic "check this change" step).
    """

    name: str
    apply: Callable[[Any, Op], None]
    describe: Callable[[Any, Op], str] | None = None
    card: Callable[[Any, Op], None] | None = None


@dataclass
class Request:
    """What a route gets: the open project, the query (?a=b), the JSON body of a POST, the path, and the
    workspace of waiting edits for workspace routes."""

    p: Any
    q: dict
    body: dict
    path: str
    ws: Any = None


@dataclass(frozen=True)
class Route:
    """One address the browser can call, e.g. Route("/api/edit/damage", handler, workspace=True).

    handler(request) returns a dict or list (sent as JSON), (status, body) or (status, bytes, content type).
    project: needs an open mod (else 409, or the no_project answer).
    workspace: needs a mod that may be edited (else 400 with the reason, or the not_editable answer); the
        edit lock is held and request.ws is the workspace (replayed first with replay=True). An EditError
        becomes a 400 answer with its message.
    lock: hold the edit lock (routes that read shared caches).
    prefix: answers every path that starts with this one.
    """

    path: str
    handler: Callable[[Request], Any]
    method: str = "GET"
    project: bool = True
    workspace: bool = False
    replay: bool = False
    lock: bool = False
    prefix: bool = False
    not_editable: Any = None
    no_project: Any = None


_EDITS: dict = {}
_FIXES: dict = {}
_MODULES: list = []
_ROUTES: list = []
_LOAD_LOCK = threading.Lock()


def load():
    """Import every feature module once and collect what it declares (thread-safe)."""
    if _MODULES:
        return
    with _LOAD_LOCK:
        if _MODULES:
            return
        mods = [importlib.import_module(f"{__package__}.{name}") for name in FEATURES]
        edits, fixes = {}, {}
        for m in mods:
            for e in getattr(m, "EDITS", []):
                if e.name in edits:
                    raise RuntimeError(f"Two edits are called {e.name!r} ({m.__name__}).")
                edits[e.name] = e
            for k, fn in getattr(m, "FIXES", {}).items():
                if k in fixes:
                    raise RuntimeError(f"Two fixes are called {k!r} ({m.__name__}).")
                fixes[k] = fn
        _EDITS.update(edits)
        _FIXES.update(fixes)
        _ROUTES.extend(r for m in mods for r in getattr(m, "ROUTES", []))
        _MODULES.extend(mods)


def get(name) -> Edit | None:
    load()
    return _EDITS.get(name)


def edits() -> dict:
    load()
    return dict(_EDITS)


def routes() -> list:
    """Every feature module's ROUTES."""
    load()
    return list(_ROUTES)


def fixes() -> dict:
    """Every "Fix it for me" kind and the function behind it."""
    load()
    return dict(_FIXES)


def fix(kind):
    """The function behind one "Fix it for me" kind, or None."""
    load()
    return _FIXES.get(kind)


def custom_shares(op):
    """' (25% of the pops, 50% of the buildings)' for a move/give/new state with hand-set shares."""
    bits = [
        f"{op['pop_share']}% of the pops" if op.get("pop_share") not in (None, "") else "",
        f"{op['building_share']}% of the buildings" if op.get("building_share") not in (None, "") else "",
    ]
    return " (" + ", ".join(b for b in bits if b) + ")" if any(bits) else ""
