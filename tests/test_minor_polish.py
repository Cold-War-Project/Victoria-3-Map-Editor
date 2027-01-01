"""Tests for Phase 0-1 minor polish items (drain order, recursive VFS, 400 validation,
symlink name protection, full external-edit SHA-1 guard, custom building keys, clean docstrings)."""

import http.client
import json
import os
import shutil
import threading
from http.server import ThreadingHTTPServer

import pytest

from engine import locations, pdx, server, settings
from engine.edits import EditError, Workspace, editable
from engine.project import Project


@pytest.fixture
def mini_server(mini_sandbox):
    """Spin up the real HTTP server bound to a temp copy of mini_mod."""
    old_state = dict(server.state)
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = Workspace(p)
    ws.replay()
    server.state.update(
        {
            "game": mini_sandbox["game"],
            "project": p,
            "ws": ws,
            "pmap_mutation_rev": 0,
            "pmap_sig": ws.pixel_sig(),
        }
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield port, p, ws
    finally:
        httpd.shutdown()
        httpd.server_close()
        server.state.clear()
        server.state.update(old_state)


def test_403_drains_body_before_sending_response(mini_server):
    port, _p, _ws = mini_server
    # Verify _refused drains BEFORE _send on cross-origin POST with a sizable payload
    payload = json.dumps({"op": "state_name", "pad": "x" * 65536}).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(
            "POST",
            "/api/edit",
            body=payload,
            headers={
                "Host": f"127.0.0.1:{port}",
                "Origin": "http://evil.example",
                "Content-Type": "application/json",
                "Content-Length": str(len(payload)),
            },
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 403
        assert "editor's own page" in data["error"]
    finally:
        conn.close()

    # Also verify call order directly on Handler._refused
    order = []

    class DummyHandler(server.Handler):
        def __init__(self):
            self.headers = {"Host": "evil.example:9999", "Content-Length": "10"}
            self.server = type("S", (), {"server_address": ("127.0.0.1", port)})()

        def _drain_body(self):
            order.append("drain")

        def _send(self, code, data, ctype="application/json"):
            order.append(("send", code))

    h = DummyHandler()
    assert h._refused(post=True) is True
    assert order == ["drain", ("send", 403)]


def test_vfs_folder_paths_recursive_and_localisation(mini_sandbox):
    mod_copy = mini_sandbox["mod"]
    p = Project(mod_copy, mini_sandbox["game"])
    base_dir = os.path.join(mod_copy, "localization", "english")
    nested = os.path.join(base_dir, "nested", "custom_l_english.yml")

    p.vfs = pdx.VFS(text_files={nested: 'l_english:\n STATE_ALPHA:0 "Nested Overlay Alpha"\n'})

    assert nested not in p.vfs.folder_paths(base_dir, ".yml", recursive=False)
    assert nested in p.vfs.folder_paths(base_dir, ".yml", recursive=True)
    assert nested in p.folder_files("localization/english", ".yml", recursive=True)

    p.reload_localisation("english")
    assert p.loc.get("STATE_ALPHA") == "Nested Overlay Alpha"


def test_bad_numeric_params_return_400(mini_server):
    port, _p, _ws = mini_server
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        # Bad /api/edit/port at parameter (non-numeric and wrong arity)
        for qs in ("state=STATE_ALPHA&at=abc,def", "state=STATE_ALPHA&at=1,2,3"):
            conn.request("GET", f"/api/edit/port?{qs}", headers={"Host": f"127.0.0.1:{port}"})
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 400
            assert "error" in body

        # Bad /api/find limit (non-numeric and < 1)
        for qs in ("q=alpha&limit=abc", "q=alpha&limit=0"):
            conn.request("GET", f"/api/find?{qs}", headers={"Host": f"127.0.0.1:{port}"})
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 400
            assert "error" in body

        # Bad POST /api/slivers max_px
        raw = json.dumps({"max_px": "notanint"}).encode("utf-8")
        conn.request(
            "POST",
            "/api/slivers",
            body=raw,
            headers={
                "Host": f"127.0.0.1:{port}",
                "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": "application/json",
                "Content-Length": str(len(raw)),
            },
        )
        resp = conn.getresponse()
        body = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 400
        assert "error" in body
    finally:
        conn.close()


def test_protected_name_blocks_symlink_alias(monkeypatch, mini_sandbox, tmp_path):
    mod_copy = str(tmp_path / "alias_mod")
    shutil.copytree(mini_sandbox["mod"], mod_copy)
    p = Project(mod_copy, mini_sandbox["game"])

    # Simulate alias_mod being a symlink pointing to a folder named "LockedMod"
    locked_real = str(tmp_path / "LockedMod")
    orig_realpath = os.path.realpath

    def fake_realpath(path):
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(mod_copy)):
            return locked_real
        return orig_realpath(path)

    monkeypatch.setattr(os.path, "realpath", fake_realpath)
    monkeypatch.setattr(locations, "protected", lambda: [{"name": "LockedMod", "why": "Locked by name."}])

    ok, msg = editable(p)
    assert ok is False
    assert "Locked by name." in msg


def test_external_edit_guard_blocks_created_text_and_binaries(monkeypatch, mini_sandbox, tmp_path):
    monkeypatch.setattr(settings, "BACKUPS", str(tmp_path / "backups"))
    game = mini_sandbox["game"]

    # 1. Externally created text file collides with mod_file() creation
    mod1 = str(tmp_path / "mod1")
    shutil.copytree(mini_sandbox["mod"], mod1)
    p1 = Project(mod1, game)
    ws1 = Workspace(p1)
    ws1.replay()
    new_rel = "common/defines/99_external_race.txt"
    mp = ws1.mod_file(new_rel)
    ws1.put(mp, "NGraphics = {\n\tCITY_TEST = 1\n}\n")
    os.makedirs(os.path.dirname(mp), exist_ok=True)
    with open(mp, "w", encoding="utf-8") as f:
        f.write("# Created externally while editor was open\n")
    with pytest.raises(EditError, match="changed on disk outside the editor"):
        ws1.save()
    res = ws1.save(force=True)
    assert "saved" in res

    # 2. Externally modified map_data/provinces.png collides with pixel save
    mod2 = str(tmp_path / "mod2")
    shutil.copytree(mini_sandbox["mod"], mod2)
    p2 = Project(mod2, game)
    ws2 = Workspace(p2)
    ws2.replay()
    pm = ws2.pm()
    pm[0, 0] = pm[0, 0] ^ 0x010101  # mutate one pixel
    png_path = os.path.join(mod2, "map_data", "provinces.png")
    if not os.path.isfile(png_path):
        shutil.copy2(os.path.join(game, "map_data", "provinces.png"), png_path)
    else:
        with open(png_path, "ab") as f:
            f.write(b"\x00")
    with pytest.raises(EditError, match="provinces.png"):
        ws2.save()
    res2 = ws2.save(force=True)
    assert "saved" in res2

    # 3. Externally modified binary file (spline_network.splnet) collides with bin_put save
    mod3 = str(tmp_path / "mod3")
    shutil.copytree(mini_sandbox["mod"], mod3)
    p3 = Project(mod3, game)
    ws3 = Workspace(p3)
    ws3.replay()
    spl_path = os.path.join(mod3, "gfx", "map", "spline_network", "spline_network.splnet")
    net, mp3 = ws3._splnet()
    assert os.path.normcase(mp3) == os.path.normcase(spl_path)
    ws3.bin_put(mp3, net.dump() + b"\x00")
    os.makedirs(os.path.dirname(spl_path), exist_ok=True)
    with open(spl_path, "ab") as f:
        f.write(b"EXTERNAL")
    with pytest.raises(EditError, match="spline_network.splnet"):
        ws3.save()
    res3 = ws3.save(force=True)
    assert "saved" in res3


def test_custom_non_building_prefix_keys_in_building_keys(mini_sandbox):
    mod_copy = mini_sandbox["mod"]
    bdir = os.path.join(mod_copy, "common", "buildings")
    os.makedirs(bdir, exist_ok=True)
    with open(os.path.join(bdir, "99_custom.txt"), "w", encoding="utf-8-sig") as f:
        f.write(
            "custom_factory = {\n"
            "\tbuilding_group = bg_manufacturing\n"
            "}\n"
            "INJECT:mod_plant = {\n"
            "\tbuilding_group = bg_manufacturing\n"
            "}\n"
        )
    p = Project(mod_copy, mini_sandbox["game"])
    ws = Workspace(p)
    bkeys = ws._building_keys()
    assert "custom_factory" in bkeys
    assert "mod_plant" in bkeys


def test_docstrings_scrubbed_clean():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "engine", "canal_ops.py"), encoding="utf-8") as f:
        assert "Tools/Blender" not in f.read()
    with open(os.path.join(root, "engine", "people_ops.py"), encoding="utf-8") as f:
        assert ". :" not in f.read().splitlines()[0]
    with open(os.path.join(root, "engine", "subdivide_ops.py"), encoding="utf-8") as f:
        assert "provinces ()" not in f.read()
    with open(os.path.join(root, "engine", "state_ops.py"), encoding="utf-8") as f:
        assert "number ()" not in f.read()
