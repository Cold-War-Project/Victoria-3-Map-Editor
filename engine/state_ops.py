"""Making, merging and removing states (part of the Workspace in edits.py).

Where a state is named, and what these edits do there (standard Victoria 3 state-split files):
- map_data/state_regions: the state itself (id, provinces, locators, land and resources).
- common/history/states, pops, buildings: owners, pops, buildings (moved like any province move).
- common/strategic_regions (every state must be in one) and common/geographic_regions (lists used
  by scripts). If the mod has no copy of such a file, the game's file is copied into the mod with a
  note at the top saying what changed, as the team did for STATE_COASTAL_PLAIN.
- The name: a localisation file (new states only).
- capital = in common/country_definitions, and s:STATE_X in other start-up history files: changed on merge.
- Everything else that names the state (events, scripts, ...) is listed for a person to check.
- The city/farm/mine/wood/port pictures (gfx/map/map_object_data, one instance per state id):
  taken out on merge and remove; for a new state, "pictures" copies the positions the game
  works out the first time it loads the mod (Documents\\...\\Victoria 3\\generated).
"""

import datetime
import os
import re

from . import locations, naming
from . import textedit as te
from .card_words import KIND_WORD
from .coords import game_z, picture_row
from .errors import EditError
from .paths import norm
from .pdx import cid, prov_id
from .registry import Edit, custom_shares

LISTS = (("common/strategic_regions", "states"), ("common/geographic_regions", "state_regions"))
REF_FOLDERS = ("common", "events", "gui", "map_data")
HANDLED = (
    "map_data/state_regions/",
    "common/history/states/",
    "common/history/pops/",
    "common/history/buildings/",
    "common/strategic_regions/",
    "common/geographic_regions/",
    "common/country_definitions/",
    "map_data/adjacencies.csv",
)
PIC_KINDS = ("city", "farm", "mine", "wood", "port")
PIC_REL = os.path.join("gfx", "map", "map_object_data", "generated_map_object_locators_{}.txt")


def _num(s):
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return 0


LOCATOR_KINDS = ("city", "port", "farm", "mine", "wood")


def read_pictures_info(p):
    """Strictly read-only version of pictures_info(p) using Project + VFS (safe under RWLock read lock)."""
    ids = {int(s["id"]): k for k, s in p.states.items() if str(s.get("id") or "").isdigit()}
    out = []
    for kind in PIC_KINDS:
        rel = PIC_REL.format(kind)
        src = p.file(rel)
        if not src:
            continue
        try:
            t = p.read_text(src)
        except OSError:
            continue
        inst, _ = StateOps._pic_instances(t)
        for i, (s, e) in inst.items():
            key = ids.get(i)
            loc = (p.states.get(key, {}).get("locators") or {}).get(kind) if key else None
            m = StateOps.POS_RE.search(t, s, e)
            if not loc or not m or float(m.group(1)) < 0:
                continue
            out.append(
                {
                    "id": i,
                    "state": key,
                    "kind": kind,
                    "locator": loc,
                    "x": float(m.group(1)),
                    "z": float(m.group(3)),
                }
            )
    return out


