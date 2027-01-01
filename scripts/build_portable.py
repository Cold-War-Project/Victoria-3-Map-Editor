"""Build the portable Windows ZIP distribution + SHA-256 checksum for Victoria 3 Map Editor v2.

Produces:
  - <out>/Victoria-3-Map-Editor-v2-portable.zip  (enforced <= 45 MB)
  - <out>/Victoria-3-Map-Editor-v2-portable.zip.sha256

The bundle carries embeddable Python 3.10 + numpy + Pillow, engine/ (including the bundled
engine/blender/make_path_canal.py), web/, manual/ (HTML + WebP + PDF), map.py, LICENSE,
READ ME FIRST.txt, and an inspectable minimized launcher (`Open Victoria 3 Map Editor.bat`).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP_NAME = "Victoria-3-Map-Editor-v2-portable.zip"
MAX_ZIP_BYTES = 45 * 1024 * 1024

LEAK_RE = re.compile(
    r"Claude|Ports\.md|\bcwp_|\bCWP\b|Cold War Project|F:\\Modding|\.\./Blender|2026-12-\d\d",
    re.I,
)
TEXT_EXTS = {".py", ".js", ".html", ".css", ".md", ".txt", ".bat", ".json"}

LAUNCHER_BAT = """@echo off
setlocal
rem Opens Victoria 3 Map Editor v2 in your web browser using its bundled offline Python.
rem Safe, plain-text launcher: no system Python needed, nothing installed outside this folder.
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
cd /d "%~dp0"
if not exist "logs" mkdir "logs"
if defined VIC3MAP_EXTRA_ARGS goto :run_inline
set "VIC3MAP_MINIMIZED=1"
start "Victoria 3 Map Editor" /min "%~dp0python\\python.exe" "%~dp0map.py" serve --auto-stop %*
exit /b 0
:run_inline
"%~dp0python\\python.exe" "%~dp0map.py" serve --auto-stop %VIC3MAP_EXTRA_ARGS% %*
if errorlevel 1 (
  echo.
  echo Victoria 3 Map Editor stopped with an error. Details were saved to logs\\editor.log.
  if not defined VIC3MAP_NO_PAUSE pause
  exit /b 1
)
"""

README_FIRST_TXT = """Victoria 3 Map Editor v2 — Portable Edition (Windows)
=====================================================

Quickstart (3 steps)
--------------------
1. Extract this entire ZIP into any normal folder (for example Desktop or Documents).
   Do NOT run directly from inside the ZIP preview.
2. Double-click "Open Victoria 3 Map Editor.bat".
   - If Windows SmartScreen says "Windows protected your PC", click "More info" -> "Run anyway".
   - A minimized console window starts in your taskbar and the editor opens in your browser.
   - If Victoria 3 is installed outside Steam (Xbox/MS Store or custom drive), paste your
     Victoria 3 "game" folder path in the First-Run Setup screen when prompted.
3. Click the "?" button in the top bar (or open manual\\index.html anytime offline) for the
   full illustrated manual, or open manual\\manual.pdf to print it.

Keeping Your Mods Safe
----------------------
- Victoria 3's game files, Steam Workshop folders, and this editor's own folder are
  automatically write-protected.
- Use "Safe Copy..." on the Landing Screen to make an editable copy of any mod first.
- Nothing is written to your mod until you open "3. Review & Save" and click "Save to mod".
- Every save creates a timestamped backup in the backups\\ folder with sequential LIFO undo.
- To close the editor cleanly, open Settings (gear icon) and click "Stop editor", or close
  the browser tab.

Paradox Disclaimer
------------------
No Paradox Interactive files are included in this package. The editor reads Victoria 3's files
from your own copy of the game and never modifies them. This project is not made, endorsed, or
supported by Paradox Interactive.

Uninstall
---------
Delete this folder. Nothing is written to the Windows Registry or your system Python.
"""


def find_embeddable_python(explicit: str | None = None) -> Path:
    """Locate the embeddable Python + numpy + Pillow runtime folder without hardcoding personal paths."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_py = os.environ.get("VIC3MAP_PORTABLE_PYTHON")
    if env_py:
        candidates.append(Path(env_py))
    # Sibling publishing directory layout (relative to repo root)
    candidates.append(
        ROOT.parent / "Map editor - publishing" / "portable" / "Victoria 3 Map Editor" / "python"
    )
    candidates.append(ROOT / "portable_python")

    for cand in candidates:
        if (cand / "python.exe").is_file():
            return cand.resolve()
    searched = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"Embeddable Python runtime not found (looked in: {searched}). "
        "Pass --python-dir <path> or set VIC3MAP_PORTABLE_PYTHON."
    )


def _ignore_runtime(_dirpath: str, names: list[str]) -> set[str]:
    drop = {"__pycache__", ".pytest_cache", ".ruff_cache", ".git", "tests", "testing"}
    out = set()
    for n in names:
        if n in drop or n.endswith((".pyc", ".pyo", ".pyi")):
            out.add(n)
    return out


