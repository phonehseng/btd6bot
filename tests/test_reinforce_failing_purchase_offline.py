"""Offline checks: a purchase that keeps failing is set aside, so the cash
goes to the next-best one instead of idling.

Flooded Valley and Geared Impoppable (2026-12-09) ended round 95 with
$17-20k unspent: "heli3 4-1-0 did not go through (wait)" came back every
two seconds, and being the dearest upgrade it was picked again each time.
Run: python tests/test_reinforce_failing_purchase_offline.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import reinforce as R  # noqa: E402
from test_reinforce_offline import ToyEx, ToyForecast  # noqa: E402


class FailingEx(ToyEx):
    """try_step refuses the $2,000 upgrade (to 0-1-0) with 'wait'."""

    def try_step(self, step, cash, rnd):
        self.bought.append(step)
        return "wait" if step.get("to") == "0-1-0" else "bought"


def tries_of_dear(ex):
    return sum(1 for s in ex.bought if s.get("to") == "0-1-0")


def test_three_failures_set_the_purchase_aside_for_the_round():
    ex = FailingEx()
    for _ in range(R.MAX_PURCHASE_FAILS):
        assert R.buy_best(ex, ToyForecast(), 5000, 37, 80) == "failed"
    assert tries_of_dear(ex) == R.MAX_PURCHASE_FAILS
    # the same round: the dear upgrade is no longer offered, the cheap one is
    assert R.buy_best(ex, ToyForecast(), 5000, 37, 80) != "failed"
    assert tries_of_dear(ex) == R.MAX_PURCHASE_FAILS
    assert ex.bought[-1].get("to") == "1-0-0"


def test_the_next_round_tries_again_then_the_game_long_skip():
    ex = FailingEx()
    for rnd in (37, 38):
        for _ in range(R.MAX_PURCHASE_FAILS):
            R.buy_best(ex, ToyForecast(), 5000, rnd, 80)
    tried = tries_of_dear(ex)
    assert tried == 2 * R.MAX_PURCHASE_FAILS
    # set aside for the game now: later rounds never try it
    R.buy_best(ex, ToyForecast(), 5000, 50, 80)
    assert tries_of_dear(ex) == tried


def test_a_success_clears_the_count():
    ex = FailingEx()
    R.buy_best(ex, ToyForecast(), 5000, 37, 80)
    R.buy_best(ex, ToyForecast(), 5000, 37, 80)
    ex.try_step = lambda step, cash, rnd: "bought"
    R.buy_best(ex, ToyForecast(), 5000, 37, 80)
    assert not ex.purchase_fails


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
