import { registerTool } from "../core/tools.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { draw, toMap } from "../map/view.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { registerBanner, registerPick, startPick } from "../edit/picks.js";
import { NONE, pIndex } from "../core/mapdata.js";
// ---------- province shapes: cut with a line, paint, merge ----------
// Provinces are kept by id (x123456), not by number: the numbers change after every province edit.
export function provLabel(id) {
  const i = pIndex(id);
  if (i < 0) return id;
  const st = S.D.pstate[i], ow = S.D.powner[i];
  return `${id} (${st >= 0 ? S.D.states[st].name : "no state"}${ow >= 0 ? ", " + S.D.countries[ow].name : ""})`;
}
export function lineCrossing(a, b) {
  const seen = new Set(), n = Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) * 2) + 1;
  for (let k = 0; k <= n; k++) {
    const x = Math.round(a[0] + (b[0] - a[0]) * k / n), y = Math.round(a[1] + (b[1] - a[1]) * k / n);
    if (y < 0 || y >= S.H) continue;
    const i = S.pidx[y * S.W + ((x % S.W) + S.W) % S.W];
    if (i !== NONE && S.D.ptype[i] === 0) seen.add(S.D.provinces[i]);
  }
  return [...seen];
}
function cutHtml() {
  let h = "";
  if (!S.lineA) h += `<div class="row"><button id="edLine">Draw a line</button></div><div class="sub">Click two points on the map, outside the provinces you want to cut. Every land province the line crosses is cut along it (right across the province).</div>`;
  else if (!S.lineB) h += `<div class="sub">Now click the second point.</div><div class="row"><button id="edLineClear">Cancel</button></div>`;
  else {
    h += `<div class="sub">From (${S.lineA[0]}, ${S.lineA[1]}) to (${S.lineB[0]}, ${S.lineB[1]}). It crosses ${S.lineProvs.length} land province(s):</div>`;
    h += S.lineProvs.length ? `<div class="sub">${S.lineProvs.map((id) => esc(provLabel(id))).join("<br>")}</div>` : "";
    h += `<div class="rt-row">The new province is <select aria-label="The new province is" class="keep-order" id="edLineSide">${[["smaller", "the smaller part"], ["north", "the part to the north"], ["south", "the part to the south"], ["west", "the part to the west"], ["east", "the part to the east"]].map(([v, l]) => `<option value="${v}"${v === S.lineSide ? " selected" : ""}>${l}</option>`).join("")}</select></div>`;
    h += `<div class="row" style="margin-top:6px"><button id="edCut" class="main"${S.lineProvs.length ? "" : " disabled"}>Cut</button><button id="edLineClear">Cancel</button></div>`;
  }
  return h + `<div class="sub">New provinces start in the same state, with the same owner and terrain; use Move and Give on them afterwards.</div>`;
}
function paintHtml() {
  return `<div class="rt-row"><label><input type="radio" name="edPaintMode" value="new"${S.paintMode === "new" ? " checked" : ""}> Paint a new province inside</label></div>
    <div class="rt-row"><label><input type="radio" name="edPaintMode" value="grow"${S.paintMode === "grow" ? " checked" : ""}> Move a border (border brush: the province takes land from one neighbour)</label></div>
    <div class="rt-row">Province <b style="flex:1">${S.paintProv ? esc(provLabel(S.paintProv)) : "none picked"}</b><button id="edPaintPick">Pick on map</button></div>
    <div class="rt-row">Brush size <input aria-label="Brush size" type="range" id="edBrush" min="1" max="12" value="${S.brush}" style="flex:1"><span id="edBrushV">${S.brush}</span> px</div>
    <div class="row" style="margin-top:6px"><button id="edPaint" class="${S.provTool === "paint" ? "main on" : "main"}"${S.paintProv ? "" : " disabled"}>${S.provTool === "paint" ? "Stop painting" : "Start painting"}</button></div>
    <div class="sub">${S.provTool === "paint" ? "Painting: hold the left mouse button and drag on the map. Each stroke is one edit. Scroll to zoom; stop painting to move the map." : (S.paintMode === "new" ? "A new province is painted only inside the picked province." : "Each stroke takes land from one neighbour: the one it starts on, or the first one it enters if you start inside the picked province. No province is made or removed (use Merge for that).")}</div>`;
}
function mergeProvHtml() {
  if (!S.editSel.size) return "";
  return `<div class="rt-row">Merge the ${S.editSel.size} selected into <b style="flex:1">${S.mergeInto ? esc(provLabel(S.mergeInto)) : "none picked"}</b><button id="edMergePick">Pick on map</button></div>
    <div class="row" style="margin-top:6px"><button id="edMergeP" class="main"${S.mergeInto ? "" : " disabled"}>Merge</button></div>
    <div class="sub">Their land joins the picked province, and they are taken out of every file. The first merge takes about 15 seconds.</div>`;
}
export function provToolsWire(on) {
  on("edLine", () => { S.lineA = S.lineB = null; S.lineProvs = []; startPick("lineA", "Click the line's first point on the map, outside the provinces to cut.", "edLine"); });
  on("edLineClear", () => { S.lineA = S.lineB = S.lineHover = null; S.lineProvs = []; S.editPick = null; editPanel(); draw(); });
  const side = $("edLineSide"); if (side) side.onchange = () => { S.lineSide = side.value; };
  on("edCut", () => editSend("op", { op: { op: "split_line", provinces: S.lineProvs, a: S.lineA, b: S.lineB, new_side: S.lineSide } }).then((j) => { if (j) { S.lineA = S.lineB = null; S.lineProvs = []; editPanel(); draw(); } }));
  for (const r of document.querySelectorAll("input[name=edPaintMode]")) r.onchange = () => { S.paintMode = r.value; };
  const b = $("edBrush"); if (b) b.oninput = () => { S.brush = +b.value; $("edBrushV").textContent = S.brush; };
  on("edPaintPick", () => startPick("paintprov", "Click the province to paint " + (S.paintMode === "new" ? "inside" : "with") + ".", "edPaintPick"));
  on("edPaint", () => { S.provTool = S.provTool === "paint" ? null : "paint"; if (S.provTool) S.selTool = null; $("mapwrap").classList.toggle("painting", S.provTool === "paint"); editPanel(); });
  on("edMergePick", () => startPick("mergeinto", "Click the province the selected ones should join.", "edMergePick"));
  on("edMergeP", () => {
    const from = [...S.editSel].map((i) => S.D.provinces[i]).filter((id) => id !== S.mergeInto);
    if (!from.length) { S.editMsg = "Select other provinces than the one they merge into."; return editPanel(); }
    editSend("op", { op: { op: "merge_provinces", from, into: S.mergeInto } }).then((j) => { if (j) S.mergeInto = null; editPanel(); });
  });
}
// the picks above (edit/picks.js); true if the click was used
export function provToolsClick(h) {
  const id = S.D.provinces[h.i];
  if (S.editPick === "lineA") { S.lineA = [h.x, h.y]; startPick("lineB", "Now click the line's second point."); editPanel(); return true; }
  if (S.editPick === "lineB") { S.lineB = [h.x, h.y]; S.editPick = null; S.lineHover = null; S.lineProvs = lineCrossing(S.lineA, S.lineB); editPanel(); draw(); return true; }
  if (S.editPick === "paintprov") { S.editPick = null; S.paintProv = id; editPanel(); return true; }
  if (S.editPick === "mergeinto") { S.editPick = null; S.mergeInto = id; editPanel(); return true; }
  return false;
}
export function sendPaint(points) {
  if (!S.paintProv || points.length < 1) return;
  const op = S.paintMode === "new" ? { op: "paint", target: "new", inside: S.paintProv, points, radius: S.brush }
    : { op: "paint", target: S.paintProv, points, radius: S.brush, border: true };
  editSend("op", { op }).then(() => draw());
}
// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "cut", tab: "provinces", order: 10, title: "Cut with a line", help: "Cut provinces in two along a straight line.", guide: "g-provincespage", html: cutHtml, wire: provToolsWire });
  registerBox({ id: "paint", tab: "provinces", order: 20, title: "Paint and border brush", help: "Paint a new province inside one, or move a border.", guide: "g-provincespage", open: true, html: paintHtml, wire: provToolsWire });
  registerBox({ id: "merge-provinces", tab: "provinces", order: 30, title: "Merge provinces", help: "Join the selected provinces into one you pick.", guide: "g-provincespage", empty: "Select the provinces to merge away first (click them), then pick the one they join.", html: mergeProvHtml, wire: provToolsWire });
  const forgetLine = () => { S.lineA = S.lineB = S.lineHover = null; S.lineProvs = []; draw(); };
  registerPick(["lineA", "lineB"], provToolsClick, { offMap: true, cancel: forgetLine });  // the line's points can be anywhere
  registerPick(["paintprov", "mergeinto"], provToolsClick);
  S.lineA = null; S.lineB = null; S.lineHover = null; S.lineProvs = []; S.lineSide = "smaller";
  S.provTool = null; S.paintStroke = null; S.brush = 2; S.paintMode = "new"; S.paintProv = null; S.mergeInto = null;
  registerBanner({
    order: 30, active: () => S.provTool === "paint", stop: "Stop painting",
    onStop: () => { S.provTool = null; S.paintStroke = null; $("mapwrap").classList.remove("painting"); editPanel(); },
    text: () => `Painting ${S.paintMode === "new" ? "a new province inside" : "with"} ${esc(S.paintProv || "")}: hold the left button and drag. Scroll still zooms.`,
  });
  // the province brush (paint new or move borders): the mouse draws instead of moving the map
  registerTool({
    name: "province brush", order: 50,
    down(ev) {
      if (!(S.editOn && S.provTool === "paint" && ev.button === 0)) return false;
      const m = toMap(ev);
      if (m.ok) { S.paintStroke = [[m.x, m.y]]; draw(); }
      return true;
    },
    move(ev) {
      if (!S.paintStroke) return false;
      const m = toMap(ev), l = S.paintStroke[S.paintStroke.length - 1];
      if (m.ok && (m.x !== l[0] || m.y !== l[1])) { S.paintStroke.push([m.x, m.y]); draw(); }
      return true;
    },
    up() {
      if (!S.paintStroke) return false;
      const pts = S.paintStroke; S.paintStroke = null; sendPaint(pts); return true;
    },
  });
}
