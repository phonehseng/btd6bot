"""In a mode with lives, a plan_first build's unreachable plan step also
yields to reinforce for a round rated under YIELD_DEEP_MARGIN (not only a
crisis under YIELD_MARGIN) when the bloons already got deep along the route.

#Ouch Half Cash (2026-12-13, loss cases 20261213_201952 and _211017): rounds
61-66 were rated 0.88-1.5, bloons reached 86-91% of the route, plan step b7
0-5-2 ($31,320) was out of reach and $7.5-8k sat idle; round 67 took all 100
lives. CHIMPS and one-life modes keep the narrow rule.
Run: python tests/test_plan_yield_deep_lives_offline.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_one_life_executor_offline import Fixed, bare_executor, tower  # noqa: E402


def ouch(mode="half_cash", weak=(0.88, 64)):
    """Round 61 of the #Ouch game: step b7 costs $31,320, round `weak[1]` is rated `weak[0]`."""
    margin, rnd = weak
    b7 = tower("b7", "buccaneer", [0, 4, 2])
    step = {"do": "upgrade", "id": "b7", "to": "0-5-2"}
    ex = bare_executor(mode, [b7], forecast=Fixed(3.0, {rnd: margin}),
                       strat={"plan_first": True, "plan": [step]})
    ex.plan, ex.idx = [step], 0
    ex._first_step_cost = lambda st: 31_320
    ex.income_until = lambda due, r: 2_000.0 * max(0, due - r)
    return ex


def test_deep_weak_round_in_a_lives_mode_yields():
    assert ouch().plan_first_yields(2_788, 61, deep=True)


def test_shallow_bloons_keep_the_plan_cash():
    assert not ouch().plan_first_yields(2_788, 61, deep=False)


def test_a_round_rated_safe_keeps_the_plan_cash():
    assert not ouch(weak=(1.49, 64)).plan_first_yields(2_788, 61, deep=True)


def test_chimps_and_one_life_keep_the_narrow_rule():
    assert not ouch("chimps").plan_first_yields(2_788, 61, deep=True)
    assert not ouch("impoppable").plan_first_yields(2_788, 61, deep=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ALL OK")
