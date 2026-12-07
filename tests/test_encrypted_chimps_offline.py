"""Encrypted CHIMPS: the map's first CHIMPS build holds both lanes from round 6.

Why
---
Encrypted (Intermediate) had no CHIMPS medal and no CHIMPS build. Its one
entrance splits at once into two lanes that run at the same time, each down
one side of a walled crypt to its own exit, so half of every round takes
each lane. No written round-by-round guide could be found
(docs/chimps_map_guides.md, Encrypted), so the build was searched with the
damage model (strategies/maps/encrypted_chimps.yaml, header).

What is tested
--------------
  * the opening's towers stand on both sides: a damage tower reaches each
    lane's exit stretch before round 10, one stands on the crypt's centre
    (the one placeable cell inside the walls, which sees both lanes);
  * the opening's corrected model margin (tools/opening_rule) is at least
    OPENING_FLOOR on every round 6-10;
  * the plan is paid for by round 100 on CHIMPS cash, and the replay (live
    sight, status effects on, as CHIMPS rates live) has no more than
    MAX_WEAK rounds of 6-100 under 1.0, with the blimp rounds 40 and 60 held.

Run: python tests/test_encrypted_chimps_offline.py (no game).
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

BUILD = ROOT / "strategies" / "maps" / "encrypted_chimps.yaml"
CENTRE = (0.43, 0.419)       # the crypt's centre octagon (map area 4868)
SPOT_TOL = 0.02
# corrected (x0.6) margin of rounds 6-10 in the main model, which counts the skywarden's
# two weapons: 0.95 while a skywarden opened (2026-12-06); the opening of 2026-12-07 puts
# a dart on the right exit in the skywarden's place (cases 20261206_155006/_184244: round 7's
# blue left by the unguarded right exit), rates 0.87 at round 9 here and higher under the
# one-weapon model's credits (build header); tests/test_early_exits_offline.py holds the
# exits. 0.85 keeps the opening from sliding further.
OPENING_FLOOR = 0.85
MAX_WEAK = 12                # rounds of 6-100 under 1.0 in the replay (see the header)
HELD_ROUNDS = (40, 60)       # the first MOAB and BFB rounds


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def margins():
    saved, D.STATUS_RATING = D.STATUS_RATING, True
    try:
        return O.replay_plan(build(), range(6, 101), live_sight=True)
    finally:
        D.STATUS_RATING = saved


def _opening_places():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    return [st for i, st in enumerate(d["plan"]) if st["do"] == "place" and bought[i] <= OR.OPENING_END]


def test_the_opening_stands_on_both_sides_and_the_centre():
    places = _opening_places()
    xs = [st["at"][0] for st in places if st["kind"] != "hero"]
    assert min(xs) < 0.3 and max(xs) > 0.6, xs
    assert any(abs(st["at"][0] - CENTRE[0]) <= SPOT_TOL and abs(st["at"][1] - CENTRE[1]) <= SPOT_TOL
               for st in places), [st["at"] for st in places]


def test_the_opening_rates_near_the_rule():
    m = OR.model_margins(build())
    assert min(m.values()) >= OPENING_FLOOR, m


def test_the_plan_is_paid_for_and_holds_most_rounds():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    assert max(bought.values()) <= 100, max(bought.values())
    m = margins()
    weak = {r: round(v, 2) for r, v in m.items() if v < 1.0}
    assert len(weak) <= MAX_WEAK, weak
    assert all(m[r] >= 1.0 for r in HELD_ROUNDS), {r: m[r] for r in HELD_ROUNDS}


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
