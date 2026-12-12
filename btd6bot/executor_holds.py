"""Cash holds: keeping cash for a far threat or the blimp damage (`_hold_for`), letting go of a
hold that comes too late, and what the plan's waiting step is stuck on."""
import time

from . import reinforce as RF
from . import threats as TH
from .strategy_tables import THREATS
from .strategy_tables import log
from .strategy_tables import parse_cross


class HoldsMixin:
    # A threat or blimp round further away than this holds only the cash income
    # cannot rebuild before it while the round being played is weak (_hold_for).
    FAR_ROUNDS = 2

    def _defer_far_answer(self, threat, rnd):
        """Should the answer to a strength threat more than FAR_ROUNDS away
        wait, because a nearer round is in danger? True when the round being
        played is weak (weak_now, or lives fell this round) or the damage
        model's weakest round ahead comes before the threat and is rated
        under reinforce.WEAK_MARGIN. The answer is then not bought this tick;
        only the part of its cost that income cannot rebuild before the
        threat's round is kept back (self.held_cash), and the rest goes to the
        nearer round through the plan, the blimp check and reinforcing. Once
        the threat is FAR_ROUNDS away or nearer, it is answered as before.

        Lotus Island CHIMPS (2026-11-05): from round 86 the model rated round
        95 at 0.38, and at round 93 reinforcing found that the Aircraft Carrier
        path of a buccaneer ($13,555) would lift it to 0.99. It bought the
        first tier; then, at round 94, the round-100 BAD answer (s1 -> 5-2-0,
        $34,560) took the whole bank, round 95 started with $492, and its
        bloons leaked through with the game's one life. The hold rule
        (_hold_for) had already said only $6,368 needed keeping for the BAD -
        it limited what was held, not what was bought."""
        if not self._strength_threat(threat):
            return False          # a property gap: nothing on the map pops it yet
        due = self._threat_round(threat, rnd)
        if rnd is None or due - rnd <= self.FAR_ROUNDS:
            return False
        if self._firm_blimp_hold(due, rnd):
            return False          # a game-ending blimp round: answered and held as usual
        reason = None
        weak_now = self.lives_fell_lately(rnd, 1) or self.weak_now(rnd)
        if weak_now:
            reason = f"round {rnd} is weak"
        else:
            worst = self.lookahead_worst(rnd)
            if worst is not None and worst[1] is not None and worst[1] < due \
                    and worst[0] < RF.WEAK_MARGIN:
                reason = f"round {worst[1]} is rated {worst[0]:.2f}"
        if reason is None:
            return False
        steps = (self.strat.get("answers") or {}).get(threat)
        if steps is None:
            steps = self._generic_answer(threat)
        steps = [st for st in steps or () if self._step_allowed(st)]
        cost = self._steps_cost(steps, f"the {threat} answer") if steps else None
        if cost is None:
            # an answer of unknown cost: how much to keep back cannot be
            # said, so it goes the usual way (answer_threat, then _hold_for)
            return False
        keep = self._far_keep(cost, due, rnd, weak_now, f"the {threat} answer")
        if keep and weak_now and self._likely_lost_first(due, rnd):
            # the rule _hold_for applies to every other hold: an answer for a
            # later round buys nothing if this one takes the only life.
            # Erosion Impoppable (2026-12-12 08:56): round 35, rated 0.42,
            # logged "holding only $0" for round 40's moab answer while the
            # bank was $764 (unpayable, _far_keep); the melting ice sold
            # towers, the bank rose to $6,684, the answer became payable and
            # $5,703 was held without a word - round 35 ended with $6,204.
            note = ("defer-far-lost-first", threat, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is rated likely lost with one life: nothing is held for the "
                            "%s answer (round %d) - the cash goes to this round", rnd, threat, due)
            keep = 0.0
        self.held_cash = getattr(self, "held_cash", 0.0) + keep
        # keyed on whether anything is held: the keep is worked out every
        # tick and grows with the bank (_far_keep), so a hold that starts at
        # $0 and later claims cash is logged again
        note = ("defer-far", threat, rnd, keep > 0)
        if note not in self._notes():
            self.noted.add(note)
            log.warning("threat %s (round %d) waits: %s first - holding only $%d of its $%.0f, "
                        "the rest goes to the nearer round", threat, due, reason, keep, cost)
        return True

    def plan_step_due_round(self, rnd):
        """The round the plan's current step is needed by as a threat's
        answer, or None when it answers no threat. The earliest of:

          * the blimp round the blimp check last named the step its answer
            for (plan_hold_due, set by _threat_tick when the ramp answered
            "plan_hold": the plan's next step is the blimp damage);
          * the first round of every threat in the threat table (THREATS)
            whose answer (the strategy's `answers`) is this very step
            (_threat_round); a threat outside the table has no round.

        Match._reinforce_hold asks it: a step that answers a threat due
        before the round reinforce is saving for is paid first. Chutes
        Impoppable (2026-12-04 02:45, loss case 20261204_024513): from round
        37 the plan waited on n2 -> 2-0-4 ($6,000, Sticky Bomb), the blimp
        check's answer for round 40's MOAB, while reinforce was said to be
        saving for round 45; the cash grew from $1,826 to $10,570 and round
        40's MOAB took the one life."""
        plan, idx = getattr(self, "plan", None) or [], getattr(self, "idx", None)
        if idx is None or idx >= len(plan):
            return None
        due = []
        held = getattr(self, "plan_hold_due", None)
        if held and held[0] == idx and held[1] is not None:
            due.append(held[1])
        step = plan[idx]
        key = (step.get("do"), step.get("id"), step.get("to"))
        tabled = {t for _, t in THREATS}
        for threat, steps in ((getattr(self, "strat", None) or {}).get("answers") or {}).items():
            if threat in tabled and any((st.get("do"), st.get("id"), st.get("to")) == key for st in steps or ()):
                due.append(self._threat_round(threat, rnd))
        return min(due) if due else None

    # A plan step offered at least its cost that still answers "wait" for
    # this long is stuck: plan_step_stuck
    STUCK_S = 15.0

    def _note_stuck(self, st, r, cash):
        """Book-keeping for plan_step_stuck after the plan's step answered
        `r` with `cash` offered: the time the step first waited although the
        cash covered it, kept while it goes on doing so and cleared as soon
        as it waits for cash (or goes through)."""
        try:
            cost = self._first_step_cost(st)
        except Exception:        # a step that cannot be priced: not counted as stuck
            cost = None
        key = (self.idx, st.get("do"), st.get("id"), st.get("to"))
        held = getattr(self, "stuck_since", None)
        if r == "wait" and cost is not None and cost != float("inf") and cash >= cost:
            if not held or held[0] != key:
                self.stuck_since = (key, time.monotonic())
        else:
            self.stuck_since = None

    def plan_step_stuck(self):
        """Seconds the plan's current step has answered "wait" although the
        cash offered covered its cost, once that is STUCK_S or more; else 0.

        A step can wait with the money there: a click that did not take, a
        price read the panel would not give, a spot that keeps being
        refused. Such a step makes no claim on the cash (it is not waiting
        for it: reinforce.waiting_plan_step), but two things still kept the
        bank for it: a plan_first build lets reinforce in only for a step it
        cannot pay (plan_first_yields), and the blimp check's hold for the
        plan's own step (plan_hold) keeps reinforce and surplus off the cash
        (Match._cash_held). Chutes Impoppable (2026-12-04, case
        20261204_024513) logged "idle with $7052 ... $10570: plan step 10
        n2 -> 2-0-4 ($6000) -> wait (None)" from round 38 with no reinforce
        look at all, and lost round 40."""
        held = getattr(self, "stuck_since", None)
        if not held or held[0][0] != getattr(self, "idx", None):
            return 0.0
        waited = time.monotonic() - held[1]
        return waited if waited >= self.STUCK_S else 0.0

    def _plan_step_is_ramp_answer(self):
        """Did this tick's blimp check name the plan's current step as the
        blimp damage it holds cash for (plan_hold_due, the "plan_hold"
        answer of _answer_ramp)? Then a partial hold _hold_for made for
        "plan step N" is that step's own money: keeping it from the step
        would make the step wait for itself."""
        held = getattr(self, "plan_hold_due", None)
        return bool(held) and held[0] == getattr(self, "idx", None)

    def _plan_step_is_held_answer(self):
        """Is the plan's next step itself a step of a threat answer the cash
        is being held for (strategy `answers`)? Then the held cash is for this
        very purchase and must not be kept from it.

        Spillway Impoppable (2026-11-12 07:21, loss case 20261112_072317):
        the plan waited on b1 0-5-0 ($31,200), the MOAB Eliminator that is
        also the build's BAD answer; the BAD hold kept $12-20k back, the plan
        step saw only the rest and logged "idle with $37123: plan step 29 b1
        0-5-0 -> wait" for two rounds; it was bought only at round 98, which
        took the life with the rounds before it rated 0.33-0.58."""
        if self.idx >= len(self.plan or ()):
            return False
        step = self.plan[self.idx]
        key = (step.get("do"), step.get("id"), step.get("to"))
        for steps in (self.strat.get("answers") or {}).values():
            for st in steps or ():
                if (st.get("do"), st.get("id"), st.get("to")) == key:
                    return True
        return False

    def _far_keep(self, cost, due_round, rnd, weak_now, what):
        """What a hold for `what` (costing `cost`, needed by due_round, more
        than FAR_ROUNDS away) keeps back: the part of its cost the income
        until due_round cannot rebuild (income_until).

        While the round being played is weak (`weak_now`: the damage model
        rates it or the next one weak, or lives fell), it keeps nothing when
        even all the cash in hand (cash_seen) and that income cannot pay it
        before due_round (reinforce.payable_by): holding cannot bring it in
        time, and every dollar held is one the round at hand cannot use.
        Skates CHIMPS (2026-11-07) lost round 75 twice that way: the zomg
        answer of round 80 (Carpet of Spikes + Spirit of the Forest,
        $87,370) waited for round 75, rated a crisis, "holding only $72,894"
        - more than the $21,595-26,196 in the bank - so reinforce, let in by
        the plan_first crisis exception (Executor.plan_first), was handed $0
        and said "nothing $0 buys helps round 75". The plan step's own claim
        was not the block: reinforce.best already lets go of a step that
        cannot be paid before the round in danger (plan_claim_in_crisis).
        An answer income can still deliver in time keeps its part as before
        (Lotus Island's round-100 BAD answer, $6,368 of $34,560), and so does
        any hold while the round being played is not weak; with plan_first
        the released cash still goes only to the plan, its answers and a
        crisis purchase for the round at hand - Cracked's off-plan buys for
        rounds far ahead stay forbidden. Unknown cash: kept as before."""
        keep = max(0.0, cost - self.income_until(due_round, rnd))
        cash = getattr(self, "cash_seen", None)
        if weak_now and keep and cash is not None and RF.payable_by(self, cost, cash, due_round, rnd) is False:
            note = ("far-unpayable", what, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is weak and %s ($%.0f) cannot be paid before round %d from $%d and "
                            "the income until then - nothing is held for it", rnd, what, cost, due_round, cash)
            return 0.0
        return keep

    def _firm_blimp_hold(self, due_round, rnd, cost=None):
        """Should a hold for due_round stay whole although the round being
        played is rated weak? True when all of these are so (cost, the
        answer's price when known, adds the last one):

        - due_round is still ahead and is the blimp round the blimp check
          looks at (_ramp_due), rated under RAMP_PANIC: its blimps would
          end the game, and nothing nearer can make up for missing them;
        - no lives have fallen this game (drop_rounds is empty), so the
          weak rating of the nearer rounds is the damage model's alone;
        - the mode has lives to spare and pays income (not one-life
          CHIMPS/Impoppable, where a weak round is lost with its one life,
          and not Deflation, where holding cannot grow the bank);
        - the cash and the income until due_round can pay `cost`
          (_firm_hold_out_of_reach): holding for an answer that cannot
          come in time only starves the rounds before it.

        Bloonarius Prime Half Cash (2026-11-06, case 20261106_144410) saw
        round 40's MOAB at 0.1x from round 34, yet every round 34-37 said
        "round N is weak: holding only $0-680 ... income rebuilds the rest"
        and reinforcing spent the rest on dart and ninja tiers for those
        rounds. The same promise was made each round, so the income meant to
        rebuild the answer was spent too. Rounds 34-38, rated 0.3-0.8, passed
        with no life lost; round 40 started with $270 and the MOAB took all
        100 lives. A weak round costs a few lives at worst - lives fall, the
        hold turns partial again at the next look - while a missed MOAB is
        616 lives."""
        if due_round is None or rnd is None or due_round <= rnd:
            return False
        rules = getattr(self, "rules", None) or {}
        if rules.get("one_life") or rules.get("income") is False:
            return False
        if getattr(self, "drop_rounds", None):
            return False
        try:
            ramp = self._ramp_due(rnd)
        except Exception:     # the blimp check is optional here
            return False
        if not (ramp and ramp[0] == due_round and ramp[2] < self.RAMP_PANIC):
            return False
        return not self._firm_hold_out_of_reach(due_round, cost, rnd)

    def _firm_hold_out_of_reach(self, due_round, cost, rnd):
        """Can the answer a firm hold is for not be paid by due_round even
        if every dollar is held? True when the cash in hand (cash_seen) plus
        the income until due_round (income_until) is short of its cost.
        Unknown cash or cost: False (the firm hold stands as before).

        A firm hold only makes sense while it buys the answer in time.
        Ravine Half Cash (2026-12-11, cases 20261211_122100, _133533,
        _150233) held all the cash "for the moab answer" - $24,520, from
        $1,239-2,986 two to four rounds before round 40 - so round 38's
        ceramics walked past an idle bank of $2,986 and took all 100 lives.
        Out of reach, the cash goes to the weak rounds at hand, and the
        blimp check's own cheaper blimp damage (_answer_ramp) still runs."""
        cash = getattr(self, "cash_seen", None)
        if cash is None or cost is None:
            return False
        return cash + self.income_until(due_round, rnd) < cost

    def _strength_threat(self, threat):
        """True for a strength threat (a tier must stand: ceramics, MOAB
        class, the rush ...), False for a property the defence cannot pop
        at all yet (those go to _answer_gap and always hold their cash)."""
        sig = TH.sig_from_name(threat) if TH.available() else None
        return sig is None or self._covers(sig)[0]

    def _threat_round(self, threat, rnd):
        """The round a strength threat first comes in this mode (THREATS,
        shifted for ABR, never before the first round played); rnd when it
        is not in the table."""
        shift = self.rules.get("threat_shift", {})
        r = next((shift.get(t, r) for r, t in THREATS if t == threat), None)
        return rnd if r is None else max(r, self.rules.get("start_round", 1))

    def _hold_for(self, due_round, cost, rnd, what, threat_answer=False):
        """Keep cash for `what`, which costs `cost` and is needed by due_round.
        Returns False when all of it is held (saving_for_threat: Match spends
        nothing else), None when only self.held_cash is.

        While the round being played is in danger (weak_now, or lives fell
        this round) and `what` is more than FAR_ROUNDS rounds away, only the
        part of its cost income cannot rebuild before due_round is held
        (income_until); the plan, surplus() and reinforcing may spend the
        rest on the round at hand. Chutes Impoppable (2026-11-04) idled with
        $16,972 "saving for bad answer" from round 94 - the BAD of round 100
        is due six rounds ahead with one life - while rounds 94-96 were
        rated 0.21-0.33, and lost round 96 with the cash in the bank.

        cost is the whole answer (self.wait_total), not only its next tier
        (self.wait_cost): a $40,000 BAD answer whose next tier is $3,000
        would otherwise hold about nothing. When the whole answer could not
        be priced (None) the next tier stands in for it; when neither is
        known, the cash is held only while the round being played is not
        weak - a hold of unknown size in a weak round starves the round at
        hand for a purchase nobody can name.

        A hold for a round already being played (due_round <= rnd) holds
        nothing while that round is weak: no income arrives before its
        bloons, so an answer the cash is short of now cannot come for them,
        and whatever the cash buys now is the only thing that fights them.
        Ancient Portal Impoppable (2026-11-05) held all $17,562 "for blimp
        damage before round 94", rated 0.45, while round 94's BFBs and ZOMGs
        were already walking, and lost there with the cash in the bank. In a
        safe round the hold stands as before: a strength threat is due
        through the round after its first (due_threats, r + 1), its answer
        is still wanted for the rounds that follow (round 41's MOABs come
        after round 40's), and nothing presses for the cash. due_round None
        is an answer with no round of its own (a property gap: the defence
        cannot pop the bloon at all), held as before.

        threat_answer marks a hold for a strength threat's answer
        (_threat_tick): only such a hold is released by
        _near_hold_too_late while weak rounds come before its round."""
        rnd = rnd or 0
        weak = self.lives_fell_lately(rnd, 1) or self.weak_now(rnd)
        if due_round is not None and due_round <= rnd and weak:
            note = ("playing-hold", what, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is weak and %s %s: no income arrives before this round's "
                            "bloons - nothing is held for it, the cash goes to this round", rnd, what,
                            "is for this round's bloons" if due_round == rnd else f"was due by round {due_round}")
            return None
        if cost is None:
            cost = getattr(self, "wait_cost", None)   # the next tier at least
        if cost is None and weak:
            note = ("unpriced-hold", what, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is weak and the cost of %s is not known: nothing is held "
                            "for it, the cash goes to this round", rnd, what)
            return None
        if weak and self._firm_blimp_hold(due_round, rnd, cost):
            note = ("firm-hold", what, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is weak in the damage model only (no lives lost this game), but "
                            "round %d's blimps would end the game: all the cash is held for %s", rnd,
                            due_round, what)
            self.firm_hold = True        # Match keeps reinforcing off it, even in a crisis round
            self.saving_for_threat = True
            return False
        # before the far-round rule: Enchanted Glade Impoppable (2026-11-11,
        # case 20261111_093749_EnchantedGlade_impoppable) held $26,200 of $37,320 for round 100 three
        # rounds ahead while round 98 was rated 0.43, and the plan's $24,000
        # Sun Avatar waited until the game was lost
        # every hold, a blimp-damage one too: Mesa Impoppable (2026-11-11,
        # case 20261111_104642_Mesa_impoppable) kept $11,437 "for blimp damage before round
        # 80" through round 78, rated 0.26, and lost round 78
        if weak and self._likely_lost_first(due_round, rnd):
            note = ("lost-first", what, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is rated likely lost with one life: nothing is held for %s "
                            "(round %d) - it is worthless if this round ends the game; the cash "
                            "goes to this round", rnd, what, due_round)
            return None
        if cost is not None and due_round is not None and due_round - rnd > self.FAR_ROUNDS and weak:
            keep = self._far_keep(cost, due_round, rnd, True, what)
            self.held_cash = getattr(self, "held_cash", 0.0) + keep
            note = ("weak-hold", what, rnd, keep > 0)   # logged again once it claims cash
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is weak: holding only $%d for %s (round %d, $%s) - income "
                            "rebuilds the rest by then; the rest of the cash goes to this round",
                            rnd, keep, what, due_round, f"{cost:.0f}")
            return None
        # Only a threat answer (threat_answer=True, from _threat_tick) gives
        # way here. A blimp-damage hold from the blimp check (_answer_ramp)
        # is for the very rounds that make this one weak, and has its own
        # too-dear rule there: releasing it let idle spending eat the cash
        # of Spillway ABR's Maim MOAB step (test_plan_blimp_step_keeps_its_cash).
        if weak and threat_answer and self._near_hold_too_late(due_round, cost, rnd):
            note = ("near-too-late", what, rnd)
            if note not in self._notes():
                self.noted.add(note)
                log.warning("round %d is weak and %s ($%.0f, round %d) cannot be paid before round %d "
                            "starts from $%d - nothing is held for it, the cash goes to the weak rounds "
                            "first", rnd, what, cost, due_round, rnd + 1, self.cash_seen)
            return None
        self.saving_for_threat = True
        return False

    LIKELY_LOST = 0.5    # a damage-model margin under this: the round is probably lost

    def _likely_lost_first(self, due_round, rnd):
        """Is a hold for a later round pointless because a nearer one is
        probably lost? True in a one-life mode when due_round is still ahead
        and the damage model rates the round being played or the next one
        (margin_now) under LIKELY_LOST: an answer for round 100 buys nothing
        if round 98 takes the only life, so the cash goes to round 98.
        Unrated rounds: False (the older rules decide).

        Chutes Impoppable (2026-11-11, case 20261111_04*): round 98 was
        rated 0.29 while all $26,245 was held "for the bad answer" of round
        100 ($31,200) - the cash plus round 98's income could have paid it,
        so _near_hold_too_late let the hold stand. Reinforcing saw $530,
        the plan's ac2 2-4-0 ($19,200) waited, and round 98 was lost with
        the money in the bank.

        Only rounds BEFORE due_round count. margin_now rates the round being
        played and the next one, and when the next one is due_round itself,
        its weakness is the very thing the held answer is for. Covered
        Garden Impoppable (2026-12-11 17:48, case 20261211_174859): round
        39 rated 1.65 and round 40 (the first MOAB) 0.35, so the hold for
        round 40's plan steps was dropped "because round 39 is likely lost",
        $3,300 went to a ninja upgrade, and round 40 started with $380 and
        took the one life."""
        if due_round is None or rnd is None or due_round <= rnd:
            return False
        if not (getattr(self, "rules", None) or {}).get("one_life"):
            return False
        # due_round == rnd + 1: rate the round being played on its own
        m = self.margin_now(rnd) if due_round > rnd + 1 else self.margin_this_round(rnd)
        return m is not None and m < self.LIKELY_LOST

    def _near_hold_too_late(self, due_round, cost, rnd):
        """Is a hold for a round at most FAR_ROUNDS away pointless for the
        weak round(s) before it? True when the cash in hand (cash_seen) and
        this round's income cannot pay `cost` before round rnd + 1 starts
        (income_until(rnd + 1, rnd)). weak_now covers rnd and rnd + 1, so
        the danger comes before the money: a full hold would leave the weak
        rounds with nothing, and the answer would still not be there for
        them. Unknown cash or cost: False (hold as before).

        Spring Spring CHIMPS (2026-11-07, case 20261107_225718): from round
        98 (rated 1.18, round 99 at 1.04) all the cash was held "for the bad
        answer" of round 100 ($34,560) - two rounds away, so the far-round
        rule (_far_keep) no longer applied. The plan's Cripple MOAB sniper
        was never bought, round 99 started with $32,973 in the bank and its
        bloons took the one life. Far holds keep their own rule; a safe
        round still holds in full."""
        cash = getattr(self, "cash_seen", None)
        if cash is None or cost is None or due_round is None or rnd is None:
            return False
        if not rnd < due_round <= rnd + self.FAR_ROUNDS:
            return False
        return cash + self.income_until(rnd + 1, rnd) < cost

    # -- between rounds -------------------------------------------------------------
    def hold_round(self, rnd, cash):
        """Should Play wait? True while the coming round (rnd, or rnd + 1 if the
        HUD still shows the round just played) brings a bloon the defence
        cannot pop AND the first step of an answer is affordable now: tick()
        buys it before the round starts. At most HOLD_MAX_S per round, so a
        purchase that keeps failing can never stall the game."""
        if rnd is None or cash is None or self.no_answers or not TH.available():
            return False
        if not hasattr(self, "calendar"):
            self._init_threats()
        since = self.hold_since.get(rnd)
        if since is not None and time.time() - since > self.HOLD_MAX_S:
            return False
        for R in (rnd, rnd + 1):
            if not self.window[0] <= R <= self.window[1]:
                continue
            for sig in TH.round_signatures(self.round_set, R):
                need = TH.sig_name(sig)
                if need in self.unanswerable or self._covers(sig)[0]:
                    continue
                opts = self._options(need, sig)
                if opts and self._first_step_cost(opts[0]["steps"][0]) <= cash:
                    self.hold_since.setdefault(rnd, time.time())
                    self.waiting = f"holding round {R}: buying the {need} answer first"
                    return True
        return False

    def _first_step_cost(self, step):
        """Cash the first step of an answer needs (inf if it cannot be bought)."""
        if step.get("do") == "place":
            return self.g.price(step["kind"])
        if step.get("do") == "clear":
            r = self._named_obstacle(step.get("obstacle"))
            return float("inf") if r is None else (0 if r["id"] in self.removed else r["cost"])
        p = self.g.towers.get(step.get("id"))
        if p is None:
            pending = getattr(self, "redirected", {}).get(step.get("id"))
            if pending:      # a dead tower's upgrade: a fresh tower is placed for it first
                return self.g.price(pending["kind"])
        nxt = self._next_path(p, parse_cross(step["to"])) if p is not None else None
        return nxt[1] if nxt else float("inf")
