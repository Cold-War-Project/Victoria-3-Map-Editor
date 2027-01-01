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
import { getNone, isNone, pIndex } from "../core/mapdata.js";
import { unwrapDeltaX, wrapX } from "../map/wrap.js";
import { getJSON } from "../core/api.js";
import { buildMaskGeometry } from "../map/selection.js";
import { syncToolStrip } from "../app/keymap.js";

let _picStateKey = "";
let _picStateGeom = null;
// ---------- Tethered Hub & Locator Editor (C/P/F/M/W + dashed red tethers + valid-state highlight) ----------

export const HUB_CODES = { city: "C", port: "P", farm: "F", mine: "M", wood: "W" };
export const HUB_LABELS = { city: "City (town)", port: "Port", farm: "Farm", mine: "Mine", wood: "Wood" };
export const PIC_NAMES = { city: "town", farm: "farm", mine: "mine", wood: "forest", port: "port" };
export const PIC_COL = { city: "#ff5a5a", port: "#4ab0ff", farm: "#ffd24a", mine: "#b9b9b9", wood: "#4ad46a" };

export async function loadPictures(force) {
  if (!S.PICS || force) S.PICS = (await getJSON("/api/pictures")).pictures || [];
  return S.PICS;
}

export function picAt(ev) {
  if (!S.PICS) return null;
  const [mx, my] = mapPoint(ev);
  const wx = wrapX(mx, S.W);
  let best = null, bd = 9 / view.scale;
  for (const p of S.PICS) {
    const d = Math.hypot(unwrapDeltaX(wx, p.x, S.W), S.H - p.z - my);
    if (d < bd) { bd = d; best = p; }
  }
  return best;
}

