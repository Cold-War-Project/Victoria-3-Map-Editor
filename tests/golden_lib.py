"""Golden snapshots: what an edit (or a short chain of edits) does to the files, in memory.

A snapshot holds, for one case:
- each changed text file as a unified diff against the file as it is on disk (plus a hash of the whole text),
- a hash of each changed binary file, and of the edited province picture,
- the plain-words notes and describe() title of each edit,
- the test card steps the edits would get,
- the checker's new and fixed problems (what Review and save shows),
- or the error the edit raised.
Paths are written relative to <MOD> and <GAME>, and today's date as <TODAY>, so goldens don't depend on
where the folders are or what day it is.
"""

import datetime
import difflib
import hashlib
import json
import os

MAX_DIFF_LINES = 400


def scrub(text, ws):
    if not isinstance(text, str):
        return text
    p = ws.p
    for real, tag in ((p.mod, "<MOD>"), (p.game, "<GAME>")):
        if real:
            text = text.replace(real, tag).replace(real.replace("\\", "/"), tag)
    return text.replace(datetime.date.today().isoformat(), "<TODAY>")


def scrub_obj(obj, ws):
    if isinstance(obj, str):
        return scrub(obj, ws)
    if isinstance(obj, list):
        return [scrub_obj(x, ws) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub_obj(v, ws) for k, v in obj.items()}
    return obj


def sha1(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha1(data).hexdigest()


def rel(ws, path):
    p = ws.p
    for base, tag in ((p.mod, "<MOD>"), (p.game, "<GAME>")):
        if base and os.path.normcase(path).startswith(os.path.normcase(base) + os.sep):
            return tag + "/" + os.path.relpath(path, base).replace("\\", "/")
    return path.replace("\\", "/")


def files_now(ws):
    """{relative path: {sha1, diff, created}} of text files that differ from disk."""
    out = {}
    for k, text in ws.files.items():
        o = ws.orig[k]
        if text == o[1]:
            continue
        text_s, orig_s = scrub(text, ws), scrub(o[1], ws)
        diff = list(difflib.unified_diff(orig_s.split("\n"), text_s.split("\n"), lineterm="", n=1))[2:]
        entry = {
            "sha1": sha1(text_s),
            "lines": text_s.count("\n") + 1,
            "created": len(o) > 3,
            "format": o[2] if isinstance(o[2], dict) else str(o[2]),
        }
        if len(diff) > MAX_DIFF_LINES:
            entry["diff_lines"] = len(diff)
            diff = diff[:MAX_DIFF_LINES] + ["... (cut)"]
        entry["diff"] = diff
        out[rel(ws, o[0])] = entry
    return dict(sorted(out.items()))


def bins_now(ws):
    out = {}
    for path, data in ws.changed_bins():
        out[rel(ws, path)] = None if data is None else sha1(data)
    return dict(sorted(out.items()))


def png_now(ws):
    if not ws.pmap_changed():
        return None
    return sha1(ws.pmap.tobytes())


def card_now(ws):
    from engine.test_card import Card

    try:
        c = Card(ws)
        for n in ws.notes:
            c.edit(n["op"], n["notes"])
        return {"steps": c.checks, "states": c.states, "fleet": c.fleet, "run": c.run}
    except Exception as e:  # noqa: BLE001 - the card itself is what's being recorded
        return {"error": f"{type(e).__name__}: {e}"}


def problems_now(ws):
    pv = ws.preview()
    key = lambda i: [i["severity"], i["state"] or "", i["what"]]
    return {
        "new": sorted(key(i) for i in pv["new_problems"]),
        "fixed": sorted(key(i) for i in pv["fixed_problems"]),
        "files": sorted(f["rel"] for f in pv["files"]),
    }


def snapshot(ws, ops):
    """Apply ops to a clean workspace and describe the result."""
    from engine import edits

    ws.discard()
    out = {"ops": ops, "error": None}
    done = []
    for op in ops:
        op = json.loads(json.dumps(op))
        try:
            ws.apply(op)
        except Exception as e:  # noqa: BLE001 - the error is what's being recorded
            out["error"] = f"{type(e).__name__}: {e}"
            out["failed_at"] = len(done)
            out["ops_kept_after_error"] = len(ws.ops)
            break
        done.append(op)
    out["describe"] = [edits.describe(ws.p, op) for op in done]
    out["notes"] = [{"what": n["what"], "notes": n["notes"]} for n in ws.notes]
    out["files"] = files_now(ws)
    out["bins"] = bins_now(ws)
    out["png"] = png_now(ws)
    out["card"] = card_now(ws) if done else None
    out["problems"] = problems_now(ws) if done else None
    out = scrub_obj(out, ws)
    out["ops"] = ops
    ws.discard()
    return out


def explain(want, got):
    """First difference between two snapshots, in a short readable form."""
    for k in ("error", "describe", "notes", "files", "bins", "png", "card", "problems"):
        if want.get(k) != got.get(k):
            if k == "files":
                for f in sorted(set(want[k] or {}) | set(got[k] or {})):
                    a, b = (want[k] or {}).get(f), (got[k] or {}).get(f)
                    if a != b:
                        if not a or not b:
                            return f"files: {f} only in {'new' if b else 'golden'}"
                        d = list(
                            difflib.unified_diff(a["diff"], b["diff"], "golden", "now", lineterm="", n=1)
                        )
                        return f"files: {f} differs\n" + "\n".join(d[:40])
            return f"{k}:\n golden: {json.dumps(want.get(k), ensure_ascii=False)[:1500]}\n now:    {json.dumps(got.get(k), ensure_ascii=False)[:1500]}"
    return "no difference"
