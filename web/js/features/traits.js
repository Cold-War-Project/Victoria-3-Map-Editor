import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, pretty } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { askFirst, askText, closeWin, openWin } from "../app/dialog.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
export async function loadTraits(lists) {
  S.trLoading = true;
  const r = await fetch("/api/edit/traits" + (lists || !S.TRD || !S.TRD.modifier_types ? "?lists=1" : ""));
  const j = await r.json().catch(() => ({ error: "The editor didn't answer." }));
  S.trLoading = false;
  if (!r.ok) { S.editMsg = j.error; return; }
  S.TRD = S.TRD && !j.modifier_types ? Object.assign(S.TRD, j) : j;
  S.TRD.mt = Object.fromEntries((S.TRD.modifier_types || []).map((m) => [m.key, m]));
}
export const traitByKey = (k) => S.TRD && S.TRD.traits.find((x) => x.key === k);
export const iconUrl = (path) => "/api/trait_icon?path=" + encodeURIComponent(path || "");
export function modText(k, v) {
  const m = S.TRD && S.TRD.mt[k];
  const n = Number(v), name = m ? m.name : pretty(k);
  if (/_mult$|_impact$/.test(k) && !isNaN(n)) return `${n > 0 ? "+" : ""}${Math.round(n * 1000) / 10}% ${name}`;
  return `${!isNaN(n) && n > 0 ? "+" : ""}${v} ${name}`;
}
export function traitEffects(x) {
  const parts = Object.entries(x.modifiers).map(([k, v]) => modText(k, v));
  x.tech_modifiers.forEach((tm) => parts.push(`after ${tm.technologies.map(pretty).join(" + ")}: ` + Object.entries(tm.modifiers).map(([k, v]) => modText(k, v)).join(", ")));
  if (x.disabling_technologies.length) parts.push(`ends with ${x.disabling_technologies.map(pretty).join(", ")}`);
  if (x.required_techs_for_colonization.length) parts.push(`colonising needs ${x.required_techs_for_colonization.map(pretty).join(", ")}`);
  return parts.join("; ") || "no effects";
}
export const traitLabel = (x) => `${x.name || pretty(x.key)} (${x.key})`;
export function traitFromText(t) {
  t = (t || "").trim(); if (!t || !S.TRD) return null;
  const m = t.match(/\((state_trait_\w+|\w+)\)\s*$/);
  const key = m ? m[1] : t;
  return S.TRD.traits.find((x) => x.key === key) || S.TRD.traits.find((x) => (x.name || "").toLowerCase() === t.toLowerCase()) || null;
}
export function traitsHtml() {
  const st = S.trState ? S.D.states.find((s) => s.key === S.trState) : null;
  let h = `<div class="edbox">`;
  if (!S.TRD) return h + `<div class="sub">${S.trLoading ? "Reading the traits…" : ""}</div></div>`;
  if (st) {
    const have = S.TRD.by_state[st.key] || [];
    h += have.length ? have.map((k) => { const x = traitByKey(k);
      return `<div class="trait-row">${x ? `<img src="${iconUrl(x.icon)}" alt="">` : `<span class="trimg"></span>`}<div class="grow"><b>${esc(x && x.name ? x.name : pretty(k))}</b> <span class="key">${esc(k)}</span>
        <div class="sub">${x ? esc(traitEffects(x)) : `<span class="problem">Not defined in common/state_traits.</span>`}</div>
        <div class="row" style="margin-top:4px"><button data-troff="${esc(k)}">Remove</button>${x ? `<button data-trchange="${esc(k)}">Change the trait…</button>` : ""}</div></div></div>`; }).join("")
      : `<div class="sub">${esc(st.name)} has no traits.</div>`;
    h += `<div class="rt-row" style="margin-top:8px">Add <input aria-label="Add a trait" type="text" id="edTrAdd" list="edTraits" placeholder="type a trait's name…" style="flex:1"><button id="edTrAddBtn" class="main">Add</button></div>
      <datalist id="edTraits">${S.TRD.traits.filter((x) => !have.includes(x.key)).map((x) => `<option value="${esc(traitLabel(x))}">`).join("")}</datalist>
      <div class="sub" id="edTrPrev"></div>`;
  } else h += `<div class="hint">Select a land state first: <b>Double-Click</b> one of its provinces on the map.</div>`;
  h += `<div class="row" style="margin-top:8px"><button id="edTrNew">Make a new trait…</button><button id="edTrFind">Change any trait…</button></div>`;
  if (S.TRD.unknown.length) h += `<div class="issue error" style="margin-top:6px">Traits named by states but never defined: ${S.TRD.unknown.map((u) => esc(u.key)).join(", ")}</div>`;
  return h + `</div>`;
}
export function traitsWire(on) {
  const add = $("edTrAdd");
  if (add) add.oninput = () => { const x = traitFromText(add.value); $("edTrPrev").textContent = x ? traitEffects(x) + (x.states.length ? ` · already in ${x.states.length} state(s)` : "") : ""; };
  on("edTrAddBtn", () => {
    const x = traitFromText($("edTrAdd").value);
    if (!x) { S.editMsg = "Type or pick a trait from the list first."; return editPanel(); }
    editSend("op", { op: { op: "traits", state: S.trState, add: [x.key] } });
  });
  document.querySelectorAll("[data-troff]").forEach((b) => (b.onclick = () => editSend("op", { op: { op: "traits", state: S.trState, remove: [b.dataset.troff] } })));
  document.querySelectorAll("[data-trchange]").forEach((b) => (b.onclick = () => openTrait(traitByKey(b.dataset.trchange))));
  on("edTrNew", () => openTrait(null));
  on("edTrFind", async () => {
    const t = await askText({ title: "Which trait?", label: "Its name or key", placeholder: "e.g. Oder River, or state_trait_oder_river", ok: "Change the trait…" });
    if (t === null || !t.trim()) return;
    const x = traitFromText(t) || S.TRD.traits.find((y) => (y.name || "").toLowerCase().includes(t.trim().toLowerCase()));
    if (!x) { S.editMsg = `No trait called "${t}".`; return editPanel(); }
    openTrait(x);
  });
}
// the make / change window
export function openTrait(x) {
  if (!S.TRD || !S.TRD.modifier_types) return;
  const toRows = (obj) => {
    const entries = Object.entries(obj || {}).map(([k, v]) => [k, String(v)]);
    return entries.length ? entries : [["", ""]];
  };
  S.trEdit = x
    ? {
        ...JSON.parse(JSON.stringify(x)),
        modRows: toRows(x.modifiers),
        tech_modifiers: (x.tech_modifiers || []).map((tm) => ({
          technologies: [...(tm.technologies || [])],
          modRows: toRows(tm.modifiers),
        })),
      }
    : {
        key: "", name: "", icon: S.TRD.icons[0] || "",
        modRows: [["", ""]], tech_modifiers: [],
        disabling_technologies: [], required_techs_for_colonization: [], states: [], isNew: true,
      };
  $("trtitle").textContent = x ? `Change the trait: ${x.name || x.key}` : "Make a new state trait";
  $("trsub").innerHTML = x
    ? `Defined in <span class="key">${esc(x.file)}</span>${x.source === "game" ? " (the game's file: saving makes a copy in the mod)" : ""}. Used by ${x.states.length} state(s)${x.states.length ? ": " + x.states.slice(0, 8).map((k) => esc((S.D.states.find((s) => s.key === k) || {}).name || k)).join(", ") + (x.states.length > 8 ? " …" : "") : ""}.${x.other.length ? ` Other settings it has (${x.other.map(esc).join(", ")}) are kept.` : ""}`
    : `It goes in <span class="key">${esc(S.TRD.new_file)}</span>, its name in <span class="key">${esc(S.TRD.names_file)}</span>.`;
  $("trdelete").style.display = x ? "" : "none";
  $("trerr").textContent = "";
  trForm();
  openWin("trmodal");
}
export function trModRows(rows, group) {
  const list = Array.isArray(rows) ? rows : Object.entries(rows || {});
  return list.map(([rawK, v], i) => {
    const k = String(rawK || "").trim();
    const m = S.TRD.mt[k];
    return `<div class="modrow"><input aria-label="Effect" type="text" class="mk" list="trMods" data-g="${group}" data-i="${i}" data-f="k" value="${esc(k)}" placeholder="effect, e.g. state_infrastructure_add">
      <input aria-label="Amount" type="text" class="mv" data-g="${group}" data-i="${i}" data-f="v" value="${esc(v)}" placeholder="0.1"><button type="button" data-delmod="${group}:${i}" title="Remove this effect">✕</button></div>
      <div class="mdesc" data-desc="${group}:${i}">${m ? esc(m.name + " — " + m.desc) : k ? `<span class="problem">Not an effect the game knows for states.</span>` : ""}${k && v !== "" ? " → " + esc(modText(k, v)) : ""}</div>`;
  }).join("");
}
export function trForm() {
  const e = S.trEdit;
  const techList = `<datalist id="trTechs">${S.TRD.technologies.map((k) => `<option value="${esc(k)}">`).join("")}</datalist>`;
  let h = `<div class="rt-row">Name <input aria-label="Name" type="text" id="trName" value="${esc(e.name)}" placeholder="e.g. Berlin Lakes" style="flex:1"></div>`;
  h += `<div class="rt-row">Key <input aria-label="Key" type="text" id="trKey" value="${esc(e.key)}" placeholder="state_trait_berlin_lakes" style="flex:1;font-family:Consolas,monospace" ${e.isNew ? "" : "disabled"}></div>`;
  h += `<h3>Icon</h3><div class="icons">${S.TRD.icons.map((p) => `<img src="${iconUrl(p)}" data-icon="${esc(p)}" title="${esc(p.split("/").pop())}" class="${p === e.icon ? "on" : ""}">`).join("")}</div>`;
  h += `<h3>Effects</h3><div class="sub">Pick an effect from the list as you type. Numbers: effects ending in _mult or _impact are shares (0.1 = +10%); _add adds that amount (15 = +15). Use minus for a penalty.</div>${trModRows(e.modRows, "m")}<button type="button" id="trAddMod">+ Add an effect</button>`;
  h += `<h3>Stronger after a technology <span class="sub">(optional)</span></h3>` + e.tech_modifiers.map((tm, j) => `<div class="techbox">
      <div class="rt-row">Technologies <input aria-label="Technologies" type="text" list="trTechs" data-tech="${j}" value="${esc(tm.technologies.join(", "))}" placeholder="e.g. dynamite" style="flex:1"><button type="button" data-deltech="${j}">Remove</button></div>
      ${trModRows(tm.modRows, "t" + j)}<button type="button" data-addtm="${j}">+ Add an effect</button></div>`).join("") + `<button type="button" id="trAddTech">+ Add "after a technology" effects</button>`;
  h += `<h3>Technologies <span class="sub">(optional, separate with commas)</span></h3>
    <div class="rt-row">Trait ends when the owner has <input aria-label="Disabling technologies" type="text" id="trDis" list="trTechs" value="${esc(e.disabling_technologies.join(", "))}" placeholder="e.g. quinine" style="flex:1"></div>
    <div class="rt-row">Colonising needs <input aria-label="Required technologies" type="text" id="trCol" list="trTechs" value="${esc(e.required_techs_for_colonization.join(", "))}" placeholder="e.g. quinine" style="flex:1"></div>`;
  if (e.isNew && S.trState) {
    const st = S.D.states.find((s) => s.key === S.trState);
    if (st) h += `<div class="rt-row" style="margin-top:8px"><label><input type="checkbox" id="trAlso" checked> Also add it to ${esc(st.name)}</label></div>`;
  }
  h += `<datalist id="trMods">${S.TRD.modifier_types.map((m) => `<option value="${esc(m.key)}" label="${esc(m.name)}">`).join("")}</datalist>${techList}`;
  if (S.TRD.modifiers_date) h += `<div class="sub" style="margin-top:8px">The list of effects comes from the game's <span class="key">docs\\modifiers.log</span> (${esc(S.TRD.modifiers_date)}). After a game update, run <span class="key">script_docs</span> in the game's console to refresh it.</div>`;
  else h += `<div class="issue warning">No docs\\modifiers.log found, so effects use fallback definitions. Run <span class="key">script_docs</span> in the game's console once for the full list.</div>`;
  $("trbody").innerHTML = h;
  trWire();
}
export function trRead() {
  const e = S.trEdit;
  e.name = $("trName").value; if (e.isNew) e.key = $("trKey").value.trim();
  const readGroup = (g) => {
    const rows = [];
    document.querySelectorAll(`#trbody input[data-g="${g}"][data-f="k"]`).forEach((el) => {
      const valEl = document.querySelector(`#trbody input[data-g="${g}"][data-i="${el.dataset.i}"][data-f="v"]`);
      rows.push([el.value.trim(), valEl ? valEl.value.trim() : ""]);
    });
    return rows;
  };
  e.modRows = readGroup("m");
  e.tech_modifiers.forEach((tm, j) => { tm.modRows = readGroup("t" + j); });
  document.querySelectorAll("#trbody input[data-tech]").forEach((el) => (e.tech_modifiers[+el.dataset.tech].technologies = el.value.split(",").map((s) => s.trim()).filter(Boolean)));
  e.disabling_technologies = $("trDis").value.split(",").map((s) => s.trim()).filter(Boolean);
  e.required_techs_for_colonization = $("trCol").value.split(",").map((s) => s.trim()).filter(Boolean);
}
export function trWire() {
  const nm = $("trName"), ky = $("trKey");
  if (S.trEdit.isNew) {
    nm.oninput = () => { if (!ky.dataset.touched) ky.value = "state_trait_" + nm.value.normalize("NFD").replace(/[^\w\s]/g, "").trim().toLowerCase().replace(/\s+/g, "_"); };
    ky.oninput = () => (ky.dataset.touched = "1");
  }
  document.querySelectorAll("#trbody [data-icon]").forEach((im) => (im.onclick = () => { S.trEdit.icon = im.dataset.icon; document.querySelectorAll("#trbody [data-icon]").forEach((x) => x.classList.toggle("on", x === im)); }));
  const redo = (fn) => () => { trRead(); fn(); trForm(); };
  $("trAddMod").onclick = redo(() => { S.trEdit.modRows.push(["", ""]); });
  $("trAddTech").onclick = redo(() => S.trEdit.tech_modifiers.push({ technologies: [], modRows: [["", ""]] }));
  document.querySelectorAll("#trbody [data-addtm]").forEach((b) => (b.onclick = redo(() => { S.trEdit.tech_modifiers[+b.dataset.addtm].modRows.push(["", ""]); })));
  document.querySelectorAll("#trbody [data-deltech]").forEach((b) => (b.onclick = redo(() => S.trEdit.tech_modifiers.splice(+b.dataset.deltech, 1))));
  document.querySelectorAll("#trbody [data-delmod]").forEach((b) => (b.onclick = redo(() => {
    const [g, i] = b.dataset.delmod.split(":");
    const rows = g === "m" ? S.trEdit.modRows : S.trEdit.tech_modifiers[+g.slice(1)].modRows;
    rows.splice(+i, 1);
  })));
  // live description of an effect as it's typed
  document.querySelectorAll("#trbody input[data-g]").forEach((el) => (el.oninput = () => {
    const g = el.dataset.g, i = el.dataset.i;
    const k = document.querySelector(`#trbody input[data-g="${g}"][data-i="${i}"][data-f="k"]`).value.trim();
    const v = document.querySelector(`#trbody input[data-g="${g}"][data-i="${i}"][data-f="v"]`).value.trim();
    const m = S.TRD.mt[k];
    document.querySelector(`#trbody [data-desc="${g}:${i}"]`).innerHTML = (m ? esc(m.name + " — " + m.desc) : k ? `<span class="problem">Not an effect the game knows for states.</span>` : "") + (k && v !== "" ? " → " + esc(modText(k, v)) : "");
  }));
}
export function trClean(rows) {
  const list = Array.isArray(rows) ? rows : Object.entries(rows || {});
  const out = {};
  const dups = [];
  for (const [rawK, rawV] of list) {
    const k = String(rawK || "").trim();
    const v = String(rawV || "").trim();
    if (!k && !v) continue;
    if (k in out) dups.push(k);
    out[k] = v;
  }
  return { map: out, dups };
}

