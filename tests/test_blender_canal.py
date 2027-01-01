"""Task 1.7: Bundled & sanitized Blender canal generator tests."""

import os
import py_compile
import subprocess

import pytest

from engine import canal_ops, edits, settings, webapp
from engine.registry import Request


def test_bundled_canal_script_exists_compiles_and_is_sanitized():
    script = settings.CANAL_SCRIPT
    assert os.path.isfile(script)
    assert os.path.commonpath([os.path.abspath(settings.HERE), os.path.abspath(script)]) == os.path.abspath(
        settings.HERE
    )
    py_compile.compile(script, doraise=True)
    text = open(script, encoding="utf-8").read()
    assert "cwp_" not in text.lower()
    assert "VIC3MAP_ERROR: MISSING_IO_PDX_MESH" in text
    assert "VIC3MAP_ERROR: MISSING_KIEL_MATERIALS" in text


def test_canal_mesh_name_deterministic_and_no_cwp_hardcode():
    assert canal_ops.CanalOps.canal_mesh_name("st_lawrence") == "m_st_lawrence"
    assert canal_ops.CanalOps.canal_mesh_name("m_already") == "m_already"


def test_blender_status_route_and_missing_blender_error(mini_ws, monkeypatch):
    monkeypatch.setattr(canal_ops, "detect_blender", lambda: None)
    r = webapp.find("GET", "/api/blender/status")
    assert r is not None
    code, body, _ = webapp.dispatch(r, Request(None, {}, {}, "/api/blender/status"))
    assert code == 200
    assert body["script_exists"] is True
    assert body["ready"] is False
    assert body["executable"] is None

    with pytest.raises(edits.EditError, match="No Blender set up"):
        mini_ws._blender_mesh("my_canal", [(10, 10), (20, 20)], (15, 49), 1.5, 4)


def test_missing_kiel_mesh_clean_edit_error(mini_ws, monkeypatch, tmp_path):
    fake_exe = tmp_path / "blender.exe"
    fake_exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(canal_ops, "detect_blender", lambda: str(fake_exe))
    with pytest.raises(edits.EditError, match="Kiel canal mesh"):
        mini_ws._blender_mesh("my_canal", [(10, 10), (20, 20)], (15, 49), 1.5, 4)


def test_missing_io_pdx_mesh_structured_error(mini_sandbox, monkeypatch, tmp_path):
    from engine.project import Project

    fake_exe = tmp_path / "blender.exe"
    fake_exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(canal_ops, "detect_blender", lambda: str(fake_exe))
    kiel_rel = canal_ops.MODELS["kiel"][3]
    kiel_path = os.path.join(mini_sandbox["game"], kiel_rel)
    os.makedirs(os.path.dirname(kiel_path), exist_ok=True)
    with open(kiel_path, "wb") as f:
        f.write(b"fake-kiel-mesh")
    ws = edits.Workspace(Project(mini_sandbox["mod"], mini_sandbox["game"]))

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args[0],
            returncode=2,
            stdout="",
            stderr="VIC3MAP_ERROR: MISSING_IO_PDX_MESH: not installed",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(edits.EditError, match="io_pdx_mesh"):
        ws._blender_mesh("my_canal", [(10, 10), (20, 20)], (15, 49), 1.5, 4)
