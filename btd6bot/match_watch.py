"""The bloon watch and the scheduled pop reads."""
import time

from .match_support import EMPTY_LOOK_GAP
from .match_support import POP_READS_PER_WINDOW
from .match_support import POP_READ_EVERY
from .match_support import POP_READ_ONE_LIFE_MARGIN
from .match_support import POP_READ_SKIP
from .match_support import log


class MatchWatchMixin:
    # -- the bloon watch (bloonwatch.py): observe only ------------------------------
    def _learn_empty_map(self):
        """Look at the empty map (towers placed, no bloons yet, no panel
        open) for about a second and a half before round 1 starts."""
        if self.watch is None:
            return
        try:
            self.g.close_panels()
            for _ in range(15):
                self.watch.learn_empty(self.g.fresh())
                time.sleep(EMPTY_LOOK_GAP)
        except Exception:
            log.exception("bloon watch: learning the empty map failed - watch off")
            self.watch = None

    def _watch_look(self, f, now):
        if self.watch is None:
            return
        try:
            self.watch.look(f, now, [p for p in self.g.towers.values()])
        except Exception:
            log.exception("bloon watch failed - off for the rest of this game")
            self.watch = None

    def _watch_round_end(self, rnd):
        """Log how far the bloons got in the round that just ended."""
        if self.watch is None or rnd is None:
            return
        try:
            s = self.watch.end_round(rnd, label=f"{getattr(self.m, 'name', '')}_{getattr(self.ex, 'mode', '')}")
        except Exception:
            log.exception("bloon watch summary failed - watch off")
            self.watch = None
            return
        if s:
            self.depths.append(s)
            log.info("round %d: bloons got %.0f%% along the route at most, past 80%% in %.0f%% of %d looks",
                     rnd, 100 * s["deepest"], 100 * s["deep_share"], s["looks"])

    def _in_crisis(self, rnd):
        return rnd is not None and self._crisis_round == rnd

    def _pop_read_ok(self, rnd, now):
        """May a scheduled pop read happen now, between rounds `rnd` and the
        next (the caller has seen the Play button idle and nothing bought)?

        Not under continuous sends, not while Play is held for a crisis, not
        when the coming round or the one after is a crisis round, not more
        than POP_READS_PER_WINDOW times in one window or more often than
        POP_READ_EVERY; in a one-life game only when both rounds are rated
        and rate at least POP_READ_ONE_LIFE_MARGIN, so no read ever stands
        before a round in doubt (Play is held during a read: the next round
        cannot start before the panel is closed again)."""
        if rnd is None or self.ex.rules.get("continuous") or now - self._t_pop_read < POP_READ_EVERY:
            return False
        if self._pop_window[0] == rnd and self._pop_window[1] >= POP_READS_PER_WINDOW:
            return False
        if self._crisis_hold.get(rnd) or self._crisis_hold.get(rnd + 1):
            return False
        if any(self._in_crisis(r) for r in (rnd, rnd + 1)):
            return False
        towers = list(self.g.towers.values())
        for r in (rnd, rnd + 1):
            margin, crisis, _ = self._crisis_margin(towers, r)
            if crisis:
                return False
            # the HUD shows the coming round, or still the one just played:
            # in a one-life game both must rate clear of doubt
            if self.ex.rules.get("one_life") and (margin is None or margin < POP_READ_ONE_LIFE_MARGIN):
                return False
        return True

    def _stalest_tower(self):
        """The tower whose pop count is stalest: never read first, then the
        oldest read (Placed.pops_read_at, set by Game._read_pops); None when
        no tower has a counter (POP_READ_SKIP)."""
        towers = [p for p in self.g.towers.values() if p.kind not in POP_READ_SKIP]
        if not towers:
            return None
        return min(towers, key=lambda p: getattr(p, "pops_read_at", 0.0) or 0.0)

    def _read_stale_pops(self, now, rnd, cash):
        """Open the stalest tower's panel to read its pop count, and close it
        again with its close button (Game.close_panels, never Esc). True
        when a read was made (the caller then does not press Play in this
        pass). Never raises: a read must not cost a game."""
        try:
            if not self._pop_read_ok(rnd, now):
                return False
            p = self._stalest_tower()
            if p is None:
                return False
            self._t_pop_read = now
            count = self._pop_window[1] if self._pop_window[0] == rnd else 0
            self._pop_window = (rnd, count + 1)
            self._mark("pop read")
            opened = self.g.select(p)          # select reads the count (Game._read_pops)
            self.g.close_panels()
            if opened:
                log.info("pop read: %s (%s %s) %s pops", p.tid, p.kind, getattr(p, "crosspath", ""),
                         getattr(p, "pops", None))
            return True
        except Exception:
            log.exception("scheduled pop read failed - going on")
            return False

    def _pop_deltas(self, rnd):
        """{tid: [pops, change, rounds]} for the towers whose pop count was
        read since the last round event: the count, its change since the
        count the journal last recorded for that tower, and the rounds
        between the two (None for a first count)."""
        out = {}
        journaled = self.__dict__.setdefault("_pop_journaled", {})
        for p in self.g.towers.values():
            pops = getattr(p, "pops", None)
            if pops is None:
                continue
            before = journaled.get(p.tid)
            if before is not None and before[0] == pops:
                continue
            if before is None:
                out[p.tid] = [pops, None, None]
            else:
                out[p.tid] = [pops, pops - before[0], None if rnd is None or before[1] is None
                              else rnd - before[1]]
            journaled[p.tid] = (pops, rnd)
        return out
