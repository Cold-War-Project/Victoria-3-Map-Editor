import { S } from "../core/store.js";
import { emit, onEvent } from "../core/bus.js";
import { setDefaultTool, setPanRedraw, setupTools } from "../core/tools.js";
import { $, esc, fmt } from "../core/dom.js";
import { status } from "./load.js";
import { updateStatusCoords } from "../app/shell.js";
import { clickAt } from "../panel/info.js";
import { editDblClick } from "../edit/edit.js";
import { lensText, lensValue } from "../view/lenses.js";
import { drawTowns, heightAt, loadHillshade, loadShoreline } from "../view/terrain.js";
import { drawStraits, straitAt, straitKind, straitName } from "../view/straits.js";
import { drawRoutes } from "../view/routes-land.js";
import { drawCanalRoute } from "../features/canal-route.js";
import { drawRoads } from "../features/roads.js";
import { drawEditOverlay } from "../edit/overlay.js";
import { drawBorders } from "./borders.js";
import { drawCityFootprints, jumpNextOverlap, loadCityOverlay } from "./city-overlay.js";
import { drawLabels } from "./labels.js";
import { drawSelection } from "./selection.js";
import { drawWrapped, normalizeViewX, visibleWorldShifts } from "./wrap.js";
import { canvas, ctx, mapPoint, view } from "../core/canvas.js";
import { isNone } from "../core/mapdata.js";
// ---------- view: zoom and pan ----------
export function resize() {
  const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
  if (S._needsFitView && r.width > 0 && r.height > 0 && S.W && S.H) fitView();
  draw();
}
export function fitView() {
  const r = canvas.getBoundingClientRect();
  if (!r.width || !r.height || !S.W || !S.H) { S._needsFitView = true; return; }
  S._needsFitView = false;
  view.scale = Math.min(r.width / S.W, r.height / S.H);
  view.ox = (r.width - S.W * view.scale) / 2; view.oy = (r.height - S.H * view.scale) / 2;
}
export function draw() {
  const dpr = window.devicePixelRatio || 1;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#0d1117"; ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (!S.modeCanvas) return;
  const cssW = canvas.width / dpr, cssH = canvas.height / dpr;
  if (S._needsFitView && cssW > 0 && cssH > 0 && S.W && S.H) fitView();
  if (!view.scale || !Number.isFinite(view.scale)) return;
  normalizeViewX(cssW);
  const shifts = visibleWorldShifts(cssW);
  ctx.imageSmoothingEnabled = view.scale < 1;
  ctx.setTransform(view.scale * dpr, 0, 0, view.scale * dpr, view.ox * dpr, view.oy * dpr);

  // Layer 1: viewport-clipped flat-fill blit (wrapped east-west)
  const vy0 = Math.max(0, Math.floor(-view.oy / view.scale));
  const vy1 = Math.min(S.H, Math.ceil((cssH - view.oy) / view.scale));
  const vh = vy1 - vy0;
  for (const shift of shifts) {
    if (vh <= 0) continue;
    const sx0 = Math.max(0, Math.floor(-view.ox / view.scale - shift));
    const sx1 = Math.min(S.W, Math.ceil((cssW - view.ox) / view.scale - shift));
    const sw = sx1 - sx0;
    if (sw > 0) ctx.drawImage(S.modeCanvas, sx0, vy0, sw, vh, sx0 + shift, vy0, sw, vh);
  }

  // Layer 2: cached neutral greyscale slope Hillshade underlay (0-100% multiply)
  const hsOp = S.layers ? Number(S.layers.hillshadeOpacity || 0) : 0;
  if (hsOp > 0 && S.mode !== "terrain") {
    if (S.HILLSHADE && vh > 0) {
      ctx.save();
      ctx.globalCompositeOperation = "multiply";
      ctx.globalAlpha = Math.max(0, Math.min(1, hsOp));
      for (const shift of shifts) {
        const sx0 = Math.max(0, Math.floor(-view.ox / view.scale - shift));
        const sx1 = Math.min(S.W, Math.ceil((cssW - view.ox) / view.scale - shift));
        const sw = sx1 - sx0;
        if (sw > 0) ctx.drawImage(S.HILLSHADE, sx0, vy0, sw, vh, sx0 + shift, vy0, sw, vh);
      }
      ctx.restore();
    } else if (!S.HILLSHADE) {
      loadHillshade().then(() => draw()).catch(() => {});
    }
  }

  // Layer 2b: Optional client-side external Reference Image Overlay (viewport-clipped, beneath crisp borders)
  const refOp = S.layers ? Number(S.layers.refOverlayOpacity || 0) : 0;
  if (S.REF_OVERLAY && S.REF_OVERLAY.bitmap && refOp > 0 && vh > 0 && S.W && S.H) {
    const rw = S.REF_OVERLAY.w, rh = S.REF_OVERLAY.h;
    const scaleX = rw / S.W, scaleY = rh / S.H;
    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, refOp));
    for (const shift of shifts) {
      const sx0 = Math.max(0, Math.floor(-view.ox / view.scale - shift));
      const sx1 = Math.min(S.W, Math.ceil((cssW - view.ox) / view.scale - shift));
      const sw = sx1 - sx0;
      if (sw > 0) {
        ctx.drawImage(
          S.REF_OVERLAY.bitmap,
          sx0 * scaleX, vy0 * scaleY, sw * scaleX, vh * scaleY,
          sx0 + shift, vy0, sw, vh
        );
      }
    }
    ctx.restore();
  }

  // Layer 3: 512x512 tiled crisp screen-space borders with 0.2x-16x LOD
  for (const shift of shifts) drawBorders(shift, cssW, cssH);

  // Layer 3b: Shoreline boundary overlay rendered ABOVE borders so coast lines stay visible
  if (S.layers && S.layers.shoreline) {
    if (S.SHORELINE && vh > 0) {
      for (const shift of shifts) {
        const sx0 = Math.max(0, Math.floor(-view.ox / view.scale - shift));
        const sx1 = Math.min(S.W, Math.ceil((cssW - view.ox) / view.scale - shift));
        const sw = sx1 - sx0;
        if (sw > 0) ctx.drawImage(S.SHORELINE, sx0, vy0, sw, vh, sx0 + shift, vy0, sw, vh);
      }
    } else if (!S.SHORELINE) {
      loadShoreline().then(() => draw()).catch(() => {});
    }
  }

  // Layer 4: decoupled viewport-only selection + optional City-Footprint vs Railway Overlap preview
  if (S.layers && S.layers.cityFootprints) {
    if (S.CITY_OV) {
      for (const shift of shifts) drawCityFootprints(shift, cssW, cssH);
    } else {
      loadCityOverlay().then(() => { updateLayersBadge(); draw(); }).catch(() => {});
    }
  }
  for (const shift of shifts) drawSelection(shift, cssW, cssH);

  // Map-space overlays wrapped seamlessly across the east-west dateline
  if (S.mode === "terrain" && S.TERR) for (const shift of shifts) drawTowns(shift);
  if (S.CR && S.editOn) drawWrapped(cssW, () => drawCanalRoute());
  if (S.editOn && S.editView === "edit" && (S.RR || (S.RD && !S.RD.error && (S.editTab === "roads" || S.editTab === "state")))) drawWrapped(cssW, () => drawRoads());
  if (S.showStraits && S.ADJ) drawWrapped(cssW, () => drawStraits(dpr));
  if (S.routeOn) drawRoutes(shifts);
  drawWrapped(cssW, (shift) => drawEditOverlay(shift));

  // Layer 5: collision-free zoom-tiered labels (screen-space)
  drawLabels(dpr, cssW, cssH, shifts);
  emit("map:drawn");
}
export function toMap(ev) {
  const [mx, my] = mapPoint(ev);
  let x = Math.floor(mx);
  const y = Math.floor(my);
  x = ((x % S.W) + S.W) % S.W;
  return { x, y, ok: y >= 0 && y < S.H };
}

