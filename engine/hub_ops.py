"""Hub names: the names of a state's city, port, farm, mine and wood pictures (part of the Workspace).

How the game names hubs (checked against 1.15.3 and CWP, 2026-12-05):
- Default names are localisation keys HUB_NAME_<STATE>_<kind>, e.g. HUB_NAME_STATE_LOWER_SILESIA_city: "Breslau".
- Other versions add a suffix, HUB_NAME_STATE_LOWER_SILESIA_city_polish: "Wrocław". A state-scope effect
  switches a state's hubs to them (set_hub_names = polish) or back (reset_hub_names = yes). A state scope
  is one owner's part of a state region, so each part of a split state can show its own names.
- The game's dynamic naming (common/scripted_effects/00_dynamic_state_names_*.txt) runs this on owner
  changes; CWP's rule is to go by the owner's primary culture, never a country tag.

What the editor writes:
- Names: in the mod file that already has the key, else in its own replace file (the mod's naming
  settings, naming.py, say where), which also overrides game names.
- Per-culture versions use the culture as suffix. A script of the editor's own (in common/scripted_effects,
  rebuilt from the names file each time) switches to them, chained after the game's naming in
  common/on_actions, the way CWP did the
  Palestine state names. Where the game's script already switches a state to that suffix, it's left to it;
  in a state the game's script doesn't name, other owners get the default names back.
"""

import os
import re

from . import textedit as te
from .card_words import KIND_WORD
from .errors import EditError
from .paths import norm
from .registry import Edit, Route

KINDS = ("city", "port", "farm", "mine", "wood")
HUB_KEY = re.compile(r"^HUB_NAME_(STATE_\w+?)_(city|port|farm|mine|wood)(?:_(\w+))?$")


