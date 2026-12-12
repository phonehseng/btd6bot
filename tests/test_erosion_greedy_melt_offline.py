"""Erosion's melts in the late-game greedy and the plan replay (2026-12-12).

tools/impoppable_builds.py late_game (the greedy that extends a build from
a round on) never moved the map's phase on: it did not call
MapSetup.set_round or drop the towers whose ice was gone. So it counted the
melted towers to the end of the game, and the towers it bought itself were
ranked on the first phase's ground with no `until` at all. It rated rounds
73+ safe while replay_plan (which does drop them) showed the board falling
from 34 towers at round 72 to 17 at round 74, and 11-13 of its steps were
never paid for.

The live game, as the Erosion Impoppable journals show it (20261211_051904,
20261207_225028): the towers on a phase's ice are gone as HUD round E - 1
starts (E = mapgeom's trigger round 18, 36, 54, 72, 90: rounds 17, 35, ...)
and the game refunds them at once (cash 251 -> 4,892 for $5,653 of towers,
1,276 -> 13,699 for $15,842). optimize_builds.MELT_LEAD and MELT_REFUND
carry that into the optimizer, replay_plan, replay_to and late_game alike.

Run: python tests/test_erosion_greedy_melt_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as I  # noqa: E402
import optimize_builds as O  # noqa: E402


def _first_ice_ninja():
    """A ninja step pinned on the first phase's ice (the best spot in round 6)."""
    s = O.MapSetup("Erosion", "impoppable")
    s.set_round(6)
    sp = s.ranked_spots("ninja")[0]
    return sp, {"do": "place", "id": "n1", "kind": "ninja", "role": "dps", "at": [sp.fx, sp.fy]}


def test_the_melt_lead_is_the_executors():
    """The planner melts the ice as early as the executor rebuilds for it."""
    from btd6bot.match_follow import MatchFollowMixin
    assert O.MELT_LEAD == MatchFollowMixin.MELT_LEAD == 2
    assert 0.7 <= O.MELT_REFUND <= 0.82        # sell price; the journals' jumps include pops


def test_ice_towers_are_refunded_once_when_the_ice_goes():
    sp, _ = _first_ice_ninja()
    t = O.Tower("n1", "ninja", sp, (2, 0, 2), 2000.0)
    hero = O.Tower("hero", "hero", O.Spot((0, 0), 0, 0, 0, 0, 0, 0), (1,), 700.0)
    assert sp.until == 16
    assert O.MapSetup.melt_refund([t, hero], 16) == 0
    assert O.MapSetup.melt_refund([t, hero], 17) == O.MELT_REFUND * 2000.0


def test_replay_to_drops_the_melted_tower_and_refunds_it():
    opt = O.Optimizer("Erosion", "impoppable", hero="benjamin", boosts=I.BOOSTS, reserve=True)
    sp, step = _first_ice_ninja()
    towers16, cash16, _, _ = I.replay_to(opt, [step], 17)
    towers17, cash17, _, _ = I.replay_to(opt, [step], 18)
    assert [t.tid for t in towers16] == ["n1"]
    assert towers17 == []
    refund = O.MELT_REFUND * towers16[0].spent
    # round 17's income without the ninja, plus the refund
    assert cash17 - cash16 == opt.round_cash([], 17) + refund


def test_late_game_moves_the_phase_on_and_drops_melted_towers():
    """late_game hands the greedy only the standing towers, on the ground
    of the round it plans (the phase's horizon moves with it)."""
    sp, step = _first_ice_ninja()
    seen = {}
    real = O.Optimizer._make_safe

    def spy(self, plan, towers, cash, n, rnd, window, must):
        if must:
            seen[rnd] = ([t.tid for t in towers], self.setup.horizon)
        return towers, cash, n

    O.Optimizer._make_safe = spy
    try:
        build = {"map": "Erosion", "hero": "benjamin", "plan": [step]}
        I.late_game(build, 15, until=18, lookahead=1, ahead=1)
    finally:
        O.Optimizer._make_safe = real
    assert seen[16][0] == ["n1"] and seen[17][0] == [], seen
    assert seen[16][1] == 18 and seen[17][1] == 36       # trigger rounds: the ice of rounds 19-36


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
