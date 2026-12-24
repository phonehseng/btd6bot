"""Last Resort Impoppable: rounds 70-80 hold on the top straight (round 76).

Why
---
Lost twice at round 76 on 2026-12-13 (loss cases 20261213_134220 and
20261213_152140, ~/.btd6bot_cache/losses). Round 76 is one of Last Resort's
top-straight rounds (round mod 4 = 0: the bloons never leave the top edge)
and sends 60 regrow ceramics. The late game (tools/impoppable_builds.py) had
put its round-70s money into the middle and bottom of the map (wizards,
druids, Maim MOAB snipers), so the board's damage on that lane was short:
the live forecast rated round 76 at 0.59-0.60 with $3.4k held for a $7.6k
Maim MOAB, and a yellow leaked 4 s after Play. The replay rated the build
0.73 there (and 78 at 0.60, 80 at 0.54).

The fix: a dart on the top-left cell beside the straight (dar1020, the only
cell left there) to Crossbow Master, then a Jungle druid, both ahead of
s4/s5's Maim MOAB.

What is tested
--------------
  * the round-76 board: the build replayed as the executor buys it (Double
    Cash, live map refusals, tools/impoppable_builds.rate) holds every round
    70-80 (1.23-4.36 when written; floor 1.1), round 76 itself over 2.0;
  * dar1020's Crossbow Master comes before s4's Maim MOAB, and without the
    dart the board is back under 1.0 at round 76 (it is the dart that holds).

Run: python tests/test_lastresort_imp_r76_offline.py (no game, about a minute).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

FLOOR_70_80 = 1.1
FLOOR_76 = 2.0


@lru_cache(maxsize=None)
def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / "lastresort_impoppable.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _rating():
    IB.use_live_maps()
    D.STATUS_RATING = True
    return IB.rate(_build(), rounds=set(range(60, 81)))


def test_rounds_70_to_80_hold():
    m = _rating()
    low = {r: round(m[r], 2) for r in range(70, 81) if m[r] < FLOOR_70_80}
    assert not low, low
    assert m[76] >= FLOOR_76, round(m[76], 2)


def test_top_straight_dart_before_the_maim():
    steps = [(s["do"], s["id"], s.get("to")) for s in _build()["plan"]]
    assert steps.index(("upgrade", "dar1020", "2-0-5")) < steps.index(("upgrade", "s4", "4-2-0"))


def test_steps_behind_the_crossbow_master_wait_for_their_round():
    """Round 78 was lost twice on 2026-12-14 (04:41 and 05:26): at round 67 the
    executor judged the $25.8k Crossbow Master unpayable before round 76 and
    bought every later step "meanwhile" (executor_plan_queue.buy_plan_step_behind,
    which skips steps whose `round` has not come). The bank never caught up,
    and round 78's ceramics leaked on the top straight. Every place/upgrade
    after the Crossbow Master up to round 80's steps must carry a round gate
    of 72 or later, so the cash is saved for the top-straight answer first.
    (s1 5-2-0 and the steps after it are left to the plan's own pace.)"""
    plan = _build()["plan"]
    steps = [(s["do"], s.get("id"), s.get("to")) for s in plan]
    xbow = steps.index(("upgrade", "dar1020", "2-0-5"))
    end = steps.index(("upgrade", "s1", "5-2-0"))
    ungated = [steps[i] for i in range(xbow + 1, end)
               if plan[i]["do"] in ("place", "upgrade") and (plan[i].get("round") or 0) < 72]
    assert not ungated, ungated


def test_round_63_top_edge_covered_before_it():
    """Round 63's ceramic rush also runs along the top edge (lost there
    2026-12-13 20:08, case 20261213_200820: replay 0.96, live forecast
    0.70-0.80 for six rounds). The top-straight dart (to 2-0-4) and the
    druid (to 0-3-1) are bought before s5's round-59 steps, which lifts
    rounds 63-64 over 1.0 (1.08 / 1.15 when written)."""
    steps = [(s["do"], s["id"], s.get("to")) for s in _build()["plan"]]
    s5 = steps.index(("upgrade", "s5", "2-2-0"))
    assert steps.index(("upgrade", "dar1020", "2-0-4")) < s5
    assert steps.index(("upgrade", "dru1019", "0-3-1")) < s5
    m = _rating()
    assert m[63] >= 1.05 and m[64] >= 1.05, (round(m[63], 2), round(m[64], 2))


def test_round_76_hangs_on_the_top_straight_dart():
    """Without dar1020 the same board is back under 1.0 at round 76 (0.87
    when written): the dart, not the later Maim MOABs, holds the lane."""
    b = _build()
    plan = [s for s in b["plan"] if s.get("id") != "dar1020"]
    m = IB.rate(dict(b, plan=plan), rounds={76})
    assert m[76] < 1.0, round(m[76], 2)


def test_round_63_third_jungle_druid():
    """Round 63 was lost again at 21:28 (case 20261213_212854) with dar1020
    and dru1019 bought by round 58: 122 ceramics and 75 leads, a blue leaked
    at the top-right exit with $1797 in hand; live forecast 0.91. No free
    cell of a non-global tower reaches the top lanes, so the answer is a
    third Jungle druid (vines are global) before s5's round-59 steps, paid
    for by moving dar1010 and dart2's 1-0-3/1-0-4 after round 64.
    Replay 63 1.08 -> 1.19; rounds 60-80 all >= 1.15 when written.

    The floor is 1.12 since dar1020's pin moved to the cell the game accepts
    (2026-12-14, case 20261214_062516): the old pin, rated 1.15 at round 64,
    was a cell the live game refused in every game, so its rating was never
    played; the accepted cell rates 63 at 1.18 and 64 at 1.13."""
    steps = [(s["do"], s["id"], s.get("to")) for s in _build()["plan"]]
    s5 = steps.index(("upgrade", "s5", "2-2-0"))
    assert steps.index(("upgrade", "dru1021", "0-3-1")) < s5
    assert steps.index(("place", "dar1010", None)) > steps.index(("upgrade", "s3", "2-3-0"))
    m = _rating()
    low = {r: round(m[r], 2) for r in range(60, 81) if m[r] < 1.12}
    assert not low, low


def test_top_straight_dart_pinned_on_the_accepted_cell():
    """Round 63 lost again 2026-12-14 06:25 (case 20261214_062516): dar1020's
    pin [0.061, 0.334], between s1 and n1, was refused in all five games
    played on it. The game took the dart at [0.056, 0.359] both times the bot
    tried that cell (21:26 on 2026-12-13, 04:32 on 2026-12-14); in the other
    three games the bot gave up after two refusals and stood it mid-map with
    0 pops, leaving the top straight to the snipers. The pin must be the cell
    the game accepted, and still pass the live executor's reach floor."""
    import guide_checks as G
    import pin_reach
    import pin_spots
    place = next(s for s in _build()["plan"] if s.get("do") == "place" and s.get("id") == "dar1020")
    assert place["at"] == [0.056, 0.359], place["at"]
    G.ML.DATA = pin_spots.live_maps_dir()
    assert "dar1020" not in pin_reach.under_floor(_build(), "impoppable")


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
