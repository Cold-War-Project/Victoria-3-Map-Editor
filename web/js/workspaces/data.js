// Workspace 2 — Data (Wide States & Countries Tables + 7-Tab State Sheet + Zero Draft-Loss State Machine).
import { S } from "../core/store.js";
import { onEvent } from "../core/bus.js";
import { $, esc, fmt, pretty } from "../core/dom.js";
import { getJSON } from "../core/api.js";
import { editSend } from "../edit/send.js";
import {
  clearAllDrafts,
  clearDraft,
  clearStateDrafts,
  dirtyCount,
  dirtyOwners,
  dirtyTabs,
  getDraft,
  isDirty,
  listDirtyEntries,
  setDraft,
  setDraftCommitHandler,
} from "../core/drafts.js";
import { askChoice } from "../app/dialog.js";
import { setMapDomain, setWorkspace } from "../app/shell.js";
import { setUI } from "../app/guide.js";
import { armOwnerBrushForCountry } from "../features/brush.js";
import { countryFromText, countryLabel, stateFromText } from "../edit/picker.js";
import { PEO_KINDS, peoOwnerWho } from "../features/people.js";
import { loadTraits, openTrait, traitByKey, traitEffects, traitFromText, traitLabel } from "../features/traits.js";
import { selectCountry, selectState, zoomToMask } from "../panel/info.js";
import { buildMaskGeometry } from "../map/selection.js";

const SHEET_TABS = [
  { id: "overview", label: "Overview" },
  { id: "owners", label: "Owners" },
  { id: "people", label: "People" },
  { id: "buildings", label: "Buildings" },
  { id: "land", label: "Land & Resources" },
  { id: "traits", label: "Traits" },
  { id: "claims", label: "Homelands & Claims" },
];

const bname = (k) => pretty(String(k || "").replace(/^building_/, ""));

let dFilter = "";
let dSort = { col: "name", asc: true };
let dTab = "overview";
let dOwner = "";
let dBldFilter = "";
let dDataCache = {}; // stateKey -> { peo, sv, dmg }
let dOwnAddFor = null; // building index with open inline "+ owner" form
let dOwnNew = null;
let dCommitBusy = false;
let dSheetTok = 0;

function landStates() {
  if (!S.D) return [];
  return S.D.states.filter((s) => !s.sea);
}

function drawDataMiniMap() {
  const mc = $("dataMapCanvas");
  const left = $("dataLeft");
  if (!mc || !left || left.hidden || !S.modeCanvas || !S.W || !S.H) return;
  const r = mc.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const dpr = window.devicePixelRatio || 1;
  mc.width = Math.round(r.width * dpr);
  mc.height = Math.round(r.height * dpr);
  const c = mc.getContext("2d");
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.fillStyle = "#162436";
  c.fillRect(0, 0, r.width, r.height);

  // Compute zoom bbox for focused state or country (or full world)
  let x0 = 0, y0 = 0, x1 = S.W, y1 = S.H;
  const hiProvs = [];
  if (S.dataStateKey) {
    const si = S.D.states.findIndex((s) => s.key === S.dataStateKey);
    if (si >= 0) {
      let bx0 = 1e9, by0 = 1e9, bx1 = -1, by1 = -1;
      for (let i = 0; i < S.D.pstate.length; i++) {
        if (S.D.pstate[i] === si && S.bx1[i] >= 0) {
          hiProvs.push(i);
          if (!(S.bWrap && S.bWrap[i])) {
            bx0 = Math.min(bx0, S.bx0[i]); by0 = Math.min(by0, S.by0[i]);
            bx1 = Math.max(bx1, S.bx1[i]); by1 = Math.max(by1, S.by1[i]);
          }
        }
      }
      if (bx1 >= bx0) {
        const pad = Math.max(24, Math.max(bx1 - bx0, by1 - by0) * 0.6);
        x0 = Math.max(0, bx0 - pad); y0 = Math.max(0, by0 - pad);
        x1 = Math.min(S.W, bx1 + pad); y1 = Math.min(S.H, by1 + pad);
      }
    }
  }
  const sw = Math.max(1, x1 - x0), sh = Math.max(1, y1 - y0);
  const scale = Math.min(r.width / sw, r.height / sh);
  const ox = (r.width - sw * scale) / 2 - x0 * scale;
  const oy = (r.height - sh * scale) / 2 - y0 * scale;
  c.imageSmoothingEnabled = scale < 1;
  c.drawImage(S.modeCanvas, 0, 0, S.W, S.H, ox, oy, S.W * scale, S.H * scale);

  if (hiProvs.length && S.pidx) {
    const mask = new Uint8Array(S.D.provinces.length + 1);
    for (const i of hiProvs) mask[i] = 1;
    const geom = buildMaskGeometry(mask);
    if (geom) {
      c.fillStyle = "rgba(245, 158, 11, 0.28)";
      c.beginPath();
      for (let j = 0; j < geom.fills.length; j += 3) {
        c.rect(ox + geom.fills[j] * scale, oy + geom.fills[j + 1] * scale, Math.max(1, geom.fills[j + 2] * scale), Math.max(1, scale));
      }
      c.fill();
      c.strokeStyle = "#f59e0b";
      c.lineWidth = 1.8;
      c.beginPath();
      for (let j = 0; j < geom.segs.length; j += 4) {
        c.moveTo(ox + geom.segs[j] * scale, oy + geom.segs[j + 1] * scale);
        c.lineTo(ox + geom.segs[j + 2] * scale, oy + geom.segs[j + 3] * scale);
      }
      c.stroke();
    }
  }
}

async function ensureStateData(key) {
  if (!key) return null;
  if (!dDataCache[key]) {
    const [peo, sv, dmg] = await Promise.all([
      getJSON(`/api/edit/people?state=${encodeURIComponent(key)}`).catch((e) => ({ error: e.message })),
      getJSON(`/api/edit/state_values?state=${encodeURIComponent(key)}`).catch((e) => ({ error: e.message })),
      getJSON(`/api/edit/damage?state=${encodeURIComponent(key)}`).catch(() => null),
    ]);
    dDataCache[key] = { peo, sv, dmg };
  }
  const cache = dDataCache[key];
  const owners = (cache.peo && cache.peo.owners) || [];
  if (!dOwner || !owners.includes(dOwner)) dOwner = owners[0] || "";
  return cache;
}

function getPeopleDraft(key, owner, peo) {
  let d = getDraft(key, "people", owner);
  if (!d) {
    d = ((peo && peo.pops && peo.pops[owner]) || []).map((x) => ({
      i: x.i, culture: x.culture, religion: x.religion, pop_type: x.pop_type, size: x.size,
    }));
  }
  return d;
}

