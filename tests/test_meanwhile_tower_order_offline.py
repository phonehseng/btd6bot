"""A tower's later plan step is not bought "meanwhile" ahead of its earlier one.

Midnight Mansion Impoppable (2026-12-14, loss cases 20261214_005410 and
20261214_065426): while the plan waited on n2's Sticky Bomb, the meanwhile
rule (Executor.buy_plan_step_behind) bought bonus_dart's top tier for step 47
(-> 2-0-4) before steps 32-33 (-> 1-0-3, 1-0-4). Those earlier steps later
came back "skip" and the Crossbow Master was never bought. Checked offline,
with a game that charges real prices:
  * with step "d -> 1-0-3" still open, step "d -> 2-0-4" is not bought
    meanwhile even though the cash pays its next (top) tier;
  * once the tower has reached the earlier step, the later one is bought;
  * a later step for another tower is still bought meanwhile.
Run: python tests/test_meanwhile_tower_order_offline.py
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


def executor(plan, towers, cash):
    """An Executor in a one-life game with `towers` standing, `plan` at its
    first step, and that first step out of reach (as in the case)."""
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
    ex.plan_step_out_of_reach = lambda cash, rnd: (stalled, 999_999, 90)
    return g, ex


PLAN = [
    {"do": "upgrade", "id": "big", "to": "0-0-5"},     # the stalled step
    {"do": "upgrade", "id": "d", "to": "1-0-3"},
    {"do": "upgrade", "id": "d", "to": "2-0-4"},
]


def top_tier_2():
    return T.upgrade_cost("dart", 1, 2, FAMILY)


def bottom_tier_3():
    return T.upgrade_cost("dart", 3, 3, FAMILY)


def test_the_later_step_waits_for_the_earlier_one():
    cash = top_tier_2() + 10
    assert cash < bottom_tier_3(), "the case: the cash pays the top tier, not the bottom one"
    d = Placed("d", "dart", 0.3, 0.3, [1, 0, 2])
    big = Placed("big", "ninja", 0.5, 0.5, [0, 0, 0])
    g, ex = executor(PLAN, [big, d], cash)
    assert ex.buy_plan_step_behind(cash, 16) is False
    assert d.tiers == [1, 0, 2], f"no tier bought out of the tower's order, got {d.tiers}"


def test_the_later_step_is_bought_once_the_earlier_one_is_reached():
    cash = top_tier_2() + 10
    d = Placed("d", "dart", 0.3, 0.3, [1, 0, 3])
    big = Placed("big", "ninja", 0.5, 0.5, [0, 0, 0])
    g, ex = executor(PLAN, [big, d], cash)
    assert ex.buy_plan_step_behind(cash, 16) is True
    assert d.tiers == [2, 0, 3], d.tiers


def test_another_towers_later_step_is_still_bought():
    plan = PLAN + [{"do": "upgrade", "id": "e", "to": "1-0-0"}]
    cash = T.upgrade_cost("dart", 1, 1, FAMILY) + 10
    assert cash < bottom_tier_3()
    d = Placed("d", "dart", 0.3, 0.3, [1, 0, 2])
    e = Placed("e", "dart", 0.6, 0.6, [0, 0, 0])
    big = Placed("big", "ninja", 0.5, 0.5, [0, 0, 0])
    g, ex = executor(plan, [big, d, e], cash)
    assert ex.buy_plan_step_behind(cash, 16) is True
    assert d.tiers == [1, 0, 2] and e.tiers == [1, 0, 0], (d.tiers, e.tiers)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
