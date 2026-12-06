"""Pops and buildings editor (part of the Workspace in edits.py). Owner's pick 2026-12-05: edit what's there,
per state and owner; templates are parked.

Where they live (one owner's part of a state = region_state:TAG inside s:STATE_X):
  common/history/pops        create_pop = { culture = x [religion = y] [pop_type = z] size = n }
  common/history/buildings   create_building = { building = "building_x" add_ownership = { country = { country = "c:TAG"
                             levels = n } building = { type = "building_financial_district" ... levels = n } ... } ... }
                             (a state's buildings can be spread over several files; monuments have level = 1)

Edits change values in place, so comments and the file's layout stay.

  {"op": "state_pops", "state": "STATE_X", "tag": "TAG",
   "pops": [{"i": 0 or null, "culture": "korean", "religion": "" , "size": 900000}, ...]}
      The owner's whole new pop list: "i" is the existing pop's place in the list (null = a new pop); existing
      pops left out are taken out. An empty religion means the culture's own (the line is taken out).
  {"op": "state_buildings", "state": "STATE_X", "tag": "TAG",
   "buildings": [{"id": "0:3", "levels": [20, 5], "add": [owner, ...]},
                 {"building": "building_x", "owners": [owner, ...]}, {"building": "building_y", "levels": [3]}, ...]}
      The owner's whole new building list: "id" is an existing create_building (file number : place), with the
      levels of each of its owner entries in order, and "add" for new owner entries. A new building lists its
      owners ("levels": [n] alone means the country itself). Left out = taken out.
      owner = {"kind": "country" | "financial_district" | "manor_house" | "self" | "company",
               "country": "TAG" (default: the state's owner), "region": "STATE_Y" (financial district,
               manor house), "type": "company_x" (company), "levels": n}
      Owner's pick 2026-12-05: all five kinds the game's create_building accepts (script docs, effects.log).
      The game has no "unowned" levels for normal buildings: only monuments use a bare level = n.
      Financial districts and manor houses are never created on their own line (not in the game's files nor
      CWP's): the game makes one the first time an ownership line names it, in that country's part of that state.
"""

import re

from . import textedit as te
from .card_words import building_name
from .errors import EditError
from .registry import Edit, Route


def _int(v, what, low=0):
    try:
        n = int(str(v).replace(",", "").strip())
    except ValueError:
        raise EditError(f"{what}: {v!r} isn't a whole number.")
    if n < low:
        raise EditError(f"{what} must be at least {low}.")
    return n


def _val(t, b, key):
    m = re.search(r"\b" + key + r'\s*=\s*"?([\w:.]+)"?', t[b["open"] : b["close"]])
    return m.group(1) if m else ""


