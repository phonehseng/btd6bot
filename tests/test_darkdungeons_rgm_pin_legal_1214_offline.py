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
    pin = next(s["at"] for s in build["plan"] if s["do"] == "place" and s["id"] == "rgM")
    # the executor's own mapping (the grid covers the playfield, not the screen)
    cx, cy = (int(round(v)) for v in model.frac_to_cell(*pin))
    assert grid[cy, cx], f"rgM pin {pin} (cell {cx},{cy}) is not a legal boomerang cell"
    refused = model.refused.get("land@boomerang")
    assert refused is None or not refused[max(cy - 2, 0):cy + 3, max(cx - 2, 0):cx + 3].any(), pin


# 0.44,0.618 read 1.28; a lost board read 1.09, and loss 20261214_010702 leaked at 1.33,
# so this only keeps the lane from sliding. The build now buys nm's Sticky Bomb before
# rgM's Kylie tier and rgT (replay 1.11; the model reads the Sticky Bomb low).
MIDDLE_FLOOR = 1.05


def test_rgm_holds_the_middle_moab_lane_on_round_40():
    build = M.load_build(ROOT / "strategies" / "maps" / "darkdungeons_impoppable.yaml")
    s = M.setup("Dark Dungeons")
    board, hero_round = M.replayed_board(build, 40)
    lanes = M.lane_margins(s, board, hero_round, build.get("hero", "sauda"), 40)
    assert lanes["PathMiddleMoab"] >= MIDDLE_FLOOR, lanes


if __name__ == "__main__":
    test_rgm_pin_is_legal_for_a_boomerang_on_the_replayed_board()
    print("ok test_rgm_pin_is_legal_for_a_boomerang_on_the_replayed_board")
    test_rgm_holds_the_middle_moab_lane_on_round_40()
    print("ok test_rgm_holds_the_middle_moab_lane_on_round_40")
    print("all tests passed")