function getBuildingsDraft(key, owner, peo) {
  let d = getDraft(key, "buildings", owner);
  if (!d) {
    d = ((peo && peo.buildings && peo.buildings[owner]) || []).map((b) => ({
      id: b.id, building: b.building, entries: b.entries.map((e) => ({ ...e })),
    }));
  }
  return d;
}

function getLandDraft(key, sv) {
  let d = getDraft(key, "land", "");
  if (!d && sv && !sv.error) {
    d = {
      arable_land: sv.arable_land,
      arable_resources: [...(sv.arable_resources || [])],
      capped: Object.entries(sv.capped || {}).map(([k, v]) => ({ k, v })),
      resources: (sv.resources || []).map((r) => ({ type: r.type, discovered: r.discovered, undiscovered: r.undiscovered, other: r.other || [] })),
      subsistence_building: sv.subsistence_building,
      naval_exit_id: sv.naval_exit_id,
    };
  }
  return d;
}

function getClaimsDraft(key, sv) {
  let d = getDraft(key, "claims", "");
  if (!d && sv && !sv.error) {
    d = { homelands: [...(sv.homelands || [])], claims: [...(sv.claims || [])] };
  }
  return d;
}

function getOverviewDraft(key, sv) {
  let d = getDraft(key, "overview", "");
  if (!d && sv && !sv.error) {
    d = { name: sv.name };
  }
  return d;
}

async function confirmDirtyStateChange(nextAction) {
  if (!S.dataStateKey || dirtyCount(S.dataStateKey) <= 0) { await nextAction(); return; }
  const choice = await askChoice({
    title: "Unqueued edits on this state",
    html: `<p>You have ${dirtyCount(S.dataStateKey)} tab(s) with unqueued edits on <b>${esc(S.dataStateKey)}</b>. Add them to the change list first?</p>`,
    buttons: [
      { id: "dlgStay", label: "Stay" },
      { id: "dlgDiscard", label: "Discard", cls: "danger" },
      { id: "dlgAdd", label: "Add to change list", cls: "main" },
    ],
    focus: "dlgAdd",
  });
  if (choice === "dlgAdd") {
    const ok = await commitAllDrafts(S.dataStateKey);
    if (ok) await nextAction();
  } else if (choice === "dlgDiscard") {
    clearStateDrafts(S.dataStateKey);
    await nextAction();
  }
}

async function commitSingleDraft(entry) {
  const { state, tab, owner, data } = entry;
  let op = null;
  if (tab === "overview") {
    op = { op: "state_name", state, name: data.name };
  } else if (tab === "people") {
    op = { op: "state_pops", state, tag: owner, pops: data.map((x) => ({ i: x.i, culture: x.culture, religion: x.religion, size: +x.size || 0 })) };
  } else if (tab === "buildings") {
    op = {
      op: "state_buildings", state, tag: owner,
      buildings: data.map((b) => {
        const add = b.entries.filter((e) => e.owner && +e.levels > 0).map((e) => ({ ...e.owner, levels: +e.levels }));
        return b.id ? { id: b.id, building: b.building, levels: b.entries.filter((e) => !e.owner).map((e) => +e.levels || 0), add } : { building: b.building, owners: add };
      }),
    };
  } else if (tab === "land") {
    const capped = {};
    (data.capped || []).forEach((c) => { if (c.k) capped[c.k] = c.v; });
    op = {
      op: "state_values", state,
      arable_land: data.arable_land,
      arable_resources: data.arable_resources,
      capped,
      resources: (data.resources || []).map((r) => ({ type: r.type, discovered: r.discovered, undiscovered: r.undiscovered })),
      subsistence_building: data.subsistence_building,
      naval_exit_id: data.naval_exit_id,
    };
  } else if (tab === "claims") {
    op = { op: "state_people", state, homelands: data.homelands, claims: data.claims };
  }
  if (!op) return false;
  dCommitBusy = true;
  try {
    const res = await editSend("op", { op });
    if (res) {
      // Strictly clear ONLY the committed (state, tab, owner) draft — NEVER touch sibling tabs or owners!
      clearDraft(state, tab, owner);
      delete dDataCache[state];
      return true;
    }
    return false;
  } finally {
    dCommitBusy = false;
  }
}

async function commitAllDrafts(stateKey) {
  const entries = listDirtyEntries(stateKey);
  for (const e of entries) {
    const ok = await commitSingleDraft(e);
    if (!ok) return false;
  }
  return true;
}

function renderToolbar() {
  const tb = $("dataToolbar");
  if (!tb || !S.D) return;
  const leftHidden = $("dataLeft") && $("dataLeft").hidden;
  const states = landStates();
  const idx = S.dataStateKey ? states.findIndex((s) => s.key === S.dataStateKey) : -1;
  tb.innerHTML = `
    <div class="seg-group" role="group" aria-label="Entity table">
      <button type="button" class="small${S.dataEntity === "states" && !S.dataStateKey ? " primary" : ""}" id="dataTabStates">States Table (${states.length})</button>
      <button type="button" class="small${S.dataEntity === "countries" && !S.dataStateKey ? " primary" : ""}" id="dataTabCountries">Countries Table (${S.D.countries.filter((c) => c.defined).length})</button>
    </div>
    ${!S.dataStateKey ? `<input type="text" aria-label="Filter table" id="dataFilter" value="${esc(dFilter)}" placeholder="Filter ${S.dataEntity === "countries" ? "countries by name, tag, culture…" : "states by name, key, owner…"}" class="grow">` : `
      <span class="pill accent">${esc((states[idx] && states[idx].name) || S.dataStateKey)} <code>${esc(S.dataStateKey)}</code></span>
      <div class="row">
        <button type="button" class="small" id="dataPrev"${idx <= 0 ? " disabled" : ""}>← Prev state</button>
        <button type="button" class="small" id="dataNext"${idx < 0 || idx >= states.length - 1 ? " disabled" : ""}>Next state →</button>
        <button type="button" class="small" id="dataBackTable">All states</button>
      </div>
    `}
    ${leftHidden ? `<button type="button" class="small" id="dataShowMap">Show Map</button>` : ""}
  `;
  if ($("dataTabStates")) $("dataTabStates").onclick = () => confirmDirtyStateChange(() => { S.dataEntity = "states"; S.dataStateKey = null; renderDataWorkspace(); });
  if ($("dataTabCountries")) $("dataTabCountries").onclick = () => confirmDirtyStateChange(() => { S.dataEntity = "countries"; S.dataStateKey = null; renderDataWorkspace(); });
  if ($("dataBackTable")) $("dataBackTable").onclick = () => confirmDirtyStateChange(() => { S.dataStateKey = null; renderDataWorkspace(); });
  if ($("dataPrev")) $("dataPrev").onclick = () => confirmDirtyStateChange(() => { if (idx > 0) { S.dataStateKey = states[idx - 1].key; dOwner = ""; renderDataWorkspace(); } });
  if ($("dataNext")) $("dataNext").onclick = () => confirmDirtyStateChange(() => { if (idx >= 0 && idx < states.length - 1) { S.dataStateKey = states[idx + 1].key; dOwner = ""; renderDataWorkspace(); } });
  if ($("dataFilter")) $("dataFilter").oninput = (e) => { dFilter = e.target.value; renderTableBody(); };
  if ($("dataShowMap")) $("dataShowMap").onclick = () => { $("dataLeft").hidden = false; $("dataSplitter").hidden = false; renderToolbar(); drawDataMiniMap(); };
}

