"""Compare a mod with the unmodded game (vanilla), or with another copy of a mod.
"v" below means "the thing compared with", which may be another mod folder.

Province change codes, used by the Changes map mode (highest wins):
    0  unchanged
    1  its state has other changes (provinces list, pops, resources, traits ...)
    2  different owner at the start
    3  now in a different state
    4  new province (not in the game)
"""

import os

CODES = {
    0: "unchanged",
    1: "state details changed",
    2: "owner changed",
    3: "moved to another state",
    4: "new province",
}


def _resources(st):
    """type -> (capped, discovered, undiscovered), joining both ways a state can list resources."""
    out = {}
    for t, n in st["capped_resources"].items():
        out[t] = (n if isinstance(n, int) else 0, 0, 0)
    for r in st["resources"]:
        c = out.get(r["type"], (0, 0, 0))[0]
        out[r["type"]] = (c, r["discovered"], r["undiscovered"])
    return out


def _res_text(t):
    capped, disc, undisc = t
    parts = []
    if capped:
        parts.append(f"{capped} capped")
    if disc:
        parts.append(f"{disc} discovered")
    if undisc:
        parts.append(f"{undisc} undiscovered")
    return ", ".join(parts) or "none"


def _state_changes(m, v, key):
    """List of plain-English differences for one state. Empty list = same as vanilla."""
    ms, vs = m.states.get(key), v.states.get(key)
    if ms and not vs:
        return ["New state (not in the game)"]
    if vs and not ms:
        return ["Removed by the mod"]
    out = []
    mp, vp = set(ms["provinces"]), set(vs["provinces"])
    if mp != vp:
        added, removed = mp - vp, vp - mp
        out.append(f"Provinces: {len(mp)} (was {len(vp)}): {len(added)} added, {len(removed)} removed")

    mo = {t: o["provinces"] for t, o in m.state_owners.get(key, {}).items()}
    vo = {t: o["provinces"] for t, o in v.state_owners.get(key, {}).items()}
    if mo != vo:
        fmt = lambda d: (
            ", ".join(f"{t} ({n})" for t, n in sorted(d.items(), key=lambda kv: -kv[1])) or "nobody"
        )
        out.append(f"Owners: {fmt(mo)} (was {fmt(vo)})")

    mpop = m.state_pops.get(key, {}).get("total", 0)
    vpop = v.state_pops.get(key, {}).get("total", 0)
    if mpop != vpop:
        out.append(f"Population: {mpop:,} (was {vpop:,})")
    mc = set(m.state_pops.get(key, {}).get("by_culture", {}))
    vc = set(v.state_pops.get(key, {}).get("by_culture", {}))
    if mc - vc:
        out.append("New cultures: " + ", ".join(sorted(mc - vc)))
    if vc - mc:
        out.append("Cultures removed: " + ", ".join(sorted(vc - mc)))

    for field, label in (
        ("arable_land", "Arable land"),
        ("subsistence_building", "Subsistence"),
        ("naval_exit_id", "Naval exit"),
    ):
        if ms[field] != vs[field]:
            out.append(f"{label}: {ms[field]} (was {vs[field]})")

    for field, label in (("traits", "trait"), ("arable_resources", "farm type")):
        a, b = set(ms[field]), set(vs[field])
        if a - b:
            out.append(f"Added {label}s: " + ", ".join(sorted(a - b)))
        if b - a:
            out.append(f"Removed {label}s: " + ", ".join(sorted(b - a)))

    mr, vr = _resources(ms), _resources(vs)
    for t in sorted(set(mr) | set(vr)):
        a, b = mr.get(t, (0, 0, 0)), vr.get(t, (0, 0, 0))
        if a != b:
            out.append(f"{t.replace('building_', '').replace('_', ' ')}: {_res_text(a)} (was {_res_text(b)})")

    for kind in ("city", "port", "farm", "mine", "wood"):
        a, b = ms["locators"].get(kind), vs["locators"].get(kind)
        if a != b:
            out.append(f"{kind.capitalize()} locator province: {a} (was {b})")

    mh, vh = set(m.homelands.get(key, [])), set(v.homelands.get(key, []))
    if mh != vh:
        if mh - vh:
            out.append("New homelands: " + ", ".join(sorted(mh - vh)))
        if vh - mh:
            out.append("Homelands removed: " + ", ".join(sorted(vh - mh)))
    mcl, vcl = set(m.claims.get(key, [])), set(v.claims.get(key, []))
    if mcl != vcl:
        out.append(f"Claims: {', '.join(sorted(mcl)) or 'none'} (was {', '.join(sorted(vcl)) or 'none'})")
    return out


