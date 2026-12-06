import { $ } from "../core/dom.js";
// a hand-set share of pops and buildings for move, give and new state
export function popsCustomHtml(name) {
  return `<div class="rt-row"><label><input type="radio" name="${name}" value="custom"> Set the share by hand:</label>
    <input aria-label="Percent of the pops" type="text" id="${name}P" placeholder="e.g. 30" style="width:52px" title="Percent of the old owner's pops in that state that go"> % of the pops,
    <input aria-label="Percent of the building levels" type="text" id="${name}B" placeholder="e.g. 30" style="width:52px" title="Percent of the old owner's building levels in that state that go"> % of the buildings</div>
    <div class="sub" style="margin:-2px 0 4px 22px">A share of the old owner's people and building levels in that state. Leave a box empty to keep that one in proportion.</div>`;
}
// typing a share picks the "by hand" choice
export function popsCustomWire(name) {
  [name + "P", name + "B"].forEach((id) => { const el = $(id); if (el) el.oninput = () => { document.querySelector(`input[name=${name}][value=custom]`).checked = true; }; });
}
export function popsShares(name, pops) {
  if (pops !== "custom") return {};
  const v = (id) => ($(id).value || "").trim().replace("%", "").replace(",", ".");
  return { pop_share: v(name + "P"), building_share: v(name + "B") };
}
