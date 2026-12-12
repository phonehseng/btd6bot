"""Tricky Tracks: the guide build and its Impoppable copy, held to the guide (2026-12-07).

Why
---
Guide: ApexZ, "Tricky Tracks CHIMPS - Full Auto Start", 2026-08-08, about v56.2
(https://www.youtube.com/watch?v=fWry_CuR6GI): Etienne, six Mermonkeys, boomerangs
and tacks. Written round by round in the description.
strategies/maps/trickytracks_chimps_guide.yaml follows it step by step with plan_first, and
strategies/maps/trickytracks_impoppable_guide.yaml opens with the same plan for Impoppable
and is rebuilt from round 20 (no written Impoppable guide exists; INFERRED;
tests/test_impoppable_lr_tt_rebuild_offline.py). The damage model under-rates what
the guides rely on (map-wide snipers, abilities, Psi/hero help), so besides the
shared checks (tests/expert_guide_support.py) this file holds the plan to the
guide's own order and round anchors, as tests/test_xfactor_chimps_offline.py does.

What is tested
--------------
  * the shared checks: both files are untested plan_first guide builds naming
    their guide, the copy opens with the CHIMPS plan, every pin is legal in plan
    order and never refused, no locked tier, the opening is the guide's own, the
    threat simulation buys the whole plan with no gap, the plan is affordable by
    round 100, strategy.validate() is empty;
  * the plan buys the guide's towers in the guide's order (GUIDE_ORDER);
  * the guide's round anchors are met on CHIMPS cash (pin_spots.buy_rounds, list
    prices): ANCHORS, the round the plan buys each milestone today plus a slack of a
    few rounds (a drift guard; the guide's own rounds are not all written);
  * (no `do: target` step: the sniper and the second boomerang set their
    targeting where they are placed).

Run: python tests/test_trickytracks_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expert_guide_support as G  # noqa: E402

MAP_ID, MAP_NAME = "trickytracks", "Tricky Tracks"
# the guide's purchases in its order (place: the tower kind; upgrade: id:tiers)
GUIDE_ORDER = ['dart', 'dart', 'dart', 'mermonkey', 'mermonkey', 'mermonkey', 'mermonkey', 'hero', 'boomerang',
               'mermonkey', 'mermonkey', 'r1:0-0-1', 'r1:0-0-2', 'r1:1-0-2', 'r1:2-0-2',
               'sniper', 's1:1-0-0', 'r1:3-0-2', 'm2:0-0-1', 'm2:0-0-2', 'm3:0-0-1', 'm3:0-0-2',
               'm1:0-0-1', 'm1:0-0-2', 'm6:0-0-1', 'm6:0-0-2', 'r1:4-0-2', 'boomerang',
               'r2:0-1-0', 'r2:0-2-0', 'r2:0-2-1', 'r2:0-2-2', 's1:1-1-0', 'r2:0-2-3',
               'r2:0-2-4', 'm3:1-0-2', 'm3:2-0-2', 'village', 'v1:0-0-1', 'v1:0-0-2',
               'm3:3-0-2', 'm1:1-0-2', 'm1:2-0-2', 'm1:3-0-2', 'v1:1-0-2', 'v1:2-0-2',
               'v1:3-0-2', 'v1:4-0-2', 'tack', 't1:1-0-0', 't1:2-0-0', 't1:2-0-1', 't1:2-0-2',
               't1:2-0-3', 't1:2-0-4', 'm3:4-0-2', 'm1:4-0-2', 'engineer', 'e1:1-0-0',
               'e1:2-0-0', 'e1:3-0-0', 'e1:4-0-0', 'alchemist', 'a1:1-0-0', 'a1:2-0-0',
               'a1:3-0-0', 'ice', 'i1:1-0-0', 'i1:2-0-0', 'i1:3-0-0', 'i1:3-1-0', 'i1:3-2-0',
               'i1:4-2-0', 'e1:5-0-0', 'i1:5-2-0', 'ninja', 'n1:0-1-0', 'n1:0-2-0', 'n1:0-3-0',
               'n1:0-4-0', 'glue', 'gl1:0-1-0', 'gl1:0-2-0', 'gl1:0-2-1', 'gl1:0-2-2',
               'gl1:0-2-3', 'gl1:0-2-4', 'glue', 'gl2:1-0-0', 'gl2:2-0-0', 'gl2:2-1-0',
               'gl2:2-2-0', 'gl2:2-3-0', 'gl2:2-4-0', 'tack', 't2:1-0-0', 't2:2-0-0',
               't2:2-0-1', 't2:2-0-2', 't2:2-0-3', 't2:2-0-4', 'alchemist', 'a2:1-0-0',
               'a2:2-0-0', 'a2:3-0-0', 'tack', 't3:1-0-0', 't3:2-0-0', 't3:2-0-1', 't3:2-0-2',
               't3:2-0-3', 't3:2-0-4', 'tack', 't4:1-0-0', 't4:2-0-0', 't4:2-0-1', 't4:2-0-2',
               't4:2-0-3', 't4:2-0-4', 'tack', 't5:1-0-0', 't5:2-0-0', 't5:2-0-1', 't5:2-0-2',
               't5:2-0-3', 't5:2-0-4']
# (tower id, "place" or tiers, latest round on CHIMPS cash): the guide's own round plus slack
ANCHORS = [('hero','place',20),('r1','4-0-2',40),('v1','4-0-2',53),('m3','4-0-2',56),('m1','4-0-2',59),('i1','4-2-0',67),('gl1','0-2-4',97)]


def test_both_builds_are_untested_plan_first_guide_builds():
    G.check_untested_plan_first_guide_builds(MAP_ID, MAP_NAME)


def test_the_impoppable_build_opens_with_the_chimps_plan():
    """The Impoppable build keeps the guide's first 18 steps (to round 19) and is
    rebuilt after them (2026-12-12): the straight copy rated under 1.0 in 75 rounds."""
    chimps, imp = (G.load(sid)[1] for sid in G.ids(MAP_ID))
    assert imp["plan"][:18] == chimps["plan"][:18] and imp["hero"] == chimps["hero"]


def test_the_opening_is_the_guides_own():
    G.check_opening_source(MAP_ID, "guide")


def test_the_plan_is_the_guides_order():
    G.check_plan_is_the_guides_order(MAP_ID, GUIDE_ORDER)


def test_the_guides_round_anchors_are_met():
    G.check_round_anchors(MAP_ID, ANCHORS)


def test_every_pin_is_legal_and_never_refused():
    G.check_pins_legal_and_never_refused(MAP_ID, MAP_NAME)


def test_no_locked_tier():
    G.check_no_locked_tier(MAP_ID)


def test_strategies_validate():
    G.check_validates(MAP_ID)


def test_threat_simulation_has_no_gaps_and_buys_the_plan():
    G.check_threat_simulation(MAP_ID, MAP_NAME)


def test_plan_is_affordable_by_round_100():
    G.check_plan_affordable_by_round_100(MAP_ID)


if __name__ == "__main__":
    G.run_all(globals())
