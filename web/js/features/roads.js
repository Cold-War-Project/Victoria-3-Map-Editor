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
import { getJSON } from "../core/api.js";
import { registerBanner } from "../edit/picks.js";
// ---------- roads and railways (owner's picks 2026-12-05): connect a state to its neighbours, and plan a
// link's path like a canal route; the two ends stay on the states' hubs (city, farm, mine, port, wood).
export const HUB_WORD = { city: "town", farm: "farm", mine: "mine", port: "port", wood: "logging camp" };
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
  h += `<div class="sub">${esc(S.RD.name)} has ${S.RD.links.length} link(s) (on the map: <b style="color:#e8e8e8">railways</b> black and white, <b style="color:#c8893c">roads</b> brown). Spots: ${kinds.map((k) => HUB_WORD[k]).join(", ") || "none (it needs map pictures first)"}.</div>`;
  h += `<table style="margin-top:6px">${S.RD.neighbours.map((n, i) => `<tr><td>${esc(n.name)}${n.via !== "border" ? ` <span class="sub">(across ${esc(n.via === "sea" ? "the sea" : n.via)})</span>` : ""}</td>
    <td class="sub">${n.links.length ? n.links.map((l) => `${l.type} ${HUB_WORD[l.from_kind] || l.from_kind}–${HUB_WORD[l.to_kind] || l.to_kind}`).join(", ") : "no link"}</td>
    <td><button data-rdplan="${i}">Plan</button></td></tr>`).join("")}</table>`;
  const inner = S.RD.links.filter((l) => l.to === S.RD.state);
  if (inner.length) h += `<div class="sub">Inside the state: ${inner.map((l) => `${l.type} ${HUB_WORD[l.from_kind] || l.from_kind}–${HUB_WORD[l.to_kind] || l.to_kind}`).join(", ")}.</div>`;
  h += `<div class="rt-row" style="margin-top:8px">Kind <select aria-label="Kind of link" class="keep-order" id="edRdType"><option value="railway"${S.rrType === "railway" ? " selected" : ""}>Railway</option><option value="road"${S.rrType === "road" ? " selected" : ""}>Road</option></select>
    <button id="edRdAll" class="main">Connect to all neighbours</button></div>
    <div class="sub">Neighbours with no link get one, town to town; links of the other kind become this kind (their path stays).</div>`;
  if (S.RD.links.length) h += `<div class="rt-row" style="margin-top:8px"><button id="edRdRedo">Redo routes along the ground</button>
    Long detours: <select aria-label="Long detours" class="keep-order" id="edRdDetour"><option value="keep"${S.rdDetour === "keep" ? " selected" : ""}>keep the old path</option><option value="take"${S.rdDetour === "take" ? " selected" : ""}>take the new path anyway</option></select></div>
    <div class="sub">Every road and railway of ${esc(S.RD.name)} (to neighbours and inside the state) gets a new path that follows the ground: same ends, same kind. One edit: Undo takes it all back.</div>`;
  if (S.RR) h += roadPlannerHtml();
  return h + `</div>`;
}
export function roadPlannerHtml() {
  const hubsOf = (key) => key === S.RD.state ? Object.keys(S.RD.hubs) : (S.RR.toHubs || ["city"]);
  const sel = (id, key, cur) => `<select aria-label="${id.endsWith('From') ? 'From' : 'To'}" class="keep-order" id="${id}">${hubsOf(key).map((k) => `<option value="${k}"${k === cur ? " selected" : ""}>${HUB_WORD[k] || k}</option>`).join("")}</select>`;
  const len = S.RR.points.reduce((a, p, i) => i ? a + Math.hypot(p[0] - S.RR.points[i - 1][0], p[1] - S.RR.points[i - 1][1]) : 0, 0);
  return `<div class="sub" style="margin-top:12px"><b>Route planner:</b> ${esc(S.RD.name)} to ${esc(S.RR.toName)}</div>
    <div class="rt-row">From ${sel("edRrFrom", S.RD.state, S.RR.from_kind)} to ${sel("edRrTo", S.RR.to, S.RR.to_kind)} as <select aria-label="Kind of link" class="keep-order" id="edRrType"><option value="railway"${S.RR.type === "railway" ? " selected" : ""}>railway</option><option value="road"${S.RR.type === "road" ? " selected" : ""}>road</option></select></div>
    <div class="sub">${S.RR.points.length} points · about ${fmt(Math.round(len))} map units${S.RR.water ? ` · <span class="problem">crosses ${S.RR.water} px of water</span>` : ""}${S.RR.existing ? " · replaces the link there now" : ""}. <b>Drag</b> a point to move it, <b>double-click</b> the route to add a point, <b>right-click</b> a point to remove it. The two ends (yellow) stay on the spots.</div>
    <div class="row" style="margin-top:6px"><button id="edRrUse" class="main">Save the route</button><button id="edRrSuggest">Suggest a route again</button>${S.RR.existing ? `<button id="edRrDel" class="danger">Remove this link</button>` : ""}<button id="edRrClose">Close</button></div>`;
}
export async function openRoad(n, fromKind, toKind) {
  const nb = S.RD.neighbours[n];
  const info = await getJSON("/api/edit/roads?state=" + encodeURIComponent(nb.key)).catch(() => ({ hubs: { city: 1 } }));
  S.RR = { n, to: nb.key, toName: nb.name, toHubs: Object.keys(info.hubs || { city: 1 }), type: S.rrType, points: [], water: 0 };
  const ex = S.RD.links.find((l) => l.to === nb.key && (!fromKind || l.from_kind === fromKind) && (!toKind || l.to_kind === toKind));
  S.RR.from_kind = fromKind || (ex ? ex.from_kind : "city"); S.RR.to_kind = toKind || (ex ? ex.to_kind : "city");
  const same = S.RD.links.find((l) => l.to === nb.key && l.from_kind === S.RR.from_kind && l.to_kind === S.RR.to_kind);
  S.RR.existing = !!same;
  if (same) { S.RR.type = same.type; S.RR.points = thinPoints(same.points, 14); } else await suggestRoad();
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
  S.RR.points = j.points; S.RR.water = j.water;
  status(`<span>Suggested ${j.type || "path"}: about ${fmt(Math.round(j.length))} map units, climbing ${fmt(j.climb || 0)} height units in all${j.water ? `, crossing ${j.water} px of water` : ""}.</span>`);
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
  document.querySelectorAll("[data-rdplan]").forEach((b) => (b.onclick = () => openRoad(+b.dataset.rdplan)));
  const t = $("edRdType"); if (t) t.onchange = () => { S.rrType = t.value; };
  on("edRdAll", () => editSend("op", { op: { op: "roads_connect", state: S.RD.state, type: S.rrType } }).then((j) => { if (j) { S.RR = null; editPanel(); } }));
  const dt = $("edRdDetour"); if (dt) dt.onchange = () => { S.rdDetour = dt.value; };
  on("edRdRedo", () => { status('<span class="busy">Re-planning the routes along the ground…</span>'); editSend("op", { op: { op: "roads_redo", state: S.RD.state, detours: S.rdDetour } }).then((j) => { if (j) { S.RR = null; editPanel(); } }); });
  if (!S.RR) return;
  const f = $("edRrFrom"), to = $("edRrTo"), ty = $("edRrType");
  if (f) f.onchange = () => openRoad(S.RR.n, f.value, to.value);
  if (to) to.onchange = () => openRoad(S.RR.n, f.value, to.value);
  if (ty) ty.onchange = () => { S.RR.type = ty.value; };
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
    ctx.beginPath(); l.points.forEach((p, k) => (k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
    if (l.type === "railway") {
      ctx.setLineDash([]); ctx.strokeStyle = "#111"; ctx.lineWidth = 3 / s; ctx.stroke();
      ctx.setLineDash([4 / s, 4 / s]); ctx.strokeStyle = "#f2f2f2"; ctx.lineWidth = 1.6 / s; ctx.stroke(); ctx.setLineDash([]);
    } else { ctx.strokeStyle = "#5a3412"; ctx.lineWidth = 3 / s; ctx.stroke(); ctx.strokeStyle = "#c8893c"; ctx.lineWidth = 1.8 / s; ctx.stroke(); }
  }
  for (const [k, h] of Object.entries(S.RD.hubs || {})) {
    ctx.fillStyle = "#ffd24a"; ctx.strokeStyle = "#000"; ctx.lineWidth = 1 / s;
    ctx.beginPath(); ctx.arc(h.at[0], h.at[1], 3 / s, 0, 7); ctx.fill(); ctx.stroke();
  }
  if (!S.RR || S.RR.points.length < 2) return;
  const c = canalCurve(S.RR.points);
  ctx.strokeStyle = "#000b"; ctx.lineWidth = 5 / s; ctx.beginPath(); c.forEach((p, k) => (k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.stroke();
  ctx.strokeStyle = "#5ff0ff"; ctx.lineWidth = 2.5 / s; ctx.stroke();
  S.RR.points.forEach((p, k) => {
    const end = k === 0 || k === S.RR.points.length - 1;
    ctx.fillStyle = end ? "#ffd24a" : "#fff"; ctx.strokeStyle = "#000"; ctx.lineWidth = 1.5 / s;
    ctx.beginPath(); ctx.arc(p[0], p[1], (end ? 5 : 4) / s, 0, 7); ctx.fill(); ctx.stroke();
  });
}
export function roadHandleAt(ev) {
  const [mx, my] = mapPoint(ev);
  let best = -1, bd = 8 / view.scale;
  S.RR.points.forEach((p, k) => { const d = Math.hypot(p[0] - mx, p[1] - my); if (d < bd) { bd = d; best = k; } });
  return best;
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "roads", tab: "state", order: 60, title: "Roads and railways", help: "The roads and railways between the state's towns and its neighbours.", guide: "g-roads", empty: "Select a land state first: <b>Shift</b>+click one of its provinces on the map.",
    html: (ctx) => roadHtml(ctx.guessKey), wire: roadWire });
  onEvent("edit:refresh", () => { S.RD = null; });
  S.RD = null; S.rdLoading = null; S.RR = null; S.rrDrag = null; S.rrType = "railway";  S.rdDetour = "keep";
  registerBanner({
    order: 60, active: () => !!S.RR, stop: "Close the planner", onStop: () => { S.RR = null; editPanel(); draw(); },
    text: () => "Route planner: drag points, double-click the route to add one, right-click a point to remove it. The two ends stay on the spots.",
  });
  // drag a planned link's points; double-click the line to add one, right-click a point to remove it
  registerTool({
    name: "road route points", order: 20,
    down(ev) {
      if (!(S.RR && S.editOn && ev.button === 0)) return false;
      const k = roadHandleAt(ev);
      if (!(k > 0 && k < S.RR.points.length - 1)) return false;
      S.rrDrag = k; return true;
    },
    move(ev) {
      if (S.rrDrag === null) return false;
      const [x, y] = mapPoint(ev);
      S.RR.points[S.rrDrag] = [+x.toFixed(2), +y.toFixed(2)];
      draw(); return true;
    },
    up() {
      if (S.rrDrag === null) return false;
      S.rrDrag = null; editPanel(); return true;
    },
    dblclick(ev) {
        if (!S.RR || !S.editOn || S.CR) return;
        const [mx, my] = mapPoint(ev);
        let best = 0, bd = 1e18;
        for (let k = 0; k < S.RR.points.length - 1; k++) {
          const [x1, y1] = S.RR.points[k], [x2, y2] = S.RR.points[k + 1], dx = x2 - x1, dy = y2 - y1;
          const t = Math.max(0, Math.min(1, ((mx - x1) * dx + (my - y1) * dy) / (dx * dx + dy * dy || 1)));
          const d = Math.hypot(mx - x1 - t * dx, my - y1 - t * dy); if (d < bd) { bd = d; best = k; }
        }
        S.RR.points.splice(best + 1, 0, [+mx.toFixed(2), +my.toFixed(2)]); editPanel(); draw();
    },
    contextmenu(ev) {
        if (!S.RR || !S.editOn || S.CR) return;
        const k = roadHandleAt(ev); if (k < 0) return;
        ev.preventDefault();
        if (k === 0 || k === S.RR.points.length - 1) { status("<span>The two ends stay on the spots. Pick other spots with From and To.</span>"); return; }
        S.RR.points.splice(k, 1); editPanel(); draw();
    },
  });
}
