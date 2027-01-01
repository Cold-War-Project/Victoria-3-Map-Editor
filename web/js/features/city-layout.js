// City Layout, Building Scale, Growth & Road Width UI (Design §3.5).
// Lives inside Map -> Towns & Hubs (with quick-link from Map -> Roads & Logistics).
import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { getJSON } from "../core/api.js";
import { draw } from "../map/view.js";
import { jumpNextOverlap, loadCityOverlay } from "../map/city-overlay.js";

const PRIMARY_DEFINES = [
  ["MESH_SCALE", "Building mesh scale", 0.05],
  ["GRID_SCALE", "City grid spacing", 0.05],
  ["CELL_SCORE_ROAD_PENALTY", "Road-avoidance penalty", 1],
  ["CITY_ROAD_DISTANCE_BIAS", "City road distance bias", 0.05],
  ["PORT_ROAD_DISTANCE_BIAS", "Port road distance bias", 0.05],
  ["DYNAMIC_TERRAIN_ROAD_WIDTH", "Road tree-clearing width", 0.1],
];

const ADV_DEFINES = [
  ["FARM_ROAD_DISTANCE_BIAS", "Farm road distance bias", 0.05],
  ["MINE_ROAD_DISTANCE_BIAS", "Mine road distance bias", 0.05],
  ["WOOD_ROAD_DISTANCE_BIAS", "Wood road distance bias", 0.05],
  ["NUM_GRID_LAYOUTS", "Grid layout variants", 1],
];

const SPLINE_LABELS = {
  railroad: "Railroad",
  dirtroad: "Dirt road",
  pavedroad: "Paved road",
  pavedroadsandstone: "Sandstone road",
  undeveloped: "Undeveloped road",
};

const OFFSET_LABELS = {
  rich_building_offsets: "Rich",
  mid_building_offsets: "Mid",
  poor_building_offsets: "Poor",
  building_offsets: "General",
};

export async function loadCityLayout(force = false) {
  if (S.clLoading && !force) return;
  S.clLoading = true;
  try {
    const j = await getJSON("/api/edit/city_layout");
    S.CITY_LAYOUT = j;
    S.clDraft = {
      defines: Object.fromEntries(Object.entries(j.defines || {}).map(([k, d]) => [k, d.value])),
      spline_widths: Object.fromEntries(Object.entries(j.spline_widths || {}).map(([k, d]) => [k, d.value])),
      linkSplines: true,
    };
    const types = j.city_types || [];
    if (!S.clCityKey || !types.some((c) => c.key === S.clCityKey)) {
      S.clCityKey = types.length ? types[0].key : "";
    }
    syncCityTypeDraft();
  } catch (e) {
    S.CITY_LAYOUT = { error: e.message || "Could not load city layout settings." };
  } finally {
    S.clLoading = false;
    refreshBox("city-layout");
  }
}

function syncCityTypeDraft() {
  const ct = (S.CITY_LAYOUT && S.CITY_LAYOUT.city_types || []).find((c) => c.key === S.clCityKey);
  if (!ct) { S.clTypeDraft = null; return; }
  S.clTypeDraft = {
    key: ct.key,
    city_type: ct.city_type,
    min_residential_buildings: ct.min_residential_buildings,
    max_residential_buildings: ct.max_residential_buildings,
    max_residence_points: ct.max_residence_points,
    offsets: JSON.parse(JSON.stringify(ct.offsets || {})),
    applyAllOfType: false,
  };
}

function sliderHtml(id, label, val, min, max, step, dataAttr) {
  return `<div class="slider-wrap">
    <div class="slider-top"><label for="${id}">${esc(label)}</label><span class="slider-val" id="${id}Val">${val}</span></div>
    <input type="range" id="${id}" ${dataAttr} min="${min}" max="${max}" step="${step}" value="${val}">
  </div>`;
}

