"""The in-game test card for the last save (owner's picks 2026-12-05: the last save only; shown in the editor
with a Copy button and saved as a file in the Map editor's "Test cards" folder, never inside the mod; start
as the owner country and stay paused, with a short fleet step for ship routes).

test_card(ws) -> {"text", "file", "saved"}: numbered steps in plain words, written from the edits stored in
the newest backup's changes.json (each has its op). For every map picture the card names the country whose
land the picture actually stands on (owner's rule, 2026-12-05: a locator and its picture can sit on
different countries' land).
"""

import datetime
import json
import os
import re

from . import edits, registry, settings
from .card_words import KIND_WORD, building_name  # noqa: F401 - building_name used to be b()
from .pdx import cid


def _mod_name(folder):
    try:
        with open(os.path.join(folder, ".metadata", "metadata.json"), encoding="utf-8-sig") as f:
            return json.load(f).get("name") or os.path.basename(folder)
    except (OSError, ValueError):
        return os.path.basename(folder)


def _first_word(name):
    m = re.match(r"[a-z0-9]+", name.lower())
    return m.group(0) if m else ""


def _others(mod):
    """Launcher names of the other mods in the game's mod folder that are likely copies of this one (their
    folder name starts with the same word, e.g. "CWP-Main" and "CWP Map Sandbox"), so the card can say which
    to switch off: two copies of one map can't be on at once."""
    base = os.path.dirname(mod)
    me = os.path.basename(mod).lower()
    word = _first_word(me)
    out = []
    if word:
        for d in sorted(os.listdir(base)):
            if d.lower() != me and _first_word(d) == word and os.path.isdir(os.path.join(base, d)):
                out.append(_mod_name(os.path.join(base, d)))
    return out


class Card:
    def __init__(self, ws):
        self.ws, self.p = ws, ws.p
        self.checks = []  # one step each
        self.states = []  # states the card is about, in order
        self.fleet = False  # a step needs a fleet order
        self.run = False  # a step needs the game to run a few days
        self._pics = None

    # ---------- helpers ----------

    def owner(self, key):
        o = self.p.state_owners.get(key) or {}
        return max(o, key=lambda t: o[t]["provinces"]) if o else None

    def cname(self, tag):
        return f"{self.p.country_name(tag)} ({tag})" if tag else "no one"

    def sname(self, key):
        return self.p.state_name(key)

    def where(self, key):
        """'Illinois (owned by United States (USA); its town is Chicago)' the first time, then just 'Illinois'."""
        if key in self.states:
            return self.sname(key)
        self.states.append(key)
        bits = []
        owners = self.p.state_owners.get(key) or {}
        if len(owners) > 1:
            bits.append(
                "split between "
                + ", ".join(self.cname(t) for t in sorted(owners, key=lambda t: -owners[t]["provinces"]))
            )
        elif owners:
            bits.append("owned by " + self.cname(next(iter(owners))))
        town = self.p.hub_names(key).get("city")
        if town:
            bits.append(f"its town is {town}")
        return f"{self.sname(key)} ({'; '.join(bits)})" if bits else self.sname(key)

    def pictures(self, key, kinds=None):
        """Where this state's map pictures stand: [(kind, country tag of the land under it, province)]."""
        if self._pics is None:
            try:
                self._pics = self.ws.pictures_info()
            except Exception:
                self._pics = []
        pm = self.ws.pm()
        H, W = pm.shape
        out = []
        for pic in self._pics:
            if pic["state"] != key or (kinds and pic["kind"] not in kinds):
                continue
            x, y = int(pic["x"]), H - 1 - int(pic["z"])
            if not (0 <= x < W and 0 <= y < H):
                continue
            prov = cid(pm[y, x])
            out.append((pic["kind"], self.p.province_owner.get(prov), prov, pic["locator"]))
        return out

    def picture_lines(self, key, kinds=None):
        lines = []
        for kind, tag, prov, loc in self.pictures(key, kinds):
            word = KIND_WORD.get(kind, kind)
            name = self.p.hub_names(key).get(kind)
            land = f"{self.cname(tag)}'s land" if tag else "land no country owns (or water)"
            extra = (
                ""
                if prov == loc
                else f" Note: the picture is on province {prov}, not on its locator province {loc}."
            )
            lines.append(
                f"Find the {word} picture of {self.sname(key)}{f' ({name})' if name else ''}. It stands on "
                f"{land}. Hover it: the tooltip should say {name or self.sname(key)}.{extra}"
            )
        return lines

    def add(self, text):
        if text not in self.checks:  # the same picture step can come from two edits
            self.checks.append(text)

    # ---------- one edit ----------

    def edit(self, op, notes=None):
        k = op.get("op")
        self.notes = notes or []
        e = registry.get(k)
        if e and e.card:
            e.card(self, op)
        else:
            self.add(f"Check this change: {edits.describe(self.p, op)}.")

    def prov_state(self, provs):
        return sorted({self.p.province_state.get(x) for x in provs if self.p.province_state.get(x)})

    def add_pics(self, key):
        for line in self.picture_lines(key):
            self.add(line)

    def fleet_check(self, seas, what):
        self.fleet = True
        names = ", ".join(seas[:6]) + (" …" if len(seas) > 6 else "")
        self.add(
            f"Open the Military screen, pick a fleet, and add {names} to its mission. It should be accepted, with no "
            f"'No naval route exists' message ({what})."
        )

    def sea_names(self, provs):
        out = []
        for x in provs:
            key = self.p.province_state.get(x)
            n = self.sname(key) if key else x
            if n not in out:
                out.append(n)
        return out

    def splnet_step(self):
        if not getattr(self, "_splnet_said", False):
            self._splnet_said = True
            self.add(
                "Roads and railways live in gfx/map/spline_network/spline_network.splnet. If the game crashes while "
                "loading the map, or roads and railways are missing everywhere, close it and tell Claude: Claude will "
                "check error.log for spline lines."
            )