export function provAt(ev) {
  const m = toMap(ev);
  if (!m.ok || !S.pidx) return { ...m, i: -1 };
  const i = S.pidx[m.y * S.W + m.x];
  return { ...m, i: isNone(i) ? -1 : i };
}
export function hover(ev) {
  if (!S.D || !S.pidx) return;
  const h = provAt(ev);
  if (!h.ok) { updateStatusCoords(null, null); return; }
  updateStatusCoords(h.x, h.y);
  const adj = straitAt(ev);
  if (adj !== S.hoverAdj) { S.hoverAdj = adj; draw(); }
  let txt = "";
  if (adj) { status(`<span>Crossing <b>${esc(straitName(adj) || adj.type)}</b> (${esc(straitKind(adj))})</span><span>${adj.from} → ${adj.to}</span>`); return; }
  if (h.i >= 0) {
    const st = S.D.pstate[h.i], ow = S.D.powner[h.i], ty = S.D.ptype[h.i];
    txt += `<span><b>${S.D.provinces[h.i]}</b>${ty === 1 ? " (sea)" : ty === 2 ? " (lake)" : ""}</span>`;
    if (st >= 0) txt += `<span>State <b>${esc(S.D.states[st].name)}</b></span>`;
    if (st >= 0 && S.D.states[st].city) txt += `<span>City <b>${esc(S.D.states[st].city)}</b></span>`;
    if (ow >= 0) txt += `<span>Owner <b>${esc(S.D.countries[ow].name)}</b></span>`;
    if (S.mode === "lens" && S.LENS) { const v = lensValue(h.i); if (v !== undefined) txt += `<span>${esc(S.LENS.title)}: <b>${esc(lensText(v))}</b></span>`; }
    if (S.TERR && S.TERR.h && (S.mode === "terrain" || S.canalOn)) txt += `<span>Height <b>${fmt(heightAt(h.x, h.y))}</b></span>`;
  } else txt += "<span>Unknown colour</span>";
  status(txt);
}

