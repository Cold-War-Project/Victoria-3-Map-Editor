import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt, pretty } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { countryFromText, countryLabel, pickerHtml, stateFromText } from "../edit/picker.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { errorAnswer, getJSON } from "../core/api.js";
// owner kinds for building levels (all five the game accepts), alphabetical
export const PEO_KINDS = [["self", "The building itself"], ["company", "Company"], ["country", "Country itself (government)"],
  ["financial_district", "Financial district"], ["manor_house", "Manor house"]];
export function peoOwnerWho(o) {
  const st = o.region && S.D.states.find((s) => s.key === o.region), sn = st ? st.name : o.region;
  return o.kind === "country" ? `${o.country} itself` : o.kind === "self" ? "the building itself"
    : o.kind === "company" ? `${o.type.replace("company_", "company ")} (${o.country})`
    : `${o.kind === "financial_district" ? "financial district" : "manor house"} of ${o.country} in ${sn}`;
}
export function peoOwnNote() {
  // what the game will make of the owner being picked: for a financial district or manor house, does it exist?
  const o = S.peoOwn;
  if (!o || (o.kind !== "financial_district" && o.kind !== "manor_house")) return "";
  const c = countryFromText(o.country), st = stateFromText(o.state), what = o.kind.replace("_", " ");
  if (!c || !st) return "";
  if (!(S.PEO.state_owners[st.key] || []).includes(c.tag)) return `<span class="peo-warn">${esc(c.tag)} owns no part of ${esc(st.name)}, so it can't have a ${what} there.</span>`;
  if (S.PEO.owner_sites.includes(`building_${o.kind}:${st.key}:${c.tag}`)) return `${esc(c.tag)} already has a ${what} in ${esc(st.name)}.`;
  return `${esc(c.tag)} has no ${what} in ${esc(st.name)} yet. The game builds one there from this line (check it in the game).`;
}
export async function loadPeople(key) {
  if (S.peoLoading === key) return;
  S.peoLoading = key;
  const rev = S.editRev;
  const j = await getJSON(`/api/edit/people?state=${encodeURIComponent(key)}`).catch(errorAnswer);
  S.peoLoading = null;
  if (rev !== S.editRev) return loadPeople(key);
  S.PEO = j && j.owners ? j : { state: key, error: (j && j.error) || "Couldn't read the pops and buildings." };
  if (!S.PEO.error && !S.PEO.owners.includes(S.peoTag)) S.peoTag = S.PEO.owners[0] || "";
  S.peoDraft = null;
  refreshBox("people");
}
export function peoMakeDraft() {
  if (S.peoDraft && S.peoDraft.tag === S.peoTag && S.peoDraft.state === S.PEO.state) return S.peoDraft;
  S.peoPick = null; S.peoOwn = null;
  const cacheKey = `${S.PEO.state}:${S.peoTag}`;
  if (S.peoDrafts && S.peoDrafts[cacheKey]) {
    S.peoDraft = S.peoDrafts[cacheKey];
    return S.peoDraft;
  }
  S.peoDraft = { state: S.PEO.state, tag: S.peoTag,
    pops: (S.PEO.pops[S.peoTag] || []).map((x) => ({ i: x.i, culture: x.culture, religion: x.religion, pop_type: x.pop_type, size: x.size })),
    buildings: (S.PEO.buildings[S.peoTag] || []).map((b) => ({ id: b.id, building: b.building, entries: b.entries.map((e) => ({ ...e })) })) };
  if (!S.peoDrafts) S.peoDrafts = {};
  S.peoDrafts[cacheKey] = S.peoDraft;
  return S.peoDraft;
}
export function peopleHtml(key) {
  let h = `<div class="edbox">`;
  if (!key) return h + `<div class="hint">Select a land state first: <b>Double-Click</b> one of its provinces on the map.</div></div>`;
  if (!S.PEO || S.PEO.state !== key) { loadPeople(key); return h + `<div class="busy">Loading…</div></div>`; }
  if (S.PEO.error) return h + `<div class="issue warning">${esc(S.PEO.error)}</div></div>`;
  if (!S.PEO.owners.length) return h + `<div class="sub">Nobody owns ${esc(S.PEO.name)} at the start, so it has no pops or buildings.</div></div>`;
  const d = peoMakeDraft();
  h += `<div class="rt-row">Owner: ${S.PEO.owners.map((t) => `<button data-peotag="${esc(t)}" class="${t === S.peoTag ? "main on" : ""}">${esc(t)}</button>`).join("")}</div>`;
  const total = d.pops.reduce((a, x) => a + (+x.size || 0), 0);
  h += `<div class="sub" style="margin-top:6px"><b>Pops</b> (${fmt(total)} people)</div>`;
  h += d.pops.map((x, n) => `<div class="rt-row peo-row"><input aria-label="Culture" type="text" data-pop="${n}" data-f="culture" list="edCultures" value="${esc(x.culture)}" placeholder="culture" style="flex:1.2">
    <input aria-label="Religion" type="text" data-pop="${n}" data-f="religion" list="edReligions" value="${esc(x.religion)}" placeholder="religion" title="Leave empty for the culture's own religion" style="flex:1">
    <input aria-label="Size" type="number" data-pop="${n}" data-f="size" min="1" value="${x.size}" style="width:96px">
    <button data-popdel="${n}" title="Take this pop out">×</button></div>${x.pop_type ? `<div class="sub" style="margin:-4px 0 4px">pop type: ${esc(x.pop_type)}</div>` : ""}`).join("") || `<div class="sub">No pops.</div>`;
  h += `<div class="row" style="margin-top:4px"><button id="edPopAdd">+ Add a pop</button><button id="edPopApply" class="main">Add pops to change list</button><button id="edPeoReset">Clear changes</button></div>`;
  const lv = d.buildings.reduce((a, b) => a + b.entries.reduce((s, e) => s + (+e.levels || 0), 0), 0);
  h += `<div class="sub" style="margin-top:10px"><b>Buildings</b> (${d.buildings.length}, ${fmt(lv)} levels)</div>`;
  h += d.buildings.map((b, n) => `<div class="rt-row peo-row">${b.id ? `<span style="flex:1.4">${esc(pretty(b.building))}</span>` : `<input aria-label="Building" type="text" data-bld="${n}" list="edBuildTypes" value="${esc(b.building)}" placeholder="building_…" style="flex:1.4">`}
    ${b.entries.map((e, k) => `<span class="sub${e.owner ? " peo-new" : ""}" title="${esc(e.who)}${e.owner ? " (new)" : ""}">${esc(e.who.length > 18 ? e.who.slice(0, 17) + "…" : e.who)}</span><input aria-label="Levels for ${esc(e.who)}" type="number" data-blv="${n}:${k}" min="0" value="${e.levels}" style="width:58px">`).join("")}
    <button data-bldown="${n}" title="Give some levels of this building to an owner">+ owner</button><button data-blddel="${n}" title="Take this building out">×</button></div>${S.peoPick === n ? peoOwnHtml() : ""}`).join("") || `<div class="sub">No buildings.</div>`;
  h += `<div class="row" style="margin-top:4px"><button id="edBldAdd">+ Add a building</button><button id="edBldApply" class="main">Add buildings to change list</button><button id="edPeoReset2">Clear changes</button></div>`;
  h += `<div class="sub">A new building starts owned by ${esc(S.peoTag)} itself; press + owner to give levels to another owner. 0 levels for an owner takes that owner out. New owners are shown in italics until you add them to the change list.</div>`;
  h += `<datalist id="edPeoCompanies">${S.PEO.companies.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>`;
  h += `<datalist id="edCultures">${S.PEO.cultures.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    <datalist id="edReligions">${S.PEO.religions.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    <datalist id="edBuildTypes">${S.PEO.building_types.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>`;
  return h + `</div>`;
}
export function peoOwnHtml() {
  const o = S.peoOwn, k = o.kind, inState = k === "financial_district" || k === "manor_house";
  return `<div class="edbox peo-own" id="edOwnBox"><div class="sub"><b>New owner</b> for ${esc(pretty(S.peoDraft.buildings[S.peoPick].building) || "this building")}</div>
    <div class="rt-row"><label style="flex:1">Kind <select id="edOwnKind">${PEO_KINDS.map(([v, t]) => `<option value="${v}"${v === k ? " selected" : ""}>${t}</option>`).join("")}</select></label></div>
    ${k === "self" ? `<div class="sub">The building owns these levels itself (in ${esc(S.PEO.name)}, for ${esc(S.peoTag)}).</div>` : pickerHtml({ id: "edOwnC", kind: "country", label: "Owning country", value: o.country, what: "that owns them" })}
    ${inState ? pickerHtml({ id: "edOwnS", kind: "state", label: "The state it's in", value: o.state, what: "the owning building is in" }) : ""}
    ${k === "company" ? `<div class="rt-row"><input aria-label="Company" type="text" id="edOwnCo" list="edPeoCompanies" value="${esc(o.type)}" placeholder="company_…" style="flex:1"></div>` : ""}
    <div class="rt-row"><label>Levels <input type="number" id="edOwnLv" min="1" value="${o.levels}" style="width:70px"></label></div>
    <div class="sub" id="edOwnNote">${peoOwnNote()}</div>
    <div class="row"><button id="edOwnAdd" class="main">Add the owner</button><button id="edOwnCancel">Cancel</button></div></div>`;
}
export function peoOwnRead() {
  const v = (id) => ($(id) ? $(id).value.trim() : undefined);
  if (v("edOwnC") !== undefined) S.peoOwn.country = v("edOwnC");
  if (v("edOwnS") !== undefined) S.peoOwn.state = v("edOwnS");
  if (v("edOwnCo") !== undefined) S.peoOwn.type = v("edOwnCo");
  if (v("edOwnLv") !== undefined) S.peoOwn.levels = +v("edOwnLv");
}
export function peopleWire(on) {
  document.querySelectorAll("[data-bldown]").forEach((b) => (b.onclick = () => {
    const n = +b.dataset.bldown;
    S.peoPick = S.peoPick === n ? null : n;
    S.peoOwn = { kind: "financial_district", country: countryLabel(S.D.countries.find((c) => c.tag === S.peoTag) || { name: S.peoTag, tag: S.peoTag }), state: "", type: "", levels: 1 };
    editPanel();
  }));
  if (S.peoPick !== null && $("edOwnBox")) {
    $("edOwnKind").onchange = () => { peoOwnRead(); S.peoOwn.kind = $("edOwnKind").value; editPanel(); };
    ["edOwnC", "edOwnS", "edOwnCo", "edOwnLv"].forEach((id) => { if ($(id)) $(id).oninput = () => { peoOwnRead(); $("edOwnNote").innerHTML = peoOwnNote(); }; });
    on("edOwnCancel", () => { S.peoPick = null; editPanel(); });
    on("edOwnAdd", () => {
      peoOwnRead();
      const o = S.peoOwn, b = S.peoDraft.buildings[S.peoPick], out = { kind: o.kind, levels: Math.max(1, Math.round(+o.levels || 0)) };
      if (!b.building) { S.editMsg = "Pick the building's type first."; return editPanel(); }
      if (o.kind !== "self") {
        const c = countryFromText(o.country);
        if (!c) { S.editMsg = `${o.country || "An empty country"} isn't a country. Pick one from the list.`; return editPanel(); }
        out.country = c.tag;
      } else out.country = S.peoTag;
      if (o.kind === "financial_district" || o.kind === "manor_house") {
        const st = stateFromText(o.state);
        if (!st || st.sea) { S.editMsg = `${o.state || "An empty state"} isn't a land state. Pick one from the list or on the map.`; return editPanel(); }
        if (!(S.PEO.state_owners[st.key] || []).includes(out.country)) { S.editMsg = `${out.country} owns no part of ${st.name}, so it can't have a ${o.kind.replace("_", " ")} there.`; return editPanel(); }
        out.region = st.key;
      }
      if (o.kind === "company") {
        if (!S.PEO.companies.includes(o.type)) { S.editMsg = `${o.type || "An empty name"} isn't a company in common/company_types.`; return editPanel(); }
        out.type = o.type;
      }
      b.entries.push({ who: peoOwnerWho(out), levels: out.levels, owner: out });
      S.peoPick = null; S.editMsg = ""; editPanel();
    });
  }
  document.querySelectorAll("[data-peotag]").forEach((b) => (b.onclick = () => {
    if (S.peoDraft && S.peoDraft.state && S.peoDraft.tag) {
      if (!S.peoDrafts) S.peoDrafts = {};
      S.peoDrafts[`${S.peoDraft.state}:${S.peoDraft.tag}`] = S.peoDraft;
    }
    S.peoTag = b.dataset.peotag;
    S.peoDraft = (S.peoDrafts && S.PEO) ? (S.peoDrafts[`${S.PEO.state}:${S.peoTag}`] || null) : null;
    S.peoPick = null;
    editPanel();
  }));
  document.querySelectorAll("[data-pop]").forEach((el) => (el.onchange = () => { const x = S.peoDraft.pops[+el.dataset.pop]; x[el.dataset.f] = el.dataset.f === "size" ? +el.value : el.value.trim(); }));
  document.querySelectorAll("[data-popdel]").forEach((b) => (b.onclick = () => { S.peoDraft.pops.splice(+b.dataset.popdel, 1); editPanel(); }));
  document.querySelectorAll("[data-bld]").forEach((el) => (el.onchange = () => { S.peoDraft.buildings[+el.dataset.bld].building = el.value.trim(); }));
  document.querySelectorAll("[data-blv]").forEach((el) => (el.onchange = () => { const [n, k] = el.dataset.blv.split(":").map(Number); S.peoDraft.buildings[n].entries[k].levels = +el.value; }));
  document.querySelectorAll("[data-blddel]").forEach((b) => (b.onclick = () => { S.peoDraft.buildings.splice(+b.dataset.blddel, 1); editPanel(); }));
  on("edPopAdd", () => { S.peoDraft.pops.push({ i: null, culture: "", religion: "", size: 1000 }); editPanel(); });
  on("edBldAdd", () => { const o = { kind: "country", country: S.peoTag, levels: 1 }; S.peoDraft.buildings.push({ id: null, building: "", entries: [{ who: peoOwnerWho(o), levels: 1, owner: o }] }); editPanel(); });
  const clearCurDraft = () => {
    if (S.peoDrafts && S.PEO) delete S.peoDrafts[`${S.PEO.state}:${S.peoTag}`];
    S.peoDraft = null;
    editPanel();
  };
  on("edPeoReset", clearCurDraft);
  on("edPeoReset2", clearCurDraft);
  on("edPopApply", () => editSend("op", { op: { op: "state_pops", state: S.peoDraft.state, tag: S.peoDraft.tag,
    pops: S.peoDraft.pops.map((x) => ({ i: x.i, culture: x.culture, religion: x.religion, size: x.size })) } }));
  on("edBldApply", () => editSend("op", { op: { op: "state_buildings", state: S.peoDraft.state, tag: S.peoDraft.tag,
    buildings: S.peoDraft.buildings.map((b) => {
      const add = b.entries.filter((e) => e.owner && +e.levels > 0).map((e) => ({ ...e.owner, levels: +e.levels }));
      return b.id ? { id: b.id, building: b.building, levels: b.entries.filter((e) => !e.owner).map((e) => e.levels), add } : { building: b.building, owners: add };
    }) } }));
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "people", tab: "state", order: 40, title: "Pops and buildings", help: "The state's people and buildings at the start, for each country that owns part of it.", guide: "g-statepage",
    html: (ctx) => peopleHtml(ctx.guessKey), wire: peopleWire });
  onEvent("edit:refresh", () => { S.PEO = null; S.peoDraft = null; S.peoDrafts = {}; });
  // ---------- pops and buildings editor (edit what's there, per state and owner) ----------
  S.PEO = null; S.peoLoading = null; S.peoTag = ""; S.peoDraft = null; S.peoDrafts = {}; S.peoPick = null; S.peoOwn = null;
}
