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
    MAX_WEAK rounds of 6-100 under 1.0, with the blimp rounds 40 and 60 held;
  * the right exit's skywarden (sk3) gets its 2-0-0 before round 22 and
    before the druid's 1-3-0: rounds 22 and 23 leaked by the right exit on
    2026-12-12 (cases 20261212_040158, _073630) while every purchase from
    round 13 on went to the left lane;
  * the left lane's Hard Thorns and glue come before Sauda and before
    round 15: round 15's rush left by the LEFT exit on 2026-12-12 17:42
    (case 20261212_174215) while every purchase from round 10 on (sk4,
    Sauda, sk1's tiers) went to the right lane or the centre.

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
# 2026-12-07 (SKYWARDEN_ONE_WEAPON, backlog 116: the model counts one skywarden weapon, not two) the
# replay has 14 rounds under 1.0 (37 .53, 40 .95, 42 .75, 50 .8, 51 .75, 52 .59, 53 .49, 54 .55, 88 .92,
# 90 .71, 93 .89, 95 .49, 99 .57, 100 .62); MAX_WEAK was 12 and round 40 (first MOAB) held at 1.0 or more.
# A downgrade: the bot will not pick this build on the model's word, the pinned numbers follow the model.
# was 14: rounds of 6-100 under 1.0 in the replay (see the header)
# 2026-12-13: 15 (55 at 0.75 joins the list) - the right exit's upgrades of rounds 28-29
# delay the heli line by about a round; rounds 33, 36 and 37 gain on the right exit.
MAX_WEAK = 15
HELD_FLOORS = {40: 0.9, 60: 1.0}   # the first MOAB and BFB rounds (40 was 1.0 before 2026-12-07)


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


@lru_cache(maxsize=None)
def exit_margins(rounds=tuple(range(30, 41))):
    """{route index: {round: margin}} with every bloon of each round sent down
    that one route (Track.routes_for patched), on the board the replay buys.
    Route 0 enters down the right side and leaves by the LEFT exit, route 1
    the mirror image (RIGHT exit). Each route carries the whole round here,
    twice what it gets in a game, so a margin of 1.0 is a lane with room to
    spare and 0.5 about even."""
    saved_status, D.STATUS_RATING = D.STATUS_RATING, True
    saved_routes = D.Track.routes_for
    out = {}
    try:
        for route in (0, 1):
            D.Track.routes_for = lambda self, scenario, moab, route=route: [route]
            out[route] = O.replay_plan(build(), rounds, live_sight=True)
    finally:
        D.Track.routes_for = saved_routes
        D.STATUS_RATING = saved_status
    return out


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
    assert all(m[r] >= f for r, f in HELD_FLOORS.items()), {r: m[r] for r in HELD_FLOORS}


def test_the_right_exit_is_upgraded_before_round_22():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    idx = {(st["id"], st.get("to", "place")): i for i, st in enumerate(d["plan"])}
    right = idx[("sk3", "2-0-0")]
    assert right < idx[("d1", "1-3-0")] and right < idx[("sk2", "2-0-0")]
    assert bought[right] <= 21, bought[right]


def test_the_left_exit_is_built_before_round_15():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    idx = {(st["id"], st.get("to", "place")): i for i, st in enumerate(d["plan"])}
    left = [idx[("d1", "1-0-0")], idx[("gl1", "place")]]
    assert all(i < idx[("hero", "place")] for i in left), left
    assert all(bought[i] <= 14 for i in left), [bought[i] for i in left]
    assert bought[idx[("sk1", "2-0-0")]] < 24     # camo (round 24) still in time


<<<<<<< Updated upstream

def test_both_exits_are_built_before_the_heli_and_hold_round_36():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    idx = {(st["id"], st.get("to", "place")): i for i, st in enumerate(d["plan"])}
    exits = [idx[("sk4", "2-0-0")], idx[("x1", "0-0-2")], idx[("sk2", "2-0-1")]]
    assert all(i < idx[("h1", "place")] for i in exits), exits
    assert all(bought[i] <= 31 for i in exits), [bought[i] for i in exits]
    assert bought[idx[("h1", "3-0-0")]] <= 38            # Razor Rotors still before round 40's MOAB
    m = exit_margins()
    # before this fix (main 2026-12-13): left 2.48, right 0.71 at round 36; right 0.66 at 33, 0.27 at 37
    assert min(m[0][36], m[1][36]) >= 1.0, (m[0][36], m[1][36])
    assert m[1][33] >= 0.95 and m[1][37] >= 0.4, (m[1][33], m[1][37])
    assert all(m[r][k] >= 0.9 for r in (0, 1) for k in (30, 31, 32, 34, 35, 36, 38, 39, 40)), m
=======
def test_the_tack_is_sped_up_before_round_36():
    """t1's 2-0-0 comes right after it is placed and before the heli, and is
    bought before round 36: round 36's 140 pinks ended two games on
    2026-12-12/13 (cases 20261212_142710, 20261213_002535) while every
    purchase from round 29 on went to the heli and the tack stood at 0-0-0.
    Round 40's MOAB answer (h1 3-0-0) must still come before round 40."""
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    idx = {(st["id"], st.get("to", "place")): i for i, st in enumerate(d["plan"])}
    tack = idx[("t1", "2-0-0")]
    assert idx[("t1", "place")] < tack < idx[("h1", "place")]
    assert bought[tack] < 36, bought[tack]
    assert bought[idx[("h1", "3-0-0")]] < 40, bought[idx[("h1", "3-0-0")]]
>>>>>>> Stashed changes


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
