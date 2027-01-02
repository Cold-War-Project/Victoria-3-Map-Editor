"""A small web server on this computer only (127.0.0.1) for the browser map viewer.

This file is only the HTTP part: the safety checks every request passes, reading the request and sending
the answer. What each address answers is in the route table (webapp.py, routes.py and the feature
modules' ROUTES). It writes to a mod only through engine/edits.py: edits wait until Save, keep a backup,
and can be undone.
"""

import json
import logging
import re
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import routes, webapp
from .registry import Request
from .webapp import state

APP_TITLE = "Victoria 3 Map Editor"  # the <title> of this app's page
APP_NAME = "map editor"

__all__ = ["Handler", "serve", "state"]

open_project = routes.open_project


MAX_BODY_BYTES = 32 * 1024 * 1024  # 32 MB request body cap (supports large provinces.png imports)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _drain_body(self, cap=MAX_BODY_BYTES):
        """Read and discard an unread POST body before sending 403/415/413 so Windows never emits TCP RST."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        rem = min(max(length, 0), cap)
        while rem > 0:
            chunk = self.rfile.read(min(rem, 65536))
            if not chunk:
                break
            rem -= len(chunk)

    def _send(self, code, body, ctype=None, headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype or "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for hk, hv in (headers or {}).items():
            self.send_header(hk, hv)
        self.end_headers()
        self.wfile.write(body)

    # ---------- only the editor's own page may use the server ----------

    def _own_hosts(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _refused(self, post):
        """Answer 403 and return True when a request doesn't come from the editor's own page.
        The Host must be this server's own address (stops DNS rebinding). For POSTs, the browser's Origin
        and Sec-Fetch-Site must not name another site (stops other web pages from sending edits)."""
        own = self._own_hosts()
        host = (self.headers.get("Host") or "").strip().lower()
        if not host or host not in own:
            if post:
                self._drain_body()
            self._send(403, {"error": "This editor only answers requests sent to its own address."})
            return True
        if post:
            origin = self.headers.get("Origin")
            site = (self.headers.get("Sec-Fetch-Site") or "").lower()
            if (origin is not None and origin.lower() not in {"http://" + h for h in own}) or site in (
                "cross-site",
                "same-site",
            ):
                self._drain_body()
                self._send(403, {"error": "Only the editor's own page can send changes."})
                return True
        return False

    def _answer(self, method, body):
        u = urlparse(self.path)
        r = webapp.find(method, u.path)
        if r is None:
            # unknown address: with no mod open, GETs say so first (as they always have)
            if method == "GET" and state.get("project") is None:
                return self._send(409, {"error": "no project open"})
            return self._send(404, {"error": "not found"})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self._send(*webapp.dispatch(r, Request(p=None, q=q, body=body, path=u.path)))

    def do_GET(self):
        if self._refused(post=False):
            return
        self._answer("GET", {})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            self._drain_body()
            return self._send(413, {"error": "Request body is too large."})
        if self._refused(post=True):
            return
        # the goodbye beacon the browser sends as the tab closes can't be JSON; every other POST must be
        # (a page elsewhere can't send JSON without the browser asking this server first)
        if (
            urlparse(self.path).path != "/api/bye"
            and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json"
        ):
            self._drain_body()
            return self._send(415, {"error": "Changes must be sent as JSON."})
        raw = self.rfile.read(length) if length > 0 else b""
        if urlparse(self.path).path == "/api/bye":
            body = {}
        else:
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._send(400, {"error": "Request body is not valid JSON."})
            if not isinstance(body, dict):
                return self._send(400, {"error": "Request body must be a JSON object."})
        self._answer("POST", body)


def _watch_tabs(httpd):
    """Stop the server once no browser tab has checked in for a while (the tab was closed)."""
    while True:
        time.sleep(5)
        last, bye = state.get("last_ping"), state.get("bye")
        now = time.time()
        # closed tab: said goodbye and nothing checked in since (a refresh checks in again at once);
        # backstop: nothing at all for 3 minutes (hidden tabs only check in about once a minute)
        if (bye and last and bye >= last and now - bye > 10) or (last and now - last > 180):
            print("The editor's browser tab was closed, so the editor is stopping.")
            httpd.shutdown()
            return


class Server(ThreadingHTTPServer):
    """The editor's HTTP server. The page asks for about 45 module files at once; Python's default waiting
    line of 5 connections made Windows refuse some of them now and then, and the page never started."""

    request_queue_size = 128
    # On Windows, "reuse address" lets a second program take a port that is already in use, and the two then
    # share it at random (the character designer and the ideology editor both on 8662). Ask for the port to
    # ourselves instead, so a clash is found at start-up.
    allow_reuse_address = False

    def server_bind(self):
        import socket

        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _who_is_on(port):
    """The page title of whatever answers on this port ("" if nothing readable answers). Each of the modding apps
    shows its own name in its page title, so this tells this app apart from another one on the same port."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
            page = r.read(20000).decode("utf-8", "replace")
    except Exception:
        return ""
    found = re.search(r"<title>([^<]*)</title>", page, re.I)
    return found.group(1).strip() if found else ""


