"""Shared test set-up.

Safety: the tests never write to the sandbox mod, the team mod or the game. Edits stay in memory
(Workspace.files); the save tests use a throw-away mod in a temporary folder; backups, test cards, unsaved
edit lists and settings all point into temporary folders while the tests run. At the end of the run the
sandbox's files are compared with how they were at the start, and the run fails if anything changed.

Sandbox tests (marked `sandbox`) need the game and the "CWP Map Sandbox" mod; they are skipped when either is
missing. Golden files were recorded from a known state of the sandbox: if the sandbox changes, they fail
with a message saying how to record them again.
"""

import json
import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import paths  # noqa: E402

SANDBOX = paths.sandbox()
GAME = paths.game()
HAVE_SANDBOX = bool(SANDBOX and GAME and os.path.isdir(SANDBOX) and os.path.isdir(GAME))


def pytest_addoption(parser):
    parser.addoption(
        "--update-golden", action="store_true", help="record the golden files again from the current code"
    )


def pytest_collection_modifyitems(config, items):
    if HAVE_SANDBOX:
        return
    skip = pytest.mark.skip(reason="needs the game and the CWP Map Sandbox mod")
    for item in items:
        if "sandbox" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def update_golden(request):
    return request.config.getoption("--update-golden")


@pytest.fixture(scope="session")
def tmp_root(tmp_path_factory):
    return tmp_path_factory.mktemp("vic3map")


@pytest.fixture(scope="session", autouse=True)
def isolated(tmp_root):
    """Point every place the editor writes to into a temporary folder, and fix randomness."""
    mp = pytest.MonkeyPatch()
    naming_file = tmp_root / "settings.json"
    with open(os.path.join(ROOT, "tests", "data", "naming_settings.json"), encoding="utf-8") as f:
        d = json.load(f)
    if SANDBOX:
        d["mod_naming"] = {os.path.normcase(os.path.abspath(SANDBOX)): d["mod_naming"]["<SANDBOX>"]}
    naming_file.write_text(json.dumps(d), encoding="utf-8")
    for target, value in paths.write_targets(tmp_root, str(naming_file)):
        mp.setattr(target, value, raising=True)
    real_rng = np.random.default_rng
    mp.setattr(np.random, "default_rng", lambda seed=None: real_rng(12345 if seed is None else seed))
    yield
    mp.undo()


@pytest.fixture(scope="session", autouse=True)
def sandbox_untouched():
    """Fail the run if any file in the sandbox mod changed while the tests ran."""
    before = paths.tree_stamp(SANDBOX) if HAVE_SANDBOX else None
    yield
    if before is not None:
        after = paths.tree_stamp(SANDBOX)
        changed = sorted(set(before.items()) ^ set(after.items()))
        assert not changed, f"The tests changed the sandbox mod: {changed[:5]}"


@pytest.fixture(scope="session")
def project():
    if not HAVE_SANDBOX:
        pytest.skip("needs the game and the CWP Map Sandbox mod")
    from engine.project import Project

    return Project(SANDBOX, GAME)


@pytest.fixture(scope="session")
def ws(project):
    from engine import edits

    w = edits.Workspace(project)
    w.replay()
    return w


@pytest.fixture
def clean_ws(ws):
    ws.discard()
    yield ws
    ws.discard()


MINI_FIXTURES_DIR = os.path.join(ROOT, "tests", "fixtures")
MINI_GAME = os.path.join(MINI_FIXTURES_DIR, "mini_game")
MINI_MOD = os.path.join(MINI_FIXTURES_DIR, "mini_mod")
MINI_SUBMOD = os.path.join(MINI_FIXTURES_DIR, "mini_submod")


@pytest.fixture
def mini_sandbox(tmp_path):
    """Writable throw-away copy of mini_mod + mini_game + mini_submod (zero Victoria 3 install needed)."""
    import shutil

    game = tmp_path / "mini_game"
    mod = tmp_path / "mini_mod"
    submod = tmp_path / "mini_submod"
    shutil.copytree(MINI_GAME, game)
    shutil.copytree(MINI_MOD, mod)
    shutil.copytree(MINI_SUBMOD, submod)
    return {"game": str(game), "mod": str(mod), "submod": str(submod)}


@pytest.fixture
def mini_project(mini_sandbox):
    """Fresh Project on the 128x64 synthetic mini_mod (zero Victoria 3 install needed)."""
    from engine.project import Project

    return Project(mini_sandbox["mod"], mini_sandbox["game"])


@pytest.fixture
def mini_ws(mini_project):
    """Fresh Workspace on mini_project, already replayed."""
    from engine import edits

    w = edits.Workspace(mini_project)
    w.replay()
    return w


def launch_browser(pw):
    """Launch headless Chromium, falling back to installed Edge/Chrome if ms-playwright cache is absent."""
    try:
        return pw.chromium.launch()
    except Exception:
        for ch in ("msedge", "chrome"):
            try:
                return pw.chromium.launch(channel=ch, args=["--disable-gpu"])
            except Exception:
                continue
        raise
