import { S } from "../core/store.js";
import { ctx, view } from "../core/canvas.js";
import { isNone, provBoxes } from "../core/mapdata.js";

// ---------- Layer 4: decoupled viewport-only selection overlay (<2ms per click) ----------
// Completely independent of S.modeCanvas: clicking a province never rebuilds the 29.6M-pixel map canvas.
// Renders a high-contrast dual-stroke cased outline + translucent fill in ALL map modes including Provinces.

export function buildMaskGeometry(mask) {
  if (!mask || !S.pidx || !S.D) return null;
  const N = S.D.provinces.length;
  const W = S.W, H = S.H;
  const pidx = S.pidx;

  // Collect compact province boxes (splitting dateline-wrapping provinces into left/right spans)
  const raw = [];
  for (let p = 0; p < N; p++) {
    if (!mask[p] || S.bx1[p] < 0) continue;
    for (const b of provBoxes(p)) raw.push(b);
  }
  if (!raw.length) return null;

  // O(K log K) bounded greedy merge: merge overlapping/adjacent boxes only if union area stays compact
  raw.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const boxes = [];
  for (const b of raw) {
    let absorbed = false;
    for (let i = boxes.length - 1; i >= 0; i--) {
      const a = boxes[i];
      if (a[2] + 2 < b[0]) break;
      if (a[1] <= b[3] + 2 && a[3] + 2 >= b[1]) {
        const nx0 = Math.min(a[0], b[0]), ny0 = Math.min(a[1], b[1]);
        const nx1 = Math.max(a[2], b[2]), ny1 = Math.max(a[3], b[3]);
        const areaA = (a[2] - a[0] + 1) * (a[3] - a[1] + 1);
        const areaB = (b[2] - b[0] + 1) * (b[3] - b[1] + 1);
        const areaU = (nx1 - nx0 + 1) * (ny1 - ny0 + 1);
        if (areaU <= 1.6 * (areaA + areaB)) {
          a[0] = nx0; a[1] = ny0; a[2] = nx1; a[3] = ny1;
          absorbed = true;
          break;
        }
      }
    }
    if (!absorbed) boxes.push(b);
  }

  const isSel = (idx) => !isNone(idx) && idx < mask.length && mask[idx] === 1;
  const segs = [];     // [x0, y0, x1, y1, ...]
  const fills = [];    // [x0, y, w, ...]

  // Scan each box once to extract run-length-merged horizontal fills & outer boundary segments
  for (const [x0, y0, x1, y1] of boxes) {
    for (let y = y0; y <= y1; y++) {
      const row = y * W;
      const upRow = y > 0 ? (y - 1) * W : -1;
      const dnRow = y + 1 < H ? (y + 1) * W : -1;
      let fx0 = -1;
      let topX0 = -1, botX0 = -1;
      for (let x = x0; x <= x1; x++) {
        const sel = isSel(pidx[row + x]);
        if (sel) {
          if (fx0 < 0) fx0 = x;
          const topEdge = upRow < 0 || !isSel(pidx[upRow + x]);
          const botEdge = dnRow < 0 || !isSel(pidx[dnRow + x]);
          if (topEdge) { if (topX0 < 0) topX0 = x; } else if (topX0 >= 0) { segs.push(topX0, y, x, y); topX0 = -1; }
          if (botEdge) { if (botX0 < 0) botX0 = x; } else if (botX0 >= 0) { segs.push(botX0, y + 1, x, y + 1); botX0 = -1; }
        } else {
          if (fx0 >= 0) { fills.push(fx0, y, x - fx0); fx0 = -1; }
          if (topX0 >= 0) { segs.push(topX0, y, x, y); topX0 = -1; }
          if (botX0 >= 0) { segs.push(botX0, y + 1, x, y + 1); botX0 = -1; }
        }
      }
      if (fx0 >= 0) fills.push(fx0, y, x1 + 1 - fx0);
      if (topX0 >= 0) segs.push(topX0, y, x1 + 1, y);
      if (botX0 >= 0) segs.push(botX0, y + 1, x1 + 1, y + 1);
    }

    for (let x = x0; x <= x1; x++) {
      const lx = x > 0 ? x - 1 : W - 1;
      const rx = x + 1 < W ? x + 1 : 0;
      let leftY0 = -1, rightY0 = -1;
      for (let y = y0; y <= y1; y++) {
        const row = y * W;
        const sel = isSel(pidx[row + x]);
        if (sel) {
          const lEdge = !isSel(pidx[row + lx]);
          const rEdge = !isSel(pidx[row + rx]);
          if (lEdge) { if (leftY0 < 0) leftY0 = y; } else if (leftY0 >= 0) { segs.push(x, leftY0, x, y); leftY0 = -1; }
          if (rEdge) { if (rightY0 < 0) rightY0 = y; } else if (rightY0 >= 0) { segs.push(x + 1, rightY0, x + 1, y); rightY0 = -1; }
        } else {
          if (leftY0 >= 0) { segs.push(x, leftY0, x, y); leftY0 = -1; }
          if (rightY0 >= 0) { segs.push(x + 1, rightY0, x + 1, y); rightY0 = -1; }
        }
      }
      if (leftY0 >= 0) segs.push(x, leftY0, x, y1 + 1);
      if (rightY0 >= 0) segs.push(x + 1, rightY0, x + 1, y1 + 1);
    }
  }

  return {
    segs: new Int32Array(segs),
    fills: new Int32Array(fills),
    boxes,
  };
}

