"""X Factor CHIMPS: OneEyedDeacon's written guide, step by step.

Why
---
X Factor (Advanced) had no CHIMPS build. strategies/maps/xfactor_chimps.yaml
follows OneEyedDeacon's no-ability, no-micro guide (v54.1, written round by
round: docs/chimps_map_guides.md, "X Factor", Strategy 1). Neither of the
bot's checks credits this build (the damage model puts 71 rounds of 6-100
under 1.0, the blimp check reads 0.03-0.4x late: neither counts Elite Sniper,
Elite Defender or Prince of Darkness right), so this test holds the build to
the guide instead of to a rating.

What is tested
--------------
  * the opening meets tools/opening_rule as the guide's own;
  * the plan buys the guide's towers in the guide's order (GUIDE_ORDER);
  * the guide's round anchors are met on CHIMPS cash (pin_spots.buy_rounds,
    list prices): the snipers by round 9, Sauda by 12, Night Vision before
    round 24's camo, Elite Defender by round 70, Prince of Darkness by 90;
  * the `do: target` steps name towers the plan places.

Run: python tests/test_xfactor_chimps_offline.py (no game).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import opening_rule as OR  # noqa: E402
import pin_spots  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "xfactor_chimps.yaml"
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = ["dart", "dart", "sniper", "sniper", "hero", "druid", "d1:0-1-0", "d1:0-2-0", "d1:0-3-0",
               "d1:1-3-0", "s2:0-1-0", "s2:0-1-1", "s2:0-1-2", "s2:0-2-2", "s1:1-0-0", "s1:1-0-1",
               "s1:1-0-2", "s1:1-0-3", "s1:2-0-3", "s1:2-0-4", "s2:0-3-2", "village", "v1:2-2-0",
               "alchemist", "a1:3-2-0", "s2:0-4-2", "s2:0-5-2", "s1:2-0-5", "a1:4-2-0", "sniper",
               "s3:3-2-0", "s3:4-2-0", "wizard", "w1:2-0-4", "w1:2-0-5", "alchemist", "a2:4-2-0",
               "v1:3-2-0", "v1:4-2-0", "glue", "gl1:0-1-3", "s3:5-2-0", "gl1:0-2-4", "tack", "t1:2-0-4"]
# (step, latest round) on CHIMPS cash
ANCHORS = [("s2", "place", 9), ("hero", "place", 12), ("s2", "0-1-0", 23), ("s1", "2-0-5", 70),
           ("w1", "2-0-5", 90)]


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def test_the_opening_is_the_guides_own():
    src, why = OR.opening_source(build())
    assert src == "guide", why


def test_the_plan_is_the_guides_order():
    order = [st["kind"] if st["do"] == "place" else f"{st['id']}:{st['to']}"
             for st in build()["plan"] if st["do"] in ("place", "upgrade")]
    assert order == GUIDE_ORDER, [(i, a, b) for i, (a, b) in enumerate(zip(order, GUIDE_ORDER)) if a != b][:3]


def test_the_guides_round_anchors_are_met():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    late = {}
    for tid, what, latest in ANCHORS:
        i = next(i for i, st in enumerate(d["plan"]) if st.get("id") == tid
                 and (st.get("to") == what or (what == "place" and st["do"] == "place")))
        if bought[i] > latest:
            late[(tid, what)] = (bought[i], latest)
    assert not late, late


def test_target_steps_name_placed_towers():
    d = build()
    placed = {st["id"] for st in d["plan"] if st["do"] == "place"}
    targets = [st for st in d["plan"] if st["do"] == "target"]
    assert len(targets) == 3 and all(st["id"] in placed for st in targets), targets


# Each lane of rounds 6-10 must lie at least this far (world units) inside one
# of the two opening darts' ranges (case 20261206_190342: the second dart
# reached 13-32 units of the four left-hand lanes and round 6 was lost).
DART_LANE_UNITS = 60


def test_the_two_opening_darts_cover_every_early_lane():
    d = build()
    pinner = pin_spots.Pinner("X Factor", "chimps")
    lanes = pinner.hold_lanes(range(6, 11))
    darts = [st for st in d["plan"][:2] if st["kind"] == "dart"]
    assert len(darts) == 2, darts
    cover = [pinner.lane_cover("dart", pinner.model.frac_to_cell(*st["at"]), None, lanes) for st in darts]
    best = [max(a, b) for a, b in zip(*cover)]
    assert min(best) >= DART_LANE_UNITS, [round(x) for x in best]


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
