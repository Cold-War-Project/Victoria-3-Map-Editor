import { S } from "../core/store.js";
import { $, JSON_POST, esc } from "../core/dom.js";
import { status } from "../map/load.js";
import { refreshEditStatus } from "../edit/edit.js";
import { editPanel } from "../edit/panel.js";
import { loadHub } from "../features/hubs.js";
import { getJSON } from "../core/api.js";
import { askFirst, closeWin, openWin } from "./dialog.js";
// ---------- Mod settings: how the editor names what it makes ----------
export async function openSettings() {
  $("seterr").textContent = "";
  const r = await fetch("/api/naming");
  S.NM = await r.json();
  if (!r.ok) { status(`<span class="problem">${esc(S.NM.error || "Couldn't read the settings.")}</span>`); return; }
  settingsForm();
  openWin("setmodal");
}
export function settingsForm(bad) {
  const srcName = { default: "editor default", mod: "from the mod's file", you: "yours, this computer" };
  $("setsub").innerHTML = `How the map editor names the files, script keys and notes it makes in <b>${esc($("projname").textContent)}</b>. Copies of the game's own files always keep the game's name.
    Settings come from the editor's defaults, then the mod's own file (${S.NM.mod_file_exists ? "" : "none yet: "}<span class="key">map_editor_settings.json</span>), then your own settings on this computer, which win.
    ${S.NM.can_save_mod ? "" : `<br><b>${esc(S.NM.why_not)}</b> You can still save settings just for you.`}`;
  const row = (k) => {
    const L = S.NM.labels[k], v = S.NM.values[k], isNote = k.startsWith("notes.");
    const field = isNote ? `<textarea aria-label="${esc(L || k)}" data-set="${k}">${esc(v)}</textarea>` : `<input aria-label="${esc(L || k)}" type="text" data-set="${k}" value="${esc(v)}">`;
    const now = k.startsWith("files.") ? `<div class="now" data-now="${k}"></div>` : k === "keys.hub_effect" ? `<div class="now" data-now="${k}"></div>` : "";
    return `<div class="setrow"><b>${esc(L.label)}</b><span class="src">${srcName[S.NM.sources[k]] || ""}</span>
      <div class="sub">${esc(L.help)}</div>${field}${now}${bad && bad[k] ? `<div class="err">${esc(bad[k])}</div>` : ""}</div>`;
  };
  const basic = S.NM.order.filter((k) => k === "prefix" || k.startsWith("files."));
  const adv = S.NM.order.filter((k) => !basic.includes(k));
  let h = basic.map(row).join("");
  h += `<details${bad && adv.some((k) => bad[k]) ? " open" : ""}><summary>Script names and notes at the top of files</summary>${adv.map(row).join("")}</details>`;
  h += `<div class="setrow"><b>Blender (optional)</b><span class="src">this computer, all mods</span>
    <div class="sub">The full path of blender.exe (Blender 4.2 with the PDX Blender tools add-on). With it, the canal route planner can build a canal model that follows the route. Leave empty to only reuse the game's Kiel, Suez or Panama models.</div>
    <div class="row"><input aria-label="Blender's path" type="text" id="setBlender" style="flex:1" placeholder="F:\\…\\blender.exe"><button id="setBlenderSave">Save the path</button></div><div class="sub" id="setBlenderOut"></div></div>`;
  if (S.NM.old_files.length) h += `<div class="issue warning">Files the editor made under other names are still in the mod and aren't moved: ${S.NM.old_files.map(esc).join(", ")}. Move or merge them by hand if you change these settings.</div>`;
  $("setbody").innerHTML = h;
  $("setmod").disabled = !S.NM.can_save_mod;
  const live = () => {
    const pre = document.querySelector('[data-set="prefix"]').value;
    document.querySelectorAll("[data-now]").forEach((el) => {
      const v = document.querySelector(`[data-set="${el.dataset.now}"]`).value.split("{prefix}").join(pre);
      el.textContent = "→ " + v;
    });
  };
  document.querySelectorAll("[data-set]").forEach((el) => (el.oninput = live));
  live();
  getJSON("/api/blender").then((b) => { $("setBlender").value = b.blender; $("setBlenderOut").textContent = b.blender ? (b.found ? "Found." : "Not found at that path.") : "Not set."; });
  $("setBlenderSave").onclick = async () => {
    const r = await fetch("/api/blender", { method: "POST", headers: JSON_POST, body: JSON.stringify({ blender: $("setBlender").value }) });
    const j = await r.json(); $("setBlenderOut").textContent = r.ok ? (j.blender ? "Saved. The canal planner can now build models." : "Cleared.") : j.error;
    S.BLENDER = r.ok ? j.blender : S.BLENDER;
  };
}
export async function saveSettings(where) {
  if (where === "forget" && !(await askFirst({ title: "Forget your own naming settings?", text: "Your own settings for this mod on this computer are forgotten. The mod's file (if it has one) and the editor's defaults are used instead.", undo: "cannot", ok: "Forget my settings", danger: true }))) return;
  const values = {};
  document.querySelectorAll("[data-set]").forEach((el) => (values[el.dataset.set] = el.value));
  const r = await fetch("/api/naming", { method: "POST", headers: JSON_POST, body: JSON.stringify({ where, values }) });
  const j = await r.json().catch(() => ({ error: "The editor didn't answer." }));
  if (!r.ok) { $("seterr").textContent = j.error; if (j.bad) settingsForm(j.bad); return; }
  S.NM = j; settingsForm(); $("seterr").textContent = "";
  status(`<span>${where === "mod" ? "Saved in the mod's map_editor_settings.json." : where === "local" ? "Saved as your own settings for this mod." : "Your own settings for this mod are forgotten."}</span>`);
  if (S.editOn) { await refreshEditStatus(); if (S.HUB) loadHub(S.HUB.state); editPanel(); }
}

// what this part of the page does when the page starts
export function setup() {
  S.NM = null;
  $("setbtn").onclick = openSettings;
  $("setclose").onclick = () => closeWin("setmodal");
  $("setmod").onclick = () => saveSettings("mod");
  $("setlocal").onclick = () => saveSettings("local");
  $("setforget").onclick = () => saveSettings("forget");
}
