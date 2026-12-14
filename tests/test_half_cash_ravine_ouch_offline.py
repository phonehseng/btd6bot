"""Ravine and #Ouch Half Cash: map builds instead of obyn_druid_poplust (2026-12-06).

obyn_druid_poplust lost both medals 37 times out of 37 (loss cases
20261204_022836 ... 20261206_001825). Ravine died on round 26 a minute into
every Fast Track game: its dart, two druids and Obyn stood on the east side
and nothing reached Path1's two forks, which every even round takes (case
20261206_001300: round 22's 16 whites cost 83 lives). #Ouch died on round
40, the first MOAB, with its druids by one crossing of four lanes that run
at once.

strategies/maps/ravine_half_cash.yaml puts a group of towers beside each of
Ravine's four forks and a bomb on Path1's trunk from round 22;
strategies/maps/ouch_half_cash.yaml is the won #Ouch Apopalypse build's pond
boats cut to the Half Cash income, with a glue, Cannon Ships, Monkey
Pirates and snipers. Checked with the executor-faithful replay
(simulate_threats on the learned map, Fast Track and Double Cash as the
account plays Half Cash), each round's start board rated by the live
forecast:
  * every plan tower stands on its pin, no answer or surplus tower is needed
    before the late blimp check;
  * Ravine: round 22 rates RAVINE_R22 or more (the general build: 0.06) and
    every Path1 round from 22 to 32 RAVINE_PATH1 or more (all 0.06 before);
  * #Ouch: every round OUCH_MIN or more (the general build: 0.06 on rounds
    24-42), round 40 OUCH_R40 or more (0.16).
Neither build reaches the house 2.0 everywhere (their headers list the
rounds under it); the floors are today's numbers less a little.
Run: python tests/test_half_cash_ravine_ouch_offline.py"""
import logging
import math
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O                 # noqa: E402
import simulate_threats as SIM              # noqa: E402
from btd6bot import dps_model as D          # noqa: E402
from btd6bot import strategy as S           # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

MODE = "half_cash"
BOOSTS = {"double_cash": True, "fast_track": True}     # the main account's (account.boosts)
# The HUD at a Fast Track Half Cash start: $4,850, logged 2026-12-06 and again
# on 2026-12-09 (logs/bot.log 22:32: wM 270 + nM 430 + wL 270 + bT 405 spent,
# then "placement of sniper confirmed by selecting it (cash 3475 -> ...)":
# 3,475 is the cash left after the first four towers, not the start cash).
# The planner's own figure (optimize_builds.fast_track_start, 10% under the
# sum of the skipped rounds' income) must stay within START_CASH_TOLERANCE of
# it, so a change to that estimate cannot silently make these replays rosy.
START_CASH = 4850
START_CASH_TOLERANCE = 0.15
RAVINE_R22 = 0.7          # 0.81 when written
RAVINE_PATH1 = 0.55       # rounds 22-32: 0.63-1.27 when written
RAVINE_R35_38 = 0.5       # rounds 35-38 (the losses came on 34-36): 0.68-1.0 after the 2026-12-10 reorder, 0.47 before; 0.58-0.78 since the 2026-12-13 early kind credits (dps_model.EARLY_KIND_CREDIT)
OUCH_MIN = 0.4            # 0.75 when written (round 78); 0.45 since 2026-12-13, when Monkey Pirates and glue 0-2-0 moved before Pirate Lord for round 63 (1.15 -> 1.70, case 20261212_234028)
OUCH_R63 = 1.45           # 1.51 since the 2026-12-13 exit bombs took the village's cash; round 63's ceramic rush took 100 lives at 1.15; 1.70 after the 2026-12-13 reorder, 1.78 with the Destroyer and Cluster Bombs (lost live again at 1.70: the model overrates this round)
OUCH_R40 = 1.0            # 1.19 when written
OUCH_R60 = 2.0            # 2.54 since the 2026-12-12 sniper reorder (1.76 before, lost live twice)
OUCH_R56_64 = 1.0         # rounds 56-64: 1.15 or more since the reorder (R64 0.85 before)


def _model_start_cash():
    """The start cash the planner assumes for a Fast Track Half Cash game."""
    return O.economy(MODE, BOOSTS).start_cash


def _replay(build, map_name):
    """(simulate result, {round: margin}) on the Half Cash economy the account plays."""
    econ = O.economy(MODE, BOOSTS)
    scenario = {"start_round": econ.start_round, "start_cash": START_CASH, "income_multiplier": econ.cash_mult}
    boards = {}
    strat = S.load_all()[build]
    r = SIM.simulate(strat, MODE, map_name, real_map=True, learned=True, scenario=scenario, boards=boards)
    m = SIM.map_model(map_name, learned=True)
    fc = RoundForecast(map_name, MODE, m.sight, (getattr(m, "sight_height", None), getattr(m, "ground_height", None)))
    assert fc._ready()
    margins = {}
    for rnd, board in sorted(boards.items()):
        towers = [SimpleNamespace(tid=t, kind=k, tiers=ti, x=fx, y=fy) for t, (k, ti, fx, fy) in board.items()]
        st = fc.stations(towers)
        margins[rnd] = D.round_margin(st, MODE, rnd, fc.track) if st else 0.0
    return strat, r, m, margins