class StateOps:
    # ---------- move, give, locator (were in edits.py) ----------

    def _op_move(self, op):
        to = op["to"]
        if to not in self.region_path:
            raise EditError(f"There's no state called {to}.")
        if self.p.states.get(to, {}).get("is_sea"):
            raise EditError(f"{to} is a sea zone. Land provinces can't go there.")
        share = op.get("pops", "share") in ("share", "custom")
        groups = {}
        for pid in [prov_id(x) for x in op["provinces"]]:
            if pid in self.p.seas or pid in self.p.lakes:
                raise EditError(f"{pid} is sea or lake. Only land provinces can be moved between states.")
            fs = self.pstate.get(pid)
            if fs == to:
                continue
            groups.setdefault((fs, self.powner.get(pid)), []).append(pid)
        if not groups:
            raise EditError(f"All those provinces are already in {to}.")
        for (fs, tag), ps in groups.items():
            part = [x for x, s in self.pstate.items() if s == fs and self.powner.get(x) == tag] if fs else ps
            if fs:
                self.region_remove(fs, ps)
                # Migrate impassable / prime_land entries along with moved provinces
                for list_name in ("impassable", "prime_land"):
                    cur_list = self._region_named_list_get(fs, list_name)
                    moving_special = [x for x in ps if x in cur_list]
                    if moving_special:
                        self._region_named_list(
                            fs, list_name, lambda ids, ms=set(moving_special): [x for x in ids if x not in ms]
                        )
                        self._region_named_list_add(to, list_name, moving_special)
            self.region_add(to, ps)
            for x in ps:
                self.pstate[x] = to
            whose = f" of {tag}" if tag else " (unowned)"
            self.note(f"{len(ps)} province(s){whose} moved from {fs or 'no state'} to {to}.")
            if fs and not op.get("merging"):
                for kind, loc in list(self.locators.get(fs, {}).items()):
                    if loc in ps:
                        self.note(f"{loc} was {fs}'s {kind} locator, so {fs} needs a new {kind} locator.")
            if not tag:
                continue
            others = {self.powner.get(x) for x, s in self.pstate.items() if s == to and x not in ps} - {
                None,
                tag,
            }
            emptied = self.history_remove(fs, tag, ps) if fs else False
            new_split = self.history_add(to, tag, ps)
            if new_split and others:
                self.note(f"{tag} had no part of {to} yet, so it now owns a new part of it (a split state).")
            if fs and emptied:
                self.share_ignored(op, tag, fs)
                self.note(f"{tag} no longer owns any of {fs}.")
                self.pops_move(fs, to, tag, 1.0)
                self.buildings_move(fs, to, tag, 1.0)
            elif fs and share and part:
                pf, bf = self.shares(op, len(ps) / len(part))
                if pf:
                    self.pops_move(fs, to, tag, pf)
                if bf:
                    self.buildings_move(fs, to, tag, bf)
            elif fs:
                self.note(f"{tag}'s pops and buildings in {fs} stayed where they were.")
        for fs in sorted({fs for fs, _ in groups if fs}):
            self.damage_sync(fs)  # only takes out lines of owners who left
            if not op.get("merging"):
                self._clean_dangling_port_if_landlocked(fs)

    def _op_give(self, op):
        new = (op.get("country") or "").upper()
        if new not in self.p.countries:
            raise EditError(f"There's no country with the tag {new} (common/country_definitions).")
        share = op.get("pops", "share") in ("share", "custom")
        groups = {}
        for pid in [prov_id(x) for x in op["provinces"]]:
            if pid in self.p.seas or pid in self.p.lakes:
                raise EditError(f"{pid} is sea or lake. Only land can be owned.")
            st = self.pstate.get(pid)
            if not st:
                raise EditError(
                    f"{pid} isn't in any state, so it can't be owned. Move it into a state first."
                )
            old = self.powner.get(pid)
            if old == new:
                continue
            groups.setdefault((st, old), []).append(pid)
        if not groups:
            raise EditError(f"{new} already owns all of them.")
        dmg_before = {st: self.damage_lines(st) for st, _ in groups}
        if not any(new in o for o in self.owners_now().values()):
            self.note(
                f"{new} owned no land at the start until now. Check it has country history "
                "(common/history/countries) so it works in game."
            )
        for (st, old), ps in groups.items():
            part = [x for x, s in self.pstate.items() if s == st and self.powner.get(x) == old]
            had = any(self.powner.get(x) == new for x, s in self.pstate.items() if s == st)
            if old:
                emptied = self.history_remove(st, old, ps)
            else:
                emptied = False
            self.history_add(st, new, ps)
            for x in ps:
                self.powner[x] = new
            left = [x for x, s in self.pstate.items() if s == st and self.powner.get(x) not in (None, new)]
            state_name = self.p.state_name(st)
            whole = "all of" if emptied and not left else f"{len(ps)} province(s) of"
            self.note(
                f"{new} now owns {whole} {state_name} ({st})"
                + (f", taken from {old}." if old else ", which nobody owned.")
            )
            if not had and (left or not emptied):
                self.note(
                    f"{st} is now split between {', '.join(sorted({self.powner[x] for x, s in self.pstate.items() if s == st and self.powner.get(x)}))}."
                )
            if not old:
                continue
            if emptied:
                self.share_ignored(op, old, st)
                self.pops_move(st, st, old, 1.0, new)
                self.buildings_move(st, st, old, 1.0, new)
            elif share and part:
                pf, bf = self.shares(op, len(ps) / len(part))
                if pf:
                    self.pops_move(st, st, old, pf, new)
                if bf:
                    self.buildings_move(st, st, old, bf, new)
            else:
                self.note(f"{old}'s pops and buildings in {st} stayed with {old}.")
        # war damage: the new owner's part copies the old owner's number
        for st, old in groups:
            v = dmg_before.get(st, {}).get(old) if old else None
            self.damage_sync(st, v, f" from {old}" if v is not None else "")

    def _op_locator(self, op):
        st, kind, pid = op["state"], op["kind"], prov_id(op["province"])
        if kind not in LOCATOR_KINDS:
            raise EditError(f"Unknown locator: {kind}")
        if self.pstate.get(pid) != st:
            raise EditError(
                f"{pid} isn't in {st}. A state's {kind} locator must be one of its own provinces."
            )
        path = self.region_path[st]
        t = self.text(path)
        b = self.region_block(t, st)
        lo, hi = te.inner(b)
        m = re.compile(r"^([ \t]*)" + kind + r'\s*=\s*"?x?[0-9A-Fa-f]{6}"?[ \t]*$', re.M).search(t, lo, hi)
        quote = '"' if re.search(r'provinces\s*=\s*\{\s*"', t[lo:hi]) else ""
        if m:
            t = te.replace(t, m.start(), m.end(), f"{m.group(1)}{kind} = {quote}{pid}{quote}")
        else:
            pv = te.child(t, lo, hi, "provinces")
            after = pv["close"] + 1 if pv else lo
            nl = t.index("\n", after) + 1
            ind = te.indent_at(t, pv["start"]) if pv else te.step(t)
            t = te.replace(t, nl, nl, f"{ind}{kind} = {quote}{pid}{quote}\n")
        self.put(path, t)
        self.locators.setdefault(st, {})[kind] = pid
        self.note(f"{st}'s {kind} locator is now {pid}.")

    # ---------- files the mod doesn't have yet ----------

    def mod_file(self, rel, why=None):
        """The mod's copy of rel, for editing. If the mod has none, inherit from the highest base_mod
        that defines it, else the game's file (or an empty one), and add a note at the top."""
        if not rel or os.path.isabs(rel):
            raise EditError(f"Invalid relative mod file path: {rel!r}")
        mp = self._assert_in_mod(os.path.join(self.p.mod, rel))
        k = norm(mp)
        if k not in self.orig:
            if os.path.isfile(mp):
                self.text(mp)
                return mp
            src = None
            for base in list(reversed(getattr(self.p, "base_mods", []))) + [self.p.game]:
                cand = os.path.join(base, rel)
                if os.path.isfile(cand):
                    src = cand
                    break
            head = ""
            if src:
                t, fmt = te.load(src)
                day = datetime.date.today().isoformat()
                head = self.naming.note(
                    "game_copy", file=rel.replace(os.sep, "/"), date=day, changes="@@CHANGES@@"
                )
            else:
                t, fmt = "", {"bom": True, "crlf": True}
            self._record_disk_sha1(mp)
            self.orig[k] = (mp, t, fmt, "created", head)
        o = self.orig[k]
        if len(o) > 3 and k not in self.files and o[4]:
            self.files[k] = o[4] + o[1]
        return mp

    def created_note(self, path, what):
        self.created_changes.setdefault(norm(path), []).append(what)

    def fill_headers(self):
        for k in [k for k, o in self.orig.items() if len(o) > 3 and self.files.get(k) == o[4] + o[1]]:
            del self.files[k]  # a copy with nothing changed in the end: don't write it
        for k, text in self.files.items():
            if "@@CHANGES@@" in text[:400]:
                rel = os.path.relpath(self.orig[k][0], self.p.mod).replace(os.sep, "/")
                default = (
                    "state lists"
                    if rel.startswith(tuple(f + "/" for f, _ in LISTS))
                    else "edited with the map editor"
                )
                notes = self.created_changes.get(k) or [default]
                self.files[k] = text.replace("@@CHANGES@@", "; ".join(dict.fromkeys(notes)), 1)

    # ---------- reading a state's land and resources ----------

    def _rblock(self, key):
        path = self.region_path[key]
        t = self.text(path)
        return path, t, self.region_block(t, key)

    def region_values(self, key):
        path, t, b = self._rblock(key)
        lo, hi = te.inner(b)
        body = t[lo:hi]
        out = {"arable": 0, "capped": {}, "res": {}, "arable_resources": [], "traits": []}
        m = re.search(r"^\s*arable_land\s*=\s*([\d.]+)", body, re.M)
        out["arable"] = _num(m.group(1)) if m else 0
        for c in te.children(t, lo, hi):
            inner = t[c["open"] + 1 : c["close"]]
            if c["key"] == "capped_resources":
                for k, v in re.findall(r"(\w+)\s*=\s*([\d.]+)", inner):
                    out["capped"][k] = out["capped"].get(k, 0) + _num(v)
            elif c["key"] == "resource":
                ty = re.search(r'type\s*=\s*"?(\w+)"?', inner)
                if ty:
                    d = re.search(
                        r"discovered_amount\s*=\s*([\d.]+)",
                        re.sub(r"undiscovered_amount\s*=\s*[\d.]+", "", inner),
                    )
                    u = re.search(r"undiscovered_amount\s*=\s*([\d.]+)", inner)
                    r = out["res"].setdefault(ty.group(1), [0, 0])
                    r[0] += _num(d.group(1)) if d else 0
                    r[1] += _num(u.group(1)) if u else 0
            elif c["key"] in ("arable_resources", "traits"):
                out[c["key"]] = re.findall(r'"?([\w]+)"?', inner)
        return out

    # ---------- changing them in place ----------

    def region_add_values(self, key, arable=0, capped=None, res=None):
        """Add (or with negative numbers, take away) land and resources, changing only those lines."""
        path, t, b = self._rblock(key)
        ind = te.indent_at(t, te.child(t, *te.inner(b), "provinces")["start"])
        s1 = "    " if ind.startswith(" ") else "\t"
        if arable:
            lo, hi = te.inner(b)
            m = re.compile(r"^([ \t]*arable_land\s*=\s*)([\d.]+)", re.M).search(t, lo, hi)
            if m:
                t = te.replace(t, m.start(2), m.end(2), str(max(0, _num(m.group(2)) + arable)))
            elif arable > 0:
                at = self._after_line(t, b, ("arable_resources", "provinces"))
                t = te.replace(t, at, at, f"{ind}arable_land = {arable}\n")
            b = self.region_block(t, key)
        for k, v in (capped or {}).items():
            if not v:
                continue
            cb = te.child(t, *te.inner(b), "capped_resources")
            if cb:
                m = re.compile(r"^([ \t]*" + re.escape(k) + r"\s*=\s*)([\d.]+)", re.M).search(
                    t, cb["open"], cb["close"]
                )
                if m:
                    t = te.replace(t, m.start(2), m.end(2), str(max(0, _num(m.group(2)) + v)))
                elif v > 0:
                    cl = te.line_start(t, cb["close"])
                    t = te.replace(t, cl, cl, f"{ind}{s1}{k} = {v}\n")
            elif v > 0:
                at = self._after_line(t, b, ("arable_resources", "arable_land", "provinces"))
                t = te.replace(t, at, at, f"{ind}capped_resources = {{\n{ind}{s1}{k} = {v}\n{ind}}}\n")
            b = self.region_block(t, key)
        for ty, (d, u) in (res or {}).items():
            if not d and not u:
                continue
            blocks = [c for c in te.children(t, *te.inner(b)) if c["key"] == "resource"]
            hit = next(
                (
                    c
                    for c in blocks
                    if re.search(r'type\s*=\s*"?' + re.escape(ty) + r'"?\s', t[c["open"] : c["close"] + 1])
                ),
                None,
            )
            if hit:
                for name, delta in (("undiscovered_amount", u), ("discovered_amount", d)):
                    if not delta:
                        continue
                    hit = self._region_block_child(t, key, ty)
                    pat = (
                        r"^([ \t]*" + name + r"\s*=\s*)([\d.]+)"
                        if name == "undiscovered_amount"
                        else r"^([ \t]*(?<!un)discovered_amount\s*=\s*)([\d.]+)"
                    )
                    m = re.compile(pat, re.M).search(t, hit["open"], hit["close"])
                    if m:
                        t = te.replace(t, m.start(2), m.end(2), str(max(0, _num(m.group(2)) + delta)))
                    elif delta > 0:
                        cl = te.line_start(t, hit["close"])
                        t = te.replace(t, cl, cl, f"{ind}{s1}{name} = {delta}\n")
            elif d > 0 or u > 0:
                lines = [f"{ind}resource = {{", f'{ind}{s1}type = "{ty}"']
                if u > 0:
                    lines.append(f"{ind}{s1}undiscovered_amount = {u}")
                if d > 0:
                    lines.append(f"{ind}{s1}discovered_amount = {d}")
                lines.append(f"{ind}}}")
                at = (
                    te.whole_lines(t, blocks[-1])[1]
                    if blocks
                    else self._after_line(t, b, ("capped_resources", "arable_resources", "provinces"))
                )
                t = te.replace(t, at, at, "\n".join(lines) + "\n")
            b = self.region_block(t, key)
        self.put(path, t)

    def _region_block_child(self, t, key, ty):
        b = self.region_block(t, key)
        for c in te.children(t, *te.inner(b)):
            if c["key"] == "resource" and re.search(
                r'type\s*=\s*"?' + re.escape(ty) + r'"?\s', t[c["open"] : c["close"] + 1]
            ):
                return c
        return None

    def _after_line(self, t, b, keys):
        """Where to put a new line: after the first of these that the state has (a block or a line)."""
        lo, hi = te.inner(b)
        for k in keys:
            c = te.child(t, lo, hi, k)
            if c:
                return t.index("\n", c["close"]) + 1
            m = re.compile(r"^[ \t]*" + k + r"\s*=.*$", re.M).search(t, lo, hi)
            if m:
                return m.end() + 1
        return t.index("\n", b["open"]) + 1

    def region_set_list(self, key, name, items):
        """Set arable_resources = { } or traits = { } (written in the file's own quoting)."""
        path, t, b = self._rblock(key)
        c = te.child(t, *te.inner(b), name)
        q = '"' if re.search(r'provinces\s*=\s*\{\s*"', t) else ""
        new = " " + " ".join(f"{q}{x}{q}" for x in items) + " "
        if c:
            t = te.replace(t, c["open"] + 1, c["close"], new)
        elif items:
            ind = te.indent_at(t, te.child(t, *te.inner(b), "provinces")["start"])
            at = self._after_line(t, b, ("provinces",))
            t = te.replace(t, at, at, f"{ind}{name} = {{{new}}}\n")
        self.put(path, t)

    # ---------- state lists in strategic and geographic regions ----------

    def _list_blocks(self, t, listkey, lo=0, hi=None):
        for c in te.children(t, lo, hi):
            if c["key"] == listkey:
                yield c
            else:
                yield from self._list_blocks(t, listkey, *te.inner(c))

    @staticmethod
    def _token_at(t, lo, hi, word):
        for m in te._TOKEN.finditer(t, lo, hi):
            if m.group().strip('"') == word:
                return m
        return None

    def _lists_with(self, key):
        """(folder, list key, path, region name) for every region list that names key."""
        out = []
        for folder, lk in LISTS:
            for path in self.p.folder_files(folder):
                rel = self.p.rel_path(path)
                mp = os.path.join(self.p.mod, rel)
                if norm(mp) in self.orig:
                    path = mp  # the copy made earlier in these edits
                t = self._read(path)
                if key not in t:
                    continue
                for top in te.children(t):
                    for c in self._list_blocks(t, lk, *te.inner(top)):
                        if self._token_at(t, c["open"] + 1, c["close"], key):
                            out.append((folder, lk, path, top["key"]))
        return out

    def _read(self, path):
        k = norm(path)
        if k in self.files:
            return self.files[k]
        if k in self.orig:
            return self.orig[k][1]
        if path not in self._ro:
            self._ro[path] = te.load(path)[0]
        return self._ro[path]

    def lists_edit(self, key, new=None):
        """new given: add new after key in every list that has key. Else: take key out of every list."""
        done = []
        for _folder, lk, path, region in self._lists_with(key):
            rel = self.p.rel_path(path)
            mp = self.mod_file(rel)
            t = self.text(mp)
            top = next(x for x in te.children(t) if x["key"] == region)
            for c in reversed(list(self._list_blocks(t, lk, *te.inner(top)))):
                m = self._token_at(t, c["open"] + 1, c["close"], key)
                if not m:
                    continue
                ls = te.line_start(t, m.start())
                le = t.index("\n", m.end()) if "\n" in t[m.end() :] else len(t)
                own_line = not t[ls : m.start()].strip() and not re.sub(r"#.*", "", t[m.end() : le]).strip()
                if new:
                    if own_line:
                        t = te.replace(t, le + 1, le + 1, t[ls : m.start()] + new + "\n")
                    else:
                        t = te.replace(t, m.end(), m.end(), " " + new)
                else:
                    if own_line:
                        t = t[:ls] + t[le + 1 :]
                    else:
                        s = m.start()
                        while s > 0 and t[s - 1] in " \t":
                            s -= 1
                        t = t[:s] + t[m.end() :]
            self.put(mp, t)
            what = f"{region} lists {new} (split from {key})" if new else f"{region} no longer lists {key}"
            self.created_note(mp, what)
            done.append(f"{region} ({rel.replace(os.sep, '/')})")
        return done

    # ---------- other places that name a state ----------

    def references(self, key):
        """Files in the mod that still name key, outside the files these edits look after."""
        if key in self._refs:
            return self._refs[key]
        out = []
        pat = re.compile(r"\b" + re.escape(key) + r"\b")
        for folder in REF_FOLDERS:
            base = os.path.join(self.p.mod, folder)
            for dirpath, _, files in os.walk(base):
                for f in files:
                    if not f.lower().endswith((".txt", ".gui", ".csv")):
                        continue
                    path = os.path.join(dirpath, f)
                    rel = os.path.relpath(path, self.p.mod).replace("\\", "/")
                    if rel.startswith(HANDLED):
                        continue
                    t = self._read(path)
                    if key not in t:
                        continue
                    for n, line in enumerate(t.split("\n"), 1):
                        if pat.search(line) and not line.lstrip().startswith("#"):
                            out.append(f"{rel}:{n}")
        # the game's own files that still load (no same-name file in the mod, folder not replaced)
        for folder in REF_FOLDERS:
            base = os.path.join(self.p.game, folder)
            for dirpath, _, files in os.walk(base):
                rdir = os.path.relpath(dirpath, self.p.game).replace("\\", "/")
                if rdir.lower() in self.p.replace_paths:
                    continue
                for f in files:
                    if not f.lower().endswith((".txt", ".gui", ".csv")):
                        continue
                    rel = f"{rdir}/{f}"
                    if rel.startswith(HANDLED) or os.path.isfile(os.path.join(self.p.mod, rel)):
                        continue
                    path = os.path.join(dirpath, f)
                    try:
                        with open(path, "rb") as fh:
                            raw = fh.read()
                    except OSError:
                        continue
                    if key.encode() not in raw:
                        continue
                    for n, line in enumerate(raw.decode("utf-8-sig", "replace").split("\n"), 1):
                        if pat.search(line) and not line.lstrip().startswith("#"):
                            out.append(f"game: {rel}:{n}")
        self._refs[key] = out
        return out

    def repoint(self, old, new):
        """On a merge: capital = old (country definitions) and s:old in other start-up history files
        (military formations and the like) now name new. Returns how many lines changed."""
        n = 0
        for path in self.p.folder_files("common/country_definitions"):
            if self.p.source(path) != "mod":
                continue
            t = self.text(path)
            t2, k = re.subn(r"(\bcapital\s*=\s*)" + re.escape(old) + r"\b", lambda m: m.group(1) + new, t)
            if k:
                n += k
                self.put(path, t2)
        hist = os.path.join(self.p.mod, "common", "history")
        for dirpath, _, files in os.walk(hist):
            rel = os.path.relpath(dirpath, self.p.mod).replace("\\", "/")
            if rel.startswith(("common/history/states", "common/history/pops", "common/history/buildings")):
                continue
            for f in files:
                path = os.path.join(dirpath, f)
                if not f.endswith(".txt") or ("s:" + old) not in self._read(path):
                    continue
                t = self.text(path)
                t2, k = re.subn(r"\bs:" + re.escape(old) + r"\b", "s:" + new, t)
                if k:
                    n += k
                    self.put(path, t2)
        self._refs.pop(old, None)
        return n

    # ---------- removing a state's blocks ----------

    def _drop_block(self, path, t, b):
        s, e = te.whole_lines(t, b)
        if t[s - 2 : s] == "\n\n" and t[e : e + 1] == "\n":
            e += 1
        self.put(path, t[:s] + t[e:])

    def drop_state_everywhere(self, key):
        """Remove key's state region block and its (now empty) history, pops and buildings blocks.
        Returns the add_homeland / add_claim lines its history had."""
        path, t, b = self._rblock(key)
        sid = re.search(r"\bid\s*=\s*(\d+)", t[b["open"] : b["close"]])
        self._drop_block(path, t, b)
        if sid:
            state_id_num = int(sid.group(1))
            kinds = self.pictures_drop(state_id_num)
            if kinds:
                self.note(f"{key}'s map pictures ({', '.join(kinds)}) taken out of gfx/map/map_object_data.")
            if hasattr(self, "_splines_drop_state"):
                self._splines_drop_state(state_id_num, key)
        self.hub_names_drop(key)
        kept = []
        hp = self.history_path.get(key)
        if hp:
            t = self.text(hp)
            sb = self.state_block(t, self.history_root(t), key)
            if sb:
                body = t[sb["open"] + 1 : sb["close"]]
                kept = [ln.strip() for ln in body.split("\n") if re.match(r"\s*add_(homeland|claim)\s*=", ln)]
                left = [c for c in te.children(t, *te.inner(sb)) if c["key"] == "create_state"]
                if left:
                    raise EditError(f"{key} still has owners in its history. Move its provinces out first.")
                self._drop_block(hp, t, sb)
        for path in list(dict.fromkeys([self.pops_path.get(key)] + self.building_files_with(key))):
            if not path:
                continue
            t = self.text(path)
            sb = self.state_block(t, self.top_block(t), key)
            if sb:
                self._drop_block(path, t, sb)
        self.region_path.pop(key, None)
        return kept

    def history_lines_add(self, key, lines):
        """Add add_homeland / add_claim lines to key's history (the ones it doesn't have yet)."""
        if not lines:
            return 0
        path = self.history_path.get(key) or max(
            set(self.history_path.values()), key=list(self.history_path.values()).count
        )
        self.history_path[key] = path
        t = self.text(path)
        root = self.history_root(t)
        sb = self.state_block(t, root, key)
        s1 = te.step(t)
        if not sb:
            ind = te.indent_at(t, root["start"]) + s1
            cl = te.line_start(t, root["close"])
            t = te.replace(t, cl, cl, f"{ind}s:{key} = {{\n{ind}}}\n")
            sb = self.state_block(t, self.history_root(t), key)
        have = {re.sub(r"\s+", "", ln) for ln in t[sb["open"] : sb["close"]].split("\n")}
        new = [ln for ln in dict.fromkeys(lines) if re.sub(r"\s+", "", ln) not in have]
        if new:
            ind = te.indent_at(t, sb["start"]) + s1
            cl = te.line_start(t, sb["close"])
            t = te.replace(t, cl, cl, "".join(f"{ind}{ln}\n" for ln in new))
        self.put(path, t)
        return len(new)

    # ---------- the edits ----------

    def _op_new_state(self, op):
        key = (op.get("key") or "").strip().upper()
        name = (op.get("name") or "").strip()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]+", key):
            raise EditError(
                "A state key must start with a letter and use capital letters, numbers and _ only (e.g. STATE_SOMETHING)."
            )
        if key in self.region_path or key in self.base_region_path:
            raise EditError(f"There's already a state called {key}.")
        if not name:
            raise EditError("Give the new state a name, e.g. Lower Lusatia.")
        ps = sorted({prov_id(x) for x in op.get("provinces", [])})
        if not ps:
            raise EditError("Select the provinces for the new state first.")
        by_src = {}
        for pid in ps:
            if pid in self.p.seas or pid in self.p.lakes:
                raise EditError(f"{pid} is sea or lake.")
            by_src.setdefault(self.pstate.get(pid), []).append(pid)
        src = max((s for s in by_src if s), key=lambda s: len(by_src[s]), default=None)
        if not src:
            raise EditError("None of these provinces is in a state yet, so there's no state to start from.")
        # the new state's block, right after the state most of its provinces come from
        path, t, b = self._rblock(src)
        sv = self.region_values(src)
        ind = te.indent_at(t, te.child(t, *te.inner(b), "provinces")["start"])
        q = '"' if re.search(r'provinces\s*=\s*\{\s*"', t) else ""
        sub = re.search(r'subsistence_building\s*=\s*"?(\w+)"?', t[b["open"] : b["close"]])
        locs = self.locators.get(src, {})
        new_id = self.base_max_id + 1 + self.new_ids
        self.new_ids += 1
        lines = [f"{key} = {{", f"{ind}id = {new_id}"]
        if sub:
            lines.append(f'{ind}subsistence_building = "{sub.group(1)}"')
        lines.append(f"{ind}provinces = {{ }}")
        chosen = {}
        for kind in ("city", "port", "farm", "mine", "wood"):
            if locs.get(kind) in ps:
                chosen[kind] = locs[kind]
            elif kind != "port":
                chosen[kind] = ps[0]
        for kind, pid in chosen.items():
            lines.append(f"{ind}{kind} = {q}{pid}{q}")
        if sv["arable_resources"]:
            lines.append(
                f"{ind}arable_resources = {{ " + " ".join(f"{q}{x}{q}" for x in sv["arable_resources"]) + " }"
            )
        if "port" in chosen:
            ne = re.search(r"naval_exit_id\s*=\s*(\d+)", t[b["open"] : b["close"]])
            if ne:
                lines.append(f"{ind}naval_exit_id = {ne.group(1)}")
        lines.append("}")
        at = te.whole_lines(t, b)[1]
        t = te.replace(t, at, at, "\n" + "\n".join(lines) + "\n")
        self.put(path, t)
        self.region_path[key] = path
        self.locators[key] = dict(chosen)
        self.p.loc[key] = name
        self.note(f"New state {key} ({name}), id {new_id}, in {os.path.basename(path)} after {src}.")
        # land and resources: the moved provinces' share of each state they come from
        for s, sps in by_src.items():
            if not s:
                continue
            total = len([x for x, st in self.pstate.items() if st == s])
            f = len(sps) / total if total else 0
            v = sv if s == src else self.region_values(s)
            share = lambda n, _f=f: int(n * _f + 0.5)
            ar = share(v["arable"])
            cap = {k: share(n) for k, n in v["capped"].items() if share(n)}
            res = {k: (share(d), share(u)) for k, (d, u) in v["res"].items() if share(d) or share(u)}
            self.region_add_values(
                s, -ar, {k: -n for k, n in cap.items()}, {k: (-d, -u) for k, (d, u) in res.items()}
            )
            self.region_add_values(key, ar, cap, res)
            if ar or cap or res:
                self.note(
                    f"{round(f * 100)}% of {s}'s land and resources went along: arable land {ar}, "
                    f"{len(cap)} capped and {len(res)} other resource(s)."
                )
        # war damage of the state(s) it came from, per owner (the larger number if two differ)
        dmg_src = {}
        for s in by_src:
            if s:
                for tag, v in self.damage_lines(s).items():
                    dmg_src[tag] = max(v, dmg_src.get(tag, v))
        # owners, pops and buildings: an ordinary move
        self._op_move(
            {
                "op": "move",
                "provinces": ps,
                "to": key,
                "pops": op.get("pops", "share"),
                "pop_share": op.get("pop_share"),
                "building_share": op.get("building_share"),
            }
        )
        # homelands and claims carry over from the state(s) it came from
        lines = []
        for s in by_src:
            hp = self.history_path.get(s)
            if s and hp:
                tt = self.text(hp)
                sb = self.state_block(tt, self.history_root(tt), s)
                if sb:
                    lines += [
                        ln.strip()
                        for ln in tt[sb["open"] : sb["close"]].split("\n")
                        if re.match(r"\s*add_(homeland|claim)\s*=", ln)
                    ]
        if self.history_lines_add(key, lines):
            self.note(f"It has the same homelands and claims as {src}.")
        if dmg_src:
            self.damage_sync(key, dmg_src, f" from {src}")
        regions = self.lists_edit(src, new=key)
        if regions:
            self.note(f"Added next to {src} in: {', '.join(regions)}.")
        else:
            self.note(
                f"{src} isn't in any strategic region list, so neither is {key}. Every state needs one."
            )
        self.loc_add(key, name)
        self.hub_defaults_for_new(key, list(chosen))
        self.note(
            f"Check its city/farm/mine/wood provinces (they're {', '.join(sorted(set(chosen.values())))}). "
            "Traits weren't copied. Its city/farm/mine/wood pictures on the map: save, start the game once "
            "with this mod, then use 'Fill in map pictures'."
        )

    def loc_add(self, key, name):
        rel = self.naming.file("state_names")
        mp = self.mod_file(rel)
        t = naming.write_loc_file(
            self.text(mp),
            naming.lang_of_loc_path(rel),
            [(key, name)],
            note=self.naming.note("state_names"),
        )
        self.put(mp, t)

    def loc_remove(self, key):
        """Take a removed state's name out of the map editor's own names file (other files: listed)."""
        here = [
            os.path.join(self.p.mod, self.naming.file("state_names")),
            os.path.join(self.p.mod, "localization", "english", "map_editor_states_l_english.yml"),
        ]
        for mp in dict.fromkeys(here):
            if norm(mp) not in self.orig and not os.path.isfile(mp):
                continue
            t = self.text(mp)
            t2 = re.sub(r"^ " + re.escape(key) + r":.*\n", "", t, flags=re.M)
            if t2 != t:
                if not re.search(r"^ [A-Za-z]", t2, re.M) and self.orig[norm(mp)][1] == "":
                    t2 = ""
                self.put(mp, t2)

    def _op_merge(self, op):
        a, b = (op.get("from") or "").upper(), (op.get("into") or "").upper()
        for k in (a, b):
            if k not in self.region_path:
                raise EditError(f"There's no state called {k}.")
            if self.p.states.get(k, {}).get("is_sea"):
                raise EditError(f"{k} is a sea zone.")
        if a == b:
            raise EditError("Pick two different states.")
        va = self.region_values(a)
        self.region_add_values(b, va["arable"], va["capped"], {k: tuple(v) for k, v in va["res"].items()})
        vb = self.region_values(b)
        for name in ("arable_resources", "traits"):
            union = list(dict.fromkeys(vb[name] + va[name]))
            if union != vb[name]:
                self.region_set_list(b, name, union)
        self.note(
            f"{b} gets {a}'s land and resources (arable land +{va['arable']}) and its traits and farm types."
        )
        ps = sorted(x for x, s in self.pstate.items() if s == a)
        if ps:
            self._op_move({"op": "move", "provinces": ps, "to": b, "pops": "share", "merging": True})
        kept = self.drop_state_everywhere(a)
        if self.history_lines_add(b, kept):
            self.note(f"{b} gets {a}'s homelands and claims.")
        regions = self.lists_edit(a)
        if regions:
            self.note(f"{a} taken out of: {', '.join(regions)}.")
        self.loc_remove(a)
        n = self.repoint(a, b)
        if n:
            self.note(f"{n} capital or start-up history line(s) that named {a} now name {b}.")
        self._ref_note(a)

    def _op_merge_many(self, op):
        sources = list(dict.fromkeys((str(x) or "").upper() for x in (op.get("from") or []) if x))
        into = (op.get("into") or "").upper()
        if not sources:
            raise EditError("Pick at least one state to merge.")
        if not into or into not in self.region_path:
            raise EditError(f"There's no target state called {into}.")
        if self.p.states.get(into, {}).get("is_sea"):
            raise EditError(f"{into} is a sea zone.")
        for src in sources:
            if src == into:
                raise EditError(f"Cannot merge {src} into itself.")
            if src not in self.region_path:
                raise EditError(f"There's no state called {src}.")
            if self.p.states.get(src, {}).get("is_sea"):
                raise EditError(f"{src} is a sea zone.")
        for src in sources:
            self._op_merge({"op": "merge", "from": src, "into": into})

    def _op_remove_state(self, op):
        a = (op.get("state") or "").upper()
        if a not in self.region_path:
            raise EditError(f"There's no state called {a}.")
        if any(s == a for s in self.pstate.values()):
            raise EditError(
                f"{a} still has provinces. Move them to other states first, or use Merge, "
                "which moves everything into another state and removes this one."
            )
        v = self.region_values(a)
        if v["arable"] or v["capped"] or v["res"]:
            self.note(
                f"Its arable land ({v['arable']}) and {len(v['capped']) + len(v['res'])} resource(s) are gone with it. "
                "To keep them, undo this and use Merge instead."
            )
        self.drop_state_everywhere(a)
        regions = self.lists_edit(a)
        self.loc_remove(a)
        self.note(f"{a} removed" + (f", and taken out of: {', '.join(regions)}." if regions else "."))
        self._ref_note(a)

    # ---------- map pictures (gfx/map/map_object_data) ----------
    # One file per kind; each instance's id is a state id. A state with no instance makes the game
    # log "incomplete" and work out a position itself, which it writes to Documents\...\Victoria 3\
    # generated\. "pictures" copies those positions into the mod.

    def _pic_path(self, kind):
        """(rel, active mod path, file to read now) for one kind of picture file (mod -> base_mods -> game)."""
        rel = PIC_REL.format(kind)
        mp = os.path.join(self.p.mod, rel)
        if norm(mp) in self.orig or os.path.isfile(mp):
            return rel, mp, mp
        for base in list(reversed(getattr(self.p, "base_mods", []))) + [self.p.game]:
            cand = os.path.join(base, rel)
            if os.path.isfile(cand):
                return rel, mp, cand
        return rel, mp, None

    @staticmethod
    def _pic_instances(t):
        """{state id: (line start, line end)} for the instances in one picture file's text."""
        b = te.find_block(t, "instances", depth=1)
        out = {}
        if not b:
            return out, None
        pos = b["open"] + 1
        while True:
            op = t.find("{", pos, b["close"])
            if op < 0:
                break
            cl = te.match_close(t, op)
            m = re.match(r"\{\s*id\s*=\s*(\d+)", t[op:cl])
            if m:
                out[int(m.group(1))] = te.whole_lines(t, {"start": op, "close": cl})
            pos = cl + 1
        return out, b

    def pictures_drop(self, sid):
        """Take state id sid out of every picture file that has it. Returns the kinds changed."""
        done = []
        for kind in PIC_KINDS:
            rel, mp, src = self._pic_path(kind)
            if not src or not re.search(rf"\bid\s*=\s*{sid}\b", self._read(src)):
                continue
            self.mod_file(rel)
            t = self.text(mp)
            inst, _ = self._pic_instances(t)
            if sid in inst:
                s, e = inst[sid]
                self.put(mp, t[:s] + t[e:])
                self.created_note(mp, f"took out id {sid} (a state removed by the map editor)")
                done.append(kind)
        return done

    def _prov_seas(self, pid):
        """Set of sea province ids sharing a 4-neighbour pixel border with land province `pid`."""
        import numpy as np

        from .pdx import cint

        pm = self.pm()
        H, W = pm.shape
        seas = {cint(x) for x in self._sea_set()} if hasattr(self, "_sea_set") else {cint(x) for x in self.p.seas}
        if not seas or not self._has_pixels(cint(pid)):
            return set()
        ys, xs = self._where(pid)
        touched = set()
        sea_arr = list(seas)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ny = np.clip(ys + dy, 0, H - 1)
            nx = (xs + dx) % W
            vals = pm[ny, nx]
            hits = vals[np.isin(vals, sea_arr)]
            if len(hits):
                for c in np.unique(hits).tolist():
                    touched.add(cid(int(c)))
        return touched

    def _prov_touches_sea(self, pid):
        """True if land province `pid` shares a 4-neighbour pixel border with any sea province."""
        return bool(self._prov_seas(pid))

    def _clean_dangling_port_if_landlocked(self, key):
        """If `key` lost its port province and has no coastal provinces left, remove dangling port/naval_exit_id/coastal spline."""
        port = self.locators.get(key, {}).get("port")
        if not port:
            return
        if self.pstate.get(port) == key:
            return  # port province is still in this state
        left = [x for x, s in self.pstate.items() if s == key and self._kind(x) == "land"]
        if any(self._prov_touches_sea(x) for x in left):
            return  # state still has coastline; leave for user/port fixer to pick new coastal port
        path = self.region_path.get(key)
        if not path:
            return
        t = self.text(path)
        b = self.region_block(t, key)
        body = t[b["open"] : b["close"]]
        changed = False
        for field in ("port", "naval_exit_id"):
            m = re.search(r"^[ \t]*" + field + r"\s*=[^\n]*\n?", body, re.M)
            if m:
                body = body[: m.start()] + body[m.end() :]
                changed = True
        if changed:
            self.put(path, t[: b["open"]] + body + t[b["close"] :])
        self.locators.get(key, {}).pop("port", None)
        # Drop dangling coastal spline strip if splnet exists
        if hasattr(self, "_splnet"):
            try:
                from .splnet import T_COASTAL, Splnet

                net, mp = self._splnet()
                if getattr(net, "spline_write_supported", True):
                    sid = {v: i for i, v in self._state_ids().items()}.get(key)
                    if sid is not None:
                        pa = Splnet.naval_id(sid)
                        old_strips = [s for s in net.strips_at(pa) if s & 255 == T_COASTAL]
                        if old_strips:
                            for s in old_strips:
                                net.drop_strip(s)
                            if not net.strips_at(pa):
                                net.anchors.pop(pa, None)
                            self.bin_put(mp, net.dump())
            except Exception:
                pass
        self.note(f"{key} is now landlocked: removed its dangling port locator and naval_exit_id.")

    def _drop_state_region_and_lists(self, key):
        """Remove an empty state block from map_data/state_regions and strategic/geographic region lists."""
        path = self.region_path.pop(key, None)
        if path:
            t = self.text(path)
            b = te.find_block(t, key)
            if b:
                self._drop_block(path, t, b)
        self.locators.pop(key, None)
        for folder, _field in LISTS:
            for p in self.p.folder_files(folder):
                txt = self.text(p)
                if re.search(r"\b" + re.escape(key) + r"\b", txt):
                    new_t = re.sub(r'[ \t]*"?' + re.escape(key) + r'"?', "", txt)
                    if new_t != txt:
                        self.put(p, new_t)

    def _state_ids(self):
        """{state id: key} for every state (land and sea, any key prefix) as the files stand now."""
        ids = {}
        for path in set(self.region_path.values()):
            t = self.text(path)
            for b in te.children(t):
                m = re.search(r"\bid\s*=\s*(\d+)", t[b["open"] : b["close"]])
                if m:
                    ids[int(m.group(1))] = b["key"]
        return ids

    def _op_pictures(self, op):
        sibling_gen = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(self.p.mod))), "generated")
        gen = sibling_gen if os.path.isdir(sibling_gen) else locations.generated_dir()
        ids = self._state_ids()
        added, dropped, other = {}, {}, 0
        when = None
        # the game only rewrites a file when the mod lacks something in it: a file older than the
        # mod's last state change was written for something else (another mod, an old version)
        rd = os.path.join(self.p.mod, "map_data", "state_regions")
        since = (
            max((os.path.getmtime(os.path.join(rd, f)) for f in os.listdir(rd)), default=0)
            if os.path.isdir(rd)
            else 0
        )
        old = []
        for kind in PIC_KINDS:
            rel, mp, src = self._pic_path(kind)
            if not src:
                continue
            inst, _ = self._pic_instances(self._read(src))
            gpath = os.path.join(gen, os.path.basename(rel))
            g_text = te.load(gpath)[0] if os.path.isfile(gpath) else ""
            if g_text and os.path.getmtime(gpath) < since:
                g_text = ""
                old.append(kind)
            g_inst, _ = self._pic_instances(g_text) if g_text else ({}, None)
            if g_text:
                when = max(when or 0, os.path.getmtime(gpath))
            stale = [i for i in inst if i not in ids]
            # only states that have this kind of picture elsewhere get one (ports: coastal states only)
            new = [i for i in g_inst if i in ids and i not in inst]
            for i in g_inst:
                if i in inst and i in ids:
                    a = re.sub(r"\s+", " ", self._read(src)[inst[i][0] : inst[i][1]]).strip()
                    if a != re.sub(r"\s+", " ", g_text[g_inst[i][0] : g_inst[i][1]]).strip():
                        other += 1
            if not stale and not new:
                continue
            self.mod_file(rel)
            t = self.text(mp)
            for i in stale:
                cur, _ = self._pic_instances(t)
                s, e = cur[i]
                t = t[:s] + t[e:]
                self.created_note(mp, f"took out id {i} (no state has it now)")
            for i in sorted(new):
                cur, b = self._pic_instances(t)
                block = g_text[g_inst[i][0] : g_inst[i][1]]
                after = [c for c in sorted(cur) if c > i]
                at = cur[after[0]][0] if after else te.line_start(t, b["close"])
                t = t[:at] + block + t[at:]
                self.created_note(mp, f"added id {i} ({ids[i]}) with the position the game worked out")
            self.put(mp, t)
            if stale:
                dropped[kind] = stale
            if new:
                added[kind] = new
        if not added and not dropped:
            if not when:
                raise EditError(
                    "The game hasn't written any positions yet. Save your edits, start the game once "
                    "with this mod (to the main menu is enough), close it, then try again."
                )
            raise EditError("Every state already has its map pictures. Nothing to do.")
        for kind, lst in added.items():
            names = ", ".join(self.p.state_name(ids[i]) for i in lst[:6]) + (
                f" and {len(lst) - 6} more" if len(lst) > 6 else ""
            )
            self.note(f"{kind}: added {names}.")
        for kind, lst in dropped.items():
            self.note(f"{kind}: took out id(s) {', '.join(map(str, lst))}, which no state has now.")
        if when:
            day = datetime.datetime.fromtimestamp(when).strftime("%Y-%m-%d %H:%M")
            self.note(
                f"Positions from the game's own files (written {day}). Some may be -1 (no picture there), as in the game's files."
            )
        if old:
            self.note(
                f"Not used: the game's {', '.join(old)} file(s), older than the mod's last map change "
                "(the game rewrites one only when something is missing from it)."
            )
        if other:
            self.note(
                f"Careful: {other} position(s) in the game's files differ from the mod's, so they may have been "
                "written while another mod was loaded. Start the game with this mod and try again if in doubt."
            )

    POS_RE = re.compile(r"position\s*=\s*\{\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\}")

    def pictures_info(self):
        """Every map picture with a position and its state's locator province of that kind:
        [{id, state, kind, locator, x, z}]. x/z are map pixels, z counted from the bottom."""
        ids = self._state_ids()
        locs = getattr(self, "locators", self.base_locators)
        out = []
        for kind in PIC_KINDS:
            rel, mp, src = self._pic_path(kind)
            if not src:
                continue
            t = self.text(mp) if src == mp else self._read(src)
            inst, _ = self._pic_instances(t)
            for i, (s, e) in inst.items():
                key = ids.get(i)
                loc = locs.get(key, {}).get(kind) if key else None
                m = self.POS_RE.search(t, s, e)
                if not loc or not m or float(m.group(1)) < 0:
                    continue
                out.append(
                    {
                        "id": i,
                        "state": key,
                        "kind": kind,
                        "locator": loc,
                        "x": float(m.group(1)),
                        "z": float(m.group(3)),
                    }
                )
        return out

    def _op_pictures_move(self, op):
        """Put map pictures at new positions: {"moves": [{"id", "kind", "x", "z"}]} (height kept)."""
        moves = op.get("moves") or []
        if not moves:
            raise EditError("No pictures to move.")
        ids = self._state_ids()
        by_kind = {}
        for mv in moves:
            if mv.get("kind") not in PIC_KINDS:
                raise EditError(f"Unknown picture kind: {mv.get('kind')}.")
            by_kind.setdefault(mv["kind"], []).append(mv)
        done = []
        for kind, lst in by_kind.items():
            rel, mp, src = self._pic_path(kind)
            if not src:
                raise EditError(f"The mod and the game have no {kind} picture file.")
            self.mod_file(rel)
            t = self.text(mp)
            for mv in lst:
                sid = int(mv["id"])
                inst, _ = self._pic_instances(t)
                if sid not in inst:
                    raise EditError(f"State id {sid} has no {kind} picture.")
                s, e = inst[sid]
                m = self.POS_RE.search(t, s, e)
                if not m:
                    raise EditError(f"Can't find the {kind} position of state id {sid}.")
                new = "position={{ {:.6f} {} {:.6f} }}".format(float(mv["x"]), m.group(2), float(mv["z"]))
                t = t[: m.start()] + new + t[m.end() :]
                self.created_note(mp, f"moved id {sid}'s picture onto its locator province")
                done.append(f"{self.p.state_name(ids.get(sid, str(sid)))} {kind}")
            self.put(mp, t)
        self.note("Moved onto their locator provinces: " + ", ".join(done) + ".")
        # Sync spline anchors for moved pictures
        for kind, lst in by_kind.items():
            for mv in lst:
                sid = int(mv["id"])
                key = ids.get(sid)
                if not key:
                    continue
                x, z = float(mv["x"]), float(mv["z"])
                if kind == "port":
                    if hasattr(self, "_port_hub_follow"):
                        self._port_hub_follow(key, (x, game_z(z, self.p.map_h)))
                    if hasattr(self, "_naval_exits") and hasattr(self, "_splines_after_port"):
                        ex = self._naval_exits().get(key)
                        if ex is not None:
                            self._splines_after_port(key, ex, (x, game_z(z, self.p.map_h)))
                elif hasattr(self, "_land_hub_follow"):
                    self._land_hub_follow(key, kind, x, z)

    def _op_picture_place(self, op):
        """Locator editor (drag the pictures). Put one map picture where it was dropped:
        {"id": state id, "kind": "city", "x": map x, "z": map z (from the bottom)}. The height is kept. If it lands
        on another province of the same state, that province becomes the state's locator of that kind, so the
        picture and its locator stay together. Dropping it on another state's land is refused."""
        kind, sid = op.get("kind"), int(op.get("id", -1))
        if kind not in PIC_KINDS:
            raise EditError(f"Unknown picture kind: {kind}.")
        key = self._state_ids().get(sid)
        if not key:
            raise EditError(f"No state has id {sid}.")
        pm = self.pm()
        H, W = pm.shape
        x, z = float(op["x"]), float(op["z"])
        px, py = int(x), picture_row(z, H)
        if not (0 <= px < W and 0 <= py < H):
            raise EditError("That's off the map.")
        prov = prov_id(cid(int(pm[py, px])))
        if self.pstate.get(prov) != key:
            other = self.pstate.get(prov)
            where = (
                "the sea or a lake"
                if self._kind(prov) != "land"
                else f"{self.p.state_name(other)}'s land"
                if other
                else "land with no state"
            )
            raise EditError(
                f"That spot is {where}. Drop the {kind} picture on {self.p.state_name(key)}'s own land."
            )
        if kind == "port":
            touched_seas = self._prov_seas(prov) if self._kind(prov) == "land" else set()
            if not touched_seas:
                raise EditError(
                    f"{prov} is inland (doesn't touch a sea zone). Drop the port picture on {self.p.state_name(key)}'s coastal shore."
                )
            if hasattr(self, "_naval_exits") and hasattr(self, "_sea_state_ids"):
                ex = self._naval_exits().get(key)
                if ex is not None:
                    sea_ids = self._sea_state_ids()
                    exit_provs = {sp for sp, (_sk, sid_) in sea_ids.items() if sid_ == ex}
                    if exit_provs and not (touched_seas & exit_provs):
                        raise EditError(
                            f"{prov} does not touch {self.p.state_name(key)}'s naval exit sea zone (id {ex}). "
                            "Drop the port on the shore of its naval exit, or change the state's port/naval exit first."
                        )
        rel, mp, src = self._pic_path(kind)
        if not src:
            raise EditError(f"The mod and the game have no {kind} picture file.")
        self.mod_file(rel)
        t = self.text(mp)
        inst, _ = self._pic_instances(t)
        if sid not in inst:
            raise EditError(
                f"{self.p.state_name(key)} has no {kind} picture yet (use Fill in map pictures first)."
            )
        s, e = inst[sid]
        m = self.POS_RE.search(t, s, e)
        if not m:
            raise EditError(f"Can't find the {kind} position of {self.p.state_name(key)}.")
        t = t[: m.start()] + f"position={{ {x:.6f} {m.group(2)} {z:.6f} }}" + t[m.end() :]
        self.put(mp, t)
        self.created_note(mp, f"moved id {sid}'s {kind} picture (map editor)")
        locs = getattr(self, "locators", {}).get(key, {})
        msg = f"{self.p.state_name(key)}'s {kind} picture moved to {x:.0f}, {z:.0f} (on {prov})."
        if locs.get(kind) and locs.get(kind) != prov:
            self.note(msg)
            self._op_locator({"state": key, "kind": kind, "province": prov})
        else:
            self.note(msg)
        # Keep spline_network.splnet anchor in step with the moved picture
        if kind == "port":
            if hasattr(self, "_port_hub_follow"):
                self._port_hub_follow(key, (x, game_z(z, H)))
            if hasattr(self, "_naval_exits") and hasattr(self, "_splines_after_port"):
                ex = self._naval_exits().get(key)
                if ex is not None:
                    self._splines_after_port(key, ex, (x, game_z(z, H)))
        elif hasattr(self, "_land_hub_follow"):
            self._land_hub_follow(key, kind, x, z)

    def _ref_note(self, key):
        refs = self.references(key)
        if refs:
            more = f" and {len(refs) - 8} more" if len(refs) > 8 else ""
            self.note(
                f"{key} is still named in {len(refs)} place(s) to check by hand: {', '.join(refs[:8])}{more}."
            )


