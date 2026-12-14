"""Dark Dungeons Impoppable: rgM's pin must be a cell the live map file lets a boomerang stand on.

Loss 20261213_233805 (round 40): the old pin 0.302,0.626 had no legal boomerang cell within 15 cells,
so rgM was placed by role on the left lane and the middle MOAB lane had no MOAB Press.

Run: python tests/test_darkdungeons_rgm_pin_legal_1214_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import moab_lane_support as M  # noqa: E402
from btd6bot import placement as P  # noqa: E402


def test_rgm_pin_is_legal_for_a_boomerang_on_the_replayed_board():
    build = M.load_build(ROOT / "strategies" / "maps" / "darkdungeons_impoppable.yaml")
    model = M.setup("Dark Dungeons").model
    board, _ = M.replayed_board(build, 35)
    towers = [(at[0], at[1], kind, None) for tid, (kind, at, _) in board.items() if tid != "rgM"]
    grid = P.valid_spots(model, "boomerang", None, towers)
    rows, cols = grid.shape
    pin = next(s["at"] for s in build["plan"] if s["do"] == "place" and s["id"] == "rgM")
    assert grid[int(pin[1] * rows), int(pin[0] * cols)], f"rgM pin {pin} is not a legal boomerang cell"


if __name__ == "__main__":
    test_rgm_pin_is_legal_for_a_boomerang_on_the_replayed_board()
    print("ok test_rgm_pin_is_legal_for_a_boomerang_on_the_replayed_board")
    print("all tests passed")
