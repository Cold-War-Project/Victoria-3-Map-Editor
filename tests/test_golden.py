"""Golden replay tests: every edit type, applied in memory on the sandbox, must give the same result as when
the goldens were recorded. Record again with:  .venv\\Scripts\\python -m pytest tests\\test_golden.py --update-golden
(only from code you trust, and only when the sandbox changed or a change in behaviour was agreed)."""

import json
import os

import pytest

from tests import golden_lib, paths

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden")
CASES_FILE = os.path.join(GOLDEN, "cases.json")
OUT = os.path.join(GOLDEN, "cases")
FINGERPRINT = os.path.join(GOLDEN, "sandbox_fingerprint.json")

with open(CASES_FILE, encoding="utf-8") as _f:
    CASES = json.load(_f)

pytestmark = pytest.mark.sandbox


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _fingerprint():
    return {
        "sandbox": paths.fingerprint([paths.sandbox()]),
        "generated": paths.fingerprint([os.path.normpath(paths.generated_folder())]),
    }


@pytest.fixture(scope="module", autouse=True)
def sandbox_matches(update_golden, project):
    now = _fingerprint()
    if update_golden:
        _write(FINGERPRINT, now)
        return
    if not os.path.isfile(FINGERPRINT):
        pytest.fail("No goldens yet: run with --update-golden once.")
    was = _read(FINGERPRINT)
    if was.get("sandbox") != now.get("sandbox"):
        pytest.fail(
            "The sandbox mod changed since the goldens were recorded, so the goldens no longer apply. "
            "Check out a commit whose tests passed, record them again with --update-golden, then come back."
        )


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_edit_golden(case, ws, update_golden):
    if not update_golden and any(op.get("op") == "pictures" for op in case["ops"]):
        was = _read(FINGERPRINT)
        if was.get("generated") != _fingerprint().get("generated"):
            pytest.skip("Documents/Paradox Interactive/Victoria 3/generated changed since goldens were recorded")
    got = golden_lib.snapshot(ws, case["ops"])
    got = json.loads(json.dumps(got, sort_keys=True))  # same shape as what was written
    path = os.path.join(OUT, case["name"] + ".json")
    if update_golden or not os.path.isfile(path):
        _write(path, got)
        return
    want = _read(path)
    assert want == got, golden_lib.explain(want, got)


def test_checker_golden(project, ws, update_golden):
    """The problem checker on the unedited sandbox."""
    ws.discard()
    from engine import lenses

    got = [
        [i["severity"], i["state"] or "", i["what"], i["fix"], bool(i.get("button"))]
        for i in lenses.check(project)
    ]
    got = sorted(golden_lib.scrub_obj(got, ws), key=json.dumps)  # the checker's order varies between runs
    path = os.path.join(GOLDEN, "checker.json")
    if update_golden or not os.path.isfile(path):
        _write(path, got)
        return
    assert sorted(_read(path), key=json.dumps) == got
