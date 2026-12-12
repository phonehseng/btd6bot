"""Early CHIMPS openings: the last stretch of every route a round uses must be in reach.

Why
---
Three CHIMPS openings lost rounds 6-7 on 2026-12-06 although the damage
model rated the lost round 1.5-2.5 (Another Brick round 6, Water Park and
Encrypted round 7). Replaying their journals showed the bot did what the
plan said (every tower stood at its pin, the cash was spent, the game kept
the towers); the boards simply left a route's exit bare:

  * Encrypted: a skywarden on the crypt centre and a druid at the LEFT exit;
    the right exit had no tower until round 9, and round 7's blue left there;
  * Water Park: three skywardens (one by role at the top left) and nothing in
    reach of the pool lane's last stretch, the spot every one of the eight
    losses on this map leaked from;
  * Another Brick: skywardens / a druid and a dart in the first third of a
    single route, nothing in reach of the rest.

The model's average over a round does not see that: it hands a bloon on to
the next tower and calls the round held while the bloons that no tower reaches
leave (and with one life one leaked bloon ends the game). So this test does
not use the model's margin at all: it asks the model's own zones
(dps_model.Track.zones, line of sight included) how much of each route's last
EXIT_SHARE the opening towers reach.

Limits, measured 2026-12-07 over 151 CHIMPS journals (logs/journal and the loss
cases, the boards bought by round 7): a used route with under MIN_REACH of its
exit stretch in reach is as common among the games that held to round 12 or
further (91 of 108, 84%) as among those lost by round 9 (36 of 43, 84%): most
rounds are popped upstream of the exit. So the check does NOT predict a loss;
it says where the three leaks happened (the bare stretch) and pins the
design choice of the 2026-12-07 openings, which put a tower on the stretch
the last game's bloon left through. It is a constraint on those builds, not a
rating.

What is tested
--------------
  * the boards that lost leave at least one route a round used with less than
    MIN_REACH of its exit stretch in reach (where the leak happened);
  * the builds' openings (the towers bought up to OPENING_ROUND) reach at
    least MIN_REACH of the exit stretch of every route that round 6 and 7 use
    (Water Park: both lanes' routes, Encrypted: both exits);
  * every pinned spot of the three builds is legal in plan order and never
    refused live (tests/guide_checks.py).

Run: python tests/test_early_exits_offline.py (no game).
"""
import logging
import math
import sys
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import guide_checks  # noqa: E402  (tests/)
import pin_spots  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"
EXIT_SHARE = 0.15       # the last share of a route's visible length (progress 0.85 .. 1)
MIN_REACH = 0.3         # of that stretch the opening must reach on every route a round uses
OPENING_ROUND = 7       # towers bought by this round count as the opening
# Per-map, per-route exceptions to OPENING_ROUND: {map: {route index: round}}.
# Water Park had a whole-map exception (round 8) from 11:50 on 2026-12-12,
# when its pool-exit dart came after round 6; the next game (case
# 20261212_114540) lost round 7 at that bare exit, since round 7's $168 does
# not buy the $215 dart. Now the pool lane (route 0, rounds 7 and 9) is held
# to round 7 like every other map, and only the slide lane (route 1, rounds 6
# and 8) may wait for its exit dart until round 8: no legal $650 board reaches
# both exits and still rates round 7 over 0.4 (the build's header).
# 2026-12-12 19:00 (case 20261212_180500): the engineer opening puts the slide
# dart down at round 6 and the pool dart by round 7, so Water Park meets the
# common OPENING_ROUND on both lanes and needs no exception.
OPENING_ROUNDS = {}
ROUNDS = (6, 7)

# The boards that lost, from their journals' place events (towers at 0-0-0).
# id: (map, build id, [(kind, x, y)])
LOST = {
    "20261206_184244_Encrypted": ("Encrypted", [("skywarden", 0.4302, 0.4191), ("druid", 0.1202, 0.7598)]),
    "20261206_184015_WaterPark": ("Water Park", [("skywarden", 0.494, 0.606), ("skywarden", 0.612, 0.470),
                                                 ("skywarden", 0.184, 0.232)]),
    "20261206_190033_AnotherBrick": ("Another Brick", [("skywarden", 0.323, 0.232), ("skywarden", 0.334, 0.283)]),
    "20261207_011415_AnotherBrick": ("Another Brick", [("druid", 0.313, 0.283), ("dart", 0.521, 0.274)]),
}
BUILDS = {"Encrypted": "encrypted_chimps", "Water Park": "waterpark_chimps", "Another Brick": "anotherbrick_chimps"}


