import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, JSON_POST, esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { draw, provAt } from "../map/view.js";
import { landPanel, routeSwitch, routeSwitchWire } from "./routes-land.js";
import { toggleEdit } from "../edit/edit.js";
import { tip } from "../app/guide.js";
import { NONE } from "../core/mapdata.js";
import { getJSON, postJSON } from "../core/api.js";
// ---------- ship routes ----------
// The game builds its sea routes when it starts (a grid over open water plus coast contours);
// naval_network.txt holds only the coasts and harbours. So the route is found on a water grid
// built here from provinces.png, with the file's nodes and links added for harbours and narrow
// straits, and a link for each named strait and canal.
export const RG = 8;  // grid spacing in map pixels
export const TICKS_PER_DAY = 4;  // a fleet moves its speed in map units each tick, 4 ticks a day
export async function toggleRoutes() {
  S.routeOn = !S.routeOn;
  $("routesBtn").classList.toggle("on", S.routeOn);
  if (S.routeOn && S.editOn) await toggleEdit();
  if (S.routeOn) {
    if (!S.NAV) {
      status("<span>Loading the sea routes…</span>");
      S.NAV = await getJSON("/api/naval");
      if (S.NAV.calibration && !S.NAV.calibration.stretch) S.NAV.calibration = null;  // an old-style timing: no longer used
      if (S.NAV.calibration) S.SEA_STRETCH = S.NAV.calibration.stretch;
    }
    if (!S.NG) buildNavGrid();
    status(S.routeMode === "land" ? "<span>Land routes: click a start state, then an end state.</span>" : "<span>Ship routes: click a start, then an end.</span>");
    routePanel();
  }
  draw();
}

