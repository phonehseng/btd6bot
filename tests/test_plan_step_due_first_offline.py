"""A plan step that answers a threat due first is paid before reinforce's
saving for a later round, and a cheap purchase for the round the model
rates lost may go ahead of a dear plan step that income still brings in
time.

Chutes Impoppable (2026-12-04 02:35-02:45, chimps_ninja_sun, loss case
20261204_024513_Chutes_impoppable): from round 36 the plan waited on n2 ->
2-0-4 (Sticky Bomb, $6,000), the step the blimp check named the answer for
round 40's MOAB ("holding only $0 for plan step 10 (round 40, $6000)").
The idle line read "plan step 10 n2 -> 2-0-4 -> wait (None)" while the cash
grew $1,826 -> $3,492 -> $7,052 -> $10,570, and round 40's MOAB took the one
life. The loss review put it on reinforce's saving hold (Match._reinforce_
hold) for round 45. The log cannot show it - it never said what the step
was offered - so Executor._waiting_line now says so.

The board below is that game's at round 38, rebuilt from the case's
journal.jsonl place/upgrade events.

Run: python tests/test_plan_step_due_first_offline.py"""
import sys
from pathlib import Path
from types import SimpleNamespace as N

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from btd6bot import dps_model as D                      # noqa: E402
from btd6bot import mapgeom as G                        # noqa: E402
from btd6bot import reinforce as R                      # noqa: E402
from btd6bot import strategy as S                       # noqa: E402
from btd6bot import threats as TH                       # noqa: E402
from btd6bot.match import Match                         # noqa: E402
import test_reinforce_budget_offline as SETUP           # noqa: E402  (MapModel, LAYOUTS, SIM)
from test_reinforce_offline import ToyEx, ToyForecast  # noqa: E402

MAP, MODE, BUILD = "Chutes", "impoppable", "chimps_ninja_sun"
STEP = ("n2", "2-0-4")              # plan step 10, $6,000 on Impoppable
BOARD = [                           # the case's board at round 38
    ("n1", "ninja", "3-0-2", 0.6867, 0.6406), ("starter", "dart", "0-0-0", 0.1683, 0.6576),
    ("dart1", "dart", "3-0-2", 0.1683, 0.1806), ("hero", "hero", "0-0-0", 0.1897, 0.6065),
    ("dart2", "dart", "0-0-1", 0.4248, 0.7428), ("n2", "ninja", "2-0-3", 0.4515, 0.7769),
    ("ninja1", "ninja", "0-0-0", 0.6279, 0.4191), ("ninja2", "ninja", "0-0-0", 0.6279, 0.2657),
    ("ninja3", "ninja", "2-0-0", 0.4141, 0.5469), ("a1", "alchemist", "0-2-0", 0.6813, 0.4446),
    ("alchemist1", "alchemist", "0-0-0", 0.692, 0.5809), ("alchemist2", "alchemist", "0-0-0", 0.692, 0.5213),
    ("alchemist3", "alchemist", "0-0-0", 0.692, 0.3935), ("dart5", "dart", "0-2-4", 0.3286, 0.4872),
    ("alchemist4", "alchemist", "2-0-1", 0.692, 0.3339), ("ans_blimps_ace", "ace", "0-1-0", 0.1844, 0.5043),
]


def _ready():
    return D.available() and TH.available()


def _setup():
    """The executor of the case at round 38, waiting on plan step 10."""
    m = G.apply(SETUP.MapModel(MAP, SETUP.LAYOUTS["16:10"]["playfield"]), G.load(MAP))
    g = SETUP.SIM.CashGame(MODE, "obyn", m)
    ex = S.Executor(g, m, S.load_all()[BUILD], MODE, SETUP.SIM.full_account())
    for tid, kind, cross, x, y in BOARD:
        g.towers[tid] = SETUP.SIM.Placed(tid, kind, x, y, tiers=[int(c) for c in cross.split("-")])
    ex.purchased = len(g.towers)
    ex.idx = next(i for i, st in enumerate(ex.plan) if (st.get("id"), st.get("to")) == STEP)
    ex._init_threats()
    return ex


