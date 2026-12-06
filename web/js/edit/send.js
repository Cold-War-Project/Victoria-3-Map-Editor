import { S } from "../core/store.js";
import { emit } from "../core/bus.js";
import { $, JSON_POST, esc } from "../core/dom.js";
import { loadProvinceMap, status } from "../map/load.js";
import { render } from "../map/draw.js";
import { issueHtml } from "../view/lenses.js";
import { editLabel } from "./edit.js";
import { editPanel } from "./panel.js";
import { tip } from "../app/guide.js";
// Send one action on the list of waiting edits ("op" with {op}, "undo", "redo", "save" ...) and bring the
// page up to date. opts.onError(message): show a refusal somewhere else than the Edit panel (e.g. a pop-up).
export async function editSend(action, body, opts = {}) {
  status(`<span class="busy">Working…</span>`);
  const r = await fetch("/api/edit/" + action, { method: "POST", headers: JSON_POST, body: JSON.stringify(body || {}) });
  const j = await r.json().catch(() => ({ error: "The editor didn't answer." }));
  if (!r.ok) {
    if (opts.onError) { opts.onError(j.error); status(""); return null; }
    S.editMsg = j.error; editPanel(); status(`<span class="problem">${esc(j.error)}</span>`); return null;
  }
  S.ES = j.status; S.editMsg = ""; S.editRev++;
  S.D = Object.assign(S.D, j.data);
  emit("edit:applied", j);
  if (S.D.pmap_rev !== S.pmapRev) {
    // a province edit (or its undo/save): the provinces and their numbers changed
    status(`<span class="busy">Redrawing the provinces…</span>`);
    await loadProvinceMap();
    emit("provinces:changed", j);
  }
  emit("edit:refresh", j);
  editLabel();
  render();
  editPanel();
  emit("edit:after", j);
  status(`<span>${action === "save" ? "Saved." : action === "undo-save" ? "The last save was undone." : "Done."}</span><span>${S.ES.edits.length} edit(s) waiting to be saved.</span>`);
  return j;
}
export async function reviewPanel() {
  $("panel").innerHTML = `<h2>Review and save</h2><div class="busy">Checking the edits…</div>`;
  const r = await fetch("/api/edit/preview");
  const p = await r.json();
  if (!r.ok) { S.editView = "edit"; S.editMsg = p.error; return editPanel(); }
  let h = `<h2>Review and save</h2><div class="hint">This is what saving will do to the mod's files. A backup of every file is kept first, so you can undo the save.</div>${tip("Check the new problems list: if it isn't empty, go back and fix them, or save anyway if you know why. After saving, test the mod in the game.", "g-safety")}`;
  h += `<h3>Edits</h3>` + p.edits.map((e, n) => `<div class="edit-item"><b>${n + 1}.</b> ${esc(e.what)}${e.notes.length ? `<div class="sub">${e.notes.map(esc).join("<br>")}</div>` : ""}</div>`).join("");
  h += `<h3>Files that change</h3>` + p.files.map((f) => `<div class="key">${esc(f.rel)}</div>`).join("");
  h += `<h3>New problems (${p.new_problems.length})</h3>` + (p.new_problems.length ? p.new_problems.map((i) => issueHtml(i, true)).join("") : `<div class="hint">None. The checker is happy.</div>`);
  if (p.fixed_problems.length) h += `<h3>Problems these edits fix (${p.fixed_problems.length})</h3>` + p.fixed_problems.map((i) => issueHtml(i, false)).join("");
  h += `<div class="row" style="margin-top:12px"><button id="edBack">Back to editing</button><button id="edSave" class="main">${p.new_problems.length ? "Save anyway" : "Save to the mod"}</button></div>`;
  $("panel").innerHTML = h;
  $("edBack").onclick = () => { S.editView = "edit"; editPanel(); };
  $("edSave").onclick = async () => { S.editView = "edit"; await editSend("save"); };
}
