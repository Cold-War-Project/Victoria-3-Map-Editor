import { S } from "../core/store.js";
import { ctx, view } from "../core/canvas.js";
import { getNone, provBoxes } from "../core/mapdata.js";
import { draw } from "./view.js";

// ---------- Layer 3: 512x512 tiled crisp screen-space borders with 0.2x-16x LOD ----------

export const TILE_SIZE = 512;

let worker = null;
let workerFailed = false;
let projectGen = 0;
let seqCounter = 0;
let tileCols = 0;
let tileRows = 0;
let tiles = new Map(); // key -> { tx, ty, tw, th, prov, state, owner }
let tileSeq = new Map(); // key -> latest dispatched sequence number for this tile
let pendingKeys = new Set();
let lowZoomCanvas = null;
let lowZoomScale = 1;
let drawScheduled = false;
let readyResolvers = [];

function tileKey(tx, ty) {
  return (ty << 12) | tx;
}

function ensureWorker() {
  if (worker || workerFailed) return worker;
  if (typeof Worker === "undefined") { workerFailed = true; return null; }
  try {
    worker = new Worker("/js/map/border-worker.js", { type: "module" });
    worker.onmessage = onWorkerMessage;
    worker.onerror = () => {
      workerFailed = true;
      worker = null;
      // Synchronously rebuild any still-pending tiles so bordersReady() never hangs after a worker crash
      if (pendingKeys.size && S.pidx && S.D) {
        const todo = [...pendingKeys];
        pendingKeys.clear();
        const none = getNone();
        for (const key of todo) {
          const tx = key & 0xFFF, ty = key >> 12;
          const { tw, th, stride, arr } = buildTileSlice(tx, ty);
          const out = extractTileSync(arr, tw, th, stride, none, S.D.pstate, S.D.powner, S.D.ptype);
          const tile = { tx, ty, tw, th, ...out };
          tiles.set(key, tile);
          paintTileToLowZoom(tile);
        }
        scheduleDraw();
        checkAllReady();
      }
    };
  } catch (e) {
    workerFailed = true;
    worker = null;
  }
  return worker;
}

function checkAllReady() {
  if (typeof document !== "undefined" && document.body) {
    document.body.dataset.bordersReady = pendingKeys.size === 0 ? "1" : "0";
  }
  if (pendingKeys.size === 0 && readyResolvers.length) {
    const list = readyResolvers;
    readyResolvers = [];
    for (const fn of list) fn();
  }
}

export function bordersReady() {
  if (pendingKeys.size === 0) return Promise.resolve();
  return new Promise((resolve) => readyResolvers.push(resolve));
}

function scheduleDraw() {
  if (drawScheduled) return;
  drawScheduled = true;
  requestAnimationFrame(() => {
    drawScheduled = false;
    draw();
  });
}

function onWorkerMessage(ev) {
  const msg = ev.data;
  if (!msg || msg.type !== "tileDone" || msg.projectGen !== projectGen) return;
  if (tileSeq.get(msg.key) !== msg.seq) return; // superseded by a newer dispatch for this same tile
  const tile = {
    tx: msg.tx,
    ty: msg.ty,
    tw: msg.tw,
    th: msg.th,
    prov: new Int16Array(msg.prov),
    state: new Int16Array(msg.state),
    owner: new Int16Array(msg.owner),
  };
  tiles.set(msg.key, tile);
  pendingKeys.delete(msg.key);
  paintTileToLowZoom(tile);
  scheduleDraw();
  checkAllReady();
}

function classifyEdgeSync(a, b, none, pstate, powner, ptype) {
  if (a === b) return 0;
  const aNone = a === none || a >= ptype.length;
  const bNone = b === none || b >= ptype.length;
  if (aNone || bNone) return 2;
  const ta = ptype[a], tb = ptype[b];
  const aLand = ta === 0, bLand = tb === 0;
  if (aLand !== bLand) return 3;
  if (aLand) {
    if (powner[a] !== powner[b]) return 3;
    if (pstate[a] !== pstate[b]) return 2;
    return 1;
  }
  return pstate[a] !== pstate[b] ? 2 : 1;
}

