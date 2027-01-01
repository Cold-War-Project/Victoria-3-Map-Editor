// ---------- the edits for the borders jobs, built in one place ----------
// The boxes in features/states.js and the question flows in flows/borders.js both build their edit with
// these, so the two can't drift apart. Pure: no page, no panel. `shares` is what edit/shares.js popsShares()
// returns ({} unless the pops are set by hand).

export function moveOp({ provinces, to, pops, shares = {} }) {
  return { op: "move", provinces, to, pops, ...shares };
}
export function giveOp({ provinces, country, pops, shares = {} }) {
  return { op: "give", provinces, country, pops, ...shares };
}
export function newStateOp({ provinces, key, name, pops, shares = {} }) {
  return { op: "new_state", key, name, provinces, pops, ...shares };
}
export function mergeOp({ from, into }) {
  return { op: "merge", from, into };
}
export function removeStateOp({ state }) {
  return { op: "remove_state", state };
}

// "Lower Lusatia" -> "STATE_LOWER_LUSATIA": accents and marks are dropped, spaces become underscores.
// Letters that don't split into a letter and an accent (ł, ø, đ) are swapped for their plain letter first.
const PLAIN = { "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D" };
export function keyFromName(name) {
  const plain = name.replace(/[łŁøØđĐ]/g, (c) => PLAIN[c]);
  return "STATE_" + plain.normalize("NFD").replace(/[^\w\s]/g, "").trim().toUpperCase().replace(/\s+/g, "_");
}
export function validKey(key) {
  return /^STATE_[A-Z0-9_]+$/.test(key);
}
