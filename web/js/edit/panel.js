import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { editSend, reviewPanel } from "./send.js";
import { boxTab, boxesHtml, isOpen, sectionAgain, setOpen, topOf, wireBoxes, wireSection } from "./boxes.js";
import { fillLists, stateLabel } from "./picker.js";
import { updateBanner } from "./picks.js";
import { selBarHtml, selBarWire } from "./select.js";
import { draw } from "../map/view.js";
// ---------- the Edit panel's frame (docs/ui-plan.md, section 2) ----------
// Top to bottom: the selection bar (what is selected, Box, Lasso, Clear), the task tabs, the open tab's
// boxes (each feature registers its own, edit/boxes.js), and the footer (edits not saved, Undo, Redo,
// Review and save). The bar, the tabs and the footer stay put; only the middle scrolls. The frame is made
// once and its four parts are filled in again on each redraw, so the middle keeps its scroll position.
export const TABS = [
  { id: "borders", label: "Borders", what: "Who owns what, and which state a province is in" },
  { id: "state", label: "State", what: "Everything about one state" },
  { id: "provinces", label: "Provinces", what: "The shapes and ground of provinces" },
  { id: "sea", label: "Sea", what: "Water, ports and ship routes" },
  { id: "edits", label: "Edits", what: "The edits waiting to be saved, and the last save" },
];

export function setTab(id) {
  if (!TABS.some((t) => t.id === id) || S.editTab === id) return;
  if ($("edScroll")) S.tabScroll[S.editTab] = $("edScroll").scrollTop;
  S.editTab = id;
  try { localStorage.setItem("editTab", id); } catch (e) {}
  editPanel();
  draw();  // some tabs draw on the map (the State tab's road lines)
  if ($("edScroll")) $("edScroll").scrollTop = S.tabScroll[id] || 0;
}

// open a section (on whatever tab it is) and scroll to it: used by the Sea tab's checklist
export function openSection(id) {
  const t = boxTab(id);
  setOpen(id, true);
  if (t && t !== S.editTab) setTab(t); else editPanel();
  const el = $("sec-" + id);
  if (el) el.scrollIntoView({ block: "start" });
}

function tabsHtml() {
  const n = S.ES && S.ES.edits ? S.ES.edits.length : 0;
  return TABS.map((t) => {
    const on = t.id === S.editTab;
    return `<button type="button" role="tab" id="edTab-${t.id}" data-tab="${t.id}" aria-selected="${on}" aria-controls="edScroll" tabindex="${on ? 0 : -1}" title="${esc(t.what)}">${t.label}${t.id === "edits" && n ? `<span class="cnt" aria-label="${n} not saved">${n}</span>` : ""}</button>`;
  }).join("");
}
function footHtml() {
  const n = S.ES && S.ES.edits ? S.ES.edits.length : 0;
  return `<span class="count">${n ? `<button type="button" class="link" id="edCount">${n} edit${n > 1 ? "s" : ""} not saved</button>` : `<span class="sub">No edits waiting</span>`}</span>
    <button type="button" id="edUndo" ${S.ES && S.ES.can_undo ? "" : "disabled"} title="Ctrl+Z">Undo</button>
    <button type="button" id="edRedo" ${S.ES && S.ES.can_redo ? "" : "disabled"} title="Ctrl+Y">Redo</button>
    <button type="button" id="edReview" class="main" ${n ? "" : "disabled"}>Review and save…</button>`;
}

// what every section may need, worked out once per drawing: the selected land provinces' states
function context() {
  const selStates = [...new Set([...S.editSel].map((i) => S.D.pstate[i]).filter((s) => s >= 0))];
  return {
    selStates,
    fromGuess: selStates.length === 1 ? stateLabel(S.D.states[selStates[0]]) : "",
    guessKey: selStates.length === 1 ? S.D.states[selStates[0]].key : null,
  };
}
const on = (id, fn) => { const b = $(id); if (b) b.onclick = fn; };
function wireFolds(root) {
  root.querySelectorAll("[data-fold]").forEach((b) => (b.onclick = () => {
    setOpen(b.dataset.fold, !isOpen(b.dataset.fold));
    refreshBox(b.dataset.fold);
  }));
}

// draw one section again, and only it (docs/ui-plan.md, section 9): when its data has loaded, or it is folded
// or opened. What is typed in the other sections stays. Does nothing when the section isn't on screen.
export function refreshBox(id) {
  if (!S.editOn || S.editView !== "edit" || !$("edFrame")) return;
  const b = topOf(id), el = $("sec-" + (b && b.id));
  if (!b || b.tab !== S.editTab || !el) return;
  const t = document.createElement("div");
  t.innerHTML = sectionAgain(b, context());
  const fresh = t.firstElementChild;
  el.replaceWith(fresh);
  wireSection(b, on, context());
  wireFolds(fresh);
  updateBanner();
}

export function editPanel() {
  if (!S.editOn) return;
  if (S.editView === "review") return reviewPanel();
  const panel = $("panel");
  if (S.ES && !S.ES.editable) {
    panel.innerHTML = `<h2>Edit provinces and states</h2><div class="issue warning">${esc(S.ES.why)}</div>`;
    return;
  }
  fillLists();
  if (!$("edFrame")) {
    panel.innerHTML = `<div id="edFrame" class="edframe">
      <div class="selbar" id="edSelBar" aria-label="Selection"></div>
      <div class="tabs" role="tablist" id="edTabs" aria-label="Edit tasks"></div>
      <div class="scroll" id="edScroll" role="tabpanel" tabindex="-1"></div>
      <div class="foot" id="edFoot"></div></div>`;
  }
  const ctx = context();
  $("edSelBar").innerHTML = selBarHtml();
  $("edTabs").innerHTML = tabsHtml();
  $("edScroll").setAttribute("aria-labelledby", "edTab-" + S.editTab);
  $("edScroll").innerHTML = (S.editMsg ? `<div class="issue warning" role="alert">${esc(S.editMsg)}</div>` : "") + boxesHtml(ctx, null, S.editTab);
  $("edFoot").innerHTML = footHtml();
  selBarWire(on);
  wireBoxes(on, ctx);
  document.querySelectorAll("#edTabs [data-tab]").forEach((b) => (b.onclick = () => setTab(b.dataset.tab)));
  $("edTabs").onkeydown = (ev) => {
    const k = TABS.findIndex((t) => t.id === S.editTab), n = TABS.length;
    const to = { ArrowRight: (k + 1) % n, ArrowLeft: (k + n - 1) % n, Home: 0, End: n - 1 }[ev.key];
    if (to === undefined) return;
    ev.preventDefault();
    setTab(TABS[to].id);
    $("edTab-" + TABS[to].id).focus();
  };
  wireFolds($("edScroll"));
  on("edCount", () => setTab("edits"));
  on("edUndo", () => editSend("undo"));
  on("edRedo", () => editSend("redo"));
  on("edReview", () => { S.editView = "review"; reviewPanel(); });
  updateBanner();
}

// what this part of the page does when the page starts
export function setup() {
  let t = null;
  try { t = localStorage.getItem("editTab"); } catch (e) {}
  S.editTab = TABS.some((x) => x.id === t) ? t : "borders";
  S.tabScroll = {};
}
