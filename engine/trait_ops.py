"""State traits: add them to states, take them off, make new ones, change or delete them.

Where traits live:
  map_data/state_regions        traits = { "state_trait_x" ... } in each state (what a state has)
  common/state_traits           state_trait_x = { icon modifier technology_modifier
                                disabling_technologies required_techs_for_colonization }
  localization                  state_trait_x: "Shown name"   (no _desc in the game's files)
  gfx/interface/icons/state_trait_icons/*.dds   the icons (150 x 150)
Scripts can also name a trait (has_state_trait, add_state_trait): those are only listed.

Ops (see edits.py):
  {"op": "traits", "state": "STATE_X", "add": [...], "remove": [...]}
  {"op": "trait", "key": "state_trait_x", "new": true|false, "name": "Shown name", "icon": "gfx/...dds",
   "modifiers": {"state_infrastructure_add": "15"},
   "tech_modifiers": [{"technologies": ["dynamite"], "modifiers": {...}}],
   "disabling_technologies": [...], "required_techs_for_colonization": [...], "states": [...]}
      Make a trait (new: in the editor's own file, see naming.py) or change one where it is
      defined (a game file is copied into the mod first). "states" (new traits only): add it there too.
  {"op": "delete_trait", "key": "state_trait_x"}
      Remove its definition, take it off every state, and drop its name from the editor's names file.
"""

import datetime
import io
import os
import re

from PIL import Image

from . import locations, naming, pdx
from . import textedit as te
from .errors import EditError
from .paths import norm
from .registry import Edit, Route

FOLDER = "common/state_traits"
ICON_DIR = "gfx/interface/icons/state_trait_icons"
KNOWN = (
    "icon",
    "modifier",
    "technology_modifier",
    "disabling_technologies",
    "required_techs_for_colonization",
)
MASKS = ("state", "building", "goods_output")
KEY_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
NUM_RX = re.compile(r"^-?\d+(\.\d+)?$")
_CACHE = {}


def _docs(p):
    """Victoria 3's script docs folder (from user_data_dir(), with fallback next to the mod folder)."""
    d = locations.docs_dir()
    if os.path.isfile(os.path.join(d, "modifiers.log")):
        return d
    if p.mod:
        sibling = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(p.mod))), "docs")
        if os.path.isfile(os.path.join(sibling, "modifiers.log")):
            return sibling
    return d


def _fallback_modifier_types(p):
    """Synthesize non-blocking fallback modifiers from common/modifier_type_definitions, buildings & goods
    when Victoria 3's docs/modifiers.log has not been generated yet."""
    seen = {}
    for path in p.folder_files("common/modifier_type_definitions"):
        try:
            tree = p.parse_file(path)
        except Exception:
            continue
        for key, body in tree.items():
            if not key or not isinstance(body, pdx.Block):
                continue
            mask = "state" if key.startswith("state_") else "building" if key.startswith("building_") else "goods_output" if key.startswith("goods_") else "state"
            seen[key] = {
                "key": key,
                "name": p.loc.get(key, key.replace("_", " ").title()),
                "desc": "From common/modifier_type_definitions (docs/modifiers.log not found)",
                "mask": mask,
            }
    for path in p.folder_files("common/buildings"):
        try:
            tree = p.parse_file(path)
        except Exception:
            continue
        for bkey, body in tree.items():
            if not bkey or not isinstance(body, pdx.Block):
                continue
            k = f"{bkey}_throughput_add"
            seen.setdefault(
                k,
                {
                    "key": k,
                    "name": f"{bkey} throughput",
                    "desc": "Synthesized fallback modifier (run Victoria 3 with -script_docs for full list)",
                    "mask": "building",
                },
            )
    for path in p.folder_files("common/goods"):
        try:
            tree = p.parse_file(path)
        except Exception:
            continue
        for gkey, body in tree.items():
            if not gkey or not isinstance(body, pdx.Block):
                continue
            k = f"goods_output_{gkey}_mult"
            seen.setdefault(
                k,
                {
                    "key": k,
                    "name": f"{gkey} output",
                    "desc": "Synthesized fallback modifier (run Victoria 3 with -script_docs for full list)",
                    "mask": "goods_output",
                },
            )
    return {
        "types": sorted(seen.values(), key=lambda t: t["key"]),
        "file": None,
        "date": None,
        "fallback": True,
    }