export function buildNavGrid() {
  const t0 = performance.now();
  const GW = Math.ceil(S.W / RG), GH = Math.ceil(S.H / RG), N0 = GW * GH;
  const water = new Uint8Array(N0), gprov = new Int32Array(N0).fill(-1);
  for (let cy = 0; cy < GH; cy++) for (let cx = 0; cx < GW; cx++) {
    const x = Math.min(S.W - 1, cx * RG + (RG >> 1)), y = Math.min(S.H - 1, cy * RG + (RG >> 1));
    const i = S.pidx[y * S.W + x];
    if (i !== NONE && S.D.ptype[i] === 1) { water[cy * GW + cx] = 1; gprov[cy * GW + cx] = i; }
  }
  const nodes = S.NAV.nodes, nN = nodes.length, total = N0 + nN;
  const extra = new Map();  // node -> [[other, cost, canal key or ""]]
  const link = (a, b, c, k) => {
    if (!extra.has(a)) extra.set(a, []);
    if (!extra.has(b)) extra.set(b, []);
    extra.get(a).push([b, c, k]); extra.get(b).push([a, c, k]);
  };
  const xy = (n) => (n < N0 ? [(n % GW) * RG + (RG >> 1), Math.floor(n / GW) * RG + (RG >> 1)] : [nodes[n - N0][1], nodes[n - N0][2]]);
  const dist = (a, b) => { const p = xy(a), q = xy(b); let dx = Math.abs(p[0] - q[0]); dx = Math.min(dx, S.W - dx); return Math.hypot(dx, p[1] - q[1]); };
  const isWaterPx = (x, y) => { x = ((Math.round(x) % S.W) + S.W) % S.W; y = Math.round(y); if (y < 0 || y >= S.H) return false; const i = S.pidx[y * S.W + x]; return i !== NONE && S.D.ptype[i] === 1; };
  // the file's links
  for (const [a, b] of S.NAV.links) link(N0 + a, N0 + b, dist(N0 + a, N0 + b), "");
  // each file node joins the nearest water cell (if it can see it over water)
  const provIdx = new Map(S.D.provinces.map((p, i) => [p, i]));
  for (let k = 0; k < nN; k++) {
    const [, x, y] = nodes[k], cx = Math.floor(x / RG), cy = Math.floor(y / RG);
    let best = -1, bd = 1e9;
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
      const gx = ((cx + dx) % GW + GW) % GW, gy = cy + dy;
      if (gy < 0 || gy >= GH) continue;
      const g = gy * GW + gx;
      if (!water[g]) continue;
      const d = dist(N0 + k, g);
      if (d < bd && isWaterPx((x + xy(g)[0]) / 2, (y + xy(g)[1]) / 2)) { bd = d; best = g; }
    }
    if (best >= 0) link(N0 + k, best, bd, "");
  }
  // the file's network comes in pieces: join pieces whose nearest nodes are close (narrow straits such
  // as the Dardanelles), but never across a canal's land (Panama's gap is 28 px, Suez's 36)
  {
    const comp = new Int32Array(nN).fill(-1), nb = Array.from({ length: nN }, () => []);
    for (const [a, b] of S.NAV.links) { nb[a].push(b); nb[b].push(a); }
    let c = 0;
    for (let s0 = 0; s0 < nN; s0++) {
      if (comp[s0] >= 0) continue;
      comp[s0] = c; const st = [s0];
      while (st.length) { const u = st.pop(); for (const v of nb[u]) if (comp[v] < 0) { comp[v] = c; st.push(v); } }
      c++;
    }
    const seaOf = (k) => { if (nodes[k][3] !== "harbor") return nodes[k][0]; for (const v of nb[k]) if (nodes[v][3] !== "harbor") return nodes[v][0]; return nodes[k][0]; };
    const canalPairs = new Set(S.NAV.straits.filter((s) => s.kind === "artificial").flatMap((s) => [s.from + s.to, s.to + s.from]));
    const JOIN = 30, cell = 32, bucket = new Map(), GWc = Math.ceil(S.W / cell);
    nodes.forEach((n, k) => { const key = Math.floor(n[2] / cell) * GWc + Math.floor(n[1] / cell); if (!bucket.has(key)) bucket.set(key, []); bucket.get(key).push(k); });
    const best = new Map();
    nodes.forEach((n, i) => {
      const cx = Math.floor(n[1] / cell), cy = Math.floor(n[2] / cell);
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        for (const j of bucket.get((cy + dy) * GWc + ((cx + dx) % GWc + GWc) % GWc) || []) {
          if (j <= i || comp[i] === comp[j]) continue;
          const d = dist(N0 + i, N0 + j);
          if (d > JOIN) continue;
          const key = Math.min(comp[i], comp[j]) + "," + Math.max(comp[i], comp[j]);
          if (!best.has(key) || d < best.get(key)[0]) best.set(key, [d, i, j]);
        }
      }
    });
    for (const [d, i, j] of best.values()) if (!canalPairs.has(seaOf(i) + seaOf(j))) link(N0 + i, N0 + j, d, "");
  }
  // named straits and canals: the nearest two route points of their two sea provinces, near the strait
  const straits = [];
  for (const s of S.NAV.straits) {
    const pa = provIdx.get(s.from), pb = provIdx.get(s.to);
    const mid = s.start[0] >= 0 ? [(s.start[0] + s.stop[0]) / 2, S.H - (s.start[1] + s.stop[1]) / 2] : null;
    const near = (pv) => {
      const out = [];
      for (let k = 0; k < nN; k++) if (nodes[k][3] !== "harbor" && provIdx.get(nodes[k][0]) === pv) out.push(N0 + k);
      for (let g = 0; g < N0; g++) if (gprov[g] === pv) out.push(g);
      return out;
    };
    let A = near(pa), B = near(pb);
    if (mid && s.key !== "strait_hormuz") {  // keep only points near the strait itself
      const md = (n) => { const p = xy(n); let dx = Math.abs(p[0] - mid[0]); dx = Math.min(dx, S.W - dx); return Math.hypot(dx, p[1] - mid[1]); };
      A = A.filter((n) => md(n) < 150); B = B.filter((n) => md(n) < 150);
    }
    if (!A.length || !B.length) { straits.push({ ...s, missing: true }); continue; }
    let best = null;
    for (const a of A) for (const b of B) { const d = dist(a, b); if (!best || d < best[0]) best = [d, a, b]; }
    const key = s.kind === "artificial" ? s.key : "";
    link(best[1], best[2], best[0], key);
    straits.push({ ...s, length: best[0], ends: [best[1], best[2]] });
  }
  S.NG = { GW, GH, N0, total, water, gprov, extra, xy, dist, straits, canals: straits.filter((s) => s.kind === "artificial") };
  S.NG.closed = new Set();
  // which pieces of water join up (same steps as the route search), so a port is never joined to a
  // pond or a pocket of water that ships can't leave (e.g. Scapa Flow at this grid size)
  const comp = new Int32Array(total).fill(-1), compSize = [];
  for (let s0 = 0; s0 < total; s0++) {
    if (comp[s0] >= 0 || (s0 < N0 && !water[s0])) continue;
    const c = compSize.length; let size = 0; comp[s0] = c; const st = [s0];
    while (st.length) {
      const u = st.pop(); size++;
      if (u < N0) {
        const cx = u % GW, cy = (u / GW) | 0;
        for (let dy = -1; dy <= 1; dy++) {
          const y = cy + dy; if (y < 0 || y >= GH) continue;
          for (let dx = -1; dx <= 1; dx++) {
            if (!dx && !dy) continue;
            const v = y * GW + (((cx + dx) % GW) + GW) % GW;
            if (!water[v] || comp[v] >= 0) continue;
            if (dx && dy && !(water[cy * GW + (((cx + dx) % GW) + GW) % GW] || water[y * GW + cx])) continue;
            comp[v] = c; st.push(v);
          }
        }
      }
      for (const [v] of extra.get(u) || []) if (comp[v] < 0) { comp[v] = c; st.push(v); }
    }
    compSize.push(size);
  }
  S.NG.comp = comp; S.NG.compSize = compSize;
  console.log(`ship route grid ${GW}x${GH}, ${water.reduce((a, b) => a + b, 0)} water cells, ${Math.round(performance.now() - t0)} ms`);
}

