"""Where things are on this computer: the game, the folder the game loads mods from, and the folders the
editor must never edit.

Nothing personal is built in. The game is found through Steam (its list of game libraries); the mod folder
is the usual one in Documents. Anything in settings.json wins over what is found (see the README):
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


def steam_roots():
    """Folders where Steam itself may be installed, the most likely first."""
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
        out += [os.path.expanduser("~/.steam/steam"), os.path.expanduser("~/.local/share/Steam")]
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


def mod_folder():
    """The folder the game loads mods from: the "mod_folder" setting, else Documents\\Paradox Interactive\\..."""
    return settings.get("mod_folder") or os.path.join(documents(), "Paradox Interactive", "Victoria 3", "mod")


def protected():
    """The "protected" setting: folders the editor refuses to edit (see the top of this file)."""
    return [r for r in settings.get("protected", []) if isinstance(r, dict)]
