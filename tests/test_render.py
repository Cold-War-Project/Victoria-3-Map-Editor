"""The render command: the same pictures and the same key as before, for a few areas and map modes.
Pictures go to a temporary folder; the sandbox is only read."""

import hashlib
import json
import os

import pytest
from PIL import Image

pytestmark = pytest.mark.sandbox

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "render.json")

CASES = {
    "brandenburg owners": dict(states=["STATE_BRANDENBURG"], mode="owners", size=800),
    "suez seazones": dict(states=["STATE_SINAI"], mode="seazones", size=800),
    "box states no routes": dict(box=(4300, 600, 4700, 900), mode="states", size=600, routes=False),
    "brandenburg provinces": dict(states=["STATE_BRANDENBURG"], mode="provinces", size=1600),
    "brandenburg arable": dict(states=["STATE_BRANDENBURG"], mode="lens:arable", size=800),
}


def test_render(clean_ws, tmp_path, update_golden):
    from engine import render

    got = {}
    for name, kw in CASES.items():
        out = str(tmp_path / (name + ".png"))
        res = render.render(clean_ws.p, out=out, **kw)
        with Image.open(out) as im:
            pixels = hashlib.sha1(im.convert("RGB").tobytes()).hexdigest()
        res.pop("path")
        got[name] = dict(res, pixels=pixels)
    got = json.loads(json.dumps(got))
    if update_golden or not os.path.isfile(GOLDEN):
        with open(GOLDEN, "w", encoding="utf-8", newline="\n") as f:
            json.dump(got, f, indent=1, sort_keys=True)
            f.write("\n")
        return
    with open(GOLDEN, encoding="utf-8") as f:
        want = json.load(f)
    assert got == want