// a binary heap for the route search
export function navRoute(starts, goals, closed) {
  const { GW, GH, N0, total, water, extra, dist } = S.NG;
  const best = new Float64Array(total).fill(Infinity), prev = new Int32Array(total).fill(-1), prevCanal = new Map();
  const hk = [], hv = [];
  const push = (k, v) => { hk.push(k); hv.push(v); let i = hk.length - 1; while (i > 0) { const p = (i - 1) >> 1; if (hk[p] <= hk[i]) break; [hk[p], hk[i]] = [hk[i], hk[p]]; [hv[p], hv[i]] = [hv[i], hv[p]]; i = p; } };
  const pop = () => { const k = hk[0], v = hv[0], lk = hk.pop(), lv = hv.pop(); if (hk.length) { hk[0] = lk; hv[0] = lv; let i = 0; for (;;) { const l = 2 * i + 1, r = l + 1; let m = i; if (l < hk.length && hk[l] < hk[m]) m = l; if (r < hk.length && hk[r] < hk[m]) m = r; if (m === i) break; [hk[m], hk[i]] = [hk[i], hk[m]]; [hv[m], hv[i]] = [hv[i], hv[m]]; i = m; } } return [k, v]; };
  // goals: [node, extra cost to reach the actual end from that node]
  const goal = new Map();
  for (const [n, c] of goals) if (!goal.has(n) || c < goal.get(n)) goal.set(n, c);
  for (const [n, c] of starts) if (c < best[n]) { best[n] = c; push(c, n); }
  const S2 = RG * Math.SQRT2;
  let end = -1, endTotal = Infinity;
  while (hk.length) {
    const [d, u] = pop();
    if (d > best[u]) continue;
    if (d >= endTotal) break;
    if (goal.has(u) && d + goal.get(u) < endTotal) { end = u; endTotal = d + goal.get(u); }
    const relax = (v, c, k) => { const nd = d + c; if (nd < best[v]) { best[v] = nd; prev[v] = u; if (k) prevCanal.set(v, k); else prevCanal.delete(v); push(nd, v); } };
    if (u < N0) {
      const cx = u % GW, cy = (u / GW) | 0;
      for (let dy = -1; dy <= 1; dy++) {
        const y = cy + dy; if (y < 0 || y >= GH) continue;
        for (let dx = -1; dx <= 1; dx++) {
          if (!dx && !dy) continue;
          const v = y * GW + (((cx + dx) % GW) + GW) % GW;
          if (!water[v]) continue;
          // a diagonal step only between two water cells, so it can't cut a corner of land
          if (dx && dy && !(water[cy * GW + (((cx + dx) % GW) + GW) % GW] || water[y * GW + cx])) continue;
          relax(v, dx && dy ? S2 : RG, "");
        }
      }
    }
    const ex = extra.get(u);
    if (ex) for (const [v, c, k] of ex) { if (k && closed.has(k)) continue; relax(v, c, k); }
  }
  if (end < 0) return null;
  const path = [end], canals = [];
  while (prev[path[path.length - 1]] >= 0) {
    const n = path[path.length - 1], k = prevCanal.get(n);
    if (k && !canals.includes(k)) canals.push(k);
    path.push(prev[n]);
  }
  path.reverse(); canals.reverse();
  let length = 0;
  for (let i = 1; i < path.length; i++) length += dist(path[i - 1], path[i]);
  // legs: the straight runs from the ports to their sea zone's node (not stretched like open water)
  const legs = best[path[0]] + (endTotal - best[end]);
  const sea = endTotal - legs;
  return { cost: endTotal, legs, sea, dist: legs + sea * S.SEA_STRETCH, length: length + (endTotal - best[end]), path, canals, points: path.map((n) => S.NG.xy(n)) };
}

