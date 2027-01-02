// Auto-Ticking Step-by-Step Modding Checklists (Workspace 1 bottom-left slot).
import { S } from "../core/store.js";
import { onEvent } from "../core/bus.js";
import { $, esc } from "../core/dom.js";
import { setMapDomain, setWorkspace } from "./shell.js";

const WORKFLOWS = [
  {
    id: "borders",
    title: "Redraw Borders & Split Ownership",
    steps: [
      { text: "Move provinces or paint state borders", match: (w) => /move|state brush/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("borders"); } },
      { text: "Paint country ownership (Owner Brush)", match: (w) => /give|owner/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("borders"); } },
      { text: "Check hub picture tethers on split states", match: (w) => /picture|locator/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("towns"); } },
      { text: "Review diffs & Save to mod", match: () => false, jump: () => setWorkspace("review") },
    ],
  },
  {
    id: "lake_sea",
    title: "Lake-to-Sea Chain",
    steps: [
      { text: "Convert lake province(s) to sea", match: (w) => /sea|lake/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("water"); } },
      { text: "Add port & naval exit on coastal states", match: (w) => /port/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("water"); } },
      { text: "Connect sea lanes & naval splines", match: (w) => /sea lane|naval/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("water"); } },
      { text: "Add strait or canal crossing if needed", match: (w) => /strait|canal/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("water"); } },
      { text: "Review validator & Save to mod", match: () => false, jump: () => setWorkspace("review") },
    ],
  },
  {
    id: "new_state",
    title: "New State Setup",
    steps: [
      { text: "Create new state from selected provinces", match: (w) => /new state/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("borders"); } },
      { text: "Tune arable land, resources & pops in 2. Data", match: (w) => /land|pop|building/i.test(w), jump: () => setWorkspace("data") },
      { text: "Set hub locators & town names", match: (w) => /locator|hub|name/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("towns"); } },
      { text: "Connect roads & railways to neighbours", match: (w) => /road|railway/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("roads"); } },
      { text: "Review & Save to mod", match: () => false, jump: () => setWorkspace("review") },
    ],
  },
  {
    id: "city_scale",
    title: "City Scale & Railway Clearance",
    steps: [
      { text: "Toggle City footprints & railways overlap preview", match: () => !!(S.layers && S.layers.cityFootprints), jump: () => { setWorkspace("map"); setMapDomain("towns"); } },
      { text: "Tune MESH_SCALE, GRID_SCALE & spline widths", match: (w) => /city scale|spline|road width/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("towns"); } },
      { text: "Tighten residential caps & building jitter", match: (w) => /city style|residential|growth/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("towns"); } },
      { text: "Drag overlapping hubs or curve railway splines", match: (w) => /picture|road/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("roads"); } },
      { text: "Review, Save & verify in-game with Cities.DrawDebugLines", match: () => false, jump: () => setWorkspace("review") },
    ],
  },
  {
    id: "import_png",
    title: "Import External provinces.png",
    steps: [
      { text: "Optional: load a tracing guide in Layers → Reference overlay", match: () => !!(S.REF_OVERLAY && S.REF_OVERLAY.bitmap), jump: () => { setWorkspace("map"); setMapDomain("provinces"); } },
      { text: "Open Provs → Import external provinces.png & preview your PNG", match: () => !!S.IMP, jump: () => { setWorkspace("map"); setMapDomain("provinces"); } },
      { text: "Clean anti-aliasing fringes & import into change list", match: (w) => /import external/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("provinces"); } },
      { text: "Review diffs, validator & Save to mod", match: () => false, jump: () => setWorkspace("review") },
    ],
  },
  {
    id: "plan_roads",
    title: "Plan Internal & Neighbour Railways",
    steps: [
      { text: "Double-click a state & open the Roads domain", match: () => !!(S.RD && !S.RD.error), jump: () => { setWorkspace("map"); setMapDomain("roads"); } },
      { text: "Click Plan internal link or a neighbour's Plan button", match: () => !!S.RR, jump: () => { setWorkspace("map"); setMapDomain("roads"); } },
      { text: "Curve handles, then click Add route (Enter) or press Enter", match: (w) => /road|railway/i.test(w), jump: () => { setWorkspace("map"); setMapDomain("roads"); } },
      { text: "Review diffs & Save to mod", match: () => false, jump: () => setWorkspace("review") },
    ],
  },
];

let activeWorkflow = "borders";

export function renderChecklist() {
  const card = $("checkCard");
  if (!card || card.hidden) return;
  const wf = WORKFLOWS.find((w) => w.id === activeWorkflow) || WORKFLOWS[0];
  const notes = ((S.ES && S.ES.edits) || []).map((e) => e.what || "");
  let h = `<div class="row" style="margin-bottom:6px">
    <select aria-label="Choose checklist workflow" id="chkFlowSel" class="keep-order grow">
      ${WORKFLOWS.map((w) => `<option value="${w.id}"${w.id === wf.id ? " selected" : ""}>${esc(w.title)}</option>`).join("")}
    </select>
    <button type="button" class="ghost small" id="chkClose" aria-label="Close checklist">✕</button>
  </div>`;
  h += wf.steps.map((st, i) => {
    const done = notes.some((txt) => st.match(txt)) || st.match("");
    return `<div class="step-row">
      <span class="step-tick${done ? " done" : ""}" aria-label="${done ? "Completed" : "Pending"}">${done ? "✓" : i + 1}</span>
      <span class="grow">${esc(st.text)}</span>
      <button type="button" class="small" data-chkgo="${i}">Go</button>
    </div>`;
  }).join("");
  card.innerHTML = h;
  if ($("chkFlowSel")) $("chkFlowSel").onchange = (e) => { activeWorkflow = e.target.value; renderChecklist(); };
  if ($("chkClose")) $("chkClose").onclick = () => toggleChecklist(false);
  card.querySelectorAll("[data-chkgo]").forEach((b) => {
    b.onclick = () => { const s = wf.steps[+b.dataset.chkgo]; if (s && s.jump) s.jump(); };
  });
}

export function toggleChecklist(force) {
  const card = $("checkCard"), btn = $("railChecklist");
  if (!card) return;
  const open = force !== undefined ? !!force : card.hidden;
  if (open) {
    // Collapse Layers popover so bottom-left HUD never collides with top-left modes bar at 1280x720
    const pop = $("layersPop"), lbtn = $("layersBtn");
    if (pop && pop.style.display === "block") {
      pop.style.display = "none";
      if (lbtn) lbtn.setAttribute("aria-expanded", "false");
    }
  }
  card.hidden = !open;
  if (btn) {
    btn.classList.toggle("active", open);
    btn.setAttribute("aria-expanded", String(open));
  }
  if (open) renderChecklist();
}

export function setup() {
  if ($("railChecklist")) $("railChecklist").onclick = () => toggleChecklist();
  onEvent("edit:applied", () => renderChecklist());
  onEvent("project:reset", () => toggleChecklist(false));
}
