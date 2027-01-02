import { S } from "../core/store.js";
import { ctx, view } from "../core/canvas.js";

// ---------- Full east-west dateline wraparound helpers ----------

export function wrapX(x, W = S.W) {
  if (!W) return x;
  return ((x % W) + W) % W;
}

export function unwrapDeltaX(x1, x2, W = S.W) {
  let dx = x2 - x1;
  if (!W) return dx;
  const half = W * 0.5;
  if (dx > half) dx -= W;
  else if (dx < -half) dx += W;
  return dx;
}

export function wrappedMidX(x1, x2, W = S.W) {
  return wrapX(x1 + unwrapDeltaX(x1, x2, W) * 0.5, W);
}

export function unwrapPolyline(pts, W = S.W) {
  if (!pts || pts.length < 2 || !W) return pts || [];
  const out = [pts[0].slice()];
  for (let i = 1; i < pts.length; i++) {
    const prev = out[i - 1][0];
    const x = prev + unwrapDeltaX(wrapX(prev, W), wrapX(pts[i][0], W), W);
    out.push([x, pts[i][1]]);
  }
  return out;
}

/**
 * Keep view.ox normalized modulo (S.W * view.scale) so infinite east-west panning never drifts.
 */
export function normalizeViewX(cssW) {
  if (!S.W || !view.scale || !Number.isFinite(view.scale) || !Number.isFinite(view.ox)) return;
  const worldPx = S.W * view.scale;
  if (!Number.isFinite(worldPx) || worldPx <= 0) return;
  const center = (cssW || 0) * 0.5;
  let ox = view.ox;
  while (ox > center + worldPx * 0.5) ox -= worldPx;
  while (ox < center - worldPx * 1.5) ox += worldPx;
  view.ox = ox;
}

/**
 * Exact integer world shifts (k * S.W) whose [shift, shift + S.W] interval intersects the viewport [0, cssW].
 */
export function visibleWorldShifts(cssW) {
  if (!S.W || !view.scale || !Number.isFinite(view.scale) || !Number.isFinite(view.ox)) return [0];
  const minX = -view.ox / view.scale;
  const maxX = (cssW - view.ox) / view.scale;
  const k0 = Math.floor(minX / S.W);
  const k1 = Math.floor(maxX / S.W);
  const shifts = [];
  for (let k = k0; k <= k1; k++) shifts.push(k * S.W);
  return shifts.length ? shifts : [0];
}

/**
 * Run a map-space drawing callback once per visible world wrap copy with canvas translated by (shift, 0).
 */
export function drawWrapped(cssW, fn) {
  const shifts = visibleWorldShifts(cssW);
  for (const shift of shifts) {
    ctx.save();
    if (shift !== 0) ctx.translate(shift, 0);
    fn(shift);
    ctx.restore();
  }
}
