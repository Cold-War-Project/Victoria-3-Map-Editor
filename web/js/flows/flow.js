import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { onKeyDown } from "../core/tools.js";
import { dialogOpen } from "../app/dialog.js";
import { pickerHtml } from "../edit/picker.js";
import { cancelPick } from "../edit/picks.js";
import { editSend } from "../edit/send.js";
import { waterSel } from "../features/water.js";
import { editMask } from "../edit/edit.js";
import { pIndex } from "../core/mapdata.js";
import { editPanel, setTab } from "../edit/panel.js";
// ---------- question flows ----------
// A flow is a short series of pages, one question each, that ends on "Check your change" and then sends the
// same edit the matching box sends (the box and the flow build it with the same builder, features/border-ops.js).
//   registerFlow({ id, group, start, offer(ctx), pages, check(a, ctx), send(a, ctx), confirm?(a, j, ctx), after?(a, j, ctx) })
// id       a name for the flow, used only here
// group    "borders" | "state" | "water" | "towns": which part of the editor it belongs to
// start    "land": offered as a choice on the first question when land provinces are selected;
//          "none": offered on the first question when nothing is selected
// offer    offer(ctx) returns null (not offered now) or { label, hint? } (its radio or link on the first question).
//          ctx is what edit/panel.js works out once per drawing (selStates, landCount, waterIds ...)
// pages    [{ id, question, hint?, details?: { title, text, guide? }, fields: [Field], skip?(a, ctx) }]
//          question is a string or (ctx, a) => string
// Field    { kind: "radios", name, label, default?, options: [{ value, label, hint?, reveal?: [Field] }] or (ctx) => [...] }
//          { kind: "state" | "country", name, label }          (the picker field, with Pick on map)
//          { kind: "text", name, label, hint?, autoFrom?: { field, fn }, mono? }
//          { kind: "number", name, label, min?, max? }
//          { kind: "custom", name, html(a, ctx), read(root) }  (read returns the answer from the page)
//          every field may have validate(value, a, ctx) -> an error message or null
// check    the rows of "Check your change": [{ label, value, page }] (page: the page its Change link opens)
// send     the edit to send, as the box would send it
// confirm  the confirmation panel's heading, worded before the edit is sent (confirm(a, null, ctx)); after: runs once the edit went through (e.g. empties the selection)
// To remove a flow, take out its registerFlow call.
const FLOWS = [];

export function registerFlow(flow) {
  if (FLOWS.some((f) => f.id === flow.id)) throw new Error(`The flow "${flow.id}" is registered twice.`);
  FLOWS.push(flow);
}
export const flowById = (id) => FLOWS.find((f) => f.id === id) || null;

// ---------- the first question ----------
const waterSelIds = () => [...waterSel];
const fieldId = (name) => "ff-" + name;
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

export function setEditMode(mode) {
  S.editMode = mode === "tools" ? "tools" : "questions";
  try { localStorage.setItem("editMode", S.editMode); } catch (e) {}
  editPanel();
}

function ownersOf(ids) {
  const own = new Map();
  for (const i of ids) { const o = S.D.powner[i]; if (o >= 0) own.set(S.D.countries[o].name, 1); }
  return [...own.keys()];
}
function captionHtml(ctx) {
  const n = ctx.landCount;
  if (!n) return "";
  const where = ctx.selStates.length === 1 ? `in ${S.D.states[ctx.selStates[0]].name}` : `in ${ctx.selStates.length} states`;
  const owners = ownersOf([...S.editSel]);
  return `<span class="caption">${plural(n, "province")} ${esc(where)}${owners.length ? ` (${esc(owners.slice(0, 3).join(", "))}${owners.length > 3 ? " and more" : ""})` : ""}</span>`;
}

function radiosHtml(name, options, checked) {
  return `<div class="radios" id="${fieldId(name)}">${options.map((o, i) => {
    const id = `${fieldId(name)}-${i}`;
    return `<div class="radio"><input type="radio" id="${id}" name="${fieldId(name)}" value="${esc(o.value)}"${checked === o.value ? " checked" : ""}><label for="${id}">${esc(o.label)}${o.hint ? ` <span class="hint">${esc(o.hint)}</span>` : ""}</label></div>`;
  }).join("")}</div>`;
}
const allToolsLink = () => `<p class="alltools"><button type="button" class="link" id="edAllTools">All tools</button></p>`;

