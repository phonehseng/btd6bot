"""Lost Crevasse CHIMPS: the board that held to round 93-95, with Pre-emptive Strike.

Why
---
lostcrevasse_chimps_guide lost round 40 on 2026-12-05 (loss case
20261205_025959_LostCrevasse_chimps), as on 2026-11-13 15:04: the plan bought
two villages' Monkey Commerce tiers before the tack's Overdrive, which was not
paid by round 40 (the replay rates round 40 at 0.39 and 37 rounds of 52-100
under 1.0). Its five games ended at rounds 7, 6, 6, 40 and 40. The older
lostcrevasse_chimps held every round to 93-95 in its last three games and lost
round 95 twice and 93 once on spike factories and a Glaive Lord. It is the
map's build again, with Pre-emptive Strike (a missile at every blimp as it comes
on, either lane), Maim, Spiked Mines, Embrittlement and Crossbow Master from
round 66.

What is tested
--------------
  * lostcrevasse_chimps is the map's build and the guide build is parked;
  * its opening is the live-proven one (tools/opening_rule.PROVEN) and the
    board through the Glaive Ricochet is the one that held to round 93-95;
  * Pre-emptive Strike is bought by round 90 on the CHIMPS cash curve and the
    plan (fill aside) ends by round 100;
  * the damage model rates every round 6-100 at 1.0 or more, and rounds 95, 99
    and 100 above the old late game's (0.59, 0.78, 0.82).

  * Crossbow Master is bought by round CROSSBOW_BY, before the Spiked Mines
    and the ice (case 20261206_181908_LostCrevasse_chimps: last in the plan,
    it came during round 98, which was lost with $23k waiting for it).

Run: python tests/test_lostcrevasse_chimps_late_offline.py (no game).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import opening_rule as OR  # noqa: E402
import optimize_builds as O  # noqa: E402
import pin_spots  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"
# the board that held to round 93-95 (git 8b73faf): the plan's first steps, up
# to and with the Glaive Ricochet
PROVEN_STEPS = 26
PROVEN_LAST = {"do": "upgrade", "id": "r1", "to": "3-0-2"}
# the old late game's ratings on the same replay (spike factories, Glaive Lord)
OLD_LATE = {95: 0.59, 99: 0.78, 100: 0.82}
PRE_EMPTIVE_BY = 90
CROSSBOW_BY = 96        # case 20261206_181908: bought during round 98 it was a round late
# the round the one-life lookahead (6 rounds) starts treating round 100's BAD as due
BAD_HOLD_FROM = 100 - 6


@lru_cache(maxsize=None)
def build(sid="lostcrevasse_chimps"):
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
    assert build("lostcrevasse_chimps_guide")["planner"]["base_success"]["chimps"] <= 0.05


def test_the_opening_is_live_proven_and_the_board_to_round_65_unchanged():
    src, why = OR.opening_source(build())
    assert src == "proven", why
    plan = build()["plan"]
    assert {k: plan[PROVEN_STEPS - 1].get(k) for k in PROVEN_LAST} == PROVEN_LAST


def test_pre_emptive_strike_comes_in_time_and_the_plan_ends_by_round_100():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    i = next(i for i, st in enumerate(d["plan"]) if st.get("id") == "sb1" and st.get("to") == "0-5-0")
    assert bought[i] <= PRE_EMPTIVE_BY, bought[i]
    assert max(bought.values()) <= 100, max(bought.values())


def test_no_round_under_one_and_the_late_rounds_above_the_old_late_game():
    m = margins()
    weak = {r: round(v, 2) for r, v in m.items() if v < 1.0}
    assert not weak, weak
    for r, old in OLD_LATE.items():
        assert m[r] > old + 0.2, (r, m[r], old)



def test_crossbow_master_comes_before_round_98_and_before_the_mines():
    d = build()
    plan = d["plan"]
    bought = pin_spots.buy_rounds(plan, "chimps", d.get("hero"))
    cb = next(i for i, st in enumerate(plan) if st.get("id") == "x1" and st.get("to") == "2-0-5")
    mines = next(i for i, st in enumerate(plan) if st.get("id") == "p1" and st.get("to") == "4-2-0")
    assert cb < mines, (cb, mines)
    assert bought[cb] <= CROSSBOW_BY, bought[cb]


def test_the_bad_answer_is_a_plan_step_standing_before_the_hold_starts():
    """Case 20261212_095647_LostCrevasse_chimps: with the Cripple MOAB fill
    step as the BAD answer the executor held $6-15k for it in rounds 94-96
    (executor_holds._defer_far_answer), and Crossbow Master waited. Every BAD
    answer step must be a plan step bought by round BAD_HOLD_FROM, so the
    answer already stands when the one-life lookahead reaches round 100."""
    d = build()
    plan = d["plan"]
    bought = pin_spots.buy_rounds(plan, "chimps", d.get("hero"))
    keys = [(st.get("id"), st.get("to")) for st in plan]
    for ans in d["answers"]["bad"]:
        i = keys.index((ans["id"], ans["to"]))     # ValueError: not a plan step
        assert bought[i] <= BAD_HOLD_FROM, (ans, bought[i])

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
