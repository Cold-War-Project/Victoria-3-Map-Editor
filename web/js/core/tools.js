// Map tools: everything that uses the mouse on the map, in one place.
//
// A feature that drags or draws on the map registers a tool:
//   registerTool({ name, order, down(ev), move(ev), up(ev), dblclick(ev), contextmenu(ev) })
// - down(ev): return true to take this mouse press (the map then doesn't move). Tools are asked in
//   `order` (lowest first); the first that says yes gets the following move() and up() calls.
// - move(ev) / up(ev): return true when handled; false lets the map do its usual thing (move, hover, click).
// - dblclick(ev) / contextmenu(ev): every tool that has one is called, in order.
// With no tool taking the press, the map is dragged (map/view.js gives the default handlers).
//
// Keys: onKeyDown(fn) adds a key handler; all of them run, in the order they were added.
import { canvas } from "./canvas.js";

const tools = [];
let current = null;
let fallback = { down() {}, move() {}, up() {} };
const keyHandlers = [];

export function registerTool(tool) {
  tools.push(tool);
  tools.sort((a, b) => (a.order ?? 100) - (b.order ?? 100));
}

export function setDefaultTool(handlers) {
  fallback = handlers;
}

export function onKeyDown(fn) {
  keyHandlers.push(fn);
}

export function setupTools() {
  canvas.addEventListener("mousedown", (ev) => {
    for (const t of tools) {
      if (t.down && t.down(ev)) { current = t; return; }
    }
    current = null;
    fallback.down(ev);
  });
  window.addEventListener("mouseup", (ev) => {
    const t = current;
    current = null;
    if (t && t.up && t.up(ev)) return;
    fallback.up(ev);
  });
  window.addEventListener("mousemove", (ev) => {
    if (current && current.move && current.move(ev)) return;
    fallback.move(ev);
  });
  canvas.addEventListener("dblclick", (ev) => { for (const t of tools) if (t.dblclick) t.dblclick(ev); });
  canvas.addEventListener("contextmenu", (ev) => { for (const t of tools) if (t.contextmenu) t.contextmenu(ev); });
  window.addEventListener("keydown", (ev) => { for (const fn of keyHandlers) fn(ev); });
}
