import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt, pretty } from "../core/dom.js";
import { status } from "../map/load.js";
import { RAMP, ramp } from "../map/colours.js";
import { render } from "../map/draw.js";
import { showState } from "../panel/info.js";
import { adjacencyProblems, loadAdj, toggleStraits } from "./straits.js";
import { loadPictures, misplacedPictures, pictureProblems } from "../features/pictures.js";
import { refreshEditStatus } from "../edit/edit.js";
import { editSend } from "../edit/send.js";
import { NONE, pCount } from "../core/mapdata.js";
import { getJSON } from "../core/api.js";
// ---------- map mode buttons ----------
export async function loadLensList() {
  S.lensList = await getJSON("/api/lenses");
  const groups = { Map: "Map modes", Assess: "Assessments", Check: "Checks" };
  let h = '<option value="">More…</option>';
  for (const [g, label] of Object.entries(groups)) {
    h += `<optgroup label="${label}">` + S.lensList.filter((l) => l.group === g).map((l) => `<option value="${l.id}">${esc(l.label)}</option>`).join("") + "</optgroup>";
  }
  $("lensSel").innerHTML = h;
}
export async function loadLens() {
  status('<span class="busy">Working it out…</span>');
  const def = S.lensList.find((l) => l.id === S.lensId);
  const r = S.lensId === "provsize" ? await provSizeLens() : S.lensId === "noport" ? noPortLens() : await getJSON(`/api/lens?id=${S.lensId}&opt=${encodeURIComponent(S.lensOpt || "")}`);
  r.id = S.lensId; r.opt = S.lensOpt; r.def = def;
  r.title = def.label + (S.lensOpt ? ": " + pretty(S.lensOpt) : "");
  const N = S.D.provinces.length;
  r.colours = new Array(N);
  r.perProv = new Array(N);
  const nums = r.kind === "ramp" ? Object.values(r.values).filter((v) => typeof v === "number") : [];
  const f = (v) => (r.log ? Math.log10(Math.max(1, v)) : v);
  r.min = nums.length ? Math.min(...nums) : 0; r.max = nums.length ? Math.max(...nums) : 1;
  if (r.range) { r.min = r.range[0]; r.max = r.range[1]; }  // colour scale over the typical values; the rest get the end colours
  const lo = f(r.min), hi = f(r.max) === lo ? lo + 1 : f(r.max);
  const cat = {}; (r.categories || []).forEach((c) => (cat[c.value] = c));
  for (let i = 0; i < N; i++) {
    let v;
    if (r.scope === "province") v = r.values[S.D.provinces[i]];
    else { const st = S.D.pstate[i]; v = st >= 0 ? r.values[S.D.states[st].key] : undefined; }
    if (r.province_values && r.province_values[S.D.provinces[i]] !== undefined) v = r.province_values[S.D.provinces[i]];
    r.perProv[i] = v;
    if (v === undefined || v === null) continue;
    r.colours[i] = r.kind === "ramp" ? ramp((f(v) - lo) / (hi - lo)) : cat[v] ? cat[v].color : undefined;
  }
  r.cat = cat;
  S.LENS = r;
  if (S.lensId === "problems") {
    if (!S.ES) await refreshEditStatus();
    S.PROBLEMS = await getJSON("/api/problems");
    await loadAdj();
    let picIssues = [];
    try { picIssues = pictureProblems(misplacedPictures(await loadPictures(true))); } catch (e) { console.warn("picture check", e); }
    const extra = adjacencyProblems().concat(picIssues);
    const rank = { error: 0, warning: 1, note: 2 };
    S.PROBLEMS = S.PROBLEMS.concat(extra).sort((a, b) => rank[a.severity] - rank[b.severity]);
    const idx = new Map(S.D.provinces.map((p, i) => [p, i]));
    for (const i of extra) for (const p of i.provinces) if (idx.has(p)) r.colours[idx.get(p)] = r.cat[i.severity].color;
    for (const i of extra) r.count[i.severity]++;
    if (extra.length && !S.showStraits) toggleStraits();
  }
  if (S.selState < 0) showLensSummary();
  else { const s = await getJSON(`/api/info?kind=state&key=${S.D.states[S.selState].key}`); showState(s, null); }
  status(`<span><b>${esc(S.D.name)}</b></span><span>${esc(r.title)}</span>`);
}
// Province size (owner's pick 2026-12-05): worked out here from the province picture, land only.
// The lists show states by average province size, to find where fronts would take big bites.
export async function provSizeLens() {
  // wasteland (a state's impassable provinces) is left out: no front crosses it
  if (!S.LAND) S.LAND = await getJSON("/api/land").catch(() => null);
  const waste = new Set((S.LAND && S.LAND.impassable) || []);
  pCount();
  const values = {}, sum = {}, cnt = {};
  for (let i = 0; i < S.D.provinces.length; i++) {
    if (S.D.ptype[i] !== 0 || !S.pCount[i] || waste.has(S.D.provinces[i])) continue;
    values[S.D.provinces[i]] = S.pCount[i];
    const st = S.D.pstate[i];
    if (st >= 0) { const k = S.D.states[st].key; sum[k] = (sum[k] || 0) + S.pCount[i]; cnt[k] = (cnt[k] || 0) + 1; }
  }
  const summary = {};
  for (const k in sum) summary[k] = Math.round(sum[k] / cnt[k]);
  const sorted = Object.values(values).sort((a, b) => a - b);
  const pc = (q) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] || 1;
  return { scope: "province", kind: "ramp", unit: "pixels", log: true, values, summary, summary_unit: "px on average",
           range: [pc(0.05), pc(0.95)] };
}
export function noPortLens() {
  // a land state is on the coast if one of its land provinces touches a sea province (lakes don't count)
  const coast = new Set(), w = S.W, n = S.pidx.length;
  for (let k = 0; k < n; k++) {
    const a = S.pidx[k];
    if (a === NONE) continue;
    const x = k % w, nb = [x + 1 < w ? k + 1 : -1, k + w < n ? k + w : -1];
    for (const j of nb) {
      if (j < 0) continue;
      const c = S.pidx[j];
      if (c === NONE || c === a) continue;
      if (S.D.ptype[a] === 0 && S.D.ptype[c] === 1 && S.D.pstate[a] >= 0) coast.add(S.D.pstate[a]);
      else if (S.D.ptype[c] === 0 && S.D.ptype[a] === 1 && S.D.pstate[c] >= 0) coast.add(S.D.pstate[c]);
    }
  }
  const values = {};
  for (const st of coast) { const s = S.D.states[st]; if (!s.sea) values[s.key] = s.port ? "port" : "noport"; }
  return { scope: "state", kind: "category", values, categories: [
    { value: "noport", label: "Coast, but no port", color: [213, 94, 0] },
    { value: "port", label: "Coast with a port", color: [86, 180, 233] }] };
}
export function lensValue(i) { return S.LENS.perProv[i]; }
export function lensText(v) {
  if (typeof v === "number") return fmt(v) + (S.LENS.unit ? " " + S.LENS.unit : "");
  return S.LENS.cat[v] ? S.LENS.cat[v].label : String(v);
}
export function lensLegend(L) {
  const def = S.LENS ? S.LENS.def : S.lensList.find((l) => l.id === S.lensId);
  if (!def) { L.style.display = "none"; return; }
  let h = `<b>${esc(def.label)}</b><div class="desc">${esc(def.description)}</div>`;
  if (def.options) h += `${esc(def.option_label)}: <select aria-label="${esc(def.option_label)}" id="lensOpt">${def.options.map((o) => `<option value="${esc(o)}"${o === S.lensOpt ? " selected" : ""}>${esc(pretty(o))}</option>`).join("")}</select>`;
  if (S.LENS && S.LENS.kind === "ramp") {
    const stops = RAMP.map((c, i) => `rgb(${c}) ${(i / (RAMP.length - 1)) * 100}%`).join(",");
    h += `<div class="ramp" role="img" aria-label="Colour scale: dark for low, bright for high" style="background:linear-gradient(90deg,${stops})"></div><div class="ends"><span>${S.LENS.range ? "≤ " : ""}${fmt(S.LENS.min)}</span><span>${esc(S.LENS.unit || "")}${S.LENS.log ? " (log scale)" : ""}</span><span>${S.LENS.range ? "≥ " : ""}${fmt(S.LENS.max)}</span></div>`;
  } else if (S.LENS && S.LENS.categories && !S.LENS.hide_legend) {
    h += `<div style="margin-top:6px">${S.LENS.categories.map((c) => `<div><span class="sq" style="background:rgb(${c.color})"></span>${esc(c.label)}</div>`).join("")}</div>`;
  }
  if (S.LENS && S.LENS.count) h += `<div class="desc">${S.LENS.count.error} errors · ${S.LENS.count.warning} warnings · ${S.LENS.count.note} notes</div>`;
  L.innerHTML = h; L.style.display = "block";
}
export function canFix() { return !!(S.ES && S.ES.editable); }
export function fixBtnHtml(i) {
  if (!i.button || !canFix()) return "";
  const n = S.FIXES.push(i.button) - 1;
  return `<div class="row" style="margin-top:6px"><button class="fixbtn" data-fix="${n}">${esc(i.button.label)}</button></div><div class="fixform" id="fixform${n}"></div>`;
}
export function issueHtml(i, clickable) {
  const target = !clickable ? "" : i.state ? `data-state="${esc(i.state)}"` : i.provinces.length ? `data-prov="${esc(i.provinces[0])}"` : "";
  return `<div class="issue ${i.severity}${target ? " click" : ""}" ${target}${target ? ' tabindex="0"' : ""}>
    <b>${esc(i.severity[0].toUpperCase() + i.severity.slice(1))}:</b> ${esc(i.what)}
    <div class="fix"><b>How to fix:</b> ${esc(i.fix)}</div>${fixBtnHtml(i)}</div>`;
}
export function fixAllHtml(list) {
  if (!canFix()) return "";
  const groups = new Map();
  for (const i of list) if (i.button && i.button.group) {
    const g = groups.get(i.button.group) || { label: i.button.group_label, items: [] };
    g.items.push(i.button.item); groups.set(i.button.group, g);
  }
  const rows = [...groups.values()].filter((g) => g.items.length > 1);
  if (!rows.length) return "";
  return `<h3>Fix all like this</h3><div class="hint">Each button fixes every problem of that kind at once, as one edit you can undo.</div>` +
    rows.map((g) => `<div class="row" style="margin-top:6px"><button class="fixbtn" data-fix="${S.FIXES.push({ all: g.items }) - 1}">Fix all ${g.items.length} ${esc(g.label)}</button></div>`).join("");
}
export function fixSend(items) {
  return editSend("op", { op: { op: "fix", fixes: items } }).then((j) => {
    if (j) status(`<span>Fixed. It's an edit like any other: Undo (Ctrl+Z) takes it back.</span><span>${S.ES.edits.length} edit(s) waiting to be saved.</span>`);
  });
}
export function fixClick(ev) {
  const go = ev.target.closest("[data-fixgo]");
  if (go) {
    ev.stopPropagation(); ev.preventDefault();
    const b = S.FIXES[+go.dataset.fixgo], v = $("fixsel" + go.dataset.fixgo).value;
    return fixSend([{ fix: "pops", state: b.state, tag: b.tag, to: v === "-" ? "" : v }]);
  }
  if (ev.target.closest(".fixform")) { ev.stopPropagation(); return; }
  const el = ev.target.closest("[data-fix]");
  if (!el) return;
  ev.stopPropagation(); ev.preventDefault();
  const n = +el.dataset.fix, b = S.FIXES[n];
  if (b.all) return fixSend(b.all);
  if (b.choice === "pops") {
    const box = $("fixform" + n);
    if (box.innerHTML) { box.innerHTML = ""; return; }
    const cname = (t) => (S.D.countries.find((c) => c.tag === t) || { name: t }).name;
    const owners = b.owners.slice().sort((a, c) => cname(a).localeCompare(cname(c)));
    box.innerHTML = `<div class="sub" style="margin-top:6px">${esc(cname(b.tag))} (${esc(b.tag)}) has ${fmt(b.people)} people here but owns none of the state. What should happen to them?</div>
      <select aria-label="Choose" id="fixsel${n}" class="keep-order" style="margin-top:4px">${owners.map((t) => `<option value="${esc(t)}">Give them to ${esc(cname(t))} (${esc(t)})</option>`).join("")}<option value="-">Delete them</option></select>
      <div class="row" style="margin-top:6px"><button class="main" data-fixgo="${n}">Fix it</button></div>
      <div class="sub">Pops given to an owner join its matching pops (same culture, religion and type).</div>`;
    return;
  }
  return fixSend([b.item]);
}
export function showLensSummary() {
  if (!S.LENS) return;
  let h = `<h2>${esc(S.LENS.title)}</h2><div class="hint">${esc(S.LENS.def.description)}</div>`;
  if (S.lensId === "problems") {
    S.FIXES = [];
    h += S.PROBLEMS.length ? fixAllHtml(S.PROBLEMS) + `<h3>${S.PROBLEMS.length} found</h3>` + S.PROBLEMS.slice(0, 300).map((i) => issueHtml(i, true)).join("")
      : '<h3>All clear</h3><div class="hint">The checker found nothing wrong.</div>';
  } else if (S.LENS.kind === "ramp") {
    const rows = Object.entries(S.LENS.summary || S.LENS.values).filter(([k]) => S.LENS.summary || S.LENS.scope === "state").sort((a, b) => b[1] - a[1]);
    const byCountry = S.LENS.summary_kind === "country";
    const name = (k) => byCountry ? (S.D.countries.find((c) => c.tag === k) || { name: k }).name + ` (${k})` : (S.D.states.find((s) => s.key === k) || { name: k }).name;
    const tr = ([k, v]) => `<tr><td>${byCountry ? esc(name(k)) : `<a href="#" data-state="${esc(k)}" style="color:var(--text)">${esc(name(k))}</a>`}</td><td class="n">${fmt(v)}${S.LENS.summary_unit ? " " + esc(S.LENS.summary_unit) : ""}</td></tr>`;
    if (rows.length) {
      h += `<h3>Highest</h3><table>${rows.slice(0, 12).map(tr).join("")}</table>`;
      h += `<h3>Lowest</h3><table>${rows.slice(-12).reverse().map(tr).join("")}</table>`;
    }
  } else if (S.LENS.categories && !S.LENS.hide_legend) {
    const counts = {};
    for (const v of Object.values(S.LENS.values)) counts[v] = (counts[v] || 0) + 1;
    h += `<h3>${S.LENS.scope === "state" ? "States" : "Provinces"}</h3><table>${S.LENS.categories.map((c) => `<tr><td><span class="sq" style="display:inline-block;width:10px;height:10px;margin-right:6px;background:rgb(${c.color})"></span>${esc(c.label)}</td><td class="n">${fmt(counts[c.value] || 0)}</td></tr>`).join("")}</table>`;
  }
  h += `<p class="hint">Click a state for its details. Press Esc to come back here.</p>`;
  $("panel").innerHTML = h; $("panel").scrollTop = 0;
}
export function fillLensBox(s, pv) {
  const box = $("lensbox"); if (!box) return;
  if (S.lensId === "problems") {
    const mine = S.PROBLEMS.filter((i) => (s && i.state === s.key) || (pv && i.provinces.includes(pv.id)));
    S.FIXES = [];
    box.innerHTML = mine.length ? mine.map((i) => issueHtml(i, false)).join("") : '<div class="lensbox">No problems found here.</div>';
    return;
  }
  let v;
  if (S.LENS.scope === "province" && pv) v = S.LENS.values[pv.id];
  else if (s) v = S.LENS.values[s.key];
  const avg = S.LENS.summary && s && S.LENS.summary[s.key] !== undefined ? ` · state average ${fmt(S.LENS.summary[s.key])} pixels` : "";
  box.innerHTML = `<div class="lensbox"><b>${esc(S.LENS.title)}:</b> ${v === undefined ? "–" : esc(lensText(v))}${avg}</div>`;
}

