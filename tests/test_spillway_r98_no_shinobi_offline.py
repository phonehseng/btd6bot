"""Spillway Impoppable, round 98: no Shinobi Tactics ninja in the late plan (2026-12-12).

Why
---
The 16:32 game (loss case 20261212_171127) lost round 98 a third time: ZOMGs
leaked at the top of the map while the Cripple MOAB sniper cm1 was still
getting its last tier. The live purchases matched the Double Cash replay
within a round, so the plan itself had too little money for its end.

On the round-98 board as the replay buys it, taking each tower away in turn
showed the Shinobi Tactics ninja n4 (0-4-0, $8,535, bought around round 87)
lowered no round from 90 to 100: its buff reaches only ninjas in its own
small range. It is gone, and the Maim and Cripple MOAB snipers come about a
round sooner. Replayed: Double Cash r94 0.74 -> 0.87, r96 0.72 -> 0.83,
r97 0.77 -> 0.90; 1.5x income r96 0.37 -> 0.42, r98 0.33 -> 0.38.

cm1 also moved from [0.323, 0.078] to [0.307, 0.121]: on the first spot the
tower was placed but could never be selected, and the bot paid for a second.

Run: python tests/test_spillway_r98_no_shinobi_offline.py"""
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
# Floors a little under the replayed values (with n4: 0.74, 0.72, 0.77; 0.37, 0.33).
FLOORS = {2.0: {94: 0.82, 96: 0.8, 97: 0.85}, 1.5: {96: 0.4, 98: 0.36}}


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def test_no_shinobi_ninja_in_the_plan():
    assert not [st for st in _build()["plan"] if st.get("id") == "n4"]


def test_cripple_moab_sniper_is_off_the_top_edge():
    place = next(st for st in _build()["plan"] if st.get("id") == "cm1" and st["do"] == "place")
    assert place["at"][1] > 0.1, place


def test_late_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    build = _build()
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
