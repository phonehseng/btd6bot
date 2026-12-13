"""Bloody Puddles Impoppable round 95: a bank saved for the plan's next step is not idle.

Loss cases 20261212_192948 and 20261212_210747 (round 95, one life): both
games waited on s1's Cripple MOAB (5-2-0, $38,400) from round 82 to the end.
In 210747 the bank reached $21-26k at rounds 90 and 93-94, about two rounds
of income short, and reinforce's blind fallback - "the model sees nothing
that helps ... spending anyway on the dearest upgrade" - spent it on a dart
5-0-2 ($20,950, round 90 "0.34 -> 0.34") and three druid tiers ($17,640,
rounds 93-94), as much as the Cripple MOAB itself.

Checked here (reinforce.best with the toy model of test_reinforce_offline):
  * with a plan step income pays within BLIND_SAVE_ROUNDS, a crisis bank the
    model sees no use for is not spent on the dearest upgrade;
  * a step further off than that still lets the bank go (an idle bank never
    helps: Infernal Double HP, 2026-11-03);
  * a plan_first build holds the bank for BLIND_SAVE_ROUNDS_PLAN_FIRST
    rounds (Midnight Mansion Impoppable round 75, case 20261212_230321);
  * with no plan step waiting, the blind spend is unchanged.

Run: python tests/test_bp_r95_blind_spend_offline.py (no game)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import reinforce as R  # noqa: E402
from test_reinforce_offline import ToyEx, ToyForecast  # noqa: E402

INCOME = 9_000          # a round's income at rounds 90-94 of case 210747 (Double Cash)
CASH = 21_386           # the bank at round 90 of that game
CRIPPLE = 38_400        # s1 -> 5-2-0


class Blind(ToyForecast):
    """The model of rounds 90-95: every board rated alike, every round lost."""

    def margin(self, towers, rnd):
        return 0.34

    def leaks(self, towers, rounds, scale, per_round=False):
        lost = {r: 100.0 for r in rounds}
        return lost if per_round else sum(lost.values())


class Saving(ToyEx):
    """The plan waits on the Cripple MOAB; income as in the live game."""

    def __init__(self, cost):
        super().__init__()
        self.cost = cost
        self.noted = set()
        self.plan, self.idx = [{"do": "upgrade", "id": "s1", "to": "5-2-0"}], 0

    def _first_step_cost(self, step):
        return self.cost

    def _next_path(self, p, target):
        return (1, self.cost)

    def income_until(self, due_round, rnd):
        return INCOME * max(0, due_round - rnd)


def test_the_bank_stays_for_a_step_payable_within_a_few_rounds():
    ex = Saving(CRIPPLE)
    assert R.plan_saving_soon(ex, R.waiting_plan_step(ex, CASH), CASH, 90)
    status, found = R.best(ex, Blind(), CASH, 90, 90, lives=1)
    assert status != "buy", (status, found)


def test_a_step_out_of_reach_does_not_hold_the_bank():
    far = CASH + INCOME * R.BLIND_SAVE_ROUNDS + 1
    ex = Saving(far)
    assert not R.plan_saving_soon(ex, R.waiting_plan_step(ex, CASH), CASH, 90)
    status, found = R.best(ex, Blind(), CASH, 90, 90, lives=100)
    assert status == "buy" and found[0].cost == 2000, (status, found)


class PlanFirstSaving(Saving):
    """Midnight Mansion Impoppable round 75 (case 20261212_230321): a
    plan_first build, $27,592 in hand, the starter's Cripple MOAB next, and
    a cautious income estimate of $3,500 a round."""

    def plan_first(self):
        return True

    def income_until(self, due_round, rnd):
        return 3_500 * max(0, due_round - rnd)


class PlainSaving(PlanFirstSaving):
    """The same bank and income in a build that is not plan_first."""

    def plan_first(self):
        return False


def test_a_plan_first_build_holds_its_bank_longer():
    cash = 27_592
    # three rounds of the estimate do not reach the Cripple MOAB, six do
    assert cash + 3_500 * R.BLIND_SAVE_ROUNDS < CRIPPLE <= cash + 3_500 * R.BLIND_SAVE_ROUNDS_PLAN_FIRST
    ex = PlanFirstSaving(CRIPPLE)
    assert R.plan_saving_soon(ex, R.waiting_plan_step(ex, cash), cash, 75)
    status, found = R.best(ex, Blind(), cash, 75, 75, lives=1)
    assert status != "buy", (status, found)
    plain = PlainSaving(CRIPPLE)
    assert not R.plan_saving_soon(plain, R.waiting_plan_step(plain, cash), cash, 75)


def test_without_a_waiting_step_the_blind_spend_is_unchanged():
    ex = ToyEx()
    status, found = R.best(ex, Blind(), CASH, 90, 90, lives=100)
    assert status == "buy" and found[0].cost == 2000, (status, found)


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
