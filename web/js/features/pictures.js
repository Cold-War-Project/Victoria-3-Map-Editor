import { registerTool } from "../core/tools.js";
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { draw } from "../map/view.js";
import { toggleStraits } from "../view/straits.js";
import { editSend } from "../edit/send.js";
import { editPanel } from "../edit/panel.js";
import { registerBox } from "../edit/boxes.js";
import { registerBanner } from "../edit/picks.js";
import { tip } from "../app/guide.js";
import { canvas, ctx, mapPoint, view } from "../core/canvas.js";
import { NONE } from "../core/mapdata.js";
import { getJSON } from "../core/api.js";
// ---------- map pictures that stand outside their locator province ----------
// The engine sends every picture with its state's locator province (/api/pictures); the province
// pixels are only here, so the check and the new spot are worked out in the browser.
export const PIC_NAMES = { city: "town", farm: "farm", mine: "mine", wood: "forest", port: "port" };
export async function loadPictures(force) {
  if (!S.PICS || force) S.PICS = (await getJSON("/api/pictures")).pictures || [];
  return S.PICS;
}
export const PIC_COL = { city: "#ff5a5a", port: "#4ab0ff", farm: "#ffd24a", mine: "#b9b9b9", wood: "#4ad46a" };
export function picAt(ev) {
  if (!S.PICS) return null;
  const [mx, my] = mapPoint(ev);
  let best = null, bd = 9 / view.scale;
  for (const p of S.PICS) { const d = Math.hypot(p.x - mx, S.H - p.z - my); if (d < bd) { bd = d; best = p; } }
  return best;
}
export function drawPicturePins() {
  if (!S.picDrag) return;
  if (!S.PICS) { if (!S.picLoading) { S.picLoading = true; loadPictures(true).then(() => { S.picLoading = false; draw(); }); } return; }
  const s = view.scale, rad = Math.max(3, Math.min(7, 2 + s)) / s, r = canvas.getBoundingClientRect();
  const x0 = -view.ox / s - 10, x1 = (r.width - view.ox) / s + 10, y0 = -view.oy / s - 10, y1 = (r.height - view.oy) / s + 10;
  ctx.lineWidth = 1.5 / s; ctx.strokeStyle = "#000";
  ctx.font = `bold ${10 / s}px sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const p of S.PICS) {
    const moving = S.picMove && S.picMove.pic === p;
    const x = moving ? S.picMove.x : p.x, y = moving ? S.picMove.y : S.H - p.z;
    if (x < x0 || x > x1 || y < y0 || y > y1) continue;
    ctx.fillStyle = PIC_COL[p.kind] || "#fff";
    ctx.beginPath(); ctx.arc(x, y, moving ? rad * 1.4 : rad, 0, 7); ctx.fill(); ctx.stroke();
    if (s >= 3) { ctx.fillStyle = "#000"; ctx.fillText(p.kind[0].toUpperCase(), x, y); }
  }
}
export function picDropped() {
  const m = S.picMove; S.picMove = null;
  if (!m || (Math.abs(m.x - m.pic.x) < 0.01 && Math.abs(m.y - (S.H - m.pic.z)) < 0.01)) { draw(); return; }
  editSend("op", { op: { op: "picture_place", id: m.pic.id, kind: m.pic.kind, state: m.pic.state, x: +m.x.toFixed(3), z: +(S.H - m.y).toFixed(3) } })
    .then(() => draw());
}
// A spot well inside a province (at least a few px from its edge), as far as it can from the other
// pictures there (avoid: [[x, y-from-top]]), then nearest its middle. Returns map x / y-from-top.
export function provinceSpot(i, avoid) {
  avoid = (avoid || []).filter(([ax, ay]) => ax >= S.bx0[i] - 12 && ax <= S.bx1[i] + 12 && ay >= S.by0[i] - 12 && ay <= S.by1[i] + 12);
  const x0 = S.bx0[i] - 1, y0 = S.by0[i] - 1, w = S.bx1[i] - S.bx0[i] + 3, h = S.by1[i] - S.by0[i] + 3;
  const d = new Float32Array(w * h), BIG = 1e9;
  let sx = 0, sy = 0, n = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const mx = x0 + x, my = y0 + y;
    const inside = mx >= 0 && my >= 0 && mx < S.W && my < S.H && S.pidx[my * S.W + mx] === i;
    d[y * w + x] = inside ? BIG : 0;
    if (inside) { sx += mx; sy += my; n++; }
  }
  // two-pass distance to the nearest pixel outside the province
  const D1 = 1, D2 = 1.4142;
  for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
    const k = y * w + x; if (!d[k]) continue;
    d[k] = Math.min(d[k], d[k - 1] + D1, d[k - w] + D1, d[k - w - 1] + D2, d[k - w + 1] + D2);
  }
  for (let y = h - 2; y > 0; y--) for (let x = w - 2; x > 0; x--) {
    const k = y * w + x; if (!d[k]) continue;
    d[k] = Math.min(d[k], d[k + 1] + D1, d[k + w] + D1, d[k + w + 1] + D2, d[k + w - 1] + D2);
  }
  const cx = sx / n, cy = sy / n;
  let best = -1, bsp = -1, bx = 0, by = 0, bc = 1e18;
  for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
    const v = d[y * w + x]; if (!v) continue;
    const mx = x0 + x, my = y0 + y, c = (mx - cx) ** 2 + (my - cy) ** 2;
    // deeper than 4 px is deep enough; then 10 px from other pictures is far enough; then the middle
    const depth = Math.min(Math.floor(v), 4);
    let sp = 10;
    for (const [ax, ay] of avoid) sp = Math.min(sp, Math.floor(Math.hypot(mx - ax, my - ay)));
    if (depth > best || (depth === best && (sp > bsp || (sp === bsp && c < bc)))) { best = depth; bsp = sp; bc = c; bx = mx; by = my; }
  }
  return [bx, by];
}
// Pictures not on their locator province: [{id, state, kind, locator, li, at, x, z, nx, nz}].
export function misplacedPictures(list) {
  const idx = new Map(S.D.provinces.map((p, i) => [p.toUpperCase(), i]));
  const out = [];
  // where every picture stands now, kept up to date as pictures get new spots
  const spots = new Map(list.map((pc) => [pc.kind + pc.id, [Math.round(pc.x), S.H - Math.round(pc.z)]]));
  for (const pc of list) {
    const li = idx.get(String(pc.locator).toUpperCase());
    if (li === undefined || S.bx1[li] < 0) continue;
    const x = Math.round(pc.x), y = S.H - Math.round(pc.z);
    const at = x >= 0 && y >= 0 && x < S.W && y < S.H ? S.pidx[y * S.W + x] : NONE;
    if (at === li) continue;
    // The game's own files have hundreds of pictures a little off their province (on the coast, in
    // the sea, on a neighbour of the same state and owner): harmless. Only land of another owner or
    // another state matters (the town and its name show in the wrong place).
    if (at === NONE || S.D.ptype[at] !== 0) continue;
    if (S.D.powner[at] === S.D.powner[li] && S.D.pstate[at] === S.D.pstate[li]) continue;
    spots.delete(pc.kind + pc.id);
    const [nx, ny] = provinceSpot(li, [...spots.values()]);
    spots.set(pc.kind + pc.id, [nx, ny]);
    out.push({ ...pc, li, at: at === NONE ? -1 : at, nx, nz: S.H - ny });
  }
  return out;
}
export function picturePlaceText(m) {
  const where = (i) => {
    if (i < 0) return "no province";
    const st = S.D.pstate[i], ow = S.D.powner[i];
    return `${S.D.provinces[i]}${st >= 0 ? ` (${S.D.states[st].name}` : " ("}${ow >= 0 ? `, ${S.D.countries[ow].name}` : ""})`;
  };
  return `${PIC_NAMES[m.kind] || m.kind} picture stands on ${where(m.at)}, but its locator province is ${where(m.li)}`;
}
export function pictureProblems(mis) {
  return mis.map((m) => {
    const why = S.D.pstate[m.at] !== S.D.pstate[m.li] ? "another state's land" : "another country's land";
    return {
      severity: "warning", state: m.state, provinces: [S.D.provinces[m.li]],
      what: `${S.D.states[S.D.pstate[m.li]] ? S.D.states[S.D.pstate[m.li]].name : m.state}: the ${picturePlaceText(m)}. ` +
        `In the game the picture and its name show on ${why}, though they belong to the locator province's owner.`,
      fix: "In the Edit panel, under Map pictures, press 'Check picture places', then 'Move them onto their locator provinces'. Or move the position in gfx/map/map_object_data/generated_map_object_locators_" + m.kind + ".txt by hand.",
      button: { label: "Fix it", group: "picture", group_label: "map pictures", item: { fix: "picture", id: m.id, kind: m.kind, x: m.nx, z: m.nz } },
    };
  });
}
export function picHtml() {
  if (!S.PIC_MIS) return "";
  if (!S.PIC_MIS.length) return '<div class="sub" style="margin-top:6px">No picture stands on another country\'s or another state\'s land.</div>';
  const rows = S.PIC_MIS.slice(0, 40).map((m) => `<div class="issue warning click" tabindex="0" data-prov="${esc(S.D.provinces[m.li])}">` +
    `<b>${esc(S.D.states[S.D.pstate[m.li]] ? S.D.states[S.D.pstate[m.li]].name : m.state)}</b>: the ${esc(picturePlaceText(m))}.</div>`).join("");
  return `<div class="sub" style="margin-top:6px">${S.PIC_MIS.length} picture(s) not on their locator province${S.PIC_MIS.length > 40 ? " (first 40 shown)" : ""}:</div>${rows}
    <div class="row" style="margin-top:8px"><button id="edPicMove" class="main">Move them onto their locator provinces</button></div>
    <div class="sub">This is an edit like any other: it waits in the list below until you review and save, and can be undone.</div>`;
}
export function movePictures() {
  if (!S.PIC_MIS || !S.PIC_MIS.length) return;
  const moves = S.PIC_MIS.map((m) => ({ id: m.id, kind: m.kind, x: m.nx, z: m.nz }));
  editSend("op", { op: { op: "pictures_move", moves } });
}

