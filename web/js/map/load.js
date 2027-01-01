import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { render } from "./draw.js";
import { initBorders } from "./borders.js";
import { scheduleLabelAnchors } from "./labels.js";
import { rebuildSelection } from "./selection.js";
import { draw, fitView } from "./view.js";
import { loadLensList } from "../view/lenses.js";
import { loadTowns } from "../view/terrain.js";
import { toggleStraits } from "../view/straits.js";
import { editLabel, refreshEditStatus, startEditing } from "../edit/edit.js";
import { tip } from "../app/guide.js";
import { askKept } from "../edit/edits-tab.js";
import { resetProjectState } from "../core/reset.js";
import { drawMinimap, setMapMode, updateModHeader, updateTopBarEdits, updateZoomPill } from "../app/shell.js";
import { allocPidx, getNone, isNone, promotePidxIfNeeded, rebuildProvLookup } from "../core/mapdata.js";
import { getBlob, getJSON } from "../core/api.js";
// ---------- loading the map ----------
export function status(html) {
  const el = $("stHover") || $("status");
  if (el) el.innerHTML = html;
}

function ensureBboxCapacity(N) {
  if (!S.bx0 || S.bx0.length < N) {
    const grow = (old, fill) => {
      const next = new Int32Array(N).fill(fill);
      if (old) next.set(old);
      return next;
    };
    S.bx0 = grow(S.bx0, 1e9);
    S.by0 = grow(S.by0, 1e9);
    S.bx1 = grow(S.bx1, -1);
    S.by1 = grow(S.by1, -1);
    const wrap = new Uint8Array(N);
    if (S.bWrap) wrap.set(S.bWrap);
    S.bWrap = wrap;
  }
  if (S.pCount && S.pCount.length < N) {
    const next = new Uint32Array(N);
    next.set(S.pCount);
    S.pCount = next;
  }
}

function computeWrapSpan(p, y0, y1) {
  const W = S.W, half = W >> 1, pidx = S.pidx;
  let lx1 = 0, rx0 = W - 1;
  for (let y = y0; y <= y1; y++) {
    const row = y * W;
    for (let x = 0; x < half; x++) {
      if (pidx[row + x] === p && x > lx1) lx1 = x;
    }
    for (let x = half; x < W; x++) {
      if (pidx[row + x] === p && x < rx0) rx0 = x;
    }
  }
  return { lx1, rx0 };
}

export async function loadProject() {
  resetProjectState();
  status('<span class="busy">Reading the mod…</span>');
  S.D = await getJSON("/api/data");
  rebuildProvLookup();
  updateModHeader();
  document.title = S.D.name + " – Victoria 3 Map Editor";
  status('<span class="busy">Loading the province map (this takes a few seconds)…</span>');
  const missingColours = await loadProvinceMap();
  rebuildSelection();
  editLabel();
  const statusP = refreshEditStatus();  // the edit status: can this mod be edited, and are there edits kept from last time
  await loadLensList();
  if (S.mode === "lens") setMapMode("owners");
  if (S.showStraits) { S.showStraits = false; toggleStraits(); }
  try { S.against = localStorage.getItem("against:" + S.D.mod) || ""; } catch (e) { S.against = ""; }
  S.D.missingColours = missingColours;

  S.modeCanvas = new OffscreenCanvas(S.W, S.H);
  initBorders();
  scheduleLabelAnchors();
  loadTowns().then(() => { if (S.W) draw(); }).catch(() => {});
  fitView();
  render();
  updateZoomPill();
  drawMinimap();
  await statusP;
  updateModHeader();
  updateTopBarEdits();
  await startEditing();  // an editable mod opens ready to edit: clicking the map selects (no Edit button)
  if (!S.editOn) showWelcome();
  askKept();  // edits kept from last time: asked once, in a dialog
  document.body.dataset.loaded = S.D.mod;  // the browser tests wait for this
  status(`<span><b>${esc(S.D.name)}</b></span><span>${fmt(S.D.provinces.length)} provinces · ${fmt(S.D.states.length)} states · ${fmt(S.D.countries.length)} countries</span>`);
}

