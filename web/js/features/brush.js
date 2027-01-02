// State Brush & Country Owner Brush + Eyedropper (I / Alt+Click) + Cursor Hover Rings.
// Paints zero-latency client preview mask on the full-screen map and commits ONE atomic batched
// move/give op on mouseup with { coalesce: true } so consecutive strokes merge into 1 undo entry.
import { registerTool } from "../core/tools.js";
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { draw, provAt, toMap } from "../map/view.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { registerBanner, registerPick, startPick } from "../edit/picks.js";
import { countryFromText, countryLabel, pickerHtml, stateFromText, stateLabel } from "../edit/picker.js";
import { giveOp, moveOp } from "./border-ops.js";
import { isNone } from "../core/mapdata.js";
import { ctx, view } from "../core/canvas.js";
import { wrapX } from "../map/wrap.js";
import { buildMaskGeometry } from "../map/selection.js";
import { syncToolStrip } from "../app/keymap.js";

let _brushGeomKey = "";
let _brushGeom = null;

function sampleCircle(cx, cy, radius, lockStateIdx, outSet) {
  const r2 = radius * radius;
  const y0 = Math.max(0, Math.floor(cy - radius));
  const y1 = Math.min(S.H - 1, Math.ceil(cy + radius));
  const x0 = Math.floor(cx - radius);
  const x1 = Math.ceil(cx + radius);
  for (let y = y0; y <= y1; y++) {
    const dy = y - cy;
    const row = y * S.W;
    for (let x = x0; x <= x1; x++) {
      const dx = x - cx;
      if (dx * dx + dy * dy > r2) continue;
      const i = S.pidx[row + wrapX(x, S.W)];
      if (isNone(i) || S.D.ptype[i] !== 0) continue;
      if (lockStateIdx !== null && lockStateIdx >= 0 && S.D.pstate[i] !== lockStateIdx) continue;
      outSet.add(i);
    }
  }
}

function emptyStateWarning(provSet, targetStateKey) {
  if (!provSet || !provSet.size || S.brushMode !== "state") return "";
  const counts = new Map();
  for (const i of provSet) {
    const st = S.D.pstate[i];
    if (st < 0 || S.D.states[st].key === targetStateKey) continue;
    counts.set(st, (counts.get(st) || 0) + 1);
  }
  const emptied = [];
  for (const [st, taken] of counts) {
    if (taken >= (S.D.states[st].provinces || 0)) emptied.push(S.D.states[st].name);
  }
  return emptied.length ? `Warning: this stroke would empty ${emptied.join(", ")} (hub locators may need review).` : "";
}

function sampleEyedropper(h, modeOverride) {
  if (!h || !h.ok || h.i < 0 || S.D.ptype[h.i] !== 0) return false;
  const st = S.D.pstate[h.i], ow = S.D.powner[h.i];
  const mode = modeOverride || S.brushMode || S.eyedropperPrevMode || "state";
  if (mode === "owner") {
    if (ow >= 0) S.brushCountry = countryLabel(S.D.countries[ow]);
  } else {
    if (st >= 0 && !S.D.states[st].sea) S.brushState = stateLabel(S.D.states[st]);
    if (ow >= 0 && !S.brushCountry) S.brushCountry = countryLabel(S.D.countries[ow]);
  }
  return true;
}

export function armOwnerBrushForCountry(tag) {
  const c = S.D && S.D.countries.find((x) => x.tag === tag);
  if (c) S.brushCountry = countryLabel(c);
  S.brushMode = "owner";
  S.selTool = null;
  S.provTool = null;
  const wrap = $("mapwrap");
  if (wrap) wrap.classList.add("painting");
  syncToolStrip();
  editPanel();
  draw();
}

