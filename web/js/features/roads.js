import { registerTool } from "../core/tools.js";
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { draw } from "../map/view.js";
import { canalCurve } from "./canal-route.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { canvas, ctx, mapPoint, view } from "../core/canvas.js";
import { unwrapDeltaX, unwrapPolyline, wrapX } from "../map/wrap.js";
import { getJSON } from "../core/api.js";
import { registerBanner } from "../edit/picks.js";
import { setMapDomain } from "../app/shell.js";
// ---------- Forgiving Roads & Railways Spline Planner ----------
// Curvature-preserving RDP proxy handles on open, Edit raw 6px nodes toggle, Simplify,
// 10-screen-pixel hit-gated dblclick insertion with hover '+' ghost indicator, and local Ctrl+Z/Y draft undo.

export const HUB_WORD = { city: "town", farm: "farm", mine: "mine", port: "port", wood: "logging camp" };

// Curvature-preserving Ramer-Douglas-Peucker simplification (always preserves start & end hubs)
export function rdpSimplify(pts, eps = 3.5) {
  if (!pts || pts.length <= 2) return pts ? pts.map((p) => p.slice()) : [];
  let maxD = -1, idx = 0;
  const [x1, y1] = pts[0], [x2, y2] = pts[pts.length - 1];
  const dx = x2 - x1, dy = y2 - y1, len2 = dx * dx + dy * dy;
  for (let i = 1; i < pts.length - 1; i++) {
    const [px, py] = pts[i];
    const t = len2 ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2)) : 0;
    const d = Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
    if (d > maxD) { maxD = d; idx = i; }
  }
  if (maxD > eps) {
    const left = rdpSimplify(pts.slice(0, idx + 1), eps);
    const right = rdpSimplify(pts.slice(idx), eps);
    return left.slice(0, -1).concat(right);
  }
  return [pts[0].slice(), pts[pts.length - 1].slice()];
}

export function closestSegmentHit(points, mx, my, maxScreenPx = 10) {
  if (!points || points.length < 2) return null;
  const maxMapDist = maxScreenPx / Math.max(0.05, view.scale);
  let best = null, bd = maxMapDist;
  for (let k = 0; k < points.length - 1; k++) {
    const [x1, y1] = points[k], [x2, y2] = points[k + 1];
    const dx = unwrapDeltaX(x1, x2, S.W), dy = y2 - y1;
    const px = x1 + unwrapDeltaX(x1, mx, S.W);
    const t = Math.max(0, Math.min(1, ((px - x1) * dx + (my - y1) * dy) / (dx * dx + dy * dy || 1)));
    const ix = x1 + t * dx, iy = y1 + t * dy;
    const d = Math.hypot(px - ix, my - iy);
    if (d <= bd) {
      bd = d;
      best = { seg: k, x: +wrapX(ix, S.W).toFixed(2), y: +iy.toFixed(2), dist: d };
    }
  }
  return best;
}

function pushRoadUndo() {
  if (!S.RR) return;
  S.RR.undoStack = S.RR.undoStack || [];
  S.RR.undoStack.push(S.RR.points.map((p) => p.slice()));
  if (S.RR.undoStack.length > 50) S.RR.undoStack.shift();
  S.RR.redoStack = [];
}

export async function loadRoads(key) {
  S.rdLoading = key;
  const r = await fetch("/api/edit/roads?state=" + encodeURIComponent(key));
  const j = await r.json();
  S.rdLoading = null;
  S.RD = r.ok ? j : { state: key, error: j.error };
  refreshBox("roads");
  draw();
}

