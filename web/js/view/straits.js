import { onEvent } from "../core/bus.js";
import { editPanel } from "../edit/panel.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { draw } from "../map/view.js";
import { ctx, mapPoint, view } from "../core/canvas.js";
import { pIndex } from "../core/mapdata.js";
import { wrapX } from "../map/wrap.js";
import { getJSON } from "../core/api.js";
export async function toggleStraits() {
  S.showStraits = !S.showStraits;
  $("straitsBtn").classList.toggle("on", S.showStraits);
  await loadAdj();
  straitLegend();
  draw();
}
export function straitLegend() {
  const L = $("straitLegend");
  if (!S.showStraits || !S.ADJ) { L.style.display = "none"; return; }
  const n = (f) => S.ADJ.filter(f).length;
  const nat = n((a) => a.strait && a.strait.kind === "natural"), art = n((a) => a.strait && a.strait.kind === "artificial");
  const row = (cls, dash, label, desc, count) => count ? `<div><span class="ln ln-${cls}${dash ? " dash" : ""}"></span><b>${label}</b> (${count})<br><span class="desc">${desc}</span></div>` : "";
  L.classList.toggle("short", S.straitLegendShort);
  L.innerHTML = `<b>Straits and crossings</b> <a href="#" id="slToggle" class="accent-link float-end">${S.straitLegendShort ? "show more" : "show less"}</a>
    ${row("canal", false, "Natural strait", "Named strait in common/strait_definitions with type = natural, e.g. Gibraltar, Bosporus. Its file sets blockade rules and grievance.", nat)}
    ${row("canal", true, "Artificial canal", "Named canal with type = artificial: Suez, Panama, Kiel. Man-made, so usually opened by building the canal in game.", art)}
    ${row("canal", false, "Named, no definition", "canal_… type with no matching strait definition.", n((a) => a.type.startsWith("canal") && !a.strait))}
    ${row("sea", false, "Sea crossing", "Armies can cross the water between these two land provinces.", n((a) => a.type === "sea"))}
    ${row("river", false, "River crossing", "", n((a) => a.type === "river"))}
    ${row("impassable", false, "Impassable", "Blocks movement between the two provinces.", n((a) => a.type === "impassable"))}
    ${row("other", false, "Special / other", "Type 'special' (only Jan Mayen): no game file or doc says what it does differently. Probably a link that keeps the island joined to its state.", n((a) => !ADJ_COLOURS[a.type] && !a.type.startsWith("canal")))}
    <div class="desc">Hover a line for details; click it to see it in the panel.</div>`;
  L.style.display = "block";
  $("slToggle").onclick = (e) => { e.preventDefault(); S.straitLegendShort = !S.straitLegendShort; straitLegend(); };
}
// the crossing under the mouse (within a few screen pixels of its line), or null
export function straitAt(ev) {
  if (!S.showStraits || !S.ADJ) return null;
  const [mx, my] = mapPoint(ev);
  const wx = wrapX(mx, S.W);
  const lim = 6 / view.scale; let best = null, bd = lim;
  for (const a of S.ADJ) {
    if (!a.p1 || !a.p2) continue;
    for (const shift of [-S.W, 0, S.W]) {
      const x = wx - shift, [x1, y1] = a.p1, [x2, y2] = a.p2, dx = x2 - x1, dy = y2 - y1;
      const t = Math.max(0, Math.min(1, ((x - x1) * dx + (my - y1) * dy) / (dx * dx + dy * dy || 1)));
      const d = Math.hypot(x - (x1 + t * dx), my - (y1 + t * dy));
      if (d < bd) { bd = d; best = a; }
    }
  }
  return best;
}
export function straitName(a) {
  if (a.strait) return a.strait.key.replace(/^(canal|strait)_/, "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return a.comment && a.comment !== "None" ? a.comment : "";
}
export function straitKind(a) {
  if (a.strait) return a.strait.kind === "artificial" ? "artificial canal" : a.strait.kind === "natural" ? "natural strait" : `${a.strait.kind} strait`;
  return { sea: "sea crossing", river: "river crossing", impassable: "impassable", special: "special crossing" }[a.type] || `${a.type} crossing`;
}
export function straitPanel(a) {
  const s = a.strait, yes = (v) => (v === "yes" ? "Yes" : v === "no" ? "No" : v || "–");
  const sn = (p) => { const i = pIndex(p), st = i >= 0 ? S.D.pstate[i] : -1; return `${p}${st >= 0 ? ` (${esc(S.D.states[st].name)})` : ""}`; };
  let h = `<h2>${esc(straitName(a) || "Crossing")}</h2><div class="sub">${esc(straitKind(a))}</div>
    <p>From <b>${sn(a.from)}</b><br>To <b>${sn(a.to)}</b></p>
    <p class="hint">adjacencies.csv: type <b>${esc(a.type)}</b>${a.through && a.through !== "-1" ? `, through ${esc(a.through)}` : ""}${a.rule ? `, rule ${esc(a.rule)}` : ""}. Start (${a.start.join(", ")}), end (${a.stop.join(", ")}).${a.in_game ? " Same line as the unmodded game." : " Changed or added by the mod."}</p>`;
  if (s) h += `<div class="lensbox"><b>${esc(s.key)}</b> (${esc(s.file)}, from the ${s.source === "mod" ? "mod" : "unmodded game"})
      <div>Type: <b>${esc(s.kind)}</b></div>
      <div>Grievance multiplier: <b>${esc(s.grievance_mult || "1 (default)")}</b></div>
      <div>Full blockade needs both sides: <b>${yes(s.total_block_requires_full_control)}</b></div>
      <div>Military blockade needs both sides: <b>${yes(s.military_block_requires_full_control)}</b></div>
      ${s.tolls_require_full_control ? `<div>Tolls need both sides: <b>${yes(s.tolls_require_full_control)}</b></div>` : ""}
      <div>Land ends: ${sn(s.first_land_endpoint)}, ${sn(s.second_land_endpoint)}</div>
      <div>Sea ends: ${s.first_sea_endpoint}, ${s.second_sea_endpoint}</div></div>`;
  else if (a.type === "special") h += `<p class="hint">What 'special' does in the game isn't documented anywhere in the game files. This one links two provinces of the same state.</p>`;
  if (S.editOn && $("edInfo")) {
    $("edInfo").innerHTML = `<div class="sec-card"><div class="row"><b class="grow">${esc(straitName(a) || "Crossing")}</b><button type="button" class="ghost small" id="stInfoClose" aria-label="Dismiss crossing info">✕</button></div>${h}</div>`;
    if ($("stInfoClose")) $("stInfoClose").onclick = () => { $("edInfo").innerHTML = ""; };
    return;
  }
  $("panel").innerHTML = h;
}
// strait end points that aren't on (or near) their own province: checked here because it needs the map picture
export function adjacencyProblems() {
  const out = [], idx = new Map(S.D.provinces.map((p, i) => [p, i])), PAD = 60;
  const near = (pt, p) => { const i = idx.get(p); return i !== undefined && S.bx1[i] >= 0 && pt[0] >= S.bx0[i] - PAD && pt[0] <= S.bx1[i] + PAD && pt[1] >= S.by0[i] - PAD && pt[1] <= S.by1[i] + PAD; };
  S.ADJ.forEach((a, n) => {
    const name = `${a.type} crossing ${a.from} → ${a.to}${a.comment && a.comment !== "None" ? ` (“${a.comment}”)` : ""}, line ${n + 2} of adjacencies.csv`;
    // the same line in the unmodded game: Paradox's own, so only a note
    const sev = a.in_game ? "note" : "warning", same = a.in_game ? " The unmodded game has exactly the same line, so it isn't the mod's mistake." : "";
    for (const p of [a.from, a.to]) if (!idx.has(p)) out.push({ severity: "error", state: null, provinces: [], what: `The ${name} uses province ${p}, which doesn't exist.`, fix: "Correct the province id in map_data/adjacencies.csv." });
    if (a.start[0] >= 0 && idx.has(a.from) && !near(a.p1, a.from)) out.push({ severity: sev, state: null, provinces: [a.from], what: `The start point (${a.start[0]}, ${a.start[1]}) of the ${name} is far from province ${a.from}.${same}`, fix: "Check start_x and start_y in map_data/adjacencies.csv. They should sit on the 'From' province. y counts from the bottom of the map (bottom bar y is from the top, so use map height − y)." });
    if (a.stop[0] >= 0 && idx.has(a.to) && !near([a.stop[0], S.H - a.stop[1]], a.to)) out.push({ severity: sev, state: null, provinces: [a.to], what: `The end point (${a.stop[0]}, ${a.stop[1]}) of the ${name} is far from province ${a.to}.${same}`, fix: "Check stop_x and stop_y in map_data/adjacencies.csv. They should sit on the 'To' province. y counts from the bottom of the map (bottom bar y is from the top, so use map height − y)." });
  });
  return out;
}
export async function loadAdj() {
  if (!S.ADJ) {
    S.ADJ = await getJSON("/api/adjacencies");
    const idx = new Map(S.D.provinces.map((p, i) => [p, i]));
    const centre = (p) => { const i = idx.get(p); return i === undefined || S.bx1[i] < 0 ? null : [(S.bx0[i] + S.bx1[i]) / 2, (S.by0[i] + S.by1[i]) / 2]; };
    for (const a of S.ADJ) {
      const c1 = centre(a.from), c2 = centre(a.to);
      a.p1 = a.start[0] >= 0 ? [a.start[0], S.H - a.start[1]] : c1;
      a.p2 = a.stop[0] >= 0 ? [a.stop[0], S.H - a.stop[1]] : c2;
      a.c1 = c1; a.c2 = c2;
      // a line crossing the map's east-west edge: draw it the short way round
      if (a.p1 && a.p2 && Math.abs(a.p1[0] - a.p2[0]) > S.W / 2) a.p2 = [a.p2[0] + (a.p1[0] > a.p2[0] ? S.W : -S.W), a.p2[1]];
    }
  }
}
export const ADJ_COLOURS = { sea: "#5ff0ff", river: "#7fd36b", canal: "#ffd24a", impassable: "#ff5b5b", other: "#ff8cf0" };
export function drawStraits(dpr) {
  const s = view.scale;
  for (const a of S.ADJ) {
    if (!a.p1 || !a.p2) continue;
    const col = ADJ_COLOURS[a.type] || (a.type.startsWith("canal") ? ADJ_COLOURS.canal : ADJ_COLOURS.other);
    const dashed = a.strait && a.strait.kind === "artificial", hot = a === S.hoverAdj;
    ctx.lineCap = dashed ? "butt" : "round";
    ctx.setLineDash([]);
    ctx.strokeStyle = hot ? "#fff" : "#000c"; ctx.lineWidth = (hot ? 7 : 5) / s;
    ctx.beginPath(); ctx.moveTo(a.p1[0], a.p1[1]); ctx.lineTo(a.p2[0], a.p2[1]); ctx.stroke();
    if (dashed) ctx.setLineDash([7 / s, 5 / s]);
    ctx.strokeStyle = col; ctx.lineWidth = 2.5 / s;
    ctx.beginPath(); ctx.moveTo(a.p1[0], a.p1[1]); ctx.lineTo(a.p2[0], a.p2[1]); ctx.stroke();
    ctx.setLineDash([]);
    for (const p of [a.p1, a.p2]) { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(p[0], p[1], 3.5 / s, 0, 7); ctx.fill(); }
    const named = a.type.startsWith("canal_") ? straitName(a) + (dashed ? " (canal)" : "") : "";
    const label = named || (a.comment && a.comment !== "None" ? a.comment : "");
    const layer5HandlesStrait = !!(S.layers && S.layers.labels && s >= 2.5 && a.strait);
    if (label && (s > 1.2 || named) && !layer5HandlesStrait) {
      ctx.font = `${(named ? 13 : 12) / s}px Segoe UI`; ctx.fillStyle = named ? "#ffd24a" : "#fff"; ctx.strokeStyle = "#000"; ctx.lineWidth = 3 / s;
      const mx = (a.p1[0] + a.p2[0]) / 2 + 6 / s, my = (a.p1[1] + a.p2[1]) / 2;
      ctx.strokeText(label, mx, my); ctx.fillText(label, mx, my);
    }
  }
}
// what this part of the page does when the page starts
export function setup() {
  onEvent("edit:refresh", () => { S.ADJ = null; if (S.showStraits || S.editOn) loadAdj().then(() => { straitLegend(); draw(); if (S.editOn && S.editView === "edit" && S.STR) editPanel(); }); });
  S.ADJ = null; S.showStraits = false;
  S.straitLegendShort = false;
}
