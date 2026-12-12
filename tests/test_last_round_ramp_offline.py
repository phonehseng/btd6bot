"""The blimp ramp spends the bank on the round that ends the game.

Party Parade Impoppable (2026-12-12 00:06, loss case 20261212_000658):
round 87's four ZOMGs were rated 0.5x, the best buy per dollar (an ace to
5-0-0, $54,960) cost a little more than the $50,971 in hand, and the ramp
bought nothing - the ZOMGs took the one life with $51k banked. With one
life and the blimps this round or the next, the best affordable option now
goes ahead when the whole bank at its rate adds a tenth of the shortfall."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import strategy as S  # noqa: E402


def _ex(one_life=True):
    ex = S.Executor.__new__(S.Executor)
    ex.rules = {"one_life": one_life}
    return ex


# the round-87 options, shaped like _dps_options: the ace 5-0-0 the bank
# missed, and two cheaper buys the bank could pay
OPTS = [
    {"desc": "upgrade ans_blimps_ace to 5-0-0", "cost": 54_960, "gain": 22_624},
    {"desc": "upgrade sniper1 to 2-0-4", "cost": 18_000, "gain": 6_500},
    {"desc": "new ace 3-0-0", "cost": 3_360, "gain": 900},
]
SHORT = 92_322


def test_round_87_bank_buys_the_best_affordable_option():
    pick = _ex()._last_round_buy(OPTS, 50_971, 87, 87, SHORT)
    assert pick is not None and pick["desc"] == "upgrade sniper1 to 2-0-4"
    assert _ex()._last_round_buy(OPTS, 50_971, 86, 87, SHORT) is not None, "one round off"


def test_lives_far_or_hopeless_rounds_keep_the_cash():
    assert _ex(one_life=False)._last_round_buy(OPTS, 50_971, 87, 87, SHORT) is None, "a mode with lives"
    assert _ex()._last_round_buy(OPTS, 50_971, 85, 87, SHORT) is None, "two rounds off: time to save"
    assert _ex()._last_round_buy(OPTS, 2_000, 87, 87, SHORT) is None, "nothing affordable"
    # a bank that cannot add a tenth of the shortfall at the best rate
    assert _ex()._last_round_buy(OPTS, 4_000, 87, 87, SHORT) is None


if __name__ == "__main__":
    test_round_87_bank_buys_the_best_affordable_option()
    test_lives_far_or_hopeless_rounds_keep_the_cash()
    print("all tests passed")
