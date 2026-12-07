"""Steady spots on moving ground (mapgeom.steady_spots): a cell counts only
when the track really is in reach from it.

2026-12-06: the reach count came from cv2.filter2D, which leaves float
residue (~1e-14) where no track cell is in reach, and `worst > 0` took that
for reach. On Geared 69 gear cells 22-62 grid cells from the track (a
ninja reaches about 21) were "steady"; on Sanctuary a few such cells were
legal druid and alchemist spots. The residue is rounded away now.

Geared itself: no gear cell keeps the track in reach in every gear pose
(the best ones in 71-86% of the poses), so under placement's moving-ground
rule only global towers and the cells by the gears' hubs are legal there.
Run: python tests/test_steady_spots_offline.py"""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import mapgeom as G   # noqa: E402

REACH = 40.0          # a ninja's or wizard's reach, world units


def _grids(map_name):
    import optimize_builds as O
    model = O.MapSetup(map_name, "magic_only").model
    return model, G.grids_for(model)


def _true_reach(grids, reach):
    """Track cells within `reach` of every cell, counted exactly."""
    disc = G._disc(grids["proj"].units_to_cells(reach)).astype(np.float32)
    count = cv2.filter2D(grids["track"].astype(np.float32), -1, disc, borderType=cv2.BORDER_CONSTANT)
    return np.rint(count)


def test_every_steady_cell_reaches_the_track():
    for map_name in ("Geared", "Sanctuary"):
        model, grids = _grids(map_name)
        if grids is None:
            print(f"  ({map_name}: no geometry here - skipped)")
            continue
        steady = G.steady_spots(model, REACH)
        hubs = grids["moving"] & (grids["drift"] <= G.STEADY_DRIFT)   # barely move: kept as before
        reached = _true_reach(grids, REACH) > 0
        wrong = steady & ~hubs & ~reached
        assert not wrong.any(), f"{map_name}: {int(wrong.sum())} steady cells reach no track"


def test_no_gear_cell_on_geared_keeps_the_track_in_every_pose():
    model, grids = _grids("Geared")
    if grids is None:
        return
    steady = G.steady_spots(model, REACH)
    hubs = grids["moving"] & (grids["drift"] <= G.STEADY_DRIFT)
    assert not (steady & ~hubs).any()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
