import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { registerBanner } from "../edit/picks.js";
import { NONE } from "../core/mapdata.js";
import { errorAnswer, postJSON } from "../core/api.js";
export async function loadTerrains(ids) {
  const key = ids.join(",");
  if (S.terrLoading === key) return;
  S.terrLoading = key;
  const rev = S.editRev;
  const j = await postJSON("/api/terrains", { provinces: ids }).catch(errorAnswer);
  S.terrLoading = null;
  if (rev !== S.editRev) return loadTerrains(ids);  // an edit landed meanwhile: ask again
  S.terrFor = key;
  S.TPAINT = j && j.types ? j : { types: [], now: {}, used: {}, error: (j && j.error) || "Couldn't load the terrain list." };
  refreshBox("terrain");
}
export function terrainHtml() {
  const ids = [...S.editSel].filter((i) => S.D.ptype[i] === 0).map((i) => S.D.provinces[i]);
  let h = `<div class="edbox">`;
  if (!S.TPAINT || S.terrFor !== ids.join(",")) { loadTerrains(ids); return h + `<div class="busy">Loading…</div></div>`; }
  if (S.TPAINT.error) return h + `<div class="issue warning">${esc(S.TPAINT.error)}</div></div>`;
  const now = Object.entries(S.TPAINT.now || {}).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${esc(k)} ${n}`).join(", ");
  h += ids.length ? `<div class="sub">The ${ids.length} selected land province(s) are now: ${now || "no terrain line"}.</div>`
    : `<div class="sub">Pick a terrain, then select land provinces and press Apply, or paint over them with the brush.</div>`;
  h += `<div class="rt-row">${ids.length ? "Make them" : "Terrain"} <select aria-label="Terrain" id="edTerrain" class="keep-order"><option value="">Pick a terrain…</option>${(() => {
    const opt = (k) => `<option value="${esc(k)}"${k === S.terrPick ? " selected" : ""}>${esc(k)}${S.TPAINT.used[k] ? ` (${fmt(S.TPAINT.used[k])} provinces)` : ""}</option>`;
    const used = S.TPAINT.types.filter((k) => S.TPAINT.used[k]).sort(), other = S.TPAINT.types.filter((k) => !S.TPAINT.used[k]).sort();
    return `<optgroup label="Used by provinces">${used.map(opt).join("")}</optgroup>` + (other.length ? `<optgroup label="Others in common/terrain (no province uses them yet)">${other.map(opt).join("")}</optgroup>` : "");
  })()}</select>${ids.length ? `<button id="edTerrApply" class="main">Set the terrain</button>` : ""}</div>`;
  h += `<div class="rt-row">Brush <input aria-label="Brush size" type="number" id="edTBrushSize" min="1" max="60" value="${S.tBrush}" style="width:56px"> px
    <button id="edTBrush" class="${S.selTool === "tbrush" ? "on" : ""}">${S.selTool === "tbrush" ? "Stop the brush" : "Paint with the brush"}</button></div>`;
  return h + `</div>`;
}
export function terrainBrushStroke(pts) {
  if (!S.terrPick) { S.editMsg = "Pick a terrain for the brush first."; return editPanel(); }
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  x0 = Math.max(0, Math.floor(x0 - S.tBrush)); y0 = Math.max(0, Math.floor(y0 - S.tBrush)); x1 = Math.min(S.W - 1, Math.ceil(x1 + S.tBrush)); y1 = Math.min(S.H - 1, Math.ceil(y1 + S.tBrush));
  const w = x1 - x0 + 1, h = y1 - y0 + 1;
  const oc = document.createElement("canvas"); oc.width = w; oc.height = h;
  const c2 = oc.getContext("2d"); c2.strokeStyle = c2.fillStyle = "#fff"; c2.lineWidth = S.tBrush * 2; c2.lineCap = c2.lineJoin = "round";
  c2.beginPath(); c2.moveTo(pts[0][0] - x0 + 0.5, pts[0][1] - y0 + 0.5);
  for (const [x, y] of pts) c2.lineTo(x - x0 + 0.5, y - y0 + 0.5);
  if (pts.length === 1) { c2.arc(pts[0][0] - x0 + 0.5, pts[0][1] - y0 + 0.5, S.tBrush, 0, 2 * Math.PI); c2.fill(); } else c2.stroke();
  const img = c2.getImageData(0, 0, w, h).data, hit = new Set();
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    if (img[(y * w + x) * 4 + 3] < 128) continue;
    const i = S.pidx[(y + y0) * S.W + x + x0];
    if (i !== NONE && S.D.ptype[i] === 0) hit.add(S.D.provinces[i]);
  }
  if (!hit.size) return;
  editSend("op", { op: { op: "terrain", provinces: [...hit], terrain: S.terrPick } }).then((j) => { if (j) { S.TPAINT = null; editPanel(); } });
}
export function terrainWire(on) {
  const s = $("edTerrain"); if (s) s.onchange = () => { S.terrPick = s.value; if (S.selTool === "tbrush") editPanel(); };
  const bs = $("edTBrushSize"); if (bs) bs.onchange = () => { S.tBrush = Math.max(1, Math.min(60, +bs.value || 6)); };
  on("edTBrush", () => {
    if (S.selTool !== "tbrush" && !S.terrPick) { S.editMsg = "Pick a terrain for the brush first."; return editPanel(); }
    S.selTool = S.selTool === "tbrush" ? null : "tbrush"; if (S.selTool) S.provTool = null;
    $("mapwrap").classList.toggle("painting", !!S.selTool); editPanel();
  });
  on("edTerrApply", () => {
    if (!S.terrPick) { S.editMsg = "Pick a terrain first."; return editPanel(); }
    const ids = [...S.editSel].filter((i) => S.D.ptype[i] === 0).map((i) => S.D.provinces[i]);
    editSend("op", { op: { op: "terrain", provinces: ids, terrain: S.terrPick } }).then((j) => { if (j) { S.TPAINT = null; editPanel(); } });
  });
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "terrain", tab: "provinces", order: 60, title: "Terrain", help: "The terrain type of the selected provinces: it changes combat and army speed, not how the ground looks.", guide: "g-terrainpaint",
    html: terrainHtml, wire: terrainWire });
  onEvent("edit:refresh", () => { S.TPAINT = null; });
  // ---------- terrain painter: set the terrain of the selected land provinces ----------
  S.TPAINT = null; S.terrPick = ""; S.terrFor = ""; S.terrLoading = null;
  // terrain brush (owner's pick 2026-12-05): each stroke sets the picked terrain on every land province it touches
  S.tBrush = 6;
  registerBanner({
    order: 20, active: () => S.selTool === "tbrush", stop: "Stop the brush",
    onStop: () => { S.selTool = null; S.selStroke = null; $("mapwrap").classList.remove("painting"); editPanel(); },
    text: () => `Terrain brush: drag over the map; every land province it touches becomes ${esc(S.terrPick || "the picked terrain")}, one edit per stroke. Scroll still zooms.`,
  });
}
