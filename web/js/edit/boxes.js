import { esc } from "../core/dom.js";
// ---------- the Edit panel's sections ----------
// Each feature adds its own section to a tab of the Edit panel from its module's setup():
//   registerBox({ id, tab, order, title, help, guide, open, empty, inside, html(ctx), wire(on, ctx) })
// id      a name for the section, used only here (each one once)
// tab     the task tab it is on: borders, state, provinces, sea or edits (edit/panel.js, TABS)
// order   where it goes in its tab: smaller numbers come first (10, 20, 30 ...)
// title   the section's title line; a click on it folds or opens the section
// help    one short sentence under the title: what the section is for (the longer story is in the guide)
// guide   the guide page the "?" next to the title opens
// open    true to start open; after that the panel remembers which sections are open (on this computer)
// empty   what an open section says when html returns "" (for example "Select provinces on the map first.")
// bare    true for a part drawn as it is at the top of its tab, without a title or folding (a tab's own
//         header: the State tab's state chooser, the Sea tab's checklist); needs only id, tab, order and html
// inside  instead of tab, title, help and guide: the id of another section to draw this one inside, where that
//         section calls boxesHtml(ctx, id); its title is then a small heading
// html    returns the section's insides, or "". Only called while the section is open, so a section that
//         reads data from the editor reads it when it is opened. ctx has what the panel worked out once for
//         every section: selStates (indexes of the selected provinces' states), fromGuess ("Name (KEY)" when
//         they are all in one state, else "") and guessKey (that state's key, else null).
// wire    optional: connects the section's buttons after it is drawn. on(id, fn) sets a button's onclick
//         if the button is on the page.
// To remove a feature's section, take out its registerBox call (or the module from main.js).
const BOXES = [];

export function registerBox(box) {
  if (BOXES.some((b) => b.id === box.id)) throw new Error(`The Edit panel section "${box.id}" is registered twice.`);
  if (box.bare && !box.tab) throw new Error(`The Edit panel part "${box.id}" needs a tab.`);
  if (!box.inside && !box.bare && !(box.tab && box.title && box.help && box.guide)) throw new Error(`The Edit panel section "${box.id}" needs a tab, a title, a help line and a guide page.`);
  BOXES.push(box);
  BOXES.sort((a, b) => a.order - b.order);
}

// which sections are open: remembered on this computer
let opened = {};
try { opened = JSON.parse(localStorage.getItem("editOpen") || "{}") || {}; } catch (e) { opened = {}; }
export function isOpen(id) {
  const b = BOXES.find((x) => x.id === id);
  return id in opened ? !!opened[id] : !!(b && b.open);
}
export function setOpen(id, on) {
  opened[id] = !!on;
  try { localStorage.setItem("editOpen", JSON.stringify(opened)); } catch (e) {}
}
export function boxTab(id) {
  const b = BOXES.find((x) => x.id === id);
  return b ? b.tab : null;
}

// the sections drawn last time, so only they are wired
let drawn = new Set();

function sectionHtml(b, ctx) {
  if (b.bare) { drawn.add(b); return `<div id="sec-${b.id}" class="bare">${b.html(ctx)}</div>`; }
  const on = isOpen(b.id);
  let body = "";
  if (on) {
    drawn.add(b);
    body = b.html(ctx) || `<div class="hint">${b.empty || "Nothing to do here yet."}</div>`;
  }
  return `<section class="sec${on ? "" : " closed"}" id="sec-${b.id}" aria-labelledby="sech-${b.id}">
    <div class="sechead"><button type="button" class="fold" id="sech-${b.id}" data-fold="${b.id}" aria-expanded="${on}"${on ? ` aria-controls="secb-${b.id}"` : ""}>${esc(b.title)}</button><button type="button" class="q" data-guide="${b.guide}" title="Open the guide at this part" aria-label="Guide: ${esc(b.title)}">?</button></div>
    <div class="sechelp">${b.help}</div>${on ? `<div class="secbody" id="secb-${b.id}">${body}</div>` : ""}</section>`;
}

// the HTML of a tab's sections (inside = null), or of the parts inside the section called `inside`
export function boxesHtml(ctx, inside = null, tab = null) {
  if (!inside) drawn = new Set();
  let h = "";
  for (const b of BOXES) {
    if ((b.inside || null) !== inside || (!inside && b.tab !== tab)) continue;
    if (!inside) { h += sectionHtml(b, ctx); continue; }
    drawn.add(b);
    const inner = b.html(ctx);
    h += inner && b.title ? `<h4>${esc(b.title)}</h4>${inner}` : inner;
  }
  return h;
}

// one section again, on its own (edit/panel.js, refreshBox): its HTML, or null when it isn't on screen.
// A part drawn inside another section redraws that section.
export function topOf(id) {
  let b = BOXES.find((x) => x.id === id);
  while (b && b.inside) b = BOXES.find((x) => x.id === b.inside);
  return b || null;
}
export function sectionAgain(b, ctx) {
  for (const x of BOXES) if (x === b || topOf(x.id) === b) drawn.delete(x);
  return sectionHtml(b, ctx);  // (parts inside are drawn by their section's own html)
}
export function wireSection(b, on, ctx) {
  for (const x of BOXES) if (x.wire && drawn.has(x) && (x === b || topOf(x.id) === b)) x.wire(on, ctx);
}

// connect the drawn sections' buttons (each button id belongs to one section, so the order doesn't matter)
export function wireBoxes(on, ctx) {
  for (const b of BOXES) if (b.wire && drawn.has(b)) b.wire(on, ctx);
}
