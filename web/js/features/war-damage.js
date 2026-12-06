import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { esc } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { registerBox } from "../edit/boxes.js";
import { editSend } from "../edit/send.js";
import { getJSON } from "../core/api.js";
export async function loadDamage() {
  if (S.dmgLoading) return;  // one request at a time: every panel redraw would otherwise ask again
  S.dmgLoading = getJSON("/api/edit/damage").catch(() => null);
  const rev = S.editRev;
  const j = await S.dmgLoading;
  S.dmgLoading = null;
  if (rev !== S.editRev) return loadDamage();  // an edit landed meanwhile: ask again
  S.DMG = j && j.missing ? j.missing : [];
  refreshBox("war-damage");
}
export function damageHtml() {
  let h = `<div class="edbox">`;
  if (!S.DMG) { loadDamage(); return h + `<div class="busy">Checking…</div></div>`; }
  if (!S.DMG.length) return h + `<div class="sub">Every owner in a war-damaged state has its own war damage.</div></div>`;
  h += `<div class="sub">${S.DMG.length} owner(s) in war-damaged states have none of their own. Some may be on purpose (a country that wasn't in the war), so check before adding:</div>`;
  const by = new Map();
  for (const m of S.DMG) { if (!by.has(m.state)) by.set(m.state, []); by.get(m.state).push(m); }
  h += `<div style="max-height:220px;overflow:auto">` + [...by.entries()].map(([k, ms]) => `<div class="rt-row" style="margin:3px 0"><span style="flex:1">${esc(ms[0].name)}: ${ms.map((m) => esc(m.tag)).join(", ")} get ${ms[0].value} (from ${esc(ms[0].from)})</span><button data-dmg="${esc(k)}">Add</button></div>`).join("") + `</div>`;
  return h + `<div class="row" style="margin-top:6px"><button id="edDmgFix" class="main">Add all ${by.size}</button></div></div>`;
}
function damageWire(on) {
  on("edDmgFix", () => editSend("op", { op: { op: "war_damage_fix" } }).then((j) => { if (j) { S.DMG = null; editPanel(); } }));
  document.querySelectorAll("[data-dmg]").forEach((b) => (b.onclick = () => editSend("op", { op: { op: "war_damage_fix", states: [b.dataset.dmg] } }).then((j) => { if (j) { S.DMG = null; editPanel(); } })));
}
// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "war-damage", tab: "borders", order: 170, title: "War damage", help: "Owners in war-damaged states that have no war damage of their own.", guide: "g-damage",
    html: damageHtml, wire: damageWire });
  onEvent("edit:refresh", () => { S.DMG = null; });
  S.DMG = null; S.dmgLoading = null; S.editRev = 0;  // owners in war-damaged states with no war damage line of their own
}
