"""Abilities, off-screen recovery, the mouse's resting place and how a game ends."""
import time

from . import freeplay as FP
from . import hudstate
from . import journal
from . import towers as T
from .match_support import AUTO_START_ROUNDS
from .match_support import PARK_EVERY
from .match_support import PARK_SLACK
from .match_support import _hero_id
from .match_support import densest_track_point
from .match_support import log
from .vision import norm


class MatchEndMixin:
    def _abilities(self, rnd, dropped=False):
        """Press the ability hotkeys the planner picks (see abilities.py)."""
        try:
            self.abil.update_towers(list(self.g.towers.values()), rnd)
            keys = self.abil.decide(time.time(), rnd, self._in_round, lives_dropped=dropped,
                                    crisis=self._in_crisis(rnd))
        except Exception:  # never let ability bookkeeping end a game
            log.exception("ability planner failed")
            return
        for key, name, reason in self.abil.last_fired:
            (log.info if reason != "cooldown" else log.debug)("ability %d (%s): %s", key, name, reason)
        for key in keys:
            self.g.ability(key)

    # Screens that only exist outside a game: seeing one of these a few times
    # in a row means the game already ended (e.g. a click meant for the map
    # landed on the defeat screen's Home button).
    MENU_SCREENS = ("main_menu", "map_select", "difficulty", "mode_select", "monkeys_menu", "title", "legends")
    # Unknown screens in a row before every UNKNOWN_BACK_EVERY-th click goes
    # to the top-left back arrow instead of the centre: a full-screen
    # announcement continues on a click anywhere, but a menu page only
    # leaves by its back arrow (in a match that corner is the lives counter,
    # where a click does nothing).
    UNKNOWN_BACK_EVERY = 5
    BACK_ARROW = (0.044, 0.055)

    def _off_screen(self, st=None):
        st = st or self.menus.identify()
        log.info("off game screen: %s", st)
        if st == "victory":
            return st
        if st == "defeat":
            # a defeat needs evidence: lives near zero (the Legends page once
            # read as "defeat" with all 200 lives - a game that had been WON).
            # The card itself is evidence too: in Double HP MOABs one leaked
            # MOAB takes 75 lives at once, so the counter never neared zero
            # (Cargo, 2026-11-03).
            lives = self._lives.median()
            if lives is None or lives <= 20 or self._defeat_card():
                return st
            log.warning("'defeat' read with %s lives - not believed", lives)
        if st in self.MENU_SCREENS:
            self._menu_reads = getattr(self, "_menu_reads", 0) + 1
            if self._menu_reads >= 3:
                lives = self._lives.median()
                outcome = "defeat" if lives is None or lives <= 20 else "abandoned"
                log.warning("back at the menus mid-game (%s; last lives %s) - recording %s", st, lives, outcome)
                return outcome
        else:
            self._menu_reads = 0
        if st != "unknown":
            self._unknown = 0
        if st in ("level_up", "hero_unlock"):
            self.menus.handle_level_up()  # both continue with a click
            if st == "hero_unlock" and self.account is not None:
                for w in self.menus.words:
                    hid = _hero_id(w.text)
                    if hid:
                        self.account.unlocked_heroes.add(hid)
                        self.account.save()
                        log.info("hero unlocked: %s", hid)
        elif st == "tower_choice":
            name = self.menus.handle_tower_choice(self.on_tower_choice or (lambda c, o: None))
            tid = T.find_tower(name) if name else None
            if tid and self.account is not None:
                self.account.unlock_tower(tid)
                self.account.save()
                log.info("unlocked tower %s", tid)
                if len(getattr(self.menus, "last_offered", [])) == 1:
                    # nothing else was offered: the rest of this category is owned
                    cat = T.TOWERS[tid]["category"]
                    for k, t in T.TOWERS.items():
                        if t["category"] == cat and k not in T.GIFT_BOX_TOWERS:
                            self.account.unlocked_towers.add(k)
                    self.account.save()
        elif st == "save_choice":
            # "Choose which save" (This Device / On the Cloud): keep the
            # local save, never the cloud one (Peninsula Impoppable,
            # 2026-11-12, where it passed for reward cards)
            self.menus.handle_save_choice()
        elif st in ("collection_event", "reward_cards", "insta_reward"):
            # free reward screens: Alpine Run Impoppable's round-100 win put an
            # "INSTA MONKEY!" card up, and with no case here the loop read it
            # 400 times in 8 minutes without a click (2026-11-04 11:17)
            self.menus.handle_collection_event()
        elif st == "upgrade_tree":
            self.g.leave_tree()
        elif st == "pause":
            self.menus.click_word("continue")
        elif st == "in_game":
            # identify() only checks the Play button's shape; Game.in_game also
            # wants it lit. Shape there but dimmed means a popup covers the
            # match: close it if it has a plain button (never a paid one).
            if not self.g.in_game():
                self.menus.dismiss_popup()
            return None
        else:
            if not self.menus.dismiss_popup():
                # full-screen announcements (new hero, rewards) continue on click
                self._unknown = getattr(self, "_unknown", 0) + 1
                from .menus import page_forbidden
                if self._unknown >= 3 and not page_forbidden(self.menus.words):
                    if self._unknown % self.UNKNOWN_BACK_EVERY == 0:
                        log.info("unknown screen x%d - trying the back arrow", self._unknown)
                        self.menus.inp.click(*self.BACK_ARROW)
                    else:
                        log.info("unknown screen x%d - clicking to continue", self._unknown)
                        self.menus.inp.click(0.5, 0.5)
                time.sleep(0.8)
        return None

    def _park_point(self):
        """Screen spot over the busiest stretch of track: the track cell with
        the most track around it (a bend or a stretch where lanes meet), so
        a tower aiming at the cursor fires into the thick of the bloons.

        Kept with the heat grid it was found on, and found again once the
        model's track is a new grid: mapgeom.repaint_track paints a new
        one when Erosion's bloons change path, and the Dartlings and helis
        kept aiming at the old path all game (audit 2026-11-12)."""
        heat = getattr(self.m, "heat", None)
        if self._park is None or self._park[0] is not heat:
            point = densest_track_point(self.m)
            if point is None:
                return None
            self._park = (heat, point)
        return self._park[1]

    def _park_cursor(self, now):
        """Rest the cursor on the busiest track while something follows it
        (a Dartling Gunner not locked on a point, or a heli whose targeting
        is not set yet)."""
        if now - self._t_park < PARK_EVERY:
            return
        self._t_park = now
        towers = self.g.towers.values()
        if not any((p.kind == "dartling" and getattr(p, "aim", None) != "point")
                   or (p.kind == "heli" and getattr(p, "aim", None) not in ("lock", "pursuit"))
                   for p in towers):
            return
        spot = self._park_point()
        if spot is None:
            return
        import win32api
        x, y = self.g.s.to_px(*spot) if hasattr(self.g, "s") else (None, None)
        if x is not None:
            cx, cy = win32api.GetCursorPos()
            if abs(cx - x) <= PARK_SLACK and abs(cy - y) <= PARK_SLACK:
                return                        # already resting there
        self.g.inp.move(*spot, fast=True)

    DEFEAT_READS = 15    # this many defeat screens in a row count as a defeat, whatever the lives read

    def _defeat_card(self):
        """True when the last OCR read shows the defeat card itself: "Bloons
        Leaked", or "Defeat" next to its Restart / Review Map buttons. These
        appear nowhere else. On 2026-10-27 the lives counter behind the card
        read "1" and the bot ignored a real defeat for ten minutes."""
        words = {norm(w.text) for w in self.menus.words}
        return any("bloonsleaked" in w for w in words) or (
            any("defeat" in w for w in words) and any(k in w for w in words for k in ("restart", "reviewmap")))

    def _real_end(self, st, f):
        """A defeat needs the lives counter to agree: a word like 'defeat' can
        show up in tower/upgrade panels and once made the bot quit three games
        it was winning at full lives."""
        if st != "defeat":
            self._defeat_reads = 0
            return True
        self._defeat_reads = getattr(self, "_defeat_reads", 0) + 1
        if self._defeat_card() or self._defeat_reads >= self.DEFEAT_READS:
            return True
        lives = self.g.hud.lives(f) if f is not None else None
        known = self._lives.median()
        if lives and lives > 0 and (known is None or known > 0):
            hits = [w.text for w in self.menus.words
                    if any(k in norm(w.text) for k in ("defeat", "gameover", "bloonsleaked", "youlost"))]
            log.warning("ignoring 'defeat' screen: lives still %s (matched %s)", lives, hits)
            if self._defeat_reads == 1:           # one picture per false alarm, not one every 2 s
                try:
                    import cv2
                    cv2.imwrite(f"logs/false_defeat_{int(time.time())}.png", f)
                except Exception:
                    pass
            return False
        return True

    def _finish(self, outcome, rnd):
        fp = self._freeplay()
        if fp is not None:
            if outcome == "victory" and fp.turn(self.g, self.menus, self.ex, self._lives.confirmed):
                raise FP.Continue()
            outcome = fp.final_outcome(outcome, self.stats)    # a freeplay game was won before it
        try:
            from .maplearn import record_spot_results
            record_spot_results(self.m, list(self.g.towers.values()))
        except Exception:
            log.exception("spot learning failed")
        self.tracer.end_round()
        self.m.save()
        self._watch_round_end(rnd)
        if outcome == "victory":
            self.tower_xp.round_end(rnd, list(self.g.towers.values()))   # the last round paid too
        self.stats["tower_xp"] = self.tower_xp.rounded()
        # plan steps given up for this game (journal), and those among them the
        # game refused spots for: the runner notes a lost game with any of
        # the latter as placement trouble on the map
        counts = self.ex.given_up_counts() if hasattr(self.ex, "given_up_counts") else None
        if counts is not None:
            # the build's own steps; threat answers and fills apart (one
            # threat tries a new tower of every kind: Sanctuary 2026-11-09
            # counted 130 of its 145 "plan steps given up" that way)
            self.stats["steps_given_up"] = counts["plan"]
            self.stats["answers_given_up"] = counts["other"]
        else:
            self.stats["steps_given_up"] = len(getattr(self.ex, "dead_steps", ()))
        self.stats["steps_refused"] = len(getattr(self.ex, "refused_dead_steps", ()))
        if self.depths:
            # the deepest point bloons reached in any round (bloonwatch.py)
            self.stats["bloon_depth"] = max(s["deepest"] for s in self.depths)
        self._count_last_lives(outcome)
        self.stats.update(outcome=outcome, round=rnd, minutes=(time.time() - self.stats["start"]) / 60)
        if not self._idle_seen and self.stats.get("rounds", 0) >= AUTO_START_ROUNDS                 and not self.ex.rules.get("continuous"):
            log.warning("the Play button was never idle in %d rounds: BTD6's Auto Start setting looks "
                        "ON, so the bot cannot hold a round to buy - turn it off in the game's settings",
                        self.stats["rounds"])
            self.stats["auto_start"] = True
        cause = self._journal_end(outcome, rnd)
        hudstate.end_game()
        if cause:
            log.info("game over: %s (cause: %s - %s)", self.stats, cause["category"], cause["evidence"])
        else:
            log.info("game over: %s", self.stats)
        return self.stats

    def _count_last_lives(self, outcome):
        """A defeat means the lives went to 0: the lives the tracker still
        trusted were lost too, even when it never confirmed the drop. Mesa
        ABR (2026-11-09, loss case 20261109_120238): round 27's 250 camo
        bloons took all 100 lives within ten seconds of the round's start,
        the Defeat card came before a falling read was confirmed, and the
        loss report said "lives lost: 0"."""
        if outcome != "defeat":
            return
        left = self._defeat_left = self._lives_left_at_defeat()
        if left > 0:
            self.stats["lives_lost"] = self.stats.get("lives_lost", 0) + left

    def _lives_left_at_defeat(self):
        """The lives a defeat took that the tracker never counted: at least
        what it still trusted, and at least the mode's starting lives less
        the leaks it did count - a defeat ends at 0, so the whole start went.

        The tracker alone undercounts fast defeats. It is fed only between
        purchases once the opening build is done, and its first read sets the
        count: Flooded Valley ABR (2026-11-09 21:12) lost 100 lives in five
        seconds right after the build, the tracker held 10 (one low read) and
        the report said 10 lost; Flooded Valley Apopalypse (21:20) leaked
        from 150 to 53 during the 40-second opening build (Apopalypse sends
        bloons from the start), the first read was 53 and the report said 53."""
        lives = getattr(self, "_lives", None)
        left = (lives.confirmed if lives is not None else None) or 0
        start = (getattr(self.ex, "rules", None) or {}).get("lives") or 0
        return max(left, start - self.stats.get("lives_lost", 0), 0)

    def _journal_end(self, outcome, rnd):
        """Write game_end; for a game not won, with its cause of death
        (journal.cause_of_death), returned for the log. A one-life game
        dies before the lives tracker can confirm the drop (a single read
        of 0, then the Defeat card), so a defeat without a leak in the
        journal for its round gets one, inferred, losing the last lives
        the tracker trusted."""
        try:
            if outcome == "defeat" and rnd not in self._leak_rounds:
                # the lives _count_last_lives found still uncounted (it runs
                # first); else what the tracker trusted, else the mode's start
                lives = getattr(self, "_defeat_left", None) or self._lives.confirmed
                if lives is None:
                    lives = (getattr(self.ex, "rules", None) or {}).get("lives")
                self._journal_leak(rnd, lives, 0, inferred=True)
            jr = journal.current()
            cause = None if outcome == "victory" else journal.cause_of_death(jr.events, rnd, self.stats)
            jr.end(outcome=outcome, round=rnd, stats=self.stats, cause=cause)
            return cause
        except Exception:
            log.exception("journal game end failed - carrying on")
            return None
