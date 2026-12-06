import { S } from "./store.js";
// the province index of a pixel with no province (S.pidx holds one index per pixel)
export const NONE = 65535;
// a province's index from its id (x123456), or -1
export const pIndex = (id) => S.D.provinces.indexOf(id);
// how many pixels each province has (worked out once, forgotten when the provinces change)
export function pCount() {
  if (!S.pCount) { S.pCount = new Uint32Array(S.D.provinces.length); for (let k = 0; k < S.pidx.length; k++) if (S.pidx[k] !== NONE) S.pCount[S.pidx[k]]++; }
  return S.pCount;
}
export function stateName(key) { const s = S.D.states.find((x) => x.key === key); return s ? s.name : key; }