export async function loadProvinceMap() {
  try { if (S.rawBitmap && S.rawBitmap.close) S.rawBitmap.close(); } catch (e) {}
  const blob = await getBlob("/map/provinces.png");
  S.rawBitmap = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
  S.W = S.rawBitmap.width; S.H = S.rawBitmap.height;
  const c = new OffscreenCanvas(S.W, S.H);
  const cx = c.getContext("2d", { willReadFrequently: true });
  cx.drawImage(S.rawBitmap, 0, 0);
  S.rawCanvas = c;
  const px = cx.getImageData(0, 0, S.W, S.H).data;

  rebuildProvLookup();
  const lookup = S.colToIdx;
  const N = S.D.provinces.length;
  allocPidx(S.W * S.H, N);
  const none = getNone();
  S.bx0 = new Int32Array(N).fill(1e9); S.by0 = new Int32Array(N).fill(1e9);
  S.bx1 = new Int32Array(N).fill(-1); S.by1 = new Int32Array(N).fill(-1);
  S.bWrap = new Uint8Array(N);
  S.bWrapSpans = new Map();
  S.pCount = null;
  let last = -1, lastI = none, missing = 0;
  const missingColours = new Set();
  const touchLeft = new Uint8Array(N), touchRight = new Uint8Array(N);
  const W1 = S.W - 1;
  for (let y = 0, i = 0, j = 0; y < S.H; y++) {
    for (let x = 0; x < S.W; x++, i++, j += 4) {
      const col = (px[j] << 16) | (px[j + 1] << 8) | px[j + 2];
      if (col !== last) {
        last = col;
        const v = lookup.get(col);
        lastI = v === undefined ? none : v;
        if (v === undefined && missingColours.size < 2000) missingColours.add(col);
      }
      S.pidx[i] = lastI;
      if (lastI === none) { missing++; continue; }
      if (x < S.bx0[lastI]) S.bx0[lastI] = x;
      if (x > S.bx1[lastI]) S.bx1[lastI] = x;
      if (y < S.by0[lastI]) S.by0[lastI] = y;
      if (y > S.by1[lastI]) S.by1[lastI] = y;
      if (x === 0) touchLeft[lastI] = 1;
      else if (x === W1) touchRight[lastI] = 1;
    }
  }
  for (let k = 0; k < N; k++) {
    if (touchLeft[k] && touchRight[k]) {
      S.bWrap[k] = 1;
      S.bWrapSpans.set(k, computeWrapSpan(k, S.by0[k], S.by1[k]));
    }
  }
  S.D.missingPixels = missing;
  S.pmapRev = S.D.pmap_rev;
  return missingColours.size;
}

/**
 * Apply dirty-rect RGB patches from GET /api/edit/pmap_patch directly into S.pidx, S.rawCanvas,
 * S.bx0..by1, and S.pCount without re-downloading provinces.png.
 * Returns { rects, touchedProvs } or null if a full reload is required.
 */
