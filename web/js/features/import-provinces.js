import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { postJSON } from "../core/api.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { status } from "../map/load.js";
// ---------- Import external provinces.png (preview + anti-aliasing cleanup + smart sync) ----------

const MAX_UPLOAD_BYTES = 22 * 1024 * 1024; // ~29.3 MB as base64 JSON, safely inside 32 MB server cap

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read that file."));
    reader.onload = () => {
      const res = String(reader.result || "");
      const idx = res.indexOf(",");
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    reader.readAsDataURL(file);
  });
}

async function runPreview(payload, opts = {}) {
  const isNewSource = !payload.import_sha1;
  const prevCleanAA = S.impCleanAA;
  S.impBusy = true;
  S.impErr = "";
  if (isNewSource) S.IMP = null;
  refreshBox("import-provinces");
  status('<span class="busy">Inspecting external provinces.png…</span>');
  try {
    const j = await postJSON("/api/edit/import_provinces_preview", payload);
    const keepSync = S.IMP && S.IMP.import_sha1 === j.import_sha1 ? S.impSync : true;
    S.IMP = j;
    S.impCleanAA = !!j.clean_aa;
    S.impSync = j.same_size ? keepSync : false;
    status(`<span>Preview ready: ${esc(j.filename)} (${j.import_size[0]}×${j.import_size[1]}).</span>`);
  } catch (e) {
    S.impErr = (e && e.message) || "Could not read that provinces.png.";
    if (isNewSource) {
      S.IMP = null;
    } else {
      // Cache re-preview failed: restore checkbox state to match displayed preview (or clear if cache vanished)
      S.impCleanAA = S.IMP ? !!S.IMP.clean_aa : prevCleanAA;
      if (/no longer available/i.test(S.impErr)) S.IMP = null;
    }
    status(`<span class="problem">${esc(S.impErr)}</span>`);
  } finally {
    S.impBusy = false;
    refreshBox("import-provinces");
    if (opts.refocusId && $(opts.refocusId)) $(opts.refocusId).focus();
  }
}

function importHtml() {
  let h = `<div class="edbox">
    <div class="sub">Load a <code>provinces.png</code> edited in Photoshop, GIMP, or another image editor. You get a full preview before anything enters your change list.</div>
    <div class="row">
      <input type="file" id="edImpFile" accept=".png,image/png" hidden aria-label="Choose external provinces.png">
      <button type="button" id="edImpBrowse" class="small"${S.impBusy ? " disabled" : ""}>Choose PNG file…</button>
      <span class="sub grow imp-fname" title="${esc(S.IMP ? S.IMP.filename : "")}">${S.IMP ? esc(S.IMP.filename) : "No file loaded"}</span>
    </div>
    <div class="row">
      <input type="text" id="edImpPath" aria-label="Local path to external provinces.png" placeholder="Or paste path to provinces.png…" value="${esc(S.impPath || "")}" class="grow">
      <button type="button" id="edImpPathBtn" class="small"${S.impBusy ? " disabled" : ""}>Preview path</button>
    </div>`;

  if (S.impBusy) h += `<div class="busy">Working…</div>`;
  if (S.impErr) h += `<div id="edImpErr" class="issue warning" role="alert">${esc(S.impErr)}</div>`;

  const p = S.IMP;
  if (p) {
    const [cw, ch] = p.current_size || [0, 0];
    const [iw, ih] = p.import_size || [0, 0];
    h += `<div class="sec-card" id="edImpPreview">
      <h3 class="imp-head"><span class="imp-fname" title="${esc(p.filename)}">${esc(p.filename)}</span><span class="pill ${p.same_size ? "save" : "warn"}">${iw}×${ih}</span></h3>`;
    if (!p.same_size) {
      h += `<div class="note-box warn">Dimensions differ from current map (${cw}×${ch}). Auto-sync is turned off; importing will replace <code>map_data/provinces.png</code> only.</div>`;
    }
    if (p.has_alpha) {
      h += `<div class="note-box warn">This PNG contains transparency. Victoria 3 requires flat 24-bit RGB; transparent pixels will be flattened to RGB.</div>`;
    }
    if (p.already_identical) {
      h += `<div class="sub">No pixel differences found — this image matches the current map.</div>`;
    } else {
      h += `<div class="sub"><b>${fmt(p.changed_pixels)}</b> pixel(s) changed · <b>${fmt(p.total_colours)}</b> colour(s) in image.</div>`;
      h += `<div class="sub">New colours: <b>${fmt(p.new_count)}</b>${p.new_sample && p.new_sample.length ? ` (${esc(p.new_sample.slice(0, 5).join(", "))}${p.new_count > 5 ? "…" : ""})` : ""} · Removed: <b>${fmt(p.removed_count)}</b>${p.removed_sample && p.removed_sample.length ? ` (${esc(p.removed_sample.slice(0, 5).join(", "))}${p.removed_count > 5 ? "…" : ""})` : ""}</div>`;
      if (p.same_size && p.repoint_pictures) {
        h += `<div class="sub">Hub pictures on changed pixels: <b>${fmt(p.repoint_pictures)}</b> (locators repoint automatically when synced).</div>`;
      }
    }
    if (p.aa_count > 0) {
      const remNote = p.aa_cleaned_pixels && p.aa_remaining_pixels
        ? ` (${fmt(p.aa_remaining_pixels)} px remained uncleaned.)`
        : "";
      h += `<div class="note-box warn">
        <b>Possible anti-aliasing:</b> ${fmt(p.aa_count)} tiny colour(s) (1–${p.aa_max_px} px each, ${fmt(p.aa_pixels)} px total) look like smoothed edge fringes.${p.aa_cleaned_pixels ? ` <b>Cleaned ${fmt(p.aa_cleaned_pixels)} px</b> into neighbouring provinces.${remNote}` : ""}
      </div>
      <label class="lay-chk"><input type="checkbox" id="edImpCleanAA"${S.impCleanAA ? " checked" : ""}${S.impBusy ? " disabled" : ""}> Clean stray 1–${p.aa_max_px} px anti-aliasing fringes</label>`;
    }
    h += `<label class="lay-chk"><input type="checkbox" id="edImpSync"${S.impSync ? " checked" : ""}${!p.same_size || S.impBusy ? " disabled" : ""}> Sync states, owners, terrain, and locators</label>
      <div class="row">
        <button type="button" id="edImpApply" class="main"${p.already_identical || S.impBusy || S.inFlight ? " disabled" : ""}>Import into change list</button>
        <button type="button" id="edImpClear"${S.impBusy ? " disabled" : ""}>Clear</button>
      </div>
    </div>`;
  }
  return h + `</div>`;
}