function extractTileSync(arr, tw, th, stride, none, pstate, powner, ptype) {
  const prov = [], state = [], owner = [];
  const push = (tier, x0, y0, x1, y1) => {
    if (tier === 1) prov.push(x0, y0, x1, y1);
    else if (tier === 2) state.push(x0, y0, x1, y1);
    else if (tier === 3) owner.push(x0, y0, x1, y1);
  };
  for (let y = 0; y < th; y++) {
    const row = y * stride, nxt = (y + 1) * stride;
    let cur = 0, rx0 = 0;
    for (let x = 0; x < tw; x++) {
      const t = classifyEdgeSync(arr[row + x], arr[nxt + x], none, pstate, powner, ptype);
      if (t !== cur) {
        if (cur) push(cur, rx0, y + 1, x, y + 1);
        cur = t; rx0 = x;
      }
    }
    if (cur) push(cur, rx0, y + 1, tw, y + 1);
  }
  for (let x = 0; x < tw; x++) {
    let cur = 0, ry0 = 0;
    for (let y = 0; y < th; y++) {
      const idx = y * stride + x;
      const t = classifyEdgeSync(arr[idx], arr[idx + 1], none, pstate, powner, ptype);
      if (t !== cur) {
        if (cur) push(cur, x + 1, ry0, x + 1, y);
        cur = t; ry0 = y;
      }
    }
    if (cur) push(cur, x + 1, ry0, x + 1, th);
  }
  return { prov: new Int16Array(prov), state: new Int16Array(state), owner: new Int16Array(owner) };
}

function buildTileSlice(tx, ty) {
  const W = S.W, H = S.H, pidx = S.pidx;
  const x0 = tx * TILE_SIZE, y0 = ty * TILE_SIZE;
  const tw = Math.min(TILE_SIZE, W - x0);
  const th = Math.min(TILE_SIZE, H - y0);
  const stride = tw + 1;
  const is32 = pidx instanceof Uint32Array;
  const arr = is32 ? new Uint32Array(stride * (th + 1)) : new Uint16Array(stride * (th + 1));

  for (let dy = 0; dy <= th; dy++) {
    const sy = Math.min(H - 1, y0 + dy);
    const srcOff = sy * W + x0;
    const dstOff = dy * stride;
    arr.set(pidx.subarray(srcOff, srcOff + tw), dstOff);
    // Right halo pixel wraps east-west across x = W -> 0
    const rx = (x0 + tw) % W;
    arr[dstOff + tw] = pidx[sy * W + rx];
  }
  return { tw, th, stride, is32, arr };
}

function resetLowZoomCanvas() {
  const maxW = Math.min(S.W, 2560);
  lowZoomScale = maxW / S.W;
  const lowH = Math.max(1, Math.round(S.H * lowZoomScale));
  lowZoomCanvas = new OffscreenCanvas(maxW, lowH);
  S.lowZoomBorders = lowZoomCanvas;
}

function paintTileToLowZoom(tile) {
  if (!lowZoomCanvas) return;
  const lctx = lowZoomCanvas.getContext("2d");
  const sc = lowZoomScale;
  const ox = tile.tx * TILE_SIZE;
  const oy = tile.ty * TILE_SIZE;
  // Exact non-overlapping integer bounds so updating one tile never clears adjacent tile seams
  const rx0 = Math.round(ox * sc), ry0 = Math.round(oy * sc);
  const rx1 = Math.round((ox + tile.tw) * sc), ry1 = Math.round((oy + tile.th) * sc);
  const rw = Math.max(1, rx1 - rx0), rh = Math.max(1, ry1 - ry0);
  lctx.save();
  lctx.clearRect(rx0, ry0, rw, rh);
  lctx.beginPath();
  lctx.rect(rx0, ry0, rw, rh);
  lctx.clip();

  // Draw state borders
  if (tile.state.length) {
    lctx.beginPath();
    const segs = tile.state;
    for (let i = 0; i < segs.length; i += 4) {
      lctx.moveTo((ox + segs[i]) * sc, (oy + segs[i + 1]) * sc);
      lctx.lineTo((ox + segs[i + 2]) * sc, (oy + segs[i + 3]) * sc);
    }
    lctx.strokeStyle = "rgba(15, 23, 42, 0.42)";
    lctx.lineWidth = 0.85;
    lctx.stroke();
  }
  // Draw country/coast borders
  if (tile.owner.length) {
    lctx.beginPath();
    const segs = tile.owner;
    for (let i = 0; i < segs.length; i += 4) {
      lctx.moveTo((ox + segs[i]) * sc, (oy + segs[i + 1]) * sc);
      lctx.lineTo((ox + segs[i + 2]) * sc, (oy + segs[i + 3]) * sc);
    }
    lctx.strokeStyle = "rgba(10, 14, 22, 0.88)";
    lctx.lineWidth = 1.45;
    lctx.stroke();
  }
  lctx.restore();
}

