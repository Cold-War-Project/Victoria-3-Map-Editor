import { S } from "../core/store.js";
import { esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { ctx, view } from "../core/canvas.js";
import { getBlob, getBuffer, getJSON } from "../core/api.js";
// ---------- terrain: height map, rivers, towns ----------
export async function loadTerrain() {
  status('<span class="busy">Shading the height map (the first time takes a few seconds)…</span>');
  const [blob, hb, tw] = await Promise.all([
    getBlob("/map/terrain.png"),
    getBuffer("/map/height4.bin"),
    getJSON("/api/towns")]);
  const bmp = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
  const c = new OffscreenCanvas(S.W, S.H).getContext("2d", { willReadFrequently: true });
  c.drawImage(bmp, 0, 0);
  S.TERR = { px: c.getImageData(0, 0, S.W, S.H).data, h: new Uint16Array(hb), hw: Math.floor(S.W / 4), towns: tw.towns };
  status(`<span><b>${esc(S.D.name)}</b></span><span>Terrain map: ${fmt(S.TERR.towns.length)} towns</span>`);
}
export function heightAt(x, y) {
  if (!S.TERR) return 0;
  const i = Math.min(Math.floor(S.H / 4) - 1, Math.floor(y / 4)) * S.TERR.hw + Math.min(S.TERR.hw - 1, Math.floor(x / 4));
  return S.TERR.h[i] || 0;
}
export function drawTowns() {
  const s = view.scale;
  ctx.lineWidth = 1.5 / s;
  for (const t of S.TERR.towns) {
    for (const shift of [-S.W, 0, S.W]) {
      const x = t.x + shift;
      ctx.fillStyle = "#fff"; ctx.strokeStyle = "#000";
      ctx.beginPath(); ctx.arc(x, t.y, Math.max(1.2, 3 / s), 0, 7); ctx.fill(); ctx.stroke();
      if (s > 1.5) {
        ctx.font = `${12 / s}px Segoe UI`; ctx.lineWidth = 3 / s; ctx.strokeStyle = "#000c"; ctx.fillStyle = "#fff";
        ctx.strokeText(t.name, x + 5 / s, t.y + 4 / s); ctx.fillText(t.name, x + 5 / s, t.y + 4 / s);
        ctx.lineWidth = 1.5 / s;
      }
    }
  }
}

// what this part of the page does when the page starts
export function setup() {
  S.TERR = null;  // { px: relief pixels, h: heights at 1/4 size, hw, towns }
}
