import { S } from "../core/store.js";
import { ctx, view } from "../core/canvas.js";
import { isNone, pCount } from "../core/mapdata.js";
import { wrappedMidX } from "./wrap.js";
import { draw } from "./view.js";

// ---------- Layer 5: collision-free zoom-tiered labels ----------
// Precomputes visual-center / pole-of-inaccessibility anchors asynchronously in small non-blocking slices:
//   < 0.5x          : Countries
//   0.5x - 2.5x     : States & Seas (with Countries softly < 0.9x)
//   >= 2.5x         : Hubs (Towns/Cities) & Straits (alongside States where space permits)
//   >= 6.0x (opt)   : Province IDs

let labelGen = 0;
let buildPending = false;
let readyResolvers = [];

function notifyReady() {
  buildPending = false;
  if (typeof document !== "undefined" && document.body) document.body.dataset.labelsReady = "1";
  if (readyResolvers.length) {
    const list = readyResolvers;
    readyResolvers = [];
    for (const fn of list) fn();
  }
}

export function labelsReady() {
  if (!buildPending) return Promise.resolve();
  return new Promise((resolve) => readyResolvers.push(resolve));
}

function unwrapProvsBounds(provs) {
  const W = S.W;
  let touchL = false, touchR = false;
  for (const p of provs) {
    if (S.bx1[p] < 0) continue;
    if (S.bWrap && S.bWrap[p]) { touchL = true; touchR = true; break; }
    if (S.bx0[p] < W * 0.12) touchL = true;
    if (S.bx1[p] > W * 0.88) touchR = true;
  }
  const wrap = touchL && touchR && W >= 64;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of provs) {
    if (S.bx1[p] < 0) continue;
    let px0 = S.bx0[p], px1 = S.bx1[p];
    if (wrap && S.bWrap && S.bWrap[p] && S.bWrapSpans && S.bWrapSpans.has(p)) {
      const sp = S.bWrapSpans.get(p);
      px0 = sp.rx0;
      px1 = W + sp.lx1;
    } else if (wrap && px1 < W * 0.5) {
      px0 += W;
      px1 += W;
    } else if (wrap && S.bWrap && S.bWrap[p]) {
      px0 = W - 16;
      px1 = W + 16;
    }
    if (px0 < x0) x0 = px0;
    if (px1 > x1) x1 = px1;
    if (S.by0[p] < y0) y0 = S.by0[p];
    if (S.by1[p] > y1) y1 = S.by1[p];
  }
  if (!isFinite(x0)) return null;
  return { x0, y0, x1, y1, wrap };
}

/**
 * Approximate pole-of-inaccessibility inside a state's pixel set using a coarse 2D distance probe.
 */
