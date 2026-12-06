// A small event bus, so a feature can react to what happens elsewhere without the other code knowing it.
// Events, in the order an edit fires them (edit/send.js):
//   "edit:applied"       an edit (or undo, redo, save ...) landed, before the province map reloads: forget data
//                        worked out from the whole map (routes, lenses, the comparison, map pictures).
//   "provinces:changed"  the province map itself changed and has been reloaded: province numbers changed, so
//                        selections and counts per province go.
//   "edit:refresh"       the map is up to date: each edit box forgets the data it loaded (it loads again when shown).
//   "edit:after"         the panel has been redrawn: boxes that stay open reload what they show.
const handlers = new Map();

export function onEvent(event, fn) {
  if (!handlers.has(event)) handlers.set(event, []);
  handlers.get(event).push(fn);
}

export function emit(event, detail) {
  for (const fn of handlers.get(event) || []) fn(detail);
}
