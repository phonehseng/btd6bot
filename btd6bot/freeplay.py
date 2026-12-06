"""Freeplay after a win, for the one build that needs it (Heavy Investment).

Normal games end at the Victory screen and must keep doing so. A strategy
opts in with a top-level block

    freeplay: {max_minutes: 60, min_lives_share: 0.5}

and Match then asks this module, when the Victory screen shows, whether to
go on (Freeplay.turn). It goes on only while the strategy's `do: paragon`
step is not finished, and only when the calibration file (data/
paragon_ui.json: freeplay.confirmed and leave.confirmed) says the Victory
screen's Freeplay button and the pause menu's way home were confirmed
live. Until then turn() saves the Victory screen (capture-first) and the
game ends as always.

In freeplay the game is left through the pause menu's Home button
(Freeplay.leave) as soon as the paragon step is done or given up, after
max_minutes, or when the lives fall under min_lives_share of what they were
at the win - the medal is already won and nothing is worth a loss. A game
that still ends on the Defeat screen in freeplay is recorded as the win it
was (Freeplay.final_outcome), with the freeplay outcome kept in the stats.

Never the Esc key: the pause menu is opened with the gear button and left
with its own Home button (owner's rule: Esc ends the operator's session).
"""
from __future__ import annotations

import logging
import time

from . import paragon as PG

log = logging.getLogger("freeplay")

# BTD6's buttons on the end screens are icons above their caption; the
# caption itself does not take the click (menus.leave_victory uses the same).
ICON_ABOVE_CAPTION = -0.08
# Rounds the forecast may plan with in freeplay: data/rounds.json ends at 100.
FREEPLAY_END_ROUND = 100


class Continue(Exception):
    """Raised by Match._finish when the game went on into freeplay: the play
    loop starts again from the round now shown."""


class Freeplay:
    """Freeplay decisions for one match (None from for_strategy when the
    strategy does not ask for freeplay)."""

    def __init__(self, opts, calib=None, clock=time.time, sleep=time.sleep):
        self.opts = dict(opts or {})
        self.calib = calib if calib is not None else PG.load_calibration()
        self.clock, self.sleep = clock, sleep
        self.active = False           # in freeplay now
        self.entered_at = None
        self.lives_at_win = None
        self.outcome = None           # how freeplay ended, for the stats

    @classmethod
    def for_strategy(cls, strat, **kw):
        opts = (strat or {}).get("freeplay") if isinstance(strat, dict) else None
        return cls(opts, **kw) if opts else None

    # -- what the calibration allows -----------------------------------------------
    def confirmed(self):
        """Both ends of freeplay were confirmed live (the Freeplay button and
        the way home from the pause menu)."""
        return bool((self.calib.get("freeplay") or {}).get("confirmed")
                    and (self.calib.get("leave") or {}).get("confirmed"))

    @staticmethod
    def paragon_pending(executor):
        """Is a `do: paragon` plan step still ahead of the executor (not yet
        done or given up)?"""
        plan = getattr(executor, "plan", None) or []
        idx = getattr(executor, "idx", 0)
        return any(st.get("do") == "paragon" for st in plan[idx:])

    # -- the Victory screen ------------------------------------------------------------
    def turn(self, game, menus, executor, lives):
        """At the Victory screen: True when the game went into freeplay (the
        caller plays on), False when it ends as usual. Before the screens
        are confirmed it only saves the Victory screen and returns False."""
        if self.entered_at is not None or not self.paragon_pending(executor):
            return False       # once a game: a freeplay that ended is not entered again
        f = game.fresh()
        words = list(getattr(menus, "words", None) or [])
        if not self.confirmed():
            PG.capture(f, words, "victory", {"note": "freeplay not calibrated: the game ends as usual"})
            log.info("freeplay: not calibrated - Victory screen saved, the game ends as usual")
            return False
        fp = self.calib["freeplay"]
        if not menus.click_word(fp.get("button_word", "freeplay"), dy=fp.get("dy", ICON_ABOVE_CAPTION)):
            PG.capture(f, words, "victory_no_freeplay_button")
            log.warning("freeplay: no Freeplay button on the Victory screen - the game ends as usual")
            return False
        self.sleep(1.0)
        # "Freeplay mode: ..." note with an OK button (calibrated words)
        for _ in range(3):
            menus.read()
            PG.capture(game.fresh(), menus.words, "freeplay_note")
            if not menus.click_word(*(fp.get("ok_words") or ["ok"])):
                break
            self.sleep(0.8)
        if not game.in_game():
            PG.capture(game.fresh(), menus.words, "freeplay_not_in_game")
            log.error("freeplay: the match screen did not come back after Freeplay")
            return False
        self.active, self.entered_at, self.lives_at_win = True, self.clock(), lives
        executor.rules = dict(executor.rules, end_round=FREEPLAY_END_ROUND)
        if getattr(game, "hud", None) is not None:
            game.hud.total_rounds = None       # the counter's shape in freeplay is not known
        PG.capture(game.fresh(), [], "freeplay_hud")
        log.info("freeplay: playing on for the Paragon (lives %s)", lives)
        return True

    # -- in freeplay ------------------------------------------------------------------
    def should_leave(self, executor, lives):
        """Time to go home: the paragon step is finished, the time is up, or
        the lives fell under min_lives_share of the win's."""
        if not self.active:
            return False
        if not self.paragon_pending(executor):
            self.outcome = "paragon step finished"
            return True
        if self.clock() - self.entered_at > 60 * float(self.opts.get("max_minutes", 60)):
            self.outcome = "time up"
            return True
        share = float(self.opts.get("min_lives_share", 0.5))
        if lives is not None and self.lives_at_win and lives < share * self.lives_at_win:
            self.outcome = f"lives {lives} of {self.lives_at_win}"
            return True
        return False

    def leave(self, game, menus):
        """Pause (the gear button) and Home. Returns the outcome to record:
        always "victory" - the game was won before freeplay."""
        lay = getattr(game, "lay", {}) or {}
        home = self.calib.get("leave") or {}
        game.close_panels()          # an open upgrade panel shifts the HUD and its gear
        for _ in range(3):
            game.inp.click(*lay.get("gear", (0.828, 0.073)))
            self.sleep(0.8)
            st = menus.identify()
            PG.capture(game.fresh(), menus.words, "pause")
            if st == "pause":
                break
        else:
            log.error("freeplay: the pause menu did not open - the game goes on until it ends")
            return "victory"
        menus.click_word(home.get("word", "home"), dy=home.get("dy", ICON_ABOVE_CAPTION))
        self.sleep(1.0)
        menus.read()
        PG.capture(game.fresh(), menus.words, "after_home")
        for w in home.get("confirm_words") or []:
            if menus.click_word(w):
                break
        menus.wait_for("main_menu", timeout=10)
        log.info("freeplay: left for the main menu (%s)", self.outcome)
        self.active = False
        return "victory"

    def final_outcome(self, outcome, stats):
        """The outcome to record for a game that was in freeplay: the win.
        The freeplay end goes into the stats."""
        if self.entered_at is None:
            return outcome
        stats["freeplay"] = {"ended": self.outcome or outcome,
                             "minutes": round((self.clock() - self.entered_at) / 60, 1)}
        return "victory"
