"""Where the editor keeps its own files, and the settings it remembers on this computer.

Read-only bundled assets (`WEB`, `MANUAL`, `CANAL_SCRIPT`) live under `HERE` (the repo root,
portable bundle root, or installed wheel package directory).

Writable user state (`settings.json`, `backups/`, `Test cards/`, `Renders/`, `Unsaved edits/`,
`cache/`, `logs/`) lives in `DATA_DIR`:
- For source checkouts and portable ZIPs: right next to `map.py` (`HERE`), keeping portable
  installs 100% self-contained.
- For wheel/`pip install` inside `site-packages`/`dist-packages` or read-only install folders:
  automatically uses a per-user app data folder (or `VIC3MAP_DATA_DIR`), never writing into
  `site-packages/`.

Other modules read these names at call time (`settings.BACKUPS`, not a copy), so tests can point
them at temporary folders.
"""

import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _is_writable_dir(path):
    try:
        if not os.path.isdir(path):
            return False
        probe = os.path.join(path, f".vic3map_write_probe_{os.getpid()}_{threading.get_ident()}")
        with open(probe, "w", encoding="utf-8"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def _user_data_root():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "Victoria 3 Map Editor")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Victoria 3 Map Editor")
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(xdg, "vic3map")


def resolve_data_dir(here=None):
    """Writable directory for settings.json, backups, logs, caches, and unsaved drafts."""
    override = os.environ.get("VIC3MAP_DATA_DIR")
    if override:
        return os.path.abspath(override)
    base = os.path.abspath(here or HERE)
    parts = {p.lower() for p in os.path.normpath(base).split(os.sep)}
    if "site-packages" in parts or "dist-packages" in parts or not _is_writable_dir(base):
        return _user_data_root()
    return base


DATA_DIR = resolve_data_dir(HERE)

# Bundled read-only runtime assets
WEB = os.path.join(HERE, "web")
MANUAL = os.path.join(HERE, "manual")
CANAL_SCRIPT = os.path.join(HERE, "engine", "blender", "make_path_canal.py")

# Writable user/session data (never inside a mod, never inside site-packages)
FILE = os.path.join(DATA_DIR, "settings.json")
BACKUPS = os.path.join(DATA_DIR, "backups")
CARDS = os.path.join(DATA_DIR, "Test cards")
RENDERS = os.path.join(DATA_DIR, "Renders")
UNSAVED = os.path.join(DATA_DIR, "Unsaved edits")
CACHE = os.path.join(DATA_DIR, "cache")
LOGS = os.path.join(DATA_DIR, "logs")

_LOCK = threading.Lock()


def load():
    """All settings ({} when the file is missing or broken)."""
    with _LOCK:
        try:
            with open(FILE, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}


def save(values):
    """Write settings.json atomically under a thread lock."""
    with _LOCK:
        parent = os.path.dirname(os.path.abspath(FILE))
        os.makedirs(parent, exist_ok=True)
        tmp = f"{FILE}.{os.getpid()}.{threading.get_ident()}.vic3map.tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(values, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, FILE)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def get(key, default=None):
    return load().get(key, default)


def update(fn):
    """Atomically read, mutate via fn(dict), and save settings.json under _LOCK."""
    with _LOCK:
        try:
            with open(FILE, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            s = {}
        fn(s)
        parent = os.path.dirname(os.path.abspath(FILE))
        os.makedirs(parent, exist_ok=True)
        tmp = f"{FILE}.{os.getpid()}.{threading.get_ident()}.vic3map.tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(s, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, FILE)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return s


def put(key, value):
    """Change one setting, keeping the others (atomic under lock)."""
    update(lambda s: s.__setitem__(key, value))
