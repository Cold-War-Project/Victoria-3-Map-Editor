import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { cancelPick, registerPick, startPick } from "./picks.js";
// ---------- the picker field: a state or a country, typed or picked on the map ----------
// The same field everywhere a box needs a second state or a country (Move to, Give to, Merge into, a
// building's owner ...):
//   pickerHtml({ id, kind: "state" | "country", label, value, placeholder })
// Typing searches the list ("Name (KEY)" for states, "Name (TAG)" for countries); "Pick on map" waits for a
// click on the map and fills the field in, without redrawing the panel, so whatever else was typed stays.
// The field fires "input" and "change" when a pick fills it in. Read it with stateFromText / countryFromText.
export function stateLabel(s) { return `${s.name} (${s.key})`; }
export function countryLabel(c) { return `${c.name} (${c.tag})`; }
export function countryFromText(t) {
  t = (t || "").trim();
  const m = t.match(/\(([A-Za-z0-9_]{2,6})\)\s*$/) || t.match(/^([A-Za-z0-9_]{2,6})$/);
  const tag = m ? m[1].toUpperCase() : null;
  return S.D.countries.find((c) => c.defined && (tag ? c.tag === tag : c.name.toLowerCase() === t.toLowerCase()));
}
export function stateFromText(t) {
  t = (t || "").trim();
  const m = t.match(/\(([A-Za-z0-9_]+)\)\s*$/);
  const key = m ? m[1] : t;
  return S.D.states.find(
    (s) => s.key.toLowerCase() === key.toLowerCase() || s.name.toLowerCase() === t.toLowerCase()
  );
}

const WORDS = {
  state: { list: "dlStates", placeholder: "Type a state's name or key…", click: "Click a province of the state" },
  country: { list: "dlCountries", placeholder: "Type a country's name or tag…", click: "Click a province the country owns" },
};

export function pickerHtml({ id, kind, label, value = "", placeholder, what }) {
  fillLists();
  const w = WORDS[kind];
  return `<div class="field"><label for="${id}">${esc(label)}</label><div class="in">
    <input type="text" id="${id}" list="${w.list}" value="${esc(value)}" placeholder="${esc(placeholder || w.placeholder)}" autocomplete="off">
    <button type="button" id="${id}Pick" data-pickfor="${id}" data-pickkind="${kind}" data-pickwhat="${esc(what || "")}">Pick on map</button></div></div>`;
}

// the two shared lists (viewer.html): land states and countries, filled again after an edit
export function fillLists() {
  if (S.pickerListsFor === S.editRev && S.pickerListsD === S.D) return;
  S.pickerListsFor = S.editRev; S.pickerListsD = S.D;
  const landStates = S.D.states.filter((s) => !s.sea).slice().sort((a, b) => a.name.localeCompare(b.name));
  const countries = S.D.countries.filter((c) => c.defined).slice().sort((a, b) => a.name.localeCompare(b.name));
  $("dlStates").innerHTML = landStates.map((s) => `<option value="${esc(stateLabel(s))}">`).join("");
  $("dlCountries").innerHTML = countries.map((c) => `<option value="${esc(countryLabel(c))}">`).join("");
}

function fieldPick(h) {
  const f = S.pickField, input = f && $(f.id);
  if (!input) { S.editPick = null; return true; }
  let label = null;
  if (f.kind === "state") {
    const st = S.D.pstate[h.i];
    if (st >= 0 && !S.D.states[st].sea) label = stateLabel(S.D.states[st]);
    else { startPick("field", "That isn't a land state. " + WORDS.state.click + (f.what ? " " + esc(f.what) : "") + "."); return true; }
  } else {
    const ow = S.D.powner[h.i];
    if (ow >= 0) label = countryLabel(S.D.countries[ow]);
    else { startPick("field", "Nobody owns that province. " + WORDS.country.click + (f.what ? " " + esc(f.what) : "") + "."); return true; }
  }
  S.editPick = null;
  input.value = label;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.focus();
  return true;
}

// what this part of the page does when the page starts
export function setup() {
  S.pickField = null; S.pickerListsFor = null; S.pickerListsD = null;
  registerPick("field", fieldPick);
  onEvent("edit:refresh", () => { S.pickerListsFor = null; });
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-pickfor]");
    if (!b) return;
    const kind = b.dataset.pickkind, what = b.dataset.pickwhat;
    if (S.editPick === "field" && S.pickField && S.pickField.id === b.dataset.pickfor) {  // pressed again: stop
      cancelPick(); return;
    }
    S.pickField = { id: b.dataset.pickfor, kind, what };
    startPick("field", WORDS[kind].click + (what ? " " + esc(what) : "") + ".", b);
  });
}
