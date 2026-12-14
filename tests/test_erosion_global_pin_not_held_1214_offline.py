"""A global-range tower is never set aside for the next phase's track.

Erosion Impoppable, loss cases 20261214_073955 (round 78) and
20261214_084804 (round 90): the plan's sniper sni503 is pinned at
[0.804, 0.112], top-right ground that stays ground all game. When its step
came up in round 43 the "pin under this phase's track" rule
(Executor._wait_for_pinned_track) said it "reaches 0 cells of this phase's
track" - _reach gives a sniper a 60-cell disc like any other tower - and set
it aside until round 53. By then other towers stood round the pin: one game
placed it by role on ice the next melt destroyed, the other gave it up. Its
Deadly Precision (4-2-0 with Night Vision for camo) never stood, and round
90's three camo DDTs leaked.

Now a kind that pops bloons wherever it stands (_needs_no_reach) is placed
on its pin at once; a short-range kind on the same pin is still held.
Run: python tests/test_erosion_global_pin_not_held_1214_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))

import simulate_threats as SIM                 # noqa: E402
import test_achievement_strats_offline as F    # noqa: E402  (the fakes)
from btd6bot import mapgeom as G               # noqa: E402
from btd6bot import strategy as S              # noqa: E402

MAP = "Erosion"
PIN = [0.804, 0.112]       # sni503's spot in strategies/maps/erosion_impoppable.yaml


def _executor(kind, rnd=43):
    """An executor on an empty Erosion board in round `rnd` whose plan is
    the one pinned place step."""
    step = {"do": "place", "id": "pin1", "kind": kind, "role": "dps", "at": PIN}
    model = SIM.map_model(MAP)
    plan = {"id": "t", "name": "t", "hero": None, "plan": [step]}
    ex = S.Executor(F.FakeGame(), model, plan, "impoppable", F.full_account())
    ex.g.towers = {}
    ex.now_round = rnd
    # the live match paints only the track of the phase in play
    # (mapgeom.repaint_track, then Executor.track_changed)
    G.repaint_track(model, G.load(MAP), ex._ground_round())
    ex.track_changed()
    return ex, step


def test_the_corner_reaches_none_of_this_phases_track():
    # the case's premise: on round 43's track the 60-cell disc _reach
    # gives every kind misses the pin, so the old rule held the sniper
    ex, _ = _executor("sniper")
    cx, cy = ex.m.frac_to_cell(*PIN)
    assert ex._reach("sniper")[cy, cx] < 1.0, "the corner reaches this phase's track after all"


def test_the_sniper_is_not_held_for_the_next_phase():
    ex, step = _executor("sniper")
    assert ex._needs_no_reach("sniper")
    out = ex._wait_for_pinned_ground(step, "k", "sniper")
    assert out is None, ("the global-range sniper was set aside", out)


def test_a_short_range_tower_on_the_same_pin_still_waits():
    # the rule itself stays for ranged kinds: a ninja pinned in the same
    # corner is still set aside for the next phase
    ex, step = _executor("ninja")
    assert ex._wait_for_pinned_ground(step, "k", "ninja") is not None, "the ninja was not held"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
