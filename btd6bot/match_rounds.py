"""Round bookkeeping: stuck-round reports, round length, in-round powers, the pre-round routine."""
import time

from . import clicktime as CT
from .match_support import IN_ROUND_POWERS_AFTER
from .match_support import IN_ROUND_POWERS_UNTIL
from .match_support import log


class MatchRoundsMixin:
    # no round change for this long while the game runs: say what the
    # round reader sees (at most once a STUCK_REPORT_EVERY)
    STUCK_ROUND_S = 45.0
    STUCK_REPORT_EVERY = 60.0

    def _report_stuck_round(self, f, rnd, last_round, now):
        """Log the round reader's raw texts and save the counter's crops when
        the tracked round has not changed for STUCK_ROUND_S while a round is
        being played. Water Park Impoppable (2026-11-11 02:26-02:28): the
        tracked round stayed 88 for 79 s while the game played on to round
        91 and lost, the counter in plain view (owner), and nothing showed
        what the reader saw. Evidence only: it changes no decision."""
        if not self._in_round or last_round is None:
            return
        if rnd is not None and rnd != last_round:
            return      # the reader sees a new round: a long round ending, not a stuck reader
        if now - self._t_round_change < self.STUCK_ROUND_S:
            return
        if now - getattr(self, "_t_stuck_report", float("-inf")) < self.STUCK_REPORT_EVERY:
            return
        self._t_stuck_report = now
        texts = getattr(self.g.hud, "last_round_texts", None)
        log.warning("round %s unchanged for %.0f s while the game runs: the reader returns %s "
                    "(raw texts %s)", last_round, now - self._t_round_change, rnd, texts)
        try:
            from .vision import crop, save
            stamp = time.strftime("%Y%m%d_%H%M%S")
            for name in ("round", "round_shifted"):
                save(crop(f, self.g.hud.layout[name]), f"logs/round_stuck_{stamp}_{name}.png")
            save(f, f"logs/round_stuck_{stamp}_frame.png")
        except Exception:
            log.exception("saving the stuck round's crops failed")

    # the round reader returns nothing for this long: the bot moves the round
    # on by itself when a round ends (_infer_round)
    ROUND_UNREAD_S = 8.0
    # ... or, with no round end seen (Auto Start chains the rounds), when this
    # many measured round lengths (or ROUND_INFER_DEFAULT_S) have gone by
    ROUND_INFER_LENGTHS = 2.0
    ROUND_INFER_DEFAULT_S = 60.0
    ROUND_MIN_RUN_S = 2.0

    def _note_round_read(self, rnd, now):
        """Remember when the round reader last returned a round."""
        if rnd is not None:
            self._t_round_read = now

    def _note_round_end(self, was_in_round, button, now):
        """Remember when a running round ended: Play went from running to lit,
        the round having run ROUND_MIN_RUN_S (not a flicker right after Play)."""
        live_from = getattr(self, "_live_from", None)
        if (was_in_round and button == "play_idle" and live_from is not None
                and now - live_from >= self.ROUND_MIN_RUN_S):
            self._t_round_end = now

    def _infer_round(self, rnd, last_round, now):
        """The round to track when the reader has gone blind, else `rnd`.

        Erosion Impoppable (2026-12-13 13:19, loss case 20261213_132129): the
        counter read '35/1001' (Hud._total_before_phantom) and the tracked
        round stayed 32 for 67 s while the game played rounds 33-36. Steps
        waiting for round-35 ground came late, the bot spent ~$11k in one
        burst at the reset to 37 and lost round 40 to the MOAB. A blind
        reader no longer freezes the round: after ROUND_UNREAD_S without a
        read, a round that ends (Play lit again) counts as one round on; with
        no such end (Auto Start), ROUND_INFER_LENGTHS round lengths do. The
        inferred round goes through the usual one-step change, and a real
        read corrects it (one or two on, or RoundVotes for anything else)."""
        if rnd is not None or last_round is None:
            return rnd
        since_read = now - getattr(self, "_t_round_read", now)
        if since_read < self.ROUND_UNREAD_S:
            return rnd
        changed = self._t_round_change
        if getattr(self, "_t_round_end", float("-inf")) > changed:
            log.warning("round reader blind for %.0f s (raw texts %s): a round ended - round %d inferred",
                        since_read, getattr(self.g.hud, "last_round_texts", None), last_round + 1)
            return last_round + 1
        length = getattr(self.ex, "round_seconds", None) or self.ROUND_INFER_DEFAULT_S
        if self._in_round and now - changed > self.ROUND_INFER_LENGTHS * length:
            log.warning("round reader blind for %.0f s (raw texts %s): %.0f s since round %d - round %d inferred",
                        since_read, getattr(self.g.hud, "last_round_texts", None),
                        now - changed, last_round, last_round + 1)
            return last_round + 1
        return rnd

    # rounds longer than this are not the game's pace (a pause, a popup,
    # a round the bot held back) and are left out of the measured length
    ROUND_LENGTH_MAX_S = 30.0

    def _note_round_length(self, seconds, rounds):
        """Under a click budget (clicktime.time_limited) keep the measured
        length of a round in ex.round_seconds - a running mean of the time
        between round changes, per round - for the seconds a purchase has
        before the round it is for (clicktime.time_left)."""
        if not CT.time_limited(self.ex) or rounds <= 0:
            return
        per = seconds / rounds
        if not 0.5 <= per <= self.ROUND_LENGTH_MAX_S:
            return
        old = getattr(self.ex, "round_seconds", None)
        self.ex.round_seconds = per if not old else (1 - CT.LEARN) * old + CT.LEARN * per

    def _in_round_powers_due(self, now, rnd, dropped):
        """Time for the once-a-game Powers run (powers.InGameExtras, phase
        "round")? The instant Powers are greyed out before round 1, so they
        are used in a running round: the second round this game plays (the
        first one's bloons have shown the defence holds), IN_ROUND_POWERS_AFTER
        seconds after it began (its bloons are on screen) and before
        IN_ROUND_POWERS_UNTIL (the round is still running), with no lives
        lost this pass and no crisis forecast. The panel covers the tower
        list for its few seconds; nothing is bought meanwhile."""
        ex = self.extras
        if ex is None or not getattr(ex, "wants_in_round", lambda: False)():
            return False
        if not self._in_round or dropped or rnd is None or self._in_crisis(rnd):
            return False
        first = getattr(self, "_first_round", None)
        if first is None:
            self._first_round = rnd             # the round was not read at Play: the first one read
            return False
        if rnd < first + 1:
            return False
        since = now - self._t_round_change
        return IN_ROUND_POWERS_AFTER <= since <= IN_ROUND_POWERS_UNTIL

    def _note_round_live(self, now):
        """Tell the executor when the round being played started
        (Executor.round_live_at, read by Executor._round_age for `do:
        ability` steps that fire only in a round's first seconds): the
        later of Play going live and the round counter turning. With Auto
        Start the rounds chain and only the counter turns; with a pressed
        Play the counter may already have turned when the last round ended.
        None between rounds."""
        if not self._in_round:
            self._live_from = None
            self.ex.round_live_at = None
            return
        if self._live_from is None:
            self._live_from = now
        self.ex.round_live_at = max(self._live_from, self._t_round_change)

    def _achievement_extras(self, phase="pre"):
        """Use Powers / place Instas for their achievements
        (powers.InGameExtras; the runner only passes one for a sure
        Easy/Medium game while a card wants it). phase "pre": before the
        first Play, nothing leaks meanwhile (Instas; Powers only when they
        do not wait for a round). phase "round": the Powers, once, in an
        early round (_in_round_powers_due). Any failure is logged and the
        game goes on as usual."""
        if self.extras is None:
            return
        if phase == "pre" and not getattr(self.extras, "wants_pre_round", lambda: True)():
            return
        try:
            if phase == "round":
                res = self.extras.run(self.g, self.menus, self.m, self._exclude(), phase="round")
                self.stats["achievement_powers_in_round"] = res
            else:
                res = self.extras.run(self.g, self.menus, self.m, self._exclude())
                self.stats["achievement_extras"] = res
            self._block_extras(res)
        except Exception:
            log.exception("achievement: powers/instas failed - carrying on")
            try:
                self.g.close_panels()
            except Exception:
                pass

    def _block_extras(self, res):
        """An Insta or a placed Power stands where powers.InGameExtras put it
        (res["placed_at"], window fractions) but is no tower of the plan's:
        keep the plan's towers off those cells for this game (Executor._block,
        the footprint radius it uses for its own towers)."""
        for fx, fy in (res or {}).get("placed_at") or ():
            cx, cy = self.m.frac_to_cell(fx, fy)
            self.ex._block(cx, cy, 3)
            log.info("achievement: cells round %d,%d kept from the plan (an Insta / placed Power)", cx, cy)

    def _pre_round(self):
        """A build's `pre_round:` routine, before the opening build: no
        tower is on the map yet, so clicks on the scenery select nothing.
        Only the Golden Ticket's Candy Falls click sequence exists
        (goldenticket.py). Any failure is logged and the game goes on."""
        spec = (getattr(self.ex, "strat", None) or {}).get("pre_round")
        if not spec:
            return
        try:
            from . import goldenticket
            if spec.get("routine") != goldenticket.ROUTINE:
                log.warning("unknown pre_round routine %r - skipped", spec)
                return
            self.stats["pre_round"] = goldenticket.run_pre_round(spec, self.g, self.menus, self.m)
        except Exception:
            log.exception("pre_round routine failed - carrying on")
            try:
                self.g.close_panels()
            except Exception:
                pass
