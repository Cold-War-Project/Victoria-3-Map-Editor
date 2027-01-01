"""Task 1.6: Built-in Workshop/game/app locks, atomic rollback saves, external-edit SHA-1 guard,
sub-second unique backups + LIFO rollback, Safe Copy (.git-free + unique id), and HTTP hardening."""

import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.request

import pytest

from engine import edits, locations, server, settings
from engine.project import Project, read_metadata


class _FakeProject:
    def __init__(self, mod, game=None):
        self.mod = mod
        self.game = game


def test_builtin_workshop_game_app_locks_and_sibling_no_false_lock(tmp_path, monkeypatch):
    """Empty settings.json auto-locks Steam Workshop (VDF + 529340 + symlinks), game dir, and app dir,
    without false-locking a sibling folder like 'MyMod copy'."""
    empty_settings = tmp_path / "empty_settings.json"
    empty_settings.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(settings, "FILE", str(empty_settings))

    game_root = tmp_path / "Victoria 3"
    game_dir = game_root / "game"
    game_dir.mkdir(parents=True)

    # 1. Steam Workshop 529340 path auto-locked even with empty settings
    ws_mod = tmp_path / "steamapps" / "workshop" / "content" / "529340" / "123456"
    ws_mod.mkdir(parents=True)
    ok, why = edits.editable(_FakeProject(str(ws_mod), str(game_dir)))
    assert ok is False and "workshop" in why.lower()

    # 2. VDF-discovered workshop root auto-locked
    vdf_ws = tmp_path / "CustomSteam" / "steamapps" / "workshop"
    vdf_mod = vdf_ws / "content" / "999999" / "modA"
    vdf_mod.mkdir(parents=True)
    monkeypatch.setattr(locations, "workshop_roots", lambda: [str(vdf_ws)])
    ok2, _ = edits.editable(_FakeProject(str(vdf_mod), str(game_dir)))
    assert ok2 is False

    # 3. Game install directory & parent auto-locked
    assert edits.editable(_FakeProject(str(game_dir), str(game_dir)))[0] is False
    assert edits.editable(_FakeProject(str(game_root), str(game_dir)))[0] is False

    # 4. App directory (settings.HERE) auto-locked
    assert edits.editable(_FakeProject(settings.HERE, str(game_dir)))[0] is False

    # 5. User protected folder 'MyMod' does NOT false-lock sibling 'MyMod copy'!
    my_mod = tmp_path / "MyMod"
    my_mod_copy = tmp_path / "MyMod copy"
    my_mod.mkdir()
    my_mod_copy.mkdir()
    empty_settings.write_text(json.dumps({"protected": [{"folder": str(my_mod)}]}), encoding="utf-8")
    assert edits.editable(_FakeProject(str(my_mod), str(game_dir)))[0] is False
    assert edits.editable(_FakeProject(str(my_mod_copy), str(game_dir))) == (True, "")


def test_mid_save_permission_error_triggers_immediate_byte_identical_rollback(mini_sandbox, monkeypatch):
    """If os.replace fails with PermissionError on file #2 of a multi-file save, file #1 is immediately
    restored byte-for-byte and no half-written mod or .tmp files remain."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    # Apply an edit that touches multiple files (move touches state_regions + history/states + pops + buildings)
    ws.apply({"op": "move", "provinces": ["x330000"], "to": "REGION_BETA", "pops": "share"})
    changed = ws.changed_files()
    assert len(changed) >= 2

    before_bytes = {f: open(f, "rb").read() for f in changed if os.path.isfile(f)}

    real_replace = os.replace
    calls = {"n": 0}

    def failing_replace(src, dst):
        if str(dst).startswith(os.path.abspath(mini_sandbox["mod"])):
            calls["n"] += 1
            if calls["n"] == 2:
                raise PermissionError("Simulated Windows file lock on file #2")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(edits.EditError, match="rolled back"):
        ws.save()

    # Verify byte-identical rollback of file #1 and zero leftover .vic3map.tmp files
    for f, orig in before_bytes.items():
        assert open(f, "rb").read() == orig
    for _root, _, fs in os.walk(mini_sandbox["mod"]):
        for fn in fs:
            assert not fn.endswith(".vic3map.tmp"), f"Leftover temp file: {fn}"


def test_startup_in_progress_recovery(mini_sandbox):
    """A backup left in status='in_progress' recovers original files cleanly on startup."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    ws.apply({"op": "terrain", "provinces": ["x110000"], "terrain": "hills"})
    res = ws.save()

    # Corrupt a file and mark backup manifest as 'in_progress' to simulate mid-save process kill
    target_rel = res["files"][0]
    target_abs = os.path.join(mini_sandbox["mod"], target_rel)
    open(target_abs, "wb").write(b"CORRUPTED_HALF_WRITE")
    mpath = os.path.join(res["backup"], "changes.json")
    manifest = json.load(open(mpath, encoding="utf-8"))
    manifest["status"] = "in_progress"
    json.dump(manifest, open(mpath, "w", encoding="utf-8"))

    recovered = edits.recover_incomplete_saves(mini_sandbox["mod"])
    assert len(recovered) == 1
    assert json.load(open(mpath, encoding="utf-8"))["status"] == "recovered"
    # If the file was newly created by that save, recovery removes it; if existed, restores original
    if manifest["files"][0].get("created"):
        assert not os.path.exists(target_abs)
    else:
        assert open(target_abs, "rb").read() != b"CORRUPTED_HALF_WRITE"


