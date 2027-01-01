import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { esc } from "../core/dom.js";
import { editMask } from "../edit/edit.js";
import { editPanel, openSection, refreshBox, setTab } from "../edit/panel.js";
import { pIndex } from "../core/mapdata.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { getJSON } from "../core/api.js";
import { askFirst } from "../app/dialog.js";
export async function loadLanes() {
  const j = await getJSON("/api/edit/lanes").catch(() => null);
  S.LANES = j && j.missing ? j.missing : [];
  S.SPLINES = j && j.no_splines ? j.no_splines : [];
  refreshBox("lanes"); refreshBox("sea-steps");
}
// ---------- lakes into sea, sea into lakes ----------
export const waterSel = new Set();
export function waterHtml() {
  let h = `<div class="edbox" id="edWaterBox">`;
  if (!waterSel.size) return h + `<div class="sub">Click lake or sea provinces on the map to select them (click again to unselect). Lakes become sea in a sea state; sea becomes lake.</div></div>`;
  const ids = [...waterSel], idx = new Map(S.D.provinces.map((id, k) => [id, k]));
  const kinds = new Set(ids.map((id) => S.D.ptype[idx.get(id)]));
  h += `<div class="sub">Selected: ${ids.map((id) => { const k = idx.get(id), s = S.D.pstate[k]; return esc(id) + " (" + (S.D.ptype[k] === 2 ? "lake" : "sea" + (s >= 0 ? ", " + S.D.states[s].name : "")) + ")"; }).join(", ")}</div>`;
  if (kinds.size > 1) return h + `<div class="issue warning">Select only lakes, or only sea. Click a province again to unselect it.</div><div class="row"><button id="edWaterClear">Clear</button></div></div>`;
  if (kinds.has(2)) {
    h += `<div class="sub">In the game each sea state is one province, so each lake becomes its own sea. Name each one (the key fills itself in).</div>`;
    ids.forEach((id, n) => {
      h += `<div class="rt-row"><span style="font-family:Consolas,monospace;min-width:62px">${esc(id)}</span><input aria-label="Name for ${esc(id)}" type="text" class="edWName" data-n="${n}" placeholder="e.g. Lake Michigan" style="flex:1"></div>
        <div class="rt-row" style="margin-left:66px">Key <input aria-label="Key for ${esc(id)}" type="text" class="edWKey" data-n="${n}" placeholder="STATE_LAKE_MICHIGAN" style="flex:1;font-family:Consolas,monospace"></div>`;
    });
    h += `<div class="sub">Each new sea gets its own water strategic region and sea lanes. Give each shore state a port in the Port box.</div>
      <div class="row" style="margin-top:6px"><button id="edWater" class="main">Make them sea</button><button id="edWaterClear">Clear</button></div>`;
  } else {
    h += `<div class="sub">They leave their sea state, and their ship route points are taken out. States that used that sea as their naval exit need another one: the checker lists them.</div>
      <div class="row" style="margin-top:6px"><button id="edWater" class="main">Make them lakes</button><button id="edWaterClear">Clear</button></div>`;
  }
  return h + `</div>`;
}
// the Sea lanes and naval splines section: for the selected sea
function lanesHtml() {
  const ids = [...waterSel].filter((id) => S.D.ptype[pIndex(id)] === 1);
  if (!ids.length) return "";
  if (!S.LANES) { loadLanes(); return `<div class="busy">Checking…</div>`; }
  let h = "";
  const no = ids.filter((id) => S.LANES.includes(id));
  const haveLanes = ids.filter((id) => !S.LANES.includes(id));
  h += `<div class="sub"><b>Sea lanes (naval_network.txt)</b></div>`;
  if (no.length) {
    h += `<div class="sub">${no.map(esc).join(", ")} ${no.length > 1 ? "have" : "has"} no route points for ships. This adds them to naval_network.txt: lanes, a centre point and a harbour for each shore province.</div>
      <div class="row" style="margin-top:6px"><button type="button" id="edLanes" class="main">Add sea lanes</button></div>`;
  }
  if (haveLanes.length) {
    h += `<div class="sec-card" style="margin-top:6px">
      <div class="sub"><b>Rebuild sea-lane node density</b> (${haveLanes.length} sea zone${haveLanes.length > 1 ? "s" : ""})</div>
      <div class="rt-row">
        <label for="edLanesSpacing">Node spacing</label>
        <select id="edLanesSpacing" aria-label="Sea-lane node spacing" class="keep-order grow">
          <option value="4">Very dense (4 px)</option>
          <option value="6" selected>Dense (6 px)</option>
          <option value="8">Vanilla standard (8 px)</option>
          <option value="12">Light (12 px)</option>
        </select>
      </div>
      <div class="row"><button type="button" id="edLanesRebuild" class="small primary">Rebuild sea-lane nodes</button></div>
    </div>`;
  }
  const ns = ids.filter((id) => S.SPLINES.includes(id));
  const haveSplines = ids.filter((id) => !S.SPLINES.includes(id));
  h += `<div class="sub" style="margin-top:10px"><b>Naval splines (spline_network.splnet)</b></div>`;
  if (ns.length) {
    h += no.length
      ? `<div class="sub">Add sea lanes first: they place the sea's centre point, where its naval splines start.</div>`
      : `<div class="sub">${ns.map(esc).join(", ")} ${ns.length > 1 ? "have" : "has"} no naval splines, the dashed lanes ships sail along. This adds them to the mod's own copy of spline_network.splnet. Make the ports first.</div>
        <div class="row" style="margin-top:6px"><button type="button" id="edSplines" class="main">Add naval splines</button></div>`;
  }
  if (haveSplines.length) {
    h += `<div class="sec-card" style="margin-top:6px">
      <div class="sub"><b>Densify / resample naval splines</b> (${haveSplines.length} sea zone${haveSplines.length > 1 ? "s" : ""})</div>
      <div class="rt-row">
        <label for="edSplinesSpacing">Waypoint spacing</label>
        <select id="edSplinesSpacing" aria-label="Naval spline waypoint spacing" class="keep-order grow">
          <option value="8">Dense (8 px · ~3× waypoints)</option>
          <option value="12" selected>Medium dense (12 px · ~2× waypoints)</option>
          <option value="16">Slightly denser (16 px)</option>
          <option value="24">Vanilla standard (24 px)</option>
        </select>
      </div>
      <div class="sub">Resamples intermediate waypoints on all sea &amp; coastal spline strips touching the selected sea(s) while preserving Victoria 3's 1-hub-per-sea-state rule.</div>
      <div class="row"><button type="button" id="edSplinesDensify" class="small primary">Resample naval splines</button></div>
    </div>`;
  }
  return h;
}

