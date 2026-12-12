"""Bloody Puddles Impoppable round 63: the bramble overcount and the Full Auto reorder.

From 2026-12-10 to 12-12 bloodypuddles_impoppable, its _guide and
chimps_sub_druid_water lost round 63 nineteen times out of nineteen on
Bloody Puddles Impoppable (one life). Round 63 sends 75 leads and three
bursts of 40-42 ceramics, each spawned within 0.2 s. last_minutes.mp4 of
loss case 20261212_020944 shows the first burst come down the middle lane
as one packed snake: the sub breaks the shells, and a stream of their
children walks past the exit druids and off the bottom (a green, -3 lives,
7 s into the round). The live forecast rated the round 4.60.

The model's error: a Druid of the Jungle's bramble (the patch its vine
leaves, 30 pierce every 0.2 s for 12 s at 0-4-x) was read as meeting
1 + packing x (speed x life) bloons - 235 ceramics of a 40-ceramic burst -
so the vines of eight druids were credited ~10,000 of the round's 14,413
RBE. dps_model._patch_hits now caps the bloons that cross a patch at the
lot's spawn group, as GROUP_ZONE_CAP already caps the zones; the death
board then rates 1.81.

The build: on that board s4's Cripple MOAB (the plan's next step, $9,120 in
all) adds almost nothing to round 63 or 64; Full Auto + Shrapnel on s6
(0-2-4, $8,160) is map-wide, so it shoots at whichever lane the burst
takes, and lifts both rounds. s6 0-2-4 now comes before the exit druid
and s7 0-2-4 before the Cripple MOAB.

Run: python tests/test_bp_r63_bramble_offline.py"""
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import dps_model as D          # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

MAP = "Bloody Puddles"
MODE = "impoppable"
BUILD = ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml"

# The board standing when round 63 began (journal 20261212_014855, its
# "round" event of round 63); spots from the build, which placed them all.
DEATH_TIERS = {
    "sb1": (2, 0, 3), "dr": (0, 0, 2), "sb2": (2, 0, 1), "hero": (0, 0, 0),
    "s1": (4, 2, 0), "s2": (4, 2, 0), "s3": (4, 2, 0), "s4": (2, 3, 0),
    "dr1": (0, 4, 1), "dr2": (0, 4, 1), "s5": (0, 3, 2), "dr3": (0, 4, 1), "dr4": (1, 4, 0),
    "s6": (0, 2, 2), "s7": (0, 2, 2), "dr5": (1, 4, 0), "dr6": (2, 4, 0), "dr7": (0, 4, 1),
    "dr8": (0, 3, 0),
}


def _plan():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))["plan"]


def _board(**changes):
    spots = {s["id"]: (s["kind"], s["at"]) for s in _plan() if s["do"] == "place"}
    tiers = {**DEATH_TIERS, **changes}
    return [SimpleNamespace(tid=tid, kind=spots[tid][0], tiers=t, x=spots[tid][1][0], y=spots[tid][1][1])
            for tid, t in tiers.items()]


def _margin(forecast, towers, rnd):
    return D.round_margin(forecast.stations(towers), MODE, rnd, forecast.track)


def _forecast():
    D.STATUS_RATING = True
    f = RoundForecast(MAP, MODE)
    assert f._ready(), "the damage model is not available for Bloody Puddles"
    return f


def test_a_patch_meets_no_more_bloons_than_its_group():
    """A 0-4-x bramble on a packed 40-ceramic burst: capped at the group."""
    bramble = next(s for s in D.profile("druid", (0, 4, 1)).sources if s.refresh and s.life > 0)
    ceramic = D.layer("Ceramic")
    rho = 0.25                                            # a burst spawned in 0.2 s (groups_lots)
    width = 2.0 * (bramble.patch_radius + ceramic.radius)
    ticks = max(1.0, min(bramble.life / bramble.refresh, -(-width / max(ceramic.speed, 1e-3) // bramble.refresh)))
    assert D._patch_hits(bramble, ceramic, rho, group=40.0) <= 40.0 * ticks + 1e-9
    assert D._patch_hits(bramble, ceramic, rho) > D._patch_hits(bramble, ceramic, rho, group=40.0)


def test_the_death_board_is_no_longer_rated_far_over_round_63():
    """The board that lost round 63 nineteen times was rated 4.60; it may not read over 2.5."""
    m = _margin(_forecast(), _board(), 63)
    assert m < 2.5, m


def test_full_auto_beats_the_cripple_moab_on_rounds_63_and_64():
    f = _forecast()
    for rnd in (63, 64):
        full_auto = _margin(f, _board(s6=(0, 2, 4)), rnd)
        cripple = _margin(f, _board(s4=(2, 4, 0)), rnd)
        assert full_auto > cripple, (rnd, full_auto, cripple)


def test_full_auto_comes_before_the_exit_druid_and_the_cripple_moab():
    steps = [(s["do"], s["id"], s.get("to")) for s in _plan()]
    cripple = steps.index(("upgrade", "s4", "2-4-0"))
    assert steps.index(("upgrade", "s6", "0-2-4")) < steps.index(("place", "dr8", None))
    assert steps.index(("upgrade", "s7", "0-2-4")) < cripple


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
