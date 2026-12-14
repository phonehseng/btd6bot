"""The classes, constants and helpers the match loop uses (LoopBeat, LivesTracker, RoundVotes,
the timing constants, ...).

Moved out of match.py unchanged (docs/consolidation_plan.md); match.py imports them back,
so `match.LivesTracker` and the rest keep working.
"""
import logging
import time

from . import towers as T

REINFORCE_EVERY = 2.0   # seconds between model-chosen purchases (each choice takes ~1 s)
PLAN_YIELD_DEPTH = 0.9  # bloons this far along the route last round: a plan_first step may yield (_plan_lets_reinforce)
PLAN_YIELD_LOOKBACK = 2  # ... in either of the last this many rounds watched
REINFORCE_WAIT = 8.0    # ... and after a look that found nothing affordable to help
WATCH_EVERY = 0.2       # seconds between looks of the bloon watch during a round
EMPTY_LOOK_GAP = 0.1    # seconds between looks at the empty map before round 1
# Play waits while the damage model expects the coming round to leak and
# purchases are still being made (Match._hold_for_crisis): the break between
# rounds is free time to spend in.
CRISIS_HOLD_S = 20.0       # longest wait per round
# ... and while the defence is being put back after the map took it
# (Executor.rebuild_pending): a purchase takes 2-3 s, a dozen towers with
# their upgrades a few minutes
CRISIS_HOLD_REBUILD_S = 180.0
# ... and in a one-life game while purchases keep coming (one leak ends the
# game, so seconds spent buying are cheap): Erosion Impoppable lost round 63
# three times on 2026-12-14 after the 20 s cap let Play go with $12.8k in hand
# and the bot still buying one step every 4 s
CRISIS_HOLD_ONE_LIFE_S = 120.0
CRISIS_HOLD_IDLE_S = 4.0   # ... ended early once this long passes without a purchase
# ... and while reinforce's look is still choosing (it ran out of its time
# budget and goes on where it stopped), the hold waits for it up to this long
CRISIS_HOLD_BUSY_S = 45.0
CRISIS_HOLD_MIN_CASH = 300  # less than this buys nothing that matters
CRISIS_HOLD_CASH_RISE = 200  # cash up this much since the last rise restarts the idle allowance
# Cash lying idle while the plan waits is spent only above this (Match.spend_floor):
# smaller sums are what the plan's next step is being saved from.
IDLE_SPEND_MIN_CASH = 800
# The game lights the Play button again as soon as a round's last bloon has
# been sent, while its bloons are still on the track; pressing it sends the
# next round on top of them. With one life, Play waits until the bloon watch
# sees the track empty (Match._hold_for_clear).
CLEAR_LOOKS = 4            # looks in a row with no bloon on the route = clear
CLEAR_HOLD_MAX_S = 25.0    # longest wait per round (a watch that never clears)
# Rounds in a row whose wait ran to CLEAR_HOLD_MAX_S before the watch is taken
# to misread this map and the waits stop for the rest of the game.
CLEAR_CAPPED_ROUNDS = 2
# A game past its time limit is still played on while rounds keep coming: it
# ends as a timeout only when no new round has started for this long, or at
# GAME_HARD_LIMIT_FACTOR times the limit.
ROUND_STALL_S = 600.0
GAME_HARD_LIMIT_FACTOR = 3.0
# Rounds played without ever seeing the Play button idle before the bot
# concludes the game's own Auto Start is on (it then cannot hold a round).
AUTO_START_ROUNDS = 8


log = logging.getLogger("match")


# Start of the error play() raises when not even one tower could be placed
# before round 1; the runner recognises it to note placement trouble.
NO_DEFENCE_ERROR = "no defence could be placed"
BANANA_EVERY = 2.0   # seconds between passes over the bananas around farms
# Dartling Gunners (and a heli before its targeting is set) aim at the mouse:
# while the bot has nothing to click, the cursor rests on the busiest stretch
# of track instead of wherever its last click left it.
PARK_EVERY = 1.5     # seconds between checks of where the cursor rests
# Scheduled pop reads (Match._read_stale_pops): between rounds, while the
# bot has nothing to buy, it opens the panels of the towers whose pop
# counts are stalest and closes them again, so each tower's count is known
# round by round - what the damage model's per-tower credit is checked
# against (tools/late_calibration.py; Balance's late pessimism and Water
# Park's round-7 false hold could not be explained without it, 2026-12-06).
POP_READS_PER_WINDOW = 2       # towers read in one between-rounds window at most
POP_READ_EVERY = 2.0           # seconds between two reads: purchases always come first
# One-life games: the coming round and the one just played must rate at
# least this. It was 1.5, and on Balance Impoppable (2026-12-07 00:23) that
# stopped the reads after round 30 (12 reads in 95 rounds): 53 of the 70
# rounds after it rated under 1.5, the rounds the reads are for. A read
# happens with Play held, so the next round cannot start during it; the
# crisis rules (_pop_read_ok) already keep reads out of rounds rated in doubt.
POP_READ_ONE_LIFE_MARGIN = 1.0
# kinds whose panel shows no pop counter of their own
POP_READ_SKIP = {"hero", "village", "farm"}
PARK_WINDOW = 15     # grid cells: the track density is measured over this square
PARK_SLACK = 12      # pixels: closer than this to the spot, the cursor stays put


