import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $ } from "../core/dom.js";
import { status } from "../map/load.js";
import { rebuildSelection } from "../map/selection.js";
import { draw, provAt } from "../map/view.js";
import { waterSel } from "../features/water.js";
import { editPanel } from "./panel.js";
import { runPick, updateBanner } from "./picks.js";
import { askKept } from "./edits-tab.js";
import { getJSON } from "../core/api.js";
import { updateTopBarEdits } from "../app/shell.js";
// ---------- editing provinces and states ----------
// There is no Edit button (): once a mod that can be edited is open, a click on the map
// selects, and the side panel shows what was clicked and the first question. Nothing reaches the mod's files
// until "Check and save", so there is nothing to protect with a separate mode.
// Called once when a mod opens (map/load.js). Does nothing for a mod that can't be edited (the game itself ...).
export async function startEditing() {
  if (!S.D || !(S.ES && S.ES.editable)) { S.editOn = false; return; }
  S.editOn = true;
  S.editSel.clear(); waterSel.clear(); S.editPick = null; S.editView = "edit"; S.editMsg = ""; S.HUB = null; S.hubFor = "default";
  S.infoFor = null; S.flow = null;
  S.provTool = null; S.paintStroke = null; S.lineA = S.lineB = S.lineHover = null; S.lineProvs = []; $("mapwrap").classList.remove("painting");
  S.selMask = null; S.selState = -1; rebuildSelection(); draw();
  editPanel(); askKept();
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
  updateTopBarEdits();
}
export function editMask() {
  S.selState = -1;
  S.selMask = new Uint8Array(S.D.provinces.length + 1);
  for (const i of S.editSel) S.selMask[i] = 1;
  if (waterSel.size) S.D.provinces.forEach((id, k) => { if (waterSel.has(id)) S.selMask[k] = 1; });
  rebuildSelection();
  draw();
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
    const id = S.D.provinces[h.i];
    if (!ev.shiftKey) {
      const wasOnly = waterSel.size === 1 && waterSel.has(id) && S.editSel.size === 0;
      S.editSel.clear();
      waterSel.clear();
      if (!wasOnly) waterSel.add(id);
    } else {
      if (waterSel.has(id)) waterSel.delete(id);
      else waterSel.add(id);
    }
    if (waterSel.size && S.editMode === "tools" && S.editTab !== "sea") {
      S.editTab = "sea"; S.tabScroll.sea = 0; if ($("edScroll")) $("edScroll").scrollTop = 0;
    }
    S.editMsg = ""; S.editView = "edit"; editMask(); editPanel();
    return;
  }
  // Unified Click semantics:
  //   Click -> select single province (replaces selection; clicking sole selected province toggles off)
  //   Shift+Click -> toggle/add province
  if (ev.shiftKey) {
    if (S.editSel.has(h.i)) S.editSel.delete(h.i);
    else S.editSel.add(h.i);
  } else {
    const wasOnly = S.editSel.size === 1 && S.editSel.has(h.i) && waterSel.size === 0;
    S.editSel.clear();
    waterSel.clear();
    if (!wasOnly) S.editSel.add(h.i);
  }
  S.editMsg = ""; S.editView = "edit";
  editMask(); editPanel();
}

export function editDblClick(ev) {
  if (!S.editOn || (S.ES && !S.ES.editable) || S.editPick || S.RR || S.CR || S.routeOn) return;
  const h = provAt(ev);
  if (!h.ok || h.i < 0 || S.D.ptype[h.i] !== 0) return;
  const st = S.D.pstate[h.i], ow = S.D.powner[h.i];
  let group = [h.i];
  // Double-Click -> whole state; Ctrl+Double-Click -> owner slice of state; Alt+Double-Click -> whole country
  if (ev.altKey && ow >= 0) {
    group = S.D.powner.map((o, k) => (o === ow && S.D.ptype[k] === 0 ? k : -1)).filter((k) => k >= 0);
  } else if ((ev.ctrlKey || ev.metaKey) && st >= 0) {
    group = S.D.pstate.map((s, k) => (s === st && S.D.powner[k] === ow && S.D.ptype[k] === 0 ? k : -1)).filter((k) => k >= 0);
  } else if (st >= 0) {
    group = S.D.pstate.map((s, k) => (s === st && S.D.ptype[k] === 0 ? k : -1)).filter((k) => k >= 0);
  }
  if (!ev.shiftKey) { S.editSel.clear(); waterSel.clear(); }
  for (const k of group) S.editSel.add(k);
  S.editMsg = ""; S.editView = "edit";
  editMask(); editPanel();
}

// what this part of the page does when the page starts
export function setup() {
  onEvent("provinces:changed", () => { S.editSel.clear(); S.selMask = null; rebuildSelection(); });
  S.editOn = false; S.ES = null;   // ES = edit status from the server
  S.editSel = new Set();         // selected province indexes
  S.editPick = null;             // the Pick button waiting for a click on the map (edit/picks.js), e.g. "target"
  S.editView = "edit";           // "edit" or "review"
  S.editMsg = "";
  S.infoFor = null;              // the last clicked province's information: { s, pv } (panel/info.js)
}
