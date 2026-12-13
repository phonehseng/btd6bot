"""Magic Monkeys Only map builds written on 2026-12-13 for the open medals.

Why
---
tools/medal_coverage.py listed these Magic Only medals as "no-build": only
the general magic builds had tried them, and lost. Each map now has its own
build (strategies/maps/<map>_magic_only.yaml) in the shape of the bot's
magic-only win on Ravine (ravine_magic_only.yaml): camo ninjas first,
Necromancer wizards, Sticky Bomb ninjas for round 40, an alchemist, Sun
Avatars late, Obyn as the hero. Each build's header names its spots and
its evidence.

What is checked, per build
--------------------------
  * it validates, is scoped to its map and mode, and places magic towers only;
  * every pin is legal in plan order and never refused live
    (guide_checks.pins_are_legal_and_never_refused), and none is under the
    executor's reach floor (tools/pin_reach.under_floor);
  * every lane of the map is reached by at least one plan tower;
  * the executor-faithful replay (simulate_threats.simulate on the learned
    map, Fast Track + Double Cash as the account plays Magic Only) has no
    gaps and stands every plan tower on its pin;
  * each round's start board, rated by the live forecast, is at least the
    build's floor (FLOOR: today's worst, less a little).

Run: python tests/test_magic_only_builds_offline.py   (about 90 s a build)
"""
from __future__ import annotations

import logging
import math
import sys
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import guide_checks as G                    # noqa: E402
import optimize_builds as O                 # noqa: E402
import pin_reach                            # noqa: E402
import simulate_threats as SIM              # noqa: E402
from btd6bot import dps_model as D          # noqa: E402
from btd6bot import placement as P          # noqa: E402
from btd6bot import strategy as S           # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

MODE = "magic_only"
BOOSTS = {"double_cash": True, "fast_track": True}     # the main account's (account.boosts)
MAGIC = {"ninja", "wizard", "alchemist", "druid", "super", "mermonkey", "hero"}
MIN_REACH = 40          # units of a lane a tower must reach to count as covering it

# build id -> worst round rating the replay may show (measured 2026-12-13, less a little)
FLOOR = {
    "waterpark_magic_only": 0.7,     # measured R80 0.77
    "lastresort_magic_only": 0.12,   # measured R72 0.15 (bot_ready false, see its header)
    "sunsetgulch_magic_only": 0.33,  # measured R80 0.38 (left-ledge round-40 group, R40 0.90)
    "peninsula_magic_only": 0.18,    # measured R78 0.23 (bot_ready false, see its header)
}


@lru_cache(maxsize=None)
def _replay(build):
    d = S.load_all()[build]
    econ = O.economy(MODE, BOOSTS)
    scenario = {"start_round": econ.start_round, "start_cash": econ.start_cash,
                "income_multiplier": econ.cash_mult}
    boards = {}
    r = SIM.simulate(d, MODE, d["map"], real_map=True, learned=True, scenario=scenario, boards=boards)
    return r, boards


@lru_cache(maxsize=None)
def _forecast(map_name):
    m = SIM.map_model(map_name, learned=True)
    fc = RoundForecast(map_name, MODE, m.sight, (getattr(m, "sight_height", None), getattr(m, "ground_height", None)))
    assert fc._ready()
    return fc


def _final_tiers(plan, tid):
    return max((tuple(int(t) for t in u["to"].split("-")) for u in plan
                if u.get("do") == "upgrade" and u.get("id") == tid), default=(0, 0, 0))


def check_shape(build):
    d = S.load_all()[build]
    assert S.validate(d) == [], (build, S.validate(d))
    assert d["modes"] == [MODE] and d["planner"]["maps"] == [d["map"]], build
    kinds = {st["kind"] for _, st in S._all_steps(d) if st.get("kind")}
    assert kinds <= MAGIC, (build, kinds - MAGIC)


def check_pins(build):
    G.pins_are_legal_and_never_refused(build)
    assert pin_reach.under_floor(S.load_all()[build], MODE) == {}, build


def check_lanes(build):
    d = S.load_all()[build]
    fc = _forecast(d["map"])
    reach = [0] * len(fc.track.paths)
    for st in d["plan"]:
        if st.get("do") != "place" or st["kind"] == "hero":
            continue
        x, z, _ = fc.track.frac_to_world(*st["at"])
        sight = fc.sight if P.needs_sight(st["kind"]) else None
        zones = fc.track.zones(x, z, D.profile(st["kind"], _final_tiers(d["plan"], st["id"])).range, sight=sight)
        for i, zz in enumerate(zones):
            if zz and zz.length >= MIN_REACH:
                reach[i] += 1
    assert min(reach) >= 1, (build, list(zip((p["name"] for p in fc.track.paths), reach)))


def check_replay(build):
    d = S.load_all()[build]
    model = SIM.map_model(d["map"], learned=True)
    r, boards = _replay(build)
    assert r["gaps"] == [], (build, r["gaps"])
    for st in d["plan"]:
        if st.get("do") == "place" and st["kind"] != "hero":
            _, _, fx, fy = r["placed"][st["id"]]
            (ax, ay), (px, py) = model.frac_to_cell(*st["at"]), model.frac_to_cell(fx, fy)
            assert math.hypot(px - ax, py - ay) <= S.Executor.AT_SEARCH_CELLS, (build, st["id"], (fx, fy))
    fc = _forecast(d["map"])
    low = {}
    for rnd, board in sorted(boards.items()):
        towers = [SimpleNamespace(tid=t, kind=k, tiers=ti, x=fx, y=fy, placed_round=1)
                  for t, (k, ti, fx, fy) in board.items()]
        m = (fc.margins(towers, [rnd]) or {}).get(rnd, 0.0)
        if m < FLOOR[build]:
            low[rnd] = round(m, 2)
    assert max(boards) == S.rules(MODE).get("end_round", 80), (build, max(boards))
    assert not low, (build, low)


def test_shape():
    for b in FLOOR:
        check_shape(b)


def test_pins():
    for b in FLOOR:
        check_pins(b)


def test_lanes():
    for b in FLOOR:
        check_lanes(b)


def test_replay():
    for b in FLOOR:
        check_replay(b)


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} passed")
