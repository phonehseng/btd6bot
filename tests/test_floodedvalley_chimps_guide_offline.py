"""Flooded Valley: the guide build and its Impoppable copy, held to the guide (2026-12-07).

Why
---
Guide: ApexZ, 2026-06-01 (https://www.youtube.com/watch?v=IzjGW0sUoic), cross-checked
with G-Horizon 2026-02-25: Silas, two Mermonkeys, a Buccaneer, Ice and a Village.
Written round by round in the description.
strategies/maps/floodedvalley_chimps_guide.yaml follows it step by step with plan_first, and
strategies/maps/floodedvalley_impoppable_guide.yaml is the same plan for Impoppable (no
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
  * (no `do: target` step: the guide names no targeting change).

Run: python tests/test_floodedvalley_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expert_guide_support as G  # noqa: E402

MAP_ID, MAP_NAME = "floodedvalley", "Flooded Valley"
# the guide's purchases in its order (place: the tower kind; upgrade: id:tiers)
GUIDE_ORDER = ['mermonkey', 'mermonkey', 'hero', 'm1:1-0-0', 'm2:1-0-0', 'm1:1-0-1', 'm2:1-0-1', 'buccaneer',
               'b1:0-1-0', 'b1:0-2-0', 'b1:1-2-0', 'b1:2-2-0', 'm1:2-0-1', 'm1:3-0-1',
               'b1:3-2-0', 'ice', 'i1:1-0-0', 'i1:2-0-0', 'i1:3-0-0', 'i1:3-1-0', 'i1:4-1-0',
               'm1:4-0-1', 'village', 'v1:0-0-1', 'v1:0-0-2', 'v1:1-0-2', 'v1:2-0-2',
               'v1:3-0-2', 'v1:4-0-2', 'ice', 'i2:0-1-0', 'i2:0-1-1', 'i2:0-1-2', 'i2:0-1-3',
               'i2:0-1-4', 'm1:4-0-2', 'b1:4-2-0', 'spike', 'p1:1-0-0', 'p1:1-1-0', 'p1:1-2-0',
               'p1:1-3-0', 'p1:1-4-0', 'p1:2-4-0', 'p1:2-5-0', 'i1:5-2-0', 'i2:0-2-4',
               'i2:0-2-5']
# (tower id, "place" or tiers, latest round on CHIMPS cash): the guide's own round plus slack
ANCHORS = [('hero','place',15),('b1','3-2-0',40),('v1','4-0-2',53),('m1','4-0-2',55),('b1','4-2-0',59),('i2','0-2-5',100)]


def test_both_builds_are_untested_plan_first_guide_builds():
    G.check_untested_plan_first_guide_builds(MAP_ID, MAP_NAME)


# The Impoppable copy plays the guide's first 42 steps (to the spike factory's first tiers, round
# 50) and then the damage model's late game (tests/test_impoppable_late_blimp_offline.py): the
# guide's Spike Storm, $54,000 waited for from round 50 to 71, added nothing in the model's
# rounds 93-99 and the copy died at round 98 five times (2026-12-09).
GUIDE_STEPS_KEPT = 42


def test_the_impoppable_copy_starts_with_the_chimps_plan():
    chimps, imp = G.ids(MAP_ID)
    a, b = G.load(chimps)[1], G.load(imp)[1]
    assert a["plan"][:GUIDE_STEPS_KEPT] == b["plan"][:GUIDE_STEPS_KEPT], "the copy's opening differs"
    assert a["hero"] == b["hero"]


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