# ---------- what each edit is called, and its test card steps ----------


def describe_give(p, op):
    ps = op.get("provinces", [])
    what = ps[0] if len(ps) == 1 else f"{len(ps)} provinces"
    pops = (
        ""
        if op.get("pops", "share") == "share"
        else custom_shares(op)
        if op.get("pops") == "custom"
        else " (pops and buildings stay)"
    )
    return f"Give {what} to {p.country_name(op['country'].upper())} ({op['country'].upper()}){pops}"


def card_give(c, op):
    tag = (op.get("country") or "").upper()
    for key in c.prov_state(op.get("provinces", [])):
        c.add(
            f"Find {c.where(key)}. Hover its land: {c.cname(tag)} should own the given part, with a country border "
            "inside the state. Open the state: it should show the right owner, pops and buildings."
        )


def describe_locator(p, op):
    return f"Make {op['province']} the {op['kind']} locator of {p.state_name(op['state'])}"


def card_locator(c, op):
    key = op["state"].upper() if op.get("state") else None
    if key:
        c.add(
            f"Find {c.where(key)}. Its {KIND_WORD.get(op.get('kind'), op.get('kind'))} should now sit on province {op.get('province')}."
        )
        for line in c.picture_lines(key, [op.get("kind")]):
            c.add(line)