export function firstQuestionHtml(ctx) {
  const notice = S.flowNotice ? `<div class="notice" role="status">${esc(S.flowNotice)}</div>` : "";
  S.flowNotice = "";
  const land = ctx.landCount, water = ctx.waterIds.length;
  if (land && water) {
    return `${notice}<h1 class="q-heading" tabindex="-1" id="flowH">You've chosen land and water. Choose only one to continue.</h1>
      <p><button type="button" class="link" id="fqKeepLand">Keep only the land</button></p>
      <p><button type="button" class="link" id="fqKeepWater">Keep only the water</button></p>${allToolsLink()}`;
  }
  if (!land && !water) {
    const jobs = FLOWS.filter((f) => f.start === "none").map((f) => ({ f, o: f.offer(ctx) })).filter((x) => x.o);
    return `${notice}<h1 class="q-heading" tabindex="-1" id="flowH">Click the map to start</h1>
      <p class="hint">Double-Click selects a whole state. Shift+Click adds or removes provinces. Box (M) and Lasso (L) select an area.</p>
      ${jobs.length ? `<h2 class="q-sub">Or start from a job that needs no selection:</h2><ul class="joblist">${jobs.map((x) => `<li><button type="button" class="link" data-startflow="${x.f.id}">${esc(x.o.label)}</button></li>`).join("")}</ul>` : ""}${allToolsLink()}`;
  }
  if (!land) {
    const ids = ctx.waterIds.map((id) => pIndex(id));
    const lakes = ids.filter((i) => i >= 0 && S.D.ptype[i] !== 1).length, seas = ids.length - lakes;
    const what = water === 1 ? (lakes ? "this lake" : "this sea") : seas && lakes ? `these ${water} water provinces` : lakes ? `these ${water} lakes` : `these ${water} seas`;
    return `${notice}<h1 class="q-heading" tabindex="-1" id="flowH">What do you want to do with ${what}?</h1>
      <form id="fqForm">${radiosHtml("fq", [{ value: "sea-tools", label: "Open the Sea tools" }], "")}
      <p><button type="submit" class="main" id="fqGo">Continue</button></p></form>${allToolsLink()}`;
  }
  // land
  const these = land === 1 ? "this province" : `these ${land} provinces`;
  const offered = FLOWS.filter((f) => f.start === "land").map((f) => ({ f, o: f.offer(ctx) })).filter((x) => x.o);
  const opts = offered.map((x) => ({ value: x.f.id, label: x.o.label, hint: x.o.hint }));
  opts.push({ value: "shape", label: "Change their shape or terrain" });
  if (ctx.selStates.length === 1) {
    const s = S.D.states[ctx.selStates[0]];
    opts.push({ value: "state", label: "Edit the state they're in", hint: `${s.name}: name, resources, pops, buildings, towns, roads` });
  }
  let statesLine = "";
  if (ctx.selStates.length > 1) {
    const list = ctx.selStates.slice().sort((a, b) => S.D.states[a].name.localeCompare(S.D.states[b].name));
    statesLine = `<p class="hint">These provinces are in ${list.length} states: ${list.map((s) => `<button type="button" class="link" data-choosestate="${s}">${esc(S.D.states[s].name)}</button>`).join(", ")}</p>`;
  }
  const err = S.fqError ? `<p class="field-error" id="fqErr">Error: ${esc(S.fqError)}</p>` : "";
  const html = `${notice}${captionHtml(ctx)}<h1 class="q-heading" tabindex="-1" id="flowH">What do you want to do with ${these}?</h1>${statesLine}
    <form id="fqForm"><div class="field${err ? " has-error" : ""}">${err}${radiosHtml("fq", opts, "")}</div>
    <p><button type="submit" class="main" id="fqGo">Continue</button></p></form>${allToolsLink()}`;
  S.fqError = "";
  return html;
}

function startFromFirst(value, ctx) {
  if (value === "shape") { setEditMode("tools"); setTab("provinces"); return; }
  if (value === "state") { setEditMode("tools"); setTab("state"); return; }
  if (value === "sea-tools") { setEditMode("tools"); setTab("sea"); return; }
  openFlow(value);
}

