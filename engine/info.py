"""Questions about a loaded project: info on one thing, and search.

Every function returns plain dicts and lists, so the command line and the
browser show exactly the same answers.
"""

from .pdx import prov_id


def _top(d, n=8):
    return sorted(d.items(), key=lambda kv: -kv[1])[:n]


def state_info(p, key):
    key = key.upper()
    if key not in p.states and not key.startswith("STATE_") and ("STATE_" + key) in p.states:
        key = "STATE_" + key
    st = p.states.get(key)
    if not st:
        return None
    pops = p.state_pops.get(key, {})
    owners = []
    for tag, o in p.state_owners.get(key, {}).items():
        owners.append(
            {
                "tag": tag,
                "name": p.country_name(tag),
                "provinces": o["provinces"],
                "state_type": o["type"] or "incorporated",
            }
        )
    return {
        "kind": "state",
        "key": key,
        "name": p.state_name(key),
        "id": st["id"],
        "defined_in": f"{st['file']} ({st['from']})",
        "sea": st["is_sea"],
        "province_count": len(st["provinces"]),
        "owners": owners,
        "homelands": p.homelands.get(key, []),
        "claims": p.claims.get(key, []),
        "population": pops.get("total", 0),
        "top_cultures": _top(pops.get("by_culture", {})),
        "pops_by_country": _top(pops.get("by_country", {}), 20),
        "pop_types": _top(pops.get("by_type", {}), 20),
        "subsistence_building": st["subsistence_building"],
        "traits": st["traits"],
        "arable_land": st["arable_land"],
        "arable_resources": st["arable_resources"],
        "capped_resources": st["capped_resources"],
        "resources": st["resources"],
        "naval_exit_id": st["naval_exit_id"],
        "locators": {k: {"province": v, "name": p.hub_names(key).get(k)} for k, v in st["locators"].items()},
    }


def province_info(p, pid):
    pid = prov_id(pid)
    state = p.province_state.get(pid)
    owner = p.province_owner.get(pid)
    kind = "sea" if pid in p.seas else "lake" if pid in p.lakes else "land"
    locator_of = [k for k, v in (p.states.get(state, {}).get("locators") or {}).items() if v == pid]
    return {
        "kind": "province",
        "id": pid,
        "type": kind,
        "terrain": p.terrain.get(pid),
        "state": state,
        "state_name": p.state_name(state) if state else None,
        "owner": owner,
        "owner_name": p.country_name(owner) if owner else None,
        "is_locator_for": locator_of,
    }


def country_info(p, tag):
    tag = tag.upper()
    c = p.countries.get(tag)
    if not c:
        return None
    states = []
    pop = 0
    for skey, owners in p.state_owners.items():
        if tag in owners:
            sp = p.state_pops.get(skey, {}).get("by_country", {}).get(tag, 0)
            pop += sp
            states.append(
                {
                    "key": skey,
                    "name": p.state_name(skey),
                    "provinces": owners[tag]["provinces"],
                    "population": sp,
                    "state_type": owners[tag]["type"] or "incorporated",
                }
            )
    states.sort(key=lambda s: -s["population"])
    return {
        "kind": "country",
        "tag": tag,
        "name": p.country_name(tag),
        "color": c["color"],
        "tier": c["tier"],
        "type": c["type"],
        "capital": c["capital"],
        "cultures": c["cultures"],
        "defined_in": c["file"],
        "population": pop,
        "state_count": len(states),
        "states": states,
    }


def find(p, text, limit=60):
    """Search names, keys, city names, province ids, resources, traits and cultures."""
    q = text.strip().lower()
    if not q:
        return []
    hits = []

    def add(kind, key, label, why):
        hits.append({"kind": kind, "key": key, "label": label, "why": why})

    # province id
    if q.startswith("x") and len(q) == 7:
        pid = prov_id(q)
        if pid in p.province_state or pid in p.terrain:
            add("province", pid, pid, "province id")

    for key, st in p.states.items():
        name = p.state_name(key)
        if q in key.lower() or q in name.lower():
            add("state", key, name, "state name")
            continue
        for kind, hub in p.hub_names(key).items():
            if q in hub.lower():
                add("state", key, name, f"{kind}: {hub}")
                break
        else:
            res = [r["type"] for r in st["resources"]] + list(st["capped_resources"]) + st["arable_resources"]
            match = [r for r in res if r and q in r.lower()]
            if match:
                add("state", key, name, "resource: " + ", ".join(sorted(set(match))))
                continue
            tr = [t for t in st["traits"] if q in t.lower()]
            if tr:
                add("state", key, name, "trait: " + ", ".join(tr))
                continue
            cult = [c for c in p.state_pops.get(key, {}).get("by_culture", {}) if q in c.lower()]
            if cult:
                add("state", key, name, "pops of culture: " + ", ".join(cult))

    for tag in p.countries:
        name = p.country_name(tag)
        if q == tag.lower() or q in name.lower():
            add("country", tag, name, "country")

    order = {"province": 0, "country": 1, "state": 2}
    hits.sort(key=lambda h: (order[h["kind"]], h["why"] != "state name", h["label"]))
    return hits[: max(1, min(limit, 2000))]