// what this part of the page does when the page starts
export function setup() {
  onEvent("edit:applied", () => { S.LENS = null; S.PROBLEMS = null; });
  $("modes").addEventListener("click", (ev) => {
    const b = ev.target.closest("button"); if (!b || !b.dataset.mode) return;
    S.mode = b.dataset.mode;
    for (const x of $("modes").querySelectorAll("[data-mode]")) x.classList.toggle("on", x === b);
    $("lensSel").value = ""; $("lensSel").classList.remove("on");
    status('<span class="busy">Drawing…</span>');
    setTimeout(() => { render(); status(`<span><b>${esc(S.D.name)}</b></span><span>${b.textContent} map</span>`); }, 10);
  });

  // ---------- more map modes ("lenses") ----------
  S.lensList = []; S.lensId = null; S.lensOpt = null; S.LENS = null; S.PROBLEMS = null;
  $("lensSel").addEventListener("change", () => {
    const id = $("lensSel").value;
    if (!id) return;
    const def = S.lensList.find((l) => l.id === id);
    S.lensId = id;
    S.lensOpt = def.options ? (def.options.includes(S.lensOpt) ? S.lensOpt : def.options[0]) : null;
    S.mode = "lens";
    for (const x of $("modes").querySelectorAll("[data-mode]")) x.classList.remove("on");
    $("lensSel").classList.add("on");
    if (id === "seazones" && !S.showStraits) toggleStraits();
    render();
  });
  document.addEventListener("change", (ev) => {
    if (ev.target.id !== "lensOpt") return;
    S.lensOpt = ev.target.value; render();
  });
  // "Fix it for me" (owner's picks 2026-12-05): a button on each problem the editor knows how to fix; ones that
  // need a choice open a small form; the Problems list also has "Fix all like this" per kind. Each is one edit.
  S.FIXES = [];  // the buttons on screen now: FIXES[n] = the issue's button
  $("panel").addEventListener("click", fixClick, true);
}
