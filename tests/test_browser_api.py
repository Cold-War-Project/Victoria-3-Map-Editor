"""Browser: core/api.js, the page's one way to read the server's answers. An answer that isn't ok becomes an
error carrying the server's own message; an ok answer is the data."""

import pytest

from tests.test_browser import VIEW, Driver, server  # noqa: F401 - server is a fixture

pytestmark = [pytest.mark.sandbox, pytest.mark.browser]

CHECK = """async () => {
  const api = await import("/js/core/api.js");
  const out = {};
  out.ok = (await api.getJSON("/api/lenses")).length > 0;
  try { await api.getJSON("/api/no-such-thing"); out.missing = "no error"; } catch (e) { out.missing = e.message; }
  try { await api.postJSON("/api/no-such-thing", {}); out.post = "no error"; } catch (e) { out.post = e.message; }
  try { await api.getBlob("/map/no-such.png"); out.blob = "no error"; } catch (e) { out.blob = e.message; }
  out.text = (await api.getText("/guide.html")).length > 100;
  return out;
}"""


def test_api_checks_answers(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    from tests.conftest import launch_browser

    with sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport=VIEW, device_scale_factor=1)
            d = Driver(page)
            d.open(server + "/")
            out = page.evaluate(CHECK)
            assert out == {
                "ok": True,
                "missing": "not found",
                "post": "not found",
                "blob": "not found",
                "text": True,
            }
        finally:
            browser.close()
