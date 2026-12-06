import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, JSON_POST, esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { draw, provAt } from "../map/view.js";
import { routePanel } from "./routes-sea.js";
import { tip } from "../app/guide.js";
import { ctx, view } from "../core/canvas.js";
import { NONE } from "../core/mapdata.js";
import { getJSON, postJSON } from "../core/api.js";
// ---------- land routes (an estimate: armies really use the game's road and railway splines) ----------
// Owner's picks 2026-12-05: road type picked per route; days from one in-game timing; inside Routes.
export const ROAD_NAMES = { railway: "Railway (×1)", paved: "Paved road (×1.25)", dirt: "Dirt road (×1.5)", none: "No roads (×2, ×4 in hills, mountains, jungle, wetland, desert, tundra, snow)" };
export async function setRouteMode(m) {
  S.routeMode = m;
  if (m === "land" && !S.LAND) {
    status("<span>Loading the land routes…</span>");
    S.LAND = await getJSON("/api/land");
    buildLandGraph();
  }
  status(m === "land" ? "<span>Land routes: click a start state, then an end state.</span>" : "<span>Ship routes: click a start, then an end.</span>");
  routePanel(); draw();
}
export function buildLandGraph() {
  const t0 = performance.now(), N = S.D.provinces.length;
  const idx = new Map(S.D.provinces.map((p, i) => [p, i]));
  const blocked = new Uint8Array(N), harsh = new Uint8Array(N);
  for (let i = 0; i < N; i++) if (S.D.ptype[i] !== 0) blocked[i] = 1;
  for (const x of S.LAND.impassable) { const i = idx.get(x); if (i !== undefined) blocked[i] = 1; }
  for (const x of S.LAND.harsh) { const i = idx.get(x); if (i !== undefined) harsh[i] = 1; }
  const sx = new Float64Array(N), sy = new Float64Array(N), cnt = new Uint32Array(N);
  const pairs = new Set();
  for (let y = 0; y < S.H; y++) {
    const row = y * S.W;
    for (let x = 0; x < S.W; x++) {
      const i = S.pidx[row + x];
      if (i === NONE) continue;
      sx[i] += x; sy[i] += y; cnt[i]++;
      if (blocked[i]) continue;
      const r = S.pidx[row + (x + 1) % S.W];
      if (r !== i && r !== NONE && !blocked[r]) pairs.add(i < r ? i * 65536 + r : r * 65536 + i);
      if (y + 1 < S.H) {
        const d = S.pidx[row + S.W + x];
        if (d !== i && d !== NONE && !blocked[d]) pairs.add(i < d ? i * 65536 + d : d * 65536 + i);
      }
    }
  }
  const cx = new Float64Array(N), cy = new Float64Array(N);
  for (let i = 0; i < N; i++) if (cnt[i]) { cx[i] = sx[i] / cnt[i]; cy[i] = sy[i] / cnt[i]; }
  const dist = (a, b) => { let dx = Math.abs(cx[a] - cx[b]); dx = Math.min(dx, S.W - dx); return Math.hypot(dx, cy[a] - cy[b]); };
  const adj = Array.from({ length: N }, () => []);
  for (const k of pairs) {
    const a = Math.floor(k / 65536), b = k % 65536, d = dist(a, b);
    adj[a].push([b, d, 0]); adj[b].push([a, d, 0]);
  }
  for (const [f, t, name] of S.LAND.crossings) {
    const a = idx.get(f), b = idx.get(t);
    if (a === undefined || b === undefined || blocked[a] || blocked[b]) continue;
    const d = dist(a, b);
    adj[a].push([b, d, 1, name]); adj[b].push([a, d, 1, name]);
  }
  S.LG = { N, idx, blocked, harsh, cx, cy, adj, ms: Math.round(performance.now() - t0) };
}
export function landStepCost(a, e, road) {
  if (e[2]) return e[1] * S.LAND.costs.crossing + S.LAND.costs.crossing_fixed;
  if (road === "none") return e[1] * (S.LG.harsh[a] || S.LG.harsh[e[0]] ? S.LAND.costs.harsh : S.LAND.costs.none);
  return e[1] * S.LAND.costs[road];
}
export function landRoute(s, t, road) {
  const N = S.LG.N, best = new Float64Array(N).fill(Infinity), prev = new Int32Array(N).fill(-1), via = new Array(N);
  const heap = [[0, s]];
  const push = (it) => { heap.push(it); let i = heap.length - 1; while (i) { const p = (i - 1) >> 1; if (heap[p][0] <= heap[i][0]) break; [heap[p], heap[i]] = [heap[i], heap[p]]; i = p; } };
  const pop = () => { const top = heap[0], last = heap.pop(); if (heap.length) { heap[0] = last; let i = 0; for (;;) { const l = 2 * i + 1, r = l + 1; let m = i; if (l < heap.length && heap[l][0] < heap[m][0]) m = l; if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === i) break; [heap[m], heap[i]] = [heap[i], heap[m]]; i = m; } } return top; };
  best[s] = 0;
  while (heap.length) {
    const [c, a] = pop();
    if (c > best[a]) continue;
    if (a === t) break;
    for (const e of S.LG.adj[a]) {
      const nc = c + landStepCost(a, e, road);
      if (nc < best[e[0]]) { best[e[0]] = nc; prev[e[0]] = a; via[e[0]] = e; push([nc, e[0]]); }
    }
  }
  if (!isFinite(best[t])) return null;
  const path = [];
  for (let a = t; a !== -1; a = prev[a]) path.push(a);
  path.reverse();
  let length = 0, harshLen = 0;
  const crossings = [];
  for (let k = 1; k < path.length; k++) {
    const e = via[path[k]];
    length += e[1];
    if (e[2]) crossings.push(e[3] || "a sea crossing");
    else if (S.LG.harsh[path[k - 1]] || S.LG.harsh[path[k]]) harshLen += e[1];
  }
  return { cost: best[t], length, harshLen, crossings, points: path.map((i) => [S.LG.cx[i], S.LG.cy[i]]), provs: path.length };
}
export function landEnd(ev) {
  const h = provAt(ev);
  if (!h.ok || h.i < 0) return null;
  if (S.D.ptype[h.i] !== 0) return { error: "Click land: armies start and end in a state." };
  const st = S.D.pstate[h.i];
  if (st < 0) return { error: `${S.D.provinces[h.i]} is in no state.` };
  const key = S.D.states[st].key, cityP = S.LAND.cities[key];
  let i = cityP !== undefined ? S.LG.idx.get(cityP) : h.i;
  if (i === undefined || S.LG.blocked[i]) i = h.i;
  if (S.LG.blocked[i]) return { error: `${S.D.provinces[h.i]} is wasteland: armies can't go there.` };
  return { label: `${S.D.states[st].name} (${i === h.i && cityP !== S.D.provinces[i] ? "the province you clicked" : "its town"}, ${S.D.provinces[i]})`, i, at: [S.LG.cx[i], S.LG.cy[i]] };
}
export function landClick(ev) {
  const e = landEnd(ev);
  if (!e) return;
  if (e.error) { routePanel(e.error); return; }
  if (S.landPick.length >= 2) { S.landPick = []; S.LROUTE = null; }
  S.landPick.push(e);
  if (S.landPick.length === 2) findLandRoute();
  routePanel(); draw();
}
export function findLandRoute() {
  const [a, b] = S.landPick, t0 = performance.now();
  const main = landRoute(a.i, b.i, S.landRoad);
  const all = {};
  for (const r of Object.keys(ROAD_NAMES)) all[r] = r === S.landRoad ? main : landRoute(a.i, b.i, r);
  S.LROUTE = { main, all, road: S.landRoad, ms: Math.round(performance.now() - t0) };
}
export function landDays(cost) {
  const c = S.LAND.calibration;
  return c && c.per_day > 0 ? (c.start_days || 0) + cost / c.per_day : null;
}
export function routeSwitch() {
  return `<div class="rt-row"><button id="rtSea" class="${S.routeMode === "sea" ? "on" : ""}">Sea</button><button id="rtLand" class="${S.routeMode === "land" ? "on" : ""}">Land</button></div>`;
}
export function routeSwitchWire() {
  if ($("rtSea")) $("rtSea").onclick = () => setRouteMode("sea");
  if ($("rtLand")) $("rtLand").onclick = () => setRouteMode("land");
}
export function landPanel(msg) {
  const roads = Object.entries(ROAD_NAMES).map(([k, v]) => `<option value="${k}" ${k === S.landRoad ? "selected" : ""}>${esc(v)}</option>`).join("");
  let h = `<h2>Land routes</h2>${routeSwitch()}${tip("An estimate of how far and how long an army marches between two states. Pick the kind of roads to compare a railway march with a march over open country.", "g-land")}
    <p class="hint">${S.landPick.length === 0 ? "Click the state the army <b>starts</b> in (it starts from the state's town)." : S.landPick.length === 1 ? "Now click the state it <b>ends</b> in." : "Click the map again to start a new route."}</p>
    ${msg ? `<p class="problem">${esc(msg)}</p>` : ""}
    <div class="rt-row">Roads: <select aria-label="Roads" class="keep-order" id="rtRoad">${roads}</select></div>`;
  if (S.landPick[0]) h += `<div>From: <b>${esc(S.landPick[0].label)}</b></div>`;
  if (S.landPick[1]) h += `<div>To: <b>${esc(S.landPick[1].label)}</b></div>`;
  if (S.LROUTE) {
    const m = S.LROUTE.main;
    if (!m) h += `<p class="problem">No land route joins these two states (they may be on different land masses with no crossing).</p>`;
    else {
      const d = landDays(m.cost);
      h += `<div class="rt-main"><div class="rt-big">${fmt(Math.round(m.cost))} <span class="hint">route cost</span>${d !== null ? ` · <b>${Math.ceil(d - 1e-9)}</b> days` : ""}</div>
        <div>${fmt(Math.round(m.length))} map pixels over ${m.provs} provinces${S.landRoad === "none" && m.harshLen ? `, ${fmt(Math.round(m.harshLen))} of them in harsh terrain` : ""}.</div>
        <div class="hint">${m.crossings.length ? "Crosses the sea at " + m.crossings.map(esc).join(", ") : "No sea crossing"}</div></div>`;
      h += `<h3>The same trip with other roads</h3>`;
      for (const [r, v] of Object.entries(ROAD_NAMES)) {
        if (r === S.landRoad) continue;
        const o = S.LROUTE.all[r];
        const od = o ? landDays(o.cost) : null;
        h += `<div class="rt-alt">${esc(v.split(" (")[0])}: ${o ? `<b>${fmt(Math.round(o.cost))}</b> (${Math.round((o.cost / m.cost) * 100) / 100}×)${od !== null ? ` · ${Math.ceil(od - 1e-9)} days` : ""}` : "no route"}</div>`;
      }
      h += `<p class="hint">Green line: the route with the roads picked above.</p>`;
    }
  }
  const cal = S.LAND.calibration;
  h += `<h3>Days</h3><p class="hint">${cal && cal.per_day ? esc(cal.note || "") + ` Days = ${cal.start_days ? cal.start_days.toFixed(1) + " + " : ""}route cost ÷ ${cal.per_day.toFixed(1)}${cal.road && cal.road !== S.landRoad ? ` (fitted with ${ROAD_NAMES[cal.road].split(" (")[0].toLowerCase()} picked, so other road picks give other days)` : ""}.` : "No timing saved yet, so only the route cost is shown. To get days: in the game, order an army to march between two states, read the days it shows, then pick the same two states here, pick the roads that best fit that land, and type the days below."}</p>`;
  if (cal && cal.per_day) h += `<button id="rtLandUncal">Forget the timing</button>`;
  if (S.LROUTE && S.LROUTE.main) h += `<div class="rt-row">This march took <input aria-label="Days" type="number" id="rtLandDays" min="1" step="0.25"> days in game <button id="rtLandCal">Save timing</button></div>`;
  h += `<p class="hint">How it's worked out: from province to neighbouring province, centre to centre, times the game's cost for the road type (common/defines NTravelNetwork: railway 1.0, paved road 1.25, dirt road 1.5, no road 2.0 or 4.0 in harsh terrain). A land crossing over the sea (like Ireland to Scotland) costs 4 per pixel + 100. Wasteland, lakes and sea are avoided. The game itself moves armies along its road and railway lines between state towns and decides each road's type from infrastructure and technology, so treat this as an estimate. Army speed modifiers (technology, commanders) aren't counted.</p>`;
  $("panel").innerHTML = h;
  routeSwitchWire();
  $("rtRoad").onchange = () => { S.landRoad = $("rtRoad").value; if (S.landPick.length === 2) findLandRoute(); routePanel(); draw(); };
  if ($("rtLandCal")) $("rtLandCal").onclick = async () => {
    const d = parseFloat($("rtLandDays").value), m = S.LROUTE.main;
    if (!(d > 0)) return;
    const start = (S.LAND.calibration && S.LAND.calibration.road === S.landRoad && S.LAND.calibration.start_days) || 0;
    if (!(d > start)) { routePanel(`That's shorter than the ${start.toFixed(1)} fixed days in the saved timing.`); return; }
    const c = { per_day: m.cost / (d - start), start_days: start, road: S.landRoad, days: d, date: new Date().toISOString().slice(0, 10),
      note: `From your timing: ${S.landPick[0].label} to ${S.landPick[1].label}, ${d} days with ${ROAD_NAMES[S.landRoad].split(" (")[0].toLowerCase()} picked (${new Date().toISOString().slice(0, 10)}).` };
    S.LAND.calibration = (await postJSON("/api/land/calibrate", { calibration: c })).calibration;
    routePanel();
  };
  if ($("rtLandUncal")) $("rtLandUncal").onclick = async () => {
    await fetch("/api/land/calibrate", { method: "POST", headers: JSON_POST, body: JSON.stringify({ calibration: null }) });
    S.LAND.calibration = null; routePanel();
  };
}

