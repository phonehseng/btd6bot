"""Muddy Puddles: the guide build and its Impoppable copy, held to the guide (2026-12-07).

Why
---
Guide: G-Horizon, about v55, 2026-02-28
(https://www.youtube.com/watch?v=gJLFvkHiOBk): Psi, a 5-0-2 Buccaneer, subs,
desperados. Written rounds in the video description.
strategies/maps/muddypuddles_chimps_guide.yaml follows it step by step with plan_first, and
strategies/maps/muddypuddles_impoppable_guide.yaml is the same plan for Impoppable (no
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

Run: python tests/test_muddypuddles_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expert_guide_support as G  # noqa: E402

MAP_ID, MAP_NAME = "muddypuddles", "Muddy Puddles"
# the guide's purchases in its order (place: the tower kind; upgrade: id:tiers)
GUIDE_ORDER = ['buccaneer', 'sniper', 'sub', 'boomerang', 'desperado', 'sub', 'u2:1-0-0', 'u2:2-0-0',
               'u2:2-0-1', 'u2:2-0-2', 'd1:0-1-0', 'hero', 's1:1-0-0', 's1:1-0-1', 'u2:2-0-3',
               'u2:2-0-4', 'sub', 'u3:1-0-0', 'u3:2-0-0', 'u3:2-0-1', 'u3:2-0-2', 'alchemist',
               'a1:1-0-0', 'a1:2-0-0', 'a1:3-0-0', 'desperado', 'd2:0-1-0', 'desperado',
               'd3:0-1-0', 'village', 'v1:0-0-1', 'v1:0-0-2', 'v1:1-0-2', 'v1:2-0-2', 'sub',
               'u4:2-0-0', 'u4:2-1-0', 'u4:2-2-0', 'u4:2-3-0', 'a1:3-1-0', 'a1:3-2-0',
               'u3:2-0-3', 'b1:0-0-1', 'b1:0-0-2', 'u2:2-0-5', 'u3:2-0-4', 'desperado',
               'd4:0-1-0', 'u4:2-4-0', 'u4:2-5-0', 'b1:1-0-2', 'b1:2-0-2', 'b1:3-0-2',
               'b1:4-0-2', 'b1:5-0-2', 'glue', 'gl1:0-1-0', 'gl1:0-2-0', 'gl1:0-2-1',
               'gl1:0-2-2', 'gl1:0-2-3', 'gl1:0-2-4']
# (tower id, "place" or tiers, latest round on CHIMPS cash): the guide's own round plus slack
ANCHORS = [('b1','place',10),('hero','place',31),('u2','2-0-5',65),('u4','2-5-0',86),('b1','5-0-2',99),('gl1','0-2-4',100)]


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
