// ---------- colours ----------
export function hashColour(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  const hue = (h >>> 0) % 360, sat = 45 + ((h >>> 9) % 30), lig = 45 + ((h >>> 17) % 20);
  return hsl(hue, sat, lig);
}
export function hsl(h, s, l) {
  s /= 100; l /= 100;
  const k = (n) => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
  const f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [Math.round(f(0) * 255), Math.round(f(8) * 255), Math.round(f(4) * 255)];
}
export const RAMP = [[40, 30, 60], [90, 40, 110], [170, 60, 100], [230, 120, 60], [250, 210, 90], [255, 255, 200]];
export function ramp(t) {
  t = Math.max(0, Math.min(1, t)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(t)), f = t - i;
  return RAMP[i].map((v, k) => Math.round(v + (RAMP[i + 1][k] - v) * f));
}
export const SEA = [38, 66, 97], LAKE = [64, 110, 150], NOSTATE = [120, 40, 40], UNOWNED = [95, 95, 90];
export const SAME = [78, 80, 86], SEA_DIM = [30, 40, 55];
export const CHANGE = { 1: [214, 180, 60], 2: [235, 125, 45], 3: [225, 55, 55], 4: [205, 70, 215] };
export const CHANGE_LABELS = { 1: "State details changed", 2: "Different owner", 3: "Moved to another state", 4: "New province" };
