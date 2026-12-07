"""The Expert CHIMPS map builds of 2026-12-06: Dark Castle.

Why
---
Dark Castle had no CHIMPS build (docs/medal_coverage.md, 2026-12-06: only the
general chimps_ninja_sun at p=0.05, unplayed). darkcastle_chimps follows
Yoboi3li's written no-ability guide (docs/chimps_map_guides.md, Dark Castle,
Strategy 1) step by step with plan_first: sub + skywarden + boomerang +
Obyn open, then seven druids - six Poplusts, one of them to Avatar of Wrath,
and a 4-0-2 - with a Permanent Brew alchemist and a 2-0-2 village.

The bot's damage model has no Poplust and no Obyn druid buff (dps_model), so
it rates this build like seven plain druids (93 rounds of 6-100 under 1.0);
its ratings cannot judge the build, so it is held to the guide instead.

Infernal and Sanctuary got no build on 2026-12-06 (see the branch report):
on Infernal the heli's island holds no Radar village in the bot's map data,
so the guide's camo rounds 51-78 rate 0.06-0.31, and no $650 opening rates
over 0.31 corrected; on Sanctuary only snipers, desperados and skywardens
reach the route from the scene's platform cells, no opening rates over 0.26
corrected, and the guides' round lists could not be retrieved.

What is tested
--------------
  * the build is a plan_first, untested (base_success 0.5) map build for its
    one map, with no starter added;
  * its opening is the guide's own (tools/opening_rule GUIDE), no boat;
  * every threat the bot checks has an answer listed;
  * the guide's core is all there: six Poplust druids (0-1-4), one of them to
    Avatar of Wrath (0-1-5), the 4-0-2 druid, Permanent Brew (5-0-1) and the
    2-0-2 village, and after Avatar of Wrath only the Perma-Spike insurance;
  * the Poplusts stand together inside Obyn's reach (POPLUST_SPREAD), as the
    guide has them: Poplust buffs nearby Poplusts.

Run: python tests/test_expert_chimps_builds_offline.py (no game).
"""
import logging
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import opening_rule as OR  # noqa: E402
import pin_spots  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"
# build id -> (map, the opening's tools/opening_rule source)
BUILDS = {"darkcastle_chimps": ("Dark Castle", "guide")}
THREATS = ("camo", "lead", "ceramic", "moab", "bfb", "zomg", "ddt", "bad")
# the Poplust druids stand within this (screen fractions) of the hero
POPLUST_SPREAD = 0.2


def _load(sid):
    return yaml.safe_load((MAPS / f"{sid}.yaml").read_text(encoding="utf-8"))


def _final_tiers(d):
    """{tower id: its last tiers in the plan}."""
    out = {}
    for st in d["plan"]:
        if st["do"] == "place":
            out[st["id"]] = "0-0-0"
        elif st["do"] == "upgrade":
            out[st["id"]] = st["to"]
    return out


def test_each_build_is_an_untested_plan_first_map_build():
    for sid, (name, _) in BUILDS.items():
        d = _load(sid)
        assert d["map"] == name and d["planner"]["maps"] == [name], sid
        assert d["plan_first"] is True and d["modes"] == ["chimps"], sid
        assert d.get("starter") == "none", sid
        assert d["planner"]["base_success"] == {"chimps": pin_spots.UNTESTED_SUCCESS}, sid


def test_each_opening_meets_the_opening_rule():
    for sid, (_, source) in BUILDS.items():
        d = _load(sid)
        src, why = OR.opening_source(d)
        assert src == source, (sid, src, why)
        assert not OR.aimed_pierce_opening(d), sid


def test_every_threat_has_an_answer():
    for sid in BUILDS:
        answers = _load(sid).get("answers") or {}
        missing = [t for t in THREATS if not answers.get(t)]
        assert not missing, (sid, missing)


def test_dark_castle_has_the_guides_whole_core():
    d = _load("darkcastle_chimps")
    kinds = {st["id"]: st["kind"] for st in d["plan"] if st["do"] == "place"}
    tiers = _final_tiers(d)
    druids = {tid: tiers[tid] for tid, k in kinds.items() if k == "druid"}
    assert sorted(druids.values()) == ["0-1-4"] * 5 + ["0-1-5", "4-0-2"], druids
    assert any(kinds[t] == "alchemist" and v == "5-0-1" for t, v in tiers.items()), tiers
    assert any(kinds[t] == "village" and v == "2-0-2" for t, v in tiers.items()), tiers
    order = [(st["id"], st.get("to")) for st in d["plan"]]
    avatar = next(i for i, (tid, to) in enumerate(order) if to == "0-1-5")
    extra = [o for o in order[avatar + 1:] if o[0] != "p1"]
    assert not extra, ("after Avatar of Wrath only the Perma-Spike insurance", extra)


def test_dark_castle_poplusts_stand_by_obyn():
    d = _load("darkcastle_chimps")
    at = {st["id"]: st["at"] for st in d["plan"] if st["do"] == "place" and st.get("at")}
    tiers = _final_tiers(d)
    poplusts = [t for t, v in tiers.items() if v in ("0-1-4", "0-1-5")]
    far = {t: round(math.dist(at[t], at["hero"]), 3) for t in poplusts if math.dist(at[t], at["hero"]) > POPLUST_SPREAD}
    assert not far, far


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