function findStateVisualCenter(stIdx, provs) {
  const b = unwrapProvsBounds(provs);
  if (!b) return null;
  const W = S.W, H = S.H, pidx = S.pidx, pstate = S.D.pstate;
  const bw = Math.max(1, b.x1 - b.x0 + 1), bh = Math.max(1, b.y1 - b.y0 + 1);
  const step = Math.max(1, Math.floor(Math.max(bw, bh) / 22));
  const gw = Math.max(1, Math.ceil(bw / step)), gh = Math.max(1, Math.ceil(bh / step));
  const inside = new Uint8Array(gw * gh);
  let insideCount = 0;
  for (let gy = 0; gy < gh; gy++) {
    const y = Math.min(H - 1, b.y0 + gy * step);
    const row = y * W;
    for (let gx = 0; gx < gw; gx++) {
      const mx = ((b.x0 + gx * step) % W + W) % W;
      const p = pidx[row + mx];
      if (!isNone(p) && pstate[p] === stIdx) {
        inside[gy * gw + gx] = 1;
        insideCount++;
      }
    }
  }
  if (!insideCount) {
    // Tiny state smaller than step: fall back to biggest province midpoint
    let bestP = provs[0], bestA = -1;
    const cnt = pCount();
    for (const p of provs) {
      if (S.bx1[p] >= 0 && cnt[p] > bestA) { bestA = cnt[p]; bestP = p; }
    }
    if (S.bx1[bestP] < 0) return null;
    return {
      x: (S.bx0[bestP] + S.bx1[bestP]) * 0.5,
      y: (S.by0[bestP] + S.by1[bestP]) * 0.5,
      spanW: bw,
    };
  }
  // Two-pass Manhattan distance transform on the coarse grid (<= 22x22 = 484 cells, <0.02ms!)
  const dist = new Int16Array(gw * gh);
  const INF = 10000;
  for (let i = 0; i < inside.length; i++) dist[i] = inside[i] ? INF : 0;
  for (let gy = 0; gy < gh; gy++) {
    for (let gx = 0; gx < gw; gx++) {
      const k = gy * gw + gx;
      if (!dist[k]) continue;
      const up = gy > 0 ? dist[k - gw] + 1 : 1;
      const lt = gx > 0 ? dist[k - 1] + 1 : 1;
      if (up < dist[k]) dist[k] = up;
      if (lt < dist[k]) dist[k] = lt;
    }
  }
  let bestD = -1, bestGx = 0, bestGy = 0;
  const midGx = (gw - 1) * 0.5, midGy = (gh - 1) * 0.5;
  let bestTie = Infinity;
  for (let gy = gh - 1; gy >= 0; gy--) {
    for (let gx = gw - 1; gx >= 0; gx--) {
      const k = gy * gw + gx;
      if (!dist[k]) continue;
      const dn = gy + 1 < gh ? dist[k + gw] + 1 : 1;
      const rt = gx + 1 < gw ? dist[k + 1] + 1 : 1;
      if (dn < dist[k]) dist[k] = dn;
      if (rt < dist[k]) dist[k] = rt;
      const tie = (gx - midGx) ** 2 + (gy - midGy) ** 2;
      if (dist[k] > bestD || (dist[k] === bestD && tie < bestTie)) {
        bestD = dist[k]; bestTie = tie; bestGx = gx; bestGy = gy;
      }
    }
  }
  const ax = ((b.x0 + bestGx * step + step * 0.5) % W + W) % W;
  const ay = Math.min(H - 1, b.y0 + bestGy * step + step * 0.5);
  return { x: ax, y: ay, spanW: bw };
}

export function scheduleLabelAnchors() {
  if (!S.pidx || !S.D) return;
  const gen = ++labelGen;
  buildPending = true;
  if (typeof document !== "undefined" && document.body) document.body.dataset.labelsReady = "0";
  const N = S.D.provinces.length;
  const nS = S.D.states.length;
  const nC = S.D.countries.length;
  const cnt = pCount();

  // Group provinces by state and compute area per state & country
  const stProvs = Array.from({ length: nS }, () => []);
  const stArea = new Uint32Array(nS);
  const cStateArea = Array.from({ length: nC }, () => new Map()); // country -> Map(stateIdx -> area)
  const cArea = new Uint32Array(nC);

  for (let p = 0; p < N; p++) {
    const a = cnt[p];
    if (!a || S.bx1[p] < 0) continue;
    const st = S.D.pstate[p];
    if (st >= 0 && st < nS) {
      stProvs[st].push(p);
      stArea[st] += a;
    }
    if (S.D.ptype[p] === 0) {
      const ow = S.D.powner[p];
      if (ow >= 0 && ow < nC && st >= 0) {
        cArea[ow] += a;
        cStateArea[ow].set(st, (cStateArea[ow].get(st) || 0) + a);
      }
    }
  }

  const stateAnchors = new Array(nS);
  let cursor = 0;
  const BATCH = 120;

  function step() {
    if (gen !== labelGen) return;
    const end = Math.min(nS, cursor + BATCH);
    for (let st = cursor; st < end; st++) {
      if (!stProvs[st].length) continue;
      const pos = findStateVisualCenter(st, stProvs[st]);
      if (!pos) continue;
      const sObj = S.D.states[st];
      stateAnchors[st] = {
        idx: st,
        key: sObj.key,
        text: sObj.name,
        city: sObj.city || "",
        x: pos.x,
        y: pos.y,
        area: stArea[st],
        spanW: pos.spanW,
        sea: !!sObj.sea,
      };
    }
    cursor = end;
    if (cursor < nS) {
      requestAnimationFrame(step);
      return;
    }

    // Build Country anchors from area-weighted visual center around each country's largest owned state
    const countries = [];
    const W = S.W;
    for (let c = 0; c < nC; c++) {
      if (!cArea[c]) continue;
      const map = cStateArea[c];
      let mainSt = -1, mainA = -1;
      for (const [st, a] of map) {
        if (stateAnchors[st] && a > mainA) { mainA = a; mainSt = st; }
      }
      if (mainSt < 0) continue;
      const anchor = stateAnchors[mainSt];
      // Average nearby core states (within 22% of map width) so multi-state countries center over their mainland
      let sx = 0, sy = 0, sw = 0, minX = anchor.x, maxX = anchor.x;
      for (const [st, a] of map) {
        const sa = stateAnchors[st];
        if (!sa) continue;
        let dx = sa.x - anchor.x;
        if (dx > W * 0.5) dx -= W;
        else if (dx < -W * 0.5) dx += W;
        if (Math.abs(dx) <= W * 0.22 && Math.abs(sa.y - anchor.y) <= S.H * 0.35) {
          const ux = anchor.x + dx;
          sx += ux * a;
          sy += sa.y * a;
          sw += a;
          if (ux < minX) minX = ux;
          if (ux > maxX) maxX = ux;
        }
      }
      const cx = sw ? (((sx / sw) % W) + W) % W : anchor.x;
      const cy = sw ? sy / sw : anchor.y;
      countries.push({
        idx: c,
        tag: S.D.countries[c].tag,
        text: S.D.countries[c].name,
        x: cx,
        y: cy,
        area: cArea[c],
        spanW: Math.max(anchor.spanW, maxX - minX + 16),
      });
    }

    const states = stateAnchors.filter(Boolean).sort((a, b) => b.area - a.area);
    countries.sort((a, b) => b.area - a.area);
    S.labelAnchors = { states, countries };
    notifyReady();
    draw();
  }

  requestAnimationFrame(step);
}

