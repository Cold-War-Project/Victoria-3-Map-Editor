import { S } from "../core/store.js";
import { $, JSON_POST, esc } from "../core/dom.js";
import { loadProject } from "../map/load.js";
import { getJSON, postJSON } from "../core/api.js";
import { closeWin, openWin, showMessage } from "./dialog.js";
import { confirmLeaveDirty, confirmOpenPlanner, updateTopBarEdits } from "./shell.js";
// ---------- Merged Landing Screen, First-Run Game Folder Setup, Submod Layering & Async Safe Copy ----------

let scJobId = null;
let scTimer = null;
let scLastDest = null;

function badgeFor(m) {
  if (m.status === "workshop") return `<span class="pill warn">Workshop Read-Only</span>`;
  if (m.status === "protected") return `<span class="pill warn">Protected</span>`;
  const parts = [`<span class="pill save">Editable</span>`];
  if (m.is_git) parts.push(`<span class="pill">Git</span>`);
  if (m.is_submod) parts.push(`<span class="pill accent">Submod</span>`);
  return parts.join(" ");
}

function renderModList(filter = "") {
  const q = filter.trim().toLowerCase();
  const mods = (S.modList || []).filter(
    (m) => !q || (m.name || "").toLowerCase().includes(q) || (m.folder || "").toLowerCase().includes(q)
  );
  const listEl = $("modlist");
  if (!listEl) return;
  listEl.innerHTML = mods.length ? "" : `<span class="hint">${q ? "No mods match that filter." : "No mods found in the Victoria 3 mod folder."}</span>`;
  for (const m of mods) {
    const b = document.createElement("button");
    b.type = "button";
    b.innerHTML = `<span class="mod-item-meta"><b>${esc(m.name)}</b><span class="path">${esc(m.path)}</span></span><span class="row">${badgeFor(m)}</span>`;
    if (S.D && m.path === S.D.mod) b.classList.add("on");
    b.onclick = () => openMod(m.path);
    listEl.appendChild(b);
  }
}

function renderRecents(recents) {
  const sec = $("recentsSection"), box = $("recentlist");
  if (!sec || !box) return;
  if (!recents || !recents.length) { sec.hidden = true; return; }
  sec.hidden = false;
  box.innerHTML = "";
  for (const m of recents) {
    const b = document.createElement("button");
    b.type = "button";
    b.innerHTML = `<span class="mod-item-meta"><b>${esc(m.name)}</b><span class="path">${esc(m.path)}</span></span><span class="row">${badgeFor(m)}</span>`;
    b.onclick = () => openMod(m.path);
    box.appendChild(b);
  }
}

function renderBaseMods(mods) {
  const box = $("baseModsList");
  if (!box) return;
  const sorted = (mods || []).slice().sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  box.innerHTML = sorted.map((m) =>
    `<label class="lay-chk"><input type="checkbox" class="base-mod-chk" value="${esc(m.path)}"> ${esc(m.name)} <span class="sub">(${esc(m.folder)})</span></label>`
  ).join("") || `<span class="sub">No mods available for layering.</span>`;
}

function fillSafeCopySources(mods) {
  const sel = $("scSource");
  if (!sel) return;
  const sorted = (mods || []).slice().sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  sel.innerHTML = sorted.map((m) => `<option value="${esc(m.path)}">${esc(m.name)} (${esc(m.folder)})</option>`).join("");
  if (S.D && S.D.mod && sorted.some((m) => m.path === S.D.mod)) sel.value = S.D.mod;
}

function selectedBaseMods(targetPath) {
  const out = [];
  document.querySelectorAll(".base-mod-chk:checked").forEach((el) => {
    if (el.value && el.value !== targetPath) out.push(el.value);
  });
  return out;
}

export async function showOpen(canCancel) {
  if (canCancel && !(await confirmOpenPlanner("open another mod"))) return null;
  if (canCancel && !(await confirmLeaveDirty("open another mod"))) return null;
  openWin("overlay");
  $("closeopen").hidden = !canCancel;
  $("openerr").textContent = "";
  const setupInfo = await getJSON("/api/app/setup").catch(() => ({ game_valid: true }));
  const r = await getJSON("/api/mods").catch(() => ({ mods: [], recents: [], mod_folder: "", current: null, game_valid: setupInfo.game_valid }));
  S.modList = r.mods || [];

  const validGame = !!(r.game_valid !== undefined ? r.game_valid : setupInfo.game_valid);
  $("firstRunBox").hidden = validGame;
  $("modPickerBox").hidden = !validGame;
  if (!validGame) {
    $("firstRunGame").value = setupInfo.game || "";
    $("firstRunErr").textContent = "";
    return null;
  }

  $("custompath").placeholder = (r.mod_folder || "C:\\…\\Victoria 3\\mod") + "\\…";
  if ($("modSearch")) $("modSearch").value = "";
  renderRecents(r.recents || []);
  renderModList("");
  renderBaseMods(S.modList);
  fillSafeCopySources(S.modList);
  return r.current;
}

