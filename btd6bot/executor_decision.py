"""WHAT TO BUY NEXT: the order of the layers, in Executor.tick.

The bot spends cash in three places, in this order (docs/consolidation_plan.md has the full
table, the state the layers share, and who owns each rule):

  1. Executor.tick (this module) - the plan. Each step ends the tick as soon as it spends or
     holds the cash:
       panic        lives dropped: the build's panic towers (_panic_grow, _panic_buys)
       threats      a bloon signature the board cannot pop is due: its answer beats the plan
                    (_threat_tick -> executor_answers, holds in executor_holds)
       blimp check  blimp damage short of its bar before a blimp round (_threat_tick ->
                    executor_blimp)
       holds        cash kept for a far threat (held_cash) or for what reinforce saves for
                    (reinforce_hold) is taken off what the plan may spend
       deferred     plan steps set aside after refused spots
       quicker      under a click budget a cheaper later step may go first (executor_plan_queue)
       plan         the build's steps in order; a waiting step ends the tick, except that a
                    plan_first step waiting LONG_WAIT_ROUNDS for cash lets a later step buy
                    (_long_wait_buys_behind)
       fill         the build's generic growth once the plan is done, unless _fill_yields
       idle blimp   one-life modes: idle cash into blimp damage (_idle_blimp_damage)
  2. Match._reinforce (reinforce.buy_best) when tick bought nothing and the look-ahead is weak.
  3. Executor.surplus (executor_surplus) - spare cash, last of all.

`plan_first` builds (executor_plan_first) let the plan own the bank: reinforce and surplus keep
off it except where plan_first_yields says a waiting step cannot come in time.

The order is pinned by tests/test_buy_decision_order_offline.py: change it on purpose and the
test and the plan document change in the same commit.
"""
from . import clicktime as CT
from . import threats as TH
from .strategy_tables import PANIC_KINDS
from .strategy_tables import PLAN_EXHAUSTED
from .strategy_tables import log
from .strategy_tables import parse_cross


