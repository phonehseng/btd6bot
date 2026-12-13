"""Ascent CHIMPS guide build: the Crossbow comes before the sub's 2-0-0.

Why
---
strategies/maps/ascent_chimps_guide.yaml follows ApexZ's round-by-round
order. In that order the sub's 2-0-0 (guide round 12) comes before the
dart's Crossbow 0-2-3 (guide round 15). Live (2026-12-13, loss case
20261213_015149_Ascent_chimps) the bot bought the sub upgrade on round 11,
then waited on the Crossbow with $501 in hand while round 14 leaked a green
on the one CHIMPS life. Buying the Crossbow first lifts rounds 13-14 well
over 1.0 in the damage model.

What is tested
--------------
  * the Crossbow step comes before the sub's 2-0-0 in the plan;
  * the replay (live sight) rates rounds 13 and 14 at least 1.0;
Round 15 (loss 2026-12-13 04:19, case 20261213_041915_Ascent_chimps) is
tested in tests/test_ascent_chimps_guide_r15_offline.py: the druid dr1
replaced the lower-left dart d2 (round 15 rated 1.13 against its 0.88).

Run: python tests/test_ascent_chimps_guide_offline.py (no game).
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

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "ascent_chimps_guide.yaml"


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _index(plan, tower_id, to):
    """Position of the upgrade step that takes tower_id to `to`."""
    return next(i for i, s in enumerate(plan) if s.get("id") == tower_id and s.get("to") == to)


def test_crossbow_before_sub_200():
    plan = build()["plan"]
    assert _index(plan, "d1", "0-2-3") < _index(plan, "sb1", "2-0-0")


def test_rounds_13_14_hold():
    margins = O.replay_plan(build(), range(12, 16), live_sight=True)
    for rnd in (13, 14):
        assert margins[rnd] >= 1.0, f"round {rnd} rated {margins[rnd]:.2f}"


if __name__ == "__main__":
    test_crossbow_before_sub_200()
    test_rounds_13_14_hold()
    print("ok")