function brushHtml() {
  const mode = S.brushMode || "off";
  const warn = S.brushWarning ? `<div class="note-box warn">${esc(S.brushWarning)}</div>` : "";
  let h = `<div class="edbox">
    <div class="seg-group" role="group" aria-label="Map brush mode">
      <button type="button" id="edMapBrushState" class="small${mode === "state" ? " primary" : ""}">State Brush (B)</button>
      <button type="button" id="edMapBrushOwner" class="small${mode === "owner" ? " primary" : ""}">Owner Brush</button>
      ${mode !== "off" ? `<button type="button" id="edMapBrushOff" class="small">Stop</button>` : ""}
    </div>`;
  if (mode === "owner") {
    h += pickerHtml({ id: "edBrushCountry", kind: "country", label: "Paint country owner", value: S.brushCountry || "", what: "to paint onto provinces" });
    h += `<label class="lay-chk"><input type="checkbox" id="edBrushLockState"${S.brushLockState ? " checked" : ""}> Lock existing state borders (paint inside one state only)</label>`;
  } else {
    h += pickerHtml({ id: "edBrushState", kind: "state", label: "Paint target state", value: S.brushState || "", what: "to move painted provinces into" });
  }
  h += `<div class="rt-row">
      <label for="edMapBrushRad">Radius</label>
      <input type="range" id="edMapBrushRad" aria-label="Brush radius" min="1" max="60" value="${S.mapBrushRadius}" class="grow">
      <span id="edMapBrushRadV" class="slider-val">${S.mapBrushRadius} px</span>
    </div>
    <div class="rt-row">
      <label for="edBrushPolicy">Pops &amp; buildings</label>
      <select id="edBrushPolicy" aria-label="Pops and buildings policy" class="keep-order grow">
        <option value="share"${S.brushPolicy === "share" ? " selected" : ""}>Proportional (by province share)</option>
        <option value="stay"${S.brushPolicy === "stay" ? " selected" : ""}>Stay in original state/owner</option>
      </select>
    </div>
    <div class="row">
      <button type="button" id="edBrushEye" class="small">Eyedropper (I)</button>
      <span class="sub">Consecutive strokes merge into one undo step. Hold <b>Alt+Click</b> to sample.</span>
    </div>
    ${warn}
  </div>`;
  return h;
}

function brushWire(on) {
  const toggleMode = (m) => {
    S.brushMode = S.brushMode === m ? null : m;
    if (S.brushMode) { S.selTool = null; S.provTool = null; }
    const wrap = $("mapwrap");
    if (wrap) wrap.classList.toggle("painting", !!S.brushMode);
    syncToolStrip();
    editPanel();
    draw();
  };
  on("edMapBrushState", () => toggleMode("state"));
  on("edMapBrushOwner", () => toggleMode("owner"));
  on("edMapBrushOff", () => toggleMode(null));
  const stInp = $("edBrushState");
  if (stInp) stInp.oninput = () => { S.brushState = stInp.value; };
  const coInp = $("edBrushCountry");
  if (coInp) coInp.oninput = () => { S.brushCountry = coInp.value; };
  const lock = $("edBrushLockState");
  if (lock) lock.onchange = () => { S.brushLockState = !!lock.checked; };
  const rad = $("edMapBrushRad");
  if (rad) rad.oninput = () => {
    S.mapBrushRadius = Math.max(1, Math.min(60, +rad.value || 12));
    if ($("edMapBrushRadV")) $("edMapBrushRadV").textContent = `${S.mapBrushRadius} px`;
    draw();
  };
  const pol = $("edBrushPolicy");
  if (pol) pol.onchange = () => { S.brushPolicy = pol.value; };
  on("edBrushEye", () => {
    S.eyedropperPrevMode = S.brushMode || "state";
    startPick("eyedropper", "Click any land province to sample its State or Country for the Brush.", "edBrushEye");
  });
}

async function commitBrushStroke(provIndices, snap = null) {
  if (!provIndices || !provIndices.size) return;
  const spec = snap || {
    mode: S.brushMode,
    brushState: S.brushState,
    brushCountry: S.brushCountry,
    brushPolicy: S.brushPolicy,
  };
  if (S.inFlight) {
    S.pendingBrushQueue = S.pendingBrushQueue || [];
    const last = S.pendingBrushQueue[S.pendingBrushQueue.length - 1];
    if (
      last &&
      last.mode === spec.mode &&
      last.brushState === spec.brushState &&
      last.brushCountry === spec.brushCountry &&
      last.brushPolicy === spec.brushPolicy
    ) {
      for (const i of provIndices) last.provIndices.add(i);
    } else {
      S.pendingBrushQueue.push({ ...spec, provIndices: new Set(provIndices) });
    }
    return;
  }
  const idxArr = [...provIndices];
  if (spec.mode === "state") {
    const st = stateFromText(spec.brushState);
    if (!st || st.sea) {
      S.editMsg = "Pick a target land state for the State Brush first (or Alt+Click a province to sample one).";
      editPanel();
      return;
    }
    const filtered = [];
    for (const pi of idxArr) {
      const curSt = S.D.pstate[pi];
      if (curSt < 0 || S.D.states[curSt].key !== st.key) filtered.push(S.D.provinces[pi]);
    }
    if (filtered.length) {
      S.brushWarning = emptyStateWarning(provIndices, st.key);
      const op = moveOp({ provinces: filtered, to: st.key, pops: spec.brushPolicy });
      await editSend("op", { op, coalesce: true });
    }
  } else if (spec.mode === "owner") {
    const c = countryFromText(spec.brushCountry);
    if (!c) {
      S.editMsg = "Pick a target country for the Owner Brush first (or Alt+Click a province to sample one).";
      editPanel();
      return;
    }
    const filtered = [];
    for (const pi of idxArr) {
      const curOw = S.D.powner[pi];
      if (curOw < 0 || S.D.countries[curOw].tag !== c.tag) filtered.push(S.D.provinces[pi]);
    }
    if (filtered.length) {
      const op = giveOp({ provinces: filtered, country: c.tag, pops: spec.brushPolicy });
      await editSend("op", { op, coalesce: true });
    }
  }
  if (S.pendingBrushQueue && S.pendingBrushQueue.length) {
    const next = S.pendingBrushQueue.shift();
    await commitBrushStroke(next.provIndices, next);
  }
}

