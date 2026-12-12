"""Keeping the board right: selling what is useless, avoiding a bad spot, finding a tower that is
gone, rebuilding on lost ground."""
import contextlib
import time

from . import reinforce as RF
from . import towers as T
from .strategy_tables import UNREAD_RETRY_S
from .strategy_tables import log


class UpkeepMixin:
    def sell_useless(self, rnd, lives_dropped=False):
        """Sell one placed damage tower whose range reaches almost no track
        (less than SELL_REACH_SHARE of the best legal spot's reach). Not in
        no-sell modes (CHIMPS) - there only the pop counts are read, so a
        dead tower's plan upgrades can move (_redirect_dead_upgrade) - not
        while lives are falling, never the last real tower. Returns True
        when one was sold.

        Nor for reach when no legal spot of the kind reaches the track
        painted now (SELL_MIN_BEST_CELLS: a path-phase map's idle lane).

        Nor while the defence is in trouble (_sale_blocked): lives fell in
        one of the last SELL_CALM_ROUNDS rounds, or the damage model rates a
        round of the look-ahead under reinforce.WEAK_MARGIN. Bazaar Reverse
        (2026-11-05) sold bomb1, bomb4 and a3 for "not a single pop" at
        rounds 41-48 while rounds 50-56 were rated 0.34-0.44, and lost
        round 51: a misread pop count, or a tower waiting for bloons on its
        stretch, is no reason to thin a defence that is already short."""
        if lives_dropped:
            self.note_lives_dropped(rnd)
        if lives_dropped or getattr(self, "_sold_round", None) == rnd:
            return False
        from . import placement as PL
        towers = [p for p in self.g.towers.values() if p.kind != "hero"]
        if len(towers) <= 1:
            return False
        for p in towers:
            if not hasattr(p, "placed_round"):
                p.placed_round = rnd
        # 1. a damage tower that popped NOTHING in POP_GRACE_ROUNDS: the map's
        #    reading of the route there is wrong (Water Park: a tack "below the
        #    slide", where the map file put the second route). The pop count
        #    is read in no-sell modes too: nothing is sold there, but the
        #    plan's upgrades for such a tower move to a fresh one
        #    (_redirect_dead_upgrade)
        for p in towers:
            if p.kind in self.BUFFERS or p.kind in ("farm", "spike") or self._aimed_by_plan(p):
                continue
            if rnd - p.placed_round < self.POP_GRACE_ROUNDS or (getattr(p, "pops", 0) or 0) > 0:
                continue                    # too new to judge, or proven to pop: no more clicks
            if getattr(p, "pops_round", -1) < rnd - 2:
                if not self._reachable(p):
                    continue                # under a shut pane: read in its own pane's round
                if self.g.select(p):        # its panel shows the pop count (Game._read_pops)
                    self.g.deselect(p)
                    p.pops_round = rnd
                    # two reads of 0, rounds apart, before a sale: one misread is not proof
                    p.zero_reads = getattr(p, "zero_reads", 0) + 1 if getattr(p, "pops", None) == 0 else 0
                break                       # one panel read per round at most
            if self._dead(p):
                if self.no_sell:
                    continue                # CHIMPS: it stays; its plan steps go elsewhere
                return self._sell_and_avoid(p, rnd, f"not a single pop in {rnd - p.placed_round} rounds")
        if self.no_sell:
            return False
        # 2. a buffer with no damage tower in its radius;
        # 3. a damage tower whose range barely reaches the track
        for p in towers:
            if p.kind in self.BUFFERS:
                cx, cy = self.m.frac_to_cell(p.x, p.y)
                if len(self._damage_towers()) >= 2 and self._buffed(p.kind, cx, cy) == 0:
                    return self._sell_and_avoid(p, rnd, "nothing in its radius to buff")
                continue
            if p.kind in ("farm", "spike") or T.TOWERS.get(p.kind, {}).get("range") is None:
                continue   # income, exit and global-range towers stay
            if self._map_wide_now(p):
                continue   # an Advanced Intel sub shoots what the others see, wherever it stands
            if self._on_platform(p):
                continue   # it rides a moving platform: what it reaches changes every round
            reach = self._reach(p.kind)
            valid = PL.valid_spots(self.m, p.kind, removed=tuple(self.removed))
            if reach is None or valid is None:
                continue
            valid = self._offerable(valid)   # only cells a tower could be moved to
            if not valid.any():
                continue
            best = float(reach[valid].max())
            if best < self.SELL_MIN_BEST_CELLS:
                continue   # no spot of this kind reaches today's track: nowhere better to go
            cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
            if reach[cy, cx] < self.SELL_REACH_SHARE * best:
                return self._sell_and_avoid(p, rnd, f"reaches {reach[cy, cx]:.0f} of best "
                                                    f"{best:.0f} track cells")
        return False

    @staticmethod
    def _map_wide_now(p):
        """Does tower p, at its current crosspath, work map-wide in the damage
        model (dps_model.profile(...).is_global)? A sub with Advanced Intel
        (2-x-x) shoots any bloon another tower sees, so its own range says
        nothing about its worth: Erosion Reverse sold three of them."""
        try:
            from . import dps_model as D
            prof = D.profile(p.kind, tuple(int(t) for t in p.tiers))
            return bool(prof is not None and prof.is_global)
        except Exception:
            return False

    # Cells around a sold tower's spot that its kind may not use again this game.
    SOLD_SPOT_CELLS = 3

    def _sell_and_avoid(self, p, rnd, reason=""):
        """Sell p, and keep its kind off that spot (and the cells around it)
        for the rest of the game. Every way of choosing a spot skips
        failed_spots, so a tower sold as useless is never bought again in
        the same place: on Cargo Double HP a Super Monkey was sold and
        placed back every round from 69 to 75, on Glacial Trail Medium a
        camo-answer Mermonkey within the same round.

        reason: why sell_useless sells it, for the log and the journal.
        Returns False without selling while _sale_blocked(rnd), or while a
        shut pane covers p (Covered Garden, _reachable): the click would hit
        the glass. The spot is avoided only once the sale went through: a
        sale that never happened left the spot barred for a tower that still
        stood on it (audit 2026-11-12)."""
        if not self._reachable(p):
            log.info("keeping %s (%s) for now although %s: a shut pane covers it", p.tid, p.kind, reason)
            return False
        blocked = self._sale_blocked(rnd)
        if blocked:
            log.info("keeping %s (%s, $%d spent) although %s: %s", p.tid, p.kind,
                     getattr(p, "spent", 0), reason, blocked)
            self._sold_round = rnd      # judged for this round: no more looks until the next
            return False
        log.warning("selling %s (%s, $%d spent): %s", p.tid, p.kind, getattr(p, "spent", 0), reason)
        self._sold_round = rnd
        with self.why("sell_useless", reason, tower=p.tid, spent=getattr(p, "spent", 0)):
            sold = bool(self.g.sell(p))
        if sold:
            self._avoid_spot(p)
        return sold

    def _avoid_spot(self, p):
        """Keep p's kind off its spot (and SOLD_SPOT_CELLS around it) for the
        rest of the game: every way of choosing a spot skips failed_spots."""
        cx, cy = (int(round(v)) for v in self.m.frac_to_cell(p.x, p.y))
        r = self.SOLD_SPOT_CELLS
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dy * dy <= r * r:
                    self.failed_spots.add((p.kind, cx + dx, cy + dy))

    def _dead(self, p):
        """Is p a damage tower that has popped nothing since it was placed, by
        sell_useless's rule: ZERO_POP_READS reads of 0 from its panel, rounds
        apart, once it had POP_GRACE_ROUNDS to prove itself? Never the only
        tower that pops a bloon property (_sole_answer, said once)."""
        if p.kind in self.BUFFERS or p.kind in ("farm", "spike", "hero") or self._aimed_by_plan(p):
            return False
        if getattr(p, "zero_reads", 0) < self.ZERO_POP_READS or getattr(p, "pops", 0) != 0:
            return False
        needed = self._sole_answer(p)
        if needed:
            note = ("sole-answer", p.tid)
            if note not in self._notes():
                self.noted.add(note)
                log.info("keeping %s (%s) with no pops read: the only tower that pops %s",
                         p.tid, p.kind, needed)
            return False
        return True

    def _aimed_by_plan(self, p):
        """Does a plan step give p a target point (`do: target` with
        `point`)? Such a tower fires where the build wants, which may be off
        the track (the Cave Monkey's Mortars pop nothing on purpose), so its
        pop count says nothing: it is never sold or replaced as dead."""
        return any(st.get("do") == "target" and st.get("point") is not None
                   and (st.get("id") == p.tid or (not st.get("id") and st.get("kind") == p.kind))
                   for st in getattr(self, "plan", None) or ())

    def _redirect_dead_upgrade(self, step, cash, rnd):
        """A plan upgrade for a tower that pops nothing (_dead) goes to a fresh
        tower of its kind instead: the dead one is renamed out of the step's
        id (its spot is avoided from now on), a `place` step for the id is
        kept in self.redirected and tried in its place until a tower stands
        under the id again - then this and every later step for the id lands
        on the new tower. Returns try_step's result for the placement, or
        None when the step is not one to redirect. While the stand-in is not
        placed, _first_step_cost and _sim_step price the step as that
        placement (plus the tiers), so the waiting plan step's claim
        (plan_claim) and an answer's hold (_steps_cost) count the right sum.

        Ancient Portal Impoppable (2026-11-05): n2, a ninja placed at round 6
        on the walled left lane that bloons never use (the saved map model
        still painted it as track), read 0 pops from round 40 to the loss at
        94. The plan upgraded it to 2-0-4 Sticky Bomb all the same ($10,920
        on the tower in all) and the strategy's MOAB, BFB and ZOMG answers
        all named it; sell_useless could not sell it because the look-ahead
        of a one-life game is never calm (_sale_blocked). A plan upgrade never
        asked whether its tower pops anything. In no-sell modes (CHIMPS) the
        dead tower stays, but the upgrades move all the same."""
        tid = step.get("id")
        if not tid:
            return None
        if getattr(self, "max_purchased", None) is not None:
            # a build that may buy only so many towers (2TC) cannot buy a
            # stand-in: the cap would refuse it and the plan's upgrades for
            # the id would wait on it for the rest of the game
            return None
        redirected = getattr(self, "redirected", None)
        if redirected is None:
            redirected = self.redirected = {}
        p = self.g.towers.get(tid)
        if p is not None:
            if not self._dead(p):
                return None
            if self._planned_spot_kept(p, tid):
                return None
            if getattr(p, "renamed_dead", False) or tid not in self._build_ids():
                # No build step waits for this id, so there is nothing to
                # place anew - and a tower that pops nothing gets no upgrade.
                # The fill expands "upgrade every wizard" to one step per
                # standing wizard, named by its current id, and that id is
                # either a surplus/fill tower's own or the fresh name a dead
                # tower was given here. Water Park Magic Monkeys Only
                # (2026-11-05, lost round 63): each pass over the fill renamed
                # the same dead wizards and ninjas once more (wizard68 ->
                # wizard72 -> ... -> wizard103, 130 renames), stamped another
                # avoided disc around them and tried a placement that found no
                # spot - 111 steps "given up", and the game ended as a
                # placement defeat.
                return "skip"
            new = self._new_tid(p.kind)
            self.g.towers[new] = self.g.towers.pop(tid)
            p.tid = new
            p.renamed_dead = True       # renamed once: never again under its new name
            self._rekey_tower(tid, new)
            self._avoid_spot(p)
            place = next((dict(st) for st in self.plan if st.get("do") == "place" and st.get("id") == tid),
                         {"do": "place", "kind": p.kind, "role": "dps"})
            place.pop("at", None)           # the exact spot was the dead one
            place["id"] = tid
            redirected[tid] = place
            log.warning("%s (%s, $%d spent) has not popped a single bloon in %d rounds: its plan "
                        "upgrades go to a fresh %s instead - it is %s from now on, the plan places %s anew",
                        tid, p.kind, getattr(p, "spent", 0), (rnd or 0) - getattr(p, "placed_round", rnd or 0),
                        p.kind, new, tid)
        elif tid not in redirected:
            return None
        # the journal keeps the reason of whoever asked for the upgrade (the
        # plan, an answer, surplus): only a bare call names the plan
        outer = getattr(self.g, "why", None)
        with (contextlib.nullcontext() if outer else
              self.why("plan", f"placing {tid} anew for its upgrade", step=dict(redirected[tid]))):
            r = self._try_place(redirected[tid], cash)
        if tid in self.g.towers:
            redirected.pop(tid, None)
            # The stand-in stands, but the upgrade step is not done: it must
            # keep its place and take the new tower to its target over the
            # next ticks. "bought" moves the plan past the step; "progress"
            # counts as a purchase and keeps it. Lost Crevasse CHIMPS
            # (2026-11-07 18:29): the dead r1's step "r1 -> 5-0-2" placed a
            # fresh r1, the placement's "bought" passed the step, and the new
            # r1 stood at 0-0-0 to the round-95 loss - the Glaive Lord was
            # never bought. A "done" (the id already stood) goes on to the
            # plain upgrade (None).
            if r == "bought":
                return "progress"
            if r == "done":
                return None
        return r

    def _planned_spot_kept(self, p, tid):
        """Does a plan_first build keep tower `tid` although its pop count
        reads 0? Yes when the build's own place step for it names an exact
        spot (`at`) and the tower stands there: a hand-written build's spots
        were checked against the track, and the zero has been wrong three
        times in one evening. Spring Spring CHIMPS (2026-11-07 19:38): r1, a
        4-0-2 boomerang on a spot reaching both lanes, read 0 pops nine
        rounds after placement and its Glaive Lord step went to a fresh
        0-0-0 boomerang; Lost Crevasse (18:29) and Spring Spring (17:12)
        lost their Glaive Lords the same way. The tower keeps its upgrades;
        the zero is logged once (Game._read_pops saves the crop)."""
        if not self.plan_first():
            return False
        place = next((st for st in self.plan if st.get("do") == "place" and st.get("id") == tid), None)
        at = place.get("at") if place else None
        if not at or len(at) != 2:
            return False
        if abs(p.x - float(at[0])) > 0.05 or abs(p.y - float(at[1])) > 0.05:
            return False            # it stands elsewhere (a refused spot moved it): the rule applies
        note = ("planned-zero", tid)
        if note not in self._notes():
            self.noted.add(note)
            log.warning("%s (%s) reads 0 pops but stands on the build's own spot %s - kept, "
                        "its upgrades stay with it", tid, p.kind, at)
        return True

    def _rekey_tower(self, old, new):
        """Move the per-tower state keyed by a tower's id from `old` to `new`
        when the tower is renamed, so that the fresh tower that takes the old
        id starts clean: the executor's closed paths (capped), panel prices,
        failed clicks and unread prices, and the game's own closed paths
        (Game.closed, never clicked again once seen closed, and the blank
        reads that lead there, Game._closed_misses) - n2 2-0-4 had its middle
        path closed; a fresh n2 must not inherit that."""
        game = getattr(self, "g", None)
        for keys in (getattr(self, "capped", None), getattr(game, "closed", None)):
            for k in [k for k in (keys or ()) if k and k[0] == old]:
                keys.discard(k)
                keys.add((new,) + tuple(k[1:]))
        for d in (getattr(self, "panel_price", None), getattr(self, "upgrade_fails", None),
                  getattr(self, "unread_until", None), getattr(game, "_closed_misses", None)):
            for k in [k for k in (d or {}) if k and k[0] == old]:
                d[(new,) + tuple(k[1:])] = d.pop(k)

    # Rounds after a loss of lives in which nothing is sold as useless.
    SELL_CALM_ROUNDS = 3

    def note_lives_dropped(self, rnd):
        """Remember that lives fell in round rnd (tick and sell_useless call
        this): selling waits SELL_CALM_ROUNDS rounds after the last drop."""
        if rnd is None:
            return
        drops = getattr(self, "drop_rounds", None)
        if drops is None:
            drops = self.drop_rounds = []
        if not drops or drops[-1] != rnd:
            drops.append(rnd)
            del drops[:-self.SELL_CALM_ROUNDS]     # only the last few count

    def lives_fell_lately(self, rnd, rounds=None):
        """True when lives fell in round rnd or in one of the `rounds` - 1
        before it (SELL_CALM_ROUNDS by default)."""
        if rnd is None:
            return False
        rounds = self.SELL_CALM_ROUNDS if rounds is None else rounds
        return any(0 <= rnd - r < rounds for r in getattr(self, "drop_rounds", ()))

    def _sale_blocked(self, rnd):
        """Why no tower may be sold as useless now, or None: lives fell
        lately, or the damage model rates a round of the look-ahead (the
        rounds reinforce.py rates) under reinforce.WEAK_MARGIN. Without a
        forecast only the lives count."""
        if self.lives_fell_lately(rnd):
            return f"lives fell in the last {self.SELL_CALM_ROUNDS} rounds"
        worst = self.lookahead_worst(rnd)
        if worst is not None and worst[0] < RF.WEAK_MARGIN:
            return f"the damage model rates round {worst[1]} at {worst[0]:.2f}"
        return None

    def _upgrade_failed(self, p, path, cash):
        """Book-keeping after Game.upgrade said no (see its fail_reason)."""
        reason = self.g.fail_reason
        price = getattr(self.g, "last_price", None)
        if reason == "xp":
            # locked behind tower XP we do not have (yet)
            self.capped.add((p.tid, path))
            if self.account and self.g.locked_seen:
                self.account.note_locked(*self.g.locked_seen)
        elif reason == "capped":
            self.capped.add((p.tid, path))   # the panel shows the path closed or maxed
        elif reason == "unread":
            # no price on a path its tiers allow: likelier a misread - another
            # look in a while (three blank looks close it, Game._path_closed)
            self.unread_until[(p.tid, path)] = time.time() + UNREAD_RETRY_S
        elif reason == "drift":
            pass   # tiers corrected from the panel prices: the next tick re-plans
        elif reason == "cash" and price and cash is not None and price > cash:
            # the panel asks more than the price table: save up for that price
            # instead of opening the panel again on every tick
            self.panel_price[(p.tid, path, p.tiers[path - 1] + 1)] = price
            self.wait_cost = price
        elif reason == "select":
            self._forget_if_missing(p)
        else:
            fails = self.upgrade_fails.get((p.tid, path), 0) + 1
            if reason == "noeffect" and (getattr(self, "rules", None) or {}).get("one_life"):
                # With one life only real clicks count: Game.upgrade answers
                # "noeffect" without clicking while it holds a retry back, and
                # four such answers in four ticks closed the village discount
                # path for the game (Castle Revenge Impoppable, see
                # _set_aside_blocked).
                clicks = self._noeffect_clicks(p.tid, path)
                if clicks is not None:
                    fails = clicks
            self.upgrade_fails[(p.tid, path)] = fails
            if fails >= 4:
                self.capped.add((p.tid, path))  # give up on it this game only

    def _noeffect_clicks(self, tid, path):
        """How many times Game.upgrade really clicked (tid, path) without the
        tier being bought, from the retry book it keeps (Game._retry_at:
        (until, reason, tries)); None when the game keeps no such book."""
        book = getattr(self.g, "_retry_at", None)
        if not isinstance(book, dict):
            return None
        held = book.get((tid, path))
        return held[2] if held and held[1] == "noeffect" else 0

    def _forget_if_missing(self, p):
        """Selecting p failed. MAX_SELECT_FAILS failures in a row mean it is
        not on the map (a purchase the game never made: on Ancient Portal a
        phantom ninja failed 8 selections of ~3 s each). Forget it, so that
        defended() stops counting it and a plan tower gets placed again.
        `purchased` keeps counting it: if it does exist after all, a tower
        cap must still include it. Returns True when it was forgotten.

        Not on maps that freeze towers (dps_model.TOWER_FREEZE): there a
        tower encased in ice cannot be selected for two rounds, and failed
        selections say nothing about whether it exists. Glacial Trail Medium
        (loss case 20261107_011729): every tower went up in the Fast Track
        round 15, so all of them froze together in round 25; the dart opener
        failed two selections, was forgotten as "not on the map", and its
        place step was queued again with no spot left - while it stood there
        frozen. It thaws on its own and is selected again then.

        A tower on a moving platform (Sanctuary) gets PLATFORM_SELECT_SPARE
        more tries: its spot follows the platform (carried.py), but a click
        in the second the platforms slide at a round's start misses.

        A tower on a turning gear (Geared) is forgotten only once it has
        failed in GEAR_SELECT_ROUNDS different rounds. The match turns its
        remembered spot when the Play button comes back (Match._follow_round_
        end), but the gear turns when the round's last bloons are gone; with
        bloons still on the track the click lands where the tower will be,
        not where it is. Geared Impoppable (2026-12-06 16:13, loss case
        20261206_164050): o1 failed at rounds 45 and 46 ("bloons still seen
        after 41 s"), s3 twice in round 94's long BFB tail, one select after
        a success; each was forgotten, bought again and its tiers re-bought,
        and the plan was ten steps behind when round 95 leaked.

        Nor a tower on ground a cycling pane covers (Covered Garden), while
        its pane is shut (_reachable): a click there hits the glass. Audit
        2026-11-12: the pop-count read, sell_useless and _recheck_doubtful
        clicked such towers, and two failures forgot a standing tower and
        queued its purchase again."""
        melt = getattr(self, "melt_check", None)   # Match._melt_check: ground melted early
        if melt is not None and p.kind != "hero" and melt(p):
            return True
        if not self._reachable(p):
            return False   # Covered Garden: the glass over it, not its absence, failed the click
        if p.kind != "hero" and self._on_gear(p) and len(self._fail_rounds(p)) < self.GEAR_SELECT_ROUNDS:
            return False
        limit = self.MAX_SELECT_FAILS + (self.PLATFORM_SELECT_SPARE if self._on_platform(p) else 0)
        if p.kind == "hero" or getattr(p, "select_fails", 0) < limit:
            return False
        from . import dps_model as D   # imported here, like the other model uses in this file
        if D.tower_uptime(getattr(self.m, "name", "")) < 1.0:
            if p.select_fails == self.MAX_SELECT_FAILS:   # say it once per streak
                log.info("%s (%s) could not be selected %d times in a row - this map freezes "
                         "towers, so it is kept until it thaws", p.tid, p.kind, p.select_fails)
            return False
        self.g.towers.pop(p.tid, None)
        log.warning("%s (%s) could not be selected %d times in a row - not on the map; forgotten",
                    p.tid, p.kind, p.select_fails)
        step = next((s for s in self.plan[:self.idx]
                     if s.get("do") == "place" and s.get("id") == p.tid), None)
        if step is not None:
            self.plan.insert(self.idx, dict(step))   # placed again before its upgrades
        return True

    def ground_lost(self, lost):
        """The map destroyed the ground under some towers (Erosion's ice
        melts after rounds 18, 36, 54 and 72, and the game removes every tower
        that stood on it). Forget those towers and queue their plan steps
        again - the place step and the upgrades already made - so the same
        build goes back up beside the new path, on ground that lasts until
        the new phase ends (ground_horizon). Towers the plan did not name
        (threat answers, reinforcements) are just forgotten: the damage
        model asks for them again if the defence needs them.

        `lost`: bool grid of the destroyed cells (mapgeom.lost_ground).
        Returns the ids of the forgotten towers."""
        if lost is None:
            return []
        h, w = lost.shape
        gone = []
        for tid, p in list(self.g.towers.items()):
            if p.kind == "hero":
                continue   # placed on whole-game ground (_legal_cells)
            cx, cy = self.m.frac_to_cell(p.x, p.y)
            if 0 <= cy < h and 0 <= cx < w and lost[cy, cx]:
                self.g.towers.pop(tid, None)
                gone.append(tid)
        if not gone:
            return gone
        if (getattr(self, "strat", None) or {}).get("rebuild_lost") is False:
            # the plan buys each phase's defence itself (an optimizer plan for
            # Erosion: MapSetup.set_round): its destroyed towers' steps are not
            # queued again - their pins are water now, and rebuilt by role they
            # spent the cash the next phase's own towers were planned on
            log.warning("the map destroyed the ground under %s - forgotten (the plan buys "
                        "the next phase's towers itself)", ", ".join(gone))
            self.track_changed()
            return gone
        redo = [dict(s) for s in self.plan[:self.idx]
                if s.get("id") in gone and s.get("do") in ("place", "upgrade")]
        self.plan[self.idx:self.idx] = redo
        self._rebuild_steps = redo      # see rebuild_pending
        log.warning("the map destroyed the ground under %s - forgotten; %d plan steps queued "
                    "again to rebuild them", ", ".join(gone), len(redo))
        self.track_changed()
        return gone

    def rebuild_pending(self):
        """True while plan steps queued again by ground_lost are still ahead
        in the plan: the map took the defence and it is not back up yet.
        The match keeps Play waiting longer for such a rebuild
        (Match._hold_for_crisis). A step that was bought, given up or set
        aside is behind the plan's index and no longer counts."""
        ahead = self.plan[self.idx:]
        left = [s for s in getattr(self, "_rebuild_steps", ()) if any(s is q for q in ahead)]
        self._rebuild_steps = left
        return bool(left)

    def _recheck_doubtful(self):
        """When no verified tower is left (defended() False) but one of them is
        only doubtful (its last selection failed), select it again: it either
        shows up (verified again) or, failing twice, is forgotten. Rounds do
        not start while defended() is False, so this must not wait."""
        if self.defended():
            return
        for p in list(self.g.towers.values()):
            if p.kind != "hero" and not getattr(p, "verified", True):
                if not self._reachable(p):
                    # its failed select was a click on shut glass (Covered
                    # Garden): that proves nothing, and no round would start
                    # to open the pane while it stays doubtful
                    log.info("%s (%s) stands under a shut pane - counted as standing", p.tid, p.kind)
                    p.verified = True
                    continue
                if self.g.select(p):
                    self.g.deselect(p)
                else:
                    self._forget_if_missing(p)
                return

    MIN_LEAD = 3             # rounds ahead a property answer is bought at the latest
    MIN_LEAD_ONE_LIFE = 5    # Impoppable/CHIMPS: one leak loses, so start earlier
    MAX_LEAD = 10            # never hold the plan for a threat further away than this
    FIRST_BLIMP_LEAD_FACTOR = 2  # the game's first blimp round is checked this much earlier ...
    FIRST_BLIMP_HOPELESS = 0.3   # ... when the damage model rates it under this
    FIRST_BLIMP_SHORT_START = 20 # ... and the game started fewer rounds than this before it

    LEAD_MARGIN = 1.25       # count on only 80 % of the income still to come
    PLAN_FIRST_FACTOR = 1.5  # follow the plan when it covers the threat for <= 1.5x ...
    PLAN_FIRST_SLACK = 300   # ... (or <= $300 more than) the cheapest answer
    HOLD_MAX_S = 30.0        # longest wait between rounds to buy an affordable answer
    RAMP_OK = 1.0            # blimp damage in reach / blimp HP a round brings
    RAMP_OK_LETHAL = 1.4     # ... when the round's blimps leaking would end the game (ramp_bar)
    RAMP_OK_ONE_LIFE = 2.5   # ... with one life (Impoppable, CHIMPS): any blimp through ends it
    RAMP_PANIC = 0.4         # below this, the round before, buy blimp damage even mid-plan
    # The damage model's margin at which a blimp round counts as held, whatever
    # the blimp check says: the bar every map build is checked against (the
    # defence still holds at half strength).
    RAMP_MODEL_SAFE = 2.0
    DEFAULT_TRACK = 600.0    # world units of track when the map geometry is unknown
