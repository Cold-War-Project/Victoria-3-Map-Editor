// Three-Workspace Studio Shell (1. Map, 2. Data, 3. Review & Save), Top Bar, Status Bar,
// Mode Rail, Contextual Tool Strip, Resizable Right Inspector, Zoom Pill, Minimap, and Theme Engine.
import { S } from "../core/store.js";
import { emit, onEvent } from "../core/bus.js";
import { $, esc } from "../core/dom.js";
import { draw, fitView, resize } from "../map/view.js";
import { render } from "../map/draw.js";
import { canvas, view } from "../core/canvas.js";
import { editSend } from "../edit/send.js";
import { editPanel, setTab } from "../edit/panel.js";
import { normalizeViewX } from "../map/wrap.js";
import { clearAllDrafts, commitAllDraftsAsync, dirtyCount } from "../core/drafts.js";
import { askChoice } from "./dialog.js";
import { setUI } from "./guide.js";

const DOMAIN_TO_TAB = {
  borders: "borders",
  provinces: "provinces",
  water: "sea",
  towns: "towns",
  roads: "roads",
};

const TAB_TO_DOMAIN = {
  borders: "borders",
  provinces: "provinces",
  sea: "water",
  towns: "towns",
  roads: "roads",
  state: "towns",
  edits: "borders",
};

export function resolveTheme(pref) {
  if (pref === "light" || pref === "dark") return pref;
  try {
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  } catch (e) {
    return "light";
  }
}

export function applyTheme(pref) {
  const mode = pref || (S.UI && S.UI.theme) || "system";
  const resolved = resolveTheme(mode);
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themePref = mode;
  try { localStorage.setItem("vic3map_theme", resolved); } catch (e) {}
  document.querySelectorAll("[data-theme-pick]").forEach((b) => {
    const active = b.dataset.themePick === mode;
    b.classList.toggle("primary", active);
    b.setAttribute("aria-pressed", String(active));
  });
}

export function updateModHeader() {
  if (!S.D) return;
  const nameEl = $("projname");
  if (nameEl) nameEl.textContent = S.D.name || "Untitled mod";
  const pathEl = $("modPath");
  const modBtn = $("modBtn");
  const full = S.D.mod || "";
  if (pathEl) {
    const parts = full.replace(/\\/g, "/").split("/").filter(Boolean);
    const tail = parts.length > 1 ? "…/" + parts.slice(-2).join("/") : (parts[0] || "game");
    pathEl.textContent = tail;
    pathEl.title = full;
  }
  if (modBtn) modBtn.title = full || S.D.name || "Open a mod";
  const badge = $("modBadge");
  if (badge) {
    const editable = S.ES ? S.ES.editable : true;
    const why = (S.ES && S.ES.why) || "";
    const hasBases = S.D.base_mods && S.D.base_mods.length > 0;
    badge.hidden = false;
    badge.className = "pill";
    if (!editable) {
      if (why.toLowerCase().includes("workshop")) {
        badge.textContent = "Workshop Read-Only";
        badge.classList.add("warn");
      } else {
        badge.textContent = "Protected";
        badge.classList.add("warn");
      }
      badge.title = why;
    } else if (hasBases) {
      badge.textContent = S.D.is_git ? "Submod · Git" : "Submod";
      badge.classList.add("accent");
      badge.title = `Layered over ${S.D.base_mods.length} base mod(s)`;
    } else {
      badge.textContent = S.D.is_git ? "Editable · Git" : "Editable";
      badge.classList.add("save");
      badge.title = "Working copy ready for edits (nothing written until Save to mod)";
    }
  }
}

export function updateTopBarEdits() {
  const n = S.ES && S.ES.edits ? S.ES.edits.length : 0;
  const kept = S.ES && S.ES.kept ? S.ES.kept.edits.length : 0;
  const badge = $("pendingBadge");
  if (badge) {
    badge.textContent = String(n || kept || 0);
    badge.hidden = !(n || kept);
  }
  const u = $("tbUndo"), r = $("tbRedo"), h = $("tbHist");
  if (u) u.disabled = !(S.ES && S.ES.can_undo) || !!S.inFlight;
  if (r) r.disabled = !(S.ES && S.ES.can_redo) || !!S.inFlight;
  if (h) h.disabled = !(n || (S.ES && S.ES.redo_list && S.ES.redo_list.length));
  const dot = $("problemDot");
  if (dot) {
    const hasProb = !!(S.D && S.D.problems && S.D.problems.length);
    dot.hidden = !hasProb;
  }
  const el = $("editLabel");
  if (el) {
    el.textContent = n ? `${n} pending` : kept ? `${kept} kept` : "";
    el.classList.toggle("unsaved", n > 0 || kept > 0);
  }
}