function updateLayersBadge() {
  const b = $("layerOverlapBadge");
  if (!b) return;
  if (S.layers && S.layers.cityFootprints && S.CITY_OV) {
    const n = S.CITY_OV.overlaps || 0;
    b.textContent = n ? `${n} overlap${n === 1 ? "" : "s"}` : "0 overlaps";
    b.classList.toggle("warn", n > 0);
    b.style.display = "inline-block";
    b.style.cursor = n > 0 ? "pointer" : "default";
    b.title = n > 0 ? "Click to jump to the next overlapping hub" : "No hubs overlap passing railways or roads";
    b.onclick = n > 0 ? (ev) => { ev.preventDefault(); ev.stopPropagation(); jumpNextOverlap(draw); } : null;
  } else {
    b.style.display = "none";
    b.onclick = null;
  }
}

function wireLayersPopover() {
  const btn = $("layersBtn"), pop = $("layersPop");
  if (!btn || !pop) return;
  btn.onclick = () => {
    const open = pop.style.display === "block";
    if (!open) {
      // Collapse bottom-left checklist so Layers popover never collides with top-left modes bar at 1280x720
      const cc = $("checkCard"), cb = $("railChecklist");
      if (cc && !cc.hidden) {
        cc.hidden = true;
        if (cb) { cb.classList.remove("active"); cb.setAttribute("aria-expanded", "false"); }
      }
    }
    pop.style.display = open ? "none" : "block";
    btn.setAttribute("aria-expanded", String(!open));
  };
  const hs = $("layHillshade"), hsVal = $("layHillshadeVal");
  if (hs) hs.oninput = () => {
    const v = Math.max(0, Math.min(100, +hs.value || 0));
    S.layers.hillshadeOpacity = v / 100;
    if (hsVal) hsVal.textContent = `${v}%`;
    draw();
  };
  const bindChk = (id, key, onEnable) => {
    const el = $(id);
    if (!el) return;
    el.onchange = () => {
      S.layers[key] = !!el.checked;
      if (el.checked && onEnable) onEnable();
      updateLayersBadge();
      draw();
    };
  };
  bindChk("layShoreline", "shoreline", () => loadShoreline().then(() => draw()).catch(() => {}));
  bindChk("layLabels", "labels");
  bindChk("layProvLabels", "provLabels");
  bindChk("layProvBorders", "forceProvBorders");
  bindChk("layCityFootprints", "cityFootprints", () => loadCityOverlay().then(() => { updateLayersBadge(); draw(); }).catch(() => {}));

  // Client-side Reference Image Overlay (PNG/JPG/WebP tracing layer)
  let refLoadGen = 0;
  const refFile = $("layRefFile"), refPick = $("layRefPick"), refClear = $("layRefClear");
  const refName = $("layRefName"), refOpRow = $("layRefOpRow"), refOp = $("layRefOpacity"), refOpVal = $("layRefOpacityVal");
  const syncRefUI = () => {
    const has = !!(S.REF_OVERLAY && S.REF_OVERLAY.bitmap);
    if (refClear) refClear.hidden = !has;
    if (refName) {
      refName.hidden = !has;
      const txt = has ? `${S.REF_OVERLAY.name} (${S.REF_OVERLAY.w}×${S.REF_OVERLAY.h})` : "";
      refName.textContent = txt;
      refName.title = txt;
    }
    if (refOpRow) refOpRow.hidden = !has;
  };
  if (refPick && refFile) refPick.onclick = () => refFile.click();
  if (refFile) {
    refFile.onchange = async () => {
      const f = refFile.files && refFile.files[0];
      if (!f) return;
      const gen = ++refLoadGen;
      try {
        const bmp = await createImageBitmap(f);
        if (gen !== refLoadGen) {
          try { if (bmp && bmp.close) bmp.close(); } catch (e) {}
          return;
        }
        try { if (S.REF_OVERLAY && S.REF_OVERLAY.bitmap && S.REF_OVERLAY.bitmap.close) S.REF_OVERLAY.bitmap.close(); } catch (e) {}
        S.REF_OVERLAY = { bitmap: bmp, name: f.name, w: bmp.width, h: bmp.height };
        if (!(S.layers.refOverlayOpacity > 0)) {
          S.layers.refOverlayOpacity = 0.5;
          if (refOp) refOp.value = "50";
          if (refOpVal) refOpVal.textContent = "50%";
        }
        syncRefUI();
        draw();
      } catch (e) {
        if (gen === refLoadGen) status(`<span class="problem">Could not decode reference image.</span>`);
      } finally {
        refFile.value = "";
      }
    };
  }
  if (refClear) {
    refClear.onclick = () => {
      refLoadGen++;
      try { if (S.REF_OVERLAY && S.REF_OVERLAY.bitmap && S.REF_OVERLAY.bitmap.close) S.REF_OVERLAY.bitmap.close(); } catch (e) {}
      S.REF_OVERLAY = null;
      syncRefUI();
      draw();
    };
  }
  if (refOp) {
    refOp.oninput = () => {
      const v = Math.max(0, Math.min(100, +refOp.value || 0));
      S.layers.refOverlayOpacity = v / 100;
      if (refOpVal) refOpVal.textContent = `${v}%`;
      draw();
    };
  }
  onEvent("project:reset", () => {
    refLoadGen++;
    S.layers.refOverlayOpacity = 0.5;
    if (refOp) refOp.value = "50";
    if (refOpVal) refOpVal.textContent = "50%";
    syncRefUI();
  });
}

