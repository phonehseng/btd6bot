"""The hero is placed on a legal cell even when none reaches the track (2026-12-14).

Why
---
Erosion Impoppable lost five games in a row (rounds 56-63, last loss case
20261214_030541) without its hero ever being placed: the hero's lasting
ground is a thin strip at the map's right edge, a sniper re-placed by role
took the cells round the hero's pin, and the rest of the strip does not
reach the live path's track. pick_spots' reach floor refused every cell and
_any_legal_spot answered [] for the hero, so each game logged eight "no spot
accepted for the hero" lines and Benjamin's Cyber Cash - which the build's
replay counts - never came.

A hero levels and its income and abilities work wherever it stands, so the
last resort (_any_legal_spot -> SpotsMixin._hero_anywhere) now offers the
legal cells nearest the hero's pin, keeping a later step's pinned cells free
while anything else is left.

Run: python tests/test_hero_any_legal_cell_offline.py"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot.executor_spots import SpotsMixin  # noqa: E402


class FakeMap:
    """A 20x20 cell map whose 'fractions' are cell numbers / 20."""

    @staticmethod
    def frac_to_cell(x, y):
        return x * 20, y * 20


class FakeExecutor(SpotsMixin):
    """Only what _any_legal_spot / _hero_anywhere read."""

    def __init__(self, valid, reserved=()):
        self.m = FakeMap()
        self.failed_spots = set()
        self.g = SimpleNamespace(hero="benjamin", towers={})
        self._valid = valid
        self._reserved = list(reserved)

    def _legal_cells(self, kind):
        return self._valid

    def _reserved_cells(self, step, kind=None):
        return self._reserved

    def _at_now(self, at):
        return at


def _strip():
    """Legal ground: the right-hand column only (x = 19), as Erosion's lasting strip."""
    valid = np.zeros((20, 20), bool)
    valid[:, 19] = True
    return valid


def test_hero_takes_the_legal_cell_nearest_its_pin():
    ex = FakeExecutor(_strip())
    step = {"do": "place", "id": "hero", "kind": "hero", "at": [0.95, 0.5]}   # cell (19, 10)
    spots = ex._any_legal_spot("hero", step)
    assert spots, "the hero must get a spot when legal ground is left"
    assert spots[0][:2] == (19, 10), spots[0]


def test_hero_keeps_a_later_pin_free_while_it_can():
    ex = FakeExecutor(_strip(), reserved=[(19, 10, 3)])
    step = {"do": "place", "id": "hero", "kind": "hero", "at": [0.95, 0.5]}
    spots = ex._any_legal_spot("hero", step)
    assert spots and all((x - 19) ** 2 + (y - 10) ** 2 >= 9 for x, y, _ in spots), spots


def test_no_legal_ground_still_means_no_spot():
    ex = FakeExecutor(np.zeros((20, 20), bool))
    assert ex._any_legal_spot("hero", {"kind": "hero", "at": [0.5, 0.5]}) == []


if __name__ == "__main__":
    test_hero_takes_the_legal_cell_nearest_its_pin()
    test_hero_keeps_a_later_pin_free_while_it_can()
    test_no_legal_ground_still_means_no_spot()
    print("ok")
