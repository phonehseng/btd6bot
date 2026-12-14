"""Spillway Impoppable, round 95: the Ground Zero keeps its cash (2026-12-14).

Why
---
Loss 20261214_123819 lost round 95 with $16,139 unspent. The plan was bought
up to cm1's Cripple MOAB by round 89 and then waited on ac1 -> 2-4-0, the
$19,200 Ground Zero. At round 93 Executor.buy_plan_step_behind judged it out
of reach before round 94 and bought the cheaper steps behind it "meanwhile":
ac2 to 2-3-0 and sniper5 up to 4-0-2, about $13,000. Round 94 then began with
$1,345, the Ground Zero still was not paid by round 95, and that round's
fortified ZOMGs and BFBs leaked (the live damage model rated it 0.28).

The offline replay (tools/impoppable_builds.py rate) never buys past a step
that waits for cash, and it rates round 95 0.56 with the Ground Zero and 0.38
without it at 2.0x income. So the step is marked `hold_behind: true`: while
it waits, nothing behind it is bought, and the live game buys the plan in the
order the replay rated.

Run: python tests/test_spillway_r95_hold_ground_zero_offline.py"""
import copy
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

SID = "spillway_impoppable"
GROUND_ZERO = ("ac1", "2-4-0")
INCOME = 2.0          # about what the live games reach on this map
ROUND = 95


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def _rate(build):
    b = copy.deepcopy(build)
    b["optimizer"] = {"scenario": {"income_multiplier": INCOME}}
    return IB.rate(b, rounds={ROUND})[ROUND]


def test_ground_zero_holds_the_cash_behind_it():
    step = next(st for st in _build()["plan"] if (st.get("id"), st.get("to")) == GROUND_ZERO)
    assert step.get("hold_behind") is True, step


def test_ground_zero_lifts_round_95():
    """The step the flag protects must be worth protecting: without it the
    replayed round 95 is clearly weaker (0.56 -> 0.38 when written)."""
    IB.use_live_maps()
    D.STATUS_RATING = True
    build = _build()
    without = copy.deepcopy(build)
    without["plan"] = [st for st in build["plan"] if (st.get("id"), st.get("to")) != GROUND_ZERO]
    with_gz, without_gz = _rate(build), _rate(without)
    assert with_gz >= 0.5 and with_gz - without_gz >= 0.1, (with_gz, without_gz)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
