"""The plan's claim on the bank: `plan_first` builds, when they yield, what a waiting step keeps
out of surplus's hands."""
from . import reinforce as RF
from .strategy_tables import log


class PlanFirstMixin:
    def plan_claim(self, cash, rnd):
        """What the plan step waiting for cash (reinforce.waiting_plan_step:
        the current step costs more than `cash`) keeps out of surplus()'s
        hands: (dollars kept, step index, step, its cost, crisis) or None when
        no step waits or the step holds nothing.

        Reinforce.best has left the cash to such a step since Castle Revenge
        and Haunted (094f8de), but surplus() never looked at it. Ancient
        Portal Impoppable (2026-11-05, lost at round 94 with $17,562 in hand)
        reached plan step 25, Perma-Spike (sp1 2-0-5, $36,000), at round 63
        and never bought it: every few seconds reinforce said "the cash stays
        for plan step sp1 2-0-5" and surplus spent the same cash on ninja and
        sniper tiers the model never rated - $64,844 of them over 31 rounds.
        With the step as the bank's floor it was affordable at round 75.

        The step keeps:
          * its whole cost when it has no `round` of its own - the plan wants
            it as soon as the cash is there;
          * cost less the income until its `round` (reinforce.release) when it
            has one - the rest is spare until then;
          * in a crisis of the round being played (weak_now) only what income
            cannot rebuild by the step's round or the next one, as
            reinforce.best keeps - and the rest goes only to a purchase that
            lifts the round being played (_lifts_now);
          * nothing when it cannot be paid, from the cash and the income until
            then (reinforce.payable_by), before the round it must stand for:
            the next round in a crisis of the round being played (what the
            crisis rule pays it by), else the weakest look-ahead round under
            WEAK_MARGIN. Quad ABR kept $10-20k for a Glaive Lord no income
            could pay before the round-63 rush (7919935); and in round 94 of
            Ancient Portal itself, rated 0.45 with $17,562 against the $36,000
            step, the crisis rule alone keeps $35,000 - the whole bank - for a
            step no income can pay before round 95. The round being played is
            never the round to pay it by: no income arrives before its bloons,
            and a step short of cash now is for the rounds after it;
          * nothing where no income comes (Deflation): saving cannot make the
            step affordable later, as _threat_tick says of its answers.

        In a one-life mode (Impoppable, CHIMPS) the step always has its
        claim: it is the author's answer to the rounds that end the game, and
        a leak is the game. With lives to spare the plan is a guide - surplus's
        tiers between its steps are what keeps the Easy and XP builds of the
        threat simulation (tools/simulate_threats.py) on budget - so there the
        step claims the bank only while Match is reinforcing (`lookahead_weak`,
        set by the match loop before surplus runs: the damage model rates a
        look-ahead round under WEAK_MARGIN), the same state in which reinforce
        leaves the cash to it (094f8de, Haunted Half Cash); the simulation,
        which has no match loop, never sets it and is unchanged. Reinforce
        leaving the cash is not enough on its own: Workshop Medium (2026-11-05)
        said "the cash stays for plan step b1 4-0-2 ($2,000)" from round 16
        to 39, surplus spent that cash on nine extra 3-0-2 boomerangs ($1,681
        each) the model rated at nothing, and round 40's MOAB took all 150
        lives with the MOAB Press never bought."""
        if self.rules.get("income") is False:
            return None
        if not self.rules.get("one_life") and not getattr(self, "lookahead_weak", False):
            return None
        wait = RF.waiting_plan_step(self, cash)
        if wait is None:
            return None
        rnd = rnd or 0
        worst = self.lookahead_worst(rnd)
        step, cost = wait
        idx = getattr(self, "idx", None)
        due = step.get("round")
        crisis = self.weak_now(rnd)
        # the round the step must be paid before to keep anything: the next
        # one in a crisis (the crisis rule pays it by then), else the weakest
        # look-ahead round under WEAK_MARGIN - and never the round being
        # played, which no income reaches
        pay_by = None
        if crisis:
            pay_by = rnd + 1
        elif worst is not None and worst[0] < RF.WEAK_MARGIN:
            pay_by = max(worst[1], rnd + 1)
        if pay_by is not None and RF.payable_by(self, cost, cash, pay_by, rnd) is False:
            note = ("surplus-unpayable", idx, pay_by)
            if note not in self._notes():
                self.noted.add(note)
                log.info("surplus: plan step %s %s ($%d) cannot be paid before round %d (%s) from $%d "
                         "and the income until then - it keeps nothing", idx, step, cost, pay_by,
                         f"round {rnd} is weak" if crisis else f"rated {worst[0]:.2f}", cash)
            return None
        if crisis:
            keep = RF.release(self, cost, due or rnd + 1, rnd)
        elif due:
            keep = RF.release(self, cost, due, rnd)
        else:
            keep = cost
        note = ("surplus-claim", idx, bool(crisis))
        if note not in self._notes():
            self.noted.add(note)
            by = due or (rnd + 1 if crisis else None)
            log.info("surplus: $%d kept for plan step %s %s: $%d, %s%s", keep, idx, step, cost,
                     f"income pays ${cost - keep:.0f} by round {by}" if by else "no round: all of it until it is bought",
                     f"; round {rnd} is weak: the rest goes to what lifts it" if crisis else "")
        return keep, idx, step, cost, crisis

    def _lifts_now(self, step, cost, rnd):
        """Does the purchase `step` (one tier, or a placement) lift the round
        being played, judged as reinforce.lift judges a crisis purchase: the
        lowest of the round being played, the next and the weakest look-ahead
        round moves by MIN_LIFT or more? False when it does not or cannot be
        rated (no forecast, no spot): a purchase nobody can rate does not
        spend the cash a plan step is waiting for."""
        fc = self._forecast()
        if fc is None or rnd is None:
            return False
        option = RF.plan_option(self, step, cost)
        if option is None:
            return False
        worst = self.lookahead_worst(rnd)
        before, after = RF.lift(fc, RF.board(self), option.towers, rnd, worst[1] if worst else rnd, True)
        return (after or 0.0) - (before or 0.0) >= RF.MIN_LIFT

    def plan_first(self):
        """True while a `plan_first: true` build still has plan steps left:
        then the plan owns the bank, and nothing off the plan - reinforce,
        the blimp check's own buys, surplus() - spends it. Threat answers
        (the build's `answers`) still may.

        The damage model picks those off-plan buys, and in CHIMPS it has been
        wrong about which round is weak. Cracked CHIMPS (2026-11-07), built
        from a community guide, lost round 95 that way: at round 69 reinforce
        spent $16k on an Elite Defender the plan never asked for, which put
        the Carrier Flagship off from round 72 to 82, and then about $30k
        went to ten tier-1/2 snipers and three aces while the plan's Glaive
        Lord was never bought. A hand-written build from a proven strategy
        says so with this flag; once its plan is done the usual spending
        comes back.

        There is no crisis exception. One was tried (Match let reinforce
        spend in a crisis of the round being played, after Skates CHIMPS
        lost round 75 twice) and taken out the same morning: on Alpine Run
        CHIMPS (2026-11-07 08:38) the damage model called round after round
        a crisis, reinforce spent the plan's cash on snipers each time, and
        the Glaive Lord ($35,100) was never bought. Skates' real cause was
        a far threat's hold taking the whole bank (_far_keep says why, and
        now lets it go).

        The one narrow exception is plan_first_yields: a waiting step that
        cannot be paid before a near round rated under YIELD_MARGIN lets
        reinforce spend for that round (Moon Landing CHIMPS, 2026-11-09)."""
        strat = getattr(self, "strat", None)
        if not (isinstance(strat, dict) and strat.get("plan_first")):
            return False
        # steps that cost nothing (a waiting `do: ability`) hold no cash
        return (getattr(self, "idx", 0) < len(getattr(self, "plan", None) or [])
                and not self._only_free_steps_left())

    # plan_first_yields: how weak and how near a round must be for a plan_first
    # build's unreachable plan step to give way to reinforcing
    YIELD_MARGIN = RF.CRISIS_MARGIN   # rated under this: a crisis round (forecast.py)
    YIELD_ROUNDS = 4                  # at most this many rounds after the one being played
    # under continuous sends (Apopalypse) a round passes every 3-4 s, so four
    # rounds are ~15 s: look as far as the match's own look-ahead window
    # (10 rounds, "rounds 30-39: the damage model rates round 39 ...")
    CONTINUOUS_YIELD_ROUNDS = 10
    # In a mode with lives (not CHIMPS) whose bloons got deep, a round the model
    # rates under this - weak, not yet a crisis - also lets the step yield.
    # #Ouch Half Cash (2026-12-13, cases 20261213_201952 and _211017): rounds
    # 61-66 were rated 0.88-1.5 with bloons at 86-91% of the route, plan step
    # b7 0-5-2 ($31,320) was out of reach, $7.5-8k sat idle and round 67's
    # four MOABs and 13 camo ceramics took all 100 lives.
    YIELD_DEEP_MARGIN = 1.0
    YIELD_FLOOR = 0.12                # rated at most this in a mode with lives: no bloon depth needed

    def plan_first_yields(self, cash, rnd, deep=True):
        """Does a plan_first build's plan let reinforce spend this tick? True
        only when all of these hold:

          * plan_first() is on and its current step waits for cash
            (reinforce.waiting_plan_step: it costs more than `cash`) - or
            is stuck: it has had the cash for STUCK_S and still waits
            (plan_step_stuck; then the payable_by test below is moot);
          * the damage model's weakest look-ahead round (lookahead_worst) is
            rated under YIELD_MARGIN and comes at most YIELD_ROUNDS after the
            round being played;
          * the step cannot be paid before that round (the next one, when it
            is the round being played) from `cash` and the income until then
            (reinforce.payable_by False);
          * `deep` (Match: the last round's bloons got far along the route),
            or the mode has lives (not one_life) and the weak round is rated
            YIELD_FLOOR or less (see the last paragraph), or some of the
            cash of plan steps given up for want of a spot is left
            (given_up_credit, Sanctuary Half Cash 2026-11-09).

        Then waiting cannot bring the step in time for the round the game is
        at stake in, and the cash it waits for is better spent on what lifts
        that round - reinforce.best picks it, and lets go of the step by the
        same payable_by test (plan_keeps_claim). Moon Landing CHIMPS
        (2026-11-09) lost round 59 that way: from round 50 the model rated
        it 0.10, the next step was the Archmage (w1 5-0-2, $46,925), and
        "idle with $9388: plan step 20 w1 5-0-2 -> wait" was the last line
        before the defeat. Spring Spring CHIMPS lost round 99 with $16k
        idle for an unaffordable Cripple MOAB (2026-11-08).

        Narrow on purpose (Executor.plan_first: the crisis exception that
        let reinforce spend in any crisis of the round being played was
        taken out after Alpine Run CHIMPS, 2026-11-07, spent its Glaive
        Lord's cash on snipers for rounds rated 0.59-0.99 that all passed).
        A step income can still deliver before the weak round keeps all of
        its cash; a weak round rated over YIELD_MARGIN, or further off than
        YIELD_ROUNDS, does not count; unknown income (payable_by None) or no
        rating means the plan keeps the cash.

        The bloon depth cannot see a round that kills in one go. X Factor
        Half Cash (2026-11-09, hard_ninja_alch_sun) lost all 78 lives to
        round 78's 72 camo ceramics at once (each leaked ceramic costs 104
        lives): no life was lost from round 36 to 77, the bloons never got
        past 81% of the route, yet the model rated round 78 at 0.06 from
        round 69 on, and the bot idled with $11-17k for plan step h1 4-2-0
        ($21,600) that income could not bring before round 79. A Radar
        Scanner village ($3,725) beside the Dartship lifts round 78 to 0.62
        in the model and was affordable from round 74 (radar_option offers
        it). So in a mode with lives a weak round rated at the model's floor
        lets the step yield without the depth. Not in CHIMPS: there the won
        games rated rounds at 0.06-0.10 often (Cracked rounds 52-58 with
        $15-26k waiting for its Glaive Lord, End Of The Road, Spice Islands,
        Adora's Temple) and their plan cash stays behind the depth. In the
        Half Cash wins of 2026-11-08/09 (Adora's Temple, Spillway) the floor
        rule fires only in rounds 23-37 with under $650 in hand; Spillway's
        win held round 78 rated 0.14 with the same build, so the floor stays
        under that. It was 0.10 until Dark Castle Half Cash (2026-11-09 13:21,
        same build) lost round 78 rated 0.11: after the Dartship came at round
        75 the plan waited for h1 4-2-0 ($21,600) with $4.8-9.6k in hand, out
        of reach before round 78, and 0.11 missed the old floor by 0.01. The
        floor is now 0.12, still clear of Spillway's 0.14.

        Under continuous sends (rules `continuous`, Apopalypse) both clocks
        are counted in rounds that last 3-4 s. The weak round may be up to
        CONTINUOUS_YIELD_ROUNDS away, and the step must be payable within
        reinforce.CONTINUOUS_SAVE_ROUNDS rounds - the same test reinforce
        puts on its own savings there. Sanctuary Apopalypse (2026-11-10
        03:00, apopalypse_apache_spikes) held $11.8-15.9k for h3 4-2-0
        through rounds 30-33 while the model rated round 39 at 0.37-0.38
        (8-9 rounds off) and bloons reached 91-93 % of the route; round 33
        then cost 109 lives. With four rounds of horizon the rule never
        looked that far."""
        if cash is None or rnd is None or not self.plan_first():
            return False
        rules = getattr(self, "rules", None) or {}
        if rules.get("income") is False:
            return False          # no income: saving is all the step has
        wait = RF.waiting_plan_step(self, cash)
        stuck = self.plan_step_stuck() if wait is None else 0.0
        if wait is None and not stuck:
            return False
        continuous = bool(rules.get("continuous"))
        horizon = self.CONTINUOUS_YIELD_ROUNDS if continuous else self.YIELD_ROUNDS
        # the weakest round within reach of the rule, not of the whole look-ahead
        worst = self.near_worst(rnd, horizon)
        if worst is None or worst[0] is None or worst[1] is None:
            return False
        margin, weak = worst
        limit = self.YIELD_MARGIN
        if deep and not rules.get("one_life") and getattr(self, "mode", None) != "chimps":
            limit = self.YIELD_DEEP_MARGIN     # lives to lose and bloons already deep
        if margin >= limit or weak - rnd > horizon:
            return False
        credit = 0
        # One life: a round rated at the floor counts without the depth only
        # when it is the next one - it may kill in one go, as Midnight Mansion
        # Impoppable's round 63 did (2026-11-12 00:36, loss case
        # 20261112_003659: rated 0.06 from round 60, the bloons of rounds 60-61
        # at 73-79%, $8-18k held for sn1 5-2-0 at $38,400, nothing bought).
        # Floor ratings are often survived (235 of 251 such rounds in the
        # one-life journals, mostly on Erosion and Midnight Mansion, whose
        # ratings were too low), so further-off ones still wait for the depth.
        floor_next = bool(rules.get("one_life")) and margin <= self.YIELD_FLOOR and weak - rnd <= 1
        if not deep and not floor_next and (rules.get("one_life") or margin > self.YIELD_FLOOR):
            # shallow bloons: only a floor rating in a mode with lives counts -
            # or cash the plan meant to spend on steps it had to give up
            credit = self.given_up_credit()
            if credit <= 0:
                return False
        if stuck:
            # the step has the cash and still does not go through: waiting
            # longer brings it no nearer (plan_step_stuck)
            note = ("plan-first-stuck", getattr(self, "idx", None), weak)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("plan_first: plan step %s has waited %.0f s with the cash for it, and the damage "
                            "model rates round %d at %.2f - reinforce may spend for that round",
                            self.plan[self.idx], stuck, weak, margin)
            return True
        step, cost = wait
        pay_by = max(weak, rnd + 1)   # the round being played: no income reaches it
        if continuous:
            # back-to-back rounds: a saving longer than a few rounds is not one
            pay_by = min(pay_by, rnd + RF.CONTINUOUS_SAVE_ROUNDS)
        if RF.payable_by(self, cost, cash, pay_by, rnd) is not False:
            return False
        note = ("plan-first-yields", getattr(self, "idx", None), weak)
        if note not in self._notes():
            self.noted.add(note)
            log.warning("plan_first: plan step %s ($%.0f) cannot be paid before round %d from $%d and the "
                        "income until then, and the damage model rates round %d at %.2f - reinforce may "
                        "spend for that round%s", step, cost, pay_by, cash, weak, margin,
                        f" (up to ${credit:.0f} of given-up plan steps)" if credit else "")
        return True