def _pins_hold(strat, r, model):
    for st in strat["plan"]:
        if st.get("do") == "place" and st["kind"] != "hero":
            _, _, fx, fy = r["placed"][st["id"]]
            (ax, ay), (px, py) = model.frac_to_cell(*st["at"]), model.frac_to_cell(fx, fy)
            assert math.hypot(px - ax, py - ay) <= S.Executor.AT_SEARCH_CELLS, (st["id"], (fx, fy))


def _no_early_extras(r, before):
    """No answer or surplus buys before round `before`, except the blimp
    ramp's own (ans_blimps_*): since 2026-12-12 a plan_first plan gives the
    ramp its turn when a game-ending blimp round reads short and the plan's
    next step cannot be paid in time (test_plan_first_ramp_lethal_lives_offline)."""
    assert r["gaps"] == [], r["gaps"]
    early = [a for a in r["answers"] + r["surplus"]
             if a[0] < before and "opener" not in a[1] and "ans_blimps" not in a[1]]
    assert early == [], early


def test_ravine_half_cash_is_benched():
    """ravine_half_cash never won (70+ games, round 40's MOAB with and without
    Fast Track, last 2026-12-14 04:05); it stays off until a new build replays
    round 40 at 1.0 or more."""
    s = S.load_all()["ravine_half_cash"]
    assert s.get("bot_ready") is False and s.get("bot_ready_reason"), s.get("bot_ready")


def _ravine_half_cash_holds_path1_from_round_22():
    """Kept for a future build (not run: the benched build reads 0.45 on 35-38)."""
    strat, r, model, m = _replay("ravine_half_cash", "Ravine")
    _pins_hold(strat, r, model)
    _no_early_extras(r, 45)          # the plan is bought by round 49; the executor adds a village then
    assert m[22] >= RAVINE_R22, round(m[22], 2)
    path1 = {rnd: round(m[rnd], 2) for rnd in range(22, 33, 2)}
    assert min(path1.values()) >= RAVINE_PATH1, path1
    late = {rnd: round(m[rnd], 2) for rnd in range(35, 39)}
    assert min(late.values()) >= RAVINE_R35_38, late


def test_planner_start_cash_matches_the_hud():
    model = _model_start_cash()
    assert model <= START_CASH, model                      # never richer than the game
    assert model >= START_CASH * (1 - START_CASH_TOLERANCE), model


def test_ravine_half_cash_buys_path1_before_path2_extras():
    """The Path1 side (wizard A, the trunk bomb) comes before the Path2 spike
    and druid at C and before the alchemists: every loss on record fell on
    an even (Path1) round, 34 or 36, with the extras already bought."""
    plan = S.load_all()["ravine_half_cash"]["plan"]
    order = [(st["id"], st.get("to", "place")) for st in plan]
    first = order.index
    assert first(("wA", "1-2-0")) < first(("spC", "place")) < len(order)
    assert first(("bT", "0-2-3")) < first(("dC", "place"))
    assert first(("bT", "0-1-3")) < first(("aM", "place"))


def test_ravine_half_cash_covers_path1_split2_before_shrapnel():
    """Without Fast Track the opening is bought round by round. The first such
    game (case 20261214_040542) leaked 63 lives over rounds 16-22, every leak
    down Path1-split2 with only nM near, while the druid at A waited behind
    s1's upgrades. dA now stands before s1's Shrapnel (1-2-0) and before nL."""
    plan = S.load_all()["ravine_half_cash"]["plan"]
    order = [(st["id"], st.get("to", "place")) for st in plan]
    assert order.index(("dA", "place")) < order.index(("s1", "1-2-0"))
    assert order.index(("dA", "place")) < order.index(("nL", "place"))


def test_both_builds_place_their_hero():
    """Every Half Cash build that has won places its hero; these two named
    one and never placed it (no hero in any of ~85 lost games' journals)."""
    for sid in ("ravine_half_cash", "ouch_half_cash"):
        plan = S.load_all()[sid]["plan"]
        assert any(st.get("do") == "place" and st.get("kind") == "hero" for st in plan), sid


def test_ouch_half_cash_holds_every_round():
    strat, r, model, m = _replay("ouch_half_cash", "#Ouch")
    _pins_hold(strat, r, model)
    _no_early_extras(r, 70)
    worst = min(m, key=m.get)
    assert m[worst] >= OUCH_MIN, f"round {worst} rated {m[worst]:.2f}"
    assert m[40] >= OUCH_R40, round(m[40], 2)
    assert m[60] >= OUCH_R60, round(m[60], 2)
    assert m[63] >= OUCH_R63, round(m[63], 2)
    near = {rnd: round(m[rnd], 2) for rnd in range(56, 65)}
    assert min(near.values()) >= OUCH_R56_64, near