export function drawRoutes() {
  const s = view.scale;
  const line = (pts, col, width, dash) => {
    if (!pts || pts.length < 2) return;
    // unwrap across the east-west edge so the line stays continuous
    const u = [pts[0].slice()];
    for (let i = 1; i < pts.length; i++) {
      let x = pts[i][0];
      while (x - u[i - 1][0] > S.W / 2) x -= S.W;
      while (u[i - 1][0] - x > S.W / 2) x += S.W;
      u.push([x, pts[i][1]]);
    }
    for (const shift of [-S.W, 0, S.W]) {
      ctx.setLineDash([]); ctx.lineJoin = "round"; ctx.lineCap = "round";
      ctx.strokeStyle = "#000b"; ctx.lineWidth = (width + 2.5) / s;
      ctx.beginPath(); u.forEach((p, i) => (i ? ctx.lineTo(p[0] + shift, p[1]) : ctx.moveTo(p[0] + shift, p[1]))); ctx.stroke();
      if (dash) ctx.setLineDash([8 / s, 6 / s]);
      ctx.strokeStyle = col; ctx.lineWidth = width / s;
      ctx.beginPath(); u.forEach((p, i) => (i ? ctx.lineTo(p[0] + shift, p[1]) : ctx.moveTo(p[0] + shift, p[1]))); ctx.stroke();
    }
    ctx.setLineDash([]);
  };
  if (S.routeMode === "land") {
    if (S.LROUTE && S.LROUTE.main) line(S.LROUTE.main.points, "#3df5a0", 3.5, false);
    S.landPick.forEach((e, i) => {
      ctx.fillStyle = i ? "#ff5b5b" : "#3df5a0"; ctx.strokeStyle = "#000"; ctx.lineWidth = 2 / s;
      for (const shift of [-S.W, 0, S.W]) { ctx.beginPath(); ctx.arc(e.at[0] + shift, e.at[1], 6 / s, 0, 7); ctx.fill(); ctx.stroke(); }
    });
    return;
  }
  const legs = (pts) => [...(S.routePick[0]?.sea ? [S.routePick[0].at] : []), ...pts, ...(S.routePick[1]?.sea ? [S.routePick[1].at] : [])];
  if (S.ROUTE) {
    for (const a of S.ROUTE.alts) if (a.route) line(legs(a.route.points), "#ff9f43", 2.5, true);
    if (S.ROUTE.main) line(legs(S.ROUTE.main.points), "#3df5a0", 3.5, false);
  }
  S.routePick.forEach((e, i) => {
    ctx.fillStyle = i ? "#ff5b5b" : "#3df5a0"; ctx.strokeStyle = "#000"; ctx.lineWidth = 2 / s;
    for (const shift of [-S.W, 0, S.W]) { ctx.beginPath(); ctx.arc(e.at[0] + shift, e.at[1], 6 / s, 0, 7); ctx.fill(); ctx.stroke(); }
  });
}

// what this part of the page does when the page starts
export function setup() {
  onEvent("edit:refresh", () => { S.LAND = null; S.LG = null; S.LROUTE = null; S.landPick = []; if (S.routeMode === "land") S.routeMode = "sea"; });
  S.routeMode = "sea"; S.LAND = null; S.LG = null; S.LROUTE = null; S.landPick = [];
  S.landRoad = "railway";
}
