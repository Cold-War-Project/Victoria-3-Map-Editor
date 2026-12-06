import { S } from "../core/store.js";
import { $, JSON_POST, esc } from "../core/dom.js";
import { getText } from "../core/api.js";
import { closeWin, openWin } from "./dialog.js";
// ---------- start screen, guide and help lines ----------
export function tip(text, guide) {
  return `<div class="tip">${text}${guide ? ` <a href="#${guide}" data-guide="${guide}">More in the guide</a>` : ""}</div>`;
}
export function applyUI() {
  for (const id of ["startagain", "guidestart"]) $(id).checked = S.UI.start_screen;
}
export async function setUI(change) {
  Object.assign(S.UI, change); applyUI();
  await fetch("/api/ui", { method: "POST", headers: JSON_POST, body: JSON.stringify(change) }).catch(() => {});
}
export async function openGuide(id) {
  openWin("guidemodal");
  if (!S.guideLoaded) {
    $("guidebody").innerHTML = await getText("/guide.html").catch(() => "<p>The guide couldn't be loaded.</p>");
    S.guidePages = [...$("guidebody").querySelectorAll("section")];
    $("guidenav").innerHTML = S.guidePages.map((s, i) => `<a href="#" data-page="${i}">${esc(s.dataset.title || s.id)}</a>`).join("");
    $("guidenav").querySelectorAll("a").forEach((a) => (a.onclick = (e) => { e.preventDefault(); guideShow(+a.dataset.page); }));
    S.guideLoaded = true;
  }
  const i = S.guidePages.findIndex((s) => s.id === id);
  guideShow(i >= 0 ? i : S.guideAt);
}
export function guideShow(i) {
  S.guideAt = Math.max(0, Math.min(S.guidePages.length - 1, i));
  S.guidePages.forEach((s, k) => s.classList.toggle("on", k === S.guideAt));
  $("guidenav").querySelectorAll("a").forEach((a, k) => a.classList.toggle("on", k === S.guideAt));
  $("guidebody").scrollTop = 0;
  $("guideprev").disabled = S.guideAt === 0;
  $("guidenext").disabled = S.guideAt === S.guidePages.length - 1;
}

// what this part of the page does when the page starts
export function setup() {
  S.UI = { tips: true, start_screen: true };
  for (const id of ["startagain", "guidestart"]) $(id).onchange = (e) => setUI({ start_screen: e.target.checked });
  $("startgo").onclick = () => closeWin("startscreen");
  $("startguide").onclick = () => { closeWin("startscreen"); openGuide("g-about"); };

  S.guideLoaded = false; S.guidePages = []; S.guideAt = 0;
  $("guidebtn").onclick = () => openGuide();
  $("guideclose").onclick = () => closeWin("guidemodal");
  $("guideprev").onclick = () => guideShow(S.guideAt - 1);
  $("guidenext").onclick = () => guideShow(S.guideAt + 1);
  document.addEventListener("click", (e) => {
    const a = e.target.closest("[data-guide]");
    if (a) { e.preventDefault(); openGuide(a.dataset.guide); }
  });
}