export function updateStatusTool(text) {
  const el = $("stTool");
  if (el) el.textContent = text || "Select (V) · Drag to pan · Space+Drag / Middle-Drag pans anywhere";
}

export function updateStatusCoords(x, y) {
  const el = $("stCoords");
  if (!el) return;
  if (x === null || y === null || !S.H) {
    el.textContent = "PNG — · Vic3 Z —";
    return;
  }
  const z = S.H - y;
  el.textContent = `PNG ${x}, ${y} · Vic3 Z ${z}`;
}

export function updateZoomPill() {
  const z = $("zoomPct");
  if (z && view && view.scale) z.textContent = `${Math.round(view.scale * 100)}%`;
}

export function drawMinimap() {
  const mc = $("minimapCanvas");
  if (!mc || !S.modeCanvas || !S.W || !S.H) return;
  const wrap = $("minimapWrap");
  if (wrap && wrap.hidden) return;
  const mw = mc.width, mh = mc.height;
  const mctx = mc.getContext("2d");
  mctx.clearRect(0, 0, mw, mh);
  mctx.drawImage(S.modeCanvas, 0, 0, S.W, S.H, 0, 0, mw, mh);
  const r = canvas.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const vx0 = (-view.ox / view.scale) / S.W;
  const vy0 = (-view.oy / view.scale) / S.H;
  const vw = (r.width / view.scale) / S.W;
  const vh = (r.height / view.scale) / S.H;
  mctx.strokeStyle = "#f59e0b";
  mctx.lineWidth = 1.5;
  for (const shift of [-1, 0, 1]) {
    const rx = (vx0 + shift) * mw;
    if (rx + vw * mw < 0 || rx > mw) continue;
    mctx.strokeRect(rx, vy0 * mh, vw * mw, vh * mh);
  }
}

export function setMapMode(mode) {
  if (!mode) return;
  S.mode = mode;
  document.querySelectorAll("#modes [data-mode]").forEach((b) => {
    b.classList.toggle("on", b.dataset.mode === mode);
    b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  });
  const ls = $("lensSel");
  if (ls && mode !== "lens") { ls.value = ""; ls.classList.remove("on"); }
  if (S.D) render();
}

