"""The income the model plans with matches the income live games logged.

Why (2026-12-12): a replay of Workshop Impoppable matched one live forecast
best at x1.5 income, which suggested Double Cash pays less than double.
tools/income_check.py measured the journals instead: x2.00 in Impoppable,
Medium and Hard with Double Cash, x1.00 in Half Cash with it and in CHIMPS,
in every ten-round band - so the model's x2 stays, and these tests keep the
measurement and the model in step.
Offline: synthetic journals. Run: python tests/test_income_multiplier_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import income_check as IC  # noqa: E402
import optimize_builds as OB  # noqa: E402

BASE = {6: 163.0, 7: 182.0, 8: 200.0}


def _game(mode="impoppable", double_cash=True, hero="quincy", mult=2.0, extra=()):
    """A journal of rounds 6-8 whose cash grows `mult` times the base cash,
    with 100 spent in round 6."""
    ev = [{"ev": "game_start", "mode": mode, "double_cash": double_cash, "hero": hero, "round_set": "standard"},
          {"ev": "round", "rnd": 6, "cash": 500, "towers": []},
          {"ev": "place", "rnd": 6, "kind": "dart", "cost": 100}]
    ev += list(extra)
    cash = 500 + BASE[6] * mult - 100
    ev.append({"ev": "round", "rnd": 7, "cash": cash, "towers": []})
    ev.append({"ev": "round", "rnd": 8, "cash": cash + BASE[7] * mult, "towers": []})
    return ev


def _base(round_set, rnd):
    return BASE.get(rnd)


def test_spending_is_added_back():
    assert IC.round_incomes(_game()) == [(6, 326.0), (7, 364.0)]


def test_measure_groups_by_mode_and_double_cash():
    m = IC.measure([_game(), _game("half_cash", mult=1.0)], _base)
    assert m[("impoppable", True)][1] == [2.0, 2.0]
    assert m[("half_cash", True)][1] == [1.0, 1.0]


def test_sales_leaks_and_income_boards_are_left_out():
    assert IC.round_incomes(_game(extra=[{"ev": "sell", "rnd": 6}]))[0][0] == 7
    assert IC.round_incomes(_game(extra=[{"ev": "leak", "rnd": 6}]))[0][0] == 7
    benjamin = _game(hero="benjamin", extra=[{"ev": "place", "rnd": 6, "kind": "hero", "cost": 0}])
    assert IC.round_incomes(benjamin) == []
    farm = _game()
    farm[1]["towers"] = [["f1", "farm", "0-0-0", 1250, None]]
    assert IC.round_incomes(farm)[0][0] == 7


def test_income_towers():
    assert IC.earns_besides_pops("druid", (0, 3, 0))
    assert not IC.earns_besides_pops("druid", (1, 2, 0))
    assert IC.earns_besides_pops("buccaneer", (0, 0, 3))
    assert IC.earns_besides_pops("alchemist", (4, 0, 0))
    assert not IC.earns_besides_pops("ninja", (4, 0, 0))


def test_model_multipliers_are_the_measured_ones():
    """The live journals: Double Cash x2 everywhere it pays, Half Cash
    halving it, CHIMPS none of it."""
    dc = {"double_cash": True}
    assert OB.economy("impoppable", dc).cash_mult == 2.0
    assert OB.economy("hard", dc).cash_mult == 2.0
    assert OB.economy("half_cash", dc).cash_mult == 1.0
    assert OB.economy("chimps", dc).cash_mult == 1.0
    assert OB.economy("impoppable").cash_mult == 1.0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
