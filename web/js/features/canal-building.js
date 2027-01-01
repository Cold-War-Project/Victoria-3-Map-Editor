import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, pretty } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { countryFromText, pickerHtml, stateFromText } from "../edit/picker.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { getJSON } from "../core/api.js";
// ---------- canal buildings ----------
// A canal opens for ships when its building is built: pick an existing canal building (or make one), the
// strait it opens, its model (a planned route), its state, whether it can be built in game, and whether
// it stands at the start (start-up history).
export async function loadCanalBuildings() { S.CB = await getJSON("/api/edit/canals").catch(() => null); }
export function canalBuildingHtml() {
  let h = "";
  if (!S.CB) { loadCanalBuildings().then(() => { refreshBox("canal-building"); }); return h + `<div class="busy">Loading…</div>`; }
  const b = S.CB.buildings.find((x) => x.key === S.cbSel);
  const routes = Object.keys(S.CB.routes || {}).filter((k) => k !== "_about");
  const arts = S.CB.straits.filter((k) => k.startsWith("canal_"));
  h += `<div class="rt-row">Building <select aria-label="Building" id="edCbKey" style="flex:1"><option value="">Pick one…</option>${S.CB.buildings.map((x) => `<option value="${esc(x.key)}"${x.key === S.cbSel ? " selected" : ""}>${esc(x.name || pretty(x.key))} (${esc(x.key)})</option>`).join("")}<option value="__new"${S.cbSel === "__new" ? " selected" : ""}>Make a new canal building…</option></select></div>`;
  if (!S.cbSel) return h + `<div class="sub">The building that opens a canal for ships once it's built. Pick one of the mod's canal buildings, or make a new one.</div>`;
  if (S.cbSel === "__new") h += `<div class="rt-row">Key <input aria-label="The new building's key" type="text" id="edCbNewKey" placeholder="building_st_lawrence_canal" style="flex:1;font-family:Consolas,monospace"></div>`;
  else h += `<div class="sub">Now: ${b.strait ? `opens <b>${esc(b.strait)}</b>` : "opens no strait"} · ${b.entity ? `model ${esc(b.entity)}` : "no model"} · ${b.buildable ? "can be built" : "can't be built in game"} · ${esc(b.file)}</div>`;
  h += `<div class="rt-row">Shown name <input aria-label="Name" type="text" id="edCbName" style="flex:1" value="${esc(b ? b.name : "")}" placeholder="e.g. Welland Canal"></div>
    <div class="rt-row">Opens <select aria-label="Canal" id="edCbStrait" style="flex:1"><option value="">${b && b.strait ? "keep " + esc(b.strait) : "no strait (an upgrade only)"}</option>${arts.map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join("")}</select></div>
    <div class="rt-row">Model <select aria-label="Model" id="edCbModel" style="flex:1"><option value="">${b && b.entity ? "keep " + esc(b.entity) : "none"}</option>${routes.map((k) => `<option value="${esc(k)}">${esc(k)} (${esc(S.CB.routes[k].model)})</option>`).join("")}</select></div>
    ${pickerHtml({ id: "edCbState", kind: "state", label: "The state it stands in", what: "the canal is in" })}
    <div class="rt-row"><label><input type="radio" name="edCbBuild" value="keep" checked> Keep who can build it as it is</label></div>
    <div class="rt-row"><label><input type="radio" name="edCbBuild" value="yes"> Can be built in game, by a country owning all of the state</label></div>
    <div class="rt-row"><label><input type="radio" name="edCbBuild" value="no"> Can't be built in game (only from start-up history)</label></div>
    <div class="rt-row"><label><input type="checkbox" id="edCbBuilt"> Stands at the start</label></div>
    ${pickerHtml({ id: "edCbCountry", kind: "country", label: "Owned at the start by", what: "that owns it at the start" })}
    <div class="sub">A building that stands at the start is written into the state's start-up building history.</div>
    <div class="row" style="margin-top:6px"><button id="edCbApply" class="main">Add building to change list</button></div>`;
  return h;
}
export function canalBuildingWire(on) {
  const sel = $("edCbKey"); if (sel) sel.onchange = () => { S.cbSel = sel.value; editPanel(); };
  on("edCbApply", () => {
    const op = { op: "canal_building" };
    if (S.cbSel === "__new") op.new = { key: $("edCbNewKey").value.trim() }; else op.building = S.cbSel;
    const st = stateFromText($("edCbState").value);
    if ($("edCbState").value.trim() && !st) { S.editMsg = "That state wasn't found: type its name or key, or Pick on map."; return editPanel(); }
    if (st) op.state = st.key;
    if ($("edCbName").value.trim()) op.name = $("edCbName").value.trim();
    if ($("edCbStrait").value) op.strait = $("edCbStrait").value;
    if ($("edCbModel").value) op.canal = $("edCbModel").value;
    const bm = document.querySelector("input[name=edCbBuild]:checked").value;
    if (bm !== "keep") { if (!st) { S.editMsg = "Pick the canal's state first, so the editor knows where it can be built."; return editPanel(); } op.buildable = bm === "yes"; }
    if ($("edCbBuilt").checked) {
      const c = countryFromText($("edCbCountry").value);
      if (!c) { S.editMsg = "Pick the country that owns it at the start."; return editPanel(); }
      op.built = { country: c.tag };
    }
    editSend("op", { op }).then((j) => { if (j) { S.CB = null; if (S.cbSel === "__new") S.cbSel = op.new.key; editPanel(); } });
  });
}
// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "canal-building", tab: "sea", order: 50, title: "Canal building", help: "The building that opens a canal once it is built.", guide: "g-canals",
    html: canalBuildingHtml, wire: canalBuildingWire });
  onEvent("edit:refresh", () => { S.CB = null; });
}
