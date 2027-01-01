"""Browser: the mouse tools on the map (core/tools.js). Drag to move the map; in Edit mode, draw a box to select
provinces (a banner on the map says so); Esc first stops the box tool, then clears the selection. Nothing is
edited, and the page ends with nothing selected."""

import pytest

from tests.test_browser import VIEW, Driver, server  # noqa: F401 - server is a fixture

pytestmark = [pytest.mark.sandbox, pytest.mark.browser]


def test_map_tools(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    from tests.conftest import launch_browser

    with sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport=VIEW, device_scale_factor=1)
            page.add_init_script("localStorage.setItem('editMode', 'tools')")  # these tests use the boxes under All tools
            d = Driver(page)
            d.open(server + "/")
            box = page.locator("#map").bounding_box()
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

            # drag: the map moves, and no province gets picked
            before = d.canvas()
            page.mouse.move(cx, cy)
            page.mouse.down()
            page.mouse.move(cx + 60, cy + 30, steps=5)
            page.mouse.up()
            d.settle()
            assert d.canvas() != before

            # Edit mode, box select around Brandenburg
            page.click("#cmdBtn")
            page.fill("#search", "Brandenburg")
            d.settle()
            page.press("#search", "Enter")
            d.settle()
            page.keyboard.press("Escape")  # dismiss selection highlight
            d.settle()
            d.click("#edSelBox")
            assert "Box select" in page.inner_text("#mapbanner")
            page.mouse.move(cx - 120, cy - 120)  # big enough to hold whole provinces (half inside is enough)
            page.mouse.down()
            page.mouse.move(cx + 120, cy + 120, steps=5)
            page.mouse.up()
            d.settle()
            text = page.inner_text("#edSelBar")
            assert "province" in text and "Nothing selected" not in text, text

            # Esc, one step at a time: first the box tool stops, then the selection goes
            page.keyboard.press("Escape")
            d.settle()
            assert not page.is_visible("#mapbanner")
            assert "Nothing selected" not in page.inner_text("#edSelBar")
            page.keyboard.press("Escape")
            d.settle()
            assert "Nothing selected yet." in page.inner_text("#panel")
            assert d.errors == []
        finally:
            browser.close()
