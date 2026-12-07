"""A tower on a Geared gear is not forgotten for failed selections in one or two rounds.

Why
---
The match turns a gear tower's remembered spot when the Play button comes
back (Match._follow_round_end); the game turns the gear when the round's
last bloons are gone. With bloons still on the track the bot clicks where
the tower will stand, the selection fails, and two failures in a row used
to forget the tower and buy it again (Executor._forget_if_missing).
Geared Impoppable (2026-12-06 16:13, loss case 20261206_164050): o1 failed
at rounds 45 and 46, s3 twice in round 94's BFB tail and once in round 95;
both were forgotten and bought again, tiers and all, and the plan was ten
steps behind when round 95 leaked.

Offline: the Geared geometry and the executor on fakes, no game.
Run: python tests/test_gear_select_fails_offline.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_achievement_strats_offline as F   # noqa: E402  (the fakes)
from btd6bot import layout as L, mapgeom, strategy as S   # noqa: E402
from btd6bot.maplearn import MapModel          # noqa: E402

ON_GEAR = (0.526, 0.249)    # where s3 stood in the loss
OFF_GEAR = (0.05, 0.62)     # the left edge, off both gears


def setup(name="Geared"):
    geom = mapgeom.load(name)
    if geom is None:
        return None
    m = mapgeom.apply(MapModel(name, L.get(1920, 1200)["playfield"]), geom)
    m.refused = {}
    plan = {"id": "t", "name": "t", "hero": None,
            "plan": [{"do": "place", "id": "s3", "kind": "sniper", "role": "dps", "at": list(ON_GEAR)}]}
    ex = S.Executor(F.FakeGame(), m, plan, "impoppable", F.full_account())
    ex.idx = 1
    return ex


def fail(ex, p, rnd):
    """One failed selection of p in round rnd, as Game.select scores it."""
    ex.now_round = rnd
    p.verified, p.select_fails = False, getattr(p, "select_fails", 0) + 1
    return ex._forget_if_missing(p)


def test_the_loss_spots_are_on_and_off_the_gears():
    ex = setup()
    if ex is None:
        return
    assert ex._on_gear(F.Placed("s3", "sniper", *ON_GEAR))
    assert not ex._on_gear(F.Placed("x", "sniper", *OFF_GEAR))


def test_failures_in_two_rounds_keep_a_gear_tower():
    ex = setup()
    if ex is None:
        return
    s3 = F.Placed("s3", "sniper", *ON_GEAR)
    ex.g.towers = {"s3": s3}
    for rnd in (94, 94, 95, 95, 95):
        assert not fail(ex, s3, rnd), rnd
    assert "s3" in ex.g.towers


def test_failures_in_three_rounds_forget_it_and_queue_it_again():
    ex = setup()
    if ex is None:
        return
    s3 = F.Placed("s3", "sniper", *ON_GEAR)
    ex.g.towers = {"s3": s3}
    assert not fail(ex, s3, 94)
    assert not fail(ex, s3, 95)
    assert fail(ex, s3, 96)
    assert "s3" not in ex.g.towers
    assert ex.plan[ex.idx]["id"] == "s3", "its place step is queued again"


def test_a_successful_selection_starts_the_count_again():
    ex = setup()
    if ex is None:
        return
    s3 = F.Placed("s3", "sniper", *ON_GEAR)
    ex.g.towers = {"s3": s3}
    assert not fail(ex, s3, 93)
    assert not fail(ex, s3, 94)
    s3.verified, s3.select_fails = True, 0     # Game.select found it
    assert not fail(ex, s3, 95)
    assert not fail(ex, s3, 95)
    assert "s3" in ex.g.towers


def test_off_the_gears_two_failures_still_forget():
    ex = setup()
    if ex is None:
        return
    x = F.Placed("x", "sniper", *OFF_GEAR)
    ex.g.towers = {"x": x}
    assert not fail(ex, x, 40)
    assert fail(ex, x, 40)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
