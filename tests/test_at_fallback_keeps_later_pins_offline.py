"""A refused pin's fallback cells stay off a later step's exact spot.

Dark Dungeons Impoppable (2026-12-13, loss case 20261213_135439): the game
refused d5's dart pin (0.308, 0.486). The cells _at_spots offered round it
(within AT_WIDE_CELLS) reached rgM's pin (0.302, 0.626), the MOAB Press
boomerang for round 40's middle MOAB lane, and the dart was placed there at
0.302, 0.615. rgM then found "nothing legal within 15 cells of its spot",
went by role to the far left, and round 40's MOAB took the one life.
Placed by role, d5 would have kept off that spot (_reserved_cells); placed
round its own pin it did not. Executor._not_on_later_pins now drops those
cells and keeps the step's own pinned cell.

Run: python tests/test_at_fallback_keeps_later_pins_offline.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reserved_footprint_offline import Model, executor  # noqa: E402

D5 = {"do": "place", "id": "d5", "kind": "dart", "role": "dps", "at": [0.308, 0.486]}
RGM = {"do": "place", "id": "rgM", "kind": "boomerang", "role": "dps", "at": [0.302, 0.626]}
SCORE = 1e9


def test_the_lost_games_dart_cell_is_dropped_for_rgm():
    ex = executor([RGM, D5])
    own = Model.frac_to_cell(*D5["at"])
    taken = Model.frac_to_cell(0.302, 0.615)       # where d5 stood in the lost game
    far = (own[0] + 6, own[1])                     # a fallback cell nowhere near rgM
    got = ex._not_on_later_pins(D5, "dart", [(*own, SCORE), (*taken, SCORE), (*far, SCORE)])
    cells = [(x, y) for x, y, _ in got]
    assert taken not in cells, cells
    assert own in cells and far in cells, cells


def test_once_rgm_stands_its_spot_is_free_again():
    ex = executor([RGM, D5], towers=["rgM"])
    taken = Model.frac_to_cell(0.302, 0.615)
    assert ex._not_on_later_pins(D5, "dart", [(*taken, SCORE)]) == [(*taken, SCORE)]


def test_the_steps_own_pin_is_kept_even_beside_a_later_pin():
    ex = executor([RGM, D5])
    step = dict(D5, at=[0.302, 0.62])              # a build that pins two towers this close
    own = Model.frac_to_cell(*step["at"])
    assert ex._not_on_later_pins(step, "dart", [(*own, SCORE)]) == [(*own, SCORE)]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
