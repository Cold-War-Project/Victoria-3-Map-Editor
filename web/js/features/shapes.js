import { registerTool } from "../core/tools.js";
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { draw, toMap } from "../map/view.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { registerBanner, registerPick, startPick, updateBanner } from "../edit/picks.js";
import { isNone, pIndex } from "../core/mapdata.js";
import { unwrapDeltaX, wrapX } from "../map/wrap.js";
import { ctx, view } from "../core/canvas.js";
import { syncToolStrip } from "../app/keymap.js";
// ---------- province shapes: visual Straight Knife (Half A/B preview), 1x1–20px Pixel/Border brush, merge ----------

export function brushSizeLabel(r) {
  const n = Number(r);
  if (!Number.isFinite(n) || n <= 0) return "1×1 px";
  if (n === 1) return "3×3 (+)";
  const d = n * 2 + 1;
  return `${d}×${d} (r=${n})`;
}

export function provLabel(id) {
  const i = pIndex(id);
  if (i < 0) return id;
  const st = S.D.pstate[i], ow = S.D.powner[i];
  return `${id} (${st >= 0 ? S.D.states[st].name : "no state"}${ow >= 0 ? ", " + S.D.countries[ow].name : ""})`;
}

export function lineCrossing(a, b) {
  const dx = unwrapDeltaX(a[0], b[0], S.W), dy = b[1] - a[1];
  const seen = new Set(), n = Math.ceil(Math.hypot(dx, dy) * 2) + 1;
  for (let k = 0; k <= n; k++) {
    const x = wrapX(Math.round(a[0] + dx * k / n), S.W), y = Math.round(a[1] + dy * k / n);
    if (y < 0 || y >= S.H) continue;
    const i = S.pidx[y * S.W + x];
    if (!isNone(i) && S.D.ptype[i] === 0) seen.add(S.D.provinces[i]);
  }
  return [...seen];
}

// Compute Half A (side > 0) vs Half B (side <= 0) pixel counts, centroids, and directional labels
// matching backend split_line semantics so clicking a shaded half picks the exact new_side.
export function computeLineHalves(a, b, provIds) {
  if (!a || !b || !provIds || !provIds.length) return null;
  const ax = a[0], ay = a[1];
  const dx = unwrapDeltaX(ax, b[0], S.W), dy = b[1] - ay;
  if (Math.abs(dx) < 1e-6 && Math.abs(dy) < 1e-6) return null;

  let countA = 0, sumAx = 0, sumAy = 0;
  let countB = 0, sumBx = 0, sumBy = 0;
  const stripsA = [], stripsB = [];

  for (const id of provIds) {
    const i = pIndex(id);
    if (i < 0 || S.bx1[i] < 0) continue;
    const y0 = S.by0[i], y1 = S.by1[i];
    const sp = S.bWrap && S.bWrap[i] && S.bWrapSpans ? S.bWrapSpans.get(i) : null;
    const spans = sp ? [[0, sp.lx1], [sp.rx0, S.W - 1]] : [[S.bx0[i], S.bx1[i]]];
    for (const [x0, x1] of spans) {
      for (let y = y0; y <= y1; y++) {
        const row = y * S.W;
        let runSide = 0, runStart = -1;
        for (let x = x0; x <= x1 + 1; x++) {
          let side = 0;
          if (x <= x1 && S.pidx[row + x] === i) {
            const ux = ax + unwrapDeltaX(ax, x, S.W);
            const cross = dx * (y - ay) - dy * (ux - ax);
            side = cross > 0 ? 1 : -1;
            if (side === 1) { countA++; sumAx += ux; sumAy += y; }
            else { countB++; sumBx += ux; sumBy += y; }
          }
          if (side !== runSide) {
            if (runSide === 1) stripsA.push([runStart, y, x - runStart]);
            else if (runSide === -1) stripsB.push([runStart, y, x - runStart]);
            runSide = side;
            runStart = x;
          }
        }
      }
    }
  }
  if (!countA && !countB) return null;
  const cxA = countA ? sumAx / countA : ax, cyA = countA ? sumAy / countA : ay;
  const cxB = countB ? sumBx / countB : ax, cyB = countB ? sumBy / countB : ay;

  // Map Half A and Half B to exact split_line side keywords ("north"/"south"/"east"/"west")
  const horizontal = Math.abs(dx) >= Math.abs(dy);
  let sideAKey, sideBKey;
  if (horizontal) {
    sideAKey = cyA < cyB ? "north" : "south";
    sideBKey = sideAKey === "north" ? "south" : "north";
  } else {
    sideAKey = cxA < cxB ? "west" : "east";
    sideBKey = sideAKey === "west" ? "east" : "west";
  }
  return { countA, countB, cxA, cyA, cxB, cyB, sideAKey, sideBKey, stripsA, stripsB };
}

