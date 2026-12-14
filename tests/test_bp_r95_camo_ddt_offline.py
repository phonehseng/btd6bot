"""Bloody Puddles Impoppable: a radar village beside the Apache Dartship for round 95's camo DDTs.

Loss cases 20261213_202104 and 20261214_021050 (round 95, one life, both on
the build of 0bbc4c45): round 94 held, round 95's 30 camo DDTs leaked. The
Apache Dartship h1 (heli 4-0-2) has no camo sight, so the replay credited it
0 pops on round 95, and the only radar village (a threat answer) stood far
from it at 0.355,0.768.

Checked here:
  * v1, a village with Radar Scanner (x-2-x or more), is bought right after
    h1's Apache tier and stands within VILLAGE_REACH of h1;
  * replayed as the executor buys, h1 pops bloons on round 95 (0 before);
  * rounds 59 / 63 / 99 rate at least their floors (0.92 / 1.31 / 0.29
    without v1; 5.72 / 1.40 / 0.37 with it, 2026-12-14).

Run: python tests/test_bp_r95_camo_ddt_offline.py (no game)."""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml"
VILLAGE_REACH = 0.15     # screen fraction: v1 sits 0.12 from h1's pin
FLOORS = {59: 3.0, 63: 1.35, 99: 0.33}


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _index(plan, tower, do, to=None):
    return next(i for i, st in enumerate(plan)
                if st.get("id") == tower and st["do"] == do and (to is None or st.get("to") == to))


def test_radar_village_right_after_the_apache():
    plan = _build()["plan"]
    apache = _index(plan, "h1", "upgrade", "4-0-2")
    place = _index(plan, "v1", "place")
    assert place == apache + 1, (place, apache)
    assert plan[place]["kind"] == "village"
    radar = [st for st in plan if st.get("id") == "v1" and st["do"] == "upgrade"]
    assert radar and int(radar[0]["to"].split("-")[1]) >= 2, radar
    h1 = plan[_index(plan, "h1", "place")]["at"]
    assert math.dist(plan[place]["at"], h1) <= VILLAGE_REACH


def test_apache_pops_on_round_95():
    seen = {}
    orig = D._play

    def spy(stations, track, lots, strength, board):
        res = orig(stations, track, lots, strength, board)
        if abs(strength - 1.0) < 0.02:
            seen["pops"] = res.pops
        return res

    D._play = spy
    try:
        O.replay_plan(_build(), rounds=[95])
    finally:
        D._play = orig
    assert seen.get("pops", {}).get("h1", 0) > 0, seen


def test_rounds_held_with_the_radar():
    margins = O.replay_plan(_build(), rounds=list(FLOORS))
    for rnd, floor in FLOORS.items():
        assert margins[rnd] >= floor, (rnd, margins)


if __name__ == "__main__":
    test_radar_village_right_after_the_apache()
    test_apache_pops_on_round_95()
    test_rounds_held_with_the_radar()
    print("OK")
