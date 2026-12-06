"""The editor's web API without the HTTP part: the shared server state, the route table and one wrapper
that every route goes through.

A route is declared once, either here in routes.py (the editor's own pages and read-only map data) or by
a feature module in its ROUTES list (see registry.Route). The wrapper does the common work, so a route
only says what it answers:
- no mod open: 409 (routes that need a project);
- workspace routes: the mod must be editable (else 400 with the reason), the edit lock is held, the
  workspace is passed in (replayed first if the route asks), and an EditError becomes a 400 answer.
"""

import threading

from . import edits, registry
from .errors import EditError
from .registry import Request, Route

# the open project, the game folder, the workspace of waiting edits and cached results
state = {"project": None, "game": None, "lock": threading.Lock()}

_EXACT: dict = {}  # (method, path) -> Route
_PREFIX: list = []  # routes that answer every path starting with their path


def add(r: Route):
    if r.prefix:
        _PREFIX.append(r)
        _PREFIX.sort(key=lambda x: -len(x.path))
        return
    if (r.method, r.path) in _EXACT:
        raise RuntimeError(f"Two routes for {r.method} {r.path}.")
    _EXACT[(r.method, r.path)] = r


def route(path, method="GET", **kw):
    """Decorator: @route("/api/x") def x(r): ... (r is a registry.Request)."""

    def deco(fn):
        add(Route(path, fn, method=method, **kw))
        return fn

    return deco


_loaded = []


def _load_features():
    if not _loaded:
        _loaded.append(True)
        for r in registry.routes():
            add(r)


def find(method, path):
    _load_features()
    r = _EXACT.get((method, path))
    if r:
        return r
    return next((r for r in _PREFIX if r.method == method and path.startswith(r.path)), None)


def workspace(p):
    ws = state.get("ws")
    if not ws or ws.p is not p:
        ws = state["ws"] = edits.Workspace(p)
    return ws


def _reply(out):
    """A route's answer as (status, body, content type or None for JSON)."""
    if isinstance(out, tuple):
        return (out + (None,))[:3]
    return 200, out, None


def dispatch(r: Route, req: Request):
    """Run one route through the common wrapper; returns (status, body, content type or None)."""
    p = req.p
    if r.project and p is None:
        return _reply(r.no_project) if r.no_project else (409, {"error": "no project open"}, None)
    try:
        if r.workspace:
            ok, why = edits.editable(p)
            if not ok:
                return _reply(r.not_editable) if r.not_editable is not None else (400, {"error": why}, None)
            with state["lock"]:
                req.ws = workspace(p)
                if r.replay:
                    req.ws.ensure_replayed()
                return _reply(r.handler(req))
        if r.lock:
            with state["lock"]:
                return _reply(r.handler(req))
        return _reply(r.handler(req))
    except EditError as e:
        return 400, {"error": str(e)}, None
