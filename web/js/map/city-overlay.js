import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { getJSON } from "../core/api.js";
import { canvas, ctx, view } from "../core/canvas.js";
import { normalizeViewX, unwrapDeltaX, unwrapPolyline } from "./wrap.js";
import { status } from "./load.js";

// ---------- Layer 4 extension: Live on-map City-Footprint vs Railway Overlap Preview ----------
// Draws scaled approximate city grid circles (radius proportional to GRID_SCALE * sqrt(max_residential_buildings))
// alongside live .splnet road/railway ribbons (scaled by spline_styles width), highlighting any hub whose
// city footprint intersects a passing railway or road ribbon in amber.

const FOOTPRINT_K = 0.55;
const KIND_MULT = { city: 1.0, port: 0.65, farm: 0.5, mine: 0.5, wood: 0.5 };

let loading = null;
let loadGen = 0;
let overlapCursor = 0;

function distPointToSegWrapped(px, py, ax, ay, bx, by, W) {
  const ux = unwrapDeltaX(px, ax, W);
  const dx = unwrapDeltaX(ax, bx, W);
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 > 1e-6 ? (-(ux * dx) + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  const cx = ux + t * dx;
  const cy = (ay + t * dy) - py;
  return Math.hypot(cx, cy);
}

export function computeCityOverlaps(data, W) {
  const baseRadius = Math.max(2.0, (data.grid_scale || 1.1) * Math.sqrt(Math.max(1, data.max_residential_buildings || 150)) * FOOTPRINT_K);
  const railW = (data.spline_widths && data.spline_widths.railroad) || 2.0;
  const roadW = (data.spline_widths && (data.spline_widths.pavedroad || data.spline_widths.dirtroad)) || 2.0;
  const links = (data.links || []).map((l) => {
    const u = unwrapPolyline(l.points, W);
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const p of u) {
      if (p[0] < minX) minX = p[0];
      if (p[0] > maxX) maxX = p[0];
      if (p[1] < minY) minY = p[1];
      if (p[1] > maxY) maxY = p[1];
    }
    const midX = (minX + maxX) * 0.5;
    const halfSpanX = (maxX - minX) * 0.5;
    return { ...l, unwrapped: u, minX, maxX, midX, halfSpanX, minY, maxY, halfW: (l.type === "railway" ? railW : roadW) * 0.5 };
  });

  const hubs = [];
  const overlappingHubs = [];
  let overlaps = 0;
  for (const h of data.hubs || []) {
    const radius = baseRadius * (KIND_MULT[h.kind] || 0.5);
    let hit = false;
    for (const l of links) {
      // Skip strips anchored directly at this exact hub (its own terminus); catch all passing-through ribbons
      if ((l.from_state === h.state && l.from_kind === h.kind) || (l.to_state === h.state && l.to_kind === h.kind)) {
        continue;
      }
      const thresh = radius + l.halfW;
      if (h.y + thresh < l.minY || h.y - thresh > l.maxY) continue;
      if (l.halfSpanX < W * 0.45 && Math.abs(unwrapDeltaX(h.x, l.midX, W)) > l.halfSpanX + thresh) continue;
      const pts = l.points;
      for (let i = 0; i < pts.length - 1; i++) {
        if (distPointToSegWrapped(h.x, h.y, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], W) <= thresh) {
          hit = true;
          break;
        }
      }
      if (hit) break;
    }
    const entry = { ...h, radius, overlap: hit };
    if (hit) {
      overlaps++;
      overlappingHubs.push(entry);
    }
    hubs.push(entry);
  }
  overlapCursor = 0;
  return { ...data, links, hubs, overlappingHubs, overlaps, baseRadius, railW, roadW };
}