class DecisionMixin:
    def _best_panic_kind(self):
        """Cheapest sensible panic tower that this game's rules and constraints allow
        (None if there is none)."""
        for k in PANIC_KINDS:
            if not self.kind_allowed(k):
                continue
            if self.account is None or k in self.account.unlocked_towers:
                return k
        if self.kind_allowed("dart"):
            return "dart"  # always unlocked
        return None

    PANIC_TARGET = (2, 0, 0)   # a panic tower grows to here when the build says nothing

    def _panic_target(self, kind):
        """Crosspath a panic tower of `kind` grows toward: the build's planner
        tiers for the kind (`planner.towers`), else the first fill upgrade of
        the kind, else PANIC_TARGET (two tiers on the main path)."""
        tiers = ((self.strat.get("planner") or {}).get("towers") or {}).get(kind)
        if not tiers:
            for st in self.strat.get("fill") or []:
                if st.get("do") == "upgrade" and st.get("kind") == kind and st.get("to"):
                    tiers = parse_cross(st["to"])
                    break
        return tuple(int(t) for t in tiers) if tiers else self.PANIC_TARGET

    def _panic_grow(self, step):
        """A panic `place` step while a tower of its kind stands below the
        panic target becomes that tower's next upgrade; otherwise the step
        is returned as it is.

        Every leak used to buy another bare tower: Dark Dungeons Military
        Only (2026-11-05, lost round 50) placed nine 0-0-0 snipers at $330
        this way, each worth 2 damage every 1.6 s against a ceramic rush,
        while the plan's snipers stood at 1-2-0 - and $8-12k sat idle. The
        same cash grows the newest standing tower of the kind along the
        build's own crosspath (reinforce.grow_standing's rule for bought
        towers, applied to panic buying): a 1-2-0 sniper becomes the
        2-2-0 Large Calibre the build wants before any new one is placed.
        The newest tower comes first because it is the one the last leak
        put near the exit."""
        kind = step.get("kind")
        if step.get("do") != "place" or not kind or kind == "hero":
            return step
        target = self._panic_target(kind)
        for p in reversed(list(self.g.towers.values())):
            if p.kind != kind:
                continue
            nxt = self._next_path(p, target)
            if nxt is None:
                continue      # at the target, or grown another way
            to = list(p.tiers)
            to[nxt[0] - 1] += 1
            return {"do": "upgrade", "id": p.tid, "to": "-".join(map(str, to))}
        return step

    def _threat_tick(self, cash, rnd):
        """The threat part of tick(): True (bought), False (holding cash for an
        answer) or None (nothing to do: go on with the plan - possibly with
        part of the cash kept back, self.held_cash, see _hold_for)."""
        if not hasattr(self, "calendar"):
            self._init_threats()
        self.cash_seen = cash
        # an answer due now beats every plan step
        for threat in self.due_threats(rnd):
            self.wait_note = None
            self.wait_cost = self.wait_total = None
            if self._defer_far_answer(threat, rnd):
                continue      # a nearer weak round comes first: the cash goes there
            with self.why("answer", f"threat {threat} due"):
                r = self.answer_threat(threat, cash, rnd)
            if r == "bought":
                return True
            if r == "wait" and self.rules.get("income") is not False:
                # a property gap has no round of its own: its answer is held
                # for until it stands (_hold_for), a strength threat for its round
                due = self._threat_round(threat, rnd) if self._strength_threat(threat) else None
                if self._hold_for(due, self.wait_total, rnd, f"the {threat} answer",
                                  threat_answer=True) is None:
                    continue  # the round being played is weak: only part of the cash is held
                # (`waiting` is Match's idle line: set only when the cash is
                # held in full - after a partial hold the plan goes on and says
                # what it waits for)
                self.waiting = self.wait_note or f"saving for {threat} answer"
                return False  # hold cash for the answer
            # (no income, Deflation: saving cannot make the answer affordable
            # later - the money is better spent on the rest of the defence)
            if r in ("plan", "defer"):
                continue      # the plan's own next steps cover it in time, or
                              # the only answer left is out of reach for now
            log.warning("threat %s: nothing applicable to buy - not holding the plan for it", threat)
            self.unanswerable.add(threat)  # nothing applicable; don't block the plan
        ramp = self._ramp_due(rnd)
        # (a blimp round the model rates as held gives way to a round it
        # rates as lost: _ramp_yields_to_lost_round)
        if ramp and ramp[2] < self.ramp_bar(ramp[1]) and not self._ramp_yields_to_lost_round(ramp[0], rnd, ramp[2]):
            self.wait_cost = self.wait_total = None
            with self.why("ramp", f"blimp damage short before round {ramp[0]}", ratio=round(ramp[2], 3)):
                r = self._answer_ramp(*ramp, cash, rnd)
            if r == "bought":
                return True
            if r == "wait" and self.rules.get("income") is not False:
                held = self._hold_for(ramp[0], self.wait_total, rnd, "blimp damage")
                if held is False:
                    self.waiting = f"saving for blimp damage before round {ramp[0]}"
                return held
            if r == "plan_hold" and self.rules.get("income") is not False:
                # the plan goes on (its next step is the blimp damage), but the
                # cash is kept for it: surplus() and reinforcing hold off
                cost = self._plan_ramp_cost(self.plan[self.idx], ramp[1]) if self.idx < len(self.plan) else None
                # the round the plan's next step is the blimp damage for
                # (plan_step_due_round): reinforce's saving for a later
                # round does not keep it waiting (Match._reinforce_hold)
                self.plan_hold_due = (self.idx, ramp[0])
                self._hold_for(ramp[0], cost, rnd, f"plan step {self.idx}")
        return None

    # A leak buys at least PANIC_MIN_BUYS panic steps, and one more for every
    # PANIC_CASH_PER_BUY of cash in hand, up to PANIC_MAX_BUYS.
    PANIC_MIN_BUYS = 2
    PANIC_CASH_PER_BUY = 2000
    PANIC_MAX_BUYS = 8

    def _panic_buys(self, cash):
        """How many panic steps a leak buys, given the cash in hand.

        It was always two. Erosion Reverse (2026-11-08): round 44 cost 28 of
        60 lives with $14,850 in hand; the two panic buys spent $1,750, the
        damage model (which had rated round 44 at 3.79) saw nothing to
        reinforce, and round 47 was lost with $19,964 unspent. A leak in a
        round the model called safe means the model is wrong about this
        board, so the bank goes into the build's panic towers. Past the
        first PANIC_MIN_BUYS they alternate with the plan (tick)."""
        try:
            extra = int(max(0.0, float(cash)) // self.PANIC_CASH_PER_BUY)
        except (TypeError, ValueError):
            extra = 0
        return max(self.PANIC_MIN_BUYS, min(self.PANIC_MAX_BUYS, extra))

    def tick(self, cash, rnd, lives_dropped=False):
        """Do at most one action. Returns True if something was bought."""
        self.now_round = rnd
        if cash is None:
            return False  # never act on an unreadable cash value
        self.wait_cost = self.wait_total = None
        self.tick_no = getattr(self, "tick_no", 0) + 1     # _set_aside_blocked counts ticks
        self._recheck_doubtful()
        if lives_dropped:
            self.panic_pending = self._panic_buys(cash)
            self.panic_bought = 0          # buys made for this leak so far
            self.note_lives_dropped(rnd)
        # the first PANIC_MIN_BUYS go at once; the extra ones the bank pays
        # for take every other tick, so the plan and the threat checks keep
        # their turn while lives keep falling
        if self.panic_pending and (getattr(self, "panic_bought", 0) < self.PANIC_MIN_BUYS
                                   or self.tick_no % 2 == 0):
            for st in self.panic_steps:
                with self.why("panic", "lives dropped"):
                    # a standing tower of the kind grows before another is bought
                    r = self.try_step(self._panic_grow(dict(st)), cash, rnd)
                if r in ("bought", "progress"):
                    self.panic_pending -= 1
                    self.panic_bought = getattr(self, "panic_bought", 0) + 1
                    return True
        self.saving_for_threat = False   # surplus() may spend unless set again below
        self.firm_hold = False           # set by _hold_for for a game-ending blimp round
        self.held_cash = 0.0             # part of the cash kept for a far threat (_hold_for)
        self.plan_hold_due = None        # set by _threat_tick when the plan's step is the blimp damage
        try:
            r = self._threat_tick(cash, rnd)
        except Exception:   # a bug in the checks must not stop the game: the plan goes on
            log.exception("threat check failed - carrying on with the plan")
            r = None
        if r is not None:
            return r
        if self.saving_for_threat and self._plan_step_is_ramp_answer() and self.plan_step_stuck():
            # the blimp check holds the cash for the plan's step, but the step
            # does not go through with the cash there: holding it only keeps
            # reinforce and surplus off it (Match._cash_held)
            self.saving_for_threat = False
        seen = cash      # the cash in hand, for the idle line (_waiting_line)
        if self.held_cash and not self._plan_step_is_held_answer() and not self._plan_step_is_ramp_answer():
            # what the plan may spend: the cash less what a far threat keeps
            cash = max(0, cash - self.held_cash)
        hold = getattr(self, "reinforce_hold", 0) or 0
        if hold and not lives_dropped:
            # Reinforce is saving for the one purchase the model says holds
            # the weakest round ahead (Match._reinforce_hold). Ancient Portal
            # Impoppable (2026-11-05): four seconds after "saving for upgrade
            # ace2 -> 2-4-0 ($19200) - round 98 goes 0.84 -> 1.01" the plan
            # spent $10,760 taking sniper3 to 4-0-2, which moved round 98 by
            # 0.05; round 98 started with $16,190, rated 0.90, and was lost.
            # The plan's steps get only what the saving does not need.
            cash = max(0, cash - hold)
        # plan steps put aside after refused spots (the hero), once their pause is over
        waiting_ids = set()     # towers whose earlier set-aside step is not done yet
        for st in list(self.deferred):
            tid = st.get("id")
            if tid and tid in waiting_ids:
                continue        # a tower's set-aside steps go in plan order (_set_aside_blocked)
            with self.why("deferred", "a plan step set aside earlier", step=dict(st)):
                r = self.try_step(st, cash, rnd)
            if r in ("bought", "done"):
                self.deferred.remove(st)
            elif tid:
                waiting_ids.add(tid)
            if r in ("bought", "progress"):
                # cash was spent ("progress": a tier on the way, or the
                # obstacle its tower needs is gone): the next tick reads it anew
                return True
        if CT.time_limited(self) and not self.deferred:
            # under a click budget a later plan step may come first (_quicker_step)
            ahead = self._quicker_step(cash, rnd)
            if ahead is not None:
                j, why = ahead
                st = self.plan[j]
                with self.why("plan", f"plan step {j} before step {self.idx}: {why}",
                              step_idx=j, step=dict(st)):
                    r = self.try_step(st, cash, rnd)
                if r in ("bought", "progress"):
                    log.info("plan step %d %s comes before step %d: %s", j, st, self.idx, why)
                    return True
        while self.idx < len(self.plan):
            st = self.plan[self.idx]
            if self._waits_for_set_aside_place(st):
                # its tower's placement was set aside: it waits with it
                self.deferred.append(st)
                self.idx += 1
                continue
            with self.why("plan", f"plan step {self.idx}", step_idx=self.idx, step=dict(st)):
                r = self.try_step(st, cash, rnd)
            if r in ("done", "skip", "bought"):
                self.idx += 1
                if r == "bought":
                    return True
                continue
            if r == "wait" and self._set_aside_blocked(st):
                continue
            if r == "wait" and self._only_free_steps_left():
                # an ability step waiting for its round, level or margin costs
                # nothing: the fill builds the defence meanwhile
                ability_wait = f"plan step {self.idx} {st} -> {r} ({self.g.fail_reason})"
                break
            self.waiting = self._waiting_line(st, r, cash, seen, 0 if lives_dropped else hold)
            self._note_stuck(st, r, cash)
            self.note_cash_wait(st, cash, rnd)
            if r == "wait" and self._long_wait_buys_behind(cash, rnd):
                return True
            return r == "progress"  # waiting for cash / round, or mid-upgrade
        else:
            ability_wait = None
        weak = self._fill_yields(rnd)
        for st in () if weak else self.fill:
            with self.why("fill", "the plan is done: fill step", step=dict(st)):
                r = self.try_step(st, cash, rnd)
            if r in ("bought", "progress"):
                return True
        if weak:
            # the match's reinforce (then surplus) spends for the weak round
            self.waiting = (f"fill yields to reinforce: the damage model rates round {weak[1]} "
                            f"at {weak[0]:.2f}")
            return False
        if ability_wait is None and self._idle_blimp_damage(cash, rnd):
            return True
        self.waiting = ability_wait or PLAN_EXHAUSTED
        return False

    def _long_wait_buys_behind(self, cash, rnd):
        """In a plan_first build, buy a later plan step (buy_plan_step_behind)
        while the current one has waited LONG_WAIT_ROUNDS rounds for cash it
        cannot have before a round that ends the game. True when one was
        bought.

        Elsewhere reinforce asks buy_plan_step_behind when its own look lifts
        nothing; a plan_first build lets reinforce in only for a near crisis
        round (plan_first_yields), so the plan's cheaper later steps waited
        behind the tier 5 with the bank - the waits the 2026-12-13 spending
        audit found before Party Parade, Workshop, Midnight Mansion and
        Bloody Puddles Impoppable losses (_lost_round_before_step). A step
        that came up lately keeps the whole bank, as plan_first means."""
        if not self.plan_first() or self.plan_step_waited_rounds(rnd) < self.LONG_WAIT_ROUNDS:
            return False
        try:
            return bool(self.buy_plan_step_behind(cash, rnd))
        except Exception:     # a later step must never cost the plan its own turn
            log.exception("buying a later plan step failed - the plan waits as before")
            return False

    def _waiting_line(self, st, r, offered, seen, hold):
        """Match's idle line for a waiting plan step: "plan step N {step}
        -> wait (reason)", and when the step was offered less than the cash
        in hand, how much and what kept the rest back - a far threat's hold
        (held_cash) or reinforce's saving (reinforce_hold). The Chutes
        Impoppable loss of 2026-12-04 logged "idle with $10570: plan step 10
        n2 -> 2-0-4 -> wait (None)" for a $6,000 step, and nothing in the
        log said which hold kept it."""
        line = f"plan step {self.idx} {st} -> {r} ({self.g.fail_reason})"
        if offered < seen:
            kept = []
            if self.held_cash:
                kept.append(f"${self.held_cash:.0f} held for a threat")
            if hold:
                kept.append(f"${hold:.0f} reinforce saves")
            line += f" - offered ${offered:.0f} of ${seen:.0f} ({', '.join(kept) or 'held'})"
        return line

    # The fill gives way to reinforce while a round of the look-ahead is rated
    # under this (it would leak at full strength).
    FILL_YIELD_MARGIN = 1.0

    def _fill_yields(self, rnd):
        """(margin, round) of a look-ahead round the damage model rates under
        FILL_YIELD_MARGIN, or None: then the fill's steps wait and the cash
        goes to what the match's reinforce picks for that round (Match: an
        idle tick with a weak look-ahead runs reinforce, then surplus).

        The fill is the plan's generic growth, written without any round in
        mind, and it ran before reinforce on every tick. Ravine Double HP
        (2026-11-12 22:10, hard_ninja_alch_sun, loss case
        20261112_222133_Ravine_double_hp): from round 55 the model rated
        round 64 (six MOABs and three fortified MOABs, double HP) at
        0.53-0.59; the plan was done at round 57, and rounds 57-62 spent
        $11.8k on the fill's two ninjas to 4-0-2 and a spike factory, which
        moved round 64 by 0.00-0.02 in the model. The blimp ramp looked at
        round 64 only from round 61, and round 64 took all 100 lives.
        Unrated (no forecast) the fill goes on as before, and so it does
        where no reinforce runs after it (reinforce_live unset: the offline
        replays, tools/simulate_threats), so their boards still show the
        fill's towers."""
        if rnd is None or not getattr(self, "reinforce_live", False):
            return None
        try:
            worst = self.lookahead_worst(rnd)
        except Exception:      # the rating is advice: never stop the fill over it
            log.exception("rating the look-ahead for the fill failed")
            return None
        if not worst or worst[0] is None or worst[1] is None or worst[0] >= self.FILL_YIELD_MARGIN:
            return None
        noted = self.__dict__.setdefault("noted", set())
        if ("fill-yields", worst[1]) not in noted:
            noted.add(("fill-yields", worst[1]))
            log.warning("fill: the damage model rates round %d at %.2f - the fill waits, reinforce "
                        "spends for that round", worst[1], worst[0])
        return worst

    def _idle_blimp_damage(self, cash, rnd):
        """With one life, once the plan and the fill are used up, put idle
        cash into blimp damage for the first blimp round within MAX_LEAD
        that the blimp check reads short of its bar (ramp_bar) - whatever
        the damage model says about that round. True when one step was
        bought.

        `cash` is what tick() may spend: what a far threat holds (held_cash)
        and what reinforce is saving for (reinforce_hold) are already off
        it, so this is the cash the next rounds do not need.

        The damage model may overrule the blimp check (_model_holds) and
        the ramp looks only _ramp_lead() rounds ahead; late in one-life
        games the model overrated blimp rounds again and again. Water Park
        Impoppable (2026-11-11, chimps_sub_druid_water): rounds 84-87 began
        with $33,782 / $40,501 / $47,132 / $47,640 while the check read the
        blimp rounds ahead at 0.4-1.1x of 2.5x and the model rated them
        2.1-3.75 (round 86's rating overruled the check). Little was
        bought until round 87, when the ramp put $41k into a sniper 5-0-0
        too late; round 88's 8 BFBs, 18 MOABs and 2 ZOMGs, then rounds
        89-91, ended the game. With the plan done there is nothing else the
        idle cash is kept for.

        The purchase is chosen as the ramp chooses (_answer_ramp), among
        those the cash pays for in full: the cheapest that closes the
        round's whole shortfall, else the most blimp damage per dollar
        among those adding at least a tenth of it (_dps_options). Nothing
        smaller is bought - the cash stays for reinforce and surplus."""
        if not (self.rules or {}).get("one_life") or self.no_answers or not TH.available():
            return False
        if rnd is None or cash is None or cash <= 0:
            return False
        if not hasattr(self, "calendar"):
            self._init_threats()
        found = None
        for R in range(max(rnd, self.window[0]), min(rnd + self.MAX_LEAD, self.window[1]) + 1):
            load = self.blimp_load(R)
            if not load:
                continue
            ratio = self.blimp_ratio(load)
            if ratio < self.ramp_bar(load):
                found = (R, load, ratio)
                break
        if found is None:
            return False
        R, load, ratio = found
        short = (self.ramp_bar(load) - ratio) * load["hp"]
        opts = [o for o in self._dps_options(load) if o["cost"] <= cash]
        closing = sorted((o for o in opts if o["gain"] >= short), key=lambda o: o["cost"])
        for opt in closing or [o for o in opts if o["gain"] >= 0.1 * short]:
            why = f"idle cash: blimp damage for round {R} ratio {ratio:.1f}"
            with self.why("ramp", why, option=opt["desc"]):
                r = self.try_step(dict(opt["steps"][0]), cash, rnd)
            if r in ("bought", "progress"):
                log.warning("idle cash, plan done: round %d's blimps read %.1fx of the %.1fx wanted - "
                            "bought toward %s ($%d)", R, ratio, self.ramp_bar(load), opt["desc"],
                            opt["cost"])
                return True
        return False
