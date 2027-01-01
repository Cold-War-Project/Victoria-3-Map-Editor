import { S } from "../core/store.js";
import { $, JSON_POST, esc } from "../core/dom.js";
import { status } from "../map/load.js";
import { refreshEditStatus } from "../edit/edit.js";
import { editPanel } from "../edit/panel.js";
import { loadHub } from "../features/hubs.js";
import { getJSON, postJSON } from "../core/api.js";
import { askFirst, closeWin, openWin, showMessage } from "./dialog.js";
import { applyTheme } from "./shell.js";
import { setUI } from "./guide.js";
// ---------- Settings: Theme, Folders & Safety, Mod Naming, Blender, Diagnostics & Stop ----------

export async function openSettings() {
  $("seterr").textContent = "";
  $("setFoldersErr").textContent = "";
  $("diagOut").textContent = "";
  applyTheme(S.UI && S.UI.theme);

  // Load app-level setup (game folder, mod folder, protected roots)
  const appSetup = await getJSON("/api/app/setup").catch(() => null);
  if (appSetup) {
    if ($("setGameDir")) $("setGameDir").value = appSetup.game || "";
    if ($("setModDir")) $("setModDir").value = appSetup.mod_folder || "";
    if ($("setProtectedInfo")) {
      const nUser = (appSetup.protected || []).length;
      const nWs = (appSetup.workshop_roots || []).length;
      $("setProtectedInfo").textContent =
        `Steam Workshop (${nWs} library root(s)), Victoria 3's install folder, and the Map Editor folder are always write-protected` +
        (nUser ? ` · plus ${nUser} custom protected rule(s) in settings.json.` : ".");
    }
  }

  // Load mod naming settings if a mod is open
  if (S.D && S.D.mod) {
    const r = await fetch("/api/naming");
    S.NM = await r.json().catch(() => null);
    if (r.ok && S.NM) settingsForm();
    else $("setbody").innerHTML = `<div class="sub">Open a mod to configure mod-specific file naming rules.</div>`;
  } else {
    S.NM = null;
    $("setsub").textContent = "Open a mod to configure mod-specific file naming rules.";
    $("setbody").innerHTML = blenderSectionHtml();
    wireBlenderSection();
  }
  openWin("setmodal");
}

function blenderSectionHtml() {
  return `<div class="setrow"><b>Blender (optional canal mesh generator)</b> <span id="setBlenderBadge" class="pill">Checking…</span>
    <div class="sub">Point to <code>blender.exe</code> (Blender 4.2+ with <code>io_pdx_mesh</code>) to generate custom canal meshes along your planned route. Without Blender, you can still reuse Victoria 3's Kiel, Suez, or Panama canal models. <a href="/manual/index.html#g-blender" target="_blank" rel="noopener" data-guide="g-blender">3-step Blender setup</a></div>
    <div class="row"><input aria-label="Blender executable path" type="text" id="setBlender" class="grow" placeholder="C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe"><button type="button" id="setBlenderSave">Save Blender path</button></div>
    <div class="sub" id="setBlenderOut"></div></div>`;
}

function wireBlenderSection(preserveMsg = false) {
  getJSON("/api/blender/status").then((b) => {
    const inp = $("setBlender"), out = $("setBlenderOut"), badge = $("setBlenderBadge");
    if (inp && !preserveMsg) inp.value = b.blender || "";
    if (badge) {
      badge.className = "pill " + (b.ready ? "save" : "warn");
      badge.textContent = b.ready ? "Blender ready" : "Blender not configured";
    }
    if (out && !preserveMsg) {
      out.textContent = b.ready
        ? `Ready (${b.source === "auto" ? "auto-detected" : "configured"} · bundled script verified).`
        : "Not configured. Install Blender 4.2+ and the io_pdx_mesh add-on, then save the path above.";
    }
  }).catch(() => {});
  const btn = $("setBlenderSave");
  if (btn) {
    btn.onclick = async () => {
      const r = await fetch("/api/blender", { method: "POST", headers: JSON_POST, body: JSON.stringify({ blender: $("setBlender").value }) });
      const j = await r.json().catch(() => ({ error: "Could not save Blender path." }));
      $("setBlenderOut").textContent = r.ok ? (j.blender ? "Saved. The canal planner can now build custom models." : "Cleared.") : j.error;
      S.BLENDER = r.ok ? j.blender : S.BLENDER;
      wireBlenderSection(true);
    };
  }
}

