import { registerTool } from "../core/tools.js";
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { status } from "../map/load.js";
import { draw, toMap } from "../map/view.js";
import { terrainBrushStroke } from "../features/terrain-paint.js";
import { clearSelection, editMask } from "./edit.js";
import { waterSel } from "../features/water.js";
import { editPanel } from "./panel.js";
import { registerBanner } from "./picks.js";
import { isNone, pCount, pIndex } from "../core/mapdata.js";
import { unwrapPolyline, wrapX } from "../map/wrap.js";
import { registerBox } from "./boxes.js";
import { stateLabel } from "./picker.js";
// ---------- box and lasso select ----------
// : select many provinces at once (e.g. an area to fill with more provinces).
// A land province is selected when at least half of it is inside the shape. Alt+drag takes them off instead.
export function selectShape(pts, removing, additive) {
  if (pts.length < 2) return;
  // Unwrap drag coordinates across x = 0 / S.W so box/lasso selection works seamlessly over the dateline
  const u = unwrapPolyline(pts, S.W);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of u) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  x0 = Math.floor(x0); y0 = Math.max(0, Math.floor(y0)); x1 = Math.ceil(x1); y1 = Math.min(S.H - 1, Math.ceil(y1));
  const w = Math.min(S.W, x1 - x0 + 1), h = y1 - y0 + 1;
  if (w < 2 || h < 2) return;
  pCount();
  // draw the shape on a hidden canvas, then count each province's pixels inside it
  const oc = document.createElement("canvas"); oc.width = w; oc.height = h;
  const c2 = oc.getContext("2d"); c2.fillStyle = "#fff"; c2.beginPath();
  if (S.selTool === "box") c2.rect(0, 0, w, h);
  else { c2.moveTo(u[0][0] - x0, u[0][1] - y0); for (const [x, y] of u) c2.lineTo(x - x0, y - y0); c2.closePath(); }
  c2.fill();
  const img = c2.getImageData(0, 0, w, h).data, inside = new Map();
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    if (img[(y * w + x) * 4 + 3] < 128) continue;
    const mx = wrapX(x + x0, S.W);
    const i = S.pidx[(y + y0) * S.W + mx];
    if (!isNone(i) && S.D.ptype[i] === 0) inside.set(i, (inside.get(i) || 0) + 1);
  }
  if (!removing && !additive) { S.editSel.clear(); waterSel.clear(); }
  let n = 0;
  for (const [i, c] of inside) if (c * 2 >= S.pCount[i]) { removing ? S.editSel.delete(i) : S.editSel.add(i); n++; }
  S.editMsg = ""; S.editView = "edit"; S.infoFor = null;
  status(`<span>${removing ? "Removed" : "Selected"} ${n} land province(s) inside the ${S.selTool === "box" ? "box" : "lasso"}.</span>`);
  editMask(); editPanel();
}
// the selected water provinces' ids (the water selection lives in features/water.js)
export const waterIds = () => [...waterSel];
export function selToolHtml() {
  return `<button type="button" id="edSelBox" class="small${S.selTool === "box" ? " on" : ""}" aria-pressed="${S.selTool === "box"}" title="Drag a box on the map to select the land provinces in it">Box</button><button type="button" id="edSelLasso" class="small${S.selTool === "lasso" ? " on" : ""}" aria-pressed="${S.selTool === "lasso"}" title="Draw a loop on the map to select the land provinces in it">Lasso</button>`;
}
export function selToolWire(on) {
  const set = (k) => { S.selTool = S.selTool === k ? null : k; if (S.selTool) S.provTool = null; $("mapwrap").classList.toggle("painting", !!S.selTool); editPanel(); };
  on("edSelBox", () => set("box"));
  on("edSelLasso", () => set("lasso"));
}
// the selected provinces, by state and owner (the old Selected box's list; the state chooser uses it)
export function selSummary() {
  const byState = new Map();
  for (const i of S.editSel) {
    const st = S.D.pstate[i], ow = S.D.powner[i];
    const k = st >= 0 ? S.D.states[st].name : "No state";
    const e = byState.get(k) || { n: 0, owners: new Map() };
    e.n++; const on = ow >= 0 ? S.D.countries[ow].tag : "unowned";
    e.owners.set(on, (e.owners.get(on) || 0) + 1);
    byState.set(k, e);
  }
  return [...byState.entries()].map(([k, e]) =>
    `<div>• <b>${esc(k)}</b>: ${e.n} province${e.n > 1 ? "s" : ""} <span class="sub">(${[...e.owners.entries()].map(([t, n]) => `${esc(t)} ${n}`).join(", ")})</span></div>`).join("");
}
// the selection bar at the top of the Edit panel: what is selected, in one line, land and water counted
// apart (one selection for both, owner's pick earlier), with Box, Lasso and Clear
export function selBarHtml() {
  const n = S.editSel.size, w = Array.from(waterSel).map((id) => pIndex(id)).filter((i) => i >= 0);
  const seas = w.filter((i) => S.D.ptype[i] === 1).length, lakes = w.length - seas;
  const water = [seas ? `${seas} sea` : "", lakes ? `${lakes} lake${lakes > 1 ? "s" : ""}` : ""].filter(Boolean).join(", ");
  let what, owners = "";
  if (!n && !w.length) what = `Nothing selected yet. <span class="sub">Click provinces on the map; <b>Double-Click</b> selects a whole state.</span>`;
  else {
    const states = new Map(), own = new Map();
    for (const i of S.editSel) {
      const st = S.D.pstate[i], ow = S.D.powner[i];
      states.set(st, (states.get(st) || 0) + 1);
      const t = ow >= 0 ? S.D.countries[ow].tag : "unowned";
      own.set(t, (own.get(t) || 0) + 1);
    }
    const land = n ? `<b>${n} province${n > 1 ? "s" : ""}</b>` + (states.size === 1
      ? ` in ${esc([...states.keys()][0] >= 0 ? S.D.states[[...states.keys()][0]].name : "no state")}`
      : ` in ${states.size} states`) : "";
    what = [land, water ? `<b>${water}</b>` : ""].filter(Boolean).join(" · ");
    owners = [...own.entries()].sort((a, b) => b[1] - a[1]).map(([t, k]) => `${esc(t)} ${k}`).join(" · ");
  }
  return `<div class="what" aria-live="polite">${what}</div>${owners ? `<div class="owners">${owners}</div>` : ""}
    <div class="row">${selToolHtml()}${n || w.length ? `<button type="button" id="edClear" class="small">Clear</button>` : ""}</div>`;
}
export function selBarWire(on) {
  selToolWire(on);
  on("edClear", () => clearSelection());
}

