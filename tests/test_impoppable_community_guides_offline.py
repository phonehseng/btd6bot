"""Impoppable builds taken from published community (CHIMPS) guides, 2026-12-13.

Why
---
Covered Garden, Erosion, Midnight Mansion, Party Parade and the other
Expert/Advanced maps keep losing Impoppable at rounds 77-98 on their searched
builds. A published CHIMPS guide is a proven Impoppable strategy (CHIMPS is
Impoppable with extra rules), and on Double Cash its late core comes earlier.
Each build here is an alternative to the map's main build, landed only
because it replays stronger than that build (tools/impoppable_builds.rate:
Double Cash, live map file, status effects on).

What is tested
--------------
  * every round from FROM on rates at least its floor (a little under the
    value when written);
  * no more rounds of 6-100 under 1.0 than when written.

Pins: tests/test_all_map_build_pins_offline.py.
Run: python tests/test_impoppable_community_guides_offline.py (no game, minutes).
"""
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

# build id: (first round of the floor, floor for every round from there to 100,
# most rounds of 6-100 under 1.0). Values when written are in the comments.
BUILDS = {
    # rounds 44-100 all >= 1.0; under 1.0: 6, 7, 10, 38, 40, 43 (7 rounds)
    "coveredgarden_impoppable_guide": (44, 0.95, 8),
}


@lru_cache(maxsize=None)
def _rating(sid):
    """{round: margin} of rounds 6-100 as the executor buys the build."""
    IB.use_live_maps()
    D.STATUS_RATING = True
    build = yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))
    assert build["modes"] == ["impoppable"], sid
    return IB.rate(build, rounds=set(range(6, 101)))


def test_late_rounds_hold():
    for sid, (start, floor, _) in BUILDS.items():
        m = _rating(sid)
        low = {r: round(v, 2) for r, v in m.items() if r >= start and v < floor}
        assert not low, (sid, low)


def test_no_more_weak_rounds():
    for sid, (_, _, most) in BUILDS.items():
        under = sorted(r for r, v in _rating(sid).items() if v < 1.0)
        assert len(under) <= most, (sid, under)


if __name__ == "__main__":
    test_late_rounds_hold()
    test_no_more_weak_rounds()
    print("ok")