def _match(ex, goal, weak_round, crisis_round=None):
    """A Match with only the fields _reinforce_hold reads."""
    m = Match.__new__(Match)
    m.ex = ex
    ex.save_goal = goal
    m._weak_round, m._crisis_round = weak_round, crisis_round
    return m


# -- which round the waiting step answers -----------------------------------------
def test_the_step_answers_its_threats_and_the_blimp_check():
    """n2 -> 2-0-4 is the build's bfb answer (round 60); named by the blimp
    check as the blimp damage for round 40 it is due then."""
    if not _ready():
        return
    ex = _setup()
    assert ex.plan_step_due_round(38) == 60
    ex.plan_hold_due = (ex.idx, 40)
    assert ex.plan_step_due_round(38) == 40
    # the blimp check's word is for that step only
    ex.plan_hold_due = (ex.idx - 1, 40)
    assert ex.plan_step_due_round(38) == 60
    # a step that answers no threat has no round (Ancient Portal's sniper tiers)
    ex.idx = next(i for i, st in enumerate(ex.plan) if st.get("do") == "upgrade" and st.get("id") == "a1")
    ex.plan_hold_due = None
    assert ex.plan_step_due_round(38) is None


def test_the_blimp_check_names_the_step_on_the_case_board():
    """The case's own board: at round 37 (round 36's "holding only $0 for
    plan step 10 (round 40, $6000)") the blimp check holds for the plan's
    step, and the tick records which round it is for."""
    if not _ready():
        return
    ex = _setup()
    ex.tick(1826, 37)               # round 37's cash: the step is out of reach
    assert ex.plan_hold_due == (ex.idx, 40), ex.plan_hold_due
    assert ex.plan_step_due_round(37) == 40


# -- the reinforce hold gives way to it --------------------------------------------
def test_a_saving_for_a_later_round_does_not_hold_the_step_due_first():
    """Reinforce saves $6,000 for round 45; the plan's step is round 40's
    blimp damage: no hold, and the $7,052 of round 39 buys the Sticky Bomb.
    The old hold offered the step $1,052 of it."""
    if not _ready():
        return
    ex = _setup()
    ex.plan_hold_due = (ex.idx, 40)
    m = _match(ex, (6000, 45), weak_round=39)
    assert m._reinforce_hold(39, dropped=False) == 0
    # the old rule held all $6,000: the step waits, and the idle line says why
    ex.reinforce_hold = 6000
    ex.tick = S.Executor.tick.__get__(ex)
    offered = []
    real = ex.try_step

    def watch(st, cash, rnd):
        if (st.get("id"), st.get("to")) == STEP:
            offered.append(cash)
            return "wait"
        return real(st, cash, rnd)
    ex.try_step = watch
    ex._threat_tick = lambda cash, rnd: None
    ex.held_cash = 0.0
    assert ex.tick(7052, 39) is False
    assert offered[-1] == 1052, offered
    assert "offered $1052 of $7052 ($6000 reinforce saves)" in ex.waiting, ex.waiting
    # with the hold the match now computes, the step is bought
    ex = _setup()
    ex.plan_hold_due = (ex.idx, 40)
    ex.reinforce_hold = _match(ex, (6000, 45), weak_round=39)._reinforce_hold(39, False)
    ex._threat_tick = lambda cash, rnd: None
    ex.held_cash = 0.0
    ex.g.cash = 7052
    assert ex.tick(7052, 39) is True
    assert ex.g.towers["n2"].tiers == [2, 0, 4]


def test_the_hold_stands_for_a_step_due_later_or_answering_nothing():
    """A saving for an earlier round than the step's, or a step that answers
    no threat (Ancient Portal's sniper3 -> 4-0-2, test_reinforce_hold), keeps
    the hold."""
    if not _ready():
        return
    ex = _setup()
    ex.plan_hold_due = (ex.idx, 40)
    assert _match(ex, (6000, 40), weak_round=38)._reinforce_hold(38, False) == 6000
    assert _match(ex, (6000, 39), weak_round=38)._reinforce_hold(38, False) == 6000
    ex.plan_hold_due = None           # the bfb answer only: round 60, after 45
    assert _match(ex, (6000, 45), weak_round=38)._reinforce_hold(38, False) == 6000
    # a fake executor without the question: the hold as before
    assert _match(N(), (6000, 45), weak_round=38)._reinforce_hold(38, False) == 6000


