"""Export frozen v1 JSON-op equivalence fixtures for every registered edit type.

Run from repo root:
    .venv\\Scripts\\python tests/tools/export_v1_op_fixtures.py
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine import edits, registry  # noqa: E402
from engine.project import Project  # noqa: E402
from tests import paths  # noqa: E402

GOLDEN_DIR = os.path.join(ROOT, "tests", "golden")
CASES_PATH = os.path.join(GOLDEN_DIR, "cases.json")
CASES_OUT_DIR = os.path.join(GOLDEN_DIR, "cases")
OUT_PATH = os.path.join(GOLDEN_DIR, "v1_op_fixtures.json")


def _select_best_cases(reg_ops, cases):
    """Pick one canonical succeeding sequence per registered op from v1 golden cases."""
    by_op = {}
    for c in cases:
        gpath = os.path.join(CASES_OUT_DIR, c["name"] + ".json")
        if not os.path.isfile(gpath):
            continue
        with open(gpath, encoding="utf-8") as f:
            g = json.load(f)
        if g.get("error") is not None:
            continue
        for op in c["ops"]:
            by_op.setdefault(op["op"], []).append((len(c["ops"]), c["name"], c["ops"], op))

    selected = {}
    for name in reg_ops:
        if name in by_op:
            by_op[name].sort(key=lambda x: (x[0], x[1]))
            _, case_name, ops_seq, target_op = by_op[name][0]
            selected[name] = {
                "op": name,
                "source_case": case_name,
                "ops": ops_seq,
                "expected_op_json": target_op,
                "replay_mode": "ok",
            }
        elif name == "canal_model":
            # Use the built-in Kiel model variant so replay works cleanly without Blender
            op_json = {
                "op": "canal_model",
                "key": "v1_fixture_canal",
                "points": [[2286, 1062], [2286.5, 1057.5], [2286, 1053]],
                "model": "kiel",
            }
            selected[name] = {
                "op": name,
                "source_case": "v1_kiel_canonical",
                "ops": [op_json],
                "expected_op_json": op_json,
                "replay_mode": "ok",
            }
        elif name == "pictures":
            op_json = {"op": "pictures"}
            selected[name] = {
                "op": name,
                "source_case": "pictures",
                "ops": [op_json],
                "expected_op_json": op_json,
                "replay_mode": "requires_generated",
            }
        else:
            raise RuntimeError(f"No v1 fixture candidate found for registered op: {name}")
    return selected


def main():
    reg_ops = sorted(registry.edits().keys())
    with open(CASES_PATH, encoding="utf-8") as f:
        cases = json.load(f)

    selected = _select_best_cases(reg_ops, cases)

    sandbox = paths.sandbox()
    game = paths.game()
    p = Project(sandbox, game)
    ws = edits.Workspace(p)
    ws.replay()

    fixtures = []
    for name in reg_ops:
        entry = selected[name]
        op_json = entry["expected_op_json"]
        desc = edits.describe(p, op_json)
        entry["input_description"] = desc
        entry["v1_describe"] = desc

        ws.discard()
        if entry["replay_mode"] == "ok":
            for op in entry["ops"]:
                ws.apply(json.loads(json.dumps(op)))
            entry["v1_changed_file_count"] = len(ws.changed_files())
            entry["v1_changed_bin_count"] = len(ws.changed_bins())
            entry["v1_pmap_changed"] = bool(ws.pmap_changed())
        else:
            try:
                for op in entry["ops"]:
                    ws.apply(json.loads(json.dumps(op)))
                entry["v1_expected_error"] = None
            except edits.EditError as e:
                entry["v1_expected_error"] = str(e)
        ws.discard()
        fixtures.append(entry)

    payload = {
        "schema_version": 1,
        "op_count": len(fixtures),
        "fixtures": fixtures,
    }
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    print(f"Exported {len(fixtures)} frozen v1 op fixtures to {OUT_PATH}")


if __name__ == "__main__":
    main()
