import { S } from "../core/store.js";
import { $, fmt } from "../core/dom.js";
import { CHANGE, CHANGE_LABELS, LAKE, NOSTATE, RAMP, SAME, SEA, SEA_DIM, UNOWNED, hashColour, ramp } from "./colours.js";
import { againstOptions, loadDiff } from "../view/compare.js";
import { draw } from "./view.js";
import { lensLegend, loadLens } from "../view/lenses.js";
import { loadTerrain } from "../view/terrain.js";
import { isNone, provBoxes } from "../core/mapdata.js";

// ---------- Layer 1: borderless flat-fill S.modeCanvas ----------
// Contains ONLY flat province fills (NO borders, NO selection stripes/outlines).
// Rebuilt ONLY on map-mode switch or mod switch; patched locally on edits in <100ms.

function buildModeLut() {
  const N = S.D.provinces.length;
  const lut = new Uint8Array((N + 1) * 3);
  const stateCol = S.D.states.map((s) => hashColour(s.key));
  const maxDensity = Math.log10(Math.max(...S.D.states.map((s) => (s.sea ? 0 : s.pop / Math.max(1, s.provinces)))) || 10);
  for (let i = 0; i < N; i++) {
    const st = S.D.pstate[i], ow = S.D.powner[i], ty = S.D.ptype[i];
    let c;
    if (S.mode === "terrain") c = SAME;
    else if (S.mode === "changes") c = S.diff && S.diff.codes[i] ? CHANGE[S.diff.codes[i]] : ty ? SEA_DIM : SAME;
    else if (S.mode === "lens") c = (S.LENS && S.LENS.colours[i]) || (ty === 1 ? SEA_DIM : ty === 2 ? LAKE : SAME);
    else if (ty === 1) c = SEA;
    else if (ty === 2) c = LAKE;
    else if (st < 0) c = NOSTATE;
    else if (S.mode === "states") c = stateCol[st];
    else if (S.mode === "owners") c = ow >= 0 ? S.D.countries[ow].color : UNOWNED;
    else if (S.mode === "population") {
      const s = S.D.states[st];
      const d = s.pop / Math.max(1, s.provinces);
      c = d > 0 ? ramp(Math.log10(d) / maxDensity) : UNOWNED;
    } else c = SAME;
    lut[i * 3] = c[0]; lut[i * 3 + 1] = c[1]; lut[i * 3 + 2] = c[2];
  }
  lut[N * 3] = 255; lut[N * 3 + 1] = 0; lut[N * 3 + 2] = 255; // unknown colour: magenta
  S.modeLut = lut;
  S._maxDensity = maxDensity;
  return { lut, maxDensity };
}

function fillRectFromLut(mctx, x0, y0, x1, y1, lut) {
  const w = x1 - x0, h = y1 - y0;
  if (w <= 0 || h <= 0) return;
  const N = S.D.provinces.length;
  const W = S.W;
  const pidx = S.pidx;
  const shape = S.mode === "changes" && S.diff ? S.diff.shape : null;
  const img = mctx.createImageData(w, h);
  const out = img.data;
  for (let dy = 0; dy < h; dy++) {
    const row = (y0 + dy) * W + x0;
    let oi = dy * w * 4;
    for (let dx = 0; dx < w; dx++, oi += 4) {
      const idx = row + dx;
      let p = pidx[idx];
      if (isNone(p) || p >= N) p = N;
      if (shape && shape[idx]) {
        out[oi] = 80; out[oi + 1] = 225; out[oi + 2] = 235; out[oi + 3] = 255;
      } else {
        const k = p * 3;
        out[oi] = lut[k]; out[oi + 1] = lut[k + 1]; out[oi + 2] = lut[k + 2]; out[oi + 3] = 255;
      }
    }
  }
  mctx.putImageData(img, x0, y0);
}

function tintTerrainWaterRect(mctx, x0, y0, x1, y1) {
  const w = x1 - x0, h = y1 - y0;
  if (w <= 0 || h <= 0 || !S.TERR || !S.TERR.bitmap) return;
  const tmp = new OffscreenCanvas(w, h);
  const tctx = tmp.getContext("2d", { willReadFrequently: true });
  tctx.drawImage(S.TERR.bitmap, x0, y0, w, h, 0, 0, w, h);
  const img = tctx.getImageData(0, 0, w, h);
  const out = img.data;
  const N = S.D.provinces.length, W = S.W, pidx = S.pidx, ptype = S.D.ptype;
  for (let dy = 0; dy < h; dy++) {
    const row = (y0 + dy) * W + x0;
    let oi = dy * w * 4;
    for (let dx = 0; dx < w; dx++, oi += 4) {
      const p = pidx[row + dx];
      if (!isNone(p) && p < N && ptype[p]) {
        const l = (out[oi] + out[oi + 1] + out[oi + 2]) / 600;
        out[oi] = 30 * l + 10;
        out[oi + 1] = 70 * l + 18;
        out[oi + 2] = 120 * l + 30;
      }
    }
  }
  mctx.putImageData(img, x0, y0);
}

