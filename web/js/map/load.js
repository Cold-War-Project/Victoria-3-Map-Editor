import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { render } from "./draw.js";
import { fitView } from "./view.js";
import { loadLensList } from "../view/lenses.js";
import { toggleStraits } from "../view/straits.js";
import { editLabel, refreshEditStatus, toggleEdit } from "../edit/edit.js";
import { tip } from "../app/guide.js";
import { askKept } from "../edit/edits-tab.js";
import { NONE } from "../core/mapdata.js";
import { getBlob, getJSON } from "../core/api.js";
// ---------- loading the map ----------
export function status(html) { $("status").innerHTML = html; }

export async function loadProject() {
  status('<span class="busy">Reading the mod…</span>');
  S.D = await getJSON("/api/data");
  $("projname").textContent = S.D.name;
  document.title = S.D.name + " – Victoria 3 Map Editor";
  status('<span class="busy">Loading the province map (this takes a few seconds)…</span>');
  const missingColours = await loadProvinceMap();
  S.diff = null; S.selState = -1; S.selMask = null; S.LENS = null; S.TERR = null; S.ADJ = null; S.PROBLEMS = null; S.PICS = null; S.PIC_MIS = null;
  if (S.editOn) toggleEdit();
  S.ES = null; editLabel();
  refreshEditStatus().then(askKept);  // edits kept from last time: asked once, in a dialog
  await loadLensList();
  if (S.mode === "lens") { S.mode = "owners"; $("lensSel").classList.remove("on"); for (const x of $("modes").querySelectorAll("[data-mode]")) x.classList.toggle("on", x.dataset.mode === "owners"); }
  if (S.showStraits) { S.showStraits = false; toggleStraits(); }
  try { S.against = localStorage.getItem("against:" + S.D.mod) || ""; } catch (e) { S.against = ""; }
  S.D.missingColours = missingColours;

  S.modeCanvas = new OffscreenCanvas(S.W, S.H);
  fitView();
  render();
  showWelcome();
  document.body.dataset.loaded = S.D.mod;  // the browser tests wait for this
  status(`<span><b>${esc(S.D.name)}</b></span><span>${fmt(S.D.provinces.length)} provinces · ${fmt(S.D.states.length)} states · ${fmt(S.D.countries.length)} countries</span><span>Hover the map to see what's under the mouse.</span>`);
}
export async function loadProvinceMap() {
  const blob = await getBlob("/map/provinces.png");
  S.rawBitmap = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
  S.W = S.rawBitmap.width; S.H = S.rawBitmap.height;
  const c = new OffscreenCanvas(S.W, S.H);
  const cx = c.getContext("2d", { willReadFrequently: true });
  cx.drawImage(S.rawBitmap, 0, 0);
  const px = cx.getImageData(0, 0, S.W, S.H).data;

  const lookup = new Map();
  S.D.provinces.forEach((id, i) => lookup.set(parseInt(id.slice(1), 16), i));
  S.pidx = new Uint16Array(S.W * S.H);
  const N = S.D.provinces.length;
  S.bx0 = new Int32Array(N).fill(1e9); S.by0 = new Int32Array(N).fill(1e9);
  S.bx1 = new Int32Array(N).fill(-1); S.by1 = new Int32Array(N).fill(-1);
  let last = -1, lastI = NONE, missing = 0;
  const missingColours = new Set();
  for (let y = 0, i = 0, j = 0; y < S.H; y++) {
    for (let x = 0; x < S.W; x++, i++, j += 4) {
      const col = (px[j] << 16) | (px[j + 1] << 8) | px[j + 2];
      if (col !== last) {
        last = col;
        const v = lookup.get(col);
        lastI = v === undefined ? NONE : v;
        if (v === undefined && missingColours.size < 2000) missingColours.add(col);
      }
      S.pidx[i] = lastI;
      if (lastI === NONE) { missing++; continue; }
      if (x < S.bx0[lastI]) S.bx0[lastI] = x;
      if (x > S.bx1[lastI]) S.bx1[lastI] = x;
      if (y < S.by0[lastI]) S.by0[lastI] = y;
      if (y > S.by1[lastI]) S.by1[lastI] = y;
    }
  }
  S.D.missingPixels = missing;
  S.pmapRev = S.D.pmap_rev;
  return missingColours.size;
}

export function showWelcome() {
  const land = S.D.states.filter((s) => !s.sea);
  const pop = land.reduce((a, s) => a + s.pop, 0);
  let probs = S.D.problems.map((p) => `<div class="problem">• ${esc(p)}</div>`).join("");
  if (S.D.missingColours) probs += `<div class="problem">• ${fmt(S.D.missingColours)} colours in provinces.png aren't known provinces (${fmt(S.D.missingPixels)} pixels). They show as magenta.</div>`;
  $("panel").innerHTML = `
    <h2>${esc(S.D.name)}</h2>
    <div class="sub">Loaded in ${S.D.load_seconds}s</div>
    <h3>Overview</h3>
    <table>
      <tr><td>Land states</td><td class="n">${fmt(land.length)}</td></tr>
      <tr><td>Sea zones</td><td class="n">${fmt(S.D.states.length - land.length)}</td></tr>
      <tr><td>Provinces</td><td class="n">${fmt(S.D.provinces.length)}</td></tr>
      <tr><td>Starting population</td><td class="n">${fmt(pop)}</td></tr>
      <tr><td>Map size</td><td class="n">${S.W} × ${S.H}</td></tr>
    </table>
    <h3>Problems noticed</h3>
    ${probs || '<div class="hint">None found.</div>'}
    <h3>How to use</h3>
    <p class="hint">Click a province to see its state. Scroll to zoom, drag to move. Use the buttons at the top to change the map mode.</p>
    ${tip("Start by clicking around the map: the panel shows each state's owners, people, land and resources. <b>More…</b> has extra map modes, and <b>Problems</b> lists mistakes the checker finds in your mod. To change things, press <b>Edit</b> (top right).", "g-look")}`;
}

// what this part of the page does when the page starts
export function setup() {

  // Reads provinces.png (the edited one while province edits wait) into pidx and the province boxes.
  // Returns how many colours on the map aren't in the province lists.
  S.pmapRev = null;
}
