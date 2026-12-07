"""Dark Dungeons CHIMPS: ApexZ's Silas, no-ability guide, step by step.

Why
---
Dark Dungeons (Expert) had no CHIMPS guide build. strategies/maps/darkdungeons_chimps_guide.yaml follows
ApexZ "Full Auto Start" (https://www.youtube.com/watch?v=wqGrbHhDv3U, 2026-06-29; docs/chimps_map_guides.md,
"Dark Dungeons", Strategy 2) step by step with plan_first, and strategies/maps/darkdungeons_impoppable_guide.yaml is the same plan
transcribed for Impoppable (no Impoppable game of this map is won yet). Neither build was ever
played: the offline checks below hold them to the guide, not to a win rate (the headers carry the
replay ratings and their blind spots).

What is tested (the shared checks live in tests/guide_checks.py)
-------------------------------------------------------------------
  * the header names its sources and says "UNTESTED"; both files are plan_first, starter none,
    base_success 0.5;
  * the opening meets tools/opening_rule as the guide's own (GUIDE["Dark Dungeons"]);
  * the plan buys the guide's towers and tiers in the guide's order (GUIDE_ORDER);
  * round anchors on CHIMPS cash (pin_spots.buy_rounds, list prices): the four opening darts by 8, Dart1 0-3-0 by 12 and 0-3-2 by 24, the hero by 22 (the guide: 20), the exit spikes by 35, Ice1 4-1-0 by 50 (the guide wants it before the round-40 MOAB: the cash curve does not allow it) and Tack Zone by 81;
  * the `do: target` steps name towers the plan places (3 of them);
  * the pins: every tower has a legal, never-refused spot;
  * no tier the account cannot buy, no income tier CHIMPS skips;
  * tools/simulate_threats buys the whole plan on CHIMPS cash with no threat gap;
  * the plan is affordable by round 100;
  * the Impoppable file is the CHIMPS file's plan under its own id, mode and base_success.

Run: python tests/test_darkdungeons_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guide_checks as G  # noqa: E402

MAP = "Dark Dungeons"
CHIMPS, IMPOPPABLE = "darkdungeons_chimps_guide", "darkdungeons_impoppable_guide"
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = ["dart", "dart", "dart", "dart", "d1:0-1-0", "dart", "d1:0-2-0", "d1:0-3-0",
               "d2:0-1-0", "sub", "d2:0-2-0", "d2:0-3-0", "dart", "hero", "glue", "g1:0-1-0",
               "g1:1-1-0", "d1:0-3-2", "glue", "g2:1-0-0", "g2:2-0-0", "g1:2-1-0", "spike",
               "spike", "dart", "spike", "d4:3-0-0", "p1:0-0-2", "p1:1-0-3", "alchemist",
               "a1:2-0-0", "a1:3-0-0", "d4:3-0-2", "d7:3-0-2", "d4:4-0-2", "d7:4-0-2",
               "village", "v1:0-0-2", "p3:0-0-2", "p3:1-0-3", "village", "v2:0-0-2", "ice",
               "i1:4-1-0", "p3:1-0-4", "tack", "t1:2-0-3", "t1:2-0-4", "v2:3-0-2", "alchemist",
               "a2:3-2-0", "alchemist", "a3:3-0-0", "v1:2-0-2", "d6:4-0-2", "tack", "t2:2-0-2",
               "t2:2-0-4", "ice", "i2:4-1-0", "v1:3-0-2", "alchemist", "a4:3-2-0", "mermonkey",
               "m1:3-0-1", "t1:2-0-5", "i2:5-2-0", "a4:4-2-0", "glue", "g3:0-2-4", "i1:5-2-0",
               "mermonkey", "m2:3-0-1", "m2:4-0-1"]
# (tower id, "place" or the tiers reached, latest round) on CHIMPS cash
ANCHORS = [("d4", "place", 8), ("d1", "0-3-0", 12), ("d1", "0-3-2", 24), ("hero", "place", 22), ("g1", "1-1-0", 23), ("p1", "place", 31), ("i1", "4-1-0", 50), ("t1", "2-0-5", 81), ("i1", "5-2-0", 99)]
# towers the build leaves to the executor on purpose (see the header)
UNPINNED = ()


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
    G.target_steps_name_placed_towers(CHIMPS, 3)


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
