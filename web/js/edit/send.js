import { S } from "../core/store.js";
import { emit } from "../core/bus.js";
import { JSON_POST, esc } from "../core/dom.js";
import { applyPmapPatch, loadProvinceMap, status } from "../map/load.js";
import { getJSON } from "../core/api.js";
import { rebuildProvLookup } from "../core/mapdata.js";
import { patchModeProvinces, patchModeRects, render } from "../map/draw.js";
import { initBorders, invalidateBorderProvinces, invalidateBorderRects } from "../map/borders.js";
import { scheduleLabelAnchors } from "../map/labels.js";
import { rebuildSelection } from "../map/selection.js";
import { draw, fitView } from "../map/view.js";
import { loadTowns } from "../view/terrain.js";
import { editLabel } from "./edit.js";
import { editPanel } from "./panel.js";
import { showMessage } from "../app/dialog.js";
import { setWorkspace, updateTopBarEdits } from "../app/shell.js";
// Send one action on the list of waiting edits ("op" with {op}, "undo", "redo", "save" ...) and bring the
// page up to date. Serializes concurrent calls in a FIFO queue so rapid gestures never drop silently.
const _sendQueue = [];

export function editSend(action, body, opts = {}) {
  return new Promise((resolve) => {
    _sendQueue.push({ action, body, opts, resolve });
    if (!S.inFlight) _drainSendQueue();
  });
}

async function _drainSendQueue() {
  if (S.inFlight || !_sendQueue.length) return;
  const item = _sendQueue.shift();
  const res = await _runOneEditSend(item.action, item.body, item.opts);
  item.resolve(res);
  if (_sendQueue.length) _drainSendQueue();
}