def describe_merge(p, op):
    return f"Merge {p.state_name(op['from'].upper())} ({op['from'].upper()}) into {p.state_name(op['into'].upper())} ({op['into'].upper()})"


def card_merge(c, op):
    into = (op.get("into") or "").upper()
    c.add(
        f"Find {c.where(into)}. {op.get('from', '').upper()} should be gone: its land is now part of "
        f"{c.sname(into)}, with no state border between them."
    )


def describe_move(p, op):
    ps = op.get("provinces", [])
    what = ps[0] if len(ps) == 1 else f"{len(ps)} provinces"
    pops = (
        ""
        if op.get("pops", "share") == "share"
        else custom_shares(op)
        if op.get("pops") == "custom"
        else " (pops stay)"
    )
    return f"Move {what} to {p.state_name(op['to'])} ({op['to']}){pops}"


def card_move(c, op):
    c.add(
        f"Find {c.where(op['to'])}. Hover its land: {len(op.get('provinces', []))} province(s) were moved into it "
        f"({', '.join(op.get('provinces', [])[:6])}{' …' if len(op.get('provinces', [])) > 6 else ''}). "
        "The border of the state should follow the new shape."
    )


def describe_new_state(p, op):
    n = len(op.get("provinces", []))
    return f"New state {op.get('key', '').upper()} ({op.get('name', '')}) from {n} province(s)" + (
        custom_shares(op) if op.get("pops") == "custom" else ""
    )