export function wireFirstQuestion(on, ctx) {
  const form = $("fqForm");
  if (form) form.onsubmit = (ev) => {
    ev.preventDefault();
    const r = form.querySelector("input[name=ff-fq]:checked");
    if (!r) { S.fqError = "Choose what you want to do"; editPanel(); return; }
    startFromFirst(r.value, ctx);
  };
  on("fqKeepLand", () => { waterSel.clear(); editMask(); editPanel(); });
  on("fqKeepWater", () => { S.editSel.clear(); editMask(); editPanel(); });
  on("edAllTools", () => setEditMode("tools"));
  document.querySelectorAll("[data-startflow]").forEach((b) => (b.onclick = () => openFlow(b.dataset.startflow)));
  document.querySelectorAll("#edScroll [data-choosestate]").forEach((b) => (b.onclick = () => {
    const st = +b.dataset.choosestate;
    S.editSel.clear();
    S.D.pstate.forEach((s, k) => { if (s === st && S.D.ptype[k] === 0) S.editSel.add(k); });
    editMask(); editPanel();
  }));
}

// ---------- an open flow ----------
const selSig = () => [...S.editSel].sort((a, b) => a - b).join(",") + "|" + waterSelIds().sort().join(",");

export function openFlow(id) {
  const flow = flowById(id);
  if (!flow) return;
  S.flow = { id, page: flow.pages[0].id, answers: {}, errors: [], error: null, returnToCheck: false, sel: selSig(), sending: false };
  firstPageSkip(flow);
  editPanel();
  focusHeading();
}
export function closeFlow(notice = "") {
  cancelPick();
  S.flow = null;
  S.flowNotice = notice;
  editPanel();
  focusHeading();
}
function firstPageSkip(flow) {
  const ctx = S.flowCtx;
  const pages = flow.pages;
  let k = 0;
  while (k < pages.length && pages[k].skip && pages[k].skip(S.flow.answers, ctx || {})) k++;
  S.flow.page = k < pages.length ? pages[k].id : "check";
}
function focusHeading() {
  setTimeout(() => { const h = $("flowH"); if (h) h.focus(); }, 0);
}

// the answers typed on the page now showing go into S.flow.answers (before any redraw or page change)
export function flowSave() {
  const f = S.flow, root = $("flowPage");
  if (!f || !root || f.page === "check" || f.page === "done") return;
  const flow = flowById(f.id), page = flow && flow.pages.find((p) => p.id === f.page);
  if (!page || root.dataset.page !== page.id) return;
  const readField = (fd) => {
    if (fd.kind === "radios") {
      const r = root.querySelector(`input[name=${fieldId(fd.name)}]:checked`);
      f.answers[fd.name] = r ? r.value : "";
      for (const o of typeof fd.options === "function" ? fd.options(S.flowCtx || {}) : fd.options) for (const x of o.reveal || []) readField(x);
    } else if (fd.kind === "custom") f.answers[fd.name] = fd.read(root);
    else { const el = $(fieldId(fd.name)); if (el) f.answers[fd.name] = el.value; }
  };
  for (const fd of page.fields) readField(fd);
  for (const fd of page.fields) if (fd.kind === "text" && fd.autoFrom) { const el = $(fieldId(fd.name)); if (el) f.answers["_touched_" + fd.name] = el.dataset.touched ? "1" : ""; }
}

function visibleFields(page) {
  const out = [];
  const add = (fd) => { out.push(fd); if (fd.kind === "radios") for (const o of typeof fd.options === "function" ? fd.options(S.flowCtx || {}) : fd.options) for (const x of o.reveal || []) add(x); };
  page.fields.forEach(add);
  return out;
}

function pageIndex(flow, id) { return flow.pages.findIndex((p) => p.id === id); }
function nextPageId(flow, from, ctx) {
  for (let k = pageIndex(flow, from) + 1; k < flow.pages.length; k++) if (!(flow.pages[k].skip && flow.pages[k].skip(S.flow.answers, ctx))) return flow.pages[k].id;
  return "check";
}
function prevPageId(flow, from, ctx) {
  const start = from === "check" ? flow.pages.length : pageIndex(flow, from);
  for (let k = start - 1; k >= 0; k--) if (!(flow.pages[k].skip && flow.pages[k].skip(S.flow.answers, ctx))) return flow.pages[k].id;
  return null;
}

