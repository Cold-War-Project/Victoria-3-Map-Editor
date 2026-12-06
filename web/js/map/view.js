import { S } from "../core/store.js";
import { setDefaultTool, setupTools } from "../core/tools.js";
import { $, esc, fmt } from "../core/dom.js";
import { status } from "./load.js";
import { clickAt } from "../panel/info.js";
import { lensText, lensValue } from "../view/lenses.js";
import { drawTowns, heightAt } from "../view/terrain.js";
import { drawStraits, straitAt, straitKind, straitName } from "../view/straits.js";
import { drawRoutes } from "../view/routes-land.js";
import { drawCanalRoute } from "../features/canal-route.js";
import { drawRoads } from "../features/roads.js";
import { drawEditOverlay } from "../edit/overlay.js";
import { canvas, ctx, mapPoint, view } from "../core/canvas.js";
import { NONE } from "../core/mapdata.js";
// ---------- view: zoom and pan ----------
export function resize() {
  const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
  draw();
}
export function fitView() {
  const r = canvas.getBoundingClientRect();
  view.scale = Math.min(r.width / S.W, r.height / S.H);
  view.ox = (r.width - S.W * view.scale) / 2; view.oy = (r.height - S.H * view.scale) / 2;
}
export function draw() {
  const dpr = window.devicePixelRatio || 1;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#0d1117"; ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (!S.modeCanvas) return;
  ctx.imageSmoothingEnabled = view.scale < 1;
  ctx.setTransform(view.scale * dpr, 0, 0, view.scale * dpr, view.ox * dpr, view.oy * dpr);
  for (const shift of [-S.W, 0, S.W]) ctx.drawImage(S.modeCanvas, shift, 0);  // the map wraps east-west
  if (S.mode === "terrain" && S.TERR) drawTowns();
  if (S.CR && S.editOn) drawCanalRoute();
  if (S.RD && S.editOn && S.editView === "edit" && S.editTab === "state" && !S.RD.error) drawRoads();  // the Roads box is on the State tab
  if (S.showStraits && S.ADJ) drawStraits(dpr);
  if (S.routeOn) drawRoutes();
  drawEditOverlay();
}
export function toMap(ev) {
  const [mx, my] = mapPoint(ev);
  let x = Math.floor(mx);
  const y = Math.floor(my);
  x = ((x % S.W) + S.W) % S.W;
  return { x, y, ok: y >= 0 && y < S.H };
}

export function provAt(ev) {
  const m = toMap(ev);
  if (!m.ok || !S.pidx) return { ...m, i: -1 };
  const i = S.pidx[m.y * S.W + m.x];
  return { ...m, i: i === NONE ? -1 : i };
}
export function hover(ev) {
  if (!S.D || !S.pidx) return;
  const h = provAt(ev);
  if (!h.ok) return;
  const adj = straitAt(ev);
  if (adj !== S.hoverAdj) { S.hoverAdj = adj; draw(); }
  let txt = `<span>x <b>${h.x}</b> y <b>${h.y}</b></span>`;
  if (adj) { status(txt + `<span>Crossing <b>${esc(straitName(adj) || adj.type)}</b>: ${esc(straitKind(adj))}</span><span>${adj.from} → ${adj.to}</span><span>Click for details</span>`); return; }
  if (h.i >= 0) {
    const st = S.D.pstate[h.i], ow = S.D.powner[h.i], ty = S.D.ptype[h.i];
    txt += `<span>Province <b>${S.D.provinces[h.i]}</b>${ty === 1 ? " (sea)" : ty === 2 ? " (lake)" : ""}</span>`;
    if (st >= 0) txt += `<span>State <b>${esc(S.D.states[st].name)}</b></span>`;
    if (st >= 0 && S.D.states[st].city) txt += `<span>City <b>${esc(S.D.states[st].city)}</b></span>`;
    if (ow >= 0) txt += `<span>Owner <b>${esc(S.D.countries[ow].name)}</b></span>`;
    if (S.mode === "lens" && S.LENS) { const v = lensValue(h.i); if (v !== undefined) txt += `<span>${esc(S.LENS.title)}: <b>${esc(lensText(v))}</b></span>`; }
    if (S.TERR && S.TERR.h && (S.mode === "terrain" || S.canalOn)) txt += `<span>Height <b>${fmt(heightAt(h.x, h.y))}</b></span>`;
  } else txt += "<span>Unknown colour</span>";
  status(txt);
}

// what this part of the page does when the page starts
export function setup() {
  canvas.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const r = canvas.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const f = Math.exp(-ev.deltaY * 0.0015);
    const ns = Math.max(0.05, Math.min(16, view.scale * f));
    view.ox = mx - (mx - view.ox) * (ns / view.scale);
    view.oy = my - (my - view.oy) * (ns / view.scale);
    view.scale = ns; draw();
  }, { passive: false });
  S.drag = null;
  // with no map tool taking the mouse: drag to move the map, click to select, hover to show what's there
  setDefaultTool({
    down(ev) { S.drag = { x: ev.clientX, y: ev.clientY, ox: view.ox, oy: view.oy, moved: false }; },
    up(ev) {
      if (S.drag && !S.drag.moved && ev.target === canvas) clickAt(ev);
      S.drag = null; $("mapwrap").classList.remove("dragging");
    },
    move(ev) {
      if (S.editOn && S.editPick === "lineB" && S.lineA && ev.target === canvas) { const m = toMap(ev); if (m.ok) { S.lineHover = [m.x, m.y]; draw(); } }
      if (S.drag) {
        const dx = ev.clientX - S.drag.x, dy = ev.clientY - S.drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 4) { S.drag.moved = true; $("mapwrap").classList.add("dragging"); }
        view.ox = S.drag.ox + dx; view.oy = S.drag.oy + dy; draw();
      } else if (ev.target === canvas) hover(ev);
    },
  });
  setupTools();
  window.addEventListener("resize", resize);
}