// the Traits section: the selected state's traits (the traits are read once)
function traitsBoxHtml(ctx) {
  const st = ctx.guessKey && S.D.states.find((s) => s.key === ctx.guessKey);
  S.trState = st && !st.sea ? st.key : null;
  if (!S.TRD && !S.trLoading) loadTraits(true).then(() => { refreshBox("traits"); });
  return traitsHtml();
}
// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "traits", tab: "state", order: 30, title: "Traits", help: "The state's special features, like a river or good soils.", guide: "g-statepage",
    html: traitsBoxHtml, wire: traitsWire });
  onEvent("edit:after", () => { if (S.TRD) loadTraits().then(() => { refreshBox("traits"); }); });
  // ---------- state traits ----------
  S.TRD = null; S.trLoading = false; S.trState = null; S.trEdit = null;
  $("trclose").onclick = () => closeWin("trmodal");
  $("trapply").onclick = async () => {
    trRead();
    const e = S.trEdit;
    const main = trClean(e.modRows);
    if (main.dups.length) { $("trerr").textContent = `Duplicate effect listed twice: ${main.dups.join(", ")}. Remove or merge the duplicate row.`; return; }
    const techMods = [];
    for (const tm of e.tech_modifiers) {
      const cleaned = trClean(tm.modRows);
      if (cleaned.dups.length) { $("trerr").textContent = `Duplicate tech effect: ${cleaned.dups.join(", ")}.`; return; }
      techMods.push({ technologies: tm.technologies, modifiers: cleaned.map });
    }
    const op = { op: "trait", new: !!e.isNew, key: e.key, name: e.name.trim(), icon: e.icon, modifiers: main.map,
      tech_modifiers: techMods,
      disabling_technologies: e.disabling_technologies, required_techs_for_colonization: e.required_techs_for_colonization };
    if (e.isNew && $("trAlso") && $("trAlso").checked) op.states = [S.trState];
    // through editSend like every other edit, so routes, lenses and the comparison are worked out again too
    const j = await editSend("op", { op }, { onError: (msg) => { $("trerr").textContent = msg; } });
    if (j) closeWin("trmodal");
  };
  $("trdelete").onclick = async () => {
    const e = S.trEdit;
    if (!(await askFirst({ title: `Remove the trait ${e.name || e.key}?`, text: `The trait is taken out of the mod, and off the ${e.states.length} state(s) that have it.`, undo: "can", ok: "Remove the trait", danger: true }))) return;
    closeWin("trmodal");
    await editSend("op", { op: { op: "delete_trait", key: e.key } });
  };
}
