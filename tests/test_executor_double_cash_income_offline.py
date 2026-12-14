"""The executor's income projection counts the account's Double Cash.

Dark Dungeons Impoppable (loss case 20261214_070648, round 40): at round 36
the blimp ramp judged nm's $6,000 Sticky Bomb "cannot be paid before round
40" from $5,836 - cash $565 plus the round set's cash for rounds 36-39 at 1x.
The account has Double Cash, and the game paid about twice that. The ramp
gave the plan's turn away, an ace and the plan's later steps took the money,
and round 40's MOAB crossed the middle lane with no Sticky Bomb.
Run: python tests/test_executor_double_cash_income_offline.py (no game needed)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import strategy as S          # noqa: E402
from btd6bot import threats as TH          # noqa: E402

STICKY_BOMB = 6000          # nm 2-0-3 -> 2-0-4 on Impoppable (game log 07:05:08)
CASH_AT_36 = 565


def executor(mode, boosts):
    """An Executor with only what _pop_income_mult and _money_before read."""
    ex = S.Executor.__new__(S.Executor)
    ex.mode, ex.rules = mode, S.rules(mode)
    ex.account = SimpleNamespace(boosts=boosts) if boosts is not None else None
    ex.income_mult = ex._pop_income_mult()
    ex.round_set = TH.set_for_mode(mode)
    ex.cash_seen = CASH_AT_36
    ex.round_income = lambda r: TH.round_cash(ex.round_set, r) * ex.income_mult
    return ex


def test_double_cash_doubles_the_pop_income():
    assert executor("impoppable", {"double_cash": True}).income_mult == 2.0
    assert executor("half_cash", {"double_cash": True}).income_mult == 1.0     # half of twice
    assert executor("impoppable", {"double_cash": False}).income_mult == 1.0


def test_no_double_cash_where_the_game_switches_it_off_or_nothing_is_known():
    assert executor("chimps", {"double_cash": True}).income_mult == 1.0
    assert executor("impoppable", None).income_mult == 1.0        # no account
    assert executor("impoppable", {}).income_mult == 1.0          # boosts never read


def test_dark_dungeons_sticky_bomb_is_payable_before_round_40():
    """1x: $5,836 < $6,000 (what the live game logged); 2x: within reach."""
    assert executor("impoppable", {})._money_before(40, 36) < STICKY_BOMB
    assert executor("impoppable", {"double_cash": True})._money_before(40, 36) > STICKY_BOMB


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