async function _runOneEditSend(action, body, opts = {}) {
  S.inFlight = true;
  updateTopBarEdits();
  status(`<span class="busy">Working…</span>`);
  let released = false;
  const release = () => {
    if (!released) {
      released = true;
      S.inFlight = false;
      updateTopBarEdits();
    }
  };
  try {
    let r, j;
    try {
      r = await fetch("/api/edit/" + action, { method: "POST", headers: JSON_POST, body: JSON.stringify(body || {}) });
      j = await r.json().catch(() => ({ error: "The editor didn't answer." }));
    } catch (netErr) {
      const msg = (netErr && netErr.message) || "Lost connection to the Map Editor server.";
      release();
      if (opts.onError) { opts.onError(msg); }
      else { await showMessage({ title: "Could not complete action", text: msg }); }
      status(`<span class="problem">${esc(msg)}</span>`);
      return null;
    }
    if (!r.ok) {
      release();
      if (opts.onError) { opts.onError(j.error, j); status(""); return null; }
      S.editMsg = j.error;
      if (S.workspace === "map") editPanel();
      else await showMessage({ title: "Edit could not be applied", text: j.error || "Unknown error" });
      status(`<span class="problem">${esc(j.error)}</span>`);
      return null;
    }
    S.ES = j.status; S.editMsg = ""; S.editRev++;
    const prevLen = S.D && S.D.provinces ? S.D.provinces.length : 0;
    const oldState = S.D && S.D.pstate ? S.D.pstate : null;
    const oldOwner = S.D && S.D.powner ? S.D.powner : null;
    const oldType = S.D && S.D.ptype ? S.D.ptype : null;
    const oldNames = S.D && S.D.states
      ? S.D.states.map((s) => `${s.key}:${s.name}:${s.city || ""}`).join("|")
        + "||" + (S.D.countries || []).map((c) => `${c.tag}:${c.name}`).join("|")
      : "";
    S.D = Object.assign(S.D, j.data);
    if (S.D.provinces.length !== prevLen) rebuildProvLookup();

    const newNames = S.D && S.D.states
      ? S.D.states.map((s) => `${s.key}:${s.name}:${s.city || ""}`).join("|")
        + "||" + (S.D.countries || []).map((c) => `${c.tag}:${c.name}`).join("|")
      : "";
    const namesChanged = oldNames !== newNames;

    // Compute which provinces changed state/owner/type so Layer 1 & Layer 3 can patch incrementally
    const changedProvs = [];
    if (oldState && oldOwner && oldType) {
      const N = S.D.provinces.length;
      for (let i = 0; i < N; i++) {
        if (i >= oldState.length || S.D.pstate[i] !== oldState[i] || S.D.powner[i] !== oldOwner[i] || S.D.ptype[i] !== oldType[i]) {
          changedProvs.push(i);
        }
      }
    }
    emit("edit:applied", Object.assign({}, j, { action, changedProvs }));

    let pmapPatched = null;
    let fullPmapReload = false;
    if (S.D.pmap_rev !== S.pmapRev) {
      status(`<span class="busy">Updating provinces…</span>`);
      const patch = await getJSON("/api/edit/pmap_patch?since=" + encodeURIComponent(S.pmapRev ?? -1)).catch(() => ({ full: true }));
      pmapPatched = applyPmapPatch(patch);
      if (!pmapPatched) {
        status(`<span class="busy">Redrawing the provinces…</span>`);
        await loadProvinceMap();
        fullPmapReload = true;
      }
      emit("provinces:changed", Object.assign({}, j, { patch: pmapPatched, full: fullPmapReload }));
    }
    // Update map canvas & borders BEFORE emitting edit:refresh so Workspace 2/3 mini-maps read fresh dimensions
    if (fullPmapReload) {
      const dimsChanged = !S.modeCanvas || S.modeCanvas.width !== S.W || S.modeCanvas.height !== S.H;
      if (dimsChanged) {
        S.modeCanvas = new OffscreenCanvas(S.W, S.H);
        try { if (S.HILLSHADE && S.HILLSHADE.close) S.HILLSHADE.close(); } catch (e) {}
        try { if (S.SHORELINE && S.SHORELINE.close) S.SHORELINE.close(); } catch (e) {}
        try { if (S.TERR && S.TERR.bitmap && S.TERR.bitmap.close) S.TERR.bitmap.close(); } catch (e) {}
        S.HILLSHADE = null;
        S.SHORELINE = null;
        S.TERR = null;
        S.TOWNS = null;
        loadTowns().then(() => { if (S.W) draw(); }).catch(() => {});
        fitView();
      }
      rebuildSelection();
      initBorders();
      render();
    } else {
      const hasRects = !!(pmapPatched && pmapPatched.rects.length);
      const hasProvs = changedProvs.length > 0;
      if (hasRects) invalidateBorderRects(pmapPatched.rects);
      if (hasProvs) invalidateBorderProvinces(changedProvs);
      if (S.mode === "changes" || S.mode === "lens" || S.mode === "population") {
        render();
      } else if (hasRects || hasProvs) {
        if (hasRects) patchModeRects(pmapPatched.rects);
        if (hasProvs) patchModeProvinces(changedProvs);
      } else {
        patchModeProvinces([]);
      }
    }
    // Release S.inFlight BEFORE emitting edit:refresh so listeners (e.g. review.js) render settled states
    release();
    emit("edit:refresh", j);
    if (fullPmapReload || (pmapPatched && pmapPatched.rects.length) || changedProvs.length || namesChanged) {
      scheduleLabelAnchors();
    }
    editLabel();
    updateTopBarEdits();
    if (opts.onSuccess) {
      opts.onSuccess(j);
      status(`<span>${S.ES.edits.length} pending edit(s).</span>`);
      return j;
    }
    if (S.workspace === "map") editPanel();
    emit("edit:after", j);
    status(`<span>${action === "save" ? "Saved to mod." : action === "undo-save" ? "Last save undone." : "Queued."}</span><span>${S.ES.edits.length} pending edit(s).</span>`);
    return j;
  } finally {
    release();
  }
}
export async function reviewPanel() {
  S.editView = "edit";
  await setWorkspace("review");
}