function importWire(on) {
  const fileInp = $("edImpFile");
  on("edImpBrowse", () => { if (fileInp && !S.impBusy) fileInp.click(); });
  if (fileInp) {
    fileInp.onchange = async () => {
      const f = fileInp.files && fileInp.files[0];
      if (!f) return;
      try {
        if (f.size > MAX_UPLOAD_BYTES) {
          S.IMP = null;
          S.impErr = `That file is ${(f.size / (1024 * 1024)).toFixed(1)} MB (browser upload cap is 22 MB). Paste its local file path below instead.`;
          refreshBox("import-provinces");
          return;
        }
        S.impPath = "";
        const png_b64 = await fileToBase64(f);
        await runPreview({ png_b64, filename: f.name, clean_aa: false });
      } catch (e) {
        S.IMP = null;
        S.impErr = (e && e.message) || "Could not read that file.";
        refreshBox("import-provinces");
      } finally {
        fileInp.value = "";
      }
    };
  }
  const pathInp = $("edImpPath");
  const triggerPathPreview = () => {
    if (S.impBusy) return;
    const p = (S.impPath || "").trim().replace(/^"|"$/g, "");
    if (!p) { S.IMP = null; S.impErr = "Paste a local path to a .png file first."; refreshBox("import-provinces"); return; }
    runPreview({ path: p, clean_aa: false });
  };
  if (pathInp) {
    pathInp.oninput = () => { S.impPath = pathInp.value; };
    pathInp.onkeydown = (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); triggerPathPreview(); }
    };
  }
  on("edImpPathBtn", triggerPathPreview);
  const aaChk = $("edImpCleanAA");
  if (aaChk) {
    aaChk.onchange = () => {
      if (S.impBusy || !S.IMP || !S.IMP.import_sha1) return;
      const want = !!aaChk.checked;
      runPreview({ import_sha1: S.IMP.import_sha1, filename: S.IMP.filename, clean_aa: want }, { refocusId: "edImpCleanAA" });
    };
  }
  const syncChk = $("edImpSync");
  if (syncChk) syncChk.onchange = () => { S.impSync = !!syncChk.checked; };
  on("edImpClear", () => { S.IMP = null; S.impErr = ""; S.impCleanAA = false; S.impSync = true; refreshBox("import-provinces"); });
  on("edImpApply", async () => {
    if (S.impBusy || S.inFlight || !S.IMP || S.IMP.already_identical) return;
    const op = {
      op: "import_provinces",
      import_sha1: S.IMP.import_sha1,
      filename: S.IMP.filename,
      sync: S.IMP.same_size ? !!S.impSync : false,
      clean_aa: !!S.impCleanAA,
      aa_max_px: S.IMP.aa_max_px || 3,
    };
    S.impBusy = true;
    S.impErr = "";
    refreshBox("import-provinces");
    try {
      const j = await editSend("op", { op }, {
        onError: (msg) => { S.impErr = msg || "Could not import provinces.png."; },
      });
      if (j) {
        S.IMP = null;
        S.impErr = "";
      }
    } finally {
      S.impBusy = false;
      editPanel();
    }
  });
}

export function setup() {
  S.IMP = null;
  S.impBusy = false;
  S.impErr = "";
  S.impPath = "";
  S.impCleanAA = false;
  S.impSync = true;

  registerBox({
    id: "import-provinces",
    tab: "provinces",
    order: 70,
    title: "Import external provinces.png",
    help: "Load an externally edited provinces.png, catch anti-aliasing fringes, and sync new/removed provinces in one undoable edit.",
    guide: "g-import-provinces",
    html: importHtml,
    wire: importWire,
  });

  onEvent("provinces:changed", () => {
    if (S.IMP && !S.impBusy) {
      S.IMP = null;
      S.impErr = "";
      refreshBox("import-provinces");
    }
  });

  onEvent("project:reset", () => {
    S.IMP = null;
    S.impBusy = false;
    S.impErr = "";
    S.impPath = "";
    S.impCleanAA = false;
    S.impSync = true;
  });
}