export function setMapDomain(domain) {
  if (!DOMAIN_TO_TAB[domain]) return;
  S.mapDomain = domain;
  document.querySelectorAll(".mode-rail [data-domain]").forEach((b) => {
    const on = b.dataset.domain === domain;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  // Update contextual tool strip active group visibility
  document.querySelectorAll(".tool-strip [data-for-domain]").forEach((el) => {
    const domains = el.dataset.forDomain.split(",");
    el.hidden = !domains.includes(domain) && !domains.includes("all");
  });
  // Sync Edit panel tab
  const tab = DOMAIN_TO_TAB[domain];
  if (S.editOn && tab) {
    S.editMode = "tools";
    setTab(tab);
  }
  emit("domain:changed", domain);
}

export async function confirmLeaveDirty(reason = "switch workspaces") {
  if (dirtyCount() <= 0) return true;
  const choice = await askChoice({
    title: "Unsaved changes in Data tab",
    html: `<p>You have ${dirtyCount()} tab(s) with unqueued edits in the Data workspace. What would you like to do before you ${esc(reason)}?</p>`,
    buttons: [
      { id: "dlgStay", label: "Stay" },
      { id: "dlgDiscard", label: "Discard", cls: "danger" },
      { id: "dlgAdd", label: "Add to change list", cls: "main" },
    ],
    focus: "dlgAdd",
  });
  if (choice === "dlgAdd") {
    const ok = await commitAllDraftsAsync();
    return !!ok;
  }
  if (choice === "dlgDiscard") {
    clearAllDrafts();
    emit("drafts:discard-all");
    return true;
  }
  return false;
}

export async function confirmOpenPlanner(reason = "switch workspaces") {
  const dirtyRoad = !!(S.RR && S.RR.dirty);
  const dirtyCanal = !!(S.CR && S.CR.dirty);
  if (!dirtyRoad && !dirtyCanal) {
    // Clean (unmodified) planner closes quietly without pestering
    if (S.RR) { S.RR = null; editPanel(); draw(); }
    else if (S.CR && S.closeCanalPlan) { S.closeCanalPlan(); editPanel(); draw(); }
    return true;
  }
  const isRoad = dirtyRoad;
  const choice = await askChoice({
    title: isRoad ? "Route planner is still open" : "Canal planner is still open",
    html: `<p>Your planned ${isRoad ? "road/railway" : "canal"} route hasn't been added to the change list yet. What would you like to do before you ${esc(reason)}?</p>`,
    buttons: [
      { id: "dlgStay", label: "Stay" },
      { id: "dlgDiscard", label: "Discard draft", cls: "danger" },
      { id: "dlgAdd", label: "Add route to change list", cls: "main" },
    ],
    focus: "dlgAdd",
  });
  if (choice === "dlgAdd") {
    const ok = isRoad ? (S.commitRoadPlan && await S.commitRoadPlan()) : (S.commitCanalPlan && await S.commitCanalPlan());
    return !!ok;
  }
  if (choice === "dlgDiscard") {
    if (isRoad) S.RR = null;
    else if (S.closeCanalPlan) S.closeCanalPlan();
    editPanel();
    draw();
    return true;
  }
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  return false;
}

export async function setWorkspace(ws, opts = {}) {
  if (!["map", "data", "review"].includes(ws)) return false;
  if (S.workspace === ws && !opts.force) return true;
  const targetLabel = ws === "map" ? "1. Map" : ws === "data" ? "2. Data" : "3. Review & Save";
  if (S.workspace === "map" && ws !== "map" && !opts.skipDirtyCheck) {
    const ok = await confirmOpenPlanner(`open ${targetLabel}`);
    if (!ok) return false;
  }
  if (S.workspace === "data" && ws !== "data" && !opts.skipDirtyCheck) {
    const ok = await confirmLeaveDirty(`open ${targetLabel}`);
    if (!ok) return false;
  }
  S.workspace = ws;
  document.querySelectorAll(".ws-tab").forEach((b) => {
    const on = b.dataset.ws === ws;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", String(on));
  });
  for (const id of ["map", "data", "review"]) {
    const el = $("ws-" + id);
    if (el) el.classList.toggle("active", id === ws);
  }
  if (ws === "map") {
    S.editView = "edit";
    requestAnimationFrame(() => {
      resize();
      updateZoomPill();
      drawMinimap();
    });
    if (S.editOn) editPanel();
  }
  emit("workspace:changed", ws);
  return true;
}

function toggleHistoryPopover() {
  const pop = $("histPop");
  if (!pop) return;
  const open = !pop.hidden;
  if (open) { pop.hidden = true; return; }
  const edits = (S.ES && S.ES.edits) || [];
  const redos = (S.ES && S.ES.redo_list) || [];
  let h = `<div class="hist-head"><b>History stack</b><button type="button" class="ghost small" id="histGoReview">Open Review &amp; Save</button></div>`;
  if (!edits.length && !redos.length) {
    h += `<div class="sub">No queued edits yet.</div>`;
  } else {
    h += `<div class="hist-list">`;
    edits.forEach((e, i) => {
      h += `<div class="hist-item"><span><b>${i + 1}.</b> ${esc(e.what)}</span>${i < edits.length - 1 ? `<button type="button" class="small" data-hjump="${i + 1}">Go back to here</button>` : ""}</div>`;
    });
    redos.forEach((w, i) => {
      h += `<div class="hist-item undone"><span><b>${edits.length + i + 1}.</b> ${esc(w)}</span><button type="button" class="small" data-hjump="${edits.length + i + 1}">Bring back to here</button></div>`;
    });
    h += `</div>`;
  }
  pop.innerHTML = h;
  pop.hidden = false;
  const go = $("histGoReview");
  if (go) go.onclick = () => { pop.hidden = true; setWorkspace("review"); };
  pop.querySelectorAll("[data-hjump]").forEach((b) => {
    b.onclick = () => { pop.hidden = true; editSend("jump", { to: +b.dataset.hjump }); };
  });
}

function wireInspectorSplitter() {
  const sp = $("inspSplitter"), insp = $("panel");
  if (!sp || !insp) return;
  let dragging = false;
  sp.addEventListener("mousedown", (ev) => {
    ev.preventDefault();
    dragging = true;
    document.body.classList.add("resizing");
  });
  window.addEventListener("mousemove", (ev) => {
    if (!dragging) return;
    const w = Math.max(280, Math.min(640, window.innerWidth - ev.clientX));
    insp.style.width = w + "px";
    insp.style.flexBasis = w + "px";
    insp.classList.remove("collapsed");
    resize();
  });
  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("resizing");
    const w = Math.round(insp.getBoundingClientRect().width);
    if (w >= 280) setUI({ inspector_width: w });
  });
  const tog = $("inspToggle");
  if (tog) {
    tog.onclick = () => {
      const collapsed = insp.classList.toggle("collapsed");
      tog.setAttribute("aria-expanded", String(!collapsed));
      tog.title = collapsed ? "Show Inspector" : "Collapse Inspector";
      tog.textContent = collapsed ? "◀" : "▶";
      resize();
    };
  }
}

