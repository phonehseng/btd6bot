"""Josh's Constant (one Spike Factory, >= $40,870, in an Expert CHIMPS win)
and 2TC (two towers ever bought in a CHIMPS win): the constraints that
make them expressible.

Checked offline (fake game, no clicks):
* validate: `min_spend_one_tower` needs the tower's final tiers to cost at
  least the amount at the mode's table prices, `keep_out_of_discount`
  refuses any step that gives a village a discount tier;
* the executor never buys a village a discount tier in such a game (its
  own surplus/reinforce buys included) and logs what it paid for the
  tower; Placed.spent adds up to the table price at full price;
* ach_joshs_constant validates, ends sp1 at 2-0-5 ($40,880 at CHIMPS
  prices: $10 over) and keeps chimps_sub_druid_water's plan; it is held
  only by its damage-model check (its YAML says why);
* 2TC: with max_towers_purchased no third tower is ever bought - plan,
  fill, panic, starter (Match._no_starter), a dead tower's stand-in
  (Executor._redirect_dead_upgrade); ach_2tc stays off for its model margin.
Run: python tests/test_spend_constraint_offline.py (also collectable by pytest)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_achievement_strats_offline as F   # noqa: E402  (fakes)
from btd6bot import strategy as S             # noqa: E402
from btd6bot import towers as T               # noqa: E402

logging.disable(logging.CRITICAL)


def josh_like(**cons):
    return {"id": "x", "achievement": "X", "modes": ["chimps"], "map": "Dark Castle",
            "constraints": dict({"min_spend_one_tower": {"id": "sp1", "amount": 40870},
                                 "keep_out_of_discount": {"id": "sp1"},
                                 "no_default_panic": True}, **cons),
            "plan": [{"do": "place", "id": "d1", "kind": "dart"},
                     {"do": "place", "id": "v1", "kind": "village"},
                     {"do": "upgrade", "id": "v1", "to": "2-2-0"},
                     {"do": "place", "id": "sp1", "kind": "spike"},
                     {"do": "upgrade", "id": "sp1", "to": "2-0-5"}]}


def test_price_line_is_ten_dollars_under_a_full_price_perma_spike():
    assert T.total_cost("spike", (2, 0, 5), "hard") == 40880
    assert T.total_cost("spike", (0, 2, 5), "hard") == 40880
    assert T.total_cost("spike", (2, 0, 4), "hard") < 40870


def test_validate_spend_and_discount():
    assert S.validate(josh_like()) == [] and S.readiness(josh_like()) == []
    low = josh_like()
    low["plan"][-1]["to"] = "2-0-4"
    assert any("under $40,870" in p for p in S.validate(low)), S.validate(low)
    disc = josh_like()
    disc["plan"][2]["to"] = "2-0-2"           # Monkey Commerce: a discount village
    assert any("discount tier" in p for p in S.validate(disc)), S.validate(disc)
    missing = josh_like(min_spend_one_tower={"id": "zz", "amount": 40870})
    assert any("zz is never placed" in p for p in S.validate(missing))
    assert any("must name the tower" in p for p in S.validate(josh_like(keep_out_of_discount=True)))


def test_executor_refuses_discount_tiers_and_logs_the_spend():
    def village_after(strat, to):
        g = F.FakeGame()
        # Hard: the same prices as CHIMPS, but nothing filtered as income
        ex = S.Executor(g, F.FakeModel(), strat, "hard", F.full_account())
        g.towers["v1"] = F.Placed("v1", "village", 0.5, 0.5)
        g.towers["v1"].tiers = [2, 0, 0]
        for _ in range(3):           # surplus / reinforce ask with a plain upgrade step
            ex.try_step({"do": "upgrade", "id": "v1", "to": to}, 10 ** 6, 30)
        return g.towers["v1"].tiers, ex
    tiers, ex = village_after(josh_like(), "2-0-2")
    assert tiers == [2, 0, 0], tiers                      # Monkey Business never bought
    tiers, _ = village_after(josh_like(), "2-3-0")
    assert tiers == [2, 3, 0], tiers                      # MIB is no discount: bought
    tiers, _ = village_after(dict(josh_like(), constraints={}), "2-0-2")
    assert tiers == [2, 0, 2], tiers                      # without the constraint: bought
    assert S._gives_discount("village", (0, 0, 1)) and not S._gives_discount("village", (2, 3, 0))
    # the spend note: what was paid, against the table and the goal
    seen = []
    ex.c = S.constraints(josh_like())
    p = NS(tid="sp1", kind="spike", tiers=[2, 0, 5], spent=40880, crosspath="2-0-5")
    # _note_spend lives in an executor_*.py mixin: patch the `log` that module reads
    SM = type(ex)._note_spend.__globals__
    old = SM["log"]
    SM["log"] = NS(info=lambda *a: seen.append(("info", a[0] % a[1:])),
                warning=lambda *a: seen.append(("warning", a[0] % a[1:])))
    try:
        ex._note_spend(p, (2, 0, 5))
        p.spent = 36000                                # a discounted base or tier
        ex._note_spend(p, (2, 0, 5))
    finally:
        SM["log"] = old
    texts = [t for _, t in seen]
    assert any("spend goal reached: $40,880 of $40,870" in t for t in texts), texts
    assert ("warning", "sp1 spend goal NOT reached: $36,000 of $40,870") in seen, seen


def test_joshs_constant_build():
    strats = S.load_all()
    a = strats["ach_joshs_constant"]
    assert S.validate(a) == [] and a["map"] == "Dark Castle" and a["modes"] == ["chimps"]
    # every constraint is enforced now: the one reason left is the build's
    # damage-model check on Dark Castle CHIMPS (see the YAML)
    assert not a["bot_ready"] and a["bot_ready_reasons"] == [a["bot_ready_reason"]], a["bot_ready_reasons"]
    assert "damage model" in a["bot_ready_reason"]
    base = strats["chimps_sub_druid_water"]
    assert a["plan"] == base["plan"] and a["fill"] == base["fill"] and a["answers"] == base["answers"]
    final = [st["to"] for st in a["plan"] if st.get("id") == "sp1" and st.get("do") == "upgrade"][-1]
    assert T.total_cost("spike", S.parse_cross(final), "hard") >= 40870


# -- 2TC -------------------------------------------------------------------------------
def capped(**extra):
    return dict({"id": "x", "achievement": "X", "modes": ["chimps"],
                 "constraints": {"max_towers_purchased": 2, "place_hero": False,
                                 "no_default_panic": True, "no_answers": True},
                 "plan": [{"do": "place", "id": "bo1", "kind": "boomerang"},
                          {"do": "upgrade", "id": "bo1", "to": "2-0-2"},
                          {"do": "place", "id": "dg1", "kind": "dartling"},
                          {"do": "upgrade", "id": "dg1", "to": "1-3-0"}],
                 "fill": [{"do": "place", "kind": "dart", "max": 4}],
                 "panic": [{"do": "place", "kind": "tack"}]}, **extra)


def test_two_towers_ever_whatever_asks_for_a_third():
    g, ex = F.run(capped(), "chimps", hero="quincy", account=F.full_account(), rounds=range(6, 60))
    assert g.placed == ["boomerang", "dartling"], g.placed
    assert ex.at_tower_cap()
    # a tower read as dead gets no stand-in: the cap would refuse it and its
    # upgrades would wait on it forever
    assert ex._redirect_dead_upgrade({"do": "upgrade", "id": "dg1", "to": "1-4-0"}, 10 ** 6, 40) is None


def test_no_starter_beside_a_capped_builds_opener():
    from btd6bot import match as M
    m = M.Match.__new__(M.Match)
    m.ex = NS(strat=capped(), rules={"one_life": True})
    assert m._no_starter()
    m.ex = NS(strat=capped(constraints={}), rules={"one_life": True})
    assert not m._no_starter()
    m.ex = NS(strat=dict(capped(constraints={}), starter="none"), rules={"one_life": True})
    assert m._no_starter()


def test_2tc_build_is_held_with_its_reasons():
    a = S.load_all()["ach_2tc"]
    assert S.validate(a) == []
    assert not a["bot_ready"]
    reasons = " | ".join(a["bot_ready_reasons"])
    assert "target-point flow is not confirmed" in reasons or "damage model" in reasons, reasons
    assert a["constraints"]["max_towers_purchased"] == 2 and a["starter"] == "none"
    dg_target = [st for st in a["plan"] if st.get("do") == "target"][0]
    assert dg_target["needs_confirmed"] and dg_target["mode"] == "locked"


if __name__ == "__main__":
    import inspect
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, e)
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
