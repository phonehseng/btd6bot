"""In a mode with lives, a plan_first build's plan also gives its blimp-ramp
turn away when the blimps would end the game and its next step cannot be
paid before them.

#Ouch Half Cash (ouch_half_cash, about 30 games 2026-12-10..12, every one
lost on rounds 36-40; loss case 20261212_004915_Ouch_half_cash): from round
38 the blimp check read round 40's MOAB at 0.88x of its 1.4x bar. The plan's
next step was Monkey Pirates (b7 -> 0-4-2, $4,210), out of reach before
round 40, but the plan kept its ramp turn because the game had lives
(Executor._answer_ramp / _plan_first_gives_up_ramp were one-life only). The
MOAB (616 lives) took all 52 lives with $2,353 in hand.

Held here on that game's round-39 board (the journal's place/upgrade
events) with its round-39 cash.

Run: python tests/test_plan_first_ramp_lethal_lives_offline.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from btd6bot import dps_model as D                      # noqa: E402
from btd6bot import mapgeom as G                        # noqa: E402
from btd6bot import strategy as S                       # noqa: E402
from btd6bot import threats as TH                       # noqa: E402
import test_reinforce_budget_offline as SETUP           # noqa: E402  (MapModel, LAYOUTS, SIM)

MAP, MODE, BUILD = "#Ouch", "half_cash", "ouch_half_cash"
RND, CASH, MOAB_ROUND = 39, 594, 40      # the journal's "round 39" line
WAITING = ("b7", "0-4-2")                # Monkey Pirates, the plan's next step
BOARD = [
    ("b3", "buccaneer", "0-3-2", 0.4729, 0.4531), ("b4", "buccaneer", "2-0-2", 0.4515, 0.5213),
    ("b6", "buccaneer", "2-3-0", 0.4088, 0.4872), ("b7", "buccaneer", "0-3-2", 0.3767, 0.5383),
    ("b1", "buccaneer", "2-3-0", 0.5050, 0.5213), ("g1", "glue", "0-1-0", 0.2805, 0.5980),
]


def _setup(lives=True):
    """The executor at the start of round 39 of the lost game."""
    m = G.apply(SETUP.MapModel(MAP, SETUP.LAYOUTS["16:10"]["playfield"]), G.load(MAP))
    g = SETUP.SIM.CashGame(MODE, "quincy", m)
    g.cash, g.round = CASH, RND
    ex = S.Executor(g, m, S.load_all()[BUILD], MODE, SETUP.SIM.full_account())
    for tid, kind, cross, x, y in BOARD:
        g.towers[tid] = SETUP.SIM.Placed(tid, kind, x, y, tiers=[int(c) for c in cross.split("-")])
    ex.purchased = len(g.towers)
    ex.idx = next(i for i, st in enumerate(ex.plan)
                  if st.get("id") == WAITING[0] and st.get("to") == WAITING[1])
    ex._init_threats()
    ex.cash_seen = CASH
    if not lives:
        ex.rules = dict(ex.rules, lives=10_000)    # a MOAB through would not end this game
    return ex


def _ready():
    return D.available() and TH.available()


def test_round_40_reads_short_and_ends_the_game():
    if not _ready():
        return
    ex = _setup()
    assert ex.plan_first() and not ex.rules.get("one_life")
    load = ex.blimp_load(MOAB_ROUND)
    ratio = ex.blimp_ratio(load)
    assert ratio < ex.RAMP_OK, ratio
    assert ex._blimps_end_the_game(MOAB_ROUND)
    assert ex._plan_step_out_of_reach(ex.plan[ex.idx], ex._money_before(MOAB_ROUND, RND), MOAB_ROUND)
    print(f"round 40: blimp check {ratio:.2f}x, Monkey Pirates out of reach")


def test_the_plan_gives_its_ramp_turn_away():
    if not _ready():
        return
    ex = _setup()
    ratio = ex.blimp_ratio(ex.blimp_load(MOAB_ROUND))
    assert ex._plan_first_gives_up_ramp(MOAB_ROUND, ratio, ex._money_before(MOAB_ROUND, RND))


def test_not_when_the_blimps_would_not_end_the_game():
    """With lives to absorb the MOAB, the plan keeps its turn as before."""
    if not _ready():
        return
    ex = _setup(lives=False)
    ratio = ex.blimp_ratio(ex.blimp_load(MOAB_ROUND))
    assert not ex._blimps_end_the_game(MOAB_ROUND)
    assert not ex._plan_first_gives_up_ramp(MOAB_ROUND, ratio, ex._money_before(MOAB_ROUND, RND))


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_") and callable(t):
            t()
            print("ok ", name)