function goPage(id) {
  flowSave();
  cancelPick();
  S.flow.page = id; S.flow.errors = []; S.flow.error = null;
  editPanel();
  focusHeading();
}

function validatePage(flow, page, ctx) {
  const errors = [];
  for (const fd of visibleFields(page)) {
    if (!fd.validate) continue;
    const msg = fd.validate(S.flow.answers[fd.name], S.flow.answers, ctx);
    if (msg) errors.push({ field: fd.name, message: msg });
  }
  return errors;
}

function errorSummaryHtml(errors) {
  if (!errors.length) return "";
  return `<div class="error-summary" role="alert" tabindex="-1" id="flowErr"><h2>There is a problem</h2><ul>${errors.map((e) => `<li>${e.field ? `<a href="#${fieldId(e.field)}" data-focus="${fieldId(e.field)}">${esc(e.message)}</a>` : esc(e.message)}</li>`).join("")}</ul></div>`;
}

function fieldHtml(fd, a, ctx, errors) {
  const err = errors.find((e) => e.field === fd.name);
  const errP = err ? `<p class="field-error" id="${fieldId(fd.name)}-err">Error: ${esc(err.message)}</p>` : "";
  const wrap = (inner) => `<div class="field${err ? " has-error" : ""}">${inner}</div>`;
  const val = a[fd.name] ?? fd.default ?? "";
  if (fd.kind === "radios") {
    const options = typeof fd.options === "function" ? fd.options(ctx) : fd.options;
    const opts = options.map((o, i) => {
      const id = `${fieldId(fd.name)}-${i}`, on = val === o.value;
      const reveal = o.reveal ? `<div class="reveal" id="${id}-reveal"${on ? "" : " hidden"}>${o.reveal.map((x) => fieldHtml(x, a, ctx, errors)).join("")}</div>` : "";
      return `<div class="radio"><input type="radio" id="${id}" name="${fieldId(fd.name)}" value="${esc(o.value)}"${on ? " checked" : ""}${o.reveal ? ` aria-controls="${id}-reveal"` : ""}><label for="${id}">${esc(o.label)}${o.hint ? ` <span class="hint">${esc(o.hint)}</span>` : ""}</label></div>${reveal}`;
    }).join("");
    return wrap(`<fieldset class="fieldset"><legend>${esc(fd.label)}</legend>${errP}<div class="radios" id="${fieldId(fd.name)}">${opts}</div></fieldset>`);
  }
  if (fd.kind === "state" || fd.kind === "country") {
    return wrap(`${errP}${pickerHtml({ id: fieldId(fd.name), kind: fd.kind, label: fd.label, value: val, what: fd.what })}`);
  }
  if (fd.kind === "custom") return wrap(fd.html(a, ctx));
  const mono = fd.mono ? ` style="font-family:Consolas,monospace"` : "";
  const num = fd.kind === "number" ? ` type="number"${fd.min !== undefined ? ` min="${fd.min}"` : ""}${fd.max !== undefined ? ` max="${fd.max}"` : ""}` : ` type="text"`;
  return wrap(`<label for="${fieldId(fd.name)}">${esc(fd.label)}</label>${fd.hint ? `<div class="hint">${esc(fd.hint)}</div>` : ""}${errP}<input${num} id="${fieldId(fd.name)}" class="plain" value="${esc(val)}" autocomplete="off"${mono}>`);
}

function detailsHtml(d) {
  if (!d) return "";
  return `<details class="details"><summary>${esc(d.title)}</summary><div class="detailstext">${esc(d.text)}${d.guide ? ` <a href="#${d.guide}" data-guide="${d.guide}">More in the guide</a>` : ""}</div></details>`;
}

