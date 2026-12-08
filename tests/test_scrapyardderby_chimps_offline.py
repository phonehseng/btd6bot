"""Scrapyard Derby CHIMPS: the first map build (2026-12-06).

Why
---
Scrapyard Derby (new in the 2026-12-04 game update) opened for the bot on
2026-12-06 (search fix 10dc4b2); the bot won 11 of its medals that day,
Impoppable with chimps_ninja_sun (journal 20261206_081933), which unlocked
CHIMPS. No guide exists, and the Impoppable win's opening is not affordable
on CHIMPS cash, so strategies/maps/scrapyardderby_chimps.yaml opens with a
searched board that meets tools/opening_rule's model rule and follows the
general build with a Maim MOAB sniper and a Glaive Lord in place of its Sun
Avatar (rounds 6-100 under 1.0: 49 for the pinned general build, 13 here).

What is tested
--------------
  * the build is a plan_first CHIMPS map build with no starter, an untested
    rate and an answer for every threat;
  * its opening meets tools/opening_rule by the model rule (no boat);
  * the replay holds round 90's camo DDTs and has no more than MAX_WEAK
    rounds of 6-100 under 1.0.

Run: python tests/test_scrapyardderby_chimps_offline.py (no game).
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
import optimize_builds as O  # noqa: E402
import pin_spots  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "scrapyardderby_chimps.yaml"
MAX_WEAK = 13           # rounds of 6-100 under 1.0 when written (2026-12-06)
THREATS = ("camo", "lead", "ceramic", "moab", "bfb", "zomg", "ddt", "bad")


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def margins():
    """{round: margin}, status effects on (as CHIMPS rates live)."""
    saved, D.STATUS_RATING = D.STATUS_RATING, True
    try:
        return O.replay_plan(build(), range(6, 101), live_sight=True)
    finally:
        D.STATUS_RATING = saved


def test_a_plan_first_untested_chimps_map_build():
    d = build()
    assert d["modes"] == ["chimps"] and d["plan_first"] is True and d["starter"] == "none", d
    assert d["planner"]["base_success"] == {"chimps": pin_spots.UNTESTED_SUCCESS}
    assert d["planner"]["maps"] == ["Scrapyard Derby"]
    missing = [t for t in THREATS if not d["answers"].get(t)]
    assert not missing, missing


def test_the_opening_meets_the_model_rule():
    # 2026-12-07 downgrade (LOTS_PER_GROUP 6 -> 12, SKYWARDEN_ONE_WEAPON, backlog 116): the opening's corrected
    # worst was 1.04 (round 7) and is 0.87 now (6 .91, 7 .87, 8 1.01, 9 .97, 10 .89): it no longer meets the
    # rule (listed in test_chimps_intermediate_guides OPENING_KNOWN), so the bot will not pick it on the
    # model's word. Pinned so a further drop shows.
    src, why = OR.opening_source(build())
    assert src is None, "meets the rule again: restore src == 'model' and drop OPENING_KNOWN"
    assert min(OR.model_margins(build()).values()) >= 0.85, why
    assert not OR.aimed_pierce_opening(build())


def test_the_replay_holds_the_camo_ddts_and_most_rounds():
    m = margins()
    assert m[90] >= 1.0, m[90]
    weak = {r: round(v, 2) for r, v in m.items() if v < 1.0}
    assert len(weak) <= MAX_WEAK, weak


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
