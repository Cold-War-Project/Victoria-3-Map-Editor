import { S } from "./store.js";
export const $ = (id) => document.getElementById(id);
// the server only takes changes sent as JSON from this page
export const JSON_POST = { "Content-Type": "application/json" };
export const fmt = (n) => (n || 0).toLocaleString("en-GB");
export const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
// Every drop-down and suggestion list is shown in alphabetical order of what it shows (owner's wish,
// 2026-12-05), except lists marked keep-order (ordered on purpose: by distance, by group, fixed choices).
// Empty-valued options ("add a crop…", "none") stay at the top.
export const LIST_SEL = "datalist, select:not(.keep-order)";
export const listCollator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });
export function sortList(l) {
  const opts = [...l.children].filter((o) => o.tagName === "OPTION");
  const head = opts.filter((o) => o.value === ""), rest = opts.filter((o) => o.value !== "");
  const keyed = rest.map((o) => [(o.textContent || o.label || o.value).trim(), o]);
  keyed.sort((a, b) => listCollator.compare(a[0], b[0]));
  if (keyed.every((k, i) => k[1] === rest[i]) && head.every((o, i) => o === opts[i])) return;  // already in order
  const sel = l.tagName === "SELECT" ? l.value : null;
  const frag = document.createDocumentFragment();
  for (const o of head) frag.appendChild(o);
  for (const k of keyed) frag.appendChild(k[1]);
  l.appendChild(frag);
  if (sel !== null) l.value = sel;
}
export function sortLists(root) {
  if (!root || !root.querySelectorAll) return;
  [...(root.matches && root.matches(LIST_SEL) ? [root] : []), ...root.querySelectorAll(LIST_SEL)].forEach(sortList);
}
// each changed list is sorted once per batch of changes, and the moves the sorting itself makes are ignored
// (before 2026-12-05 evening every moved option set off another sort of its list: a long freeze on big lists)
export const listObserver = new MutationObserver((ms) => {
  const lists = new Set(), roots = new Set();
  for (const m of ms) for (const n of m.addedNodes) {
    if (n.nodeType !== 1) continue;
    if (n.tagName === "OPTION") { if (n.parentNode && n.parentNode.matches && n.parentNode.matches(LIST_SEL)) lists.add(n.parentNode); }
    else roots.add(n);
  }
  for (const r of roots) { if (r.matches && r.matches(LIST_SEL)) lists.add(r); if (r.querySelectorAll) r.querySelectorAll(LIST_SEL).forEach((l) => lists.add(l)); }
  lists.forEach(sortList);
  listObserver.takeRecords();
});
export const pretty = (s) => String(s || "").replace(/^(building_|state_trait_)/, "").replace(/_/g, " ");

// what this part of the page does when the page starts
export function setup() {
  listObserver.observe(document.documentElement, { childList: true, subtree: true });

  S.D = null;            // data from /api/data
  S.W = 0; S.H = 0;        // map size in pixels
  S.pidx = null;         // province index for every pixel (65535 = none)
  S.rawBitmap = null;    // provinces.png as loaded
  S.modeCanvas = null;   // full-size picture of the current map mode
  S.mode = "owners";
  S.selState = -1; S.selProv = -1;
  S.selMask = null;      // 1 for each selected province (a state, or a whole country)
  S.bx0 = undefined; S.by0 = undefined; S.bx1 = undefined; S.by1 = undefined;  // box around each province, for jumping to it
  S.diff = null;         // { against, codes, shape, name, summary }
  S.against = "";        // folder to compare with ("" = the unmodded game)
  S.modList = [];
}
