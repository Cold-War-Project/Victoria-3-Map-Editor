import { S } from "./store.js";
// Adaptive sentinel values for S.pidx: Uint16Array (< 65,535 provinces) or Uint32Array (>= 65,535).
export const NONE16 = 65535;
export const NONE32 = 0xFFFFFFFF;
export const getNone = () => (S.NONE !== undefined ? S.NONE : NONE16);
export const isNone = (v) => v === (S.NONE !== undefined ? S.NONE : NONE16);

export function allocPidx(pixelCount, provCount) {
  if (provCount >= NONE16) {
    S.NONE = NONE32;
    S.pidx = new Uint32Array(pixelCount);
  } else {
    S.NONE = NONE16;
    S.pidx = new Uint16Array(pixelCount);
  }
  S.pidx.fill(S.NONE);
  return S.pidx;
}

export function promotePidxIfNeeded(provCount) {
  if (!S.pidx || provCount < NONE16 || S.pidx instanceof Uint32Array) return false;
  const old = S.pidx;
  const next = new Uint32Array(old.length);
  for (let i = 0; i < old.length; i++) {
    const v = old[i];
    next[i] = v === NONE16 ? NONE32 : v;
  }
  S.pidx = next;
  S.NONE = NONE32;
  return true;
}

export function rebuildProvLookup() {
  const m = new Map();
  const c = new Map();
  const list = S.D && S.D.provinces ? S.D.provinces : [];
  for (let i = 0; i < list.length; i++) {
    const id = list[i];
    m.set(id, i);
    m.set(id.toLowerCase(), i);
    m.set(id.toUpperCase(), i);
    c.set(parseInt(id.slice(1), 16), i);
  }
  S.provToIdx = m;
  S.colToIdx = c;
  S.provLookupLen = list.length;
  return m;
}

// a province's index from its id (x123456), or -1 (case-insensitive O(1) via S.provToIdx)
export function pIndex(id) {
  if (!id || !S.D) return -1;
  if (!S.provToIdx || S.provLookupLen !== S.D.provinces.length) rebuildProvLookup();
  const v = S.provToIdx.get(id) ?? S.provToIdx.get(String(id).toLowerCase());
  return v !== undefined ? v : -1;
}

/**
 * Compact [x0, y0, x1, y1] inclusive bounding box(es) for province index i.
 * Splits dateline-straddling provinces into two compact left/right boxes instead of scanning [0..W-1].
 */
export function provBoxes(i) {
  if (i < 0 || !S.bx1 || i >= S.bx1.length || S.bx1[i] < 0) return [];
  const y0 = S.by0[i], y1 = S.by1[i];
  if (S.bWrap && S.bWrap[i] && S.bWrapSpans && S.bWrapSpans.has(i)) {
    const { lx1, rx0 } = S.bWrapSpans.get(i);
    if (lx1 < rx0 - 1) return [[0, y0, lx1, y1], [rx0, y0, S.W - 1, y1]];
  }
  return [[S.bx0[i], y0, S.bx1[i], y1]];
}

// how many pixels each province has (worked out once, updated incrementally on patches or forgotten on full reload)
export function pCount() {
  if (!S.pCount || S.pCount.length < S.D.provinces.length) {
    const none = getNone();
    S.pCount = new Uint32Array(S.D.provinces.length);
    for (let k = 0; k < S.pidx.length; k++) {
      const v = S.pidx[k];
      if (v !== none) S.pCount[v]++;
    }
  }
  return S.pCount;
}

export function stateName(key) {
  const s = S.D.states.find((x) => x.key === key);
  return s ? s.name : key;
}
