"""The Advanced CHIMPS map builds of 2026-12-06: Off The Coast, Underground, Another Brick.

Why
---
These maps had no CHIMPS build (docs/medal_coverage.md, 2026-12-06: only the
general chimps_ninja_sun at p=0.03-0.06, unplayed). Each build follows a
written guide (docs/chimps_map_guides.md) step by step with plan_first, its
spots pinned legal and never refused on the live map (tools/pin_spots.py).
One-life openings must meet tools/opening_rule: Off The Coast and Underground
open with their guide's own first purchases; Another Brick's guide opens with
Sauda alone (a lone hero lost round 6 twice on Lost Crevasse), so it opens
with skywardens the corrected model rates as holding.

What is tested
--------------
  * each build is a plan_first, untested (base_success 0.5) map build for
    its one map, with no starter added;
  * its opening meets tools/opening_rule from the expected source and has no
    aimed-pierce boat;
  * every threat the bot checks has an answer listed;
  * the replay (optimize_builds.replay_plan, live sight, status effects on)
    has no more rounds of 6-100 under 1.0 than when the build was written
    (MAX_WEAK), so a later change cannot quietly make it worse.

Run: python tests/test_advanced_chimps_builds_offline.py (no game).
"""
import logging
import sys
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

MAPS = ROOT / "strategies" / "maps"
# build id -> (map, the opening's tools/opening_rule source, rounds of 6-100 under 1.0 when written)
BUILDS = {
    # 14 since the village came before the heli's 4-0-2 (case 20261206_185616, round 54)
    "offthecoast_chimps": ("Off The Coast", "guide", 14),
    # 19 since main's re-extract of the 2026-12-04 game model (3917f49): round 40
    # went to 0.76; moving a sniper tier before the second village lifts it to
    # 0.87 but drops round 78 to 0.31, so the plan is kept
    # 2026-12-07 (case 20261206_185857, round 10): the guide's desperado opening
    # lost as written (opening_rule.GUIDE_LOST); two druids and a wizard open now
    # 2026-12-12: lowered for the bramble group cap (dps_model._patch_hits); 19 weak rounds since.
    "underground_chimps": ("Underground", None, 19),   # 16 before LOTS_PER_GROUP 6 -> 12 (docs/early_round_model.md): rounds 38 and 58 now rate 0.99
    # 2026-12-07 (case 20261206_190033, round 6): the five-skywarden opening lost
    # in seconds (backlog 116); a druid and an engineer open now. The old 22
    # leaned on skywardens the model counts twice all game
    "anotherbrick_chimps": ("Another Brick", None, 29),
}
# Openings no board meets the rule with on $650 (round 6 tops out near 1.2
# raw, 0.72 corrected, once skywarden stacks are refused - backlog 116): the
# best searched board, held to its corrected worst over rounds 6-10. Both open
# with two towers on round 6 (a druid and a dart), never a lone one.
# Another Brick 0.64 -> 0.55 (2026-12-07, case 20261207_011415): the opening is a sub and a
# wizard now, chosen for reaching the route's last stretch (tests/test_early_exits_offline.py);
# this model (skywarden counted twice, no early credits) rates it lower than the druid + dart
# that lost, the credited model of branch fix/early-round-model higher (0.64 against 0.40).
# Another Brick 0.55 -> 0.46 (2026-12-12): the sub + wizard lost round 7 four times on a
# rating the model put at 0.76-0.87 corrected; the opening is a ninja and a dart with the
# ninja's upgrades before the druid now (tests/test_anotherbrick_chimps_opening_offline.py),
# which this model rates lower. The floor only guards against a worse edit of this board.
UNDER_RULE = {"underground_chimps": 0.74, "anotherbrick_chimps": 0.46}
THREATS = ("camo", "lead", "ceramic", "moab", "bfb", "zomg", "ddt", "bad")


def _load(sid):
    return yaml.safe_load((MAPS / f"{sid}.yaml").read_text(encoding="utf-8"))


def test_each_build_is_an_untested_plan_first_map_build():
    for sid, (name, _, _) in BUILDS.items():
        d = _load(sid)
        assert d["map"] == name and d["planner"]["maps"] == [name], sid
        assert d["plan_first"] is True and d["modes"] == ["chimps"], sid
        assert d.get("starter") == "none", sid
        assert d["planner"]["base_success"] == {"chimps": pin_spots.UNTESTED_SUCCESS}, sid


def test_each_opening_meets_the_opening_rule():
    for sid, (_, source, _) in BUILDS.items():
        d = _load(sid)
        assert not OR.aimed_pierce_opening(d), sid
        assert OR.double_counted_share(d) <= 0.5, (sid, OR.double_counted_share(d))
        if source is None:
            m = OR.model_margins(d)
            assert min(m.values()) >= UNDER_RULE[sid], (sid, m)
            continue
        src, why = OR.opening_source(d)
        assert src == source, (sid, src, why)


def test_every_threat_has_an_answer():
    for sid in BUILDS:
        answers = _load(sid).get("answers") or {}
        missing = [t for t in THREATS if not answers.get(t)]
        assert not missing, (sid, missing)


def test_no_more_weak_rounds_than_when_written():
    saved, D.STATUS_RATING = D.STATUS_RATING, True     # CHIMPS rates with status effects live
    try:
        for sid, (_, _, max_weak) in BUILDS.items():
            m = O.replay_plan(_load(sid), range(6, 101), live_sight=True)
            weak = {r: round(v, 2) for r, v in m.items() if v < 1.0}
            assert len(weak) <= max_weak, (sid, len(weak), weak)
    finally:
        D.STATUS_RATING = saved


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