def _copy_python(src: Path, dst: Path) -> None:
    """Copy embeddable Python while trimming test suites and bytecode caches to stay <= 45 MB."""

    def ignore_py(dirpath: str, names: list[str]) -> set[str]:
        rel = Path(dirpath).relative_to(src).as_posix().lower()
        out = set()
        for n in names:
            nl = n.lower()
            if n == "__pycache__" or nl.endswith((".pyc", ".pyo", ".pyi")):
                out.add(n)
            elif "site-packages/" in rel and nl in ("tests", "testing", "benchmarks"):
                out.add(n)
            elif rel.endswith("numpy") and nl in ("tests", "f2py", "doc", "distutils"):
                out.add(n)
        return out

    shutil.copytree(src, dst, ignore=ignore_py)
    # Ensure embeddable Python's ._pth includes parent app root ("..") so `import engine` works
    for pth in dst.glob("python*._pth"):
        lines = [ln.strip() for ln in pth.read_text(encoding="utf-8").splitlines() if ln.strip()]
        cleaned = [ln for ln in lines if ln.lower() != r"..\app"]
        if ".." not in cleaned:
            cleaned.append("..")
        pth.write_text("\n".join(cleaned) + "\n", encoding="utf-8", newline="\n")


def _scan_staged_for_leaks(stage_root: Path) -> None:
    hits: list[str] = []
    for path in stage_root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(stage_root).as_posix()
        if rel.startswith("python/"):
            continue
        if path.suffix.lower() not in TEXT_EXTS:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if LEAK_RE.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:100]}")
    if hits:
        raise AssertionError("Private leaks found in portable bundle:\n" + "\n".join(hits[:20]))


def build_portable(out_dir: Path, python_dir: str | None = None) -> tuple[Path, Path, int]:
    """Build Victoria-3-Map-Editor-v2-portable.zip and its .sha256 file in out_dir."""
    py_src = find_embeddable_python(python_dir)
    manual_idx = ROOT / "manual" / "index.html"
    manual_pdf = ROOT / "manual" / "manual.pdf"
    canal_script = ROOT / "engine" / "blender" / "make_path_canal.py"
    if not manual_idx.is_file() or not manual_pdf.is_file():
        raise FileNotFoundError("manual/index.html or manual/manual.pdf missing. Run make_manual.py first.")
    if not canal_script.is_file():
        raise FileNotFoundError("Bundled engine/blender/make_path_canal.py is missing.")

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / ZIP_NAME
    sha_path = out_dir / f"{ZIP_NAME}.sha256"

    with tempfile.TemporaryDirectory(prefix="vic3map_portable_stage_") as td:
        bundle_dir = Path(td) / "Victoria 3 Map Editor"
        bundle_dir.mkdir(parents=True, exist_ok=True)

        _copy_python(py_src, bundle_dir / "python")
        shutil.copytree(ROOT / "engine", bundle_dir / "engine", ignore=_ignore_runtime)
        shutil.copytree(ROOT / "web", bundle_dir / "web", ignore=_ignore_runtime)
        shutil.copytree(ROOT / "manual", bundle_dir / "manual", ignore=_ignore_runtime)
        shutil.copy2(ROOT / "map.py", bundle_dir / "map.py")
        if (ROOT / "LICENSE").is_file():
            shutil.copy2(ROOT / "LICENSE", bundle_dir / "LICENSE")

        (bundle_dir / "Open Victoria 3 Map Editor.bat").write_text(
            LAUNCHER_BAT.replace("\n", "\r\n"), encoding="ascii"
        )
        (bundle_dir / "READ ME FIRST.txt").write_text(
            README_FIRST_TXT.replace("\n", "\r\n"), encoding="utf-8"
        )

        _scan_staged_for_leaks(bundle_dir)

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for item in sorted(bundle_dir.rglob("*")):
                if item.is_file():
                    arcname = item.relative_to(Path(td)).as_posix()
                    zf.write(item, arcname)

    size_bytes = zip_path.stat().st_size
    if size_bytes > MAX_ZIP_BYTES:
        raise AssertionError(
            f"Portable ZIP exceeds 45 MB limit: {size_bytes / (1024 * 1024):.2f} MB > 45.00 MB"
        )

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    sha_path.write_text(f"{digest}  {ZIP_NAME}\n", encoding="utf-8", newline="\n")
    return zip_path, sha_path, size_bytes


def main():
    ap = argparse.ArgumentParser(description="Build the portable Windows ZIP for Victoria 3 Map Editor v2.")
    ap.add_argument("--out", default=str(ROOT / "dist"), help="Output directory (default: dist/)")
    ap.add_argument("--python-dir", default=None, help="Path to embeddable Python + numpy + Pillow folder")
    args = ap.parse_args()

    zip_path, sha_path, size_bytes = build_portable(Path(args.out), python_dir=args.python_dir)
    print(f"Built {zip_path} ({size_bytes / (1024 * 1024):.2f} MB)")
    print(f"SHA-256 written to {sha_path}")


if __name__ == "__main__":
    main()
