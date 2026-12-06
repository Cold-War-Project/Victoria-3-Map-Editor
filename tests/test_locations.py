"""Where the game and the mod folder are (engine/locations.py), and the folders settings.json protects from
editing. Nothing personal is built in: the game is found through Steam, the rest comes from settings."""

import json
import os

import pytest

from engine import locations, settings


@pytest.fixture
def own_settings(tmp_path, monkeypatch):
    """A settings.json of its own for one test; returns a function that writes it."""
    f = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "FILE", str(f))

    def write(values):
        f.write_text(json.dumps(values), encoding="utf-8")

    write({})
    return write


VDF = r""""libraryfolders"
{
	"0"
	{
		"path"		"D:\\Steam"
		"apps"
		{
			"228980"		"1"
		}
	}
	"1"
	{
		"path"		"F:\\SteamLibrary"
		"apps"
		{
			"529340"		"3"
		}
	}
}
"""


def test_library_folders_read_from_steam(tmp_path):
    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(VDF, encoding="utf-8")
    assert locations.library_folders(str(steam)) == [str(steam), "D:\\Steam", "F:\\SteamLibrary"]


def test_game_found_in_a_steam_library(tmp_path, monkeypatch, own_settings):
    lib = tmp_path / "Library"
    game = lib / "steamapps" / "common" / "Victoria 3" / "game"
    game.mkdir(parents=True)
    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders" { "1" { "path" "' + str(lib).replace("\\", "\\\\") + '" } }', encoding="utf-8"
    )
    monkeypatch.setattr(locations, "steam_roots", lambda: [str(steam)])
    assert locations.find_game() == str(game)
    # the setting wins over what Steam says
    own_settings({"game": r"X:\Games\Victoria 3\game"})
    assert locations.find_game() == r"X:\Games\Victoria 3\game"


def test_no_game_found(tmp_path, monkeypatch, own_settings):
    monkeypatch.setattr(locations, "steam_roots", lambda: [str(tmp_path / "nowhere")])
    assert locations.find_game() is None


def test_mod_folder_setting_wins(own_settings):
    assert locations.mod_folder().endswith(os.path.join("Paradox Interactive", "Victoria 3", "mod"))
    own_settings({"mod_folder": r"X:\My mods"})
    assert locations.mod_folder() == r"X:\My mods"


class FakeProject:
    def __init__(self, mod):
        self.mod = mod


def test_nothing_protected_by_default(own_settings):
    from engine.edits import editable

    assert editable(FakeProject(os.path.join("C:\\", "x", "mod", "CWP-Main"))) == (True, "")
    assert editable(FakeProject(None))[0] is False  # the unmodded game is never edited


def test_protected_folders(own_settings):
    from engine.edits import editable

    own_settings(
        {
            "protected": [
                {"name": "Team Mod", "why": "The team's own copy."},
                {"folder": r"X:\Records"},
            ]
        }
    )
    assert editable(FakeProject(os.path.join("C:\\", "x", "mod", "team mod"))) == (
        False,
        "The team's own copy.",
    )
    ok, why = editable(FakeProject(r"X:\Records\something"))
    assert not ok and "X:\\Records" in why
    assert editable(FakeProject(os.path.join("C:\\", "x", "mod", "Team Mod copy"))) == (True, "")


def test_test_card_names_mods_sharing_the_first_word(tmp_path):
    from engine.test_card import _others

    for name in ("Foo Main", "Foo-Sandbox", "Food mod", "Bar"):
        (tmp_path / name).mkdir()
    assert _others(str(tmp_path / "Foo-Sandbox")) == ["Foo Main"]
    assert _others(str(tmp_path / "Bar")) == []