@contextmanager
def _zone_masks():
    """Collect, for every Track.zones call, the mask of route samples the
    zone covers (the same rule as Track.zones: radius, hittable, sight)."""
    seen, original = [], D.Track.zones

    def zones(self, x, z, radius, travel=0.0, sight=None, lent=()):
        out = original(self, x, z, radius, travel, sight, lent)
        masks = []
        for p in self.paths:
            xyz, ok = p["xyz"], p["hittable"]
            if radius is None or not math.isfinite(radius):
                inside = ok.copy()
            else:
                inside = ok & (((xyz[:, 0] - x) ** 2 + (xyz[:, 1] - z) ** 2) <= radius * radius)
                for lx, lz, lr in lent:
                    inside |= ok & (((xyz[:, 0] - lx) ** 2 + (xyz[:, 1] - lz) ** 2) <= lr * lr)
            if sight is not None and inside.any():
                visible = sight(x, z, xyz[inside])
                inside[np.nonzero(inside)[0][~visible]] = False
            masks.append(inside)
        seen.append(masks)
        return out

    D.Track.zones = zones
    try:
        yield seen
    finally:
        D.Track.zones = original


@lru_cache(maxsize=None)
def _forecast(map_name):
    f = RoundForecast(map_name, "chimps")
    assert f._ready(), f"no damage model for {map_name}"
    return f


def exit_reach(map_name, board):
    """{route index: share of its last EXIT_SHARE the board's zones cover}."""
    f = _forecast(map_name)
    towers = [SimpleNamespace(tid=f"t{i}", kind=k, tiers=(0, 0, 0), x=x, y=y) for i, (k, x, y) in enumerate(board)]
    with _zone_masks() as seen:
        f.stations(towers)
    reach = {}
    for i, p in enumerate(f.track.paths):
        covered = np.zeros(len(p["xyz"]), bool)
        for masks in seen:
            covered |= masks[i]
        end = p["dist"][p["hittable"]].max()
        stretch = p["hittable"] & (p["dist"] / end >= 1 - EXIT_SHARE)
        reach[i] = float((covered & stretch).sum() / max(stretch.sum(), 1))
    return reach


def used_routes(map_name):
    """Route indices the rounds in ROUNDS use (Water Park: both lanes)."""
    track = _forecast(map_name).track
    used = set()
    for rnd in ROUNDS:
        for scenario in track.scenarios_in(rnd):
            used.update(track.scenarios[scenario])
    return sorted(used)


def opening_board(build_id, last=OPENING_ROUND):
    """[(kind, x, y)] of the build's towers bought by round ``last`` (no hero)."""
    d = yaml.safe_load((MAPS / f"{build_id}.yaml").read_text(encoding="utf-8"))
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    return [(st["kind"], st["at"][0], st["at"][1]) for i, st in enumerate(d["plan"])
            if st["do"] == "place" and st["kind"] != "hero" and bought[i] <= last]


def test_the_lost_boards_left_an_exit_bare():
    """Each of the four boards that lost left a used route's exit stretch bare."""
    for case, (map_name, board) in LOST.items():
        reach = exit_reach(map_name, board)
        worst = min(reach[i] for i in used_routes(map_name))
        assert worst < MIN_REACH, (case, reach)


def test_the_openings_reach_every_exit_a_round_uses():
    for map_name, build_id in BUILDS.items():
        assert len(opening_board(build_id)) >= 2, build_id
        late = OPENING_ROUNDS.get(map_name, {})
        reach_by = {}   # one exit_reach per opening round: the forecast caches a board's
                        # stations, so a second call on the same board records no zones
        for i in used_routes(map_name):
            last = late.get(i, OPENING_ROUND)
            if last not in reach_by:
                reach_by[last] = exit_reach(map_name, opening_board(build_id, last))
            reach = reach_by[last][i]
            assert reach >= MIN_REACH, (build_id, i, last, round(reach, 2))


def test_the_pins_are_legal():
    for build_id in BUILDS.values():
        guide_checks.pins_are_legal_and_never_refused(build_id)


if __name__ == "__main__":
    import inspect
    fails = 0
    for fname, fn in list(globals().items()):
        if fname.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", fname)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                print("FAIL", fname, repr(e)[:1500])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
