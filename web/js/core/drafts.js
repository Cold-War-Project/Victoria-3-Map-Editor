// Client draft store for Workspace 2 (Data): keyed by (state, tab, owner) so switching tabs,
// switching split-state owners, or queueing one tab never discards edits made in another tab/owner.
import { emit } from "./bus.js";

const store = new Map(); // key: `${state}|${tab}|${owner || ""}` -> { data, dirty }

function mk(state, tab, owner) {
  return `${state || ""}|${tab || ""}|${owner || ""}`;
}

export function getDraft(state, tab, owner = "") {
  const e = store.get(mk(state, tab, owner));
  return e ? e.data : null;
}

export function setDraft(state, tab, owner, data, dirty = true) {
  store.set(mk(state, tab, owner), { data, dirty: !!dirty });
  emit("drafts:changed");
}

export function clearDraft(state, tab, owner = "") {
  if (store.delete(mk(state, tab, owner))) emit("drafts:changed");
}

export function clearStateDrafts(state) {
  const prefix = `${state || ""}|`;
  let changed = false;
  for (const k of [...store.keys()]) {
    if (k.startsWith(prefix)) { store.delete(k); changed = true; }
  }
  if (changed) emit("drafts:changed");
}

export function clearAllDrafts() {
  if (store.size) {
    store.clear();
    emit("drafts:changed");
  }
}

export function isDirty(state, tab, owner) {
  if (tab !== undefined && owner !== undefined) {
    const e = store.get(mk(state, tab, owner));
    return !!(e && e.dirty);
  }
  const prefix = tab !== undefined ? `${state || ""}|${tab}|` : `${state || ""}|`;
  for (const [k, v] of store.entries()) {
    if (v.dirty && k.startsWith(prefix)) return true;
  }
  return false;
}

export function dirtyTabs(state) {
  const tabs = new Set();
  const prefix = `${state || ""}|`;
  for (const [k, v] of store.entries()) {
    if (v.dirty && k.startsWith(prefix)) tabs.add(k.split("|")[1]);
  }
  return tabs;
}

export function dirtyOwners(state, tab) {
  const owners = new Set();
  const prefix = `${state || ""}|${tab || ""}|`;
  for (const [k, v] of store.entries()) {
    if (v.dirty && k.startsWith(prefix)) {
      const o = k.split("|")[2];
      if (o) owners.add(o);
    }
  }
  return owners;
}

export function dirtyCount(state) {
  let n = 0;
  const prefix = state ? `${state}|` : "";
  for (const [k, v] of store.entries()) {
    if (v.dirty && (!prefix || k.startsWith(prefix))) n++;
  }
  return n;
}

let commitHandler = null;

export function setDraftCommitHandler(fn) {
  commitHandler = fn;
}

export async function commitAllDraftsAsync(state) {
  if (!commitHandler) return true;
  return await commitHandler(state);
}

export function listDirtyEntries(state) {
  const out = [];
  const prefix = state ? `${state}|` : "";
  for (const [k, v] of store.entries()) {
    if (v.dirty && (!prefix || k.startsWith(prefix))) {
      const [st, tab, owner] = k.split("|");
      out.push({ state: st, tab, owner, data: v.data });
    }
  }
  return out;
}