// where a click starts or ends a route: the water cell under (or nearest) the click, or a port's harbours
export function routeEnd(ev) {
  const h = provAt(ev);
  if (!h.ok || h.i < 0) return null;
  const { GW, N0, water } = S.NG;
  if (S.D.ptype[h.i] === 1) {
    const cx = Math.floor(h.x / RG), cy = Math.floor(h.y / RG);
    for (let r = 0; r <= 4; r++) {
      let best = null;
      for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
        const gy = cy + dy, g = gy * GW + (((cx + dx) % GW) + GW) % GW;
        if (gy >= 0 && gy < S.NG.GH && water[g]) { const d = Math.hypot(dx, dy); if (!best || d < best[0]) best = [d, g]; }
      }
      if (best) return { label: `${S.D.states[S.D.pstate[h.i]]?.name || "Sea"} (${S.D.provinces[h.i]})`, nodes: [[best[1], 0]], at: S.NG.xy(best[1]) };
    }
    return null;
  }
  const st = S.D.pstate[h.i];
  const key = st >= 0 ? S.D.states[st].key : null, P = key && S.NAV.ports[key];
  if (!P) return { error: `${st >= 0 ? S.D.states[st].name : S.D.provinces[h.i]} has no port. Click the sea, or a coastal state with a port.` };
  return portEnd(key);
}
// a state's port, as the game uses it for travel times: the port (where the game draws it) joined
// to the nearest route point in the sea zone of the state's naval exit
export function portEnd(key) {
  const P = S.NAV.ports[key], si = S.D.states.findIndex((s) => s.key === key), ex = S.D.states.findIndex((s) => s.key === P.exit);
  const prov = new Map(S.D.provinces.map((p, i) => [p, i]));
  const at = P.pos || (() => { const i = prov.get(P.port); return [(S.bx0[i] + S.bx1[i]) / 2, (S.by0[i] + S.by1[i]) / 2]; })();
  const d2 = (x, y) => { let dx = Math.abs(x - at[0]); dx = Math.min(dx, S.W - dx); return Math.hypot(dx, y - at[1]); };
  let best = null;
  const open = (n) => S.NG.compSize[S.NG.comp[n]] >= 500;  // part of the open sea, not a pocket
  // the game sends ships from the port to its sea zone's node (the green circle in game; in
  // naval_network.txt the one node of type sea_from_spline in each sea zone), then onwards
  S.NAV.nodes.forEach((n, k) => { if (!best && n[3] === "sea_from_spline" && S.D.pstate[prov.get(n[0])] === ex && open(S.NG.N0 + k)) best = [d2(n[1], n[2]), S.NG.N0 + k]; });
  // 10 Arctic and Southern Ocean zones have no node: use the nearest point of the zone
  if (!best) {
    for (let g = 0; g < S.NG.N0; g++) if (S.NG.gprov[g] >= 0 && S.D.pstate[S.NG.gprov[g]] === ex && open(g)) { const [x, y] = S.NG.xy(g); const d = d2(x, y); if (!best || d < best[0]) best = [d, g]; }
    S.NAV.nodes.forEach((n, k) => { if (n[3] !== "harbor" && S.D.pstate[prov.get(n[0])] === ex && open(S.NG.N0 + k)) { const d = d2(n[1], n[2]); if (!best || d < best[0]) best = [d, S.NG.N0 + k]; } });
  }
  if (!best) return { error: `Couldn't find the sea of ${S.D.states[si].name}'s naval exit (${P.exit}).` };
  return { label: `${P.name || P.port}, ${S.D.states[si].name} (port, exit to ${S.D.states[ex].name})`, nodes: [[best[1], best[0]]], at, sea: S.NG.xy(best[1]) };
}

