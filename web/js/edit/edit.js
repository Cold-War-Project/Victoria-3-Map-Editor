import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $ } from "../core/dom.js";
import { showWelcome, status } from "../map/load.js";
import { render } from "../map/draw.js";
import { draw, provAt } from "../map/view.js";
import { toggleRoutes } from "../view/routes-sea.js";
import { waterSel } from "../features/water.js";
import { editPanel } from "./panel.js";
import { runPick, stopBanner, updateBanner } from "./picks.js";
import { onKeyDown } from "../core/tools.js";
import { dialogOpen } from "../app/dialog.js";
import { editSend } from "./send.js";
import { askKept } from "./edits-tab.js";
import { getJSON } from "../core/api.js";
// ---------- editing provinces and states ----------
// Edit mode: click provinces to select them, pick an action in the side panel, press Apply.
// Edits wait on the server until "Review and save"; the map shows them straight away.

export async function toggleEdit() {
  if (!S.D) return;
  S.editOn = !S.editOn;
  $("editBtn").classList.toggle("on", S.editOn);
  if (S.editOn && S.routeOn) await toggleRoutes();
  S.editSel.clear(); S.editPick = null; S.editView = "edit"; S.editMsg = ""; S.HUB = null; S.hubFor = "default";
  S.provTool = null; S.paintStroke = null; S.lineA = S.lineB = S.lineHover = null; S.lineProvs = []; $("mapwrap").classList.remove("painting");
  if (S.editOn) { await refreshEditStatus(); editPanel(); askKept(); }
  else { S.selMask = null; S.selState = -1; render(); showWelcome(); }
  editLabel();
  updateBanner();
}
// empty the selection, land and water
export function clearSelection() {
  S.editSel.clear(); waterSel.clear();
  S.editMsg = ""; editMask(); editPanel();
}

export async function refreshEditStatus() {
  S.ES = await getJSON("/api/edit/status").catch(() => null);
  editLabel();
}
export function editLabel() {
  const n = S.ES && S.ES.edits ? S.ES.edits.length : 0;
  const kept = S.ES && S.ES.kept ? S.ES.kept.edits.length : 0;
  $("editLabel").textContent = n ? `${n} edit${n > 1 ? "s" : ""} not saved` : kept ? `${kept} unsaved edit${kept > 1 ? "s" : ""} from last time: press Edit` : S.editOn ? "Editing" : "";
  $("editLabel").classList.toggle("unsaved", n > 0 || kept > 0);
}
export function editMask() {
  S.selState = -1;
  S.selMask = new Uint8Array(S.D.provinces.length + 1);
  for (const i of S.editSel) S.selMask[i] = 1;
  if (waterSel.size) S.D.provinces.forEach((id, k) => { if (waterSel.has(id)) S.selMask[k] = 1; });
  render();
}
export function editClick(ev) {
  const h = provAt(ev);
  if (!h.ok) return;
  // a Pick button is waiting for this click (edit/picks.js)
  if (runPick(h, ev)) return;
  if (h.i < 0) return;
  if (S.RR && !S.editPick) { status("<span>The road and railway planner is open: drag, double-click or right-click the route. Press Close in its box to select provinces again.</span>"); return; }
  if (S.CR && !S.editPick) { status("<span>The canal route planner is open: drag, double-click or right-click the route. Press Close in its box to select provinces again.</span>"); return; }
  if (S.D.ptype[h.i] !== 0) {
    // water goes in its own selection, for the Lake or sea box
    // (one selection for land and water; a new water click opens the Sea tab, owner's pick 2026-12-06)
    const id = S.D.provinces[h.i];
    if (waterSel.has(id)) waterSel.delete(id);
    else { waterSel.add(id); if (S.editTab !== "sea") { S.editTab = "sea"; S.tabScroll.sea = 0; if ($("edScroll")) $("edScroll").scrollTop = 0; } }
    S.editMsg = ""; S.editView = "edit"; editMask(); editPanel();
    return;
  }
  const st = S.D.pstate[h.i], ow = S.D.powner[h.i];
  let group = [h.i];
  if (ev.altKey && ow >= 0) group = S.D.powner.map((o, k) => (o === ow && S.D.ptype[k] === 0 ? k : -1)).filter((k) => k >= 0);
  else if (ev.shiftKey && st >= 0) group = S.D.pstate.map((s, k) => (s === st && S.D.ptype[k] === 0 ? k : -1)).filter((k) => k >= 0);
  else if ((ev.ctrlKey || ev.metaKey) && st >= 0) group = S.D.pstate.map((s, k) => (s === st && S.D.powner[k] === ow && S.D.ptype[k] === 0 ? k : -1)).filter((k) => k >= 0);
  const adding = !S.editSel.has(h.i);
  for (const k of group) adding ? S.editSel.add(k) : S.editSel.delete(k);
  S.editMsg = ""; S.editView = "edit";
  editMask(); editPanel();
}

// what this part of the page does when the page starts
export function setup() {
  onEvent("provinces:changed", () => { S.editSel.clear(); S.selMask = null; });
  S.editOn = false; S.ES = null;   // ES = edit status from the server
  S.editSel = new Set();         // selected province indexes
  S.editPick = null;             // the Pick button waiting for a click on the map (edit/picks.js), e.g. "target"
  S.editView = "edit";           // "edit" or "review"
  S.editMsg = "";
  $("editBtn").onclick = toggleEdit;
  // keys in Edit mode. Esc, one step at a time (docs/ui-plan.md, section 4): a dialog closes itself first;
  // then a waiting pick or a drawing tool stops; then the selection is emptied. Esc never leaves Edit mode
  // and never closes the Review screen.
  onKeyDown((ev) => {
    if (!S.editOn || dialogOpen()) return;
    const typing = ev.target.closest && ev.target.closest("input, textarea, select");
    const ctrl = ev.ctrlKey || ev.metaKey, k = ev.key.toLowerCase();
    if (ctrl && k === "z" && !typing) { ev.preventDefault(); if (S.ES && S.ES.can_undo) editSend("undo"); }
    else if (ctrl && k === "y" && !typing) { ev.preventDefault(); if (S.ES && S.ES.can_redo) editSend("redo"); }
    else if (ev.key === "Escape") {
      if (S.editView === "review") return;
      if (stopBanner()) { ev.preventDefault(); editPanel(); draw(); return; }
      if (typing) return;
      if (S.editSel.size || waterSel.size) clearSelection();
    }
  });
}