def modifier_types(p):
    """[{key, name, desc, mask}] usable in a state trait, from docs/modifiers.log (or fallback)."""
    d = _docs(p)
    path = os.path.join(d, "modifiers.log") if d else None
    if not path or not os.path.isfile(path):
        return _fallback_modifier_types(p)
    mt = os.path.getmtime(path)
    c = _CACHE.get("mods")
    if c and c[0] == (path, mt):
        return c[1]
    out, cur = [], None
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            if line.startswith("--- Potential"):
                break  # templates (with <building> etc.), not real names
            m = re.match(r"^([a-z0-9_]+):\s*$", line)
            if m:
                cur = {"key": m.group(1), "name": "", "desc": "", "mask": ""}
                out.append(cur)
                continue
            m = re.match(r"^\s+(Mask|Name|Description):\s*(.*)$", line)
            if m and cur:
                v = re.sub(r"\b\w+!\s*", "", m.group(2))  # icon markers like "hardwood!"
                v = re.sub(r"[\x00-\x1f]", "", v).strip()
                cur[{"Mask": "mask", "Name": "name", "Description": "desc"}[m.group(1)]] = v
    types = sorted((t for t in out if t["mask"] in MASKS), key=lambda t: t["key"])
    res = {"types": types, "file": path, "date": datetime.date.fromtimestamp(mt).isoformat(), "fallback": False}
    _CACHE["mods"] = ((path, mt), res)
    return res


def technologies(p):
    keys = []
    for path in p.folder_files("common/technology/technologies"):
        try:
            for e in p.parse_file(path):
                if e.key and isinstance(e.value, pdx.Block):
                    keys.append(e.key)
        except Exception:
            continue
    return sorted(set(keys))


def icons(p):
    """Trait icons (relative paths), the mod's and the game's."""
    out = set()
    for base in (p.game, p.mod):
        if base and os.path.isdir(os.path.join(base, ICON_DIR)):
            for f in os.listdir(os.path.join(base, ICON_DIR)):
                if f.lower().endswith(".dds"):
                    out.add(f"{ICON_DIR}/{f}")
    return sorted(out)


def icon_png(p, rel):
    """A trait icon as PNG bytes (Pillow reads .dds), or None. Only from the trait icon folders."""
    rel = rel.replace("\\", "/").lstrip("/")
    if not rel.startswith(ICON_DIR + "/") or ".." in rel:
        return None
    path = p.file(rel)
    if not path:
        return None
    key = ("icon", path, os.path.getmtime(path))
    if key in _CACHE:
        return _CACHE[key]
    try:
        im = Image.open(path)
        im.load()
    except Exception:
        return None
    buf = io.BytesIO()
    im.convert("RGBA").resize((64, 64)).save(buf, "PNG")
    _CACHE[key] = buf.getvalue()
    return _CACHE[key]


def _number(v):
    v = str(v).strip()
    if not NUM_RX.match(v):
        raise EditError(f"{v!r} isn't a number. Use a dot for decimals, like 0.15 or -5.")
    return v


