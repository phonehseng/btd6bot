"""Midnight Mansion Impoppable, round 40: Maim MOAB first, paintings bought (2026-12-12).

Why
---
Two games lost round 40 to its single MOAB (journals 20261212_090356 and
20261212_124816, Path1, past n2's Sticky Bomb); the 11:16 game bought the
same things to round 39, held round 40 and reached round 91. All three held
about $5,000 from round 23 to 32 for the Sticky Bomb, then spent rounds 33-39
on Bloonjitsu, a 3-2-0 alchemist and Sharp Shooter, and stood round 40 at a
forecast of 0.15-0.17. The alchemist only buffs the 1-0-0 starter beside it
and adds nothing to round 40 in the model; sn1's Maim MOAB (4-2-0, global,
both routes) adds the most. The plan now buys it straight after sn1's 3-2-0,
the Sticky Bomb after Sharp Shooter and the alchemist's 2-2-0/3-2-0 after n4.

sn1's and n4's pins lie under the left and right paintings. Every game found
"nothing legal" at the pins and clicked refused spots; the right painting was
bought only in round 39 (once after a click that found no removal box) and
sn1 twice stood elsewhere. `do: clear` steps buy each painting right before
its tower.

Checked here: the order, the clear steps, and round 40 (and 38) replaying
over floors at Double Cash and at 1.5x income (0.48/0.33 when written; the
old order 0.27/0.10).
Run: python tests/test_midnightmansion_r40_maim_moab_offline.py"""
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

SID = "midnightmansion_impoppable"
# {income multiplier: {round: floor}}; written at 0.48/0.53 (2.0) and 0.33/0.31 (1.5)
FLOORS = {2.0: {38: 0.45, 40: 0.42}, 1.5: {38: 0.27, 40: 0.28}}


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def _index(plan, tid, to=None):
    return next(i for i, st in enumerate(plan)
                if st.get("id") == tid and (st.get("to") == to if to else st["do"] == "place"))


def _clear_index(plan, name):
    return next(i for i, st in enumerate(plan) if st["do"] == "clear" and st.get("obstacle") == name)


def test_maim_moab_comes_before_sticky_bomb_and_alchemist():
    plan = _build()["plan"]
    maim = _index(plan, "sn1", "4-2-0")
    assert maim == _index(plan, "sn1", "3-2-0") + 1
    assert maim < _index(plan, "n2", "2-0-4")
    assert maim < _index(plan, "a1", "2-2-0") < _index(plan, "a1", "3-2-0")


def test_paintings_are_bought_right_before_the_towers_under_them():
    plan = _build()["plan"]
    assert _clear_index(plan, "RemovableLeft") == _index(plan, "sn1") - 1
    # n4 left the right painting on 2026-12-13 (its pin there was under the
    # live reach floor), so the right painting is no longer bought for it
    assert not any(st["do"] == "clear" and st.get("obstacle") == "RemovableRight" for st in plan)


def test_round_40_replays_over_its_floors():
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
