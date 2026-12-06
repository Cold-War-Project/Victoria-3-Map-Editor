import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { editMask } from "../edit/edit.js";
import { editPanel } from "../edit/panel.js";
import { countryFromText, pickerHtml, stateFromText, stateLabel } from "../edit/picker.js";
import { askFirst } from "../app/dialog.js";
import { boxesHtml, registerBox } from "../edit/boxes.js";
import { popsCustomHtml, popsCustomWire, popsShares } from "../edit/shares.js";
import { editSend } from "../edit/send.js";
// ---------- states and owners: move, give, locator, new state, merge and remove ----------
const selectedIds = () => [...S.editSel].map((i) => S.D.provinces[i]);

function moveHtml() {
  if (!S.editSel.size) return "";
  return `<div class="edbox">
      ${pickerHtml({ id: "edTarget", kind: "state", label: "Move them to", what: "to move them to" })}
      <div class="rt-row"><label><input type="radio" name="edPops" value="share" checked> Pops and buildings move with them, in proportion</label></div>
      <div class="rt-row"><label><input type="radio" name="edPops" value="stay"> Pops and buildings stay where they are</label></div>
      ${popsCustomHtml("edPops")}
      <div class="sub">Owners keep their provinces. An owner with no part of the new state yet gets one (a split state).</div>
      <div class="row" style="margin-top:8px"><button id="edMove" class="main">Move them</button></div></div>`;
}
function moveWire(on) {
  popsCustomWire("edPops");
  on("edMove", () => {
    const s = stateFromText($("edTarget").value);
    if (!s) { S.editMsg = "Pick the state to move them to first (type its name, or Pick on map)."; return editPanel(); }
    const pops = document.querySelector("input[name=edPops]:checked").value, sh = popsShares("edPops", pops);
    editSend("op", { op: { op: "move", provinces: selectedIds(), to: s.key, pops, ...sh } });
  });
}

function giveHtml() {
  if (!S.editSel.size) return "";
  return `<div class="edbox">
      ${pickerHtml({ id: "edCountry", kind: "country", label: "Give them to", what: "to give them to" })}
      <div class="rt-row"><label><input type="radio" name="edGPops" value="share" checked> Pops and buildings go with the land, in proportion</label></div>
      <div class="rt-row"><label><input type="radio" name="edGPops" value="stay"> Pops and buildings stay with the old owner</label></div>
      ${popsCustomHtml("edGPops")}
      <div class="sub">The provinces stay in their states. Giving part of a state makes a split state.</div>
      <div class="row" style="margin-top:8px"><button id="edGive" class="main">Give them</button></div></div>`;
}
function giveWire(on) {
  popsCustomWire("edGPops");
  on("edGive", () => {
    const c = countryFromText($("edCountry").value);
    if (!c) { S.editMsg = "Pick the country to give them to first (type its name or tag, or Pick on map)."; return editPanel(); }
    const pops = document.querySelector("input[name=edGPops]:checked").value, sh = popsShares("edGPops", pops);
    editSend("op", { op: { op: "give", provinces: selectedIds(), country: c.tag, pops, ...sh } });
  });
}

function locatorHtml() {
  const hint = `<div class="sub">Select one province to make it one of its state's spots: the province where the game draws the city, port, farm, mine or forest, and puts its name.</div>`;
  if (S.editSel.size !== 1) return hint;
  const i = [...S.editSel][0], st = S.D.pstate[i];
  if (st < 0) return hint;
  return `<div class="rt-row">Make ${esc(S.D.provinces[i])} the
        <select aria-label="Kind of spot" class="keep-order" id="edKind">${["city", "port", "farm", "mine", "wood"].map((k) => `<option>${k}</option>`).join("")}</select>
        of ${esc(S.D.states[st].name)} <button id="edLoc" class="main">Set the locator</button></div>`;
}
function locatorWire(on) {
  on("edLoc", () => {
    const i = [...S.editSel][0];
    editSend("op", { op: { op: "locator", state: S.D.states[S.D.pstate[i]].key, kind: $("edKind").value, province: S.D.provinces[i] } });
  });
}

