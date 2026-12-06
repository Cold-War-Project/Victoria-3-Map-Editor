import { S } from "../core/store.js";
import { $, JSON_POST, esc } from "../core/dom.js";
import { loadProject } from "../map/load.js";
import { getJSON } from "../core/api.js";
import { closeWin, openWin } from "./dialog.js";
// ---------- opening a mod ----------
export async function showOpen(canCancel) {
  openWin("overlay");
  $("closeopen").style.display = canCancel ? "" : "none";
  $("openerr").textContent = "";
  const r = await getJSON("/api/mods");
  S.modList = r.mods;
  $("custompath").placeholder = r.mod_folder + "\\…";
  $("modlist").innerHTML = r.mods.length ? "" : '<span class="hint">No mods found in the game\'s mod folder.</span>';
  for (const m of r.mods) {
    const b = document.createElement("button");
    b.innerHTML = `${esc(m.name)}<span class="path">${esc(m.path)}</span>`;
    if (m.path === r.current) b.classList.add("on");
    b.onclick = () => openMod(m.path);
    $("modlist").appendChild(b);
  }
  return r.current;
}
export async function openMod(path) {
  $("openerr").innerHTML = '<span class="busy">Loading the mod\'s files…</span>';
  const r = await fetch("/api/open", { method: "POST", headers: JSON_POST, body: JSON.stringify({ path }) });
  const j = await r.json();
  if (!r.ok) { $("openerr").textContent = j.error; return; }
  closeWin("overlay");
  await loadProject();
}

// what this part of the page does when the page starts
export function setup() {
  $("openbtn").onclick = () => showOpen(true);
  $("closeopen").onclick = () => closeWin("overlay");
  // with no mod open yet, Esc doesn't close it (there would be nothing to show)
  $("overlay").addEventListener("cancel", (e) => { if ($("closeopen").style.display === "none") e.preventDefault(); });
  $("customopen").onclick = () => openMod($("custompath").value.trim().replace(/^"|"$/g, ""));
}
