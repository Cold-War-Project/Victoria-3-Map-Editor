// Workspace 3 — Review & Save: Pending Changes Map, Change Stack, Deterministic Validator,
// Lazy Unified Diffs (Paradox script tokenizer), Binary Summary Cards, Sole Green Save Button & LIFO Backups.
import { S } from "../core/store.js";
import { onEvent } from "../core/bus.js";
import { $, esc, fmt } from "../core/dom.js";
import { getJSON, postJSON } from "../core/api.js";
import { editSend } from "../edit/send.js";
import { askChoice, askFirst, showMessage } from "../app/dialog.js";
import { openModal } from "../app/modal.js";
import { setWorkspace } from "../app/shell.js";
import { pIndex } from "../core/mapdata.js";
import { buildMaskGeometry, rebuildSelection } from "../map/selection.js";
import { selectState, zoomToMask } from "../panel/info.js";
import { editPanel } from "../edit/panel.js";
import { waterSel } from "../features/water.js";
import { CHANGE } from "../map/colours.js";
import { againstOptions } from "../view/compare.js";

let revMapMode = "pending"; // "pending" | "compare"
let revCompare = null;
let revBackups = [];
let revDiffCache = {}; // rel -> diff response
let revOpenFile = null;
let revFixes = [];
let revFixGroups = [];
let revTok = 0;

// Single-pass Paradox script tokenizer for unified diff lines (immune to tag corruption)
function highlightPdxDiff(diffText) {
  const lines = String(diffText || "").split("\n");
  const tokRe = /("[^"]*"|#.*$|(?<=^|\s)[A-Za-z0-9_.:-]+(?=\s*=))/g;
  return lines.map((line) => {
    let cls = "diff-ctx";
    if (line.startsWith("@@")) cls = "diff-hunk";
    else if (line.startsWith("+") && !line.startsWith("+++")) cls = "diff-add";
    else if (line.startsWith("-") && !line.startsWith("---")) cls = "diff-del";
    if (cls === "diff-hunk" || line.startsWith("+++") || line.startsWith("---")) {
      return `<span class="${cls}">${esc(line)}</span>`;
    }
    const prefix = line[0] || "";
    const body = line.slice(1);
    let out = "";
    let last = 0;
    tokRe.lastIndex = 0;
    for (let m; (m = tokRe.exec(body)) !== null; ) {
      if (m.index > last) out += esc(body.slice(last, m.index));
      const tok = m[0];
      if (tok[0] === '"') out += `<span class="pdx-str">${esc(tok)}</span>`;
      else if (tok[0] === "#") out += `<span class="pdx-cmt">${esc(tok)}</span>`;
      else out += `<span class="pdx-key">${esc(tok)}</span>`;
      last = m.index + tok.length;
    }
    if (last < body.length) out += esc(body.slice(last));
    return `<span class="${cls}">${esc(prefix)}${out}</span>`;
  }).join("");
}