class Diff:
    def __init__(self, mod_project, vanilla_project):
        self.m, self.v = mod_project, vanilla_project
        self.state_changes = {}
        for key in set(self.m.states) | set(self.v.states):
            ch = _state_changes(self.m, self.v, key)
            if ch:
                self.state_changes[key] = ch

    def province_code(self, pid):
        m, v = self.m, self.v
        known_v = pid in v.province_state or pid in v.terrain
        if not known_v:
            return 4
        if m.province_state.get(pid) != v.province_state.get(pid):
            return 3
        if m.province_owner.get(pid) != v.province_owner.get(pid):
            return 2
        if m.province_state.get(pid) in self.state_changes:
            return 1
        return 0

    def state(self, key):
        if key not in self.m.states and key not in self.v.states:
            return ["No state with this name in the mod or the game"]
        return self.state_changes.get(key, [])

    def report(self):
        """A plain Markdown list of the map changes, for a hand-over message to the team."""
        m, v = self.m, self.v
        name = lambda k: f"{m.state_name(k) if k in m.states else v.state_name(k)} (`{k}`)"
        s = self.summary()
        base = os.path.basename(v.mod) if v.mod else "the unmodded game"
        lines = [f"## Map changes compared with {base}", ""]
        new = [k for k in m.states if k not in v.states]
        gone = [k for k in v.states if k not in m.states]
        changed = sorted(
            (k for k in self.state_changes if k in m.states and k in v.states), key=lambda k: m.state_name(k)
        )
        moves = {}
        for pid, st in m.province_state.items():
            old = v.province_state.get(pid)
            if old and old != st:
                moves.setdefault((old, st), []).append(pid)
        pc = s["provinces"]
        lines.append(f"- States: {len(new)} new, {len(gone)} removed, {len(changed)} changed")
        lines.append(
            f"- Provinces: {pc.get('moved to another state', 0)} moved to another state, "
            f"{pc.get('owner changed', 0)} with a different starting owner, "
            f"{pc.get('new province', 0)} new, {s['provinces_removed']} removed"
        )
        if s["population"]["now"] != s["population"]["was"]:
            lines.append(
                f"- Starting population: {s['population']['now']:,} (was {s['population']['was']:,})"
            )
        if new:
            lines += ["", "### New states"] + [f"- {name(k)}" for k in sorted(new)]
        if gone:
            lines += ["", "### Removed states"] + [f"- {name(k)}" for k in sorted(gone)]
        if moves:
            lines += ["", "### Provinces moved between states"]
            for (a, b), ps in sorted(moves.items()):
                lines.append(
                    f"- {name(a)} → {name(b)}: {len(ps)} province(s) ({', '.join(sorted(ps)[:12])}"
                    f"{' …' if len(ps) > 12 else ''})"
                )
        if changed:
            lines += ["", "### Changed states"]
            for k in changed:
                lines.append(f"- **{m.state_name(k)}** (`{k}`)")
                lines += [f"  - {c}" for c in self.state_changes[k]]
        if len(lines) == 3:
            lines.append("- No map changes.")
        return "\n".join(lines) + "\n"

    def summary(self):
        m, v = self.m, self.v
        provs = set(m.province_state) | set(m.terrain)
        codes = {}
        for p in provs:
            c = self.province_code(p)
            codes[c] = codes.get(c, 0) + 1
        new_states = sorted(k for k in m.states if k not in v.states)
        removed_states = sorted(k for k in v.states if k not in m.states)
        changed = sorted(k for k in self.state_changes if k in m.states and k in v.states)
        mpop = sum(s.get("total", 0) for s in m.state_pops.values())
        vpop = sum(s.get("total", 0) for s in v.state_pops.values())
        m_tags = {t for t in m.province_owner.values()}
        v_tags = {t for t in v.province_owner.values()}
        return {
            "mod": m.name,
            "compared_with": v.mod or "the unmodded game",
            "provinces": {CODES[c]: n for c, n in sorted(codes.items())},
            "provinces_removed": len((set(v.province_state) | set(v.terrain)) - provs),
            "states_new": len(new_states),
            "states_removed": len(removed_states),
            "states_changed": len(changed),
            "population": {"now": mpop, "was": vpop},
            "countries_at_start": {
                "now": len(m_tags),
                "was": len(v_tags),
                "new": len(m_tags - v_tags),
                "gone": len(v_tags - m_tags),
            },
            "examples": {
                "new_states": new_states[:30],
                "removed_states": removed_states[:30],
                "changed_states": changed[:30],
            },
        }
