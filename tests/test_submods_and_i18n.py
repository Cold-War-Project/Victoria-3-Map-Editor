"""Task 1.5: Submod layering, ancestor replace_paths, dynamic paths, total-conversion keys,
missing modifiers.log fallback, multi-language localization writer, and filename sanitization."""

import os
import shutil

from engine import edits, locations, naming, test_card, trait_ops
from engine.project import Project, read_metadata


def test_read_metadata_trailing_commas_preserves_relationships_and_replace_paths(mini_sandbox):
    meta = read_metadata(mini_sandbox["submod"])
    assert meta["name"] == "Mini Submod"
    assert meta["id"] == "mini.submod.fixture"
    assert meta["relationships"][0]["id"] == "mini.mod.fixture"
    assert meta["game_custom_data"]["replace_paths"] == ["common/state_traits"]


def test_submod_layering_and_ancestor_replace_paths_and_unicode_path(mini_sandbox, tmp_path):
    # Copy submod into a directory outside Documents with non-ASCII & special characters
    weird_dir = tmp_path / "Mods (Ümlaut & Test!)" / "Submod_ÄÖÜ"
    shutil.copytree(mini_sandbox["submod"], weird_dir)
    # Add a nested folder inside state_traits in mini_game to test ancestor replace_paths + recursion
    nested = os.path.join(mini_sandbox["game"], "common", "state_traits", "sub", "nested.txt")
    os.makedirs(os.path.dirname(nested), exist_ok=True)
    open(nested, "w", encoding="utf-8").write("state_trait_nested = { }\n")

    p = Project(str(weird_dir), mini_sandbox["game"], base_mods=[mini_sandbox["mod"]])
    assert p.name == "Mini Submod"
    # Ancestor replace_paths ("common/state_traits") hides mini_game's 00_traits.txt AND sub/nested.txt!
    trait_files = [os.path.basename(x) for x in p.folder_files("common/state_traits", recursive=True)]
    assert trait_files == ["sub_traits.txt"]
    # Submod sees base_mod's states and localization overrides
    assert "REGION_BETA" in p.states
    assert "BBBB" in p.countries
    assert p.loc["STATE_ALPHA"] == "Alpha Submod"
    assert p.loc["REGION_BETA"] == "Beta Region"
    assert p.loc["BBBB"] == "Betaland"


def test_german_localization_writer_utf8_bom_and_header(mini_sandbox):
    # Configure German localization files in map_editor_settings.json
    naming.save_mod(
        mini_sandbox["mod"],
        {
            "files.state_names": "localization/german/map_editor_states_l_german.yml",
            "files.hub_names": "localization/german/replace/map_editor_hub_names_l_german.yml",
            "files.trait_names": "localization/german/replace/map_editor_traits_l_german.yml",
            "files.strait_names": "localization/german/map_editor_straits_l_german.yml",
        },
    )
    assert naming.check(naming.flatten(naming.load(mini_sandbox["mod"])[0])) == {}

    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    # Non-STATE_ key + 4-char tag country + German state name
    ws.apply(
        {
            "op": "new_state",
            "key": "REGION_GAMMA",
            "name": "Gamma-Gebiet",
            "provinces": ["x330000"],
            "pops": "share",
        }
    )
    ws.apply(
        {
            "op": "hub_names",
            "state": "REGION_GAMMA",
            "culture": None,
            "names": {"city": "Gammastadt", "farm": "", "mine": "", "wood": ""},
        }
    )
    ws.save()

    state_yml = os.path.join(mini_sandbox["mod"], "localization", "german", "map_editor_states_l_german.yml")
    hub_yml = os.path.join(
        mini_sandbox["mod"], "localization", "german", "replace", "map_editor_hub_names_l_german.yml"
    )
    raw_state = open(state_yml, "rb").read()
    raw_hub = open(hub_yml, "rb").read()
    assert raw_state.startswith(b"\xef\xbb\xbf")
    assert raw_hub.startswith(b"\xef\xbb\xbf")
    assert raw_state.decode("utf-8-sig").splitlines()[0] == "l_german:"
    assert raw_hub.decode("utf-8-sig").splitlines()[0] == "l_german:"
    assert 'REGION_GAMMA: "Gamma-Gebiet"' in raw_state.decode("utf-8-sig")
    assert 'HUB_NAME_REGION_GAMMA_city: "Gammastadt"' in raw_hub.decode("utf-8-sig")


def test_modifiers_fallback_when_docs_log_absent(mini_sandbox, monkeypatch, tmp_path):
    # Point user_data_dir to an empty temp directory with NO docs/modifiers.log
    monkeypatch.setattr(locations, "user_data_dir", lambda: str(tmp_path / "empty_vic3_user"))
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    res = trait_ops.modifier_types(p)
    keys = {t["key"] for t in res["types"]}
    # Must synthesize non-blocking fallback modifiers from common/modifier_type_definitions!
    assert "state_infrastructure_add" in keys
    assert "building_group_bg_agriculture_throughput_add" in keys
    assert res["fallback"] is True


def test_test_card_sanitizes_windows_illegal_characters(mini_sandbox):
    # Give mod a name containing Windows-illegal characters: / \ : * ? " < > |
    meta_path = os.path.join(mini_sandbox["mod"], ".metadata", "metadata.json")
    open(meta_path, "w", encoding="utf-8").write(
        '{"name": "My:Mod/With*Illegal?Chars<1>|2", "id": "test.illegal"}\n'
    )
    p = Project(mini_sandbox["mod"], mini_sandbox["game"])
    ws = edits.Workspace(p)
    ws.replay()
    ws.apply({"op": "terrain", "provinces": ["x110000"], "terrain": "hills"})
    ws.save()
    card = test_card.test_card(ws)
    assert os.path.isfile(card["file"])
    base = os.path.basename(card["file"])
    for bad in '/\\:*?"<>|':
        assert bad not in base
    assert "Claude" not in card["text"]