def card_new_state(c, op):
    key = (op.get("key") or "").upper()
    c.add(
        f"Find the new state {c.where(key)}. Hover it: the tooltip should name {op.get('name') or key}. "
        "Click it: the state panel should open with its pops and buildings."
    )
    c.add_pics(key)


def describe_picture_place(p, op):
    return f"Move {p.state_name(op['state']) + chr(39) + 's' if op.get('state') else 'a'} {op.get('kind')} picture"


def card_picture_place(c, op):
    key = (op.get("state") or "").upper()
    if key:
        c.where(key)
        for line in c.picture_lines(key, [op.get("kind")]):
            c.add(line + " It was dragged to a new place: check it sits where you put it.")


def describe_pictures(p, op):
    return "Fill in map pictures from the game's own positions"


def card_pictures(c, op):
    c.add(
        "Look over a few states whose map pictures (towns, ports, farms, mines, logging camps) were missing before: "
        "each picture should now stand inside its own state."
    )


def describe_pictures_move(p, op):
    n = len(op.get("moves", []))
    return f"Move {n} map picture(s) onto their locator provinces"


def card_pictures_move(c, op):
    ids = c.ws._state_ids() if hasattr(c.ws, "_state_ids") else {}
    keys = []
    for m in op.get("moves", []):
        key = ids.get(m.get("id"))
        if key and key not in keys:
            keys.append(key)
    for key in keys[:5]:
        c.where(key)
        c.add_pics(key)
    if len(keys) > 5:
        c.add(f"…and {len(keys) - 5} more state(s) had pictures moved; check a few of them the same way.")


