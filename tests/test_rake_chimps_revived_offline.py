"""Rake CHIMPS: the live-proven desperado build is the map's build again.

Why
---
rake_chimps_guide lost rounds 20, 15, 15 and 15 (the last on 2026-12-05,
loss case 20261205_030321_Rake_chimps): three times the same board - two
desperados, a 0-0-2 tack, a second tack, a glue, a third desperado at round
13 - with the bloons 80-96% along the route in every round from 6, and
round 15 begun with $420 held for the $1,080 spike factory. rake_chimps'
opening (three desperados and a boomerang) held rounds 6-39 live (journal
20261107_212609, tools/opening_rule.PROVEN); its round-40 loss was answered
the same evening and never played since the guide build parked it.

What is tested
--------------
  * the planner's Rake build is rake_chimps, the guide build is parked;
  * its opening meets tools/opening_rule as the proven one, the second
    desperado a plan step (not a starter the match adds);
  * camo is bought before round 24 and round 33's camo bloons are seen at
    both exits (round 33 was rated 0.62 with the sniper's Night Vision alone);
  * the late game's Maim MOAB sniper lifts rounds 98 and 99 over 1.0, and
    the replay has no more than MAX_WEAK rounds of 6-100 under 1.0 (the guide
    build had 26).

  * round 31 (lost on 2026-12-06, case 20261206_182558_Rake_chimps, with
    the plan idle from round 27 waiting for the Destroyer): the boomerang's
    Red Hot Rangs and a desperado tier are bought before the Destroyer, by
    round 30.

Run: python tests/test_rake_chimps_revived_offline.py (no game).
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
# rounds of 6-100 under 1.0 in the replay: 8 on 2026-12-06 (6, 7 and 9 are
# the proven opening's own rounds), 26 for the parked guide build
MAX_WEAK = 8          # 7 since 2026-12-07 (Red Hot Rangs and a desperado tier before the Destroyer)


def _load(sid):
    return yaml.safe_load((MAPS / f"{sid}.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def margins():
    """{round: margin} of rake_chimps' replay, status effects on (as CHIMPS rates live)."""
    saved = D.STATUS_RATING
    D.STATUS_RATING = True
    try:
        return O.replay_plan(_load("rake_chimps"), range(6, 101), live_sight=True)
    finally:
        D.STATUS_RATING = saved


def test_rake_chimps_is_the_maps_build():
    live = _load("rake_chimps")["planner"]["base_success"]["chimps"]
    parked = _load("rake_chimps_guide")["planner"]["base_success"]["chimps"]
    assert live == pin_spots.UNTESTED_SUCCESS and parked < live, (live, parked)


def test_the_opening_is_the_proven_one_bought_by_the_plan():
    d = _load("rake_chimps")
    assert d.get("starter") == "none", d.get("starter")
    src, why = OR.opening_source(d)
    assert src == "proven", why


def test_camo_comes_before_round_24_at_both_exits():
    d = _load("rake_chimps")
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    camo = [i for i, st in enumerate(d["plan"]) if st.get("do") == "upgrade"
            and st.get("id") in ("e1", "e3") and st.get("to") == "0-1-0"]
    assert len(camo) == 2, camo
    assert all(bought[i] < 24 for i in camo), {d["plan"][i]["id"]: bought[i] for i in camo}
    assert margins()[33] >= 1.2, margins()[33]


def test_the_late_game_holds_more_rounds():
    m = margins()
    assert m[98] >= 1.0 and m[99] >= 1.0, (m[98], m[99])
    weak = {r: round(v, 2) for r, v in m.items() if v < 1.0}
    assert len(weak) <= MAX_WEAK, weak



def test_cleanup_comes_before_the_destroyer_by_round_30():
    d = _load("rake_chimps")
    plan = d["plan"]
    bought = pin_spots.buy_rounds(plan, "chimps", d.get("hero"))
    at = {(st.get("id"), st.get("to")): i for i, st in enumerate(plan) if st.get("do") == "upgrade"}
    destroyer = at[("b1", "3-2-0")]
    for key in (("r1", "0-0-2"), ("e4", "0-2-0")):
        assert at[key] < destroyer and bought[at[key]] <= 30, (key, bought[at[key]])

if __name__ == "__main__":
    import inspect
    fails = 0
    for fname, fn in list(globals().items()):
        if fname.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", fname)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                print("FAIL", fname, repr(e)[:1500])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