export function roadHtml(key) {
  const s = key && S.D.states.find((x) => x.key === key);
  if (!s || s.sea) return "";
  let h = `<div class="edbox">`;
  if (!S.RD || S.RD.state !== key) { if (S.rdLoading !== key) loadRoads(key); return h + `<div class="busy">Reading the links…</div></div>`; }
  if (S.RD.error) return h + `<div class="issue warning">${esc(S.RD.error)}</div></div>`;
  const kinds = Object.keys(S.RD.hubs);
  h += `<div class="sub">${esc(S.RD.name)} has ${S.RD.links.length} link(s) (on the map: <b class="rail-swatch">railways</b> dashed black/white, <b class="road-swatch">roads</b> solid brown). Spots: ${kinds.map((k) => HUB_WORD[k]).join(", ") || "none (it needs map pictures first)"}.</div>`;
  h += `<div class="row"><button type="button" class="small" id="edRdToCityScale">City Scale &amp; Road Width…</button></div>`;
  h += `<table>${S.RD.neighbours.map((n, i) => `<tr><td>${esc(n.name)}${n.via !== "border" ? ` <span class="sub">(across ${esc(n.via === "sea" ? "the sea" : n.via)})</span>` : ""}</td>
    <td class="sub">${n.links.length ? n.links.map((l) => `${l.type} ${HUB_WORD[l.from_kind] || l.from_kind}–${HUB_WORD[l.to_kind] || l.to_kind}`).join(", ") : "no link"}</td>
    <td><button type="button" data-rdplan="${i}">Plan</button></td></tr>`).join("")}</table>`;
  const inner = S.RD.links.filter((l) => l.to === S.RD.state);
  if (inner.length) h += `<div class="sub">Inside the state: ${inner.map((l) => `${l.type} ${HUB_WORD[l.from_kind] || l.from_kind}–${HUB_WORD[l.to_kind] || l.to_kind}`).join(", ")}.</div>`;
  h += `<div class="rt-row">Kind <select aria-label="Kind of link" class="keep-order" id="edRdType"><option value="railway"${S.rrType === "railway" ? " selected" : ""}>Railway</option><option value="road"${S.rrType === "road" ? " selected" : ""}>Road</option></select>
    <button type="button" id="edRdAll" class="main">Connect to all neighbours</button></div>
    <div class="sub">Neighbours with no link get one, town to town; links of the other kind become this kind (their path stays).</div>`;
  if (S.RD.links.length) h += `<div class="rt-row"><button type="button" id="edRdRedo">Redo routes along the ground</button>
    Long detours: <select aria-label="Long detours" class="keep-order" id="edRdDetour"><option value="keep"${S.rdDetour === "keep" ? " selected" : ""}>keep the old path</option><option value="take"${S.rdDetour === "take" ? " selected" : ""}>take the new path anyway</option></select></div>`;
  if (S.RR) h += roadPlannerHtml();
  return h + `</div>`;
}

export function roadPlannerHtml() {
  const hubsOf = (key) => key === S.RD.state ? Object.keys(S.RD.hubs) : (S.RR.toHubs || ["city"]);
  const sel = (id, key, cur) => `<select aria-label="${id.endsWith("From") ? "From" : "To"}" class="keep-order" id="${id}">${hubsOf(key).map((k) => `<option value="${k}"${k === cur ? " selected" : ""}>${HUB_WORD[k] || k}</option>`).join("")}</select>`;
  const len = S.RR.points.reduce((a, p, i) => i ? a + Math.hypot(p[0] - S.RR.points[i - 1][0], p[1] - S.RR.points[i - 1][1]) : 0, 0);
  const canUndo = (S.RR.undoStack || []).length > 0;
  const canRedo = (S.RR.redoStack || []).length > 0;
  return `<div class="sec-card">
    <h3>Route planner: ${esc(S.RD.name)} → ${esc(S.RR.toName)}</h3>
    <div class="rt-row">From ${sel("edRrFrom", S.RD.state, S.RR.from_kind)} to ${sel("edRrTo", S.RR.to, S.RR.to_kind)} as <select aria-label="Kind of link" class="keep-order" id="edRrType"><option value="railway"${S.RR.type === "railway" ? " selected" : ""}>railway</option><option value="road"${S.RR.type === "road" ? " selected" : ""}>road</option></select></div>
    <div class="sub">${S.RR.points.length} handle(s) · ~${fmt(Math.round(len))} units${S.RR.water ? ` · <span class="problem">crosses ${S.RR.water} px water</span>` : ""}${S.RR.existing ? " · replaces link" : ""}.</div>
    <label class="lay-chk"><input type="checkbox" id="edRrRaw"${S.RR.rawMode ? " checked" : ""}> Edit raw 6px nodes</label>
    <div class="row">
      <button type="button" class="small" id="edRrSimplify">Simplify</button>
      <button type="button" class="small" id="edRrUndo"${canUndo ? "" : " disabled"} title="Local draft undo (Ctrl+Z)">Draft Undo</button>
      <button type="button" class="small" id="edRrRedo"${canRedo ? "" : " disabled"} title="Local draft redo (Ctrl+Y)">Draft Redo</button>
    </div>
    <div class="sub"><b>Drag</b> handles · <b>Double-click</b> within 10px of route (hover <b>+</b>) to add · <b>Right-click</b> handle to remove.</div>
    <div class="row">
      <button type="button" id="edRrUse" class="main">Add route to change list</button>
      <button type="button" id="edRrSuggest">Suggest again</button>
      ${S.RR.existing ? `<button type="button" id="edRrDel" class="danger">Remove link</button>` : ""}
      <button type="button" id="edRrClose">Close</button>
    </div>
  </div>`;
}

