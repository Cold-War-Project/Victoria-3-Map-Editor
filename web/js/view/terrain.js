import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { ctx, view } from "../core/canvas.js";
import { getBlob, getBuffer, getJSON } from "../core/api.js";
// ---------- terrain: height map, hillshade, rivers, shoreline, towns ----------
let terrPromise = null;
let hillPromise = null;
let shorePromise = null;
let townsPromise = null;

function setVeil(on, text = "Loading terrain…") {
  const el = $("canvasVeil"), tx = $("canvasVeilText");
  if (tx && text) tx.textContent = text;
  if (el) el.hidden = !on;
}

export async function loadTowns() {
  if (S.TOWNS) return S.TOWNS;
  if (townsPromise) return townsPromise;
  townsPromise = getJSON("/api/towns")
    .then((tw) => { S.TOWNS = (tw && tw.towns) || []; return S.TOWNS; })
    .catch(() => { S.TOWNS = []; return S.TOWNS; })
    .finally(() => { townsPromise = null; });
  return townsPromise;
}

export async function loadTerrain() {
  if (S.TERR) return S.TERR;
  if (terrPromise) return terrPromise;
  terrPromise = (async () => {
    setVeil(true, "Loading terrain relief & rivers…");
    status('<span class="busy">Shading the height map (the first time takes a few seconds)…</span>');
    const [blob, hb, towns] = await Promise.all([
      getBlob("/map/terrain.png"),
      getBuffer("/map/height4.bin"),
      loadTowns()]);
    // Keep GPU-backed ImageBitmap only — never retain the duplicate 118 MB RGBA pixel array!
    const bitmap = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
    S.TERR = { bitmap, h: new Uint16Array(hb), hw: Math.floor(S.W / 4), towns };
    status(`<span><b>${esc(S.D.name)}</b></span><span>Terrain map: ${fmt(S.TERR.towns.length)} towns</span>`);
    return S.TERR;
  })().finally(() => { terrPromise = null; setVeil(false); });
  return terrPromise;
}

export async function loadHillshade() {
  if (S.HILLSHADE) return S.HILLSHADE;
  if (hillPromise) return hillPromise;
  hillPromise = (async () => {
    const blob = await getBlob("/map/hillshade.png");
    S.HILLSHADE = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
    return S.HILLSHADE;
  })().finally(() => { hillPromise = null; });
  return hillPromise;
}

export async function loadShoreline() {
  if (S.SHORELINE) return S.SHORELINE;
  if (shorePromise) return shorePromise;
  shorePromise = (async () => {
    const blob = await getBlob("/map/shoreline.png");
    S.SHORELINE = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
    return S.SHORELINE;
  })().finally(() => { shorePromise = null; });
  return shorePromise;
}

export function heightAt(x, y) {
  if (!S.TERR) return 0;
  const i = Math.min(Math.floor(S.H / 4) - 1, Math.floor(y / 4)) * S.TERR.hw + Math.min(S.TERR.hw - 1, Math.floor(x / 4));
  return S.TERR.h[i] || 0;
}

export function drawTowns(shift = 0) {
  if (!S.TERR || !S.TERR.towns) return;
  const s = view.scale;
  const layer5HandlesText = !!(S.layers && S.layers.labels && s >= 2.5);
  ctx.lineWidth = 1.5 / s;
  for (const t of S.TERR.towns) {
    const x = t.x + shift;
    ctx.fillStyle = "#fff"; ctx.strokeStyle = "#000";
    ctx.beginPath(); ctx.arc(x, t.y, Math.max(1.2, 3 / s), 0, 7); ctx.fill(); ctx.stroke();
    if (s > 1.5 && !layer5HandlesText) {
      ctx.font = `${12 / s}px Segoe UI`; ctx.lineWidth = 3 / s; ctx.strokeStyle = "#000c"; ctx.fillStyle = "#fff";
      ctx.strokeText(t.name, x + 5 / s, t.y + 4 / s); ctx.fillText(t.name, x + 5 / s, t.y + 4 / s);
      ctx.lineWidth = 1.5 / s;
    }
  }
}

// what this part of the page does when the page starts
export function setup() {
  S.TERR = null;       // { bitmap: ImageBitmap, h: Uint16Array at 1/4 size, hw, towns }
  S.HILLSHADE = null;  // neutral greyscale slope ImageBitmap for multiply blend
  S.SHORELINE = null;  // ImageBitmap of heightmap sea-level shoreline
  S.TOWNS = null;      // initial city hub coordinates from /api/towns
}
