"""A one-life plan step that has waited LONG_WAIT_ROUNDS rounds for cash is
out of reach when it cannot be paid before the first look-ahead round rated
under 1, not only the weakest one - and a plan_first build then buys the
plan's later steps itself (Executor._long_wait_buys_behind).

Built from the journal of Party Parade Impoppable, 2026-12-12 23:41 (case
20261212_234138, lost round 93): plan step 150, wiz1 -> 0-5-2 (Wizard Lord
Phoenix), waited from round 75. At the start of round 82 the bank was
$23,382 and income about $9,634 a round (round 83 started with $33,016).
The model's ratings (the journal's mvg lines) were round 82 1.37, 83 0.75,
84 1.04, 85 1.13, 86 1.61, 87 0.54, 88 0.88, 90 0.79, 91 0.91, 92 0.72. The
step was payable before the weakest round, 87, so it kept the bank; rounds
83 and 87 were each rated under 1 on the way, and the bank sat at $23-43k
through rounds 82-84 (spent at last by the blimp ramp at round 84).

The 2026-12-13 spending audit (rounds 60 on, every one-life journal) found
342 such rounds in 70 games, among them Workshop (sp3 5-0-2, died with
$127,154 in hand), Midnight Mansion and Bloody Puddles (Cripple MOABs).

Checked:
  * the first lost round (Executor.first_lost_round) is 83, the weakest 87;
  * a step that waited under LONG_WAIT_ROUNDS keeps the old test (payable
    before round 87: not out of reach);
  * after LONG_WAIT_ROUNDS rounds of waiting it is out of reach before 83;
  * a plan_first build's tick then buys the later plan step, and keeps the
    stalled step as its current one;
  * with lives to spare, or with income paying the step before round 83,
    nothing changes.
Run: python tests/test_long_wait_lost_round_offline.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import strategy as S          # noqa: E402
from btd6bot import towers as T            # noqa: E402
from btd6bot.game import Placed            # noqa: E402
import simulate_threats as SIM             # noqa: E402

FIRST_WAIT = 75     # the round wiz1 0-5-2 became the waiting step
ROUND = 82          # the round judged
CASH = 23_382       # the bank at its start
INCOME = 9_634      # a round's income then
# the journal's mvg ratings, rounds 82-91 (89 was not logged: rated as 88)
MARGINS = {82: 1.37, 83: 0.75, 84: 1.04, 85: 1.13, 86: 1.61, 87: 0.54, 88: 0.88, 89: 0.88,
           90: 0.79, 91: 0.91}

PLAN = [{"do": "upgrade", "id": "wiz1", "to": "0-5-2"},       # the Wizard Lord Phoenix, $60k+ here
        {"do": "upgrade", "id": "pe1", "to": "2-1-0"}]         # the cheap step behind it
STANDING = [("wiz1", "wizard", (0, 4, 2)), ("pe1", "engineer", (0, 0, 0))]


class Journal:
    """A forecast that answers with the journal's ratings."""

    def margins(self, towers, rounds, iterations=9):
        return {r: MARGINS[r] for r in rounds if r in MARGINS}

    def worst(self, towers, rounds, iterations=9):
        m = self.margins(towers, rounds)
        r = min(m, key=m.get)
        return m[r], r

    def margin(self, towers, rnd):
        return MARGINS.get(rnd)


def executor(mode="impoppable", income=INCOME, plan_first=True, waited_from=FIRST_WAIT):
    g = SIM.CashGame(S.PRICE_FAMILY[mode])
    g.cash = CASH
    for tid, kind, tiers in STANDING:
        g.towers[tid] = Placed(tid, kind, 0.3 + 0.05 * len(g.towers), 0.3, list(tiers))
    strat = {"id": "t", "modes": [mode], "plan": PLAN, "answers": {}, "plan_first": plan_first}
    ex = S.Executor(g, SIM.OpenModel(), strat, mode, SIM.full_account())
    ex._threat_tick = lambda cash, rnd: None
    ex.plan = [dict(s) for s in PLAN]
    ex.forecast = Journal()
    ex._forecast = lambda: ex.forecast
    ex.income_until = lambda due, rnd: income * max(0, due - rnd)
    ex.rules["end_round"] = 100
    if waited_from is not None:
        ex.note_cash_wait(ex.plan[0], CASH, waited_from)
    return g, ex


def test_the_step_is_out_of_the_banks_reach_for_now():
    g, ex = executor()
    assert ex._first_step_cost(ex.plan[0]) > CASH + INCOME


def test_first_lost_round_comes_before_the_weakest():
    g, ex = executor()
    assert ex.lookahead_worst(ROUND) == (0.54, 87)
    assert ex.first_lost_round(ROUND) == (0.75, 83)


def test_a_fresh_wait_keeps_the_old_test():
    g, ex = executor(waited_from=ROUND - 1)
    assert ex.plan_step_waited_rounds(ROUND) == 1
    assert ex.plan_step_out_of_reach(CASH, ROUND) is None


def test_a_long_wait_is_out_of_reach_before_the_first_lost_round():
    g, ex = executor()
    assert ex.plan_step_waited_rounds(ROUND) == ROUND - FIRST_WAIT
    step, cost, due = ex.plan_step_out_of_reach(CASH, ROUND)
    assert step["id"] == "wiz1" and due == 83 and cost > CASH + INCOME


def test_plan_first_tick_buys_the_step_behind():
    g, ex = executor()
    assert ex.tick(g.cash, ROUND)
    assert g.towers["pe1"].tiers != [0, 0, 0]
    assert ex.idx == 0 and g.towers["wiz1"].tiers == [0, 4, 2]


def test_unchanged_with_lives_or_in_time():
    g, ex = executor(mode="hard")
    assert ex._lost_round_before_step(60_000, CASH, ROUND) is None
    g, ex = executor(income=40_000)
    assert ex.plan_step_out_of_reach(CASH, ROUND) is None
    ex.tick(g.cash, ROUND)
    assert g.towers["pe1"].tiers == [0, 0, 0]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
