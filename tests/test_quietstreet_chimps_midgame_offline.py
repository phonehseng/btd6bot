"""Quiet Street CHIMPS: spike factories, a druid and Ring of Fire hold the middle game.

Three games on the guide's sniper wall held rounds 6-48 or longer on the same
opening and were lost in the middle game: round 52 (loss case
20261113_062147_QuietStreet_chimps), 54 (20261113_113301) and 49
(20261205_032153_QuietStreet_chimps). In each the bloons came 86-96% along the
route round after round while the plan bought sniper tiers, discount villages
and an alchemist; the 2026-12-05 game started round 49 (10 rainbows, 18
ceramics) rated 0.78 after $1,080 of Monkey Business and Commerce. The plan's
replay rated 38 rounds under 1.0, 15 of them in rounds 34-64.

From round 35 the build now buys two spike factories to Spiked Mines, a druid
(Druid of the Jungle), the tack's Ring of Fire, a Radar/Jungle Drums village,
Maim MOAB, Crossbow Master and the Inferno Ring.

Checked here:
  * the opening is the one the three games played (tools/opening_rule.PROVEN);
  * the spike factories, the druid and Ring of Fire come before Maim MOAB, and
    the plan buys no discount tier (Monkey Business / Commerce);
  * replayed as the executor buys (optimize_builds.replay_plan, CHIMPS cash,
    live sight, status effects on), every round 40-78 rates 1.0 or more - the
    lost rounds 49, 52 and 54 among them - and no more than MAX_WEAK rounds of
    31-100 rate under 1.0 (the lost plan: 32).

Legal spots and the plan's cost by round 100 are checked for every guide
build in test_chimps_intermediate_guides_offline.py.

Round 40 (2026-12-07, cases 20261206_154117 and 20261206_183748): the moab
answer was Ring of Fire, a later plan step; the threat check held cash for it
ahead of Spiked Balls and both games lost round 40's MOAB. Checked here: the
moab answer is a step the plan buys before round 40, and no earlier plan step
comes after it, and round 40 rates ROUND_40_FLOOR or more in plan order.

Run: python tests/test_quietstreet_chimps_midgame_offline.py (no game)."""
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import opening_rule as OR  # noqa: E402
import optimize_builds as O  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "quietstreet_chimps.yaml"
LOST_ROUNDS = (49, 52, 54)
HELD = range(40, 79)
# rounds 31-100 under 1.0 left: 34 and 39 (held live at 0.77-0.87 in all
# three games), 79, 92, 95, 98 and 99
MAX_WEAK = 8
ROUND_40_FLOOR = 1.1     # plan order (Spiked Balls first); the order the lost games bought: 0.65


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _upgrade(plan, tower, tiers):
    """Position of the step that takes `tower` to `tiers`."""
    return next(i for i, st in enumerate(plan) if st.get("id") == tower and st.get("to") == tiers)


def _place(plan, tower):
    """Position of the step that places `tower`."""
    return next(i for i, st in enumerate(plan) if st["do"] == "place" and st["id"] == tower)


@lru_cache(maxsize=None)
def _margins():
    saved = D.STATUS_RATING
    D.STATUS_RATING = True          # CHIMPS rates with status effects live
    try:
        return O.replay_plan(_build(), rounds=range(31, 101), live_sight=True)
    finally:
        D.STATUS_RATING = saved


def test_the_opening_is_the_one_the_lost_games_held():
    src, why = OR.opening_source(_build())
    assert src == "proven", why


def test_spikes_druid_and_ring_of_fire_come_before_maim():
    plan = _build()["plan"]
    maim = _upgrade(plan, "sb", "4-2-0")
    for step in (_upgrade(plan, "p1", "4-2-0"), _upgrade(plan, "p2", "4-2-0"),
                 _upgrade(plan, "dr1", "1-3-0"), _upgrade(plan, "t1", "4-0-2")):
        assert step < maim, (plan[step], plan[maim])
    assert _place(plan, "p1") < _upgrade(plan, "t1", "4-0-2") < _place(plan, "p2")


def test_no_discount_village_tier():
    for st in _build()["plan"]:
        if st.get("id", "").startswith("v") and st["do"] == "upgrade":
            assert O.parse_cross(st["to"])[2] == 0, st


def test_the_middle_game_holds_in_the_model():
    m = _margins()
    weak = {r: round(m[r], 2) for r in HELD if m[r] < 1.0}
    assert not weak, weak
    for r in LOST_ROUNDS:
        assert m[r] >= 1.0, (r, m[r])
    under = [r for r, v in m.items() if v < 1.0]
    assert len(under) <= MAX_WEAK, under



def test_the_moab_answer_is_the_plans_next_step_before_round_40():
    """The moab answer is not a later plan step the threat check would pull
    ahead of earlier ones (Ring of Fire before Spiked Balls lost round 40
    twice), and the plan buys it before round 40."""
    import pin_spots
    d = _build()
    plan = d["plan"]
    (answer,) = d["answers"]["moab"]
    i = _upgrade(plan, answer["id"], answer["to"])
    bought = pin_spots.buy_rounds(plan, "chimps", d.get("hero"))
    assert bought[i] <= 40, (answer, bought[i])     # buy_rounds: bought before round 40 plays
    later_ring = _upgrade(plan, "t1", "4-0-2")
    assert i < later_ring, (answer, "Ring of Fire comes before the moab answer")
    assert _margins()[40] >= ROUND_40_FLOOR, _margins()[40]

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
                import traceback
                traceback.print_exc()
                print("FAIL", fname, repr(e)[:600])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