export async function openRoad(n, fromKind, toKind) {
  const nb = S.RD.neighbours[n];
  const info = await getJSON("/api/edit/roads?state=" + encodeURIComponent(nb.key)).catch(() => ({ hubs: { city: 1 } }));
  S.RR = {
    n, to: nb.key, toName: nb.name, toHubs: Object.keys(info.hubs || { city: 1 }),
    type: S.rrType, points: [], rawPoints: [], rawMode: false, water: 0,
    undoStack: [], redoStack: [], hoverInsert: null,
  };
  const ex = S.RD.links.find((l) => l.to === nb.key && (!fromKind || l.from_kind === fromKind) && (!toKind || l.to_kind === toKind));
  S.RR.from_kind = fromKind || (ex ? ex.from_kind : "city");
  S.RR.to_kind = toKind || (ex ? ex.to_kind : "city");
  const same = S.RD.links.find((l) => l.to === nb.key && l.from_kind === S.RR.from_kind && l.to_kind === S.RR.to_kind);
  S.RR.existing = !!same;
  if (same) {
    S.RR.type = same.type;
    S.RR.rawPoints = same.points.map((p) => p.slice());
    S.RR.points = rdpSimplify(S.RR.rawPoints, 3.5);
  } else {
    await suggestRoad();
  }
  roadZoom(); editPanel(); draw();
}

export function thinPoints(P, every) {
  const out = [P[0]];
  let walked = 0;
  for (let i = 1; i < P.length - 1; i++) { walked += Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]); if (walked >= every) { out.push(P[i].slice()); walked = 0; } }
  out.push(P[P.length - 1]);
  return out;
}

export async function suggestRoad() {
  status(`<span class="busy">Finding a ${S.RR.type === "road" ? "road" : "railway"} path that follows the ground…</span>`);
  const r = await fetch(`/api/edit/road_suggest?from=${S.RD.state}&from_kind=${S.RR.from_kind}&to=${S.RR.to}&to_kind=${S.RR.to_kind}&type=${S.RR.type}`);
  const j = await r.json();
  if (!r.ok) { S.editMsg = j.error; status(`<span class="problem">${esc(j.error)}</span>`); return; }
  if (S.RR.points.length) pushRoadUndo();
  S.RR.rawPoints = j.points.map((p) => p.slice());
  S.RR.points = S.RR.rawMode ? S.RR.rawPoints.map((p) => p.slice()) : rdpSimplify(S.RR.rawPoints, 3.0);
  S.RR.water = j.water;
  status(`<span>Suggested ${j.type || "path"}: ~${fmt(Math.round(j.length))} map units${j.water ? `, crossing ${j.water} px water` : ""}.</span>`);
}

export function roadZoom() {
  if (!S.RR || !S.RR.points.length) return;
  const xs = S.RR.points.map((p) => p[0]), ys = S.RR.points.map((p) => p[1]);
  const r = canvas.getBoundingClientRect(), w = Math.max(40, Math.max(...xs) - Math.min(...xs)), h = Math.max(40, Math.max(...ys) - Math.min(...ys));
  view.scale = Math.min(12, r.width / (w * 1.5), r.height / (h * 1.5));
  view.ox = r.width / 2 - ((Math.min(...xs) + Math.max(...xs)) / 2) * view.scale;
  view.oy = r.height / 2 - ((Math.min(...ys) + Math.max(...ys)) / 2) * view.scale;
}