export function applyPmapPatch(patch) {
  if (!patch || patch.full || !S.pidx || patch.map_w !== S.W || patch.map_h !== S.H) return null;
  const N = S.D.provinces.length;
  promotePidxIfNeeded(N);
  rebuildProvLookup();
  ensureBboxCapacity(N);
  const lookup = S.colToIdx;
  const none = getNone();
  const rctx = S.rawCanvas ? S.rawCanvas.getContext("2d") : null;
  const touched = new Set();
  const rects = [];
  const W1 = S.W - 1;

  for (const rc of patch.rects || []) {
    const { x: rx, y: ry, w: rw, h: rh, rgb_b64 } = rc;
    if (!rw || !rh || !rgb_b64) continue;
    const bin = atob(rgb_b64);
    const img = rctx ? rctx.createImageData(rw, rh) : null;
    const rgba = img ? img.data : null;
    let bi = 0;
    for (let dy = 0; dy < rh; dy++) {
      const y = ry + dy;
      const rowOff = y * S.W + rx;
      for (let dx = 0; dx < rw; dx++, bi += 3) {
        const r = bin.charCodeAt(bi), g = bin.charCodeAt(bi + 1), b = bin.charCodeAt(bi + 2);
        if (rgba) {
          const oi = (dy * rw + dx) * 4;
          rgba[oi] = r; rgba[oi + 1] = g; rgba[oi + 2] = b; rgba[oi + 3] = 255;
        }
        const col = (r << 16) | (g << 8) | b;
        const v = lookup.get(col);
        const nextI = v === undefined ? none : v;
        const pOff = rowOff + dx;
        const prevI = S.pidx[pOff];
        if (prevI !== nextI) {
          S.pidx[pOff] = nextI;
          if (!isNone(prevI)) {
            touched.add(prevI);
            if (S.pCount && S.pCount[prevI] > 0) S.pCount[prevI]--;
          }
          if (!isNone(nextI)) {
            touched.add(nextI);
            if (S.pCount) S.pCount[nextI]++;
            const x = rx + dx;
            if (x < S.bx0[nextI]) S.bx0[nextI] = x;
            if (x > S.bx1[nextI]) S.bx1[nextI] = x;
            if (y < S.by0[nextI]) S.by0[nextI] = y;
            if (y > S.by1[nextI]) S.by1[nextI] = y;
            if ((x === 0 && S.bx1[nextI] === W1) || (x === W1 && S.bx0[nextI] === 0)) S.bWrap[nextI] = 1;
          }
        }
      }
    }
    if (rctx && img) rctx.putImageData(img, rx, ry);
    rects.push([rx, ry, rx + rw, ry + rh]);
  }

  // Recompute exact bboxes for every touched province so shrunk/removed provinces never leave ghost labels or oversized boxes
  for (const p of touched) {
    if (p < 0 || p >= S.bx1.length || S.bx1[p] < 0) continue;
    const ox0 = Math.max(0, S.bx0[p]), oy0 = Math.max(0, S.by0[p]);
    const ox1 = Math.min(S.W - 1, S.bx1[p]), oy1 = Math.min(S.H - 1, S.by1[p]);
    let nx0 = 1e9, ny0 = 1e9, nx1 = -1, ny1 = -1, tL = false, tR = false;
    for (let y = oy0; y <= oy1; y++) {
      const row = y * S.W;
      for (let x = ox0; x <= ox1; x++) {
        if (S.pidx[row + x] !== p) continue;
        if (x < nx0) nx0 = x;
        if (x > nx1) nx1 = x;
        if (y < ny0) ny0 = y;
        if (y > ny1) ny1 = y;
        if (x === 0) tL = true;
        else if (x === W1) tR = true;
      }
    }
    S.bx0[p] = nx0; S.by0[p] = ny0; S.bx1[p] = nx1; S.by1[p] = ny1;
    if (tL && tR) {
      S.bWrap[p] = 1;
      if (!S.bWrapSpans) S.bWrapSpans = new Map();
      S.bWrapSpans.set(p, computeWrapSpan(p, ny0, ny1));
    } else {
      S.bWrap[p] = 0;
      if (S.bWrapSpans) S.bWrapSpans.delete(p);
    }
  }

  S.pmapRev = patch.rev;
  return { rects, touchedProvs: touched };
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
    ${tip("Start by clicking around the map: the panel shows each state's owners, people, land and resources. <b>More…</b> has extra map modes, and <b>Problems</b> lists mistakes the checker finds in your mod. To change things, click the map to select provinces: the panel then asks what you want to do.", "g-look")}`;
}

// what this part of the page does when the page starts
export function setup() {
  // Reads provinces.png (the edited one while province edits wait) into pidx and the province boxes.
  // Returns how many colours on the map aren't in the province lists.
  S.pmapRev = null;
}
