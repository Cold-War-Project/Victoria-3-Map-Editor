"""Where things are on this computer: the game, the user data folder (mods, docs, generated),
Steam libraries, and the folders the editor must never edit.

Nothing personal is built in. The game is found through Steam (its list of game libraries); the user
data folder follows Victoria 3's platform location (Windows Documents, macOS Documents, Linux XDG /
Steam Proton / Flatpak Steam). Anything in settings.json wins over what is found:
- "game": the game's own `game` folder, e.g. C:\\Steam\\steamapps\\common\\Victoria 3\\game
- "mod_folder": the folder the game loads mods from
- "protected": folders the editor refuses to edit, each {"name": "<a mod's folder name>"} or
  {"folder": "<a path; everything inside it>"}, with an optional "why" shown in the Edit panel.
"""

import os
import re
import sys

from . import settings

GAME_FOLDER = os.path.join("steamapps", "common", "Victoria 3", "game")
VIC3_APP_ID = "529340"


def steam_roots():
    """Folders where Steam itself may be installed, the most likely first."""
    if os.environ.get("VIC3MAP_NO_STEAM") == "1":
        return []
    out = []
    if sys.platform == "win32":
        import winreg

        for root, key, value in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(root, key) as k:
                    out.append(os.path.normpath(winreg.QueryValueEx(k, value)[0]))
            except OSError:
                pass
        out += [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]
    elif sys.platform == "darwin":
        out.append(os.path.expanduser("~/Library/Application Support/Steam"))
    else:
        out += [
            os.path.expanduser("~/.steam/steam"),
            os.path.expanduser("~/.local/share/Steam"),
            os.path.expanduser("~/.var/app/com.valvesoftware.Steam/.local/share/Steam"),
            os.path.expanduser("~/.var/app/com.valvesoftware.Steam/.steam/steam"),
        ]
    seen, unique = set(), []
    for p in out:
        if os.path.normcase(p) not in seen:
            seen.add(os.path.normcase(p))
            unique.append(p)
    return unique


def library_folders(steam_root):
    """Steam's game libraries: the Steam folder itself, then each "path" in steamapps/libraryfolders.vdf."""
    out = [steam_root]
    try:
        with open(os.path.join(steam_root, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return out
    for m in re.finditer(r'"path"\s+"((?:[^"\\]|\\.)*)"', text):
        out.append(m.group(1).replace("\\\\", "\\"))
    return out


def workshop_roots():
    """All Steam Workshop roots discovered from Steam libraries (for built-in read-only protection)."""
    out = []
    seen = set()
    for root in steam_roots():
        for lib in library_folders(root):
            ws = os.path.join(lib, "steamapps", "workshop")
            k = os.path.normcase(os.path.abspath(ws))
            if k not in seen:
                seen.add(k)
                out.append(ws)
    return out


def find_game():
    """The game's `game` folder: the "game" setting, else the first Steam library that has the game, else None."""
    chosen = settings.get("game")
    if chosen:
        return chosen
    for root in steam_roots():
        for lib in library_folders(root):
            p = os.path.join(lib, GAME_FOLDER)
            if os.path.isdir(p):
                return p
    return None


def documents():
    """The user's Documents folder (Windows may have moved it, e.g. into OneDrive)."""
    if sys.platform == "win32":
        import winreg

        try:
            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                p = os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])
            if os.path.isdir(p):
                return p
        except OSError:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def user_data_dir():
    """Victoria 3's user data folder (containing mod/, docs/, generated/, logs/).

    - Windows: Documents\\Paradox Interactive\\Victoria 3
    - macOS:   ~/Documents/Paradox Interactive/Victoria 3
    - Linux:   ~/.local/share/Paradox Interactive/Victoria 3, or Proton/Flatpak Steam prefix if present
    """
    if sys.platform in ("win32", "darwin"):
        return os.path.join(documents(), "Paradox Interactive", "Victoria 3")
    native = os.path.expanduser("~/.local/share/Paradox Interactive/Victoria 3")
    if os.path.isdir(native):
        return native
    for root in steam_roots():
        for lib in library_folders(root):
            proton = os.path.join(
                lib,
                "steamapps",
                "compatdata",
                VIC3_APP_ID,
                "pfx",
                "drive_c",
                "users",
                "steamuser",
                "Documents",
                "Paradox Interactive",
                "Victoria 3",
            )
            if os.path.isdir(proton):
                return proton
    return native


def mod_folder():
    """The folder the game loads mods from: the "mod_folder" setting, env override, else <user_data_dir>/mod."""
    return settings.get("mod_folder") or os.environ.get("VIC3MAP_MOD_FOLDER") or os.path.join(user_data_dir(), "mod")


def generated_dir():
    """The game's generated map-object locator positions folder (<user_data_dir>/generated)."""
    return os.path.join(user_data_dir(), "generated")


def docs_dir():
    """The game's script docs folder (<user_data_dir>/docs, containing modifiers.log)."""
    return os.path.join(user_data_dir(), "docs")


def safe_relpath(path, start):
    """os.path.relpath that returns None instead of raising ValueError across Windows drives."""
    try:
        return os.path.relpath(os.path.abspath(path), os.path.abspath(start))
    except ValueError:
        return None


def is_under(path, root):
    """True if `path` equals `root` or lies inside `root` (symlink-aware, no sibling prefix collisions)."""
    try:
        p = os.path.normcase(os.path.realpath(path))
        r = os.path.normcase(os.path.realpath(root))
        return os.path.commonpath([p, r]) == r
    except ValueError:
        return False


def protected():
    """The "protected" setting: folders the editor refuses to edit (see the top of this file)."""
    return [r for r in settings.get("protected", []) if isinstance(r, dict)]