export function roadWire(on) {
  on("edRdToCityScale", () => setMapDomain("towns"));
  document.querySelectorAll("[data-rdplan]").forEach((b) => (b.onclick = () => openRoad(+b.dataset.rdplan)));
  const t = $("edRdType"); if (t) t.onchange = () => { S.rrType = t.value; };
  on("edRdAll", () => editSend("op", { op: { op: "roads_connect", state: S.RD.state, type: S.rrType } }).then((j) => { if (j) { S.RR = null; editPanel(); } }));
  const dt = $("edRdDetour"); if (dt) dt.onchange = () => { S.rdDetour = dt.value; };
  on("edRdRedo", () => { status('<span class="busy">Re-planning the routes along the ground…</span>'); editSend("op", { op: { op: "roads_redo", state: S.RD.state, detours: S.rdDetour } }).then((j) => { if (j) { S.RR = null; editPanel(); } }); });
  if (!S.RR) return;
  const f = $("edRrFrom"), to = $("edRrTo"), ty = $("edRrType"), rawChk = $("edRrRaw");
  if (f) f.onchange = () => openRoad(S.RR.n, f.value, to.value);
  if (to) to.onchange = () => openRoad(S.RR.n, f.value, to.value);
  if (ty) ty.onchange = () => { S.RR.type = ty.value; };
  if (rawChk) rawChk.onchange = () => {
    pushRoadUndo();
    S.RR.rawMode = !!rawChk.checked;
    if (S.RR.rawMode) {
      const dense = canalCurve(S.RR.points, 6);
      S.RR.points = dense.map((p) => [+p[0].toFixed(2), +p[1].toFixed(2)]);
    } else {
      S.RR.points = rdpSimplify(S.RR.points, 3.5);
    }
    editPanel(); draw();
  };
  on("edRrSimplify", () => {
    pushRoadUndo();
    S.RR.points = rdpSimplify(S.RR.points, 4.5);
    S.RR.rawMode = false;
    editPanel(); draw();
  });
  on("edRrUndo", () => { S.splineUndo("road"); });
  on("edRrRedo", () => { S.splineRedo("road"); });
  on("edRrSuggest", () => suggestRoad().then(() => { editPanel(); draw(); }));
  on("edRrClose", () => { S.RR = null; editPanel(); draw(); });
  on("edRrUse", () => {
    const key = S.RD.state;
    editSend("op", { op: { op: "road", type: S.RR.type, from: key, from_kind: S.RR.from_kind, to: S.RR.to, to_kind: S.RR.to_kind, points: S.RR.points } })
      .then((j) => { if (j) { S.RR = null; editPanel(); } });
  });
  on("edRrDel", () => {
    const key = S.RD.state;
    editSend("op", { op: { op: "road_remove", from: key, from_kind: S.RR.from_kind, to: S.RR.to, to_kind: S.RR.to_kind } })
      .then((j) => { if (j) { S.RR = null; editPanel(); } });
  });
}

