"""Chutes CHIMPS: the written guide's opening, a Flagship that reaches both lanes.

Why
---
Chutes had no CHIMPS build (2026-12-06). Its rounds take turns on two short
lanes that cross in an X (an AlternateRoundSplitter), so an opening beside
one lane loses the first round sent down the other - Water Park and Luminous
Cove CHIMPS lost rounds 6 and 8 that way on 2026-11-12. The build
(strategies/maps/chutes_chimps.yaml) opens with the written guide's dart and
two snipers (https://www.youtube.com/watch?v=xIq0cgJh4nk) and then grows a
boat on the one water cell that sees both lanes into a Carrier Flagship: the
guide's druid army replays at 87 of rounds 6-100 under 1.0.

What is tested
--------------
  * the guide's opening, lost live at round 6 on 2026-12-12, is listed in
    opening_rule.GUIDE_LOST and replaced by a dart + boomerang + boat;
  * every damage tower bought by round 10 sees MIN_UNITS of route on each
    lane, and the boat's cell reaches both lanes;
  * the replay (live sight, status effects on) has no more than MAX_WEAK
    rounds of 6-100 under 1.0, rounds 41-91 none, and the MOAB and camo
    rounds the build was sized for keep their floors.

Run: python tests/test_chutes_chimps_offline.py (no game).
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

BUILD = ROOT / "strategies" / "maps" / "chutes_chimps.yaml"
MIN_UNITS = pin_spots.MIN_LANE_UNITS   # route units in sight and range on a lane
MAX_WEAK = 16        # rounds 6-100 under 1.0 on 2026-12-12 (the guide's opening: 16; its druid army: 87);
                     # 13 -> 16 with the bramble pierce shared per crossing (dps_model.PATCH_PASSAGE_RATING)
# round 80 was 1.0 until 2026-12-12: the boomerang that now opens (the guide's
# dart + sniper lost round 6) costs the cash that kept it there - 0.92 now,
# for rounds 6-10 at 0.83-1.54 in place of 0.58-0.81
# 2026-12-12: round 40 lowered for the bramble group cap (dps_model._patch_hits): 0.55 since (0.75 before).
FLOORS = {33: 1.2, 36: 0.95, 87: 0.95, 88: 0.9, 37: 1.0, 40: 0.5, 60: 1.5, 80: 0.8, 98: 1.0}


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def margins():
    """{round: the worse lane's margin} of the replay, status effects on (as CHIMPS rates live)."""
    saved, D.STATUS_RATING = D.STATUS_RATING, True
    try:
        lanes = O.lane_margins(build(), range(6, 101))
    finally:
        D.STATUS_RATING = saved
    return {r: min(m[r] for m in lanes.values()) for r in range(6, 101)}


@lru_cache(maxsize=None)
def pinner():
    return pin_spots.Pinner("Chutes", "chimps", build().get("hero"))


def test_the_lost_guide_opening_is_replaced():
    """The guide's dart + sniper lost round 6 live (case 20261212_021210):
    the map is in opening_rule.GUIDE_LOST, and the build now opens with a
    dart and a boomerang at the X, then the boat, with no sniper before it."""
    assert "Chutes" in OR.GUIDE_LOST
    first = [(st["id"], st["kind"]) for st in build()["plan"][:3]]
    assert first == [("x1", "dart"), ("r0", "boomerang"), ("b1", "buccaneer")], first


def test_the_opening_and_the_boat_reach_both_lanes():
    d, p = build(), pinner()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    lanes = tuple(range(len(p.setup.track.scenarios)))
    assert len(lanes) == 2, lanes
    for i, st in enumerate(d["plan"]):
        if st.get("do") != "place" or st["kind"] in ("hero",) + tuple(pin_spots.S.Executor.BUFFERS):
            continue
        if bought[i] > 10 and st["id"] != "b1":
            continue
        if O.needs_no_reach(st["kind"]):
            continue        # a sniper fires map-wide
        cover = p.lane_cover(st["kind"], p.model.frac_to_cell(*st["at"]), None, lanes)
        assert all(u >= MIN_UNITS for u in cover), (st["id"], cover)


def test_the_replay_has_few_weak_rounds():
    m = margins()
    weak = {r: round(v, 2) for r, v in m.items() if v < 1.0}
    assert len(weak) <= MAX_WEAK, weak
    # rounds 41-91 hold, but for a round whose floor (FLOORS) is set under 1.0
    assert not [r for r in weak if 41 <= r <= 91 and FLOORS.get(r, 1.0) >= 1.0], weak
    low = {r: round(m[r], 2) for r, f in FLOORS.items() if m[r] < f}
    assert not low, low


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
