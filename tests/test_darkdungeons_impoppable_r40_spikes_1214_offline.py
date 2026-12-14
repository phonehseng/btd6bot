"""Dark Dungeons Impoppable round 40: two exit spikes instead of the MOAB-lane towers that popped nothing.

Loss 20261214_065622 (round 40, about the twelfth there; the build never passed it). The log:
rgM stood at 0.4035,0.3169 (its pin, one cell off), nm never got its Sticky Bomb (2-0-3 when
round 40 began, $20 in hand), $2,300 went "meanwhile" at rounds 33-34 to steps behind nm's
Flash Bomb, and the blimp ramp bought an ace at round 37. In the five round-40 losses since
12-12 the MOAB-lane towers (nm, rgM, rgT, bm1's Mauler, d5) popped 0-18 bloons each.

Checked here:
  * those towers are gone from the plan;
  * the two Spike Factories' pins are legal, never-refused spike cells on the replayed board;
  * replayed with Double Cash, both spikes reach 1-0-4 by round 40 and round 40 rates 1.3 or
    more on each MOAB lane, from no more plan spending than the live games had by round 40;
  * a step marked hold_behind keeps its cash: Executor.buy_plan_step_behind buys nothing
    behind it.
Run: python tests/test_darkdungeons_impoppable_r40_spikes_1214_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))

import moab_lane_support as M          # noqa: E402
import optimize_builds as O            # noqa: E402
import impoppable_builds as IB         # noqa: E402
from btd6bot import placement as P     # noqa: E402
from btd6bot.strategy_tables import PRICE_FAMILY  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "darkdungeons_impoppable.yaml"
GONE = {"nm", "rgM", "rgT", "bm1", "d5"}
SPIKES = ("sx", "sy")
LANE_FLOOR = 1.3
# Spent plus cash in hand when round 40 began, in the six live games of 12-12 to 12-14
# (journals: $32,832-33,293, the free $240 dart and the hero included); the plan's own
# spending through sy's Deadly Spikes must fit under the lowest with room for the hero.
LIVE_BY_40 = 32_832 - 626


def _bought(build):
    b = dict(build)
    b["optimizer"] = {"scenario": {**IB.SCENARIO, **((build.get("optimizer") or {}).get("scenario") or {})}}
    b["modes"] = [IB.MODE]
    out = {}
    O.replay_plan(b, rounds=set(), live_sight=True, bought=out)
    return out


def _plan_spend(plan, upto):
    """Table price of plan steps 0..upto (impoppable prices, no discounts)."""
    fam = PRICE_FAMILY["impoppable"]
    tiers, total = {}, 0.0
    for st in plan[:upto + 1]:
        if st["do"] == "place" and st["kind"] != "hero":
            tiers[st["id"]] = (st["kind"], (0, 0, 0))
            total += O.place_cost(st["kind"], (0, 0, 0), fam, None, [])
        elif st["do"] == "upgrade" and st["id"] in tiers:
            kind, have = tiers[st["id"]]
            want = O.parse_cross(st["to"])
            total += O.upgrade_cost(kind, have, want, fam)
            tiers[st["id"]] = (kind, want)
    return total


def test_dead_moab_lane_towers_are_gone():
    build = M.load_build(BUILD)
    assert not GONE & {st.get("id") for st in build["plan"]}


def test_spike_pins_are_legal():
    build = M.load_build(BUILD)
    model = M.setup("Dark Dungeons").model
    board, _ = M.replayed_board(build, 40)
    for tid in SPIKES:
        towers = [(at[0], at[1], kind, None) for t, (kind, at, _) in board.items() if t != tid]
        grid = P.valid_spots(model, "spike", None, towers)
        pin = next(s["at"] for s in build["plan"] if s["do"] == "place" and s["id"] == tid)
        cx, cy = (int(round(v)) for v in model.frac_to_cell(*pin))
        assert grid[cy, cx], f"{tid} pin {pin} (cell {cx},{cy}) is not a legal spike cell"
        refused = model.refused.get("land@spike")
        assert refused is None or not refused[max(cy - 2, 0):cy + 3, max(cx - 2, 0):cx + 3].any(), pin


def test_round_40_holds_every_moab_lane_at_live_income():
    build = M.load_build(BUILD)
    bought = _bought(build)
    last = max(i for i, st in enumerate(build["plan"]) if st.get("id") in SPIKES)
    assert build["plan"][last]["to"] == "1-0-4"
    assert all(bought.get(i, 99) <= 40 for i, st in enumerate(build["plan"][:last + 1])), bought
    assert _plan_spend(build["plan"], last) <= LIVE_BY_40
    s = M.setup("Dark Dungeons")
    board, hero_round = M.replayed_board(build, 40)
    lanes = M.lane_margins(s, board, hero_round, build.get("hero", "sauda"), 40)
    assert set(lanes) == {"PathMiddleMoab", "PathTopMoab"}, lanes
    assert min(lanes.values()) >= LANE_FLOOR, lanes


def test_hold_behind_keeps_the_cash():
    import test_plan_step_behind_offline as B
    g, ex = B.executor("impoppable", B.bomb_cash())
    ex.plan[0]["hold_behind"] = True
    assert ex.plan_step_out_of_reach(g.cash, B.ROUND) is not None
    assert not ex.buy_plan_step_behind(g.cash, B.ROUND)
    assert "m1" not in g.towers and ex.idx == 0
    # without the flag the bomb behind it is bought, as before
    ex.plan[0].pop("hold_behind")
    assert ex.buy_plan_step_behind(g.cash, B.ROUND) and "m1" in g.towers


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
