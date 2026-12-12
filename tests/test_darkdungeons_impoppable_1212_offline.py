"""Dark Dungeons Impoppable: lead and MOAB answers on the lanes they leaked on (2026-12-12).

Losses (logs/journal/20261211_*_DarkDungeons_impoppable.jsonl, loss cases in
~/.btd6bot_cache/losses):
- darkdungeons_impoppable lost round 30 twice to nine leads (PathRight once,
  PathMiddle once; the stills also show leads at the top of PathLeft) with the
  model at 1.85. Its right-lane lead poppers r1/r2 stood at x 0.655, where the
  wall leaves them 24-26 units of PathRight: they popped 2 and 0 bloons all
  game. The only other lead poppers were the two Hot Shots tacks at the lane
  entrances, and the bombs came after round 40.
- It lost round 40 once to a MOAB on PathMiddleMoab beside bm1 (0-2-2, no
  MOAB damage of its own yet).
- darkdungeons_impoppable_guide lost round 23 on PathLeft; its p3 spike, moved
  off a refused cell in 0db4501e, landed on a cell that reaches no lane.

Changes checked here: r1 and r2 stand where they reach PathRight, bm1 (middle)
and bm2 (left) come before the Flash Bomb ninja so each lane has a deep lead
popper before round 28, bm1 is a MOAB Mauler before the round-40 buys, and the
guide's p3 reaches the middle lanes. Pin legality is in
tests/test_impoppable_dd_sc_1206c_offline.py.
Run: python tests/test_darkdungeons_impoppable_1212_offline.py"""
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import optimize_builds as O     # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

LANES = {"PathMiddle": 0, "PathRight": 1, "PathLeft": 2, "PathMiddleMoab": 3}
MIN_REACH = 35   # track units of a lane a tower must see to count as covering it


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def _setup():
    IB.use_live_maps()
    setup = O.MapSetup("Dark Dungeons", "impoppable")
    setup.use_live_sight()
    return setup


def _reach(setup, step):
    """Track units of each route the placed tower sees with its base range."""
    spot = setup.cell_spot(setup.model.frac_to_cell(*step["at"]))
    zones = setup.track.zones(spot.x, spot.z, D.profile(step["kind"], (0, 0, 0)).range, sight=setup.sight)
    return [z.length if z else 0.0 for z in zones]


def _places(build):
    return {st["id"]: st for st in build["plan"] if st["do"] == "place"}


def _index(build, do, tid, to=None):
    for i, st in enumerate(build["plan"]):
        if st["do"] == do and st.get("id") == tid and (to is None or st.get("to") == to):
            return i
    raise AssertionError((do, tid, to))


def test_each_lead_popper_reaches_its_lane():
    setup, places = _setup(), _places(_build("darkdungeons_impoppable"))
    want = {"r1": "PathRight", "r2": "PathRight", "bm1": "PathMiddle", "bm2": "PathLeft"}
    short = {tid: lane for tid, lane in want.items()
             if _reach(setup, places[tid])[LANES[lane]] < MIN_REACH}
    assert not short, short


def test_bombs_come_before_the_flash_bomb_ninja_and_maul_before_round_40_buys():
    b = _build("darkdungeons_impoppable")
    nm = _index(b, "place", "nm")
    assert _index(b, "place", "bm1") < nm and _index(b, "place", "bm2") < nm
    # the MOAB Mauler right after the round-40 game's last buy (d4 0-2-4)
    assert _index(b, "upgrade", "bm1", "0-3-2") < _index(b, "upgrade", "d5", "1-0-4")


def test_guide_spike_and_its_alchemist_reach_a_lane():
    setup, places = _setup(), _places(_build("darkdungeons_impoppable_guide"))
    reach = _reach(setup, places["p3"])
    assert reach[LANES["PathMiddle"]] >= MIN_REACH and reach[LANES["PathMiddleMoab"]] >= MIN_REACH, reach
    p3, a3 = places["p3"]["at"], places["a3"]["at"]
    assert abs(p3[0] - a3[0]) < 0.05 and abs(p3[1] - a3[1]) < 0.07, (p3, a3)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
