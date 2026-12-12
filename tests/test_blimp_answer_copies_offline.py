"""The blimp check finishes the tower it placed before it places another.

Workshop Impoppable (2026-11-11 08:23, chimps_ninja_sun; journal
20261111_082329_Workshop_impoppable.jsonl): from round 35 the blimp check
read round 40's MOAB at 0.0x of the 2.5x wanted. Within seven seconds it
placed three bombs, each "bought toward new bomb 0-3-0 ($2430)", and
upgraded none of them; in rounds 38 and 39 two bare supers followed. $6,750
went into five towers without an upgrade - more than the Sticky Bomb
($6,000) the plan could not pay - and the MOAB took the one life.

Why: _dps_options rates a tower standing by the track inside its range
(next to none on Workshop's belts) but a new tower by a credit of about
2.5 x its range, since its spot is not known yet. The bare bomb's upgrade
was worth nothing in reach and a fresh bomb always looked better.

Now the towers the check placed are heard first (_copy_speaks_against): no
new copy while one of them is below the tiers wanted, and none when a
finished copy deals under a quarter of the credit from where it stands.

The same map, the same day, 17:30 (loss case 20261111_173206_Workshop_
impoppable): with one bomb standing the check went on to a $2,946 Super
Monkey, a dart, an alchemist, a boomerang, an ace and an engineer - a new
kind each time, none upgraded, $5,724 in three rounds, and the reading stayed
at 0.1x. No option added a tenth of the 496 blimp HP missing, and the check
then took "the cheapest option of all". Now the cheapest option is only
taken when it is worth its price (Executor._worth_ramping: all the cash that
comes before the round, spent at its damage per dollar, adds a tenth of what
is missing); here none is, and nothing is bought
(test_nothing_is_bought_when_nothing_matters).
Run: python tests/test_blimp_answer_copies_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import simulate_threats as SIM               # noqa: E402
from btd6bot import mapgeom as G             # noqa: E402
from btd6bot import strategy as S            # noqa: E402
from btd6bot import threats as TH            # noqa: E402
from btd6bot.layout import LAYOUTS           # noqa: E402
from btd6bot.maplearn import MapModel        # noqa: E402

MAP, MODE, BUILD, RND, BLIMP_ROUND = "Workshop", "impoppable", "chimps_ninja_sun", 35, 40
# the live board when the check first bought (bot.log 08:23-08:29), then its first bomb
BOARD = [
    ("n1", "ninja", "3-0-2", 0.355, 0.453), ("starter", "dart", "3-2-0", 0.077, 0.598),
    ("n2", "ninja", "2-0-3", 0.516, 0.453), ("a1", "alchemist", "2-2-0", 0.478, 0.453),
    ("ninja1", "ninja", "3-0-2", 0.804, 0.598), ("dart1", "dart", "2-0-3", 0.831, 0.632),
    ("ninja2", "ninja", "2-0-0", 0.794, 0.649), ("dart2", "dart", "0-2-3", 0.318, 0.453),
]
FIRST_BOMB = ("ans_blimps_bomb", "bomb", "0-0-0", 0.617, 0.368)


def _executor(board):
    """An executor of the build on the map with `board` standing."""
    m = G.apply(MapModel(MAP, LAYOUTS["16:10"]["playfield"]), G.load(MAP))
    g = SIM.CashGame(MODE, "obyn", m)
    g.round = RND
    ex = S.Executor(g, m, S.load_all()[BUILD], MODE, SIM.full_account())
    for tid, kind, cross, x, y in board:
        g.towers[tid] = SIM.Placed(tid, kind, x, y, tiers=[int(c) for c in cross.split("-")])
    ex.purchased = len(g.towers)
    ex._init_threats()      # the round set and threat table, as Match does at the game's start
    return ex


def _new(ex, kind):
    """The check's new-tower options of one kind: [(description, tower id)]."""
    load = ex.blimp_load(BLIMP_ROUND)
    return [(o["desc"], o["steps"][0]["id"]) for o in ex._dps_options(load) if o["desc"].startswith(f"new {kind}")]


def test_the_ids_of_a_needs_copies_come_from_one_place():
    ex = _executor(BOARD)
    ids = ex._answer_copy_ids("blimps", "bomb")
    assert ids == ["ans_blimps_bomb", "ans_blimps_bomb2", "ans_blimps_bomb3"], ids
    assert len(ids) == ex.ANSWER_COPIES
    assert ex._new_tower_option("blimps", "bomb", 1000, (0, 3, 0))["steps"][0]["id"] == ids[0]