export function rebuildSelection() {
  S.selOverlay = buildMaskGeometry(S.selMask);
}

export function drawSelection(shift, cssW, cssH) {
  const ov = S.selOverlay;
  if (!ov || !ov.segs.length) return;
  const s = view.scale;
  const vx0 = -view.ox / s - shift - 4;
  const vx1 = (cssW - view.ox) / s - shift + 4;
  const vy0 = -view.oy / s - 4;
  const vy1 = (cssH - view.oy) / s + 4;

  // Quick reject if no selected box intersects viewport for this wrap shift
  let anyVisible = false;
  for (const b of ov.boxes) {
    if (b[2] + 1 >= vx0 && b[0] <= vx1 && b[3] + 1 >= vy0 && b[1] <= vy1) { anyVisible = true; break; }
  }
  if (!anyVisible) return;

  // 1. Translucent viewport-clipped selection fill
  const fills = ov.fills;
  ctx.fillStyle = "rgba(255, 255, 255, 0.22)";
  ctx.beginPath();
  for (let i = 0; i < fills.length; i += 3) {
    const x = fills[i], y = fills[i + 1], w = fills[i + 2];
    if (y + 1 < vy0 || y > vy1 || x + w < vx0 || x > vx1) continue;
    ctx.rect(x + shift, y, w, 1);
  }
  ctx.fill();

  // 2. High-contrast dual-stroke cased outline (constant screen width at every zoom)
  const segs = ov.segs;
  ctx.beginPath();
  for (let i = 0; i < segs.length; i += 4) {
    const x0 = segs[i], y0 = segs[i + 1], x1 = segs[i + 2], y1 = segs[i + 3];
    if (Math.max(x0, x1) < vx0 || Math.min(x0, x1) > vx1 || Math.max(y0, y1) < vy0 || Math.min(y0, y1) > vy1) continue;
    ctx.moveTo(x0 + shift, y0);
    ctx.lineTo(x1 + shift, y1);
  }
  ctx.lineCap = "square";
  ctx.lineJoin = "miter";
  // Outer dark casing
  ctx.strokeStyle = "rgba(11, 18, 32, 0.92)";
  ctx.lineWidth = 3.5 / s;
  ctx.stroke();
  // Inner crisp bright stroke
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 1.75 / s;
  ctx.stroke();
}

export function setup() {
  S.selOverlay = null;
}
