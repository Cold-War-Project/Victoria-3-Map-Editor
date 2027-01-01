"""Task 1.9 / Gate 3: Ensure zero private dev leaks in tracked app, engine, web, manual, and README files."""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEAK_RE = re.compile(
    r"Claude|Ports\.md|\bcwp_|\bCWP\b|Cold War Project|F:\\Modding|\.\./Blender|2026-12-\d\d",
    re.I,
)
TARGETS = ["engine", "web", "manual", "map.py", "README.md", "pyproject.toml", "Open map editor.bat"]
EXTS = (".py", ".js", ".html", ".css", ".md", ".txt", ".toml", ".bat")


def test_no_private_leaks_in_tracked_code():
    hits = []
    for target in TARGETS:
        full = os.path.join(ROOT, target)
        if os.path.isfile(full):
            files = [full]
        elif os.path.isdir(full):
            files = [
                os.path.join(d, f)
                for d, _, fs in os.walk(full)
                for f in fs
                if f.endswith(EXTS)
            ]
        else:
            continue
        for fp in sorted(files):
            text = open(fp, encoding="utf-8", errors="replace").read()
            for lineno, line in enumerate(text.splitlines(), 1):
                if LEAK_RE.search(line):
                    rel = os.path.relpath(fp, ROOT).replace("\\", "/")
                    hits.append(f"{rel}:{lineno}: {line.strip()[:100]}")
    assert hits == [], "Private leaks found in tracked files:\n" + "\n".join(hits[:25])
