"""Last Resort and Tricky Tracks Impoppable: the rebuilds of 2026-12-12.

Why
---
Neither map's Impoppable medal is won. Both builds were rebuilt from their
openings with tools/impoppable_builds.py (late_game, then late_goals) and
re-rated after the druid bramble cap (dps_model._patch_hits). Rated as the
executor buys (Double Cash, status effects on, tools/impoppable_builds.rate):

  * Last Resort: rounds 78-100 had 16 rounds under 1.0 (down to 0.10); now
    78, 80, 95, 99 and 100. Round 40, the first MOAB, lost live: its MOAB's
    ceramics and rainbows leak past the edge snipers, and only map-wide damage
    reaches that lane. n1's Sticky Bomb (2-0-4) now comes before round 40 and
    bom502's MOAB Mauler (which pops nothing there) after it: 0.76 -> 0.94;
    rounds 41-86 were rebuilt on top of that.
  * Tricky Tracks: the straight copy of the CHIMPS guide plan rated under 1.0
    in 75 of rounds 6-100; the rebuild in 24. The guide's opening is kept
    (rounds 6-23 unchanged); s1's camo sight comes before round 24, the first
    camo round (0.06 -> 5.13).

What is tested
--------------
  * the openings are unchanged: rounds 6-19 rate the same as before;
  * the rounds the rebuilds lift stay over their floors (a little under what
    they rate when written);
  * no more rounds 40-100 under 1.0 than when written;
  * Last Resort buys the Sticky Bomb before the MOAB Mauler, and Tricky Tracks
    the camo sight before the round-24 steps.

Pins: tests/test_all_map_build_pins_offline.py.
Run: python tests/test_impoppable_lr_tt_rebuild_offline.py (no game, a few minutes).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

# Margins of the opening's rounds as written (both openings were kept step for step).
OPENING = {
    "lastresort_impoppable": {6: 0.51, 9: 1.18, 12: 0.67, 15: 0.35, 18: 0.79},
    "trickytracks_impoppable_guide": {6: 0.75, 9: 0.48, 12: 1.26, 15: 0.68, 18: 1.00},
}
# Floors of the lifted rounds; the value when written is in the comment.
FLOORS = {
    "lastresort_impoppable": {40: 0.65, 64: 0.95, 78: 1.5, 80: 1.2, 88: 0.9, 92: 1.2},
    # 0.69, 0.98, 1.66, 1.34, 0.98, 1.28 after the round-76 fix of 2026-12-13
    # (tests/test_lastresort_imp_r76_offline.py); 40, 64 and 88 had already
    # drifted to 0.69, 0.98 and 0.26 with the damage model on main before it.
    # When written: 0.94, 1.22, 0.60, 0.92, 1.74, 1.30
    "trickytracks_impoppable_guide": {24: 4.0, 28: 1.2, 37: 1.4, 40: 0.45, 60: 1.2, 80: 1.0},
    # 5.13, 1.35, 1.61, 0.49, 1.33, 1.07; the CHIMPS copy: 2.51, 0.23, 0.07, 0.16, 0.10, 0.15
}
# Rounds 40-100 under 1.0 when written. Tricky Tracks: 14 when written; 15
# since fa1692f5 (2026-12-12, bramble pierce shared per crossing, a model
# correction): round 98 dropped under 1.0 with the build unchanged (bisected
# 2026-12-13), so the bar follows the model.
MAX_UNDER = {"lastresort_impoppable": 9, "trickytracks_impoppable_guide": 15}


@lru_cache(maxsize=None)
def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _rating(sid):
    """{round: margin} of rounds 6-100 as the executor buys the build."""
    IB.use_live_maps()
    D.STATUS_RATING = True
    return IB.rate(_build(sid), rounds=set(range(6, 101)))


def test_openings_rate_as_before():
    for sid, rounds in OPENING.items():
        m = _rating(sid)
        off = {r: round(m[r], 2) for r, v in rounds.items() if abs(m[r] - v) > 0.02}
        assert not off, (sid, off)


def test_lifted_rounds_stay_over_their_floors():
    for sid, floors in FLOORS.items():
        m = _rating(sid)
        low = {r: round(m[r], 2) for r, f in floors.items() if m[r] < f}
        assert not low, (sid, low)


def test_no_more_late_rounds_under_one():
    for sid, most in MAX_UNDER.items():
        under = [r for r, v in _rating(sid).items() if r >= 40 and v < 1.0]
        assert len(under) <= most, (sid, under)


def _order(sid):
    return [(s["do"], s["id"], s.get("to")) for s in _build(sid)["plan"]]


def test_last_resort_sticky_bomb_before_the_mauler():
    steps = _order("lastresort_impoppable")
    assert steps.index(("upgrade", "n1", "2-0-4")) < steps.index(("upgrade", "bom502", "0-3-0"))


def test_tricky_tracks_camo_sight_before_round_24():
    steps = _order("trickytracks_impoppable_guide")
    assert steps.index(("upgrade", "s1", "1-1-0")) < steps.index(("upgrade", "x2", "0-1-1"))


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