function cityLayoutHtml() {
  if (!S.CITY_LAYOUT) {
    loadCityLayout();
    return `<div class="busy">Reading city scale &amp; spline styles…</div>`;
  }
  if (S.CITY_LAYOUT.error) return `<div class="issue warning">${esc(S.CITY_LAYOUT.error)}</div>`;

  const cl = S.CITY_LAYOUT;
  const d = S.clDraft;
  const ovOn = !!(S.layers && S.layers.cityFootprints);
  const ovCount = S.CITY_OV ? S.CITY_OV.overlaps : null;
  const winnerFile = (cl.defines.GRID_SCALE && cl.defines.GRID_SCALE.source_file) || (cl.defines.MESH_SCALE && cl.defines.MESH_SCALE.source_file) || "vanilla default";

  let h = `<div class="edbox">`;

  // Honest engine-limit notice (always visible)
  h += `<div class="note-box warn">
    <b>Engine notes:</b> Building scale, grid spacing, road avoidance, and road width are <b>mod-wide</b> (Victoria 3 has no per-state scale). Road-avoidance defines are soft scoring weights — in tight provinces where a rail crosses the hub center, drag the hub pin or curve the railway spline. Saving adds a <code>Cities.DrawDebugLines</code> in-game test step.
  </div>`;

  // Live On-Map City-Footprint vs Railway Overlap Preview Toggle
  const hasOv = ovCount !== null && ovCount > 0;
  const ovPillCls = hasOv ? "pill warn" : "pill save";
  const ovPillDis = hasOv ? "" : " disabled";
  const ovPillTitle = hasOv ? "Click to jump to the next overlapping hub" : "No hubs overlap passing railways";
  h += `<div class="row">
    <button type="button" id="clToggleOverlap" class="small${ovOn ? " primary" : ""}">${ovOn ? "Hide footprint &amp; rail preview" : "Preview city footprints &amp; railways"}</button>
    ${ovOn && ovCount !== null ? `<button type="button" class="${ovPillCls}" id="clOverlapPill"${ovPillDis} title="${ovPillTitle}">${ovCount} overlap${ovCount === 1 ? "" : "s"}${hasOv ? " ↗" : ""}</button>` : ""}
  </div>`;

  // Quick Presets
  h += `<div class="sec-card">
    <h3>Mod-wide Scale &amp; Road Width <span class="pill" title="Winning alphabetical defines file">${esc(winnerFile.split("/").pop())}</span></h3>
    <div class="preset-row">${Object.entries(cl.presets || {}).map(([pk, p]) =>
      `<button type="button" class="small" data-clpreset="${esc(pk)}">${esc(p.label)}</button>`
    ).join("")}</div>`;

  for (const [k, label, step] of PRIMARY_DEFINES) {
    const spec = cl.defines[k];
    if (!spec) continue;
    h += sliderHtml("clDef-" + k, label, d.defines[k], spec.min, spec.max, step, `data-cldef="${esc(k)}"`);
  }

  h += `<details><summary>Advanced defines (Farm/Mine/Wood bias &amp; layouts)</summary>`;
  for (const [k, label, step] of ADV_DEFINES) {
    const spec = cl.defines[k];
    if (!spec) continue;
    h += sliderHtml("clDef-" + k, label, d.defines[k], spec.min, spec.max, step, `data-cldef="${esc(k)}"`);
  }
  h += `</details>`;

  // Spline Ribbon Widths
  h += `<div class="sub"><b>Road &amp; railway ribbon width</b> (<code>${esc((cl.spline_styles_file || "").split("/").pop())}</code>)</div>
    <label class="lay-chk"><input type="checkbox" id="clLinkSplines"${d.linkSplines ? " checked" : ""}> Scale all land roads/rails together</label>`;
  for (const [sk, label] of Object.entries(SPLINE_LABELS)) {
    const spec = cl.spline_widths[sk];
    if (!spec) continue;
    h += sliderHtml("clSp-" + sk, label + " width", d.spline_widths[sk], spec.min, spec.max, 0.1, `data-clsp="${esc(sk)}"`);
  }
  h += `<div class="row end"><button type="button" id="clQueueScale" class="primary">Add scale &amp; width to change list</button></div></div>`;

  // Per-City-Style Growth Caps & Jitter
  const types = cl.city_types || [];
  if (types.length && S.clTypeDraft) {
    const td = S.clTypeDraft;
    const groups = {};
    for (const c of types) (groups[c.city_type] = groups[c.city_type] || []).push(c);
    const groupKeys = Object.keys(groups).sort();
    const optsHtml = groupKeys.map((g) => `<optgroup label="${esc(g)}">${groups[g].map((c) =>
      `<option value="${esc(c.key)}"${c.key === td.key ? " selected" : ""}>${esc(c.key)}</option>`
    ).join("")}</optgroup>`).join("");

    h += `<div class="sec-card">
      <h3>City Style Growth &amp; Jitter</h3>
      <div class="field-row"><label for="clCitySel">City style</label><select id="clCitySel" aria-label="City style" class="grow">${optsHtml}</select></div>
      <div class="rt-row">
        <label for="clMinRes">Min res.</label><input type="number" id="clMinRes" min="0" max="500" value="${td.min_residential_buildings}" style="width:66px">
        <label for="clMaxRes">Max res.</label><input type="number" id="clMaxRes" min="1" max="1000" value="${td.max_residential_buildings}" style="width:66px">
        <label for="clMaxPts">Max pts</label><input type="number" id="clMaxPts" min="1" max="2000" value="${td.max_residence_points}" style="width:66px">
      </div>
      <div class="row"><button type="button" class="small" id="clTightenJitter">Tighten jitter (keep inside grid cells)</button></div>`;

    const offEntries = Object.entries(td.offsets || {});
    if (offEntries.length) {
      h += offEntries.map(([ob, vals]) => `<div class="rt-row">
        <span style="width:52px" class="sub">${esc(OFFSET_LABELS[ob] || ob)}</span>
        <label for="clOffP-${ob}" class="sub">pos</label><input type="number" id="clOffP-${ob}" data-cloffp="${esc(ob)}" min="0" max="1" step="0.05" value="${vals.position}" style="width:60px">
        <label for="clOffR-${ob}" class="sub">rot</label><input type="number" id="clOffR-${ob}" data-cloffr="${esc(ob)}" min="0" max="360" step="5" value="${vals.rotation}" style="width:60px">
      </div>`).join("");
    }
    h += `<label class="lay-chk"><input type="checkbox" id="clApplyAllType"${td.applyAllOfType ? " checked" : ""}> Apply to all styles of type <b>${esc(td.city_type)}</b> (${(groups[td.city_type] || []).length})</label>
      <div class="row end"><button type="button" id="clQueueGrowth" class="primary">Add growth settings to change list</button></div>
    </div>`;
  }

  return h + `</div>`;
}

