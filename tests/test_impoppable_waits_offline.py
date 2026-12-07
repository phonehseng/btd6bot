"""tools/impoppable_builds.py waits lists where a plan_first build waits on
one step through several blimp rounds.

Why
---
While a plan_first build waits for a step it cannot pay before a blimp
round, and the blimp check reads that round short, the executor gives the
plan's turn away and buys off-plan blimp damage
(Executor._plan_first_gives_up_ramp). The build replay buys strictly in
order and never sees those buys, so a long wait is where a build's rating
and its live game part. Chutes Impoppable (loss case 20261206_094333,
round 94): the plan waited from round 71 for a $60,000 Wizard Lord Phoenix
while about $100,000 went off plan; the replay had the Phoenix by round 72.

Run: python tests/test_impoppable_waits_offline.py
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import optimize_builds as O  # noqa: E402
from btd6bot import threats as TH  # noqa: E402

# A cheap dart, then a Plasma Monkey Fan Club that takes many rounds to save for.
BUILD = {
    "map": "Monkey Meadow",
    "hero": "quincy",
    "plan_first": True,
    "plan": [
        {"do": "place", "id": "d1", "kind": "dart", "at": [0.3, 0.5]},
        {"do": "upgrade", "id": "d1", "to": "0-0-2"},
        {"do": "upgrade", "id": "d1", "to": "0-0-5"},
    ],
}


def _blimp_rounds(first, end):
    return len([r for r in range(first, end) if TH.round_blimp_load("standard", r)])


def test_replay_records_the_round_each_step_was_bought():
    bought = {}
    plan = {**BUILD, "modes": ["impoppable"], "optimizer": {"scenario": IB.SCENARIO}}
    O.replay_plan(plan, rounds=set(), live_sight=True, bought=bought)
    assert sorted(bought) == [0, 1, 2], bought
    assert bought[0] <= bought[1] <= bought[2], bought
    assert bought[2] > bought[1], "the tier-5 upgrade should take rounds of saving"


def test_waits_counts_the_blimp_rounds_between_turn_and_purchase():
    rows = IB.waits(BUILD, min_blimp_rounds=0)
    assert [i for i, *_ in rows] == [0, 1, 2], rows
    for i, _st, became, got, passed in rows:
        assert passed == _blimp_rounds(became, got), (i, became, got, passed)
    # each step becomes the plan's next step when the one before is bought
    assert rows[2][2] == rows[1][3], rows


def test_waits_leaves_out_short_waits():
    every = IB.waits(BUILD, min_blimp_rounds=0)
    most = max(passed for *_, passed in every)
    assert IB.waits(BUILD, min_blimp_rounds=most + 1) == []
    assert all(passed >= most for *_, passed in IB.waits(BUILD, min_blimp_rounds=most))


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