class TraitOps:
    # ---------- reading ----------

    def _raw(self, path):
        """A file's text as this replay sees it (pending edits included, nothing created)."""
        k = norm(path)
        if k in self.files:
            return self.files[k]
        if k in self.orig:
            return self.orig[k][1]
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return f.read().replace("\r\n", "\n")

    def _trait_files(self):
        """Files of common/state_traits in load order, including ones this replay makes."""
        found = {os.path.basename(x).lower(): x for x in self.p.folder_files(FOLDER)}
        sep = os.sep
        for k, o in self.orig.items():
            rel = os.path.relpath(o[0], self.p.mod)
            if (
                rel.lower().startswith(FOLDER.replace("/", sep) + sep)
                and rel.lower().endswith(".txt")
                and k in self.files
            ):
                found[os.path.basename(o[0]).lower()] = o[0]
        return [found[k] for k in sorted(found)]

    def _defs(self):
        """{key: {path, ...parsed}} for every trait; a later file wins, like the game."""
        out = {}
        for path in self._trait_files():
            t = self._raw(path)
            for c in te.children(t):
                inner = t[c["open"] + 1 : c["close"]]
                out[c["key"]] = {"path": path, "text": inner}
        return out

    def _parse_def(self, inner):
        b = pdx.parse(inner)
        d = {
            "icon": (b.get("icon") or "").strip('"'),
            "modifiers": {},
            "tech_modifiers": [],
            "disabling_technologies": [],
            "required_techs_for_colonization": [],
            "other": [],
        }
        for k, v in b.items():
            if k == "modifier" and isinstance(v, pdx.Block):
                d["modifiers"].update({mk: str(mv) for mk, mv in v.items()})
            elif k == "technology_modifier" and isinstance(v, pdx.Block):
                techs = v.get("technologies")
                mods = v.get("modifier")
                d["tech_modifiers"].append(
                    {
                        "technologies": [str(x).strip('"') for x in techs.values()]
                        if isinstance(techs, pdx.Block)
                        else [],
                        "modifiers": {mk: str(mv) for mk, mv in mods.items()}
                        if isinstance(mods, pdx.Block)
                        else {},
                    }
                )
            elif k in ("disabling_technologies", "required_techs_for_colonization") and isinstance(
                v, pdx.Block
            ):
                d[k] = [str(x).strip('"') for x in v.values()]
            elif k not in KNOWN:
                d["other"].append(k)
        return d

    def _trait_names(self):
        """{state_trait_x: name}: the game's, then the mod's, then replace folders (later wins)."""
        ck = ("tlocfiles", self.p.mod)
        if ck not in _CACHE:
            files = []
            for base in (self.p.game, self.p.mod):
                if not base:
                    continue
                root = os.path.join(base, "localization")
                for d, _, fs in os.walk(root):
                    for f in sorted(fs):
                        if f.lower().endswith("_l_english.yml"):
                            path = os.path.join(d, f)
                            try:
                                with open(path, encoding="utf-8-sig", errors="replace") as fh:
                                    if "state_trait_" in fh.read():
                                        files.append(path)
                            except OSError:
                                pass
            _CACHE[ck] = files
        files = list(_CACHE[ck])
        mine = os.path.join(self.p.mod, self.naming.file("trait_names"))
        if norm(mine) in self.files and mine not in files:
            files.append(mine)
        files.sort(key=lambda x: ("replace" in x.lower().replace("\\", "/").split("/"), x.lower()))
        out, where = {}, {}
        rx = re.compile(r'^\s*(state_trait_\w+|\w+):\d*\s*"(.*)"\s*(?:#.*)?$')
        for path in files:
            if not os.path.isfile(path) and norm(path) not in self.files:
                continue
            for line in self._raw(path).split("\n"):
                m = rx.match(line)
                if m:
                    out[m.group(1)] = m.group(2)
                    where[m.group(1)] = path
        self._tname_where = where
        return out

    def traits_info(self):
        """Everything the trait screens need."""
        defs = self._defs()
        names = self._trait_names()
        used = {}
        for key, s in self.p.states.items():
            for t in s.get("traits", []):
                used.setdefault(t, []).append(key)
        out = []
        for key, d in sorted(defs.items()):
            pd = self._parse_def(d["text"])
            out.append(
                dict(
                    pd,
                    key=key,
                    name=names.get(key, ""),
                    file=self.p.rel_path(d["path"]).replace("\\", "/"),
                    source=self.p.source(d["path"]),
                    states=sorted(used.get(key, [])),
                )
            )
        unknown = sorted(set(used) - set(defs))
        return {
            "traits": out,
            "by_state": {k: s.get("traits", []) for k, s in self.p.states.items() if not s["is_sea"]},
            "unknown": [{"key": k, "states": used[k]} for k in unknown],
            "new_file": self.naming.file("trait_defs").replace(os.sep, "/"),
            "names_file": self.naming.file("trait_names").replace(os.sep, "/"),
        }

    # ---------- ops ----------

    def _op_traits(self, op):
        key = (op.get("state") or "").upper()
        if key not in self.region_path:
            raise EditError(f"There's no state called {key}.")
        defs = self._defs()
        have = self.region_values(key)["traits"]
        add = [t for t in op.get("add") or [] if t]
        rem = set(op.get("remove") or [])
        for t in add:
            if t not in defs:
                raise EditError(f"There's no trait called {t}. Make it first (Make a new trait).")
        new = [t for t in have if t not in rem] + [t for t in add if t not in have]
        if new == have:
            raise EditError("Nothing changes: those traits are already there (or already gone).")
        self.region_set_list(key, "traits", new)
        names = self._trait_names()
        nm = lambda t: names.get(t) or t
        done = [f"added {nm(t)}" for t in add if t not in have] + [
            f"took off {nm(t)}" for t in have if t in rem
        ]
        self.note(f"{self.p.state_name(key)}: " + ", ".join(done) + ".")
        if not new:
            self.note(f"{self.p.state_name(key)} has no traits now (its traits = {{ }} line is left empty).")

    def _trait_block(self, key, d, ind="\t", other=""):
        i2, i3 = ind * 2, ind * 3
        lines = [f"{key} = {{", f'{ind}icon = "{d["icon"]}"']
        for k in ("required_techs_for_colonization", "disabling_technologies"):
            if d.get(k):
                lines += ["", f"{ind}{k} = {{ " + " ".join(f'"{x}"' for x in d[k]) + " }"]
        if d.get("modifiers"):
            lines += (
                ["", f"{ind}modifier = {{"]
                + [f"{i2}{k} = {v}" for k, v in d["modifiers"].items()]
                + [f"{ind}}}"]
            )
        for tm in d.get("tech_modifiers") or []:
            lines += (
                [
                    "",
                    f"{ind}technology_modifier = {{",
                    f"{i2}technologies = {{ " + " ".join(tm["technologies"]) + " }",
                    f"{i2}modifier = {{",
                ]
                + [f"{i3}{k} = {v}" for k, v in tm["modifiers"].items()]
                + [f"{i2}}}", f"{ind}}}"]
            )
        if other.strip():
            lines += [""] + [ind + x.strip() if x.strip() else "" for x in other.strip("\n").split("\n")]
        lines.append("}")
        return "\n".join(lines) + "\n"

    def _clean_def(self, op, mtypes, techs):
        d = {
            "icon": (op.get("icon") or "").strip(),
            "modifiers": {},
            "tech_modifiers": [],
            "disabling_technologies": [],
            "required_techs_for_colonization": [],
        }
        if not d["icon"]:
            raise EditError("Pick an icon for the trait.")
        if not self.p.file(d["icon"]):
            raise EditError(f"There's no icon file {d['icon']} in the mod or the game.")
        known = {t["key"] for t in mtypes}

        def mods(m, where):
            out = {}
            for k, v in (m or {}).items():
                k = k.strip()
                if not k:
                    continue
                if known and k not in known:
                    raise EditError(
                        f"{k} ({where}) isn't a state, building or goods output modifier the game knows."
                    )
                out[k] = _number(v)
            return out

        d["modifiers"] = mods(op.get("modifiers"), "effects")
        for tm in op.get("tech_modifiers") or []:
            ts = [t.strip() for t in tm.get("technologies") or [] if t.strip()]
            ms = mods(tm.get("modifiers"), "effects after a technology")
            if not ts and not ms:
                continue
            if not ts or not ms:
                raise EditError(
                    "Each 'stronger after a technology' row needs at least one technology and one effect."
                )
            d["tech_modifiers"].append({"technologies": ts, "modifiers": ms})
        for k in ("disabling_technologies", "required_techs_for_colonization"):
            d[k] = [t.strip() for t in op.get(k) or [] if t.strip()]
        bad = [
            t
            for t in sum([tm["technologies"] for tm in d["tech_modifiers"]], [])
            + d["disabling_technologies"]
            + d["required_techs_for_colonization"]
            if techs and t not in techs
        ]
        if bad:
            raise EditError(f"There's no technology called {', '.join(dict.fromkeys(bad))} in this mod.")
        if not d["modifiers"] and not d["tech_modifiers"]:
            raise EditError("Give the trait at least one effect.")
        return d

    def _op_trait(self, op):
        key = (op.get("key") or "").strip()
        if not KEY_RX.match(key):
            raise EditError(
                "The trait's key may only have letters, numbers and _, e.g. state_trait_berlin_lakes."
            )
        name = (op.get("name") or "").strip()
        defs = self._defs()
        if op.get("new") and key in defs:
            raise EditError(
                f"There's already a trait called {key} (in {os.path.basename(defs[key]['path'])}). Pick another key, or change that one."
            )
        if not op.get("new") and key not in defs:
            raise EditError(f"There's no trait called {key} to change.")
        if op.get("new") and not name:
            raise EditError("Give the new trait a name.")
        if self._cached_lists is None:
            self._cached_lists = (modifier_types(self.p)["types"], set(technologies(self.p)))
        d = self._clean_def(op, *self._cached_lists)
        if op.get("new"):
            path = self.mod_file(self.naming.file("trait_defs"))
            t = self.text(path)
            if not t.strip():
                t = self.naming.note("trait_defs")
            t = t.rstrip("\n") + ("\n\n" if t.strip() else "") + self._trait_block(key, d)
            self.put(path, t)
            self.note(f"New trait {key} in {self.naming.file('trait_defs').replace(os.sep, '/')}.")
        else:
            path = defs[key]["path"]
            t = self.text(path)
            # the last block with this key is the one the game uses
            blocks = [c for c in te.children(t) if c["key"] == key]
            b = blocks[-1]
            inner = t[b["open"] + 1 : b["close"]]
            # keep anything the form doesn't know about (other keys and their blocks), as written
            other = [
                t[c["start"] : c["close"] + 1]
                for c in te.children(t, b["open"] + 1, b["close"])
                if c["key"] not in KNOWN
            ]
            for k, v in pdx.parse(inner).items():
                if k not in KNOWN and not isinstance(v, pdx.Block):
                    other.append(f"{k} = {v}")
            ind = (
                te.indent_at(t, te.children(t, b["open"] + 1, b["close"])[0]["start"])
                if te.children(t, b["open"] + 1, b["close"])
                else "\t"
            )
            new_block = self._trait_block(key, d, ind or "\t", "\n".join(other)).rstrip("\n")
            self.put(path, t[: b["start"]] + new_block + t[b["close"] + 1 :])
            self.created_note(self.mod_twin(path), f"changed {key}")
            self.note(
                f"Changed {key} in {os.path.basename(path)}"
                + (" (comments inside its block are not kept)." if "#" in inner else ".")
            )
        if name:
            self._trait_name_set(key, name)
        for st in op.get("states") or []:
            st = st.upper()
            if st not in self.region_path:
                raise EditError(f"There's no state called {st}.")
            have = self.region_values(st)["traits"]
            if key not in have:
                self.region_set_list(st, "traits", have + [key])
                self.note(f"Added to {self.p.state_name(st)}.")

    def norm(self, path):
        return norm(path)

    def _trait_name_set(self, key, name):
        names = self._trait_names()
        if names.get(key) == name:
            return
        safe = name.replace('"', "'")
        where = getattr(self, "_tname_where", {}).get(key)
        if where and self.p.source(where) == "mod":
            t = self.text(where)
            t2 = re.sub(
                r"^(\s*" + re.escape(key) + r':\d*\s*)".*"',
                lambda m: f'{m.group(1)}"{safe}"',
                t,
                count=1,
                flags=re.M,
            )
            self.put(where, t2)
            self.note(f'Name "{safe}" written in {os.path.relpath(where, self.p.mod)}.')
            return
        rel = self.naming.file("trait_names")
        mp = self.mod_file(rel)
        comment = f"# was: {names[key].replace(chr(34), '')}" if key in names else ""
        t = naming.write_loc_file(
            self.text(mp),
            naming.lang_of_loc_path(rel),
            [(key, safe, comment)],
            note=self.naming.note("trait_names"),
        )
        self.put(mp, t)

    def _op_delete_trait(self, op):
        key = (op.get("key") or "").strip()
        defs = self._defs()
        if key not in defs:
            raise EditError(f"There's no trait called {key}.")
        # every definition of it goes (a later file may override an earlier one)
        for path in self._trait_files():
            t = self._raw(path)
            blocks = [c for c in te.children(t) if c["key"] == key]
            if not blocks:
                continue
            t = self.text(path)
            for b in reversed([c for c in te.children(t) if c["key"] == key]):
                s, e = te.whole_lines(t, b)
                # also eat one blank line after it, so no double gaps are left
                if t[e : e + 1] == "\n" and (s == 0 or t[s - 2 : s] == "\n\n"):
                    e += 1
                t = t[:s] + t[e:]
            if not re.sub(r"#[^\n]*", "", t).strip() and self.orig[self.norm(self.mod_twin(path))][1] == "":
                t = ""  # a file this batch made, now empty: don't write it
            self.put(path, t)
            self.created_note(self.mod_twin(path), f"removed {key}")
            self.note(f"Definition removed from {os.path.basename(path)}.")
        off = []
        for path in dict.fromkeys(self.region_path.values()):
            if key not in self._raw(path):
                continue
            for st, sp in self.region_path.items():
                if sp != path:
                    continue
                have = self.region_values(st)["traits"]
                if key in have:
                    self.region_set_list(st, "traits", [x for x in have if x != key])
                    off.append(self.p.state_name(st))
        if off:
            self.note(
                f"Taken off {len(off)} state(s): {', '.join(off[:10])}"
                + (f" and {len(off) - 10} more" if len(off) > 10 else "")
                + "."
            )
        mp = os.path.join(self.p.mod, self.naming.file("trait_names"))
        if os.path.isfile(mp) or self.norm(mp) in self.files:
            t = self.text(mp)
            t2 = re.sub(r"^ " + re.escape(key) + r":.*\n", "", t, flags=re.M)
            if t2 != t:
                if not re.search(r"^ \w+:", t2, re.M) and self.orig[self.norm(mp)][1] == "":
                    t2 = ""
                self.put(mp, t2)
        refs = self._trait_script_refs(key)
        if refs:
            self.note(
                f"Scripts still name {key} (check by hand): "
                + ", ".join(refs[:6])
                + (f" and {len(refs) - 6} more" if len(refs) > 6 else "")
                + "."
            )

    def _trait_script_refs(self, key):
        out = []
        for folder in ("common", "events"):
            for base in [self.p.game] + ([self.p.mod] if self.p.mod else []):
                root = os.path.join(base, folder)
                for d, _, fs in os.walk(root):
                    if os.path.normcase(os.path.join(base, FOLDER)) == os.path.normcase(d):
                        continue
                    for f in fs:
                        if not f.endswith(".txt"):
                            continue
                        path = os.path.join(d, f)
                        try:
                            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                                t = fh.read()
                        except OSError:
                            continue
                        if key in t and "state_regions" not in path:
                            line = t[: t.index(key)].count("\n") + 1
                            out.append(f"{os.path.relpath(path, base).replace(os.sep, '/')}:{line}")
        return out


