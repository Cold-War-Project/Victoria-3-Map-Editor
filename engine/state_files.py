"""Shared helpers for the state files most edits change: state_regions, history/states,
history/pops and history/buildings.

StateFiles is a Workspace mixin. Feature modules (state_ops, people_ops, ...) call these public
methods through self; names with a leading underscore are used only in this module.
"""

import re

from . import pdx
from . import textedit as te
from .errors import EditError
from .pdx import prov_id


class StateFiles:
    def share_ignored(self, op, tag, st):
        if op.get("pops") == "custom":
            self.note(
                f"The hand-set share wasn't used: {tag} has no land left in {st}, so all its pops and buildings there had to go "
                "(the game can't keep people in a state where their country owns nothing). To leave some behind, keep at least one province."
            )

    def shares(self, op, natural):
        """(pops share, buildings share) for a move or give: by province count, or set by hand
        ("pops": "custom", "pop_share" and "building_share" in percent, 0-100)."""
        if op.get("pops") != "custom":
            return natural, natural

        def pct(k):
            v = op.get(k)
            if v in (None, ""):
                return natural
            try:
                v = float(v)
            except (TypeError, ValueError) as err:
                raise EditError(f"The share must be a number from 0 to 100, not {v!r}.") from err
            if not 0 <= v <= 100:
                raise EditError("The share must be from 0 to 100 percent.")
            return v / 100

        pf, bf = pct("pop_share"), pct("building_share")
        if pf >= 1:
            self.note("All the pops go, so the old owner keeps land there with nobody living on it.")
        if not pf:
            self.note("No pops go (share set to 0%).")
        if not bf:
            self.note("No buildings go (share set to 0%).")
        return pf, bf

    def owners_now(self):
        out = {}
        for x, s in self.pstate.items():
            o = self.powner.get(x)
            if o:
                out.setdefault(s, set()).add(o)
        return out

    # ---------- map_data/state_regions ----------

    def region_block(self, t, key):
        b = te.find_block(t, key)
        if b:
            return b
        raise EditError(f"Couldn't find {key} in its state_regions file.")

    def _region_set(self, key, change):
        path = self.region_path[key]
        t = self.text(path)
        b = self.region_block(t, key)
        pv = te.child(t, *te.inner(b), "provinces")
        if not pv:
            raise EditError(f"{key} has no provinces = {{ }} list.")
        body = t[pv["open"] + 1 : pv["close"]]
        quoted = '"' in body or bool(re.search(r'provinces\s*=\s*\{\s*"', t))
        ids = [prov_id(x) for x in re.findall(r"x?[0-9A-Fa-f]{6}", body)]
        ids = change(ids)
        q = '"' if quoted or not ids else ""
        new = " " + " ".join(f"{q}{x}{q}" for x in ids) + " " if ids else " "
        self.put(path, te.replace(t, pv["open"] + 1, pv["close"], new))

    def region_remove(self, key, ps):
        gone = set(ps)
        self._region_set(key, lambda ids: [x for x in ids if x not in gone])

    def region_add(self, key, ps):
        self._region_set(key, lambda ids: sorted(set(ids) | set(ps)))

    # ---------- common/history/states ----------

    def history_root(self, t):
        b = te.top_block(t)
        if b and b["key"].upper() == "STATES":
            return b
        raise EditError("The history states file has no STATES = { } block.")

    def state_block(self, t, root, key):
        return te.find_block(t, "s:" + key, *te.inner(root))

    def _create_state_for(self, t, sb, tag):
        for c in te.children(t, *te.inner(sb)):
            if c["key"] == "create_state" and re.search(
                r'\bcountry\s*=\s*"?c:' + re.escape(tag) + r"\b", t[c["open"] : c["close"]]
            ):
                return c
        return None

    def history_remove(self, key, tag, ps):
        """Take provinces out of tag's create_state in key. True if tag then owns none of key."""
        path = self.history_path.get(key)
        if not path:
            return False
        t = self.text(path)
        sb = self.state_block(t, self.history_root(t), key)
        cs = sb and self._create_state_for(t, sb, tag)
        if not cs:
            return False
        op = te.child(t, *te.inner(cs), "owned_provinces")
        if not op:
            return False
        gone = set(ps)
        ids = [prov_id(x) for x in re.findall(r"x?[0-9A-Fa-f]{6}", t[op["open"] + 1 : op["close"]])]
        left = [x for x in ids if x not in gone]
        if not left:
            s, e = te.whole_lines(t, cs)
            self.put(path, t[:s] + t[e:])
            return True
        self.put(path, te.replace(t, op["open"] + 1, op["close"], self._id_lines(t, op, left)))
        return False

    def _id_lines(self, t, op, ids):
        ind = te.indent_at(t, op["start"])
        return "\n" + "".join(f"{ind}{te.step(t)}{x}\n" for x in ids) + ind

    def history_add(self, key, tag, ps):
        """Give tag the provinces in key. True if this made a new create_state (a new split state)."""
        path = self.history_path.get(key)
        if not path:
            # the state has no history yet: add it to the file that has the most states
            path = max(set(self.history_path.values()), key=list(self.history_path.values()).count)
            self.history_path[key] = path
        t = self.text(path)
        root = self.history_root(t)
        sb = self.state_block(t, root, key)
        s1 = te.step(t)
        if not sb:
            ind = te.indent_at(t, root["start"]) + s1
            close_line = te.line_start(t, root["close"])
            t = te.replace(t, close_line, close_line, f"{ind}s:{key} = {{\n{ind}}}\n")
            self.put(path, t)
            sb = self.state_block(t, self.history_root(t), key)
        cs = self._create_state_for(t, sb, tag)
        if cs:
            op = te.child(t, *te.inner(cs), "owned_provinces")
            ids = [prov_id(x) for x in re.findall(r"x?[0-9A-Fa-f]{6}", t[op["open"] + 1 : op["close"]])]
            ids = sorted(set(ids) | set(ps))
            self.put(path, te.replace(t, op["open"] + 1, op["close"], self._id_lines(t, op, ids)))
            return False
        ind = te.indent_at(t, sb["start"]) + s1
        lines = [f"{ind}create_state = {{", f"{ind}{s1}country = c:{tag}", f"{ind}{s1}owned_provinces = {{"]
        lines += [f"{ind}{s1}{s1}{x}" for x in sorted(ps)]
        lines += [f"{ind}{s1}}}", f"{ind}}}"]
        new = "\n".join(lines) + "\n"
        others = [c for c in te.children(t, *te.inner(sb)) if c["key"] == "create_state"]
        if others:
            at = te.whole_lines(t, others[-1])[1]
        else:
            at = t.index("\n", sb["open"]) + 1
        self.put(path, te.replace(t, at, at, new))
        return True

    # ---------- pops and buildings ----------

    def region_state_block(self, t, sb, tag):
        for c in te.children(t, *te.inner(sb)):
            if c["key"] in ("region_state:" + tag,):
                return c
        return None

    def top_block(self, t):
        b = te.top_block(t)
        if not b:
            raise EditError("A history file has no top block.")
        return b

    def ensure_region_state(self, path, key, tag):
        """Make sure path has s:key = { region_state:tag = { } }. Returns the text."""
        t = self.text(path)
        top = self.top_block(t)
        eq = "={" if re.search(r"s:STATE_\w+=\{", t) else " = {"
        s1 = te.step(t)
        sb = self.state_block(t, top, key)
        if not sb:
            ind = te.indent_at(t, top["start"]) + s1
            cl = te.line_start(t, top["close"])
            t = te.replace(t, cl, cl, f"{ind}s:{key}{eq}\n{ind}}}\n")
            top = self.top_block(t)
            sb = self.state_block(t, top, key)
        if not self.region_state_block(t, sb, tag):
            ind = te.indent_at(t, sb["start"]) + s1
            cl = te.line_start(t, sb["close"])
            t = te.replace(t, cl, cl, f"{ind}region_state:{tag}{eq}\n{ind}}}\n")
        self.put(path, t)
        return t

    def find_rs(self, path, key, tag):
        t = self.text(path)
        sb = self.state_block(t, self.top_block(t), key)
        return t, sb, (sb and self.region_state_block(t, sb, tag))

    def pops_move(self, fs, to, tag, f, new_tag=None):
        """Move f of tag's pops in fs to to (all if f >= 1). With new_tag they become new_tag's pops."""
        dtag = new_tag or tag
        src = self.pops_path.get(fs)
        if not src:
            return
        t, sb, rs = self.find_rs(src, fs, tag)
        if not rs:
            return
        moved_blocks, total = [], 0
        pops = [c for c in te.children(t, *te.inner(rs)) if c["key"] == "create_pop"]
        if f >= 1:
            for c in pops:
                moved_blocks.append(t[te.line_start(t, c["start"]) : c["close"] + 1])
                m = re.search(r"\bsize\s*=\s*(\d+)", t[c["open"] : c["close"]])
                total += int(m.group(1)) if m else 0
            s, e = te.whole_lines(t, rs)
            t = t[:s] + t[e:]
            self.put(src, t)
        else:
            for c in reversed(pops):
                block = t[c["open"] : c["close"] + 1]
                m = re.search(r"\bsize\s*=\s*(\d+)", block)
                if not m:
                    continue
                size = int(m.group(1))
                stay = round(size * (1 - f))
                go = size - stay
                if go <= 0:
                    continue
                total += go
                whole = t[te.line_start(t, c["start"]) : c["close"] + 1]
                moved_blocks.insert(
                    0,
                    re.sub(
                        r"(\bsize\s*=\s*)\d+",
                        lambda mm, _go=go: mm.group(1) + str(_go),
                        whole,
                        count=1,
                    ),
                )
                a = c["open"] + m.start(1)
                t = te.replace(t, a, a + len(m.group(1)), str(stay))
            self.put(src, t)
        if not moved_blocks:
            return
        dst = self.pops_path.get(to) or src
        self.pops_path.setdefault(to, dst)
        for blk in moved_blocks:
            self._pops_add(dst, to, dtag, blk)
        pct = "all" if f >= 1 else f"{round(f * 100)}%"
        if new_tag and fs == to:
            self.note(f"{pct} of {tag}'s pops in {fs} ({total:,} people) now live in {new_tag}'s part.")
        else:
            self.note(f"{pct} of {tag}'s pops in {fs} ({total:,} people) moved to {to}.")

    @staticmethod
    def _pop_key(block_text):
        body = pdx.parse(block_text[block_text.index("{") + 1 : block_text.rindex("}")])
        return tuple(sorted((k, str(v)) for k, v in body.items() if k != "size"))

    def _pops_add(self, path, key, tag, blk):
        t = self.ensure_region_state(path, key, tag)
        t, sb, rs = self.find_rs(path, key, tag)
        want = self._pop_key(blk)
        m_go = re.search(r"\bsize\s*=\s*(\d+)", blk)
        for c in te.children(t, *te.inner(rs)):
            if c["key"] != "create_pop":
                continue
            if self._pop_key(t[c["open"] : c["close"] + 1]) == want and m_go:
                m = re.search(r"\bsize\s*=\s*(\d+)", t[c["open"] : c["close"]])
                if m:
                    a = c["open"] + m.start(1)
                    self.put(
                        path, te.replace(t, a, a + len(m.group(1)), str(int(m.group(1)) + int(m_go.group(1))))
                    )
                    return
        ind = te.indent_at(t, rs["start"]) + te.step(t)
        cl = te.line_start(t, rs["close"])
        self.put(path, te.replace(t, cl, cl, te.reindent(blk, ind)))

    # Buildings: each create_building lists its owners in add_ownership (country = { }, building = { }
    # for a financial district in a region, company = { }), each with its own levels. Monuments just
    # have level = 1. A state's buildings can be spread over several files (16_special.txt).

    def building_files_with(self, key):
        out = []
        for path in self.building_files:
            t = self.text(path)
            if re.search(r"\bs:" + re.escape(key) + r"\s*=", t):
                top = self.top_block(t)
                if self.state_block(t, top, key):
                    out.append(path)
        return out

    @staticmethod
    def bname(t, b):
        m = re.search(r'\bbuilding\s*=\s*"?([\w]+)"?', t[b["open"] : b["close"]])
        return m.group(1) if m else None

    @staticmethod
    def owners(t, b):
        """Owner entries of a create_building: [(entry block, levels)]; a monument gives [(None, level)]."""
        lo, hi = te.inner(b)
        ao = te.child(t, lo, hi, "add_ownership")
        if ao:
            out = []
            for c in te.children(t, *te.inner(ao)):
                m = re.search(r"\blevels\s*=\s*(\d+)", t[c["open"] : c["close"]])
                if m:
                    out.append((c, int(m.group(1))))
            return out
        m = re.search(r"\blevels?\s*=\s*(\d+)", t[lo:hi])
        return [(None, int(m.group(1)))] if m else []

    @staticmethod
    def entry_key(text):
        """An owner entry without its levels, for finding the same owner in another building."""
        return re.sub(r'[\s"]', "", re.sub(r"\blevels\s*=\s*\d+", "", text))

    def buildings_move(self, fs, to, tag, f, new_tag=None):
        """Move f of tag's building levels in fs to to (all of them if f >= 1).

        With new_tag the levels go to new_tag's part instead: lines owned by tag's government
        (country = { country = c:tag }) become new_tag's; financial district and company lines keep
        their owner (foreign-owned), except that if tag leaves the state completely, its financial
        district there is new_tag's now, so lines naming it (here and everywhere) change owner too."""
        dtag = new_tag or tag
        moved = []  # (building name, whole create_building text with only the moved levels)
        levels_moved = 0
        skipped_res = []
        rv_to = self.region_values(to) if to != fs and to in self.region_path else None
        rv_fs = self.region_values(fs) if rv_to is not None and fs in self.region_path else None
        for src in self.building_files_with(fs):
            t, sb, rs = self.find_rs(src, fs, tag)
            if not rs:
                continue
            blds = [c for c in te.children(t, *te.inner(rs)) if c["key"] == "create_building"]
            for b in reversed(blds):
                name = self.bname(t, b)
                owners = self.owners(t, b)
                if not name or not owners:
                    continue
                if rv_to is not None:
                    # Do not migrate resource/mine buildings into a state that has zero discovered amount
                    # or no matching resource cap when the source state treats that building as a resource.
                    to_cap = rv_to["capped"].get(name, 0)
                    to_disc, to_undisc = rv_to["res"].get(name, [0, 0])
                    is_res_in_to_zero = name in rv_to["res"] and to_disc <= 0 and to_cap <= 0
                    is_res_in_fs = rv_fs is not None and (name in rv_fs["capped"] or name in rv_fs["res"])
                    if is_res_in_to_zero or (is_res_in_fs and to_cap <= 0 and to_disc <= 0):
                        skipped_res.append(name)
                        continue
                # monuments (level = 1, no owners list) only move when the owner leaves the state
                goes = [n if f >= 1 else 0 if c is None else int(n * f + 0.5) for c, n in owners]
                if not any(goes):
                    continue
                whole_s, whole_e = te.whole_lines(t, b)
                block = t[te.line_start(t, b["start"]) : b["close"] + 1]
                base = te.line_start(t, b["start"])
                # the moved copy: each owner entry with the levels that go, entries with none left out
                copy = block
                for (c, _n), go in sorted(
                    zip(owners, goes, strict=False), key=lambda x: -(x[0][0]["start"] if x[0][0] else 0)
                ):
                    if c is None:
                        copy = re.sub(
                            r"(\blevels?\s*=\s*)\d+",
                            lambda m, _go=go: m.group(1) + str(_go),
                            copy,
                            count=1,
                        )
                        continue
                    cs, ce = te.whole_lines(t, c)
                    cs, ce = cs - base, ce - base
                    if go:
                        ent = re.sub(
                            r"(\blevels\s*=\s*)\d+",
                            lambda m, _go=go: m.group(1) + str(_go),
                            copy[cs:ce],
                            count=1,
                        )
                        copy = copy[:cs] + ent + copy[ce:]
                    else:
                        copy = copy[:cs] + copy[ce:]
                moved.insert(0, (name, copy))
                levels_moved += sum(goes)
                # what stays behind
                if all(n - go <= 0 for (_, n), go in zip(owners, goes, strict=False)):
                    t = t[:whole_s] + t[whole_e:]
                else:
                    for (c, n), go in sorted(
                        zip(owners, goes, strict=False), key=lambda x: -(x[0][0]["start"] if x[0][0] else 0)
                    ):
                        if not go:
                            continue
                        if c is None:
                            m = re.search(r"\blevels?\s*=\s*(\d+)", t[b["open"] : b["close"]])
                            a = b["open"] + m.start(1)
                            t = te.replace(t, a, a + len(m.group(1)), str(n - go))
                        elif n - go <= 0:
                            cs, ce = te.whole_lines(t, c)
                            t = t[:cs] + t[ce:]
                        else:
                            m = re.search(r"\blevels\s*=\s*(\d+)", t[c["open"] : c["close"]])
                            a = c["open"] + m.start(1)
                            t = te.replace(t, a, a + len(m.group(1)), str(n - go))
            # an owner that has left keeps no empty region_state behind
            sb2 = self.state_block(t, self.top_block(t), fs)
            rs2 = sb2 and self.region_state_block(t, sb2, tag)
            if (
                rs2
                and f >= 1
                and not [c for c in te.children(t, *te.inner(rs2)) if c["key"] == "create_building"]
            ):
                s, e = te.whole_lines(t, rs2)
                t = t[:s] + t[e:]
            self.put(src, t)
        if skipped_res:
            names = ", ".join(sorted(set(skipped_res)))
            self.note(
                f"Left {names} in {fs}: {to} has no discovered or capped resource capacity for it."
            )
        if not moved:
            return
        if new_tag:
            gov = lambda s: re.sub(
                r"\bcountry\s*=\s*\{[^{}]*\}",
                lambda m: re.sub(r"c:" + re.escape(tag) + r"\b", "c:" + new_tag, m.group()),
                s,
            )
            moved = [(name, gov(blk)) for name, blk in moved]
            if f >= 1:
                fixed = [self._fix_fd_owner(blk, fs, tag, new_tag) for _, blk in moved]
                moved = [(name, blk) for (name, _), (blk, _) in zip(moved, fixed, strict=False)]
                n_fixed = sum(k for _, k in fixed)
                for path in self.building_files:
                    new, k = self._fix_fd_owner(self.text(path), fs, tag, new_tag)
                    if k:
                        n_fixed += k
                        self.put(path, new)
                if n_fixed:
                    self.note(
                        f"{tag}'s financial district in {fs} is {new_tag}'s now, so {n_fixed} ownership "
                        f"line(s) naming it now name {new_tag}."
                    )
        elif f >= 1:
            fixed = [self._fix_region(blk, fs, to, tag) for _, blk in moved]
            n_fixed = sum(k for _, k in fixed)
            moved = [(name, blk) for (name, _), (blk, _) in zip(moved, fixed, strict=False)]
            n_fixed += self._rename_owner_region(fs, to, tag)
            if n_fixed:
                self.note(
                    f"{tag}'s financial district moved to {to} too, so {n_fixed} ownership line(s) "
                    f"that named {fs} now name {to}."
                )
        dests = self.building_files_with(to)
        default_dst = (
            dests[0]
            if dests
            else self.building_files_with(fs)[0]
            if self.building_files_with(fs)
            else self.building_files[0]
        )
        merged = 0
        for name, blk in moved:
            # Check ALL destination files in `dests` so buildings in dests[1:] merge in place instead of duplicating
            dst = default_dst
            for cand in dests:
                ct, _sb, crs = self.find_rs(cand, to, dtag)
                if crs and any(
                    c["key"] == "create_building" and self.bname(ct, c) == name
                    for c in te.children(ct, *te.inner(crs))
                ):
                    dst = cand
                    break
            merged += self.building_add(dst, to, dtag, name, blk)
        pct = "all" if f >= 1 else f"{round(f * 100)}%"
        where = f"{new_tag}'s part of {to}" if new_tag and fs == to else to
        self.note(
            f"{pct} of {tag}'s building levels in {fs} went to {where}: {levels_moved} level(s) of "
            f"{len(moved)} building(s)"
            + (f", {merged} added to {dtag}'s buildings already there." if merged else ".")
        )
        if any(n == "building_port" for n, _ in moved) and not self.p.states.get(to, {}).get("naval_exit_id"):
            self.note(f"A port moved to {to}, which has no naval exit. Check it in game.")

    def building_add(self, path, key, tag, name, blk):
        """Add a moved create_building to key; if tag already has that building there, add the levels
        to it instead (same owner entry: more levels; new owner entry: added to its add_ownership).
        Returns 1 if it merged into an existing building, else 0."""
        t = self.ensure_region_state(path, key, tag)
        t, sb, rs = self.find_rs(path, key, tag)
        target = None
        for c in te.children(t, *te.inner(rs)):
            if c["key"] == "create_building" and self.bname(t, c) == name:
                target = c
                break
        if target is None:
            ind = te.indent_at(t, rs["start"]) + te.step(t)
            cl = te.line_start(t, rs["close"])
            self.put(path, te.replace(t, cl, cl, te.reindent(blk, ind)))
            return 0
        tmp = blk
        tb = te.children(tmp)[0]
        for c, n in self.owners(tmp, tb):
            t, sb, rs = self.find_rs(path, key, tag)
            target = next(
                x
                for x in te.children(t, *te.inner(rs))
                if x["key"] == "create_building" and self.bname(t, x) == name
            )
            existing = self.owners(t, target)
            if c is None:
                if existing and existing[0][0] is None:
                    m = re.search(r"\blevels?\s*=\s*(\d+)", t[target["open"] : target["close"]])
                    a = target["open"] + m.start(1)
                    t = te.replace(t, a, a + len(m.group(1)), str(int(m.group(1)) + n))
                    self.put(path, t)
                continue
            want = self.entry_key(tmp[c["start"] : c["close"] + 1])
            hit = next(
                (x for x, _ in existing if x and self.entry_key(t[x["start"] : x["close"] + 1]) == want), None
            )
            if hit:
                m = re.search(r"\blevels\s*=\s*(\d+)", t[hit["open"] : hit["close"]])
                a = hit["open"] + m.start(1)
                t = te.replace(t, a, a + len(m.group(1)), str(int(m.group(1)) + n))
            else:
                ao = te.child(t, *te.inner(target), "add_ownership")
                if not ao:
                    # Target building had only level = N (no add_ownership): preserve both by inserting add_ownership
                    ind = te.indent_at(t, target["start"]) + te.step(t)
                    ent_txt = te.reindent(tmp[te.line_start(tmp, c["start"]) : c["close"] + 1], ind + te.step(t))
                    ao_blk = f"{ind}add_ownership = {{\n{ent_txt}{ind}}}\n"
                    cl = te.line_start(t, target["close"])
                    t = te.replace(t, cl, cl, ao_blk)
                else:
                    ind = te.indent_at(t, ao["start"]) + te.step(t)
                    cl = te.line_start(t, ao["close"])
                    t = te.replace(
                        t, cl, cl, te.reindent(tmp[te.line_start(tmp, c["start"]) : c["close"] + 1], ind)
                    )
            self.put(path, t)
        return 1

    def _rename_owner_region(self, fs, to, tag):
        """tag has left fs completely, so its financial district there is now in to: buildings
        anywhere owned by it (building = { ... country = c:tag region = fs }) now point to to."""
        n = 0
        for path in self.building_files:
            t = self.text(path)
            if fs not in t:
                continue
            new, k = self._fix_region(t, fs, to, tag)
            if k:
                n += k
                self.put(path, new)
        return n

    @staticmethod
    def _fix_fd_owner(text, state, tag, new_tag):
        """(text, count): ownership lines building = { type = building_financial_district|building_manor_house country = c:tag region = state } now name new_tag."""
        n = 0

        def fix(m):
            nonlocal n
            s = m.group()
            if (
                re.search(r'type\s*=\s*"?(?:building_financial_district|building_manor_house)"?', s)
                and re.search(r'country\s*=\s*"?c:' + re.escape(tag) + r"\b", s)
                and re.search(r'region\s*=\s*"?' + re.escape(state) + r"\b", s)
            ):
                n += 1
                return re.sub(r"c:" + re.escape(tag) + r"\b", "c:" + new_tag, s)
            return s

        return re.sub(r"\bbuilding\s*=\s*\{[^{}]*\}", fix, text), n

    @staticmethod
    def _fix_region(text, fs, to, tag):
        """(text, count): ownership lines building = { type = ... country = c:tag region = fs } changed to name to."""
        n = 0

        def fix(m):
            nonlocal n
            s = m.group()
            if re.search(r'country\s*=\s*"?c:' + re.escape(tag) + r"\b", s) and re.search(
                r'region\s*=\s*"?' + re.escape(fs) + r"\b", s
            ):
                n += 1
                return re.sub(r'(region\s*=\s*"?)' + re.escape(fs) + r"\b", lambda mm: mm.group(1) + to, s)
            return s

        return re.sub(r"\bbuilding\s*=\s*\{[^{}]*\}", fix, text), n