function drawReviewMap() {
  const mc = $("revMapCanvas");
  if (!mc || !S.modeCanvas || !S.W || !S.H) return;
  const r = mc.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const dpr = window.devicePixelRatio || 1;
  mc.width = Math.round(r.width * dpr);
  mc.height = Math.round(r.height * dpr);
  const c = mc.getContext("2d");
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.fillStyle = "#162436";
  c.fillRect(0, 0, r.width, r.height);

  let touchedIdx = [];
  if (revMapMode === "pending" && S.reviewPreview) {
    const direct = S.reviewPreview.touched_direct_provinces || [];
    const srcList = direct.length ? direct : (S.reviewPreview.touched_provinces || []);
    touchedIdx = srcList.map((id) => pIndex(id)).filter((i) => i >= 0);
  } else if (revMapMode === "compare" && revCompare && revCompare.codes) {
    for (let i = 0; i < revCompare.codes.length; i++) if (revCompare.codes[i] > 0) touchedIdx.push(i);
  }

  let x0 = 0, y0 = 0, x1 = S.W, y1 = S.H;
  if (touchedIdx.length) {
    let bx0 = 1e9, by0 = 1e9, bx1 = -1, by1 = -1;
    for (const i of touchedIdx) {
      if (S.bx1[i] < 0 || (S.bWrap && S.bWrap[i])) continue;
      bx0 = Math.min(bx0, S.bx0[i]); by0 = Math.min(by0, S.by0[i]);
      bx1 = Math.max(bx1, S.bx1[i]); by1 = Math.max(by1, S.by1[i]);
    }
    if (bx1 >= bx0) {
      const pad = Math.max(24, Math.max(bx1 - bx0, by1 - by0) * 0.45);
      x0 = Math.max(0, bx0 - pad); y0 = Math.max(0, by0 - pad);
      x1 = Math.min(S.W, bx1 + pad); y1 = Math.min(S.H, by1 + pad);
    }
  }
  const sw = Math.max(1, x1 - x0), sh = Math.max(1, y1 - y0);
  const scale = Math.min(r.width / sw, r.height / sh);
  const ox = (r.width - sw * scale) / 2 - x0 * scale;
  const oy = (r.height - sh * scale) / 2 - y0 * scale;

  c.save();
  c.globalAlpha = 0.45;
  c.imageSmoothingEnabled = scale < 1;
  c.drawImage(S.modeCanvas, 0, 0, S.W, S.H, ox, oy, S.W * scale, S.H * scale);
  c.restore();

  if (touchedIdx.length && S.pidx) {
    if (revMapMode === "compare" && revCompare && revCompare.codes) {
      // Group by change code so each change category renders its crisp pixel-mask colour
      const byCode = new Map();
      for (const i of touchedIdx) {
        const code = revCompare.codes[i];
        if (!byCode.has(code)) byCode.set(code, new Uint8Array(S.D.provinces.length + 1));
        byCode.get(code)[i] = 1;
      }
      for (const [code, mask] of byCode) {
        const geom = buildMaskGeometry(mask);
        if (!geom) continue;
        const rgb = CHANGE[code] || [245, 158, 11];
        c.fillStyle = `rgba(${rgb[0]},${rgb[1]},${rgb[2]},0.62)`;
        c.beginPath();
        for (let j = 0; j < geom.fills.length; j += 3) {
          c.rect(ox + geom.fills[j] * scale, oy + geom.fills[j + 1] * scale, Math.max(1, geom.fills[j + 2] * scale), Math.max(1, scale));
        }
        c.fill();
        c.strokeStyle = `rgb(${rgb[0]},${rgb[1]},${rgb[2]})`;
        c.lineWidth = 1.5;
        c.beginPath();
        for (let j = 0; j < geom.segs.length; j += 4) {
          c.moveTo(ox + geom.segs[j] * scale, oy + geom.segs[j + 1] * scale);
          c.lineTo(ox + geom.segs[j + 2] * scale, oy + geom.segs[j + 3] * scale);
        }
        c.stroke();
      }
    } else {
      const mask = new Uint8Array(S.D.provinces.length + 1);
      for (const i of touchedIdx) mask[i] = 1;
      const geom = buildMaskGeometry(mask);
      if (geom) {
        c.fillStyle = "rgba(37, 99, 235, 0.45)";
        c.beginPath();
        for (let j = 0; j < geom.fills.length; j += 3) {
          c.rect(ox + geom.fills[j] * scale, oy + geom.fills[j + 1] * scale, Math.max(1, geom.fills[j + 2] * scale), Math.max(1, scale));
        }
        c.fill();
        c.strokeStyle = "#f59e0b";
        c.lineWidth = 1.6;
        c.beginPath();
        for (let j = 0; j < geom.segs.length; j += 4) {
          c.moveTo(ox + geom.segs[j] * scale, oy + geom.segs[j + 1] * scale);
          c.lineTo(ox + geom.segs[j + 2] * scale, oy + geom.segs[j + 3] * scale);
        }
        c.stroke();
      }
    }
  }

  const foot = $("revMapSummary");
  if (foot) {
    if (revMapMode === "compare") {
      foot.textContent = revCompare
        ? `Comparing with ${revCompare.compared_with}: ${fmt(touchedIdx.length)} province(s) differ.`
        : "Loading comparison…";
    } else {
      const stN = S.reviewPreview ? (S.reviewPreview.touched_states || []).length : 0;
      foot.textContent = touchedIdx.length
        ? `Pending changes touch ${fmt(touchedIdx.length)} province(s) across ${fmt(stN)} state(s).`
        : "No pending map changes yet.";
    }
  }
}