// the Map pictures box in the Edit panel
function picBoxHtml() {
  return `<div class="sub">Only needed after making new states or removing old ones. A new state needs city, farm, mine and wood pictures on the map. Save your edits, start the game once with this mod (the main menu is enough) and close it: the game works out positions for them. Then press this to copy them into the mod. It also takes out pictures of removed states.</div>
    <div class="row" style="margin-top:8px"><button id="edPics" class="main">Fill in map pictures</button></div>
    <div class="row" style="margin-top:8px"><button id="edPicDrag" class="${S.picDrag ? "on" : ""}">${S.picDrag ? "Stop dragging pictures" : "Drag pictures on the map"}</button></div>
    ${S.picDrag ? `<div class="sub">Each picture is a dot: ${Object.entries(PIC_COL).map(([k, c]) => `<span style="color:${c}">●</span> ${k}`).join(", ")}. Zoom in, drag a dot and let go where the picture should stand, on its own state's land. Dropped on another province of the same state, that province becomes the state's ${"locator"} of that kind too. Drag anywhere else to move the map.</div>` : ""}
    ${tip("The game puts each picture where the position in the file says, not on the locator province. A picture on the wrong land shows its town or farm, and its name, in the wrong country's part of a split state.", "g-pictures")}
    <div class="sub" style="margin-top:8px">Check finds pictures standing on another country's or state's land; Move puts each one well inside its locator province.</div>
    <div class="row" style="margin-top:8px"><button id="edPicCheck">Check picture places</button></div>
    <div id="edPicOut">${picHtml()}</div>`;
}
function picBoxWire(on) {
  on("edPics", () => editSend("op", { op: { op: "pictures" } }));
  on("edPicDrag", () => { S.picDrag = !S.picDrag; S.picMove = null; if (S.picDrag) S.PICS = null; editPanel(); draw(); });
  on("edPicCheck", async () => {
    $("edPicOut").innerHTML = '<div class="sub">Checking…</div>';
    S.PIC_MIS = misplacedPictures(await loadPictures(true));
    $("edPicOut").innerHTML = picHtml();
    on("edPicMove", movePictures);
  });
  on("edPicMove", movePictures);
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "pictures", order: 30, inside: "towns", title: "Map pictures", html: picBoxHtml, wire: picBoxWire });
  onEvent("edit:applied", () => { S.PICS = null; S.PIC_MIS = null; });
  S.PICS = null;
  // ---------- locator editor (owner's pick 2026-12-05): drag the map pictures ----------
  // Each picture is drawn as a dot at its position (x, and y = H - z from the top). Dragging one and letting go
  // moves it there; on another province of the same state, that province becomes the state's locator too.
  S.picDrag = false; S.picMove = null; S.picLoading = false;

  S.PIC_MIS = null;  // result of the last "Check picture places" in the Edit panel
  registerBanner({
    order: 40, active: () => S.picDrag, stop: "Stop dragging",
    onStop: () => { S.picDrag = false; S.picMove = null; editPanel(); draw(); },
    text: () => "Drag a picture's dot and let go where it should stand, on its own state's land. Drag anywhere else to move the map.",
  });

  $("straitsBtn").onclick = toggleStraits;
  S.hoverAdj = null;
  // drag a map picture to a new spot (Map pictures box, "Drag the pictures")
  registerTool({
    name: "map pictures", order: 30,
    down(ev) {
      if (!(S.editOn && S.picDrag && ev.button === 0)) return false;
      const pic = picAt(ev);
      if (!pic) return false;
      S.picMove = { pic, x: pic.x, y: S.H - pic.z }; draw(); return true;
    },
    move(ev) {
      if (!S.picMove) return false;
      [S.picMove.x, S.picMove.y] = mapPoint(ev);
      draw(); return true;
    },
    up() {
      if (!S.picMove) return false;
      picDropped(); return true;
    },
  });
}
