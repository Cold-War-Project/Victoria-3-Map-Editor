import { $, esc } from "../core/dom.js";
// ---------- the app's own dialog, instead of the browser's confirm, prompt and alert ----------
// One <dialog> element (viewer.html, #appdialog), in three shapes:
//   await askFirst({ title, text, undo, ok, danger })   true when the action button was pressed
//   await askText({ title, text, label, value, placeholder, ok })   the text typed, or null
//   await showMessage({ title, text })
//   await askChoice({ title, html, buttons: [{ id, label, cls }] })   the id of the button pressed, or null
// undo: "can" ("You can still undo this before saving."), "cannot" ("This can't be undone.") or own words.
// The dialog keeps the keyboard inside it, Esc or Cancel closes it, and the focus goes back to the button
// that opened it. text and title are plain text (escaped here); html is HTML.
let finish = null;

export const UNDO_WORDS = { can: "You can still undo this before saving.", cannot: "This can't be undone." };

export function dialogOpen() {
  return !!document.querySelector("dialog[open]");
}

export function askChoice({ title, html = "", buttons, focus }) {
  const d = $("appdialog");
  if (finish) finish(null);
  const back = document.activeElement;
  d.innerHTML = `<h2 id="dlgTitle">${esc(title)}</h2>${html}
    <div class="row end">${buttons.map((b) => `<button type="button" id="${b.id}" class="${b.cls || ""}">${esc(b.label)}</button>`).join("")}</div>`;
  return new Promise((resolve) => {
    finish = (v) => {
      finish = null;
      if (d.open) d.close();
      if (back && back.isConnected && back.focus) back.focus();
      resolve(v);
    };
    for (const b of buttons) $(b.id).onclick = () => finish(b.id === "dlgCancel" ? null : b.id);
    d.showModal();
    const f = (focus && $(focus)) || d.querySelector("input") || $(buttons[buttons.length - 1].id);
    f.focus();
  });
}

export async function askFirst({ title, text, undo, ok, danger }) {
  const u = undo ? UNDO_WORDS[undo] || undo : "";
  const html = `<p>${esc(text)}</p>${u ? `<p><b>${esc(u)}</b></p>` : ""}`;
  const r = await askChoice({
    title, html,
    buttons: [{ id: "dlgCancel", label: "Cancel" }, { id: "dlgOk", label: ok, cls: danger ? "danger main" : "main" }],
    focus: danger ? "dlgCancel" : "dlgOk",
  });
  return r === "dlgOk";
}

export async function askText({ title, text, label, value = "", placeholder = "", ok }) {
  const html = `${text ? `<p>${esc(text)}</p>` : ""}<label class="sub" for="dlgText">${esc(label)}</label>
    <input type="text" id="dlgText" value="${esc(value)}" placeholder="${esc(placeholder)}" autocomplete="off">`;
  const p = askChoice({ title, html, buttons: [{ id: "dlgCancel", label: "Cancel" }, { id: "dlgOk", label: ok, cls: "main" }] });
  const input = $("dlgText");
  input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("dlgOk").click(); } };
  let typed = null;
  $("dlgOk").addEventListener("click", () => { typed = input.value; }, { capture: true });
  const r = await p;
  return r === "dlgOk" ? typed : null;
}

export async function showMessage({ title, text }) {
  await askChoice({ title, html: `<p>${esc(text)}</p>`, buttons: [{ id: "dlgOk", label: "Close", cls: "main" }] });
}

// The app's windows (start screen, Open a mod, Guide, Mod settings, Trait editor, Change list) are <dialog>
// elements too: one look, Esc closes them. canClose(): false while a window must stay (no mod open yet).
export function openWin(id) {
  const d = $(id);
  if (!d.open) d.showModal();
}
export function closeWin(id) {
  const d = $(id);
  if (d.open) d.close();
}
export function winOpen(id) {
  return $(id).open;
}

// what this part of the page does when the page starts
export function setup() {
  // Esc on the dialog is Cancel
  $("appdialog").addEventListener("cancel", (e) => { e.preventDefault(); if (finish) finish(null); });
}
