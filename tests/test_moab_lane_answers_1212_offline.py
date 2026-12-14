"""Round 40's MOAB answers on the lane the MOAB takes (losses of 2026-12-12 08:12-08:46).

Three Impoppable games were lost on round 40's one MOAB:

  * Dark Dungeons (darkdungeons_impoppable, journal 20261212_081221): the
    MOAB came up PathMiddleMoab past the two MOAB Maulers bm1 and bmM. The
    build's rating read the board 1.23 on that lane. Most of it (0.87) came
    from the 2-0-3 ninja nm by the exit: the model let its Flash Bomb stun
    the MOAB, which the game never does (Flash Bomb and Bloon Impact stun
    non-MOAB bloons only, and both carry a "Moabs" slow modifier of 1 in the
    game files: dps_model._moab_stunnable). Without that stun the lost board
    rates 0.93, and so do the three earlier Dark Dungeons round-40 losses
    (0.73-0.87). The game had also refused bmM's pin and stood the Mauler
    where it saw only the last 59 units of the middle lane.
  * Spillway (spillway_impoppable, journal 20261212_083538): the MOAB took
    PathTop past dart3 and ninja3; the build's one MOAB answer, the Sticky
    ninja n2, reaches PathBottom and PathLeft only.
  * Party Parade (chimps_ninja_sun, journal 20261212_082330): the $6k Sticky
    ninja n2 stood on Path1; the MOAB took the other lane.

Sight lines were not the cause: the model's zones for these towers match
where they stand (the Spillway and Party Parade Stickies get no credit on the
leaked lane, and the live forecast rated those rounds 0.20 and 0.51). The
journals' per-tower pop counts are read when a tower's panel is opened, so
the 0 pops of bm1 and bmM in the Dark Dungeons journal were read before
round 40 began and say nothing about the MOAB.

What is tested
--------------
  * the stun rule: Flash Bomb and Bloon Impact hold no MOAB-class bloon,
    Bloon Crush and the MOAB-naming stuns still do;
  * on each lost board (journals, skipped when absent) the lane the MOAB
    leaked on rates below 1, and the Stickies of Spillway and Party Parade
    get no credit there;
  * the changed builds: Dark Dungeons has a MOAB Press boomerang on each MOAB
    lane, each seeing a long stretch of it, bought before round 40, with
    both lanes rated above the lost boards; Spillway buys a map-wide Large
    Calibre sniper before round 40 and rates every lane above its lost board;
  * chimps_ninja_sun no longer plays Party Parade or Spillway Impoppable.

Run: python tests/test_moab_lane_answers_1212_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import moab_lane_support as M  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

BUILDS = ROOT / "strategies" / "maps"
DD_LOSSES = ("20261208_091955", "20261211_201304", "20261212_050522", "20261212_081221")
DD_LANES = ("PathMiddleMoab", "PathTopMoab")
# Round 40 on the replayed build. Lost boards read 0.73-1.33 (loss 20261214_010702 leaked
# at 1.33 / 1.49), so these floors only keep the board from sliding; the Sticky Bomb is
# the answer checked below (the model credits its 450-damage tick only while the MOAB is
# in range, so it reads low).
DD_WANT = {"PathMiddleMoab": 1.05, "PathTopMoab": 0.9}
DD_MIN_SEEN = 35      # track units of each MOAB lane the Sticky Bomb ninja sees
LIFT = 0.1            # a changed build rates each lane at least this far above its lost board


# -- the stun rule -------------------------------------------------------------

def _stun(modifier=None, lifespan=1.3):
    eff = {"stun": {"lifespan": lifespan, "layers": 1}}
    if modifier is not None:
        eff["slow_modifier"] = modifier
    return eff


def test_flash_bomb_and_bloon_impact_do_not_stun_blimps():
    moab, bad, ceramic = D.layer("Moab"), D.layer("Bad"), D.layer("Ceramic")
    for eff in (_stun({"Moabs": 1.0}), _stun({"Moabs": 0.0}), _stun({"Moabs": 1.0}, 1.4)):
        assert not D._control_applies(eff, "stun", moab), eff
        assert not D._control_applies(eff, "stun", bad), eff
        assert D._control_applies(eff, "stun", ceramic), eff


def test_stuns_that_name_blimps_still_hold_them():
    moab = D.layer("Moab")
    assert D._control_applies(_stun(None, 2.0), "stun", moab)                        # Bloon Crush
    assert D._control_applies(_stun({"Moab": 1.0, "Bfb": 1.0}, 0.75), "stun", moab)  # The Biggest One
    assert D._control_applies(_stun({"Moabs": 2.5, "Bad": 1.6}, 5.0), "stun", moab)  # glue's blimp stun


def test_the_ninja_flash_bomb_in_the_game_files_leaves_blimps_out():
    prof = D.profile("ninja", (2, 0, 3))
    flash = [s for s in prof.sources if "stun" in s.effects]
    assert flash, "the 2-0-3 ninja has a stun source"
    assert all(not D._control_applies(s.effects, "stun", D.layer("Moab")) for s in flash)


# -- the lost boards, from the journals ---------------------------------------------

def _lost_board(stamp, map_key, rnd=40):
    path = next(iter(sorted(M.JOURNALS.glob(f"{stamp}_{map_key}_impoppable.jsonl"))), None)
    start, events = M.journal_game(path) if path else (None, [])
    if start is None:
        return None
    board, hero_round = M.journal_board(events, rnd)
    leak = next((e for e in events if e["ev"] == "leak_at" and e["rnd"] == rnd), {})
    return start, board, hero_round, leak.get("lane")


def test_dark_dungeons_lost_boards_rate_their_moab_lanes_below_one():
    s = None
    for stamp in DD_LOSSES:
        game = _lost_board(stamp, "DarkDungeons")
        if game is None:
            continue
        start, board, hero_round, _ = game
        s = s or M.setup("Dark Dungeons")
        got = M.lane_margins(s, board, hero_round, start["hero"], 40)
        assert got["PathMiddleMoab"] < 1.0, (stamp, got)


def test_spillway_lost_board_reads_its_top_lane_short_and_the_sticky_off_it():
    game = _lost_board("20261212_083538", "Spillway")
    if game is None:
        return
    start, board, hero_round, lane = game
    assert lane == "PathTop"
    s = M.setup("Spillway")
    got = M.lane_margins(s, board, hero_round, start["hero"], 40)
    assert got["PathTop"] < 0.5, got
    credit = M.credits(s, board, hero_round, start["hero"], 40)
    assert abs(credit["n2"]["PathTop"]) < 0.02 and credit["n2"]["PathBottom"] > 0.2, credit["n2"]


def test_party_parade_lost_board_has_no_moab_answer_on_path2():
    game = _lost_board("20261212_082330", "PartyParade")
    if game is None:
        return
    start, board, hero_round, _ = game
    s = M.setup("Party Parade")
    got = M.lane_margins(s, board, hero_round, start["hero"], 40)
    assert got["Path2"] < 0.6, got
    credit = M.credits(s, board, hero_round, start["hero"], 40)
    assert abs(credit["n2"]["Path2"]) < 0.02 and credit["n2"]["Path1"] > 0.3, credit["n2"]


# -- the changed builds ------------------------------------------------------------

def test_dark_dungeons_has_a_sticky_bomb_over_both_moab_lanes_before_round_40():
    """2026-12-12 put a Kylie boomerang (0-2-3) on each MOAB lane; the round-40 MOAB
    still crossed the middle lane whole on 2026-12-14 (rated 1.33). One Sticky Bomb
    deals 450 to a MOAB, more than its 200 HP, so nm (the cell that sees both MOAB
    lanes) is at 2-0-4 when round 40 starts."""
    build = M.load_build(BUILDS / "darkdungeons_impoppable.yaml")
    s = M.setup("Dark Dungeons")
    names = [p.get("name") for p in s.track.geom["paths"]]
    board, hero_round = M.replayed_board(build, 40)
    kind, at, tiers = board["nm"]
    assert (kind, tiers) == ("ninja", (2, 0, 4)), board["nm"]
    reach = D.profile(kind, tiers).range
    spot = s.cell_spot(s.model.frac_to_cell(*at))
    zones = s.track.zones(spot.x, spot.z, reach, sight=s.sight)
    for lane in DD_LANES:
        zone = zones[names.index(lane)]
        assert zone is not None and zone.length >= DD_MIN_SEEN, (lane, zone)
    got = M.lane_margins(s, board, hero_round, build["hero"], 40)
    short = {lane: round(m, 2) for lane, m in got.items() if m < DD_WANT[lane]}
    assert set(got) == set(DD_LANES) and not short, got


def test_spillway_buys_a_map_wide_moab_answer_before_round_40():
    build = M.load_build(BUILDS / "spillway_impoppable.yaml")
    board, hero_round = M.replayed_board(build, 40)
    assert board["sniper2"][2][0] >= 3, board["sniper2"]          # Large Calibre: every lane
    got = M.lane_margins(M.setup("Spillway"), board, hero_round, build["hero"], 40)
    lost = {"PathBottom": 0.54, "PathTop": 0.27, "PathLeft": 0.55, "PathRight": 0.33}
    short = {lane: round(m, 2) for lane, m in got.items() if m < lost[lane] + LIFT}
    assert not short, got


def test_the_general_ninja_build_stays_off_these_maps_in_impoppable():
    build = M.load_build(ROOT / "strategies" / "chimps_ninja_sun.yaml")
    off = (build.get("planner") or build).get("excluded_by_mode", {}).get("impoppable", [])
    assert "Party Parade" in off and "Spillway" in off, off


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
