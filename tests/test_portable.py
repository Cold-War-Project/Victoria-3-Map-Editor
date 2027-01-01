"""Gate 8 — Clean-Room Portable Packaging, Wheel Integrity, Auto-Port & Non-Steam Onboarding Tests.

Verifies:
1. Wheel build (`pyproject.toml`) includes `map.py`, `engine/blender/make_path_canal.py`, `web/`, and `manual/`,
   and resolving `settings.WEB`, `settings.MANUAL`, `settings.CANAL_SCRIPT` from the extracted wheel works.
2. Auto-selecting a free port when default port is occupied by another program (and failing on explicit --port).
3. Fatal startup error logging to `logs/editor.log` + Win32 `MessageBoxW` guard when stderr is None.
4. `scripts/build_portable.py` produces a <= 45 MB Windows ZIP + matching `.sha256` with zero leaks/caches,
   and clean-room execution (system Python stripped from PATH, no Steam registry, no `settings.json`)
   launches via `Open Victoria 3 Map Editor.bat`, logs to `logs/editor.log`, shows First-Run Game Folder
   Setup (zero 404 hang), picks `mini_game`, opens `mini_mod`, loads map + terrain + non-modal manual tab,
   completes edit + discard, and exits cleanly via `Stop editor`.
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from engine import server, settings
from tests.conftest import MINI_GAME, MINI_MOD, launch_browser

playwright = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]


def test_wheel_packaging_includes_web_manual_and_blender(tmp_path):
    """Verify pyproject.toml setuptools build includes map.py, engine/blender/, web/, and manual/,
    and that engine/settings.py resolves WEB, MANUAL, and CANAL_SCRIPT cleanly from the built layout."""
    from setuptools import Distribution
    from setuptools.config.pyprojecttoml import apply_configuration

    build_lib = tmp_path / "build_lib"
    old_cwd = os.getcwd()
    try:
        os.chdir(ROOT)
        dist = Distribution({"script_name": "setup.py"})
        apply_configuration(dist, ROOT / "pyproject.toml")
        cmd = dist.get_command_obj("build_py")
        cmd.build_lib = str(build_lib)
        cmd.ensure_finalized()
        cmd.run()
    finally:
        os.chdir(old_cwd)

    names = {p.relative_to(build_lib).as_posix() for p in build_lib.rglob("*") if p.is_file()}
    required = [
        "map.py",
        "engine/settings.py",
        "engine/blender/make_path_canal.py",
        "web/viewer.html",
        "web/css/viewer.css",
        "web/js/main.js",
        "web/js/features/city-layout.js",
        "manual/index.html",
        "manual/manual.pdf",
        "manual/manifest.json",
    ]
    missing = [r for r in required if r not in names]
    assert not missing, f"Missing files in built wheel payload: {missing}"
    assert any(n.startswith("manual/img/") and n.endswith(".webp") for n in names), "No WebP plates in package"

    # Import settings.py from a simulated site-packages root and confirm read-only assets vs writable DATA_DIR
    site_pkg = tmp_path / "venv" / "Lib" / "site-packages"
    shutil.copytree(build_lib, site_pkg)
    user_data = tmp_path / "user_local_appdata"
    old_data_env = os.environ.get("VIC3MAP_DATA_DIR")
    old_local = os.environ.get("LOCALAPPDATA")
    os.environ.pop("VIC3MAP_DATA_DIR", None)
    os.environ["LOCALAPPDATA"] = str(user_data)
    try:
        spec = importlib.util.spec_from_file_location("_wheel_settings", site_pkg / "engine" / "settings.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert os.path.isfile(os.path.join(mod.WEB, "viewer.html"))
        assert os.path.isfile(os.path.join(mod.MANUAL, "index.html"))
        assert os.path.isfile(mod.CANAL_SCRIPT)
        # Writable user data must NOT live inside site-packages/
        assert "site-packages" not in mod.DATA_DIR.lower()
        assert "site-packages" not in mod.FILE.lower()
        mod.put("wheel_probe", True)
        assert mod.get("wheel_probe") is True
        assert not (site_pkg / "settings.json").exists()
    finally:
        if old_data_env is not None:
            os.environ["VIC3MAP_DATA_DIR"] = old_data_env
        if old_local is not None:
            os.environ["LOCALAPPDATA"] = old_local
        else:
            os.environ.pop("LOCALAPPDATA", None)

    # Also verify a real .whl build if wheel/bdist_wheel is available in this environment
    if importlib.util.find_spec("wheel") is not None:
        wheel_dir = tmp_path / "wheels"
        wheel_dir.mkdir()
        res = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--no-build-isolation",
                "--wheel-dir",
                str(wheel_dir),
                str(ROOT),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res.returncode == 0, f"pip wheel failed:\n{res.stdout}\n{res.stderr}"
        wheels = list(wheel_dir.glob("vic3map-*.whl"))
        assert len(wheels) == 1
        with zipfile.ZipFile(wheels[0]) as zf:
            whl_names = set(zf.namelist())
        assert not [r for r in required if r not in whl_names]


def test_auto_select_free_port_when_default_busy():
    """When default port is taken by another program, _bind_server auto-selects a free port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    busy_port = sock.getsockname()[1]
    try:
        httpd = server._bind_server(busy_port, browser=False, explicit_port=False)
        assert httpd is not None
        actual = httpd.server_address[1]
        assert actual != busy_port
        httpd.server_close()

        # Explicit --port on an occupied port still fails cleanly
        with pytest.raises(SystemExit) as exc:
            server._bind_server(busy_port, browser=False, explicit_port=True)
        assert exc.value.code == 1
    finally:
        sock.close()