async function loadCompareData() {
  const q = "?against=" + encodeURIComponent(S.against || "");
  revCompare = await getJSON("/api/diff/provinces" + q).catch(() => null);
  drawReviewMap();
}

function fixAllBarHtml(issues) {
  const groups = new Map();
  for (const i of issues || []) {
    const b = i && i.button;
    if (!b || !b.group || !b.item) continue;
    const g = groups.get(b.group) || { label: b.group_label || b.group, items: [] };
    g.items.push(b.item);
    groups.set(b.group, g);
  }
  const btns = [];
  for (const g of groups.values()) {
    if (g.items.length < 2) continue;
    const idx = revFixGroups.length;
    revFixGroups.push(g.items);
    btns.push(`<button type="button" class="small primary" data-revfixgrp="${idx}">Fix all ${g.items.length} ${esc(g.label)}</button>`);
  }
  return btns.length ? `<div class="row" style="margin-bottom:6px">${btns.join("")}</div>` : "";
}

function problemCardHtml(issue, allowFix) {
  const b = issue.button;
  const hasFix = allowFix && b && (b.item || b.choice === "pops");
  const idx = revFixes.length;
  if (hasFix) revFixes.push(b);
  const sev = issue.severity === "error" ? "error" : issue.severity === "warning" ? "warning" : "note";
  const jumpKey = issue.state || (issue.provinces && issue.provinces[0]) || "";
  const jumpKind = issue.state ? "state" : "province";
  return `<div class="issue ${sev}">
    <div>${esc(issue.what)}</div>
    <div class="row" style="margin-top:5px">
      ${hasFix ? `<button type="button" class="small main" data-revfix="${idx}">${esc(b.label || "Fix it")}</button>` : ""}
      ${jumpKey ? `<button type="button" class="small" data-revjump="${esc(jumpKey)}" data-revjkind="${jumpKind}">Jump on map</button>` : ""}
    </div>
  </div>`;
}

async function loadLazyDiff(rel, full = false) {
  const box = $("revDiffView");
  if (!box) return;
  box.innerHTML = `<div class="busy">Loading diff for ${esc(rel)}…</div>`;
  try {
    const url = `/api/edit/diff?file=${encodeURIComponent(rel)}${full ? "&full=1" : ""}`;
    const j = await getJSON(url);
    revDiffCache[rel + (full ? ":full" : "")] = j;
    renderDiffView(j);
  } catch (e) {
    box.innerHTML = `<div class="issue warning">${esc(e.message || "Could not load diff.")}</div>`;
  }
}

function renderDiffView(d) {
  const box = $("revDiffView");
  if (!box || !d) return;
  if (d.binary) {
    box.innerHTML = `<div class="bin-card" id="revBinCard">
      <div class="row"><b>${esc(d.rel)}</b> <span class="pill accent">Binary (${esc(d.kind)})</span>${d.deleted ? `<span class="pill danger">Deleted</span>` : ""}</div>
      <div>${esc(d.summary)}</div>
      <div class="sub">Binary files cannot be shown as line-by-line text diffs. A full backup copy is stored automatically before saving.</div>
    </div>`;
    return;
  }
  let h = `<div class="sec-card">
    <div class="row">
      <b class="grow"><code>${esc(d.rel)}</code></b>
      <span class="pill save">+${d.added_lines}</span>
      <span class="pill danger">-${d.removed_lines}</span>
      <a class="pill accent" href="/api/edit/diff?file=${encodeURIComponent(d.rel)}&download=1" download="${esc(d.rel.split("/").pop())}.patch">Download .patch</a>
    </div>`;
  if (d.copied_vanilla) {
    h += `<div class="note-box">Copied from base/vanilla file on first edit (${fmt(d.lines_before)} → ${fmt(d.lines_after)} lines). Showing only your changes against the base copy:</div>`;
  }
  h += `<div class="diff-box">${highlightPdxDiff(d.diff)}</div>`;
  if (d.truncated) {
    h += `<div class="row"><span class="sub">Showing first ${d.shown_lines} of ${d.total_lines} diff lines.</span>
      <button type="button" class="small" id="revExpandDiff">Expand full diff</button></div>`;
  }
  h += `</div>`;
  box.innerHTML = h;
  if ($("revExpandDiff")) $("revExpandDiff").onclick = () => loadLazyDiff(d.rel, true);
}

