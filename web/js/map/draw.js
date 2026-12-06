import { S } from "../core/store.js";
import { $, fmt } from "../core/dom.js";
import { CHANGE, CHANGE_LABELS, LAKE, NOSTATE, RAMP, SAME, SEA, SEA_DIM, UNOWNED, hashColour, ramp } from "./colours.js";
import { againstOptions, loadDiff } from "../view/compare.js";
import { draw } from "./view.js";
import { lensLegend, loadLens } from "../view/lenses.js";
import { loadTerrain } from "../view/terrain.js";
import { NONE } from "../core/mapdata.js";
// ---------- drawing a map mode ----------
export function render() {
  if (!S.pidx) return;
  if (S.mode === "changes" && (!S.diff || S.diff.against !== S.against)) { loadDiff().then(render); return; }
  if (S.mode === "lens" && (!S.LENS || S.LENS.id !== S.lensId || S.LENS.opt !== S.lensOpt)) { loadLens().then(render); return; }
  if (S.mode === "terrain" && !S.TERR) { loadTerrain().then(render); return; }
  const t0 = performance.now();
  const mctx = S.modeCanvas.getContext("2d");
  if (S.mode === "provinces") {
    mctx.drawImage(S.rawBitmap, 0, 0);
    drawLegend();
    draw();
    return;
  }
  const N = S.D.provinces.length;
  const lut = new Uint8Array((N + 1) * 3);
  const sGroup = new Int32Array(N + 1).fill(-2), oGroup = new Int32Array(N + 1).fill(-2);
  const stateCol = S.D.states.map((s) => hashColour(s.key));
  const maxDensity = Math.log10(Math.max(...S.D.states.map((s) => (s.sea ? 0 : s.pop / Math.max(1, s.provinces)))) || 10);
  for (let i = 0; i < N; i++) {
    const st = S.D.pstate[i], ow = S.D.powner[i], ty = S.D.ptype[i];
    sGroup[i] = st; oGroup[i] = ty ? -3 : ow;
    let c;
    if (S.mode === "terrain") c = SAME;  // coloured per pixel from the relief below
    else if (S.mode === "changes") c = S.diff.codes[i] ? CHANGE[S.diff.codes[i]] : ty ? SEA_DIM : SAME;
    else if (S.mode === "lens") c = S.LENS.colours[i] || (ty === 1 ? SEA_DIM : ty === 2 ? LAKE : SAME);
    else if (ty === 1) c = SEA;
    else if (ty === 2) c = LAKE;
    else if (st < 0) c = NOSTATE;
    else if (S.mode === "states") c = stateCol[st];
    else if (S.mode === "owners") c = ow >= 0 ? S.D.countries[ow].color : UNOWNED;
    else if (S.mode === "population") {
      const s = S.D.states[st];
      const d = s.pop / Math.max(1, s.provinces);
      c = d > 0 ? ramp(Math.log10(d) / maxDensity) : UNOWNED;
    }
    lut[i * 3] = c[0]; lut[i * 3 + 1] = c[1]; lut[i * 3 + 2] = c[2];
  }
  lut[N * 3] = 255; lut[N * 3 + 1] = 0; lut[N * 3 + 2] = 255; // unknown colour: magenta
  const img = mctx.createImageData(S.W, S.H), out = img.data;
  const strong = S.mode === "owners" ? oGroup : null;
  const shape = S.mode === "changes" && S.diff ? S.diff.shape : null;
  const tp = S.mode === "terrain" ? S.TERR.px : null;
  for (let y = 0, i = 0; y < S.H; y++) {
    for (let x = 0; x < S.W; x++, i++) {
      let p = S.pidx[i]; if (p === NONE) p = N;
      const r = x + 1 < S.W ? S.pidx[i + 1] : p, d = y + 1 < S.H ? S.pidx[i + S.W] : p;
      const rr = r === NONE ? N : r, dd = d === NONE ? N : d;
      let k = p * 3, j = i * 4;
      let R = lut[k], G = lut[k + 1], B = lut[k + 2];
      if (tp) {  // terrain: the shaded relief; sea and lakes tinted blue by the relief's light
        R = tp[j]; G = tp[j + 1]; B = tp[j + 2];
        if (p < N && S.D.ptype[p]) { const l = (R + G + B) / 600; R = 30 * l + 10; G = 70 * l + 18; B = 120 * l + 30; }
      }
      const sg = sGroup[p];
      if (shape && shape[i]) { R = 80; G = 225; B = 235; }  // province shapes changed here
      const sm = S.selMask ? S.selMask[p] : 0;
      if (sm && ((x + y) & 7) < 3) {  // stripes over the selection
        R = R + (255 - R) * 0.7; G = G + (255 - G) * 0.7; B = B + (255 - B) * 0.7;
      }
      if (S.selMask && (sm !== S.selMask[rr] || sm !== S.selMask[dd])) { R = 255; G = 255; B = 255; }
      else if (sg !== sGroup[rr] || sg !== sGroup[dd]) {
        if (strong && (strong[p] !== strong[rr] || strong[p] !== strong[dd])) { R *= 0.25; G *= 0.25; B *= 0.25; }
        else if (tp) { R *= 0.8; G *= 0.8; B *= 0.8; }
        else { R *= 0.62; G *= 0.62; B *= 0.62; }
      }
      out[j] = R; out[j + 1] = G; out[j + 2] = B; out[j + 3] = 255;
    }
  }
  mctx.putImageData(img, 0, 0);
  drawLegend(maxDensity);
  draw();
  console.log(`render ${S.mode} ${Math.round(performance.now() - t0)} ms`);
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
  const stops = RAMP.map((c, i) => `rgb(${c}) ${(i / (RAMP.length - 1)) * 100}%`).join(",");
  L.innerHTML = `<b>People per province</b><div class="ramp" role="img" aria-label="Colour scale: dark for few people, bright for many" style="background:linear-gradient(90deg,${stops})"></div>
    <div class="ends"><span>1</span><span>${fmt(Math.round(Math.pow(10, maxDensity)))}</span></div>`;
  L.style.display = "block";
}
