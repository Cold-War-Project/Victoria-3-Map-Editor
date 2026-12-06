"""The in-app guide (web/guide.html): its pictures exist, its page ids are unique, and every link to a guide
page, in the guide itself or in the screen's code, points at a page that exists."""

import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")


def guide_text():
    with open(os.path.join(WEB, "guide.html"), encoding="utf-8") as f:
        return f.read()


def page_ids():
    return re.findall(r'<section id="([^"]+)"', guide_text())


def test_page_ids_are_unique():
    ids = page_ids()
    assert len(ids) == len(set(ids))


def test_pictures_exist():
    pics = re.findall(r'src="/img/guide/([^"]+)"', guide_text())
    assert pics, "the guide has no pictures yet"
    missing = [p for p in pics if not os.path.isfile(os.path.join(WEB, "img", "guide", p))]
    assert not missing, "pictures missing (make them with tests/tools/make_guide_pictures.py): " + ", ".join(
        missing
    )


def test_every_picture_is_used():
    used = set(re.findall(r'src="/img/guide/([^"]+)"', guide_text()))
    have = {os.path.basename(p) for p in glob.glob(os.path.join(WEB, "img", "guide", "*.png"))}
    assert not have - used, "pictures no page uses: " + ", ".join(sorted(have - used))


def test_links_point_at_pages():
    ids = set(page_ids())
    wanted = set(re.findall(r'href="#(g-[\w-]+)"', guide_text()))
    for path in glob.glob(os.path.join(WEB, "**", "*.js"), recursive=True) + [
        os.path.join(WEB, "viewer.html")
    ]:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        wanted |= set(re.findall(r'guide: "(g-[\w-]+)"', text))
        wanted |= set(re.findall(r'data-guide="(g-[\w-]+)"', text))
        wanted |= set(re.findall(r'(?:tip|openGuide)\([^)]*?"(g-[\w-]+)"', text))
    assert not wanted - ids, "links to guide pages that don't exist: " + ", ".join(sorted(wanted - ids))
