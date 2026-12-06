import { $ } from "./dom.js";
export const view = { scale: 0.2, ox: 0, oy: 0 };
export const canvas = $("map"), ctx = canvas.getContext("2d");
// where on the map (in map pixels, not rounded) the mouse is
export function mapPoint(ev) {
  const r = canvas.getBoundingClientRect();
  return [(ev.clientX - r.left - view.ox) / view.scale, (ev.clientY - r.top - view.oy) / view.scale];
}
