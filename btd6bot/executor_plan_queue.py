"""The plan's queue: bundles of steps, a quicker step first under a click budget, steps set aside
after refused spots, and the idle line of a waiting step."""
from types import SimpleNamespace

from . import clicktime as CT
from . import reinforce as RF
from . import towers as T
from .strategy_tables import PLAN_EXHAUSTED
from .strategy_tables import PRICE_FAMILY
from .strategy_tables import VILLAGE_KEYSTONES
from .strategy_tables import log
from .strategy_tables import parse_cross


class PlanQueueMixin:
    def _only_free_steps_left(self):
        """True when every plan step from the current one is a `do: ability`
        step: they cost nothing, so neither plan_first nor the plan's wait
        holds the cash for them. Kali Maaaaaaaa on Logs Hard (2026-11-09):
        the sacrifice step waited from round 74 and nothing else was bought
        - rounds 76 and 78 were rated 0.81 and 0.58 with $10k in hand."""
        rest = (getattr(self, "plan", None) or [])[getattr(self, "idx", 0):]
        return bool(rest) and all(st.get("do") == "ability" for st in rest)

    def _plan_bundles(self, rnd):
        """The plan steps of clicktime.PLAN_WINDOW from the current one, as
        {tower id: [(index, step), ...]} in plan order, cut at the first step
        that is not a placement or an upgrade of a named tower, or that
        waits for a later round: steps past such a step keep their order."""
        bundles = {}
        for i in range(self.idx, min(len(self.plan), self.idx + CT.PLAN_WINDOW)):
            st = self.plan[i]
            if (st.get("do") not in ("place", "upgrade") or not st.get("id")
                    or (st.get("round") and (rnd is None or rnd < st["round"]))):
                break
            bundles.setdefault(st["id"], []).append((i, st))
        return bundles

    def _bundle_after(self, steps, now, spot):
        """(board after, cost, seconds) once the plan `steps` of one tower
        are done, from the board `now` - or None when they cannot be rated
        (an upgrade of a tower not standing, a target the tower has passed).
        spot: (fx, fy) for a tower the steps place."""
        family = PRICE_FAMILY.get(self.mode, "hard")
        tid = steps[0][1]["id"]
        p = self.g.towers.get(tid)
        kind = p.kind if p is not None else steps[0][1].get("kind")
        tiers = tuple(p.tiers) if p is not None else None
        cost = 0.0
        for _, st in steps:
            if st["do"] == "place":
                if p is not None or spot is None or tiers is not None or kind is None:
                    return None
                cost += self.g.price(kind) or 0.0
                tiers = (0, 0, 0)
            else:
                if tiers is None:
                    return None
                target = tuple(parse_cross(st["to"]))
                if any(c > t for c, t in zip(tiers, target)):
                    return None
                cost += T.total_cost(kind, target, family) - T.total_cost(kind, tiers, family)
                tiers = target
        if p is not None:
            after = [SimpleNamespace(**{**vars(t), "tiers": tiers}) if t.tid == tid else t for t in now]
        else:
            # placed this round: on Glacial Trail it freezes on its own phase (reinforce.new_tower)
            after = now + [SimpleNamespace(tid=tid, kind=kind, tiers=tiers, x=spot[0], y=spot[1],
                                           placed_round=getattr(self, "now_round", None))]
        return after, cost, CT.board_seconds(self, now, after)

    def _quicker_step(self, cash, rnd):
        """(index, why) of a later plan step to buy before the current one,
        or None. Only under a click budget (clicktime.time_limited).

        Mesa Apopalypse (2026-11-09, lost at round 59): from round 45 the plan
        was at "place n3", then "n3 -> 4-0-2" (a placement and six tiers,
        $5.4k), then "n2 -> 2-0-4" ($5,000, one tier). Rounds came every
        3-4 s and a purchase took one of them, so n3 grew a tier a round for
        seven rounds while the bank went $5k -> $17k and n2's Sticky Bomb -
        one click - waited behind it.

        Within clicktime.PLAN_WINDOW steps, each tower's steps form one
        bundle (its placement and its upgrades: what it is rated by). A
        bundle of a tower already standing, made of upgrades, may come
        - when the cash pays for it and the current bundle both, now -
        before the current step's bundle when it
        saves more lives (the damage model at half strength, as reinforce.py
        rates purchases, over the round being played, the next and the
        weakest of the look-ahead) per share of the cash and of the seconds
        left before that round (clicktime.effort). Its first step is bought
        now; the plan reaches it later as "done". The rest of the plan keeps
        its order.

        Rated once per board and round (Executor._rated), and only when such
        a bundle exists."""
        if self.idx >= len(self.plan) or cash is None or rnd is None:
            return None
        strat = getattr(self, "strat", None)
        if isinstance(strat, dict) and strat.get("strict_order"):
            # a build that says its step order is deliberate keeps it: Dark
            # Dungeons Apopalypse (2026-12-08 09:32) had its heli 3-2-0 pulled
            # ahead of the three room ninjas here and lost 150 lives by round 17
            return None
        bundles = self._plan_bundles(rnd)
        current = self.plan[self.idx].get("id")
        if len(bundles) < 2 or current not in bundles:
            return None
        ahead = [tid for tid, steps in bundles.items()
                 if tid != current and tid in self.g.towers
                 and all(st["do"] == "upgrade" for _, st in steps)]
        if not ahead:
            return None
        worst = self.lookahead_worst(rnd)
        if worst is None:
            return None
        end = (getattr(self, "rules", None) or {}).get("end_round", 80)
        rounds = sorted({r for r in (rnd, rnd + 1, worst[1]) if r <= end})
        if not rounds:
            return None
        budget = CT.time_left(self, rnd, rounds[-1])

        def rate(fc, towers):
            now = RF.board(self)
            half = 1.0 / RF.TARGET_MARGIN
            base = fc.leaks(now, rounds, half)
            if not base:
                return None                    # nothing leaks: the order does not matter
            spot = None
            first = self.plan[self.idx]
            if first["do"] == "place" and not self.at_tower_cap():
                spots = self.peek_spots(first["kind"], first, n=1)    # rated only: no probe spent
                spot = self.m.cell_to_frac(spots[0][0], spots[0][1]) if spots else None
            out = {}
            for tid in [current] + ahead:
                done = self._bundle_after(bundles[tid], now, spot if tid == current else None)
                if done is None:
                    continue
                after, cost, secs = done
                leak = fc.leaks(after, rounds, half)
                if leak is not None:
                    out[tid] = (base - leak, cost, secs)
            return out

        rated = self._rated("quicker", rnd, rate)
        if not rated or current not in rated:
            return None

        def value(tid):
            saved, cost, secs = rated[tid]
            return saved / CT.effort(cost, secs, cash, budget)
        mine, best = value(current), None
        for tid in ahead:
            if tid not in rated:
                continue
            saved, cost, secs = rated[tid]
            # only a bank that pays for both: then the order is a question of
            # time alone, and the step put first takes no cash the current
            # one needs. With less, the Park Path build (tests/
            # test_apopalypse_offline.py) lost rounds 16-34 in the check:
            # early upgrades pulled ahead delayed placements the model,
            # rating standard rounds, undervalued against Apopalypse's.
            if saved < RF.MIN_SAVED or cost + rated[current][1] > cash:
                continue
            v = value(tid)
            if v > mine and (best is None or v > best[0]):
                best = (v, tid)
        if best is None:
            return None
        tid = best[1]
        saved, cost, secs = rated[tid]
        c_saved, c_cost, c_secs = rated[current]
        why = (f"{tid}'s steps save {saved:.0f} lives for ${cost:.0f} in about {secs:.0f} s of "
               f"clicking, {current}'s {c_saved:.0f} for ${c_cost:.0f} in about {c_secs:.0f} s "
               f"(${cash:.0f} in hand, about {budget or 0:.0f} s to round {rounds[-1]})")
        return bundles[tid][0][0], why

    # buy_plan_step_behind: at most this many later plan steps are tried in one
    # call (a refused step costs clicks, and the round does not wait)
    BEHIND_TRIES = 2

    def plan_step_out_of_reach(self, cash, rnd):
        """(step, cost, round) when the plan's current step waits for cash it
        cannot get in time: it costs more than `cash`
        (reinforce.waiting_plan_step) and cannot be paid before the weakest
        round of the look-ahead (lookahead_worst; the next round when that
        is the one being played) from `cash` and the income until then
        (reinforce.payable_by False). None otherwise - also when the income
        or the rating is unknown, as in reinforce.plan_keeps_claim, whose
        "it holds no cash" is this same test.

        A one-life step that has waited LONG_WAIT_ROUNDS rounds is also out
        of reach when it cannot be paid before the first look-ahead round
        rated under 1 (_lost_round_before_step); that round is then the one
        returned."""
        if cash is None or rnd is None:
            return None
        wait = RF.waiting_plan_step(self, cash)
        if wait is None:
            return None
        step, cost = wait
        worst = self.lookahead_worst(rnd)
        if worst is not None and worst[1] is not None:
            due = max(worst[1], rnd + 1)      # the round being played: no income reaches it
            if RF.payable_by(self, cost, cash, due, rnd) is False:
                return step, cost, due
        lost = self._lost_round_before_step(cost, cash, rnd)
        if lost is not None:
            return step, cost, lost
        return None

    # A one-life plan step that has waited for cash this many rounds is
    # measured against the first look-ahead round that would end the game,
    # not only the weakest one (_lost_round_before_step)
    LONG_WAIT_ROUNDS = 3

    def _lost_round_before_step(self, cost, cash, rnd):
        """The round (rnd + 1 at the earliest) by which a one-life plan step
        that has waited LONG_WAIT_ROUNDS rounds for cash (plan_step_waited_rounds)
        cannot be paid, because the damage model rates a look-ahead round
        before it under 1 (first_lost_round) - or None.

        The weakest round alone let a tier 5 hold the bank through every
        game-ending round before it. The 2026-12-13 audit of the one-life
        journals (rounds 60 on) found 342 rounds in 70 games where the
        waiting step was payable before the weakest round but not before an
        earlier round rated under 1: Party Parade Impoppable (case
        20261212_234138) waited on wiz1 0-5-2 ($60,000) from round 75 to the
        round-93 loss with $18-33k in hand; Workshop Impoppable waited on
        sp3 5-0-2 ($150,000) from round 75 to round 96 and died with
        $127,154; Midnight Mansion and Bloody Puddles did the same for their
        $38,400 Cripple MOABs. A step that has just come up keeps the old
        test: the cap counts rounds of waiting, so a fresh tier 5 is still
        saved for."""
        if not (getattr(self, "rules", None) or {}).get("one_life"):
            return None
        if self.plan_step_waited_rounds(rnd) < self.LONG_WAIT_ROUNDS:
            return None
        first = getattr(self, "first_lost_round", None)
        lost = first(rnd) if callable(first) else None
        if lost is None or lost[1] is None:
            return None
        due = max(lost[1], rnd + 1)
        if RF.payable_by(self, cost, cash, due, rnd) is not False:
            return None
        return due

    def note_cash_wait(self, st, cash, rnd):
        """Book-keeping for plan_step_waited_rounds after the plan's current
        step `st` answered "wait" with `cash` offered: the round it first
        waited for cash (it costs more than `cash`), kept while the same
        step goes on doing so and cleared otherwise."""
        try:
            cost = self._first_step_cost(st)
        except Exception:        # a step that cannot be priced is not waiting for cash
            cost = None
        key = (getattr(self, "idx", None), st.get("do"), st.get("id"), st.get("to"))
        held = getattr(self, "cash_wait_since", None)
        if rnd is not None and cost is not None and cost != float("inf") and cost > (cash or 0):
            if not held or held[0] != key:
                self.cash_wait_since = (key, rnd)
        else:
            self.cash_wait_since = None

    def plan_step_waited_rounds(self, rnd):
        """Rounds the plan's current step has waited for cash (note_cash_wait),
        0 when it is not waiting or the round is unknown."""
        held = getattr(self, "cash_wait_since", None)
        if not held or rnd is None or held[0][0] != getattr(self, "idx", None):
            return 0
        return max(0, rnd - held[1])

    def buy_plan_step_behind(self, cash, rnd):
        """With one life, buy the first later plan step the cash pays for
        while the current step is out of reach (plan_step_out_of_reach).
        True when one was bought.

        Reinforce.buy_best asks this before it spends on a purchase the
        damage model rates as lifting nothing, and when it found nothing to
        buy at all. A purchase the model does rate as lifting the weakest
        round still comes first: this only takes the place of spending the
        model sees no use in, and of an idle bank.

        Enchanted Glade Impoppable (2026-11-11, chimps_ninja_sun, case
        20261111_093749, lost round 98): plan step 16, s1 -> 3-0-2 (the
        $24,000 Sun Avatar), waited from about round 40 to the defeat. It
        could never be paid before the weak round ahead, so it "held no
        cash" 45 times and reinforce spent each round's income - 16 of its
        65 purchases rated "0.06 -> 0.06" and the like. The fifteen plan
        steps behind the Sun Avatar (the MIB village, both Ground Zero aces,
        the exit spikes, the Sabotage ninja, the Eliminator bomb), most of
        them cheaper than a round of reinforcing, were never reached. Mesa
        Impoppable lost round 78 the same day behind the same step, 15 of 40
        reinforce purchases moving nothing (backlog 75).

        A later step qualifies when it is a placement or an upgrade that
          * does not wait for a later round (its `round`),
          * works on a tower that stands (an upgrade), or places one that
            does not stand yet while the tower cap has room,
          * does not wait behind a placement set aside
            (_waits_for_set_aside_place),
          * is not a placement behind a `do: clear` step that has not run
            yet (_pending_clear_before) - that clear is bought in its place,
            since a build clears an obstacle exactly for the ground of the
            towers after it -
          * is not an upgrade of a tower whose earlier upgrade step (from the
            current step on) is still open (_earlier_upgrade_open): each
            tower's tiers come in the order the build wrote them, and
          * costs at most `cash` now (_first_step_cost: the placement, or
            the upgrade's next tier), and
          * does not take the cash the stalled step would be paid with in
            the round after the one it missed (_meanwhile_delays_stalled).
        The plan keeps its order otherwise: the stalled step stays the
        current one and is bought as soon as it can be, and the plan reaches
        the step bought here later as "done" (or goes on with its tiers).

        Midnight Mansion Impoppable (2026-12-13, case 20261213_100140, lost
        round 91 one tower short): at round 16 the plan waited on n2's Sticky
        Bomb, and this bought "meanwhile" the cheap placements of sn1 and n4,
        whose pins lie under the two paintings the plan clears right before
        them. Neither pin was legal yet, so sn1 went "by role anywhere" onto
        the cell kept for sn6, and n4 (the Bloon Sabotage ninja) was given up
        for the game.

        Midnight Mansion Impoppable (2026-12-14, cases 20261214_005410 and
        20261214_065426, lost rounds 94 and 91): while n2's Sticky Bomb waited
        at rounds 14-16, this bought bonus_dart's top tier of step 47
        (-> 2-0-4) before steps 32-33 (-> 1-0-3, 1-0-4), n4's top tiers of
        steps 41-42 before its middle path, and sn6's middle tier of step 60
        before its top path. Later, those very towers' earlier steps came
        back "skip" and the plan passed them for good: no Crossbow Master in
        either game, and $25-42k idle at the end. The steps of one tower are
        no longer bought around each other."""
        if not (getattr(self, "rules", None) or {}).get("one_life"):
            return False
        stalled = self.plan_step_out_of_reach(cash, rnd)
        if stalled is None:
            return False
        step, cost, due = stalled
        if step.get("hold_behind"):
            # The build says this step's cash is not to be spent on the steps
            # behind it (see the docstring of hold_behind_note below).
            self.hold_behind_note(step, cost, due)
            return False
        tries = 0
        for j in range(self.idx + 1, len(self.plan)):
            st = self.plan[j]
            if st.get("do") not in ("place", "upgrade"):
                continue
            if st.get("round") and rnd < st["round"]:
                continue
            if self._waits_for_set_aside_place(st):
                continue
            standing = st.get("id") in self.g.towers
            if (st["do"] == "upgrade") != standing or (st["do"] == "place" and self.at_tower_cap()):
                continue
            if st["do"] == "upgrade" and self._earlier_upgrade_open(j, st.get("id")):
                continue        # the tower's earlier upgrade steps come first
            pending = self._pending_clear_before(j) if st["do"] == "place" else None
            if pending is not None:
                # the obstacle over this placement's ground comes first
                j, st, price = pending
            else:
                try:
                    price = self._first_step_cost(st)
                except Exception:       # a step the executor cannot price is left to the plan
                    continue
            if price is None or price > cash:
                continue
            if self._meanwhile_delays_stalled(cost, cash, price, due, rnd):
                continue        # it would cost the stalled step the round after its due one
            with self.why("plan", f"plan step {j} while step {self.idx} is out of reach",
                          step_idx=j, step=dict(st)):
                r = self.try_step(st, cash, rnd)
            if r in ("bought", "progress"):
                log.warning("plan step %d %s ($%d) cannot be paid before round %d from $%d and the income "
                            "until then - plan step %d %s ($%d) is bought meanwhile",
                            self.idx, step, cost, due, cash, j, st, price)
                return True
            tries += 1
            if tries >= self.BEHIND_TRIES:
                break
        return False

    # A meanwhile purchase may not push the stalled step past this many rounds
    # after the round it missed (_meanwhile_delays_stalled)
    MEANWHILE_GRACE_ROUNDS = 1

    def _meanwhile_delays_stalled(self, cost, cash, price, due, rnd):
        """Would buying a later step for `price` now cost the stalled step
        (`cost`, out of reach before round `due`) the round after that one?
        True when `cash` and the income until round due + MEANWHILE_GRACE_ROUNDS
        pay the stalled step, but `cash - price` and the same income do not.
        False when the income is unknown (reinforce.payable_by None) or the
        stalled step is out of reach that round as well: then nothing is lost
        by buying meanwhile, and the rule stands as before.

        Party Parade Impoppable (2026-12-13, case 20261213_222231, lost round
        92): the plan waited on snpc's Cripple MOAB (5-2-0, $38,400). During
        round 88 the bank held $35,147 of it - the step was out of reach only
        for the round being played - and the meanwhile rule spent $30,000 on
        pe1's Primary Expertise behind it. The Cripple MOAB was never bought:
        the blimp ramp took each later round's cash, and round 92's BFBs leaked
        with $14,949 in hand. A step the bank pays in a round is worth waiting
        that round for; a cheap step behind it, which does not move it, is
        still bought."""
        if due is None or rnd is None:
            return False
        later = due + self.MEANWHILE_GRACE_ROUNDS
        if RF.payable_by(self, cost, cash, later, rnd) is not True:
            return False
        return RF.payable_by(self, cost, cash - price, later, rnd) is False

    def hold_behind_note(self, step, cost, due):
        """Log once per step that a `hold_behind: true` step keeps its cash.

        A plan step marked `hold_behind: true` is never passed over by
        buy_plan_step_behind: while it waits for cash, nothing behind it is
        bought "meanwhile". The step's round needs every dollar of the
        income before it, and the live model's look-ahead cannot tell.

        Dark Dungeons Impoppable (2026-12-14, case 20261214_065622, round 40
        lost for the twelfth time): while nm's Flash Bomb waited at rounds
        33-34, $2,300 went to steps 37-52 meanwhile (n3, d4 0-2-3, bm1, d5),
        and the Sticky Bomb meant for the round-40 MOAB was never bought."""
        key = ("hold_behind", self.idx)
        noted = getattr(self, "noted", None)
        if noted is not None:
            if key in noted:
                return
            noted.add(key)
        log.info("plan step %d %s ($%d) holds the cash for round %d: hold_behind, nothing behind it "
                 "is bought meanwhile", self.idx, step, cost, due)

    def _earlier_upgrade_open(self, j, tid):
        """Is there an upgrade step for tower `tid` between the plan's
        current step and step j (the current step included) that the tower
        has not reached yet and can still move toward (_next_path)? Then a
        later step for the same tower is not bought ahead of it.

        A step the tower has already passed, or one it can no longer reach,
        does not hold the later ones back: only a step the plan will still
        buy keeps its place in the tower's order."""
        p = self.g.towers.get(tid) if tid else None
        if p is None:
            return False
        for k in range(self.idx, j):
            st = self.plan[k]
            if st.get("do") != "upgrade" or st.get("id") != tid:
                continue
            target = parse_cross(st["to"])
            if all(c >= t for c, t in zip(p.tiers, target)):
                continue        # already there
            if self._next_path(p, target) is not None:
                return True
        return False

    def _pending_clear_before(self, j):
        """(index, step, price) of the first `do: clear` step between the
        plan's current step and step j whose obstacle still stands and may
        still be bought (_try_clear would neither call it done nor skip it);
        None when there is none. Clear steps whose obstacle the map does not
        have, or that failed their tries, are passed over as _try_clear
        passes them."""
        for k in range(self.idx, j):
            st = self.plan[k]
            if st.get("do") != "clear":
                continue
            r = self._named_obstacle(st.get("obstacle"))
            if r is None or not r.get("frac") or r["id"] in self.removed:
                continue
            if self.removal_fails.get(r["id"], 0) >= self._removal_tries(r):
                continue
            return k, st, r["cost"]
        return None

    def plan_exhausted(self):
        """True once the last tick found nothing left in the plan or fill."""
        return getattr(self, "waiting", None) == PLAN_EXHAUSTED

    def _set_aside_blocked(self, st):
        """Put plan step st aside (self.deferred, retried every tick) when
        waiting on it would strand cash; returns True when it did.

        Two kinds of mode cannot afford to wait on a step that more cash will
        not unblock:
        - no income (Deflation, `buy_all_upfront`): every dollar must be spent
          before the first round - Cracked Deflation started round 31 with
          $14,060 unspent behind an exit spike that had nowhere to go;
        - continuous sends (Apopalypse, `continuous`): the bloons never stop
          for the plan - Polyphemus (2026-10-27) waited on `su1 -> 3-0-2`
          (the click had no effect) and then on an exit spike with 8 refused
          spots while $2k grew to $15k, and lost 285 lives in one wave.
        A step with no legal spot ("spot") is set aside in both, and so is a
        step on a tower or researched spot under a shut pane ("pane": Covered
        Garden's glass opens over one garden quarter per round, so the step
        can go through only every fourth round); an upgrade
        whose click did nothing ("noeffect") or whose price could not be read
        ("unread") only while rounds keep coming, where one attempt is all
        the time there is (Game.upgrade already holds such a retry back for
        30 s and more).

        Rounds keep coming in every mode the bot plays, not just Apopalypse:
        it starts each round as soon as the last one ends (holding Play only
        briefly, Match._hold_round), so a step stuck on something
        more cash will not fix strands cash there too. Spillway Medium
        (2026-11-03) waited on "sb3 -> 2-0-4 (unread)" in round 38 with
        $2,013 in hand, and two rounds later a MOAB its own blimp check had
        called short went through. So the rule now holds
        everywhere except no-income modes, which buy everything before round
        one and only need the "spot" case.

        A set-aside placement's later steps for the same tower stay in the
        plan, at their own places: when the plan reaches one while the tower
        is still not placed, it is set aside too (_waits_for_set_aside_place)
        rather than skipped for good (no such tower yet), and tick() tries a
        tower's set-aside steps one at a time, in plan order.

        They used to be taken out of the plan at once and tried every tick
        side by side. Alpine Run CHIMPS (2026-11-07 07:48): v1's spot was
        refused, "v1 -> 0-2-0" and "v1 -> 4-2-0" (plan step 20) went aside
        with it, and once v1 stood the 4-2-0 step bought Bigger Radius,
        Jungle Drums and Primary Training ($2,915) while 0-2-0 waited for
        Radar Scanner - all ahead of plan step 15, r1's MOAR Glaives, which
        was bought only by the blimp check in round 36; round 40's MOAB
        leaked."""
        reason = self.g.fail_reason
        if self.rules.get("buy_all_upfront"):
            blocking = ("spot", "pane")
        else:
            blocking = ("spot", "noeffect", "unread", "pane")
        if reason not in blocking:
            return False
        if reason == "noeffect" and self._keep_waiting(st):
            return False
        log.info("plan step %d %s is blocked (%s) - set aside, the plan goes on", self.idx, st, reason)
        self.deferred.append(st)
        self.idx += 1
        return True

    def _waits_for_set_aside_place(self, st):
        """True when plan step st works on a tower (its `id`) that does not
        stand yet because its placement is in self.deferred: st then waits
        behind that placement instead of being skipped (see
        _set_aside_blocked)."""
        tid = st.get("id")
        if not tid or st.get("do") == "place":
            return False
        if not any(d.get("do") == "place" and d.get("id") == tid for d in self.deferred):
            return False
        return tid not in self.g.towers

    # One-life games give a standing plan tower's upgrade this many clicks that
    # did nothing, on separate ticks, before it is set aside.
    NOEFFECT_TRIES_ONE_LIFE = 3

    def _keep_waiting(self, st):
        """Should the plan keep waiting on upgrade step st although its click
        had no effect? Only in one-life games (Impoppable, CHIMPS) and only
        for a tower of the plan that stands:
          * a village step that buys the discount or the Monkey Intelligence
            Bureau (VILLAGE_KEYSTONES) is never set aside;
          * any other is set aside after NOEFFECT_TRIES_ONE_LIFE clicks that
            did nothing, on separate ticks. Each try re-reads the panel and
            corrects the tower's tiers from its prices first (Game._upgrade
            -> Game._resync_tiers), so a miscounted tier cannot fail twice.
        Castle Revenge Impoppable (2026-11-04): "upgrade v1 path 3 not bought
        (panel [1800,300,600], cash 766)", and the next tick set "v1 to 2-0-2"
        aside after that one click. The discount was never bought, and the
        game was lost at round 78."""
        if not self.rules.get("one_life") or st.get("do") != "upgrade" or not st.get("to"):
            return False
        p = self.g.towers.get(st.get("id"))
        if p is None or p.kind == "hero":
            return False
        try:
            target = parse_cross(st["to"])
        except (KeyError, ValueError):
            return False
        if p.kind == "village":
            buys = [VILLAGE_KEYSTONES[k] for k in VILLAGE_KEYSTONES
                    if target[k[0] - 1] >= k[1] > p.tiers[k[0] - 1]]
            if buys:
                if ("keystone", self.idx) not in self._notes():
                    self._notes().add(("keystone", self.idx))
                    log.warning("plan step %d %s: the click had no effect, but %s is never set aside "
                                "in a one-life game - trying again", self.idx, st, buys[0])
                return True
        key = (p.tid, st["to"])
        ticks = self.__dict__.setdefault("noeffect_ticks", {}).setdefault(key, set())
        ticks.add(getattr(self, "tick_no", 0))
        nxt = self._next_path(p, target)
        clicks = self._noeffect_clicks(p.tid, nxt[0]) if nxt else None
        tries = len(ticks) if clicks is None else min(clicks, len(ticks))
        if tries < self.NOEFFECT_TRIES_ONE_LIFE:
            if ("noeffect", key, tries) not in self._notes():     # once per try, not per tick
                self._notes().add(("noeffect", key, tries))
                log.info("plan step %d %s: click without effect %d of %d - kept in the plan", self.idx,
                         st, tries, self.NOEFFECT_TRIES_ONE_LIFE)
            return True
        return False

    def _notes(self):
        """The set of things already logged once (shared with the threat checks)."""
        if not hasattr(self, "noted"):
            self.noted = set()
        return self.noted
