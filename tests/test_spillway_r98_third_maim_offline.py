"""Spillway Impoppable, round 98: a third Maim MOAB sniper before the MOAB Eliminator (2026-12-13).

Why
---
Three more games lost round 98 (30 fortified BFBs and 8 ZOMGs; cases
20261212_185015, 20261213_013044 and 20261213_105501). By round 96 the live
games had bought every plan step but the last, the $31,200 MOAB Eliminator
(b1 0-5-0), and plan_first kept the cash for it: round 98 began with $13,610
and $5,125 unspent in two of the games.

So a third Maim MOAB sniper, sniper5 (4-0-0, bought tier by tier), comes
before the Eliminator and turns that pooled money into blimp damage. On the
replayed board at 2.6x income (about as far as the live games got) round 98
goes 0.87 -> 0.98, rounds 96-97 rise a little and round 100 falls by 0.02.
Moving the Eliminator earlier instead was tried and lowered round 98 to 0.45:
it takes money from the Maim MOABs that the model rates higher per dollar.

Run: python tests/test_spillway_r98_third_maim_offline.py"""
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
# The income at which the replay gets as far as the live games did (every
# step but the Eliminator by round 96), and floors a little under the
# replayed values with sniper5 (without it: 0.87 at round 98, 1.18 at 97).
INCOME = 2.6
# Round 97: 1.2 until 2026-12-14, when dropping the Sun Avatar took it to 1.18
# (test_spillway_r98_no_sun_offline; the live games reach about 2.0x, not 2.6x).
FLOORS = {97: 1.15, 98: 0.95}


def _plan():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))["plan"]


def test_third_maim_sniper_comes_before_the_eliminator():
    """sniper5 is placed and taken to Maim MOAB (4-0-0) before b1 0-5-0."""
    plan = _plan()
    keys = [(st["do"], st.get("id"), st.get("to")) for st in plan]
    place = keys.index(("place", "sniper5", None))
    maim = keys.index(("upgrade", "sniper5", "4-0-0"))
    eliminator = keys.index(("upgrade", "b1", "0-5-0"))
    assert place < maim < eliminator, (place, maim, eliminator)


def test_round_98_replays_over_its_floor():
    IB.use_live_maps()
    D.STATUS_RATING = True
    build = yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))
    b = copy.deepcopy(build)
    b["optimizer"] = {"scenario": {"income_multiplier": INCOME}}
    m = IB.rate(b, rounds=set(FLOORS))
    low = {r: round(m[r], 2) for r, floor in FLOORS.items() if m[r] < floor}
    assert not low, low


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
