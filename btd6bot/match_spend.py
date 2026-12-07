"""The match's side of the buy decision: which cash is held, what reinforce saves for, may reinforce spend."""
import time

from . import reinforce as R
from .match_support import PLAN_YIELD_DEPTH
from .match_support import PLAN_YIELD_LOOKBACK
from .match_support import REINFORCE_EVERY
from .match_support import REINFORCE_WAIT
from .match_support import log


class MatchSpendMixin:
    def _cash_held(self, dropped, crisis):
        """Is the cash the executor is saving (Executor.saving_for_threat: a
        threat's answer or the plan's blimp damage) off limits to
        reinforcing? Such cash is not spare - Spillway ABR (2026-11-04): a
        $430 ninja for round 49 left round 40's Maim MOAB unaffordable -
        unless lives are falling now, or the round being played is a crisis
        round (_in_crisis: rated under forecast.CRISIS_MARGIN at its start).

        In a crisis round the game is at stake before the held answer is
        needed. The executor holds for a round at least this one, and what
        it holds for this very round can no longer be bought before the
        bloons: Ancient Portal Impoppable (2026-11-05), round 94, "idle with
        $17562: saving for blimp damage before round 94" while round 94 was
        being played, rated 0.45, and lost. _hold_for_crisis had held Play
        for that round promising to spend the cash first, so reinforce is
        let at the cash. The trade this accepts: the executor does not say
        which round it holds for, so a hold for the next round's answer
        (held whole by Executor._hold_for when due within FAR_ROUNDS) is
        let go too, and a purchase for this round can eat it. It is bounded
        because reinforce judges a purchase in a crisis on the lowest of
        this round, the next one and the weakest ahead (reinforce.lift), so
        the next round's blimps weigh in the choice, and buys one purchase
        per look. Spillway's $430 ninja for round 49 was bought in a round
        that held, which this still forbids. surplus() keeps off either way:
        the executor checks saving_for_threat itself. Outside a crisis a
        hold for a round two or three away stays whole (Spillway ABR
        again).

        A firm hold (Executor.firm_hold: a game-ending blimp round ahead
        while the weak rating of this one is the damage model's alone)
        stays whole in a crisis round too: Bloonarius Prime Half Cash
        (2026-11-06) let reinforce spend round 40's MOAB money in four
        "crisis" rounds that all passed with no life lost."""
        saving = bool(getattr(self.ex, "saving_for_threat", False))
        if saving and getattr(self.ex, "firm_hold", False):
            return not dropped
        return saving and not dropped and not crisis

    def _reinforce_hold(self, rnd, dropped):
        """The cash the plan's own steps must leave alone this tick: the cost
        of the purchase reinforce is saving for (Executor.save_goal, set by
        reinforce.buy_best on 'save'), else 0.

        The hold lasts until reinforce's next look answers something else
        (each look rewrites save_goal), so the gap between two looks is
        covered too. It ends early when the look-ahead is no longer weak,
        when the saved-for round has come (saving for it is over), when lives
        are falling, or when the round being played is itself a crisis round
        (_in_crisis) - then the plan may spend as before.

        Nor does it hold the plan's step when that step answers a threat
        due before the saved-for round (Executor.plan_step_due_round): the
        saving is for a later round, and the step is the answer to the one
        that comes first. Chutes Impoppable (2026-12-04, loss case
        20261204_024513_Chutes_impoppable): reinforce saved for round 45
        while the plan's Sticky Bomb (n2 -> 2-0-4, $6,000), the blimp
        check's answer for round 40's MOAB, waited with up to $10,570 in
        hand, and round 40's MOAB took the one life."""
        goal = getattr(self.ex, "save_goal", None)
        if not goal or rnd is None or dropped or self._in_crisis(rnd):
            return 0
        cost, worst = goal
        if self._weak_round != rnd or rnd >= worst:
            return 0
        if self._plan_step_due_first(rnd, worst):
            return 0
        return cost

    def _plan_step_due_first(self, rnd, worst):
        """Does the plan's waiting step answer a threat due before round
        `worst`, the round reinforce is saving for? Asks the executor
        (Executor.plan_step_due_round); False for an executor without it
        (test fakes) and when asking fails. Said once per step and round."""
        due_round = getattr(self.ex, "plan_step_due_round", None)
        if not callable(due_round):
            return False
        try:
            due = due_round(rnd)
        except Exception:
            log.exception("asking the plan step's round failed - the reinforce hold stands")
            return False
        if due is None or due >= worst:
            return False
        note = ("due-first", getattr(self.ex, "idx", None), worst)
        said = self.__dict__.setdefault("_due_first_said", set())
        if note not in said:
            said.add(note)
            idx, plan = getattr(self.ex, "idx", None), getattr(self.ex, "plan", None) or []
            step = plan[idx] if idx is not None and idx < len(plan) else None
            log.warning("reinforce saves for round %d, but plan step %s %s answers a threat due by "
                        "round %d - the step is paid first", worst, idx, step, due)
        return True

    def _plan_lets_reinforce(self, cash, rnd):
        """May reinforce spend this tick as far as the plan is concerned? A
        plan_first build's plan owns the bank (Executor.plan_first) except
        when both of these hold:

          * the bloons of the last round watched got PLAN_YIELD_DEPTH or
            more along the route (bloonwatch: the defence is really short,
            not only in the damage model) - or, in a mode with lives, the
            model rates the near round at its floor (YIELD_FLOOR, decided
            in plan_first_yields: X Factor Half Cash lost round 78 to camo
            ceramics that killed in one go, the bloons never past 81%);
          * the waiting plan step cannot be paid before a near round the
            damage model rates a crisis (Executor.plan_first_yields).

        The depth is what tells the real danger apart from the model's
        pessimism. Over the CHIMPS games of 2026-11-07..09, the won Cracked,
        Hedge, KartsNDarts and Lotus Island games had 22-60 rounds whose
        look-ahead was rated under 0.5, and none of them with the bloons past
        90% while the weak round was at most four rounds off; Moon Landing's
        round-59 loss (2026-11-09) had five in a row (rounds 55-59, 93-96%),
        its round-40 loss two. Skates' win had four (rounds 37-38, 97-98).
        No bloon watch counts as shallow bloons (only the floor rating of a
        mode with lives can let the cash go). Any other build: yes."""
        plan_first = getattr(self.ex, "plan_first", None)
        if plan_first is None or not plan_first():
            return True
        depths = getattr(self, "depths", None)
        # Either of the last PLAN_YIELD_LOOKBACK rounds watched counts: one
        # quieter round between two deep ones is no sign the danger passed.
        # Bloonarius Prime Impoppable (2026-11-11 23:53, loss case
        # 20261111_235352): round 36's bloons got 95% along, round 37's 79%,
        # and round 38 (rated 0.42) began with $1,268 held for n1 4-0-2 and
        # took the life.
        deep = bool(depths) and any((d.get("deepest") or 0.0) >= PLAN_YIELD_DEPTH
                                    for d in depths[-PLAN_YIELD_LOOKBACK:])
        yields = getattr(self.ex, "plan_first_yields", None)
        return bool(yields is not None and yields(cash, rnd, deep=deep))

    def _reinforce(self, cash, rnd, deadline=None):
        """One model-chosen purchase (reinforce.py). True when one was bought;
        the weak state ends when nothing affordable helps any more.
        deadline: when the look must be done (reinforce.best)."""
        try:
            r = R.buy_best(self.ex, self.forecast, cash, rnd, self.ex.rules.get("end_round", 80),
                           lives=self._lives.confirmed, deadline=deadline)
        except Exception:
            log.exception("reinforcing failed - back to the usual spending")
            self._weak_round = None
            return False
        if r == "safe":
            self._weak_round = None   # the look-ahead holds: surplus as usual
        elif r in ("wait", "save"):
            # nothing the cash buys helps yet: look again once more cash came in
            self._t_reinforce = time.time() + REINFORCE_WAIT - REINFORCE_EVERY
        elif r == "busy":
            # the look ran out of its time budget before it could choose: the
            # next pass of the loop looks again and goes on where this one
            # stopped (the forecast remembers its ratings). Until then
            # surplus() keeps off the cash the look is still choosing for.
            self._t_reinforce = time.time() - REINFORCE_EVERY
            self._saving_until = time.time() + REINFORCE_WAIT
            self._look_busy = time.time()     # the crisis hold waits for the look (_hold_for_crisis)
            return False
        # 'save': surplus() must not spend the cash either, until the next look
        self._saving_until = self._t_reinforce + REINFORCE_EVERY if r == "save" else 0.0
        return r == "bought"
