import { onKeyDown } from "../core/tools.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { showWelcome } from "../map/load.js";
import { showDiffSummary } from "./compare.js";
import { render } from "../map/draw.js";
import { selectCountry, selectState, showCountry, showState, zoomToMask } from "../panel/info.js";
import { showLensSummary } from "./lenses.js";
import { pIndex } from "../core/mapdata.js";
import { getJSON } from "../core/api.js";
// ---------- jumping to a search result ----------
export async function goTo(hit) {
  if (hit.kind === "country") {
    await showCountry(hit.key);
    selectCountry(hit.key);
    zoomToMask(S.selMask, 3);
  } else if (hit.kind === "state") {
    const i = S.D.states.findIndex((s) => s.key === hit.key);
    const s = await getJSON(`/api/info?kind=state&key=${encodeURIComponent(hit.key)}`);
    showState(s, null);
    selectState(i);
    zoomToMask(S.selMask, 6);
  } else if (hit.kind === "province") {
    const k = pIndex(hit.key);
    if (k < 0) return;
    const pinfo = await getJSON(`/api/info?kind=province&key=${hit.key}`);
    const st = S.D.pstate[k];
    const s = st >= 0 ? await getJSON(`/api/info?kind=state&key=${S.D.states[st].key}`) : null;
    showState(s, pinfo);
    selectState(st);
    const m = new Uint8Array(S.D.provinces.length); m[k] = 1;
    zoomToMask(m, 10);
  }
}
export function showResults() {
  const R = $("results");
  if (!S.hits.length) { R.innerHTML = '<div class="why">Nothing found.</div>'; R.style.display = "block"; return; }
  const onMap = S.hits.filter((h) => h.kind !== "province").length;
  R.innerHTML = (onMap > 1 ? `<div data-i="all" class="all">▶ Show all ${fmt(S.hits.length)} results on the map</div>` : "") +
    S.hits.slice(0, 60).map((h, i) => `<div data-i="${i}" class="${i === S.hl ? "hl" : ""}"><span class="kind">${esc(h.kind)}</span>${esc(h.label)}<span class="why">${esc(h.why)} · ${esc(h.key)}</span></div>`).join("");
  R.style.display = "block";
}
export function showAllHits() {
  const stateSet = new Set(S.hits.filter((h) => h.kind === "state").map((h) => h.key));
  const tagSet = new Set(S.hits.filter((h) => h.kind === "country").map((h) => h.key));
  const tagIdx = new Set(S.D.countries.map((c, i) => (tagSet.has(c.tag) ? i : -1)));
  S.selState = -1;
  S.selMask = new Uint8Array(S.D.provinces.length + 1);
  for (let k = 0; k < S.D.provinces.length; k++) {
    const st = S.D.pstate[k];
    if ((st >= 0 && stateSet.has(S.D.states[st].key)) || (S.D.ptype[k] === 0 && tagIdx.has(S.D.powner[k]))) S.selMask[k] = 1;
  }
  render();
  zoomToMask(S.selMask, 4);
  const q = $("search").value.trim();
  $("panel").innerHTML = `<h2>“${esc(q)}”</h2><div class="sub">${fmt(S.hits.length)} results, striped on the map</div>
    <table>${S.hits.map((h) => `<tr><td><a href="#" data-${h.kind === "country" ? "country" : "state"}="${esc(h.kind === "province" ? "" : h.key)}" style="color:var(--text)">${esc(h.label)}</a><div class="sub">${esc(h.why)}</div></td><td class="n sub">${esc(h.kind)}</td></tr>`).join("")}</table>
    <p class="hint">Press Esc to clear the stripes.</p>`;
}

// what this part of the page does when the page starts
export function setup() {

  // ---------- search box ----------
  S.searchTimer = null; S.hits = []; S.hl = 0;
  $("search").addEventListener("input", () => {
    clearTimeout(S.searchTimer);
    const q = $("search").value.trim();
    if (q.length < 2 || !S.D) { $("results").style.display = "none"; return; }
    S.searchTimer = setTimeout(async () => {
      S.hits = await getJSON("/api/find?limit=1500&q=" + encodeURIComponent(q));
      S.hl = 0; showResults();
    }, 200);
  });
  $("search").addEventListener("keydown", (ev) => {
    if ($("results").style.display !== "block") return;
    if (ev.key === "ArrowDown") { S.hl = Math.min(S.hits.length - 1, S.hl + 1); showResults(); ev.preventDefault(); }
    else if (ev.key === "ArrowUp") { S.hl = Math.max(0, S.hl - 1); showResults(); ev.preventDefault(); }
    else if (ev.key === "Enter" && S.hits[S.hl]) { $("results").style.display = "none"; if (ev.shiftKey) showAllHits(); else goTo(S.hits[S.hl]); }
    else if (ev.key === "Escape") $("results").style.display = "none";
  });
  $("results").addEventListener("mousedown", (ev) => {
    const d = ev.target.closest("[data-i]"); if (!d) return;
    ev.preventDefault();
    $("results").style.display = "none";
    if (d.dataset.i === "all") showAllHits(); else goTo(S.hits[+d.dataset.i]);
  });
  $("search").addEventListener("blur", () => setTimeout(() => ($("results").style.display = "none"), 150));
  onKeyDown((ev) => {
    if (ev.key === "Escape" && !S.editOn && document.activeElement !== $("search") && S.selMask) {
      S.selState = -1; S.selMask = null; render();
      if (S.mode === "changes" && S.diff) showDiffSummary(); else if (S.mode === "lens" && S.LENS) showLensSummary(); else showWelcome();
    }
  });
}
