"""Each mod's naming rules for the files, script keys and notes the map editor makes.

Three layers, later ones winning, setting by setting:
1. DEFAULTS below (plain names that suit any mod).
2. The mod's own file, map_editor_settings.json at the top of the mod folder, which a team can share.
   The game ignores it (it only loads its own folders).
3. The user's own settings on this computer (settings.json next to map.py, under "mod_naming", by mod folder).

Placeholders: {prefix} everywhere; in notes also {file} (a game file's path), {date}, {changes}
(what the editor changed), {mod} (the mod's name).
"""

import json
import os
import re

from . import settings

MOD_FILE = "map_editor_settings.json"

DEFAULTS = {
    "prefix": "",
    "files": {
        "state_names": "localization/english/{prefix}map_editor_states_l_english.yml",
        "hub_names": "localization/english/replace/{prefix}map_editor_hub_names_l_english.yml",
        "hub_script": "common/scripted_effects/{prefix}map_editor_hub_names.txt",
        "hub_on_actions": "common/on_actions/{prefix}map_editor_hub_names_on_actions.txt",
        "trait_defs": "common/state_traits/{prefix}map_editor_state_traits.txt",
        "trait_names": "localization/english/replace/{prefix}map_editor_state_traits_l_english.yml",
        "water_regions": "common/strategic_regions/{prefix}map_editor_water_regions.txt",
        "strait_defs": "common/strait_definitions/{prefix}map_editor_straits.txt",
        "strait_names": "localization/english/{prefix}map_editor_straits_l_english.yml",
        "canal_buildings": "common/buildings/{prefix}map_editor_canals.txt",
        "canal_locators": "gfx/map/map_object_data/{prefix}map_editor_canal_locators.txt",
        "graphics_defines": "common/defines/{prefix}map_editor_graphics.txt",
    },
    "keys": {
        "hub_effect": "{prefix}map_editor_assign_hub_names",
    },
    "notes": {
        "game_copy": "# Same-name copy of the game's {file}, made by the map editor ({date}).\n# Only change: {changes}.",
        "state_names": "# State names added with the map editor",
        "hub_names": (
            "# City, port, farm, mine and wood names set with the map editor.\n"
            '# A replace file, so it also overrides names the game already has ("# was:" gives the game\'s name).\n'
            "# Names with a culture at the end are used when a country of that primary culture owns the state."
        ),
        "hub_script": (
            "# City, port, farm, mine and wood names that depend on the owner's primary culture, set with the map editor.\n"
            "# Rebuilt by the map editor from {hub_names_file}: change names there or in the editor.\n"
            "# State scope. Called from {hub_on_actions_file}, after the game's own dynamic naming\n"
            "# (00_dynamic_state_names_*.txt), which keeps the states and cultures it already handles."
        ),
        "hub_on_actions": (
            "# Hub names set with the map editor ({hub_script_file}).\n"
            "# Chained after the code on_actions that run the game's dynamic naming, so no shared file changes."
        ),
        "trait_defs": "# State traits made with the map editor.",
        "water_regions": "# Water strategic regions for sea states made with the map editor (lakes turned into sea).",
        "strait_defs": "# Straits and canals made with the map editor. Each has a row in map_data/adjacencies.csv.",
        "strait_names": "# Names of straits, canals and canal buildings made with the map editor",
        "canal_buildings": "# Canal buildings made with the map editor. Building one opens its strait (strait = ...).",
        "canal_locators": "# Where canal models stand on the map, set with the map editor's canal route planner.",
        "graphics_defines": "# City scale, grid tightness and road-avoidance overrides set with the map editor.",
        "trait_names": (
            "# Names of state traits made or renamed with the map editor.\n"
            '# A replace file, so it also overrides names the game already has ("# was:" gives the old name).'
        ),
    },
}

