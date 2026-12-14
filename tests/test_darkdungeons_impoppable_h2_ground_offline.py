"""Dark Dungeons Impoppable: the second Heli Pilot's pin keeps its ground (2026-12-14).

Loss case 20261214_092315 (round 89): the plan placed n7, a bare 0-0-0 ninja, at
[0.47, 0.539] around round 45. It popped 6 bloons in 18 rounds. At round 63 the
game refused h2 (heli) at its pin [0.51, 0.6] "beside n7"; with n7 on the board the
map file leaves the heli just 3 legal cells (19 without it), so h2 was given up for
the game and rounds 87-89's fortified MOABs and BFBs met one heli instead of two.

n7 is out of the build. This test pins that no plan tower placed before h2 stands
as close to h2's pin as n7 did, and that h2's pin is legal on the empty map.

Run: python tests/test_darkdungeons_impoppable_h2_ground_offline.py"""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import mapgeom as G  # noqa: E402
from btd6bot import placement as P  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402
from btd6bot.maplearn import MapModel  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "darkdungeons_impoppable.yaml"
N7_AT = (0.47, 0.539)        # the ninja the game refused h2 beside
P.PROVEN_DISABLED = True     # the map file alone, nothing learned


def _cells_apart(m, a, b):
    """Distance in map-model cells between two screen fractions."""
    ax, ay = m.frac_to_cell(*a)
    bx, by = m.frac_to_cell(*b)
    return math.hypot(ax - bx, ay - by)


def test_no_tower_before_h2_stands_where_n7_did():
    plan = yaml.safe_load(BUILD.read_text(encoding="utf-8"))["plan"]
    m = MapModel("Dark Dungeons", LAYOUTS["16:10"]["playfield"])
    G.apply(m, G.load("Dark Dungeons"))
    h2 = next(st for st in plan if st.get("id") == "h2" and st.get("do") == "place")
    assert P.valid_spots(m, "heli")[m.frac_to_cell(*h2["at"])[::-1]], "h2's pin is not heli ground"
    n7_gap = _cells_apart(m, N7_AT, h2["at"])
    for st in plan[:plan.index(h2)]:
        if st.get("do") == "place" and st.get("at") and st.get("id") != "h1":
            assert _cells_apart(m, st["at"], h2["at"]) > n7_gap, st


if __name__ == "__main__":
    test_no_tower_before_h2_stands_where_n7_did()
    print("ok")
