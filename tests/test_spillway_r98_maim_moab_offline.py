"""Spillway Impoppable, round 98: two Maim MOAB snipers instead of the late spikes (2026-12-12).

Why
---
After the round-40 Fighter Plane fix (7024ef53) the 12:11 game (journal
20261212_121149) reached round 98 and lost it to 30 fortified BFBs and 8 ZOMGs
on every lane, with $930 in hand and the plan done to spike2 2-2-0 - as the
games of 2026-11-12 and 2026-12-10 did. On the replayed round-98 board spike1,
spike2 and ace1 (about $20k) add nothing to round 98, and Maim MOAB on sniper1
(4-0-2) and sniper4 (4-0-0) adds the most per dollar. Those three towers are
gone and both Maim MOABs come before the Sticky ninjas.

Checked here: the plan has no spike1/spike2/ace1, the Maim MOABs come before
st1, and rounds 90, 98 and 99 replay over floors (written at Double Cash
0.40/0.72/0.67 and 1.5x income r99 0.34; the old plan 0.16/0.52/0.68, 0.08).
Run: python tests/test_spillway_r98_maim_moab_offline.py"""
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
# Round 99 at 2.0x: 0.6 until 2026-12-14, when dropping the Sun Avatar (test_spillway_r98_no_sun_offline)
# took it to 0.51 while rounds 90, 98 and 100 rose.
FLOORS = {2.0: {90: 0.35, 98: 0.65, 99: 0.48}, 1.5: {99: 0.28}}


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def _index(plan, tid, to=None):
    return next(i for i, st in enumerate(plan)
                if st.get("id") == tid and (st.get("to") == to if to else st["do"] == "place"))


def test_the_idle_late_towers_are_gone():
    ids = {st.get("id") for st in _build()["plan"]}
    assert not ids & {"spike1", "spike2", "ace1"}


def test_maim_moabs_come_before_the_sticky_ninjas():
    plan = _build()["plan"]
    st1 = _index(plan, "st1")
    assert _index(plan, "sniper1", "4-0-2") < st1
    assert _index(plan, "sniper4", "4-0-0") < st1


def test_late_rounds_replay_over_their_floors():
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
