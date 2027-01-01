import { onEvent } from "../core/bus.js";
import { S } from "../core/store.js";
import { $, esc, fmt } from "../core/dom.js";
import { status } from "../map/load.js";
import { CHANGE } from "../map/colours.js";
import { render } from "../map/draw.js";
import { rebuildSelection } from "../map/selection.js";
import { showState } from "../panel/info.js";
import { tip } from "../app/guide.js";
import { openModal } from "../app/modal.js";
import { askText } from "../app/dialog.js";
import { getBlob, getJSON } from "../core/api.js";
// ---------- comparing with vanilla or another copy ----------
export async function loadDiff() {
  status('<span class="busy">Comparing… (loading the other copy takes a few seconds)</span>');
  const q = "?against=" + encodeURIComponent(S.against);
  const pr = await fetch("/api/diff/provinces" + q);
  const pj = await pr.json().catch(() => ({ error: "Comparison failed." }));
  if (!pr.ok) {
    status(`<span class="problem">${esc(pj.error || "Comparison failed.")}</span>`);
    if (S.against) { S.against = ""; return loadDiff(); }
    // Never recurse infinitely if comparing against vanilla itself fails
    S.diff = null;
    return;
  }
  const summary = await getJSON("/api/diff/summary" + q);
  // pixels whose province colour differs = province shapes redrawn
  let shape = null, shapeCount = 0;
  try {
    const blob = await getBlob("/map/base_provinces.png" + q);
    const bmp = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
    if (bmp.width === S.W && bmp.height === S.H) {
      const a = new OffscreenCanvas(S.W, S.H).getContext("2d", { willReadFrequently: true });
      a.drawImage(S.rawCanvas || S.rawBitmap, 0, 0); const pa = a.getImageData(0, 0, S.W, S.H).data;
      const b = new OffscreenCanvas(S.W, S.H).getContext("2d", { willReadFrequently: true });
      b.drawImage(bmp, 0, 0); const pb = b.getImageData(0, 0, S.W, S.H).data;
      shape = new Uint8Array(S.W * S.H);
      for (let i = 0, j = 0; i < S.W * S.H; i++, j += 4) {
        if (pa[j] !== pb[j] || pa[j + 1] !== pb[j + 1] || pa[j + 2] !== pb[j + 2]) { shape[i] = 1; shapeCount++; }
      }
    }
  } catch (e) { console.warn(e); }
  S.diff = { against: S.against, codes: pj.codes, shape, shapeCount, name: pj.compared_with, summary };
  if (S.selState < 0) { if (!S.editOn) showDiffSummary(); }
  else if (!S.editOn) {
    const s = await getJSON(`/api/info?kind=state&key=${S.D.states[S.selState].key}`);
    showState(s, null);
  }
  status(`<span><b>${esc(S.D.name)}</b></span><span>Changes compared with <b>${esc(S.diff.name)}</b></span>`);
}
export function showDiffSummary() {
  if (!S.diff) return;
  const s = S.diff.summary, pc = s.provinces || {};
  const row = (label, n) => `<tr><td>${label}</td><td class="n">${fmt(n)}</td></tr>`;
  $("panel").innerHTML = `
    <h2>Changes</h2><div class="sub">${esc(S.D.name)} compared with <b>${esc(S.diff.name)}</b></div>${tip("Colours show what your mod changes compared with the copy picked at the bottom left. Click a state to list its exact changes.", "g-look")}
    <h3>Provinces</h3><table>
      ${row("Unchanged", pc["unchanged"] || 0)}
      ${row('<span class="sq" style="display:inline-block;width:10px;height:10px;background:rgb(' + CHANGE[1] + ')"></span> State details changed', pc["state details changed"] || 0)}
      ${row('<span class="sq" style="display:inline-block;width:10px;height:10px;background:rgb(' + CHANGE[2] + ')"></span> Different owner', pc["owner changed"] || 0)}
      ${row('<span class="sq" style="display:inline-block;width:10px;height:10px;background:rgb(' + CHANGE[3] + ')"></span> Moved to another state', pc["moved to another state"] || 0)}
      ${row('<span class="sq" style="display:inline-block;width:10px;height:10px;background:rgb(' + CHANGE[4] + ')"></span> New provinces', pc["new province"] || 0)}
      ${row("Removed provinces", s.provinces_removed)}
      ${row("Pixels with redrawn province shapes", S.diff.shape ? S.diff.shapeCount : "–")}
    </table>
    <h3>States</h3><table>${row("New", s.states_new)}${row("Removed", s.states_removed)}${row("Changed", s.states_changed)}</table>
    <h3>Starting population</h3><table>${row("Now", s.population.now)}${row("Was", s.population.was)}</table>
    <h3>Countries at the start</h3><table>${row("Now", s.countries_at_start.now)}${row("Was", s.countries_at_start.was)}${row("New", s.countries_at_start.new)}${row("Gone", s.countries_at_start.gone)}</table>
    <p><button id="reportbtn">Change list for the team…</button></p>
    <p class="hint">Click a state to see exactly what changed. Change what to compare with in the box at the bottom left.</p>`;
  $("reportbtn").onclick = async () => {
    const r = await getJSON("/api/diff/report?against=" + encodeURIComponent(S.against));
    openModal("Change list for the team", `Compared with ${S.diff.name}. Plain Markdown, ready to paste into a hand-over message.`, r.text);
  };
}
export function againstOptions() {
  const opts = [["", "The unmodded game"]];
  for (const m of S.modList) if (m.path !== S.D.mod) opts.push([m.path, m.name + " (" + m.folder + ")"]);
  if (S.against && !opts.some((o) => o[0] === S.against)) opts.push([S.against, S.against]);
  opts.push(["__other__", "Another folder…"]);
  return opts.map(([v, l]) => `<option value="${esc(v)}"${v === S.against ? " selected" : ""}>${esc(l)}</option>`).join("");
}

// what this part of the page does when the page starts
export function setup() {
  onEvent("edit:applied", () => { S.diff = null; });
  document.addEventListener("change", (ev) => {
    if (ev.target.id !== "against") return;
    let v = ev.target.value;
    if (v === "__other__") {
      const sel = ev.target;
      askText({ title: "Compare with another folder", text: "Paste the full path of the mod folder to compare with (for example the team's GitHub folder).", label: "Folder", placeholder: "C:\\…\\My mod", ok: "Compare" }).then((t) => {
        const p = (t || "").trim().replace(/^"|"$/g, "");
        if (!p) { sel.value = S.against; return; }
        setAgainst(p);
      });
      return;
    }
    setAgainst(v);
  });
}
function setAgainst(v) {
  S.against = v;
  try { localStorage.setItem("against:" + S.D.mod, S.against); } catch (e) {}
  S.selState = -1; S.selMask = null; rebuildSelection();
  render();
}