function sendMetaToWorker() {
  const w = ensureWorker();
  if (!w || !S.D) return;
  w.postMessage({
    type: "meta",
    projectGen,
    pstate: new Int32Array(S.D.pstate),
    powner: new Int32Array(S.D.powner),
    ptype: new Uint8Array(S.D.ptype),
    none: getNone(),
  });
}

function dispatchTiles(coords) {
  if (!coords.length || !S.pidx || !S.D) return;
  const w = ensureWorker();
  const none = getNone();
  for (const [tx, ty] of coords) {
    if (tx < 0 || tx >= tileCols || ty < 0 || ty >= tileRows) continue;
    const key = tileKey(tx, ty);
    const seq = ++seqCounter;
    tileSeq.set(key, seq);
    const { tw, th, stride, is32, arr } = buildTileSlice(tx, ty);
    if (w) {
      pendingKeys.add(key);
      if (typeof document !== "undefined" && document.body) document.body.dataset.bordersReady = "0";
      w.postMessage(
        { type: "tile", projectGen, seq, key, tx, ty, tw, th, stride, is32, sliceBuf: arr.buffer },
        [arr.buffer]
      );
    } else {
      const out = extractTileSync(arr, tw, th, stride, none, S.D.pstate, S.D.powner, S.D.ptype);
      const tile = { tx, ty, tw, th, ...out };
      tiles.set(key, tile);
      paintTileToLowZoom(tile);
    }
  }
  if (!w) {
    scheduleDraw();
    checkAllReady();
  }
}

export function initBorders() {
  if (!S.pidx || !S.D) return;
  projectGen++;
  tileCols = Math.ceil(S.W / TILE_SIZE);
  tileRows = Math.ceil(S.H / TILE_SIZE);
  tiles = new Map();
  tileSeq = new Map();
  pendingKeys = new Set();
  resetLowZoomCanvas();
  sendMetaToWorker();
  const coords = [];
  for (let ty = 0; ty < tileRows; ty++) {
    for (let tx = 0; tx < tileCols; tx++) coords.push([tx, ty]);
  }
  dispatchTiles(coords);
}

export function invalidateBorderRects(rects) {
  if (!rects || !rects.length || !S.pidx || !S.D) return;
  if (!tileCols || !tileRows) { initBorders(); return; }
  sendMetaToWorker();
  const todo = new Set();
  const coords = [];
  const add = (tx, ty) => {
    tx = ((tx % tileCols) + tileCols) % tileCols;
    if (ty < 0 || ty >= tileRows) return;
    const k = tileKey(tx, ty);
    if (!todo.has(k)) { todo.add(k); coords.push([tx, ty]); }
  };
  for (const [x0, y0, x1, y1] of rects) {
    // Expand by 1px in each direction to cover shared tile boundaries & dateline wrap
    const tx0 = Math.floor(Math.max(0, x0 - 1) / TILE_SIZE);
    const tx1 = Math.floor(Math.min(S.W - 1, x1) / TILE_SIZE);
    const ty0 = Math.floor(Math.max(0, y0 - 1) / TILE_SIZE);
    const ty1 = Math.floor(Math.min(S.H - 1, y1) / TILE_SIZE);
    for (let ty = ty0; ty <= ty1; ty++) {
      for (let tx = tx0; tx <= tx1; tx++) add(tx, ty);
      if (x0 <= 1) add(tileCols - 1, ty);
      if (x1 >= S.W - 1) add(0, ty);
    }
  }
  dispatchTiles(coords);
}

