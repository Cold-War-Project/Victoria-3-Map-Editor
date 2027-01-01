import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { rebuildSelection } from "../map/selection.js";
import { selectCountry, selectState, showCountry, showState, zoomToMask } from "../panel/info.js";
import { pIndex } from "../core/mapdata.js";
import { getJSON } from "../core/api.js";
import { closeWin, openWin } from "../app/dialog.js";
import { setMapDomain, setMapMode, setWorkspace } from "../app/shell.js";
import { openSettings } from "../app/settings.js";
import { openGuide } from "../app/guide.js";
import { showOpen } from "../app/open-mod.js";
import { editPanel } from "../edit/panel.js";
import { waterSel } from "../features/water.js";
// ---------- Search & Command Palette (Ctrl+K) ----------
// Never clobbers the active Map Inspector; fixes dead province links & clamps ArrowDown to rendered rows.

const MAX_SHOWN = 60;

const COMMANDS = [
  { kind: "command", key: "ws:map", label: "Go to 1. Map workspace", why: "Workspace", run: () => setWorkspace("map") },
  { kind: "command", key: "ws:data", label: "Go to 2. Data workspace (States & Countries)", why: "Workspace", run: () => setWorkspace("data") },
  { kind: "command", key: "ws:review", label: "Go to 3. Review & Save workspace", why: "Workspace", run: () => setWorkspace("review") },
  { kind: "command", key: "dom:borders", label: "Borders & Ownership tools", why: "Map domain", run: () => { setWorkspace("map"); setMapDomain("borders"); } },
  { kind: "command", key: "dom:provinces", label: "Provinces & Terrain tools", why: "Map domain", run: () => { setWorkspace("map"); setMapDomain("provinces"); } },
  { kind: "command", key: "dom:water", label: "Water & Maritime tools", why: "Map domain", run: () => { setWorkspace("map"); setMapDomain("water"); } },
  { kind: "command", key: "dom:towns", label: "Towns, Hubs & City Scale tools", why: "Map domain", run: () => { setWorkspace("map"); setMapDomain("towns"); } },
  { kind: "command", key: "dom:roads", label: "Roads & Logistics tools", why: "Map domain", run: () => { setWorkspace("map"); setMapDomain("roads"); } },
  { kind: "command", key: "mode:owners", label: "Map mode: Country Owners (1)", why: "View", run: () => { setWorkspace("map"); setMapMode("owners"); } },
  { kind: "command", key: "mode:states", label: "Map mode: State Regions (2)", why: "View", run: () => { setWorkspace("map"); setMapMode("states"); } },
  { kind: "command", key: "mode:terrain", label: "Map mode: Real Ground Terrain", why: "View", run: () => { setWorkspace("map"); setMapMode("terrain"); } },
  { kind: "command", key: "app:open", label: "Open or Safe Copy a mod…", why: "Mod", run: () => showOpen(true) },
  { kind: "command", key: "app:settings", label: "Open Settings (Theme, Naming, Folders, Blender)", why: "App", run: () => openSettings() },
  { kind: "command", key: "app:manual", label: "Open Illustrated Manual in new tab", why: "Help", run: () => openGuide() },
];

export function openCommandPalette() {
  openWin("cmdmodal");
  const inp = $("search");
  if (inp) {
    inp.value = "";
    S.hits = COMMANDS.slice();
    S.hl = 0;
    showResults();
    inp.focus();
  }
}

function syncEditSelFromMask(mask) {
  if (!S.editOn || !mask || !S.D) return;
  S.editSel.clear();
  waterSel.clear();
  for (let i = 0; i < S.D.provinces.length; i++) {
    if (!mask[i]) continue;
    if (S.D.ptype[i] === 0) S.editSel.add(i);
    else waterSel.add(S.D.provinces[i]);
  }
  editPanel();
}

export async function goTo(hit) {
  if (!hit) return;
  closeWin("cmdmodal");
  if (hit.kind === "command" && hit.run) { hit.run(); return; }
  await setWorkspace("map");
  if (hit.kind === "country") {
    selectCountry(hit.key);
    syncEditSelFromMask(S.selMask);
    if (!S.editOn) await showCountry(hit.key);
    zoomToMask(S.selMask, 3);
  } else if (hit.kind === "state") {
    const i = S.D.states.findIndex((s) => s.key === hit.key);
    selectState(i);
    syncEditSelFromMask(S.selMask);
    if (!S.editOn) {
      const s = await getJSON(`/api/info?kind=state&key=${encodeURIComponent(hit.key)}`);
      showState(s, null);
    }
    zoomToMask(S.selMask, 6);
  } else if (hit.kind === "province") {
    const k = pIndex(hit.key);
    if (k < 0) return;
    const m = new Uint8Array(S.D.provinces.length + 1);
    m[k] = 1;
    S.selState = -1;
    S.selMask = m;
    rebuildSelection();
    syncEditSelFromMask(m);
    if (!S.editOn) {
      const pinfo = await getJSON(`/api/info?kind=province&key=${encodeURIComponent(hit.key)}`);
      const st = S.D.pstate[k];
      const s = st >= 0 ? await getJSON(`/api/info?kind=state&key=${encodeURIComponent(S.D.states[st].key)}`) : null;
      showState(s, pinfo);
    }
    zoomToMask(m, 10);
  }
}