# what each setting is, for the settings window
LABELS = {
    "prefix": (
        "Prefix",
        "Put in front of new file names and script keys where {prefix} appears, e.g. mymod_. Can be empty.",
    ),
    "files.state_names": (
        "State names file",
        "Names of states the editor makes. Must be a .yml under localization/ ending in _l_english.yml.",
    ),
    "files.hub_names": (
        "Hub names file",
        "City, port, farm, mine and wood names. Keep it in a 'replace' folder so it can override the game's names.",
    ),
    "files.hub_script": (
        "Hub names script",
        "The script that switches hub names by the owner's culture. Under common/scripted_effects/.",
    ),
    "files.hub_on_actions": (
        "Hub names trigger",
        "Runs that script when a state changes owner. Under common/on_actions/.",
    ),
    "files.trait_defs": (
        "State traits file",
        "New state traits the editor makes. Under common/state_traits/, ending in .txt.",
    ),
    "files.trait_names": (
        "State trait names file",
        "Names of new or renamed traits. A .yml under localization/ ending in _l_english.yml; keep it in a 'replace' folder so renames win.",
    ),
    "files.water_regions": (
        "Water regions file",
        "Strategic regions for new sea states (lakes turned into sea). Under common/strategic_regions/, ending in .txt.",
    ),
    "files.strait_defs": (
        "Straits file",
        "Straits and canals the editor makes. Under common/strait_definitions/, ending in .txt.",
    ),
    "files.strait_names": (
        "Strait and canal names file",
        "Names of new straits, canals and canal buildings. A .yml under localization/ ending in _l_english.yml.",
    ),
    "files.canal_buildings": (
        "Canal buildings file",
        "New canal buildings. Under common/buildings/, ending in .txt.",
    ),
    "files.canal_locators": (
        "Canal model places file",
        "Where canal models stand. Under gfx/map/map_object_data/, ending in .txt.",
    ),
    "files.graphics_defines": (
        "City scale defines file",
        "City building scale, grid tightness and road avoidance overrides. Under common/defines/, ending in .txt.",
    ),
    "keys.hub_effect": (
        "Hub names script key",
        "The name of the scripted effect. Letters, numbers and _ only.",
    ),
    "notes.game_copy": (
        "Note on copies of game files",
        "Written at the top of a game file the editor copies into the mod. {file}, {date} and {changes} are filled in.",
    ),
    "notes.state_names": ("Note in the state names file", "Written under l_english: when the file is made."),
    "notes.hub_names": ("Note in the hub names file", "Written under l_english: when the file is made."),
    "notes.hub_script": (
        "Note at the top of the hub script",
        "{hub_names_file} and {hub_on_actions_file} are filled in.",
    ),
    "notes.hub_on_actions": ("Note at the top of the hub trigger", "{hub_script_file} is filled in."),
    "notes.trait_defs": ("Note at the top of the state traits file", "Written when the file is made."),
    "notes.water_regions": ("Note at the top of the water regions file", "Written when the file is made."),
    "notes.trait_names": (
        "Note in the state trait names file",
        "Written under l_english: when the file is made.",
    ),
    "notes.strait_defs": ("Note at the top of the straits file", "Written when the file is made."),
    "notes.strait_names": (
        "Note in the strait and canal names file",
        "Written under l_english: when the file is made.",
    ),
    "notes.canal_buildings": (
        "Note at the top of the canal buildings file",
        "Written when the file is made.",
    ),
    "notes.canal_locators": (
        "Note at the top of the canal model places file",
        "Written when the file is made.",
    ),
    "notes.graphics_defines": (
        "Note at the top of the city scale defines file",
        "Written when the file is made.",
    ),
}