def test_external_disk_edit_sha1_refusal_and_rapid_lifo_backups(mini_sandbox):
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()

    # Rapid consecutive saves (<100ms apart) must get unique backup folders & strict LIFO undo
    ws.apply({"op": "move", "provinces": ["x330000"], "to": "REGION_BETA", "pops": "stay"})
    r1 = ws.save()
    ws.apply({"op": "move", "provinces": ["x330000"], "to": "STATE_ALPHA", "pops": "stay"})
    r2 = ws.save()
    assert r1["backup"] != r2["backup"]
    history = edits.saves(mini_sandbox["mod"])
    assert history[0]["saved"] == r2["saved"]
    assert history[1]["saved"] == r1["saved"]

    # External disk edit guard: edit a tracked file on disk after workspace loads it
    ws.apply({"op": "move", "provinces": ["x330000"], "to": "REGION_BETA", "pops": "stay"})
    sr_file = os.path.join(mini_sandbox["mod"], "map_data", "state_regions", "00_states.txt")
    with open(sr_file, "ab") as f:
        f.write(b"\n# external editor change\n")
    with pytest.raises(edits.EditError, match="changed on disk"):
        ws.save()


def test_safe_copy_strips_git_and_assigns_unique_id(mini_sandbox, tmp_path):
    from engine import routes

    # Put a fake .git directory inside mini_mod
    git_dir = os.path.join(mini_sandbox["mod"], ".git")
    os.makedirs(git_dir, exist_ok=True)
    open(os.path.join(git_dir, "HEAD"), "w").write("ref: refs/heads/main\n")

    dest_parent = tmp_path / "copied_mods"
    dest_parent.mkdir()
    job = routes.start_safe_copy(mini_sandbox["mod"], "My Safe Copy", str(dest_parent))
    # Wait up to 5s for async job to complete
    deadline = time.time() + 5
    while time.time() < deadline:
        st = routes.safe_copy_status(job["job_id"])
        if st["status"] in ("done", "error", "cancelled"):
            break
        time.sleep(0.05)
    st = routes.safe_copy_status(job["job_id"])
    assert st["status"] == "done", st
    copied_path = st["dest"]
    assert os.path.isdir(copied_path)
    assert not os.path.exists(os.path.join(copied_path, ".git"))
    meta = read_metadata(copied_path)
    assert meta["name"] == "My Safe Copy"
    assert meta["id"] != "mini.mod.fixture"
    assert meta["id"]


def test_http_hardening_no_get_bye_no_rst_20x_and_diff_validation(mini_sandbox, tmp_path):
    """GET /api/bye removed; 20x rapid 403/415 POSTs produce zero ConnectionResetError;
    /api/diff/?against=<non-mod> returns 400 JSON."""
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    old_proj, old_game, old_ws = server.state.get("project"), server.state.get("game"), server.state.get("ws")
    server.state["project"] = p
    server.state["game"] = mini_sandbox["game"]
    server.state["ws"] = None
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. GET /api/bye must NOT work (404)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/api/bye")
        r = c.getresponse()
        r.read()
        assert r.status == 404

        # 2. 20x rapid rejected POSTs (403 & 415 with payload) with ZERO ConnectionResetError!
        payload = json.dumps({"op": {"op": "terrain", "provinces": ["x110000"], "terrain": "hills"}}).encode() * 50
        for _ in range(20):
            req415 = urllib.request.Request(
                base + "/api/edit/op", data=payload, method="POST", headers={"Content-Type": "text/plain"}
            )
            with pytest.raises(urllib.error.HTTPError) as ei:
                urllib.request.urlopen(req415, timeout=10)
            assert ei.value.code == 415

            req403 = urllib.request.Request(
                base + "/api/edit/op",
                data=payload,
                method="POST",
                headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
            )
            with pytest.raises(urllib.error.HTTPError) as ei2:
                urllib.request.urlopen(req403, timeout=10)
            assert ei2.value.code == 403

        # 3. /api/diff/summary?against=<non-mod folder> returns 400 JSON
        not_a_mod = tmp_path / "not_a_mod"
        not_a_mod.mkdir()
        req_diff = urllib.request.Request(
            base + "/api/diff/summary?against=" + urllib.parse.quote(str(not_a_mod))
        )
        with pytest.raises(urllib.error.HTTPError) as ei3:
            urllib.request.urlopen(req_diff, timeout=10)
        assert ei3.value.code == 400
    finally:
        httpd.shutdown()
        server.state["project"] = old_proj
        server.state["game"] = old_game
        server.state["ws"] = old_ws
