"""The illustrated manual (manual/index.html) and legacy /guide.html redirect:
checks unique IDs, every guide link in web/ resolves cleanly, and /guide.html redirects to /manual/index.html."""

import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
MANUAL = os.path.join(ROOT, "manual")


def manual_text():
    with open(os.path.join(MANUAL, "index.html"), encoding="utf-8") as f:
        return f.read()


def section_ids():
    return re.findall(r'\bid="([^"]+)"', manual_text())


def test_page_ids_are_unique():
    ids = section_ids()
    assert len(ids) == len(set(ids))


def test_guide_redirect_exists():
    with open(os.path.join(WEB, "guide.html"), encoding="utf-8") as f:
        txt = f.read()
    assert "/manual/index.html" in txt


def test_pictures_exist():
    pics = re.findall(r'src="\./img/([^"]+)"', manual_text())
    assert pics, "the manual has no pictures yet"
    missing = [p for p in pics if not os.path.isfile(os.path.join(MANUAL, "img", p))]
    assert not missing, "pictures missing (make them with tests/tools/make_manual.py): " + ", ".join(missing)


def test_every_picture_is_used():
    used = set(re.findall(r'src="\./img/([^"]+)"', manual_text()))
    have = {os.path.basename(p) for p in glob.glob(os.path.join(MANUAL, "img", "*.webp"))}
    assert not have - used, "pictures no page uses: " + ", ".join(sorted(have - used))


def test_links_point_at_pages():
    ids = set(section_ids())
    wanted = set(re.findall(r'href="#(g-[\w-]+)"', manual_text()))
    for path in glob.glob(os.path.join(WEB, "**", "*.js"), recursive=True) + [
        os.path.join(WEB, "viewer.html")
    ]:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        wanted |= set(re.findall(r'guide:\s*"(g-[\w-]+)"', text))
        wanted |= set(re.findall(r'data-guide="(g-[\w-]+)"', text))
        wanted |= set(re.findall(r'(?:tip|openGuide)\([^)]*?"(g-[\w-]+)"', text))
    assert not wanted - ids, "links to manual sections that don't exist: " + ", ".join(sorted(wanted - ids))


def test_flow_guide_links_exist():
    """Every 'More in the guide' link of a question flow points at a manual section, and quickstart exists."""
    ids = set(section_ids())
    wanted = set()
    for path in glob.glob(os.path.join(WEB, "js", "flows", "*.js")):
        with open(path, encoding="utf-8") as f:
            wanted |= set(re.findall(r'guide:\s*"(g-[\w-]+)"', f.read()))
    assert wanted, "the flows name no guide pages"
    assert not wanted - ids, "flows link to guide pages that don't exist: " + ", ".join(sorted(wanted - ids))
    assert 'id="g-first-change"' in manual_text()