function renderTableBody() {
  const body = $("dataBody");
  if (!body || !S.D) return;
  const q = dFilter.trim().toLowerCase();

  if (S.dataEntity === "countries") {
    let rows = S.D.countries.filter((c) => c.defined).filter((c) =>
      !q || c.name.toLowerCase().includes(q) || c.tag.toLowerCase().includes(q) || (c.cultures || []).some((u) => u.toLowerCase().includes(q))
    );
    rows.sort((a, b) => {
      const mul = dSort.asc ? 1 : -1;
      if (dSort.col === "states") return ((a.states || 0) - (b.states || 0)) * mul;
      if (dSort.col === "tag") return a.tag.localeCompare(b.tag) * mul;
      return a.name.localeCompare(b.name) * mul;
    });
    body.innerHTML = `<table class="grid" id="countriesTable">
      <thead><tr>
        <th data-dsort="name">Country</th>
        <th data-dsort="tag">Tag</th>
        <th>Capital</th>
        <th>Cultures</th>
        <th data-dsort="states" class="n">Owned States</th>
        <th>Actions</th>
      </tr></thead>
      <tbody>${rows.map((c) => {
        const cap = c.capital ? ((S.D.states.find((s) => s.key === c.capital) || {}).name || c.capital) : "—";
        const sw = `rgb(${(c.color || [128, 128, 128]).join(",")})`;
        return `<tr class="clickable" data-ctag="${esc(c.tag)}">
          <td><span class="sw" style="background:${sw}"></span><b>${esc(c.name)}</b></td>
          <td><code>${esc(c.tag)}</code></td>
          <td>${esc(cap)}</td>
          <td class="sub">${esc((c.cultures || []).join(", ") || "—")}</td>
          <td class="n">${fmt(c.states || 0)}</td>
          <td>
            <button type="button" class="small" data-cfilter="${esc(c.tag)}">States</button>
            <button type="button" class="small" data-cmap="${esc(c.tag)}">On Map</button>
          </td>
        </tr>`;
      }).join("")}</tbody></table>`;
    body.querySelectorAll("[data-dsort]").forEach((th) => {
      th.onclick = () => { dSort = { col: th.dataset.dsort, asc: dSort.col === th.dataset.dsort ? !dSort.asc : true }; renderTableBody(); };
    });
    body.querySelectorAll("[data-cfilter]").forEach((b) => {
      b.onclick = (ev) => { ev.stopPropagation(); S.dataEntity = "states"; dFilter = b.dataset.cfilter; renderDataWorkspace(); };
    });
    body.querySelectorAll("[data-cmap]").forEach((b) => {
      b.onclick = async (ev) => {
        ev.stopPropagation();
        await setWorkspace("map");
        selectCountry(b.dataset.cmap);
        zoomToMask(S.selMask, 3);
      };
    });
    return;
  }

  let rows = landStates().filter((s) => {
    if (!q) return true;
    return s.name.toLowerCase().includes(q)
      || s.key.toLowerCase().includes(q)
      || (s.owners || []).some((o) => o.tag.toLowerCase().includes(q));
  });
  rows.sort((a, b) => {
    const mul = dSort.asc ? 1 : -1;
    if (dSort.col === "pop") return ((a.pop || 0) - (b.pop || 0)) * mul;
    if (dSort.col === "provinces") return ((a.provinces || 0) - (b.provinces || 0)) * mul;
    if (dSort.col === "arable") return ((a.arable || 0) - (b.arable || 0)) * mul;
    return a.name.localeCompare(b.name) * mul;
  });
  body.innerHTML = `<table class="grid" id="statesTable">
    <thead><tr>
      <th data-dsort="name">State</th>
      <th>Owners</th>
      <th data-dsort="provinces" class="n">Provs</th>
      <th data-dsort="pop" class="n">Population</th>
      <th data-dsort="arable" class="n">Arable</th>
      <th class="n">Traits</th>
      <th></th>
    </tr></thead>
    <tbody>${rows.map((s) => {
      const ownersHtml = (s.owners || []).map((o) => `<span class="pill">${esc(o.tag)} · ${o.provs}</span>`).join(" ") || `<span class="sub">Unowned</span>`;
      const hasDirty = dirtyCount(s.key) > 0;
      return `<tr class="clickable" data-sopen="${esc(s.key)}">
        <td><b>${esc(s.name)}</b> ${hasDirty ? `<span class="dirty-dot" title="Unqueued edits"></span>` : ""}<div class="sub"><code>${esc(s.key)}</code></div></td>
        <td>${ownersHtml}</td>
        <td class="n">${fmt(s.provinces)}</td>
        <td class="n">${fmt(s.pop)}</td>
        <td class="n">${fmt(s.arable || 0)}</td>
        <td class="n">${fmt(s.traits || 0)}</td>
        <td><button type="button" class="small primary" data-sopen="${esc(s.key)}">Edit</button></td>
      </tr>`;
    }).join("")}</tbody></table>`;

  body.querySelectorAll("[data-dsort]").forEach((th) => {
    th.onclick = () => { dSort = { col: th.dataset.dsort, asc: dSort.col === th.dataset.dsort ? !dSort.asc : true }; renderTableBody(); };
  });
  body.querySelectorAll("[data-sopen]").forEach((el) => {
    el.onclick = (ev) => {
      ev.stopPropagation();
      S.dataStateKey = el.dataset.sopen;
      dOwner = "";
      dOwnAddFor = null;
      renderDataWorkspace();
    };
  });
}

function renderSubtabs(key) {
  const bar = $("dataSubtabs");
  if (!bar) return;
  if (!key) { bar.hidden = true; return; }
  bar.hidden = false;
  const dirty = dirtyTabs(key);
  bar.innerHTML = SHEET_TABS.map((t) =>
    `<button type="button" role="tab" class="subtab${dTab === t.id ? " active" : ""}" aria-selected="${dTab === t.id}" data-dtab="${t.id}">${esc(t.label)}${dirty.has(t.id) ? `<span class="dirty-dot" title="Unqueued edits"></span>` : ""}</button>`
  ).join("");
  bar.querySelectorAll("[data-dtab]").forEach((b) => {
    b.onclick = () => { dTab = b.dataset.dtab; dOwnAddFor = null; renderStateSheet(key); };
  });
}

