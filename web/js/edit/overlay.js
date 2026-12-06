import { S } from "../core/store.js";
import { drawPicturePins } from "../features/pictures.js";
import { drawPort } from "../features/port.js";
import { pIndex } from "../core/mapdata.js";
import { ctx, view } from "../core/canvas.js";
export function drawEditOverlay() {
  if (!S.editOn) return;
  drawPicturePins();
  if (S.PORT && S.PORT.pick && S.editView === "edit") drawPort();
  const lw = 2 / view.scale;
  if (S.STR && S.STR.start && S.STR.stop) {
    const s = view.scale;
    ctx.setLineDash([6 / s, 4 / s]); ctx.strokeStyle = "#ffd24a"; ctx.lineWidth = 3 / s;
    ctx.beginPath(); ctx.moveTo(S.STR.start[0] + 0.5, S.STR.start[1] + 0.5); ctx.lineTo(S.STR.stop[0] + 0.5, S.STR.stop[1] + 0.5); ctx.stroke(); ctx.setLineDash([]);
    for (const [p, c] of [[S.STR.start, "#5ff0ff"], [S.STR.stop, "#5ff0ff"]]) { ctx.fillStyle = c; ctx.beginPath(); ctx.arc(p[0] + 0.5, p[1] + 0.5, 4 / s, 0, 7); ctx.fill(); }
    S.STR.land.forEach((id, n) => {
      const i = id ? pIndex(id) : -1; if (i < 0 || S.bx1[i] < 0) return;
      const p = S.STR.landAt[n] || [(S.bx0[i] + S.bx1[i]) / 2, (S.by0[i] + S.by1[i]) / 2];
      ctx.fillStyle = "#ff8cf0"; ctx.beginPath(); ctx.arc(p[0] + 0.5, p[1] + 0.5, 4 / s, 0, 7); ctx.fill();
      ctx.font = `${12 / s}px Segoe UI`; ctx.strokeStyle = "#000"; ctx.lineWidth = 3 / s; ctx.strokeText("land " + (n + 1), p[0] + 6 / s, p[1]); ctx.fillText("land " + (n + 1), p[0] + 6 / s, p[1]);
    });
  }
  if (S.lineA) {
    const b = S.lineB || S.lineHover;
    ctx.fillStyle = "#ffd24a"; ctx.fillRect(S.lineA[0], S.lineA[1], 1, 1);
    if (b) { ctx.strokeStyle = "#ffd24a"; ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(S.lineA[0] + 0.5, S.lineA[1] + 0.5); ctx.lineTo(b[0] + 0.5, b[1] + 0.5); ctx.stroke(); }
  }
  if (S.selStroke && S.selTool === "tbrush") {
    ctx.strokeStyle = "rgba(120,220,120,0.6)"; ctx.lineWidth = S.tBrush * 2; ctx.lineCap = "round"; ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(S.selStroke[0][0] + 0.5, S.selStroke[0][1] + 0.5);
    for (const p of S.selStroke) ctx.lineTo(p[0] + 0.5, p[1] + 0.5);
    if (S.selStroke.length === 1) ctx.lineTo(S.selStroke[0][0] + 0.6, S.selStroke[0][1] + 0.5);
    ctx.stroke();
  } else if (S.selStroke && S.selStroke.length > 1) {
    ctx.strokeStyle = "#5ff0ff"; ctx.fillStyle = "rgba(95,240,255,0.15)"; ctx.lineWidth = lw; ctx.setLineDash([6 / view.scale, 4 / view.scale]);
    ctx.beginPath();
    if (S.selTool === "box") { const [a, b] = S.selStroke; ctx.rect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])); }
    else { ctx.moveTo(S.selStroke[0][0], S.selStroke[0][1]); for (const p of S.selStroke) ctx.lineTo(p[0], p[1]); ctx.closePath(); }
    ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
  }
  if (S.paintStroke && S.paintStroke.length) {
    ctx.strokeStyle = "rgba(255,210,74,0.55)"; ctx.fillStyle = "rgba(255,210,74,0.55)";
    ctx.lineWidth = S.brush * 2; ctx.lineCap = "round"; ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(S.paintStroke[0][0] + 0.5, S.paintStroke[0][1] + 0.5);
    for (const p of S.paintStroke) ctx.lineTo(p[0] + 0.5, p[1] + 0.5);
    if (S.paintStroke.length === 1) ctx.lineTo(S.paintStroke[0][0] + 0.51, S.paintStroke[0][1] + 0.5);
    ctx.stroke();
  }
}
