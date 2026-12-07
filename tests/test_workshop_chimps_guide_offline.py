"""Workshop CHIMPS: OneEyedDeacon's no-ability Sauda guide, step by step.

Why
---
Workshop (Expert) had no CHIMPS guide build. strategies/maps/workshop_chimps_guide.yaml follows
OneEyedDeacon, "Easiest Workshop Chimps w/ NO ABILITIES" (v53.2, https://www.youtube.com/watch?v=e2jZofvcaNQ;
docs/chimps_map_guides.md, "Workshop", Strategy 1; ApexZ's "Full Auto Start" copy of it is
https://www.youtube.com/watch?v=J5pN-jskVLo) step by step with plan_first, and strategies/maps/workshop_impoppable_guide.yaml is the same plan
transcribed for Impoppable (no Impoppable game of this map is won yet). Neither build was ever
played: the offline checks below hold them to the guide, not to a win rate (the headers carry the
replay ratings and their blind spots).

What is tested (the shared checks live in tests/guide_checks.py)
-------------------------------------------------------------------
  * the header names its sources and says "UNTESTED"; both files are plan_first, starter none,
    base_success 0.5;
  * the opening meets tools/opening_rule as the guide's own (GUIDE["Workshop"]);
  * the plan buys the guide's towers and tiers in the guide's order (GUIDE_ORDER);
  * round anchors on CHIMPS cash (pin_spots.buy_rounds, list prices): the four darts by 8, the druid by 10, Spike1 by 14, Sauda by 17 and every later anchor the guide gives (Perma-Spike 80, Ice 5-2-0 97);
  * the `do: target` steps name towers the plan places (0 of them);
  * the pins: legal, never refused; no cell of the bot's Workshop model both is legal and was never refused for Sauda beside the line (the model's single horizontal route), so the hero is left to the executor and the header says so (needs-live-check);
  * no tier the account cannot buy, no income tier CHIMPS skips;
  * tools/simulate_threats buys the whole plan on CHIMPS cash with no threat gap;
  * the plan is affordable by round 100;
  * the Impoppable file is the CHIMPS file's plan under its own id, mode and base_success.

Run: python tests/test_workshop_chimps_guide_offline.py (no game).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guide_checks as G  # noqa: E402

MAP = "Workshop"
CHIMPS, IMPOPPABLE = "workshop_chimps_guide", "workshop_impoppable_guide"
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = ["dart", "dart", "dart", "dart", "druid", "spike", "hero", "p1:0-0-1", "p1:0-0-2",
               "p1:1-0-2", "d1:0-1-0", "d1:1-1-0", "d1:1-2-0", "d1:1-3-0", "village",
               "v1:0-0-2", "p1:1-0-3", "alchemist", "a1:2-0-0", "a1:3-0-0", "p1:1-0-4",
               "a1:4-0-0", "a1:4-2-0", "v1:2-0-2", "spike", "p2:3-0-0", "p2:3-2-0", "village",
               "v2:3-0-2", "v2:4-0-2", "tack", "t1:2-0-3", "t1:2-0-4", "p2:4-2-0", "glue",
               "g1:0-0-3", "p1:2-0-5", "ice", "i1:4-1-0", "alchemist", "a2:4-0-0", "t1:2-0-5",
               "a2:4-2-0", "g1:0-2-4", "i1:5-2-0"]
# (tower id, "place" or the tiers reached, latest round) on CHIMPS cash
ANCHORS = [("x4", "place", 8), ("d1", "place", 10), ("p1", "place", 14), ("hero", "place", 17), ("p1", "1-0-2", 22), ("d1", "1-3-0", 29), ("p1", "2-0-5", 80), ("i1", "5-2-0", 97)]
# towers the build leaves to the executor on purpose (see the header)
UNPINNED = ('hero',)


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