function renderDraftBar(key) {
  const bar = $("dataDraftBar");
  if (!bar) return;
  if (!key) { bar.hidden = true; return; }
  const ownerForTab = (dTab === "people" || dTab === "buildings") ? dOwner : "";
  const curDirty = isDirty(key, dTab, ownerForTab);
  const totalDirty = dirtyCount(key);
  const editable = S.ES ? S.ES.editable : true;
  const supportsDraft = ["overview", "people", "buildings", "land", "claims"].includes(dTab);
  bar.hidden = false;
  bar.innerHTML = `
    <span class="sub">${totalDirty ? `<b>${totalDirty}</b> unqueued draft(s) on this state (switching tabs or owners preserves all drafts).` : "All changes on this state are up to date."}</span>
    <div class="row">
      ${supportsDraft ? `<button type="button" id="dataResetTab"${curDirty ? "" : " disabled"}>Reset tab</button>
      <button type="button" id="dataQueueTab" class="primary"${curDirty && editable ? "" : " disabled"}>Add to change list</button>` : ""}
    </div>`;
  if ($("dataResetTab")) {
    $("dataResetTab").onclick = () => {
      clearDraft(key, dTab, ownerForTab);
      renderStateSheet(key);
    };
  }
  if ($("dataQueueTab")) {
    $("dataQueueTab").onclick = async () => {
      const data = getDraft(key, dTab, ownerForTab);
      if (!data) return;
      const ok = await commitSingleDraft({ state: key, tab: dTab, owner: ownerForTab, data });
      if (ok) renderStateSheet(key);
    };
  }
}

function ownerSwitcherHtml(key, tab, owners) {
  const dOwn = dirtyOwners(key, tab);
  return `<div class="row" style="margin-bottom:10px">
    <span class="sub">Split-state owner:</span>
    <div class="seg-group" role="group" aria-label="State owner">
      ${owners.map((t) => `<button type="button" class="small${t === dOwner ? " primary" : ""}" data-downer="${esc(t)}">${esc(t)}${dOwn.has(t) ? `<span class="dirty-dot"></span>` : ""}</button>`).join("")}
    </div>
  </div>`;
}