def test_card(ws):
    p = ws.p
    last = edits.saves(p.mod)[:1]
    if not last:
        raise edits.EditError("There's no save to test yet. Save some edits first.")
    m = last[0]
    ws.ensure_replayed()
    c = Card(ws)
    for e in m.get("edits", []):
        if isinstance(e, dict) and e.get("op"):
            c.edit(e["op"], e.get("notes"))
        elif isinstance(e, dict):
            c.add(f"Check this change: {e.get('what')}.")
    # play as the country that owns the most of the states the card is about
    count = {}
    for key in c.states:
        o = c.owner(key)
        if o:
            count[o] = count.get(o, 0) + 1
    play = max(count, key=count.get) if count else None
    name = _mod_name(p.mod)
    others = _others(p.mod)
    steps = [
        "If Victoria 3 is open, close it fully (the game reads the mod's files only when it starts).",
        f'Open the Paradox launcher. In the playset, turn on "{name}"'
        + (" and turn off " + ", ".join(f'"{o}"' for o in others) if others else "")
        + ".",
        'Click Game Settings, tick "Open game in Debug Mode", then click Launch.',
        "Start a new game on the first start date and pick "
        + (f"{c.cname(play)}" if play else "a country with a navy" + (" near those seas" if c.fleet else ""))
        + ". Stay paused (Space pauses).",
    ]
    if c.run:
        steps.append("Unpause at speed 1 for a few days, then pause again.")
    steps += c.checks
    steps.append(
        "Take a screenshot of each check: Windows key + Print Screen (they go to Pictures\\Screenshots)."
    )
    steps.append('Close the game, then tell Claude "I\'ve finished testing".')
    head = [
        f"# Test card: {name}, save {m['saved']}",
        "",
        "Covers: " + "; ".join(e.get("what", "?") for e in m.get("edits", []) if isinstance(e, dict)) + ".",
        "",
    ]
    text = "\n".join(head + [f"{i}. {s}" for i, s in enumerate(steps, 1)]) + "\n"
    os.makedirs(settings.CARDS, exist_ok=True)
    fname = f"{m['saved']} {name}.md".replace(":", "")
    path = os.path.join(settings.CARDS, fname)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return {
        "text": text,
        "file": path,
        "saved": m["saved"],
        "written": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