# ---------- what each edit is called, and its test card steps ----------


def describe_delete_trait(p, op):
    return f"Delete the trait {op.get('key')}"


def card_delete_trait(c, op):
    c.add(f"The trait {op.get('key')} should be gone from every state.")


def describe_trait(p, op):
    return f"{'Make the new' if op.get('new') else 'Change the'} trait {op.get('key')}" + (
        f" ({op['name']})" if op.get("name") else ""
    )


def card_trait(c, op):
    c.add(
        f"Hover the trait {op.get('name') or op.get('key')} on a state that has it: its name, icon and effects should be the new ones."
    )


def describe_traits(p, op):
    bits = [
        f"add {', '.join(op.get('add') or [])}" if op.get("add") else "",
        f"take off {', '.join(op.get('remove') or [])}" if op.get("remove") else "",
    ]
    return f"Traits of {p.state_name(op['state'].upper())}: " + "; ".join(b for b in bits if b)


def card_traits(c, op):
    key = op["state"].upper()
    bits = []
    if op.get("add"):
        bits.append("should have " + ", ".join(op["add"]))
    if op.get("remove"):
        bits.append("should no longer have " + ", ".join(op["remove"]))
    c.add(
        f"Click {c.where(key)} and look at its traits (the icons in the state panel): it {' and '.join(bits)}."
    )


EDITS = [
    Edit(
        "delete_trait",
        apply=TraitOps._op_delete_trait,
        describe=describe_delete_trait,
        card=card_delete_trait,
    ),
    Edit("trait", apply=TraitOps._op_trait, describe=describe_trait, card=card_trait),
    Edit("traits", apply=TraitOps._op_traits, describe=describe_traits, card=card_traits),
]


def _traits_route(r):
    out = r.ws.traits_info()
    if r.q.get("lists"):
        mt = modifier_types(r.p)
        out.update(
            modifier_types=mt["types"],
            modifiers_file=mt["file"],
            modifiers_date=mt["date"],
            technologies=technologies(r.p),
            icons=icons(r.p),
        )
    return out


def _trait_icon_route(r):
    png = icon_png(r.p, r.q.get("path", ""))
    if png is None:
        return 404, {"error": "no such icon"}
    return 200, png, "image/png"


ROUTES = [
    Route("/api/edit/traits", _traits_route, workspace=True),
    Route("/api/trait_icon", _trait_icon_route),
]
