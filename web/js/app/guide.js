import { S } from "../core/store.js";
import { $, JSON_POST } from "../core/dom.js";
import { applyTheme } from "./shell.js";
// ---------- Manual tab link, help tips & UI preferences ----------
export function tip(text, guide) {
  return `<div class="tip">${text}${guide ? ` <a href="/manual/index.html#${guide}" target="_blank" rel="noopener" data-guide="${guide}">More in the manual</a>` : ""}</div>`;
}
export function applyUI() {
  applyTheme(S.UI && S.UI.theme);
  const insp = $("panel");
  if (insp && S.UI && S.UI.inspector_width && !insp.classList.contains("collapsed")) {
    const w = Math.max(280, Math.min(640, +S.UI.inspector_width || 344));
    insp.style.width = w + "px";
    insp.style.flexBasis = w + "px";
  }
  const dLeft = $("dataLeft");
  if (dLeft && S.UI && S.UI.data_split && !dLeft.hidden) {
    const pct = Math.max(18, Math.min(65, +S.UI.data_split || 36));
    dLeft.style.width = pct + "%";
  }
}
export async function setUI(change) {
  Object.assign(S.UI, change);
  applyUI();
  await fetch("/api/ui", { method: "POST", headers: JSON_POST, body: JSON.stringify(change) }).catch(() => {});
}
export function openGuide(id) {
  const theme = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  const url = "/manual/index.html?theme=" + theme + (id ? "#" + encodeURIComponent(id) : "");
  window.open(url, "_blank", "noopener");
}

// what this part of the page does when the page starts
export function setup() {
  S.UI = { tips: true, start_screen: false, theme: "system", inspector_width: 344, data_split: 36 };
  const gb = $("guidebtn");
  if (gb) gb.onclick = () => openGuide();
  document.addEventListener("click", (e) => {
    const a = e.target.closest("[data-guide]");
    if (a) { e.preventDefault(); openGuide(a.dataset.guide); }
  });
}
