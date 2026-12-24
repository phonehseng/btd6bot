"""The blimp ramp leaves a hold_behind step's cash alone unless it can close the gap.

Spillway Impoppable (2026-12-14 12:02, loss case 20261214_123819): the plan
held its cash for ac1's $19,200 Ground Zero (hold_behind), yet over rounds
91-93 the ramp spent about $10k on three 3-0-0 answer aces read at
0.6-0.8x, none of them closing the shortfall. Round 95 began with the
Ground Zero unbought and its ZOMGs and BFBs took the one life.
Executor._ramp_choices now offers only closing purchases while the plan's
current step holds its cash (Executor._plan_holds_cash)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import strategy as S  # noqa: E402

GROUND_ZERO = {"do": "upgrade", "id": "ac1", "to": "2-4-0", "hold_behind": True}

# round-92 options shaped like _dps_options: the answer ace the ramp bought
# (a part payment) and a dear tier 5 that would close the gap
ACE = {"desc": "new ace 3-0-0", "cost": 3_360, "gain": 3_500}
TIER5 = {"desc": "upgrade fp to 5-0-2", "cost": 54_960, "gain": 160_000}
SHORT = 138_300


def _ex(step):
    """A bare Executor whose plan's current step is `step`."""
    ex = S.Executor.__new__(S.Executor)
    ex.plan, ex.idx = [step], 0
    return ex


def test_a_hold_behind_step_holds_the_cash():
    assert _ex(GROUND_ZERO)._plan_holds_cash()
    assert not _ex({"do": "upgrade", "id": "ac1", "to": "2-4-0"})._plan_holds_cash()
    done = _ex(GROUND_ZERO)
    done.idx = 1
    assert not done._plan_holds_cash(), "a finished plan holds nothing"


def test_part_payments_wait_behind_the_held_step():
    ex = _ex(GROUND_ZERO)
    # without the hold the ace is worth starting at its rate and is bought
    # (checked with a bank where the ace's rate clearly adds a tenth)
    fits, rest = ex._ramp_choices([ACE, TIER5], SHORT, 50_000, holding=False)
    assert ACE in fits + rest
    fits, rest = ex._ramp_choices([ACE, TIER5], SHORT, 9_562, holding=True)
    assert fits == [] and rest == [], "nothing closes the gap: the cash stays with the Ground Zero"


def test_a_closing_purchase_still_goes_ahead():
    ex = _ex(GROUND_ZERO)
    fits, rest = ex._ramp_choices([ACE, TIER5], SHORT, 60_000, holding=True)
    assert fits == [TIER5] and rest == [TIER5]


if __name__ == "__main__":
    test_a_hold_behind_step_holds_the_cash()
    test_part_payments_wait_behind_the_held_step()
    test_a_closing_purchase_still_goes_ahead()
    print("all tests passed")
