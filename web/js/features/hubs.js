import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { editPanel, refreshBox } from "../edit/panel.js";
import { startPick } from "../edit/picks.js";
import { askFirst } from "../app/dialog.js";
import { registerBox } from "../edit/boxes.js";
import { registerPick } from "../edit/picks.js";
import { editSend } from "../edit/send.js";
export async function loadHub(key) {
  S.hubLoading = key;
  const r = await fetch("/api/edit/hubs?state=" + encodeURIComponent(key));
  const j = await r.json().catch(() => ({ error: "The editor didn't answer." }));
  S.hubLoading = null;
  if (!r.ok) { S.editMsg = j.error; return editPanel(); }
  if (!S.HUB || S.HUB.state !== key) S.hubFor = "default";
  S.HUB = j;
  if (S.hubFor !== "default" && S.hubFor !== "+new" && !S.HUB.variants.some((v) => v.suffix === S.hubFor)) S.hubFor = "default";
  refreshBox("hubs");
}
export function hubHtml() {
  if (!S.HUB.kinds.length) return `<div class="sub">${esc(S.HUB.name)} has no city, farm, mine, wood or port province yet. Set one with Locator first.</div>`;
  const v = S.HUB.variants.find((x) => x.suffix === S.hubFor);
  const opts = [`<option value="default"${S.hubFor === "default" ? " selected" : ""}>Default names</option>`]
    .concat(S.HUB.variants.map((x) => `<option value="${esc(x.suffix)}"${S.hubFor === x.suffix ? " selected" : ""}>${esc(x.suffix)} owners${x.team ? " (the game's script switches)" : ""}${x.culture ? "" : " (not a culture)"}</option>`))
    .concat([`<option value="+new"${S.hubFor === "+new" ? " selected" : ""}>Add names for another culture…</option>`]);
  let h = `<div class="rt-row">Names for <select aria-label="Names for" class="keep-order" id="edHubFor" style="flex:1">${opts.join("")}</select></div>`;
  if (S.hubFor === "+new") {
    h += `<div class="rt-row">Culture <input aria-label="Culture" type="text" id="edHubCulture" list="edHubCultures" placeholder="e.g. polish" style="flex:1"><button id="edHubPickC" title="Then click a province that country owns: its primary culture is filled in">Pick on map</button></div>
      <datalist id="edHubCultures">${S.HUB.cultures.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>`;
  }
  const cur = S.hubFor === "default" ? S.HUB.default : v ? v.names : {};
  h += S.HUB.kinds.map((k) => `<div class="rt-row"><span style="width:42px">${k}</span><input aria-label="${k} name" type="text" data-hubkind="${k}" value="${esc(cur[k] || "")}" placeholder="${esc(S.HUB.default[k] || S.HUB.name)}" style="flex:1"></div>`).join("");
  h += `<div class="sub">${S.hubFor === "default"
    ? "Shown for any owner that has no names of its own culture here."
    : "Shown when the owner of the state, or of its part of a split state, has this primary culture (CWP's rule: by culture, never by country). Empty boxes get the default name."}${S.hubFor !== "default" && v && v.team ? " The game's own naming script already switches to these names." : ""}</div>`;
  h += `<div class="row" style="margin-top:8px"><button id="edHubApply" class="main">Save the names</button>${v && v.removable ? `<button id="edHubRemove" class="danger">Remove…</button>` : ""}</div>`;
  return h;
}
// the Names part of the Towns section: the names of the selected state's city, port, farm, mine and wood
function hubBoxHtml(ctx) {
  const key = ctx.guessKey;
  if (!key || S.D.states.find((s) => s.key === key).sea) return `<div class="hint">Select a land state first: <b>Shift</b>+click one of its provinces on the map.</div>`;
  if (!S.HUB || S.HUB.state !== key) { if (S.hubLoading !== key) loadHub(key); return `<div class="busy">Reading the names…</div>`; }
  return hubHtml();
}
function hubBoxWire(on) {
  const hf = $("edHubFor");
  if (hf) hf.onchange = () => { S.hubFor = hf.value; refreshBox("hubs"); };
  on("edHubPickC", () => startPick("hubcountry", "Click a province owned by the country whose culture to use.", "edHubPickC"));
  on("edHubApply", async () => {
    let culture = S.hubFor === "default" ? null : S.hubFor;
    if (S.hubFor === "+new") {
      culture = ($("edHubCulture").value || "").trim().toLowerCase();
      if (!culture) { S.editMsg = "Type or pick the culture these names are for."; return editPanel(); }
    }
    const names = {};
    document.querySelectorAll("input[data-hubkind]").forEach((el) => { names[el.dataset.hubkind] = el.value.trim(); });
    const j = await editSend("op", { op: { op: "hub_names", state: S.HUB.state, culture, names } });
    if (j) { if (culture) S.hubFor = culture; await loadHub(S.HUB.state); }
  });
  on("edHubRemove", async () => {
    if (!(await askFirst({ title: `Remove ${S.HUB.name}'s ${S.hubFor} names?`, text: `The names ${S.HUB.name} shows when a ${S.hubFor} country owns it are taken out of the mod; the default names are shown instead.`, undo: "can", ok: "Remove the names", danger: true }))) return;
    const j = await editSend("op", { op: { op: "hub_names", state: S.HUB.state, culture: S.hubFor, remove: true } });
    if (j) { S.hubFor = "default"; await loadHub(S.HUB.state); }
  });
}
// the Pick button for a country whose culture to name the state for
function hubCountryPick(h) {
  S.editPick = null;
  const ow = S.D.powner[h.i], c = ow >= 0 ? S.D.countries[ow] : null;
  if (!c || !c.cultures || !c.cultures.length) { S.editMsg = "That province's owner has no primary culture in its country definition. Type the culture instead."; return editPanel(); }
  S.editMsg = c.cultures.length > 1 ? `${c.name} has more than one primary culture: ${c.cultures.join(", ")}. The first is filled in; change it if you like.` : "";
  editPanel(); $("edHubCulture").value = c.cultures[0];
}
// what this part of the page does when the page starts
export function setup() {
  registerPick("hubcountry", hubCountryPick);
  registerBox({ id: "hubs", order: 20, inside: "towns", title: "Names", html: hubBoxHtml, wire: hubBoxWire });
  // ---------- hub names (city/port/farm/mine/wood names) ----------
  S.HUB = null; S.hubFor = "default"; S.hubLoading = null;
  onEvent("edit:after", () => { if (S.HUB) loadHub(S.HUB.state); });  // names may have changed (undo, redo, save)
}