def test_a_partial_hold_for_the_step_is_the_steps_own_money():
    """_hold_for's partial keep for "plan step N" (the blimp check's
    plan_hold, while the round being played is weak) is not taken off that
    same step's cash."""
    ex = S.Executor.__new__(S.Executor)
    ex.plan, ex.idx, ex.strat = [{"do": "upgrade", "id": "s1", "to": "3-0-2"}], 0, {"answers": {}}
    assert not ex._plan_step_is_held_answer()
    ex.plan_hold_due = (0, 40)
    assert ex._plan_step_is_ramp_answer()
    ex.plan_hold_due = (1, 40)
    assert not ex._plan_step_is_ramp_answer()


# -- a cheap purchase for the round in danger goes ahead of a dear step -----------
class Planned(ToyEx):
    """ToyEx whose plan waits on a dear step; `income` dollars a round."""
    income = 500.0

    def __init__(self, cost, plan_first=False):
        super().__init__()
        self.cost, self._plan_first = cost, plan_first
        self.plan, self.idx = [{"do": "upgrade", "id": "s1", "to": "0-1-0"}], 0
        self.rules = {}

    def _first_step_cost(self, step):
        return self.cost

    def _next_path(self, p, target):
        return (2, self.cost)

    def income_until(self, due_round, rnd):
        return self.income * max(0, due_round - rnd)

    def plan_first(self):
        return self._plan_first


class Calm(ToyForecast):
    """Round 40 rated 0.2 (lost at full strength), every other round safe."""

    def margin(self, towers, rnd):
        return super().margin(towers, rnd) + (0.0 if rnd == 40 else 1.5)


def test_a_cheap_lift_goes_ahead_when_the_step_still_comes_in_time():
    """$1,000 at round 33, round 40 rated 0.2: the $300 tier (+0.1) leaves
    $700 + seven rounds of $500 for the $2,000 step, which still comes before
    round 40 - the purchase goes ahead (before: "the cash stays for plan
    step")."""
    ex = Planned(2000)
    assert R.payable_by(ex, 2000, 1000 - 300, 40, 33) is True
    status, found = R.best(ex, Calm(), 1000, 33, 80)
    assert status == "buy" and found[0].cost == 300, (status, found)
    # without the rule the step kept the cash
    keep = R.pick_leaves_step_in_time
    R.pick_leaves_step_in_time = lambda *a, **k: False
    try:
        assert R.best(Planned(2000), Calm(), 1000, 33, 80) == ("wait", None)
    finally:
        R.pick_leaves_step_in_time = keep


def test_the_step_keeps_the_cash_the_pick_would_make_late():
    """test_a_plan_step_keeps_the_cash_only_when_reachable_and_better's
    case: $600 at round 37, three rounds of income - after the $300 the step
    could not come before round 40, so the cash stays. A plan_first build
    keeps it too, and so does an executor without an income figure."""
    assert R.best(Planned(2000), Calm(), 600, 37, 80) == ("wait", None)
    assert R.best(Planned(2000, plan_first=True), Calm(), 1000, 33, 80) == ("wait", None)
    no_income = Planned(2000)
    no_income.income_until = None
    assert not R.pick_leaves_step_in_time(no_income, {}, 2000, 1000, 33, 40, True, N(cost=300, what="x"), 0.1)
    # a round that holds at full strength (no crisis) or a pick that lifts
    # nothing: the old rules decide
    assert not R.pick_leaves_step_in_time(Planned(2000), {}, 2000, 1000, 33, 40, False, N(cost=300, what="x"), 0.1)
    assert not R.pick_leaves_step_in_time(Planned(2000), {}, 2000, 1000, 33, 40, True, N(cost=300, what="x"), 0.0)


