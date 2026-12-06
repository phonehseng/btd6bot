"""New maps get the name the game's search finds, and one map's search never
opens another whose name holds it.

Live 2026-12-04 05:59 to 2026-12-06: the map-select sweep read the card of
the update's new map as "Scrapyardderby" and recorded that name; the bot
typed it into the search box, the game answered "No Information to Display",
and the map's 14 medals were never played (three failed opens every two
hours). The game's own map list names it ScrapyardDerby, shown as
"Scrapyard Derby". Searching that may also list the Scrapyard card, whose
title the old matcher accepted as a part of "Scrapyard Derby".
Run: python tests/test_new_map_names_offline.py"""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import account as A               # noqa: E402
from btd6bot.runner import map_title_matches    # noqa: E402
from btd6bot.vision import norm                 # noqa: E402


def test_scrapyard_derby_is_an_intermediate_map_with_its_spaced_name():
    assert A.MAPS.get("Scrapyard Derby") == "intermediate"
    assert "Scrapyardderby" not in A.MAPS
    # the old spelling (medal sweep, bench keys) still finds it
    assert A.canonical_map("Scrapyardderby") == "Scrapyard Derby"
    assert A.canonical_map("Scrapyard") == "Scrapyard"


def test_a_discovered_spelling_does_not_shadow_a_known_map():
    with tempfile.TemporaryDirectory() as tmp:
        found = Path(tmp) / "maps_discovered.json"
        found.write_text(json.dumps({"Scrapyardderby": "intermediate"}), encoding="utf-8")
        with mock.patch.object(A, "DISCOVERED_MAPS_FILE", found):
            A._load_discovered_maps()
    assert "Scrapyardderby" not in A.MAPS


def test_a_map_only_the_game_data_knows_gets_its_spaced_out_id():
    assert A.map_display_name("ScrapyardDerby") == "Scrapyard Derby"
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "maps.json"
        f.write_text(json.dumps([
            {"id": "MonkeyMeadow", "sprite": "MonkeyMeadow", "category": "beginner"},
            {"id": "TownCentre", "sprite": "TownCentre", "category": "beginner"},
            {"id": "LavaLagoon", "sprite": "LavaLagoon", "category": "advanced"},
            {"id": "BaseEditorMap", "category": "intermediate", "debug": True},
        ]), encoding="utf-8")
        with mock.patch.object(A, "GAME_MAPS_FILE", f):
            got = A._game_map_categories()
    assert got.get("Lava Lagoon") == "advanced", got
    assert got.get("Town Center") == "beginner" and got.get("Monkey Meadow") == "beginner"
    assert not any("Base" in m for m in got)


def test_one_search_never_opens_the_other_scrapyard():
    derby, plain = norm("Scrapyard Derby"), norm("Scrapyard")
    assert map_title_matches(derby, "SCRAPYARD DERBY")
    assert map_title_matches(derby, "Scrapyardderby")
    assert not map_title_matches(derby, "Scrapyard"), "the plain Scrapyard card"
    assert map_title_matches(plain, "SCRAPYARD")
    assert not map_title_matches(plain, "Scrapyard Derby")
    assert not map_title_matches(plain, "Scrapyard Der"), "a cut-off Derby title is closer to Derby"


def test_no_map_title_opens_another_map():
    clash = [(a, b) for a in A.MAPS for b in A.MAPS if a != b and map_title_matches(norm(a), b)]
    assert clash == [], clash


def test_misreads_still_match():
    assert map_title_matches(norm("X Factor"), "XFAGTOR")
    assert map_title_matches(norm("Candy Falls"), "CANDYFALLS")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
