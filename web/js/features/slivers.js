import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { status } from "../map/load.js";
import { editMask } from "../edit/edit.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { stateName } from "../core/mapdata.js";
import { registerBox } from "../edit/boxes.js";
import { errorAnswer, postJSON } from "../core/api.js";
export function sliverHtml() {
  const where = S.editSel.size ? `the ${S.editSel.size} selected province(s)` : "the whole map";
  let h = `<div class="rt-row">Provinces of <input aria-label="Largest size in pixels" type="number" id="edSliverMax" min="1" max="200" value="${S.sliverMax}" style="width:56px"> pixels or less, in ${where} <button id="edSliverFind">Find</button></div>`;
  if (S.SLIV && S.SLIV.max === S.sliverMax && S.SLIV.where === where) {
    const kept = Object.entries(S.SLIV.kept).filter(([, n]) => n).map(([k, n]) => `${n} ${esc(k)}`).join(", ");
    h += `<div class="sub">${S.SLIV.found.length ? `${S.SLIV.found.length} can be merged into a neighbour of the same state and owner: ${S.SLIV.found.slice(0, 8).map((f) => `${esc(f.province)} (${f.px} px, ${esc(stateName(f.state))})`).join(", ")}${S.SLIV.found.length > 8 ? " …" : ""}.` : "None to merge."}${kept ? ` Left alone: ${kept} (islands, slivers on a border with another owner, and city/port/farm/mine/wood provinces).` : ""}</div>`;
    if (S.SLIV.found.length) h += `<div class="row" style="margin-top:6px"><button id="edSliverGo" class="main">Merge</button><button id="edSliverShow">Select them</button></div>`;
  }
  return h;
}
export function sliverWire(on) {
  const s = $("edSliverMax"); if (s) s.onchange = () => { const v = +s.value; if (v >= 1 && v <= 200) { S.sliverMax = v; editPanel(); } };
  const scope = () => (S.editSel.size ? [...S.editSel].filter((i) => S.D.ptype[i] === 0).map((i) => S.D.provinces[i]) : null);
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

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "slivers", tab: "provinces", order: 50, title: "Tidy tiny provinces", help: "Find provinces of a few pixels and join them to a neighbour.", guide: "g-provincespage",
    html: sliverHtml, wire: sliverWire });
}
