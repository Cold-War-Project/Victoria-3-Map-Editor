"""Browser: the Edit panel without an Edit button, and the question flows (web/js/flows).
Clicking the map selects and shows information; nothing is written to the mod (edits stay in memory)."""

import pytest

from tests.test_browser import VIEW, Driver, server  # noqa: F401 - server is a fixture

pytestmark = [pytest.mark.sandbox, pytest.mark.browser]


@pytest.fixture()
def d(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    from tests.conftest import launch_browser

    with sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            page = browser.new_page(viewport=VIEW, device_scale_factor=1)
            page.add_init_script("if (!localStorage.getItem('editMode')) localStorage.setItem('editMode', 'questions');")
            drv = Driver(page)
            drv.open(server + "/")
            box = page.locator("#map").bounding_box()
            drv.centre = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            try:
                yield drv
            finally:
                try:
                    page.evaluate("async () => { const m = await import('/js/edit/send.js'); await m.editSend('discard'); }")
                except Exception:  # noqa: BLE001 - best effort; the server's list is discarded at the end anyway
                    pass
            assert drv.errors == []
        finally:
            browser.close()


def goto_brandenburg(d):
    page = d.page
    page.click("#cmdBtn")
    page.fill("#search", "Brandenburg")
    d.settle()
    page.press("#search", "Enter")
    d.settle()


def select_one(d):
    goto_brandenburg(d)
    d.page.mouse.click(*d.centre)
    d.settle()


def test_no_edit_button(d):
    page = d.page
    assert page.locator("#editBtn").count() == 0
    select_one(d)
    assert "Brandenburg" in page.inner_text("#edInfo")
    assert "1 province" in page.inner_text("#edSelBar")
    assert page.is_visible("#edFoot")
    page.keyboard.press("Escape")
    d.settle()
    assert "Nothing selected" in page.inner_text("#edSelBar")


def test_more_about_folds_out(d):
    page = d.page
    select_one(d)
    summary = page.locator("#edInfo details > summary")
    assert summary.inner_text().strip() == "More about Brandenburg"
    assert not page.get_by_role("heading", name="Owners").is_visible()
    summary.click()
    assert page.get_by_role("heading", name="Owners").is_visible()


def test_not_editable_shows_info_only(d):
    page = d.page
    page.evaluate(
        """async () => { const s = await import('/js/core/store.js'); const p = await import('/js/edit/panel.js');
        s.S.ES = {editable: false, why: 'x-reason', edits: []}; p.editPanel(); }"""
    )
    page.mouse.click(*d.centre)
    d.settle()
    text = page.inner_text("#panel")
    assert "x-reason" in text
    assert page.locator("#edFoot").count() == 0
    page.evaluate("async () => { const s = await import('/js/core/store.js'); s.S.ES.editable = true; }")


def test_keyboard_undo_without_edit_button(d):
    page = d.page
    select_one(d)
    page.evaluate(
        """async () => { const s = await import('/js/core/store.js'); const m = await import('/js/edit/send.js');
        const i = [...s.S.editSel][0];
        await m.editSend('op', {op: {op: 'move', provinces: [s.S.D.provinces[i]], to: 'STATE_POSEN', pops: 'share'}}); }"""
    )
    d.settle()
    n = lambda: page.evaluate("async () => (await import('/js/core/store.js')).S.ES.edits.length")  # noqa: E731
    assert n() == 1
    page.keyboard.press("Control+z")
    d.settle()
    assert n() == 0
    page.keyboard.press("Control+y")
    d.settle()
    assert n() == 1


def test_border_op_builders(d):
    page = d.page
    got = page.evaluate(
        """async () => {
        const m = await import('/js/features/border-ops.js');
        return {
          move: m.moveOp({provinces: ['x1'], to: 'STATE_A', pops: 'share'}),
          moveShares: m.moveOp({provinces: ['x1'], to: 'STATE_A', pops: 'custom', shares: {pop_share: '30', building_share: ''}}),
          give: m.giveOp({provinces: ['x1', 'x2'], country: 'FRA', pops: 'stay'}),
          newState: m.newStateOp({provinces: ['x1'], key: 'STATE_X', name: 'X', pops: 'share'}),
          merge: m.mergeOp({from: 'STATE_A', into: 'STATE_B'}),
          remove: m.removeStateOp({state: 'STATE_A'}),
          k1: m.keyFromName('Lower Lusatia'), k2: m.keyFromName('Śląsk Opolski'),
          v1: m.validKey('STATE_X1'), v2: m.validKey('state_x'),
        };
    }"""
    )
    assert got["move"] == {"op": "move", "provinces": ["x1"], "to": "STATE_A", "pops": "share"}
    assert got["moveShares"] == {"op": "move", "provinces": ["x1"], "to": "STATE_A", "pops": "custom", "pop_share": "30", "building_share": ""}
    assert got["give"] == {"op": "give", "provinces": ["x1", "x2"], "country": "FRA", "pops": "stay"}
    assert got["newState"] == {"op": "new_state", "key": "STATE_X", "name": "X", "provinces": ["x1"], "pops": "share"}
    assert got["merge"] == {"op": "merge", "from": "STATE_A", "into": "STATE_B"}
    assert got["remove"] == {"op": "remove_state", "state": "STATE_A"}
    assert got["k1"] == "STATE_LOWER_LUSATIA" and got["k2"] == "STATE_SLASK_OPOLSKI"
    assert got["v1"] is True and got["v2"] is False


# ---------- the first question (Task 5) ----------
FQ_LABELS = "() => [...document.querySelectorAll('#fqForm .radio label')].map((l) => l.firstChild.textContent.trim())"
NOW = "async () => { const s = await import('/js/core/store.js'); return s.S; }"


def js(page, code):
    return page.evaluate(code)


def set_mode(page, mode):
    page.evaluate(f"async () => {{ const m = await import('/js/flows/flow.js'); m.setEditMode('{mode}'); }}")


def test_first_question_nothing_selected(d):
    page = d.page
    assert page.locator("#flowH").inner_text() == "Click the map to start"
    assert "Double-Click selects a whole state. Shift+Click adds or removes provinces. Box (M) and Lasso (L) select an area." in page.inner_text("#edScroll")
    assert page.is_visible("#edAllTools")
    assert not page.is_visible("#edTabs")


def test_first_question_one_state(d):
    page = d.page
    select_one(d)
    assert page.locator("#flowH").inner_text() == "What do you want to do with this province?"
    assert page.inner_text(".caption").startswith("1 province in Brandenburg")
    labels = page.evaluate(FQ_LABELS)
    assert "Change their shape or terrain" in labels and "Edit the state they're in" in labels
    assert "Brandenburg: name, resources, pops, buildings, towns, roads" in page.inner_text("#fqForm")


def test_first_question_land_and_water(d):
    page = d.page
    select_one(d)
    page.evaluate(
        """async () => {
        const s = await import('/js/core/store.js'), w = await import('/js/features/water.js'), p = await import('/js/edit/panel.js');
        const k = s.S.D.ptype.findIndex((t) => t === 1);
        w.waterSel.add(s.S.D.provinces[k]); p.editPanel(); }"""
    )
    assert "You've chosen land and water. Choose only one to continue." in page.inner_text("#edScroll")
    page.click("#fqKeepLand")
    d.settle()
    n = page.evaluate("async () => (await import('/js/features/water.js')).waterSel.size")
    assert n == 0
    assert page.locator("#flowH").inner_text() == "What do you want to do with this province?"


def test_all_tools_link_switches_view(d, server):  # noqa: F811
    page = d.page
    page.click("#edAllTools")
    assert page.is_visible("#edTabs")
    page.reload()
    d.open(server + "/")
    assert page.is_visible("#edTabs"), "the view is remembered"
    page.click("#edModeLink")
    assert not page.is_visible("#edTabs")


# ---------- flow pages, Check your change, confirmation (Task 6) ----------
TEST_FLOW = """async () => {
  const f = await import('/js/flows/flow.js'), s = await import('/js/core/store.js'), p = await import('/js/edit/panel.js');
  window.__offer = true;
  f.registerFlow({ id: 't', group: 'borders', start: 'land', offer: () => (window.__offer ? { label: 'Test flow' } : null),
    pages: [
      { id: 'one', question: 'Pick one?', fields: [{ kind: 'radios', name: 'r', label: 'Choices', options: [{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Beta' }], validate: (v) => (v ? null : 'Choose one') }] },
      { id: 'two', question: 'Say something', fields: [{ kind: 'text', name: 't', label: 'Words' }] },
    ],
    check: (a) => [{ label: 'Choice', value: a.r === 'a' ? 'Alpha' : 'Beta', page: 'one' }, { label: 'Words', value: a.t, page: 'two' }],
    send: () => { const i = [...s.S.editSel][0]; return { op: 'move', provinces: [s.S.D.provinces[i]], to: s.S.D.states[s.S.D.pstate[i]].key, pops: 'share' }; },
    confirm: () => 'Test done' });
  p.editPanel(); }"""


def open_test_flow(d):
    page = d.page
    select_one(d)
    page.evaluate(TEST_FLOW)
    page.check("#fqForm input[value=t]")
    page.click("#fqGo")
    d.settle()


def heading(page):
    return page.locator("#flowH").inner_text()


def test_flow_back_and_continue(d):
    page = d.page
    open_test_flow(d)
    assert heading(page) == "Pick one?"
    page.click("#flowNext")
    assert "There is a problem" in page.inner_text(".error-summary")
    assert "Choose one" in page.inner_text(".field-error")
    page.check("#ff-r-0")
    page.click("#flowNext")
    assert heading(page) == "Say something"
    page.fill("#ff-t", "hello")
    page.click("#flowBack")
    assert heading(page) == "Pick one?"
    assert page.is_checked("#ff-r-0")
    page.click("#flowNext")
    assert page.input_value("#ff-t") == "hello"


def test_flow_check_page_change_link(d):
    page = d.page
    open_test_flow(d)
    page.check("#ff-r-1")
    page.click("#flowNext")
    page.fill("#ff-t", "words")
    page.click("#flowNext")
    assert heading(page) == "Check your change"
    assert "Beta" in page.inner_text(".summary-list") and "words" in page.inner_text(".summary-list")
    assert "Nothing is written to your mod until you save." in page.inner_text("#flowPage")
    page.click("[data-change=one]")
    assert heading(page) == "Pick one?"
    page.check("#ff-r-0")
    page.click("#flowNext")
    assert heading(page) == "Check your change", "Continue goes straight back to Check"
    assert "Alpha" in page.inner_text(".summary-list")


def test_flow_selection_change(d):
    page = d.page
    open_test_flow(d)
    page.check("#ff-r-0")
    page.click("#flowNext")
    page.fill("#ff-t", "keep me")
    add_other_state = """async () => {
      const s = await import('/js/core/store.js'), e = await import('/js/edit/edit.js'), p = await import('/js/edit/panel.js');
      const own = s.S.D.pstate[[...s.S.editSel][0]];
      const k = s.S.D.pstate.findIndex((st, i) => st >= 0 && st !== own && s.S.D.ptype[i] === 0 && !s.S.editSel.has(i));
      s.S.editSel.add(k); e.editMask(); p.editPanel(); }"""
    page.evaluate(add_other_state)
    assert heading(page) == "Say something", "still offered: the flow stays"
    assert page.input_value("#ff-t") == "keep me"
    page.evaluate("() => { window.__offer = false; }")
    page.evaluate(add_other_state)
    assert heading(page).startswith("What do you want to do with these")
    assert "The selection changed, so we started again." in page.inner_text("#edScroll")


def test_flow_engine_refusal(d):
    page = d.page
    open_test_flow(d)
    page.check("#ff-r-0")
    page.click("#flowNext")
    page.click("#flowNext")
    before = page.evaluate("async () => (await import('/js/core/store.js')).S.ES.edits.length")
    page.click("#flowAdd")
    d.settle()
    assert heading(page) == "Check your change"
    assert "There is a problem" in page.inner_text(".error-summary")
    assert len(page.inner_text(".error-summary")) > len("There is a problem") + 5
    after = page.evaluate("async () => (await import('/js/core/store.js')).S.ES.edits.length")
    assert after == before
    assert page.locator(".confirmation").count() == 0
    d.errors[:] = [e for e in d.errors if "400" not in e]  # the engine's refusal is a 400 answer, as expected


# ---------- the five borders flows (Task 7) ----------
import json  # noqa: E402


def capture_op(page, action):
    with page.expect_request(lambda r: r.url.endswith("/api/edit/op") and r.method == "POST") as info:
        action()
    return json.loads(info.value.post_data)


def undo_quietly(d):
    d.page.evaluate("async () => { try { await (await import('/js/edit/send.js')).editSend('undo'); } catch (e) {} }")
    d.settle()
    if d.page.locator("#flowAgain").count():  # a confirmation is showing: go back to the first question
        d.page.click("#flowAgain")
        d.settle()


def start_flow(d, flow_id):
    d.page.check(f"#fqForm input[value={flow_id}]")
    d.page.click("#fqGo")
    d.settle()


def test_borders_flows_offered(d):
    page = d.page
    assert page.locator("[data-startflow=merge]").inner_text() == "Merge two states"
    select_one(d)
    labels = page.evaluate(FQ_LABELS)
    assert labels == [
        "Move them to another state",
        "Give them to another country",
        "Make them a new state",
        "Change their shape or terrain",
        "Edit the state they're in",
    ]


def test_move_flow_same_op_as_box(d):
    page = d.page
    select_one(d)
    for custom in (False, True):
        set_mode(page, "tools")
        page.fill("#edTarget", "Posen (STATE_POSEN)")
        if custom:
            page.fill("#edPopsP", "30")
        box = capture_op(page, lambda: page.click("#edMove"))
        d.settle()
        undo_quietly(d)
        set_mode(page, "questions")
        start_flow(d, "move")
        page.fill("#ff-to", "Posen (STATE_POSEN)")
        if custom:
            page.check("#ff-pops-2")
            assert page.is_visible("#ff-popsSharesP")
            page.fill("#ff-popsSharesP", "30")
        page.click("#flowNext")
        flow = capture_op(page, lambda: page.click("#flowAdd"))
        d.settle()
        assert flow == box, (flow, box)
        assert (flow["op"]["pops"] == "custom") == custom
        undo_quietly(d)


def test_give_flow_same_op_as_box(d):
    page = d.page
    select_one(d)
    label = page.evaluate(
        """async () => { const s = await import('/js/core/store.js'), p = await import('/js/edit/picker.js');
        const own = s.S.D.powner[[...s.S.editSel][0]];
        return p.countryLabel(s.S.D.countries.find((c, i) => c.defined && i !== own)); }"""
    )
    set_mode(page, "tools")
    page.fill("#edCountry", label)
    page.check("input[name=edGPops][value=stay]")
    box = capture_op(page, lambda: page.click("#edGive"))
    d.settle()
    undo_quietly(d)
    set_mode(page, "questions")
    start_flow(d, "give")
    page.fill("#ff-country", label)
    page.check("#ff-pops-1")
    page.click("#flowNext")
    flow = capture_op(page, lambda: page.click("#flowAdd"))
    d.settle()
    assert flow == box, (flow, box)
    undo_quietly(d)


def test_new_state_flow_same_op_as_box(d):
    page = d.page
    select_one(d)
    set_mode(page, "tools")
    page.click("#sech-new-state")
    page.fill("#edNewName", "Zzz Test")
    assert page.input_value("#edNewKey") == "STATE_ZZZ_TEST"
    box = capture_op(page, lambda: page.click("#edNew"))
    d.settle()
    undo_quietly(d)
    set_mode(page, "questions")
    start_flow(d, "new_state")
    page.fill("#ff-name", "Zzz Test")
    assert page.input_value("#ff-key") == "STATE_ZZZ_TEST"
    page.click("#flowNext")
    assert "Town spots" in page.inner_text(".summary-list")
    flow = capture_op(page, lambda: page.click("#flowAdd"))
    d.settle()
    assert flow == box, (flow, box)
    assert page.locator(".confirmation").inner_text().strip() == "Made the state Zzz Test"
    undo_quietly(d)


def test_merge_flow_same_op_as_box(d):
    page = d.page
    set_mode(page, "tools")
    page.click("#sech-merge-states")
    page.fill("#edFrom", "Posen (STATE_POSEN)")
    page.fill("#edInto", "Brandenburg (STATE_BRANDENBURG)")
    page.click("#edMerge")
    box = capture_op(page, lambda: page.click("#dlgOk"))
    d.settle()
    undo_quietly(d)
    set_mode(page, "questions")
    page.click("[data-startflow=merge]")
    page.fill("#ff-from", "Posen (STATE_POSEN)")
    page.fill("#ff-into", "Brandenburg (STATE_BRANDENBURG)")
    page.click("#flowNext")
    assert "Posen's provinces, pops, buildings, land and resources go into Brandenburg" in page.inner_text("#flowPage")
    flow = capture_op(page, lambda: page.click("#flowAdd"))
    d.settle()
    assert flow == box, (flow, box)
    assert page.locator(".confirmation").inner_text().strip() == "Merged Posen into Brandenburg"
    undo_quietly(d)


def test_move_flow_pick_on_map_keeps_answers(d):
    page = d.page
    select_one(d)
    start_flow(d, "move")
    page.check("#ff-pops-1")
    page.click("#ff-toPick")
    page.mouse.click(*d.centre)
    d.settle()
    assert page.input_value("#ff-to").endswith("(STATE_BRANDENBURG)")
    assert page.is_checked("#ff-pops-1")


def test_confirmation_undo(d):
    page = d.page
    select_one(d)
    start_flow(d, "move")
    page.fill("#ff-to", "Posen (STATE_POSEN)")
    page.click("#flowNext")
    page.click("#flowAdd")
    d.settle()
    assert page.locator(".confirmation").inner_text().strip() == "Moved 1 province to Posen"
    n = lambda: page.evaluate("async () => (await import('/js/core/store.js')).S.ES.edits.length")  # noqa: E731
    assert n() == 1
    page.click("#flowUndo")
    d.settle()
    assert n() == 0
    assert page.locator("#flowH").inner_text() == "What do you want to do with this province?"
    page.keyboard.press("Control+y")
    d.settle()
    assert n() == 1


# ---------- expert shortcuts and keyboard (v2 unified keymap) ----------
def test_number_keys_on_first_question(d):
    page = d.page
    select_one(d)
    page.keyboard.press("2")
    d.settle()
    assert page.evaluate("async () => (await import('/js/core/store.js')).S.mode") == "states"
    page.keyboard.press("1")
    d.settle()
    assert page.evaluate("async () => (await import('/js/core/store.js')).S.mode") == "owners"


def test_number_keys_ignored_while_typing(d):
    page = d.page
    select_one(d)
    page.click("#cmdBtn")
    page.fill("#search", "2")
    d.settle()
    assert page.evaluate("async () => (await import('/js/core/store.js')).S.mode") == "owners"
    page.keyboard.press("Escape")
    d.settle()


def test_esc_keeps_flow_answers(d):
    page = d.page
    select_one(d)
    start_flow(d, "move")
    page.fill("#ff-to", "Posen (STATE_POSEN)")
    page.locator("#flowH").focus()
    for _ in range(3):
        page.keyboard.press("Escape")
        d.settle()
        assert page.locator("#flowH").inner_text() == "Which state should they join?"
        assert page.input_value("#ff-to") == "Posen (STATE_POSEN)"


# ---------- found by the review of 090fb5d..HEAD ----------
def test_confirmation_goes_when_the_edit_is_undone(d):
    page = d.page
    select_one(d)
    start_flow(d, "move")
    page.fill("#ff-to", "Posen (STATE_POSEN)")
    page.click("#flowNext")
    page.click("#flowAdd")
    d.settle()
    assert page.locator(".confirmation").count() == 1
    page.keyboard.press("Control+z")
    d.settle()
    assert page.locator(".confirmation").count() == 0
    assert page.locator("#flowH").inner_text() == "What do you want to do with this province?"


def test_routes_panel_survives_escape(d):
    page = d.page
    select_one(d)
    page.click("#routesBtn")
    d.settle()
    assert page.locator("#edFrame").count() == 0
    page.keyboard.press("Escape")
    d.settle()
    assert page.locator("#edFrame").count() == 0, "the Routes panel stays while Routes is on"
    page.click("#routesBtn")
    d.settle()
    assert page.locator("#edFrame").count() == 1, "closing Routes brings the Edit panel back"


def test_info_refreshes_after_an_edit(d):
    page = d.page
    select_one(d)
    assert page.inner_text("#edInfo h2") == "Brandenburg"
    start_flow(d, "move")
    page.fill("#ff-to", "Posen (STATE_POSEN)")
    page.click("#flowNext")
    page.click("#flowAdd")
    d.settle()
    assert page.inner_text("#edInfo h2") == "Posen"


def test_changes_mode_details_show_in_the_edit_panel(d):
    page = d.page
    d.click("[data-mode=changes]")
    select_one(d)
    d.settle()
    assert page.locator("#edInfo #chg").count() == 1
    assert page.inner_text("#edInfo #chg").strip() != ""


def test_back_from_a_change_page_keeps_the_flow(d):
    page = d.page
    open_test_flow(d)
    page.check("#ff-r-0")
    page.click("#flowNext")
    page.click("#flowNext")
    page.click("[data-change=one]")
    page.click("#flowBack")
    assert heading(page) == "Check your change"


def test_add_to_my_changes_twice_sends_once(d):
    page = d.page
    select_one(d)
    start_flow(d, "move")
    page.fill("#ff-to", "Posen (STATE_POSEN)")
    page.click("#flowNext")
    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.url.endswith("/api/edit/op") else None)
    page.dblclick("#flowAdd")
    d.settle()
    assert len(sent) == 1
