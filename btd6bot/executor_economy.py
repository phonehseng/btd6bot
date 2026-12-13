"""Income and the damage model's reading of the board: cash by a round, margin now, the weakest
round ahead."""
from . import reinforce as RF
from . import threats as TH
from .strategy_tables import log


class EconomyMixin:
    def _cash_by(self, due_round, rnd):
        """Cash expected in hand at the start of due_round: the cash seen now
        plus the income of the rounds in between, of which only 1/LEAD_MARGIN
        is counted (as in _lead_rounds)."""
        return self.cash_seen + self.income_until(due_round, rnd)

    def round_income(self, r):
        """Cash round r is counted on to bring: the round set's cash times
        income_mult, plus what the board pays besides pops
        (economy.board_income under this mode's rules: Benjamin's Cyber
        Cash at his estimated level in round r, farms, Merchantmen). The
        board is taken as it stands now; the hero's level is the estimate
        only (never a panel read, which would click). Nothing extra in
        CHIMPS and Deflation."""
        cash = TH.round_cash(self.round_set, r) * self.income_mult
        towers = list(getattr(getattr(self, "g", None), "towers", {}).values())
        if not towers:
            return cash
        from .economy import board_income
        hero = getattr(self.g, "hero", None) if any(t.kind == "hero" for t in towers) else None
        level = self._hero_level_estimate(r) if hero else None
        try:
            return cash + board_income(towers, getattr(self, "rules", None), hero, level)
        except Exception:        # never let a projection end a game
            log.exception("board income failed - counting the round's own cash only")
            return cash

    def _hero_level_estimate(self, rnd):
        """The placed hero's level in round rnd by the estimate alone (the
        estimate branch of _hero_level_now), or None."""
        from .abilities import estimate_hero_level, hero_xp_multiplier
        from .match import xp_knowledge
        placed = getattr(getattr(self, "abil", None), "hero_round", None) or getattr(self, "hero_round", None)
        if placed is None or rnd is None:
            return None
        factor = hero_xp_multiplier(getattr(getattr(self, "m", None), "name", None),
                                    xp_knowledge(getattr(self, "account", None), getattr(self, "rules", None)))
        return estimate_hero_level(getattr(self.g, "hero", None), placed, rnd, factor)

    def income_until(self, due_round, rnd):
        """The income counted on between round rnd and the start of due_round:
        the round set's cash for those rounds, times income_mult, of which
        only 1/LEAD_MARGIN is counted (as in _cash_by). 0 when it cannot be
        known. Reinforce.py asks this how much of a held amount income can
        rebuild in time (reinforce.release)."""
        if rnd is None or due_round is None or due_round <= rnd:
            return 0.0
        if not hasattr(self, "round_set"):
            if not TH.available() or not hasattr(self, "mode"):
                return 0.0
            self._init_threats()
        income = sum(self.round_income(r) for r in range(rnd, due_round))
        return income / self.LEAD_MARGIN

    # -- the damage model's view, for the executor's own decisions -------------------
    def _forecast(self):
        """The damage model (forecast.RoundForecast) for this map and mode, or
        None. Match keeps its own for reinforcing; the executor builds the
        same one on first use (the map's track loads once), unless one was
        handed to it as self.forecast."""
        fc = getattr(self, "forecast", None)
        if fc is None:
            name = getattr(getattr(self, "m", None), "name", None)
            if not name:
                return None
            from .forecast import RoundForecast
            from .match import xp_knowledge
            fc = RoundForecast(name, getattr(self, "mode", None), getattr(self.m, "sight", None),
                               (getattr(self.m, "sight_height", None), getattr(self.m, "ground_height", None)),
                               hero=getattr(getattr(self, "g", None), "hero", None),
                               knowledge=xp_knowledge(getattr(self, "account", None), getattr(self, "rules", None)))
            self.forecast = fc
        return fc

    def _board_key(self):
        """What the forecast's answers depend on: every tower, its tiers, its
        spot and its placement round.

        Kind and tiers alone kept a rating after the board changed under it:
        Sanctuary's platforms carry towers to new spots, and a Glacial Trail
        tower sold and bought again in the same spot freezes on its new
        placement round (dynamic-map audit 2026-11-12, item 19)."""
        return tuple(sorted((p.tid, p.kind, tuple(p.tiers), p.x, p.y, getattr(p, "placed_round", None))
                            for p in self.g.towers.values()))

    def _rated(self, what, rnd, rate):
        """rate(forecast, towers), cached per round and board (one rating of a
        round takes about 70 ms, and tick() runs many times a round)."""
        fc = self._forecast()
        if fc is None or rnd is None:
            return None
        cache = getattr(self, "_rated_cache", None)
        if cache is None:
            cache = self._rated_cache = {}
        key = (rnd, self._board_key())
        if what not in cache or cache[what][0] != key:
            try:
                value = rate(fc, list(self.g.towers.values()))
            except Exception:    # a forecast must never cost a game
                log.exception("forecast for %s failed", what)
                value = None
            cache[what] = (key, value)
        return cache[what][1]

    def margin_now(self, rnd):
        """The lower of the damage model's margins for round rnd (the round
        being played) and the next one, or None when it cannot rate them."""
        end = (getattr(self, "rules", None) or {}).get("end_round", 80)
        rounds = [r for r in (rnd, (rnd or 0) + 1) if r <= end]
        worst = self._rated("now", rnd, lambda fc, towers: fc.worst(towers, rounds))
        return None if worst is None else worst[0]

    def margin_this_round(self, rnd):
        """The damage model's margin for round rnd alone (margin_now also
        rates the next round), or None when it cannot rate it."""
        worst = self._rated("this", rnd, lambda fc, towers: fc.worst(towers, [rnd]))
        return None if worst is None else worst[0]

    def lookahead_worst(self, rnd):
        """(margin, round) for the weakest round of reinforce.py's look-ahead
        (rnd and the rounds after it), or None."""
        end = (getattr(self, "rules", None) or {}).get("end_round", 80)
        rounds = RF.lookahead_rounds(rnd, end)
        return self._rated("ahead", rnd, lambda fc, towers: fc.worst(towers, rounds))

    def first_lost_round(self, rnd):
        """(margin, round) for the first round of reinforce.py's look-ahead
        (rnd and the rounds after it) that the damage model rates under 1 -
        a round that leaks at full strength, and with one life the round
        the game ends in - or None when none is, or it cannot be rated.

        lookahead_worst names the weakest round, which can come after
        others that already end the game: Workshop Impoppable (2026-12-10,
        case 20261210_232732) waited on sp3 5-0-2 ($150,000) from round 75
        because income could pay it before the weakest round, round 96,
        while rounds 84, 85, 87 and 92 were each rated under 1 on the way.
        Plan_step_out_of_reach asks this for a step that has waited long."""
        end = (getattr(self, "rules", None) or {}).get("end_round", 80)
        rounds = RF.lookahead_rounds(rnd, end)

        def first(fc, towers):
            margins = fc.margins(towers, rounds) or {}
            return next(((margins[r], r) for r in sorted(margins)
                         if margins[r] is not None and margins[r] < 1.0), None)
        return self._rated("first_lost", rnd, first)

    def near_worst(self, rnd, horizon):
        """(margin, round) for the weakest of rounds rnd..rnd+horizon of
        reinforce.py's look-ahead, or None.

        lookahead_worst names the weakest round of the whole look-ahead,
        which may lie past a rule's horizon while a nearer round is weak too:
        Quad Impoppable (2026-11-12 00:13, loss case 20261112_001344) rated
        round 63's ceramic rush 0.59 and round 70 0.46; plan_first_yields
        looked only at round 70, nine rounds off, and kept $7,167 for the
        Ground Zero ac1 2-4-0 ($19,200) while round 63 took the life."""
        end = (getattr(self, "rules", None) or {}).get("end_round", 80)
        rounds = [r for r in RF.lookahead_rounds(rnd, end) if r - rnd <= horizon]
        if not rounds:
            return None
        return self._rated(("near", horizon), rnd, lambda fc, towers: fc.worst(towers, rounds))

    def weak_now(self, rnd):
        """Is the round being played (or the next one) in danger? True when
        the damage model rates either under reinforce.WEAK_MARGIN, or the
        blimp check rates the defence under RAMP_OK for a blimp round among
        them. Cash is then not held for anything further away than
        FAR_ROUNDS (_threat_tick) or for a dearer purchase (reinforce.py)."""
        m = self.margin_now(rnd)
        if m is not None and m < RF.WEAK_MARGIN:
            return True
        try:
            ramp = self._ramp_due(rnd)
        except Exception:     # the blimp check is optional here
            ramp = None
        return bool(ramp and ramp[0] <= rnd + 1 and ramp[2] < self.ramp_bar(ramp[1]))