def densest_track_point(m, window=None):
    """Screen fraction (x, y) of the track cell with the most track in the
    `window`-cell square around it (default PARK_WINDOW): a bend, or a
    stretch where lanes meet. None without a painted track (m.heat).

    The cursor-park point of Match._park_point, and the fixed aim point the
    executor gives a Mortar or a locked Dartling (Executor._aim_point), so
    every aimed tower fires into the same thick of the bloons.

    On maps whose routes take turns round by round each track cell counts
    the share of rounds that pass it (MapModel.round_share). Last Resort
    Deflation (2026-11-12, case 20261112_164934): unweighted, the point was
    the top-left bend at 0.126, 0.164, which one round in four passes; the
    Dartlings aimed there sat idle on the other rounds and round 55 was
    lost with 200 lives."""
    import cv2
    import numpy as np
    heat = getattr(m, "heat", None)
    if heat is None or not (heat > 0).any():
        return None
    size = window or PARK_WINDOW
    track = (heat > 0).astype(np.float32)
    share = m.round_share() if hasattr(m, "round_share") else None
    if share is not None and share.shape == track.shape:
        track = track * share
    dens = cv2.boxFilter(track, -1, (size, size))
    dens[track == 0] = 0
    y, x = np.unravel_index(int(np.argmax(dens)), dens.shape)
    return m.cell_to_frac(int(x), int(y))


# No-income modes (Deflation) buy the whole defence before Play and can never
# add to it, so the damage model can judge the finished build before a single
# bloon is out. Calibrated on the 26 logged Deflation games whose first
# look-ahead (rounds 31/32-41) was rated: below 0.8 were 5 of the 7 losses
# (0.06-0.78) and 1 of the 19 wins (Balance, 0.53). Leaving costs a minute;
# a loss is never acceptable.
NO_INCOME_MIN_MARGIN = 0.8
# One pass of the play loop normally takes well under a second; a run of
# purchases or a reinforce look can take several. A pass that took longer
# than this means the loop was held up (a starved PC, a blocking call), and
# the game may have ended meanwhile: Spring Spring CHIMPS (2026-11-08) was
# lost at 22:30:28, while the PC was busy with tools/check.py's 16 test
# processes, and the bot logged nothing until "off game screen: defeat" at
# 22:32:25. After such a pass the loop looks for an end screen first.
LOOP_STALL_S = 15.0
# the in-round Powers run (Match._in_round_powers_due): seconds after a round began
IN_ROUND_POWERS_AFTER = 2.0
IN_ROUND_POWERS_UNTIL = 8.0


class LoopBeat:
    """The play loop's heartbeat: when it last passed a checkpoint and which.

    Match.play marks each phase of a pass (_mark); bot.py's stack-snapshot
    thread asks stall_report() every few seconds and, when the loop has
    been stuck in one phase for long, saves where every thread was. The
    minute-by-minute logs/stacks.txt is overwritten, so the snapshot taken
    during a two-minute stall was gone by the time anyone looked."""
    t = 0.0           # time.time() of the last checkpoint; 0 = no game being played
    phase = ""
    reported = 0.0    # the checkpoint time a stall was last reported for

    @classmethod
    def mark(cls, phase, now=None):
        cls.t = time.time() if now is None else now
        cls.phase = phase

    @classmethod
    def stop(cls):
        cls.t = 0.0
        cls.phase = ""

    @classmethod
    def stall_report(cls, now=None, limit=LOOP_STALL_S):
        """'stuck N s in <phase>' once per stall longer than `limit`, else None."""
        now = time.time() if now is None else now
        if not cls.t or now - cls.t <= limit or cls.reported == cls.t:
            return None
        cls.reported = cls.t
        return f"stuck {now - cls.t:.0f} s in {cls.phase or '?'}"


