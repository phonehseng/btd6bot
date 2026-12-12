"""The game's clock as the executor reads it: the round, cycling panes, moving platforms and gears."""
import time

from .strategy_tables import log


class ClockMixin:
    @staticmethod
    def _step_key(step):
        """A name for a step that is the same for every copy of it. Panic and
        answer steps are run from fresh dict copies on every tick, so a count
        keyed by id(step) started from zero each time and never gave up."""
        return (step.get("do"), step.get("kind"), step.get("role", "dps"), step.get("id"),
                tuple(step.get("near") or ()), tuple(step.get("segment") or ()))

    def _pane_round(self):
        """The round being played, on maps whose panes open in turn (Covered
        Garden): the open pane's ground takes towers this round. None
        elsewhere, so other maps keep their whole-game grids."""
        from . import mapgeom
        try:
            grids = mapgeom.grids_for(self.m)
        except Exception:
            return None
        if grids and grids.get("panes"):
            return self._pane_now()
        return None

    def _ground_round(self):
        """The round to judge a new tower's ground by: on maps whose panes
        open in turn (Covered Garden) the round whose pane the screen shows
        (_pane_round), elsewhere the bot's own round (None before the first
        round is read: then every change of the game is planned for).

        Ground that opens or melts by this round takes towers. Until
        2026-11-12 only Covered Garden passed a round: One Two Tree's opened
        land plots were never used (dart cells 1,869 in round 1 and 3,187
        by round 80 with the round) and neither was Erosion's water from
        melted ice (sub cells 302 against 2,865 by round 40).

        On maps with path phases the round is the map's trigger round: the
        HUD round plus ground_lead, as the match counts the ground a melt
        destroys (match_follow._follow_track). Erosion Impoppable
        (2026-12-12 11:15, loss case 20261212_111507): the ice melted as HUD
        round 53 began and the water under it opened the same moment, yet
        the phase-4 subs were set aside as "ground from round 55" with
        $17,005 in hand in round 54, and were bought during round 55, whose
        ceramics and MOAB leaked."""
        pane = self._pane_round()
        if pane is not None:
            return pane
        rnd = getattr(self, "now_round", None)
        return None if rnd is None else rnd + getattr(self, "ground_lead", 0)

    def _round_sight(self):
        """(blockers, heights) of line of sight in the round being played,
        from mapgeom.grids_for with the round (_ground_round): blockers gone
        by now - One Two Tree's opened plots, Cargo's centre trucks after
        the first MOAB - no longer hide the track. None (the model's
        whole-game grids) before the first round or without geometry."""
        rnd = self._ground_round()
        if rnd is None:
            return None
        from . import mapgeom
        try:
            grids = mapgeom.grids_for(self.m, removed=tuple(self.removed), now_round=rnd,
                                      pose_round=self._pose_round())
        except Exception:      # geometry is optional: never let it stop a game
            return None
        if not grids or grids["sight"].shape != getattr(self.m.sight, "shape", None):
            return None
        return grids["sight"], grids["sight_height"]

    # How long one reading of the open pane off the screen is trusted (s):
    # long enough for the clicks of one pick-up, short of a round change.
    PANE_READ_S = 0.5

    def _pane_now(self):
        """The round to judge Covered Garden's panes by: one whose open pane
        is the one the screen shows (mapgeom.pane_open_on_screen, read from a
        fresh frame at most every PANE_READ_S), else - when the screen does
        not say clearly, or offline - the bot's own round.

        The bot's round goes stale while a tower's side panel covers the HUD
        counter: on 2026-11-07 (20:37:21-20:38:33) it still believed round
        17, and clicked the shut bottom-left pane some 40 times while the
        top-left one was open. The screen is what the game will accept."""
        from . import mapgeom
        rnd = getattr(self, "now_round", None)
        now = time.time()
        cached = getattr(self, "_pane_read", None)
        if cached is None or now - cached[0] > self.PANE_READ_S:
            index = None
            fresh = getattr(self.g, "fresh", None)
            if fresh is not None:
                try:
                    index = mapgeom.pane_open_on_screen(self.m, fresh())
                except Exception:
                    index = None
            cached = self._pane_read = (now, index)
        index = cached[1]
        if index is None:
            return rnd
        seen = mapgeom.round_for_open_pane(self.m, index, rnd)
        if seen != rnd and getattr(self, "_pane_stale_logged", None) != (rnd, index):
            self._pane_stale_logged = (rnd, index)
            log.info("panes: the screen shows pane %d open - judging panes as in round %s "
                     "(the bot's round is %s)", index, seen, rnd)
        return seen

    def _pane_shut(self, step):
        """True when a place step's researched spot (`at`) lies under a
        cycling pane (Covered Garden) that is shut now - as the screen shows
        it (_pane_now), the round only when the screen is unclear. Placed now,
        the spot search would move the tower off the garden ground the build
        was made for; it waits for its pane's round instead."""
        at = step.get("at")
        if not at or len(at) != 2:
            return False
        from . import mapgeom
        try:
            pane, _ = mapgeom.pane_at(self.m, float(at[0]), float(at[1]), None)
            if pane is None:
                return False
            return not mapgeom.pane_at(self.m, float(at[0]), float(at[1]), self._pane_now())[1]
        except Exception:
            return False

    # How long one reading of the platforms off the screen is trusted (s).
    PLATFORM_READ_S = 0.5

    def _pose_round(self):
        """On maps whose ground moves on platforms (Sanctuary): the last
        round STARTED, whose layout the platforms stand in (mapgeom.
        platform_state). None elsewhere, so other maps keep their grids.

        The HUD shows the next round as soon as one ends, but the platforms
        only move when it starts: before Play (a Fast Track game waiting at
        round 15 stands as in round 14) and between rounds they stand as in
        the round before the HUD's. The match says whether a round is
        running (play_running, from the Play button); the screen has the
        last word when it clearly shows one of the neighbouring layouts
        (mapgeom.platform_round_on_screen, read at most every
        PLATFORM_READ_S).

        Sanctuary (2026-11-09): with the platforms held in the scene's pose
        the bot clicked water - 85 refused spots and 107 given-up steps in
        one Reverse game, lost at round 52."""
        from . import mapgeom
        rnd = getattr(self, "now_round", None)
        try:
            if rnd is None or not mapgeom.has_platforms(self.m):
                return None
        except Exception:
            return None
        guess = rnd if getattr(self, "play_running", None) is not False else rnd - 1
        now = time.time()
        cached = getattr(self, "_platform_read", None)
        if cached is None or now - cached[0] > self.PLATFORM_READ_S or cached[1] != guess:
            seen = None
            fresh = getattr(self.g, "fresh", None)
            if fresh is not None:
                try:
                    seen = mapgeom.platform_round_on_screen(self.m, fresh(), [guess, guess - 1, guess + 1])
                except Exception:
                    seen = None
            cached = self._platform_read = (now, guess, seen)
        seen = cached[2]
        if seen is not None and seen != guess:
            if getattr(self, "_platform_seen_logged", None) != (guess, seen):
                self._platform_seen_logged = (guess, seen)
                log.info("platforms: the screen shows them as in round %d (expected round %d)", seen, guess)
            guess = seen
        last = getattr(self, "_pose_seen", None)
        if last != guess:
            self._pose_seen = guess
            if last is not None:
                self._platforms_moved()
        return guess

    def _platforms_moved(self):
        """The platforms moved: spots refused or avoided on their ground
        were judged in the old layout, so they are tried again. (Towers'
        own footprints come from their current spots, carried by the
        match: carried.CarriedTowers.)"""
        from . import mapgeom
        self._ground_moved(mapgeom.platform_ground(self.m))

    def gears_turned(self):
        """Geared's gears turned (the match calls this after carried.
        CarriedTowers turned the towers' spots): spots refused or avoided
        on gear ground were judged in the old pose, so they are tried
        again, and the footprints are blocked where the towers stand now.
        Before, `blocked` and `failed_spots` kept every old judgement, and
        the gear ground left for new towers shrank all game (audit
        2026-11-12)."""
        from . import mapgeom
        try:
            self._ground_moved(mapgeom.rotor_ground(self.m))
        except Exception:
            log.exception("forgetting refusals on the gears failed - carrying on")

    def _ground_moved(self, ground):
        """Forget the refusals and blocks judged on `ground` (bool grid of
        moving ground, None: nothing to do) and block each tower's footprint
        where it stands now."""
        if ground is None:
            return
        h, w = ground.shape
        self.failed_spots = {k for k in self.failed_spots
                             if not (0 <= k[2] < h and 0 <= k[1] < w and ground[k[2], k[1]])}
        self.blocked &= ~ground
        for grid in (getattr(self, "layer_blocked", None) or {}).values():
            grid &= ~ground
        for p in self.g.towers.values():
            self._block(*self.m.frac_to_cell(p.x, p.y), 3)

    def _fail_rounds(self, p):
        """The rounds in which tower p failed a selection in its current
        streak of failures, this round included. A streak ends with a
        successful selection, which resets p.select_fails to 0
        (Game.select): a count no higher than the last one seen starts a
        new streak."""
        last, rounds = getattr(p, "gear_fail_streak", (0, set()))
        if getattr(p, "select_fails", 0) <= last:
            rounds = set()
        rounds.add(getattr(self, "now_round", None))
        p.gear_fail_streak = (getattr(p, "select_fails", 0), rounds)
        return rounds

    def _on_gear(self, p):
        """True when tower p stands on ground a gear turns over (Geared)."""
        from . import mapgeom
        try:
            ground = mapgeom.rotor_ground(self.m)
        except Exception:
            return False
        if ground is None:
            return False
        cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
        return 0 <= cy < ground.shape[0] and 0 <= cx < ground.shape[1] and bool(ground[cy, cx])

    def _on_platform(self, p):
        """True when tower p stands on a moving platform's ground."""
        from . import mapgeom
        try:
            ground = mapgeom.platform_ground(self.m)
        except Exception:
            return False
        if ground is None:
            return False
        cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
        return 0 <= cy < ground.shape[0] and 0 <= cx < ground.shape[1] and bool(ground[cy, cx])

    def _at_now(self, at):
        """A build's exact spot (`at`, written as the map stands in the
        scene) where it is now: on a moving platform (Sanctuary) it moves
        with the platform (mapgeom.carry_spot); elsewhere it stays."""
        rnd = self._pose_round()
        if rnd is None:
            return float(at[0]), float(at[1])
        from . import mapgeom
        try:
            return mapgeom.carry_spot(self.m, float(at[0]), float(at[1]), None, rnd)
        except Exception:
            return float(at[0]), float(at[1])

    def _reachable(self, p):
        """False while a closed pane covers tower p: a click there hits the
        glass, so it cannot be upgraded or sold this round."""
        from . import mapgeom
        try:
            if mapgeom.pane_at(self.m, p.x, p.y, None)[0] is None:
                return True          # open ground: no screen read needed
            return mapgeom.pane_at(self.m, p.x, p.y, self._pane_now())[1]
        except Exception:
            return True