def _port_taken(port, browser):
    """The port is in use. If this app is already running there, open it; otherwise say plainly that another
    program has the port and stop (the .bat file then keeps its window open so the message can be read)."""
    url = f"http://127.0.0.1:{port}/"
    who = _who_is_on(port)
    if who.lower() == APP_TITLE.lower():
        print(f"The {APP_NAME} is already running. Opening it in the browser: {url}")
        if browser:
            webbrowser.open(url)
        time.sleep(3)
        return
    other = f" ({who})" if who else ""
    print(f"Port {port} is already used by another program{other}, so the {APP_NAME} can't start.")
    print("Close that program or start the editor with --port <number>.")
    raise SystemExit(1)


def _bind_server(port, browser, explicit_port=False):
    """Bind 127.0.0.1:port. If the default port is occupied by another program (not this editor),
    automatically select the next free port so first-run launches never stall."""
    try:
        return Server(("127.0.0.1", port), Handler)
    except OSError:
        who = _who_is_on(port)
        if who.lower() == APP_TITLE.lower():
            url = f"http://127.0.0.1:{port}/"
            print(f"The {APP_NAME} is already running. Opening it in the browser: {url}", flush=True)
            logging.info("Already running at %s", url)
            if browser:
                webbrowser.open(url)
            time.sleep(1)
            return None
        if explicit_port and port != 0:
            _port_taken(port, browser)
            return None
        for cand in list(range(port + 1, port + 21)) + [0]:
            try:
                httpd = Server(("127.0.0.1", cand), Handler)
                actual = httpd.server_address[1]
                other = f" ({who})" if who else ""
                msg = f"Port {port} is busy{other}; started on port {actual} instead."
                print(msg, flush=True)
                logging.info(msg)
                return httpd
            except OSError:
                continue
        _port_taken(port, browser)
        return None


def serve(port, game, mod=None, browser=True, auto_stop=False, explicit_port=False):
    from . import edits

    webapp._load_features()
    edits.recover_incomplete_saves()
    state["game"] = game
    if mod:
        routes.open_project(mod)
    httpd = _bind_server(port, browser, explicit_port=explicit_port)
    if httpd is None:
        return
    state["httpd"] = httpd
    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    logging.info("Map editor running at %s", url)
    for h in logging.getLogger().handlers:
        try:
            h.flush()
        except Exception:
            pass
    print(f"Map editor running at {url}", flush=True)
    print(
        "Close the browser tab when you're done; this window closes by itself shortly after."
        if auto_stop
        else "Close this window to stop it.",
        flush=True,
    )
    if browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    if auto_stop:
        threading.Thread(target=_watch_tabs, args=(httpd,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