async function renderStateSheet(key) {
  const body = $("dataBody");
  if (!body || !S.D) return;
  const tok = ++dSheetTok;
  renderSubtabs(key);
  renderDraftBar(key);
  body.innerHTML = `<div class="busy">Loading ${esc(key)}…</div>`;
  const cache = await ensureStateData(key);
  if (!cache || S.dataStateKey !== key || tok !== dSheetTok) return;
  const { peo, sv, dmg } = cache;
  const st = S.D.states.find((s) => s.key === key);
  if ($("dataMapTitle")) $("dataMapTitle").textContent = st ? st.name : key;
  drawDataMiniMap();

  if (dTab === "overview") {
    const ov = getOverviewDraft(key, sv) || { name: st ? st.name : key };
    body.innerHTML = `<div class="sec-card">
      <h3>State Overview</h3>
      <div class="field-row"><label for="dOvName">Display name</label><input type="text" id="dOvName" value="${esc(ov.name)}" class="grow"></div>
      <div class="sub">Script key: <code>${esc(key)}</code> · ${fmt(st ? st.provinces : 0)} provinces · ${fmt(st ? st.pop : 0)} total population</div>
      <div class="row">
        <button type="button" class="small" id="dJumpMap">Show on Map</button>
      </div>
    </div>`;
    if ($("dOvName")) $("dOvName").oninput = (e) => {
      setDraft(key, "overview", "", { name: e.target.value }, e.target.value !== (sv && sv.name));
      renderSubtabs(key); renderDraftBar(key);
    };
    if ($("dJumpMap")) $("dJumpMap").onclick = async () => {
      await setWorkspace("map");
      const si = S.D.states.findIndex((s) => s.key === key);
      selectState(si); zoomToMask(S.selMask, 6);
    };
  } else if (dTab === "owners") {
    const owners = (st && st.owners) || [];
    const totalProvs = Math.max(1, owners.reduce((a, o) => a + (o.provs || 0), 0));
    let h = `<div class="sec-card"><h3>Split-State Owners</h3>`;
    if (!owners.length) h += `<div class="sub">Nobody owns this state at the start.</div>`;
    else {
      h += `<table class="grid"><thead><tr><th>Country</th><th class="n">Provinces</th><th class="n">Share</th><th class="n">Pops</th><th class="n">Buildings</th><th>Actions</th></tr></thead><tbody>`;
      for (const o of owners) {
        const c = S.D.countries.find((x) => x.tag === o.tag);
        const popSum = ((peo && peo.pops && peo.pops[o.tag]) || []).reduce((a, x) => a + (+x.size || 0), 0);
        const bldSum = ((peo && peo.buildings && peo.buildings[o.tag]) || []).reduce((a, b) => a + b.entries.reduce((s, e) => s + (+e.levels || 0), 0), 0);
        const pct = Math.round((o.provs / totalProvs) * 100);
        h += `<tr>
          <td><b>${esc(c ? c.name : o.tag)}</b> <code>${esc(o.tag)}</code></td>
          <td class="n">${fmt(o.provs)}</td>
          <td class="n">${pct}%</td>
          <td class="n">${fmt(popSum)}</td>
          <td class="n">${fmt(bldSum)}</td>
          <td><button type="button" class="small primary" data-paintowner="${esc(o.tag)}">Paint ownership on Map</button></td>
        </tr>`;
      }
      h += `</tbody></table>`;
    }
    h += `</div>`;
    // Read-only War Damage + war_damage_fix
    h += `<div class="sec-card" style="margin-top:10px"><h3>War Damage (Read-Only)</h3>`;
    if (!dmg || !dmg.has_any) {
      h += `<div class="sub">No devastation / war damage lines in this state.</div>`;
    } else {
      h += `<table class="grid"><thead><tr><th>Country</th><th class="n">Devastation</th><th>Status</th></tr></thead><tbody>
        ${(dmg.rows || []).map((r) => `<tr><td><code>${esc(r.tag)}</code></td><td class="n">${esc(r.amount)}</td><td class="sub">${esc(r.status || "")}</td></tr>`).join("")}
      </tbody></table>`;
      if (dmg.needs_fix) {
        h += `<div class="row"><button type="button" class="primary" id="dWarDmgFix">Fix war damage owners</button></div>`;
      }
    }
    h += `</div>`;
    body.innerHTML = h;
    body.querySelectorAll("[data-paintowner]").forEach((b) => {
      b.onclick = async () => {
        const tag = b.dataset.paintowner;
        if (await setWorkspace("map")) {
          setMapDomain("borders");
          armOwnerBrushForCountry(tag);
        }
      };
    });
    if ($("dWarDmgFix")) $("dWarDmgFix").onclick = async () => {
      const ok = await editSend("op", { op: { op: "war_damage_fix", state: key } });
      if (ok) { delete dDataCache[key]; renderStateSheet(key); }
    };
  } else if (dTab === "people") {
    const owners = (peo && peo.owners) || [];
    if (!owners.length) { body.innerHTML = `<div class="sub">Nobody owns this state at start, so it has no pops.</div>`; return; }
    const rows = getPeopleDraft(key, dOwner, peo);
    const total = Math.max(1, rows.reduce((a, x) => a + (+x.size || 0), 0));
    let h = ownerSwitcherHtml(key, "people", owners);
    h += `<table class="grid" id="dataPopsTable"><thead><tr>
      <th style="min-width:170px">Culture</th>
      <th style="min-width:150px">Religion</th>
      <th class="n" style="width:110px">Size</th>
      <th style="min-width:110px">Share</th>
      <th style="width:42px"></th>
    </tr></thead><tbody>`;
    rows.forEach((x, n) => {
      const pct = Math.round(((+x.size || 0) / total) * 100);
      h += `<tr>
        <td><input aria-label="Culture" type="text" data-dpop="${n}" data-f="culture" list="dCultures" value="${esc(x.culture)}" class="grow" style="width:100%"></td>
        <td><input aria-label="Religion" type="text" data-dpop="${n}" data-f="religion" list="dReligions" value="${esc(x.religion || "")}" placeholder="(default)" style="width:100%"></td>
        <td class="n"><input aria-label="Size" type="number" data-dpop="${n}" data-f="size" min="1" value="${x.size}" style="width:98px"></td>
        <td><div class="row"><div class="pct-bar grow"><i style="width:${pct}%"></i></div><span class="sub" data-dpct="${n}">${pct}%</span></div></td>
        <td><button type="button" class="small" data-dpopdel="${n}" title="Remove pop">×</button></td>
      </tr>`;
    });
    h += `</tbody></table>
      <div class="row" style="margin-top:8px"><button type="button" id="dPopAdd">+ Add a pop</button><span class="sub">Total: <b id="dPopTotal">${fmt(rows.reduce((a, x) => a + (+x.size || 0), 0))}</b></span></div>
      <datalist id="dCultures">${(peo.cultures || []).slice().sort().map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
      <datalist id="dReligions">${(peo.religions || []).slice().sort().map((c) => `<option value="${esc(c)}">`).join("")}</datalist>`;
    body.innerHTML = h;
    body.querySelectorAll("[data-downer]").forEach((b) => { b.onclick = () => { dOwner = b.dataset.downer; renderStateSheet(key); }; });
    const touchPops = () => {
      setDraft(key, "people", dOwner, rows, true);
      renderSubtabs(key); renderDraftBar(key);
      const tot = rows.reduce((a, x) => a + (+x.size || 0), 0);
      if ($("dPopTotal")) $("dPopTotal").textContent = fmt(tot);
      const denom = Math.max(1, tot);
      rows.forEach((x, n) => {
        const pct = Math.round(((+x.size || 0) / denom) * 100);
        const span = body.querySelector(`[data-dpct="${n}"]`);
        if (span) { span.textContent = `${pct}%`; const bar = span.previousElementSibling && span.previousElementSibling.firstElementChild; if (bar) bar.style.width = `${pct}%`; }
      });
    };
    body.querySelectorAll("[data-dpop]").forEach((el) => {
      el.oninput = () => {
        const x = rows[+el.dataset.dpop];
        x[el.dataset.f] = el.dataset.f === "size" ? +el.value : el.value.trim();
        touchPops();
      };
    });
    body.querySelectorAll("[data-dpopdel]").forEach((b) => {
      b.onclick = () => { rows.splice(+b.dataset.dpopdel, 1); setDraft(key, "people", dOwner, rows, true); renderStateSheet(key); };
    });
    if ($("dPopAdd")) $("dPopAdd").onclick = () => {
      rows.push({ i: null, culture: "", religion: "", size: 1000 });
      setDraft(key, "people", dOwner, rows, true);
      renderStateSheet(key);
    };
  } else if (dTab === "buildings") {
    const owners = (peo && peo.owners) || [];
    if (!owners.length) { body.innerHTML = `<div class="sub">Nobody owns this state at start, so it has no buildings.</div>`; return; }
    const blds = getBuildingsDraft(key, dOwner, peo);
    let h = ownerSwitcherHtml(key, "buildings", owners);
    h += `<div class="row" style="margin-bottom:8px">
      <input type="text" aria-label="Filter buildings" id="dBldFilter" value="${esc(dBldFilter)}" placeholder="Filter buildings…" class="grow">
      <button type="button" id="dBldAdd">+ Add a building</button>
    </div>
    <div class="edbox" id="dBldList"></div>
    <datalist id="dBuildTypes">${(peo.building_types || []).slice().sort().map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    <datalist id="dCompanies">${(peo.companies || []).slice().sort().map((c) => `<option value="${esc(c)}">`).join("")}</datalist>`;
    body.innerHTML = h;

    const renderBldCards = () => {
      const box = $("dBldList");
      if (!box) return;
      const q = dBldFilter.trim().toLowerCase();
      let cards = "";
      blds.forEach((b, n) => {
        if (q && !(b.building || "").toLowerCase().includes(q) && !pretty(b.building || "").toLowerCase().includes(q)) return;
        cards += `<div class="sec-card">
          <div class="row">
            ${b.id ? `<b class="grow">${esc(pretty(b.building))}</b> <code>${esc(b.building)}</code>` : `<input aria-label="Building type" type="text" data-dbld="${n}" list="dBuildTypes" value="${esc(b.building)}" placeholder="building_…" class="grow">`}
            <button type="button" class="small" data-dbldown="${n}">+ Owner</button>
            <button type="button" class="small danger-btn" data-dblddel="${n}" title="Remove building">×</button>
          </div>
          <table class="grid"><tbody>
            ${b.entries.map((e, k) => `<tr>
              <td>${esc(e.who)}${e.owner ? ` <span class="pill accent">new</span>` : ""}</td>
              <td class="n" style="width:90px"><input aria-label="Levels for ${esc(e.who)}" type="number" data-dblv="${n}:${k}" min="0" value="${e.levels}" style="width:74px"></td>
            </tr>`).join("")}
          </tbody></table>`;
        if (dOwnAddFor === n && dOwnNew) {
          const o = dOwnNew;
          const inState = o.kind === "financial_district" || o.kind === "manor_house";
          cards += `<div class="note-box">
            <div class="rt-row"><label for="dOwnKind">Owner kind</label><select id="dOwnKind" class="grow">${PEO_KINDS.map(([v, t]) => `<option value="${v}"${v === o.kind ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
            ${o.kind !== "self" ? `<div class="rt-row"><label for="dOwnC">Country</label><input type="text" id="dOwnC" list="dlCountries" value="${esc(o.country)}" class="grow"></div>` : ""}
            ${inState ? `<div class="rt-row"><label for="dOwnS">State</label><input type="text" id="dOwnS" list="dlStates" value="${esc(o.state)}" class="grow"></div>` : ""}
            ${o.kind === "company" ? `<div class="rt-row"><label for="dOwnCo">Company</label><input type="text" id="dOwnCo" list="dCompanies" value="${esc(o.type)}" class="grow"></div>` : ""}
            <div class="rt-row"><label for="dOwnLv">Levels</label><input type="number" id="dOwnLv" min="1" value="${o.levels}" style="width:74px">
              <button type="button" class="small primary" id="dOwnCommit">Add owner</button>
              <button type="button" class="small" id="dOwnCancel">Cancel</button>
            </div>
            <div class="err" id="dOwnErr"></div>
          </div>`;
        }
        cards += `</div>`;
      });
      box.innerHTML = cards || `<div class="sub">No buildings match that filter.</div>`;
      box.querySelectorAll("[data-dbld]").forEach((el) => {
        el.oninput = () => { blds[+el.dataset.dbld].building = el.value.trim(); setDraft(key, "buildings", dOwner, blds, true); renderSubtabs(key); renderDraftBar(key); };
      });
      box.querySelectorAll("[data-dblv]").forEach((el) => {
        el.oninput = () => {
          const [n, k] = el.dataset.dblv.split(":").map(Number);
          blds[n].entries[k].levels = +el.value;
          setDraft(key, "buildings", dOwner, blds, true);
          renderSubtabs(key); renderDraftBar(key);
        };
      });
      box.querySelectorAll("[data-dblddel]").forEach((b) => {
        b.onclick = () => { blds.splice(+b.dataset.dblddel, 1); setDraft(key, "buildings", dOwner, blds, true); renderSubtabs(key); renderDraftBar(key); renderBldCards(); };
      });
      box.querySelectorAll("[data-dbldown]").forEach((b) => {
        b.onclick = () => {
          const n = +b.dataset.dbldown;
          dOwnAddFor = dOwnAddFor === n ? null : n;
          const c = S.D.countries.find((x) => x.tag === dOwner) || { name: dOwner, tag: dOwner };
          dOwnNew = { kind: "financial_district", country: countryLabel(c), state: "", type: "", levels: 1 };
          renderBldCards();
        };
      });
      if (dOwnAddFor !== null && $("dOwnKind")) {
        $("dOwnKind").onchange = () => { dOwnNew.kind = $("dOwnKind").value; renderBldCards(); };
        if ($("dOwnC")) $("dOwnC").oninput = (e) => { dOwnNew.country = e.target.value; };
        if ($("dOwnS")) $("dOwnS").oninput = (e) => { dOwnNew.state = e.target.value; };
        if ($("dOwnCo")) $("dOwnCo").oninput = (e) => { dOwnNew.type = e.target.value; };
        if ($("dOwnLv")) $("dOwnLv").oninput = (e) => { dOwnNew.levels = +e.target.value; };
        if ($("dOwnCancel")) $("dOwnCancel").onclick = () => { dOwnAddFor = null; renderBldCards(); };
        if ($("dOwnCommit")) $("dOwnCommit").onclick = () => {
          const o = dOwnNew, b = blds[dOwnAddFor];
          const out = { kind: o.kind, levels: Math.max(1, Math.round(+o.levels || 0)) };
          if (o.kind !== "self") {
            const c = countryFromText(o.country);
            if (!c) { $("dOwnErr").textContent = "Pick a valid country."; return; }
            out.country = c.tag;
          } else out.country = dOwner;
          if (o.kind === "financial_district" || o.kind === "manor_house") {
            const targetSt = stateFromText(o.state);
            if (!targetSt || targetSt.sea) { $("dOwnErr").textContent = "Pick a valid land state."; return; }
            out.region = targetSt.key;
          }
          if (o.kind === "company") {
            if (!(peo.companies || []).includes(o.type)) { $("dOwnErr").textContent = "Pick a valid company."; return; }
            out.type = o.type;
          }
          b.entries.push({ who: peoOwnerWho(out), levels: out.levels, owner: out });
          dOwnAddFor = null;
          setDraft(key, "buildings", dOwner, blds, true);
          renderSubtabs(key); renderDraftBar(key); renderBldCards();
        };
      }
    };

    renderBldCards();
    body.querySelectorAll("[data-downer]").forEach((b) => { b.onclick = () => { dOwner = b.dataset.downer; dOwnAddFor = null; renderStateSheet(key); }; });
    if ($("dBldFilter")) $("dBldFilter").oninput = (e) => { dBldFilter = e.target.value; renderBldCards(); };
    if ($("dBldAdd")) $("dBldAdd").onclick = () => {
      const o = { kind: "country", country: dOwner, levels: 1 };
      blds.push({ id: null, building: "", entries: [{ who: peoOwnerWho(o), levels: 1, owner: o }] });
      setDraft(key, "buildings", dOwner, blds, true);
      renderSubtabs(key); renderDraftBar(key); renderBldCards();
    };
  } else if (dTab === "land") {
    if (!sv || sv.error) { body.innerHTML = `<div class="issue warning">${esc((sv && sv.error) || "Could not load state values.")}</div>`; return; }
    const d = getLandDraft(key, sv), o = sv.options;
    const opt = (list, cur, lbl) => list.slice().sort((a, b) => (lbl ? lbl(a) : a).localeCompare(lbl ? lbl(b) : b))
      .map((k) => `<option value="${esc(k)}"${k === cur ? " selected" : ""}>${esc(lbl ? lbl(k) : k)}</option>`).join("");
    body.innerHTML = `<div class="sec-card">
      <h3>Arable Land &amp; Crops</h3>
      <div class="res-field-row"><label for="dArable">Arable land</label><input type="number" id="dArable" min="0" value="${esc(d.arable_land)}" style="width:96px"></div>
      <div class="chips">${d.arable_resources.map((k, n) => `<span class="chip">${esc(bname(k))}<button type="button" data-dcropoff="${n}" aria-label="Remove ${esc(bname(k))}">×</button></span>`).join("") || `<span class="sub">None</span>`}</div>
      <div class="res-add-row"><select aria-label="Add crop" id="dCropAdd"><option value="">Add a crop…</option>${opt(o.arable.filter((k) => !d.arable_resources.includes(k)), "", bname)}</select></div>
    </div>
    <div class="sec-card" style="margin-top:10px">
      <h3>Capped &amp; Discoverable Resources</h3>
      <div class="res-group-label">Capped resources <span class="sub">(max building levels)</span></div>
      ${d.capped.map((c, n) => `<div class="res-row"><select aria-label="Capped resource" data-dcapk="${n}">${opt([...new Set([c.k, ...o.capped])], c.k, bname)}</select><input aria-label="Levels" type="number" min="0" data-dcapv="${n}" value="${esc(c.v)}" style="width:82px"><button type="button" class="small" data-dcapoff="${n}" title="Remove capped resource">×</button></div>`).join("") || `<div class="sub">No capped resources.</div>`}
      <div class="res-add-row"><select aria-label="Add capped resource" id="dCapAdd"><option value="">Add capped resource…</option>${opt(o.capped.filter((k) => !d.capped.some((c) => c.k === k)), "", bname)}</select></div>
      <div class="res-group-label" style="margin-top:10px">Discoverable resources <span class="sub">(discovered + undiscovered)</span></div>
      ${d.resources.map((r, n) => `<div class="res-row disc"><b>${esc(bname(r.type))}</b><label class="sub" style="display:inline-flex;align-items:center;gap:4px">Disc. <input aria-label="Discovered" type="number" min="0" data-dresd="${n}" value="${esc(r.discovered)}" style="width:72px"></label><label class="sub" style="display:inline-flex;align-items:center;gap:4px">Undisc. <input aria-label="Undiscovered" type="number" min="0" data-dresu="${n}" value="${esc(r.undiscovered)}" style="width:72px"></label><button type="button" class="small" data-dresoff="${n}" title="Remove discoverable resource">×</button></div>`).join("") || `<div class="sub">No discoverable resources.</div>`}
      <div class="res-add-row"><select aria-label="Add discoverable resource" id="dResAdd"><option value="">Add discoverable resource…</option>${opt(o.resource.filter((k) => !d.resources.some((r) => r.type === k)), "", bname)}</select></div>
      <div class="res-field-row" style="margin-top:8px"><label for="dSub">Subsistence</label><select id="dSub">${opt([...new Set([d.subsistence_building, ...o.subsistence].filter(Boolean))], d.subsistence_building, bname)}</select></div>
      <div class="res-field-row"><label for="dExit">Naval exit</label><select id="dExit"><option value="">none</option>${o.seas.slice().sort((a, b) => a.name.localeCompare(b.name)).map((x) => `<option value="${x.id}"${x.id === d.naval_exit_id ? " selected" : ""}>${esc(x.name)} (${x.id})</option>`).join("")}</select>
        <button type="button" class="small" id="dGoWater">Water &amp; Ports…</button>
      </div>
    </div>`;
    const touchLand = () => { setDraft(key, "land", "", d, true); renderSubtabs(key); renderDraftBar(key); };
    if ($("dArable")) $("dArable").oninput = (e) => { d.arable_land = e.target.value; touchLand(); };
    if ($("dSub")) $("dSub").onchange = (e) => { d.subsistence_building = e.target.value; touchLand(); };
    if ($("dExit")) $("dExit").onchange = (e) => { d.naval_exit_id = e.target.value ? +e.target.value : null; touchLand(); };
    if ($("dCropAdd")) $("dCropAdd").onchange = (e) => { if (!e.target.value) return; d.arable_resources.push(e.target.value); touchLand(); renderStateSheet(key); };
    if ($("dCapAdd")) $("dCapAdd").onchange = (e) => { if (!e.target.value) return; d.capped.push({ k: e.target.value, v: 10 }); touchLand(); renderStateSheet(key); };
    if ($("dResAdd")) $("dResAdd").onchange = (e) => { if (!e.target.value) return; d.resources.push({ type: e.target.value, discovered: 0, undiscovered: 10, other: [] }); touchLand(); renderStateSheet(key); };
    body.querySelectorAll("[data-dcropoff]").forEach((b) => { b.onclick = () => { d.arable_resources.splice(+b.dataset.dcropoff, 1); touchLand(); renderStateSheet(key); }; });
    body.querySelectorAll("[data-dcapoff]").forEach((b) => { b.onclick = () => { d.capped.splice(+b.dataset.dcapoff, 1); touchLand(); renderStateSheet(key); }; });
    body.querySelectorAll("[data-dresoff]").forEach((b) => { b.onclick = () => { d.resources.splice(+b.dataset.dresoff, 1); touchLand(); renderStateSheet(key); }; });
    body.querySelectorAll("[data-dcapk]").forEach((el) => { el.onchange = () => { d.capped[+el.dataset.dcapk].k = el.value; touchLand(); }; });
    body.querySelectorAll("[data-dcapv]").forEach((el) => { el.oninput = () => { d.capped[+el.dataset.dcapv].v = el.value; touchLand(); }; });
    body.querySelectorAll("[data-dresd]").forEach((el) => { el.oninput = () => { d.resources[+el.dataset.dresd].discovered = el.value; touchLand(); }; });
    body.querySelectorAll("[data-dresu]").forEach((el) => { el.oninput = () => { d.resources[+el.dataset.dresu].undiscovered = el.value; touchLand(); }; });
    if ($("dGoWater")) $("dGoWater").onclick = async () => { if (await setWorkspace("map")) setMapDomain("water"); };
  } else if (dTab === "traits") {
    if (!S.TRD) await loadTraits(true);
    const have = (S.TRD && S.TRD.by_state && S.TRD.by_state[key]) || [];
    const avail = ((S.TRD && S.TRD.traits) || []).filter((x) => !have.includes(x.key)).sort((a, b) => (a.name || a.key).localeCompare(b.name || b.key));
    body.innerHTML = `<div class="sec-card">
      <h3>State Traits (${have.length})</h3>
      ${have.length ? have.map((k) => {
        const x = traitByKey(k);
        return `<div class="rt-row"><div class="grow"><b>${esc(x && x.name ? x.name : pretty(k))}</b> <code>${esc(k)}</code><div class="sub">${x ? esc(traitEffects(x)) : "Not defined"}</div></div>
          <button type="button" class="small" data-dtroff="${esc(k)}">Remove</button>
          ${x ? `<button type="button" class="small" data-dtredit="${esc(k)}">Edit…</button>` : ""}
        </div>`;
      }).join("") : `<div class="sub">This state has no traits.</div>`}
      <div class="rt-row">
        <input aria-label="Add a trait" type="text" id="dTrAdd" list="dTraitsList" placeholder="Type a trait name…" class="grow">
        <button type="button" id="dTrAddBtn" class="primary">Add trait</button>
        <button type="button" id="dTrNew">Make a new trait…</button>
      </div>
      <datalist id="dTraitsList">${avail.map((x) => `<option value="${esc(traitLabel(x))}">`).join("")}</datalist>
    </div>`;
    body.querySelectorAll("[data-dtroff]").forEach((b) => {
      b.onclick = async () => {
        const ok = await editSend("op", { op: { op: "traits", state: key, remove: [b.dataset.dtroff] } });
        if (ok) { await loadTraits(); renderStateSheet(key); }
      };
    });
    body.querySelectorAll("[data-dtredit]").forEach((b) => { b.onclick = () => { S.trState = key; openTrait(traitByKey(b.dataset.dtredit)); }; });
    if ($("dTrNew")) $("dTrNew").onclick = () => { S.trState = key; openTrait(null); };
    if ($("dTrAddBtn")) $("dTrAddBtn").onclick = async () => {
      const x = traitFromText($("dTrAdd").value);
      if (!x) return;
      const ok = await editSend("op", { op: { op: "traits", state: key, add: [x.key] } });
      if (ok) { await loadTraits(); renderStateSheet(key); }
    };
  } else if (dTab === "claims") {
    if (!sv || sv.error || !sv.has_history) {
      body.innerHTML = `<div class="sub">Nobody owns this state at start, so it has no start-up history for homelands or claims.</div>`;
      return;
    }
    const d = getClaimsDraft(key, sv), o = sv.options;
    const cname = (t) => { const c = o.countries.find((x) => x.tag === t); return c ? `${c.name} (${t})` : t; };
    body.innerHTML = `<div class="sec-card">
      <h3>Homelands</h3>
      <div class="chips">${d.homelands.map((c, n) => `<span class="chip">${esc(pretty(c))}<button type="button" data-dhomeoff="${n}" aria-label="Remove ${esc(pretty(c))}">×</button></span>`).join("") || `<span class="sub">None</span>`}</div>
      <div class="rt-row"><input aria-label="Add culture homeland" type="text" id="dHomeAdd" list="dHomeCultures" placeholder="Add a culture…" class="grow"><button type="button" id="dHomeBtn">Add</button></div>
      <datalist id="dHomeCultures">${o.cultures.filter((c) => !d.homelands.includes(c)).sort().map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    </div>
    <div class="sec-card" style="margin-top:10px">
      <h3>Claims</h3>
      <div class="chips">${d.claims.map((c, n) => `<span class="chip">${esc(cname(c))}<button type="button" data-dclaimoff="${n}" aria-label="Remove ${esc(cname(c))}">×</button></span>`).join("") || `<span class="sub">None</span>`}</div>
      <div class="rt-row"><input aria-label="Add country claim" type="text" id="dClaimAdd" list="dClaimTags" placeholder="Add a country…" class="grow"><button type="button" id="dClaimBtn">Add</button></div>
      <datalist id="dClaimTags">${o.countries.filter((c) => !d.claims.includes(c.tag)).sort((a, b) => a.name.localeCompare(b.name)).map((c) => `<option value="${esc(c.name)} (${esc(c.tag)})">`).join("")}</datalist>
    </div>`;
    const touchClaims = () => { setDraft(key, "claims", "", d, true); renderSubtabs(key); renderDraftBar(key); };
    body.querySelectorAll("[data-dhomeoff]").forEach((b) => { b.onclick = () => { d.homelands.splice(+b.dataset.dhomeoff, 1); touchClaims(); renderStateSheet(key); }; });
    body.querySelectorAll("[data-dclaimoff]").forEach((b) => { b.onclick = () => { d.claims.splice(+b.dataset.dclaimoff, 1); touchClaims(); renderStateSheet(key); }; });
    if ($("dHomeBtn")) $("dHomeBtn").onclick = () => {
      const v = $("dHomeAdd").value.trim();
      if (!o.cultures.includes(v)) return;
      d.homelands.push(v); touchClaims(); renderStateSheet(key);
    };
    if ($("dClaimBtn")) $("dClaimBtn").onclick = () => {
      const v = $("dClaimAdd").value.trim(), m = v.match(/\(([A-Za-z0-9_]{2,6})\)$/), tag = (m ? m[1] : v).toUpperCase();
      if (!o.countries.some((c) => c.tag === tag)) return;
      d.claims.push(tag); touchClaims(); renderStateSheet(key);
    };
  }
}

export function renderDataWorkspace() {
  if (!S.D) return;
  renderToolbar();
  if (S.dataStateKey) {
    renderStateSheet(S.dataStateKey);
  } else {
    renderSubtabs(null);
    renderDraftBar(null);
    renderTableBody();
    if ($("dataMapTitle")) $("dataMapTitle").textContent = S.dataEntity === "countries" ? "World Countries" : "World States";
    drawDataMiniMap();
  }
}

function wireDataSplitter() {
  const sp = $("dataSplitter"), left = $("dataLeft"), hideBtn = $("dataHideMap");
  if (hideBtn && left) {
    hideBtn.onclick = () => {
      left.hidden = true;
      if (sp) sp.hidden = true;
      renderToolbar();
    };
  }
  if (!sp || !left) return;
  let dragging = false;
  sp.addEventListener("mousedown", (ev) => { ev.preventDefault(); dragging = true; document.body.classList.add("resizing"); });
  window.addEventListener("mousemove", (ev) => {
    if (!dragging) return;
    const pct = Math.max(18, Math.min(65, (ev.clientX / Math.max(1, window.innerWidth)) * 100));
    left.style.width = pct.toFixed(1) + "%";
    drawDataMiniMap();
  });
  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("resizing");
    const pct = Math.round((left.getBoundingClientRect().width / Math.max(1, window.innerWidth)) * 100);
    setUI({ data_split: pct });
  });
}

export function setup() {
  S.dataEntity = "states";
  S.dataStateKey = null;
  wireDataSplitter();
  onEvent("workspace:changed", (ws) => {
    if (ws === "data") {
      requestAnimationFrame(() => renderDataWorkspace());
    }
  });
  onEvent("edit:refresh", () => {
    dDataCache = {};
    if (S.workspace === "data" && !dCommitBusy) renderDataWorkspace();
  });
  window.addEventListener("resize", () => {
    if (S.workspace === "data") drawDataMiniMap();
  });
  onEvent("project:reset", () => {
    dDataCache = {};
    dFilter = "";
    dOwner = "";
    dTab = "overview";
    dOwnAddFor = null;
  });
  setDraftCommitHandler((stateKey) => commitAllDrafts(stateKey));
  onEvent("drafts:discard-all", () => { clearAllDrafts(); });
}