export function drawBrushOverlay() {
  // 1. Live client preview mask during State / Owner brush drag
  if (S.brushPreview && S.brushPreview.size) {
    const fill = S.brushMode === "owner" ? "rgba(245, 158, 11, 0.36)" : "rgba(37, 99, 235, 0.36)";
    const stroke = S.brushMode === "owner" ? "#f59e0b" : "#3b82f6";
    ctx.fillStyle = fill;
    ctx.strokeStyle = stroke;
    ctx.lineWidth = 1.5 / view.scale;
    const gKey = `${S.brushPreview.size}:${[...S.brushPreview].slice(0, 6).join(",")}`;
    if (gKey !== _brushGeomKey) {
      const mask = new Uint8Array(S.D.provinces.length + 1);
      for (const i of S.brushPreview) mask[i] = 1;
      _brushGeom = buildMaskGeometry(mask);
      _brushGeomKey = gKey;
    }
    if (_brushGeom) {
      ctx.beginPath();
      for (let j = 0; j < _brushGeom.fills.length; j += 3) {
        ctx.rect(_brushGeom.fills[j], _brushGeom.fills[j + 1], _brushGeom.fills[j + 2], 1);
      }
      ctx.fill();
      ctx.beginPath();
      for (let j = 0; j < _brushGeom.segs.length; j += 4) {
        ctx.moveTo(_brushGeom.segs[j], _brushGeom.segs[j + 1]);
        ctx.lineTo(_brushGeom.segs[j + 2], _brushGeom.segs[j + 3]);
      }
      ctx.stroke();
    }
  }

  // 2. Scale-accurate hover cursor for all active brushes
  if (!S.mouseMap) return;
  const [mx, my] = S.mouseMap;
  let radius = 0;
  let isSinglePixel = false;
  let color = "#3b82f6";
  let showPixelGrid = false;
  if (S.brushMode === "state" || S.brushMode === "owner") {
    radius = S.mapBrushRadius || 12;
    color = S.brushMode === "owner" ? "#f59e0b" : "#3b82f6";
  } else if (S.selTool === "tbrush") {
    radius = S.tBrush || 6;
    color = "#22c55e";
  } else if (S.provTool === "paint") {
    radius = S.brush ?? 2;
    color = "#f59e0b";
    isSinglePixel = radius <= 0.5;
    showPixelGrid = view.scale >= 4;
  }
  if (!radius && !isSinglePixel) return;

  ctx.save();
  if (isSinglePixel) {
    // High-contrast 1x1 single-pixel outline (#0b1220 outer + #ffffff inner) plus 4-tick crosshair when zoomed out
    ctx.strokeStyle = "#0b1220";
    ctx.lineWidth = 2.8 / view.scale;
    ctx.strokeRect(mx, my, 1, 1);
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.35 / view.scale;
    ctx.strokeRect(mx, my, 1, 1);
    if (view.scale < 4) {
      const cx = mx + 0.5, cy = my + 0.5;
      const t0 = 3 / view.scale, t1 = 8 / view.scale;
      ctx.beginPath();
      ctx.moveTo(cx - t1, cy); ctx.lineTo(cx - t0, cy);
      ctx.moveTo(cx + t0, cy); ctx.lineTo(cx + t1, cy);
      ctx.moveTo(cx, cy - t1); ctx.lineTo(cx, cy - t0);
      ctx.moveTo(cx, cy + t0); ctx.lineTo(cx, cy + t1);
      ctx.strokeStyle = "#0b1220";
      ctx.lineWidth = 2.8 / view.scale;
      ctx.stroke();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.3 / view.scale;
      ctx.stroke();
    }
    ctx.restore();
    return;
  }

  ctx.strokeStyle = "#0b1220";
  ctx.lineWidth = 3 / view.scale;
  ctx.beginPath();
  ctx.arc(mx + 0.5, my + 0.5, radius, 0, Math.PI * 2);
  ctx.stroke();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5 / view.scale;
  ctx.stroke();

  // At >= 4x zoom on Pixel/Border brush, show crisp pixel-grid footprint cells inside the circle
  if (showPixelGrid && radius <= 20) {
    ctx.strokeStyle = "rgba(255, 255, 255, 0.55)";
    ctx.lineWidth = 0.75 / view.scale;
    const r2 = radius * radius;
    const rInt = Math.ceil(radius);
    ctx.beginPath();
    for (let dy = -rInt; dy <= rInt; dy++) {
      for (let dx = -rInt; dx <= rInt; dx++) {
        if (dx * dx + dy * dy <= r2) {
          ctx.rect(mx + dx, my + dy, 1, 1);
        }
      }
    }
    ctx.stroke();
  }
  ctx.restore();
}