class PeopleOps:
    def religions(self):
        if getattr(self, "_religions", None) is None:
            found = set()
            for path in self.p.folder_files("common/religions"):
                found |= set(re.findall(r"^(\w+)\s*=\s*\{", self._read(path), re.M))
            self._religions = sorted(found)
        return self._religions

    # ---------- reading ----------

    def _pop_blocks(self, key, tag):
        path = self.pops_path.get(key)
        if not path:
            return None, None, []
        t, sb, rs = self.find_rs(path, key, tag)
        if not rs:
            return path, t, []
        return path, t, [c for c in te.children(t, *te.inner(rs)) if c["key"] == "create_pop"]

    def _building_blocks(self, key, tag):
        """[(file number, path, text, [create_building blocks])] for tag's part of key."""
        out = []
        for fi, path in enumerate(self.building_files):
            t = self.text(path)
            if "s:" + key not in t:
                continue
            sb = self.state_block(t, self.top_block(t), key)
            rs = sb and self.region_state_block(t, sb, tag)
            if rs:
                out.append(
                    (fi, path, t, [c for c in te.children(t, *te.inner(rs)) if c["key"] == "create_building"])
                )
        return out

    def people_info(self, key):
        key = (key or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        owners = sorted({self.powner[x] for x, s in self.pstate.items() if s == key and self.powner.get(x)})
        pops, builds = {}, {}
        for tag in owners:
            _, t, blocks = self._pop_blocks(key, tag)
            pops[tag] = [
                {
                    "i": n,
                    "culture": _val(t, c, "culture"),
                    "religion": _val(t, c, "religion"),
                    "pop_type": _val(t, c, "pop_type"),
                    "size": int(float(_val(t, c, "size") or 0)),
                }
                for n, c in enumerate(blocks)
            ]
            rows = []
            for fi, path, t, blocks in self._building_blocks(key, tag):
                for n, c in enumerate(blocks):
                    entries = []
                    for e, lv in self.owners(t, c):
                        if e is None:
                            entries.append({"who": "monument level", "levels": lv})
                            continue
                        body = t[e["open"] : e["close"]]
                        if e["key"] == "country":
                            who = (re.search(r'country\s*=\s*"?c:(\w+)', body) or [None, tag])[1]
                        elif e["key"] == "building":
                            typ = (re.search(r'type\s*=\s*"?(\w+)', body) or [None, "building"])[1]
                            ctag = (re.search(r'country\s*=\s*"?c:(\w+)', body) or [None, ""])[1]
                            reg = (re.search(r'region\s*=\s*"?(\w+)', body) or [None, ""])[1]
                            if typ == self.bname(t, c) and (not reg or reg == key):
                                who = "the building itself"
                            else:
                                who = f"{typ.replace('building_', '').replace('_', ' ')} of {ctag}" + (
                                    f" in {self.p.state_name(reg)}" if reg and reg != key else ""
                                )
                        else:
                            ctag = (re.search(r'country\s*=\s*"?c:(\w+)', body) or [None, ""])[1]
                            who = (re.search(r'type\s*=\s*"?(\w+)', body) or [None, e["key"]])[1].replace(
                                "company_", "company "
                            ) + (f" ({ctag})" if ctag else "")
                        entries.append({"who": who.strip(), "levels": lv})
                    rows.append({"id": f"{fi}:{n}", "building": self.bname(t, c) or "?", "entries": entries})
            builds[tag] = rows
        state_owners = {}
        for x, s in self.pstate.items():
            if s and self.powner.get(x):
                state_owners.setdefault(s, set()).add(self.powner[x])
        return {
            "state": key,
            "name": self.p.state_name(key),
            "owners": owners,
            "pops": pops,
            "buildings": builds,
            "cultures": sorted(self.cultures()),
            "religions": self.religions(),
            "building_types": sorted(self._building_keys()),
            "companies": self._company_keys(),
            "owner_sites": sorted(self._owner_sites()),
            "state_owners": {s: sorted(v) for s, v in state_owners.items()},
        }

    # ---------- owners of building levels ----------

    def _company_keys(self):
        if getattr(self, "_ckeys", None) is None:
            found = set()
            for path in self.p.folder_files("common/company_types"):
                found |= set(re.findall(r"^(company_\w+)\s*=\s*\{", self._read(path), re.M))
            self._ckeys = sorted(found)
        return self._ckeys

    def _owner_sites(self):
        """Financial districts and manor houses some ownership line already names: {"type:STATE_X:TAG"}."""
        out = set()
        for path in self.building_files:
            t = self.text(path)
            for m in re.finditer(r"\bbuilding\s*=\s*\{([^{}]*)\}", t):
                body = m.group(1)
                typ = re.search(r'\btype\s*=\s*"?(building_(?:financial_district|manor_house))\b', body)
                reg = re.search(r'\bregion\s*=\s*"?(\w+)', body)
                tag = re.search(r'\bcountry\s*=\s*"?c:(\w+)', body)
                if typ and reg and tag:
                    out.add(f"{typ.group(1)}:{reg.group(1)}:{tag.group(1)}")
        return out

    def _owner_entry(self, o, key, tag, bname, eq, sites):
        """The text of one add_ownership entry (no indent) and its plain description."""
        kind = o.get("kind") or "country"
        lv = _int(o.get("levels"), "Levels", 1)
        ctag = (o.get("country") or tag).strip().upper()
        if ctag.startswith("C:"):
            ctag = ctag[2:]
        if kind != "self" and ctag not in self.p.countries:
            raise EditError(f"{ctag or 'An empty tag'} isn't a country in common/country_definitions.")
        if kind == "country":
            return (
                f'country{eq}{{\n\tcountry{eq}"c:{ctag}"\n\tlevels{eq}{lv}\n}}\n',
                f"{lv} owned by {ctag} itself",
            )
        if kind in ("financial_district", "manor_house", "self"):
            if kind == "self":
                typ, reg, ctag = bname, key, tag
            else:
                typ, reg = "building_" + kind, (o.get("region") or "").strip().upper()
                if reg not in self.region_path:
                    raise EditError(f"{reg or 'An empty state'} isn't a state.")
                if typ not in self._building_keys():
                    raise EditError(f"{typ} isn't a building in common/buildings.")
                owns = any(s == reg and self.powner.get(x) == ctag for x, s in self.pstate.items())
                what = kind.replace("_", " ")
                if not owns:
                    raise EditError(
                        f"{ctag} owns no part of {self.p.state_name(reg)}, so it can't have a {what} there. "
                        f"Pick a state {ctag} owns part of, or give {ctag} land there first."
                    )
                if f"{typ}:{reg}:{ctag}" not in sites:
                    self.note(
                        f"This is the first line naming {ctag}'s {what} in {self.p.state_name(reg)}: "
                        f"the game builds it there from this line. Check it in the game."
                    )
                    sites.add(f"{typ}:{reg}:{ctag}")
            desc = (
                "owned by the building itself"
                if kind == "self"
                else f"owned by {ctag}'s {kind.replace('_', ' ')} in {self.p.state_name(reg)}"
            )
            return (
                f'building{eq}{{\n\ttype{eq}"{typ}"\n\tcountry{eq}"c:{ctag}"\n\tlevels{eq}{lv}\n'
                f'\tregion{eq}"{reg}"\n}}\n'
            ), f"{lv} {desc}"
        if kind == "company":
            typ = (o.get("type") or "").strip()
            if typ not in self._company_keys():
                raise EditError(f"{typ or 'An empty name'} isn't a company in common/company_types.")
            return (
                f'company{eq}{{\n\ttype{eq}{typ}\n\tcountry{eq}"c:{ctag}"\n\tlevels{eq}{lv}\n}}\n',
                f"{lv} owned by {typ} ({ctag})",
            )
        raise EditError(f"{kind} isn't a kind of owner.")

    def _add_owner_entries(self, path, key, tag, fi, n, entries):
        """Add owner entries to tag's n-th create_building in key (file path). The same owner gets more levels."""
        for ent in entries:
            t = self.text(path)
            sb = self.state_block(t, self.top_block(t), key)
            rs = self.region_state_block(t, sb, tag)
            c = [x for x in te.children(t, *te.inner(rs)) if x["key"] == "create_building"][n]
            ao = te.child(t, *te.inner(c), "add_ownership")
            if not ao:
                raise EditError(
                    f"{self.bname(t, c)} is a monument (it has no owners), so it can't get owners."
                )
            want = self.entry_key(ent)
            add = int(re.search(r"\blevels\s*=\s*(\d+)", ent).group(1))
            hit = next(
                (
                    x
                    for x, _ in self.owners(t, c)
                    if x and self.entry_key(t[x["start"] : x["close"] + 1]) == want
                ),
                None,
            )
            if hit:
                m = re.search(r"\blevels\s*=\s*(\d+)", t[hit["open"] : hit["close"]])
                a = hit["open"] + m.start(1)
                t = te.replace(t, a, a + len(m.group(1)), str(int(m.group(1)) + add))
            else:
                ind = te.indent_at(t, ao["start"]) + te.step(t)
                cl = te.line_start(t, ao["close"])
                t = te.replace(t, cl, cl, te.reindent(ent, ind))
            self.put(path, t)

    # ---------- edits ----------

    def _check_owner(self, key, tag):
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        if not any(s == key and self.powner.get(x) == tag for x, s in self.pstate.items()):
            raise EditError(f"{tag} owns no part of {self.p.state_name(key)}.")

    def _op_state_pops(self, op):
        key, tag = (op.get("state") or "").upper(), (op.get("tag") or "").upper()
        self._check_owner(key, tag)
        want = op.get("pops")
        if not isinstance(want, list):
            raise EditError("No pop list given.")
        cultures, religions = set(self.cultures()), set(self.religions())
        for w in want:
            if w.get("culture") not in cultures:
                raise EditError(f"{w.get('culture') or 'An empty culture'} isn't a culture.")
            if w.get("religion") and w["religion"] not in religions:
                raise EditError(f"{w['religion']} isn't a religion.")
            w["size"] = _int(w.get("size"), "A pop's size", 1)
        path, t, blocks = self._pop_blocks(key, tag)
        if not path:
            files = self.p.folder_files("common/history/pops")
            if not files:
                raise EditError("The mod and the game have no common/history/pops files.")
            path = next((f for f in files if self.p.mod and f.startswith(self.p.mod)), files[0])
            self.pops_path[key] = path
        keep = {w["i"] for w in want if w.get("i") is not None}
        before = sum(int(float(_val(t, c, "size") or 0)) for c in blocks) if blocks else 0
        # change or take out the existing ones, last first so the places stay right
        for n in reversed(range(len(blocks))):
            path_, t, blocks = self._pop_blocks(key, tag)
            c = blocks[n]
            if n not in keep:
                s, e = te.whole_lines(t, c)
                self.put(path, t[:s] + t[e:])
                continue
            w = next(x for x in want if x.get("i") == n)
            body = t[c["open"] : c["close"] + 1]
            new = body
            for k in ("culture", "size"):
                new = re.sub(
                    r"(\b" + k + r'\s*=\s*)("?)[\w.]+\2',
                    lambda m: f"{m.group(1)}{m.group(2)}{w[k]}{m.group(2)}",
                    new,
                    count=1,
                )
            if re.search(r"\breligion\s*=", new):
                if w.get("religion"):
                    new = re.sub(
                        r'(\breligion\s*=\s*)("?)\w+\2',
                        lambda m: f"{m.group(1)}{m.group(2)}{w['religion']}{m.group(2)}",
                        new,
                        count=1,
                    )
                else:
                    new = re.sub(r"\n[ \t]*religion\s*=\s*\"?\w+\"?[ \t]*(?=\n)", "", new, count=1)
                    new = re.sub(r"[ \t]*\breligion\s*=\s*\"?\w+\"?", "", new, count=1)
            elif w.get("religion"):
                m = re.search(r"\n([ \t]*)culture\s*=[^\n]*", new)
                if m:
                    new = new[: m.end()] + f"\n{m.group(1)}religion = {w['religion']}" + new[m.end() :]
                else:
                    new = re.sub(
                        r"(\bculture\s*=\s*\"?\w+\"?)",
                        lambda mm: f"{mm.group(1)} religion = {w['religion']}",
                        new,
                        count=1,
                    )
            if new != body:
                self.put(path, t[: c["open"]] + new + t[c["close"] + 1 :])
        for w in want:
            if w.get("i") is None:
                rel = f"\treligion = {w['religion']}\n" if w.get("religion") else ""
                self._pops_new(
                    path,
                    key,
                    tag,
                    f"create_pop = {{\n\tculture = {w['culture']}\n{rel}\tsize = {w['size']}\n}}\n",
                )
        after = sum(w["size"] for w in want)
        self.note(
            f"{tag}'s pops in {self.p.state_name(key)}: {len(want)} pop(s), {after:,} people (was {before:,})."
        )

    def _pops_new(self, path, key, tag, blk):
        """Add a new create_pop at the end of tag's part (never merged into another pop)."""
        t = self.ensure_region_state(path, key, tag)
        t, sb, rs = self.find_rs(path, key, tag)
        ind = te.indent_at(t, rs["start"]) + te.step(t)
        cl = te.line_start(t, rs["close"])
        self.put(path, te.replace(t, cl, cl, te.reindent(blk, ind)))

    def _op_state_buildings(self, op):
        key, tag = (op.get("state") or "").upper(), (op.get("tag") or "").upper()
        self._check_owner(key, tag)
        want = op.get("buildings")
        if not isinstance(want, list):
            raise EditError("No building list given.")
        kinds = self._building_keys()
        have = {}
        for fi, path, t, blocks in self._building_blocks(key, tag):
            for n, c in enumerate(blocks):
                have[f"{fi}:{n}"] = (fi, n)
        keep = {w["id"]: w for w in want if w.get("id")}
        bad = [i for i in keep if i not in have]
        if bad:
            raise EditError("The building list changed since it was shown; press Show again.")
        # owner entries, checked before anything changes: [(text, description)] for each wanted building
        sites = self._owner_sites()
        eq_of = lambda path: "=" if "create_building={" in self.text(path) else " = "
        files = self.building_files_with(key) or self.building_files
        new_path = next((f for f in files if self.p.mod and f.startswith(self.p.mod)), files[0])
        prepared, owner_lines, kept, fresh = {}, [], [], []
        for k, w in enumerate(want):
            if w.get("id"):
                path = self.building_files[have[w["id"]][0]]
                t = self.text(path)
                sb = self.state_block(t, self.top_block(t), key)
                rs = self.region_state_block(t, sb, tag)
                bname = self.bname(
                    t,
                    [x for x in te.children(t, *te.inner(rs)) if x["key"] == "create_building"][
                        have[w["id"]][1]
                    ],
                )
                owners = w.get("add") or []
            else:
                path, bname = new_path, w.get("building") or ""
                if bname not in kinds:
                    raise EditError(f"{bname or 'An empty name'} isn't a building in common/buildings.")
                owners = w.get("owners") or [{"kind": "country", "levels": (w.get("levels") or [1])[0]}]
                if not owners:
                    raise EditError(f"The new {bname} has no owners.")
            prepared[k] = [self._owner_entry(o, key, tag, bname, eq_of(path), sites) for o in owners]
            (kept if w.get("id") else fresh).append(bname)
            owner_lines += [
                f"{bname.replace('building_', '').replace('_', ' ')}: {d}" for _, d in prepared[k]
            ]
        for bname in sorted(set(fresh) & set(kept)):
            self.note(
                f"{tag} already has a {bname} in {self.p.state_name(key)}. Two of them can clash in the game "
                f"(it keeps the higher level), so it's safer to add owners to the one already there."
            )
        changed, removed, added = 0, 0, 0
        # by file, last block first, so the places stay right
        for fi in sorted({v[0] for v in have.values()}):
            path = self.building_files[fi]
            ns = sorted((v[1] for v in have.values() if v[0] == fi), reverse=True)
            for n in ns:
                t = self.text(path)
                sb = self.state_block(t, self.top_block(t), key)
                rs = self.region_state_block(t, sb, tag)
                c = [x for x in te.children(t, *te.inner(rs)) if x["key"] == "create_building"][n]
                w = keep.get(f"{fi}:{n}")
                if w is None:
                    s, e = te.whole_lines(t, c)
                    self.put(path, t[:s] + t[e:])
                    removed += 1
                    continue
                lv = [_int(x, "Levels", 0) for x in (w.get("levels") or [])]
                entries = self.owners(t, c)
                if len(lv) != len(entries):
                    raise EditError("The building list changed since it was shown; press Show again.")
                extra = prepared[next(i for i, x in enumerate(want) if x is w)]
                if not any(lv) and not extra:
                    s, e = te.whole_lines(t, c)
                    self.put(path, t[:s] + t[e:])
                    removed += 1
                    continue
                new_t = t
                for (e, old), v in sorted(
                    zip(entries, lv), key=lambda x: -(x[0][0]["start"] if x[0][0] else c["open"])
                ):
                    if v == old:
                        continue
                    if e is None:
                        m = re.search(r"\blevels?\s*=\s*(\d+)", new_t[c["open"] : c["close"]])
                        a = c["open"] + m.start(1)
                        new_t = new_t[:a] + str(v) + new_t[a + len(m.group(1)) :]
                    elif v == 0:
                        s, e2 = te.whole_lines(new_t, e)
                        new_t = new_t[:s] + new_t[e2:]
                    else:
                        m = re.search(r"\blevels\s*=\s*(\d+)", new_t[e["open"] : e["close"]])
                        a = e["open"] + m.start(1)
                        new_t = new_t[:a] + str(v) + new_t[a + len(m.group(1)) :]
                if new_t != t:
                    self.put(path, new_t)
                if extra:
                    self._add_owner_entries(path, key, tag, fi, n, [x for x, _ in extra])
                if new_t != t or extra:
                    changed += 1
        for k, w in enumerate(want):
            if w.get("id"):
                continue
            name, path = w["building"], new_path
            eq = eq_of(path)
            ents = "".join(te.reindent(x, "\t\t") for x, _ in prepared[k])
            blk = (
                f'create_building{eq}{{\n\tbuilding{eq}"{name}"\n\tadd_ownership{eq}{{\n{ents}'
                f"\t}}\n\treserves{eq}1\n}}\n"
            )
            t = self.ensure_region_state(path, key, tag)
            t, sb, rs = self.find_rs(path, key, tag)
            ind = te.indent_at(t, rs["start"]) + te.step(t)
            cl = te.line_start(t, rs["close"])
            self.put(path, te.replace(t, cl, cl, te.reindent(blk, ind)))
            added += 1
        if not (changed or removed or added):
            raise EditError("Nothing changed.")
        self.note(
            f"{tag}'s buildings in {self.p.state_name(key)}: "
            + ", ".join(
                x
                for x in (
                    f"{changed} changed" if changed else "",
                    f"{removed} taken out" if removed else "",
                    f"{added} added (the game picks their production methods)" if added else "",
                )
                if x
            )
            + "."
        )
        if owner_lines:
            self.note("New owner levels: " + "; ".join(owner_lines) + ".")


# ---------- what each edit is called, and its test card steps ----------


def describe_state_buildings(p, op):
    return f"{op.get('tag')}'s buildings in {p.state_name(op.get('state', ''))}"


def card_state_buildings(c, op):
    key, tag = (op.get("state") or "").upper(), (op.get("tag") or "").upper()
    c.add(
        f"Click {c.where(key)}, then {c.cname(tag)}'s part of it, and open its buildings. "
        "The building levels should match what you set in the editor."
    )
    foreign = []
    for w in op.get("buildings") or []:
        name = building_name(w.get("building") or "") if w.get("building") else "the changed building"
        for o in (w.get("add") or []) + (w.get("owners") or []):
            kind, lv, ctag = o.get("kind"), o.get("levels"), (o.get("country") or tag).upper()
            if kind in ("financial_district", "manor_house"):
                word = kind.replace("_", " ")
                reg = (o.get("region") or "").upper()
                c.add(
                    f"Click a {name} building there and open its Ownership tab: {lv} level(s) should belong to "
                    f"{c.cname(ctag)}'s {word} in {c.sname(reg)}."
                )
                if (reg, ctag, word) not in foreign:
                    foreign.append((reg, ctag, word))
            elif kind == "company":
                c.add(
                    f"In {name}'s Ownership tab: {lv} level(s) should belong to the company {o.get('type')} ({c.cname(ctag)})."
                )
            elif kind == "c":
                c.add(
                    f"In {name}'s Ownership tab: {lv} level(s) should be owned by the building itself (its own owners)."
                )
    for reg, ctag, word in foreign:
        c.add(
            f"Click {c.where(reg)}, then {c.cname(ctag)}'s part of it, and open its buildings: "
            f"a {word} should be there (the game builds it from the ownership line, even if it's new)."
        )


def describe_state_pops(p, op):
    return f"{op.get('tag')}'s pops in {p.state_name(op.get('state', ''))}"


def card_state_pops(c, op):
    key, tag = (op.get("state") or "").upper(), (op.get("tag") or "").upper()
    total = sum(int(x.get("size") or 0) for x in op.get("pops") or [])
    cults = sorted({x.get("culture") for x in op.get("pops") or [] if x.get("culture")})
    c.add(
        f"Click {c.where(key)}, then {c.cname(tag)}'s part of it, and open Population: about {total:,} people "
        f"(the game rounds a little), of these cultures: {', '.join(cults) or 'none'}."
    )


EDITS = [
    Edit(
        "state_buildings",
        apply=PeopleOps._op_state_buildings,
        describe=describe_state_buildings,
        card=card_state_buildings,
    ),
    Edit("state_pops", apply=PeopleOps._op_state_pops, describe=describe_state_pops, card=card_state_pops),
]


def _people_route(r):
    return r.ws.people_info(r.q.get("state", ""))


ROUTES = [Route("/api/edit/people", _people_route, workspace=True, replay=True)]