function overlapsAny(placed, x0, y0, x1, y1) {
  for (let i = 0; i < placed.length; i++) {
    const b = placed[i];
    if (x0 < b.x1 && x1 > b.x0 && y0 < b.y1 && y1 > b.y0) return true;
  }
  return false;
}

export function drawLabels(dpr, cssW, cssH, shifts) {
  S._lastPlacedLabels = [];
  if (!S.layers || !S.layers.labels || !S.labelAnchors) return;
  const s = view.scale;
  const placed = [];
  const PAD_X = 5, PAD_Y = 3;

  ctx.save();
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";

  const tryPlace = (tier, text, mx, my, font, fill, stroke, lineW, alpha = 1) => {
    if (!text) return false;
    ctx.font = font;
    const tw = ctx.measureText(text).width;
    const th = parseInt(font.match(/(\d+)px/)?.[1] || "11", 10) + 2;
    for (const shift of shifts) {
      const sx = (mx + shift) * s + view.ox;
      const sy = my * s + view.oy;
      const x0 = sx - tw * 0.5 - PAD_X, x1 = sx + tw * 0.5 + PAD_X;
      const y0 = sy - th * 0.5 - PAD_Y, y1 = sy + th * 0.5 + PAD_Y;
      if (x1 < 0 || x0 > cssW || y1 < 0 || y0 > cssH) continue;
      if (overlapsAny(placed, x0, y0, x1, y1)) continue;
      placed.push({ tier, text, x0, y0, x1, y1 });
      ctx.globalAlpha = alpha;
      ctx.lineWidth = lineW;
      ctx.strokeStyle = stroke;
      ctx.fillStyle = fill;
      ctx.strokeText(text, sx, sy);
      ctx.fillText(text, sx, sy);
      return true;
    }
    return false;
  };

  // Tier 1: Countries (< 0.5x primary, plus subtle context up to 0.9x in owners mode)
  if (s < 0.5 || (s < 0.9 && S.mode === "owners")) {
    const alpha = s < 0.5 ? 0.96 : 0.72;
    for (const c of S.labelAnchors.countries) {
      const px = Math.max(10, Math.min(18, Math.round(9 + Math.sqrt(c.spanW * s) * 0.45)));
      tryPlace("country", c.text.toUpperCase(), c.x, c.y, `700 ${px}px "Segoe UI", system-ui, sans-serif`, "#ffffff", "rgba(10,14,22,0.88)", 3.5, alpha);
    }
  }

  // Tier 3 (high zoom priority): Hubs & Straits (>= 2.5x)
  const placedHubNames = new Set();
  if (s >= 2.5) {
    const towns = (S.TERR && S.TERR.towns && S.TERR.towns.length)
      ? S.TERR.towns
      : (S.TOWNS && S.TOWNS.length ? S.TOWNS : null);
    if (towns) {
      for (const t of towns) {
        if (tryPlace("hub", t.name, t.x, t.y - 6 / s, `600 11px "Segoe UI", system-ui, sans-serif`, "#fef08a", "rgba(10,14,22,0.92)", 3, 0.96)) {
          placedHubNames.add((t.state || "") + "|" + t.name.toLowerCase());
        }
      }
    } else {
      for (const st of S.labelAnchors.states) {
        if (!st.sea && st.city) {
          if (tryPlace("hub", st.city, st.x, st.y, `600 11px "Segoe UI", system-ui, sans-serif`, "#fef08a", "rgba(10,14,22,0.92)", 3, 0.96)) {
            placedHubNames.add(st.key + "|" + st.city.toLowerCase());
          }
        }
      }
    }
    if (S.ADJ) {
      for (const a of S.ADJ) {
        if (!a.p1 || !a.p2 || !a.strait) continue;
        const name = a.strait.key.replace(/^(canal|strait)_/, "").replace(/_/g, " ");
        const mx = (a.p1[0] + a.p2[0]) * 0.5, my = (a.p1[1] + a.p2[1]) * 0.5;
        tryPlace("strait", name, mx, my, `italic 600 10px "Segoe UI", system-ui, sans-serif`, "#7dd3fc", "rgba(10,14,22,0.92)", 3, 0.94);
      }
    }
  }

  // Tier 2: States & Seas (0.5x - 2.5x primary; also fills free space >= 2.5x)
  if (s >= 0.5) {
    for (const st of S.labelAnchors.states) {
      if (st.sea) {
        tryPlace("sea", st.text, st.x, st.y, `italic 500 11px "Segoe UI", system-ui, sans-serif`, "#bae6fd", "rgba(8,22,40,0.88)", 3, 0.88);
      } else {
        if (placedHubNames.has(st.key + "|" + st.text.toLowerCase())) continue;
        const px = s >= 2.5 ? 11 : 12;
        tryPlace("state", st.text, st.x, st.y, `600 ${px}px "Segoe UI", system-ui, sans-serif`, "#f8fafc", "rgba(10,14,22,0.88)", 3, s >= 2.5 ? 0.82 : 0.95);
      }
    }
  }

  // Tier 4: Optional Province IDs (>= 6.0x)
  if (s >= 6.0 && S.layers.provLabels && S.D) {
    const N = S.D.provinces.length;
    const vx0 = -view.ox / s, vx1 = (cssW - view.ox) / s;
    const vy0 = -view.oy / s, vy1 = (cssH - view.oy) / s;
    for (let i = 0; i < N; i++) {
      if (S.bx1[i] < 0) continue;
      let mx;
      if (S.bWrap && S.bWrap[i] && S.bWrapSpans && S.bWrapSpans.has(i)) {
        const sp = S.bWrapSpans.get(i);
        mx = wrappedMidX(sp.rx0, sp.lx1, S.W);
      } else {
        mx = (S.bx0[i] + S.bx1[i]) * 0.5;
      }
      const my = (S.by0[i] + S.by1[i]) * 0.5;
      if (my < vy0 - 20 || my > vy1 + 20) continue;
      let inX = false;
      for (const sh of shifts) if (mx + sh >= vx0 - 30 && mx + sh <= vx1 + 30) { inX = true; break; }
      if (!inX) continue;
      tryPlace("province", S.D.provinces[i], mx, my, `500 10px ui-monospace, Consolas, monospace`, "#e2e8f0", "rgba(10,14,22,0.92)", 2.8, 0.92);
    }
  }

  ctx.restore();
  S._lastPlacedLabels = placed;
}

export function setup() {
  S.labelAnchors = null;
  S._lastPlacedLabels = [];
}
