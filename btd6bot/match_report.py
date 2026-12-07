"""The round forecast, the HUD and the journal of rounds and leaks."""
from . import hudstate
from . import journal
from . import reinforce as R
from . import threats as TH
from .forecast import CRISIS_MARGIN
from .forecast import lowest
from .match_support import log


class MatchReportMixin:
    def _crisis_margin(self, towers, rnd):
        """(margin, crisis, leak) for round rnd: the damage model's margin,
        whether that makes it a crisis round, and the lives the model expects
        the round to cost when it is rated under 1 (forecast.lethal_leak; a
        forecast without that method - test fakes - is judged by the margin
        alone). The lives left weigh in: Pat's Pond ABR (2026-11-05) lost
        all 74 lives to round 54, rated 0.58, with $15,243 idle."""
        margin = self.forecast.margin(towers, rnd)
        lethal = getattr(self.forecast, "lethal_leak", None)
        if lethal is None:
            return margin, self.forecast.is_crisis(margin), None
        leak = lethal(towers, rnd, margin)
        lives = getattr(getattr(self, "_lives", None), "confirmed", None)
        return margin, self.forecast.is_crisis(margin, lives, leak), leak

    def _forecast_round(self, rnd):
        """Ask the damage model about the round that just started; a round it
        expects to leak becomes a crisis round (see forecast.py), and a
        weak look-ahead (this round and the next three) starts reinforcing."""
        towers = list(self.g.towers.values())
        margin, crisis, leak = self._crisis_margin(towers, rnd)
        if margin is None:
            return None
        self._margins[rnd] = margin       # for the journal's round snapshot
        if crisis:
            self._crisis_round = rnd
            cost = "" if leak is None or margin < CRISIS_MARGIN else \
                f" and expected to cost {leak:.0f} of the {self._lives.confirmed} lives left"
            log.warning("round %d: the damage model rates the defence %.2f%s - crisis round: "
                        "abilities as soon as bloons are out, no saving up", rnd, margin, cost)
        else:
            log.info("round %d: the damage model rates the defence %.2f", rnd, margin)
        end = self.ex.rules.get("end_round", 80)
        ahead = self._rate_ahead(towers, R.lookahead_rounds(rnd, end))
        self._weak_round = None
        if ahead is not None and ahead[0] < R.WEAK_MARGIN:
            self._weak_round = rnd
            log.warning("rounds %d-%d: the damage model rates round %d at %.2f - reinforcing where it "
                        "helps most", rnd, min(rnd + R.LOOKAHEAD - 1, end), ahead[1], ahead[0])
        return margin

    def _rate_ahead(self, towers, rounds):
        """(lowest margin, its round) over the look-ahead `rounds`, as
        forecast.worst. The model rates every one of them on the way to the
        lowest, so each round's margin goes to the big HUD at no extra cost
        (hudstate.py). A forecast without per-round margins (test fakes) is
        asked for the worst alone."""
        rate_each = getattr(self.forecast, "margins", None)
        if rate_each is None:
            return self.forecast.worst(towers, rounds)
        rated = rate_each(towers, rounds)
        if rated:
            hudstate.update(force=True, margins=[[r, round(m, 3)] for r, m in sorted(rated.items())],
                            weak=R.WEAK_MARGIN, crisis=CRISIS_MARGIN)
        return lowest(rated)

    def _hud_update(self, cash, rnd):
        """The match as the big HUD shows it (hudstate.py): built only when a
        write is due, at most once a second. Observe only."""
        if not hudstate.due():
            return
        try:
            towers = list(self.g.towers.values())
            # Sanctuary: a planned spot rides its platform (Executor._at_now),
            # so the ghost is drawn where the bot will click
            carry = getattr(self.ex, "_at_now", None)
            plan = hudstate.plan_ahead(getattr(self.ex, "plan", None) or [], getattr(self.ex, "idx", 0),
                                       carry=carry)
            kinds = {p.kind for p in towers} | {s["kind"] for s in plan if s.get("kind")}
            new = kinds - set(self._hud_sizes)
            if new:      # looked up once per kind; None for a kind the game data lacks
                found = hudstate.tower_sizes(new)
                self._hud_sizes.update({k: found.get(k) for k in new})
            goal = getattr(self.ex, "save_goal", None)
            # Covered Garden: the round whose pane the screen shows open. The
            # bot's round lags it by one between rounds, and the HUD's green
            # ground followed the stale round (owner, 2026-11-12).
            pane_round = self.ex._pane_round() if hasattr(self.ex, "_pane_round") else None
            # The ground as the bot's placement judges it (Executor._legal_cells):
            # the round (One Two Tree's opened plots, Erosion's melts), the
            # platforms' pose (Sanctuary) and the phase horizon (Erosion's
            # ground need only last the phase). The field layer drew the
            # whole-game ground without them (audit 2026-11-12).
            now_round = self.ex._ground_round() if hasattr(self.ex, "_ground_round") else None
            pose_round = self.ex._pose_round() if hasattr(self.ex, "_pose_round") else None
            hudstate.update(round=rnd, cash=cash, lives=self._lives.confirmed, pane_round=pane_round,
                            now_round=now_round, pose_round=pose_round,
                            ground_horizon=getattr(self.ex, "ground_horizon", None),
                            waiting=getattr(self.ex, "waiting", None),
                            save_goal=list(goal) if goal else None, plan=plan,
                            towers=[[p.tid, p.kind, p.crosspath, round(p.x, 4), round(p.y, 4)] for p in towers],
                            sizes=self._hud_sizes)
        except Exception:
            log.exception("HUD state update failed - carrying on")

    # -- the game journal (journal.py): observe only ---------------------------------
    def _round_set(self):
        return getattr(self.ex, "round_set", None) or TH.set_for_mode(getattr(self.ex, "mode", None))

    def _journal_round(self, rnd, cash, lives=None, reset=False, setup=False):
        """Snapshot of the round that just started: cash, lives, the lives
        lost in the round just played, the model's margin, what the plan
        waits on and every tower with its crosspath, cash spent and pop
        count - the last one read from its panel (Game._read_pops), or None
        when none has been read. A count is only as fresh as the last time
        its panel was opened (a purchase): with the round it is journaled
        in, it lets the damage model's per-tower credit be checked against
        the game (tools/late_calibration.py)."""
        try:
            last_depth = self.depths[-1] if getattr(self, "depths", None) else None
            # `lives` is the tracker's confirmed count; a raw HUD read that
            # disagrees with it (an OCR misread such as 1001 for 100) is kept
            # beside it as `lives_read`, so the journal never shows a misread
            # as the game's state
            confirmed = self._lives.confirmed
            fields = dict(rnd=rnd, cash=cash, lives=lives if confirmed is None else confirmed,
                          lives_lost_round=self._round_lost, margin=self._margins.get(rnd),
                          crisis=self._in_crisis(rnd),
                          depth=last_depth.get("deepest") if last_depth else None,
                          waiting=getattr(self.ex, "waiting", None),
                          towers=[[p.tid, p.kind, p.crosspath, p.spent, getattr(p, "pops", None)]
                                  for p in self.g.towers.values()],
                          pop_deltas=self._pop_deltas(rnd))
            if lives is not None and confirmed is not None and lives != confirmed:
                fields["lives_read"] = lives
            if reset:
                fields["reset"] = True
            if setup:
                fields["setup"] = True
            self._round_lost = 0
            journal.current().round(**fields)
        except Exception:
            log.exception("journal round snapshot failed - carrying on")

    def _journal_leak(self, rnd, lost, lives_after, inferred=False):
        """A leak, tied to what the round brings: its bloon groups with their
        share of the round's RBE, the properties nothing on the map pops,
        and the blimp check of a blimp round. Each piece may fail alone."""
        fields = {"rnd": rnd, "lost": lost, "lives_after": lives_after,
                  "margin": self._margins.get(rnd), "inferred": inferred}
        self._leak_rounds.add(rnd)
        if rnd is not None:
            rset = self._round_set()
            try:
                groups = []
                for g in TH.round_groups(rset, rnd):
                    count = g.get("count", 1)
                    fortified = bool(g.get("fortified"))
                    groups.append({"bloon": g["bloon"], "count": count, "camo": bool(g.get("camo")),
                                   "regrow": bool(g.get("regrow")), "fortified": fortified,
                                   "rbe": count * TH.rbe(g["bloon"], fortified),
                                   "blimp_hp": count * TH.blimp_hp(g["bloon"], fortified)})
                total = sum(g["rbe"] for g in groups) or 1
                for g in groups:
                    g["share"] = round(g["rbe"] / total, 3)
                fields["groups"] = groups
            except Exception as e:
                fields["groups_error"] = repr(e)
            try:
                fields["uncovered"] = sorted(TH.sig_name(s) for s in TH.round_signatures(rset, rnd)
                                             if not self.ex._covers(s)[0])
            except Exception as e:
                fields["uncovered_error"] = repr(e)
            try:
                load = self.ex.blimp_load(rnd)
                if load:
                    fields["blimp_ratio"] = round(self.ex.blimp_ratio(load), 3)
            except Exception as e:
                fields["blimp_error"] = repr(e)
        try:
            journal.current().leak(**fields)
        except Exception:
            log.exception("journal leak failed - carrying on")
