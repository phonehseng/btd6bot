"""Glacial Trail CHIMPS: G-Horizon's written Silas + Ice + Perma-Spike guide, step by step.

Why
---
Glacial Trail (Expert) had no CHIMPS guide build. strategies/maps/glacialtrail_chimps_guide.yaml follows
G-Horizon (Update 53, https://www.youtube.com/watch?v=Hv8M3AOfwS0; ApexZ's "Full Auto Start" runs the same route:
https://www.youtube.com/watch?v=L7JnwJOokNc; docs/chimps_map_guides.md, "Glacial Trail", Strategy 1) step by step with plan_first, and strategies/maps/glacialtrail_impoppable_guide.yaml is the same plan
transcribed for Impoppable (no Impoppable game of this map is won yet). Neither build was ever
played: the offline checks below hold them to the guide, not to a win rate (the headers carry the
replay ratings and their blind spots).

What is tested (the shared checks live in tests/guide_checks.py)
-------------------------------------------------------------------
  * the header names its sources and says "UNTESTED"; both files are plan_first, starter none,
    base_success 0.5;
  * the opening meets tools/opening_rule as the guide's own (GUIDE["Glacial Trail"]);
  * the plan buys the guide's towers and tiers in the guide's order (GUIDE_ORDER);
  * round anchors on CHIMPS cash (pin_spots.buy_rounds, list prices): the hero by 13, Ice1 by 15, the first spike by 20 (the guide: 22), Perma-Spike by 65, Super Brittle by 80 (the guide's own round) and Carpet of Spikes by 97 (the guide: 95);
  * the `do: target` steps name towers the plan places (0 of them);
  * the pins: legal, never refused; the bot's model of Glacial Trail has almost no ground beside the track (only Floor2 and Floor4 reach a lane):
the ninja, two ice monkeys and both spikes are left to the executor's choice, and the header says so (needs-live-check);
  * no tier the account cannot buy, no income tier CHIMPS skips;
  * tools/simulate_threats buys the whole plan on CHIMPS cash with no threat gap;
  * the plan is affordable by round 100;
  * the Impoppable file is the CHIMPS file's plan under its own id, mode and base_success.

Run: python tests/test_glacialtrail_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guide_checks as G  # noqa: E402

MAP = "Glacial Trail"
CHIMPS, IMPOPPABLE = "glacialtrail_chimps_guide", "glacialtrail_impoppable_guide"
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = ["dart", "ninja", "n1:1-0-0", "hero", "ice", "ice", "spike", "p1:0-0-2",
               "p1:0-0-3", "p1:1-0-3", "p1:2-0-3", "ice", "p1:2-0-4", "i1:3-1-0", "i3:0-1-3",
               "i2:0-1-3", "i3:0-1-4", "i2:0-1-4", "i1:4-1-0", "p1:2-0-5", "i1:5-2-0",
               "i2:0-2-4", "i3:0-2-4", "spike", "p2:2-4-0", "p2:2-5-0"]
# (tower id, "place" or the tiers reached, latest round) on CHIMPS cash
ANCHORS = [("hero", "place", 13), ("i1", "place", 15), ("p1", "place", 20), ("p1", "2-0-3", 31), ("i1", "4-1-0", 49), ("p1", "2-0-5", 65), ("i1", "5-2-0", 80), ("p2", "2-5-0", 97)]
# towers the build leaves to the executor on purpose (see the header)
UNPINNED = ('n1', 'i2', 'i3', 'p1', 'p2')


def test_the_headers_name_their_sources():
    G.header_names_its_sources(CHIMPS)
    G.header_names_its_sources(IMPOPPABLE)


def test_both_files_are_untested_plan_first_builds():
    G.is_an_untested_plan_first_build(CHIMPS, MAP, "chimps")
    G.is_an_untested_plan_first_build(IMPOPPABLE, MAP, "impoppable")


def test_the_opening_is_the_guides_own():
    G.opening_is_the_guides_own(CHIMPS)
    G.opening_is_the_guides_own(IMPOPPABLE)


def test_the_plan_is_the_guides_order():
    G.plan_is_the_guides_order(CHIMPS, GUIDE_ORDER)


def test_the_guides_round_anchors_are_met():
    G.round_anchors_are_met(CHIMPS, ANCHORS)


def test_target_steps_name_placed_towers():
    G.target_steps_name_placed_towers(CHIMPS, 0)


def test_pins_are_legal_and_never_refused():
    G.pins_are_legal_and_never_refused(CHIMPS, UNPINNED)
    G.pins_are_legal_and_never_refused(IMPOPPABLE, UNPINNED)


def test_no_locked_or_income_tier():
    G.no_locked_or_income_tier(CHIMPS)


def test_the_threat_simulation_buys_the_plan():
    G.threat_simulation_buys_the_plan(CHIMPS)


def test_the_plan_is_affordable_by_round_100():
    G.plan_is_affordable_by_round_100(CHIMPS)


def test_the_impoppable_copy_is_the_same_plan():
    G.impoppable_copy_is_the_same_plan(CHIMPS, IMPOPPABLE)


if __name__ == "__main__":
    G.run_all(globals())
