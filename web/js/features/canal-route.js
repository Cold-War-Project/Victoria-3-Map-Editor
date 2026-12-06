import { registerTool } from "../core/tools.js";
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { render } from "../map/draw.js";
import { draw } from "../map/view.js";
import { heightAt, loadTerrain } from "../view/terrain.js";
import { straitName } from "../view/straits.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { canvas, ctx, mapPoint, view } from "../core/canvas.js";
import { getJSON } from "../core/api.js";
import { askFirst } from "../app/dialog.js";
import { registerBanner } from "../edit/picks.js";
// ---------- canal route planner ----------
// Pick a canal (an artificial strait); the engine suggests a route over the real ground (river pull, hill
// weight, round towns); drag the points, double-click the route to add one, right-click a point to remove it.
// "Use this route" keeps the route with the canal and places its model (a game model, or one built by Blender).
export function canalList() {
  const out = new Map();
  for (const a of S.ADJ || []) if (a.strait && a.strait.kind === "artificial") out.set(a.strait.key.replace(/^canal_/, ""), { key: a.strait.key.replace(/^canal_/, ""), name: straitName(a), adj: a });
  for (const k of Object.keys(S.CROUTES || {})) if (!out.has(k)) out.set(k, { key: k, name: k.replace(/_/g, " "), adj: null });
  return [...out.values()].sort((x, y) => x.name.localeCompare(y.name));
}
export function canalHtml() {
  let h = "";
  if (!S.CROUTES) { loadCanalRoutes().then(() => { refreshBox("canal-route"); }); return h + `<div class="busy">Loading…</div>`; }
  const list = canalList();
  if (!list.length) return h + `<div class="sub">Make a canal first (above), then plan where it runs over land.</div>`;
  h += `<div class="rt-row">Canal <select aria-label="Canal" id="edCrKey" style="flex:1">${list.map((c) => `<option value="${esc(c.key)}"${S.CR && S.CR.key === c.key ? " selected" : ""}>${esc(c.name)}${S.CROUTES[c.key] ? " (route planned)" : ""}</option>`).join("")}</select><button id="edCrOpen">${S.CR ? "Plan again" : "Plan the route"}</button></div>`;
  if (!S.CR) return h + `<div class="sub">Opens the Terrain map with a suggested route between the canal's two ends, which you can change.</div>`;
  const i = S.CR.info || {};
  h += `<div class="sub">${S.CR.points.length} points · <b>${fmt(Math.round(i.length || 0))}</b> map units long · ground from ${fmt(i.low || 0)} to <b>${fmt(i.high || 0)}</b>${i.near && i.near.length ? ` · <span class="problem">passes close to ${esc(i.near.join(", "))}</span>` : ""}</div>
    <div class="rt-row">Hill weight <input aria-label="Hill weight" type="range" id="edCrHill" min="0" max="4" step="0.25" value="${S.CR.hill}" style="flex:1"><span>${S.CR.hill}</span></div>
    <div class="rt-row">River pull <input aria-label="River pull" type="range" id="edCrPull" min="0" max="6" step="0.25" value="${S.CR.pull}" style="flex:1"><span>${S.CR.pull}</span></div>
    <div class="row"><button id="edCrSuggest">Suggest a route again</button></div>
    <div class="sub">Hill weight: how hard the route avoids high ground. River pull: how strongly it keeps to rivers. It always keeps 4 map units clear of towns. <b>Drag</b> a point to move it, <b>double-click</b> the route to add a point, <b>right-click</b> a point to remove it.</div>
    <div class="rt-row">Model <select aria-label="Model" class="keep-order" id="edCrModel" style="flex:1">${[["kiel", "The game's Kiel canal (placed and turned)"], ["suez", "The game's Suez canal (placed and turned)"], ["panama", "The game's Panama canal (placed and turned)"], ["blender", S.BLENDER ? "Build one along the route with Blender" : "Build one with Blender (set its path in Mod settings first)"]].map(([v, l]) => `<option value="${v}"${S.CR.model === v ? " selected" : ""}${v === "blender" && !S.BLENDER ? " disabled" : ""}>${l}</option>`).join("")}</select></div>
    ${S.CR.model === "blender" ? `<div class="rt-row">Channel width <input aria-label="Channel width" type="number" id="edCrWidth" min="0.4" max="3" step="0.1" value="${S.CR.width}" style="width:70px"> map units · lock gates <input aria-label="Lock gates" type="number" id="edCrGates" min="0" max="20" value="${S.CR.gates}" style="width:60px"></div>` : `<div class="sub">A game model keeps its own shape. For a long or bent route, a model built along the route fits better.</div>`}
    <div class="row" style="margin-top:6px"><button id="edCrUse" class="main">Save the route</button>${S.CROUTES[S.CR.key] ? `<button id="edCrDrop" class="danger">Remove the route and model…</button>` : ""}<button id="edCrClose">Close</button></div>`;
  return h;
}
export async function loadCanalRoutes() {
  const [r, b] = await Promise.all([getJSON("/api/canal/routes"), getJSON("/api/blender")]);
  S.CROUTES = r.routes || {}; delete S.CROUTES._about;
  S.BLENDER = b.found ? b.blender : null;
}
export function canalWire(on) {
  const keep = () => {
    if (!S.CR) return;
    if ($("edCrModel")) S.CR.model = $("edCrModel").value;
    if ($("edCrWidth")) { S.CR.width = +$("edCrWidth").value || 1; S.CR.gates = +$("edCrGates").value || 0; }
  };
  on("edCrOpen", () => openCanal($("edCrKey").value, true));
  const sel = $("edCrKey"); if (sel) sel.onchange = () => openCanal(sel.value, false);
  for (const [id, k] of [["edCrHill", "hill"], ["edCrPull", "pull"]]) { const el = $(id); if (el) el.oninput = () => { S.CR[k] = +el.value; el.nextElementSibling.textContent = el.value; }; }
  on("edCrSuggest", () => suggestCanal());
  const m = $("edCrModel"); if (m) m.onchange = () => { keep(); editPanel(); };
  on("edCrClose", () => { closeCanal(); editPanel(); draw(); });
  on("edCrUse", () => {
    keep();
    const op = { op: "canal_model", key: S.CR.key, points: S.CR.points, model: S.CR.model };
    if (S.CR.model === "blender") { op.width = S.CR.width; op.gates = S.CR.gates; status('<span class="busy">Blender is building the model…</span>'); }
    editSend("op", { op }).then((j) => { if (j) { S.CR.dirty = false; S.CROUTES = null; editPanel(); } });
  });
  on("edCrDrop", async () => {
    if (!(await askFirst({ title: `Remove the route and model of ${S.CR.key}?`, text: "The planned route and the canal model placed along it are taken out of the mod. The canal itself (the strait) stays.", undo: "can", ok: "Remove them", danger: true }))) return;
    editSend("op", { op: { op: "canal_model_remove", key: S.CR.key } }).then((j) => { if (j) { closeCanal(); S.CROUTES = null; editPanel(); draw(); } });
  });
}
export async function openCanal(key, fresh) {
  const c = canalList().find((x) => x.key === key); if (!c) return;
  const saved = S.CROUTES[key];
  S.CR = { key, points: [], hill: 1, pull: 3, model: saved ? saved.model : (S.BLENDER ? "blender" : "kiel"), width: (saved && saved.width) || 1, gates: (saved && saved.gates) || 6, info: null };
  if (S.mode !== "terrain") { S.crModeBefore = S.mode; setMode("terrain"); }
  if (!S.TERR) await loadTerrain();
  if (saved && !fresh) { S.CR.points = saved.points.map((p) => p.slice()); canalInfo(); }
  else if (c.adj && c.adj.p1 && c.adj.p2) { S.CR.a = c.adj.p1; S.CR.b = c.adj.p2; await suggestCanal(); }
  else if (saved) { S.CR.points = saved.points.map((p) => p.slice()); canalInfo(); }
  canalZoom(); editPanel(); draw();
}
// the planner switches the map to Terrain; closing it switches back to the map mode it was on
function setMode(m) {
  S.mode = m; for (const x of $("modes").querySelectorAll("[data-mode]")) x.classList.toggle("on", x.dataset.mode === m); render();
}
export function closeCanal() {
  S.CR = null;
  if (S.crModeBefore && S.mode === "terrain") setMode(S.crModeBefore);
  S.crModeBefore = null;
}
export async function suggestCanal() {
  const a = S.CR.a || S.CR.points[0], b = S.CR.b || S.CR.points[S.CR.points.length - 1];
  status('<span class="busy">Working out a route over the ground…</span>');
  const r = await fetch(`/api/canal/suggest?x1=${a[0]}&y1=${a[1]}&x2=${b[0]}&y2=${b[1]}&hill=${S.CR.hill}&pull=${S.CR.pull}`);
  const j = await r.json();
  if (!r.ok) { S.editMsg = j.error; editPanel(); status(`<span class="problem">${esc(j.error)}</span>`); return; }
  S.CR.points = j.points; canalInfo(); editPanel(); draw();
  status(`<span>Suggested route: ${fmt(Math.round(j.length))} map units, highest ground ${fmt(j.high)}.</span>`);
}
export function canalZoom() {
  if (!S.CR.points.length) return;
  const xs = S.CR.points.map((p) => p[0]), ys = S.CR.points.map((p) => p[1]);
  const r = canvas.getBoundingClientRect(), w = Math.max(40, Math.max(...xs) - Math.min(...xs)), h = Math.max(40, Math.max(...ys) - Math.min(...ys));
  view.scale = Math.min(12, r.width / (w * 1.4), r.height / (h * 1.4));
  view.ox = r.width / 2 - ((Math.min(...xs) + Math.max(...xs)) / 2) * view.scale;
  view.oy = r.height / 2 - ((Math.min(...ys) + Math.max(...ys)) / 2) * view.scale;
}
// the same smooth curve the engine builds the model along (Catmull-Rom through the points)
export function canalCurve(P, step) {
  step = step || 1;
  if (P.length < 3) return P.slice();
  const Q = [P[0], ...P, P[P.length - 1]], out = [];
  for (let i = 1; i < Q.length - 2; i++) {
    const [p0, p1, p2, p3] = [Q[i - 1], Q[i], Q[i + 1], Q[i + 2]];
    const n = Math.max(1, Math.floor(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / step));
    for (let k = 0; k < n; k++) {
      const t = k / n, t2 = t * t, t3 = t2 * t;
      out.push([0, 1].map((c) => 0.5 * (2 * p1[c] + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2 + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3)));
    }
  }
  out.push(P[P.length - 1]);
  return out;
}
export function canalInfo() {
  const c = canalCurve(S.CR.points);
  let len = 0, hi = 0, lo = 1e9;
  c.forEach((p, k) => { if (k) len += Math.hypot(p[0] - c[k - 1][0], p[1] - c[k - 1][1]); const h = heightAt(p[0], p[1]); hi = Math.max(hi, h); lo = Math.min(lo, h); });
  const near = new Set();
  for (const t of S.TERR ? S.TERR.towns : []) if (c.some((p) => Math.hypot(p[0] - t.x, p[1] - t.y) < 4)) near.add(t.name);
  S.CR.info = { length: len, high: hi, low: lo === 1e9 ? 0 : lo, near: [...near] };
  if (S.editOn && S.editView === "edit" && S.crDrag === null) { const y = $("panel").scrollTop; editPanel(); $("panel").scrollTop = y; }
}
export function drawCanalRoute() {
  const s = view.scale, c = canalCurve(S.CR.points);
  if (c.length < 2) return;
  ctx.lineJoin = "round"; ctx.lineCap = "round";
  ctx.strokeStyle = "#000b"; ctx.lineWidth = 5 / s; ctx.beginPath(); c.forEach((p, k) => (k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke();
  ctx.strokeStyle = "#5ff0ff"; ctx.lineWidth = 2.5 / s; ctx.stroke();
  S.CR.points.forEach((p, k) => {
    const end = k === 0 || k === S.CR.points.length - 1;
    ctx.fillStyle = end ? "#ffd24a" : "#fff"; ctx.strokeStyle = "#000"; ctx.lineWidth = 1.5 / s;
    ctx.beginPath(); ctx.arc(p[0], p[1], (end ? 5 : 4) / s, 0, 7); ctx.fill(); ctx.stroke();
  });
}
export function canalHandleAt(ev) {
  const [mx, my] = mapPoint(ev);
  let best = -1, bd = 8 / view.scale;
  S.CR.points.forEach((p, k) => { const d = Math.hypot(p[0] - mx, p[1] - my); if (d < bd) { bd = d; best = k; } });
  return best;
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "canal-route", tab: "sea", order: 40, title: "Canal route and model", help: "Plan where a canal runs over land, and its model on the map.", guide: "g-canals",
    html: canalHtml, wire: canalWire });
  onEvent("edit:refresh", () => { S.CROUTES = null; });
  S.CR = null; S.crDrag = null; S.CROUTES = null; S.BLENDER = null; S.crModeBefore = null;
  registerBanner({
    order: 50, active: () => !!S.CR, stop: "Close the planner", onStop: () => { closeCanal(); editPanel(); draw(); },
    text: () => `Canal planner${S.crModeBefore ? " (the map shows Terrain until it closes)" : ""}: drag points, double-click the route to add one, right-click a point to remove it.`,
  });
  // drag the planned route's points; double-click the route to add one, right-click a point to remove it
  registerTool({
    name: "canal route points", order: 10,
    down(ev) {
      if (!(S.CR && S.editOn && ev.button === 0)) return false;
      const k = canalHandleAt(ev);
      if (k < 0) return false;
      S.crDrag = k; return true;
    },
    move(ev) {
      if (S.crDrag === null) return false;
      const [x, y] = mapPoint(ev);
      S.CR.points[S.crDrag] = [+x.toFixed(2), +y.toFixed(2)];
      S.CR.dirty = true; draw(); return true;
    },
    up() {
      if (S.crDrag === null) return false;
      S.crDrag = null; canalInfo(); return true;
    },
    dblclick(ev) {
        if (!S.CR || !S.editOn) return;
        const [mx, my] = mapPoint(ev);
        // the segment nearest the click gets the new point
        let best = 0, bd = 1e18;
        for (let k = 0; k < S.CR.points.length - 1; k++) {
          const [x1, y1] = S.CR.points[k], [x2, y2] = S.CR.points[k + 1], dx = x2 - x1, dy = y2 - y1;
          const t = Math.max(0, Math.min(1, ((mx - x1) * dx + (my - y1) * dy) / (dx * dx + dy * dy || 1)));
          const d = Math.hypot(mx - x1 - t * dx, my - y1 - t * dy); if (d < bd) { bd = d; best = k; }
        }
        S.CR.points.splice(best + 1, 0, [+mx.toFixed(2), +my.toFixed(2)]); S.CR.dirty = true; canalInfo(); draw();
    },
    contextmenu(ev) {
        if (!S.CR || !S.editOn) return;
        const k = canalHandleAt(ev); if (k < 0) return;
        ev.preventDefault();
        if (k === 0 || k === S.CR.points.length - 1) { status("<span>The two end points stay (drag them instead).</span>"); return; }
        S.CR.points.splice(k, 1); S.CR.dirty = true; canalInfo(); draw();
    },
  });
}
