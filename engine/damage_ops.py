"""War damage follows split states (part of the Workspace in edits.py).

CWP writes each state's start-up war damage per owner inside the state's history block
(common/history/states), one line each:
    region_state:DDR = { add_devastation = 60 } # start_history devastation: war damage 0.58, ground
Found in the West Berlin test (2026-12-05): giving part of Brandenburg to FRA/GBR/USA left the new parts with
no damage. Owner's picks (2026-12-05): a new owner's part copies the old owner's number; Give and New state
carry it along (Move doesn't, both states already have their own); old splits get a Problems note and a
fix button (op war_damage_fix).

Lines for an owner that no longer owns anything in the state are taken out (the game would apply them to
nothing).
"""

import re

from . import textedit as te
from .errors import EditError
from .registry import Edit, Route

DMG_RE = re.compile(
    r"^([ \t]*)region_state:(\w+)\s*=\s*\{\s*add_devastation\s*=\s*(-?[\d.]+)\s*\}[^\n]*\n?", re.M
)


def _num(v):
    f = float(v)
    return int(f) if f == int(f) else f


class DamageOps:
    def damage_lines(self, key):
        """{tag: number} of the war damage lines in key's history."""
        path = self.history_path.get(key)
        if not path:
            return {}
        t = self.text(path)
        sb = self.state_block(t, self.history_root(t), key)
        if not sb:
            return {}
        return {m.group(2): _num(m.group(3)) for m in DMG_RE.finditer(t, sb["open"], sb["close"])}

    def _owners_of(self, key):
        return {self.powner[x] for x, s in self.pstate.items() if s == key and self.powner.get(x)}

    def damage_sync(self, key, fallback=None, copied_from=""):
        """Give every owner in key a war damage line and drop lines of owners who left.
        fallback: {tag: number} to copy per owner, or a single number for any owner without one."""
        have = self.damage_lines(key)
        owners = self._owners_of(key)
        if isinstance(fallback, dict):
            per_tag, any_val = fallback, None
        else:
            per_tag, any_val = {}, fallback
        add, info = [], []
        for tag in sorted(owners - set(have)):
            v = per_tag.get(tag, any_val)
            if v is None or not float(v):
                continue
            add.append(
                f"region_state:{tag} = {{ add_devastation = {v} }} # war damage copied by the map editor{copied_from}"
            )
            info.append(f"{tag} ({v})")
        gone = [tag for tag in have if tag not in owners]
        if gone:
            path = self.history_path[key]
            t = self.text(path)
            sb = self.state_block(t, self.history_root(t), key)
            cut = [m for m in DMG_RE.finditer(t, sb["open"], sb["close"]) if m.group(2) in gone]
            for m in reversed(cut):
                t = t[: m.start()] + t[m.end() :]
            self.put(path, t)
            self.note(
                f"{self.p.state_name(key)}: took out the war damage line(s) of {', '.join(gone)}, which no longer own land there."
            )
        if add:
            self.history_lines_add(key, add)
            self.note(f"{self.p.state_name(key)}: war damage for {', '.join(info)}{copied_from}.")
        return len(add), len(gone)

    def damage_missing(self):
        """Owners in a state that has war damage lines, but none of their own: [{state, name, tag, value, from}]."""
        out = []
        land = {}  # {state: {tag: provinces}}, in one pass over the provinces
        for x, s in self.pstate.items():
            tag = self.powner.get(x)
            if tag:
                d = land.setdefault(s, {})
                d[tag] = d.get(tag, 0) + 1
        blocks = {}  # {path: {state: {tag: number}}}, each history file read once
        for key in sorted(self.history_path):
            owners = set(land.get(key, {}))
            if not owners:
                continue
            path = self.history_path[key]
            if path not in blocks:
                txt = self.text(path)
                blocks[path] = {}
                if "add_devastation" in txt:
                    for c in te.children(txt, *te.inner(self.history_root(txt))):
                        k = c["key"][2:] if c["key"].startswith("s:") else c["key"]
                        lines = {
                            m.group(2): _num(m.group(3)) for m in DMG_RE.finditer(txt, c["open"], c["close"])
                        }
                        if lines:
                            blocks[path][k] = lines
            have = blocks[path].get(key)
            if not have:
                continue
            missing = sorted(owners - set(have))
            if not missing:
                continue
            # copy from the owner with the most land among those with a line
            counts = land.get(key, {})
            src = max(have, key=lambda t: (counts.get(t, 0), have[t]))
            for tag in missing:
                out.append(
                    {
                        "state": key,
                        "name": self.p.state_name(key),
                        "tag": tag,
                        "value": have[src],
                        "from": src,
                    }
                )
        return out

    def _op_war_damage_fix(self, op):
        want = set(op.get("states") or [])
        miss = [m for m in self.damage_missing() if not want or m["state"] in want]
        if not miss:
            raise EditError("Every owner in a war-damaged state already has its own war damage line.")
        by_state = {}
        for m in miss:
            by_state.setdefault(m["state"], m)
        for key, m in by_state.items():
            self.damage_sync(key, m["value"], f" from {m['from']}")


# ---------- what each edit is called, and its test card steps ----------


def describe_war_damage_fix(p, op):
    return "Add missing war damage lines" + (f" in {', '.join(op['states'])}" if op.get("states") else "")


def card_war_damage_fix(c, op):
    keys = op.get("states") or sorted({n.split(":")[0] for n in c.notes if "war damage for" in n})
    for key in op.get("states") or []:
        c.add(
            f"Click {c.where(key)} and hover each owner's part: each should show devastation (war damage) now."
        )
    if not op.get("states"):
        c.add(
            "Click a few of the states that got war damage ("
            + ", ".join(keys[:6])
            + "): each owner's part should show devastation."
        )


EDITS = [
    Edit(
        "war_damage_fix",
        apply=DamageOps._op_war_damage_fix,
        describe=describe_war_damage_fix,
        card=card_war_damage_fix,
    ),
]


def _damage_route(r):
    return {"missing": r.ws.damage_missing()}


ROUTES = [Route("/api/edit/damage", _damage_route, workspace=True, replay=True)]
