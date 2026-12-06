import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
import { draw } from "../map/view.js";
import { provLabel } from "./shapes.js";
import { editPanel } from "../edit/panel.js";
import { editSend } from "../edit/send.js";
import { registerBox } from "../edit/boxes.js";
import { registerPick, startPick } from "../edit/picks.js";
import { ctx, view } from "../core/canvas.js";
import { getJSON } from "../core/api.js";
// ---------- a port for a state on the shore ----------
// One land state selected: the box shows its shore provinces and the seas they touch, suggests a port
// province (nearest the city), the sea its ships sail out into (touched most) and a spot for the port picture.
export async function loadPort(state, province, sea) {
  S.portLoading = state;
  const q = new URLSearchParams({ state });
  if (province) q.set("province", province);
  if (sea) q.set("sea", sea);
  if (S.portAt) q.set("at", S.portAt.join(","));
  const j = await getJSON("/api/edit/port?" + q).catch((e) => ({ error: e.message }));
  S.portLoading = null;
  if (j.error && S.portAt) S.portAt = null;
  S.PORT = Object.assign(j, { state: j.state || state });
  if (S.editOn && S.editView === "edit") { editPanel(); draw(); }
}
export function portHtml(key) {
  const s = key && S.D.states.find((x) => x.key === key);
  if (!s || s.sea) return "";
  let h = `<div class="edbox">`;
  if (!S.PORT || S.PORT.state !== key) {
    if (S.portLoading !== key) { S.portAt = null; loadPort(key); }
    return h + `<div class="busy">Looking at its shore…</div></div>`;
  }
  if (S.PORT.error) return h + `<div class="issue warning">${esc(S.PORT.error)}</div><div class="row"><button id="edPortAgain">Try again</button></div></div>`;
  const cur = S.PORT.current;
  h += `<div class="sub">Now: ${cur.port ? `port ${esc(provLabel(cur.port))}` : "no port"}, ${cur.naval_exit_id ? `naval exit ${cur.naval_exit_id}${cur.sea_name ? ` (${esc(cur.sea_name)})` : ""}` : "no naval exit"}.</div>`;
  if (!S.PORT.pick) return h + `<div class="sub">${esc(S.PORT.name)} doesn't touch any sea state, so it can't have a port. (A lake has to be made sea first, with Lake or sea.)</div></div>`;
  const pk = S.PORT.pick, coast = S.PORT.coast.find((c) => c.province === pk.province);
  h += `<div class="rt-row">Port province <select aria-label="Port province" class="keep-order" id="edPortProv" style="flex:1">${S.PORT.coast.map((c) => `<option value="${esc(c.province)}"${c.province === pk.province ? " selected" : ""}>${esc(provLabel(c.province))}, ${Math.round(c.dist)} px from the city</option>`).join("")}</select></div>
    <div class="rt-row">Ships sail out into <select aria-label="Ships sail into" class="keep-order" id="edPortSea" style="flex:1">${coast.seas.map((x) => `<option value="${esc(x.sea)}"${x.sea === pk.sea ? " selected" : ""}>${esc(x.name)} (${esc(x.key)}, id ${x.id})</option>`).join("")}</select></div>
    <div class="rt-row">Picture at <b style="flex:1">(${pk.at[0].toFixed(1)}, ${pk.at[1].toFixed(1)}), turned ${Math.round(pk.angle)}°</b><button id="edPortPick">Pick on map</button></div>
    <div class="sub">Suggested: the shore province nearest the state's city, and the sea it touches most.</div>
    <div class="row" style="margin-top:6px"><button id="edPortGo" class="main">${cur.port ? "Change its port" : "Give this shore state a port"}</button></div></div>`;
  return h;
}
export function portWire(on) {
  const pv = $("edPortProv"), sv = $("edPortSea");
  if (pv) pv.onchange = () => { S.portAt = null; loadPort(S.PORT.state, pv.value); };
  if (sv) sv.onchange = () => { S.portAt = null; loadPort(S.PORT.state, pv.value, sv.value); };
  on("edPortAgain", () => { S.portAt = null; loadPort(S.PORT.state); });
  on("edPortPick", () => startPick("portspot", "Click the spot in the port province, by the water, where the port picture should stand.", "edPortPick"));
  on("edPortGo", () => {
    const pk = S.PORT.pick;
    editSend("op", { op: { op: "port", state: S.PORT.state, province: pk.province, sea: pk.sea, at: pk.at, angle: pk.angle } })
      .then((j) => { if (j) { S.PORT = null; S.portAt = null; editPanel(); draw(); } });
  });
}
export function portClick(h) {
  S.editPick = null;
  if (!S.PORT || !S.PORT.pick) return;
  if (S.D.provinces[h.i] !== S.PORT.pick.province) { S.editMsg = `Pick a spot inside the port province ${S.PORT.pick.province}.`; editPanel(); return; }
  S.editMsg = ""; S.portAt = [h.x, h.y]; loadPort(S.PORT.state, S.PORT.pick.province, S.PORT.pick.sea);
}
export function drawPort() {
  const pk = S.PORT.pick, s = view.scale, [x, y] = pk.at, a = pk.angle * Math.PI / 180;
  // the line shows the picture's own x axis (along the coast); the water is a quarter turn clockwise from it
  ctx.strokeStyle = "#ff9a3c"; ctx.lineWidth = 2 / s;
  ctx.beginPath(); ctx.moveTo(x - Math.cos(a) * 6, y + Math.sin(a) * 6); ctx.lineTo(x + Math.cos(a) * 6, y - Math.sin(a) * 6); ctx.stroke();
  ctx.fillStyle = "#ff9a3c"; ctx.beginPath(); ctx.arc(x, y, 4 / s, 0, 7); ctx.fill();
  ctx.font = `${12 / s}px Segoe UI`; ctx.strokeStyle = "#000"; ctx.lineWidth = 3 / s; ctx.strokeText("port", x + 6 / s, y - 4 / s); ctx.fillText("port", x + 6 / s, y - 4 / s);
}

// what this part of the page does when the page starts
export function setup() {
  registerBox({ id: "port", tab: "sea", order: 20, title: "Port", help: "Give a shore state a port and the sea its ships sail into.", guide: "g-ports", open: true, empty: "Select a land state first: <b>Shift</b>+click one of its provinces on the map.",
    html: (ctx) => portHtml(ctx.guessKey), wire: portWire });
  registerPick("portspot", portClick);
  S.PORT = null; S.portLoading = null; S.portAt = null;
}
