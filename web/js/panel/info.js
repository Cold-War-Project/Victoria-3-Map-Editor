import { S } from "../core/store.js";
import { $, esc, fmt, pretty } from "../core/dom.js";
import { render } from "../map/draw.js";
import { draw, provAt } from "../map/view.js";
import { goTo } from "../view/search.js";
import { fillLensBox } from "../view/lenses.js";
import { straitAt, straitPanel } from "../view/straits.js";
import { routeClick } from "../view/routes-sea.js";
import { landClick } from "../view/routes-land.js";
import { editClick } from "../edit/edit.js";
import { traitByKey, traitEffects } from "../features/traits.js";
import { canvas, view } from "../core/canvas.js";
import { errorAnswer, getJSON } from "../core/api.js";
// ---------- side panel ----------
export async function clickAt(ev) {
  if (S.routeOn) { if (S.routeMode === "land") landClick(ev); else routeClick(ev); return; }
  if (S.editOn) { editClick(ev); return; }
  const adj = straitAt(ev);
  if (adj) { straitPanel(adj); return; }
  const h = provAt(ev);
  if (h.i < 0) return;
  S.selProv = h.i;
  const newState = S.D.pstate[h.i];
  const pinfo = await getJSON(`/api/info?kind=province&key=${S.D.provinces[h.i]}`);
  const sinfo = newState >= 0 ? await getJSON(`/api/info?kind=state&key=${S.D.states[newState].key}`) : null;
  showState(sinfo, pinfo);
  if (newState !== S.selState) selectState(newState);
}
export function selectState(i) {
  S.selState = i;
  if (i < 0) S.selMask = null;
  else { S.selMask = new Uint8Array(S.D.provinces.length + 1); S.D.pstate.forEach((s, k) => { if (s === i) S.selMask[k] = 1; }); }
  render();
}
export function selectCountry(tag) {
  const c = S.D.countries.findIndex((x) => x.tag === tag);
  S.selState = -1;
  S.selMask = new Uint8Array(S.D.provinces.length + 1);
  S.D.powner.forEach((o, k) => { if (o === c && S.D.ptype[k] === 0) S.selMask[k] = 1; });
  render();
}
export function zoomToMask(mask, maxScale) {
  let x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1;
  for (let k = 0; k < S.D.provinces.length; k++) {
    if (!mask[k] || S.bx1[k] < 0) continue;
    x0 = Math.min(x0, S.bx0[k]); y0 = Math.min(y0, S.by0[k]); x1 = Math.max(x1, S.bx1[k]); y1 = Math.max(y1, S.by1[k]);
  }
  if (x1 < 0) return;
  const r = canvas.getBoundingClientRect();
  const w = Math.max(40, x1 - x0), h = Math.max(40, y1 - y0);
  view.scale = Math.min(maxScale || 6, r.width / (w * 1.6), r.height / (h * 1.6));
  view.ox = r.width / 2 - ((x0 + x1) / 2) * view.scale;
  view.oy = r.height / 2 - ((y0 + y1) / 2) * view.scale;
  draw();
}
export function countryChip(tag, extra) {
  const c = S.D.countries.find((c) => c.tag === tag);
  const col = c ? `rgb(${c.color})` : "#888";
  return `<span class="chip" role="button" tabindex="0" data-country="${esc(tag)}"><span class="sw" style="background:${col}"></span>${esc(c ? c.name : tag)} <span class="key">${esc(tag)}</span>${extra || ""}</span>`;
}
export function showState(s, pv) {
  let h = "";
  if (s) {
    h += `<h2>${esc(s.name)}</h2><div class="key">${esc(s.key)} · id ${esc(s.id)} · ${esc(s.defined_in)}</div><div id="chg"></div><div id="lensbox"></div>`;
    if (s.sea) {
      h += `<h3>Sea zone</h3><div class="hint">${s.province_count} province(s).</div>`;
    } else {
      h += `<h3>Owners</h3>` + (s.owners.length ? s.owners.map((o) => countryChip(o.tag, ` <span class="sub">${o.provinces} prov${o.state_type !== "incorporated" ? " · " + esc(o.state_type) : ""}</span>`)).join("") : '<div class="hint">Nobody owns this state at the start.</div>');
      h += `<h3>Population</h3><div class="big">${fmt(s.population)}</div>`;
      const maxC = s.top_cultures.length ? s.top_cultures[0][1] : 1;
      h += `<table>${s.top_cultures.map(([c, n]) => `<tr><td>${esc(pretty(c))}<div class="bar" style="width:${(n / maxC) * 100}%"></div></td><td class="n">${fmt(n)}</td></tr>`).join("")}</table>`;
      if (s.homelands.length) h += `<h3>Homeland of</h3>${s.homelands.map((c) => `<span class="tag">${esc(pretty(c))}</span>`).join("")}`;
      if (s.claims.length) h += `<h3>Claimed by</h3>${s.claims.map((t) => countryChip(t)).join("")}`;
      h += `<h3>Land</h3><table>
        <tr><td>Arable land</td><td class="n">${esc(s.arable_land ?? "–")}</td></tr>
        <tr><td>Subsistence</td><td class="n">${esc(pretty(s.subsistence_building))}</td></tr>
        <tr><td>Provinces</td><td class="n">${s.province_count}</td></tr>
        <tr><td>Naval exit</td><td class="n">${esc(s.naval_exit_id ?? "–")}</td></tr></table>`;
      if (s.arable_resources.length) h += `<h3>Farms allowed</h3>${s.arable_resources.map((r) => `<span class="tag">${esc(pretty(r))}</span>`).join("")}`;
      const capped = Object.entries(s.capped_resources);
      if (capped.length || s.resources.length) {
        h += `<h3>Resources</h3><table><tr><td class="sub">Building</td><td class="n sub">Discovered</td><td class="n sub">Undiscovered</td></tr>`;
        h += capped.map(([k, v]) => `<tr><td>${esc(pretty(k))}</td><td class="n">${esc(v)}</td><td class="n">–</td></tr>`).join("");
        h += s.resources.map((r) => `<tr><td>${esc(pretty(r.type))}</td><td class="n">${fmt(r.discovered)}</td><td class="n">${fmt(r.undiscovered)}</td></tr>`).join("");
        h += `</table>`;
      }
      if (s.traits.length) h += `<h3>Traits</h3>${s.traits.map((t) => { const x = S.TRD && traitByKey(t); return `<span class="tag" title="${esc(x ? traitEffects(x) : t)}">${esc(x && x.name ? x.name : pretty(t))}</span>`; }).join("")}`;
      const locs = Object.entries(s.locators);
      if (locs.length) h += `<h3>Locator provinces</h3><table>${locs.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v.name || "")}</td><td class="n key">${esc(v.province)}</td></tr>`).join("")}</table>`;
    }
  } else {
    h += `<h2>Not in any state</h2><div class="hint">This province isn't listed in any state region file.</div><div id="lensbox"></div>`;
  }
  if (pv) {
    h += `<h3>Province clicked</h3><table>
      <tr><td>Id</td><td class="n key">${esc(pv.id)}</td></tr>
      <tr><td>Type</td><td class="n">${esc(pv.type)}</td></tr>
      <tr><td>Terrain</td><td class="n">${esc(pv.terrain || "–")}</td></tr>
      <tr><td>Owner</td><td class="n">${esc(pv.owner_name || "–")}</td></tr>
      ${pv.is_locator_for.length ? `<tr><td>Locator for</td><td class="n">${esc(pv.is_locator_for.join(", "))}</td></tr>` : ""}</table>`;
  }
  $("panel").innerHTML = h;
  $("panel").scrollTop = 0;
  if (S.mode === "lens" && S.LENS) fillLensBox(s, pv);
  if (s && S.mode === "changes" && S.diff) {
    getJSON(`/api/diff/state?key=${encodeURIComponent(s.key)}&against=${encodeURIComponent(S.against)}`).then((c) => {
      const box = $("chg"); if (!box) return;
      box.innerHTML = c.changes.length
        ? `<div class="changes"><b>Changed compared with ${esc(S.diff.name)}</b>${c.changes.map((x) => `<div>• ${esc(x)}</div>`).join("")}</div>`
        : `<div class="changes same">Same as ${esc(S.diff.name)}.</div>`;
    });
  }
}
export async function showCountry(tag) {
  const c = await getJSON(`/api/info?kind=country&key=${encodeURIComponent(tag)}`).catch(errorAnswer);
  if (!c || c.error) return;
  let h = `<h2><span class="sw" style="display:inline-block;background:rgb(${c.color})"></span> ${esc(c.name)}</h2>
    <div class="key">${esc(c.tag)} · ${esc(c.tier || "")} · ${esc(c.type || "")} · ${esc(c.defined_in)}</div>
    <h3>Population</h3><div class="big">${fmt(c.population)}</div><div class="sub">${c.state_count} states · capital ${esc(c.capital || "–")}</div>`;
  if (c.cultures.length) h += `<h3>Primary cultures</h3>${c.cultures.map((x) => `<span class="tag">${esc(pretty(x))}</span>`).join("")}`;
  h += `<h3>States</h3><table>${c.states.map((s) => `<tr><td><a href="#" data-state="${esc(s.key)}" style="color:var(--text)">${esc(s.name)}</a>${s.state_type !== "incorporated" ? ` <span class="sub">${esc(s.state_type)}</span>` : ""}</td><td class="n">${fmt(s.population)}</td></tr>`).join("")}</table>`;
  $("panel").innerHTML = h; $("panel").scrollTop = 0;
}

// what this part of the page does when the page starts
export function setup() {
  // Enter or Space on a country chip or a problem row that goes somewhere: the same as a click
  $("panel").addEventListener("keydown", (ev) => {
    if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches("[data-country], .issue.click")) { ev.preventDefault(); ev.target.click(); }
  });
  $("panel").addEventListener("click", async (ev) => {
    const chip = ev.target.closest("[data-country]");
    if (chip) return goTo({ kind: "country", key: chip.dataset.country });
    const st = ev.target.closest("[data-state]");
    if (st && st.dataset.state) { ev.preventDefault(); return goTo({ kind: "state", key: st.dataset.state }); }
    const pr = ev.target.closest("[data-prov]");
    if (pr) return goTo({ kind: "province", key: pr.dataset.prov });
  });
}
