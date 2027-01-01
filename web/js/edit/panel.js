import { S } from "../core/store.js";
import { emit } from "../core/bus.js";
import { $, esc } from "../core/dom.js";
import { editSend, reviewPanel } from "./send.js";
import { boxTab, boxesHtml, isOpen, sectionAgain, setOpen, topOf, wireBoxes, wireSection } from "./boxes.js";
import { fillLists, stateLabel } from "./picker.js";
import { updateBanner } from "./picks.js";
import { selBarHtml, selBarWire, waterIds } from "./select.js";
import { draw } from "../map/view.js";
import { fillModeBoxes, stateInfoHtml, stateInfoShort } from "../panel/info.js";
import { firstQuestionHtml, flowHtml, flowSave, flowStillFits, setEditMode, wireFirstQuestion, wireFlow } from "../flows/flow.js";
// ---------- Map Workspace Right Inspector ----------
export const TABS = [
  { id: "borders", label: "Borders", what: "State borders, country ownership, brushes" },
  { id: "provinces", label: "Provinces", what: "Straight knife, pixel brush, subdivide, hygiene, terrain" },
  { id: "sea", label: "Water", what: "Water, ports, straits, sea lanes and canals" },
  { id: "towns", label: "Towns", what: "Hub names, tethered locators, city scale & road width" },
  { id: "roads", label: "Roads", what: "Roads and railways spline planner" },
  { id: "state", label: "State", what: "Quick state values (full tables in 2. Data)" },
  { id: "edits", label: "Edits", what: "Pending edits (full diff & save in 3. Review & Save)" },
];

export function setTab(id) {
  if (!TABS.some((t) => t.id === id) || S.editTab === id) return;
  if ($("edScroll")) S.tabScroll[S.editTab] = $("edScroll").scrollTop;
  S.editTab = id;
  try { localStorage.setItem("editTab", id); } catch (e) {}
  emit("tab:changed", id);
  editPanel();
  draw();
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
  return `<span class="count">${n ? `<button type="button" class="link" id="edCount">${n} pending edit${n > 1 ? "s" : ""}</button>` : `<span class="sub">No edits waiting</span>`}</span>
    <button type="button" id="edUndo" ${S.ES && S.ES.can_undo ? "" : "disabled"} title="Ctrl+Z">Undo</button>
    <button type="button" id="edRedo" ${S.ES && S.ES.can_redo ? "" : "disabled"} title="Ctrl+Y">Redo</button>
    <button type="button" id="edReview" class="main" ${n ? "" : "disabled"}>Review changes…</button>`;
}

// the information for what was clicked, between the selection bar and the tabs: the first lines, and the
// rest behind "More about NAME" (S.infoFor is set by panel/info.js). Empty when nothing is selected.
function infoHtml() {
  if (!(S.editSel.size || waterIds().length) || !S.infoFor) return "";
  const { s, pv } = S.infoFor;
  const name = s ? s.name : pv ? pv.id : "this province";
  return stateInfoShort(s, pv) + `<details class="details" id="edMore"${S.infoOpen ? " open" : ""}><summary>More about ${esc(name)}</summary><div class="detailstext">${stateInfoHtml(s, pv, { short: true })}</div></details>`;
}

// what every section may need, worked out once per drawing: the selected land provinces' states
function context() {
  const selStates = [...new Set([...S.editSel].map((i) => S.D.pstate[i]).filter((s) => s >= 0))];
  return {
    selStates,
    fromGuess: selStates.length === 1 ? stateLabel(S.D.states[selStates[0]]) : "",
    guessKey: selStates.length === 1 ? S.D.states[selStates[0]].key : null,
    landCount: S.editSel.size,
    waterIds: waterIds(),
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
  if (!S.editOn || S.routeOn) return;  // the Routes panel keeps the side panel while Routes is on
  if (S.editView === "review") return reviewPanel();
  const panel = $("panel");
  if (S.ES && !S.ES.editable) {
    panel.innerHTML = `<h2>${esc(S.D.name)}</h2><div class="issue warning">${esc(S.ES.why)}</div>`;
    return;
  }
  fillLists();
  if (!$("edFrame")) {
    panel.innerHTML = `<div id="edFrame" class="edframe">
      <div class="edhead" id="edHead"></div>
      <div class="selbar" id="edSelBar" aria-label="Selection"></div>
      <div class="edinfo" id="edInfo" aria-label="What you clicked"></div>
      <div class="tabs" role="tablist" id="edTabs" aria-label="Edit tasks"></div>
      <div class="scroll" id="edScroll" role="tabpanel" tabindex="-1"></div>
      <div class="foot" id="edFoot"></div></div>`;
  }
  flowSave();  // what was typed on a flow page goes into its answers before anything is drawn again
  const ctx = context();
  if (S.flow) flowStillFits(ctx);
  const tools = S.editMode === "tools";
  $("edHead").innerHTML = `<span class="edtitle">Edit</span><button type="button" class="link" id="edModeLink">${tools ? "Questions" : "All tools"}</button>`;
  $("edSelBar").innerHTML = selBarHtml();
  $("edInfo").innerHTML = infoHtml();
  if (S.infoFor && S.infoFor.s && S.editSel.size + waterIds().length) fillModeBoxes(S.infoFor.s, S.infoFor.pv);
  const more = $("edMore");
  if (more) more.ontoggle = () => { S.infoOpen = more.open; };
  $("edTabs").hidden = !tools;
  $("edTabs").innerHTML = tabsHtml();
  const msg = S.editMsg ? `<div class="issue warning" role="alert">${esc(S.editMsg)}</div>` : "";
  if (tools) {
    $("edScroll").setAttribute("role", "tabpanel");
    $("edScroll").setAttribute("aria-labelledby", "edTab-" + S.editTab);
    $("edScroll").removeAttribute("aria-label");
    $("edScroll").innerHTML = msg + boxesHtml(ctx, null, S.editTab);
  } else {
    $("edScroll").setAttribute("role", "region");
    $("edScroll").removeAttribute("aria-labelledby");
    $("edScroll").setAttribute("aria-label", "Questions");
    $("edScroll").innerHTML = msg + (S.flow ? flowHtml(ctx) : firstQuestionHtml(ctx));
  }
  $("edFoot").innerHTML = footHtml();
  selBarWire(on);
  on("edModeLink", () => setEditMode(tools ? "questions" : "tools"));
  if (tools) wireBoxes(on, ctx);
  else if (S.flow) wireFlow(on, ctx); else wireFirstQuestion(on, ctx);
  document.querySelectorAll("#edTabs [data-tab]").forEach((b) => (b.onclick = () => setTab(b.dataset.tab)));
  $("edTabs").onkeydown = (ev) => {
    const k = TABS.findIndex((t) => t.id === S.editTab), n = TABS.length;
    const to = { ArrowRight: (k + 1) % n, ArrowLeft: (k + n - 1) % n, Home: 0, End: n - 1 }[ev.key];
    if (to === undefined) return;
    ev.preventDefault();
    setTab(TABS[to].id);
    $("edTab-" + TABS[to].id).focus();
  };
  if (tools) wireFolds($("edScroll"));
  on("edCount", () => reviewPanel());
  on("edUndo", () => editSend("undo"));
  on("edRedo", () => editSend("redo"));
  on("edReview", () => reviewPanel());
  updateBanner();
}

// what this part of the page does when the page starts
export function setup() {
  let t = null;
  try { t = localStorage.getItem("editTab"); } catch (e) {}
  S.editTab = TABS.some((x) => x.id === t) ? t : "borders";
  S.tabScroll = {};
  S.infoOpen = false;
}