export async function renderReviewWorkspace() {
  const body = $("revBody"), foot = $("revFooter");
  if (!body || !foot || !S.D) return;
  const tok = ++revTok;
  const editable = S.ES ? S.ES.editable : false;
  const curEdits = (S.ES && S.ES.edits) || [];

  if ($("revAgainst")) {
    $("revAgainst").innerHTML = againstOptions();
    $("revAgainst").hidden = revMapMode !== "compare";
  }

  // Synchronously update footer & clear stale preview when pending queue is empty so no post-save desync occurs
  if (!curEdits.length) {
    S.reviewPreview = null;
    drawReviewMap();
    foot.innerHTML = `
      <span class="sub">Nothing pending to save</span>
      <div class="row">
        <button type="button" id="revBackMap">Back to Map</button>
        <button type="button" id="edSave" class="save-btn" disabled>Save to mod</button>
      </div>`;
    if ($("revBackMap")) $("revBackMap").onclick = () => setWorkspace("map");
  }
  body.innerHTML = `<div class="busy">Checking pending changes…</div>`;
  const [prev, bks] = await Promise.all([
    editable ? getJSON("/api/edit/preview").catch((e) => ({ error: e.message })) : Promise.resolve(null),
    getJSON("/api/backups").catch(() => ({ backups: [] })),
  ]);
  if (tok !== revTok) return;
  S.reviewPreview = prev && !prev.error ? prev : null;
  revBackups = (bks && bks.backups) || [];
  revFixes = [];
  revFixGroups = [];
  drawReviewMap();

  const edits = (S.ES && S.ES.edits) || [];
  const redos = (S.ES && S.ES.redo_list) || [];
  let h = "";

  if (!editable) {
    h += `<div class="issue warning">${esc((S.ES && S.ES.why) || "This mod is read-only. Create a Safe Copy from the Mod Switcher to edit it.")}</div>`;
  }

  // 1. Change Stack
  h += `<div class="sec-card"><h3>1. Change Stack <span class="pill accent">${edits.length} pending</span></h3>`;
  if (!edits.length && !redos.length) {
    h += `<div class="sub">No edits queued yet. Make edits in 1. Map or 2. Data — nothing touches disk until you click Save to mod.</div>`;
  } else {
    h += edits.map((e, n) => `<div class="edit-item row">
      <span class="grow"><b>${n + 1}.</b> ${esc(e.what)}${e.notes && e.notes.length ? `<div class="sub">${e.notes.map(esc).join("<br>")}</div>` : ""}</span>
      ${n < edits.length - 1 ? `<button type="button" class="small" data-rjump="${n + 1}">Go back to here</button>` : ""}
    </div>`).join("");
    if (redos.length) {
      h += `<div class="sub">Undone (Redo brings them back):</div>` + redos.map((w, n) => `<div class="edit-item undone row">
        <span class="grow"><b>${edits.length + n + 1}.</b> ${esc(w)}</span>
        <button type="button" class="small" data-rjump="${edits.length + n + 1}">Bring back to here</button>
      </div>`).join("");
    }
    h += `<div class="row end">
      ${edits.length ? `<button type="button" class="small" data-rjump="0">Undo all</button>` : ""}
      <button type="button" class="small danger-btn" id="revDiscard"${edits.length ? "" : " disabled"}>Throw away all…</button>
    </div>`;
  }
  h += `</div>`;

  // 2. Deterministic Validator
  if (S.reviewPreview) {
    const newProbs = S.reviewPreview.new_problems || [];
    const fixedProbs = S.reviewPreview.fixed_problems || [];
    const preProbs = S.reviewPreview.pre_existing_problems || [];
    h += `<div class="sec-card"><h3>2. Validator — Caused by your changes <span class="pill ${newProbs.length ? "warn" : "save"}">${newProbs.length}</span></h3>`;
    if (!newProbs.length) h += `<div class="sub">No new problems caused by your changes.</div>`;
    else h += fixAllBarHtml(newProbs) + newProbs.map((i) => problemCardHtml(i, true)).join("");
    if (fixedProbs.length) {
      h += `<div class="sub"><b>Fixed by your changes (${fixedProbs.length}):</b> ${fixedProbs.slice(0, 5).map((i) => esc(i.what)).join(" · ")}</div>`;
    }
    if (preProbs.length) {
      h += `<details><summary>Pre-existing mod issues (${preProbs.length})</summary>
        <div class="edbox" style="margin-top:6px">${fixAllBarHtml(preProbs)}${preProbs.slice(0, 30).map((i) => problemCardHtml(i, true)).join("")}${preProbs.length > 30 ? `<div class="sub">… and ${preProbs.length - 30} more.</div>` : ""}</div>
      </details>`;
    }
    h += `</div>`;

    // 3. Files & Lazy Diff Preview
    const files = S.reviewPreview.files || [];
    h += `<div class="sec-card"><h3>3. Files &amp; Lazy Diff Preview <span class="pill">${files.length} file(s)</span></h3>`;
    if (!files.length) {
      h += `<div class="sub">No files will be modified yet.</div>`;
    } else {
      h += `<div class="edbox">${files.map((f) => `<div class="row">
        <button type="button" class="small${revOpenFile === f.rel ? " primary" : ""} grow" style="justify-content:flex-start" data-rdiff="${esc(f.rel)}">
          <code>${esc(f.rel)}</code>
        </button>
        ${f.binary ? `<span class="pill accent">Binary</span>` : f.copied_vanilla ? `<span class="pill">Copied base</span>` : f.created ? `<span class="pill save">New</span>` : `<span class="pill">Modified</span>`}
      </div>`).join("")}</div>`;
      h += `<div id="revDiffView"><div class="sub">Click any file above to inspect its lazy unified diff or binary summary card.</div></div>`;
    }
    h += `</div>`;
  }

  // Quick Share & Testing Bar (always visible above Backup History)
  const hasChecklistSource = edits.length > 0 || revBackups.length > 0;
  h += `<div class="sec-card">
    <div class="row">
      <button type="button" class="small" id="revTestCard"${hasChecklistSource ? "" : " disabled"} title="${hasChecklistSource ? "Generate an in-game Victoria 3 verification checklist" : "Make or save an edit first to generate a test checklist"}">Generate Test Checklist</button>
      <button type="button" class="small" id="revDiscordLog">Copy Discord Changelog</button>
      <button type="button" class="small" id="revOpenBackupDir">Open backup folder</button>
    </div>
  </div>`;

  // 4. Last Save & Strict LIFO Backup History
  h += `<details id="revBackupsDetails"${!edits.length && revBackups.length ? " open" : ""}>
    <summary><b>Backup History (Strict LIFO Rollback — ${revBackups.length} backup(s))</b></summary>
    <div class="sec-card" style="margin-top:6px">
      ${revBackups.length ? revBackups.map((b, idx) => `<div class="edit-item row">
        <span class="grow"><b>${esc(b.saved)}</b> · ${b.edits} edit(s) · ${esc((b.files || []).slice(0, 3).join(", "))}${(b.files || []).length > 3 ? "…" : ""}</span>
        <button type="button" class="small ${idx === 0 ? "danger-btn" : ""}" data-lifoundo="${idx}"${idx === 0 && !edits.length ? "" : " disabled"} title="${idx === 0 ? "Restore files from this backup" : "Strict LIFO: undo newer backups first"}">${idx === 0 ? "Undo this save…" : "Older (LIFO locked)"}</button>
      </div>`).join("") : `<div class="sub">No saved backups recorded for this mod yet.</div>`}
    </div>
  </details>`;

  body.innerHTML = h;

  // Footer with SOLE green Save to mod button (or amber Save anyway on new errors)
  const newErrs = (S.reviewPreview && S.reviewPreview.new_problems || []).filter((i) => i.severity === "error");
  const canSave = editable && edits.length > 0 && !S.inFlight;
  foot.innerHTML = `
    <span class="sub">${edits.length ? `${edits.length} pending edit(s) · atomic backup created before writing` : "Nothing pending to save"}</span>
    <div class="row">
      <button type="button" id="revBackMap">Back to Map</button>
      <button type="button" id="edSave" class="${newErrs.length ? "warn-btn" : "save-btn"}"${canSave ? "" : " disabled"}>${newErrs.length ? "Save anyway" : "Save to mod"}</button>
    </div>`;

  // Wire interactions (editSend emits edit:refresh which triggers one renderReviewWorkspace cleanly)
  body.querySelectorAll("[data-rjump]").forEach((b) => {
    b.onclick = () => editSend("jump", { to: +b.dataset.rjump });
  });
  if ($("revDiscard")) {
    $("revDiscard").onclick = async () => {
      const n = edits.length;
      if (await askFirst({ title: `Throw away ${n} edit(s)?`, text: "All pending edits will be discarded. Your mod's files on disk are not touched.", undo: "cannot", ok: `Throw away ${n} edit(s)`, danger: true })) {
        await editSend("discard");
      }
    };
  }
  body.querySelectorAll("[data-revfixgrp]").forEach((b) => {
    b.onclick = async () => {
      const items = revFixGroups[+b.dataset.revfixgrp];
      if (!items || !items.length) return;
      await editSend("op", { op: { op: "fix", fixes: items } });
    };
  });
  body.querySelectorAll("[data-revfix]").forEach((b) => {
    b.onclick = async () => {
      const btnSpec = revFixes[+b.dataset.revfix];
      if (!btnSpec) return;
      if (btnSpec.choice === "pops") {
        const owners = (btnSpec.owners || []).slice().sort();
        const buttons = owners.map((t) => ({ id: "to:" + t, label: `Give to ${t}`, cls: "main" }))
          .concat([{ id: "to:", label: "Remove pops", cls: "danger" }, { id: "cancel", label: "Cancel" }]);
        const picked = await askChoice({
          title: `Resolve orphan pops (${btnSpec.tag})`,
          html: `<p><b>${esc(btnSpec.tag)}</b> has ${fmt(btnSpec.people || 0)} people in <code>${esc(btnSpec.state)}</code> but owns no provinces there. Choose what to do:</p>`,
          buttons,
          focus: buttons[0].id,
        });
        if (!picked || picked === "cancel") return;
        const to = picked.slice(3);
        await editSend("op", { op: { op: "fix", fixes: [{ fix: "pops", state: btnSpec.state, tag: btnSpec.tag, to }] } });
        return;
      }
      if (!btnSpec.item) return;
      await editSend("op", { op: { op: "fix", fixes: [btnSpec.item] } });
    };
  });
  body.querySelectorAll("[data-revjump]").forEach((b) => {
    b.onclick = async () => {
      const key = b.dataset.revjump, kind = b.dataset.revjkind;
      await setWorkspace("map");
      if (kind === "state") {
        const si = S.D.states.findIndex((s) => s.key === key);
        if (si >= 0) {
          selectState(si);
          if (S.editOn && S.selMask) {
            S.editSel.clear();
            waterSel.clear();
            for (let i = 0; i < S.D.provinces.length; i++) {
              if (!S.selMask[i]) continue;
              if (S.D.ptype[i] === 0) S.editSel.add(i);
              else waterSel.add(S.D.provinces[i]);
            }
            editPanel();
          }
          zoomToMask(S.selMask, 6);
        }
      } else {
        const pi = pIndex(key);
        if (pi >= 0) {
          const m = new Uint8Array(S.D.provinces.length + 1); m[pi] = 1;
          S.selState = -1; S.selMask = m; rebuildSelection();
          if (S.editOn) {
            S.editSel.clear();
            waterSel.clear();
            if (S.D.ptype[pi] === 0) S.editSel.add(pi);
            else waterSel.add(S.D.provinces[pi]);
            editPanel();
          }
          zoomToMask(m, 10);
        }
      }
    };
  });
  body.querySelectorAll("[data-rdiff]").forEach((b) => {
    b.onclick = () => {
      revOpenFile = b.dataset.rdiff;
      body.querySelectorAll("[data-rdiff]").forEach((x) => x.classList.toggle("primary", x === b));
      loadLazyDiff(revOpenFile, false);
    };
  });
  if ($("revTestCard")) {
    $("revTestCard").onclick = async () => {
      try {
        const j = await getJSON("/api/edit/test_card");
        openModal("In-Game Test Checklist", "Saved as " + j.file, j.text);
      } catch (e) {
        showMessage({ title: "Could not write test checklist", text: e.message });
      }
    };
  }
  if ($("revDiscordLog")) {
    $("revDiscordLog").onclick = async () => {
      try {
        const j = await getJSON("/api/edit/changelog");
        await navigator.clipboard.writeText(j.text || "").catch(() => {});
        openModal("Discord Changelog", "Copied to clipboard (ready to paste in Discord).", j.text);
      } catch (e) {
        showMessage({ title: "Could not build changelog", text: e.message });
      }
    };
  }
  if ($("revOpenBackupDir")) {
    $("revOpenBackupDir").onclick = async () => {
      const j = await postJSON("/api/backups/open_folder", {}).catch((e) => ({ error: e.message }));
      if (j.error) showMessage({ title: "Backup folder", text: j.error });
      else if (!j.opened) showMessage({ title: "Backup folder", text: `Backups are stored in: ${j.path}` });
    };
  }
  body.querySelectorAll("[data-lifoundo='0']").forEach((b) => {
    b.onclick = async () => {
      if (await askFirst({ title: "Undo the most recent save?", text: "Restores all files from the newest backup in strict LIFO order.", ok: "Undo this save", danger: true })) {
        await editSend("undo-save");
      }
    };
  });
  if ($("revBackMap")) $("revBackMap").onclick = () => setWorkspace("map");
  if ($("edSave")) {
    $("edSave").onclick = async () => {
      const res = await editSend("save", {}, {
        onError: async (msg) => {
          if (msg && msg.toLowerCase().includes("changed on disk")) {
            if (await askFirst({ title: "External file edit detected", text: `${msg}\n\nOverwrite anyway? (A backup of the current disk file is still saved first.)`, ok: "Save anyway", danger: true })) {
              await editSend("save", { force: true });
            }
          } else {
            await showMessage({ title: "Save failed", text: msg || "Could not save edits." });
          }
        },
      });
      if (res) { revDiffCache = {}; revOpenFile = null; }
    };
  }
}

