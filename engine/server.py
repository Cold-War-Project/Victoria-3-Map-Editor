"""A small web server on this computer only (127.0.0.1) for the browser map viewer.

This file is only the HTTP part: the safety checks every request passes, reading the request and sending
the answer. What each address answers is in the route table (webapp.py, routes.py and the feature
modules' ROUTES). It writes to a mod only through engine/edits.py: edits wait until Save, keep a backup,
and can be undone.
"""

import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import routes, webapp
from .registry import Request
from .webapp import state

__all__ = ["Handler", "serve", "state"]

open_project = routes.open_project


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype or "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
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
        host = (self.headers.get("Host") or "").lower()
        if host and host not in own:
            self._send(403, {"error": "This editor only answers requests sent to its own address."})
            return True
        if post:
            origin = self.headers.get("Origin")
            site = (self.headers.get("Sec-Fetch-Site") or "").lower()
            if (origin is not None and origin.lower() not in {"http://" + h for h in own}) or site in (
                "cross-site",
                "same-site",
            ):
                self._send(403, {"error": "Only the editor's own page can send changes."})
                return True
        return False

    def _answer(self, method, body):
        u = urlparse(self.path)
        r = webapp.find(method, u.path)
        p = state["project"]
        if r is None:
            # unknown address: with no mod open, GETs say so first (as they always have)
            if method == "GET" and p is None:
                return self._send(409, {"error": "no project open"})
            return self._send(404, {"error": "not found"})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self._send(*webapp.dispatch(r, Request(p=p, q=q, body=body, path=u.path)))

    def do_GET(self):
        if self._refused(post=False):
            return
        self._answer("GET", {})

    def do_POST(self):
        if self._refused(post=True):
            return
        # the goodbye beacon the browser sends as the tab closes can't be JSON; every other POST must be
        # (a page elsewhere can't send JSON without the browser asking this server first)
        if (
            urlparse(self.path).path != "/api/bye"
            and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json"
        ):
            return self._send(415, {"error": "Changes must be sent as JSON."})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = {}
        self._answer("POST", body if isinstance(body, dict) else {})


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


def serve(port, game, mod=None, browser=True, auto_stop=False):
    state["game"] = game
    if mod:
        routes.open_project(mod)
    try:
        httpd = Server(("127.0.0.1", port), Handler)
    except OSError:
        url = f"http://127.0.0.1:{port}/"
        print(f"The editor is already running. Opening it in the browser: {url}")
        if browser:
            webbrowser.open(url)
        time.sleep(3)
        return
    url = f"http://127.0.0.1:{port}/"
    print(f"Map editor running at {url}")
    print(
        "Close the browser tab when you're done; this window closes by itself shortly after."
        if auto_stop
        else "Close this window to stop it."
    )
    if browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    if auto_stop:
        threading.Thread(target=_watch_tabs, args=(httpd,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
