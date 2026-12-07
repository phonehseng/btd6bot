"""A plan_first build's own blimp step goes before a plan step the cash cannot reach in time.

Chutes Impoppable (2026-12-06, loss case 20261206_094333_Chutes_impoppable,
the first game of chutes_impoppable): from round 71 the plan waited for
w1 0-4-2 -> 0-5-2 ($60,000), which the cash never reached before a blimp
round. Each time, the blimp check took the plan's turn and bought off plan
(a 0-5-0 bomb, a 5-0-0 sniper, three 3-0-0 aces: about $100,000); round 94
began with $35,810 in hand and its 25 BFBs and 6 ZOMGs leaked. The plan's
own Spectre (bl_blimps_ace -> 2-0-4) stood five steps on and was payable
from round 92 ("plan step ... ($60000) cannot be paid before it ($34362)").
The build's replay buys in order and never saw the off-plan buys, so it
rated a game the bot did not play.

Now (strategy.Executor.plan_blimp_step_ahead): with one life, when the
plan's next step cannot be paid before the next blimp round, the first of
the next steps that adds blimp damage to a standing tower and can be paid
by then goes first - in tick() before every blimp round, and in the blimp
check before any off-plan buy. tools/optimize_builds.replay_plan applies
the same rule (blimp_step_ahead), so a build is rated as it is played.

Run: python tests/test_plan_blimp_step_ahead_offline.py"""
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import optimize_builds as O                             # noqa: E402
from btd6bot import dps_model as D                      # noqa: E402
from btd6bot import mapgeom as G                        # noqa: E402
from btd6bot import strategy as S                       # noqa: E402
from btd6bot import threats as TH                       # noqa: E402
import test_reinforce_budget_offline as SETUP           # noqa: E402  (MapModel, LAYOUTS, SIM)

MAP, MODE, BUILD = "Chutes", "impoppable", "chutes_impoppable"
CASE = Path.home() / ".btd6bot_cache" / "losses" / "20261206_094333_Chutes_impoppable"
CASH_92 = 34_362              # game.log 09:41:52 "... cannot be paid before it ($34362)"
WAITING = ("w1", "0-5-2")     # "idle with $...: plan step 107 w1 -> 0-5-2"
SPECTRE = ("bl_blimps_ace", "2-0-4")


def _board():
    """The plan's towers on the case's round-86 board (the blimp check's own
    ans_* buys left out: the game this rule plays), at the spots placed."""
    events = [json.loads(line) for line in open(CASE / "journal.jsonl", encoding="utf-8")]
    pos = {e["tid"]: (e["x"], e["y"]) for e in events if e["ev"] == "place"}
    towers = next(e["towers"] for e in events if e["ev"] == "round" and e["rnd"] == 86)
    return [(tid, kind, cross, *pos[tid]) for tid, kind, cross, _ in towers
            if not tid.startswith("ans_") and tid in pos]


def _setup(rnd, cash, one_life=True):
    m = G.apply(SETUP.MapModel(MAP, SETUP.LAYOUTS["16:10"]["playfield"]), G.load(MAP))
    g = SETUP.SIM.CashGame(MODE, "obyn", m)
    g.cash, g.round = cash, rnd
    ex = S.Executor(g, m, S.load_all()[BUILD], MODE, SETUP.SIM.full_account())
    for tid, kind, cross, x, y in _board():
        g.towers[tid] = SETUP.SIM.Placed(tid, kind, x, y, tiers=[int(c) for c in cross.split("-")])
    ex.purchased = len(g.towers)
    ex.idx = next(i for i, st in enumerate(ex.plan) if (st.get("id"), st.get("to")) == WAITING)
    ex._init_threats()
    ex.cash_seen = cash
    ex.now_round = rnd
    if not one_life:
        ex.rules = dict(ex.rules, one_life=False)
    return ex


def _ready():
    return CASE.exists() and D.available() and TH.available()


def _spectre_index(ex):
    return next(i for i, st in enumerate(ex.plan) if (st.get("id"), st.get("to")) == SPECTRE)


def test_the_spectre_goes_before_the_phoenix_the_cash_cannot_reach():
    if not _ready():
        return
    ex = _setup(92, CASH_92)
    R = ex.next_blimp_round(92)
    assert R is not None
    assert ex._blimp_step_first(CASH_92, 92) == (_spectre_index(ex), R)


def test_tick_buys_the_plans_own_step():
    if not _ready():
        return
    ex = _setup(92, CASH_92)
    ex.tick(CASH_92, 92)
    bought = [b for b in ex.g.bought]
    assert bought and all("ans_" not in str(b) for b in bought), bought
    assert ex.g.towers["bl_blimps_ace"].tiers != [0, 0, 0], ex.g.towers["bl_blimps_ace"].tiers


def test_not_with_lives_to_spare():
    if not _ready():
        return
    ex = _setup(92, CASH_92, one_life=False)
    assert ex._blimp_step_first(CASH_92, 92) is None


def test_not_when_the_next_step_can_be_paid_in_time():
    if not _ready():
        return
    ex = _setup(92, 80_000)
    assert ex._blimp_step_first(80_000, 92) is None


def _t(tid, kind, tiers):
    return O.Tower(tid, kind, None, tiers, 0.0)


def test_replay_rule_picks_a_later_blimp_upgrade_of_a_standing_tower():
    steps = [{"do": "upgrade", "id": "w1", "to": "0-5-2"},
             {"do": "place", "id": "ps1", "kind": "sub", "at": [0.5, 0.5]},
             {"do": "upgrade", "id": "d1", "to": "0-0-2"},          # no blimp damage added
             {"do": "upgrade", "id": "sn1", "to": "4-0-0"}]         # Maim MOAB
    towers = {"w1": _t("w1", "wizard", (0, 4, 2)), "d1": _t("d1", "dart", (0, 0, 0)),
              "sn1": _t("sn1", "sniper", (0, 0, 0))}
    assert O.blimp_step_ahead(steps, 0, set(), towers, 20_000, "impoppable") == 3
    assert O.blimp_step_ahead(steps, 0, {3}, towers, 20_000, "impoppable") is None
    assert O.blimp_step_ahead(steps, 0, set(), towers, 100_000, "impoppable") is None   # w1 payable
    assert O.blimp_step_ahead(steps, 0, set(), towers, 500, "impoppable") is None       # nothing payable


def test_the_replay_and_the_executor_share_their_window():
    assert O.BLIMP_STEP_LEAD == S.Executor.BLIMP_STEP_LEAD
    assert O.BLIMP_STEP_SCAN == S.Executor.BLIMP_STEP_SCAN
    assert O.next_blimp_round("impoppable", 37, 100) == 40       # round 40's MOAB
    assert O.next_blimp_round("impoppable", 30, 100) is None


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
