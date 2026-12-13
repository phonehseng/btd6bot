"""A buffer placed where it buffs the most towers keeps off a later step's exact spot.

Midnight Mansion Impoppable (2026-12-12, loss case 20261212_195417): at
round 33 reinforce bought "another alchemist" (a buffer step with no `near`).
Executor._spots_widening sends such a step straight to _buff_spots, which
did not look at the build's reserved spots, and the alchemist stood at cell
(112, 14), 2 cells from sn5's pin [0.59, 0.164]. sn5 was refused at round 70
and given up, so the late plan's Elite Sniper never stood, and round 81's
BFBs took the one life.

_buff_spots now skips the cells _reserved_cells keeps for later place steps,
as _pick_spots_ranked does. Offline: a bare Executor on the playfield of the
live layout, with the buff count and the legal ground stubbed.

Run: python tests/test_buffer_reserved_offline.py"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import strategy as S  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402
from btd6bot.maplearn import GRID  # noqa: E402

PF = LAYOUTS["16:10"]["playfield"]
SN5 = {"do": "place", "id": "sn5", "kind": "sniper", "role": "dps", "at": [0.59, 0.164]}
ANOTHER_ALCH = {"do": "place", "kind": "alchemist", "role": "dps", "segment": [0.2, 1.0]}


class Model:
    """The parts of a MapModel the reservation reads."""
    playfield = PF

    @staticmethod
    def frac_to_cell(x, y):
        return (int((x - PF[0]) / (PF[2] - PF[0]) * GRID[0]),
                int((y - PF[1]) / (PF[3] - PF[1]) * GRID[1]))


STARTER = Model.frac_to_cell(0.548, 0.164)   # the starter sniper the alchemist buffs
SN5_CELL = Model.frac_to_cell(*SN5["at"])


def executor(plan, towers=()):
    """An Executor whose only damage tower is the starter sniper, on a map
    whose legal ground is one row through the starter and sn5's pin; a cell
    buffs the starter when it lies within 12 cells of it, and the closer
    the better (so the cell on sn5's pin side ranks high)."""
    ex = S.Executor.__new__(S.Executor)
    starter = SimpleNamespace(tid="starter", kind="sniper", x=0.548, y=0.164)
    placed = {tid: SimpleNamespace(tid=tid, kind="sniper", x=0, y=0) for tid in towers}
    ex.m, ex.plan, ex.strat = Model(), plan, {"fill": []}
    ex.g = SimpleNamespace(hero="obyn", towers={"starter": starter, **placed})
    ex._pose_round = lambda: None
    ex.failed_spots = set()
    valid = np.zeros((GRID[1], GRID[0]), bool)
    valid[STARTER[1], STARTER[0] - 12:STARTER[0] + 13] = True
    valid[STARTER[1], STARTER[0] - 3:STARTER[0] + 4] = False     # the starter's own footprint
    ex._legal_cells = lambda kind: valid
    ex._blocked_for = lambda kind: np.zeros_like(valid)
    ex._buffed = lambda kind, x, y, named=None: (
        13 - abs(x - STARTER[0]) if abs(x - STARTER[0]) <= 12 and y == STARTER[1] else 0)
    return ex


def _near(cell, other, gap):
    return (cell[0] - other[0]) ** 2 + (cell[1] - other[1]) ** 2 < gap ** 2


def test_another_alchemist_keeps_off_sn5s_pin():
    ex = executor([SN5])
    (_, _, gap), = ex._reserved_cells(ANOTHER_ALCH, "alchemist")
    spots = ex._buff_spots("alchemist", ANOTHER_ALCH)
    assert spots, "the alchemist still finds a cell beside the starter"
    for x, y, _ in spots:
        assert not _near((x, y), SN5_CELL, gap), ((x, y), SN5_CELL, gap)
    # on the left of the starter, the side away from sn5's pin
    assert spots[0][0] < STARTER[0]


def test_the_lost_games_cell_was_offered_before():
    # without the plan step nothing is reserved: the right side, sn5's pin
    # among it, is offered as before (that is where the alchemist stood)
    spots = executor([])._buff_spots("alchemist", ANOTHER_ALCH)
    assert any(_near((x, y), SN5_CELL, S.RESERVED_CELLS) for x, y, _ in spots)


def test_once_sn5_stands_its_ground_is_free_again():
    spots = executor([SN5], towers=["sn5"])._buff_spots("alchemist", ANOTHER_ALCH)
    assert any(_near((x, y), SN5_CELL, S.RESERVED_CELLS) for x, y, _ in spots)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