function pageHtml(flow, page, ctx) {
  const a = S.flow.answers, errors = S.flow.errors;
  const q = typeof page.question === "function" ? page.question(ctx, a) : page.question;
  return `<div class="flow" id="flowPage" data-page="${esc(page.id)}">
    <a href="#" class="back-link" id="flowBack">Back</a>
    ${errorSummaryHtml(errors)}${captionHtml(ctx)}
    <h1 class="q-heading" tabindex="-1" id="flowH">${esc(q)}</h1>
    ${page.hint ? `<p class="hint">${esc(page.hint)}</p>` : ""}
    ${page.fields.map((fd) => fieldHtml(fd, a, ctx, errors)).join("")}
    ${detailsHtml(page.details)}
    <p><button type="button" class="main" id="flowNext">Continue</button></p>${allToolsLink()}</div>`;
}

function checkHtml(flow, ctx) {
  const rows = flow.check(S.flow.answers, ctx);
  const err = S.flow.error ? `<div class="error-summary" role="alert" tabindex="-1" id="flowErr"><h2>There is a problem</h2><ul><li>${esc(S.flow.error.message)}</li></ul></div>` : "";
  return `<div class="flow" id="flowPage" data-page="check">
    <a href="#" class="back-link" id="flowBack">Back</a>${err}${captionHtml(ctx)}
    <h1 class="q-heading" tabindex="-1" id="flowH">Check your change</h1>
    <dl class="summary-list">${rows.map((r) => `<div class="row"><dt>${esc(r.label)}</dt><dd>${esc(r.value)}</dd><dd class="act">${r.page ? `<button type="button" class="link" data-change="${esc(r.page)}">Change<span class="vh"> ${esc(r.label.toLowerCase())}</span></button>` : ""}</dd></div>`).join("")}</dl>
    <p>This goes on your list of changes. Nothing is written to your mod until you save.</p>
    <p><button type="button" class="main" id="flowAdd">Add to my changes</button></p>${allToolsLink()}</div>`;
}

function doneHtml() {
  const d = S.flow.done;
  return `<div class="flow" id="flowPage" data-page="done">
    <div class="confirmation" role="status"><h1 class="q-heading" tabindex="-1" id="flowH">${esc(d.heading)}</h1></div>
    <p><button type="button" class="link" id="flowUndo">Undo this</button></p>
    ${S.editSel.size ? `<p><button type="button" class="link" id="flowAgain">Do something else with these provinces</button></p>` : ""}
    <p><button type="button" class="link" id="flowSave">Review changes</button></p>${allToolsLink()}</div>`;
}

// what the middle of the Edit panel shows while a flow is open (edit/panel.js calls this)
export function flowHtml(ctx) {
  const f = S.flow, flow = flowById(f.id);
  S.flowCtx = ctx;
  if (f.page === "done") return doneHtml();
  if (f.page === "check") return checkHtml(flow, ctx);
  const page = flow.pages.find((p) => p.id === f.page);
  return pageHtml(flow, page, ctx);
}

export function wireFlow(on, ctx) {
  const f = S.flow, flow = flowById(f.id);
  on("edAllTools", () => { if (f.page !== "done") flowSave(); setEditMode("tools"); });
  if (f.page === "done") {
    on("flowUndo", async () => { const j = await editSend("undo", {}, { onSuccess: () => {} }); if (j) closeFlow(); });
    on("flowAgain", () => closeFlow());
    on("flowSave", () => { S.editView = "review"; import("../edit/send.js").then((m) => m.reviewPanel()); });
    return;
  }
  const back = $("flowBack");
  back.onclick = (ev) => {
    ev.preventDefault();
    flowSave();
    if (f.returnToCheck && f.page !== "check") { f.returnToCheck = false; goPage("check"); return; }
    const prev = f.page === "check" ? prevPageId(flow, "check", ctx) : prevPageId(flow, f.page, ctx);
    if (prev === null) closeFlow(); else { f.returnToCheck = false; goPage(prev); }
  };
  document.querySelectorAll("[data-focus]").forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); const el = $(a.dataset.focus); if (el) el.focus(); }));
  if (f.page === "check") {
    document.querySelectorAll("[data-change]").forEach((b) => (b.onclick = () => { f.returnToCheck = true; goPage(b.dataset.change); }));
    on("flowAdd", () => sendFlow(flow, ctx));
  } else {
    const page = flow.pages.find((p) => p.id === f.page);
    const next = () => {
      flowSave();
      const errors = validatePage(flow, page, ctx);
      if (errors.length) { f.errors = errors; f.error = errors[0]; editPanel(); setTimeout(() => { const e = $("flowErr"); if (e) e.focus(); }, 0); return; }
      goPage(f.returnToCheck ? "check" : nextPageId(flow, page.id, ctx));
    };
    on("flowNext", next);
    $("flowPage").onkeydown = (ev) => {
      if (ev.key !== "Enter" || ev.target.closest("button, a, summary, textarea")) return;
      ev.preventDefault();
      next();
    };
    // a radio with a reveal shows its fields only while it is chosen
    $("flowPage").addEventListener("change", (ev) => {
      if (ev.target.type !== "radio") return;
      document.querySelectorAll(`input[name="${ev.target.name}"]`).forEach((r) => { const rv = $(r.id + "-reveal"); if (rv) rv.hidden = !r.checked; });
    });
    // a text field that fills itself from another one stops once it has been typed in
    for (const fd of page.fields) {
      if (fd.kind !== "text" || !fd.autoFrom) continue;
      const el = $(fieldId(fd.name)), src = $(fieldId(fd.autoFrom.field));
      if (f.answers["_touched_" + fd.name]) el.dataset.touched = "1";
      if (src) src.oninput = () => { if (!el.dataset.touched) el.value = fd.autoFrom.fn(src.value); };
      el.oninput = () => { el.dataset.touched = "1"; };
    }
  }
}

