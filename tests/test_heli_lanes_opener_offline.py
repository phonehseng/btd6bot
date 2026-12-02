"""Two fixes from the losses of 2026-12-02. Run:
python tests/test_heli_lanes_opener_offline.py (also collectable by pytest).
Does not touch the game.

1. Executor._aim on a many-lane map: only the first HELI_PURSUIT_MAX helis
   chase (Pursuit); later ones keep Lock in Place, so the lanes far from the
   chase are not left bare (Bloody Puddles ABR and Apopalypse losses).
2. Executor.drop_opener: a late (Fast Track) start under continuous sends
   loses the $200 opener dart, so the first real tower goes down at once
   (Dark Dungeons Apopalypse loss).
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from btd6bot.strategy import Executor  # noqa: E402


class FakeGame:
    """Just enough of Game for _aim: the standing towers and a target()
    that records what it was asked and always succeeds."""

    def __init__(self, towers):
        self.towers = {t.tid: t for t in towers}
        self.asked = []

    def target(self, p, mode):
        self.asked.append((p.tid, mode))
        return True


def heli(tid, tiers=(3, 2, 0), aim=None):
    t = SimpleNamespace(tid=tid, kind="heli", tiers=list(tiers))
    if aim is not None:
        t.aim = aim
    return t


def fake_executor(map_name, towers):
    """An object with Executor's aiming methods bound to it, on map_name."""
    ex = SimpleNamespace(m=SimpleNamespace(name=map_name), g=FakeGame(towers),
                         plan=[], fill=[], MORTAR_AIM=False, DARTLING_LOCK=False,
                         HELI_PURSUIT_TIER=Executor.HELI_PURSUIT_TIER,
                         HELI_PURSUIT_MAX=Executor.HELI_PURSUIT_MAX,
                         MULTI_LANE_PATHS=Executor.MULTI_LANE_PATHS)
    for name in ("_aim", "_explicit_target", "_pursuit_crowded", "_bloon_path_count"):
        setattr(ex, name, getattr(Executor, name).__get__(ex))
    return ex


def test_many_lane_map_counts_as_one():
    ex = fake_executor("Bloody Puddles", [])
    assert ex._bloon_path_count() >= Executor.MULTI_LANE_PATHS, ex._bloon_path_count()
    # the maps whose builds were tuned with Pursuit on every heli stay below
    for name in ("Dark Dungeons", "Ravine", "Monkey Meadow"):
        n = fake_executor(name, [])._bloon_path_count()
        assert n < Executor.MULTI_LANE_PATHS, (name, n)


def test_third_heli_locks_on_bloody_puddles():
    h1, h2 = heli("h1", aim="pursuit"), heli("h2", aim="pursuit")
    h3 = heli("h3", aim="lock")          # placed at 0-0-0: locked, now 3-2-0
    ex = fake_executor("Bloody Puddles", [h1, h2, h3])
    ex._aim(h3)
    assert h3.aim == "lock" and ex.g.asked == [], ex.g.asked   # already locked: no click


def test_second_heli_still_chases():
    h1, h2 = heli("h1", aim="pursuit"), heli("h2", aim="lock")
    ex = fake_executor("Bloody Puddles", [h1, h2])
    ex._aim(h2)
    assert h2.aim == "pursuit" and ex.g.asked == [("h2", "pursuit")], ex.g.asked


def test_few_lane_map_keeps_pursuit():
    h1, h2 = heli("h1", aim="pursuit"), heli("h2", aim="pursuit")
    h3 = heli("h3", aim="lock")
    ex = fake_executor("Dark Dungeons", [h1, h2, h3])
    ex._aim(h3)
    assert h3.aim == "pursuit", h3.aim


def test_drop_opener():
    ex = SimpleNamespace(idx=0, plan=[{"do": "place", "id": "opener", "kind": "dart"},
                                      {"do": "place", "id": "h1", "kind": "heli"}])
    assert Executor.drop_opener(ex) is True
    assert [s["id"] for s in ex.plan] == ["h1"]
    assert Executor.drop_opener(ex) is False            # nothing left to drop
    started = SimpleNamespace(idx=1, plan=[{"do": "place", "id": "opener", "kind": "dart"}])
    assert Executor.drop_opener(started) is False       # the dart is bought already


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OK")