export async function openMod(path, baseMods) {
  if (S.inFlight) return false;
  if (!path) { $("openerr").textContent = "Paste or pick a mod folder first."; return false; }
  S.inFlight = true;
  updateTopBarEdits();
  $("openerr").innerHTML = '<span class="busy">Loading the mod\'s files…</span>';
  try {
    const bases = Array.isArray(baseMods) ? baseMods : selectedBaseMods(path);
    const r = await fetch("/api/open", {
      method: "POST",
      headers: JSON_POST,
      body: JSON.stringify({ path, base_mods: bases }),
    });
    const j = await r.json().catch(() => ({ error: "Could not open mod." }));
    if (!r.ok) {
      $("openerr").textContent = j.error || "Could not open mod.";
      return false;
    }
    closeWin("overlay");
    await loadProject();
    return true;
  } catch (e) {
    const msg = (e && e.message) || "Failed to open mod.";
    $("openerr").textContent = msg;
    await showMessage({ title: "Could not open mod", text: msg });
    return false;
  } finally {
    S.inFlight = false;
    updateTopBarEdits();
  }
}

function stopSafeCopyPoll() {
  if (scTimer) { clearInterval(scTimer); scTimer = null; }
}

async function pollSafeCopy() {
  if (!scJobId) return;
  try {
    const st = await getJSON("/api/mods/safe_copy/status?job_id=" + encodeURIComponent(scJobId));
    const kb = Math.round((st.bytes_done || 0) / 1024);
    if (st.status === "running") {
      $("scProg").hidden = false;
      $("scProg").textContent = `Copying… ${st.files_done} / ${st.files_total || "?"} files (${kb.toLocaleString()} KB)`;
      return;
    }
    stopSafeCopyPoll();
    $("scCancel").hidden = true;
    $("scStart").disabled = false;
    if (st.status === "done") {
      scLastDest = st.dest;
      $("scProg").textContent = `Done: copied ${st.files_done} files (${kb.toLocaleString()} KB) to ${st.dest}`;
      $("scOpen").hidden = false;
      const mods = await getJSON("/api/mods").catch(() => null);
      if (mods) { S.modList = mods.mods || []; renderModList($("modSearch") ? $("modSearch").value : ""); fillSafeCopySources(S.modList); }
    } else if (st.status === "cancelled") {
      $("scProg").textContent = "Copy cancelled and cleaned up.";
    } else {
      $("scErr").textContent = st.error || "Copy failed.";
    }
  } catch (e) {
    stopSafeCopyPoll();
    $("scErr").textContent = e.message || "Lost copy status.";
    $("scStart").disabled = false;
    $("scCancel").hidden = true;
  }
}

// what this part of the page does when the page starts
export function setup() {
  S.modList = [];
  if ($("modBtn")) $("modBtn").onclick = () => showOpen(true);
  if ($("closeopen")) $("closeopen").onclick = () => closeWin("overlay");
  $("overlay").addEventListener("cancel", (e) => { if ($("closeopen").hidden) e.preventDefault(); });
  if ($("customopen")) $("customopen").onclick = () => openMod($("custompath").value.trim().replace(/^"|"$/g, ""));
  if ($("modSearch")) $("modSearch").oninput = (ev) => renderModList(ev.target.value);

  if ($("firstRunSave")) {
    $("firstRunSave").onclick = async () => {
      $("firstRunErr").textContent = "";
      try {
        const res = await postJSON("/api/app/setup", { game: $("firstRunGame").value.trim() });
        if (res.game_valid) await showOpen(!$("closeopen").hidden);
      } catch (e) {
        $("firstRunErr").textContent = e.message || "Invalid game folder.";
      }
    };
  }

  if ($("safeCopyToggle")) {
    $("safeCopyToggle").onclick = () => {
      const box = $("safeCopyBox");
      box.hidden = !box.hidden;
      $("scErr").textContent = "";
      $("scOpen").hidden = true;
      if (!box.hidden && $("scSource") && $("scSource").selectedOptions[0]) {
        const baseName = $("scSource").selectedOptions[0].textContent.replace(/\s*\([^)]*\)$/, "");
        if (!$("scName").value.trim()) $("scName").value = `${baseName} Copy`;
      }
    };
  }
  if ($("scStart")) {
    $("scStart").onclick = async () => {
      $("scErr").textContent = "";
      $("scOpen").hidden = true;
      scLastDest = null;
      const source = $("scSource").value;
      const name = $("scName").value.trim();
      if (!source || !name) { $("scErr").textContent = "Pick a source mod and enter a name for the copy."; return; }
      $("scStart").disabled = true;
      try {
        const j = await postJSON("/api/mods/safe_copy", { source, name });
        scJobId = j.job_id;
        $("scCancel").hidden = false;
        $("scProg").hidden = false;
        $("scProg").textContent = "Starting Safe Copy…";
        stopSafeCopyPoll();
        scTimer = setInterval(pollSafeCopy, 200);
        pollSafeCopy();
      } catch (e) {
        $("scErr").textContent = e.message || "Could not start Safe Copy.";
        $("scStart").disabled = false;
      }
    };
  }
  if ($("scCancel")) {
    $("scCancel").onclick = async () => {
      if (scJobId) await postJSON("/api/mods/safe_copy/cancel", { job_id: scJobId }).catch(() => {});
    };
  }
  if ($("scOpen")) {
    $("scOpen").onclick = () => { if (scLastDest) openMod(scLastDest, []); };
  }
}
