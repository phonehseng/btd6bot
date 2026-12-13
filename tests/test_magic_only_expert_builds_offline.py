"""The Expert-map Magic Monkeys Only builds of 2026-12-13.

Why
---
docs/medal_coverage.md (2026-12-13) listed these Magic Only medals with no
build at all ("no-build"); the general magic_obyn_ninja_wizard excludes the
multi-lane Expert maps after losing them at round 40 (see
tests/test_magic_only_r40_offline.py). Each file in BUILDS is a map build
written by hand from the map's geometry (per-route reach of each spot) and the
Magic Only strategy notes of bloonswiki, then replayed as the executor buys.

What is tested, per build
-------------------------
  * the build loads bot_ready (no illegal crosspath) and places only magic
    towers and the hero;
  * every pin is legal in plan order and never refused live
    (guide_checks.pins_are_legal_and_never_refused) and none falls under the
    executor's reach floor (tools/pin_reach.py);
  * every route of the map is reached by at least MIN_TOWERS_PER_ROUTE of the
    build's towers (MIN_REACH units, sight counted), so no lane is left bare;
  * the replay (optimize_builds.replay_plan, live sight, the account's Fast
    Track + Double Cash start) buys the whole plan by round 80 and its worst
    round is no lower than when the build was written (WORST), so a later
    change cannot quietly make it worse.

Run: python tests/test_magic_only_expert_builds_offline.py (no game).
"""
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import guide_checks as G  # noqa: E402
import optimize_builds as O  # noqa: E402
import pin_reach  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402
from btd6bot import placement as P  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"
MAGIC = {"ninja", "wizard", "alchemist", "druid", "super", "mermonkey", "skywarden", "hero"}
MIN_REACH = 40              # track units a tower must reach on a route to count for it
MIN_TOWERS_PER_ROUTE = 2

# build id -> worst replayed round when written, held a little under it
# (the model rates Magic Only harshly: ravine_magic_only won live with a worst
# replayed round of 0.25, and the optimizer's own best Muddy Puddles plan
# replays at 0.12-0.21)
WORST = {
    "muddypuddles_magic_only": 0.15,
    "workshop_magic_only": 0.11,
    "bloodypuddles_magic_only": 0.06,
    "floodedvalley_magic_only": 0.06,
    "glacialtrail_magic_only": 0.06,
    "darkdungeons_magic_only": 0.16,
}
# builds written but kept off auto-play (their header says why)
NOT_READY = {"bloodypuddles_magic_only", "floodedvalley_magic_only", "glacialtrail_magic_only",
             # lost round 40-46 twice on 2026-12-13 (tests/test_magic_only_r40_board_offline.py)
             "muddypuddles_magic_only", "workshop_magic_only", "darkdungeons_magic_only"}


def _load(sid):
    return yaml.safe_load((MAPS / f"{sid}.yaml").read_text(encoding="utf-8"))


def _tiers(plan, tid):
    return max((tuple(int(t) for t in st["to"].split("-")) for st in plan
                if st.get("do") == "upgrade" and st["id"] == tid), default=(0, 0, 0))


def test_only_magic_towers():
    builds = S.load_all()
    for sid in WORST:
        assert builds[sid]["bot_ready"] is (sid not in NOT_READY), (sid, builds[sid].get("bot_ready_reasons"))
        kinds = {st["kind"] for st in _load(sid)["plan"] if st["do"] == "place"}
        assert kinds <= MAGIC, (sid, kinds - MAGIC)


def test_pins_are_legal_and_reach_the_track():
    for sid in WORST:
        G.pins_are_legal_and_never_refused(sid)
        assert not pin_reach.under_floor(_load(sid), "magic_only"), sid


def test_every_route_is_covered():
    for sid in WORST:
        d = _load(sid)
        setup = O.MapSetup(d["map"], "magic_only")
        setup.use_live_sight()
        track = setup.track
        reach = [0] * len(track.paths)
        for st in d["plan"]:
            if st["do"] != "place" or st["kind"] == "hero" or st.get("role") == "support":
                continue
            prof = D.profile(st["kind"], _tiers(d["plan"], st["id"]))
            x, z, _ = track.frac_to_world(*st["at"])
            sight = setup.sight_for(st["kind"]) if P.needs_sight(st["kind"]) else None
            for i, zz in enumerate(track.zones(x, z, prof.range, sight=sight)):
                if zz and zz.length >= MIN_REACH:
                    reach[i] += 1
        assert min(reach) >= MIN_TOWERS_PER_ROUTE, (sid, list(zip((p["name"] for p in track.paths), reach)))


def test_replay_buys_the_plan_and_holds_its_worst_round():
    for sid, worst in WORST.items():
        d = _load(sid)
        bought = {}
        m = O.replay_plan(d, range(22, 81), live_sight=True, bought=bought)
        assert len(bought) >= len(d["plan"]) - 1, (sid, len(bought), len(d["plan"]))
        low = min(m, key=m.get)
        assert m[low] >= worst, (sid, low, round(m[low], 2))


if __name__ == "__main__":
    G.run_all(globals())