export function drawStraightKnifeOverlay() {
  if (!S.lineA) return;
  const b = S.lineB || S.lineHover;
  const s = view.scale;

  // 1. Two-tone shaded Half A (blue) vs Half B (amber) preview
  const h = S.lineHalves;
  if (h && S.lineB) {
    const pickA = (S.lineSide === h.sideAKey) || (S.lineSide === "smaller" && h.countA <= h.countB);
    const pickB = (S.lineSide === h.sideBKey) || (S.lineSide === "smaller" && h.countB < h.countA);
    ctx.fillStyle = pickA ? "rgba(37, 99, 235, 0.50)" : "rgba(37, 99, 235, 0.22)";
    ctx.beginPath();
    for (const [x, y, w] of h.stripsA) ctx.rect(x, y, w, 1);
    ctx.fill();
    ctx.fillStyle = pickB ? "rgba(245, 158, 11, 0.50)" : "rgba(245, 158, 11, 0.22)";
    ctx.beginPath();
    for (const [x, y, w] of h.stripsB) ctx.rect(x, y, w, 1);
    ctx.fill();

    // Floating pixel count labels on Half A and Half B
    ctx.save();
    ctx.font = `bold ${11 / s}px sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const drawBadge = (cx, cy, label, selected) => {
      ctx.lineWidth = 3 / s;
      ctx.strokeStyle = "#0b1220";
      ctx.strokeText(label, cx, cy);
      ctx.fillStyle = selected ? "#ffffff" : "#e2e8f0";
      ctx.fillText(label, cx, cy);
    };
    if (h.countA) drawBadge(h.cxA, h.cyA, `Half A (${h.sideAKey}): ${h.countA} px${pickA ? " ★" : ""}`, pickA);
    if (h.countB) drawBadge(h.cxB, h.cyB, `Half B (${h.sideBKey}): ${h.countB} px${pickB ? " ★" : ""}`, pickB);
    ctx.restore();
  }

  // 2. Clipped dashed line extension + solid segment between A and B
  ctx.fillStyle = "#ffd24a";
  ctx.beginPath(); ctx.arc(S.lineA[0] + 0.5, S.lineA[1] + 0.5, 4 / s, 0, Math.PI * 2); ctx.fill();
  if (b) {
    const dx = unwrapDeltaX(S.lineA[0], b[0], S.W), dy = b[1] - S.lineA[1];
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len;
    const ext = Math.min(Math.max(48, len * 1.5), 420);
    const ex0 = S.lineA[0] + 0.5 - ux * ext;
    const ey0 = Math.max(0, Math.min(S.H, S.lineA[1] + 0.5 - uy * ext));
    const ex1 = S.lineA[0] + dx + 0.5 + ux * ext;
    const ey1 = Math.max(0, Math.min(S.H, b[1] + 0.5 + uy * ext));
    ctx.save();
    ctx.setLineDash([6 / s, 5 / s]);
    ctx.strokeStyle = "rgba(255, 210, 74, 0.55)";
    ctx.lineWidth = 1.5 / s;
    ctx.beginPath();
    ctx.moveTo(ex0, ey0);
    ctx.lineTo(ex1, ey1);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.strokeStyle = "#ffd24a";
    ctx.lineWidth = 2.5 / s;
    ctx.beginPath();
    ctx.moveTo(S.lineA[0] + 0.5, S.lineA[1] + 0.5);
    ctx.lineTo(S.lineA[0] + dx + 0.5, b[1] + 0.5);
    ctx.stroke();
    ctx.restore();
  }
}

function cutHtml() {
  let h = "";
  if (!S.lineA) h += `<div class="row"><button type="button" id="edLine" class="primary">Start Straight Knife (C)</button></div><div class="sub">Click two points on the map across the province(s) to slice. A shaded Half A / Half B preview shows pixel counts before cutting.</div>`;
  else if (!S.lineB) h += `<div class="sub">Now click the second point on the map.</div><div class="row"><button type="button" id="edLineClear">Cancel</button></div>`;
  else {
    const lh = S.lineHalves;
    h += `<div class="sub">From (${S.lineA[0]}, ${S.lineA[1]}) to (${S.lineB[0]}, ${S.lineB[1]}) · crosses ${S.lineProvs.length} land province(s).</div>`;
    if (lh) {
      h += `<div class="note-box" id="edKnifePreview">
        <b>Half A (${esc(lh.sideAKey)}):</b> ${fmt(lh.countA)} px · <b>Half B (${esc(lh.sideBKey)}):</b> ${fmt(lh.countB)} px
        <div class="sub">Click either shaded half directly on the map to choose which becomes the new province.</div>
      </div>`;
    }
    h += S.lineProvs.length ? `<div class="sub">${S.lineProvs.map((id) => esc(provLabel(id))).join("<br>")}</div>` : "";
    h += `<div class="rt-row">The new province is <select aria-label="The new province is" class="keep-order" id="edLineSide">${[["smaller", "the smaller part"], ["north", "the part to the north"], ["south", "the part to the south"], ["west", "the part to the west"], ["east", "the part to the east"]].map(([v, l]) => `<option value="${v}"${v === S.lineSide ? " selected" : ""}>${l}</option>`).join("")}</select></div>`;
    h += `<div class="row"><button type="button" id="edCut" class="main"${S.lineProvs.length ? "" : " disabled"}>Cut</button><button type="button" id="edLineClear">Cancel</button></div>`;
  }
  return h + `<div class="sub">New provinces start in the same state, with the same owner and terrain; hub locators automatically follow pictures.</div>`;
}

function paintHtml() {
  return `<div class="rt-row"><label><input type="radio" name="edPaintMode" value="new"${S.paintMode === "new" ? " checked" : ""}> Paint a new province inside</label></div>
    <div class="rt-row"><label><input type="radio" name="edPaintMode" value="grow"${S.paintMode === "grow" ? " checked" : ""}> Move a border (border brush: takes land from one neighbour)</label></div>
    <div class="rt-row"><span class="sub">Province</span><b class="grow imp-fname" title="${esc(S.paintProv ? provLabel(S.paintProv) : "")}">${S.paintProv ? esc(provLabel(S.paintProv)) : "none picked"}</b><button type="button" id="edPaintPick" class="small">Pick on map</button></div>
    <div class="rt-row">Brush size <input aria-label="Brush size" type="range" id="edBrush" min="0" max="20" step="1" value="${S.brush}" class="grow"><span id="edBrushV" class="slider-val">${brushSizeLabel(S.brush)}</span></div>
    <div class="row"><button type="button" id="edPaint" class="${S.provTool === "paint" ? "main on" : "main"}"${S.paintProv || S.provTool === "paint" ? "" : " disabled"}>${S.provTool === "paint" ? "Stop painting" : "Start painting"}</button></div>
    <div class="sub">${S.provTool === "paint" ? "Painting: hold left mouse and drag. Space+Drag or Middle-Drag pans. Minimum size is 1×1 px (up to 20 px radius)." : (S.paintMode === "new" ? "A new province is painted strictly inside the picked province." : "Each stroke takes land from one neighbour without creating or deleting provinces.")}</div>`;
}

function mergeProvHtml() {
  if (!S.editSel.size) return "";
  return `<div class="rt-row">Merge the ${S.editSel.size} selected into <b class="grow">${S.mergeInto ? esc(provLabel(S.mergeInto)) : "none picked"}</b><button type="button" id="edMergePick">Pick on map</button></div>
    <div class="row"><button type="button" id="edMergeP" class="main"${S.mergeInto ? "" : " disabled"}>Merge</button></div>
    <div class="sub">Their land joins the picked province, and they are removed from every file.</div>`;
}

export function provToolsWire(on) {
  on("edLine", () => {
    S.lineA = S.lineB = S.lineHover = S.lineHalves = null;
    S.lineProvs = [];
    startPick("lineA", "Click the Straight Knife's first point on the map.", "edLine");
    syncToolStrip();
  });
  on("edLineClear", () => {
    S.lineA = S.lineB = S.lineHover = S.lineHalves = null;
    S.lineProvs = [];
    S.editPick = null;
    syncToolStrip();
    editPanel();
    draw();
  });
  const side = $("edLineSide");
  if (side) side.onchange = () => { S.lineSide = side.value; draw(); };
  on("edCut", () => { confirmKnifeCut(); });
  for (const r of document.querySelectorAll("input[name=edPaintMode]")) r.onchange = () => { S.paintMode = r.value; editPanel(); };
  const b = $("edBrush");
  if (b) b.oninput = () => {
    const raw = parseInt(b.value, 10);
    S.brush = Number.isFinite(raw) ? Math.max(0, Math.min(20, raw)) : 2;
    $("edBrushV").textContent = brushSizeLabel(S.brush);
    updateBanner();
    draw();
  };
  on("edPaintPick", () => { S.paintAutoArm = false; startPick("paintprov", "Click the province to paint " + (S.paintMode === "new" ? "inside" : "with") + ".", "edPaintPick"); });
  on("edPaint", () => {
    S.provTool = S.provTool === "paint" ? null : "paint";
    if (S.provTool) { S.selTool = null; S.brushMode = null; }
    $("mapwrap").classList.toggle("painting", S.provTool === "paint");
    syncToolStrip();
    editPanel();
    draw();
  });
  on("edMergePick", () => startPick("mergeinto", "Click the province the selected ones should join.", "edMergePick"));
  on("edMergeP", () => {
    const from = [...S.editSel].map((i) => S.D.provinces[i]).filter((id) => id !== S.mergeInto);
    if (!from.length) { S.editMsg = "Select other provinces than the one they merge into."; return editPanel(); }
    editSend("op", { op: { op: "merge_provinces", from, into: S.mergeInto } }).then((j) => { if (j) S.mergeInto = null; editPanel(); });
  });
}

export function provToolsClick(h) {
  const id = S.D.provinces[h.i];
  if (S.editPick === "lineA") {
    S.lineA = [h.x, h.y];
    startPick("lineB", "Now click the Straight Knife's second point.");
    editPanel();
    return true;
  }
  if (S.editPick === "lineB") {
    S.lineB = [h.x, h.y];
    S.editPick = null;
    S.lineHover = null;
    S.lineProvs = lineCrossing(S.lineA, S.lineB);
    S.lineHalves = computeLineHalves(S.lineA, S.lineB, S.lineProvs);
    syncToolStrip();
    editPanel();
    draw();
    return true;
  }
  if (S.editPick === "paintprov") {
    S.editPick = null;
    S.paintProv = id;
    if (S.paintAutoArm) {
      S.paintAutoArm = false;
      S.provTool = "paint";
      S.selTool = null;
      S.brushMode = null;
      if ($("mapwrap")) $("mapwrap").classList.add("painting");
      syncToolStrip();
    }
    editPanel();
    draw();
    return true;
  }
  if (S.editPick === "mergeinto") { S.editPick = null; S.mergeInto = id; editPanel(); return true; }
  return false;
}

export function sendPaint(points) {
  if (!points || points.length < 1) return;
  if (!S.paintProv) {
    S.editMsg = "Pick a province to paint inside or with first (click 'Pick on map').";
    editPanel();
    return;
  }
  const radius = S.brush <= 0 ? 0.5 : Math.min(20, S.brush);
  const op = S.paintMode === "new"
    ? { op: "paint", target: "new", inside: S.paintProv, points, radius }
    : { op: "paint", target: S.paintProv, points, radius, border: true };
  editSend("op", { op }).then(() => draw());
}

export function confirmKnifeCut() {
  if (S.inFlight || !(S.editOn && S.lineA && S.lineB && S.lineProvs && S.lineProvs.length)) return false;
  editSend("op", { op: { op: "split_line", provinces: S.lineProvs, a: S.lineA, b: S.lineB, new_side: S.lineSide } }).then((j) => {
    if (j) { S.lineA = S.lineB = S.lineHalves = null; S.lineProvs = []; syncToolStrip(); editPanel(); draw(); }
  });
  return true;
}

export function setup() {
  registerBox({ id: "cut", tab: "provinces", order: 10, title: "Straight Knife (Cut with a line)", help: "Cut provinces in two along a straight line with live Half A/B preview.", guide: "g-provincespage", open: true, html: cutHtml, wire: provToolsWire });
  registerBox({ id: "paint", tab: "provinces", order: 20, title: "Paint and border brush", help: "Paint a new province inside one, or move a border (1×1 px to 20 px radius).", guide: "g-provincespage", open: true, html: paintHtml, wire: provToolsWire });
  registerBox({ id: "merge-provinces", tab: "provinces", order: 30, title: "Merge provinces", help: "Join the selected provinces into one you pick.", guide: "g-provincespage", empty: "Select the provinces to merge away first (click them), then pick the one they join.", html: mergeProvHtml, wire: provToolsWire });

  const forgetLine = () => { S.lineA = S.lineB = S.lineHover = S.lineHalves = null; S.lineProvs = []; syncToolStrip(); draw(); };
  registerPick(["lineA", "lineB"], provToolsClick, { offMap: true, cancel: forgetLine });
  registerPick("paintprov", provToolsClick, { cancel: () => { S.paintAutoArm = false; } });
  registerPick("mergeinto", provToolsClick);

  onEvent("tool:knife", () => {
    S.lineA = S.lineB = S.lineHover = S.lineHalves = null;
    S.lineProvs = [];
    startPick("lineA", "Click the Straight Knife's first point on the map.");
  });

  S.lineA = null; S.lineB = null; S.lineHover = null; S.lineProvs = []; S.lineHalves = null; S.lineSide = "smaller";
  S.provTool = null; S.paintStroke = null; S.brush = 2; S.paintMode = "new"; S.paintProv = null; S.mergeInto = null;

  registerBanner({
    order: 28,
    active: () => !!(S.lineA && S.lineB && !S.editPick),
    action: "Cut (Enter)",
    onAction: () => { confirmKnifeCut(); },
    stop: "Cancel",
    onStop: () => { forgetLine(); editPanel(); },
    text: () => `Straight Knife ready across ${S.lineProvs.length} province(s): click a shaded half to switch sides, then Cut (Enter).`,
  });

  registerBanner({
    order: 30, active: () => S.provTool === "paint", stop: "Stop painting",
    onStop: () => { S.provTool = null; S.paintStroke = null; $("mapwrap").classList.remove("painting"); syncToolStrip(); editPanel(); },
    text: () => `${S.paintMode === "new" ? "Paint new province in" : "Border brush:"} ${esc(S.paintProv || "")} (${brushSizeLabel(S.brush)}) · drag to paint · Space+Drag pans`,
  });

  // Direct click on Half A or Half B shaded preview chooses which half becomes the new province
  registerTool({
    name: "straight knife half pick",
    order: 35,
    down(ev) {
      if (!(S.editOn && S.lineA && S.lineB && S.lineHalves && S.lineProvs.length && ev.button === 0 && !S.editPick)) return false;
      const m = toMap(ev);
      if (!m.ok) return false;
      const i = S.pidx[m.y * S.W + m.x];
      if (isNone(i) || !S.lineProvs.includes(S.D.provinces[i])) return false;
      const dx = unwrapDeltaX(S.lineA[0], S.lineB[0], S.W), dy = S.lineB[1] - S.lineA[1];
      const ux = S.lineA[0] + unwrapDeltaX(S.lineA[0], m.x, S.W);
      const cross = dx * (m.y - S.lineA[1]) - dy * (ux - S.lineA[0]);
      S.lineSide = cross > 0 ? S.lineHalves.sideAKey : S.lineHalves.sideBKey;
      editPanel();
      draw();
      return true;
    },
  });

  registerTool({
    name: "province brush", order: 50,
    down(ev) {
      if (!(S.editOn && S.provTool === "paint" && !S.editPick && ev.button === 0)) return false;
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