// the Sea tab's checklist: turning a lake into sea that ships can use takes several sections, in this order
// (docs/ui-plan.md, mock-up 3). Steps the editor can check are ticked; the others open their section.
const STEPS = [
  ["water", "Make it sea"], ["lanes", "Sea lanes"], ["port", "Ports for the shore states"], ["straits", "Straits and canals to the next sea"],
  ["canal-route", "Canal route and model"], ["canal-building", "Canal building"], ["lanes", "Naval splines"], [null, "Test card, then check in the game"],
];
function seaStepsHtml() {
  const ids = [...waterSel];
  if (!ids.length) return "";
  const sea = ids.filter((id) => S.D.ptype[pIndex(id)] === 1);
  if (sea.length && !S.LANES) loadLanes();
  const done = [sea.length === ids.length, !!S.LANES && sea.length === ids.length && !sea.some((id) => S.LANES.includes(id)), null, null, null, null,
    !!S.LANES && sea.length === ids.length && !sea.some((id) => S.SPLINES.includes(id)), null];
  return `<div class="steps"><div class="title">Lake to sea, step by step <a href="#g-lakesea" data-guide="g-lakesea" class="sub">Guide page with pictures</a></div><ol>${STEPS.map(([sec, what], n) =>
    `<li class="${done[n] ? "done" : ""}">${sec ? `<button type="button" class="link" data-opensec="${sec}">${what}</button>` : `<button type="button" class="link" data-opentab="edits">${what}</button>`}${done[n] ? ' <span class="sub">(done)</span>' : ""}</li>`).join("")}</ol></div>`;
}
function seaStepsWire() {
  document.querySelectorAll("[data-opensec]").forEach((b) => (b.onclick = () => openSection(b.dataset.opensec)));
  document.querySelectorAll("[data-opentab]").forEach((b) => (b.onclick = () => setTab(b.dataset.opentab)));
}
export function waterWire(on) {
  on("edWaterClear", () => { waterSel.clear(); editMask(); editPanel(); });
  const keyOf = (v) => "STATE_" + v.normalize("NFD").replace(/[^\w\s]/g, "").trim().toUpperCase().replace(/\s+/g, "_");
  document.querySelectorAll(".edWName").forEach((wn) => {
    const wk = document.querySelector(`.edWKey[data-n="${wn.dataset.n}"]`);
    wn.oninput = () => { if (!wk.dataset.touched) wk.value = keyOf(wn.value); };
    wk.oninput = () => { wk.dataset.touched = "1"; };
  });
  on("edLanes", () => {
    const ids = [...waterSel].filter((id) => (S.LANES || []).includes(id));
    editSend("op", { op: { op: "sea_lanes", provinces: ids } }).then((j) => { if (j) { S.LANES = null; editPanel(); } });
  });
  on("edLanesRebuild", () => {
    const ids = [...waterSel].filter((id) => S.D.ptype[pIndex(id)] === 1 && !(S.LANES || []).includes(id));
    const el = document.getElementById("edLanesSpacing");
    const spacing = el ? +el.value : 6;
    editSend("op", { op: { op: "sea_lanes_rebuild", provinces: ids, spacing } }).then((j) => { if (j) { S.LANES = null; editPanel(); } });
  });
  on("edSplines", () => {
    const ids = [...waterSel].filter((id) => S.SPLINES.includes(id));
    editSend("op", { op: { op: "naval_splines", provinces: ids } }).then((j) => { if (j) { S.LANES = null; editPanel(); } });
  });
  on("edSplinesDensify", () => {
    const ids = [...waterSel].filter((id) => S.D.ptype[pIndex(id)] === 1 && !(S.SPLINES || []).includes(id));
    const el = document.getElementById("edSplinesSpacing");
    const spacing = el ? +el.value : 12;
    editSend("op", { op: { op: "naval_splines_density", provinces: ids, spacing } }).then((j) => { if (j) { S.LANES = null; editPanel(); } });
  });
  on("edWater", async () => {
    const ids = [...waterSel];
    const idx = new Map(S.D.provinces.map((id, k) => [id, k]));
    const lake = S.D.ptype[idx.get(ids[0])] === 2;
    const op = { op: "water", provinces: ids, to: lake ? "sea" : "lake" };
    if (lake) {
      op.seas = ids.map((id, n) => ({ province: id, name: document.querySelector(`.edWName[data-n="${n}"]`).value.trim(), key: document.querySelector(`.edWKey[data-n="${n}"]`).value.trim().toUpperCase() }));
      const bad = op.seas.find((s) => !s.name || !/^STATE_[A-Z0-9_]+$/.test(s.key));
      if (bad) { S.editMsg = `Give ${bad.province} a name, and a key like STATE_LAKE_MICHIGAN.`; return editPanel(); }
    } else if (!(await askFirst({ title: `Make ${ids.length} sea province${ids.length > 1 ? "s" : ""} lakes?`, text: "They leave their sea state, and their ship route points are taken out. States that used that sea as their naval exit need another one.", undo: "can", ok: ids.length > 1 ? "Make them lakes" : "Make it a lake" }))) return;
    waterSel.clear();
    editSend("op", { op });
  });
}
// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "sea-steps", tab: "sea", order: 1, bare: true, html: seaStepsHtml, wire: seaStepsWire });
  registerBox({ id: "water", tab: "sea", order: 10, title: "Lake or sea", help: "Turn lakes into sea so ships can sail there, or sea into lakes.", guide: "g-water", open: true, html: waterHtml, wire: waterWire });
  registerBox({ id: "lanes", tab: "sea", order: 60, title: "Sea lanes and naval splines", help: "The route points and lanes ships sail along, for the selected sea.", guide: "g-water", empty: "Select sea provinces on the map first.", html: lanesHtml, wire: waterWire });
  onEvent("provinces:changed", () => { waterSel.clear(); });
  onEvent("edit:refresh", () => { S.LANES = null; });
  S.LANES = null;  // sea provinces with no route points for ships
  S.SPLINES = [];  // sea provinces whose sea state has no naval splines (hub) yet
  S.CB = null; S.cbSel = "";
}
