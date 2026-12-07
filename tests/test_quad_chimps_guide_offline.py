"""Quad: the guide build and its Impoppable copy, held to the guide (2026-12-07).

Why
---
Guide: OneEyedDeacon, "Quad Chimps ft. Axis of Havoc", v54.2, 2026-04
(https://www.youtube.com/watch?v=Q2IEAOx5pVo): Psi, desperados, a sniper army, a
Prince of Darkness. Written order only (confidence verified-written-steps). The plan
stops at Glue 0-2-4 and Ice 2-3-0: the guide's last Ice 2-4-0 and Tack 1-0-4 (R99-R100)
are cut (see the build's Adapted list).
strategies/maps/quad_chimps_guide.yaml follows it step by step with plan_first, and
strategies/maps/quad_impoppable_guide.yaml is the same plan for Impoppable (no
written Impoppable guide exists; INFERRED). The damage model under-rates what
the guides rely on (map-wide snipers, abilities, Psi/hero help), so besides the
shared checks (tests/expert_guide_support.py) this file holds the plan to the
guide's own order and round anchors, as tests/test_xfactor_chimps_offline.py does.

What is tested
--------------
  * the shared checks: both files are untested plan_first guide builds naming
    their guide, the copy's plan is the CHIMPS plan, every pin is legal in plan
    order and never refused, no locked tier, the opening is the guide's own, the
    threat simulation buys the whole plan with no gap, the plan is affordable by
    round 100, strategy.validate() is empty;
  * the plan buys the guide's towers in the guide's order (GUIDE_ORDER);
  * the guide's round anchors are met on CHIMPS cash (pin_spots.buy_rounds, list
    prices): ANCHORS, the round the plan buys each milestone today plus a slack of a
    few rounds (a drift guard; the guide's own rounds are not all written);
  * the `do: target` steps name towers the plan places.

Run: python tests/test_quad_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expert_guide_support as G  # noqa: E402

MAP_ID, MAP_NAME = "quad", "Quad"
# the guide's purchases in its order (place: the tower kind; upgrade: id:tiers)
GUIDE_ORDER = ['desperado', 'desperado', 'sniper', 'dart', 'hero', 'dart', 'sub', 'u1:1-0-0', 'u1:2-0-0',
               'u1:2-0-1', 's1:1-0-0', 'sniper', 'u1:2-0-2', 's2:0-0-1', 's2:0-1-1', 's2:0-2-1',
               'druid', 'dr1:0-1-0', 'dr1:0-2-0', 'dr1:1-2-0', 'dr1:1-3-0', 'dr1:2-3-0',
               's1:1-0-1', 's1:1-0-2', 's1:2-0-2', 's1:2-0-3', 'village', 'v1:0-0-1',
               'v1:0-0-2', 'village', 'v2:0-0-1', 'v2:0-0-2', 'v1:0-1-2', 'v1:0-2-2',
               's2:0-3-2', 'v2:1-0-2', 'v2:2-0-2', 'alchemist', 'a1:1-0-0', 'a1:2-0-0',
               'a1:3-0-0', 's1:2-0-4', 's2:0-4-2', 's2:0-5-2', 's1:2-0-5', 'a1:4-0-0', 'sniper',
               's3:1-0-0', 's3:2-0-0', 's3:3-0-0', 's3:3-1-0', 's3:3-2-0', 's3:4-2-0', 'wizard',
               'w1:0-0-1', 'w1:0-0-2', 'w1:0-0-3', 'w1:0-0-4', 'w1:1-0-4', 'alchemist',
               'a2:1-0-0', 'a2:2-0-0', 'a2:3-0-0', 'a2:3-1-0', 'a2:3-2-0', 'w1:1-0-5', 'glue',
               'gl1:0-1-0', 'gl1:0-1-1', 'gl1:0-1-2', 'gl1:0-1-3', 'gl1:0-2-3', 'gl1:0-2-4',
               's3:5-2-0', 'ice', 'i1:1-0-0', 'i1:2-0-0', 'i1:2-1-0', 'i1:2-2-0', 'i1:2-3-0']
# (tower id, "place" or tiers, latest round on CHIMPS cash): the guide's own round plus slack
ANCHORS = [('hero','place',18),('s1','2-0-5',77),('dr1','2-3-0',40),('s2','0-5-2',67),('s3','4-2-0',83),('w1','1-0-5',92),('gl1','0-2-4',96)]


def test_both_builds_are_untested_plan_first_guide_builds():
    G.check_untested_plan_first_guide_builds(MAP_ID, MAP_NAME)


def test_the_impoppable_copy_is_the_chimps_plan():
    G.check_impoppable_copy_is_the_chimps_plan(MAP_ID)


def test_the_opening_is_the_guides_own():
    G.check_opening_source(MAP_ID, "guide")


def test_the_plan_is_the_guides_order():
    G.check_plan_is_the_guides_order(MAP_ID, GUIDE_ORDER)


def test_the_guides_round_anchors_are_met():
    G.check_round_anchors(MAP_ID, ANCHORS)


def test_target_steps_name_placed_towers():
    G.check_target_steps_name_placed_towers(MAP_ID)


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