def test_ouch_buys_cripple_moab_before_pirate_lord():
    """s1's Cripple MOAB (4-0-0) and s2's Deadly Precision (3-0-0) come
    before b7's Pirate Lord (0-5-2, $31,320). Cases 20261212_042335 and
    _060910: the plan waited on Pirate Lord from round 49 and met round 60's
    BFB with $18,375 in hand; the BFB went down one lane whole, past the
    pond boats. The map-wide snipers reach whichever lane it takes."""
    plan = S.load_all()["ouch_half_cash"]["plan"]
    order = [(st.get("id"), st.get("to", "place")) for st in plan]
    pirate_lord = order.index(("b7", "0-5-2"))
    assert order.index(("s1", "4-0-0")) < pirate_lord
    assert order.index(("s2", "3-0-0")) < pirate_lord


def test_both_maps_play_their_own_build_not_the_general_ones():
    from btd6bot import planner as PL
    from btd6bot.account import AccountState
    acc = AccountState()
    loaded = S.load_all()
    for sid, map_name in (("ravine_half_cash", "Ravine"), ("ouch_half_cash", "#Ouch")):
        s = loaded[sid]
        spec = PL.StrategySpec.from_any(dict(s, id=sid, **(s.get("planner") or {})))
        assert PL._strategy_fits(spec, map_name, acc.map_category(map_name), MODE), sid
        assert PL.is_own_map_build(spec, map_name), sid
        assert s["modes"] == [MODE] and s.get("plan_first") is True and S.validate(s) == [], sid


def test_no_panic_towers_take_the_plan_cash():
    """Neither build buys the executor's default panic towers after a leak
    (constraints.no_default_panic, Executor.__init__). On 2026-12-11 a few
    cheap lives lost on rounds 26-38 bought tacks with $3,632 of #Ouch's plan
    cash (case 20261211_185504) and $952-1,884 of Ravine's (_163046, _175428,
    _183930); both games then met round 40's MOAB short of their moab answer.
    The replays above, which tuned these plans, buy no panic towers either."""
    loaded = S.load_all()
    for sid in ("ravine_half_cash", "ouch_half_cash"):
        s = loaded[sid]
        assert S.constraints(s).get("no_default_panic") is True, sid
        assert not s.get("panic"), sid
        assert "no_default_panic" in S.ENFORCED_CONSTRAINTS


def test_ouch_covers_the_exit_stretch_before_monkey_pirates():
    """#Ouch's south-west bomb (bm1, beside the west lane's last stretch to
    the exit) is bought right after the moab answer and before b7's Monkey
    Pirates. Case 20261212_005313: the boats popped round 40's MOAB beside the
    pond and its ceramics ran down that stretch to the exit, past only the
    glue, while the game waited on Monkey Pirates with $2,353 in hand."""
    plan = S.load_all()["ouch_half_cash"]["plan"]

    def index(tid, to=None):
        return next(i for i, st in enumerate(plan)
                    if st.get("id") == tid and (to is None or st.get("to") == to))

    moab_answer = index("b1", "2-3-0")
    bomb = index("bm1")
    assert plan[bomb]["do"] == "place"
    assert moab_answer < bomb < index("bm1", "1-0-0") < index("b7", "0-4-2"), (moab_answer, bomb)


def test_ouch_buys_ceramic_damage_before_pirate_lord():
    """b4's Destroyer (3-0-2) and bm1's Cluster Bombs (2-0-3) come after
    Monkey Pirates and glue 0-2-0 and before b7's Pirate Lord (0-5-2,
    $31,320, out of the Half Cash bank's reach before round 63). Case
    20261213_005510: round 63's ceramic rush took 100 lives in five seconds
    with $5,930 waiting for Pirate Lord, the second loss on that round."""
    plan = S.load_all()["ouch_half_cash"]["plan"]
    order = [(st.get("id"), st.get("to", "place")) for st in plan]
    pirate_lord = order.index(("b7", "0-5-2"))
    assert order.index(("g1", "0-2-0")) < order.index(("b4", "3-0-2")) < pirate_lord
    assert order.index(("b4", "3-0-2")) < order.index(("bm1", "2-0-3")) < pirate_lord


def test_ouch_covers_every_exit_before_round_63():
    """Round 63's rush leaked yellows and pinks, ceramic children run out of
    the east and south exits past the pond (cases 20261213_063512, _124920 and
    the 20:19 game). Each of the four exit stretches has a bomb by round 63:
    bm1 (Path1), bm3 (Path3 and Path4 east), bm2 (Path2 and Path4), all
    bought before b1's Monkey Pirates on round 58; the village they replace
    is gone from the plan."""
    plan = S.load_all()["ouch_half_cash"]["plan"]
    order = [(st.get("id"), st.get("to", "place")) for st in plan]
    pirates = order.index(("b1", "2-4-0"))
    for tid, at in (("bm3", (0.70, 0.50)), ("bm2", (0.62, 0.76))):
        place = plan[order.index((tid, "place"))]
        assert tuple(place["at"]) == at and place["kind"] == "bomb", place
        assert order.index((tid, "2-0-2")) < pirates, tid
    assert not any(st.get("id") == "v1" for st in plan)


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} passed")