export function invalidateBorderProvinces(provIndices) {
  if (!provIndices || !provIndices.length) return;
  const rects = [];
  for (const i of provIndices) {
    for (const [x0, y0, x1, y1] of provBoxes(i)) rects.push([x0, y0, x1 + 1, y1 + 1]);
  }
  invalidateBorderRects(rects);
}

export function getActiveBorderLod() {
  const s = view.scale;
  if (s < 1.0) return "low";
  if (s < 1.5) return "mid";
  return "high";
}

function strokeTiledTier(visibleTiles, tierKey, shift, strokeStyle, screenWidth) {
  const s = view.scale;
  ctx.beginPath();
  let count = 0;
  for (const tile of visibleTiles) {
    const segs = tile[tierKey];
    if (!segs || !segs.length) continue;
    const ox = tile.tx * TILE_SIZE + shift;
    const oy = tile.ty * TILE_SIZE;
    for (let i = 0; i < segs.length; i += 4) {
      ctx.moveTo(ox + segs[i], oy + segs[i + 1]);
      ctx.lineTo(ox + segs[i + 2], oy + segs[i + 3]);
    }
    count += segs.length;
  }
  if (!count) return;
  ctx.strokeStyle = strokeStyle;
  ctx.lineWidth = screenWidth / s;
  ctx.lineCap = "butt";
  ctx.stroke();
}

export function drawBorders(shift, cssW, cssH) {
  if (!tileCols || !tileRows) return;
  const s = view.scale;
  const lod = getActiveBorderLod();
  const prevAlpha = ctx.globalAlpha;
  if (S.mode === "terrain") ctx.globalAlpha = 0.72;

  // World-zoom LOD (< 1.0x): blit cached low-zoom State & Country border layer (<1ms, >=50-60 FPS)
  if (lod === "low") {
    if (lowZoomCanvas) {
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(lowZoomCanvas, 0, 0, lowZoomCanvas.width, lowZoomCanvas.height, shift, 0, S.W, S.H);
    }
    ctx.globalAlpha = prevAlpha;
    S._lastBorderMetrics = { lod, provW: 0, stateW: 0.85, ownerW: 1.45, tilesDrawn: 0 };
    return;
  }

  // Visible 512x512 tiles in map space for this world shift
  const vx0 = Math.max(0, Math.floor(-view.ox / s - shift));
  const vx1 = Math.min(S.W - 1, Math.ceil((cssW - view.ox) / s - shift));
  const vy0 = Math.max(0, Math.floor(-view.oy / s));
  const vy1 = Math.min(S.H - 1, Math.ceil((cssH - view.oy) / s));
  if (vx1 < vx0 || vy1 < vy0) { ctx.globalAlpha = prevAlpha; return; }

  const tx0 = Math.max(0, Math.floor(vx0 / TILE_SIZE));
  const tx1 = Math.min(tileCols - 1, Math.floor(vx1 / TILE_SIZE));
  const ty0 = Math.max(0, Math.floor(vy0 / TILE_SIZE));
  const ty1 = Math.min(tileRows - 1, Math.floor(vy1 / TILE_SIZE));

  const visible = [];
  for (let ty = ty0; ty <= ty1; ty++) {
    for (let tx = tx0; tx <= tx1; tx++) {
      const tile = tiles.get(tileKey(tx, ty));
      if (tile) visible.push(tile);
    }
  }
  if (!visible.length) { ctx.globalAlpha = prevAlpha; return; }

  const showProv = lod === "high" || !!(S.layers && S.layers.forceProvBorders);
  const provW = showProv ? 0.75 : 0;
  const stateW = lod === "high" ? 1.75 : 1.5;
  const ownerW = lod === "high" ? 2.75 : 2.5;

  if (showProv) strokeTiledTier(visible, "prov", shift, "rgba(15, 23, 42, 0.28)", provW);
  strokeTiledTier(visible, "state", shift, "rgba(15, 23, 42, 0.58)", stateW);
  strokeTiledTier(visible, "owner", shift, "rgba(10, 14, 22, 0.92)", ownerW);

  ctx.globalAlpha = prevAlpha;
  S._lastBorderMetrics = { lod, provW, stateW, ownerW, tilesDrawn: visible.length };
}

export function setup() {
  S.lowZoomBorders = null;
  S._lastBorderMetrics = null;
}
