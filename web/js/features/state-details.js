import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, pretty } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { getJSON } from "../core/api.js";
// ---------- quick state edits: name, numbers, homelands and claims ----------
// One land state selected: its name (localisation), its numbers in map_data/state_regions and its homelands
// and claims in common/history/states. Edits are made on a draft here and sent as one edit per part.
export async function loadSV(state) {
  S.svLoading = state;
  const j = await getJSON("/api/edit/state_values?" + new URLSearchParams({ state })).catch((e) => ({ error: e.message }));
  S.svLoading = null;
  S.SV = Object.assign(j, { state: j.state || state });
  S.svDraft = j.error ? null : JSON.parse(JSON.stringify({ arable_land: j.arable_land, arable_resources: j.arable_resources,
    capped: Object.entries(j.capped).map(([k, v]) => ({ k, v })), resources: j.resources.map((r) => ({ type: r.type, discovered: r.discovered, undiscovered: r.undiscovered, other: r.other })),
    subsistence_building: j.subsistence_building, naval_exit_id: j.naval_exit_id, homelands: j.homelands, claims: j.claims }));
  refreshBox("state-land"); refreshBox("state-claims");
}
export const bname = (k) => pretty(String(k || "").replace(/^building_/, ""));
export function svHtml(key, part) {
  const s = key && S.D.states.find((x) => x.key === key);
  if (!s || s.sea) return "";
  let h = `<div class="edbox" id="edSVBox-${esc(part)}">`;
  if (!S.SV || S.SV.state !== key) {
    if (S.svLoading !== key) loadSV(key);
    return h + `<div class="busy">Reading ${esc(s.name)}…</div></div>`;
  }
  if (S.SV.error) return h + `<div class="issue warning">${esc(S.SV.error)}</div></div>`;
  const d = S.svDraft, o = S.SV.options;
  const opt = (list, cur, label) => list.map((k) => `<option value="${esc(k)}"${k === cur ? " selected" : ""}>${esc(label ? label(k) : k)}</option>`).join("");
  if (part === "land") h += `<div class="sub"><b>Name</b></div>
    <div class="rt-row"><input aria-label="Name" type="text" id="edSVName" value="${esc(S.SV.name)}" style="flex:1"><button id="edSVRename" class="main">Rename</button></div>
    <div class="sub">Changes the name shown in the game. The key stays ${esc(S.SV.state)}, so events and scripts still find it.</div>`;
  if (part === "land") h += `<div class="sub" style="margin-top:10px"><b>Land and resources</b></div>
    <div class="rt-row">Arable land <input aria-label="Arable land" type="number" min="0" id="edSVArable" value="${esc(d.arable_land)}" style="width:90px"></div>
    <div class="sub">Crops that can grow:</div>
    <div class="chips">${d.arable_resources.map((k, n) => `<span class="chip">${esc(bname(k))}<button data-svcropoff="${n}" title="Remove" aria-label="Remove ${esc(bname(k))}">×</button></span>`).join("") || `<span class="sub">none</span>`}</div>
    <div class="rt-row"><select aria-label="Add a crop" id="edSVCropAdd" style="flex:1"><option value="">add a crop…</option>${opt(o.arable.filter((k) => !d.arable_resources.includes(k)), "", bname)}</select></div>
    <div class="sub" style="margin-top:6px">Capped resources (how many levels can be built):</div>
    ${d.capped.map((c, n) => `<div class="rt-row"><select aria-label="Capped resource" data-svcapk="${n}" style="flex:1">${opt([...new Set([c.k, ...o.capped])], c.k, bname)}</select><input aria-label="Levels" type="number" min="0" data-svcapv="${n}" value="${esc(c.v)}" style="width:70px"><button data-svcapoff="${n}" title="Remove" aria-label="Remove ${esc(bname(c.k))}">×</button></div>`).join("")}
    <div class="rt-row"><select aria-label="Add a capped resource" id="edSVCapAdd" style="flex:1"><option value="">add a capped resource…</option>${opt(o.capped.filter((k) => !d.capped.some((c) => c.k === k)), "", bname)}</select></div>
    <div class="sub" style="margin-top:6px">Discoverable resources (found at the start + still to find). One with nothing found at the start doesn't show in the state's buildings in game until some is discovered.</div>
    ${d.resources.map((r, n) => `<div class="rt-row"><b style="flex:1">${esc(bname(r.type))}</b><input aria-label="Found at the start" type="number" min="0" data-svresd="${n}" value="${esc(r.discovered)}" style="width:62px" title="found at the start"> + <input aria-label="Still to find" type="number" min="0" data-svresu="${n}" value="${esc(r.undiscovered)}" style="width:62px" title="still to find"><button data-svresoff="${n}" title="Remove" aria-label="Remove ${esc(bname(r.type))}">×</button></div>${r.other && r.other.length ? `<div class="sub">Keeps its other settings: ${r.other.map(esc).join(", ")}</div>` : ""}`).join("")}
    <div class="rt-row"><select aria-label="Add a discoverable resource" id="edSVResAdd" style="flex:1"><option value="">add a discoverable resource…</option>${opt(o.resource.filter((k) => !d.resources.some((r) => r.type === k)), "", bname)}</select></div>
    <div class="rt-row" style="margin-top:6px">Subsistence <select aria-label="Subsistence" id="edSVSub" style="flex:1">${opt([...new Set([d.subsistence_building, ...o.subsistence].filter(Boolean))], d.subsistence_building, bname)}</select></div>
    <div class="rt-row">Naval exit <select aria-label="Naval exit" id="edSVExit" style="flex:1"><option value="">none</option>${o.seas.map((x) => `<option value="${x.id}"${x.id === d.naval_exit_id ? " selected" : ""}>${esc(x.name)} (${x.id})</option>`).join("")}</select></div>
    <div class="sub">${S.SV.port ? "It has a port: the naval exit is the sea its ships sail into (its naval lane follows)." : "It has no port, so a naval exit does nothing until it gets one (Port box)."}</div>
    <div class="row" style="margin-top:6px"><button id="edSVNums" class="main">Add land &amp; resources to change list</button><button id="edSVReset">Clear changes</button></div>`;
  if (part !== "people") return h + `</div>`;
  if (!S.SV.has_history) h += `<div class="sub">Nobody owns it at the start, so it has no start-up history for homelands or claims.</div>`;
  else {
    const cname = (t) => { const c = o.countries.find((x) => x.tag === t); return c ? `${c.name} (${t})` : t; };
    h += `<div class="sub">Homeland of:</div>
      <div class="chips">${d.homelands.map((c, n) => `<span class="chip">${esc(pretty(c))}<button data-svhomeoff="${n}" title="Remove" aria-label="Remove ${esc(pretty(c))}">×</button></span>`).join("") || `<span class="sub">no culture</span>`}</div>
      <div class="rt-row"><input aria-label="Add a culture" type="text" id="edSVHomeAdd" list="edSVCultures" placeholder="add a culture…" style="flex:1"><button id="edSVHomeBtn">Add</button></div>
      <datalist id="edSVCultures">${o.cultures.filter((c) => !d.homelands.includes(c)).map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
      <div class="sub">Claimed by:</div>
      <div class="chips">${d.claims.map((c, n) => `<span class="chip">${esc(cname(c))}<button data-svclaimoff="${n}" title="Remove" aria-label="Remove ${esc(cname(c))}">×</button></span>`).join("") || `<span class="sub">nobody</span>`}</div>
      <div class="rt-row"><input aria-label="Add a country" type="text" id="edSVClaimAdd" list="edSVTags" placeholder="add a country…" style="flex:1"><button id="edSVClaimBtn">Add</button></div>
      <datalist id="edSVTags">${o.countries.filter((c) => !d.claims.includes(c.tag)).map((c) => `<option value="${esc(c.name)} (${esc(c.tag)})">`).join("")}</datalist>
      <div class="row" style="margin-top:6px"><button id="edSVPeople" class="main">Add homelands &amp; claims to change list</button></div>`;
  }
  return h + `</div>`;
}
export function svWire(on) {
  if (!S.svDraft) return;
  const d = S.svDraft, again = () => { refreshBox("state-land"); refreshBox("state-claims"); };
  const keep = () => {  // copy typed numbers into the draft before redrawing
    const a = $("edSVArable"); if (a) d.arable_land = a.value;
    document.querySelectorAll("[data-svcapk]").forEach((el) => (d.capped[+el.dataset.svcapk].k = el.value));
    document.querySelectorAll("[data-svcapv]").forEach((el) => (d.capped[+el.dataset.svcapv].v = el.value));
    document.querySelectorAll("[data-svresd]").forEach((el) => (d.resources[+el.dataset.svresd].discovered = el.value));
    document.querySelectorAll("[data-svresu]").forEach((el) => (d.resources[+el.dataset.svresu].undiscovered = el.value));
    const sb = $("edSVSub"); if (sb) d.subsistence_building = sb.value;
    const ex = $("edSVExit"); if (ex) d.naval_exit_id = ex.value ? +ex.value : null;
  };
  const each = (attr, fn) => document.querySelectorAll(`[data-${attr}]`).forEach((b) => (b.onclick = () => { keep(); fn(+b.dataset[attr.replace(/-/g, "")]); again(); }));
  each("svcropoff", (n) => d.arable_resources.splice(n, 1));
  each("svcapoff", (n) => d.capped.splice(n, 1));
  each("svresoff", (n) => d.resources.splice(n, 1));
  each("svhomeoff", (n) => d.homelands.splice(n, 1));
  each("svclaimoff", (n) => d.claims.splice(n, 1));
  const sel = (id, fn) => { const el = $(id); if (el) el.onchange = () => { if (!el.value) return; keep(); fn(el.value); again(); }; };
  sel("edSVCropAdd", (v) => d.arable_resources.push(v));
  sel("edSVCapAdd", (v) => d.capped.push({ k: v, v: 10 }));
  sel("edSVResAdd", (v) => d.resources.push({ type: v, discovered: 0, undiscovered: 10, other: [] }));
  on("edSVHomeBtn", () => { const v = $("edSVHomeAdd").value.trim(); if (!S.SV.options.cultures.includes(v)) { S.editMsg = `No culture called "${v}".`; return editPanel(); } keep(); d.homelands.push(v); again(); });
  on("edSVClaimBtn", () => {
    const v = $("edSVClaimAdd").value.trim(), m = v.match(/\(([A-Z0-9_]{2,6})\)$/), tag = m ? m[1] : v.toUpperCase();
    if (!S.SV.options.countries.some((c) => c.tag === tag)) { S.editMsg = `No country called "${v}".`; return editPanel(); }
    keep(); d.claims.push(tag); again();
  });
  on("edSVReset", () => loadSV(S.SV.state));
  on("edSVRename", () => editSend("op", { op: { op: "state_name", state: S.SV.state, name: $("edSVName").value } }).then((j) => { if (j) { S.SV = null; editPanel(); } }));
  on("edSVNums", () => {
    keep();
    const capped = {}; d.capped.forEach((c) => { if (c.k) capped[c.k] = c.v; });
    editSend("op", { op: { op: "state_values", state: S.SV.state, arable_land: d.arable_land, arable_resources: d.arable_resources, capped,
      resources: d.resources.map((r) => ({ type: r.type, discovered: r.discovered, undiscovered: r.undiscovered })),
      subsistence_building: d.subsistence_building, naval_exit_id: d.naval_exit_id } }).then((j) => { if (j) { S.SV = null; editPanel(); } });
  });
  on("edSVPeople", () => editSend("op", { op: { op: "state_people", state: S.SV.state, homelands: d.homelands, claims: d.claims } }).then((j) => { if (j) { S.SV = null; editPanel(); } }));
}
// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "state-land", tab: "state", order: 10, title: "Name, land and resources", help: "The state's name, arable land, resources and naval exit.", guide: "g-statepage", open: true, empty: "Select a land state first: <b>Double-Click</b> one of its provinces on the map.",
    html: (ctx) => svHtml(ctx.guessKey, "land"), wire: svWire });
  registerBox({ id: "state-claims", tab: "state", order: 20, title: "Homelands and claims", help: "Whose homeland the state is, and which countries claim it.", guide: "g-statepage", empty: "Select a land state first: <b>Double-Click</b> one of its provinces on the map.",
    html: (ctx) => svHtml(ctx.guessKey, "people"), wire: svWire });
  onEvent("edit:refresh", () => { S.SV = null; });
  S.SV = null; S.svLoading = null; S.svDraft = null;
}
