import { S } from "../core/store.js";
import { drawPicturePins } from "../features/pictures.js";
import { drawPort } from "../features/port.js";
import { drawBrushOverlay } from "../features/brush.js";
import { drawStraightKnifeOverlay } from "../features/shapes.js";
import { drawSubdividePreview } from "../features/subdivide.js";
import { pIndex } from "../core/mapdata.js";
import { ctx, view } from "../core/canvas.js";
import { unwrapDeltaX, unwrapPolyline } from "../map/wrap.js";

export function drawEditOverlay(shift = 0) {
  if (!S.editOn) return;
  drawSubdividePreview();
  drawBrushOverlay();
  drawStraightKnifeOverlay();
  drawPicturePins(shift);
  if (S.PORT && S.PORT.pick && S.editView === "edit") drawPort();
  const lw = 2 / view.scale;
  if (S.STR && S.STR.start && S.STR.stop) {
    const s = view.scale;
    const dx = unwrapDeltaX(S.STR.start[0], S.STR.stop[0], S.W);
    const stopX = S.STR.start[0] + dx, stopY = S.STR.stop[1];
    ctx.setLineDash([6 / s, 4 / s]); ctx.strokeStyle = "#ffd24a"; ctx.lineWidth = 3 / s;
    ctx.beginPath(); ctx.moveTo(S.STR.start[0] + 0.5, S.STR.start[1] + 0.5); ctx.lineTo(stopX + 0.5, stopY + 0.5); ctx.stroke(); ctx.setLineDash([]);
    for (const [p, c] of [[S.STR.start, "#5ff0ff"], [[stopX, stopY], "#5ff0ff"]]) { ctx.fillStyle = c; ctx.beginPath(); ctx.arc(p[0] + 0.5, p[1] + 0.5, 4 / s, 0, 7); ctx.fill(); }
    S.STR.land.forEach((id, n) => {
      const i = id ? pIndex(id) : -1; if (i < 0 || S.bx1[i] < 0) return;
      const p = S.STR.landAt[n] || [(S.bx0[i] + S.bx1[i]) / 2, (S.by0[i] + S.by1[i]) / 2];
      ctx.fillStyle = "#ff8cf0"; ctx.beginPath(); ctx.arc(p[0] + 0.5, p[1] + 0.5, 4 / s, 0, 7); ctx.fill();
      ctx.font = `${12 / s}px Segoe UI`; ctx.strokeStyle = "#000"; ctx.lineWidth = 3 / s; ctx.strokeText("land " + (n + 1), p[0] + 6 / s, p[1]); ctx.fillText("land " + (n + 1), p[0] + 6 / s, p[1]);
    });
  }
  if (S.selStroke && S.selTool === "tbrush") {
    const u = unwrapPolyline(S.selStroke, S.W);
    ctx.strokeStyle = "rgba(34, 197, 94, 0.55)"; ctx.lineWidth = S.tBrush * 2; ctx.lineCap = "round"; ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(u[0][0] + 0.5, u[0][1] + 0.5);
    for (const p of u) ctx.lineTo(p[0] + 0.5, p[1] + 0.5);
    if (u.length === 1) ctx.lineTo(u[0][0] + 0.6, u[0][1] + 0.5);
    ctx.stroke();
  } else if (S.selStroke && S.selStroke.length > 1) {
    const u = unwrapPolyline(S.selStroke, S.W);
    ctx.strokeStyle = "#5ff0ff"; ctx.fillStyle = "rgba(95,240,255,0.15)"; ctx.lineWidth = lw; ctx.setLineDash([6 / view.scale, 4 / view.scale]);
    ctx.beginPath();
    if (S.selTool === "box") { const [a, b] = u; ctx.rect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])); }
    else { ctx.moveTo(u[0][0], u[0][1]); for (const p of u) ctx.lineTo(p[0], p[1]); ctx.closePath(); }
    ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
  }
  if (S.paintStroke && S.paintStroke.length) {
    const u = unwrapPolyline(S.paintStroke, S.W);
    ctx.strokeStyle = "rgba(255,210,74,0.55)"; ctx.fillStyle = "rgba(255,210,74,0.65)";
    if ((S.brush ?? 2) <= 0) {
      ctx.beginPath();
      ctx.rect(Math.round(u[0][0]), Math.round(u[0][1]), 1, 1);
      for (let k = 1; k < u.length; k++) {
        const [x0, y0] = u[k - 1], [x1, y1] = u[k];
        const steps = Math.max(1, Math.ceil(Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0))));
        for (let t = 1; t <= steps; t++) {
          ctx.rect(Math.round(x0 + (x1 - x0) * t / steps), Math.round(y0 + (y1 - y0) * t / steps), 1, 1);
        }
      }
      ctx.fill();
    } else {
      ctx.lineWidth = S.brush * 2; ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.beginPath(); ctx.moveTo(u[0][0] + 0.5, u[0][1] + 0.5);
      for (const p of u) ctx.lineTo(p[0] + 0.5, p[1] + 0.5);
      if (u.length === 1) ctx.lineTo(u[0][0] + 0.51, u[0][1] + 0.5);
      ctx.stroke();
    }
  }
}
