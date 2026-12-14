"""An answer tower never takes the ground a later plan step's tower needs.

Dark Dungeons Impoppable (2026-12-14, loss case 20261214_080742, round 77):
the build pins two Heli Pilots, h1 at [0.542, 0.479] and h2 at [0.51, 0.6],
for its late MOAB damage. At round 54 the blimp ramp bought an ace
("ans_blimps_ace"). Keeping both heli footprints free left it no spot, so
the pick fell back to the flat RESERVED_CELLS distance and put the ace at
(0.542, 0.564): 10 and 7 cells from the heli pins, where an ace and a heli
need 13.4 side by side. The heli fits on only 169 cells of the empty map;
with the ace there, 0 were left. Both helis were "given up after 0 refused
spots" at round 60, and round 77's 11 MOABs and 5 BFBs took the one life
with $21,968 unspent.

Executor._may_crowd_later_pins now refuses that fallback to answer towers:
plan, fill and opener steps keep it. Checked here on the map's geometry
(the lost board, from the case's journal) and on a bare Executor.

Run: python tests/test_answer_tower_keeps_later_pins_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import mapgeom as G  # noqa: E402
from btd6bot import placement as P  # noqa: E402
from btd6bot import strategy as S  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402
from btd6bot.maplearn import MapModel  # noqa: E402

MAP = "Dark Dungeons"
H1 = {"do": "place", "id": "h1", "kind": "heli", "role": "dps", "at": [0.542, 0.479]}
H2 = {"do": "place", "id": "h2", "kind": "heli", "role": "dps", "at": [0.51, 0.6]}
ACE = {"do": "place", "id": "ans_blimps_ace", "kind": "ace", "role": "dps",
       "segment": [0.0, 0.7], "lane": "blimp"}
ACE_SPOT = (0.5424, 0.5639)          # where the ramp's ace stood in the lost game
P.PROVEN_DISABLED = True             # the map file alone, nothing learned


def _model():
    m = MapModel(MAP, LAYOUTS["16:10"]["playfield"])
    geom = G.load(MAP)
    assert geom is not None, "no geometry for Dark Dungeons"
    G.apply(m, geom)
    return m


class Game:
    hero = "sauda"
    towers = {}


def executor(m, plan):
    ex = S.Executor.__new__(S.Executor)
    ex.m, ex.g, ex.plan, ex.strat = m, Game(), plan, {"fill": []}
    ex._pose_round = lambda: None       # no moving platforms: `at` stays where it is written
    return ex


def test_the_lost_aces_cell_was_inside_the_heli_footprints_only():
    m = _model()
    ex = executor(m, [H1, H2])
    reserved = ex._reserved_cells(ACE, "ace")
    assert len(reserved) == 2
    ax, ay = m.frac_to_cell(*ACE_SPOT)
    for rx, ry, gap in reserved:
        d2 = (ax - rx) ** 2 + (ay - ry) ** 2
        assert d2 < gap ** 2                      # the whole footprint gap says no ...
        assert d2 >= S.RESERVED_CELLS ** 2        # ... the flat distance let it through


def test_both_heli_pins_fit_on_the_empty_map_and_the_ace_alone_removes_them():
    m = _model()
    empty = P.valid_spots(m, "heli")
    for st in (H1, H2):
        cx, cy = m.frac_to_cell(*st["at"])
        assert empty[cy, cx], st["id"]
    ax, ay = m.frac_to_cell(*ACE_SPOT)
    with_ace = P.valid_spots(m, "heli", towers=[(ax, ay, "ace", None)])
    for st in (H1, H2):
        cx, cy = m.frac_to_cell(*st["at"])
        assert not with_ace[cy, cx], st["id"]


def test_answer_towers_may_not_crowd_later_pins_plan_steps_may():
    ex = executor(_model(), [H1, H2])
    assert not ex._may_crowd_later_pins(ACE)
    assert not ex._may_crowd_later_pins(dict(ACE, id="ans_blimps_ace2"))
    for step in (H1, {"do": "place", "id": "starter", "kind": "dart"},
                 {"do": "place", "id": "opener", "kind": "dart"}, {}, None):
        assert ex._may_crowd_later_pins(step), step


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