export function settingsForm(bad) {
  const srcName = { default: "editor default", mod: "from the mod's file", you: "yours, this computer" };
  $("setsub").innerHTML = `How the map editor names files, script keys and notes it creates in <b>${esc($("projname").textContent)}</b>. Copies of vanilla files always keep their original name.
    ${S.NM.can_save_mod ? "" : `<br><b>${esc(S.NM.why_not)}</b> You can still save settings just for you.`}`;
  const row = (k) => {
    const L = S.NM.labels[k], v = S.NM.values[k], isNote = k.startsWith("notes.");
    const labelText = (L && L.label) || k;
    const field = isNote
      ? `<textarea aria-label="${esc(labelText)}" data-set="${k}">${esc(v)}</textarea>`
      : `<input aria-label="${esc(labelText)}" type="text" data-set="${k}" value="${esc(v)}">`;
    const now = k.startsWith("files.") || k === "keys.hub_effect" ? `<div class="now" data-now="${k}"></div>` : "";
    return `<div class="setrow"><b>${esc(labelText)}</b> <span class="sub">${srcName[S.NM.sources[k]] || ""}</span>
      <div class="sub">${esc((L && L.help) || "")}</div>${field}${now}${bad && bad[k] ? `<div class="err">${esc(bad[k])}</div>` : ""}</div>`;
  };
  const basic = S.NM.order.filter((k) => k === "prefix" || k.startsWith("files."));
  const adv = S.NM.order.filter((k) => !basic.includes(k));
  let h = basic.map(row).join("");
  h += `<details${bad && adv.some((k) => bad[k]) ? " open" : ""}><summary>Script names and notes at the top of files</summary>${adv.map(row).join("")}</details>`;
  h += blenderSectionHtml();
  if (S.NM.old_files.length) {
    h += `<div class="issue warning">Files the editor made under other names are still in the mod and aren't moved: ${S.NM.old_files.map(esc).join(", ")}.</div>`;
  }
  $("setbody").innerHTML = h;
  $("setmod").disabled = !S.NM.can_save_mod;
  const live = () => {
    const preEl = document.querySelector('[data-set="prefix"]');
    const pre = preEl ? preEl.value : "";
    document.querySelectorAll("[data-now]").forEach((el) => {
      const target = document.querySelector(`[data-set="${el.dataset.now}"]`);
      if (target) el.textContent = "→ " + target.value.split("{prefix}").join(pre);
    });
  };
  document.querySelectorAll("[data-set]").forEach((el) => (el.oninput = live));
  live();
  wireBlenderSection();
}

export async function saveSettings(where) {
  if (!S.NM) return;
  if (where === "forget" && !(await askFirst({ title: "Forget your own naming settings?", text: "Your own settings for this mod on this computer are forgotten. The mod's file (if it has one) and the editor's defaults are used instead.", undo: "cannot", ok: "Forget my settings", danger: true }))) return;
  const values = {};
  document.querySelectorAll("[data-set]").forEach((el) => (values[el.dataset.set] = el.value));
  const r = await fetch("/api/naming", { method: "POST", headers: JSON_POST, body: JSON.stringify({ where, values }) });
  const j = await r.json().catch(() => ({ error: "The editor didn't answer." }));
  if (!r.ok) { $("seterr").textContent = j.error; if (j.bad) settingsForm(j.bad); return; }
  S.NM = j; settingsForm(); $("seterr").textContent = "";
  status(`<span>${where === "mod" ? "Saved in map_editor_settings.json." : where === "local" ? "Saved as your own settings for this mod." : "Your own settings for this mod were cleared."}</span>`);
  if (S.editOn) { await refreshEditStatus(); if (S.HUB) loadHub(S.HUB.state); editPanel(); }
}

// what this part of the page does when the page starts
export function setup() {
  S.NM = null;
  if ($("setbtn")) $("setbtn").onclick = openSettings;
  if ($("setclose")) $("setclose").onclick = () => closeWin("setmodal");
  if ($("setmod")) $("setmod").onclick = () => saveSettings("mod");
  if ($("setlocal")) $("setlocal").onclick = () => saveSettings("local");
  if ($("setforget")) $("setforget").onclick = () => saveSettings("forget");

  document.querySelectorAll("[data-theme-pick]").forEach((b) => {
    b.onclick = () => setUI({ theme: b.dataset.themePick });
  });

  if ($("setFoldersSave")) {
    $("setFoldersSave").onclick = async () => {
      $("setFoldersErr").textContent = "";
      try {
        await postJSON("/api/app/setup", {
          game: $("setGameDir").value.trim(),
          mod_folder: $("setModDir").value.trim(),
        });
        status("<span>Saved folder settings.</span>");
      } catch (e) {
        $("setFoldersErr").textContent = e.message || "Could not save folders.";
      }
    };
  }

  if ($("copyDiagBtn")) {
    $("copyDiagBtn").onclick = async () => {
      try {
        const j = await getJSON("/api/diagnostics");
        await navigator.clipboard.writeText(j.text || "").catch(() => {});
        $("diagOut").textContent = "Diagnostics copied to clipboard (personal home paths redacted).";
      } catch (e) {
        $("diagOut").textContent = e.message || "Could not read diagnostics.";
      }
    };
  }

  if ($("stopAppBtn")) {
    $("stopAppBtn").onclick = async () => {
      if (!(await askFirst({
        title: "Stop Victoria 3 Map Editor?",
        text: "The local editor server will shut down cleanly. Unsaved edits stay kept on disk for next time.",
        ok: "Stop editor",
        danger: true,
      }))) return;
      try {
        await postJSON("/api/app/stop", {});
        closeWin("setmodal");
        await showMessage({ title: "Editor stopped", text: "The Map Editor server has stopped. You can close this browser tab." });
      } catch (e) {
        $("diagOut").textContent = e.message || "Server stopped.";
      }
    };
  }
}