export function jumpNextOverlap(drawFn) {
  const list = S.CITY_OV && S.CITY_OV.overlappingHubs;
  if (!list || !list.length) return false;
  const h = list[overlapCursor % list.length];
  const idx = (overlapCursor % list.length) + 1;
  overlapCursor = (overlapCursor + 1) % list.length;
  const r = canvas.getBoundingClientRect();
  view.scale = Math.max(view.scale, 5);
  view.ox = r.width / 2 - h.x * view.scale;
  view.oy = r.height / 2 - h.y * view.scale;
  normalizeViewX(r.width);
  status(`<span>Overlap ${idx}/${list.length}: <b>${h.name || h.state}</b> (${h.kind})</span>`);
  if (drawFn) drawFn();
  return true;
}

export async function loadCityOverlay(force = false) {
  if (S.CITY_OV && !force) return S.CITY_OV;
  if (loading && !force) return loading;
  const gen = ++loadGen;
  const req = getJSON("/api/splines/land")
    .then((data) => {
      if (gen !== loadGen) return S.CITY_OV;
      S.CITY_OV = computeCityOverlaps(data, S.W || 8192);
      return S.CITY_OV;
    })
    .finally(() => { if (loading === req) loading = null; });
  loading = req;
  return req;
}

export function drawCityFootprints(shift, cssW, cssH) {
  if (!S.layers || !S.layers.cityFootprints || !S.CITY_OV) return;
  const ov = S.CITY_OV;
  const s = view.scale;
  const vx0 = -view.ox / s - shift - 30;
  const vx1 = (cssW - view.ox) / s - shift + 30;
  const vy0 = -view.oy / s - 30;
  const vy1 = (cssH - view.oy) / s + 30;

  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  // 1. Render road & railway ribbons scaled by spline_styles width
  for (const l of ov.links) {
    if (l.maxY < vy0 || l.minY > vy1) continue;
    const pts = l.unwrapped;
    if (pts.length < 2) continue;
    const ribbonW = Math.max(1.2 / s, (l.type === "railway" ? ov.railW : ov.roadW) * 0.6);
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      const px = pts[i][0] + shift, py = pts[i][1];
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    if (l.type === "railway") {
      ctx.setLineDash([]);
      ctx.strokeStyle = "rgba(17, 24, 39, 0.88)";
      ctx.lineWidth = ribbonW + 1.2 / s;
      ctx.stroke();
      ctx.setLineDash([4 / s, 3 / s]);
      ctx.strokeStyle = "rgba(226, 232, 240, 0.92)";
      ctx.lineWidth = Math.max(0.9 / s, ribbonW * 0.65);
      ctx.stroke();
      ctx.setLineDash([]);
    } else {
      ctx.setLineDash([]);
      ctx.strokeStyle = "rgba(180, 118, 52, 0.82)";
      ctx.lineWidth = ribbonW;
      ctx.stroke();
    }
  }

  // 2. Render scaled city-footprint circles + amber overlap warning rings
  for (const h of ov.hubs) {
    const hx = h.x + shift, hy = h.y;
    if (hx + h.radius < vx0 || hx - h.radius > vx1 || hy + h.radius < vy0 || hy - h.radius > vy1) continue;
    ctx.beginPath();
    ctx.arc(hx, hy, h.radius, 0, Math.PI * 2);
    if (h.overlap) {
      ctx.fillStyle = "rgba(245, 158, 11, 0.24)";
      ctx.fill();
      ctx.setLineDash([5 / s, 3 / s]);
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2.4 / s;
      ctx.stroke();
      ctx.setLineDash([]);
    } else {
      ctx.fillStyle = "rgba(56, 189, 248, 0.14)";
      ctx.fill();
      ctx.strokeStyle = "rgba(56, 189, 248, 0.72)";
      ctx.lineWidth = 1.4 / s;
      ctx.stroke();
    }
  }

  ctx.restore();
}

export function setup() {
  S.CITY_OV = null;
  onEvent("edit:refresh", () => {
    S.CITY_OV = null;
    if (S.layers && S.layers.cityFootprints) loadCityOverlay(true).catch(() => {});
  });
}