export function routeClick(ev) {
  const e = routeEnd(ev);
  if (!e) return;
  if (e.error) { routePanel(e.error); return; }
  if (S.routePick.length >= 2) { S.routePick = []; S.ROUTE = null; }
  S.routePick.push(e);
  if (S.routePick.length === 2) findRoute();
  routePanel(); draw();
}

export function findRoute() {
  const [a, b] = S.routePick, t0 = performance.now();
  const closed = new Set(S.NG.closed);
  const main = navRoute(a.nodes, b.nodes, closed);
  const alts = [];
  if (main) for (const k of main.canals) {
    const c2 = new Set(closed); c2.add(k);
    alts.push({ canal: k, route: navRoute(a.nodes, b.nodes, c2) });
  }
  S.ROUTE = { main, alts, ms: Math.round(performance.now() - t0) };
}

export const canalName = (k) => (S.NG.canals.find((c) => c.key === k) || { name: k }).name;
export function routeSpeed() { const v = parseFloat($("rtSpeed")?.value); return v > 0 ? v : null; }
export function routeDays(dist) { const sp = routeSpeed(); return sp ? dist / (sp * TICKS_PER_DAY) : null; }
export function daysText(dist) {
  const d = routeDays(dist);
  if (d === null) return "";
  // the game's own station list rounds up to whole days
  return ` · <b>${Math.ceil(d - 1e-9)}</b> days`;
}
export function routePanel(msg) {
  if (!S.routeOn) return;
  if (S.routeMode === "land") return landPanel(msg);
  const ships = S.NAV.ships.map((s) => `<option value="${s.speed}" ${s.key === (routePanel.ship || "ship_type_destroyer") ? "selected" : ""} data-key="${s.key}">${esc(s.name)} (${s.speed})</option>`).join("");
  const canals = S.NG.canals.map((c) => `<label><input type="checkbox" data-canal="${c.key}" ${S.NG.closed.has(c.key) ? "" : "checked"}> ${esc(c.name)}</label>`).join(" ");
  let h = `<h2>Ship routes</h2>${routeSwitch()}${tip("Finds the fastest sea route and how many days it takes. Close a canal with its tick box to see the way round.", "g-sea")}
    <p class="hint">${S.routePick.length === 0 ? "Click where the ships <b>start</b>: the sea, or a coastal state (its main port, as the game does)." : S.routePick.length === 1 ? "Now click where they <b>end</b>." : "Click the map again to start a new route."}</p>
    ${msg ? `<p class="problem">${esc(msg)}</p>` : ""}
    <div class="rt-row">Ship: <select aria-label="Ship" class="keep-order" id="rtShip">${ships}</select> speed <input aria-label="Speed" type="number" id="rtSpeed" step="0.5" min="0.5" value="${routePanel.speed ?? ""}"></div>
    <div class="rt-row">Canals open: ${canals}</div>`;
  if (S.routePick[0]) h += `<div>From: <b>${esc(S.routePick[0].label)}</b></div>`;
  if (S.routePick[1]) h += `<div>To: <b>${esc(S.routePick[1].label)}</b></div>`;
  if (S.ROUTE) {
    const m = S.ROUTE.main;
    if (!m) h += `<p class="problem">No sea route joins these two places${S.NG.closed.size ? " with those canals closed" : ""}.</p>`;
    else {
      h += `<div class="rt-main"><div class="rt-big">${fmt(Math.round(m.dist))} <span class="hint">distance</span></div>
        ${daysText(m.dist) ? `<div>${daysText(m.dist).slice(3)} at speed ${routeSpeed()} (${(routeDays(m.dist)).toFixed(1)} exactly)</div>` : ""}
        <div class="hint">${m.canals.length ? "Uses " + m.canals.map(canalName).join(", ") : "Uses no canal"}</div></div>`;
      for (const a of S.ROUTE.alts) {
        if (!a.route) { h += `<div class="rt-alt">Without ${esc(canalName(a.canal))}: <b>no sea route at all</b>.</div>`; continue; }
        const extra = a.route.dist - m.dist;
        h += `<div class="rt-alt">Without ${esc(canalName(a.canal))}: <b>${fmt(Math.round(a.route.dist))}</b>, ${Math.round((a.route.dist / m.dist) * 10) / 10}× as long (+${fmt(Math.round(extra))})${daysText(a.route.dist)}
          ${a.route.canals.length ? `<div class="hint">uses ${a.route.canals.map(canalName).join(", ")}</div>` : ""}</div>`;
      }
      h += `<p class="hint">Green line: the fastest route. Orange dashed: the route without the canal.</p>`;
    }
  }
  const cal = S.NAV.calibration;
  h += `<h3>Days</h3><p class="hint">Days = distance ÷ (speed × 4): a fleet moves its speed in map units each tick, and a day has 4 ticks (the game shows speed 9 as "36.0/day"). Rounded up to whole days, like the game's station list.
    Distance = port to its sea zone's node + the sea route × ${S.SEA_STRETCH.toFixed(3)} (the game's sea lanes bend a little more than this route) + the sea zone's node to the port.
    ${cal && cal.note ? esc(cal.note) : "The 1.045 was fitted to 27 travel times from Liverpool in a CWP game (1 Jan 1946); most come out within a day or two."}</p>`;
  if (cal && cal.stretch) h += `<button id="rtUncal">Go back to the fitted 1.045</button>`;
  if (S.ROUTE && S.ROUTE.main) h += `<div class="rt-row">This route took <input aria-label="Days" type="number" id="rtDays" min="1" step="0.25"> days in game <button id="rtCal">Save timing</button></div>`;
  h += `<p class="hint">Distance is in map pixels (the game's distance unit, as in "1.20K Distance" in its travel time tooltip). Straits and canals count as normal water (the game's canal and charted water multipliers are both 1.0). Ship speeds are the base ship_movement_speed_add from common/ship_types; propulsion upgrades and modifiers aren't counted. A fleet moves at its slowest ship's speed.</p>`;
  $("panel").innerHTML = h;
  routeSwitchWire();
  const ship = $("rtShip");
  if (!$("rtSpeed").value) $("rtSpeed").value = ship.value;
  ship.onchange = () => { routePanel.ship = ship.selectedOptions[0].dataset.key; routePanel.speed = ship.value; $("rtSpeed").value = ship.value; routePanel(); };
  $("rtSpeed").onchange = () => { routePanel.speed = $("rtSpeed").value; routePanel(); };
  document.querySelectorAll("[data-canal]").forEach((cb) => (cb.onchange = () => {
    if (cb.checked) S.NG.closed.delete(cb.dataset.canal); else S.NG.closed.add(cb.dataset.canal);
    if (S.routePick.length === 2) findRoute();
    routePanel(); draw();
  }));
  if ($("rtCal")) $("rtCal").onclick = async () => {
    const d = parseFloat($("rtDays").value), sp = routeSpeed(), m = S.ROUTE.main;
    if (!(d > 0) || !sp || !(m.sea > 0)) return;
    // the sea stretch that makes this route take exactly that long
    const stretch = (d * sp * TICKS_PER_DAY - m.legs) / m.sea;
    if (!(stretch > 0.5 && stretch < 2)) { routePanel(`That timing would need the sea route stretched ×${stretch.toFixed(2)}, which looks wrong. Check the speed and the days.`); return; }
    const c = { stretch, speed: sp, days: d, date: new Date().toISOString().slice(0, 10),
      note: `Sea stretch ${stretch.toFixed(3)} from your timing: ${S.routePick[0].label} to ${S.routePick[1].label}, ${d} days at speed ${sp}.` };
    S.NAV.calibration = (await postJSON("/api/naval/calibrate", { calibration: c })).calibration;
    S.SEA_STRETCH = stretch; findRoute(); routePanel();
  };
  if ($("rtUncal")) $("rtUncal").onclick = async () => {
    await fetch("/api/naval/calibrate", { method: "POST", headers: JSON_POST, body: JSON.stringify({ calibration: null }) });
    S.NAV.calibration = null; S.SEA_STRETCH = 1.045; if (S.routePick.length === 2) findRoute(); routePanel();
  };
}

// what this part of the page does when the page starts
export function setup() {
  onEvent("edit:applied", () => { S.NAV = null; S.NG = null; });
  S.canalOn = false;  // the canal route planner is open (step 3)
  S.routeOn = false; S.NAV = null; S.NG = null; S.ROUTE = null; S.routePick = [];
  // The game's sea lanes bend more than a straight grid route: its distances came out 4.5% longer
  // (fitted 2026-12-05 to 27 travel times in a CWP game). Changed by "Save timing".
  S.SEA_STRETCH = 1.045;
  $("routesBtn").onclick = toggleRoutes;
}
