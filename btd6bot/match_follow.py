"""Following a map that changes: ground, platforms, track phases, melting ground."""
from .match_support import log


class MatchFollowMixin:
    def _follow_ground(self, old_round, new_round):
        """Turn the remembered spots of towers on rotating ground (Geared's
        gears) by the turns made between the two rounds, so that selecting
        them clicks where they stand now (carried.CarriedTowers)."""
        if self._carried is None or old_round is None:
            return
        try:
            before = getattr(self._carried, "turned_to", None)
            self._carried.round_advanced(old_round, new_round, self.g.towers)
            self._gears_turned(before)
        except Exception:
            log.exception("moving towers with the ground failed - carrying on")

    def _gears_turned(self, before):
        """Tell the executor when the gears turned (Executor.gears_turned):
        what it judged on gear ground holds no more."""
        if getattr(self._carried, "rotors", None) and getattr(self._carried, "turned_to", None) != before:
            turned = getattr(self.ex, "gears_turned", None)
            if turned is not None:
                turned()

    def _follow_round_end(self, rnd):
        """Turn the gears (Geared) as soon as the round `rnd` that was being
        played is seen over (the Play button is back, Match._in_round), not
        when the bot next reads the round counter: a side panel over the HUD
        keeps the bot's round one behind the screen between rounds, and a
        tower bought in that gap was turned one turn too many when the round
        was read (audit 2026-11-12). Not in continuous modes, where the Play
        button never comes back between rounds."""
        if self._carried is None or not getattr(self._carried, "rotors", None) or rnd is None:
            return
        if self._in_round:
            self._played_round = rnd
            return
        if getattr(self, "_played_round", None) != rnd:
            return          # round rnd has not been seen running: nothing ended
        self._played_round = None
        try:
            before = self._carried.turned_to
            self._carried.round_ended(rnd, self.g.towers)
            self._gears_turned(before)
        except Exception:
            log.exception("moving towers with the ground failed - carrying on")

    def _follow_platforms(self, rnd):
        """Move the remembered spots of towers on moving platforms
        (Sanctuary) when the platforms have moved: they move when a round
        starts, which the executor tracks (Executor._pose_round, from the
        Play button and the screen). Cheap when nothing moved."""
        if self._carried is None or getattr(self._carried, "platforms", None) is None:
            return
        try:
            if rnd is not None:
                self.ex.now_round = rnd      # tick() would set it only after the move
            pose = self.ex._pose_round()
            self._carried.follow_platforms(pose, self.g.towers)
        except Exception:
            log.exception("moving towers with the platforms failed - carrying on")

    @staticmethod
    def _path_phases(model):
        """(geometry, reverse) for a map whose bloons change path by round
        (mapgeom.idle_phase_paths), else (None, False). Only models filled
        from the game's own geometry qualify: a learned track is what it is."""
        name = getattr(model, "name", None) or ""
        if not getattr(model, "geometry_bundle", None):
            return None, False
        try:
            from . import mapgeom
            reverse = name.endswith(" reverse")
            geom = mapgeom.load(name[:-len(" reverse")] if reverse else name)
            if geom and (mapgeom.idle_phase_paths(geom, 1) or mapgeom.idle_phase_paths(geom, 999)):
                return geom, reverse
        except Exception:
            log.exception("reading the map's path phases failed - every path counts as track")
        return None, False

    def _map_round(self, rnd):
        """The round the map's own round-driven changes (path phases, melting
        ground) have reached while the HUD shows `rnd`: one more in a
        continuous mode, where the next round's bloons are already coming.

        Erosion Apopalypse (2026-11-09, loss case 20261109_120839): the ice
        under n1, n2, a1 and the opener, which mapgeom.lost_ground melts at
        round 19, went while the HUD still read 18 (frames end_027: 17, all
        towers; end_028: 18, the bloons walking where they stood). The bot
        still counted them ("could not select n1"), rebuilt nothing, and
        146 lives were gone within seconds. In the other modes the same ice
        went at 18 -> 19 as modelled (Erosion Reverse, 2026-11-08 02:15)."""
        continuous = bool((getattr(self.ex, "rules", None) or {}).get("continuous"))
        return rnd + 1 if continuous and rnd is not None else rnd

    def _follow_track(self, rnd):
        """Paint only the paths bloons take in this round's phase and the
        next one (mapgeom.repaint_track), so towers go where bloons come now.
        Erosion Easy Primary Only was lost on round 11 with every tower
        beside paths bloons first take in rounds 37-91."""
        if self._phase_geom is None or rnd is None:
            return
        self._track_round = rnd
        rnd = self._map_round(rnd)
        try:
            from . import mapgeom
            if mapgeom.repaint_track(self.m, self._phase_geom, rnd, self._reverse):
                self.ex.track_changed()
            # Ground for new towers only has to last until this phase ends
            # (mapgeom.phase_end); towers on ground the map destroyed since
            # the last round seen are forgotten and their plan steps redone.
            # Both count in the map's trigger rounds: the HUD round plus the
            # lead learned in this game (_melt_check).
            ground_rnd = rnd + getattr(self, "_ground_lead", 0)
            # the executor judges new ground by the same round (_ground_round)
            self.ex.ground_lead = getattr(self, "_ground_lead", 0)
            horizon = mapgeom.phase_end(self._phase_geom, ground_rnd)
            if horizon != getattr(self.ex, "ground_horizon", None):
                self.ex.ground_horizon = horizon
                self.ex.track_changed()
            seen = getattr(self, "_ground_round", None)
            lost = mapgeom.lost_ground(self.m, self._phase_geom, seen, ground_rnd)
            if lost is not None and hasattr(self.ex, "ground_lost"):
                self.ex.ground_lost(lost)
            self._ground_round = ground_rnd
        except Exception:
            log.exception("repainting the track for round %s failed - carrying on", rnd)

    # how many rounds before its trigger round a melt is believed on evidence
    MELT_EARLY_MAX = 3
    # rounds ahead of the trigger round that path-phase maps (Erosion) are
    # rebuilt from the start. Every Erosion melt seen live came early: two
    # rounds on Easy Primary Only, one on Reverse and Apopalypse
    # (2026-11-09/10). Reverse 2026-11-10 11:48: the round-37 ice went as
    # round 36 began, _melt_check caught it four seconds in, and round 36's
    # bloons took all 150 lives in six seconds - evidence comes too late, so
    # the towers on doomed ice are rebuilt two rounds ahead. The game
    # refunds the old ones when the ice goes.
    MELT_LEAD = 2

    def _default_ground_lead(self):
        """MELT_LEAD on a map with long path phases (its melts follow the
        phases), else 0 (other maps' vanishing ground is left as modelled)."""
        geom = getattr(self, "_phase_geom", None)
        try:
            from . import mapgeom
            return self.MELT_LEAD if geom is not None and mapgeom.phase_end(geom, 1) is not None else 0
        except Exception:
            return 0

    def _melt_check(self, p):
        """Tower p could not be selected. When it stands on ground the map
        destroys within MELT_EARLY_MAX rounds, that melt has come early: it is
        applied now (every tower on that ground forgotten, plan steps redone)
        and the lead is kept for the rest of the game. True when p went so.

        Erosion Easy Primary Only (2026-11-10, Fast Track from round 10):
        the ice that triggers melt for round 19 and round 37 was gone in HUD
        rounds 17 and 35 (the game refunded the towers: cash $370 -> $5,322
        and $1,341 -> $16,063). Round 35 was spent clicking eleven missing
        towers for 35 s, one at a time, and round 36 had no defence: 107
        lives lost. Other Erosion games saw the melt on time or one round
        early (Apopalypse, see _map_round), so the lead is learned per game."""
        geom, rnd = self._phase_geom, getattr(self, "_track_round", None)
        if geom is None or rnd is None or getattr(self, "_ground_round", None) is None:
            return False
        try:
            from . import mapgeom
            now = self._ground_round
            soon = sorted({f for f in mapgeom.dynamics(geom).vanish.values()
                           if f is not None and now < f <= now + self.MELT_EARLY_MAX})
            for first in soon:
                lost = mapgeom.lost_ground(self.m, geom, now, first)
                if lost is None:
                    continue
                cx, cy = self.m.frac_to_cell(p.x, p.y)
                h, w = lost.shape
                if not (0 <= cy < h and 0 <= cx < w and lost[cy, cx]):
                    continue
                self._ground_lead += first - now
                log.warning("%s cannot be selected and stands on ground the map destroys for "
                            "round %d: the melt came %d round(s) early - applying it now",
                            p.tid, first, self._ground_lead)
                self._follow_track(rnd)
                return p.tid not in self.g.towers
        except Exception:
            log.exception("checking for an early melt failed - carrying on")
        return False
