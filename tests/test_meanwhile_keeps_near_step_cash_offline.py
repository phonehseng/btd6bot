"""A meanwhile purchase does not take the cash a nearly paid plan step needs.

Party Parade Impoppable (2026-12-13, loss case 20261213_222231, round 92):
the plan waited on snpc's Cripple MOAB (5-2-0, $38,400). During round 88 the
bank held $35,147 of it, and the meanwhile rule (Executor.buy_plan_step_behind)
spent $30,000 on pe1's Primary Expertise, a later step. The Cripple MOAB was
never bought, and round 92 leaked with $14,949 in hand. Checked offline, with
a game that charges real prices and a fixed income per round:
  * with the stalled step payable the round after its due one, a later step
    whose price would undo that is not bought meanwhile;
  * a cheap later step that leaves the stalled step payable is still bought;
  * when the stalled step is out of reach that round as well, the expensive
    later step is bought as before.
Run: python tests/test_meanwhile_keeps_near_step_cash_offline.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import strategy as S          # noqa: E402
from btd6bot import towers as T            # noqa: E402
from btd6bot.game import Placed            # noqa: E402
import simulate_threats as SIM             # noqa: E402

MODE = "impoppable"
FAMILY = S.PRICE_FAMILY[MODE]
ROUND = 88          # the round being played, as in the case
DUE = 89            # the stalled step cannot be paid before it
INCOME = 5_000      # income per round in the fake


def executor(plan, towers, cash, stalled_cost):
    """An Executor in a one-life game with `towers` standing, `plan` at its
    first step, that step out of reach before DUE, and INCOME a round."""
    g = SIM.CashGame(FAMILY)
    g.cash = cash
    for p in towers:
        g.towers[p.tid] = p
    ex = S.Executor(g, SIM.OpenModel(), {"id": "t", "modes": [MODE], "plan": plan, "answers": {}}, MODE,
                    SIM.full_account())
    ex._threat_tick = lambda cash, rnd: None
    ex.plan = [dict(s) for s in plan]
    ex.idx = 0
    ex.rules = dict(getattr(ex, "rules", None) or {}, one_life=True)
    stalled = ex.plan[0]
    ex.plan_step_out_of_reach = lambda cash, rnd: (stalled, stalled_cost, DUE)
    ex.income_until = lambda due_round, rnd: INCOME * (due_round - rnd)
    return g, ex


def plan_with(tower_to):
    return [
        {"do": "upgrade", "id": "big", "to": "5-0-0"},     # the stalled step
        {"do": "upgrade", "id": "d", "to": tower_to},
    ]


def dart_tier(path, tier):
    return T.upgrade_cost("dart", path, tier, FAMILY)


def test_a_price_that_undoes_the_next_round_is_not_bought():
    price = dart_tier(3, 4)
    cash = price + 1_000
    # payable at DUE + 1 from cash and two rounds of income, not from cash - price
    stalled_cost = cash + 2 * INCOME - price + 1
    d = Placed("d", "dart", 0.3, 0.3, [0, 0, 3])
    big = Placed("big", "sniper", 0.5, 0.5, [4, 0, 0])
    g, ex = executor(plan_with("0-0-4"), [big, d], cash, stalled_cost)
    assert ex.buy_plan_step_behind(cash, ROUND) is False
    assert d.tiers == [0, 0, 3], f"the stalled step keeps its cash, got {d.tiers}"


def test_a_cheap_step_that_leaves_it_payable_is_bought():
    price = dart_tier(1, 1)
    cash = 20_000
    stalled_cost = cash + 2 * INCOME - price - 1      # still payable at DUE + 1 after the buy
    d = Placed("d", "dart", 0.3, 0.3, [0, 0, 0])
    big = Placed("big", "sniper", 0.5, 0.5, [4, 0, 0])
    g, ex = executor(plan_with("1-0-0"), [big, d], cash, stalled_cost)
    assert ex.buy_plan_step_behind(cash, ROUND) is True
    assert d.tiers == [1, 0, 0], d.tiers


def test_far_out_of_reach_the_later_step_is_bought_as_before():
    price = dart_tier(3, 4)
    cash = price + 1_000
    stalled_cost = cash + 10 * INCOME       # not payable at DUE + 1 either way
    d = Placed("d", "dart", 0.3, 0.3, [0, 0, 3])
    big = Placed("big", "sniper", 0.5, 0.5, [4, 0, 0])
    g, ex = executor(plan_with("0-0-4"), [big, d], cash, stalled_cost)
    assert ex.buy_plan_step_behind(cash, ROUND) is True
    assert d.tiers == [0, 0, 4], d.tiers


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
