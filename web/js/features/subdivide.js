import { S } from "../core/store.js";
import { $ } from "../core/dom.js";
import { status } from "../map/load.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { pCount } from "../core/mapdata.js";
import { ctx, view } from "../core/canvas.js";
import { draw } from "../map/view.js";
// ---------- Subdivide provinces with client-side Voronoi cell preview ----------

export function moreProvEstimate() {
  pCount();
  let land = 0, cut = 0, after = 0, px = 0;
  for (const i of S.editSel) {
    if (S.D.ptype[i] !== 0) continue;
    land++; px += S.pCount[i];
    const k = Math.round(S.pCount[i] / S.pieceSize);
    if (S.pCount[i] >= 1.5 * S.pieceSize && k >= 2) { cut++; after += k; } else after++;
  }
  return { land, cut, after, avg: land ? Math.round(px / land) : 0 };
}

function buildVoronoiPreview() {
  if (!S.subdividePreviewOn || !S.editSel.size) { S.subdivideSeeds = null; return; }
  pCount();
  const seeds = [];
  const boundaries = [];
  const step = Math.max(1, Math.round(Math.sqrt(S.pieceSize)));
  for (const i of S.editSel) {
    if (S.D.ptype[i] !== 0 || S.bx1[i] < 0) continue;
    const area = S.pCount[i];
    const k = Math.round(area / S.pieceSize);
    if (area < 1.5 * S.pieceSize || k < 2) continue;
    const y0 = S.by0[i], y1 = S.by1[i];
    const sp = S.bWrap && S.bWrap[i] && S.bWrapSpans ? S.bWrapSpans.get(i) : null;
    const spans = sp ? [[0, sp.lx1], [sp.rx0, S.W - 1]] : [[S.bx0[i], S.bx1[i]]];
    const pts = [];
    for (const [x0, x1] of spans) {
      for (let y = y0; y <= y1; y += 2) {
        const row = y * S.W;
        for (let x = x0; x <= x1; x += 2) {
          if (S.pidx[row + x] === i) pts.push([x, y]);
        }
      }
    }
    if (pts.length < k) continue;
    const localSeeds = [];
    const stride = Math.max(1, Math.floor(pts.length / k));
    for (let s = 0; s < k && s * stride < pts.length; s++) {
      localSeeds.push(pts[s * stride]);
      seeds.push(pts[s * stride]);
    }
    const nearest = (x, y) => {
      let bi = 0, bd = 1e18;
      for (let j = 0; j < localSeeds.length; j++) {
        let dx = Math.abs(x - localSeeds[j][0]);
        if (dx > S.W / 2) dx = S.W - dx;
        const dy = y - localSeeds[j][1];
        const d = dx * dx + dy * dy;
        if (d < bd) { bd = d; bi = j; }
      }
      return bi;
    };
    const pxStep = Math.max(1, Math.min(2, step > 10 ? 2 : 1));
    for (const [x0, x1] of spans) {
      for (let y = y0; y <= y1; y += pxStep) {
        const row = y * S.W;
        let prev = -1;
        for (let x = x0; x <= x1; x += pxStep) {
          if (S.pidx[row + x] !== i) { prev = -1; continue; }
          const cur = nearest(x, y);
          if (prev >= 0 && cur !== prev) boundaries.push([x, y, pxStep]);
          prev = cur;
        }
      }
    }
  }
  S.subdivideSeeds = { seeds, boundaries };
}

export function drawSubdividePreview() {
  if (!S.subdividePreviewOn || !S.subdivideSeeds) return;
  const { seeds, boundaries } = S.subdivideSeeds;
  ctx.save();
  ctx.fillStyle = "rgba(96, 165, 250, 0.85)";
  for (const [x, y, sz] of boundaries) ctx.fillRect(x, y, sz, sz);
  ctx.fillStyle = "#f59e0b";
  ctx.strokeStyle = "#0b1220";
  ctx.lineWidth = 1 / view.scale;
  const r = Math.max(2, 3 / view.scale);
  for (const [x, y] of seeds) {
    ctx.beginPath(); ctx.arc(x + 0.5, y + 0.5, r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  }
  ctx.restore();
}

export function moreProvHtml() {
  if (!S.editSel.size) return "";
  const e = moreProvEstimate();
  let h = `<div class="rt-row">Pieces of about <input aria-label="Piece size in pixels" type="number" id="edPieceSize" min="4" step="5" value="${S.pieceSize}" style="width:72px"> pixels</div>`;
  h += `<div class="sub">The ${e.land} selected land province(s) average ${e.avg} px. ${e.cut ? `${e.cut} of them get cut: ${e.land} provinces become about <b>${e.after}</b>.` : "None is big enough for that size (must be ≥ 1.5× piece size)."}</div>`;
  h += `<label class="lay-chk"><input type="checkbox" id="edSubPreview"${S.subdividePreviewOn ? " checked" : ""}> Preview Voronoi cells on map</label>`;
  h += `<div class="row"><button type="button" id="edMoreProv" class="main"${e.cut ? "" : " disabled"}>Cut into pieces</button></div>`;
  return h;
}

export function moreProvWire(on) {
  const s = $("edPieceSize");
  if (s) s.onchange = () => { const v = +s.value; if (v >= 4) { S.pieceSize = v; buildVoronoiPreview(); editPanel(); draw(); } };
  const prev = $("edSubPreview");
  if (prev) prev.onchange = () => { S.subdividePreviewOn = !!prev.checked; buildVoronoiPreview(); draw(); };
  on("edMoreProv", () => {
    const ids = [...S.editSel].filter((i) => S.D.ptype[i] === 0).map((i) => S.D.provinces[i]);
    S.subdividePreviewOn = false; S.subdivideSeeds = null;
    status(`<span class="busy">Cutting ${ids.length} province(s) into pieces…</span>`);
    editSend("op", { op: { op: "subdivide", provinces: ids, size: S.pieceSize } });
  });
}

export function setup() {
  registerBox({ id: "more-provinces", tab: "provinces", order: 40, title: "Subdivide (More provinces)", help: "Cut selected provinces into smaller pieces with a live Voronoi cell preview.", guide: "g-provincespage", empty: "Select an area first: click provinces, or use Box (M) or Lasso (L).",
    html: moreProvHtml, wire: moreProvWire });
  S.pieceSize = 60;
  S.subdividePreviewOn = false;
  S.subdivideSeeds = null;
  S.sliverMax = 6; S.SLIV = null;
}
