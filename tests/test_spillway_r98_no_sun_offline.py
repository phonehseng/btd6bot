"""Spillway Impoppable, round 98: no Sun Avatar and no late sniper3 tiers (2026-12-14).

Why
---
Loss 20261214_052745 lost round 98 again (30 fortified BFBs and 8 ZOMGs,
leaked at PathTop) on the build with the third Maim MOAB sniper. The live game
bought the plan as the replay does at about 2.0x income (cm1 4-2-0 at round 96
in both), not at the 2.6x the previous fix was rated at, so sniper5 never came:
round 98 began with $10,908 waiting for ac1's $19,200 Ground Zero.

Tried at 1.8x, 2.0x and 2.3x income: sniper5 or the MOAB Eliminator before the
Ground Zero, a Sun Temple on s1, and b1 on the best-reaching legal bomb spots.
None lifted round 98. Dropping the Sun Avatar (s1 3-0-2, $24,000) and sniper3's
tiers past 1-2-0 (about $11,000) did, and lifted the weakest rounds most: at
2.0x r98 0.71 -> 0.74, r100 0.39 -> 0.81, r90 0.40 -> 0.58; at 1.8x r90
0.16 -> 0.39 and r98 0.60 -> 0.68. Lower: r85 0.79 -> 0.64, r99 0.68 -> 0.51
(2.0x).

This replaces tests/test_spillway_r93_sun_first_offline.py, which checked the
Sun Avatar's place in the plan.

Run: python tests/test_spillway_r98_no_sun_offline.py"""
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
# Income -> {round: floor}, a little under the replayed values with this change
# (before it: 2.0x r90 0.40, r98 0.71, r100 0.39; 1.8x r90 0.16, r98 0.60).
FLOORS = {2.0: {90: 0.55, 98: 0.72, 100: 0.75}, 1.8: {90: 0.35, 98: 0.65}}


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def test_no_sun_avatar_or_late_sniper3_tiers():
    steps = {(st.get("id"), st.get("to")) for st in _build()["plan"]}
    gone = {("s1", "3-0-2"), ("sniper3", "2-2-0"), ("sniper3", "2-3-0"), ("sniper3", "2-4-0")}
    assert not steps & gone, steps & gone


def test_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    low = {}
    for income, floors in FLOORS.items():
        b = copy.deepcopy(_build())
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
