"""Another Brick CHIMPS: the opening spends its cash on two corner towers.

Why
---
anotherbrick_chimps opened with a 0-0-0 sub in the lower pool and a 0-0-0
wizard at the top left (2026-12-07). That board lost round 7 four times
(journals 20261207_124948, 20261208_050754, 20261212_040235 and
20261212_073823; loss cases 20261212_040317 and 20261212_073906). Each time
both towers stood at their pins, nothing was refused, and round 6 held; then
the plan's next step was the druid ($430) and plan_first kept the cash for
it: the bot started round 7 with $193 and no third tower, and round 7's
blues, reds and greens ran past the two 0-0-0 towers within ten seconds
(end_020-022 stills: the bloons go down the entry road past the wizard and
leave by the exit road under the bottom-left corner). The model rated round
7 at 1.27, so it was no warning.

The fix puts the money into damage at once: a ninja on the top-left corner
(the entry road and the top lane) and a dart below the lower pool, beside
the exit road (the corner cell above the pool is refused live), $555 on
round 6, then the ninja's 0-0-1 (round 8) and 1-0-1 (round 10) before the
druid. The ninja + dart kinds are the opening of
chimps_ninja_sun, which won Another Brick Impoppable to round 100 with no
life lost (results.jsonl, 2026-11-03) on Impoppable's higher prices and
the same $650. The ninja is the plan's n1 (the guide's 4-0-2 ninja), only
bought first and on the corner.

What is tested
--------------
  * the opening holds no sub and no wizard 0-0-0 (the lost board);
  * round 6 buys two damage towers, the ninja and the dart;
  * the ninja's 0-0-1 is bought by round 8 and its 1-0-1 before the
    druid, so the round-7 cash goes into damage instead of waiting.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import pin_spots  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "anotherbrick_chimps.yaml"


def _plan():
    d = yaml.safe_load(BUILD.read_text(encoding="utf-8"))
    return d, d["plan"], pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))


def test_the_lost_sub_and_wizard_board_is_gone():
    _, plan, bought = _plan()
    early = [st["kind"] for i, st in enumerate(plan) if st["do"] == "place" and bought[i] <= 7]
    assert "sub" not in early and "wizard" not in early, early


def test_round_6_buys_the_ninja_and_the_dart():
    _, plan, bought = _plan()
    r6 = sorted(st["kind"] for i, st in enumerate(plan) if st["do"] == "place" and bought[i] == 6)
    assert r6 == ["dart", "ninja"], r6


def test_the_ninja_upgrades_before_the_druid():
    _, plan, bought = _plan()
    idx = {(st["id"], st.get("to", "place")): i for i, st in enumerate(plan)}
    druid = idx[("d1", "place")]
    assert idx[("n1", "1-0-1")] < druid
    assert bought[idx[("n1", "0-0-1")]] <= 8, bought[idx[("n1", "0-0-1")]]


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