function cityLayoutWire(on) {
  if (!S.CITY_LAYOUT || S.CITY_LAYOUT.error) return;
  const cl = S.CITY_LAYOUT, d = S.clDraft;

  on("clToggleOverlap", async () => {
    S.layers.cityFootprints = !S.layers.cityFootprints;
    const chk = $("layCityFootprints");
    if (chk) chk.checked = S.layers.cityFootprints;
    if (S.layers.cityFootprints) await loadCityOverlay().catch(() => {});
    refreshBox("city-layout");
    draw();
  });
  on("clOverlapPill", () => { jumpNextOverlap(draw); });

  document.querySelectorAll("[data-clpreset]").forEach((b) => {
    b.onclick = () => {
      const p = cl.presets && cl.presets[b.dataset.clpreset];
      if (!p) return;
      Object.assign(d.defines, p.defines || {});
      Object.assign(d.spline_widths, p.spline_widths || {});
      refreshBox("city-layout");
    };
  });

  document.querySelectorAll("[data-cldef]").forEach((el) => {
    el.oninput = () => {
      const k = el.dataset.cldef;
      d.defines[k] = cl.defines[k].is_int ? Math.round(+el.value) : +el.value;
      const v = $("clDef-" + k + "Val");
      if (v) v.textContent = String(d.defines[k]);
    };
  });

  const linkChk = $("clLinkSplines");
  if (linkChk) linkChk.onchange = () => { d.linkSplines = !!linkChk.checked; };

  document.querySelectorAll("[data-clsp]").forEach((el) => {
    el.oninput = () => {
      const k = el.dataset.clsp;
      const val = +el.value;
      if (d.linkSplines) {
        for (const sk of Object.keys(SPLINE_LABELS)) {
          d.spline_widths[sk] = val;
          const inp = $("clSp-" + sk), lbl = $("clSp-" + sk + "Val");
          if (inp) inp.value = String(val);
          if (lbl) lbl.textContent = String(val);
        }
      } else {
        d.spline_widths[k] = val;
        const lbl = $("clSp-" + k + "Val");
        if (lbl) lbl.textContent = String(val);
      }
    };
  });

  on("clQueueScale", () => {
    const changedDefs = {};
    for (const [k, v] of Object.entries(d.defines || {})) {
      const orig = cl.defines[k] ? cl.defines[k].value : undefined;
      if (orig === undefined || Math.abs(Number(v) - Number(orig)) > 1e-6) changedDefs[k] = v;
    }
    const changedWidths = {};
    for (const [k, v] of Object.entries(d.spline_widths || {})) {
      const orig = cl.spline_widths[k] ? cl.spline_widths[k].value : undefined;
      if (orig === undefined || Math.abs(Number(v) - Number(orig)) > 1e-6) changedWidths[k] = v;
    }
    if (!Object.keys(changedDefs).length && !Object.keys(changedWidths).length) {
      S.editMsg = "No city scale or road-width values changed yet.";
      editPanel();
      return;
    }
    editSend("op", {
      op: { op: "city_scale", defines: changedDefs, spline_widths: changedWidths },
    }).then((j) => {
      if (j) {
        S.CITY_LAYOUT = null;
        editPanel();
      }
    });
  });

  const sel = $("clCitySel");
  if (sel) sel.onchange = () => { S.clCityKey = sel.value; syncCityTypeDraft(); refreshBox("city-layout"); };
  const td = S.clTypeDraft;
  if (td) {
    if ($("clMinRes")) $("clMinRes").oninput = (e) => { td.min_residential_buildings = +e.target.value; };
    if ($("clMaxRes")) $("clMaxRes").oninput = (e) => { td.max_residential_buildings = +e.target.value; };
    if ($("clMaxPts")) $("clMaxPts").oninput = (e) => { td.max_residence_points = +e.target.value; };
    document.querySelectorAll("[data-cloffp]").forEach((el) => {
      el.oninput = () => { td.offsets[el.dataset.cloffp].position = +el.value; };
    });
    document.querySelectorAll("[data-cloffr]").forEach((el) => {
      el.oninput = () => { td.offsets[el.dataset.cloffr].rotation = +el.value; };
    });
    if ($("clApplyAllType")) $("clApplyAllType").onchange = (e) => { td.applyAllOfType = !!e.target.checked; };
    on("clTightenJitter", () => {
      for (const ob of Object.keys(td.offsets)) {
        td.offsets[ob].position = 0.05;
        td.offsets[ob].rotation = 5;
      }
      refreshBox("city-layout");
    });
    on("clQueueGrowth", () => {
      const op = {
        op: "city_type_growth",
        min_residential_buildings: td.min_residential_buildings,
        max_residential_buildings: td.max_residential_buildings,
        max_residence_points: td.max_residence_points,
        offsets: td.offsets,
      };
      if (td.applyAllOfType) op.apply_to_type = td.city_type;
      else op.keys = [td.key];
      editSend("op", { op }).then((j) => {
        if (j) {
          S.CITY_LAYOUT = null;
          editPanel();
        }
      });
    });
  }
}

export function setup() {
  S.CITY_LAYOUT = null;
  S.clLoading = false;
  S.clDraft = null;
  S.clCityKey = "";
  S.clTypeDraft = null;
  onEvent("edit:refresh", () => { S.CITY_LAYOUT = null; });
  registerBox({
    id: "city-layout",
    tab: "towns",
    order: 20,
    title: "City scale, density & road width",
    help: "Scale city buildings, tighten grids, steer cities away from roads, slim railway ribbons, and tune residential growth.",
    guide: "g-city-layout",
    open: true,
    html: cityLayoutHtml,
    wire: cityLayoutWire,
  });
}