// what this part of the page does when the page starts
// the top of the State tab: which state its sections work on (the selected provinces' state). When the
// selection covers several states, choosing one selects that state (docs/ui-plan.md, section 3).
function stateChooseHtml(ctx) {
  const n = ctx.selStates.length;
  if (!n) return `<div class="state-choose hint">Select a state on the map: <b>Double-Click</b> one of its provinces. Every section here works on the selected state.</div>`;
  if (n === 1) return `<div class="state-choose">Working on <b>${esc(stateLabel(S.D.states[ctx.selStates[0]]))}</b></div>`;
  const list = ctx.selStates.slice().sort((a, b) => S.D.states[a].name.localeCompare(S.D.states[b].name));
  return `<div class="state-choose">The selected provinces are in ${n} states. Choose the one to work on:
    <div class="row">${list.map((s) => `<button type="button" class="small" data-choosestate="${s}">${esc(S.D.states[s].name)}</button>`).join("")}</div></div>`;
}
function stateChooseWire() {
  document.querySelectorAll("[data-choosestate]").forEach((b) => (b.onclick = () => {
    const st = +b.dataset.choosestate;
    S.editSel.clear();
    S.D.pstate.forEach((s, k) => { if (s === st && S.D.ptype[k] === 0) S.editSel.add(k); });
    editMask(); editPanel();
  }));
}

export function setup() {
  registerBox({ id: "state-choose", tab: "state", order: 1, bare: true, html: stateChooseHtml, wire: stateChooseWire });
  onEvent("provinces:changed", () => { S.pCount = null; });
  S.selTool = null; S.selStroke = null; S.pCount = null;
  registerBanner({
    order: 10, active: () => S.selTool === "box" || S.selTool === "lasso", stop: "Cancel",
    onStop: () => { S.selTool = null; S.selStroke = null; $("mapwrap").classList.remove("painting"); editPanel(); },
    text: () => `${S.selTool === "box" ? "Box select: drag a box" : "Lasso: draw a loop"} on the map. Land provinces at least half inside are added; hold <b>Alt</b> to take them off. Scroll still zooms.`,
  });
  // box or lasso select (and the terrain brush, which draws the same way): the mouse draws the shape
  // instead of moving the map; Alt takes provinces off the selection
  registerTool({
    name: "select shape", order: 40,
    down(ev) {
      if (!(S.editOn && S.selTool && !S.editPick && ev.button === 0)) return false;
      const m = toMap(ev);
      if (m.ok) { S.selStroke = [[m.x, m.y]]; draw(); }
      return true;
    },
    move(ev) {
      if (!S.selStroke) return false;
      const m = toMap(ev);
      if (m.ok) { if (S.selTool === "box") S.selStroke = [S.selStroke[0], [m.x, m.y]]; else { const l = S.selStroke[S.selStroke.length - 1]; if (Math.abs(m.x - l[0]) + Math.abs(m.y - l[1]) >= 2) S.selStroke.push([m.x, m.y]); } draw(); }
      return true;
    },
    up(ev) {
      if (!S.selStroke) return false;
      const pts = S.selStroke; S.selStroke = null;
      if (S.selTool === "tbrush") { draw(); terrainBrushStroke(pts); } else selectShape(pts, ev.altKey, ev.shiftKey);
      return true;
    },
  });
}
