"""Erosion: the water a melt opens counts from the melt, as the ice it takes does.

Erosion Impoppable was lost at round 55 (2026-12-12 11:15, loss case
20261212_111507) and round 56 (07:01, case 20261212_070129) on the rebuilt
build. The ice of phase 3 melted as HUD round 53 began (two rounds before
mapgeom's trigger round 55, match_follow.MELT_LEAD); the match forgot the
towers on it then. The water the melt opened, where the plan pins the
phase-4 subs (sub510, sub519-sub524), was judged by the bare HUD round: "its
spot is ground from round 55 - set aside until then". Round 54 began with
$17,005 in hand and nothing to buy; the subs went down during round 55,
whose 45 ceramics and MOAB (Path4) were 87% along the route 13 s in, and
leaked. The optimizer's replay (optimize_builds.MapSetup.set_round) had
those subs from round 53, which is why its round-55 rating (2.2 live) was
far above the board the game had.

Executor._ground_round now adds ground_lead (set by the match from its
learned melt lead), so new ground and lost ground are judged by the same
round, and _wait_for_pinned_ground counts in it.

Run: python tests/test_melt_lead_new_ground_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_pinned_ground_wait_offline as W  # noqa: E402  (model and executor fakes)

SUB510 = {"do": "place", "id": "sub510", "kind": "sub", "at": [0.419, 0.419]}   # erosion_impoppable


def _ex(step):
    m = W._model("Erosion")
    return None if m is None else W._executor(m, step)


def test_the_ground_round_carries_the_melt_lead():
    ex = _ex(SUB510)
    if ex is None:
        return
    ex.now_round = 53
    assert ex._ground_round() == 53            # no lead set: the HUD round, as before
    ex.ground_lead = 2
    assert ex._ground_round() == 55


def test_the_phase_4_sub_waits_without_the_lead_and_not_with_it():
    ex = _ex(SUB510)
    if ex is None:
        return
    ex.now_round = 53
    assert ex._wait_for_pinned_ground(SUB510, "plan:0", "sub") is not None   # the live games' behaviour
    ex.ground_lead = 2
    assert ex._wait_for_pinned_ground(SUB510, "plan:0", "sub") is None       # the melt has opened it


def test_before_the_melt_the_sub_still_waits():
    ex = _ex(SUB510)
    if ex is None:
        return
    ex.ground_lead = 2
    ex.now_round = 50                        # phase 3's ice still stands (melts at HUD 53)
    assert ex._wait_for_pinned_ground(SUB510, "plan:0", "sub") is not None


def test_round_19_water_opens_at_the_round_17_melt():
    m = W._model("Erosion")
    if m is None:
        return
    at = [round(v, 3) for v in W._water_from_round_19(m)]
    step = {"do": "place", "id": "buc20", "kind": "buccaneer", "at": at}
    ex = W._executor(m, step)
    ex.ground_lead = 2
    ex.now_round = 15
    assert ex._wait_for_pinned_ground(step, "plan:0", "buccaneer") is not None
    ex.now_round = 17
    assert ex._wait_for_pinned_ground(step, "plan:0", "buccaneer") is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
