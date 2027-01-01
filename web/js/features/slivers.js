import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { status } from "../map/load.js";
import { editMask } from "../edit/edit.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { stateName } from "../core/mapdata.js";
import { registerBox } from "../edit/boxes.js";
import { errorAnswer, postJSON } from "../core/api.js";
// ---------- Archipelago-Safe Map Hygiene & Tiny Province (Sliver) Tidy ----------

function hygieneGroupHtml(title, badgeCls, items, allowRepair, emptyText) {
  let h = `<div class="sec-card"><h3>${esc(title)} <span class="pill ${badgeCls}">${items.length}</span></h3>`;
  if (!items.length) return h + `<div class="sub">${esc(emptyText)}</div></div>`;
  h += items.slice(0, 20).map((r) => `<div class="rt-row">
    <span class="grow"><b>${esc(r.province)}</b> · ${esc(r.state_name)} <span class="sub">(${r.pieces} pieces, ${r.extra_px} stray px)</span></span>
    ${allowRepair && r.can_repair ? `<button type="button" class="small main" data-hygfix="${esc(r.province)}">Fix it</button>` : ""}
  </div>`).join("");
  if (items.length > 20) h += `<div class="sub">… and ${items.length - 20} more.</div>`;
  if (allowRepair && items.some((r) => r.can_repair)) {
    h += `<div class="row"><button type="button" class="small primary" data-hygfixall="${esc(title)}">Repair all safe landlocked</button></div>`;
  }
  return h + `</div>`;
}

export function sliverHtml() {
  const where = S.editSel.size ? `the ${S.editSel.size} selected province(s)` : "the whole map";
  let h = `<div class="edbox">
    <div class="row">
      <button type="button" id="edHygieneScan" class="primary">Scan Map Hygiene (${S.editSel.size ? "selected" : "whole map"})</button>
    </div>`;
  if (S.HYGIENE) {
    h += hygieneGroupHtml(
      "Newly fragmented vs base",
      S.HYGIENE.newly_fragmented.length ? "danger" : "save",
      S.HYGIENE.newly_fragmented,
      true,
      "None newly fragmented by your edits."
    );
    h += hygieneGroupHtml(
      "Landlocked stray fragments",
      S.HYGIENE.landlocked_stray.length ? "warn" : "save",
      S.HYGIENE.landlocked_stray,
      true,
      "No repairable landlocked stray pieces found."
    );
    h += hygieneGroupHtml(
      "Coastal / offshore archipelagos (info only)",
      "accent",
      S.HYGIENE.coastal_archipelago,
      false,
      "No coastal archipelago provinces in scope. Coastal islands are never auto-repaired."
    );
  }
  h += `<div class="rt-row">Slivers ≤ <input aria-label="Largest size in pixels" type="number" id="edSliverMax" min="1" max="200" value="${S.sliverMax}" style="width:56px"> px in ${where} <button type="button" id="edSliverFind">Find</button></div>`;
  if (S.SLIV && S.SLIV.max === S.sliverMax && S.SLIV.where === where) {
    const kept = Object.entries(S.SLIV.kept).filter(([, n]) => n).map(([k, n]) => `${n} ${esc(k)}`).join(", ");
    h += `<div class="sub">${S.SLIV.found.length ? `${S.SLIV.found.length} can be merged into a same-state, same-owner neighbour: ${S.SLIV.found.slice(0, 8).map((f) => `${esc(f.province)} (${f.px} px, ${esc(stateName(f.state))})`).join(", ")}${S.SLIV.found.length > 8 ? " …" : ""}.` : "None to merge."}${kept ? ` Left alone: ${kept}.` : ""}</div>`;
    if (S.SLIV.found.length) h += `<div class="row"><button type="button" id="edSliverGo" class="main">Merge</button><button type="button" id="edSliverShow">Select them</button></div>`;
  }
  return h + `</div>`;
}

export function sliverWire(on) {
  const scope = () => (S.editSel.size ? [...S.editSel].filter((i) => S.D.ptype[i] === 0).map((i) => S.D.provinces[i]) : null);

  on("edHygieneScan", async () => {
    status(`<span class="busy">Scanning map hygiene…</span>`);
    const j = await postJSON("/api/hygiene", { provinces: scope() }).catch(errorAnswer);
    S.HYGIENE = j && j.newly_fragmented ? j : null;
    if (!S.HYGIENE) S.editMsg = (j && j.error) || "Could not scan map hygiene.";
    status(`<span>Map hygiene scan done.</span>`);
    editPanel();
  });

  document.querySelectorAll("[data-hygfix]").forEach((b) => {
    b.onclick = () => {
      S.HYGIENE = null;
      editSend("op", { op: { op: "fix", fixes: [{ fix: "pieces", province: b.dataset.hygfix }] } });
    };
  });
  document.querySelectorAll("[data-hygfixall]").forEach((b) => {
    b.onclick = () => {
      if (!S.HYGIENE) return;
      const group = b.dataset.hygfixall.startsWith("Newly") ? S.HYGIENE.newly_fragmented : S.HYGIENE.landlocked_stray;
      const fixes = group.filter((r) => r.can_repair).map((r) => ({ fix: "pieces", province: r.province }));
      if (!fixes.length) return;
      S.HYGIENE = null;
      editSend("op", { op: { op: "fix", fixes } });
    };
  });

  const s = $("edSliverMax"); if (s) s.onchange = () => { const v = +s.value; if (v >= 1 && v <= 200) { S.sliverMax = v; editPanel(); } };
  on("edSliverFind", async () => {
    const where = S.editSel.size ? `the ${S.editSel.size} selected province(s)` : "the whole map";
    status(`<span class="busy">Looking for tiny provinces…</span>`);
    const j = await postJSON("/api/slivers", { max_px: S.sliverMax, provinces: scope() }).catch(errorAnswer);
    S.SLIV = j && j.found ? { ...j, max: S.sliverMax, where } : null;
    if (!S.SLIV) S.editMsg = (j && j.error) || "Couldn't look for tiny provinces.";
    status(`<span>Done.</span>`);
    editPanel();
  });
  on("edSliverShow", () => {
    const idx = new Map(S.D.provinces.map((p, i) => [p, i]));
    S.editSel.clear(); for (const f of S.SLIV.found) if (idx.has(f.province)) S.editSel.add(idx.get(f.province));
    S.SLIV = null; editMask(); editPanel();
  });
  on("edSliverGo", () => {
    const sc = scope(); S.SLIV = null;
    editSend("op", { op: Object.assign({ op: "tidy_slivers", max_px: S.sliverMax }, sc ? { provinces: sc } : {}) });
  });
}

export function setup() {
  S.HYGIENE = null;
  registerBox({ id: "slivers", tab: "provinces", order: 50, title: "Map Hygiene & Slivers", help: "Archipelago-safe fragment scanner (same-state & same-owner landlocked repair only) and tiny sliver merger.", guide: "g-provincespage",
    html: sliverHtml, wire: sliverWire });
}
