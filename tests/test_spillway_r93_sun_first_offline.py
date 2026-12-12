"""Spillway Impoppable, round 93: the Sun Avatar before the late super/sniper tiers (2026-12-12).

Why
---
The 14:27 game (loss case 20261212_150058) reached round 84 with the plan's
next step the Sun Avatar (s1 -> 3-0-2, $24,000). The blimp check read rounds
85-93 short, found that step out of reach before each of them, and spent the
cash off-plan instead (two ace answers, the starter's $17,880 Elite Defender).
The plan never got past the Sun Avatar, so the two Maim MOAB snipers queued
behind it (the round-98 fix) never came, and round 93 took the one life.

The Sun Avatar now comes before super1 1-3-0/2-3-0 and sniper3 2-4-0, so the
plan asks for it about four rounds earlier, before the blimp rounds press.
Replayed, no round is lower and some rise: Double Cash r82 1.49 -> 1.65;
1.5x income r92 0.45 -> 0.52 and r94 0.39 -> 0.49.

Run: python tests/test_spillway_r93_sun_first_offline.py"""
import copy
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

SID = "spillway_impoppable"
# Floors a little under the replayed values (the old order: 1.49, 0.45, 0.39).
FLOORS = {2.0: {82: 1.6}, 1.5: {92: 0.5, 94: 0.45}}


def _plan():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))["plan"]


def _index(plan, tid, to):
    return next(i for i, st in enumerate(plan) if st.get("id") == tid and st.get("to") == to)


def test_sun_avatar_comes_before_the_late_tiers():
    plan = _plan()
    sun = _index(plan, "s1", "3-0-2")
    assert sun < _index(plan, "super1", "1-3-0")
    assert sun < _index(plan, "sniper3", "2-4-0")


def test_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    build = yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))
    low = {}
    for income, floors in FLOORS.items():
        b = copy.deepcopy(build)
        b["optimizer"] = {"scenario": {"income_multiplier": income}}
        m = IB.rate(b, rounds=set(floors))
        low.update({(income, r): round(m[r], 2) for r, floor in floors.items() if m[r] < floor})
    assert not low, low


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