def test_fatal_startup_alert_logs_and_invokes_messageboxw(tmp_path, monkeypatch):
    """Forced fatal error logs to logs/editor.log and calls Win32 MessageBoxW when stderr is None."""
    import map as map_cli

    log_dir = tmp_path / "logs"
    monkeypatch.setattr(settings, "LOGS", str(log_dir))
    # Reset root logger handlers so _setup_logging attaches our fresh temp editor.log
    root_log = logging.getLogger()
    old_handlers = list(root_log.handlers)
    for h in old_handlers:
        root_log.removeHandler(h)
    try:
        map_cli._setup_logging()
        called = []
        if sys.platform == "win32":
            import ctypes

            fake_user32 = type("_U32", (), {"MessageBoxW": staticmethod(lambda *a: called.append(a))})()
            fake_windll = type("_WD", (), {"user32": fake_user32})()
            monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)
            monkeypatch.setattr(sys, "stderr", None)

        map_cli._fatal_alert("Startup failed", "Simulated fatal crash for Gate 8")
        for h in list(root_log.handlers):
            h.flush()
            h.close()
            root_log.removeHandler(h)
        log_file = log_dir / "editor.log"
        assert log_file.is_file()
        assert "Simulated fatal crash for Gate 8" in log_file.read_text(encoding="utf-8")
        if sys.platform == "win32":
            assert len(called) == 1
            assert called[0][1] == "Simulated fatal crash for Gate 8"
    finally:
        for h in list(root_log.handlers):
            root_log.removeHandler(h)
        for h in old_handlers:
            root_log.addHandler(h)


