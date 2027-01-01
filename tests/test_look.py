"""Unified Light & Dark Studio Design System contrast & inline-color hygiene checks (Gate 4)."""

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
CSS = (WEB / "css" / "viewer.css").read_text(encoding="utf-8")


def theme_vars(selector_re):
    m = re.search(selector_re + r"\s*\{(.*?)\}", CSS, re.S)
    assert m, f"Missing CSS block for {selector_re}"
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", m.group(1))}


def lum(h):
    h = h.lstrip("#")
    c = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_light_theme_wcag_aa_contrast():
    v = theme_vars(r":root,\s*html\[data-theme=\"light\"\]")
    for k in ("--ink", "--ink-2", "--ink-3", "--accent", "--danger", "--warn", "--save"):
        assert contrast(v[k], v["--surface"]) >= 4.5, f"Light {k} vs --surface failed AA"
    assert contrast(v["--accent-ink"], v["--accent"]) >= 4.5
    assert contrast(v["--save-ink"], v["--save"]) >= 4.5


def test_dark_theme_wcag_aa_contrast():
    v = theme_vars(r"html\[data-theme=\"dark\"\]")
    for k in ("--ink", "--ink-2", "--ink-3", "--accent", "--danger", "--warn", "--save"):
        assert contrast(v[k], v["--surface"]) >= 4.5, f"Dark {k} vs --surface failed AA"
    assert contrast(v["--accent-ink"], v["--accent"]) >= 4.5
    assert contrast(v["--save-ink"], v["--save"]) >= 4.5


def test_inspector_uses_theme_variables():
    rule = re.search(r"aside\.inspector\s*\{(.*?)\}", CSS, re.S)
    assert rule
    body = rule.group(1)
    assert "var(--p-bg)" in body and "var(--p-text)" in body


def test_no_inline_color_styles():
    """Zero inline style='color:...' attributes in viewer.html or web/js/** so themes stay consistent."""
    pat = re.compile(r'style="[^"]*color\s*:', re.I)
    hits = []
    files = [WEB / "viewer.html"] + [
        Path(d) / f for d, _, fs in os.walk(WEB / "js") for f in fs if f.endswith(".js")
    ]
    for fp in files:
        text = fp.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            if pat.search(line):
                hits.append(f"{fp.relative_to(ROOT)}:{lineno}: {line.strip()[:90]}")
    assert not hits, "Inline style='color:...' found:\n" + "\n".join(hits)