function wireZoomAndMinimap() {
  const zoomBy = (factor) => {
    if (!S.W || !S.H) return;
    const r = canvas.getBoundingClientRect();
    const cx = r.width / 2, cy = r.height / 2;
    const ns = Math.max(0.05, Math.min(16, view.scale * factor));
    view.ox = cx - (cx - view.ox) * (ns / view.scale);
    view.oy = cy - (cy - view.oy) * (ns / view.scale);
    view.scale = ns;
    normalizeViewX(r.width);
    draw();
    updateZoomPill();
    drawMinimap();
  };
  const zIn = $("zoomIn"), zOut = $("zoomOut"), zFit = $("zoomFit"), zOne = $("zoomOne");
  if (zIn) zIn.onclick = () => zoomBy(1.4);
  if (zOut) zOut.onclick = () => zoomBy(1 / 1.4);
  if (zFit) zFit.onclick = () => { fitView(); draw(); updateZoomPill(); drawMinimap(); };
  if (zOne) zOne.onclick = () => {
    if (!S.W || !S.H) return;
    const r = canvas.getBoundingClientRect();
    const cx = r.width / 2, cy = r.height / 2;
    const ns = 1;
    view.ox = cx - (cx - view.ox) * (ns / view.scale);
    view.oy = cy - (cy - view.oy) * (ns / view.scale);
    view.scale = ns;
    normalizeViewX(r.width);
    draw();
    updateZoomPill();
    drawMinimap();
  };

  const mmTog = $("minimapBtn"), mmWrap = $("minimapWrap"), mc = $("minimapCanvas");
  if (mmTog && mmWrap) {
    mmTog.onclick = () => {
      mmWrap.hidden = !mmWrap.hidden;
      mmTog.setAttribute("aria-expanded", String(!mmWrap.hidden));
      if (!mmWrap.hidden) drawMinimap();
    };
  }
  if (mc) {
    mc.addEventListener("mousedown", (ev) => {
      if (!S.W || !S.H) return;
      const rect = mc.getBoundingClientRect();
      const fx = (ev.clientX - rect.left) / rect.width;
      const fy = (ev.clientY - rect.top) / rect.height;
      const cr = canvas.getBoundingClientRect();
      view.ox = cr.width / 2 - fx * S.W * view.scale;
      view.oy = cr.height / 2 - fy * S.H * view.scale;
      normalizeViewX(cr.width);
      draw();
      drawMinimap();
    });
  }
}

export function setup() {
  S.workspace = "map";
  S.mapDomain = "borders";
  S.inFlight = false;

  // Workspace tabs
  document.querySelectorAll(".ws-tab").forEach((b) => {
    b.onclick = () => setWorkspace(b.dataset.ws);
  });

  // Left Mode Rail
  document.querySelectorAll(".mode-rail [data-domain]").forEach((b) => {
    b.onclick = () => setMapDomain(b.dataset.domain);
  });

  // Top Bar Undo / Redo / History
  if ($("tbUndo")) $("tbUndo").onclick = () => { if (S.ES && S.ES.can_undo) editSend("undo"); };
  if ($("tbRedo")) $("tbRedo").onclick = () => { if (S.ES && S.ES.can_redo) editSend("redo"); };
  if ($("tbHist")) $("tbHist").onclick = (ev) => { ev.stopPropagation(); toggleHistoryPopover(); };
  document.addEventListener("click", (ev) => {
    const pop = $("histPop");
    if (pop && !pop.hidden && !pop.contains(ev.target) && ev.target !== $("tbHist")) pop.hidden = true;
  });

  // System theme live listener
  try {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", () => { if ((S.UI && S.UI.theme) === "system") applyTheme("system"); });
  } catch (e) {}

  // Keep domain and contextual tool strip synced if code switches edit tab directly
  onEvent("tab:changed", (tab) => {
    const dom = TAB_TO_DOMAIN[tab];
    if (dom && dom !== S.mapDomain) {
      S.mapDomain = dom;
      document.querySelectorAll(".mode-rail [data-domain]").forEach((b) => {
        const on = b.dataset.domain === dom;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", String(on));
      });
      document.querySelectorAll(".tool-strip [data-for-domain]").forEach((el) => {
        const domains = el.dataset.forDomain.split(",");
        el.hidden = !domains.includes(dom) && !domains.includes("all");
      });
    }
  });
  onEvent("edit:applied", () => updateTopBarEdits());
  onEvent("map:drawn", () => { updateZoomPill(); drawMinimap(); });

  wireInspectorSplitter();
  wireZoomAndMinimap();
  applyTheme("system");
  setMapDomain("borders");
}