export function setup() {
  S.brushMode = null;
  S.brushState = "";
  S.brushCountry = "";
  S.brushPolicy = "share";
  S.brushLockState = false;
  S.mapBrushRadius = 12;
  S.brushStroke = null;
  S.brushPreview = null;
  S.brushWarning = "";

  registerBox({
    id: "map-brush",
    tab: "borders",
    order: 10,
    title: "State & Owner Brush",
    help: "Paint state borders or country ownership directly on the map. Consecutive strokes merge into one undo step.",
    guide: "g-borders",
    open: true,
    html: brushHtml,
    wire: brushWire,
  });

  registerPick("eyedropper", (h) => {
    const prevMode = S.eyedropperPrevMode || S.brushMode || "state";
    sampleEyedropper(h, prevMode);
    S.editPick = null;
    S.brushMode = prevMode;
    S.eyedropperPrevMode = null;
    const wrap = $("mapwrap");
    if (wrap) wrap.classList.add("painting");
    syncToolStrip();
    editPanel();
    draw();
    return true;
  });

  onEvent("tool:eyedropper", () => {
    startPick("eyedropper", "Click any land province to sample its State or Owner for the Brush.");
  });

  registerBanner({
    order: 25,
    active: () => !!S.brushMode,
    stop: "Stop brush",
    onStop: () => {
      S.brushMode = null;
      S.brushStroke = null;
      S.brushPreview = null;
      const wrap = $("mapwrap");
      if (wrap) wrap.classList.remove("painting");
      syncToolStrip();
      editPanel();
      draw();
    },
    text: () =>
      S.brushMode === "owner"
        ? `Owner Brush (${S.mapBrushRadius} px): drag to paint ${esc(S.brushCountry || "picked country")}${S.brushLockState ? " (state borders locked)" : ""}. Alt+Click samples.`
        : `State Brush (${S.mapBrushRadius} px): drag to move provinces into ${esc(S.brushState || "picked state")}. Alt+Click samples.`,
  });

  registerTool({
    name: "state and owner brush",
    order: 45,
    down(ev) {
      if (!(S.editOn && S.brushMode && !S.editPick && ev.button === 0)) return false;
      const h = provAt(ev);
      if (!h.ok) return false;
      // Alt+Click acts as instant Eyedropper during Brush
      if (ev.altKey) {
        if (sampleEyedropper(h)) { editPanel(); draw(); }
        return true;
      }
      const lockIdx = S.brushMode === "owner" && S.brushLockState && h.i >= 0 ? S.D.pstate[h.i] : null;
      S.brushStroke = { lockIdx };
      S.brushPreview = new Set();
      sampleCircle(h.x, h.y, S.mapBrushRadius || 12, lockIdx, S.brushPreview);
      draw();
      return true;
    },
    move(ev) {
      if (!S.brushStroke) return false;
      const m = toMap(ev);
      if (m.ok) {
        sampleCircle(m.x, m.y, S.mapBrushRadius || 12, S.brushStroke.lockIdx, S.brushPreview);
        if (S.brushMode === "state") {
          const st = stateFromText(S.brushState);
          const warn = st ? emptyStateWarning(S.brushPreview, st.key) : "";
          if (warn !== S.brushWarning) S.brushWarning = warn;
        }
        draw();
      }
      return true;
    },
    up() {
      if (!S.brushStroke) return false;
      const picked = S.brushPreview;
      S.brushStroke = null;
      S.brushPreview = null;
      draw();
      commitBrushStroke(picked);
      return true;
    },
  });
}