export function render() {
  if (!S.pidx) return;
  if (S.mode === "changes" && (!S.diff || S.diff.against !== S.against)) { loadDiff().then(render); return; }
  if (S.mode === "lens" && (!S.LENS || S.LENS.id !== S.lensId || S.LENS.opt !== S.lensOpt)) { loadLens().then(render); return; }
  if (S.mode === "terrain" && !S.TERR) { loadTerrain().then(render); return; }
  const t0 = performance.now();
  S._modeRenderCount = (S._modeRenderCount || 0) + 1;
  const mctx = S.modeCanvas.getContext("2d");
  if (S.mode === "provinces") {
    mctx.drawImage(S.rawCanvas || S.rawBitmap, 0, 0);
    S.modeLut = null;
    drawLegend();
    draw();
    return;
  }
  if (S.mode === "terrain") {
    // Draw relief ImageBitmap directly and tint sea/lake provinces without retaining 118 MB S.TERR.px
    if (S.TERR && S.TERR.bitmap) tintTerrainWaterRect(mctx, 0, 0, S.W, S.H);
    S.modeLut = null;
    drawLegend();
    draw();
    return;
  }
  const { lut, maxDensity } = buildModeLut();
  fillRectFromLut(mctx, 0, 0, S.W, S.H, lut);
  drawLegend(maxDensity);
  draw();
  console.log(`render ${S.mode} ${Math.round(performance.now() - t0)} ms`);
}

/**
 * Patch only dirty [x0, y0, x1, y1] rectangles on S.modeCanvas (<20ms on pixel edits).
 */
export function patchModeRects(rects) {
  if (!S.modeCanvas || !rects || !rects.length) return;
  if (S.mode === "changes" || S.mode === "lens") { render(); return; }
  const mctx = S.modeCanvas.getContext("2d");
  if (S.mode === "provinces") {
    const src = S.rawCanvas || S.rawBitmap;
    for (const [x0, y0, x1, y1] of rects) {
      const w = x1 - x0, h = y1 - y0;
      if (w > 0 && h > 0) mctx.drawImage(src, x0, y0, w, h, x0, y0, w, h);
    }
    draw();
    return;
  }
  if (S.mode === "terrain") {
    for (const [x0, y0, x1, y1] of rects) tintTerrainWaterRect(mctx, x0, y0, x1, y1);
    draw();
    return;
  }
  const { lut, maxDensity } = buildModeLut();
  for (const [x0, y0, x1, y1] of rects) fillRectFromLut(mctx, x0, y0, x1, y1, lut);
  drawLegend(maxDensity);
  draw();
}

/**
 * Patch only the bounding boxes of modified provinces on S.modeCanvas (for move/give/state edits).
 */
export function patchModeProvinces(provIndices) {
  if (!S.modeCanvas || !provIndices || !provIndices.length) { draw(); return; }
  if (S.mode === "changes" || S.mode === "lens" || S.mode === "population") { render(); return; }
  if (S.mode === "provinces") { draw(); return; }
  if (provIndices.length > 4000) { render(); return; }
  const rects = [];
  for (const i of provIndices) {
    for (const [x0, y0, x1, y1] of provBoxes(i)) rects.push([x0, y0, x1 + 1, y1 + 1]);
  }
  if (!rects.length) { draw(); return; }
  const mctx = S.modeCanvas.getContext("2d");
  if (S.mode === "terrain") {
    for (const [x0, y0, x1, y1] of rects) tintTerrainWaterRect(mctx, x0, y0, x1, y1);
    draw();
    return;
  }
  const { lut, maxDensity } = buildModeLut();
  for (const [x0, y0, x1, y1] of rects) fillRectFromLut(mctx, x0, y0, x1, y1, lut);
  drawLegend(maxDensity);
  draw();
}

export function drawLegend(maxDensity) {
  const L = $("legend");
  if (S.mode === "lens") { lensLegend(L); return; }
  if (S.mode === "changes") {
    L.innerHTML = `<b>Changes compared with</b><br><select aria-label="Compared with" class="keep-order" id="against">${againstOptions()}</select>
      <div style="margin-top:6px">${[1, 2, 3, 4].map((k) => `<div><span class="sq" style="background:rgb(${CHANGE[k]})"></span>${CHANGE_LABELS[k]}</div>`).join("")}
      <div><span class="sq" style="background:rgb(80,225,235)"></span>Province shapes redrawn</div>
      <div><span class="sq" style="background:rgb(${SAME})"></span>Unchanged</div></div>`;
    L.style.display = "block";
    return;
  }
  if (S.mode === "terrain") {
    L.innerHTML = `<b>Terrain</b> <span class="sub">(map_data/heightmap.png, rivers.png)</span>
      <div class="ramp" role="img" aria-label="Colour scale: green for low ground, through brown and grey, to white for the highest" style="background:linear-gradient(90deg,rgb(104,136,80),rgb(150,158,98),rgb(176,160,110),rgb(150,120,90),rgb(180,170,165),rgb(245,245,245))"></div>
      <div class="ends"><span>low</span><span>high</span></div>
      <div><span class="sq" style="background:rgb(40,110,210)"></span>River</div>
      <div><span class="sq" style="background:#fff;border-radius:50%"></span>Town picture (city locator)</div>
      <div class="sub">Hover the map for the height. State borders are drawn faintly.</div>`;
    L.style.display = "block";
    return;
  }
  if (S.mode !== "population") { L.style.display = "none"; return; }
  const d = maxDensity ?? S._maxDensity ?? 4;
  const stops = RAMP.map((c, i) => `rgb(${c}) ${(i / (RAMP.length - 1)) * 100}%`).join(",");
  L.innerHTML = `<b>People per province</b><div class="ramp" role="img" aria-label="Colour scale: dark for few people, bright for many" style="background:linear-gradient(90deg,${stops})"></div>
    <div class="ends"><span>1</span><span>${fmt(Math.round(Math.pow(10, d)))}</span></div>`;
  L.style.display = "block";
}
