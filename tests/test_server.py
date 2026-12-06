"""Server contract: every route answers with the same status and the same shape (top-level keys) as before.
Runs the real request handler on a spare port, with the sandbox open. Edits are only applied in memory and
thrown away; nothing is saved."""

import hashlib
import http.client
import json
import os
import threading
import urllib.error
import urllib.request

import pytest

from tests import paths

pytestmark = pytest.mark.sandbox

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "server.json")

GETS = [
    "/api/ping",
    "/",
    "/guide.html",
    "/api/ui",
    "/api/data",
    "/map/provinces.png",
    "/map/terrain.png",
    "/map/height4.bin",
    "/api/canal/suggest?x1=4300&y1=700&x2=4330&y2=720",
    "/api/canal/routes",
    "/api/edit/roads?state=STATE_YEMEN",
    "/api/edit/road_suggest?from=STATE_YEMEN&from_kind=city&to=STATE_NEJD&to_kind=city&type=road",
    "/api/edit/lanes",
    "/api/edit/state_values?state=STATE_BRANDENBURG",
    "/api/land",
    "/api/edit/people?state=STATE_BRANDENBURG",
    "/api/edit/damage",
    "/api/edit/test_card",
    "/api/edit/port?state=STATE_SINAI",
    "/api/edit/canals",
    "/api/blender",
    "/api/towns",
    "/api/info?kind=state&key=STATE_BRANDENBURG",
    "/api/info?kind=country&key=DDR",
    "/api/info?kind=province&key=x28CEC2",
    "/api/find?q=coal&limit=5",
    "/api/lenses",
    "/api/lens?id=state_size",
    "/api/problems?state=STATE_BRANDENBURG",
    "/api/edit/status",
    "/api/naming",
    "/api/edit/hubs?state=STATE_BRANDENBURG",
    "/api/edit/traits",
    "/api/edit/traits?lists=1",
    "/api/pictures",
    "/api/edit/preview",
    "/api/adjacencies",
    "/api/naval",
    "/api/diff/summary",
    "/api/diff/provinces",
    "/api/diff/report",
    "/api/diff/state?key=STATE_BRANDENBURG",
    "/map/base_provinces.png",
    "/api/mods",
    "/api/nothing_here",
]

POSTS = [
    (
        "/api/edit/op",
        {"op": {"op": "traits", "state": "STATE_BRANDENBURG", "add": ["state_trait_oder_river"]}},
    ),
    ("/api/edit/op", {"op": {"op": "terrain", "provinces": ["x28CEC2"], "terrain": "hills"}}),
    ("/api/edit/undo", {}),
    ("/api/edit/redo", {}),
    ("/api/edit/jump", {"to": 0}),
    ("/api/edit/jump", {"to": 2}),
    ("/api/edit/op", {"op": {"op": "move", "provinces": ["x1ACBFD"], "to": "STATE_BRANDENBURG"}}),
    ("/api/edit/discard", {}),
    ("/api/edit/forget", {}),
    ("/api/slivers", {"max_px": 3, "provinces": []}),
    ("/api/terrains", {"provinces": ["x28CEC2"]}),
    ("/api/edit/nonsense", {}),
]


def shape(body, ctype):
    if "json" in ctype:
        d = json.loads(body)
        if isinstance(d, dict):
            return sorted(d)
        return f"list[{len(d) > 0}]"
    if "image" in ctype or "octet" in ctype:
        return "sha1:" + hashlib.sha1(body).hexdigest()
    return f"{ctype.split(';')[0]}:{len(body) > 0}"


def call(base, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method="GET" if body is None else "POST")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()
    except (ConnectionError, http.client.HTTPException):  # the handler crashed without answering
        return "dropped", "", b""


@pytest.fixture(scope="module")
def server(project):
    from engine import server as srv

    srv.state["project"] = project
    srv.state["game"] = paths.game()
    srv.state["ws"] = None
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None


def test_routes(server, update_golden):
    got = {}
    for path in GETS:
        code, ctype, body = call(server, path)
        got["GET " + path] = [code, shape(body, ctype)]
    for i, (path, body) in enumerate(POSTS):
        code, ctype, out = call(server, path, body)
        got[f"POST {i:02d} {path}"] = [code, shape(out, ctype)]
    if update_golden or not os.path.isfile(GOLDEN):
        with open(GOLDEN, "w", encoding="utf-8", newline="\n") as f:
            json.dump(got, f, indent=1, sort_keys=True)
            f.write("\n")
        return
    with open(GOLDEN, encoding="utf-8") as f:
        want = json.load(f)
    diffs = {k: (want.get(k), got.get(k)) for k in sorted(set(want) | set(got)) if want.get(k) != got.get(k)}
    assert not diffs, json.dumps(diffs, indent=1)[:3000]
