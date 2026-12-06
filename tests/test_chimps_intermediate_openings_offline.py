"""Intermediate CHIMPS builds whose openings did not meet tools/opening_rule.

Why
---
On 2026-12-06 four Intermediate CHIMPS builds without a medal were checked
against tools/opening_rule (live-proven, the guide's own, or the corrected
model at 1.0 or more on rounds 6-10 on every lane):

  * luminouscove_chimps: the guide's dart + boat lost round 8 in both games
    (2026-11-12 16:02 and 16:40, rated 2.48: backlog 107). Now two subs and
    three skywardens by round 10 (corrected 1.03), the guide's dart, boat and
    Brickell after them.
  * balance_chimps: the opening search's druid, dart and tack (corrected
    0.60). Now two druids and a skywarden (corrected 1.02), no starter, and
    Sauda no longer opens alone.
  * bloonariusprime_chimps: the opening search's druid and glue before the
    guide's towers (0.59). No searched board reaches the rule there (round
    9's 30 greens: 1.09 raw at best), so the guide's own opening is back -
    three darts, the sub and the sniper in its order, on the cells pinned
    from its words - and MIB answers the camo DDTs of rounds 90 and 93.
  * coveredgarden_chimps meets the rule (the guide's opening); its village
    stood 0.58 of the screen above the ace and moved to the legal cell
    nearest it.

What is tested
--------------
  * each of the three openings meets the rule, by the source named;
  * the model openings stand two damage towers at round 6 and hold no boat;
  * the guide opening is bought in the guide's order;
  * rounds 90 and 93 on Bloonarius Prime rate over the 0.21 / 0.13 of the
    board without MIB.

Run: python tests/test_chimps_intermediate_openings_offline.py (no game).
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
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"
SOURCE = {"luminouscove_chimps": "model", "balance_chimps": "model", "bloonariusprime_chimps": "guide"}


def _load(sid):
    return yaml.safe_load((MAPS / f"{sid}.yaml").read_text(encoding="utf-8"))


def test_each_opening_meets_the_rule_by_its_source():
    for sid, want in SOURCE.items():
        src, why = OR.opening_source(_load(sid))
        assert src == want, (sid, src, why)


def test_the_model_openings_stand_two_towers_at_round_6_and_no_boat():
    for sid, want in SOURCE.items():
        if want != "model":
            continue
        d = _load(sid)
        assert not OR.aimed_pierce_opening(d), sid
        bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
        first = [st for i, st in enumerate(d["plan"]) if bought.get(i) == 6 and st["do"] == "place"
                 and st["kind"] != "hero" and st["kind"] not in S.Executor.BUFFERS]
        assert len(first) >= 2, (sid, first)
        assert not d.get("hero_opens"), sid


def test_bloonarius_prime_buys_the_guides_opening_in_its_order():
    d = _load("bloonariusprime_chimps")
    kinds = [st["kind"] for st in d["plan"][:5]]
    assert kinds == list(OR.GUIDE["Bloonarius Prime"]), kinds


def test_bloonarius_prime_answers_the_camo_ddts():
    saved, D.STATUS_RATING = D.STATUS_RATING, True
    try:
        m = O.lane_margins(_load("bloonariusprime_chimps"), (90, 93))
    finally:
        D.STATUS_RATING = saved
    worst = {r: min(lane[r] for lane in m.values()) for r in (90, 93)}
    assert worst[90] >= 1.0 and worst[93] >= 0.6, worst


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
