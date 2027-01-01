"""The editor's web API without the HTTP part: the shared server state, the route table and one wrapper
that every route goes through.

A route is declared once, either here in routes.py (the editor's own pages and read-only map data) or by
a feature module in its ROUTES list (see registry.Route). The wrapper does the common work, so a route
only says what it answers:
- no mod open: 409 (routes that need a project);
- read routes acquire the shared RWLock read lock so concurrent GETs run safely;
- workspace routes acquire the exclusive RWLock write lock: the mod must be editable (else 400 with the
  reason), the workspace is passed in (replayed first if the route asks), and an EditError becomes a 400
  answer.
"""

import logging
import threading
from contextlib import contextmanager

from . import edits, registry
from .errors import EditError
from .registry import Request, Route


class RWLock:
    """Writer-preferring reader-writer lock for safe concurrent GETs and exclusive POST/edit writes."""

    def __init__(self):
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        self._writers_waiting = 0
        self._writer_active = False

    def acquire_read(self):
        with self._cond:
            while self._writer_active or self._writers_waiting > 0:
                self._cond.wait()
            self._readers += 1

    def release_read(self):
        with self._cond:
            self._readers -= 1
            if self._readers == 0:
                self._cond.notify_all()

    def acquire_write(self):
        with self._cond:
            self._writers_waiting += 1
            try:
                while self._writer_active or self._readers > 0:
                    self._cond.wait()
                self._writer_active = True
            finally:
                self._writers_waiting -= 1

    def release_write(self):
        with self._cond:
            self._writer_active = False
            self._cond.notify_all()

    @contextmanager
    def read_lock(self):
        self.acquire_read()
        try:
            yield
        finally:
            self.release_read()

    @contextmanager
    def write_lock(self):
        self.acquire_write()
        try:
            yield
        finally:
            self.release_write()

    # Using the lock directly with `with lock:` acquires the exclusive write lock
    def __enter__(self):
        self.acquire_write()
        return self

    def __exit__(self, *exc):
        self.release_write()


_rwlock = RWLock()

# the open project, the game folder, the workspace of waiting edits and cached results
state = {"project": None, "game": None, "rwlock": _rwlock, "lock": _rwlock}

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
_ROUTES_LOCK = threading.Lock()


def _load_features():
    if _loaded:
        return
    with _ROUTES_LOCK:
        if _loaded:
            return
        for r in registry.routes():
            add(r)
        _loaded.append(True)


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
    """A route's answer as (status, body, content type or None for JSON, optional extra headers)."""
    if isinstance(out, tuple):
        if len(out) >= 4:
            return out[0], out[1], out[2], out[3]
        return (out + (None,))[:3]
    return 200, out, None


def dispatch(r: Route, req: Request):
    """Run one route through the common wrapper; returns (status, body, content type or None).
    Resolves state['project'] inside rwlock when not pre-supplied so concurrent /api/open never races."""
    rw = state["rwlock"]
    try:
        if r.workspace:
            with rw.write_lock():
                p = req.p if req.p is not None else state.get("project")
                req.p = p
                if r.project and p is None:
                    return _reply(r.no_project) if r.no_project else (409, {"error": "no project open"}, None)
                ok, why = edits.editable(p)
                if not ok:
                    return _reply(r.not_editable) if r.not_editable is not None else (400, {"error": why}, None)
                req.ws = workspace(p)
                if r.replay:
                    req.ws.ensure_replayed()
                return _reply(r.handler(req))
        if r.project or r.lock:
            lock_ctx = rw.write_lock() if r.method != "GET" else rw.read_lock()
            with lock_ctx:
                p = req.p if req.p is not None else state.get("project")
                req.p = p
                if r.project and p is None:
                    return _reply(r.no_project) if r.no_project else (409, {"error": "no project open"}, None)
                return _reply(r.handler(req))
        if req.p is None:
            req.p = state.get("project")
        return _reply(r.handler(req))
    except EditError as e:
        return 400, {"error": str(e)}, None
    except Exception as e:
        logging.exception("Unhandled error in %s %s", r.method, req.path)
        return 500, {"error": f"Internal error: {e}"}, None
