"""The server only takes requests from its own page (A5, owner's OK 2026-12-06).

- Host must be the server's own address (stops DNS rebinding).
- POSTs must say Content-Type: application/json (a page elsewhere can't send that without asking first),
  and, when the browser sends an Origin, it must be the editor's own.
- /api/open only opens a mod folder (one with .metadata/metadata.json).
"""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from tests import paths

pytestmark = pytest.mark.sandbox


@pytest.fixture(scope="module")
def base(project):
    from engine import server as srv

    srv.state["project"] = project
    srv.state["game"] = paths.game()
    srv.state["ws"] = None
    httpd = srv.Server(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    ws = srv.state.get("ws")
    if ws:
        ws.discard()
    httpd.shutdown()
    srv.state["ws"] = None


def send(base, path, body=None, headers=None, method=None):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    req = urllib.request.Request(base + path, data=data, method=method or ("GET" if data is None else "POST"))
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read() or b"null") if "json" in r.headers.get(
                "Content-Type", ""
            ) else None
    except urllib.error.HTTPError as e:
        return e.code, None


OP = {"op": {"op": "traits", "state": "STATE_BRANDENBURG", "add": ["state_trait_oder_river"]}}


def test_json_post_from_own_page_works(base):
    port = base.rsplit(":", 1)[1]
    code, _ = send(
        base, "/api/edit/op", OP, {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}
    )
    assert code == 200
    assert send(base, "/api/edit/discard", {}, {"Content-Type": "application/json"})[0] == 200


def test_text_plain_post_refused(base):
    code, _ = send(base, "/api/edit/op", json.dumps(OP).encode(), {"Content-Type": "text/plain"})
    assert code == 415


def test_other_origin_refused(base):
    code, _ = send(
        base, "/api/edit/op", OP, {"Content-Type": "application/json", "Origin": "https://example.com"}
    )
    assert code == 403


def test_cross_site_fetch_refused(base):
    code, _ = send(
        base, "/api/edit/op", OP, {"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"}
    )
    assert code == 403


def test_foreign_host_refused(base):
    code, _ = send(base, "/api/data", headers={"Host": "attacker.example:8642"})
    assert code == 403
    code, _ = send(base, "/api/ping", headers={"Host": "localhost:" + base.rsplit(":", 1)[1]})
    assert code == 200


def test_open_needs_a_mod_folder(base, tmp_path):
    code, _ = send(base, "/api/open", {"path": str(tmp_path)}, {"Content-Type": "application/json"})
    assert code == 400


def test_goodbye_beacon_still_works(base):
    """The browser's goodbye as the tab closes is a beacon (text, not JSON): it must still get through."""
    code, _ = send(base, "/api/bye", b"", {"Content-Type": "text/plain;charset=UTF-8"})
    assert code == 200


def raw_get(base, path):
    import http.client

    host, port = base.rsplit("/", 1)[1].split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=60)
    c.request("GET", path)
    r = c.getresponse()
    r.read()
    return r.status, r.getheader("Content-Type", "")


def test_static_files_stay_inside_web(base):
    for path in (
        "/js/../../engine/server.py",
        "/js/..%2F..%2Fmap.py",
        "/css/../viewer.html",
        "/img/../guide.html",
        "/js/nothing.js",
        "/css/x.txt",
    ):
        assert raw_get(base, path)[0] == 404, path


def test_static_files_served(base):
    assert raw_get(base, "/js/main.js") == (200, "text/javascript; charset=utf-8")
    assert raw_get(base, "/css/viewer.css") == (200, "text/css; charset=utf-8")


def test_server_waiting_line_is_long_enough():
    """The page loads about 45 module files at once. With Python's default waiting line of 5 connections,
    Windows sometimes refused one, and the page never started (the "Open a mod" overlay stayed)."""
    from engine import server as srv

    assert srv.Server.request_queue_size >= 64
    assert issubclass(srv.Server, ThreadingHTTPServer)