export function drawRoads() {
  const s = view.scale;
  ctx.lineJoin = "round"; ctx.lineCap = "round";
  for (const l of S.RD.links || []) {
    if (l.points.length < 2) continue;
    const u = unwrapPolyline(l.points, S.W);
    ctx.beginPath(); u.forEach((p, k) => (k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
    if (l.type === "railway") {
      ctx.setLineDash([]); ctx.strokeStyle = "#111"; ctx.lineWidth = 3 / s; ctx.stroke();
      ctx.setLineDash([4 / s, 4 / s]); ctx.strokeStyle = "#f2f2f2"; ctx.lineWidth = 1.6 / s; ctx.stroke(); ctx.setLineDash([]);
    } else { ctx.strokeStyle = "#5a3412"; ctx.lineWidth = 3 / s; ctx.stroke(); ctx.strokeStyle = "#c8893c"; ctx.lineWidth = 1.8 / s; ctx.stroke(); }
  }
  for (const [, h] of Object.entries(S.RD.hubs || {})) {
    ctx.fillStyle = "#ffd24a"; ctx.strokeStyle = "#000"; ctx.lineWidth = 1 / s;
    ctx.beginPath(); ctx.arc(h.at[0], h.at[1], 3 / s, 0, 7); ctx.fill(); ctx.stroke();
  }
  if (!S.RR || S.RR.points.length < 2) return;
  const uPts = unwrapPolyline(S.RR.points, S.W);
  const c = canalCurve(uPts);
  ctx.strokeStyle = "#000b"; ctx.lineWidth = 5 / s; ctx.beginPath(); c.forEach((p, k) => (k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke();
  ctx.strokeStyle = "#5ff0ff"; ctx.lineWidth = 2.5 / s; ctx.stroke();

  // Hover '+' ghost insertion indicator when cursor is within 10 screen pixels of a segment
  if (S.RR.hoverInsert) {
    const hi = S.RR.hoverInsert;
    ctx.save();
    ctx.fillStyle = "#2563eb";
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5 / s;
    ctx.beginPath(); ctx.arc(hi.x, hi.y, 7 / s, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.font = `bold ${11 / s}px sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText("+", hi.x, hi.y);
    ctx.restore();
  }

  uPts.forEach((p, k) => {
    const end = k === 0 || k === uPts.length - 1;
    ctx.fillStyle = end ? "#ffd24a" : "#fff"; ctx.strokeStyle = "#000"; ctx.lineWidth = 1.5 / s;
    ctx.beginPath(); ctx.arc(p[0], p[1], (end ? 5 : 4) / s, 0, 7); ctx.fill(); ctx.stroke();
  });
}

export function roadHandleAt(ev) {
  const [mx, my] = mapPoint(ev);
  const wx = wrapX(mx, S.W);
  let best = -1, bd = 8 / view.scale;
  S.RR.points.forEach((p, k) => { const d = Math.hypot(unwrapDeltaX(wx, p[0], S.W), p[1] - my); if (d < bd) { bd = d; best = k; } });
  return best;
}

export function setup() {
  registerBox({ id: "roads", tab: "roads", order: 10, title: "Roads and railways", help: "Plan roads and railways with forgiving proxy handles, 10px '+' insertion, and local draft undo.", guide: "g-roads", open: true, empty: "Select a land state first: <b>Double-Click</b> one of its provinces on the map.",
    html: (ctx) => roadHtml(ctx.guessKey), wire: roadWire });
  onEvent("edit:refresh", () => { S.RD = null; });
  S.RD = null; S.rdLoading = null; S.RR = null; S.rrDrag = null; S.rrType = "railway"; S.rdDetour = "keep";

  // Unified local spline draft undo/redo hook consumed by app/keymap.js
  S.splineUndo = (which) => {
    const obj = which === "road" ? S.RR : S.CR;
    if (!obj || !obj.undoStack || !obj.undoStack.length) return false;
    obj.redoStack = obj.redoStack || [];
    obj.redoStack.push(obj.points.map((p) => p.slice()));
    obj.points = obj.undoStack.pop();
    editPanel(); draw();
    return true;
  };
  S.splineRedo = (which) => {
    const obj = which === "road" ? S.RR : S.CR;
    if (!obj || !obj.redoStack || !obj.redoStack.length) return false;
    obj.undoStack = obj.undoStack || [];
    obj.undoStack.push(obj.points.map((p) => p.slice()));
    obj.points = obj.redoStack.pop();
    editPanel(); draw();
    return true;
  };

  registerBanner({
    order: 60, active: () => !!S.RR, stop: "Close the planner", onStop: () => { S.RR = null; editPanel(); draw(); },
    text: () => "Route planner: drag handles, double-click within 10px (+) to add, right-click handle to remove, Ctrl+Z for local draft undo.",
  });

  // Hover '+' ghost indicator on road segments
  canvas.addEventListener("mousemove", (ev) => {
    if (!S.RR || !S.editOn || S.rrDrag !== null) return;
    if (roadHandleAt(ev) >= 0) {
      if (S.RR.hoverInsert) { S.RR.hoverInsert = null; draw(); }
      return;
    }
    const [mx, my] = mapPoint(ev);
    const hit = closestSegmentHit(S.RR.points, wrapX(mx, S.W), my, 10);
    const changed = !!hit !== !!S.RR.hoverInsert || (hit && S.RR.hoverInsert && (hit.x !== S.RR.hoverInsert.x || hit.y !== S.RR.hoverInsert.y));
    S.RR.hoverInsert = hit;
    if (changed) draw();
  });

  registerTool({
    name: "road route points", order: 20,
    down(ev) {
      if (!(S.RR && S.editOn && ev.button === 0)) return false;
      const k = roadHandleAt(ev);
      if (!(k > 0 && k < S.RR.points.length - 1)) return false;
      pushRoadUndo();
      S.rrDrag = k; return true;
    },
    move(ev) {
      if (S.rrDrag === null) return false;
      const [x, y] = mapPoint(ev);
      S.RR.points[S.rrDrag] = [+wrapX(x, S.W).toFixed(2), +y.toFixed(2)];
      draw(); return true;
    },
    up() {
      if (S.rrDrag === null) return false;
      S.rrDrag = null; editPanel(); return true;
    },
    dblclick(ev) {
      if (!S.RR || !S.editOn || S.CR) return false;
      const [mx, my] = mapPoint(ev);
      const hit = closestSegmentHit(S.RR.points, wrapX(mx, S.W), my, 10);
      if (!hit) return true; // Strictly gated: >10 screen px away does NOT insert a stray vertex
      pushRoadUndo();
      S.RR.points.splice(hit.seg + 1, 0, [hit.x, hit.y]);
      S.RR.hoverInsert = null;
      editPanel(); draw();
      return true;
    },
    contextmenu(ev) {
      if (!S.RR || !S.editOn || S.CR) return false;
      const k = roadHandleAt(ev); if (k < 0) return false;
      ev.preventDefault();
      if (k === 0 || k === S.RR.points.length - 1) { status("<span>The two ends stay on the spots. Pick other spots with From and To.</span>"); return true; }
      pushRoadUndo();
      S.RR.points.splice(k, 1); editPanel(); draw();
      return true;
    },
  });
}
