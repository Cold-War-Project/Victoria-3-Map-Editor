import { S } from "../core/store.js";
import { $ } from "../core/dom.js";
import { status } from "../map/load.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { pCount } from "../core/mapdata.js";
// ---------- more provinces: cut the selected ones into pieces of about a chosen size ----------
export function moreProvEstimate() {
  pCount();
  let land = 0, cut = 0, after = 0, px = 0;
  for (const i of S.editSel) {
    if (S.D.ptype[i] !== 0) continue;
    land++; px += S.pCount[i];
    const k = Math.round(S.pCount[i] / S.pieceSize);
    if (S.pCount[i] >= 1.5 * S.pieceSize && k >= 2) { cut++; after += k; } else after++;
  }
  return { land, cut, after, avg: land ? Math.round(px / land) : 0 };
}
export function moreProvHtml() {
  let h = "";
  if (!S.editSel.size) return "";
  const e = moreProvEstimate();
  h += `<div class="rt-row">Pieces of about <input aria-label="Piece size in pixels" type="number" id="edPieceSize" min="4" step="5" value="${S.pieceSize}"> pixels</div>`;
  h += `<div class="sub">The ${e.land} selected land province(s) average ${e.avg} px. ${e.cut ? `${e.cut} of them get cut: ${e.land} provinces become about <b>${e.after}</b>.` : "None is big enough for that size (a province is only cut when it's at least 1.5 times the piece size)."} Each piece stays in its province's state, with the same owner and terrain; pops and buildings don't change.</div>`;
  h += `<div class="row" style="margin-top:6px"><button id="edMoreProv" class="main"${e.cut ? "" : " disabled"}>Cut into pieces</button></div>`;
  return h;
}
export function moreProvWire(on) {
  const s = $("edPieceSize");
  if (s) s.onchange = () => { const v = +s.value; if (v >= 4) { S.pieceSize = v; editPanel(); } };
  on("edMoreProv", () => {
    const ids = [...S.editSel].filter((i) => S.D.ptype[i] === 0).map((i) => S.D.provinces[i]);
    status(`<span class="busy">Cutting ${ids.length} province(s) into pieces…</span>`);
    editSend("op", { op: { op: "subdivide", provinces: ids, size: S.pieceSize } });
  });
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "more-provinces", tab: "provinces", order: 40, title: "More provinces", help: "Cut the selected area into smaller provinces, so a front line there moves in smaller steps.", guide: "g-provincespage", empty: "Select an area first: click provinces, or use Box or Lasso above.",
    html: moreProvHtml, wire: moreProvWire });
  S.pieceSize = 60;
  // tidy up tiny provinces (owner's pick 2026-12-05): merge slivers into a neighbour of the same state and owner
  S.sliverMax = 6; S.SLIV = null;
}
