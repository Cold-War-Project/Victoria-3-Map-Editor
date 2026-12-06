"""Where the editor keeps its own files, and the settings it remembers on this computer.

Everything here lives next to map.py (the editor's folder), never inside a mod:
- settings.json: the last mod opened, help tips, naming settings per mod, Blender path, travel timings.
- backups/, Test cards/, Renders/, Unsaved edits/, cache/: see PLAN.md.

Other modules read these names at call time (settings.BACKUPS, not a copy), so tests can point them at
temporary folders.
"""

import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(HERE, "settings.json")
WEB = os.path.join(HERE, "web")
BACKUPS = os.path.join(HERE, "backups")
CARDS = os.path.join(HERE, "Test cards")
RENDERS = os.path.join(HERE, "Renders")
UNSAVED = os.path.join(HERE, "Unsaved edits")
CACHE = os.path.join(HERE, "cache")
BLENDER_SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "Blender", "scripts"))


def load():
    """All settings ({} when the file is missing or broken)."""
    try:
        with open(FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(values):
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(values, f, indent=2)


def get(key, default=None):
    return load().get(key, default)


def put(key, value):
    """Change one setting, keeping the others."""
    s = load()
    s[key] = value
    save(s)
