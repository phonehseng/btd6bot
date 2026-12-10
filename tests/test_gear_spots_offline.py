"""Spots on a turning gear come after fixed ground and are tried a few at a time.

Geared Impoppable (2026-12-09 23:55, logs/stalls/stall_20261209_235511.txt):
plan step s3's sniper took ten refused clicks in a row (1.6 s each, a 16 s
stall inside one plan tick) because the ranking's best cells all lay on the
gears, and the game refuses a click on a gear that has turned away from the
cell. Executor.pick_spots now puts fixed ground first and offers at most
GEAR_SPOTS_PER_HOLD gear spots per pick-up; the researched spot of a step
keeps its place. Offline: the executor with a fake game, a ramp that ranks the
right half of the map first, and a rotor grid covering that half.
Run: python tests/test_gear_spots_offline.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_blind_spot_offline as B   # noqa: E402  (the fakes and the ramp ranking)
from btd6bot import strategy as S     # noqa: E402

class BlockingLedgeModel(B.LedgeModel):
    """The ramp ranking, with the cells of `extra_block` scored 0 as the real
    MapModel.score_spots does."""

    def score_spots(self, rc, seg, occupied, near=None, extra_block=None, **kw):
        cover = super().score_spots(rc, seg, occupied, near=near, **kw)
        if extra_block is not None:
            cover = np.where(extra_block, 0.0, cover).astype(np.float32)
        return cover


STEP = {"do": "place", "id": "s3", "kind": "sniper", "role": "dps"}
N = 8


def _gear_executor(gear_cols):
    """Executor whose gears cover the columns from `gear_cols` on (the best-ranked half)."""
    reach = np.ones((B.LedgeModel.H, B.LedgeModel.W), np.float32)
    ex = B.executor(reach)
    ex.m = BlockingLedgeModel()
    rotor = np.zeros((B.LedgeModel.H, B.LedgeModel.W), bool)
    rotor[:, gear_cols:] = True
    ex._rotor_ground = lambda: rotor
    return ex, rotor


def _offered(ex, step=STEP, n=N):
    return B._with_fakes(lambda: ex.pick_spots(step["kind"], step, n=n))


def test_gear_spots_are_capped_and_behind_fixed_ground():
    ex, rotor = _gear_executor(B.LedgeModel.W // 2)
    spots = _offered(ex)
    on_gear = [bool(rotor[cy, cx]) for cx, cy, _ in spots]
    assert len(spots) == N, spots
    assert sum(on_gear) <= S.Executor.GEAR_SPOTS_PER_HOLD, on_gear
    assert on_gear == sorted(on_gear), f"a gear spot ahead of fixed ground: {on_gear}"


def test_map_without_gears_keeps_the_plain_ranking():
    reach = np.ones((B.LedgeModel.H, B.LedgeModel.W), np.float32)
    ex = B.executor(reach)
    ex._rotor_ground = lambda: None
    plain = B._with_fakes(lambda: ex._pick_spots_ranked("sniper", STEP, N))
    assert _offered(ex) == plain


def test_researched_spot_keeps_first_place_on_a_gear():
    ex, rotor = _gear_executor(0)           # every cell is gear
    exact = (10, 10, S.Executor.RESEARCHED_SCORE)
    near = [(10, 14, S.Executor.RESEARCHED_SCORE), (14, 10, S.Executor.RESEARCHED_SCORE),
            (6, 10, S.Executor.RESEARCHED_SCORE), (10, 6, S.Executor.RESEARCHED_SCORE),
            (14, 14, S.Executor.RESEARCHED_SCORE)]
    kept = ex._gear_spots_last([exact] + near, N)
    assert kept[0] == exact
    assert len(kept) == 1 + S.Executor.GEAR_SPOTS_PER_HOLD, kept


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