export function drawPicturePins(shift = 0) {
  if (!S.picDrag && !(S.PIC_MIS && S.PIC_MIS.length)) return;
  if (!S.PICS) {
    if (!S.picLoading) {
      S.picLoading = true;
      loadPictures(true).then(() => {
        S.picLoading = false;
        S.PIC_MIS = misplacedPictures(S.PICS);
        draw();
      });
    }
    return;
  }
  const s = view.scale, rad = Math.max(4, Math.min(8, 2.5 + s)) / s, r = canvas.getBoundingClientRect();
  const x0 = -view.ox / s - shift - 20, x1 = (r.width - view.ox) / s - shift + 20, y0 = -view.oy / s - 20, y1 = (r.height - view.oy) / s + 20;

  // 1. Highlight valid owning state's provinces in soft green pixel-mask while dragging a pin
  if (S.picMove && S.picMove.pic && S.D) {
    const stKey = S.picMove.pic.state;
    const stIdx = S.D.states.findIndex((st) => st.key === stKey);
    if (stIdx >= 0) {
      if (_picStateKey !== `${stKey}:${S.pmapRev || 0}`) {
        const mask = new Uint8Array(S.D.provinces.length + 1);
        for (let i = 0; i < S.D.pstate.length; i++) {
          if (S.D.pstate[i] === stIdx && S.D.ptype[i] === 0 && S.bx1[i] >= 0) mask[i] = 1;
        }
        _picStateGeom = buildMaskGeometry(mask);
        _picStateKey = `${stKey}:${S.pmapRev || 0}`;
      }
      if (_picStateGeom) {
        ctx.save();
        ctx.fillStyle = "rgba(34, 197, 94, 0.22)";
        ctx.beginPath();
        for (let j = 0; j < _picStateGeom.fills.length; j += 3) {
          ctx.rect(_picStateGeom.fills[j], _picStateGeom.fills[j + 1], _picStateGeom.fills[j + 2], 1);
        }
        ctx.fill();
        ctx.strokeStyle = "#22c55e";
        ctx.lineWidth = 1.6 / s;
        ctx.beginPath();
        for (let j = 0; j < _picStateGeom.segs.length; j += 4) {
          ctx.moveTo(_picStateGeom.segs[j], _picStateGeom.segs[j + 1]);
          ctx.lineTo(_picStateGeom.segs[j + 2], _picStateGeom.segs[j + 3]);
        }
        ctx.stroke();
        ctx.restore();
      }
    }
  }

  // 2. Dashed red tethers from misplaced pictures to their locator province center
  const misList = S.PIC_MIS || (S.picDrag ? misplacedPictures(S.PICS) : []);
  if (misList.length) {
    ctx.save();
    ctx.strokeStyle = "#ef4444";
    ctx.lineWidth = 2 / s;
    ctx.setLineDash([5 / s, 4 / s]);
    for (const m of misList) {
      const px = m.x, py = S.H - m.z;
      const lx = m.nx, ly = S.H - m.nz;
      if (Math.max(px, lx) < x0 || Math.min(px, lx) > x1 || Math.max(py, ly) < y0 || Math.min(py, ly) > y1) continue;
      const dlx = px + unwrapDeltaX(px, lx, S.W);
      ctx.beginPath();
      ctx.moveTo(px, py);
      ctx.lineTo(dlx, ly);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "#ef4444";
      ctx.beginPath(); ctx.arc(dlx, ly, 3.2 / s, 0, Math.PI * 2); ctx.fill();
      ctx.setLineDash([5 / s, 4 / s]);
    }
    ctx.restore();
  }

  // 3. Draw C/P/F/M/W pins
  if (!S.picDrag) return;
  ctx.save();
  ctx.lineWidth = 1.5 / s; ctx.strokeStyle = "#0b1220";
  ctx.font = `bold ${10 / s}px sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const p of S.PICS) {
    const moving = S.picMove && S.picMove.pic === p;
    const x = moving ? S.picMove.x : p.x, y = moving ? S.picMove.y : S.H - p.z;
    if (x < x0 || x > x1 || y < y0 || y > y1) continue;
    const code = HUB_CODES[p.kind] || p.kind[0].toUpperCase();
    ctx.fillStyle = PIC_COL[p.kind] || "#fff";
    ctx.beginPath(); ctx.arc(x, y, moving ? rad * 1.4 : rad, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    if (s >= 2.2 || moving) {
      ctx.fillStyle = "#0b1220";
      ctx.fillText(code, x, y);
    }
  }
  // Hover tooltip on hub pin
  if (S.picHover && !S.picMove) {
    const p = S.picHover;
    const x = p.x, y = S.H - p.z - rad * 1.8;
    const st = S.D.states.find((u) => u.key === p.state);
    const label = `${HUB_LABELS[p.kind] || p.kind} · ${st ? st.name : p.state}`;
    ctx.font = `bold ${11 / s}px sans-serif`;
    ctx.lineWidth = 3 / s;
    ctx.strokeStyle = "#0b1220";
    ctx.strokeText(label, x, y);
    ctx.fillStyle = "#ffffff";
    ctx.fillText(label, x, y);
  }
  ctx.restore();
}

export function picDropped() {
  const m = S.picMove; S.picMove = null;
  if (!m || (Math.abs(m.x - m.pic.x) < 0.01 && Math.abs(m.y - (S.H - m.pic.z)) < 0.01)) { draw(); return; }
  editSend("op", { op: { op: "picture_place", id: m.pic.id, kind: m.pic.kind, state: m.pic.state, x: +wrapX(m.x, S.W).toFixed(3), z: +(S.H - m.y).toFixed(3) } })
    .then(() => draw());
}

export function provinceSpot(i, avoid) {
  const wraps = !!(S.bWrap && S.bWrap[i]);
  const shift = wraps ? (S.W >> 1) : 0;
  let bx0 = S.bx0[i], bx1 = S.bx1[i];
  const by0 = S.by0[i], by1 = S.by1[i];
  if (wraps) {
    bx0 = 1e9; bx1 = -1;
    for (let y = by0; y <= by1; y++) {
      const row = y * S.W;
      for (let x = 0; x < S.W; x++) {
        if (S.pidx[row + x] !== i) continue;
        const ux = wrapX(x + shift, S.W);
        if (ux < bx0) bx0 = ux;
        if (ux > bx1) bx1 = ux;
      }
    }
  }
  if (bx1 < bx0 || by1 < by0) return [0, 0];
  const av = (avoid || []).map(([ax, ay]) => [wrapX(ax + shift, S.W), ay])
    .filter(([ax, ay]) => ax >= bx0 - 12 && ax <= bx1 + 12 && ay >= by0 - 12 && ay <= by1 + 12);
  const x0 = bx0 - 1, y0 = by0 - 1, w = bx1 - bx0 + 3, h = by1 - by0 + 3;
  const d = new Float32Array(w * h), BIG = 1e9;
  let sx = 0, sy = 0, n = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const ux = x0 + x, my = y0 + y;
    const mx = wraps ? wrapX(ux - shift, S.W) : ux;
    const inside = my >= 0 && my < S.H && (wraps || (mx >= 0 && mx < S.W)) && S.pidx[my * S.W + mx] === i;
    d[y * w + x] = inside ? BIG : 0;
    if (inside) { sx += ux; sy += my; n++; }
  }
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
    const ux = x0 + x, my = y0 + y, c = (ux - cx) ** 2 + (my - cy) ** 2;
    const depth = Math.min(Math.floor(v), 4);
    let sp = 10;
    for (const [ax, ay] of av) sp = Math.min(sp, Math.floor(Math.hypot(ux - ax, my - ay)));
    if (depth > best || (depth === best && (sp > bsp || (sp === bsp && c < bc)))) { best = depth; bsp = sp; bc = c; bx = ux; by = my; }
  }
  return [wraps ? wrapX(bx - shift, S.W) : bx, by];
}

export function misplacedPictures(list) {
  const out = [];
  const spots = new Map(list.map((pc) => [pc.kind + pc.id, [Math.round(pc.x), S.H - Math.round(pc.z)]]));
  for (const pc of list) {
    const li = pIndex(String(pc.locator));
    if (li < 0 || S.bx1[li] < 0) continue;
    const x = Math.round(pc.x), y = S.H - Math.round(pc.z);
    const at = x >= 0 && y >= 0 && x < S.W && y < S.H ? S.pidx[y * S.W + x] : getNone();
    if (at === li) continue;
    if (isNone(at) || S.D.ptype[at] !== 0) continue;
    if (S.D.powner[at] === S.D.powner[li] && S.D.pstate[at] === S.D.pstate[li]) continue;
    spots.delete(pc.kind + pc.id);
    const [nx, ny] = provinceSpot(li, [...spots.values()]);
    spots.set(pc.kind + pc.id, [nx, ny]);
    out.push({ ...pc, li, at: isNone(at) ? -1 : at, nx, nz: S.H - ny });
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
      fix: "In Towns & Hubs -> Map pictures, press 'Check picture places', then 'Move them onto their locator provinces'.",
      button: { label: "Fix it", group: "picture", group_label: "map pictures", item: { fix: "picture", id: m.id, kind: m.kind, x: m.nx, z: m.nz } },
    };
  });
}

export function picHtml() {
  if (!S.PIC_MIS) return "";
  if (!S.PIC_MIS.length) return '<div class="sub">No picture stands on another country\'s or state\'s land.</div>';
  const rows = S.PIC_MIS.slice(0, 40).map((m) => `<div class="issue warning click" tabindex="0" data-prov="${esc(S.D.provinces[m.li])}">` +
    `<b>${esc(S.D.states[S.D.pstate[m.li]] ? S.D.states[S.D.pstate[m.li]].name : m.state)}</b>: the ${esc(picturePlaceText(m))}.</div>`).join("");
  return `<div class="sub">${S.PIC_MIS.length} misplaced hub picture(s) (shown with dashed red tethers on map)${S.PIC_MIS.length > 40 ? " (first 40 shown)" : ""}:</div>${rows}
    <div class="row"><button type="button" id="edPicMove" class="main">Move them onto their locator provinces</button></div>`;
}

export function movePictures() {
  if (!S.PIC_MIS || !S.PIC_MIS.length) return;
  const moves = S.PIC_MIS.map((m) => ({ id: m.id, kind: m.kind, x: m.nx, z: m.nz }));
  editSend("op", { op: { op: "pictures_move", moves } });
}

function picBoxHtml() {
  const legend = Object.entries(HUB_CODES).map(([k, code]) => `<span class="hub-dot ${k}"></span><b>${code}</b> ${esc(HUB_LABELS[k])}`).join(" · ");
  return `<div class="sub">Drag hub pins (<b>C/P/F/M/W</b>) onto their state's land. Misplaced pictures draw dashed red tethers back to their locator province.</div>
    <div class="sub">${legend}</div>
    <div class="row"><button type="button" id="edPicDrag" class="${S.picDrag ? "on" : ""}">${S.picDrag ? "Stop dragging pictures" : "Drag hub pictures &amp; tethers"}</button>
    <button type="button" id="edPicCheck">Check picture places</button></div>
    <div class="row"><button type="button" id="edPics">Fill in generated map pictures</button></div>
    ${tip("The game puts each picture where its file coordinates say, not on the locator province. Dashed red tethers highlight hubs standing on another country's or state's land.", "g-pictures")}
    <div id="edPicOut">${picHtml()}</div>`;
}

function picBoxWire(on) {
  on("edPics", () => editSend("op", { op: { op: "pictures" } }));
  on("edPicDrag", () => { S.picDrag = !S.picDrag; S.picMove = null; if (S.picDrag) S.PICS = null; syncToolStrip(); editPanel(); draw(); });
  on("edPicCheck", async () => {
    $("edPicOut").innerHTML = '<div class="sub">Checking…</div>';
    S.PIC_MIS = misplacedPictures(await loadPictures(true));
    $("edPicOut").innerHTML = picHtml();
    on("edPicMove", movePictures);
    draw();
  });
  on("edPicMove", movePictures);
}

export function setup() {
  registerBox({ id: "pictures", order: 30, inside: "towns", title: "Hub pictures & tethers", html: picBoxHtml, wire: picBoxWire });
  onEvent("edit:applied", () => { S.PICS = null; S.PIC_MIS = null; });
  S.PICS = null;
  S.picDrag = false; S.picMove = null; S.picLoading = false; S.picHover = null;
  S.PIC_MIS = null;

  registerBanner({
    order: 40, active: () => S.picDrag, stop: "Stop dragging",
    onStop: () => { S.picDrag = false; S.picMove = null; syncToolStrip(); editPanel(); draw(); },
    text: () => "Hub & Locator Drag: drag C/P/F/M/W pins inside the highlighted green state. Red dashed tethers show misplaced hubs.",
  });

  if ($("straitsBtn")) $("straitsBtn").onclick = toggleStraits;
  S.hoverAdj = null;

  canvas.addEventListener("mousemove", (ev) => {
    if (!S.picDrag || !S.PICS || S.picMove) return;
    const hit = picAt(ev);
    if (hit !== S.picHover) { S.picHover = hit; draw(); }
  });

  registerTool({
    name: "map pictures", order: 30,
    down(ev) {
      if (!(S.editOn && S.picDrag && !S.editPick && ev.button === 0)) return false;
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
