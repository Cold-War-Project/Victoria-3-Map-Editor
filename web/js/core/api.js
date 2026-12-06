import { JSON_POST } from "./dom.js";
// ---------- asking the editor's server ----------
// Every answer the page reads comes through here. An answer that isn't ok (r.ok false: 400, 404, 409 ...) becomes
// an error with the server's own message ({ "error": "..." }), so it is never used as if it were the data asked for.
// A request that gets no answer at all fails as fetch does ("Failed to fetch").
export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}
async function check(r) {
  if (r.ok) return r;
  const j = await r.json().catch(() => null);
  throw new ApiError((j && j.error) || r.statusText || `The editor answered ${r.status}.`, r.status);
}
// for a .catch(): the server's error as { error } (to show it), or null when there was no answer at all
export function errorAnswer(e) { return e instanceof ApiError ? { error: e.message } : null; }
// GET, and the answer's JSON
export async function getJSON(url) {
  return (await check(await fetch(url))).json();
}
// POST a value as JSON, and the answer's JSON
export async function postJSON(url, body) {
  return (await check(await fetch(url, { method: "POST", headers: JSON_POST, body: JSON.stringify(body) }))).json();
}
// GET a picture, a binary file or a text file
export async function getBlob(url) { return (await check(await fetch(url))).blob(); }
export async function getBuffer(url) { return (await check(await fetch(url))).arrayBuffer(); }
export async function getText(url) { return (await check(await fetch(url))).text(); }
