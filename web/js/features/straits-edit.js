import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { draw } from "../map/view.js";
import { loadAdj, straitName } from "../view/straits.js";
import { editMask } from "../edit/edit.js";
import { provLabel } from "./shapes.js";
import { waterSel } from "./water.js";
import { registerBox } from "../edit/boxes.js";
import { registerPick, startPick } from "../edit/picks.js";
import { askFirst } from "../app/dialog.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { NONE, pIndex } from "../core/mapdata.js";
// ---------- straits and canals between two sea provinces ----------
// Select two sea provinces (click them); the box suggests where the crossing starts and ends (the
// closest points of the two seas) and the land on each side; each can be picked again on the map.
export function borderPixels(i) {
  const out = [];
  for (let y = S.by0[i]; y <= S.by1[i]; y++) for (let x = S.bx0[i]; x <= S.bx1[i]; x++) {
    const k = y * S.W + x; if (S.pidx[k] !== i) continue;
    if ((x > 0 && S.pidx[k - 1] !== i) || (x < S.W - 1 && S.pidx[k + 1] !== i) || (y > 0 && S.pidx[k - S.W] !== i) || (y < S.H - 1 && S.pidx[k + S.W] !== i)) out.push([x, y]);
  }
  return out;
}
export function thin(list, n) { if (list.length <= n) return list; const step = list.length / n, o = []; for (let k = 0; k < n; k++) o.push(list[Math.floor(k * step)]); return o; }
// the nearest land province in a state to a point (spiral search), or null
export function nearestLand(x, y, notId, maxR) {
  for (let r = 0; r <= (maxR || 120); r++) {
    let best = null, bd = 1e9;
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
      const xx = ((x + dx) % S.W + S.W) % S.W, yy = y + dy; if (yy < 0 || yy >= S.H) continue;
      const i = S.pidx[yy * S.W + xx]; if (i === NONE || S.D.ptype[i] !== 0 || S.D.pstate[i] < 0 || S.D.provinces[i] === notId) continue;
      const d = dx * dx + dy * dy; if (d < bd) { bd = d; best = [S.D.provinces[i], [x + dx, yy]]; }
    }
    if (best) return best;
  }
  return null;
}
// walk from a point along a direction until land; [id, [x, y]] or null
export function landAlong(x, y, ux, uy, maxD) {
  for (let d = 1; d <= (maxD || 120); d++) {
    const xx = Math.round(x + ux * d), yy = Math.round(y + uy * d); if (yy < 0 || yy >= S.H) return null;
    const i = S.pidx[yy * S.W + ((xx % S.W) + S.W) % S.W];
    if (i !== NONE && S.D.ptype[i] === 0 && S.D.pstate[i] >= 0) return [S.D.provinces[i], [xx, yy]];
  }
  return null;
}
export function straitSuggest(a, b, kind) {
  const ia = pIndex(a), ib = pIndex(b);
  const A = thin(borderPixels(ia), 3000), B = thin(borderPixels(ib), 3000);
  let bd = 1e18, start = null, stop = null;
  for (const p of A) for (const q of B) { const d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2; if (d < bd) { bd = d; start = p; stop = q; } }
  return Object.assign(S.STR || {}, { a, b, start, stop, kind: kind || (S.STR && S.STR.kind) || "canal" }, landSuggest(start, stop, kind || (S.STR && S.STR.kind) || "canal"));
}
export function landSuggest(start, stop, kind) {
  let l1 = null, l2 = null;
  if (kind === "natural") {
    // a strait: the shore on each side of the crossing, from its middle
    const mx = (start[0] + stop[0]) / 2, my = (start[1] + stop[1]) / 2;
    let ux = stop[0] - start[0], uy = stop[1] - start[1]; const n = Math.hypot(ux, uy) || 1; ux /= n; uy /= n;
    l1 = landAlong(mx, my, -uy, ux); l2 = landAlong(mx, my, uy, -ux);
  }
  // a canal (or a strait with no shore found): the land at each end
  if (!l1) l1 = nearestLand(start[0], start[1]);
  if (!l2) l2 = nearestLand(stop[0], stop[1], l1 && l1[0]);
  return { land: [l1 ? l1[0] : null, l2 ? l2[0] : null], landAt: [l1 ? l1[1] : null, l2 ? l2[1] : null] };
}
export function straitHtml(ctx) {
  let h = `<div class="edbox" id="edStraitBox">`;
  const seas = [...waterSel].filter((id) => S.D.ptype[pIndex(id)] === 1);
  if (seas.length !== 2 || waterSel.size !== 2) {
    S.STR = null;
    h += `<div class="sub">Select exactly two sea provinces (click them on the map; a lake must be made sea first). ${waterSel.size ? `Now selected: ${waterSel.size}.` : ""}</div>`;
  } else {
    const [a, b] = seas;
    if (!S.STR || S.STR.a !== a || S.STR.b !== b) S.STR = straitSuggest(a, b, S.STR && S.STR.kind);
    const pt = (p) => p ? `(${p[0]}, ${p[1]})` : "–";
    h += `<div class="rt-row"><label><input type="radio" name="edStKind" value="canal"${S.STR.kind === "canal" ? " checked" : ""}> Canal (man-made; opens when its building is built)</label></div>
      <div class="rt-row"><label><input type="radio" name="edStKind" value="natural"${S.STR.kind === "natural" ? " checked" : ""}> Natural strait (always open)</label></div>
      <div class="rt-row">Name <input aria-label="Name" type="text" id="edStName" placeholder="e.g. Welland Canal" style="flex:1" value="${esc(S.STR.name || "")}"></div>
      <div class="rt-row">From <b style="flex:1">${esc(provLabel(a))}</b></div>
      <div class="rt-row">To <b style="flex:1">${esc(provLabel(b))}</b></div>
      <div class="rt-row">Starts at <b style="flex:1">${pt(S.STR.start)}</b><button id="edStStart">Pick on map</button></div>
      <div class="rt-row">Ends at <b style="flex:1">${pt(S.STR.stop)}</b><button id="edStStop">Pick on map</button></div>
      <div class="rt-row">Land 1 <b style="flex:1">${S.STR.land[0] ? esc(provLabel(S.STR.land[0])) : "none found"}</b><button id="edStL0">Pick on map</button></div>
      <div class="rt-row">Land 2 <b style="flex:1">${S.STR.land[1] ? esc(provLabel(S.STR.land[1])) : "none found"}</b><button id="edStL1">Pick on map</button></div>
      <div class="rt-row"><label><input type="checkbox" id="edStFull"${S.STR.full ? " checked" : ""}> Blockading needs both sides</label></div>
      <div class="sub">The start and end are the closest points of the two seas (blue dots). Land 1 and 2 (pink) are ${S.STR.kind === "natural" ? "the shores on each side of the strait" : "the land at each end of the canal"}; whoever controls them controls the crossing.</div>
      <div class="row" style="margin-top:6px"><button id="edStMake" class="main">Make the ${S.STR.kind === "natural" ? "strait" : "canal"}</button><button id="edWaterClear">Clear</button></div>`;
  }
  const named = (S.ADJ || []).filter((x) => x.strait);
  if (named.length) h += `<div class="rt-row" style="margin-top:10px">Remove <select aria-label="The strait or canal to remove" id="edStDel" style="flex:1">${named.map((x) => `<option value="${esc(x.strait.key)}">${esc(straitName(x))} (${esc(x.strait.key)}${x.in_game ? ", the game's" : ""})</option>`).join("")}</select><button id="edStDelB" class="danger">Remove…</button></div>`;
  else if (!S.ADJ) loadAdj().then(() => { refreshBox("straits"); });
  return h + `</div>`;
}
export function straitWire(on) {
  for (const r of document.querySelectorAll("input[name=edStKind]")) r.onchange = () => {
    S.STR.kind = r.value; S.STR.name = $("edStName").value; Object.assign(S.STR, landSuggest(S.STR.start, S.STR.stop, S.STR.kind)); editPanel(); draw();
  };
  const keep = () => { if (S.STR && $("edStName")) { S.STR.name = $("edStName").value; S.STR.full = $("edStFull").checked; } };
  const pick = (what, msg, btn) => () => { keep(); startPick(what, msg, btn); };
  on("edStStart", pick("ststart", "Click the point in the first sea where the crossing starts.", "edStStart"));
  on("edStStop", pick("ststop", "Click the point in the second sea where the crossing ends.", "edStStop"));
  on("edStL0", pick("stland0", "Click the land province for land 1.", "edStL0"));
  on("edStL1", pick("stland1", "Click the land province for land 2.", "edStL1"));
  on("edStMake", () => {
    keep();
    if (!S.STR.name.trim()) { S.editMsg = "Give the strait or canal a name first."; return editPanel(); }
    const op = { op: "strait", from: S.STR.a, to: S.STR.b, kind: S.STR.kind, name: S.STR.name.trim(), start: S.STR.start, stop: S.STR.stop, land: S.STR.land, full_control: !!S.STR.full };
    editSend("op", { op }).then((j) => { if (j) { waterSel.clear(); S.STR = null; editMask(); editPanel(); draw(); } });
  });
  on("edStDelB", async () => {
    const k = $("edStDel").value;
    if (await askFirst({ title: `Remove ${k}?`, text: "Its row in adjacencies.csv and its definition are taken out of the mod, so ships can no longer pass there.", undo: "can", ok: "Remove it", danger: true })) editSend("op", { op: { op: "delete_strait", key: k } });
  });
}
// a pick for the strait box: true if the click was used
export function straitClick(h) {
  const id = S.D.provinces[h.i], what = S.editPick; S.editPick = null;
  if (!S.STR) return false;
  if (what === "ststart" || what === "ststop") {
    const want = what === "ststart" ? S.STR.a : S.STR.b;
    if (id !== want) { S.editMsg = `That point isn't in ${want}. Pick a point inside it.`; editPanel(); return true; }
    S.STR[what === "ststart" ? "start" : "stop"] = [h.x, h.y];
  } else {
    if (S.D.ptype[h.i] !== 0 || S.D.pstate[h.i] < 0) { S.editMsg = "Pick a land province in a state."; editPanel(); return true; }
    const n = what === "stland0" ? 0 : 1; S.STR.land[n] = id; S.STR.landAt[n] = [h.x, h.y];
  }
  S.editMsg = ""; editPanel(); draw();
  return true;
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "straits", tab: "sea", order: 30, title: "Straits and canals", help: "Join two seas so ships can pass: a natural strait, or a canal that opens when its building is built.", guide: "g-straits",
    html: straitHtml, wire: straitWire });
  registerPick(["ststart", "ststop", "stland0", "stland1"], straitClick);
  S.STR = null;  // { a, b, start, stop, land: [id, id], landAt: [[x, y], ...], kind, name }
}