// what this part of the page does when the page starts
export function setup() {
  S.layers = {
    hillshadeOpacity: 0,
    shoreline: false,
    labels: true,
    provLabels: false,
    forceProvBorders: false,
    cityFootprints: false,
    refOverlayOpacity: 0.5,
  };
  S.REF_OVERLAY = null;
  wireLayersPopover();
  canvas.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const r = canvas.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const f = Math.exp(-ev.deltaY * 0.0015);
    const ns = Math.max(0.05, Math.min(16, view.scale * f));
    view.ox = mx - (mx - view.ox) * (ns / view.scale);
    view.oy = my - (my - view.oy) * (ns / view.scale);
    view.scale = ns; normalizeViewX(r.width); draw();
  }, { passive: false });
  S.drag = null;
  S.mouseMap = null;
  setPanRedraw(() => draw());
  // with no map tool taking the mouse: drag to move the map, click to select, hover to show what's there
  setDefaultTool({
    down(ev) { if (ev.button !== 0) return; S.drag = { x: ev.clientX, y: ev.clientY, ox: view.ox, oy: view.oy, moved: false }; },
    up(ev) {
      if (S.drag && !S.drag.moved && ev.target === canvas) clickAt(ev);
      S.drag = null; $("mapwrap").classList.remove("dragging");
    },
    move(ev) {
      if (ev.target === canvas && S.W && S.H) {
        const m = toMap(ev);
        S.mouseMap = m.ok ? [m.x, m.y] : null;
        if (S.editOn && S.editPick === "lineB" && S.lineA && m.ok) { S.lineHover = [m.x, m.y]; draw(); }
        else if (S.editOn && (S.brushMode || S.provTool === "paint" || S.selTool === "tbrush")) draw();
      } else {
        S.mouseMap = null;
      }
      if (S.drag) {
        const dx = ev.clientX - S.drag.x, dy = ev.clientY - S.drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 4) { S.drag.moved = true; $("mapwrap").classList.add("dragging"); }
        view.ox = S.drag.ox + dx; view.oy = S.drag.oy + dy; normalizeViewX(canvas.getBoundingClientRect().width); draw();
      } else if (ev.target === canvas) hover(ev);
    },
    dblclick(ev) {
      if (ev.target === canvas) editDblClick(ev);
    },
  });
  setupTools();
  window.addEventListener("resize", resize);
}
