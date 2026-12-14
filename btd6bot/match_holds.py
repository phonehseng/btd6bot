"""Holding Play: for a crisis round (spend first), until the track is clear, rebuilding; time limits."""
import time

from . import journal
from . import reinforce as R
from .match_support import CLEAR_CAPPED_ROUNDS
from .match_support import CLEAR_HOLD_MAX_S
from .match_support import CLEAR_LOOKS
from .match_support import CRISIS_HOLD_BUSY_S
from .match_support import CRISIS_HOLD_CASH_RISE
from .match_support import CRISIS_HOLD_IDLE_S
from .match_support import CRISIS_HOLD_MIN_CASH
from .match_support import CRISIS_HOLD_ONE_LIFE_S
from .match_support import CRISIS_HOLD_REBUILD_S
from .match_support import CRISIS_HOLD_S
from .match_support import GAME_HARD_LIMIT_FACTOR
from .match_support import IDLE_SPEND_MIN_CASH
from .match_support import ROUND_STALL_S
from .match_support import WeakBuild
from .match_support import log
from .match_support import too_weak_to_start


class MatchHoldsMixin:
    def _hold_round(self, rnd, cash):
        """Keep the next round from starting while it brings a bloon the defence
        cannot pop and the answer is affordable now (Executor.hold_round; the
        executor bounds the wait, so a failing purchase never stalls a game)."""
        hold = getattr(self.ex, "hold_round", None)
        try:
            if hold and hold(rnd, cash):
                if rnd not in self._threat_holds:      # journaled once a round
                    self._threat_holds.add(rnd)
                    journal.current().event("hold", rnd=rnd, why="threat", cash=cash,
                                            waiting=getattr(self.ex, "waiting", None))
                return True
            return self._hold_for_crisis(rnd, cash)
        except Exception as e:   # the check must never stop the game from going on
            log.warning("hold_round failed: %r", e)
            return False

    @staticmethod
    def spend_floor(weak, crisis):
        """Cash above which idle money is spent while the plan waits.

        Normally IDLE_SPEND_MIN_CASH. In a crisis round whose look-ahead is
        weak it is CRISIS_HOLD_MIN_CASH, the sum Play is already held for,
        and only the damage model's own choice (reinforce.py) spends below
        the normal floor.

        Muddy Puddles Impoppable (2026-11-11 21:35, case
        20261111_213643_MuddyPuddles_impoppable): round 6 got 98% along the
        route, Play was held "spending the $506 first" with round 7 rated
        0.35 - and nothing was even looked at, because $506 was under the
        $800 floor. The hold ended after 4 s and the one life went in
        round 7 with the $506 unspent, while the plan waited for a hero.

        weak: the round being played has a weak look-ahead (reinforce picks).
        crisis: lives are falling, the model rates the round a crisis, or
        Play is being held before one."""
        return CRISIS_HOLD_MIN_CASH if (weak and crisis) else IDLE_SPEND_MIN_CASH

    def _hold_for_crisis(self, rnd, cash):
        """Keep Play waiting while the damage model expects the coming round
        (rnd, or rnd + 1 if the HUD still shows the round just played) to
        leak and the bot is still buying: reinforcing runs during the hold,
        and it ends after CRISIS_HOLD_S, or once CRISIS_HOLD_IDLE_S pass
        without a purchase. Before this the bot started every round the
        moment the last one ended - Spillway Medium (2026-11-03) went into
        round 40 with $2,329 and lost all 150 lives to its first MOAB.

        Cash still coming in counts as activity too: the last round's
        bloons are often still being popped during the hold, and what they
        pay can bring a purchase within reach. Mushroom Grotto Impoppable
        (2026-11-11, case 20261111_111519_MushroomGrotto_impoppable) held Play before round 93 (rated
        0.69) with $47,526; "nothing $47,831 buys helps", the hold ended
        after 4 s idle at $48,520 - by then enough for the $48,000 n2
        2-0-5 that lifted round 93 to 1.45. It was bought 6 s into round 93
        and the game was lost 4 s later. The idle allowance now restarts
        each time cash rises by CRISIS_HOLD_CASH_RISE; CRISIS_HOLD_S still
        caps the hold.

        The cap is CRISIS_HOLD_REBUILD_S while the defence is being rebuilt
        after the map destroyed its ground (_rebuilding). Erosion Deflation
        (2026-11-12, case 20261112_042248_Erosion_deflation): the ice went
        as round 53 began, with all 15 towers; the game refunded $19,000
        and the bot bought one thing every two seconds. Play was held
        before round 54, rated 0.19, and let go after 21 s with $19,062
        unspent - ten purchases into a rebuild of more than a hundred - and
        round 54 took all 200 lives in nine seconds. The idle allowance
        still ends the hold as soon as the buying stops.

        Only when the game's Auto Start is off (the Play button goes idle
        between rounds) and never under continuous sends."""
        if rnd is None or cash is None or self.ex.rules.get("continuous"):
            return False
        now = time.time()
        since = self._crisis_hold.get(rnd)
        if since is None:
            if cash < CRISIS_HOLD_MIN_CASH:
                return False
            towers = list(self.g.towers.values())
            rated = [self._crisis_margin(towers, r) for r in (rnd, rnd + 1)]
            margins = [m for m, _, _ in rated if m is not None]
            if not margins or not any(crisis for _, crisis, _ in rated):
                self._crisis_hold[rnd] = False
                return False
            self._crisis_hold[rnd] = now
            self._crisis_cash = (rnd, cash, None)  # no rise yet; a rise restarts the idle allowance
            self._weak_round = rnd        # reinforce.py picks what to buy during the hold
            self._t_reinforce = 0.0
            log.warning("holding Play: the damage model rates the coming round at %.2f - "
                        "spending the $%d first", min(margins), cash)
            journal.current().event("hold", rnd=rnd, why="crisis", margin=round(min(margins), 3), cash=cash)
            return True
        if since is False:
            return False
        rise = getattr(self, "_crisis_cash", None)
        if rise is None or rise[0] != rnd or cash < rise[1]:
            self._crisis_cash = (rnd, cash, None)           # (round, cash at the last rise, when)
        elif cash >= rise[1] + CRISIS_HOLD_CASH_RISE:
            self._crisis_cash = (rnd, cash, now)            # cash still coming in: wait on
        last_rise = self._crisis_cash[2] or since
        # The usual cap counts from the end of a rebuild seen in this hold,
        # not from the hold's start. Erosion Impoppable (2026-11-12 10:56,
        # loss case 20261112_105806): the ice took 17 towers as round 71
        # began, the rebuild held Play for 98 s, and the moment its last
        # steps were bought or given up the 20 s cap - long past since the
        # hold began - let Play go with $22,040 in hand and round 72 rated
        # 0.11. Reinforce never had a look at the refund; round 72 was lost.
        seen = getattr(self, "_rebuild_seen", None)
        if seen is None or seen[0] != rnd:
            seen = self._rebuild_seen = (rnd, None)
        # A look that ran out of its budget is still choosing, not idle.
        # Enchanted Glade Impoppable (2026-11-12 10:25, loss case
        # 20261112_102751): round 63 rated 0.31 with $17,885 in hand; two
        # looks rated 1 and 7 of 20 purchases before their 6 s ran out, the
        # 4 s idle allowance ended the hold after 16 s, and round 63's 122
        # ceramics took the life while the third look was at 14 of 20.
        busy = getattr(self, "_look_busy", 0.0)
        choosing = now - busy <= CRISIS_HOLD_IDLE_S
        if self._rebuilding():
            self._rebuild_seen = (rnd, now)
            over_cap = now - since > CRISIS_HOLD_REBUILD_S
        else:
            cap = CRISIS_HOLD_BUSY_S if choosing else CRISIS_HOLD_S
            if self.ex.rules.get("one_life"):
                # One life: a leak ends the game, so the hold lasts as long as
                # the buying does (the idle allowance below still ends it).
                # Erosion Impoppable (2026-12-14, loss cases 20261214_012844,
                # _014925, _021001): Play was held before round 63, rated
                # 0.68, the bot bought a step every 4 s, and the 20 s cap let
                # Play go with $12,845 unspent; a yellow child of the first
                # leads leaked at Path4's exit 6 s into the round.
                cap = max(cap, CRISIS_HOLD_ONE_LIFE_S)
            over_cap = now - max(since, seen[1] or since) > cap
        if over_cap or now - max(since, self._last_buy, last_rise, busy) > CRISIS_HOLD_IDLE_S:
            log.info("holding Play over after %.0f s ($%d left)", now - since, cash)
            self._crisis_hold[rnd] = False
            return False
        return True

    def _rebuilding(self):
        """Is the executor still putting back towers the map destroyed
        (Executor.rebuild_pending)? False for an executor without that
        method, and when asking fails: the hold then keeps its usual cap."""
        pending = getattr(self.ex, "rebuild_pending", None)
        try:
            return bool(pending and pending())
        except Exception:
            log.exception("asking the executor about its rebuild failed - carrying on")
            return False

    def _hold_for_clear(self, rnd, f, now):
        """Keep Play waiting, in a one-life game, while bloons of the round
        just sent are still on the track. True while waiting.

        The game lights the Play button again the moment a round's last
        bloon has been sent, not when the round is cleared, and the bot read
        that as "between rounds". Luminous Cove Impoppable (2026-11-06):
        round 98's MOABs were held at half the route when Play sent round
        99's 60 MOABs and 9 DDTs on top of them; the one life went 5 s later
        with $45,718 in the bank. Every round of that game had been sent
        early like this.

        The bloon watch (bloonwatch.py) decides: CLEAR_LOOKS looks in a row
        with no bloon on the route end the wait. A watch that is off or not
        ready never holds, and CLEAR_HOLD_MAX_S bounds the wait, so a
        misreading watch costs seconds, never the game's progress. Other
        modes keep the early send: with lives to spare it saves minutes."""
        rules = self.ex.rules
        if rnd is None or not rules.get("one_life") or rules.get("continuous"):
            return False
        if getattr(self, "_clear_off", False):
            return False
        watch = getattr(self, "watch", None)
        if watch is None or not watch.ready():
            return False
        holds = self._clear_hold
        state = holds.get(rnd)
        if state is False:
            return False
        if state is None:
            state = holds[rnd] = [now, 0]
        if now - state[0] > CLEAR_HOLD_MAX_S:
            log.info("round %d: bloons still seen after %.0f s - Play goes on", rnd, now - state[0])
            holds[rnd] = False
            self._clear_capped = getattr(self, "_clear_capped", 0) + 1
            if self._clear_capped >= CLEAR_CAPPED_ROUNDS:
                # Balance Impoppable (2026-11-06): the watch read bloons at
                # 30-33% of the route on a clear track every round, each wait
                # ran to the cap, and the game was quit as a timeout at
                # round 86 with the one life and $14,146 in hand
                log.warning("the bloon watch never clears on this map (%d rounds) - Play no longer "
                            "waits for it this game", self._clear_capped)
                self._clear_off = True
            return False
        try:
            depth = watch.look(f, now, list(self.g.towers.values()), idle=True)    # Play is lit: markers show
        except Exception:
            log.exception("bloon watch failed while holding Play - watch off")
            self.watch = None
            holds[rnd] = False
            return False
        if depth is None:          # a panel covers the field: this look does not count
            return True
        if depth > 0.0:
            if getattr(self, "_clear_noted", None) != rnd:      # said once a round
                self._clear_noted = rnd
                log.info("round %d: Play is lit but bloons are %.0f%% along the route - "
                         "waiting for the track to clear", rnd, 100 * depth)
            state[1] = 0
            return True
        state[1] += 1
        if state[1] < CLEAR_LOOKS:
            return True
        if getattr(self, "_clear_noted", None) == rnd:
            log.info("round %d: track clear after %.1f s - Play", rnd, now - state[0])
        holds[rnd] = False
        self._clear_capped = 0
        return False

    def _out_of_time(self, max_minutes):
        """True when the game should end as a timeout: past its time limit
        (`max_minutes`) with no new round for ROUND_STALL_S, or past
        GAME_HARD_LIMIT_FACTOR times the limit whatever happens.

        A game whose rounds keep coming is never quit for the clock alone:
        Balance Impoppable (2026-11-06) was quit at round 86 after 71
        minutes, alive and with $14,146, because the one-life wait for a
        clear track (_hold_for_clear) had added up to 25 s to each round. A
        CHIMPS game (95 rounds) at that pace needs about two hours."""
        now = time.time()
        elapsed = now - self.stats["start"]
        if elapsed < max_minutes * 60:
            return False
        if elapsed > GAME_HARD_LIMIT_FACTOR * max_minutes * 60:
            return True
        return now - getattr(self, "_t_round_change", self.stats["start"]) > ROUND_STALL_S

    def _frozen(self, f, now):
        """True if the play field has not changed for ~2 s (game paused by a popup)."""
        import cv2
        import numpy as np
        thumb = cv2.cvtColor(cv2.resize(f, (96, 60), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        prev = getattr(self, "_thumb", None)
        self._thumb = thumb
        if prev is None or np.abs(thumb.astype(int) - prev.astype(int)).mean() > 0.4:
            self._still_since = now
            return False
        if now - getattr(self, "_still_since", now) > 2.0:
            self._still_since = now
            return True
        return False

    def _check_no_income_build(self):
        """Deflation: rate the finished build over the opening look-ahead
        before Play and raise WeakBuild when it would not hold. Dark Path
        Deflation (2026-11-02) spent all $40,400, its first look-ahead rated
        round 40 at 0.48 once the game had started, and it lost at round 35."""
        rules = self.ex.rules
        if not rules.get("buy_all_upfront"):
            return
        start = rules.get("start_round", 1)
        ahead = self.forecast.worst(list(self.g.towers.values()),
                                    R.lookahead_rounds(start, rules.get("end_round", 80)))
        if ahead is not None:
            log.info("no-income build before Play: the damage model rates round %d at %.2f",
                     ahead[1], ahead[0])
        if too_weak_to_start(ahead, rules):
            raise WeakBuild(*ahead)
