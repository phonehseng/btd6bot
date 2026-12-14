"""A pin beside the next phase's track waits for that phase (Erosion, 2026-12-14).

Erosion Impoppable lost round 63 a fourth time at 03:05 (game of 02:43). The
build buys wiz507 and bom508 for Path4, the phase the melt of HUD round 53
starts; live they came up 18 s before round 50's repaint added Path4. Their
pins were ground already, but only Path3 was painted, so the reach floor read "reaches 0 track cells" and both were placed
by role in the far corner, on ice the same melt destroyed. The replay counts
them on Path4 (3-2-0 and 2-0-3); live they and about $3,900 were gone.

Executor._wait_for_pinned_track now sets such a step aside until the next
phase's track is painted, and leaves it alone once that track is there.

Run: python tests/test_erosion_pin_next_phase_track_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_achievement_strats_offline as F  # noqa: E402  (the fakes)
from btd6bot import mapgeom as G  # noqa: E402
from btd6bot import strategy as S  # noqa: E402
from test_pinned_ground_wait_offline import _model  # noqa: E402

WIZ507 = {"do": "place", "id": "wiz507", "kind": "wizard", "at": [0.633, 0.47]}


def _executor(m, rnd):
    """An executor on Erosion with the track painted for round `rnd`."""
    G.repaint_track(m, G.load("Erosion"), rnd)
    ex = S.Executor(F.FakeGame(), m, {"id": "t", "name": "t", "hero": None, "plan": [dict(WIZ507)]},
                    "impoppable", F.full_account())
    ex.track_changed()
    ex.now_round = rnd
    return ex


def test_the_path4_wizard_waits_for_path4():
    m = _model("Erosion")
    if m is None:
        return
    ex = _executor(m, 49)
    assert ex._wait_for_pinned_ground(dict(WIZ507), "plan:0", "wizard") is not None


def test_once_path4_is_painted_the_spot_search_takes_it():
    m = _model("Erosion")
    if m is None:
        return
    ex = _executor(m, 56)
    assert ex._wait_for_pinned_ground(dict(WIZ507), "plan:0", "wizard") is None


if __name__ == "__main__":
    test_the_path4_wizard_waits_for_path4()
    test_once_path4_is_painted_the_spot_search_takes_it()
    print("ok")