def flatten(d, pre=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(flatten(v, f"{pre}{k}."))
        else:
            out[pre + k] = v
    return out


def _nest(flat):
    out = {}
    for k, v in flat.items():
        parts = k.split(".")
        d = out
        for p in parts[:-1]:
            d = d.setdefault(p, {})
        d[parts[-1]] = v
    return out


def _read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def mod_values(mod):
    """Flat settings from the mod's own file (only known settings)."""
    d = _read_json(os.path.join(mod, MOD_FILE))
    return {k: v for k, v in flatten(d).items() if k in LABELS and isinstance(v, str)}


def local_values(mod):
    s = _read_json(settings.FILE).get("mod_naming", {})
    d = s.get(os.path.normcase(os.path.abspath(mod)), {})
    return {k: v for k, v in flatten(d).items() if k in LABELS and isinstance(v, str)}


def load(mod):
    """(effective nested settings, {setting: "default" | "mod" | "you"}).
    Untrusted entries in map_editor_settings.json (or local settings) that fail check() fall back
    safely to DEFAULTS so a mod config can never escape the mod folder."""
    defaults = flatten(DEFAULTS)
    flat = dict(defaults)
    src = {k: "default" for k in flat}
    for layer, name in ((mod_values(mod), "mod"), (local_values(mod), "you")):
        cand = dict(flat)
        for k, v in layer.items():
            cand[k] = v
        bad = check(cand)
        for k, v in layer.items():
            if k in bad:
                continue
            flat[k] = v
            src[k] = name
    # Final defense-in-depth pass across combined flat values
    for bad_k in check(flat):
        flat[bad_k] = defaults[bad_k]
        src[bad_k] = "default"
    return _nest(flat), src


LOC_LANGUAGES = (
    "english",
    "braz_por",
    "french",
    "german",
    "japanese",
    "korean",
    "polish",
    "russian",
    "simp_chinese",
    "spanish",
    "turkish",
)
_LOC_SUFFIX_RE = re.compile(r"_l_(" + "|".join(LOC_LANGUAGES) + r")\.yml$", re.I)


def lang_of_loc_path(path):
    """Extract the Victoria 3 localization language from a .yml path (defaults to 'english')."""
    m = _LOC_SUFFIX_RE.search((path or "").replace("\\", "/"))
    return m.group(1).lower() if m else "english"


def write_loc_file(existing_text, lang, entries, note="", blank_after_header=False):
    """Centralized multi-language Victoria 3 localization YAML updater.

    Ensures a matching `l_<lang>:` header (never hardcoding `l_english:`), preserves existing lines
    and comments, and inserts/updates each `(key, value, comment)` entry cleanly.
    `entries` is a dict `{key: value}` or iterable of `(key, value)` or `(key, value, comment)`.
    """
    lang = (lang or "english").lower()
    t = existing_text or ""
    if not t.strip():
        sep = "\n\n" if blank_after_header else "\n"
        t = f"l_{lang}:{sep}" + (note or "")
    items = entries.items() if isinstance(entries, dict) else entries
    for item in items:
        if len(item) == 2:
            key, value = item
            comment = ""
        else:
            key, value, comment = item
        safe = (value or "").replace('"', "'").strip()
        pat = re.compile(r"^([ \t]*" + re.escape(key) + r':\d*\s*)"([^"\n]*)"[^\n]*\n?', re.M)
        m = pat.search(t)
        if m:
            old = t[m.start() : m.end()]
            if comment:
                tail = f"  {comment}"
            else:
                keep = re.search(r'"\s*(#.*)$', old.rstrip("\n"))
                tail = "  " + keep.group(1).replace('"', "") if keep else ""
            t = t[: m.start()] + f' {key}: "{safe}"{tail}\n' + t[m.end() :]
        else:
            tail = f"  {comment}" if comment else ""
            t = t.rstrip("\n") + f'\n {key}: "{safe}"{tail}\n'
    return t


def check(values):
    """Problems with a flat set of values, as {setting: text}."""
    bad = {}
    pre = values.get("prefix", "")
    if pre and not re.fullmatch(r"[A-Za-z0-9_]+", pre):
        bad["prefix"] = "Use letters, numbers and _ only."
    loc_fields = ("files.state_names", "files.hub_names", "files.trait_names", "files.strait_names")
    for k in loc_fields:
        v = render(values.get(k, ""), prefix=pre).replace("\\", "/")
        if (
            not v.startswith("localization/")
            or not _LOC_SUFFIX_RE.search(v)
            or ".." in v
            or v.startswith("/")
            or ":" in v
        ):
            bad[k] = "Must start with localization/ and end with _l_<language>.yml (e.g. _l_english.yml)."
    want = {
        "files.hub_script": ("common/scripted_effects/", ".txt"),
        "files.hub_on_actions": ("common/on_actions/", ".txt"),
        "files.trait_defs": ("common/state_traits/", ".txt"),
        "files.water_regions": ("common/strategic_regions/", ".txt"),
        "files.strait_defs": ("common/strait_definitions/", ".txt"),
        "files.canal_buildings": ("common/buildings/", ".txt"),
        "files.canal_locators": ("gfx/map/map_object_data/", ".txt"),
        "files.graphics_defines": ("common/defines/", ".txt"),
    }
    for k, (start, end) in want.items():
        v = render(values.get(k, ""), prefix=pre).replace("\\", "/")
        if not v.startswith(start) or not v.endswith(end) or ".." in v or v.startswith("/") or ":" in v:
            bad[k] = f"Must start with {start} and end with {end}."
    if "replace/" not in render(values.get("files.hub_names", ""), prefix=pre).replace("\\", "/"):
        bad.setdefault(
            "files.hub_names", "Needs a 'replace' folder in its path, or it can't override the game's names."
        )
    key = render(values.get("keys.hub_effect", ""), prefix=pre)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        bad["keys.hub_effect"] = "Letters, numbers and _ only, not starting with a number."
    for k in [k for k in LABELS if k.startswith("notes.")]:
        lines = [ln for ln in values.get(k, "").split("\n") if ln.strip()]
        if any(not ln.lstrip().startswith("#") for ln in lines):
            bad[k] = "Every line must start with # (it's a comment in the file)."
    return bad


def render(text, **kw):
    for k, v in kw.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def _clean(flat):
    """Only settings that differ from the defaults are kept in a saved file."""
    d = flatten(DEFAULTS)
    return _nest({k: v for k, v in flat.items() if k in LABELS and v != d.get(k)})


def save_mod(mod, flat):
    data = _clean(flat)
    data = dict(
        {
            "_about": "Naming rules for the Victoria 3 map editor: the files, script keys and notes it makes in this mod. "
            "The game doesn't load this file. Settings left out use the editor's defaults."
        },
        **data,
    )
    target = os.path.join(mod, MOD_FILE)
    tmp = f"{target}.{os.getpid()}.vic3map.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def save_local(mod, flat):
    """Keep exactly these settings as the user's own for this mod (empty: forget them)."""
    key = os.path.normcase(os.path.abspath(mod))
    data = _nest({k: v for k, v in flat.items() if k in LABELS})

    def _apply(s):
        allm = s.setdefault("mod_naming", {})
        if data:
            allm[key] = data
        else:
            allm.pop(key, None)

    settings.update(_apply)


class Naming:
    """The effective settings for one mod, with the placeholders filled in."""

    def __init__(self, mod):
        self.mod = mod
        self.values, self.sources = load(mod)
        self.prefix = self.values["prefix"]

    def file(self, name):
        """A file's path relative to the mod, with the system's separators."""
        return os.path.normpath(render(self.values["files"][name], prefix=self.prefix).replace("\\", "/"))

    def key(self, name):
        return render(self.values["keys"][name], prefix=self.prefix)

    def note(self, name, **kw):
        files = {f"{k}_file": self.file(k).replace(os.sep, "/") for k in self.values["files"]}
        text = render(
            self.values["notes"][name], prefix=self.prefix, mod=os.path.basename(self.mod), **files, **kw
        )
        return text.rstrip("\n") + "\n" if text.strip() else ""
