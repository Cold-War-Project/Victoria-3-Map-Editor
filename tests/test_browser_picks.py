"""Browser: the "Pick on map" buttons of the Edit panel (edit/picks.js, edit/picker.js). A Pick button waits for
the next click on the map, with a banner on the map saying what to click; that click fills in the field instead
of selecting a province. Esc or Cancel stops a pick. Nothing is edited."""

import pytest

from tests.test_browser import VIEW, Driver, server  # noqa: F401 - server is a fixture

pytestmark = [pytest.mark.sandbox, pytest.mark.browser]


def test_pick_buttons(server):  # noqa: F811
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
            centre = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.click("#cmdBtn")
            page.fill("#search", "Brandenburg")
            d.settle()
            page.press("#search", "Enter")
            d.settle()
            page.mouse.click(*centre)  # select one province of Brandenburg
            d.settle()
            assert "1 province" in page.inner_text("#panel")

            # Move: Pick on map shows the banner and "Picking…"; Esc stops it, the selection stays
            d.click("#edTargetPick")
            assert "Click a province of the state" in page.inner_text("#mapbanner")
            assert page.inner_text("#edTargetPick") == "Picking…"
            page.keyboard.press("Escape")
            d.settle()
            assert not page.is_visible("#mapbanner")
            assert page.inner_text("#edTargetPick") == "Pick on map"
            assert "1 province" in page.inner_text("#panel")

            # Pick on map, then click the same province: its state is filled in, the selection stays
            d.click("#edTargetPick")
            page.mouse.click(*centre)
            d.settle()
            target = page.input_value("#edTarget")
            assert target.endswith("(STATE_BRANDENBURG)"), target
            assert "1 province" in page.inner_text("#panel")

            # Merge: Pick for "into" keeps what is typed in "from"
            d.click("#sech-merge-states")  # starts folded; opening it redraws only that section
            assert page.input_value("#edTarget") == target, "what was filled in another section stays"
            page.fill("#edFrom", "Posen (STATE_POSEN)")
            d.click("#edIntoPick")
            page.mouse.click(*centre)
            d.settle()
            assert page.input_value("#edFrom") == "Posen (STATE_POSEN)"
            assert page.input_value("#edInto").endswith("(STATE_BRANDENBURG)")

            # Give: Pick on map fills in the owner
            d.click("#edCountryPick")
            page.mouse.click(*centre)
            d.settle()
            assert page.input_value("#edCountry").endswith(")")

            # after a pick, a click selects again (here: unselects the province)
            page.mouse.click(*centre)
            d.settle()
            assert "Nothing selected yet." in page.inner_text("#panel")
            assert d.errors == []
        finally:
            browser.close()
