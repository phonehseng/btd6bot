"""Expert CHIMPS map builds (second batch): #Ouch.

Why
---
#Ouch CHIMPS is open and had no map build (2026-12-06; the general
chimps_ninja_sun is priced at 0.03 there). strategies/maps/ouch_chimps.yaml
opens with OneEyedDeacon's written R6 dart + sub (tools/opening_rule GUIDE),
adds a pond boat and three skywardens for rounds 11-20 (the guide carries them
with Naval Tactics, which the bot does not time), and swaps the guide's
ability towers (Glue Storm, Sabotage, Reactor) for a Pre-emptive Strike sub.
The guide's order replays 35 rounds of 6-100 under 1.0; the build 18.

Ravine has no CHIMPS build: the guides and the wiki hold that only the sword
in the stone (24 clicks on a map object) beats rounds 6 and 7, the bot does
not click map objects (data/map_mechanics.json, "ravine"), and no affordable
opening rates over 0.13 corrected on rounds 6-10 (beam search, 2026-12-06).

What is tested
--------------
  * the build's flags: plan_first, CHIMPS only, untested base_success, no
    starter, every place step pinned;
  * its opening meets tools/opening_rule as the guide's own;
  * every threat has an answer that names one of the plan's towers;
  * the lead and camo answers come before rounds 28 and 24;
  * the replay (status effects on) has no more than MAX_WEAK rounds of
    6-100 under 1.0, and rounds 11-20 all hold.

Run: python tests/test_expert_chimps_2_offline.py (no game).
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

BUILD = ROOT / "strategies" / "maps" / "ouch_chimps.yaml"
MAX_WEAK = 18            # rounds of 6-100 under 1.0 when written (2026-12-06)
THREATS = ("camo", "lead", "ceramic", "moab", "bfb", "zomg", "ddt", "bad")


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def margins():
    saved, D.STATUS_RATING = D.STATUS_RATING, True     # CHIMPS rates with status effects live
    try:
        return O.replay_plan(build(), range(6, 101), live_sight=True)
    finally:
        D.STATUS_RATING = saved


def test_flags():
    d = build()
    assert d["plan_first"] is True and d["modes"] == ["chimps"] and d.get("starter") == "none", d["id"]
    assert d["planner"]["base_success"] == {"chimps": pin_spots.UNTESTED_SUCCESS}
    assert all(st.get("at") for st in d["plan"] if st["do"] == "place" and st["kind"] != "hero"), "unpinned tower"


def test_the_opening_is_the_guides():
    src, why = OR.opening_source(build())
    assert src == "guide", why


def test_every_threat_is_answered_by_a_plan_tower():
    d = build()
    ids = {st["id"] for st in d["plan"] if st["do"] == "place"}
    for threat in THREATS:
        steps = (d.get("answers") or {}).get(threat)
        assert steps and all(st["id"] in ids for st in steps), threat


def test_camo_and_lead_come_in_time():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    at = {(st["id"], st.get("to")): bought[i] for i, st in enumerate(d["plan"]) if st["do"] == "upgrade"}
    assert at[("s1", "0-1-0")] < 24, at[("s1", "0-1-0")]
    assert at[("b1", "0-2-0")] < 28, at[("b1", "0-2-0")]


def test_rounds_11_to_20_hold_and_few_rounds_are_weak():
    m = margins()
    assert all(m[r] >= 1.0 for r in range(11, 21)), {r: round(m[r], 2) for r in range(11, 21)}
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