function newStateHtml() {
  if (!S.editSel.size) return "";
  return `<div class="edbox">
      <div class="rt-row">Name <input aria-label="Name" type="text" id="edNewName" placeholder="e.g. Lower Lusatia" style="flex:1"></div>
      <div class="rt-row">Key <input aria-label="Key" type="text" id="edNewKey" placeholder="STATE_LOWER_LUSATIA" style="flex:1;font-family:Consolas,monospace"></div>
      <div class="rt-row"><label><input type="radio" name="edNPops" value="share" checked> Pops and buildings go with the provinces, in proportion</label></div>
      <div class="rt-row"><label><input type="radio" name="edNPops" value="stay"> Pops and buildings stay</label></div>
      ${popsCustomHtml("edNPops")}
      <div class="sub">Made from the selected provinces, with a share of the old state's land, resources, homelands and claims. Its city/farm/mine/wood provinces start as the first selected province: change them with Locator.</div>
      <div class="row" style="margin-top:8px"><button id="edNew" class="main">Make the state</button></div></div>`;
}
function newStateWire(on) {
  popsCustomWire("edNPops");
  const nn = $("edNewName"), nk = $("edNewKey");
  if (nn) nn.oninput = () => { if (!nk.dataset.touched) nk.value = "STATE_" + nn.value.normalize("NFD").replace(/[^\w\s]/g, "").trim().toUpperCase().replace(/\s+/g, "_"); };
  if (nk) nk.oninput = () => { nk.dataset.touched = "1"; };
  on("edNew", () => {
    const name = nn.value.trim(), key = nk.value.trim().toUpperCase();
    if (!name || !/^STATE_[A-Z0-9_]+$/.test(key)) { S.editMsg = "Give the new state a name, and a key like STATE_LOWER_LUSATIA."; return editPanel(); }
    const pops = document.querySelector("input[name=edNPops]:checked").value, sh = popsShares("edNPops", pops);
    editSend("op", { op: { op: "new_state", key, name, provinces: selectedIds(), pops, ...sh } });
  });
}

function mergeHtml(ctx) {
  return `<div class="edbox">
    ${pickerHtml({ id: "edFrom", kind: "state", label: "Merge this state (it goes)", value: ctx.fromGuess, what: "to merge" })}
    ${pickerHtml({ id: "edInto", kind: "state", label: "into this state (it stays)", what: "to merge it into" })}
    <div class="sub">Everything in the first state goes into the second, and the first state is removed. Other files that still name it are listed.</div>
    <div class="row" style="margin-top:8px"><button id="edMerge" class="main">Merge</button></div>
    ${S.D.states.some((s) => !s.sea && !s.provinces) ? `<div class="rt-row" style="margin-top:10px">Remove the empty state <select aria-label="The empty state to remove" id="edEmpty">${S.D.states.filter((s) => !s.sea && !s.provinces).map((s) => `<option value="${esc(s.key)}">${esc(stateLabel(s))}</option>`).join("")}</select><button id="edRemove">Remove</button></div>` : `<div class="sub" style="margin-top:6px">No empty states to remove. (A state with no provinces left can be removed here.)</div>`}
  </div>`;
}
function mergeWire(on) {
  on("edMerge", async () => {
    const a = stateFromText($("edFrom").value), b = stateFromText($("edInto").value);
    if (!a || !b) { S.editMsg = "Pick both states (type them, or Pick on map)."; return editPanel(); }
    if (!(await askFirst({ title: `Merge ${a.name} into ${b.name}?`, text: `${a.name}'s provinces, pops, buildings, land and resources go into ${b.name}, and ${a.name} is removed.`, undo: "can", ok: "Merge" }))) return;
    S.editSel.clear(); editMask();
    editSend("op", { op: { op: "merge", from: a.key, into: b.key } });
  });
  on("edRemove", () => editSend("op", { op: { op: "remove_state", state: $("edEmpty").value } }));
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "move", tab: "borders", order: 20, title: "Move to another state", help: "Redraw state borders: the selected provinces change state, their owners stay the same.", guide: "g-borders", open: true, empty: "Select provinces on the map first.",
    html: moveHtml, wire: moveWire });
  registerBox({ id: "give", tab: "borders", order: 30, title: "Give to another country", help: "Change who owns the selected land at the start of the game; the state borders stay the same.", guide: "g-borders", open: true, empty: "Select provinces on the map first.",
    html: giveHtml, wire: giveWire });
  registerBox({ id: "towns", tab: "state", order: 50, title: "Towns: spots, names and pictures", help: "Where the state's city, port, farm, mine and wood stand on the map, what they are called, and their pictures.", guide: "g-hubs",
    html: (ctx) => boxesHtml(ctx, "towns") });
  registerBox({ id: "locator", order: 10, inside: "towns", title: "Spots (locators)", html: locatorHtml, wire: locatorWire });
  registerBox({ id: "new-state", tab: "borders", order: 50, title: "New state from these", help: "Split the selected provinces off into a state of their own.", guide: "g-actions", empty: "Select provinces on the map first.",
    html: newStateHtml, wire: newStateWire });
  registerBox({ id: "merge-states", tab: "borders", order: 60, title: "Merge or remove states", help: "Join two states into one, or remove a state with no provinces left.", guide: "g-actions",
    html: mergeHtml, wire: mergeWire });
}