def test_portable_zip_clean_room_onboarding_and_stop(tmp_path):
    """Gate 8 full clean-room portable ZIP test:
    - builds <= 45 MB ZIP + SHA-256
    - strips system Python from PATH, no Steam registry, no settings.json
    - launches via Open Victoria 3 Map Editor.bat logging to logs/editor.log
    - completes First-Run Setup -> opens mod -> loads map + terrain + non-modal manual tab
    - completes edit + discard -> exits cleanly via Stop editor.
    """
    if sys.platform != "win32":
        pytest.skip("Windows portable .bat test runs on Windows only")

    from scripts.build_portable import MAX_ZIP_BYTES, build_portable, find_embeddable_python

    try:
        find_embeddable_python()
    except FileNotFoundError:
        pytest.skip("Embeddable Python runtime not present on this runner")

    dist_dir = tmp_path / "dist"
    zip_path, sha_path, size_bytes = build_portable(dist_dir)
    assert size_bytes <= MAX_ZIP_BYTES, f"Portable ZIP too large: {size_bytes:,} bytes"

    # Verify SHA-256 checksum matches exactly
    sha_line = sha_path.read_text(encoding="utf-8").strip()
    expected_hash = sha_line.split()[0]
    actual_hash = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    assert expected_hash == actual_hash

    # Audit ZIP contents
    with zipfile.ZipFile(zip_path) as zf:
        entries = set(zf.namelist())
    prefix = "Victoria 3 Map Editor/"
    for req in (
        "Open Victoria 3 Map Editor.bat",
        "READ ME FIRST.txt",
        "map.py",
        "python/python.exe",
        "engine/blender/make_path_canal.py",
        "web/viewer.html",
        "manual/index.html",
        "manual/manual.pdf",
    ):
        assert (prefix + req) in entries, f"Missing {req} in portable ZIP"
    assert not any(e.endswith("settings.json") for e in entries)
    assert not any("/__pycache__/" in e for e in entries)
    assert not any(e.startswith(prefix + "tests/") for e in entries)

    # Extract to a fresh clean-room folder whose path includes BOTH spaces AND parentheses
    extract_root = tmp_path / "My Mods (v2) Clean Room"
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extract_root)
    app_dir = extract_root / "Victoria 3 Map Editor"

    # Prepare isolated mini_game & mini_mod outside Steam
    v3_data = tmp_path / "v3_data"
    game_dir = v3_data / "mini_game"
    mods_dir = v3_data / "mods"
    mod_dir = mods_dir / "mini_mod"
    shutil.copytree(MINI_GAME, game_dir)
    shutil.copytree(MINI_MOD, mod_dir)

    fake_home = tmp_path / "empty_home"
    (fake_home / "AppData" / "Roaming").mkdir(parents=True)
    (fake_home / "AppData" / "Local").mkdir(parents=True)

    # Scrubbed clean-room environment: ZERO system Python on PATH, broken Steam/game path
    win_dir = os.environ.get("SystemRoot", r"C:\Windows")
    clean_env = {
        "SystemRoot": win_dir,
        "ComSpec": os.path.join(win_dir, "System32", "cmd.exe"),
        "PATH": f"{win_dir}\\System32;{win_dir}",
        "TEMP": str(tmp_path),
        "TMP": str(tmp_path),
        "USERPROFILE": str(fake_home),
        "HOMEDRIVE": fake_home.drive,
        "HOMEPATH": str(fake_home)[len(fake_home.drive) :],
        "APPDATA": str(fake_home / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(fake_home / "AppData" / "Local"),
        # Simulate non-Steam machine where auto-detection finds no valid game dir
        "VIC3MAP_NO_STEAM": "1",
        "VIC3MAP_MOD_FOLDER": str(mods_dir),
        "VIC3MAP_EXTRA_ARGS": "--no-browser --port 0",
        "VIC3MAP_NO_PAUSE": "1",
    }

    proc = subprocess.Popen(
        [clean_env["ComSpec"], "/c", str(app_dir / "Open Victoria 3 Map Editor.bat")],
        cwd=str(app_dir),
        env=clean_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = None
    output_lines = []
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue
            output_lines.append(line.rstrip())
            m = re.search(r"(http://127\.0\.0\.1:\d+)", line)
            if m:
                base_url = m.group(1)
                break
        assert base_url, "Portable .bat did not start server cleanly. Output:\n" + "\n".join(output_lines)

        # Verify logs/editor.log was written
        log_file = app_dir / "logs" / "editor.log"
        assert log_file.is_file(), "Portable launch did not write logs/editor.log"
        assert base_url in log_file.read_text(encoding="utf-8")

        with playwright.sync_playwright() as p:
            browser = launch_browser(p)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))

            # 1. Open app -> First-Run Game Folder Setup must appear cleanly (zero 404 hang!)
            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_selector("#firstRunBox:not([hidden])", timeout=15000)

            # 2. Configure Victoria 3 game folder -> Landing screen loads mods
            page.fill("#firstRunGame", str(game_dir))
            page.click("#firstRunSave")
            page.wait_for_selector("#firstRunBox", state="hidden", timeout=10000)
            page.wait_for_selector("#modlist button", timeout=10000)

            # 3. Open mini_mod -> Map loads cleanly
            page.locator("#modlist button").first.click()
            page.wait_for_function("() => !!document.body.dataset.loaded", timeout=20000)
            page.wait_for_function("() => document.body.dataset.bordersReady !== '0'", timeout=15000)

            # 4. Switch to Terrain mode -> verify terrain loads with zero errors
            page.click('#modes [data-mode="terrain"]')
            page.wait_for_timeout(350)

            # 5. Open Manual in a real new browser tab -> verify non-modal manual loads cleanly
            with context.expect_page(timeout=10000) as new_tab_info:
                page.click("#guidebtn")
            manual_page = new_tab_info.value
            manual_page.wait_for_load_state("load")
            assert "/manual/index.html" in manual_page.url
            imgs_ok = manual_page.evaluate(
                "() => Array.from(document.querySelectorAll('img')).every(i => i.complete && i.naturalWidth > 0)"
            )
            assert imgs_ok, "Manual images failed to load from portable server"
            manual_page.close()

            # 6. Complete an edit + discard cleanly
            edit_count = page.evaluate(
                """async () => {
                    const { S } = await import('/js/core/store.js');
                    const { editSend } = await import('/js/edit/send.js');
                    const aIdx = S.D.states.findIndex(s => s.key === 'STATE_ALPHA');
                    const bKey = S.D.states.find(s => s.key === 'REGION_BETA')?.key;
                    const provs = [];
                    for (let k = 0; k < S.D.provinces.length; k++) {
                        if (S.D.pstate[k] === aIdx) provs.push(S.D.provinces[k]);
                    }
                    await editSend('op', { op: { op: 'move', provinces: [provs[0]], to: bKey, pops: 'share' } });
                    const afterAdd = (S.ES && S.ES.edits) ? S.ES.edits.length : 0;
                    await editSend('discard', {});
                    const afterDiscard = (S.ES && S.ES.edits) ? S.ES.edits.length : -1;
                    return { afterAdd, afterDiscard };
                }"""
            )
            assert edit_count == {"afterAdd": 1, "afterDiscard": 0}
            assert not errors, f"Console/page errors in clean-room portable run: {errors}"

            # 7. Exit cleanly via in-app Stop editor
            page.click("#setbtn")
            page.wait_for_selector("#setmodal[open]", timeout=5000)
            page.click("#stopAppBtn")
            page.wait_for_selector("#appdialog[open]", timeout=5000)
            page.locator('#appdialog button:has-text("Stop editor")').click()
            page.wait_for_timeout(400)
            browser.close()

        # Verify portable server process exited cleanly
        rc = proc.wait(timeout=12)
        assert rc == 0, f"Portable server exited with non-zero code {rc}"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