def test_a_saving_income_delivers_in_time_does_not_keep_the_pick_back():
    """No plan step: reinforce would save for the $2,000 tier that holds
    round 40 (test_a_leaking_round_saves_for_the_purchase_that_holds_it).
    With $500 a round coming in, the $300 tier leaves it payable before
    round 40, so the $300 is bought; with too little income it is saved
    for as before."""
    class Earning(ToyEx):
        income = 500.0

        def income_until(self, due_round, rnd):
            return self.income * max(0, due_round - rnd)
    status, found = R.best(Earning(), Calm(), 1000, 33, 80)
    assert status == "buy" and found[0].cost == 300, (status, found)
    poor = Earning()
    poor.income = 100.0
    status, found = R.best(poor, Calm(), 1000, 33, 80)
    assert status == "save" and found[0].cost == 2000, (status, found)
    # an executor without an income figure saves, as before
    status, found = R.best(ToyEx(), Calm(), 1000, 33, 80)
    assert status == "save", (status, found)


# -- a step that has the cash and still waits (stuck) -------------------------------
def _stuck_tick(ex, cash, rnd):
    """One tick in which the plan's step answers "wait" whatever the cash
    (a click that does not take): the threat checks run as live."""
    real = ex.try_step

    def refuse(st, c, r):
        if (st.get("id"), st.get("to")) == STEP:
            return "wait"
        return real(st, c, r)
    ex.try_step = refuse
    try:
        return ex.tick(cash, rnd)
    finally:
        ex.try_step = real


def test_a_stuck_step_is_noticed_and_a_dear_one_is_not():
    """With $7,052 the $6,000 step that answers "wait" is stuck once
    STUCK_S has passed; with $3,492 it waits for cash, which is no stall."""
    if not _ready():
        return
    ex = _setup()
    _stuck_tick(ex, 7052, 38)
    assert ex.plan_step_stuck() == 0.0             # not long enough yet
    key, _ = ex.stuck_since
    ex.stuck_since = (key, ex.stuck_since[1] - ex.STUCK_S - 1)
    _stuck_tick(ex, 7052, 38)
    assert ex.plan_step_stuck() >= ex.STUCK_S
    _stuck_tick(ex, 3492, 38)                       # short of the cost: waiting for cash
    assert ex.plan_step_stuck() == 0.0 and ex.stuck_since is None


def test_a_stuck_step_does_not_keep_the_blimp_checks_hold():
    """Round 37 on the case board: the blimp check holds for plan step 10
    (saving_for_threat, which keeps reinforce and surplus off the cash).
    Stuck with the cash there, the step no longer holds it."""
    if not _ready():
        return
    ex = _setup()
    _stuck_tick(ex, 1826, 37)
    assert ex.plan_hold_due == (ex.idx, 40) and ex.saving_for_threat     # the live hold
    ex.stuck_since = ((ex.idx, "upgrade", "n2", "2-0-4"), 0.0)            # long stuck
    _stuck_tick(ex, 7052, 37)
    assert ex.plan_hold_due == (ex.idx, 40) and not ex.saving_for_threat


def test_a_plan_first_build_yields_for_a_stuck_step():
    """plan_first_yields lets reinforce in for a step it cannot pay; a stuck
    step it can pay counts the same - under the same weak-round rules."""
    ex = S.Executor.__new__(S.Executor)
    ex.strat = {"plan_first": True}
    ex.plan, ex.idx, ex.rules, ex.noted = [{"do": "place", "id": "p1", "kind": "spike"}], 0, {"one_life": True}, set()
    ex._only_free_steps_left = lambda: False
    ex._first_step_cost = lambda st: 1080
    ex.near_worst = lambda rnd, horizon: (0.3, rnd + 1)
    ex.income_until = lambda due, rnd: 0.0
    assert not ex.plan_first_yields(2000, 15)            # affordable, not stuck: the plan's
    ex.stuck_since = ((0, "place", "p1", None), 0.0)
    assert ex.plan_first_yields(2000, 15)                # stuck: reinforce may spend
    assert not ex.plan_first_yields(2000, 15, deep=False)    # shallow bloons: the plan keeps it
    ex.near_worst = lambda rnd, horizon: (0.94, rnd)         # Rake round 15's rating: no crisis
    assert not ex.plan_first_yields(2000, 15)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
