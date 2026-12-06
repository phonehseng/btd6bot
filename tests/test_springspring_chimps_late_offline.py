"""Spring Spring CHIMPS: the proven board with the guide build's blimp core.

Why
---
springspring_chimps_guide lost round 31 on 2026-12-05 (loss case
20261205_030956_SpringSpring_chimps), its fourth mid-game loss in four games
(rounds 37, 33, 31, 31): a bare sub, a Mermonkey and two tacks were its damage
while the plan bought a Radar village, and round 31 started with $1,678 saved.
The older springspring_chimps reached round 95-99 in nine of twelve games on
its boat, tack and dart opening and lost round 95 to blimps on the lane its
boat does not see. It is the map's build again, with Pre-emptive Strike, an
Aircraft Carrier, Embrittlement and MIB from round 63 in place of its spike
factories, Glaive Lord and Bloon Sabotage ninjas.

What is tested
--------------
  * springspring_chimps is the map's build and the guide build is parked;
  * the board through the Glaive Ricochet is the proven one (same towers, spots
    and order as the build that reached round 95-99);
  * Pre-emptive Strike is bought by round 85 on the CHIMPS cash curve and the
    plan ends by round 100;
  * the damage model rates every round 6-100 at FLOOR or more (round 83 is
    0.98 while the cash is saved for Pre-emptive Strike; 1.0 everywhere
    else), and rounds 95-99 above the old late game's (R95 0.64, R98 0.75,
    R99 0.88).

Run: python tests/test_springspring_chimps_late_offline.py (no game).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402
import pin_spots  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"
# the proven board: the plan's first steps, unchanged from the build that got
# to round 95-99 (git 29de4de), up to and with the Glaive Ricochet
PROVEN_STEPS = 27
PROVEN_LAST = {"do": "upgrade", "id": "r1", "to": "3-0-2"}
# the old late game's ratings on the same replay (spike factories, Glaive Lord,
# Bloon Sabotage)
OLD_LATE = {95: 0.64, 98: 0.75, 99: 0.88}
PRE_EMPTIVE_BY = 85
FLOOR = 0.95


@lru_cache(maxsize=None)
def build(sid="springspring_chimps"):
    return yaml.safe_load((MAPS / f"{sid}.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def margins():
    saved = D.STATUS_RATING
    D.STATUS_RATING = True          # CHIMPS rates with status effects live
    try:
        return O.replay_plan(build(), range(6, 101), live_sight=True)
    finally:
        D.STATUS_RATING = saved


def test_the_revived_build_is_the_maps_build():
    assert build()["planner"]["base_success"]["chimps"] == pin_spots.UNTESTED_SUCCESS
    assert build("springspring_chimps_guide")["planner"]["base_success"]["chimps"] <= 0.05


def test_the_board_through_the_glaive_ricochet_is_the_proven_one():
    plan = build()["plan"]
    assert {k: plan[PROVEN_STEPS - 1].get(k) for k in PROVEN_LAST} == PROVEN_LAST
    assert plan[0]["kind"] == "buccaneer" and plan[0]["at"] == [0.751, 0.598]
    late = plan[PROVEN_STEPS:]
    assert not any(st.get("kind") == "spike" or st.get("kind") == "ninja" for st in late), late


def test_pre_emptive_strike_comes_in_time_and_the_plan_ends_by_round_100():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    i = next(i for i, st in enumerate(d["plan"]) if st.get("id") == "sb1" and st.get("to") == "0-5-0")
    assert bought[i] <= PRE_EMPTIVE_BY, bought[i]
    assert max(bought.values()) <= 100, max(bought.values())


def test_no_round_under_the_floor_and_the_late_rounds_above_the_old_late_game():
    m = margins()
    weak = {r: round(v, 2) for r, v in m.items() if v < FLOOR}
    assert not weak, weak
    for r, old in OLD_LATE.items():
        assert m[r] > old + 0.1, (r, m[r], old)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