class WeakBuild(RuntimeError):
    """The finished no-income build rates too low to start: leave the game
    before round one (not a defeat) and bench this map/mode (runner.py)."""

    def __init__(self, margin, rnd):
        super().__init__(f"the finished build rates round {rnd} at {margin:.2f} "
                         f"(under {NO_INCOME_MIN_MARGIN}) - leaving before Play")
        self.margin, self.round = margin, rnd


def too_weak_to_start(ahead, rules):
    """True when `ahead` - forecast.worst's (margin, round) of the opening
    look-ahead, or None when the model cannot rate - says a buy_all_upfront
    game would lose. Modes with income can still reinforce later, and an
    unrated build is played as before."""
    return bool(rules.get("buy_all_upfront")) and ahead is not None and ahead[0] < NO_INCOME_MIN_MARGIN


def _misread_note(read, confirmed):
    """A log suffix naming the raw HUD read when it differs from the
    confirmed lives count ("" when they agree or either is unknown), so the
    round line shows the game's state and still keeps the evidence of a
    misread."""
    if read is None or confirmed is None or read == confirmed:
        return ""
    return f" (read {read})"


class LivesTracker:
    """The confirmed lives count, from noisy OCR reads of the HUD.

    * Leaks: the median of the last 5 reads (OCR flickers 120/121) falling
      below the confirmed count is a leak of any size - a MOAB leak is the
      worst case, not noise.
    * Rises: lives only go up by a few at a time, so a read more than
      RISE_LIMIT above the confirmed count is ignored (Easy's 200 was read as
      "2001" for a whole game, and letting that in would later look like a
      huge leak and trigger panic buying) ...
    * ... unless RISE_VOTES reads in a row agree on it. Without this, one
      wrong LOW value (a bad first read, say 15 for 150) was confirmed
      forever: every true read was then "too high" and ignored, and leaks
      were never noticed again.
    * A read above `max_lives` (twice the mode's starting lives plus 25, room
      for bonus lives) is never believed, however steady - not even as the
      first read of the game, which would turn every true read into a leak.
    * In a mode whose lives never change (`fixed`: Impoppable and CHIMPS,
      one life and no way to gain any) max_lives is the starting count
      itself. The lives crop starts at the heart's edge and the OCR adds a
      phantom leading 1 to it: Ancient Portal Impoppable (2026-11-05) read
      11 in 29 of 65 reads of a 1. The confirmed count survived that game,
      but a game whose first five reads median to 11 would start there and
      count the next true reads as a 10-life leak.
    * A vote never lifts the count above the starting lives, unless the
      defence can gain lives (`can_gain`, set from the towers by the match:
      lives_gainers). The vote exists to undo a wrong LOW count (15 for
      150), which the start bounds. Last Resort Medium (2026-11-10): lives
      fell 150 -> 21 in rounds 15-16 and the OCR then read the 21 as "218"
      (a phantom digit beside the shield badge) four times in a row. The
      vote took 218, the bot thought it was safe and lost three rounds
      later. Small true gains still pass the RISE_LIMIT check either way.
    * With `can_gain` the max_lives ceiling is lifted too: Spirit of the
      Forest, Support Chinook, Energizer, Benjamin and Healthy Bananas farms
      take lives far past the start (the 1000-lives achievement), and a
      count stuck below the truth would hide every later leak.
    * A `fixed` mode is pinned to its starting count and reads never move
      it: with one life, any leak ends the game, so while the game is still
      running the count can only be the start. Castle Revenge Impoppable
      (2026-11-10 23:16) opened with five reads of "0" for the one life; the
      median confirmed 0, and because a count only ever falls, the HUD's
      true 1 could never lift it again - the bot played the game thinking
      it had no lives left (fed as 0 into the crisis and reinforce rules).
      The defeat's lost life is still counted by Match._count_last_lives.
    """
    RISE_LIMIT = 50
    RISE_VOTES = 4

    def __init__(self, start_lives=None, fixed=False):
        self.confirmed = None
        self.reads = []                       # last 5 accepted reads
        self.start_lives = start_lives
        self.can_gain = False                 # the defence can add lives (see lives_gainers)
        self.fixed = bool(start_lives and fixed)
        if self.fixed:
            self.max_lives = start_lives
            self.confirmed = start_lives      # pinned: see the class docstring
        else:
            self.max_lives = 2 * start_lives + 25 if start_lives else None
        self._cand, self._votes = None, 0     # an upward correction being voted on

    def median(self):
        return sorted(self.reads)[len(self.reads) // 2] if self.reads else None

    def update(self, read):
        """Feed one read (None = unreadable). Returns the lives lost (0 if none)."""
        if self.fixed:
            return 0       # a one-life count cannot change while the game runs
        if read is not None and self.max_lives and read > self.max_lives and not self.can_gain:
            read = None    # impossible for this mode, even as the very first read
        read = self._drop_phantom_digit(read)
        if read is not None and self.confirmed is not None and read > self.confirmed + self.RISE_LIMIT:
            if not self._vote_rise(read):
                return 0
        elif read is not None:
            self._cand, self._votes = None, 0
        if read is not None:
            self.reads = (self.reads + [read])[-5:]
        med = self.median()
        fall = self._agreeing_fall()
        if fall is not None and (med is None or fall < med):
            med = fall
        if med is not None and self.confirmed is not None and med < self.confirmed:
            lost, self.confirmed = self.confirmed - med, med
            return lost
        if self.confirmed is None and med is not None:
            self.confirmed = med
        return 0

    def _agreeing_fall(self):
        """The higher of the last two reads when both sit below the confirmed
        count and agree within 2, else None.

        The median of 5 waits for three low reads, and the HUD is read only
        between the match loop's clicks: while it places and upgrades, the
        window still holds reads from before the leak. Sanctuary Apopalypse
        (2026-12-13 06:54) showed 22 lives on the HUD at round 16 and 13 at
        round 17 while the count stayed 150 for 18 s, so no panic buying or
        ability fired; Tricky Tracks Apopalypse (06:23) counted 124 while
        the HUD showed 99 and died 9 s later. Two reads in a row that agree
        are not OCR flicker, and the rise vote still undoes a wrong count."""
        if self.confirmed is None or len(self.reads) < 2:
            return None
        a, b = self.reads[-2:]
        if a < self.confirmed and b < self.confirmed and abs(a - b) <= 2:
            return max(a, b)
        return None

    def _drop_phantom_digit(self, read):
        """A read that can only be the true count with a phantom digit on the
        end becomes its leading digits.

        Refusing such a read (the vote's start cap) keeps the count from
        jumping up, but it also keeps the count at its last value, so the leak
        behind it is never seen: Last Resort Medium (2026-11-10) read 21 lives
        as "218" and Last Resort Magic Only read 13 as "131"; both counts
        stayed at the pre-leak value and crisis spending never began.

        The read is rewritten only when all of these hold, so a true count is
        never touched: nothing in the defence can gain lives; the read is above
        the starting lives (impossible then) and far above the confirmed count
        (a jump the rise check would ignore anyway); and its leading digits
        (read // 10) are at or below the confirmed count, i.e. they describe a
        leak, not a gain. A wrong low first read (15 for 150) is unaffected:
        the true 150 is not above the start.

        The OCR also adds a phantom LEADING 1 at the heart's edge (see the
        class docstring): 50 lives read as "150" must stay 50, not become a
        35-life leak. So when the digits after a leading 1 equal the confirmed
        count (within 2), that reading wins."""
        if (read is None or self.can_gain or not self.start_lives
                or self.confirmed is None):
            return read
        if not (read > self.start_lives and read > self.confirmed + self.RISE_LIMIT):
            return read
        digits = str(read)
        if digits.startswith("1") and len(digits) > 1 and abs(int(digits[1:]) - self.confirmed) <= 2:
            log.debug("lives read %d taken as %s (phantom leading 1)", read, digits[1:])
            return int(digits[1:])
        if read // 10 <= self.confirmed:
            log.debug("lives read %d taken as %d (phantom trailing digit)", read, read // 10)
            return read // 10
        return read

    def _vote_rise(self, read):
        """A read far above the confirmed count. True once RISE_VOTES reads in
        a row agree (within 2): the count then restarts from it. False while
        it is still only a suspected misread, and always False above the
        starting lives (see the class docstring)."""
        if self.start_lives and read > self.start_lives and not self.can_gain:
            self._cand, self._votes = None, 0
            return False
        if self._cand is not None and abs(read - self._cand) <= 2:
            self._votes += 1
        else:
            self._cand, self._votes = read, 1
        if self._votes < self.RISE_VOTES:
            return False
        log.warning("lives tracking corrected %s -> %s (%d agreeing reads)",
                    self.confirmed, read, self._votes)
        self.confirmed, self.reads = read, []
        self._cand, self._votes = None, 0
        return True


def lives_gainers(towers, hero=None):
    """True when the defence can add lives, so a count above the starting
    lives is possible (LivesTracker.can_gain). From the bot's achievement
    notes (Reach 1000 lives): Druid middle path 4+ (Jungle's Bounty, Spirit
    of the Forest), Heli middle path 4+ (Support Chinook), Sub top path 5
    (Energizer), any Banana Farm (Healthy Bananas knowledge) and Benjamin."""
    if str(hero or "").lower() == "benjamin":
        return True
    for p in towers:
        kind, tiers = getattr(p, "kind", ""), list(getattr(p, "tiers", None) or (0, 0, 0))
        if kind in ("druid", "heli") and tiers[1] >= 4:
            return True
        if kind == "sub" and tiers[0] >= 5:
            return True
        if kind == "farm":
            return True
    return False


class RoundVotes:
    """Decides when a round reading that is not the expected next step (one
    or two rounds on) replaces the tracked round.

    A single odd reading is usually OCR noise ('11' read as '711'), so it has
    to be confirmed by later readings. Readings used to count only when they
    were IDENTICAL - but while the bot is busy (Geared Medium, 2026-11-03:
    ticks of 10-15 s of refused placement clicks) the game moves on between
    two readings, every reading differs, and the tracked round stayed at 23
    while the game played on to round 40 and lost: no threats, crisis rounds
    or reinforcements for 17 rounds. So a reading now also agrees with the
    previous one when it is the same or as many rounds later as the time
    between them allows (the game only moves forward, at most one round per
    MIN_ROUND_SECONDS, plus MAX_STEP), and a forward jump that the elapsed time allows
    (at most one round per MIN_ROUND_SECONDS) needs only PLAUSIBLE_VOTES.

    Under continuous sends (Apopalypse: the next round starts while the
    last one is still on the track) rounds are much shorter: bot.log of
    2026-11-06 shows a median of 2.5-3 s per round from round 45 on, often
    less. With the 3 s floor the catch-up readings looked implausible, and
    nearly every Apopalypse game lost track late ("round tracking reset
    49 -> 59"). Party Parade Apopalypse was lost at round 58 while the bot
    still believed round 49: no crisis rounds or abilities for the real
    rounds. Those games use CONTINUOUS_MIN_ROUND_SECONDS instead.
    """
    MAX_STEP = 2               # rounds the game may move on between two readings
    MIN_ROUND_SECONDS = 3.0    # no round is over faster than this, even on fast forward
    CONTINUOUS_MIN_ROUND_SECONDS = 1.0   # the same under continuous sends (Apopalypse)
    PLAUSIBLE_VOTES = 3        # forward jumps the elapsed time explains
    SMALL_VOTES = 4            # other changes of up to 3 rounds
    BIG_VOTES = 15             # anything else (a misread like '11' -> '711')

    def __init__(self, continuous=False):
        """continuous: the mode sends rounds without breaks (strategy rules
        'continuous'), so rounds can pass faster than MIN_ROUND_SECONDS."""
        if continuous:
            # an instance attribute shadows the class floor for this game only
            self.MIN_ROUND_SECONDS = self.CONTINUOUS_MIN_ROUND_SECONDS
        self.cand, self.votes = None, 0
        self.t_prev = None      # `since_change` of the previous reading

    def vote(self, read, last_round, since_change):
        """Feed one reading `read` that is not an expected step from
        `last_round`, `since_change` seconds after the tracked round last
        changed. True when the tracked round should become `read`."""
        # how far the game can have moved on since the previous reading
        step = self.MAX_STEP
        if self.t_prev is not None and since_change >= self.t_prev:
            step += (since_change - self.t_prev) / self.MIN_ROUND_SECONDS
        if self.cand is not None and self.cand <= read <= self.cand + step:
            self.votes += 1
        else:
            self.votes = 1
        self.cand, self.t_prev = read, since_change
        if last_round is None:
            return True
        jump = read - last_round
        if 0 < jump <= self.MAX_STEP + since_change / self.MIN_ROUND_SECONDS:
            need = self.PLAUSIBLE_VOTES
        else:
            need = self.SMALL_VOTES if abs(jump) <= 3 else self.BIG_VOTES
        if self.votes >= need:
            self.cand, self.votes, self.t_prev = None, 0, None
            return True
        return False


def xp_knowledge(account, rules):
    """The Monkey Knowledge the tower XP count may apply: the account's,
    except in modes that switch Monkey Knowledge off (CHIMPS), where Monkey
    Education's bonus is not paid either."""
    if (rules or {}).get("no_mk") or account is None:
        return ()
    return getattr(account, "mk_unlocked", ()) or ()


def _hero_id(text):
    n = "".join(c for c in text.lower() if c.isalnum())
    for hid, h in T.HEROES.items():
        if len(n) >= 4 and "".join(c for c in h["name"].lower() if c.isalnum()) == n:
            return hid
    return None
