// Map tools & Pan-Everywhere interceptor: everything that uses the mouse or keyboard on the map.
//
// Highest-priority Pan-Everywhere:
//   - Space + Left-Drag OR Middle-Mouse-Drag (button === 1, preventDefault()) ALWAYS pan the map
//     inside ANY active tool (brush, knife, spline planner, pick, box, lasso) without cancelling it.
//   - Right-click (button === 2) is reserved strictly for spline/canal waypoint deletion.
import { canvas, view } from "./canvas.js";
import { S } from "./store.js";
import { dialogOpen } from "../app/dialog.js";
import { $ } from "./dom.js";
import { normalizeViewX } from "../map/wrap.js";

const tools = [];
let current = null;
let fallback = { down() {}, move() {}, up() {}, dblclick() {} };
const keyHandlers = [];
let panHook = null;
let spaceDown = false;
let panState = null;

export function isEditableTarget(el) {
  if (!el) return false;
  if (el.isContentEditable) return true;
  if (el.closest && el.closest("input, textarea, select, [contenteditable='true']")) return true;
  return false;
}

export function isSpacePanning() {
  return spaceDown || !!panState;
}

export function setPanRedraw(fn) {
  panHook = fn;
}

export function registerTool(tool) {
  tools.push(tool);
  tools.sort((a, b) => (a.order ?? 100) - (b.order ?? 100));
}

export function setDefaultTool(handlers) {
  fallback = Object.assign({ down() {}, move() {}, up() {}, dblclick() {} }, handlers);
}

export function onKeyDown(fn) {
  keyHandlers.push(fn);
}

export function setupTools() {
  // Prevent Windows middle-click auto-scroll circle on the map canvas
  canvas.addEventListener("auxclick", (ev) => { if (ev.button === 1) ev.preventDefault(); });

  window.addEventListener("keydown", (ev) => {
    const onInteractive = ev.target && ev.target.closest && ev.target.closest("button, a, summary");
    if (ev.code === "Space" && S.workspace === "map" && !dialogOpen() && !isEditableTarget(ev.target) && !onInteractive) {
      ev.preventDefault();
      if (!spaceDown) {
        spaceDown = true;
        const wrap = $("mapwrap");
        if (wrap) wrap.classList.add("panning");
      }
      return;
    }
    for (const fn of keyHandlers) {
      if (fn(ev) === true) break;
    }
  });

  window.addEventListener("keyup", (ev) => {
    if (ev.code === "Space") {
      spaceDown = false;
      const wrap = $("mapwrap");
      if (wrap && !panState) wrap.classList.remove("panning");
    }
  });
  window.addEventListener("blur", () => {
    spaceDown = false;
    panState = null;
    const wrap = $("mapwrap");
    if (wrap) wrap.classList.remove("panning", "dragging");
  });

  canvas.addEventListener("mousedown", (ev) => {
    // Pan-Everywhere: Space + Left-Drag or Middle-Mouse-Drag pans inside every active tool without cancelling it
    if (ev.button === 1 || (ev.button === 0 && spaceDown)) {
      ev.preventDefault();
      panState = { x: ev.clientX, y: ev.clientY, ox: view.ox, oy: view.oy };
      const wrap = $("mapwrap");
      if (wrap) wrap.classList.add("panning");
      return;
    }
    for (const t of tools) {
      if (t.down && t.down(ev)) { current = t; return; }
    }
    current = null;
    fallback.down(ev);
  });

  window.addEventListener("mousemove", (ev) => {
    if (panState) {
      view.ox = panState.ox + (ev.clientX - panState.x);
      view.oy = panState.oy + (ev.clientY - panState.y);
      normalizeViewX(canvas.getBoundingClientRect().width);
      if (panHook) panHook();
      return;
    }
    if (current && current.move && current.move(ev)) return;
    fallback.move(ev);
  });

  window.addEventListener("mouseup", (ev) => {
    if (panState) {
      panState = null;
      const wrap = $("mapwrap");
      if (wrap && !spaceDown) wrap.classList.remove("panning");
      return;
    }
    const t = current;
    current = null;
    if (t && t.up && t.up(ev)) return;
    fallback.up(ev);
  });

  canvas.addEventListener("dblclick", (ev) => {
    for (const t of tools) {
      if (t.dblclick && t.dblclick(ev) === true) return;
    }
    fallback.dblclick(ev);
  });

  canvas.addEventListener("contextmenu", (ev) => {
    for (const t of tools) {
      if (t.contextmenu && t.contextmenu(ev) === true) return;
    }
  });
}
