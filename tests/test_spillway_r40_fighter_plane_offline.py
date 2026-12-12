"""Spillway Impoppable: every lane of round 40's MOAB rated 1.0 or more, on the cash the game has.

Lost again at round 40 (2026-12-12 10:56, journal 20261212_104539) after
5f8352de added a Large Calibre sniper (sniper2 3-2-0). The leak could not be
placed on a lane (the MOAB was last seen where all four lanes meet), and the
model rated the lost board PathBottom 1.01, PathTop 0.21, PathLeft 0.69,
PathRight 0.45 with $1,120 in hand. Spillway's four valves block sight to
the central loop (data/placement.json), so the "map-wide" sniper sees only
106 track units of PathTop from its spot, and the build's $6,000 Sticky Bomb
ninja n2 reaches PathBottom and PathLeft only. Removing a valve ($2,000)
lifted no lane above 0.55 in the model.

The answer is a Fighter Plane ace (fp, 3-0-2, $4,620): it flies over the
valves and lifts each lane 0.6-1.0 on the round-40 board, more per dollar
than any other tower tried (snipers at the corners, MOAB Press boomerangs,
a second Sticky ninja, glue, heli, wizard). n2's Sticky moves after the
alchemist a1, past round 40. Replayed on Double Cash: round 40 PathBottom
1.72, PathTop 1.07, PathLeft 1.61, PathRight 1.43 (was 1.00 / 0.44 / 0.72 /
0.45); rounds 36-58 as high or higher but for round 49 (0.82 -> 0.79);
round 59 falls 1.14 -> 0.57 (sniper3 and super2 tiers come later).

Run: python tests/test_spillway_r40_fighter_plane_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import moab_lane_support as M  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "spillway_impoppable.yaml"
LANES = ("PathBottom", "PathTop", "PathLeft", "PathRight")


def test_the_lost_board_rates_its_top_and_right_lanes_short():
    start, events = M.journal_game(M.JOURNALS / "20261212_104539_Spillway_impoppable.jsonl")
    if start is None:
        return
    board, hero_round = M.journal_board(events, 40)
    got = M.lane_margins(M.setup("Spillway"), board, hero_round, start["hero"], 40)
    assert got["PathTop"] < 0.5 and got["PathRight"] < 0.5, got


def test_the_fighter_plane_is_bought_before_round_40_and_the_sticky_after():
    build = M.load_build(BUILD)
    board, _ = M.replayed_board(build, 40)
    assert board.get("fp", (None, None, None))[::2] == ("ace", (3, 0, 2)), board.get("fp")
    assert board["n2"][2] == (2, 0, 3), board["n2"]          # Sticky Bomb waits
    later, _ = M.replayed_board(build, 50)
    assert later["n2"][2] == (2, 0, 4), later["n2"]


def test_every_round_40_lane_rates_one_or_more():
    build = M.load_build(BUILD)
    board, hero_round = M.replayed_board(build, 40)
    got = M.lane_margins(M.setup("Spillway"), board, hero_round, build["hero"], 40)
    assert set(got) == set(LANES) and min(got.values()) >= 1.0, got


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
