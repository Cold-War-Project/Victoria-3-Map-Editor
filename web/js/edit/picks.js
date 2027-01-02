import { S } from "../core/store.js";
import { $, esc } from "../core/dom.js";
// ---------- picks: a button that waits for the next click on the map ----------
// A Pick button calls startPick(name, text, button): S.editPick is set to the name, a banner on the map says
// what to click (with Cancel; Esc does the same), the button shows "Picking…" and the cursor is a crosshair.
// The next click on the map goes to the handler registered under that name, instead of selecting provinces:
//   registerPick(name or [names], fn(h, ev), { offMap })
// h is the click: { x, y, i } (i = the province's index, -1 off the provinces). The handler normally sets
// S.editPick = null itself (or calls startPick again for a second click). It returns false if it didn't use
// the click after all; the click then selects as usual.
// offMap: also called for a click that isn't on a province (the line cut's two points can be anywhere).
// cancel: called when the pick is cancelled (Cancel in the banner, or Esc), to forget what it started.
const PICKS = new Map();

export function registerPick(names, fn, opts = {}) {
  for (const name of [].concat(names)) {
    if (PICKS.has(name)) throw new Error(`The pick "${name}" is registered twice.`);
    PICKS.set(name, { fn, offMap: !!opts.offMap, cancel: opts.cancel });
  }
}

// wait for a click on the map: text says what to click; button (an element or its id) shows "Picking…"
export function startPick(name, text, button) {
  S.editPick = name;
  S.pickText = text;
  S.pickBtn = typeof button === "string" ? button : button && button.id ? button.id : S.pickBtn || null;
  updateBanner();
}

export function cancelPick() {
  const p = S.editPick ? PICKS.get(S.editPick) : null;
  S.editPick = null;
  if (p && p.cancel) p.cancel();
  updateBanner();
}

// give a click to the waiting pick: true if it used the click
export function runPick(h, ev) {
  const p = S.editPick ? PICKS.get(S.editPick) : null;
  if (!p || (h.i < 0 && !p.offMap)) return false;
  const used = p.fn(h, ev) !== false;
  updateBanner();
  return used;
}

// ---------- the banner on the map ----------
// Shown while a pick or a drawing tool waits for the map. A tool that stops the map from panning registers
// what its banner says and how to stop it:
//   registerBanner({ order, active(), text(), stop, onStop() })
// The first active one (lowest order) is shown; a waiting pick comes before every tool.
const BANNERS = [];

export function registerBanner(b) {
  BANNERS.push(b);
  BANNERS.sort((a, c) => a.order - c.order);
}

function currentBanner() {
  if (!S.editOn) return null;
  if (S.editPick) return { text: () => S.pickText || "Click on the map.", stop: "Cancel", onStop: cancelPick };
  return BANNERS.find((b) => b.active()) || null;
}

// true if a pick or a tool was waiting (and is now stopped): Esc's second step
export function stopBanner() {
  const b = currentBanner();
  if (!b) return false;
  b.onStop();
  updateBanner();
  return true;
}

// true if the currently visible banner has a primary action (Enter shortcut: matches banner precedence!)
export function triggerBannerAction() {
  if (S.inFlight) return false;
  const b = currentBanner();
  if (!b || !b.action || !b.onAction) return false;
  b.onAction();
  updateBanner();
  return true;
}

export function updateBanner() {
  const el = $("mapbanner");
  if (!el) return;
  const b = currentBanner();
  el.classList.toggle("on", !!b);
  $("mapwrap").classList.toggle("picking", !!(S.editOn && S.editPick));
  el.innerHTML = b
    ? `<span class="dot"></span><span>${b.text()}</span>` +
      (b.action ? `<button type="button" id="bannerAct" class="primary small"${S.inFlight ? " disabled" : ""}>${esc(b.action)}</button>` : "") +
      `<button type="button" id="bannerStop">${esc(b.stop)}</button><span class="esc">or Esc</span>`
    : "";
  if (b && b.action && $("bannerAct")) $("bannerAct").onclick = () => { if (!S.inFlight) { b.onAction(); updateBanner(); } };
  if (b) $("bannerStop").onclick = () => { b.onStop(); updateBanner(); };
  // the button that started the pick says "Picking…" while it waits
  document.querySelectorAll("button.picking").forEach((x) => {
    if (S.editPick && x.id === S.pickBtn) return;
    x.classList.remove("picking");
    if (x.dataset.label) { x.textContent = x.dataset.label; delete x.dataset.label; }
  });
  const btn = S.editPick && S.pickBtn ? $(S.pickBtn) : null;
  if (btn && !btn.classList.contains("picking")) {
    btn.dataset.label = btn.textContent;
    btn.textContent = "Picking…";
    btn.classList.add("picking");
  }
  if (!S.editPick) S.pickBtn = null;
}

// what this part of the page does when the page starts
export function setup() {
  S.pickText = ""; S.pickBtn = null;
}
