"""The planner's water-room check counts the water a map's phases add.

mapfit.kind_coverage recorded a water tower's "room" (how many of its kind
the water holds at once) on the water that lasts the whole game. On Erosion
the ice melts into water at the path phases' ends (rounds 18, 36, 54, 72,
90): the lasting water of round 1 holds 7 buccaneers, that of round 19 more
than 20. planner._water_towers_have_no_spot therefore refused the
eight-boat erosion_impoppable, which never played while chimps_ninja_sun
lost Erosion Impoppable six times (the build was later cut to seven boats
to get past it). mapfit.water_room now takes the most any phase holds
(FIT_VERSION 6).

Run: python tests/test_water_room_phases_offline.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import mapfit as F          # noqa: E402
from btd6bot import placement as P       # noqa: E402
from btd6bot import planner as PL        # noqa: E402


def test_erosion_water_grows_with_the_phases():
    model, _ = F._model_for("Erosion")
    lasting = F.room_for(model, "buccaneer", P.valid_spots(model, "buccaneer"), limit=F.WATER_ROOM_MAX)
    assert lasting == 7
    assert F.water_room(model, "buccaneer", P.valid_spots(model, "buccaneer")) == F.WATER_ROOM_MAX


def test_a_map_without_phases_keeps_its_room():
    model, _ = F._model_for("Castle Revenge")       # the moat: room for two subs
    ok = P.valid_spots(model, "sub")
    assert F.water_room(model, "sub", ok) == F.room_for(model, "sub", ok, limit=F.WATER_ROOM_MAX)


def test_the_table_lets_an_eight_boat_erosion_build_through():
    table = json.loads(F.FIT_FILE.read_text(encoding="utf-8"))
    assert table["Erosion"]["towers"]["buccaneer"]["room"] >= 8
    spec = PL.StrategySpec.__new__(PL.StrategySpec)
    spec.towers, spec.placed = {"buccaneer": [0, 5, 2]}, {"buccaneer": 8}
    assert not PL._water_towers_have_no_spot(spec, "Erosion")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
