import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { registerBox } from "./boxes.js";
import { editSend } from "./send.js";
import { askChoice, askFirst, showMessage } from "../app/dialog.js";
import { openModal } from "../app/modal.js";
import { getJSON } from "../core/api.js";
// ---------- the Edits tab: the edits waiting to be saved, and the last save ----------

// edits kept from last time (the editor keeps the unsaved list on disk): asked once when the mod opens
// (docs/ui-plan.md, section 2). Esc leaves them waiting: the Edits tab shows them until they are answered.
export async function askKept() {
  const k = S.ES && S.ES.kept;
  if (!k || S.keptAskedFor === S.D.mod) return;
  S.keptAskedFor = S.D.mod;
  const n = k.edits.length;
  const html = `<p>The editor kept the list of edits you hadn't saved (${esc(k.kept)}), so closing it doesn't lose them. Nothing was written to your mod.</p>
    <ol class="kept-list">${k.edits.slice(0, 8).map((e) => `<li>${esc(e)}</li>`).join("")}</ol>${n > 8 ? `<p>… and ${n - 8} more.</p>` : ""}
    <p><b>Throwing them away can't be undone.</b></p>`;
  const r = await askChoice({
    title: `${n} unsaved edit${n > 1 ? "s" : ""} from last time`, html,
    buttons: [{ id: "dlgForget", label: "Throw them away", cls: "danger" }, { id: "dlgBack", label: "Bring them back", cls: "main" }],
    focus: "dlgBack",
  });
  if (r === "dlgBack") await editSend("restore");
  else if (r === "dlgForget") await editSend("forget");
}

function keptHtml() {
  const k = S.ES && S.ES.kept;
  if (!k) return "";
  return `<div class="edbox kept-box"><b>${k.edits.length} unsaved edit(s) from last time</b> (kept ${esc(k.kept)}):
    ${k.edits.slice(0, 8).map((e, n) => `<div>${n + 1}. ${esc(e)}</div>`).join("")}${k.edits.length > 8 ? `<div>… and ${k.edits.length - 8} more</div>` : ""}
    <div class="row" style="margin-top:8px"><button id="edKeptBack" class="main">Bring them back</button><button id="edKeptForget" class="danger">Throw them away…</button></div></div>`;
}

function listHtml() {
  const list = S.ES ? S.ES.edits : [];
  let h = keptHtml();
  if (!list.length) h += `<div class="hint">None. Edits you make wait here until you review and save them.</div>`;
  else h += list.map((e, n) => `<div class="edit-item"><b>${n + 1}.</b> ${esc(e.what)}${n < list.length - 1 ? ` <button class="small" data-jump="${n + 1}" title="Undo every edit after this one (they can be brought back with Redo)">Go back to here</button>` : ""}${e.notes.length ? `<div class="sub">${e.notes.map(esc).join("<br>")}</div>` : ""}</div>`).join("");
  const redoList = (S.ES && S.ES.redo_list) || [];
  if (redoList.length) {
    h += `<div class="sub" style="margin-top:6px">Undone (Redo brings them back):</div>`;
    h += redoList.map((w, n) => `<div class="edit-item undone"><b>${list.length + n + 1}.</b> ${esc(w)} <button class="small" data-jump="${list.length + n + 1}" title="Redo up to and including this edit">Bring back to here</button></div>`).join("");
  }
  h += `<div class="row end">${list.length ? `<button class="small" data-jump="0" title="Undo every edit (they can be brought back with Redo)">Undo all</button>` : ""}
    <button id="edDiscard" class="danger" ${list.length ? "" : "disabled"}>Throw away all…</button></div>`;
  return h;
}
function listWire(on) {
  const list = S.ES ? S.ES.edits : [];
  on("edKeptBack", () => editSend("restore"));
  on("edKeptForget", async () => { if (await askFirst({ title: "Throw away the edits from last time?", text: `The ${S.ES.kept.edits.length} unsaved edit(s) kept from last time are thrown away. Your mod's files are not touched.`, undo: "cannot", ok: "Throw them away", danger: true })) editSend("forget"); });
  document.querySelectorAll("[data-jump]").forEach((b) => (b.onclick = () => editSend("jump", { to: +b.dataset.jump })));
  on("edDiscard", async () => {
    const n = list.length, what = `${n} edit${n > 1 ? "s" : ""}`;
    if (await askFirst({ title: `Throw away ${what}?`, text: `All ${what} that aren't saved are thrown away. Your mod's files are not touched.`, undo: "cannot", ok: `Throw away ${what}`, danger: true })) editSend("discard");
  });
}

function lastSaveHtml() {
  const ls = S.ES && S.ES.last_save;
  if (!ls) return `<div class="hint">Nothing saved yet in this session's history.</div>`;
  return `<div class="sub">${esc(ls.saved)} · ${ls.files.map(esc).join(", ")}</div>
    ${ls.edits.map((e) => `<div>• ${esc(e)}</div>`).join("")}
    <div class="row" style="margin-top:6px;flex-wrap:wrap"><button id="edCard" class="main">Write a test card…</button><button id="edUndoSave" class="danger">Undo the last save…</button></div>`;
}
function lastSaveWire(on) {
  on("edCard", async () => {
    const b = $("edCard"); b.disabled = true; b.textContent = "Writing…";
    let j = null, err = null;
    try { j = await getJSON("/api/edit/test_card"); } catch (e) { err = e.message; }
    b.disabled = false; b.textContent = "Write a test card…";
    if (err) return showMessage({ title: "Couldn't write the test card", text: err });
    openModal("Test card", "Saved as " + j.file, j.text);
  });
  on("edUndoSave", async () => {
    if (await askFirst({ title: "Undo the last save?", text: "The mod's files are put back as they were before the last save, from its backup. If a file changed since the save, the undo is refused, so later work is never lost.", ok: "Undo the last save", danger: true })) editSend("undo-save");
  });
}

// what this part of the page does when the page starts
export function setup() {
  S.keptAskedFor = null;
  registerBox({ id: "edits-list", tab: "edits", order: 10, title: "Edits not saved", guide: "g-edit", open: true,
    help: "Each edit in plain words. Undo, Redo and Go back to here work on this list; nothing is written until you review and save.",
    html: listHtml, wire: listWire });
  registerBox({ id: "last-save", tab: "edits", order: 20, title: "Last save", guide: "g-testcard", open: true,
    help: "What the last save wrote. Write a test card to check it in the game.",
    html: lastSaveHtml, wire: lastSaveWire });
}