def test_no_second_bomb_while_the_first_is_bare():
    """With the first bomb standing at 0-0-0, no upgraded new bomb is
    offered: live, two more followed for $900 and none was upgraded."""
    if not TH.available():
        return
    ex = _executor(BOARD + [FIRST_BOMB])
    upgraded = [d for d, _ in _new(ex, "bomb") if not d.endswith("0-0-0")]
    assert not upgraded, upgraded


def test_an_unfinished_copy_speaks_against_and_a_finished_one_in_reach_does_not():
    """The rule itself, with the reach of the copy given by hand."""
    if not TH.available():
        return
    ex = _executor(BOARD + [FIRST_BOMB])
    load = ex.blimp_load(BLIMP_ROUND)
    track, rng = ex._track_length(), ex._range_units
    credit = TH.blimp_capacity([("__new__", "bomb", (0, 3, 0))], load, track, rng)
    assert credit > 0

    def in_reach(tid, kind):
        """As much track as a new tower is credited with."""
        return 2.5 * rng(kind)

    def out_of_reach(tid, kind):
        return 0.0

    # bare: another 0-3-0 is refused wherever it stands
    assert ex._copy_speaks_against("bomb", (0, 3, 0), credit, load, track, rng, in_reach)
    # finished and in reach: a second one may come
    ex.g.towers["ans_blimps_bomb"].tiers = [0, 3, 0]
    assert not ex._copy_speaks_against("bomb", (0, 3, 0), credit, load, track, rng, in_reach)
    # finished but with no track in its range: this map's spots do not carry that kind
    assert ex._copy_speaks_against("bomb", (0, 3, 0), credit, load, track, rng, out_of_reach)
    # a kind the check has not placed yet is never spoken against
    assert not ex._copy_speaks_against("ace", (3, 0, 0), credit, load, track, rng, out_of_reach)


# the bomb the 17:30 game placed first, and the cash it then spent on a bare super
LIVE_BOMB = ("ans_blimps_bomb", "bomb", "0-0-0", 0.810, 0.649)
SUPER_CASH, SUPER_ROUND = 3000, 38


def test_no_bare_drip_when_one_buy_matters():
    """Round 38, one bomb standing, $3,000 in hand: live the check placed a
    bare super, then a new bare kind each round.

    Until 2026-12-11 Workshop's track was measured as 21 units (the median
    of its ten belt pieces, threats.track_length), every option's gain was
    a tenth of its worth, none was worth its price and nothing was bought.
    Measured per route (308 units) a Fighter Plane ace (3-0-0) adds about
    300 of the ~430 blimp HP missing for $3,360 of the $6,036 before round
    40: one purchase that matters. The check now starts that ace, and still
    no bare super or other bare kind."""
    if not TH.available():
        return
    ex = _executor(BOARD + [LIVE_BOMB])
    assert ex._track_length() > 250, "Workshop's route, not one belt piece"
    ex.g.cash = ex.cash_seen = SUPER_CASH
    ex.idx = len(ex.plan)           # the plan has no say here: only the check's own pick is asked
    load = ex.blimp_load(BLIMP_ROUND)
    ratio = ex.blimp_ratio(load)
    short = (ex.ramp_bar(load) - ratio) * load["hp"]
    money = SUPER_CASH + sum(TH.round_cash(ex.round_set, r) * ex.income_mult
                             for r in range(SUPER_ROUND, BLIMP_ROUND))
    opts = ex._dps_options(load)
    assert opts, "the check still has options to weigh"
    # a tier 5 would close it, but not on the cash that comes before round 40
    assert all(o["gain"] < short for o in opts if o["cost"] <= money), "none closes the shortfall"
    big = [o for o in opts if o["cost"] <= money and o["gain"] >= ex.RAMP_MIN_GAIN_SHARE * short]
    assert big and all(not o["desc"].endswith("0-0-0") for o in big), big
    assert ex._worth_ramping({"gain": 3502.0, "cost": 3360}, 33_782, 47_263),         "Water Park round 84: an ace adding 7% for a tenth of the cash is"
    before = set(ex.g.towers)
    ex._answer_ramp(BLIMP_ROUND, load, ratio, SUPER_CASH, SUPER_ROUND)
    new = {tid: ex.g.towers[tid].kind for tid in set(ex.g.towers) - before}
    assert set(new.values()) <= {o["steps"][0].get("kind") for o in big}, new
    assert "super" not in new.values(), new


def test_a_first_copy_is_still_offered():
    """Nothing placed yet: the check may still buy its first bomb."""
    if not TH.available():
        return
    ex = _executor(BOARD)
    news = _new(ex, "bomb")
    assert news and all(tid == "ans_blimps_bomb" for _, tid in news), news


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} passed")