class HubOps:
    # ---------- where things go ----------

    # file names, script keys and notes come from the mod's naming settings (naming.py)

    def _hub_loc_path(self):
        rel = self.naming.file("hub_names")
        return os.path.join(self.p.mod, rel), rel

    def _hub_script_rels(self):
        return self.naming.file("hub_script"), self.naming.file("hub_on_actions")

    def cultures(self):
        if getattr(self, "_cultures", None) is None:
            found = []
            for path in self.p.folder_files("common/cultures"):
                found += re.findall(r"^(\w+)\s*=\s*\{", self._read(path), re.M)
            self._cultures = sorted(set(found))
        return self._cultures

    def _mod_loc_files(self):
        """The mod's English .yml files, the editor's own names file last."""
        own, _ = self._hub_loc_path()
        out = []
        for base in (
            os.path.join(self.p.mod, "localization", "english"),
            os.path.join(self.p.mod, "localization", "replace"),
        ):
            for dirpath, _, files in os.walk(base):
                for f in sorted(files):
                    if f.lower().endswith(".yml"):
                        path = os.path.join(dirpath, f)
                        if os.path.normcase(path) != os.path.normcase(own):
                            out.append(path)
        return out

    def _loc_line(self, key):
        return re.compile(r"^[ \t]*" + re.escape(key) + r':\d*[ \t]+"((?:[^"\\\n]|\\.)*)"[^\n]*\n?', re.M)

    def _key_file(self, key):
        """The mod file (other than the editor's own) that defines key, or None."""
        cache = self.__dict__.setdefault("_keyfile_cache", {})
        if key in cache:
            return cache[key]
        hit = None
        pat = self._loc_line(key)
        for path in self._mod_loc_files():
            t = self._read(path)
            if key in t and pat.search(t):
                hit = path
                break
        cache[key] = hit
        return hit

    # ---------- names ----------

    def loc_set(self, key, value, why=None):
        """Set one localisation value: where the mod already has it, else in the editor's names file."""
        safe = value.replace('"', "'").strip()
        path = self._key_file(key)
        if path:
            t = self.text(path)
            m = self._loc_line(key).search(t)
            self.put(path, t[: m.start(1)] + safe + t[m.end(1) :])
        else:
            mp, rel = self._hub_loc_path()
            self.mod_file(rel)
            t = self.text(mp)
            if not t.strip():
                t = "l_english:\n\n" + self.naming.note("hub_names")
            pat = self._loc_line(key)
            m = pat.search(t)
            was = self.base_loc.get(key)
            # no quote marks in the note: the game reads a value up to the line's LAST quote mark, so
            # 'X: "New"  # was: "Old"' showed in game as: New" was: "Old (found 2026-12-05, Illinois test)
            note = f"  # was: {was.replace(chr(34), '')}" if was is not None and was != safe and not m else ""
            if m:
                old = t[m.start() : m.end()]
                keep = re.search(r'"\s*(#.*)$', old.rstrip("\n"))
                note = "  " + keep.group(1).replace('"', "") if keep else ""
                t = t[: m.start()] + f' {key}: "{safe}"{note}\n' + t[m.end() :]
            else:
                t = t.rstrip("\n") + f'\n {key}: "{safe}"{note}\n'
            self.put(mp, t)
        self.p.loc[key] = safe

    def loc_drop_own(self, pattern):
        """Take keys matching pattern (a regex for the key) out of the editor's names file. Returns how many."""
        mp, _ = self._hub_loc_path()
        if norm(mp) not in self.orig and not os.path.isfile(mp):
            return 0
        t = self.text(mp)
        rx = re.compile(r"^[ \t]*(" + pattern + r"):\d*[ \t]+\"[^\n]*\n?", re.M)
        gone = [m.group(1) for m in rx.finditer(t)]
        if gone:
            t = rx.sub("", t)
            if not re.search(r"^ HUB_NAME_", t, re.M) and self.orig[norm(mp)][1] == "":
                t = ""
            self.put(mp, t)
            for k in gone:
                if k in self.base_loc and self._key_file(k) is None:
                    self.p.loc[k] = self.base_loc[k]
                else:
                    self.p.loc.pop(k, None)
        return len(gone)

    def hub_kinds(self, key):
        """The picture kinds a state has (from its city/port/farm/mine/wood lines)."""
        locs = getattr(self, "locators", self.base_locators).get(key, {})
        return [k for k in KINDS if locs.get(k)]

    def _team_suffixes(self, key):
        """(the game's or the team's naming script has a block for key, the hub suffixes it switches to)."""
        name = f"{key}_state_name_assign"
        for path in self.p.folder_files("common/scripted_effects"):
            t = self._read(path)
            if name not in t:
                continue
            b = te.find_block(t, name)
            if b:
                return True, set(re.findall(r"set_hub_names\s*=\s*(\w+)", t[b["open"] : b["close"]]))
        return False, set()

    def hub_info(self, key):
        """Everything the Hub names panel shows for one state."""
        kinds = self.hub_kinds(key)
        own_path, _ = self._hub_loc_path()
        own = self._read(own_path) if (norm(own_path) in self.orig or os.path.isfile(own_path)) else ""
        team, team_sfx = self._team_suffixes(key)
        cults = set(self.cultures())
        variants = {}
        for k, v in self.p.loc.items():
            m = HUB_KEY.match(k)
            if m and m.group(1) == key and m.group(3):
                variants.setdefault(m.group(3), {})[m.group(2)] = v
        out = []
        for sfx in sorted(variants):
            mine = bool(
                re.search(r"^ HUB_NAME_" + re.escape(key) + r"_\w+_" + re.escape(sfx) + r":", own, re.M)
            )
            out.append(
                {
                    "suffix": sfx,
                    "names": variants[sfx],
                    "culture": sfx in cults,
                    "team": sfx in team_sfx,
                    "removable": mine,
                }
            )
        return {
            "state": key,
            "name": self.p.state_name(key),
            "kinds": kinds,
            "default": {k: self.p.loc.get(f"HUB_NAME_{key}_{k}", "") for k in kinds},
            "variants": out,
            "team_script": team,
        }

    # ---------- the edit ----------

    def _op_hub_names(self, op):
        key = (op.get("state") or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        kinds = self.hub_kinds(key)
        if not kinds:
            raise EditError(f"{key} has no city, farm, mine, wood or port province yet.")
        cul = (op.get("culture") or "").strip().lower() or None
        known = cul and any(f"HUB_NAME_{key}_{k}_{cul}" in self.p.loc for k in KINDS)
        if cul and cul not in self.cultures() and not known:
            raise EditError(
                f"There's no culture called {cul}. Pick one from the list, or pick a country on the map."
            )
        names = {k: (v or "").strip() for k, v in (op.get("names") or {}).items() if k in kinds}
        sname = self.p.state_name(key)
        if op.get("remove"):
            if not cul:
                raise EditError("The default names can't be removed, only changed.")
            n = self.loc_drop_own(f"HUB_NAME_{re.escape(key)}_(?:{'|'.join(KINDS)})_{re.escape(cul)}")
            if not n:
                raise EditError(
                    f"The {cul} names of {sname} come from the game or the team's files, "
                    "so they can be changed but not removed here."
                )
            self.note(f"{sname}'s {cul} names removed.")
            self.hub_script_refresh()
            return
        if not any(names.values()):
            raise EditError("Type at least one name.")
        done = []
        for k in kinds:
            v = names.get(k) or ""
            full = f"HUB_NAME_{key}_{k}" + (f"_{cul}" if cul else "")
            if not v:
                if not cul or self.p.loc.get(full):
                    continue
                v = self.p.loc.get(f"HUB_NAME_{key}_{k}") or sname  # every kind needs a name once switched
            if self.p.loc.get(full) == v:
                continue
            self.loc_set(full, v)
            done.append(f"{k} {v}")
        who = f"{cul} owners" if cul else "the default"
        self.note(f"{sname}, {who}: " + (", ".join(done) if done else "no change") + ".")
        if cul:
            team, team_sfx = self._team_suffixes(key)
            if cul in team_sfx:
                self.note(
                    f"The game's own naming script already switches {sname} to these names for its owners."
                )
            else:
                self.note(
                    f"Shown when the owner of {sname} (or of its part of the state) has {cul} as a primary culture."
                )
        self.hub_script_refresh()

    def hub_defaults_for_new(self, key, chosen):
        """Placeholder names for a new state (its own name for each picture) so no raw keys show."""
        sname = self.p.state_name(key)
        for kind in chosen:
            self.loc_set(f"HUB_NAME_{key}_{kind}", sname)
        if chosen:
            self.note(f"Its {', '.join(chosen)} names are '{sname}' for now. Change them under Hub names.")

    def hub_names_drop(self, key):
        n = self.loc_drop_own(f"HUB_NAME_{re.escape(key)}_\\w+")
        if n:
            self.note(f"{key}'s {n} hub name(s) taken out of the editor's names file.")
            self.hub_script_refresh()

    # ---------- the switching script ----------

    def hub_script_refresh(self):
        mp, _ = self._hub_loc_path()
        own = self.text(mp) if (norm(mp) in self.orig or os.path.isfile(mp)) else ""
        cults = set(self.cultures())
        rules = {}
        for m in re.finditer(r"^ HUB_NAME_(STATE_\w+?)_(?:city|port|farm|mine|wood)_(\w+):", own, re.M):
            st, sfx = m.group(1), m.group(2)
            if sfx in cults and st in self.region_path and sfx not in rules.setdefault(st, []):
                rules[st].append(sfx)
        eff = self.naming.key("hub_effect")
        s_rel, a_rel = self._hub_script_rels()
        blocks = []
        for st in sorted(rules):
            team, team_sfx = self._team_suffixes(st)
            sfxs = [s for s in rules[st] if s not in team_sfx]
            if not sfxs:
                continue
            lines = [
                f"\t\t{'if' if not blocks else 'else_if'} = {{",
                f"\t\t\tlimit = {{ state_region = s:{st} }}",
            ]
            for i, s in enumerate(sfxs):
                lines += [
                    f"\t\t\t{'if' if i == 0 else 'else_if'} = {{",
                    f"\t\t\t\tlimit = {{ owner ?= {{ country_has_primary_culture = cu:{s} }} }}",
                    f"\t\t\t\tset_hub_names = {s}",
                    "\t\t\t}",
                ]
            if not team:
                lines += ["\t\t\telse = {", "\t\t\t\treset_hub_names = yes", "\t\t\t}"]
            lines.append("\t\t}")
            blocks.append("\n".join(lines))
        script = (
            self.naming.note("hub_script") + f"{eff} = {{\n"
            "\tif = {\n"
            "\t\tlimit = { NOT = { has_game_rule = no_dynamic_naming } }\n"
            + ("\n".join(blocks) + "\n" if blocks else "")
            + "\t}\n}\n"
        )

        actions = (
            self.naming.note("hub_on_actions") + "\n"
            f"on_state_owner_change = {{\n\ton_actions = {{ {eff}_state }}\n}}\n\n"
            f"on_state_created = {{\n\ton_actions = {{ {eff}_state }}\n}}\n\n"
            f"on_become_independent = {{\n\ton_actions = {{ {eff}_country }}\n}}\n\n"
            f"on_become_subject = {{\n\ton_actions = {{ {eff}_country }}\n}}\n\n"
            "# Root = state.\n"
            f"{eff}_state = {{\n\teffect = {{\n\t\t{eff} = yes\n\t}}\n}}\n\n"
            "# Root = country.\n"
            f"{eff}_country = {{\n\teffect = {{\n\t\tevery_scope_state = {{\n\t\t\t{eff} = yes\n\t\t}}\n\t}}\n}}\n"
        )
        for rel, body in ((s_rel, script), (a_rel, actions)):
            path = os.path.join(self.p.mod, rel)
            exists = norm(path) in self.orig or os.path.isfile(path)
            if not blocks and not exists:
                continue
            self.mod_file(rel)
            if not blocks and self.orig[norm(path)][1] == "":
                self.put(path, "")  # made in these edits and no longer needed: not written
            elif self.text(path) != body:
                self.put(path, body)


# ---------- what each edit is called, and its test card steps ----------


def describe_hub_names(p, op):
    who = f"{op['culture']} owners" if op.get("culture") else "default"
    what = "remove the" if op.get("remove") else "set the"
    return f"Hub names of {p.state_name(op['state'].upper())}: {what} {who} names"


def card_hub_names(c, op):
    key = op["state"].upper()
    names = c.p.hub_names(key)
    if op.get("remove"):
        c.add(
            f"Find {c.where(key)}. Hover its town, port, farm, mine and logging camp: the "
            f"{op.get('culture') + ' owner' if op.get('culture') else 'default'} names should be gone."
        )
        return
    shown = ", ".join(f"{KIND_WORD.get(k, k)} {v}" for k, v in names.items())
    who = f" (these show only when a country of {op['culture']} culture owns it)" if op.get("culture") else ""
    c.add(f"Find {c.where(key)}. Hover each picture: the names should be {shown or 'the new names'}{who}.")
    for line in c.picture_lines(key):
        c.add(line)


EDITS = [
    Edit("hub_names", apply=HubOps._op_hub_names, describe=describe_hub_names, card=card_hub_names),
]


def _hubs_route(r):
    key = r.q.get("state", "").upper()
    if key not in r.ws.region_path:
        return 404, {"error": f"There's no state called {key}."}
    return dict(r.ws.hub_info(key), cultures=r.ws.cultures())


ROUTES = [Route("/api/edit/hubs", _hubs_route, workspace=True)]