async function sendFlow(flow, ctx) {
  const f = S.flow;
  if (f.sending) return;  // a second press while the first is still being sent
  f.sending = true;
  f.error = null;
  const a = f.answers;
  let j = null;
  try {
    const op = flow.send(a, ctx);
    const heading = flow.confirm ? flow.confirm(a, null, ctx) : "Done";  // worded before the edit, while what it names still exists
    j = await editSend("op", { op }, {
      onError: (msg) => { f.error = { field: null, message: msg }; },
      onSuccess: (j) => {
        if (flow.after) flow.after(a, j, ctx);
        f.done = { heading, rev: S.editRev };
        f.page = "done";
      },
    });
  } catch (e) {
    f.error = { field: null, message: "That couldn't be sent: " + (e && e.message ? e.message : e) };
  } finally {
    f.sending = false;
  }
  if (!S.flow || S.flow !== f) return;
  f.sel = selSig();
  editPanel();
  focusHeading();
  if (!j) setTimeout(() => { const e = $("flowErr"); if (e) e.focus(); }, 0);
}

// called by edit/panel.js on every drawing while a flow is open: does the flow still make sense for the
// selection? Returns true if the flow stays open.
export function flowStillFits(ctx) {
  const f = S.flow;
  if (!f) return false;
  if (f.sending) return true;
  if (f.page === "done" && f.done && f.done.rev !== S.editRev) { S.flow = null; return false; }  // the edit was undone or changed since
  const changed = selSig() !== f.sel;
  if (!changed) return true;
  if (f.page === "done") { S.flow = null; return false; }
  const flow = flowById(f.id);
  if (flow && flow.offer(ctx)) { f.sel = selSig(); return true; }
  S.flow = null; S.flowNotice = "The selection changed, so we started again.";
  cancelPick();
  return false;
}

// the numbers 1 to 9 on the first question choose the Nth answer and continue (experts' shortcut)
function numberKey(ev) {
  if (S.workspace !== "map" || !S.editOn || S.editView !== "edit" || S.editMode !== "questions" || S.flow || dialogOpen()) return;
  if (ev.ctrlKey || ev.metaKey || ev.altKey || !/^[3-9]$/.test(ev.key)) return;
  if (ev.target.closest && ev.target.closest("input, textarea, select, [contenteditable]")) return;
  const radios = [...document.querySelectorAll("#fqForm input[name=ff-fq]")];
  const r = radios[+ev.key - 1];
  if (!r) return;
  ev.preventDefault();
  r.checked = true;
  $("fqForm").requestSubmit();
}

export function setup() {
  S.flow = null; S.flowNotice = ""; S.fqError = ""; S.flowCtx = null;
  let m = null;
  try { m = localStorage.getItem("editMode"); } catch (e) {}
  S.editMode = m === "questions" ? "questions" : "tools";
  onKeyDown(numberKey);
}