export function setup() {
  if ($("revModePending")) {
    $("revModePending").onclick = () => {
      revMapMode = "pending";
      $("revModePending").classList.add("primary");
      $("revModeCompare").classList.remove("primary");
      if ($("revAgainst")) $("revAgainst").hidden = true;
      drawReviewMap();
    };
  }
  if ($("revModeCompare")) {
    $("revModeCompare").onclick = () => {
      revMapMode = "compare";
      $("revModeCompare").classList.add("primary");
      $("revModePending").classList.remove("primary");
      if ($("revAgainst")) { $("revAgainst").innerHTML = againstOptions(); $("revAgainst").hidden = false; }
      loadCompareData();
    };
  }
  if ($("revAgainst")) {
    $("revAgainst").onchange = (ev) => { S.against = ev.target.value; loadCompareData(); };
  }
  onEvent("workspace:changed", (ws) => {
    if (ws === "review") requestAnimationFrame(() => renderReviewWorkspace());
  });
  onEvent("edit:refresh", () => {
    revDiffCache = {};
    if (S.workspace === "review") renderReviewWorkspace();
  });
  onEvent("project:reset", () => {
    revDiffCache = {};
    revOpenFile = null;
    revCompare = null;
    revBackups = [];
  });
  window.addEventListener("resize", () => {
    if (S.workspace === "review") drawReviewMap();
  });
}
