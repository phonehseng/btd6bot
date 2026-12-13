"""Water Park CHIMPS: an opening that holds both lanes of rounds 6-10.

Why
---
Water Park CHIMPS lost five of its six games in round 7 and the other in
round 6 (cases 20261112_202457, 20261113_041444, _062323, _075317 and
20261205_032348_WaterPark_chimps). Every one of them opened with the guide's
dart and boomerang, later with a second dart: on 2026-12-05 round 6 came 99%
along the route and round 7's blues left at the bottom left of the pool,
where none of the three towers reached, while the model rated round 7 1.48.
Rounds 7 and 9 take the pool lane, 6, 8 and 10 the slide lane.

No Water Park opening is proven live and the guide's has lost, so the
opening must meet tools/opening_rule's third rule: the corrected model (0.6
of the margin) at 1.0 or more on rounds 6-10 on both lanes. A beam search on
2026-12-06 found only skywarden openings that do: two skywardens on the
centre floaty at round 6, two on the slide by round 8, two first tiers by
round 9 (strategies/maps/waterpark_chimps.yaml, "Opening, 2026-12-06").

What is tested
--------------
  * the opening meets tools/opening_rule (the model rule; nothing in it is
    an aimed-pierce boat);
  * round 6 starts with two damage towers bought from the $650;
  * on each lane, every round 6-10 rates at least LIFT over the lost board of
    2026-12-05 (boomerang, dart and dart: 1.11 / 1.48 / 1.04 / 0.87 / 1.09 on
    the worse lane);
  * camo (round 24) and lead (round 28) are answered in time: the sniper's
    Night Vision before round 24, the boomerang's Red Hot Rangs before 28.

Changed 2026-12-07 (cases 20261206_154353 and _184015, lost round 7 on the
skywarden opening). The model rule's skywarden opening is refused now
(opening_rule.DOUBLE_COUNTED, backlog 116) and its ratings were wrong by
about 2x; replaying the journals showed the lost boards left the pool lane's
exit bare. The opening is a 0-0-0 sub at the pool's bottom left and a wizard
on the slide, chosen for reaching both lanes' exit stretches
(tests/test_early_exits_offline.py); the main model rates that board lower
than the old ones on the pool lane (0.53-0.59 on rounds 6-7 against 1.3-1.5
for the dart/boomerang boards that lost six times), so the two tests that
held it to the model's numbers (the opening rule and the lift over the lost
board) are replaced by what the build is for: a water tower at the pool and
no skywarden stack. Credited ratings are in the build's header.

Run: python tests/test_waterpark_chimps_round7_offline.py (no game).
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
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "waterpark_chimps.yaml"


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def test_the_opening_holds_the_slide_and_reaches_the_pool_exit():
    """Changed 2026-12-12 (case 20261212_102931, lost round 6): the sub at the
    pool reached only water, so the slide lane's round 6 met a lone wizard.
    Round 6 now starts with a tower on the centre floaty (both lanes loop
    round it) and one on the slide.

    Changed again 2026-12-12 13:00 (case 20261212_114540, lost round 7): the
    pool-exit dart came after round 6 and round 7 met the bare pool exit.

    Changed a third time 2026-12-12 19:00 (case 20261212_180500, lost round
    6): the druid + pool dart opening left round 6 to the druid alone when
    the pool dart was passed over. The centre tower is now an engineer
    ($380), so the centre and the slide dart ($595) stand for round 6 and
    leave the $215 pool-exit dart affordable by round 7 ($55 + round 6's
    $163): every lane meets its first round with its exit in reach."""
    d = build()
    assert not OR.aimed_pierce_opening(d)
    assert OR.double_counted_share(d) <= 0.5, OR.double_counted_share(d)
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    placed = [(bought[i], st) for i, st in enumerate(d["plan"]) if st["do"] == "place" and st["kind"] != "hero"]
    centre = lambda st: abs(st["at"][0] - 0.5) < 0.04 and abs(st["at"][1] - 0.6) < 0.04       # noqa: E731
    slide = lambda st: 0.55 < st["at"][0] < 0.7 and 0.4 < st["at"][1] < 0.52                  # noqa: E731
    pool = lambda st: st["at"][0] < 0.25 and st["at"][1] > 0.7                                # noqa: E731
    first = [st for r, st in placed if r == 6]
    assert any(centre(st) for st in first) and any(slide(st) for st in first), first
    assert any(pool(st) for r, st in placed if r <= 7), placed
    # round 7's cash: the $650 less round 6's towers, plus round 6's $163
    spent = sum(S.T.tower_cost(st["kind"], "hard") for st in first)
    assert 650 - spent + 163 >= S.T.tower_cost("dart", "hard"), spent


def test_the_pool_dart_is_off_the_refused_rim():
    """18:04 on 2026-12-12 the game refused a dart at (0.195, 0.743), the
    pink floaty's lower right rim; the pin now stands in its middle column."""
    d = build()
    d2 = next(st for st in d["plan"] if st.get("id") == "d2")
    assert abs(d2["at"][0] - 0.178) < 0.01 and d2["at"][1] <= 0.735, d2["at"]


def test_the_pool_dart_gets_its_range_by_round_7():
    """Case 20261212_185337 (lost round 7 with every planned tower standing):
    the bare pool-exit dart reached 4-7% of the pool lane. Long Range Darts
    ($95) on it is the cheapest lift of the pool lane's round 7, so it comes
    right after the dart, before anything else. buy_rounds counts cash at
    round starts only, so it shows round 8; live, the bot buys mid-round and
    round 7's pops pay for it during round 7."""
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    ids = [(st.get("id"), st.get("to")) for st in d["plan"]]
    place = ids.index(("d2", None))
    assert ids[place + 1] == ("d2", "0-0-1"), ids[place:place + 3]
    assert bought[place + 1] <= 8, bought[place + 1]
    assert S.T.upgrade_cost("dart", 3, 1, "hard") < 163, "round 7's pops must pay for it"


def test_round_6_starts_with_two_damage_towers():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    first = [st for i, st in enumerate(d["plan"]) if bought.get(i) == 6 and st["do"] == "place"
             and st["kind"] != "hero" and st["kind"] not in S.Executor.BUFFERS]
    assert len(first) >= 2, first


def test_camo_and_lead_are_answered_in_time():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    at = {(st["id"], st.get("to")): bought[i] for i, st in enumerate(d["plan"]) if st["do"] == "upgrade"}
    assert at[("s1", "0-1-2")] < 24, at[("s1", "0-1-2")]
    assert at[("r1", "0-2-2")] < 28, at[("r1", "0-2-2")]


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