export function showResults() {
  const R = $("results");
  if (!R) return;
  const shown = S.hits.slice(0, MAX_SHOWN);
  if (!shown.length) { R.innerHTML = '<div class="sub">Nothing found.</div>'; return; }
  S.hl = Math.max(0, Math.min(shown.length - 1, S.hl));
  R.innerHTML = shown.map((h, i) =>
    `<div role="option" aria-selected="${i === S.hl}" data-i="${i}" class="cmd-row${i === S.hl ? " hl" : ""}">` +
    `<span><span class="kind">${esc(h.kind)}</span>${esc(h.label)}</span>` +
    `<span class="sub">${esc(h.why || "")}${h.kind !== "command" ? " · " + esc(h.key) : ""}</span></div>`
  ).join("");
  const active = R.querySelector(".cmd-row.hl");
  if (active && active.scrollIntoView) active.scrollIntoView({ block: "nearest" });
}

export function showAllHits() {
  const stateSet = new Set(S.hits.filter((h) => h.kind === "state").map((h) => h.key));
  const tagSet = new Set(S.hits.filter((h) => h.kind === "country").map((h) => h.key));
  const provSet = new Set(S.hits.filter((h) => h.kind === "province").map((h) => h.key));
  const tagIdx = new Set(S.D.countries.map((c, i) => (tagSet.has(c.tag) ? i : -1)));
  S.selState = -1;
  S.selMask = new Uint8Array(S.D.provinces.length + 1);
  for (let k = 0; k < S.D.provinces.length; k++) {
    const st = S.D.pstate[k];
    if ((st >= 0 && stateSet.has(S.D.states[st].key)) || (S.D.ptype[k] === 0 && tagIdx.has(S.D.powner[k])) || provSet.has(S.D.provinces[k])) {
      S.selMask[k] = 1;
    }
  }
  closeWin("cmdmodal");
  rebuildSelection();
  zoomToMask(S.selMask, 4);
}

// what this part of the page does when the page starts
export function setup() {
  S.searchTimer = null; S.hits = []; S.hl = 0;
  if ($("cmdBtn")) $("cmdBtn").onclick = openCommandPalette;
  if ($("cmdClose")) $("cmdClose").onclick = () => closeWin("cmdmodal");

  const inp = $("search");
  if (inp) {
    inp.addEventListener("input", () => {
      clearTimeout(S.searchTimer);
      const q = inp.value.trim();
      const ql = q.toLowerCase();
      const cmdHits = COMMANDS.filter((c) => !ql || c.label.toLowerCase().includes(ql) || c.why.toLowerCase().includes(ql));
      if (q.length < 2 || !S.D) {
        S.hits = cmdHits;
        S.hl = 0;
        showResults();
        return;
      }
      S.searchTimer = setTimeout(async () => {
        const apiHits = await getJSON("/api/find?limit=150&q=" + encodeURIComponent(q)).catch(() => []);
        S.hits = [...apiHits, ...cmdHits];
        S.hl = 0;
        showResults();
      }, 150);
    });
    inp.addEventListener("keydown", (ev) => {
      const shownCount = Math.min(MAX_SHOWN, S.hits.length);
      if (ev.key === "ArrowDown") {
        S.hl = shownCount ? Math.min(shownCount - 1, S.hl + 1) : 0;
        showResults();
        ev.preventDefault();
      } else if (ev.key === "ArrowUp") {
        S.hl = Math.max(0, S.hl - 1);
        showResults();
        ev.preventDefault();
      } else if (ev.key === "Enter" && S.hits[S.hl]) {
        ev.preventDefault();
        if (ev.shiftKey) showAllHits();
        else goTo(S.hits[S.hl]);
      }
    });
  }
  if ($("results")) {
    $("results").addEventListener("mousedown", (ev) => {
      const d = ev.target.closest("[data-i]");
      if (!d) return;
      ev.preventDefault();
      goTo(S.hits[+d.dataset.i]);
    });
  }
}
