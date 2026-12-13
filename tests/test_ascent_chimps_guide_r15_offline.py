"""Ascent CHIMPS guide build: the round-14/15 board holds, on each lane.

Why
---
strategies/maps/ascent_chimps_guide.yaml lost twice on 2026-12-13:
round 14 at 01:51 (fixed by ae16f74b, Crossbow first) and round 15 at
04:19 (journal 20261213_041557_Ascent_chimps). In the second game the
board at round 15 was the dart 0-2-3 and the sub 2-0-0 alone: the sub's
$540 upgrade at the end of round 14 left $140, the round was rated 0.72,
and 20 red, 15 blue, 12 green, 10 yellow and 5 pink leaked down Path2 past
both towers. The fix adds a plain druid (dr1) between the Crossbow and the
sub's 2-0-0.

What is tested
--------------
  * the druid stands between the Crossbow and the sub's 2-0-0;
  * the replay (live sight) rates rounds 13-20 at least 1.0;
  * per lane (Ascent's two paths rated apart, each round sent whole down
    one path, a harsher test than the game): rounds 13-20 hold on both
    paths, round 15 included;
  * the ace's 2-0-5 is still bought by round 93 (rated 0.11 without it).

Run: python tests/test_ascent_chimps_guide_r15_offline.py (no game).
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
from btd6bot import dps_model as D  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "ascent_chimps_guide.yaml"
HELD = range(13, 21)   # rounds 13-20: the two losses and the rounds after


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _index(plan, tower_id, to=None):
    """Position of the step on tower_id (the upgrade to `to`, or its place)."""
    return next(i for i, s in enumerate(plan)
                if s.get("id") == tower_id and (s.get("to") == to if to else s["do"] == "place"))


def _per_lane(plan, rounds):
    """{path name: {round: margin}} with Ascent's two paths rated apart.
    The map data has one scenario covering both paths; here it is split
    into one scenario per path for this call only."""
    original = D.Track.__init__

    def split(self, *a, **k):
        original(self, *a, **k)
        self.scenarios = [[i] for i in range(len(self.paths))]
        self.scenario_paths = [p["name"] for p in self.paths]

    D.Track.__init__ = split
    try:
        return O.lane_margins(plan, rounds)
    finally:
        D.Track.__init__ = original


def test_druid_between_crossbow_and_sub_200():
    plan = build()["plan"]
    assert _index(plan, "d1", "0-2-3") < _index(plan, "dr1") < _index(plan, "sb1", "2-0-0")


def test_rounds_13_to_20_hold():
    margins = O.replay_plan(build(), range(6, 21), live_sight=True)
    weak = {r: round(margins[r], 2) for r in HELD if margins[r] < 1.0}
    assert not weak, weak


def test_rounds_13_to_20_hold_on_each_lane():
    lanes = _per_lane(build(), range(6, 21))
    assert len(lanes) == 2, lanes.keys()
    weak = {(lane, r): round(m[r], 2) for lane, m in lanes.items() for r in HELD if m[r] < 1.0}
    assert not weak, weak


def test_flying_fortress_by_round_93():
    bought = {}
    O.replay_plan(build(), range(6, 101), live_sight=True, bought=bought)
    assert bought[_index(build()["plan"], "ac1", "2-0-5")] <= 93, bought


if __name__ == "__main__":
    test_druid_between_crossbow_and_sub_200()
    test_rounds_13_to_20_hold()
    test_rounds_13_to_20_hold_on_each_lane()
    test_flying_fortress_by_round_93()
    print("ok")