def describe_merge_many(p, op):
    srcs = [str(x).upper() for x in (op.get("from") or [])]
    into = (op.get("into") or "").upper()
    return f"Merge {len(srcs)} state(s) into {p.state_name(into)}"


def card_merge_many(c, op):
    into = (op.get("into") or "").upper()
    srcs = [str(x).upper() for x in (op.get("from") or [])]
    c.where(into)
    c.add(
        f"Click {c.sname(into)}: it should now cover all provinces from {', '.join(srcs[:5])}"
        + (f" and {len(srcs) - 5} more" if len(srcs) > 5 else "")
        + ", and none of the merged states should exist separately."
    )


def describe_remove_state(p, op):
    return f"Remove the empty state {op['state'].upper()}"


def card_remove_state(c, op):
    c.add(
        f"The state {op.get('state', '').upper()} should be gone (it was empty). Nothing to see on the map."
    )


EDITS = [
    Edit("give", apply=StateOps._op_give, describe=describe_give, card=card_give),
    Edit("locator", apply=StateOps._op_locator, describe=describe_locator, card=card_locator),
    Edit("merge", apply=StateOps._op_merge, describe=describe_merge, card=card_merge),
    Edit("merge_many", apply=StateOps._op_merge_many, describe=describe_merge_many, card=card_merge_many),
    Edit("move", apply=StateOps._op_move, describe=describe_move, card=card_move),
    Edit("new_state", apply=StateOps._op_new_state, describe=describe_new_state, card=card_new_state),
    Edit(
        "picture_place",
        apply=StateOps._op_picture_place,
        describe=describe_picture_place,
        card=card_picture_place,
    ),
    Edit("pictures", apply=StateOps._op_pictures, describe=describe_pictures, card=card_pictures),
    Edit(
        "pictures_move",
        apply=StateOps._op_pictures_move,
        describe=describe_pictures_move,
        card=card_pictures_move,
    ),
    Edit(
        "remove_state",
        apply=StateOps._op_remove_state,
        describe=describe_remove_state,
        card=card_remove_state,
    ),
]
